#!/usr/bin/env python3
"""Keep the warnings of the home in one table and notify each of them once. No agent is involved. See README.md."""

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT.parent / "home-api"))
from warning_store import connect  # noqa: E402

DATABASE = Path("~/.config/home-automation-api/state.db").expanduser()  # The Home API uses it too, so writes stay short.
STALE = 900             # seconds after which the last run is too old to say anything about now
CHECK_TIMEOUT, NOTIFY_TIMEOUT = 60, 90


def expand(command):
    return [str(Path(command[0]).expanduser()), *command[1:]]


def run_check(command):
    """The answer of one check, or a warning about the check itself."""
    try:
        done = subprocess.run(expand(command), capture_output=True, text=True, timeout=CHECK_TIMEOUT, stdin=subprocess.DEVNULL)
        if done.returncode:
            raise ValueError((done.stderr.strip().splitlines() or [f"code {done.returncode}"])[-1][:200])
        found = json.loads(done.stdout)
        return {"problems": [{"key": str(p["key"]), "text": str(p["text"]), "urgent": bool(p.get("urgent"))}
                             for p in found["problems"]], "unknown": [str(prefix) for prefix in found.get("unknown", [])]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired) as error:
        return {"problems": [{"key": "check", "text": f"The check {command[0]} does not work: {error}", "urgent": True}],
                "unknown": [""]}


def update(db, results, now, config):
    """Bring the table up to date with what the checks see now."""
    seen, unknown = {}, []
    for name, result in results.items():
        seen.update({f"{name}/{problem['key']}": problem for problem in result["problems"]})
        unknown += [f"{name}/{prefix}" for prefix in result["unknown"]]
    with db:
        db.execute("INSERT INTO warning_runs (id, at) VALUES (1, ?) ON CONFLICT (id) DO UPDATE SET at=excluded.at", (now,))
        current = {row["key"]: row for row in db.execute("SELECT * FROM warnings WHERE state != 'ended'")}
        for key, problem in seen.items():
            if key in current:  # The second run in a row confirms a new one.
                db.execute("UPDATE warnings SET state='open', text=?, urgent=?, last_seen=?, gone_since=NULL WHERE id=?",
                           (problem["text"], problem["urgent"], now, current[key]["id"]))
            else:
                db.execute("INSERT INTO warnings (key, text, urgent, state, first_seen, last_seen) VALUES (?,?,?,'new',?,?)",
                           (key, problem["text"], problem["urgent"], now, now))
        for key, row in current.items():
            if key in seen or any(key.startswith(prefix) for prefix in unknown):
                continue
            if row["state"] == "new":  # Only a hiccup.
                db.execute("DELETE FROM warnings WHERE id=?", (row["id"],))
            elif row["state"] == "open":
                db.execute("UPDATE warnings SET state='gone', gone_since=? WHERE id=?", (now, row["id"]))
            elif now - row["gone_since"] >= config["gone_hours"] * 3600:
                db.execute("UPDATE warnings SET state='ended', ended_at=? WHERE id=?", (now, row["id"]))


def problems(db, now):
    """The open warnings for other programs. The id stays the same until a warning has ended."""
    last = db.execute("SELECT at FROM warning_runs").fetchone()
    if not last or now - last["at"] > STALE:
        raise SystemExit("The checks of the home have not run for " + (f"{(now - last['at']) // 60} minutes" if last else "a while"))
    return [{"id": row["id"], "text": row["text"], "urgent": bool(row["urgent"])}
            for row in db.execute("SELECT * FROM warnings WHERE state='open' ORDER BY urgent DESC, id")]


def seconds_left(now, config):
    """How long notifications may still arrive today, 0 outside the hours."""
    clock = datetime.fromtimestamp(now)
    if not config["from_hour"] <= clock.hour < config["to_hour"]:
        return 0
    return (config["to_hour"] - clock.hour) * 3600 - clock.minute * 60 - clock.second


def announce(db, now, config, send):
    """Notify what is open and was never notified nor read. `send(title, text, tag, seconds)` returns False when nothing went out."""
    left = seconds_left(now, config)
    rows = db.execute("SELECT * FROM warnings WHERE state='open' AND notified_at IS NULL AND read_at IS NULL ORDER BY urgent DESC, id").fetchall()
    if not left or not rows:
        return
    ids = [(row["id"],) for row in rows]
    # Marked first, so that a crash or a lost answer can never lead to a second notification.
    with db:
        db.executemany(f"UPDATE warnings SET notified_at={int(now)} WHERE id=?", ids)
    if len(rows) == 1:
        title, text = rows[0]["text"], "Seen by the checks on the home server"
    else:
        title, text = f"{len(rows)} warnings from home", "\n".join("- " + row["text"] for row in rows)
    if send(title, text, f"warning-{rows[0]['id']}", left):
        print(f"Notified: {title}")
    else:
        with db:
            db.executemany("UPDATE warnings SET notified_at=NULL WHERE id=?", ids)
        print(f"Not notified, the next run tries again: {title}", file=sys.stderr)


def sender(command):
    def send(title, text, tag, seconds):
        try:
            done = subprocess.run([*expand(command), "--tag", tag, "--seconds", str(seconds), title, text],
                                  stdin=subprocess.DEVNULL, timeout=NOTIFY_TIMEOUT)
            return done.returncode == 0
        except subprocess.TimeoutExpired:
            return True  # It may have arrived, and twice is worse than never.
        except OSError as error:
            print(error, file=sys.stderr)
            return False
    return send


def show(db):
    def when(stamp):
        return time.strftime("%d.%m. %H:%M", time.localtime(stamp)) if stamp else "-"
    for row in db.execute("SELECT * FROM warnings ORDER BY id"):
        print(f"{row['id']:>4} {row['state']:<6} first {when(row['first_seen'])}  last {when(row['last_seen'])}  "
              f"notified {when(row['notified_at'])}  read {when(row['read_at'])}  {'urgent  ' if row['urgent'] else ''}{row['text']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "list", "problems"),
                        help="run the checks once, list all warnings, or print the open ones as JSON")
    parser.add_argument("--database", type=Path, default=DATABASE)
    args = parser.parse_args()
    db = connect(args.database)
    if args.action == "list":
        return show(db)
    if args.action == "problems":
        return print(json.dumps({"problems": problems(db, int(time.time()))}, indent=2))
    config = json.loads((ROOT / "config.json").read_text())
    results = {name: run_check(command) for name, command in config["checks"].items()}
    update(db, results, int(time.time()), config)
    announce(db, time.time(), config, sender(config["notify"]))


if __name__ == "__main__":
    main()
