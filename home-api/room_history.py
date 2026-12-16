"""Read-only, rolling room history from the existing MQTT Influx bucket."""
import csv
from collections import defaultdict
from datetime import datetime, timezone
import io
import json
import math
import re
import threading
import time
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

DAY = 86400
CONTACT_COVERAGE = 3 * 3600
# Spirit reporting is hourly. Allow a minute for ordinary report latency.
DEMAND_COVERAGE = 3660


def observation_spans(rows, start, end, coverage):
    segments = []

    def add(left, right, value):
        if left >= right:
            return
        if segments and segments[-1]["value"] == value and segments[-1]["end"] == left:
            segments[-1]["end"] = right
        else:
            segments.append({"start": left, "end": right, "value": value})

    cursor = start
    for index, (stamp, value) in enumerate(rows):
        next_stamp = rows[index + 1][0] if index + 1 < len(rows) else end
        left = max(start, stamp)
        right = min(end, stamp + coverage, next_stamp)
        if right <= left:
            continue
        add(cursor, left, None)
        add(left, right, value)
        cursor = right
    add(cursor, end, None)
    return segments


def contact_history(rows, start, end):
    """Project reported contact states, including gaps and a bounded carry-in."""
    segments = observation_spans([(stamp, "closed" if closed else "open") for stamp, closed in rows],
                                 start, end, CONTACT_COVERAGE)
    for span in segments:
        span["state"] = span.pop("value")
    events = []
    for index, span in enumerate(segments):
        if span["state"] != "open":
            continue
        opened = index > 0 and segments[index - 1]["state"] == "closed"
        if index == 0 and span["start"] == start:
            # A transition at the left edge counts only with a fresh closed carry-in.
            previous = next(((stamp, closed) for stamp, closed in reversed(rows) if stamp < start), None)
            opened = (previous is not None and previous[1] and start - previous[0] <= CONTACT_COVERAGE
                      and (start, False) in rows)
        closed = index + 1 < len(segments) and segments[index + 1]["state"] == "closed"
        events.append({"start": span["start"], "end": span["end"],
                       "openedAt": span["start"] if opened else None,
                       "closedAt": span["end"] if closed else None})
    return segments, events


def union_duration(events):
    seconds = 0
    right = -1
    for event in sorted(events, key=lambda event: event["start"]):
        seconds += max(0, event["end"] - max(right, event["start"]))
        right = max(right, event["end"])
    return seconds


def influx_epoch_seconds(timestamp):
    timestamp = timestamp.replace("Z", "+00:00")
    # Python 3.10 accepts three or six fractional digits. Flux can emit one to nine.
    timestamp = re.sub(r"\.(\d+)", lambda match: "." + match[1][:6].ljust(6, "0"), timestamp)
    return math.floor(datetime.fromisoformat(timestamp).timestamp())


