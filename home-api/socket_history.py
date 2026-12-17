"""Read-only, bounded InfluxDB history for the configured power meters."""

import csv
import io
import json
import math
import threading
import time
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener


HOUR = 3600
DAY = 24 * HOUR
LONG_PERIODS = {"30d": 30, "365d": 365}
DETAIL_PERIOD = "24h"
HISTORY_PERIODS = (*LONG_PERIODS, DETAIL_PERIOD)
DETAIL_STEP = 30


def month_start(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).replace(day=1, hour=0, minute=0, second=0)


def energy_edges(end, period):
    if period == "30d":
        stop = end // DAY * DAY
        return list(range(stop - 30 * DAY, stop + DAY, DAY))
    start = end - 365 * DAY
    edges = [start]
    month = month_start(start)
    while True:
        month = month.replace(year=month.year + (month.month == 12), month=month.month % 12 + 1)
        stamp = int(month.timestamp())
        if stamp >= end:
            return [*edges, end]
        edges.append(stamp)


def peak_buckets(points, end):
    return [points.get(end - offset * HOUR) for offset in range(23, -1, -1)]


def energy_windows(points, edges, unit):
    """Split accepted counter increments across the same boundaries as the displayed bars."""
    start, end = edges[0], edges[-1]
    available = sorted((stamp, value) for stamp, value in points.items() if start <= stamp <= end)
    factor = 1 / 60000 if unit == "wmin" else 1
    covered = [0] * (len(edges) - 1)
    totals = [0.0] * len(covered)
    for (before, old), (after, new) in zip(available, available[1:]):
        elapsed = after - before
        increment = (new - old) * factor
        if not (0 < elapsed <= 3 * HOUR and 0 <= increment <= 6 * elapsed / HOUR):
            continue
        bucket = bisect_right(edges, before) - 1
        while before < after:
            boundary = min(after, edges[bucket + 1])
            span = boundary - before
            totals[bucket] += increment * span / elapsed
            covered[bucket] += span
            before = boundary
            bucket += 1
    return totals, covered


def energy_total(totals, covered, elapsed):
    seconds = sum(covered)
    if seconds < elapsed * 0.25:
        return None
    return {"kWh": round(sum(totals), 4), "partial": seconds < elapsed * 0.98}


def total_energy(points, end, hours, unit):
    elapsed = hours * HOUR
    return energy_total(*energy_windows(points, [end - elapsed, end], unit), elapsed)


def energy_history(points, edges, unit, period):
    totals, covered = energy_windows(points, edges, unit)
    bars = []
    for (start, stop), kwh, seconds in zip(zip(edges, edges[1:]), totals, covered):
        partial_month = period == "365d" and any(
            month_start(stamp).timestamp() != stamp for stamp in (start, stop))
        bars.append({"start": start, "kWh": round(kwh, 4) if seconds else None,
                     "partial": partial_month or seconds < (stop - start) * 0.98})
    return energy_total(totals, covered, edges[-1] - edges[0]), bars


def power_trend(points, end):
    series = peak_buckets(points, end)
    known = [value for value in series if value is not None]
    return series if len(known) >= 3 and max(known) - min(known) >= 8 else []


def power_detail(points, end):
    """Stored power for one meter over the last 24 h, as offsets from the window start, without averaging."""
    start = end - DAY
    stamps = sorted(stamp for stamp in points if start <= stamp < end)
    return {"available": True, "start": start, "end": end, "stepS": DETAIL_STEP,
            "offsets": [stamp - start for stamp in stamps], "watts": [round(points[stamp], 1) for stamp in stamps]}


