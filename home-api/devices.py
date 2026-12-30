#!/usr/bin/env python3
"""The devices that sign in with their own key, and their role. The server and this command line share one table.

A phone makes its key in its secure hardware and proves it. Only the public half ever comes here. See README.md.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path

DATABASE = Path("~/.config/home-automation-api/state.db").expanduser()
ROLES = ("admin", "user")
ROLES_FILE = Path(__file__).resolve().with_name("roles.json")   # What each role gets
PARTS = ("home", "agents", "notifications")
# A P-256 public key as Android and OpenSSL encode it is this header and the 64 bytes of the point.
HEADER = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d03010703420004")
OPENSSL = shutil.which("openssl") or "/usr/bin/openssl"
PURPOSE = "agent-runner sign-in v1"     # Installed apps sign this text, so it keeps the name of its first owner.
PENDING_SECONDS, PENDING_MOST = 900, 20
PENDING_KEPT = 7 * 86400                 # A phone that comes back within this time keeps its code
CHALLENGE_SECONDS, CHALLENGES_MOST = 600, 200
NONCE_SECONDS, NONCES_MOST = 60, 200
SESSION_SECONDS = 3600

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY,            -- SHA-256 of the public key
    key TEXT NOT NULL,              -- the public key, X.509 DER in base64
    model TEXT NOT NULL,
    seen_at INTEGER NOT NULL,       -- when it last asked to sign in
    approved_at INTEGER,            -- NULL while it waits for the owner
    name TEXT UNIQUE,
    role TEXT CHECK (role IN ('admin', 'user')),
    push_token TEXT,                -- where Firebase reaches it
    hardware TEXT                   -- where the key is kept, as the phone proved. NULL for keys from before the proof
);
"""


def parts(role):
    """What a role gets, from roles.json. A role or part that isn't known gets nothing."""
    listed = json.loads(ROLES_FILE.read_text(encoding="utf-8")).get(role, [])
    return [part for part in PARTS if part in listed]


def device_id(key):
    return hashlib.sha256(key).hexdigest()


def code(key):
    """What the phone shows and the owner types: 60 bits of the hash of the key."""
    text = base64.b32encode(hashlib.sha256(key).digest()).decode()[:12]
    return "-".join((text[:4], text[4:8], text[8:]))


def decode_key(text):
    try:
        key = base64.b64decode(text, validate=True)
    except (TypeError, ValueError):
        key = b""
    if len(key) != len(HEADER) + 64 or not key.startswith(HEADER):
        raise ValueError("Not a P-256 public key")
    return key


def signed_by(key, message, signature):
    """OpenSSL does the check, so that no package is needed."""
    pem = "-----BEGIN PUBLIC KEY-----\n" + base64.encodebytes(key).decode() + "-----END PUBLIC KEY-----\n"
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "key").write_text(pem)
        (Path(folder) / "signature").write_bytes(signature)
        done = subprocess.run([OPENSSL, "dgst", "-sha256", "-verify", f"{folder}/key", "-signature", f"{folder}/signature"],
                              input=message, capture_output=True, timeout=10)
    return done.returncode == 0


