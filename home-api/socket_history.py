"""Read-only, bounded InfluxDB history for the configured power meters."""

import csv
import io
import json
import math
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener


HOUR = 3600
DAY = 24 * HOUR


def total_energy(points, end, hours, unit):
    """Sum reliable increments and keep coverage separate from the total."""
    start = end - hours * HOUR
    available = sorted((stamp, value) for stamp, value in points.items() if start <= stamp <= end)
    factor = 1 / 60000 if unit == "wmin" else 1
    covered = 0
    total = 0.0
    for (before, old), (after, new) in zip(available, available[1:]):
        elapsed = (after - before) / HOUR
        increment = (new - old) * factor
        if 0 < elapsed <= 3 and 0 <= increment <= 6 * elapsed:
            total += increment
            covered += elapsed
    if covered < hours * 0.25:
        return None
    return {"kWh": round(total, 4), "partial": covered < hours * 0.98}


def power_trend(points, end):
    series = [points.get(end - offset * HOUR) for offset in range(23, -1, -1)]
    known = [value for value in series if value is not None]
    return series if len(known) >= 3 and max(known) - min(known) >= 8 else []


class SocketHistory:
    def __init__(self, meters, config, token_path, clock=time.time):
        self.meters = {(item["history_group"], item["history_name"]): item
                       for item in meters if "history_name" in item}
        self.config = config
        self.token_path = token_path
        self.clock = clock
        self.lock = threading.Lock()
        self.expires = 0
        self.cache = None

    def snapshot(self):
        with self.lock:
            now = self.clock()
            if now < self.expires:
                return self.cache
            try:
                self.cache = self.load(now)
                self.expires = now + 300
            except (OSError, ValueError, KeyError, TypeError):
                # The read token is never included in the response or logs.
                self.cache = {"available": False, "meters": []}
                self.expires = now + 30
            return self.cache

    def load(self, now):
        end = int(now // HOUR) * HOUR
        if not self.meters or not self.config:
            return {"available": False, "meters": []}
        token = self.token_path.read_text(encoding="utf-8").strip()
        if not token:
            return {"available": False, "meters": []}
        result = defaultdict(dict)
        query = self.query(end)
        url = self.config["url"].rstrip("/") + "/api/v2/query?" + urlencode({"org": self.config["org"]})
        body = {"query": query, "dialect": {"annotations": []}}
        request = Request(url, method="POST", data=json.dumps(body).encode(), headers={
            "Authorization": "Token " + token, "Content-Type": "application/json", "Accept": "application/csv",
        })
        with build_opener(ProxyHandler({})).open(request, timeout=16) as response:
            rows = csv.DictReader(io.TextIOWrapper(response, encoding="utf-8", newline=""))
            for row in rows:
                sensor = row.get("group"), row.get("name")
                kind = row.get("result")
                if sensor not in self.meters or kind not in ("counter", "trend"):
                    continue
                stamp = int(datetime.fromisoformat(row["_time"].replace("Z", "+00:00")).timestamp())
                value = float(row["_value"])
                if math.isfinite(value) and value >= 0:
                    result[sensor, kind][stamp] = value
        return {"available": True, "end": end, "meters": [
            {"id": item["id"],
             "day": total_energy(result[key, "counter"], end, 24, item["energy_unit"]),
             "month": total_energy(result[key, "counter"], end, 720, item["energy_unit"]),
             "trendW": power_trend(result[key, "trend"], end)}
            for key, item in self.meters.items()
        ]}

    def query(self, end):
        bucket = json.dumps(self.config["bucket"])
        targets = " or ".join(f"(r.group == {json.dumps(group)} and r.name == {json.dumps(name)})"
                              for group, name in self.meters)

        def instant(stamp):
            return f'time(v: "{datetime.fromtimestamp(stamp, timezone.utc).isoformat()}")'

        def series(start, field, operation, label):
            return f'''from(bucket: {bucket})
  |> range(start: {instant(start)}, stop: {instant(end)})
  |> filter(fn: (r) => r._measurement == "socket" and r._field == "{field}" and ({targets}))
  |> aggregateWindow(every: 1h, fn: {operation}, createEmpty: false)
  |> keep(columns: ["_time", "_value", "group", "name"])
  |> yield(name: "{label}")
'''
        return (series(end - 30 * DAY - HOUR, "energy", "last", "counter")
                + series(end - DAY, "power", "max", "trend"))
