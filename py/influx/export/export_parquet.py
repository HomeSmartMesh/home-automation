"""Export the sensor history of InfluxDB to Parquet, one file per table and month.

schema.yaml decides which tables and columns are written and with which type. The export stops
if InfluxDB has a table or column that schema.yaml does not list, so nothing is left out unseen.
The number of values per device and column and the sum of every column are compared between InfluxDB and each file.
"""
import argparse
import csv
import datetime as dt
import io
import json
import math
import os
import sys
import time
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import requests
import yaml

HERE = Path(__file__).resolve().parent
TYPES = {
    "timestamp": pa.timestamp("ns", tz="UTC"),
    "float": pa.float64(),
    "bool": pa.bool_(),
    "string": pa.string(),
}
INFLUX_TYPES = {"float": "float", "boolean": "bool", "string": "string"}


def load_schema(path):
    schema = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    for name, table in schema["tables"].items():
        columns = table["columns"]
        names = [column["name"] for column in columns]
        if len(names) != len(set(names)):
            raise SystemExit(f"{name}: a column is listed twice")
        for column in columns:
            if column["type"] not in TYPES or column["role"] not in ("time", "tag", "field"):
                raise SystemExit(f"{name}.{column['name']}: unknown type or role")
        if [column["name"] for column in columns if column["role"] == "time"] != ["time"]:
            raise SystemExit(f"{name}: needs exactly one time column named time")
    return schema


def arrow_schema(name, table, version):
    fields = []
    for column in table["columns"]:
        details = {key: str(column[key]) for key in ("role", "unit", "description") if key in column}
        fields.append(pa.field(column["name"], TYPES[column["type"]], column["role"] != "time", details))
    return pa.schema(fields, {"table": name, "schema_version": str(version)})


class Influx:
    def __init__(self, url, database, token):
        self.url, self.database = url, database
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Token {token}"

    def query(self, text, accept="application/csv"):
        for attempt in range(4):
            try:
                reply = self.session.get(f"{self.url}/query", timeout=300, headers={"Accept": accept},
                                         params={"db": self.database, "epoch": "ns", "q": text})
                reply.raise_for_status()
                # Influx reports some query errors with status 200.
                if accept == "application/json":
                    failed = "error" in reply.json()["results"][0]
                else:
                    failed = reply.content.startswith((b"error", b"{"))
                if failed:
                    raise RuntimeError(reply.text[:300])
                return reply.content
            except (requests.ConnectionError, requests.Timeout):
                if attempt == 3:
                    raise
                time.sleep(5 * 2 ** attempt)

    def rows(self, text):
        return list(csv.DictReader(io.StringIO(self.query(text).decode("utf-8"))))


def check_against_influx(influx, schema):
    found = {}
    for row in influx.rows("SHOW FIELD KEYS"):
        found.setdefault(row["name"], set()).add((row["fieldKey"], "field", INFLUX_TYPES.get(row["fieldType"], row["fieldType"])))
    for row in influx.rows("SHOW TAG KEYS"):
        found.setdefault(row["name"], set()).add((row["tagKey"], "tag", "string"))
    listed = {}
    for table in schema["tables"].values():
        listed[table["measurement"]] = {(column["name"], column["role"], column["type"])
                                        for column in table["columns"] if column["role"] != "time"}
    problems = []
    for measurement, columns in found.items():
        for column in sorted(columns - listed.get(measurement, set())):
            problems.append(f"{measurement}: {column} is in InfluxDB but not in the schema")
    return problems


def quote(name):
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def span(start, end):
    return f"time >= '{start:%Y-%m-%dT%H:%M:%SZ}' AND time < '{end:%Y-%m-%dT%H:%M:%SZ}'"


