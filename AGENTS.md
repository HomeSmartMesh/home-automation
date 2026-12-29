This is a home automation deployment folder, it consists of a collection of systemd microservices.

Most home services are user services, so check them with `systemctl --user` and `journalctl --user`. Zigbee2MQTT, Hue, Mosquitto, InfluxDB, Telegraf, Grafana, Loki and Promtail are system services, without `--user`. A service that looks missing or inactive is often just in the other group.

For how Zigbee data moves from devices through Zigbee2MQTT, our extensions and MQTT to its consumers, read [zigbee-data-flow.md](zigbee-data-flow.md).

## Dependency updates

A merged update of `package-lock.json` or `requirements.txt` changes nothing on silent until it is installed there. Whoever merges one without access to silent writes the install steps, checks and rollback as a plan and lists it in [plans/open.md](plans/open.md).

**Waiting since 2026-12-29:** the updates in [this plan](plans/2026-12/29/dependency-updates/plan.md) are merged but not tested on silent. If you have access to silent, tell the owner at the start of your session and offer to run it. It restarts live services, so wait for the owner's yes.

## Independent of machine and agent

Rule of the owner, 2026-12-26. Any computer and any AI agent must be able to continue the work from a fresh clone.

- Knowledge, decisions and the way of working are Markdown files on GitHub. Large originals, such as photos and measurements, are in Google Drive. A chat, an agent's own memory or a single computer is never the only place.
- Rules go into `AGENTS.md` or a file it links to. A file for one tool, such as `CLAUDE.md`, only points there.
- Use paths relative to the repository or the development folder, not the path of one computer.
- Only disposable, generated test files stay uncommitted, in `.cache/`.
- Keys, sign-ins and other secrets are the exception. They stay out of git, and the documentation names where they are kept.

## Diagrams

Draw diagrams as hand-written SVG files committed next to the document, and reference them as images with descriptive alt text. Do not use Mermaid. Lay out components deliberately: group them into bands or columns that follow the flow, keep connections from crossing, and leave room for labels. Use flat fills with no gradients, a light background of its own so the diagram stays readable on dark pages, and system fonts at 12 px or larger. Render the SVG to PNG and check it before committing. [zigbee-data-flow.svg](zigbee-data-flow.svg) is the reference style.
