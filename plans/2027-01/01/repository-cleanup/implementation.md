Status: Open

# Clean up this repository: progress

2027-01-01: Every folder judged, and a report made for the owner, who agreed with four changes, see the [decisions](plan.md#decisions-of-the-owner-2027-01-01). Services, processes, containers and timers on silent were read, without root access. Nothing was changed there.

2027-01-01, later: 71 pictures and originals copied to Google Drive. Size and content of every file match the commit. The history pages and the [map of all documentation](../../../../doc/README.md) were written, and the topic pages moved into `doc/`. 486 files removed, see [files.md](files.md).

2027-01-01, later: The Home Webapp is retired: its service on silent is stopped and disabled, nothing listens on port 4000, and the monitor no longer checks it. Its page moved from `archive/home-web` into the history.

2027-01-01, afternoon: Merged as [PR 57](https://github.com/HomeSmartMesh/home-automation/pull/57), with the link fixes in electro-context and both websites. silent has the merged state in `~/raspi`. No service was restarted. All home services run, none has failed, and fresh readings arrive in InfluxDB.

2027-01-01, afternoon: The settings, logs and unit file of the Home Webapp are in Google Drive, `Projects/home-automation/silent/home-web-silent-2027-01-01.zip`. The copy was read back and compared. After that, `~/websites/astro-home-control` and the unit file were deleted on silent.

2027-01-01, evening: The dashboards on silent were read and described in [grafana/README.md](../../../../grafana/README.md). The 22 old files in `grafana` were removed: `grafana.ini`, `.gitignore` and everything in `provisioning`. silent loaded none of them. They are in [git history](https://github.com/HomeSmartMesh/home-automation/tree/c9a847a/grafana).

## Old branches

Deleted on GitHub on 2027-01-01, which closed the pull requests 44 to 53. The commits are listed here. `heat_svg` has one commit that was never merged, an experiment that scrolls an SVG. The others are merged experiments, or package updates for removed folders.

| Branch | Last commit | Date |
| --- | --- | --- |
| `dependabot/npm_and_yarn/js/camera_lapse/glob-parent-and-mqtt--removed` | `8c75691` | 2022-10-15 |
| `dependabot/npm_and_yarn/js/graphql/express-4.17.3` | `b1b0105` | 2022-12-12 |
| `dependabot/npm_and_yarn/js/graphql/qs-and-express-and-body-parser-6.11.0` | `53af75b` | 2022-12-07 |
| `dependabot/npm_and_yarn/js/graphql/ws-and-ws-6.2.2` | `e825bf5` | 2022-10-15 |
| `dependabot/npm_and_yarn/js/lifx/glob-parent-and-mqtt--removed` | `c186c0a` | 2022-10-15 |
| `dependabot/npm_and_yarn/js/telegraf/glob-parent-and-mqtt--removed` | `138f3b6` | 2022-10-15 |
| `dependabot/npm_and_yarn/js/window_roll/glob-parent-and-mqtt--removed` | `78b0e85` | 2022-10-15 |
| `dependabot/npm_and_yarn/js/window_roll/minimatch-3.1.2` | `83d16db` | 2022-11-12 |
| `dependabot/npm_and_yarn/web/home-next/json5-1.0.2` | `361a468` | 2023-01-07 |
| `dependabot/npm_and_yarn/web/home-next/minimatch-3.1.2` | `b215f20` | 2022-11-12 |
| `heat_slider` | `32b79b8` | 2019-10-26 |
| `heat_svg` | `d536997` | 2019-10-26 |
| `heat_with_buttons` | `c043260` | 2019-10-20 |
| `mesh_view_selection` | `bde0ee8` | 2019-12-09 |
