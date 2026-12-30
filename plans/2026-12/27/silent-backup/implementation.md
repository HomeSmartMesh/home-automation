Status: Open

# Back up silent: progress

2026-12-27: Services, paths and sizes read on silent, and four days of history exported to compare formats. Nothing was changed on silent, and no backup exists yet. Files that only root can read were not opened, so InfluxDB sizes come from its own metrics.

2026-12-27, later: Zigbee2MQTT backup zip made from the live data and stored in Google Drive, `Projects/home-automation/zigbee/backups`. Compared with the copy on silent, no difference. It has not been restored on another machine.

2026-12-27, evening: Whole `mqtt` history exported to `~/backups/sensor-history` on silent. The first run lost the device names, because InfluxDB's CSV uses the column title `name` for something else. The exporter was fixed and the whole history exported again.

2026-12-28: The second export was checked: 322 files, 125,872,320 rows, 1.32 GB, May 2023 to December 2026. Every file matches the manifest and the schema, and holds only its own month. The exporter compared counts and sums of every file with InfluxDB. In addition, samples from all 15 tables were read through InfluxDB's other query language, and every value, time and device name was identical. December 2026 ends at the evening of the 27th and is written again by the next run. The copy to OneDrive is still to be made by the owner.

2026-12-28, later: Secrets zip made on silent with [make_secrets_zip.py](make_secrets_zip.py), 41 files and a README. All files matched after reading them back, both databases passed SQLite's integrity check, and the signing key in the zip has the certificate of the released app. The owner encrypted it and put it in Google Drive, `Projects/home-automation/silent`. In that copy all 42 files are marked as encrypted. Opening it with the password and a restore have not been tested. The unencrypted zip is still in `~/backups/secrets` on silent.

2026-12-28, evening: The owner approved deleting the unencrypted zip on silent. Not done yet, because silent wasn't reachable from the owner's PC.

2026-12-28, evening: Compared silent with GitHub. Every checkout is committed and pushed. The files that are in no repository are now in Google Drive, `Projects/home-automation/silent/server-files-2026-12-28`.

2026-12-28, evening: The unencrypted secrets zip on silent is deleted, with the owner's approval. Before that, all 42 files in the encrypted zip in Drive had the same names and sizes. That it opens with the password isn't confirmed.

2026-12-30: The owner confirmed having tested the encrypted secrets zip in Drive. A restore from it has not been tested.
