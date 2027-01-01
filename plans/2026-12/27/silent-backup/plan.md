# Back up silent and prepare a move to another machine

Opened 2026-12-27. Progress is in [implementation.md](implementation.md).

If silent's disk fails today, the code comes back from GitHub, but the sensor history, the Zigbee network state and the private keys do not. No scheduled backup was found among the timers, the cron folders and the user's crontab. Silent has one 240 GB disk with 80 GB used.

## Open points

As of 2026-12-28. The owner parked the rest of this plan.

- [x] Open the encrypted secrets zip in Drive once with its password. The owner confirmed on 2026-12-30 that this is tested. It is the only copy since the unencrypted one on silent was deleted on 2026-12-28.
- [ ] Make a new secrets zip. The one of 2026-12-28 was made just before the Firebase key and the list of approved phones moved to the Home API. It holds both in their old places, `~/apps/agent-runner/private` and `~/.config/agent-runner/devices.json`.
- [ ] Copy the sensor history from `~/backups/sensor-history` on silent to OneDrive, by the owner.
- [ ] Later: export the finished month every month, and schedule the machine bundle.

This plan has two parts that can be done separately:

1. **Machine bundle**: small files that make a new machine behave like silent. About 10 MB without old logs.
2. **Sensor history**: InfluxDB, 3.4 GB on disk. Exported to Parquet, 1.3 GB. The owner copies it to OneDrive.

## Where the backups are

As of 2026-12-28, in the owner's private Google Drive. Each copy was made by hand, and none is scheduled.

| Backup | Place in Drive | Holds | Renew it |
| --- | --- | --- | --- |
| `silent-secrets-<date>.zip`, encrypted by the owner, who keeps the password | `Projects/home-automation/silent` | App signing key, certificate authority of the gateway, Home API configuration and database, Firebase files, agent service, sign-ins for Drive, Blink, Hue, Influx and the photo page, SSH keys of silent, Telegraf configuration | After a key or sign-in changes, and now and then for the Home API database |
| `zigbee2mqtt-silent-<date>.zip`, not encrypted | `Projects/home-automation/zigbee/backups` | Zigbee network key, devices, names and extensions | After a device is added, removed or renamed |
| `server-files-<date>`, a plain folder without secrets | `Projects/home-automation/silent` | Files of silent that are in no repository: service definitions, the start page, the patch to Zigbee2MQTT, MQTT broker settings, the `sudo` rule of the agents | After one of them changes |

