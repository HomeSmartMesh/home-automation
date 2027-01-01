# Overview
Developer hub for Home Automation services, micro-controllers and webapps.
For startups, students and hobbyist who want to understand the basics of home automation and IoT and use it for their own projects and products. Network devices using Thread, Zigbee, wifi are centralized with mqtt then controlled with services based on python and node.js scripts interacting with web apps as user Front End.

# Discussions
get support, give feedback or simply chat to brainstorm about ideas 

https://github.com/HomeSmartMesh/home-automation/discussions

# Documentation

All pages are listed in [doc](doc/README.md). What the home ran in earlier years, and how to build it again, is in [doc/history](doc/history/README.md).

For how Zigbee readings flow from devices through Zigbee2MQTT and our extensions to InfluxDB, the Home API and Home Console, see [Zigbee data flow](doc/zigbee-data-flow.md). How Matter devices will join beside it is in [Zigbee and Matter to MQTT](matter/design/design.md).

For how a warning reaches the phone, see [Warnings of the home](alerts/README.md).

For how the AI agents on the home server connect to these services, see [How the agents and the home services work together](https://github.com/VectorMind/electro-context/blob/main/projects/home-automation/agents-architecture.md).

Current work is in [open plans](plans/open.md). For what the home server needs in a backup or a move to another machine, see the [backup plan](plans/2026-12/27/silent-backup/plan.md).

# Safety notice
* Power Sockets have deadly voltage and should not be self altered
* Usage of certified products such as Shelly or others is recommended for any high voltage product
* hacking custom scripts to control equipment might improve safety in case you add power cut off to a lower power for each section and device, but might also alter your food if your fridge inadvertantly goes off due to a wrong configuration
  * reboot state
  * safety power too low
* Any heat power control custom script must necessarily have another safe switch to fully cut the power when away or device is inattended.

# License
MIT

# Install

There is no single installer. Clone the repository to `~/raspi` and install each service as its README describes. The [backup plan](plans/2026-12/27/silent-backup/plan.md#moving-to-another-machine) lists the steps for a whole new server. The installer for a Raspberry Pi is [history](doc/history/raspberry-pi.md).

# Shell helpers
Source the helper commands in every shell session by adding the snippet below to `~/.bashrc` (adjust the path if you cloned the repo elsewhere), then start a new shell and run `check`:

```bash
export RASPI_HOME=/home/wass/raspi
source /home/wass/raspi/env.sh
```
