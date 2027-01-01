# Clean up this repository

Opened 2027-01-01. [Progress](implementation.md) · [All removed and moved files](files.md)

Most of the repository was code that no longer ran. 486 of 731 files were removed, 27.3 of 29.4 MB. What they taught us is in [doc/history](../../../../doc/history/README.md).

## Decisions of the owner, 2027-01-01

- Old code becomes history pages, easy to build again, instead of dead code.
- All pictures go to Google Drive, none is only dropped. Originals such as diagram sources, 3D models and notebooks go there too.
- The bedroom blind is no longer in use: history page only, no code.
- All ESPHome sensors are gone: history page only.
- The Home Webapp was retired the same day and becomes a history page too.
- Git history is not rewritten, so links to old commits keep working. The size of a clone stays about the same.

## How each folder was judged

- **Runs on silent:** checked there on 2027-01-01 by service files, processes, containers, timers and schedules, without root access. Nothing that was removed is in use.
- **Needed by something that stays:** searched in this repository.
- **Linked from elsewhere:** searched in electro-context, home-console and both websites.

## Left to do

- [x] Pull on silent in `~/raspi`, and check the services.
- [x] Home Webapp on silent: settings and logs saved to Google Drive, then the checkout and the unit file deleted.
- [x] Take out of `~/raspi` on silent what stayed there because git ignored it: old packages, a Python cache and a log of 2023.
- [ ] Delete them for good with `sudo`, because a part belongs to root: `~/raspi-leftovers-2027-01-01`, 8.5 MB. Never use `git clean -fdx` in `~/raspi`: `.env`, `py/influx/.env`, `zigbee2mqtt/backups` and the firmware files exist only on silent, and two services use `py/influx/venv`.
- [ ] Remove the disabled system unit `watchbots`, whose folder is gone. It needs `sudo`.
- [ ] Mosquitto: silent reads `/etc/mosquitto/mosquitto.conf`, which differs from our [copy](../../../../mosquitto/mosquitto.conf). Replace the copy.
- [ ] Grafana: the dashboards in use are only in its database. Export them and replace the files in [grafana/provisioning](../../../../grafana/provisioning), which silent does not load. `Last Days nrf` and `SensorTag Compare` belong to retired sensors.
- [ ] The blind, its two buttons and two ESPHome sensors are still in `devices.yaml`, and the first three in `home-api/battery-inventory.yaml`, which running services read. Remove them together with the devices in Zigbee2MQTT.
- [x] Merge the link fixes in the other repositories.
- [ ] Delete the old branches listed in [implementation.md](implementation.md#old-branches).
