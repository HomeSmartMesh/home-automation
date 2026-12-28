"""The table of all warnings, in the database of the Home API. alerts/alerts.py fills it, the Home App reads it."""

import sqlite3
import time
from contextlib import closing

LISTED = 30 * 86400     # seconds that a warning stays in the list after it was last seen

SCHEMA = """
CREATE TABLE IF NOT EXISTS warnings (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL,              -- the check and its key, such as monitor/disk
    text TEXT NOT NULL,             -- as last seen
    urgent INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('new', 'open', 'gone', 'ended')),
    first_seen INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    gone_since INTEGER,
    ended_at INTEGER,
    notified_at INTEGER,            -- set once, before the notification is sent
    read_at INTEGER                 -- when the list with it was opened in the Home App
);
CREATE TABLE IF NOT EXISTS warning_runs (id INTEGER PRIMARY KEY CHECK (id = 1), at INTEGER NOT NULL);  -- the last run of the checks
CREATE UNIQUE INDEX IF NOT EXISTS one_current_warning ON warnings (key) WHERE state != 'ended';
"""


def connect(path):
    db = sqlite3.connect(path, timeout=20)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


class WarningStore:
    def __init__(self, path, clock=time.time):
        self.path, self.clock = path, clock
        with closing(connect(path)):
            pass

    def snapshot(self):
        """Confirmed warnings, the present ones first, then the newest."""
        with closing(connect(self.path)) as db:
            rows = db.execute("SELECT * FROM warnings WHERE state != 'new' AND last_seen > ? "
                              "ORDER BY state != 'open', first_seen DESC, id DESC", (self.clock() - LISTED,)).fetchall()
        return [{"id": row["id"], "text": row["text"], "urgent": bool(row["urgent"]), "present": row["state"] == "open",
                 "since": row["first_seen"], "lastSeenAt": row["last_seen"], "read": row["read_at"] is not None} for row in rows]

    def unread(self):
        with closing(connect(self.path)) as db:
            return db.execute("SELECT COUNT(*) FROM warnings WHERE state != 'new' AND last_seen > ? AND read_at IS NULL",
                              (self.clock() - LISTED,)).fetchone()[0]

    def mark_read(self, ids):
        with closing(connect(self.path)) as db, db:
            db.executemany("UPDATE warnings SET read_at=? WHERE id=? AND read_at IS NULL AND state != 'new'",
                           [(int(self.clock()), id) for id in ids])
        return {"unread": self.unread()}
