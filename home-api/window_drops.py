"""Warn about a sharp temperature drop at a window that no contact reported open.

Parked since 18 December 2026: temperature alone is not a reliable sign of an open window,
and window_temperature_sensors is empty, so no room is watched. See the README.

Warning only: nothing here writes to a valve. Every warning is recomputed from the stored
sensor readings, so nothing is saved and a restart cannot bring back an old one.
"""
import csv
from collections import defaultdict
from datetime import datetime, timezone
import io
import json
import math
import threading
import time
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from room_history import CONTACT_COVERAGE, influx_epoch_seconds

DAYS = 7
# Replayed against 13-18 December 2026: every Bedroom and Office opening of at least four
# minutes that cooled the sensor crossed this, and nothing else did.
DROP_C = 1.0
DROP_SECONDS = 600
# The drop has ended once the reading recovers this much, or stops falling for a full window.
RECOVERY_C = 0.5
# Temperature sensors report at least about every 50 minutes.
SENSOR_FRESH = 3600
OUTDOOR_FRESH = 3600


def find_drops(samples):
    """Episodes where the reading fell by DROP_C within DROP_SECONDS. Samples are sorted (time, value)."""
    episodes, recent, current = [], [], None
    for stamp, value in samples:
        recent = [item for item in recent if item[0] >= stamp - DROP_SECONDS]
        high = max(recent, key=lambda item: (item[1], item[0]), default=(stamp, value))
        if current:
            if value < current["lowestC"]:
                current.update(lowestC=value, lowestAt=stamp)
            if value >= current["lowestC"] + RECOVERY_C or stamp - current["lowestAt"] > DROP_SECONDS:
                current["endedAt"] = stamp
                current = None
                # Start again from here, or the same fall would count twice.
                recent = []
        elif high[1] - value >= DROP_C:
            current = {"startedAt": high[0], "detectedAt": stamp, "fromC": high[1],
                       "lowestC": value, "lowestAt": stamp, "endedAt": None}
            episodes.append(current)
        recent.append((stamp, value))
    return episodes


def contact_evidence(contacts, start, end):
    """'open' if any contact was open between start and end, 'silent' if one had no recent report, else 'closed'."""
    silent = not contacts
    for rows in contacts.values():
        before = None
        for stamp, closed in rows:
            if stamp > end:
                break
            if stamp >= start and not closed:
                return "open"
            if stamp <= start:
                before = stamp, closed
        if before and not before[1] and start - before[0] <= CONTACT_COVERAGE:
            return "open"
        last = max((stamp for stamp, _ in rows if stamp <= end), default=None)
        silent = silent or last is None or end - last > CONTACT_COVERAGE
    return "silent" if silent else "closed"


def reading_at(samples, stamp, fresh):
    value = next(((at, value) for at, value in reversed(samples) if at <= stamp), None)
    return value[1] if value and stamp - value[0] <= fresh else None


