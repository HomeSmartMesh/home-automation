# Upgrade Grafana on silent from 9.5.2 to 13.4.1

Opened 2027-01-01. Grafana 9.5.2 is several major versions behind and reachable from the home network.

## Tested on a PC, 2027-01-01

A copy of silent's database, and Grafana 13.4.1 for Windows from grafana.com. The Linux package was not tested.

- The direct step from 9.5.2 works, no version in between is needed. All 22 dashboards are there.
- 133 panel queries were sent to both versions, over the same three hours of InfluxDB and Loki. 130 gave the same amount of data. Two log panels in Smart Home show more lines, up to 1000 instead of 100. One query, in the dashboard list of Home, is empty and fails in both versions.
- All dashboards open with the anonymous viewer. Overview and Teamperature were compared by eye and show the same values.
- 13.4.1 starts with silent's `grafana.ini`. On its first start it downloads some of its own plugins from grafana.com.
- With `&kiosk` in the address, the new version still shows a bar with the time range at the top.

## Upgrade

Done by the owner on 2027-01-01 at 15:14 with the script below. At 15:19 Grafana 13.4.1 had been running since then without a restart. All 22 dashboards were there, and the 133 panel queries gave data or were empty as in the test. The only failing query is the known empty one in Home.

The owner runs [grafana_upgrade.sh](grafana_upgrade.sh) on silent with `sudo`, a copy is in `~/backups`. It downloads the package, stops Grafana, copies `/var/lib/grafana` to `/var/lib/grafana.before-13.4.1`, upgrades only Grafana and waits until it answers. The sensor history is in InfluxDB and isn't touched.

Don't run `sudo apt upgrade` before, it takes Grafana along without the copy.

- [x] The version is 13.4.1, and the log has no new errors
- [x] The dashboards show data
- [ ] Later: delete `/var/lib/grafana.before-13.4.1`

Rollback: `sudo bash ~/backups/grafana_upgrade.sh --rollback`. It installs 9.5.2 again and puts the saved data back. Changes made in Grafana since the upgrade are kept beside it, but not in use.
