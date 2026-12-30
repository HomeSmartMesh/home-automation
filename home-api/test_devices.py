import base64
import contextlib
import io
import json
import os
import select
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import notify
from agent_chat import AgentChat
from attestation import Attestation
from devices import OPENSSL, PURPOSE, Devices, choose, code, decode_key, device_id, pick
from server import Entrance, Handler
from test_attestation import Maker

ROOT = Path(__file__).resolve().parent


def openssl(*args, given=None):
    return subprocess.run([OPENSSL, *args], input=given, capture_output=True, check=True).stdout


class Stand(BaseHTTPRequestHandler):
    """Stands in for agent-runner and for Firebase. Keeps what it was asked."""

    def log_message(self, *_):
        pass

    def answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.calls.append((self.command, self.path, self.headers.get("Authorization"), body))
        status = 404 if b"gone:" in body else self.server.status
        self.send_response(status)
        self.end_headers()
        self.wfile.write(b'{"access_token": "access", "expires_in": 3600}')

    do_GET = do_POST = answer


class DevicesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.stand = self.serve(Stand, calls=[], status=200)
        (self.home / "app.key").write_text("runner-key\n")
        self.maker = Maker()
        self.revoked = {}
        self.devices = Devices(self.home / "state.db",
                               Attestation(self.maker.roots(self.home / "roots.pem"), lambda: {"entries": self.revoked}))
        self.server = self.serve(Handler, origin=None, write_token=None, devices=self.devices, state=SimpleNamespace(),
                                 agent_chat=AgentChat(self.stand.server_port, self.home / "app.key"))

    def serve(self, handler, **values):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        vars(server).update(values)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close()))
        return server

    def request(self, path, body=None, key=None, kind="application/json", port=None):
        if not path.startswith("/"):
            path = "/api/agents/v1/" + path
        request = urllib.request.Request(f"http://127.0.0.1:{port or self.server.server_port}{path}",
                                         data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": kind, **({"Authorization": f"Bearer {key}"} if key else {})})
        try:
            with urllib.request.urlopen(request, timeout=10) as reply:
                return reply.status, json.load(reply)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)

    def phone(self, name):
        private = str(self.home / name)
        openssl("ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", private)
        return private, base64.b64encode(openssl("pkey", "-in", private, "-pubout", "-outform", "DER")).decode()

    def hello(self, key, path="devices/hello", **proof):
        return self.request(path, {"key": key, "model": "Phone <1>", **proof})

    def prove(self, key, path="devices/hello", **changes):
        """A new phone gets a number, makes its key with it and sends the certificates."""
        challenge = self.request("devices/challenge", {})[1]["challenge"]
        chain = self.maker.chain(base64.b64decode(key), base64.b64decode(challenge), **changes)
        return self.hello(key, path, certificates=chain, challenge=challenge)

    def login(self, nonce, private, purpose=PURPOSE):
        signature = base64.b64encode(openssl("dgst", "-sha256", "-sign", private, given=f"{purpose}\n{nonce}".encode())).decode()
        return self.request("devices/login", {"nonce": nonce, "signature": signature})

    def owner(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "devices.py"), *args, "--database", str(self.home / "state.db")],
                              capture_output=True, text=True)

    def signed_in(self, name, role="admin"):
        private, key = self.phone(name)
        self.prove(key)
        self.devices.approve(code(decode_key(key)), name, role)
        return self.login(self.hello(key)[1]["nonce"], private)[1]["session"]

    def test_a_phone_signs_in_with_its_own_key(self):
        private, key = self.phone("mine")
        other, stranger = self.phone("other")
        self.assertEqual(self.hello(key), (200, {"approved": False, "proof": True}))
        self.assertNotIn(code(decode_key(key)), self.owner("list").stdout)
        self.assertEqual(self.prove(key), (200, {"approved": False}))
        self.assertEqual(self.hello(key), (200, {"approved": False}))
        self.assertEqual(self.prove(stranger, "/api/home/v1/devices/hello")[1], {"approved": False})
        self.assertEqual(self.hello("AAAA")[0], 400)
        self.assertEqual(self.login("made-up", private)[0], 401)
        shown = code(decode_key(key))
        self.assertIn(shown, self.owner("list").stdout)
        self.assertNotEqual(self.owner("approve", "AAAA-AAAA-AAAA").returncode, 0)
        self.assertIn("name the role", self.owner("approve", shown, "--name", "mine").stderr)
        self.assertEqual(self.owner("approve", shown.lower(), "--name", "mine", "--role", "admin").stdout,
                         "mine (Phone 1) is approved as admin\n")
        self.assertIn("StrongBox", self.owner("list").stdout)
        self.assertIn("already in use", self.owner("approve", code(decode_key(stranger)), "--name", "mine", "--role", "user").stderr)
        self.assertEqual(self.hello(stranger)[1], {"approved": False})
        self.assertEqual(self.login(self.hello(key)[1]["nonce"], other)[0], 401)
        self.assertEqual(self.login(self.hello(key)[1]["nonce"], private, "something else")[0], 401)
        nonce = self.hello(key)[1]["nonce"]
        status, session = self.login(nonce, private)
        self.assertEqual((status, session["role"], session["parts"]), (200, "admin", ["home", "agents", "notifications"]))
        self.assertEqual(self.login(nonce, private)[0], 401)
        self.assertEqual(self.request("conversations", key=session["session"])[0], 200)
        self.assertEqual(self.request("status", key="x" + session["session"])[0], 401)
        self.assertEqual(self.owner("remove", "mine").returncode, 0)
        self.assertEqual(self.request("status", key=session["session"])[0], 401)

    def test_the_owner_picks_from_lists(self):
        def picked(*keys):
            keys = iter(keys)
            shown = io.StringIO()
            with contextlib.redirect_stdout(shown):
                done = pick(self.devices, lambda title, options: choose(title, options, lambda: next(keys)))
            return done, shown.getvalue()
        self.assertIn("No phone waits", picked("enter", "quit")[1])
        phones = [self.phone(name) for name in ("a", "b")]
        with mock.patch.object(self.devices, "_proven", return_value="TEE"):
            for _, key in phones:
                self.devices.hello(key, "samsung SM-S926B", [])
        waiting = [device["key"] for device in self.devices.pending()]
        done, shown = picked("2", "enter", "enter")
        self.assertEqual(done, "sm-s926b is approved as user")
        self.assertIn(code(decode_key(waiting[1])), shown)
        self.assertEqual(picked("quit")[0], "Nothing changed")
        self.assertEqual(picked("enter", "quit")[0], "Nothing changed")
        self.assertEqual(len(self.devices.pending()), 1)
        self.assertEqual(picked("enter", "down", "enter")[0], "sm-s926b-2 is approved as admin")
        self.assertEqual([(d["name"], d["role"], d["key"]) for d in self.devices.approved()],
                         [("sm-s926b", "user", waiting[1]), ("sm-s926b-2", "admin", waiting[0])])
        # Look again, the first phone, the second phone. The first choice for an approved phone changes nothing.
        self.assertEqual(picked("3", "enter", "enter")[0], "Nothing changed")
        private = next(private for private, key in phones if key == waiting[0])
        session = self.login(self.hello(waiting[0])[1]["nonce"], private)[1]["session"]
        self.assertEqual(self.request("status", key=session)[0], 200)
        self.assertEqual(picked("3", "enter", "2", "enter")[0], "sm-s926b-2 is user now")
        self.assertEqual(self.request("status", key=session)[0], 401)     # It signs in again and learns the new role
        self.assertEqual(self.login(self.hello(waiting[0])[1]["nonce"], private)[1]["parts"], ["home"])
        self.assertEqual(picked("up", "enter", "3", "enter")[0], "sm-s926b-2 is removed")
        self.assertEqual([device["name"] for device in self.devices.approved()], ["sm-s926b"])
        self.assertIn("need a terminal", self.owner("approve").stderr)

    @unittest.skipIf(sys.platform == "win32", "needs a terminal of Linux")
    def test_the_lists_work_in_a_real_terminal(self):
        import pty
        with mock.patch.object(self.devices, "_proven", return_value="TEE"):
            self.devices.hello(self.phone("a")[1], "Google Pixel 9", [])
        ours, theirs = pty.openpty()
        run = subprocess.Popen([sys.executable, str(ROOT / "devices.py"), "--database", str(self.home / "state.db")],
                               stdin=theirs, stdout=theirs, stderr=theirs)
        shown = b""
        for expected, given in ((b"q leaves", b"\r"), (b"notifications", b"\x1b[B"), (b"> 2", b"\r"), (b"approved as", b"")):
            while expected not in shown:
                self.assertTrue(select.select([ours], [], [], 10)[0], (expected, shown))
                shown += os.read(ours, 4096)
            shown = b""
            time.sleep(0.2)
            os.write(ours, given)
        self.assertEqual(run.wait(10), 0)
        os.close(ours), os.close(theirs)
        self.assertEqual([(d["name"], d["role"]) for d in self.devices.approved()], [("pixel-9", "admin")])

    def test_waiting_phones_go_after_a_while(self):
        with mock.patch.object(self.devices, "_proven", return_value="TEE"):
            for number in range(25):
                self.devices.hello(self.phone("x")[1], "x", [])
        self.assertEqual(len(self.devices.pending()), 20)
        with mock.patch("devices.time.time", return_value=4_000_000_000):
            self.assertEqual(self.devices.pending(), [])

    def test_a_phone_that_comes_back_keeps_its_code(self):
        key = self.phone("mine")[1]
        self.prove(key)
        now = time.time()
        with mock.patch("devices.time.time", return_value=now + 86400):
            self.assertEqual(self.devices.pending(), [])
            self.assertEqual(self.devices.hello(key, "x"), {"approved": False})
            self.assertEqual(len(self.devices.pending()), 1)

    def test_only_a_fresh_proof_counts(self):
        key, other = self.phone("mine")[1], self.phone("other")[1]
        self.assertIn("secure hardware", self.prove(key, level=0)[1]["error"])
        challenge = self.request("devices/challenge", {})[1]["challenge"]
        chain = self.maker.chain(base64.b64decode(key), base64.b64decode(challenge))
        self.assertEqual(self.hello(other, certificates=chain, challenge=challenge)[0], 400)
        self.assertEqual(self.hello(key, certificates=chain, challenge=base64.b64encode(b"x" * 32).decode())[0], 400)
        for wrong in ("text", [1], [], None):
            self.assertIn(self.hello(key, certificates=wrong, challenge=challenge)[0], (200, 400))
        self.assertEqual(self.devices.pending(), [])
        self.assertEqual(self.hello(key, certificates=chain, challenge=challenge), (200, {"approved": False}))
        self.assertEqual(self.hello(other, certificates=chain, challenge=challenge)[0], 400)
        self.devices.attestation.fetch, self.devices.attestation.fetched = mock.Mock(side_effect=OSError), 0
        self.assertEqual(self.prove(other)[0], 503)

    def entrance(self):
        """The entrance of the gateway, with a stand-in for the home."""
        self.server.state = SimpleNamespace(snapshot=lambda principal: {"rooms": 7}, broker_connected=lambda: True,
                                            lighting=SimpleNamespace(submit=lambda body: {"results": [body]}))
        self.server.app_release_path = self.home / "none"
        self.server.warning_store = SimpleNamespace(
            unread=lambda: 2, snapshot=lambda: [{"id": 1, "read": False}], mark_read=lambda ids: {"unread": 0})
        self.server.window_drops = SimpleNamespace(snapshot=lambda: {"available": True})
        entrance = Entrance(0, self.server)
        threading.Thread(target=entrance.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (entrance.shutdown(), entrance.server_close()))
        return entrance.server_port

    def test_other_devices_need_a_key_and_programs_on_silent_do_not(self):
        port, api = self.entrance(), "/api/home/v1/"
        lamp = {"scope": "light", "id": "1"}
        self.assertEqual(self.request(api + "state")[1]["unreadWarnings"], 2)
        self.assertEqual(self.request(api + "lighting/commands", lamp)[0], 200)
        for path, body in (("state", None), ("health", None), ("events", None), ("warnings", None), ("devices/me", None),
                           ("lighting/commands", lamp), ("device-health/join", {}), ("devices/push", {"token": "x" * 30}),
                           ("devices/hello/", {}), ("devices/hello/../../state", None)):
            self.assertEqual(self.request(api + path, body, port=port)[0], 401, path)
            self.assertEqual(self.request(api + path, body, "wrong", port=port)[0], 401, path)
        self.assertEqual(self.request("/healthz", port=port)[0], 200)
        self.assertEqual(self.request("status", port=port)[0], 401)
        self.assertEqual(self.request(api + "devices/challenge", {}, port=port)[0], 200)

        admin, user = self.signed_in("mine"), self.signed_in("guest", "user")
        self.assertEqual(self.request(api + "devices/me", key=user, port=port), (200, {"role": "user", "parts": ["home"]}))
        for session, unread, agents, mark in ((admin, 2, 200, 200), (user, 0, 403, 403)):
            status, state = self.request(api + "state", key=session, port=port)
            self.assertEqual((status, state["rooms"], state["unreadWarnings"]), (200, 7, unread))
            self.assertEqual(self.request(api + "warnings", key=session, port=port)[1]["warnings"][0]["read"], unread == 0)
            self.assertEqual(self.request(api + "warnings/read", {"ids": [1]}, session, port=port)[0], mark)
            self.assertEqual(self.request(api + "lighting/commands", lamp, session, port=port)[0], 200)
            self.assertEqual(self.request("status", key=session, port=port)[0], agents)
        self.devices.remove("guest")
        self.assertEqual(self.request(api + "state", key=user, port=port)[0], 401)
        with mock.patch("server.parts", return_value=[]):
            self.assertEqual(self.request(api + "state", key=admin, port=port)[0], 403)

    def test_a_key_from_before_the_proof_reaches_only_the_agents_of_the_old_way(self):
        port = self.entrance()
        private, key = self.phone("old")
        file = self.home / "old.db"
        with sqlite3.connect(file) as db:
            db.execute("CREATE TABLE devices (id TEXT PRIMARY KEY, key TEXT NOT NULL, model TEXT NOT NULL, seen_at INTEGER NOT NULL,"
                       " approved_at INTEGER, name TEXT UNIQUE, role TEXT, push_token TEXT)")
            db.execute("INSERT INTO devices VALUES (?,?,'Phone',1,1,'old','admin',NULL)", (device_id(decode_key(key)), key))
        db.close()
        self.server.devices = Devices(file)
        session = self.login(self.hello(key)[1]["nonce"], private)[1]["session"]
        self.assertEqual(self.request("status", key=session)[0], 200)
        self.assertEqual(self.request("status", key=session, port=port)[0], 403)
        self.assertEqual(self.request("/api/home/v1/state", key=session, port=port)[0], 403)
        self.assertEqual(self.request("/api/home/v1/devices/me", key=session, port=port)[0], 403)

    def test_the_chat_needs_an_admin_and_passes_through(self):
        self.assertEqual(self.request("status")[0], 401)
        self.assertEqual(self.request("messages", {"text": "x"}, "wrong")[0], 401)
        self.assertEqual(self.request("messages", {"text": "x"}, self.signed_in("tablet", "user"))[0], 403)
        self.assertEqual(self.stand.calls, [])
        key = self.signed_in("mine")
        self.assertEqual(self.request("messages", {"text": "x" * 5000}, key)[0], 200)
        method, path, sent, body = self.stand.calls[-1]
        self.assertEqual((method, path, sent, json.loads(body)), ("POST", "/api/agents/v1/messages", "Bearer runner-key", {"text": "x" * 5000}))
        self.request("conversations/0123456789ab", key=key)
        self.assertEqual(self.stand.calls[-1][:2], ("GET", "/api/agents/v1/conversations/0123456789ab"))
        self.assertEqual(self.request("messages", {"text": "x"}, key, "text/plain")[0], 415)
        self.assertEqual(self.request("messages", ["x"], key)[0], 400)
        asked = len(self.stand.calls)
        self.assertEqual(self.request("devices/other", {}, key)[0], 404)
        self.assertEqual(self.request("status?x=../..", key=key)[0], 200)
        self.assertEqual(self.request("a/../../x", key=key)[0], 404)
        self.assertEqual(len(self.stand.calls), asked + 1)
        for status, shown in ((401, 502), (409, 409)):
            self.stand.status = status
            self.assertEqual(self.request("status", key=key)[0], shown)
        self.server.agent_chat = AgentChat(1, self.home / "app.key")
        self.assertEqual(self.request("status", key=key), (502, {"error": "The agent service on Silent is not running"}))

    def test_notifications_reach_admins_and_forget_lost_phones(self):
        base = f"http://127.0.0.1:{self.stand.server_port}"
        private = openssl("genrsa", "2048").decode()
        account = self.home / "account.json"
        account.write_text(json.dumps({"project_id": "p", "client_email": "a@b", "private_key": private}))
        mine, lost, guest = self.signed_in("mine"), self.signed_in("lost"), self.signed_in("guest", "user")
        self.assertEqual(self.request("devices/push", {"token": "no spaces"}, mine)[0], 400)
        for session, token in ((mine, "good:"), (lost, "gone:"), (guest, "guest:")):
            self.assertEqual(self.request("devices/push", {"token": token + "x" * 30}, session)[0], 200)
        with mock.patch.object(notify, "SIGN_IN", base + "/token"), mock.patch.object(notify, "SEND", base + "/{}/send"):
            self.assertTrue(notify.notify(self.devices, account, "Is it warm?", "Yes", "chat1"))
            self.assertEqual([call[1] for call in self.stand.calls], ["/token", "/p/send", "/p/send"])
            sent = next(json.loads(call[3]) for call in self.stand.calls if b"good:" in call[3])
            self.assertEqual(sent["message"]["notification"], {"title": "Is it warm?", "body": "Yes"})
            self.assertEqual((sent["message"]["data"], sent["message"]["android"]["notification"]["tag"]),
                             ({"conversation": "chat1"}, "chat1"))
            self.assertNotIn("validate_only", sent)
            self.assertEqual(self.devices.push_tokens(), ["good:" + "x" * 30])
            notify.notify(self.devices, account, "a", "b", check=True)
            self.assertTrue(json.loads(self.stand.calls[-1][3])["validate_only"])
        self.devices.remove("mine")
        self.assertFalse(notify.notify(self.devices, account, "a", "b"))

    def test_nothing_is_sent_outside_the_hours(self):
        for hour, minute, left in ((8, 59, 0), (9, 0, 43200), (20, 59, 60), (21, 0, 0), (0, 0, 0)):
            self.assertEqual(notify.seconds_left(datetime(2026, 12, 28, hour, minute), (9, 21)), left)


if __name__ == "__main__":
    unittest.main()
