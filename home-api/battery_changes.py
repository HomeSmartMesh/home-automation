"""Durable battery replacements and user-editable cell presets."""

import json
from datetime import date, datetime, time, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from state import RequestError, number


SEEDS = (
    ("dracutum-aa", "AA", "Dracutum", None, True, 1.5, 3600),
    ("amazon-basics-800", None, "Amazon Basics", "NiMH", True, 1.2, 800),
    ("dracutum-aaa", "AAA", "Dracutum", None, True, 1.5, 1300),
)


def text_field(body, key, required=False):
    value = body.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not 0 < len(value.strip()) <= 80:
        raise RequestError(400, f"Invalid {key}")
    return value.strip()


def cell_details(body, cell):
    brand = text_field(body, "brand")
    if cell not in ("AA", "AAA"):
        return {"brand": brand}
    chemistry = text_field(body, "chemistry")
    rechargeable = body.get("rechargeable")
    voltage, capacity = body.get("nominalV"), body.get("capacityMah")
    if rechargeable is not None and type(rechargeable) is not bool:
        raise RequestError(400, "Invalid rechargeable status")
    if voltage is not None and (not number(voltage) or not 0 < voltage <= 10):
        raise RequestError(400, "Invalid nominal voltage")
    if capacity is not None and (type(capacity) is not int or not 0 < capacity <= 10000):
        raise RequestError(400, "Invalid capacity")
    return {"brand": brand, "chemistry": chemistry, "rechargeable": rechargeable,
            "nominalV": voltage, "capacityMah": capacity}


def event_time(body, now):
    try:
        local_day = date.fromisoformat(body["date"])
        if body["date"] != local_day.isoformat():
            raise ValueError
        zone = ZoneInfo(body["zone"])
        local_time = body.get("time")
        if local_time is None:
            wall_time = time.min
        else:
            wall_time = time.fromisoformat(local_time)
            if wall_time.tzinfo is not None or local_time != wall_time.isoformat(timespec="seconds"):
                raise ValueError
        local = datetime.combine(local_day, wall_time)
        naive_options = [local.replace(tzinfo=zone, fold=fold) for fold in (0, 1)]
        choices = [item for item in naive_options
                   if datetime.fromtimestamp(item.timestamp(), zone).replace(tzinfo=None) == local]
        offset = body.get("offsetSeconds")
        if offset is not None:
            matching = [item for item in choices if item.utcoffset().total_seconds() == offset]
            if matching:
                choices = matching
        stamp = int(choices[0].timestamp())
        end = stamp if local_time is not None else int(
            datetime.combine(local_day + timedelta(days=1), time.min, zone).timestamp()) - 1
        if not 0 < stamp <= now + 60:
            raise ValueError
        return local_day.isoformat(), local_time, zone.key, stamp, end
    except (ValueError, KeyError, TypeError, IndexError, OSError, OverflowError, ZoneInfoNotFoundError):
        raise RequestError(400, "Use a valid local date, time and time zone") from None


