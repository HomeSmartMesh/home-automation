# What we had before

Cleanup of **2027-01-01**. Old code left this repository, and these pages keep what it taught us. Each one has enough to build the thing again: devices, topics, formats, and the rules that were hard to find.

- **Every removed and moved file:** [files.md](../../plans/2027-01/01/repository-cleanup/files.md), with the [plan](../../plans/2027-01/01/repository-cleanup/plan.md)
- **The code itself:** last complete state at commit [`e276979`](https://github.com/HomeSmartMesh/home-automation/tree/e276979). To get a folder back: `git checkout e276979 -- js/window_roll`

## Index

| Removed | Years | Read | Replaced by |
| --- | --- | --- | --- |
| `archive/bed_heating` | 2019 to 2021 | [esp32-devices.md](esp32-devices.md#bed-heater) | nothing |
| `archive/graphql` | 2020 to 2022 | [heating-web-pages.md](heating-web-pages.md#others) | nothing |
| `archive/heating` | 2018 to 2021 | [heating-web-pages.md](heating-web-pages.md) | Home App |
| `archive/home-next` | 2022 | [heating-web-pages.md](heating-web-pages.md#nextjs-app-2022) | Home App |
| `archive/home-web` | until 2027 | [heating-web-pages.md](heating-web-pages.md#home-webapp-until-2027-01-01) | Home App |
| `archive/home_status` | 2020 to 2024 | [raspberry-pi.md](raspberry-pi.md#status-lights) | nothing |
| `archive/homeassistant` | 2021 | [raspberry-pi.md](raspberry-pi.md#home-assistant) | Home API and Home App |
| `archive/hover` | 2020 to 2022 | [robot-vacuum.md](robot-vacuum.md) | nothing |
| `archive/leds_panel` | 2018 to 2021 | [esp32-devices.md](esp32-devices.md#led-panel) | nothing |
| `archive/lifx` | 2020 to 2022 | [blind-and-curtain.md](blind-and-curtain.md#curtain-light) | nothing |
| `archive/log.io` | 2020 | [heating-web-pages.md](heating-web-pages.md#others) | Loki and Grafana |
| `archive/mesh_view` | 2018 to 2022 | [heating-web-pages.md](heating-web-pages.md#others) | Home 3D |
| `archive/nrf_mesh` | 2019 to 2022 | [nrf-mesh.md](nrf-mesh.md) | Zigbee sensors |
| `archive/overview` | 2021 | [heating-web-pages.md](heating-web-pages.md#others) | Start page on silent |
| `archive/rover` | 2018 to 2020 | [nrf-mesh.md](nrf-mesh.md#rover) | nothing |
| `archive/watchbots` | 2020 to 2026 | [raspberry-pi.md](raspberry-pi.md#watchbots) | monitor and alerts |
| `archive/zigbee`, `archive/zigbee_graph_view` | 2019 to 2021 | [heating-web-pages.md](heating-web-pages.md#others) | Map in Zigbee2MQTT |
| `design` | 2018 to 2024 | [below](#pictures-and-originals) | nothing |
| `esphome` | 2024 | [esphome-sensors.md](esphome-sensors.md) | nothing |
| `js/camera_lapse` | 2020 to 2022 | [esp32-devices.md](esp32-devices.md#time-lapse-camera) | nothing |
| `js/sonos` | 2022 | [raspberry-pi.md](raspberry-pi.md#sonos-volume) | nothing |
| `js/telegraf`, `py/telegram` | 2020 | [robot-vacuum.md](robot-vacuum.md#telegram-bot) | nothing |
| `js/window_roll` | 2020 to 2022 | [blind-and-curtain.md](blind-and-curtain.md#blind) | nothing |
| `nginx`, `compose.yaml`, Pi install scripts | 2018 to 2023 | [raspberry-pi.md](raspberry-pi.md) | Services on silent |
| `py/energy` | 2022 | [influxdb-1.md](influxdb-1.md#energy-notebooks-2022) | Socket history in the Home API |
| `py/esp32` | 2019 to 2022 | [esp32-devices.md](esp32-devices.md) | nothing |
| `py/influx`, 26 old files | 2019 to 2025 | [influxdb-1.md](influxdb-1.md) | Writer and Parquet export |
| `py/thread_tags` | 2021 to 2026 | [thread-sensors.md](thread-sensors.md) | Zigbee sensors |

## Pictures and originals

All pictures, diagram sources, 3D models and the energy notebooks are in the owner's private Google Drive, in [repo-archive-2027-01](https://drive.google.com/drive/folders/1SXbJ64Di8YMx6zUK95VQ8aPAv4i5p4We). Each file keeps its old path there, such as `design/devices.png`. Most screenshots are also on the old website, in [public/images](https://github.com/HomeSmartMesh/classic-website/tree/main/public/images).
