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

- [ ] Pull on silent in `~/raspi`. Never use `git clean -fdx` there: `.env`, `py/influx/.env`, `zigbee2mqtt/backups` and the firmware files exist only on silent. `py/influx/venv` must stay where it is, because two services use it.
- [ ] Then delete what stays behind there because git ignored it: `archive/watchbots/node_modules`, and the log and cache in `py/thread_tags`. The disabled unit `watchbots` can go too.
- [ ] Home Webapp on silent: the service is stopped and disabled, its unit file is still in `~/.config/systemd/user`, and its checkout `~/websites/astro-home-control` takes 160 MB. Its `.env` and logs exist only there. Delete all of it when the owner agrees.
- [ ] Mosquitto: silent reads `/etc/mosquitto/mosquitto.conf`, which differs from our [copy](../../../../mosquitto/mosquitto.conf). Replace the copy.
- [ ] Grafana: the dashboards in use are only in its database. Export them and replace the files in [grafana/provisioning](../../../../grafana/provisioning), which silent does not load. `Last Days nrf` and `SensorTag Compare` belong to retired sensors.
- [ ] The blind, its two buttons and two ESPHome sensors are still in `devices.yaml`, and the first three in `home-api/battery-inventory.yaml`, which running services read. Remove them together with the devices in Zigbee2MQTT.
- [ ] Merge the link fixes in the other repositories.
- [ ] Delete the old branches listed in [implementation.md](implementation.md#old-branches).
