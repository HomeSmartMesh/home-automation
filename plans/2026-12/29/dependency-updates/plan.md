# Test the dependency updates of December 2026 on silent

Opened 2026-12-29. [Progress](implementation.md)

The security updates that Dependabot asked for are merged and, since 2026-12-30, installed on silent. Only the checks with buttons and the PC are left, in [step 3](#3-pc-control). Before that, the updates were tested in a cloud container with Python 3.10, InfluxDB 2.7.1 and a Mosquitto broker, not with the real devices.

## Is our code ready for the new major versions?

Yes. No code had to be changed.

| Package | Used in | What we call | What the new version breaks | Result |
| --- | --- | --- | --- | --- |
| `urllib3` 1.23 → 2.8 or later | `py/influx`, live on silent | Nothing directly. `influxdb-client` uses it for every write | Needs Python 3.10 and OpenSSL 1.1.1. Older TLS and some old modules are gone | Not affected: silent has Python 3.10.12, and InfluxDB is reached over plain `http://localhost`. Write, query, a rejected write and a stopped database gave the same results and the same kinds of error as before. `influxdb-client` 1.26.0, 1.36.1 and 1.50.0 all work with it |
| `pyarrow` 21.0.0 → 23.0.1, then 26.0.1 on 2026-12-30 | `py/influx/export`, used on silent | Types, schema, `read_csv`, `ParquetWriter`, `ParquetFile`, `sort_by`, `group_by`, `sum` | Python 3.9, the old text-based Parquet encryption methods, `Array.format` | Not used by us. Old and new version wrote identical data and schema from 5000 test rows. 26.0.1 needs Python 3.11, so `export.sh` now uses 3.12. On silent, 21.0.0 and 26.0.1 wrote identical data and schema for `weather` of December |
| `mqtt` 3.0.0 → 4.3.8 | `js/camera_lapse`, `js/telegraf`, `js/window_roll`, all unused | `connect`, `subscribe`, `publish`, the events `connect` and `message` | Node.js before 10. Connection errors no longer stop a program that has no error handler | Calls unchanged. `window_roll` reconnected and reacted the same with both versions after a broker restart. `camera_lapse` saved a picture. For `telegraf` only loading the packages was tested, because it needs a bot token |

`ws`, `duplexify`, `concat-stream`, `help-me` and, in `window_roll`, `bl` also jump a major version. They belong to `mqtt`, and our code doesn't call them.

`requests` is a minor update. The writer only names one of its error classes, and the exporter uses `Session.get`, which worked. `js/pc_control` gets three patch updates below `mqtt` 4.3.7: `ws`, `minimatch` and `brace-expansion`.

## Steps on silent

Do them while the owner is at home, one service at a time. Run them as `wass`.

### 1. Get the code

In `~/raspi`, check `git status` first and keep local changes. Then `git pull --ff-only`.

### 2. Influx writer

Upgrade only the two packages. Don't build the environment again, because the other packages have no fixed version and would change too.

```bash
cd ~/raspi/py/influx
venv/bin/pip freeze > ~/influx-packages-before.txt
venv/bin/pip install 'urllib3>=2.8.0' 'requests>=2.33.0'
venv/bin/pip check
venv/bin/python -m unittest test_telemetry_storage
systemctl --user restart influx_mqtt.service
```

`telemetry-policy.service` uses the same environment. If it is active, restart it too.

- [x] `pip check` reports no conflict that wasn't there before
- [x] Both services stay active, and the log in `~/.local/state/influx-mqtt` has no new errors for 10 minutes
- [x] New points arrive in InfluxDB for a climate sensor (`weather`), a socket (`socket`) and a window contact (`network`)
- [ ] Opening and closing a window arrives too

Rollback: `venv/bin/pip install -r ~/influx-packages-before.txt`, then restart the service.

### 3. PC control

```bash
cd ~/raspi/js/pc_control
cp -a node_modules ~/pc_control-node_modules-before
npm ci
node --test pc_power.test.cjs
systemctl --user restart pc_power.service
```

- [x] The 6 tests pass and the service stays active
- [ ] The PC button switches the PC on
- [ ] The Sonos button switches both sockets on and off
- [ ] The retro button switches the light on, and the light goes up from its dim start
- [ ] A running PC isn't cut off. After it is shut down, its socket switches off by itself

Rollback: put the copy back as `node_modules` and restart the service.

### 4. Parquet export

`export.sh` installs the new versions by itself on its next run. Try it into a separate folder first:

```bash
~/raspi/py/influx/export/export.sh --check
~/raspi/py/influx/export/export.sh --out /tmp/export-test --from "$(date -u +%Y-%m)" --table weather
```

- [x] Both commands finish without an error. The export compares its files with InfluxDB itself

### 5. Close

- [ ] Write the results into [implementation.md](implementation.md), remove the copies made above and the row in [open.md](../../../open.md), and on silent `~/influx-packages-before.txt` and `~/pc_control-node_modules-before`. The note in [AGENTS.md](../../../../AGENTS.md) is already removed

The three unused services were removed on 2027-01-01.

## Not covered

`archive/` had old packages with open alerts. It and the three unused services were removed on 2027-01-01, see the [cleanup](../../../2027-01/01/repository-cleanup/plan.md).