def counts(influx, measurement, columns, start, end):
    """Number of values of every field, for each combination of tags."""
    fields = [column["name"] for column in columns if column["role"] == "field"]
    tags = [column["name"] for column in columns if column["role"] == "tag"]
    chosen = ", ".join(f"count({quote(name)}) AS {quote(name)}" for name in fields)
    text = f"SELECT {chosen} FROM {quote(measurement)} WHERE {span(start, end)} GROUP BY *"
    result = {}
    for series in json.loads(influx.query(text, "application/json"))["results"][0].get("series", []):
        found = series.get("tags", {})
        row = dict(zip(series["columns"], series["values"][0]))
        for name in fields:
            if row[name]:
                result[(*(found.get(tag) or None for tag in tags), name)] = row[name]
    return result


def sums(influx, measurement, columns, start, end):
    fields = [column["name"] for column in columns if column["role"] == "field" and column["type"] == "float"]
    if not fields:
        return {}
    chosen = ", ".join(f"sum({quote(name)}) AS {quote(name)}" for name in fields)
    rows = influx.rows(f"SELECT {chosen} FROM {quote(measurement)} WHERE {span(start, end)}")
    return {name: float(rows[0][name] or 0) if rows else 0.0 for name in fields}


def read_rows(influx, measurement, columns, start, end, target):
    # Influx puts the table name into a CSV column called name, which would hide a tag of that name.
    # Every column is therefore read under a prefixed name.
    chosen = ", ".join(f"{quote(column['name'])} AS {quote('c_' + column['name'])}"
                       for column in columns if column["role"] != "time")
    body = influx.query(f"SELECT {chosen} FROM {quote(measurement)} WHERE {span(start, end)}")
    if not body.strip():
        return target.empty_table()
    names = ["time" if field.name == "time" else "c_" + field.name for field in target]
    header = body.split(b"\n", 1)[0].decode("utf-8").strip().split(",")
    if any(header.count(name) != 1 for name in names):
        raise RuntimeError(f"{measurement}: unexpected columns {header}")
    types = dict(zip(names, (field.type for field in target)))
    types["time"] = pa.int64()
    table = pacsv.read_csv(io.BytesIO(body), convert_options=pacsv.ConvertOptions(
        column_types=types, include_columns=names, strings_can_be_null=True,
        null_values=[""], true_values=["true"], false_values=["false"]),
        parse_options=pacsv.ParseOptions(newlines_in_values=True))
    table = table.rename_columns([field.name for field in target])
    time_index = target.get_field_index("time")
    stamps = table.column(time_index).cast(pa.timestamp("ns")).cast(TYPES["timestamp"])
    table = table.set_column(time_index, target.field("time"), stamps)
    return table.cast(target)


def months(first, end):
    current = first.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    while current < end:
        following = (current + dt.timedelta(days=32)).replace(day=1)
        yield current, following
        current = following


