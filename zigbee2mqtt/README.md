# Zigbee2MQTT helpers

This folder contains small helper scripts to back up/restore Zigbee2MQTT state
and to assist with coordinator firmware maintenance.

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

Keep extension source and its test in this folder. Run the tests from the checkout before transferring the reviewed source to Silent.

```bash
node --test zigbee2mqtt/living_valve_telemetry.test.cjs zigbee2mqtt/office_valve_attributes.test.cjs
```

From the Home Automation checkout on Silent, use the Home API runtime Python with Paho MQTT 2. Run the deployment tool against Silent's loopback broker.

```bash
python="$HOME/.local/share/home-automation-api/runtime/.venv/bin/python"
"$python" zigbee2mqtt/deploy_z2m_extension.py install zigbee2mqtt/office_valve_attributes.js
```

The script uses the Zigbee2MQTT MQTT extension manager and verifies the returned extension registry. Running it with the same source is a no-op. Use `install --replace <file>` for a reviewed upgrade, and keep the previous source available for rollback. To unload an extension, run `remove <filename.js>` with the same script. Zigbee2MQTT retains the installed source under `/opt/zigbee2mqtt/data/extension/` and loads it after a restart. No restart is required for install or removal through the extension manager.

The extension named `office_valve_attributes.js` observes the five installed Eurotronic SPZB0001 valves. For each room it publishes an observer heartbeat, latest inbound frame and last unsolicited thermostat report under `lzig/valve-diagnostics/<room-id>/recovery/`. The separate Living Room cadence extension still owns the original Living Room heartbeat, frame and report topics.

The shared extension publishes independently timestamped temperature and setpoints, and publishes unsolicited valve opening on `lzig/valve-diagnostics/<room-id>/heating_demand` with `valuePct`, `observedAtMs`, and `kind: "attributeReport"`. These values appear as valves send the attributes. After updating the extension with `install --replace`, verify the five `recovery/observer` topics, then run `sh home-api/user/update-lighting.sh --refresh`. Verify the recovery status endpoint for each room. Loading the observer does not send valve commands.

For rollback, reinstall the previous extension source with `--replace` and restore the matching Home API runtime and configuration from the refresh backup. Silent's shared Eurotronic target policy and recovery actions depend on this extension. Restore a matching previous API and observer before rolling back both components. Retained diagnostic readings remain visible to subscribers until superseded or removed.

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

These scripts operate on `/opt/zigbee2mqtt/data` if it exists; override via
`Z2M_DATA_DIR=...`.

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
