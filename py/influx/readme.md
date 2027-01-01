# influx 2 mqtt influx_client.py

### Silent user-service collector

Silent runs the collector as `wass` with systemd lingering enabled. Use `user/stage-silent.sh` as `wass` for the initial migration. Pass the reviewed writer file as the sole argument. The script stages the current production writer as an unprivileged rollback and prepares the new writer without starting another MQTT consumer. Both releases use the existing virtual environment, live MQTT and Influx configuration, and existing credential in place. User-service log files are under `~/.local/state/influx-mqtt`.

For the one-time cutover, run as `wass` with administrator access on Silent.

```sh
sudo systemctl disable --now influx_mqtt.service && systemctl --user enable --now influx_mqtt.service
```

Check that the system unit is inactive and disabled, the user unit is active and enabled, and recent sensor points keep arriving in InfluxDB. Verify new Zigbee voltage through the observer and the writer. Use `systemctl --user restart influx_mqtt.service` for routine restarts.

If the new writer fails, switch the `~/.local/share/influx-mqtt/current` symlink to the release referenced by `~/.local/share/influx-mqtt/rollback` and restart the user unit. Keep the system unit disabled so only one collector connects.


## install dependencies

    sudo /usr/bin/python3 -m pip install -r requirements.txt

## init secret
create `.env` file with INFLUXDB_TOKEN created with write access to the bucket defined in config

# delete a measurement
list org id
```bash
influx org list --token=''
```

```bash
influx delete --bucket=mqtt \
  --start='1970-01-01T00:00:00Z' \
  --stop='2023-06-11T20:10:00Z' \
  --predicate='_measurement="state"'\
  --org-id='ID-16-bytes'\
  --token=''
```

```bash
influx delete --bucket mqtt --org hsm --predicate '_measurement="env" AND name="office air"' --start '1970-01-01T00:00:00Z' --stop '2025-01-01T00:00:00Z'
```

# InfluxDB 1

Queries, backup and import for the old database version are in the [history](../../doc/history/influxdb-1.md).