class Devices:
    def __init__(self, path, attestation=None):
        self.path = path
        self.attestation = attestation      # Only the server needs it
        self.lock = threading.Lock()
        self.nonces, self.sessions, self.challenges = {}, {}, {}
        with self._open() as db:
            db.executescript(SCHEMA)
            if "hardware" not in [column["name"] for column in db.execute("PRAGMA table_info(devices)")]:
                with db:
                    db.execute("ALTER TABLE devices ADD COLUMN hardware TEXT")

    def _open(self):
        db = sqlite3.connect(self.path, timeout=20)
        db.row_factory = sqlite3.Row
        return closing(db)

    def approved(self):
        with self._open() as db:
            return db.execute("SELECT * FROM devices WHERE approved_at IS NOT NULL ORDER BY name").fetchall()

    def pending(self):
        with self._open() as db:
            return db.execute("SELECT * FROM devices WHERE approved_at IS NULL AND hardware IS NOT NULL AND seen_at > ? ORDER BY seen_at DESC LIMIT ?",
                              (time.time() - PENDING_SECONDS, PENDING_MOST)).fetchall()

    def _find(self, id):
        with self._open() as db:
            return db.execute("SELECT * FROM devices WHERE id=? AND approved_at IS NOT NULL", (id,)).fetchone()

    # For the server

    def challenge(self):
        """A fresh number that a phone puts into the proof of its new key. It works once."""
        value, now = secrets.token_bytes(32), time.time()
        with self.lock:
            kept = [(c, until) for c, until in self.challenges.items() if until > now]
            self.challenges = dict(kept[-CHALLENGES_MOST + 1:])
            self.challenges[value] = now + CHALLENGE_SECONDS
        return {"challenge": base64.b64encode(value).decode()}

    def _proven(self, key, chain, challenge):
        try:
            challenge = base64.b64decode(challenge, validate=True)
        except (TypeError, ValueError):
            challenge = b""
        with self.lock:
            until = self.challenges.get(challenge, 0)
        if until < time.time():
            raise ValueError("The proof is too old, try again")
        hardware = self.attestation.check(key, chain, challenge)
        with self.lock:
            if self.challenges.pop(challenge, 0) < time.time():     # Another request was faster
                raise ValueError("The proof is too old, try again")
        return hardware

    def hello(self, text, model, chain=None, challenge=None):
        """A device presents its public key. An unknown one proves its hardware and waits for the owner, a known one
        gets a number to sign."""
        key = decode_key(text)
        id, now = device_id(key), time.time()
        with self._open() as db:
            known = db.execute("SELECT approved_at, hardware FROM devices WHERE id=?", (id,)).fetchone()
        waiting = known and known["approved_at"] is None
        hardware = None
        if not known or waiting and not known["hardware"]:
            if chain is None:
                return {"approved": False, "proof": True}   # The device has to send the proof
            hardware = self._proven(key, chain, challenge)
        with self.lock, self._open() as db:
            with db:
                db.execute("INSERT INTO devices (id, key, model, seen_at, hardware) VALUES (?,?,?,?,?) ON CONFLICT (id) "
                           "DO UPDATE SET seen_at=excluded.seen_at, hardware=COALESCE(hardware, excluded.hardware)",
                           (id, base64.b64encode(key).decode(), re.sub(r"[^\w .()+-]", "", str(model or ""))[:40], int(now),
                            hardware))
                db.execute("DELETE FROM devices WHERE approved_at IS NULL AND (seen_at <= ? OR id NOT IN "
                           "(SELECT id FROM devices WHERE approved_at IS NULL ORDER BY seen_at DESC LIMIT ?))",
                           (now - PENDING_KEPT, PENDING_MOST))
            if not db.execute("SELECT 1 FROM devices WHERE id=? AND approved_at IS NOT NULL", (id,)).fetchone():
                return {"approved": False}
            self.nonces = dict([(n, v) for n, v in self.nonces.items() if v[1] > now][-NONCES_MOST + 1:])
            nonce = secrets.token_urlsafe(32)
            self.nonces[nonce] = (id, now + NONCE_SECONDS)
            return {"approved": True, "nonce": nonce}

    def login(self, nonce, signature):
        """Trade a signed number for a session key, or None. Each number works once."""
        with self.lock:
            id, until = self.nonces.pop(nonce if isinstance(nonce, str) else "", (None, 0))
        device = self._find(id)
        try:
            signature = base64.b64decode(signature, validate=True)
        except (TypeError, ValueError):
            signature = b""
        if (not device or until < time.time() or not signature
                or not signed_by(decode_key(device["key"]), f"{PURPOSE}\n{nonce}".encode(), signature)):
            return None
        session, now = secrets.token_urlsafe(32), time.time()
        with self.lock:
            self.sessions = {s: v for s, v in self.sessions.items() if v[1] > now}
            self.sessions[hashlib.sha256(session.encode()).hexdigest()] = (id, now + SESSION_SECONDS, device["role"])
        return {"session": session, "seconds": SESSION_SECONDS, "role": device["role"], "parts": parts(device["role"])}

    def check(self, session):
        """The device behind a session, or None. A removed device is out at once, and one with a changed role signs in
        again and so learns what it gets now."""
        id, until, role = self.sessions.get(hashlib.sha256(session.encode()).hexdigest(), (None, 0, None))
        device = self._find(id) if until > time.time() else None
        return device if device and device["role"] == role else None

    def approved_id(self, id):
        return self._find(id) is not None

    def register_push(self, id, token):
        if not isinstance(token, str) or not re.fullmatch(r"[\w:.-]{20,4096}", token):
            raise ValueError("Not a Firebase token")
        with self._open() as db, db:
            db.execute("UPDATE devices SET push_token=? WHERE id=?", (token, id))

    # For notify.py

    def push_tokens(self):
        """Where Firebase reaches the devices whose role gets notifications."""
        return [device["push_token"] for device in self.approved()
                if device["push_token"] and "notifications" in parts(device["role"])]

    def forget_push(self, token):
        with self._open() as db, db:
            db.execute("UPDATE devices SET push_token=NULL WHERE push_token=?", (token,))

    # For the owner, on the command line

    def free_name(self, model):
        """A name from the model that no device has yet, such as sm-s926b or sm-s926b-2."""
        name = re.sub(r"[^a-z0-9]+", "-", model.lower().split(" ", 1)[-1]).strip("-")[:30] or "phone"
        used, number = {device["name"] for device in self.approved()}, 2
        free = name
        while free in used:
            free, number = f"{name}-{number}", number + 1
        return free

    def approve(self, given, name, role):
        wanted = re.sub(r"[^A-Z2-7]", "", given.upper())
        found = [device for device in self.pending() if code(decode_key(device["key"])).replace("-", "") == wanted]
        if not found:
            raise ValueError("No device waits with this code. Open the Home App on it and try again")
        name = name or self.free_name(found[0]["model"])
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", name):
            raise ValueError("Use 1 to 40 letters, digits, dots, dashes or underscores for the name")
        try:
            with self._open() as db, db:
                db.execute("UPDATE devices SET approved_at=?, name=?, role=? WHERE id=?",
                           (int(time.time()), name, role, found[0]["id"]))
        except sqlite3.IntegrityError:
            raise ValueError(f"{name} is already in use, remove it first") from None
        return self._find(found[0]["id"])

    def set_role(self, name, role):
        with self._open() as db, db:
            if not db.execute("UPDATE devices SET role=? WHERE name=? AND approved_at IS NOT NULL", (role, name)).rowcount:
                raise ValueError(f"No device is named {name}")

    def remove(self, name):
        with self._open() as db, db:
            if not db.execute("DELETE FROM devices WHERE name=?", (name,)).rowcount:
                raise ValueError(f"No device is named {name}")