class WindowDrops:
    def __init__(self, sensors, contacts, names, outdoor, config, token_path, clock=time.time):
        """sensors maps a room ID to its window-side temperature topic."""
        self.sensors = {room: topic.split("/", 1)[1] for room, topic in (sensors or {}).items()}
        self.contacts = contacts
        self.names = names
        self.outdoor = outdoor.split("/", 1)[1] if outdoor else None
        self.config = config
        self.token_path = token_path
        self.clock = clock
        self.lock = threading.Lock()
        self.cache = None

    def snapshot(self):
        with self.lock:
            now = int(self.clock())
            if self.cache and now < self.cache[0]:
                return self.cache[1]
            try:
                payload, seconds = self.evaluate(*self.load(now), now), 60
            except (OSError, ValueError, KeyError, TypeError):
                payload, seconds = {"available": False, "observedAt": now, "days": DAYS,
                                    "sensors": [], "events": []}, 10
            self.cache = now + seconds, payload
            return payload

    def evaluate(self, temperatures, contacts, now):
        sensors, events = [], []
        outdoor = sorted(temperatures.get(self.outdoor, {}).items())
        for room, sensor in self.sensors.items():
            samples = sorted(temperatures.get(sensor, {}).items())
            last = samples[-1] if samples else None
            name = self.names.get(room, room)
            sensors.append({"room": room, "roomName": name, "name": sensor,
                            "lastAt": last[0] if last else None, "temperatureC": last[1] if last else None,
                            "fresh": bool(last) and now - last[0] <= SENSOR_FRESH})
            rows = {contact: sorted(contacts.get(contact, {}).items()) for contact in self.contacts.get(room, ())}
            for drop in find_drops(samples):
                evidence = contact_evidence(rows, drop["startedAt"], drop["detectedAt"])
                if evidence == "open":
                    continue  # Heat Cut already handled a reported opening.
                if drop["endedAt"] is None and now - drop["lowestAt"] > DROP_SECONDS:
                    # Sensors report less often once the temperature settles.
                    drop["endedAt"] = drop["lowestAt"]
                events.append({
                    "id": f"window-drop:{room}:{drop['detectedAt']}", "kind": "window_drop",
                    "room": room, "roomName": name, "sensor": sensor, "contacts": evidence,
                    **{key: drop[key] for key in ("startedAt", "detectedAt", "endedAt", "fromC", "lowestC")},
                    "outdoorC": reading_at(outdoor, drop["detectedAt"], OUTDOOR_FRESH),
                })
        events.sort(key=lambda event: event["detectedAt"], reverse=True)
        return {"available": True, "observedAt": now, "days": DAYS, "dropC": DROP_C,
                "dropSeconds": DROP_SECONDS, "sensors": sensors, "events": events}

    def query(self, start, end):
        bucket = json.dumps(self.config["bucket"])

        def instant(stamp):
            return "time(v: " + json.dumps(datetime.fromtimestamp(stamp, timezone.utc).isoformat()) + ")"

        def series(left, measurement, field, names, result):
            selector = " or ".join("r.name == " + json.dumps(name) for name in names)
            return (f"from(bucket: {bucket}) |> range(start: {instant(left)}, stop: {instant(end)})\n"
                    f'  |> filter(fn: (r) => r._measurement == "{measurement}" and r._field == "{field}"'
                    f' and ({selector}))\n'
                    f'  |> keep(columns: ["_time", "name", "_value"]) |> yield(name: "{result}")\n')

        sensors = [*self.sensors.values(), *([self.outdoor] if self.outdoor else ())]
        query = series(start, "weather", "temperature", sensors, "temperature")
        if names := [name for room in self.sensors for name in self.contacts.get(room, ())]:
            query += series(start - CONTACT_COVERAGE, "network", "contact", names, "contact")
        return query

    def load(self, end):
        temperatures, contacts = defaultdict(dict), defaultdict(dict)
        if not self.sensors:
            return temperatures, contacts
        if not self.config:
            raise ValueError("History configuration missing")
        token = self.token_path.read_text(encoding="utf-8").strip()
        if not token:
            raise ValueError("History token missing")
        url = self.config["url"].rstrip("/") + "/api/v2/query?" + urlencode({"org": self.config["org"]})
        body = {"query": self.query(end - DAYS * 86400, end), "dialect": {"annotations": []}}
        request = Request(url, method="POST", data=json.dumps(body).encode(), headers={
            "Authorization": "Token " + token, "Content-Type": "application/json", "Accept": "application/csv",
        })
        with build_opener(ProxyHandler({})).open(request, timeout=12) as response:
            columns = []
            for row in csv.reader(io.TextIOWrapper(response, encoding="utf-8", newline="")):
                if not row:
                    continue
                if row[1:3] == ["result", "table"]:
                    columns = row
                    continue
                record = dict(zip(columns, row))
                stamp, value = influx_epoch_seconds(record["_time"]), record["_value"]
                if record["result"] == "contact" and value.lower() in ("true", "false"):
                    contacts[record["name"]][stamp] = value.lower() == "true"
                elif record["result"] == "temperature" and math.isfinite(float(value)):
                    temperatures[record["name"]][stamp] = float(value)
        return temperatures, contacts
