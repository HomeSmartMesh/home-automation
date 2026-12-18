"""Compare the types stored in InfluxDB with influx_fields in devices.yaml, and repair differences.

Without --apply this only reads: it prints every stored field whose type differs, and saves each affected
measurement and week as line protocol in --backup. With --apply it also deletes that measurement for that
week, writes it back with the configured types and compares every value. InfluxDB only forgets a type when
the measurement leaves the shard, so stop the collector first:

    systemctl --user stop influx_mqtt.service

To undo a week, delete the measurement for that week again and write the backup file.
"""
import argparse
import csv
import io
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from field_types import FieldTypes

WEEK = timedelta(days=7)
MONDAY = datetime(2020, 1, 6, tzinfo=timezone.utc)
KINDS = {"double": "float", "boolean": "bool", "string": "string"}
PARSE = {"double": float, "long": int, "boolean": lambda text: text == "true", "string": str}


class Influx:
    def __init__(self, url, org, bucket, token):
        self.url, self.org, self.bucket, self.token = url.rstrip("/"), org, bucket, token

    def call(self, route, body, content="application/json", **query):
        address = f"{self.url}/api/v2/{route}?" + urlencode({"org": self.org, **query})
        return urlopen(Request(address, body, {"Authorization": "Token " + self.token, "Content-Type": content,
                                               "Accept": "application/csv"}, method="POST"), timeout=300)

    def rows(self, start, pipeline):
        """Yield (type of _value, record). Flux repeats its header for each schema."""
        flux = (f"from(bucket: {json.dumps(self.bucket)}) |> range(start: {iso(start)}, stop: {iso(start + WEEK)})"
                + pipeline)
        body = json.dumps({"query": flux, "dialect": {"annotations": ["datatype"]}}).encode()
        types, header = [], None
        for row in csv.reader(io.TextIOWrapper(self.call("query", body), encoding="utf-8", newline="")):
            if not row:
                continue
            if row[0] == "#datatype":
                types, header = row, None
            elif header is None:
                header = row
                if "error" in header:
                    raise RuntimeError("Flux query failed")
            else:
                yield types[header.index("_value")], dict(zip(header, row))

    def types(self, week):
        return {(row["_measurement"], row["_field"]): kind for kind, row in self.rows(
            week, ' |> group(columns: ["_measurement", "_field"]) |> first()')}

    def points(self, week, measurement):
        points = {}
        for kind, row in self.rows(week, f" |> filter(fn: (r) => r._measurement == {json.dumps(measurement)})"):
            tags = tuple(sorted((key, value) for key, value in row.items() if value and key not in (
                "", "result", "table", "_start", "_stop", "_time", "_value", "_field", "_measurement")))
            points.setdefault((measurement, tags, nanoseconds(row["_time"])), {})[row["_field"]] = PARSE[kind](
                row["_value"])
        return points

    def write(self, points):
        lines = [line(*key, fields) for key, fields in points.items()]
        for first in range(0, len(lines), 5000):
            self.call("write", "\n".join(lines[first:first + 5000]).encode(), "text/plain; charset=utf-8",
                      bucket=self.bucket, precision="ns").close()

    def delete(self, week, measurement):
        self.call("delete", json.dumps({"start": iso(week), "stop": iso(week + WEEK),
                                        "predicate": f'_measurement="{measurement}"'}).encode(),
                  bucket=self.bucket).close()


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def nanoseconds(text):
    whole, _, fraction = text.rstrip("Z").partition(".")
    seconds = datetime.fromisoformat(whole + "+00:00").timestamp()
    return int(seconds) * 10**9 + int(fraction.ljust(9, "0") or 0)


def line(measurement, tags, stamp, fields):
    def escape(text):
        for character in "\\, =":
            text = text.replace(character, "\\" + character)
        return text

    def literal(value):
        if type(value) is bool:
            return str(value).lower()
        if type(value) is int:
            return f"{value}i"
        if type(value) is str:
            return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
        return repr(value)

    labels = "".join(f",{escape(key)}={escape(value)}" for key, value in tags)
    return f"{measurement}{labels} " + ",".join(f"{escape(k)}={literal(v)}" for k, v in fields.items()) + f" {stamp}"


def main():
    import yaml
    from dotenv import load_dotenv

    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://127.0.0.1:8086")
    parser.add_argument("--org", default="hsm")
    parser.add_argument("--bucket", default="mqtt")
    parser.add_argument("--weeks", type=int, default=8, help="How far back to look, including this week.")
    parser.add_argument("--backup", type=Path, required=True)
    parser.add_argument("--env", type=Path, default=here / ".env", help="File with INFLUXDB_TOKEN.")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    load_dotenv(args.env)
    influx = Influx(args.url, args.org, args.bucket, os.environ["INFLUXDB_TOKEN"])
    table = FieldTypes(yaml.safe_load((here / "../../devices.yaml").read_text(encoding="utf-8"))["influx_fields"])
    args.backup.mkdir(parents=True, exist_ok=True, mode=0o700)

    current = MONDAY + (datetime.now(timezone.utc) - MONDAY) // WEEK * WEEK
    wrong = 0
    for week in (current - WEEK * back for back in range(args.weeks)):
        affected = {}
        for (measurement, field), kind in influx.types(week).items():
            if table.types.get(field) != KINDS.get(kind, kind):
                affected.setdefault(measurement, []).append(f"{field} is {kind}, expected {table.types.get(field)}")
        for measurement, reasons in sorted(affected.items()):
            wrong += 1
            print(f"{week.date()} {measurement}: " + "; ".join(sorted(reasons)))
            before = influx.points(week, measurement)
            saved = args.backup / f"{measurement}-{week.date()}.lp"
            with saved.open("x", encoding="utf-8") as output:
                output.writelines(line(*key, fields) + "\n" for key, fields in before.items())
            print(f"  {len(before)} points saved in {saved}")
            if not args.apply:
                continue
            converted = {key: table.apply(fields) for key, fields in before.items()}
            if any(len(converted[key]) != len(fields) for key, fields in before.items()):
                raise SystemExit("  Stopped before deleting: a field has no configured type")
            influx.delete(week, measurement)
            influx.write(converted)
            if influx.points(week, measurement) != converted:
                raise SystemExit(f"  Mismatch after writing. Restore from {saved}")
            bad = [field for (name, field), kind in influx.types(week).items()
                   if name == measurement and table.types[field] != KINDS.get(kind)]
            if bad:
                raise SystemExit(f"  Types unchanged for {bad}. Restore from {saved}")
            print(f"  {len(converted)} points rewritten and compared")
    print(f"{wrong} measurement weeks differ from devices.yaml")
    return 1 if wrong and not args.apply else 0


if __name__ == "__main__":
    sys.exit(main())