def export_month(influx, name, table, version, start, end, path, step):
    columns = table["columns"]
    expected = counts(influx, table["measurement"], columns, start, end)
    if not expected:
        return None
    target = arrow_schema(name, table, version)
    order = [(column["name"], "ascending") for column in columns if column["role"] == "tag"] + [("time", "ascending")]
    expected_sums = sums(influx, table["measurement"], columns, start, end)
    fields = [column["name"] for column in columns if column["role"] == "field"]
    tags = [column["name"] for column in columns if column["role"] == "tag"]
    written = {}
    written_sums = dict.fromkeys(expected_sums, 0.0)
    total = 0
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".partial")
    with pq.ParquetWriter(partial, target, compression="zstd", compression_level=9) as writer:
        begin = start
        while begin < end:
            stop = min(begin + step, end)
            data = read_rows(influx, table["measurement"], columns, begin, stop, target)
            if data.num_rows:
                writer.write_table(data.sort_by(order))
                total += data.num_rows
            begin = stop
    # Count from the finished file, not from memory.
    saved = pq.ParquetFile(partial)
    for group in range(saved.num_row_groups):
        content = saved.read_row_group(group, columns=tags + fields)
        for row in content.group_by(tags).aggregate([(field, "count") for field in fields]).to_pylist():
            for field in fields:
                if row[field + "_count"]:
                    key = (*(row[tag] for tag in tags), field)
                    written[key] = written.get(key, 0) + row[field + "_count"]
        for field in expected_sums:
            written_sums[field] += pc.sum(content.column(field)).as_py() or 0.0
    if written != expected or saved.metadata.num_rows != total:
        different = {key: (expected.get(key), written.get(key)) for key in expected.keys() | written.keys()
                     if expected.get(key) != written.get(key)}
        raise RuntimeError(f"{path.name}: InfluxDB and file differ (expected, written): {str(different)[:500]}")
    for field, value in expected_sums.items():
        if not math.isclose(value, written_sums[field], rel_tol=1e-6, abs_tol=1e-3):
            raise RuntimeError(f"{path.name}: sum of {field} is {value} in InfluxDB, {written_sums[field]} in the file")
    os.replace(partial, path)
    return {"rows": total, "values": sum(expected.values()), "bytes": path.stat().st_size}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", default=HERE / "schema.yaml", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:8086")
    parser.add_argument("--from", dest="first", help="first month, YYYY-MM. Default: start in schema.yaml")
    parser.add_argument("--to", dest="last", help="last month, YYYY-MM. Default: the current month")
    parser.add_argument("--table", action="append", help="only this table, can be repeated")
    parser.add_argument("--force", action="store_true", help="write months again that are already complete")
    parser.add_argument("--check", action="store_true", help="only compare schema.yaml with InfluxDB")
    options = parser.parse_args()

    schema = load_schema(options.schema)
    token = os.environ.get("INFLUXDB_TOKEN")
    if not token:
        raise SystemExit("INFLUXDB_TOKEN is not set")
    influx = Influx(options.url, schema["database"], token)
    problems = check_against_influx(influx, schema)
    if problems:
        raise SystemExit("\n".join(problems))
    print("schema.yaml covers every table and column of InfluxDB")
    if options.check:
        return

    utc = dt.timezone.utc
    # The last few seconds may still be written by the collector.
    now = dt.datetime.now(utc).replace(microsecond=0) - dt.timedelta(minutes=2)
    first = dt.datetime.strptime(options.first or str(schema["start"]), "%Y-%m").replace(tzinfo=utc)
    last = dt.datetime.strptime(options.last, "%Y-%m").replace(tzinfo=utc) if options.last else now
    options.out.mkdir(parents=True, exist_ok=True)
    (options.out / "schema.yaml").write_bytes(options.schema.read_bytes())
    listing = options.out / "manifest.json"
    manifest = json.loads(listing.read_text()) if listing.exists() else {}
    names = options.table or list(schema["tables"])
    for start, following in months(first, min(now, last + dt.timedelta(days=1))):
        end = min(following, now)
        for name in names:
            table = schema["tables"][name]
            key = f"{name}/{name}_{start:%Y-%m}.parquet"
            done = manifest.get(key)
            if done and done["complete"] and not options.force and (options.out / key).exists():
                continue
            begun = time.monotonic()
            step = dt.timedelta(hours=table.get("read_hours", 24 * 31))
            result = export_month(influx, name, table, schema["version"], start, end, options.out / key, step)
            if result is None:
                continue
            manifest[key] = {**result, "complete": end == following, "until": f"{end:%Y-%m-%dT%H:%M:%SZ}",
                             "schema_version": schema["version"]}
            pending = listing.with_suffix(".partial")
            pending.write_text(json.dumps(dict(sorted(manifest.items())), indent=1) + "\n")
            os.replace(pending, listing)
            print(f"{key} {result['rows']} rows {result['bytes'] / 1e6:.2f} MB {time.monotonic() - begun:.0f} s", flush=True)
    print(f"done: {len(manifest)} files, {sum(item['bytes'] for item in manifest.values()) / 1e6:.0f} MB,"
          f" {sum(item['rows'] for item in manifest.values())} rows")


if __name__ == "__main__":
    sys.exit(main())
