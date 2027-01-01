# Web pages for the home

2018 to 2026. Not running. The Home App has all their controls, and new web pages of the home become part of this repository.

## First heating page, 2018 to 2021

Plain HTML with Bootstrap, no build step. The browser talked to the MQTT broker itself.

- **Connection:** the Paho client `mqttws31.js` over WebSocket on port 1884. Mosquitto needs `listener 1884` and `protocol websockets` for it.
- **Read:** `lzig/<room> heat`, with `current_heating_setpoint`, `local_temperature`, `last_seen` and `eurotronic_system_mode`.
- **Write:** `{"current_heating_setpoint": 21}` to `lzig/<room> heat/set`.
- **Eurotronic mode bits:** `0x04` is boost, `0x10` is window open.

Every open page was its own MQTT client, and knew topics and valve details. The Home API exists so that no page needs to.

Code: [`archive/heating`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/heating)

## Next.js app, 2022

Heating, power, energy, Sonos and history as one installable phone app, exported as static files and served by nginx. It used MQTT.js on the same WebSocket port. Volume went to the [Sonos HTTP service](raspberry-pi.md#sonos-volume). Energy and history were Grafana pages in a frame.

Screenshots and more: [Raspi IoT on the old website](https://github.com/HomeSmartMesh/classic-website/blob/main/content/archive/raspi-iot/readme.md#home-webapp). Code: [`archive/home-next`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/home-next)

## Home Webapp, until 2027-01-01

Heating and switches in the browser on port 4000, written with Astro. Retired by the owner.

- **How it worked:** a Node server held one MQTT connection for all pages, and sent changes to the browsers as server-sent events. Heating sliders and switches were animated SVG.
- **Shared state:** it could use the Home API for the office poster light and the living room valve, with `HOME_AUTOMATION_SHARED=1`. That stayed off on silent.
- **Code:** the archived repository [astro-home-control](https://github.com/MicroWebStacks/astro-home-control). Its last deployed commit is `aa21c6d`.
- **Build:** Node 20, `corepack pnpm@8.15.9 install --frozen-lockfile`, then `corepack pnpm@8.15.9 run build`. It has open security advisories, so update its packages first.
- **Run:** `node server/server.js` in the checkout, with `SERVER`, `SERVER_HOST`, `SERVER_PORT=4000` and `MQTT_HOST`. Its last settings and logs are in Google Drive, `Projects/home-automation/silent`. The user service was [`archive/home-web/home-web.service`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/home-web).
- **Monitor:** it isn't in [service_health.py](../../home-api/service_health.py) any more. While a service is listed there and doesn't run, the monitor raises an urgent warning.

## Others

| Page | Years | What it did | Code |
| --- | --- | --- | --- |
| 3D view | 2018 to 2022 | First three.js view of the flat. Continued as [Home 3D](https://github.com/HomeSmartMesh/smart_home_3d_webapp), which runs today | [`archive/mesh_view`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/mesh_view) |
| Overview | 2021 | Hugo site that put all pages in one menu, each in a frame. The start page on silent replaced it | [`archive/overview`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/overview) |
| Zigbee map | 2019 to 2021 | Asked Zigbee2MQTT for its network map in Graphviz format and drew it, once in the browser and once with Python. Zigbee2MQTT shows its own map now | [`archive/zigbee_graph_view`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/zigbee_graph_view), [`archive/zigbee`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/zigbee) |
| GraphQL | 2020 to 2022 | Experiment: subscribe to sensor values over GraphQL. Sensors send different fields in turn, which did not fit a fixed schema | [`archive/graphql`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/graphql) |
| Log.io | 2020 | Log files in the browser. Loki, Promtail and Grafana replaced it | [`archive/log.io`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/log.io) |
