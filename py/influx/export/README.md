# Sensor history as Parquet

Exports the `mqtt` bucket of InfluxDB on silent to Parquet, one file per table and month. The files can be read with Python, DuckDB and most data tools.

```bash
~/raspi/py/influx/export/export.sh
```

The result is in `~/backups/sensor-history` on silent:

| File | Content |
| --- | --- |
| `<table>/<table>_YYYY-MM.parquet` | One month in UTC, compressed with zstd. Rows are sorted by device and time within each block |
| `schema.yaml` | Copy of the schema the files were written with |
| `manifest.json` | Rows, values and size of each file, and whether its month was complete |

A month that was complete is skipped on the next run. The current month is written again each time. A run that stops can be started again and continues.

## Schema

[schema.yaml](schema.yaml) lists every table and every column with name, type, role, unit and description. The exporter reads it and writes exactly those columns. If InfluxDB has a table or column that is missing there, the export stops and names it. Add it to the file, raise `version`, and run again with `--force` if older months need it. `export.sh --check` only compares the schema with InfluxDB.

`network` and `weather` hold different kinds of devices in one table, so many of their columns are empty for a given device. `socket.energy` has two units, see its description.

## Checks

For each file the number of values in every column, separately for each device, and the sum of every numeric column are read from InfluxDB and compared with the finished file. The export stops if they differ.

## Reading

```python
import pyarrow.dataset as ds
table = ds.dataset("sensor-history/weather", format="parquet").to_table(columns=["time", "name", "temperature"])
```

The files cannot be loaded into InfluxDB without an import script. For a move to another machine, see the [backup plan](../../../plans/2026-12/27/silent-backup/plan.md).
