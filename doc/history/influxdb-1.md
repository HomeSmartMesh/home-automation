# InfluxDB 1 tools

2019 to 2025. Silent runs InfluxDB 2.7, where the backup commands here don't work. Today's [writer](../../py/influx/readme.md) and [Parquet export](../../py/influx/export/README.md) replace them. The commands help when an old backup has to be read, with InfluxDB 1 installed.

```bash
# backup and restore
influxd backup -database mqtt -since 2017-12-01T00:00:00Z <folder>
influxd restore -db mqtt <folder>
# an offline backup of the old format, then give the files back to the service
sudo influxd restore -metadir /var/lib/influxdb/meta <folder>
sudo influxd restore -db nrf_mesh -newdb nrf_mesh -datadir /var/lib/influxdb/data <folder>
sudo chown -R influxdb:influxdb /var/lib/influxdb

# export one value as CSV
influx -database mqtt -format csv -execute 'SELECT "voltage" FROM "kitchen tag" WHERE time > now() - 1h'

# copy a measurement to another database, or delete it
influx -execute 'SELECT * INTO mqtt.."Kitchen tag" FROM nrf_mesh.."Kitchen tag"'
influx -database mqtt -execute 'DROP MEASUREMENT "Kitchen tag"'
```

- In a `WHERE`, times need single quotes, such as `'2020-06-14T12:01:00.000Z'`, or a number in nanoseconds. Double quotes give an error.
- A field with a wrong type is only freed by `DROP SERIES FROM "<measurement>"`. `DELETE` keeps the type.
- More query examples are in the [old readme](https://github.com/HomeSmartMesh/home-automation/blob/e276979/py/influx/readme.md#influxdb).
- In InfluxDB 1 each device was its own measurement. Now the device name is a tag.

Code: [`py/influx`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/py/influx). The old files are in the [list of removed files](../../plans/2027-01/01/repository-cleanup/files.md).

## Energy notebooks, 2022

Jupyter notebooks summed the energy of Shelly and Tuya sockets by day and month. The counters start at zero after a power cut, so add the last value before each drop to everything after it. Shelly counts in watt-minutes, so divide by 60 for watt-hours.

The notebooks with their results are in [Google Drive](README.md#pictures-and-originals). Code: [`py/energy`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/py/energy)
