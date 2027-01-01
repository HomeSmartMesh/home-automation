# The Raspberry Pi and Docker years

2018 to about 2023. Before silent, the home ran on Raspberry Pis, with base services in Docker. Today everything on silent runs as system or user services, and only the Thread router is a container.

## Installation

`get_raspi.sh` updated the system, cloned this repository and ran `setup.sh`, which installed Docker and the Thread router and then started the services. Containers were Mosquitto, InfluxDB, Grafana, nginx for the web pages, Home Assistant, Loki and Promtail. Our own services were copied to `/lib/systemd/system` and enabled.

Steps with explanation: [Raspi IoT on the old website](https://github.com/HomeSmartMesh/classic-website/blob/main/content/archive/raspi-iot/readme.md#raspberry-pi-setup). Code: [`get_raspi.sh`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/get_raspi.sh), [`setup.sh`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/setup.sh), [`compose.yaml`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/compose.yaml), [`example_run_docker.sh`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/example_run_docker.sh), [`example_start_services.sh`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/example_start_services.sh), [`nginx`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/nginx)

## Home Assistant

2021, as a container beside our own services. Each value of our sensors was an MQTT `sensor` on `nrf/<room> tag`.

**The trick:** our sensors send different values in turn. A template has to keep the old state when its value is missing, or the sensor turns empty:

```jinja
{% if value_json.humidity %}{{ value_json.humidity }}{% else %}{{ states('sensor.bathroom_humidity') }}{% endif %}
```

Code: [`archive/homeassistant`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/homeassistant)

## Sonos volume

2022. [node-sonos-http-api](https://github.com/jishi/node-sonos-http-api) turns the Sonos system into web addresses. Clone it, `npm install --production`, `npm start`. Then `http://localhost:5005/zones` lists the rooms and `http://localhost:5005/livingroom/volume/15` sets the volume. The web app refused jumps of more than 30 percent.

Code: [`js/sonos`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/js/sonos)

## Status lights

2020 to 2024. The LEDs of a Shelly plug showed the state of the home: blue while a window was open, red while a heater was on. The setting is inverted, so `false` means on:

```text
http://<plug>/settings/?led_status_disable=false    blue on
http://<plug>/settings/?led_power_disable=false     red on
```

A heater counted as on from a `pi_heating_demand` of 13 of 255, which is 5%. The service wrote only when the combined state changed.

Code: [`archive/home_status`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/home_status)

## Watchbots

2020 to December 2026. A Node.js service sent Telegram messages when a sensor was silent or a battery low. The [monitor](../../monitor/README.md) and [alerts](../../alerts/README.md) replaced it.

| Group | Silent after | Low battery | Good again |
| --- | --- | --- | --- |
| Aqara | 165 min | 1800 mV | 2500 mV |
| Eurotronic valves | 440 min | 15% | 30% |
| Shelly | 10 min | | |

The gap between low and good again stopped repeated messages.

Code: [`archive/watchbots`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/watchbots)