In none of them: the retired Thread network, and `grafana.ini`, `grafana.db` and two older files in `/etc/sudoers.d`. The last four are in `silent-root-files-<date>.tar.gz` in `Projects/home-automation/silent` in Drive and in `~/backups/root-files` on silent, both since 2027-01-01. The sensor history is separate, see [Sensor history](#sensor-history).

**Copy the files only root can read:** the owner runs `sudo bash backup_root_files.sh` on silent, a copy of [backup_root_files.sh](backup_root_files.sh) is in `~/backups`. It writes the settings and database of Grafana and the two older `sudo` files to `~/backups/root-files`, and stops nothing. The archive holds secrets. It goes to Drive without encryption, as the owner decided on 2027-01-01, because that folder isn't shared with anyone.

**Make a new secrets zip:** run [make_secrets_zip.py](make_secrets_zip.py) on silent with `python3`. It writes `~/backups/secrets/silent-secrets-<date>.zip`, not encrypted, and reads every file back to compare it. It doesn't need root. The owner encrypts the zip and puts it in Drive.

**Restore the secrets:** the `README.txt` in the zip lists every file. `home/` is the home folder on silent and `etc/` is `/etc`. Put each file back in its place, with rights 600 for secrets and 700 for `~/.ssh`, then restart its service. For the two databases, `state.db` and `agents.db`, stop the service first and delete old `-wal` and `-shm` files. Restore the signing key before the first app build, because the build tools create a new one when it is missing.

**Restore Zigbee:** see [Moving to another machine](#moving-to-another-machine). No restore has been tested.

## Machine bundle

Sizes and paths were read on silent on 2026-12-27. This page names where secrets are. Their values never go into git, so the bundle must be encrypted before it leaves silent.

### Cannot be recreated

| What | Where | Without it |
| --- | --- | --- |
| Zigbee network | `~/.local/share/zigbee2mqtt-staging/2.14.4/live-data`: `configuration.yaml`, `coordinator_backup.json`, `database.db`, `state.json`, `external_converters/`, `external_extensions/`. **Secret**, about 0.2 MB without `log/` | Every Zigbee device has to be paired and named again |
| App signing key | `~/.android/debug.keystore`. **Secret** | Phones refuse the next Home App update. The app has to be uninstalled first |
| Certificate authority of the gateway | `~/.local/share/home-console-ingress/caddy/pki`. **Secret** | The Home App and browsers stop trusting the Home API until they get a new certificate |
| Home API database | `~/.config/home-automation-api/state.db`, about 4 MB with its write-ahead log | Battery replacement history, presets, command history and warnings are lost, and every phone has to be approved again |
| Sensor history | `/var/lib/influxdb` | See [Sensor history](#sensor-history) |
| Thread network, retired | `/var/backups/silent-thread.*`, root only. **Secret** | The old Thread network cannot be revived |

The copy of `configuration.yaml` and `database.db` in `zigbee2mqtt/data` was from an older setup and was removed on 2027-01-01. `/opt/zigbee2mqtt/data` and `~/data` are old too. Do not restore from any of them.

### Can be recreated by hand, but saves an evening

| What | Where |
| --- | --- |
| Home API configuration, Caddyfile, Influx read token | `~/.config/home-automation-api` **Secret** |
| Influx tokens of the collector and tools | `.env` and `py/influx/.env` in `~/raspi` **Secret** |
| Hue bridge user | `~/.python_hue` **Secret** |
| Agent service: keys, chats | `~/.config/agent-runner`, `~/.local/state/agent-runner/agents.db` **Secret** |
| Firebase key and app file | `~/.config/home-automation-api/firebase-key.json`, `~/android/home-console/android/app/google-services.json` **Secret** |
| Google Drive access | `~/.config/rclone/rclone.conf` **Secret** |
| Blink sign-in | `~/.config/blink` **Secret** |
| Website and photo page settings | `.env` in `~/websites/astro-home-control` and in `~/dev/HomeSmartMesh/homesmartmesh.github.io/tools/photos` **Secret** |
| Media library catalogue | `~/.local/share/media-library/catalog.db` |
| SSH keys of silent | `~/.ssh` **Secret**. A new machine can also get new ones |
| Service definitions | `~/.config/systemd/user`, and in `/etc/systemd/system`: `zigbee2mqtt.service`, `hue.service.d`, `zigbee2mqtt.service.d`, `loki.service`, `promtail.service`, `silent-dashboard-http.service`. Also `/lib/systemd/system/hue.service` |
| System settings | `/etc/udev/rules.d/99-*.rules`, `/etc/mosquitto`, `/etc/telegraf/telegraf.conf` (**Secret**, holds a token), `/etc/grafana/grafana.ini`, `/etc/sudoers.d` |
| Grafana | `/var/lib/grafana/grafana.db`. The dashboards exist only here. [grafana/README.md](../../../../grafana/README.md) describes them |
| Two folders that are not git checkouts | `~/apps/silent-dashboard` (28 KB) and `~/apps/home-3d` (5 MB) |

Claude and Codex only need a new sign-in.

### Leave out

System logs (7 GB), Loki (1.3 GB, deletes itself after 30 days), old service logs in `~/share` (0.8 GB), Android SDK and JDK, caches, Ollama models, `~/ot-br-posix`, and the Drive mounts, whose files are already in Drive. The git checkouts on silent had no uncommitted or unpushed work.

### How

- One script in this repository collects the files, encrypts them and uploads them. A timer runs it every night, and it keeps 7 daily and 12 monthly copies.
- Copy SQLite files with SQLite's backup command. A plain copy of a running database can be broken.
- Copy `coordinator_backup.json` as it is. Zigbee2MQTT refreshes it itself. The existing `./z2m db backup` and `./z2m coordinator backup` write only to silent's own disk.
- Files under `/etc` and `/var/lib` need root. The script needs one narrow `sudo` rule, which the owner approves separately.
- The password for the encryption is kept by the owner outside silent. Without it the backup is useless.
- [The monitor](../../../../monitor) reports when the last good backup is older than two days.

## Sensor history

### What is there

| Bucket | Content | On disk | Proposal |
| --- | --- | --- | --- |
| `mqtt` | Sensors, heating, sockets, contacts. 188 weekly blocks | 3.4 GB | Keep |
| `telegraf` | CPU, memory, disk and ping of silent itself | 3.3 GB | Don't back up |

The `telegraf` name of the second bucket is inferred from its nine measurements, because the available token cannot read it.

One full day was exported for each of these dates to compare formats:

| Day | Rows | CSV, gzip | Parquet, zstd |
| --- | --- | --- | --- |
| 2023-07-12 | 684,650 | 7.4 MB | 3.6 MB |
| 2024-10-16 | 242,933 | 2.7 MB | 1.1 MB |
| 2025-05-14 | 167,321 | 1.8 MB | 0.8 MB |
| 2026-12-15 | 167,812 | 1.7 MB | 0.9 MB |

The full export of 2026-12-27 has 125.9 million rows in 322 files, together **1.32 GB as Parquet**. The `socket` table is 86.8 million rows and 0.75 GB of that. Some days are far larger than others: 2025-12-10 alone has over 2 million rows, nearly all socket readings, which are candidates for thinning out.

### Format

| Format | Good for | Weak point |
| --- | --- | --- |
| `influx backup` | Moving to a new machine. Brings back buckets, tokens and data | Only InfluxDB 2 can read it |
| Line protocol, gzip | Loading into any InfluxDB later | Large, slow to analyse |
| Parquet, one file per month | Archive and analysis with Python, DuckDB and others. Smallest | Going back into InfluxDB needs a small import script |

**Decided:** Parquet, one file per table and month, for the archive. The [exporter](../../../../py/influx/export/README.md) reads its tables and columns from a [YAML schema](../../../../py/influx/export/schema.yaml). A finished month is exported once. An `influx backup` is still proposed for the move itself.

The old `py/influx/backup.sh`, now in the [history](../../../../doc/history/influxdb-1.md), is written for InfluxDB 1 and does not work with the installed 2.7.1. A full `influx backup` needs the operator token.

### Storage and cost

For 10 GB, which covers the Parquet archive, one full InfluxDB backup and years of growth:

| Storage | Price | For 10 GB |
| --- | --- | --- |
| S3 Standard, Frankfurt | $0.0245 per GB a month | $0.25 a month |
| S3 Standard-IA | $0.0135 | $0.14 a month |
| S3 Glacier Instant Retrieval | $0.005 | $0.05 a month |
| S3 Glacier Deep Archive | $0.0018 | $0.02 a month, but reading it back takes hours |
| OneDrive with Microsoft 365 Basic, 100 GB | about €20 a year | Nothing extra if already subscribed |
| Google Drive already connected to silent | already paid | Nothing extra. 27 GB of 100 GB are free |

S3 prices are from the [AWS price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/current/eu-central-1/index.json) of 2026-12-14, before tax, requests and downloads. The OneDrive price is from [an overview of April 2026](https://www.hagel-it.de/microsoft-365-insights/was-kostet-microsoft-365-fuer-privatpersonen) and should be checked before buying.

Cost does not decide this, because every option is cents a month. **Decided:** OneDrive for the sensor history, copied by the owner from `~/backups/sensor-history` on silent. The Zigbee2MQTT backup goes to Google Drive, in `Projects/home-automation/zigbee/backups`. It holds the network key, so that folder must stay private.

## Moving to another machine

1. Install Ubuntu, create the same user name, and install the same major versions: InfluxDB 2.7, Mosquitto 2, Grafana, Telegraf, Loki, Promtail, Node.js. Zigbee2MQTT 2.14.4 runs with its own Node.js 24 and a local patch, `local-extensions-only.patch`, next to its data folder. Copy the whole `2.14.4` folder.
2. Clone the repositories and restore the machine bundle.
3. Restore InfluxDB and check that the newest and oldest points are there.
4. Stop Zigbee2MQTT on silent and wait for it to write its last state. Copy its data folder once more, then plug the same Sonoff USB stick into the new machine. The devices stay paired. Never run both machines with the same Zigbee network at once.
5. Give the new machine silent's address on the home network. Several services, the web pages and the Home App use it directly.
6. Start the services, then check a sensor reading, a light, a valve and the Home App.

If the stick is broken, a new stick of the same family takes over the network with `./z2m coordinator restore`. This has not been tried here.

The VPN doesn't depend on silent. The WireGuard server is the home router, a Telekom Speedport Smart 4, as found on 2026-12-28 in the work on the app's VPN. Profiles for new computers and phones are made there. Whether the router's settings can be backed up has not been checked.

## Decisions for the owner

Decided by 2026-12-28: Parquet by month, OneDrive for the history, Google Drive for the Zigbee2MQTT backup. A monthly schedule for the export comes later.

Still open:

1. Keep every reading, or thin out old socket readings. Proposed: keep everything, because it is small.
2. Whether the `telegraf` history can be dropped. Proposed: yes.
3. Whether to back up the retired Thread network, Grafana and the other files that need root.

## Steps

1. Done: Zigbee2MQTT backup in Google Drive.
2. Done: history exported by month and compared with InfluxDB. The owner copies it to OneDrive.
3. Done, except the retired Thread network: one manual copy of the rest of the "cannot be recreated" table, in the [secrets zip](#where-the-backups-are).
4. Write the bundle script and its timer, and add the check to the monitor.
5. Take one `influx backup` and restore it on another computer.
6. Rehearse the move on a spare machine or a virtual one, without the Zigbee stick.
7. Later: run the export every month.

Done when a bundle and the history are outside silent, a restore has been tested, and a missing backup is reported.