class RoomHistory:
    def __init__(self, state, config, token_path, clock=time.time):
        self.rooms = {room["id"]: room["ambient_topic"].split("/", 1)
                      for room in (*state.heating_rooms, *state.climate_rooms)}
        self.contacts = state.aperture_rooms
        self.heated = {room_id: room["topic"].split("/", 1) for room_id, room in state.heating_by_id.items()}
        self.config = config
        self.token_path = token_path
        self.clock = clock
        self.locks = {room: threading.Lock() for room in self.rooms}
        self.cache = {}

    def snapshot(self, room):
        with self.locks[room]:
            now = int(self.clock())
            cached = self.cache.get(room)
            if cached and now < cached[0]:
                return cached[1]
            try:
                payload = self.load(room, now)
                expires = now + 30
            except (OSError, ValueError, KeyError, TypeError):
                payload = {"available": False, "start": now - DAY, "end": now}
                expires = now + 10
            self.cache[room] = expires, payload
            return payload

    def query(self, room, start, end):
        group, sensor = map(json.dumps, self.rooms[room])
        bucket = json.dumps(self.config["bucket"])

        def instant(stamp):
            return "time(v: " + json.dumps(datetime.fromtimestamp(stamp, timezone.utc).isoformat()) + ")"

        def series(left, predicate):
            return (f"from(bucket: {bucket}) |> range(start: {instant(left)}, stop: {instant(end)})\n"
                    f"  |> filter(fn: (r) => {predicate})\n")

        query = series(start, f'r._measurement == "weather" and r.group == {group} and r.name == {sensor}'
                              ' and (r._field == "humidity" or r._field == "temperature")')
        query += ('  |> window(every: 5m) |> last() |> group(columns: ["_field"])'
                  ' |> keep(columns: ["_time", "_field", "_value"]) |> yield(name: "climate")\n')
        names = self.contacts.get(room, ())
        if names:
            selector = " or ".join("r.name == " + json.dumps(name) for name in names)
            query += series(start - CONTACT_COVERAGE,
                            f'r._measurement == "network" and r._field == "contact" and r.group == {group}'
                            f' and ({selector})')
            query += ('  |> keep(columns: ["_time", "name", "_value"]) |> yield(name: "contact")\n')
        if room in self.heated:
            valve_group, valve = map(json.dumps, self.heated[room])
            query += series(start - DEMAND_COVERAGE,
                            f'r._measurement == "heating_observation" and r.group == {valve_group}'
                            f' and r.name == {valve} and r._field == "pi_heating_demand"'
                            ' and (r.source == "attributeReport" or r.source == "readResponse")')
            query += ('  |> group() |> sort(columns: ["_time"])'
                      ' |> keep(columns: ["_time", "_value"]) |> yield(name: "demand")\n')
        return query

    def load(self, room, end):
        start = end - DAY
        if not self.config:
            raise ValueError("History configuration missing")
        token = self.token_path.read_text(encoding="utf-8").strip()
        if not token:
            raise ValueError("History token missing")
        config = self.config
        url = config["url"].rstrip("/") + "/api/v2/query?" + urlencode({"org": config["org"]})
        body = {"query": self.query(room, start, end), "dialect": {"annotations": []}}
        request = Request(url, method="POST", data=json.dumps(body).encode(), headers={
            "Authorization": "Token " + token, "Content-Type": "application/json", "Accept": "application/csv",
        })
        climate = defaultdict(dict)
        contacts = defaultdict(dict)
        demand = {}
        with build_opener(ProxyHandler({})).open(request, timeout=12) as response:
            # Flux emits a new CSV header when a result has a different schema.
            columns = []
            for row in csv.reader(io.TextIOWrapper(response, encoding="utf-8", newline="")):
                if not row:
                    continue
                if row[1:3] == ["result", "table"]:
                    columns = row
                    continue
                record = dict(zip(columns, row))
                kind = record.get("result")
                if kind not in ("climate", "contact", "demand"):
                    continue
                stamp = influx_epoch_seconds(record["_time"])
                value = record["_value"]
                if kind == "contact" and value.lower() in ("true", "false"):
                    contacts[record["name"]][stamp] = value.lower() == "true"
                elif kind == "climate":
                    value = float(value)
                    if math.isfinite(value):
                        climate[record["_field"]][stamp] = value
                elif kind == "demand":
                    value = float(value)
                    if 0 <= value <= 100:
                        demand[stamp] = value
        lanes = []
        events = []
        for name in self.contacts.get(room, ()):
            segments, contact_events = contact_history(sorted(contacts[name].items()), start, end)
            lanes.append({"name": name, "segments": segments, "events": contact_events})
            events.extend(contact_events)
        return {"available": True, "start": start, "end": end,
                "humidity": sorted(climate["humidity"].items()),
                "temperature": sorted(climate["temperature"].items()),
                "demandConfigured": room in self.heated,
                "heatingDemand": observation_spans(sorted(demand.items()), start, end, DEMAND_COVERAGE)
                if room in self.heated else [],
                "contacts": lanes, "openingCount": sum(e["openedAt"] is not None for e in events),
                "openSeconds": union_duration(events)}
