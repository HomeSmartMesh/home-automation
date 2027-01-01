This is a home automation deployment folder, it consists of a collection of systemd microservices.

Most home services are user services, so check them with `systemctl --user` and `journalctl --user`. Zigbee2MQTT, Hue, Mosquitto, InfluxDB, Telegraf, Grafana, Loki and Promtail are system services, without `--user`. A service that looks missing or inactive is often just in the other group.

For how Zigbee data moves from devices through Zigbee2MQTT, our extensions and MQTT to its consumers, read [zigbee-data-flow.md](doc/zigbee-data-flow.md).

## Plans

Plans and their progress are committed directly to `main`, without a branch or pull request of their own. Rule of the owner, 2027-01-01.

## Dependency updates

Assess an advisory against the real use before updating anything. Attacks and overload from the home network are out of scope. Rule of the owner, 2027-01-01. Results, including what is accepted, are in [accepted-risks.md](doc/accepted-risks.md).

A merged update of `package-lock.json` or `requirements.txt` changes nothing on silent until it is installed there. Whoever merges one without access to silent writes the install steps, checks and rollback as a plan and lists it in [plans/open.md](plans/open.md).

Commit changes that only touch `plans/` directly to `main`. They need no branch and no pull request.

## Independent of machine and agent

Rule of the owner, 2026-12-26. Any computer and any AI agent must be able to continue the work from a fresh clone.

- Knowledge, decisions and the way of working are Markdown files on GitHub. Large originals, such as photos and measurements, are in Google Drive. A chat, an agent's own memory or a single computer is never the only place.
- Merge what an agent learns into this repository's own documentation and knowledge, in the same change. Do not keep it in separate memory files of an agent. They are hard to maintain, and other computers and agents do not see them.
- Rules go into `AGENTS.md` or a file it links to. A file for one tool, such as `CLAUDE.md`, only points there.
- Use paths relative to the repository or the development folder, not the path of one computer.
- Only disposable, generated test files stay uncommitted, in `.cache/`.
- Keys, sign-ins and other secrets are the exception. They stay out of git, and the documentation names where they are kept.

## Old code

Code that no longer runs leaves the repository. Write what it taught us into [doc/history](doc/history/README.md), with enough to build it again and a link to its last commit, and put pictures into Google Drive. Do not park dead code in a folder.

## Diagrams

Draw diagrams as hand-written SVG files committed next to the document, and reference them as images with descriptive alt text. Do not use Mermaid. Lay out components deliberately: group them into bands or columns that follow the flow, keep connections from crossing, and leave room for labels. Use flat fills with no gradients, a light background of its own so the diagram stays readable on dark pages, and system fonts at 12 px or larger. Render the SVG to PNG and check it before committing. [zigbee-data-flow.svg](doc/zigbee-data-flow.svg) is the reference style.