class BatteryChanges:
    def __init__(self, state, inventory):
        self.state = state
        self.devices = {(d["transport"], d["id"]): inventory["profiles"][d["profile"]]
                        for d in inventory.get("devices", [])}
        with state.changed, state.db:
            state.db.executescript("""
                CREATE TABLE IF NOT EXISTS battery_presets (
                    id TEXT PRIMARY KEY, format TEXT, brand TEXT NOT NULL, chemistry TEXT,
                    rechargeable INTEGER, nominal_v REAL, capacity_mah INTEGER
                );
                CREATE TABLE IF NOT EXISTS battery_changes (
                    id TEXT PRIMARY KEY, transport TEXT NOT NULL, device_id TEXT NOT NULL,
                    date TEXT NOT NULL, time TEXT, zone TEXT NOT NULL, effective INTEGER NOT NULL,
                    effective_end INTEGER NOT NULL, recorded INTEGER NOT NULL, source TEXT NOT NULL,
                    status TEXT NOT NULL, details TEXT NOT NULL, evidence TEXT,
                    window_start INTEGER, window_end INTEGER
                );
                CREATE INDEX IF NOT EXISTS battery_changes_device
                    ON battery_changes(transport, device_id, effective DESC);
                CREATE TABLE IF NOT EXISTS battery_change_requests (
                    id TEXT PRIMARY KEY, body TEXT NOT NULL, result TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS battery_scan_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1), completed REAL NOT NULL
                );
            """)
            state.db.executemany("INSERT OR IGNORE INTO battery_presets VALUES (?,?,?,?,?,?,?)", SEEDS)

    def last_scan(self):
        with self.state.changed:
            row = self.state.db.execute("SELECT completed FROM battery_scan_state WHERE id=1").fetchone()
            return row["completed"] if row is not None else None

    def mark_scan_complete(self):
        with self.state.changed, self.state.db:
            self.state.db.execute("REPLACE INTO battery_scan_state VALUES (1,?)", (self.state.clock(),))

    def snapshot(self):
        with self.state.changed:
            presets = [{"id": r["id"], "format": r["format"], "brand": r["brand"],
                        "chemistry": r["chemistry"], "nominalV": r["nominal_v"],
                        "rechargeable": None if r["rechargeable"] is None else bool(r["rechargeable"]),
                        "capacityMah": r["capacity_mah"]}
                       for r in self.state.db.execute("SELECT * FROM battery_presets ORDER BY brand, format, capacity_mah")]
            by_device = {}
            rows = self.state.db.execute("""
                SELECT * FROM battery_changes WHERE status IN ('recorded','candidate')
                ORDER BY effective DESC, CASE WHEN source='automatic' THEN 1 ELSE 0 END, recorded DESC, id
            """)
            for row in rows:
                by_device.setdefault((row["transport"], row["device_id"]), []).append(self.view(row))
        return presets, by_device

    @staticmethod
    def view(row):
        return {"id": row["id"], "date": row["date"], "time": row["time"], "zone": row["zone"],
                "effectiveAt": row["effective"], "recordedAt": row["recorded"], "source": row["source"],
                "status": row["status"], "cells": json.loads(row["details"]),
                "evidence": json.loads(row["evidence"]) if row["evidence"] else None}

    def submit(self, body):
        if not isinstance(body, dict):
            raise RequestError(400, "Expected a battery action")
        try:
            request_id = str(UUID(body["requestId"]))
        except (ValueError, KeyError, TypeError, AttributeError):
            raise RequestError(400, "Invalid request ID") from None
        try:
            encoded = json.dumps(body, sort_keys=True, allow_nan=False)
        except ValueError:
            raise RequestError(400, "Invalid battery action values") from None
        db = self.state.db
        with self.state.changed, db:
            previous = db.execute("SELECT body,result FROM battery_change_requests WHERE id=?", (request_id,)).fetchone()
            if previous:
                if previous["body"] != encoded:
                    raise RequestError(409, "This request ID was already used")
                return json.loads(previous["result"])
            action = body.get("action")
            if action == "preset":
                result = self.save_preset(body)
            elif action in ("record", "correct", "remove", "confirm", "dismiss"):
                result = self.change(action, body, request_id)
            else:
                raise RequestError(400, "Unknown battery action")
            db.execute("INSERT INTO battery_change_requests VALUES (?,?,?)", (request_id, encoded, json.dumps(result)))
            return result

    def save_preset(self, body):
        preset_id = text_field(body, "presetId") or str(uuid4())
        if self.state.db.execute("SELECT 1 FROM battery_presets WHERE id=?", (preset_id,)).fetchone() is None:
            if body.get("presetId") is not None:
                raise RequestError(404, "Unknown preset")
        cell = body.get("format")
        if cell not in ("AA", "AAA"):
            raise RequestError(400, "Select AA or AAA for this preset")
        details = cell_details(body, cell)
        if details["brand"] is None:
            raise RequestError(400, "Enter a brand for this preset")
        self.state.db.execute("""
            INSERT INTO battery_presets VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET format=excluded.format, brand=excluded.brand,
            chemistry=excluded.chemistry, rechargeable=excluded.rechargeable,
            nominal_v=excluded.nominal_v, capacity_mah=excluded.capacity_mah
        """, (preset_id, cell, details["brand"], details["chemistry"], details["rechargeable"],
              details["nominalV"], details["capacityMah"]))
        return {"id": preset_id}

    def change(self, action, body, request_id):
        identity = text_field(body, "transport", True), text_field(body, "deviceId", True)
        profile = self.devices.get(identity)
        if profile is None:
            raise RequestError(404, "Unknown battery device")
        db = self.state.db
        row = None
        event_id = request_id
        if action != "record":
            event_id = text_field(body, "eventId", True)
            row = db.execute("SELECT * FROM battery_changes WHERE id=? AND transport=? AND device_id=?",
                             (event_id, *identity)).fetchone()
            if row is None or row["status"] in ("removed", "dismissed", "superseded"):
                raise RequestError(404, "Battery change is unavailable")
        if action in ("remove", "dismiss", "confirm"):
            expected = "recorded" if action == "remove" else "candidate"
            if row["status"] != expected:
                raise RequestError(409, "Battery change has already been updated")
            status = {"remove": "removed", "dismiss": "dismissed", "confirm": "recorded"}[action]
            source = "confirmed" if action == "confirm" else row["source"]
            db.execute("UPDATE battery_changes SET status=?, source=? WHERE id=?", (status, source, event_id))
            if action == "confirm":
                self.supersede_matches(identity, event_id, row["effective"], row["effective_end"])
            return {"id": event_id}
        if action == "correct" and row["status"] != "recorded":
            raise RequestError(409, "Select a recorded change")
        day, local_time, zone, stamp, end = event_time(body, self.state.clock())
        cell = profile.get("cell")
        details = json.dumps({"format": cell, "count": profile.get("cell_count"), **cell_details(body, cell)})
        recorded = int(self.state.clock())
        if row is None:
            db.execute("INSERT INTO battery_changes VALUES (?,?,?,?,?,?,?,?,?,'manual','recorded',?,NULL,NULL,NULL)",
                       (event_id, *identity, day, local_time, zone, stamp, end, recorded, details))
        else:
            db.execute("""
                UPDATE battery_changes SET date=?, time=?, zone=?, effective=?, effective_end=?,
                recorded=?, source='manual', details=? WHERE id=?
            """, (day, local_time, zone, stamp, end, recorded, details, event_id))
        self.supersede_matches(identity, event_id, stamp, end)
        return {"id": event_id}

    def supersede_matches(self, identity, event_id, stamp, end):
        self.state.db.execute("""
            UPDATE battery_changes SET status='superseded'
            WHERE transport=? AND device_id=? AND id<>? AND source='automatic'
                AND status IN ('recorded','candidate') AND window_start<=? AND window_end>=?
        """, (*identity, event_id, end, stamp))

    def detect(self, identity, evidence):
        if identity not in self.devices:
            return
        start, end = evidence["fromAt"], evidence["toAt"]
        profile = self.devices[identity]
        zone = ZoneInfo(evidence["zone"])
        local = datetime.fromtimestamp(end, zone)
        recorded = int(self.state.clock())
        automatic = evidence["confidence"] == "high"
        event_id = f"{identity[0]}/{identity[1]}/{start}/{end}"
        db = self.state.db
        with self.state.changed, db:
            overlaps = db.execute("""
                SELECT id,status FROM battery_changes WHERE transport=? AND device_id=? AND (
                    (status IN ('recorded','removed') AND effective<=? AND effective_end>=?) OR
                    (window_start<=? AND window_end>=?))
            """, (*identity, end, start, end, start)).fetchall()
            if overlaps:
                if automatic and len(overlaps) == 1 and overlaps[0]["status"] == "candidate":
                    db.execute("""
                        UPDATE battery_changes SET date=?, zone=?, effective=?, effective_end=?, recorded=?,
                            status='recorded', evidence=?, window_start=?, window_end=? WHERE id=?
                    """, (local.date().isoformat(), zone.key, end, end, recorded,
                          json.dumps(evidence), start, end, overlaps[0]["id"]))
                return
            details = json.dumps({"format": profile.get("cell"), "count": profile.get("cell_count")})
            db.execute("""
                INSERT INTO battery_changes VALUES (?,?,?,?,NULL,?,?,?,?, 'automatic', ?,?,?,?,?)
            """, (event_id, *identity, local.date().isoformat(), zone.key, end, end,
                  recorded, "recorded" if automatic else "candidate", details, json.dumps(evidence), start, end))