def read_key():
    """One key from the terminal: up, down, enter, quit or the character itself."""
    import select
    import termios
    import tty
    terminal = sys.stdin.fileno()
    before = termios.tcgetattr(terminal)
    try:
        tty.setcbreak(terminal, termios.TCSADRAIN)     # Keeps keys that were pressed already
        given = os.read(terminal, 1)
        while given in (b"\x1b", b"\x1b[", b"\x1bO") and select.select([terminal], [], [], 0.1)[0]:
            given += os.read(terminal, 1)
    finally:
        termios.tcsetattr(terminal, termios.TCSADRAIN, before)
    if given in (b"", b"\x04", b"\x1b", b"q"):
        return "quit"
    return {b"\x1b[A": "up", b"\x1bOA": "up", b"k": "up", b"\x1b[B": "down", b"\x1bOB": "down", b"j": "down",
            b"\r": "enter", b"\n": "enter"}.get(given) or given.decode("ascii", "ignore")


def choose(title, options, key=read_key):
    """Pick one of the options, which are (heading, text, value). The first one is marked at the start. None means quit."""
    marked, drawn = 0, 0
    while True:
        lines, heading = [title], None
        for number, (group, text, _) in enumerate(options):
            if group != heading:
                heading = group
                lines += ["", *([group] if group else [])]
            lines.append(f"{'>' if number == marked else ' '} {number + 1}  {text}")
        lines += ["", "Up, down or a number, then Enter. q leaves."]
        width = (shutil.get_terminal_size().columns or 80) - 1      # A wrapped line would spoil the next drawing
        print((f"\x1b[{drawn}A\x1b[J" if drawn else "") + "\n".join(line[:width] for line in lines), flush=True)
        drawn = len(lines)
        given = key()
        if given == "quit":
            return None
        if given == "enter":
            print()
            return options[marked][2]
        if given == "up":
            marked = (marked - 1) % len(options)
        elif given == "down":
            marked = (marked + 1) % len(options)
        elif given.isdecimal() and 0 < int(given) <= len(options):
            marked = int(given) - 1


