# Zigbee2MQTT helpers

This folder contains small helper scripts to back up/restore Zigbee2MQTT state
and to assist with coordinator firmware maintenance. It also holds our Zigbee2MQTT
extensions and external converter. [Zigbee data flow](../doc/zigbee-data-flow.md) explains
where each one taps into Zigbee2MQTT and who consumes its output.

Primary entrypoint:

- `./z2m` (a Python CLI with subcommands)

## Python deps (uv)

There is a `pyproject.toml` in this folder for `uv`/pip-based installs.

```bash
cd /home/wass/raspi/zigbee2mqtt

uv sync
```

### Optional extras

- Firmware helpers (installs `cc2538-bsl`): `uv sync --extra firmware` (or `uv sync --all-extras`)

Note: `uv sync` is exact by default. If you install an extra and later run plain `uv sync`, `uv` will uninstall the extra’s packages to match the base dependency set. If you want “sticky” extras, use `uv sync --inexact` or always include the extra.

Quick prereq check:

```bash
cd /home/wass/raspi/zigbee2mqtt
./z2m check
```

## Thermostat extensions on Silent

Keep extension and converter source and their tests in this folder. Run the tests from the checkout before deploying.

```bash
node --test zigbee2mqtt/*.test.cjs
```

Silent's Zigbee2MQTT is patched so that MQTT clients cannot install, replace or remove extension or converter code ([Zigbee data flow](../doc/zigbee-data-flow.md#what-we-customise-in-zigbee2mqtt)). Zigbee2MQTT loads only the files in its data folders, so deploy by copying the reviewed file from the `~/raspi` checkout and restarting the bridge:

```bash
cd ~/raspi && git pull --ff-only
data="$HOME/.local/share/zigbee2mqtt-staging/2.14.4/live-data"
backup="$HOME/.cache/z2m-deploy/$(date +%Y%m%d-%H%M%S)"; mkdir -p "$backup"
cp -p "$data/external_extensions/office_valve_attributes.js" "$backup/"
install -m 0600 zigbee2mqtt/office_valve_attributes.js "$data/external_extensions/"
mosquitto_pub -h localhost -t lzig/bridge/request/restart -n
```

External converters go to `$data/external_converters/` the same way. After the restart, check the journal for `Loaded external extension '<file>'` or `Loaded external converter '<file>'`, and `lzig/bridge/state` for `online`. The restart interrupts Zigbee for about 12 s. Extensions are constructed with Zigbee2MQTT 2.x arguments: `(zigbee, mqtt, state, publishEntityState, eventBus, enableDisableExtension, restartCallback, addExtension, settings, logger)`.

The extension named `office_valve_attributes.js` observes the five installed radiator valves: four Eurotronic SPZB0001 and the Shelly BLU TRV in the Living Room. For each room it publishes an observer heartbeat, latest inbound frame and last unsolicited thermostat report under `lzig/valve-diagnostics/<room-id>/recovery/`.

The Shelly valve polls the coordinator every 20 s, and the coordinator drops a queued frame after about 3 s, so a single command usually misses it. `shelly_valve_delivery.js` repeats each `system_mode` or `occupied_heating_setpoint` command, and each read of them, until the valve confirms or 2 minutes pass. Repeated reads go straight to the valve, so misses stay out of the Zigbee2MQTT error log. The sender's own first read can still log one error, and a valve that stays silent for 2 minutes logs one warning. Measured on 2026-12-18, the valve acted within 6 to 17 s. Publish a command once and let the extension deliver it. The valve has no window function over Zigbee, so Heat Cut closes it with `system_mode: off` and resumes it with `heat`. The valve keeps its target while off. After each confirmed mode change the extension makes the display blink for 5 s, so a person at the window sees that heating paused or resumed. It tries for 30 s, then drops the blink.

The shared extension publishes independently timestamped temperature and setpoints, and publishes unsolicited valve opening on `lzig/valve-diagnostics/<room-id>/heating_demand` with `valuePct`, `observedAtMs`, and `kind: "attributeReport"`. These values appear as valves send the attributes. After deploying the extension, verify the five `recovery/observer` topics, then run `sh home-api/user/update-lighting.sh --refresh`. Verify the recovery status endpoint for each room. Loading the observer does not send valve commands.

For rollback, copy the previous extension source back from the backup folder, restart the bridge, and restore the matching Home API runtime and configuration from the refresh backup. Silent's shared Eurotronic target policy and recovery actions depend on this extension. Restore a matching previous API and observer before rolling back both components. Retained diagnostic readings remain visible to subscribers until superseded or removed.

## Quick checks (what firmware is running?)

From the server:

```bash
journalctl -u zigbee2mqtt --no-pager | rg "Coordinator firmware version" | tail -n 5
```

Example log line looks like:

- `Coordinator firmware version: ... "type":"zStack3x0" ... "revision":20201026 ...`

## Chip/variant check (CC2652R vs CC2652P)

Zigbee2MQTT logs typically won’t distinguish CC2652R vs CC2652P. If you install
`cc2538-bsl`, you can query info (stick must be in bootloader mode and Z2M must
be stopped):

```bash
sudo systemctl stop zigbee2mqtt
python3 -m cc2538_bsl.cc2538_bsl -p /dev/ttyUSB0 -i
sudo systemctl start zigbee2mqtt
```

## Backups

Examples:

- `./z2m db backup`
- `./z2m coordinator backup`

Backups are written under `./backups/` by default.

These scripts operate on the data folder of the running service, read from its
`ZIGBEE2MQTT_DATA` environment (on Silent `~/.local/share/zigbee2mqtt-staging/2.14.4/live-data`).
Without one they fall back to `/opt/zigbee2mqtt/data`, which on Silent holds the frozen
pre-migration state. Override via `Z2M_DATA_DIR=...`.

## Restores

Examples:

- `./z2m db restore ./backups/database.db.YYYYMMDD-HHMMSS`
- `./z2m coordinator restore ./backups/coordinator-*/coordinator_backup.json`

## Firmware

Examples:

- `./z2m firmware backup`
- `./z2m firmware probe` (non-destructive bootloader probe + chip info)
- `./z2m firmware flash` (defaults to `./firmware/coordinator.hex`)
- `./z2m firmware flash ./path/to/firmware.hex`
- `./z2m firmware restore` (alias; same defaults as `flash`)

If you get a sync timeout, the stick is usually not in bootloader mode. Some USB dongles can be switched into bootloader automatically via RTS/DTR:

- `./z2m firmware backup --bootloader-sonoff-usb`
- `./z2m firmware flash firmware.hex --bootloader-sonoff-usb`

By default, `./z2m firmware flash` uses a partial erase (`cc2538-bsl -W`) to avoid wiping the coordinator’s network state. If you want a totally clean slate (and you have a backup), add `--mass-erase`.

If you're iterating/debugging, you may prefer to stop the service once and prevent the helper from repeatedly stopping/starting it:

```bash
sudo systemctl stop zigbee2mqtt
./z2m firmware backup --no-stop --bootloader-sonoff-usb
sudo systemctl start zigbee2mqtt
```

For firmware upgrades, do:

1. `./z2m coordinator backup`
2. `./z2m firmware flash <new_firmware.hex>`
3. `./z2m coordinator restore <coordinator_backup.json>`
