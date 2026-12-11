# Stable radio names on Silent

Silent uses two USB radios. `99-silent-radios.rules` binds the Sonoff Zigbee coordinator to `/dev/silent-zigbee` and the Nordic nRF52 Thread co-processor to `/dev/silent-thread` by their verified USB serials and interfaces. The rules preserve normal device permissions. If a radio is replaced, verify the replacement's identity and update both the rule and the installer's expected `/dev/serial/by-id/` link together.

Run the preflight from the Raspi checkout with both radios attached.

```sh
python3 ~/raspi/matter/silent-otbr/install-radios.py --check
```

Install from an interactive `sudo` session on Silent.

```sh
sudo python3 ~/raspi/matter/silent-otbr/install-radios.py
```

The installer backs up changed files under `/var/backups/silent-radios-*`, loads and verifies the two aliases, then updates the Zigbee2MQTT serial port and the serial portion of the OTBR Spinel URL. It adds a systemd start condition for the Thread radio and leaves both running services active. The new paths take effect at the next service start. If OTBR was skipped at startup because the adapter was missing, reconnect it and start `otbr-agent.service` explicitly. The existing Thread dataset, firmware, backbone and TREL settings stay in place.

For commissioning, restart each radio service individually when its brief outage is acceptable. For Thread, check `sudo ot-ctl state` and a new Bathroom MQTT reading on `thread_tags/thingy02/env`. For Zigbee, check that Zigbee2MQTT opens the coordinator and receives live device reports. The installer restores its file changes if it fails. For a later rollback, restore any previous files from the printed backup directory and remove newly created files that have no backup. Reload the udev rules and systemd configuration before restarting services.

## Initial failure

On 2026-12-09 the Thread agent restarted against the absent `/dev/ttyACM0`. The only enumerated USB serial adapter belonged to the active Zigbee coordinator. The Thread web UI is a separate service. Its HTTP response alone does not establish radio health.

## Bathroom Thread recovery on December 10

Silent still had the Sonoff Zigbee coordinator on `/dev/ttyUSB0`. The Thread adapter was missing, so `otbr-agent.service` kept restarting against its configured `/dev/ttyACM0`. The Thread tag bridge was still listening on UDP 4141. The Home API had no temperature or humidity for Bathroom's `thread_tags/thingy02/env` feed.

After the user reconnected the Nordic nRF52, it appeared as the Nordic Thread Co-Processor (1915:0000) on `/dev/ttyACM0`. OTBR returned to leader and `wpan0` came back. A USB power cycle of the Bathroom Thingy restored its reports. At 20:13:54 CET the app feed received 22.7 ?C and 56.2% relative humidity. Subsequent reports continued. Both role aliases and their service settings were verified after the installer ran.

## Manual diagnosis and replacement

Use `lsusb`, `lsusb -t`, `/dev/serial/by-id/`, `/dev/serial/by-path/` and `udevadm info --query=property --name <tty>` to identify the radio. Keep the working Sonoff connected while checking the Thread adapter. A USB device that appears without a tty needs its cable, interface or firmware checked before use as a serial RCP.

The optional `radio-udev.py` helper can preview replacement Thread rules from a verified `--thread-device <tty>`. If a replacement has no unique serial, `--thread-by-path` selects its known physical port. Review the output and update the installer's expected source link to match that identity before deploying. Preserve the existing Thread dataset and confirm both aliases resolve to distinct radios.