def pick(devices, choose=choose):
    """Approve a waiting device, or change or remove an approved one, from lists. Returns what was done."""
    look = object()
    while True:
        waiting, approved = devices.pending(), devices.approved()
        options = [("Waiting. Compare the code with the phone", f"{code(decode_key(device['key']))}  {device['model']}", device)
                   for device in waiting]
        again = [("" if waiting else "No phone waits. Open the Home App on it", "Look again", look)]
        options += [] if waiting else again
        options += [("Approved. Pick one to change or remove it",
                     f"{device['name']}  {device['role']}  {code(decode_key(device['key']))}", device) for device in approved]
        options += again if waiting else []
        chosen = choose("Devices of the Home App", options)
        if chosen is not look:
            break
    if chosen is None:
        return "Nothing changed"
    roles = {role: f"{role:<5}  {', '.join(parts(role))}" for role in ("user", "admin")}
    text = code(decode_key(chosen["key"]))
    if chosen["approved_at"] is None:
        role = choose(f"Approve {text}, {chosen['model']}, as", [("", roles[role], role) for role in roles])
        if role is None:
            return "Nothing changed"
        device = devices.approve(text, None, role)
        return f"{device['name']} is approved as {role}"
    name = chosen["name"]
    other = "admin" if chosen["role"] == "user" else "user"
    done = choose(f"{name}, {chosen['role']}, {chosen['model']}", [
        ("", "Keep it as it is", None), ("", f"Change to {roles[other]}", other), ("", "Remove it", "remove")])
    if done is None:
        return "Nothing changed"
    if done == "remove":
        devices.remove(name)
        return f"{name} is removed"
    devices.set_role(name, done)
    return f"{name} is {done} now"


def main():
    parser = argparse.ArgumentParser(description="Approve the devices that may use the Home App with their own key.")
    parser.add_argument("action", nargs="?", default="approve", choices=("list", "approve", "remove"),
                        help="without one, or with approve alone, lists to pick from")
    parser.add_argument("value", nargs="?", default="", help="the code to approve, or the name to remove")
    parser.add_argument("--name", help="made from the model when it is missing")
    parser.add_argument("--role", choices=ROLES, help="needed to approve. roles.json says what each role gets")
    parser.add_argument("--database", type=Path, default=DATABASE)
    args = parser.parse_args()
    if args.action == "approve" and args.value and not args.role:
        parser.error("name the role with --role admin or --role user")
    devices = Devices(args.database)
    try:
        if args.action == "list":
            for device in devices.approved():
                print(f"{device['name']:<20} {device['role']:<6} {code(decode_key(device['key']))}  "
                      f"{device['hardware'] or 'old key, approve it again'}  {device['model']}")
            for device in devices.pending():
                print(f"{'(waiting)':<20} {'':<6} {code(decode_key(device['key']))}  {device['model']}")
        elif args.action == "approve" and not args.value:
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                raise ValueError("The lists need a terminal. Otherwise give the code and --role")
            print(pick(devices))
        elif args.action == "approve":
            device = devices.approve(args.value, args.name, args.role)
            print(f"{device['name']} ({device['model']}) is approved as {device['role']}")
        else:
            devices.remove(args.value)
            print(f"{args.value} is removed")
    except ValueError as error:
        raise SystemExit(str(error))
    except KeyboardInterrupt:
        raise SystemExit("\nNothing changed")


if __name__ == "__main__":
    main()
