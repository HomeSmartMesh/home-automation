"""Find sustained battery voltage steps in InfluxDB telemetry."""

import argparse
import csv
import io
import json
import logging
import re
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median
from threading import Event, Thread
from types import SimpleNamespace
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener


DAY = 86400
SCAN_INTERVAL = 7 * DAY // 2
LOG = logging.getLogger(__name__)
FRACTION = re.compile(r"\.(\d+)(?=Z$|[+-]\d{2}:\d{2}$)")


def influx_stamp(value):
    # Influx emits variable RFC 3339 fractions. Python 3.10 accepts three or six digits.
    normalized = FRACTION.sub(lambda match: "." + match[1][:6].ljust(6, "0"), value)
    instant = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
    if instant.tzinfo is None:
        raise ValueError("Expected an Influx timestamp with UTC offset")
    return int(instant.timestamp())


def voltage_steps(samples, verified, zone):
    # Use one real report per day to avoid treating bursts as persistence.
    daily = {}
    for stamp, value in sorted(samples):
        daily[stamp // DAY] = stamp, value
    readings = list(daily.values())
    for i in range(5, len(readings) - 2):
        before, after = readings[i - 5:i], readings[i:i + 3]
        if before[-1][0] < after[0][0] - 3 * DAY or after[-1][0] - after[0][0] > 14 * DAY:
            continue
        if before[-1][0] - before[0][0] > 35 * DAY:
            continue
        low = [v for _, v in before]
        high = [v for _, v in after]
        deltas = [b - a for a, b in zip(low, low[1:])]
        noise = max(0.01, median(abs(delta) for delta in deltas))
        rise = min(high) - max(low[-2:])
        if rise + 1e-9 < max(0.15, 5 * noise) or max(high) - min(high) > rise / 2:
            continue
        declining = (median(low[:2]) - median(low[-2:]) >= max(0.035, 2 * noise)
                     and sum(delta < -0.005 for delta in deltas) >= 2
                     and all(delta <= noise + 1e-9 for delta in deltas))
        # Merged Zigbee payloads can repeat cached fields, even during live contact.
        confidence = "high" if verified and declining and rise >= max(0.20, 7 * noise) else "possible"
        yield {"fromAt": before[-1][0], "toAt": after[0][0], "checkedThroughAt": after[-1][0],
               "fromV": round(max(low[-2:]), 3), "toV": round(min(high), 3),
               "confidence": confidence, "zone": zone,
               "telemetry": "device-voltage-report" if verified else "historical-zigbee-cache"}


class BatteryDetection:
    def __init__(self, changes, config, token_path, options):
        self.changes = changes
        self.config = config
        self.token_path = token_path
        self.zone = options.get("zone", "Europe/Berlin")
        self.legacy = options.get("verifiedHistory", [])
        self.done = Event()
        self.thread = Thread(target=self.run, name="battery-detection", daemon=True)

    def start(self):
        if self.config:
            self.thread.start()

    def stop(self):
        self.done.set()
        if self.thread.is_alive():
            self.thread.join()

    def run(self):
        delay = self.initial_delay()
        if delay:
            print(f"Battery history scan resumes in {round(delay)} seconds", flush=True)
        if self.done.wait(delay):
            return
        while not self.done.is_set():
            try:
                summary = self.scan()
                if self.done.is_set():
                    return
                self.changes.mark_scan_complete()
                print("Battery history scan complete: " + json.dumps(summary, sort_keys=True), flush=True)
                delay = SCAN_INTERVAL
            except (OSError, ValueError, TypeError, KeyError) as error:
                LOG.warning("Battery history scan unavailable (%s)", type(error).__name__)
                delay = DAY
            self.done.wait(delay)

    def initial_delay(self):
        last = self.changes.last_scan()
        if last is None:
            return 0
        return min(SCAN_INTERVAL, max(0, last + SCAN_INTERVAL - self.changes.state.clock()))

    def scan(self):
        summary, candidates = self.evaluate()
        for identity, evidence in candidates:
            if self.done.is_set():
                break
            self.changes.detect(identity, evidence)
        return summary

    def evaluate(self):
        now = self.changes.state.clock()
        samples = defaultdict(list)
        rejected = 0
        for row in self.load():
            try:
                source = row["result"]
                name = row["name"]
                stamp = influx_stamp(row["_time"])
                volts = float(row["_value"]) / 1000
            except (ValueError, KeyError, TypeError, OverflowError):
                rejected += 1
                continue
            if not (0 < volts <= 20 and now - 120 * DAY <= stamp <= now):
                rejected += 1
                continue
            if source == "direct":
                identity = ("zigbee", name)
                if identity in self.changes.devices:
                    samples[identity, True].append((stamp, volts))
            elif source == "legacy":
                for alias in self.legacy:
                    if (name == alias["name"] and row["_measurement"] == alias["measurement"]
                            and alias["fromAt"] <= stamp <= alias["toAt"]):
                        samples[("zigbee", alias["id"]), False].append((stamp, volts))
        candidates = [
            (identity, evidence)
            for (identity, verified), points in sorted(samples.items(), key=lambda entry: not entry[0][1])
            for evidence in voltage_steps(points, verified, self.zone)
        ]
        summary = {
            "devices": len({identity for identity, _ in samples}),
            "reports": sum(map(len, samples.values())),
            "maxReportingDays": max((len({stamp // DAY for stamp, _ in points})
                                     for points in samples.values()), default=0),
            "rejectedRows": rejected,
            "highConfidenceMatches": sum(e["confidence"] == "high" for _, e in candidates),
            "possibleMatches": sum(e["confidence"] == "possible" for _, e in candidates),
        }
        return summary, candidates

    def load(self):
        token = self.token_path.read_text(encoding="utf-8").strip()
        bucket = json.dumps(self.config["bucket"])
        base = f'from(bucket: {bucket}) |> range(start: -120d) |> filter(fn: (r) => r.group == "lzig")'
        query = (base + ' |> filter(fn: (r) => r._measurement == "battery_observation" '
                 'and r._field == "voltage") |> yield(name: "direct")')
        if self.legacy:
            aliases = " or ".join(f'(r.name == {json.dumps(a["name"])} and '
                                  f'r._measurement == {json.dumps(a["measurement"])})' for a in self.legacy)
            query += ("\n" + base + ' |> filter(fn: (r) => r._field == "voltage" and (' + aliases
                      + ')) |> window(every: 1d) |> last() |> group(columns: ["name", "_measurement"])'
                      ' |> yield(name: "legacy")')
        url = self.config["url"].rstrip("/") + "/api/v2/query?" + urlencode({"org": self.config["org"]})
        body = {"query": query, "dialect": {"annotations": []}}
        request = Request(url, method="POST", data=json.dumps(body).encode(), headers={
            "Authorization": "Token " + token, "Content-Type": "application/json", "Accept": "application/csv",
        })
        with build_opener(ProxyHandler({})).open(request, timeout=16) as response:
            # Named results can have different schemas and repeated CSV headers.
            columns = []
            for cells in csv.reader(io.TextIOWrapper(response, encoding="utf-8", newline="")):
                if len(cells) < 2:
                    continue
                if cells[1] == "result":
                    columns = cells
                elif columns and len(cells) == len(columns):
                    yield dict(zip(columns, cells))


def main():
    parser = argparse.ArgumentParser(description="Preview a battery history scan without recording changes")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--inventory", type=Path)
    args = parser.parse_args()
    import yaml

    try:
        config = json.loads(args.config.read_text(encoding="utf-8"))
        inventory = args.inventory or args.config.with_name("battery-inventory.yaml")
        if not inventory.is_file():
            inventory = Path(__file__).with_name("battery-inventory.yaml")
        devices = {(item["transport"], item["id"])
                   for item in yaml.safe_load(inventory.read_text(encoding="utf-8"))["devices"]}
        scope = SimpleNamespace(devices=devices, state=SimpleNamespace(clock=time.time))
        detector = BatteryDetection(scope, config["socket_history"],
                                    args.config.with_name("influx-read-token"),
                                    config.get("battery_detection", {}))
        summary, candidates = detector.evaluate()
    except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError) as error:
        parser.exit(1, f"Battery preview unavailable ({type(error).__name__})\n")
    print(json.dumps({**summary, "candidates": [
        {"transport": transport, "deviceId": identifier, **evidence}
        for (transport, identifier), evidence in candidates
    ]}, indent=2))


if __name__ == "__main__":
    main()
