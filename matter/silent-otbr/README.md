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