class SocketHistory:
    def __init__(self, meters, config, token_path, clock=time.time):
        self.meters = {(item["history_group"], item["history_name"]): item
                       for item in meters if "history_name" in item}
        self.ids = {item["id"]: key for key, item in self.meters.items()}
        self.config = config
        self.token_path = token_path
        self.clock = clock
        self.locks = {(None, None): threading.Lock(), **{
            (period, entity): threading.Lock() for period in HISTORY_PERIODS for entity in self.ids
        }}
        self.expires = {}
        self.cache = {}

    def snapshot(self, period=None, entity=None):
        key = (period, entity)
        with self.locks[key]:
            now = self.clock()
            if now < self.expires.get(key, 0):
                return self.cache[key]
            try:
                self.cache[key] = self.load(now, period, entity)
                self.expires[key] = now + (60 if period == DETAIL_PERIOD else 300)
            except (OSError, ValueError, KeyError, TypeError):
                # The read token is never included in the response or logs.
                self.cache.setdefault(key, {"available": False, "meters": []})
                self.expires[key] = now + 30
            return self.cache[key]

    def load(self, now, period=None, entity=None):
        end = int(now // DETAIL_STEP) * DETAIL_STEP if period == DETAIL_PERIOD else int(now // HOUR) * HOUR
        if not self.meters or not self.config:
            return {"available": False, "meters": []}
        token = self.token_path.read_text(encoding="utf-8").strip()
        if not token:
            return {"available": False, "meters": []}
        result = defaultdict(dict)
        query = self.query(end, period, entity)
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
                if sensor not in self.meters or kind not in ("counter", "trend", "power"):
                    continue
                stamp = int(datetime.fromisoformat(row["_time"].replace("Z", "+00:00")).timestamp())
                value = float(row["_value"])
                if math.isfinite(value) and value >= 0:
                    result[sensor, kind][stamp] = value
        if period == DETAIL_PERIOD:
            return power_detail(result[self.ids[entity], "power"], end)
        if period is not None:
            sensor = self.ids[entity]
            edges = energy_edges(end, period)
            total, bars = energy_history(result[sensor, "counter"], edges, self.meters[sensor]["energy_unit"], period)
            return {"available": True, "end": edges[-1], "total": total, "energyBars": bars}
        return {"available": True, "end": end, "energyPeriods": True, "powerDetail": True, "meters": [
            {"id": item["id"],
             "day": total_energy(result[key, "counter"], end, 24, item["energy_unit"]),
             "month": total_energy(result[key, "counter"], end // DAY * DAY, 720, item["energy_unit"]),
             "trendW": power_trend(result[key, "trend"], end),
             "hourlyPeaksW": peak_buckets(result[key, "trend"], end)}
            for key, item in self.meters.items()
        ]}

    def query(self, end, period=None, entity=None):
        bucket = json.dumps(self.config["bucket"])
        sensors = [self.ids[entity]] if entity is not None else self.meters
        targets = " or ".join(f"(r.group == {json.dumps(group)} and r.name == {json.dumps(name)})"
                              for group, name in sensors)

        def instant(stamp):
            return f'time(v: "{datetime.fromtimestamp(stamp, timezone.utc).isoformat()}")'

        def series(start, field, operation, label, stop=end):
            return f'''from(bucket: {bucket})
  |> range(start: {instant(start)}, stop: {instant(stop)})
  |> filter(fn: (r) => r._measurement == "socket" and r._field == "{field}" and ({targets}))
  |> aggregateWindow(every: 1h, fn: {operation}, createEmpty: false)
  |> keep(columns: ["_time", "_value", "group", "name"])
  |> yield(name: "{label}")
'''
        if period == DETAIL_PERIOD:
            # Stored power is already at most one point per 30 s; the window only caps the payload and keeps peaks.
            return f'''from(bucket: {bucket})
  |> range(start: {instant(end - DAY)}, stop: {instant(end)})
  |> filter(fn: (r) => r._measurement == "socket" and r._field == "power" and ({targets}))
  |> aggregateWindow(every: {DETAIL_STEP}s, fn: max, createEmpty: false, timeSrc: "_start")
  |> keep(columns: ["_time", "_value", "group", "name"])
  |> yield(name: "power")
'''
        if period is not None:
            edges = energy_edges(end, period)
            return series(edges[0] - HOUR, "energy", "last", "counter", edges[-1])
        return (series(end // DAY * DAY - 30 * DAY - HOUR, "energy", "last", "counter")
                + series(end - DAY, "power", "max", "trend"))
