"""Summarize one thermostat's received Zigbee frames from a Zigbee2MQTT log run."""

import argparse
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path


FRAME = re.compile(
    r"^\[(?P<timestamp>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\].*? "
    r"Received Zigbee message from '(?P<device>.+?)', type '(?P<kind>[^']+)', "
    r"cluster '(?P<cluster>[^']+)', data '(?P<payload>.*)' from endpoint (?P<endpoint>\d+)\b"
)
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def summarize(files, device):
    observed_through = None
    last_frame = None
    reports = []
    fields = Counter()
    for path in files:
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                match = FRAME.match(ANSI.sub("", line))
                if match is None:
                    continue
                stamp = datetime.fromisoformat(match["timestamp"])
                observed_through = max(observed_through or stamp, stamp)
                if match["device"] != device:
                    continue
                last_frame = max(last_frame or stamp, stamp)
                if (match["kind"], match["cluster"], match["endpoint"]) != (
                    "attributeReport", "hvacThermostat", "1",
                ):
                    continue
                try:
                    payload = json.loads(match["payload"])
                except ValueError:
                    continue
                if isinstance(payload, dict) and payload:
                    reports.append(stamp)
                    fields.update(payload.keys())

    reports.sort()
    gaps = ((later - earlier).total_seconds() for earlier, later in zip(reports, reports[1:]))
    return {
        "device": device,
        "observedThroughLocal": observed_through,
        "lastFrameLocal": last_frame,
        "firstThermostatReportLocal": reports[0] if reports else None,
        "lastThermostatReportLocal": reports[-1] if reports else None,
        "thermostatReportCount": len(reports),
        "thermostatAttributes": dict(fields),
        "maxObservedReportGapSeconds": max(gaps, default=None),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True, help="Exact Zigbee2MQTT friendly name")
    parser.add_argument("--log-dir", type=Path, required=True, help="A single run directory under data/log")
    args = parser.parse_args()
    files = sorted(args.log_dir.glob("log*.log"))
    if not files:
        parser.error(f"No Zigbee2MQTT log files in {args.log_dir}")
    try:
        snapshot = summarize(files, args.device)
    except OSError as exc:
        parser.error(str(exc))
    print(json.dumps(snapshot, default=lambda stamp: stamp.isoformat(timespec="seconds"), indent=2))


if __name__ == "__main__":
    main()
