# Removed and moved files

Cleanup of 2027-01-01, compared with commit [`e276979`](https://github.com/HomeSmartMesh/home-automation/tree/e276979). **486 files removed**, 27.3 MB. 71 of them, 17.9 MB, are also in Google Drive, in [repo-archive-2027-01](https://drive.google.com/drive/folders/1SXbJ64Di8YMx6zUK95VQ8aPAv4i5p4We) under the same path. They are marked **Drive**. All others are in git history.

Get one back with `git checkout e276979 -- "<path>"`.

## Moved inside the repository

| From | To |
| --- | --- |
| `zigbee-data-flow.md` | [doc/zigbee-data-flow.md](../../../../doc/zigbee-data-flow.md) |
| `zigbee-data-flow.svg` | [doc/zigbee-data-flow.svg](../../../../doc/zigbee-data-flow.svg) |
| `retro-light.md` | [doc/retro-light.md](../../../../doc/retro-light.md) |

## Removed, by folder

| Folder | Files | Size | In Drive | History page |
| --- | --- | --- | --- | --- |
| archive/home-next | 43 | 2.8 MB | 12 | [heating-web-pages.md](../../../../doc/history/heating-web-pages.md) |
| archive/heating | 15 | 552 kB | 3 | [heating-web-pages.md](../../../../doc/history/heating-web-pages.md) |
| archive/bed_heating | 14 | 420 kB | 2 | [esp32-devices.md](../../../../doc/history/esp32-devices.md) |
| archive/leds_panel | 23 | 1.7 MB | 4 | [esp32-devices.md](../../../../doc/history/esp32-devices.md) |
| py/esp32 | 7 | 10 kB |  | [esp32-devices.md](../../../../doc/history/esp32-devices.md) |
| archive/mesh_view | 25 | 2.8 MB | 3 | [heating-web-pages.md](../../../../doc/history/heating-web-pages.md) |
| archive/graphql | 7 | 88 kB |  | [heating-web-pages.md](../../../../doc/history/heating-web-pages.md) |
| archive/home_status | 7 | 11 kB |  | [raspberry-pi.md](../../../../doc/history/raspberry-pi.md) |
| archive/homeassistant | 13 | 16 kB |  | [raspberry-pi.md](../../../../doc/history/raspberry-pi.md) |
| archive/hover | 8 | 9 kB |  | [robot-vacuum.md](../../../../doc/history/robot-vacuum.md) |
| js/telegraf | 9 | 33 kB |  | [robot-vacuum.md](../../../../doc/history/robot-vacuum.md) |
| py/telegram | 3 | 1 kB |  | [robot-vacuum.md](../../../../doc/history/robot-vacuum.md) |
| archive/watchbots | 16 | 128 kB | 1 | [raspberry-pi.md](../../../../doc/history/raspberry-pi.md) |
| archive/lifx | 9 | 40 kB |  | [blind-and-curtain.md](../../../../doc/history/blind-and-curtain.md) |
| js/window_roll | 9 | 60 kB |  | [blind-and-curtain.md](../../../../doc/history/blind-and-curtain.md) |
| js/camera_lapse | 9 | 33 kB |  | [esp32-devices.md](../../../../doc/history/esp32-devices.md) |
| js/sonos | 5 | 1 kB |  | [raspberry-pi.md](../../../../doc/history/raspberry-pi.md) |
| archive/log.io | 6 | 2 kB |  | [heating-web-pages.md](../../../../doc/history/heating-web-pages.md) |
| archive/nrf_mesh | 18 | 211 kB | 2 | [nrf-mesh.md](../../../../doc/history/nrf-mesh.md) |
| archive/rover | 52 | 2.0 MB |  | [nrf-mesh.md](../../../../doc/history/nrf-mesh.md) |
| archive/overview | 34 | 123 kB | 1 | [heating-web-pages.md](../../../../doc/history/heating-web-pages.md) |
| archive/zigbee | 15 | 6.5 MB | 6 | [heating-web-pages.md](../../../../doc/history/heating-web-pages.md) |
| archive/zigbee_graph_view | 18 | 3.0 MB | 1 | [heating-web-pages.md](../../../../doc/history/heating-web-pages.md) |
| py/thread_tags | 14 | 15 kB |  | [thread-sensors.md](../../../../doc/history/thread-sensors.md) |
| Thread and Pi install | 5 | 2 kB |  | [thread-sensors.md](../../../../doc/history/thread-sensors.md) |
| py/energy | 13 | 528 kB | 13 | [influxdb-1.md](../../../../doc/history/influxdb-1.md) |
| design | 23 | 6.1 MB | 23 |  |
| py/influx, old tools | 26 | 95 kB |  | [influxdb-1.md](../../../../doc/history/influxdb-1.md) |
| Docker and nginx era | 6 | 6 kB |  | [raspberry-pi.md](../../../../doc/history/raspberry-pi.md) |
| zigbee2mqtt | 2 | 30 kB |  |  |
| Small leftovers | 15 | 16 kB |  |  |
| esphome | 15 | 8 kB |  | [esphome-sensors.md](../../../../doc/history/esphome-sensors.md) |
| archive/home-web | 2 | 1 kB |  | [heating-web-pages.md](../../../../doc/history/heating-web-pages.md) |

### archive/home-next

- `archive/home-next/.eslintrc.json`
- `archive/home-next/.gitignore`
- `archive/home-next/README.md`
- `archive/home-next/components/Layout.js`
- `archive/home-next/components/Meta.js`
- `archive/home-next/components/Nav.js`
- `archive/home-next/components/NavTabs.js`
- `archive/home-next/components/RoomHeater.js`
- `archive/home-next/components/RoomSimpleHeater.js`
- `archive/home-next/components/SplitButton.js`
- `archive/home-next/deploy.sh`
- `archive/home-next/jsconfig.json`
- `archive/home-next/next.config.js`
- `archive/home-next/package-lock.json`
- `archive/home-next/package.json`
- `archive/home-next/package.json.save`
- `archive/home-next/pages/3h.js`
- `archive/home-next/pages/404.js`
- `archive/home-next/pages/_app.js`
- `archive/home-next/pages/api/hello.js`
- `archive/home-next/pages/energy.js`
- `archive/home-next/pages/energy_month.js`
- `archive/home-next/pages/heat.js`
- `archive/home-next/pages/heating.js`
- `archive/home-next/pages/history.js`
- `archive/home-next/pages/index.js`
- `archive/home-next/pages/power.js`
- `archive/home-next/pages/sonos.js`
- `archive/home-next/public/drop.svg` **Drive**
- `archive/home-next/public/favicon.ico` **Drive**
- `archive/home-next/public/home.png` **Drive**
- `archive/home-next/public/home_192.png` **Drive**
- `archive/home-next/public/lifx-dark.png` **Drive**
- `archive/home-next/public/lifx.png` **Drive**
- `archive/home-next/public/manifest.json`
- `archive/home-next/public/pc.png` **Drive**
- `archive/home-next/public/poster-dark.png` **Drive**
- `archive/home-next/public/poster.png` **Drive**
- `archive/home-next/public/vercel.svg` **Drive**
- `archive/home-next/public/wifi-off.png` **Drive**
- `archive/home-next/public/wifi-on.png` **Drive**
- `archive/home-next/styles/Home.module.css`
- `archive/home-next/styles/globals.css`

### archive/heating

- `archive/heating/css/background.css`
- `archive/heating/css/bootstrap.min.css`
- `archive/heating/css/slider.css`
- `archive/heating/deploy.sh`
- `archive/heating/images/fire.png` **Drive**
- `archive/heating/images/fire_192.png` **Drive**
- `archive/heating/index.html`
- `archive/heating/js/Detector.js`
- `archive/heating/js/bootstrap.bundle.min.js`
- `archive/heating/js/bootstrap.min.js`
- `archive/heating/js/mqttws31.min.js`
- `archive/heating/manifest.json`
- `archive/heating/media/demo.gif` **Drive**
- `archive/heating/src/main.js`
- `archive/heating/src/mqtt_app.js`

### archive/bed_heating

- `archive/bed_heating/css/background.css`
- `archive/bed_heating/css/bootstrap.min.css`
- `archive/bed_heating/css/slider.css`
- `archive/bed_heating/deploy.sh`
- `archive/bed_heating/images/fire.png` **Drive**
- `archive/bed_heating/images/fire_192.png` **Drive**
- `archive/bed_heating/index.html`
- `archive/bed_heating/js/Detector.js`
- `archive/bed_heating/js/bootstrap.bundle.min.js`
- `archive/bed_heating/js/bootstrap.min.js`
- `archive/bed_heating/js/mqttws31.min.js`
- `archive/bed_heating/manifest.json`
- `archive/bed_heating/src/main.js`
- `archive/bed_heating/src/mqtt_app.js`

### archive/leds_panel

- `archive/leds_panel/js/leds_panel/css/background.css`
- `archive/leds_panel/js/leds_panel/css/bootstrap.min.css`
- `archive/leds_panel/js/leds_panel/css/slider.css`
- `archive/leds_panel/js/leds_panel/deploy.sh`
- `archive/leds_panel/js/leds_panel/img/ocean.jpg` **Drive**
- `archive/leds_panel/js/leds_panel/img/ocean_full.jpg` **Drive**
- `archive/leds_panel/js/leds_panel/img/savana.jpg` **Drive**
- `archive/leds_panel/js/leds_panel/img/savana_full.jpg` **Drive**
- `archive/leds_panel/js/leds_panel/index.html`
- `archive/leds_panel/js/leds_panel/js/Detector.js`
- `archive/leds_panel/js/leds_panel/js/OrbitControls.js`
- `archive/leds_panel/js/leds_panel/js/bootstrap.bundle.min.js`
- `archive/leds_panel/js/leds_panel/js/bootstrap.min.js`
- `archive/leds_panel/js/leds_panel/js/mqttws31.min.js`
- `archive/leds_panel/js/leds_panel/js/three.min.js`
- `archive/leds_panel/js/leds_panel/serve.bat`
- `archive/leds_panel/js/leds_panel/src/main.js`
- `archive/leds_panel/js/leds_panel/src/mqtt_app.js`
- `archive/leds_panel/js/leds_panel/src/nodes_table.js`
- `archive/leds_panel/py/cfg.py`
- `archive/leds_panel/py/config_WassDell.json`
- `archive/leds_panel/py/leds_panel.py`
- `archive/leds_panel/py/mqtt.py`

### py/esp32

- `py/esp32/.gitignore`
- `py/esp32/cfg.py`
- `py/esp32/config.json`
- `py/esp32/config_WassDell.json`
- `py/esp32/config_mano.json`
- `py/esp32/esp32.py`
- `py/esp32/mqtt.py`

### archive/mesh_view

- `archive/mesh_view/.gitignore`
- `archive/mesh_view/Separate Rooms v8.stl` **Drive**
- `archive/mesh_view/Valery_Open.stl` **Drive**
- `archive/mesh_view/css/background.css`
- `archive/mesh_view/css/bootstrap.min.css`
- `archive/mesh_view/css/slider.css`
- `archive/mesh_view/deploy.sh`
- `archive/mesh_view/fonts/helvetiker_regular.typeface.json`
- `archive/mesh_view/house.json` **Drive**
- `archive/mesh_view/index.html`
- `archive/mesh_view/js/Detector.js`
- `archive/mesh_view/js/OrbitControls.js`
- `archive/mesh_view/js/STLLoader.js`
- `archive/mesh_view/js/bootstrap.bundle.min.js`
- `archive/mesh_view/js/bootstrap.min.js`
- `archive/mesh_view/js/jshue.js`
- `archive/mesh_view/js/mqttws31.min.js`
- `archive/mesh_view/js/three.min.js`
- `archive/mesh_view/js/three.module.js`
- `archive/mesh_view/readme.md`
- `archive/mesh_view/src/hue_app.js`
- `archive/mesh_view/src/main.js`
- `archive/mesh_view/src/mqtt_app.js`
- `archive/mesh_view/src/nodes_table.js`
- `archive/mesh_view/src/three_app.js`

### archive/graphql

- `archive/graphql/.gitignore`
- `archive/graphql/package-lock.json`
- `archive/graphql/package.json`
- `archive/graphql/readme.md`
- `archive/graphql/resolvers/index.js`
- `archive/graphql/schema/index.js`
- `archive/graphql/server.js`

### archive/home_status

- `archive/home_status/.gitignore`
- `archive/home_status/Dockerfile`
- `archive/home_status/cfg.py`
- `archive/home_status/config.json`
- `archive/home_status/home.py`
- `archive/home_status/mqtt.py`
- `archive/home_status/requirements.txt`

### archive/homeassistant

- `archive/homeassistant/auto_config/temperature.json`
- `archive/homeassistant/config/configuration.yaml`
- `archive/homeassistant/config/sensors/miflora.yaml`
- `archive/homeassistant/config/sensors/mvg.yaml`
- `archive/homeassistant/config/sensors/nrf_bathroom_tag.yaml`
- `archive/homeassistant/config/sensors/nrf_bedroom_tag.yaml`
- `archive/homeassistant/config/sensors/nrf_hallway.yaml`
- `archive/homeassistant/config/sensors/nrf_kitchen_tag.yaml`
- `archive/homeassistant/config/sensors/nrf_livingroom_tag.yaml`
- `archive/homeassistant/config/sensors/nrf_livingroom_window_tag.yaml`
- `archive/homeassistant/config/sensors/nrf_office_tag.yaml`
- `archive/homeassistant/config/www/custom_lovelace/mvg_card.js`
- `archive/homeassistant/integrations.md`

### archive/hover

- `archive/hover/.gitignore`
- `archive/hover/cfg.py`
- `archive/hover/config.json`
- `archive/hover/config_WassDell.json`
- `archive/hover/config_mano.json`
- `archive/hover/hover.py`
- `archive/hover/hover.service`
- `archive/hover/mqtt.py`

### js/telegraf

- `js/telegraf/.gitignore`
- `js/telegraf/config.json`
- `js/telegraf/hover_poll.js`
- `js/telegraf/logger.js`
- `js/telegraf/mqtt.js`
- `js/telegraf/package-lock.json`
- `js/telegraf/package.json`
- `js/telegraf/readme.md`
- `js/telegraf/secret_template.json`

### py/telegram

- `py/telegram/.gitignore`
- `py/telegram/hover_bot.py`
- `py/telegram/readme.md`

### archive/watchbots

- `archive/watchbots/.gitignore`
- `archive/watchbots/config.yaml`
- `archive/watchbots/config_loader.js`
- `archive/watchbots/fanout.js`
- `archive/watchbots/install`
- `archive/watchbots/logger.js`
- `archive/watchbots/mqtt.js`
- `archive/watchbots/package-lock.json`
- `archive/watchbots/package.json`
- `archive/watchbots/plan.md`
- `archive/watchbots/publishers/telegram.js`
- `archive/watchbots/readme.md`
- `archive/watchbots/secret_template.json`
- `archive/watchbots/watch_bots.png` **Drive**
- `archive/watchbots/watchbots.js`
- `archive/watchbots/watchbots.service`

### archive/lifx

- `archive/lifx/.gitignore`
- `archive/lifx/config.json`
- `archive/lifx/lifx.service`
- `archive/lifx/logger.js`
- `archive/lifx/mqtt.js`
- `archive/lifx/package-lock.json`
- `archive/lifx/package.json`
- `archive/lifx/readme.md`
- `archive/lifx/run.js`

### js/window_roll

- `js/window_roll/.gitignore`
- `js/window_roll/config.json`
- `js/window_roll/logger.js`
- `js/window_roll/mqtt.js`
- `js/window_roll/package-lock.json`
- `js/window_roll/package.json`
- `js/window_roll/readme.md`
- `js/window_roll/roll.js`
- `js/window_roll/roll.service`

### js/camera_lapse

- `js/camera_lapse/.gitignore`
- `js/camera_lapse/config.json`
- `js/camera_lapse/lapse.js`
- `js/camera_lapse/lapse.service`
- `js/camera_lapse/logger.js`
- `js/camera_lapse/mqtt.js`
- `js/camera_lapse/package-lock.json`
- `js/camera_lapse/package.json`
- `js/camera_lapse/readme.md`

### js/sonos

- `js/sonos/.gitignore`
- `js/sonos/Dockerfile`
- `js/sonos/install.sh`
- `js/sonos/readme.md`
- `js/sonos/sonos.service`

### archive/log.io

- `archive/log.io/README.md`
- `archive/log.io/input/file.json`
- `archive/log.io/input/log.io.file.service`
- `archive/log.io/run.sh`
- `archive/log.io/server/log.io.server.service`
- `archive/log.io/server/server.json`

### archive/nrf_mesh

- `archive/nrf_mesh/.gitignore`
- `archive/nrf_mesh/Dockerfile`
- `archive/nrf_mesh/cfg.py`
- `archive/nrf_mesh/config.json`
- `archive/nrf_mesh/config_WassDell.json`
- `archive/nrf_mesh/config_lifo.json`
- `archive/nrf_mesh/config_rfserv.json`
- `archive/nrf_mesh/config_webserv.json`
- `archive/nrf_mesh/doc/nrf_mqtt.gif` **Drive**
- `archive/nrf_mesh/doc/nrf_serial.gif` **Drive**
- `archive/nrf_mesh/list.py`
- `archive/nrf_mesh/mesh.py`
- `archive/nrf_mesh/mqtt.py`
- `archive/nrf_mesh/nrf_mesh.py`
- `archive/nrf_mesh/nrf_mesh.service`
- `archive/nrf_mesh/readme.md`
- `archive/nrf_mesh/requirements.txt`
- `archive/nrf_mesh/rf_uart.py`

### archive/rover

- `archive/rover/.gitignore`
- `archive/rover/py_rf_serial/.gitignore`
- `archive/rover/py_rf_serial/cfg.py`
- `archive/rover/py_rf_serial/cli.py`
- `archive/rover/py_rf_serial/config_WassDell.json`
- `archive/rover/py_rf_serial/mesh.py`
- `archive/rover/py_rf_serial/mqtt.py`
- `archive/rover/py_rf_serial/rf_uart.py`
- `archive/rover/py_rf_serial/run.bat`
- `archive/rover/readme.md`
- `archive/rover/run.bat`
- `archive/rover/test_epoch_fail/.gitignore`
- `archive/rover/test_epoch_fail/css/background.css`
- `archive/rover/test_epoch_fail/css/bootstrap.min.css`
- `archive/rover/test_epoch_fail/css/epoch.min.css`
- `archive/rover/test_epoch_fail/css/slider.css`
- `archive/rover/test_epoch_fail/index.html`
- `archive/rover/test_epoch_fail/js/Detector.js`
- `archive/rover/test_epoch_fail/js/OrbitControls.js`
- `archive/rover/test_epoch_fail/js/bootstrap.bundle.min.js`
- `archive/rover/test_epoch_fail/js/bootstrap.min.js`
- `archive/rover/test_epoch_fail/js/d3.min.js`
- `archive/rover/test_epoch_fail/js/epoch.min.js`
- `archive/rover/test_epoch_fail/js/mqttws31.min.js`
- `archive/rover/test_epoch_fail/js/three.min.js`
- `archive/rover/test_epoch_fail/main.js`
- `archive/rover/test_epoch_fail/mqtt_app.js`
- `archive/rover/test_epoch_fail/package-lock.json`
- `archive/rover/test_epoch_fail/package.json`
- `archive/rover/test_epoch_fail/rasp_deploy.sh`
- `archive/rover/test_epoch_fail/redme.md`
- `archive/rover/test_epoch_fail/serve.bat`
- `archive/rover/test_webclient/index.html`
- `archive/rover/test_webclient/plot.js`
- `archive/rover/web_plot/.gitignore`
- `archive/rover/web_plot/css/background.css`
- `archive/rover/web_plot/css/bootstrap.min.css`
- `archive/rover/web_plot/css/slider.css`
- `archive/rover/web_plot/deploy.sh`
- `archive/rover/web_plot/index.html`
- `archive/rover/web_plot/js/Detector.js`
- `archive/rover/web_plot/js/OrbitControls.js`
- `archive/rover/web_plot/js/bootstrap.bundle.min.js`
- `archive/rover/web_plot/js/bootstrap.min.js`
- `archive/rover/web_plot/js/mqttws31.min.js`
- `archive/rover/web_plot/js/three.min.js`
- `archive/rover/web_plot/main.js`
- `archive/rover/web_plot/mqtt_app.js`
- `archive/rover/web_plot/package-lock.json`
- `archive/rover/web_plot/package.json`
- `archive/rover/web_plot/readme.md`
- `archive/rover/web_plot/serve.bat`

### archive/overview

- `archive/overview/archetypes/default.md`
- `archive/overview/config.toml`
- `archive/overview/content/_index.md`
- `archive/overview/content/docs/_index.md`
- `archive/overview/content/docs/esp32/_index.md`
- `archive/overview/content/docs/esp32/led_bar.md`
- `archive/overview/content/docs/esp32/led_panel.md`
- `archive/overview/content/docs/grafana/_index.md`
- `archive/overview/content/docs/grafana/energy.md`
- `archive/overview/content/docs/grafana/environment.md`
- `archive/overview/content/docs/grafana/indoor.md`
- `archive/overview/content/docs/grafana/power.md`
- `archive/overview/content/docs/grafana/servers.md`
- `archive/overview/content/docs/heating.md`
- `archive/overview/content/docs/home3d.md`
- `archive/overview/content/docs/homeassistant.md`
- `archive/overview/content/docs/hover.md`
- `archive/overview/content/docs/openhab.md`
- `archive/overview/content/docs/shellies/PC.md`
- `archive/overview/content/docs/shellies/Sonos Front.md`
- `archive/overview/content/docs/shellies/Sonos Rear.md`
- `archive/overview/content/docs/shellies/TV.md`
- `archive/overview/content/docs/shellies/_index.md`
- `archive/overview/content/docs/shellies/bathroom.md`
- `archive/overview/content/docs/zigbee/_index.md`
- `archive/overview/content/docs/zigbee/graph.md`
- `archive/overview/content/docs/zigbee/lifo.md`
- `archive/overview/layouts/shortcodes/iframe.html`
- `archive/overview/resources/_gen/assets/scss/book.scss_50fc8c04e12a2f59027287995557ceff.content`
- `archive/overview/resources/_gen/assets/scss/book.scss_50fc8c04e12a2f59027287995557ceff.json`
- `archive/overview/resources/_gen/assets/scss/home/book.scss_50fc8c04e12a2f59027287995557ceff.content`
- `archive/overview/resources/_gen/assets/scss/home/book.scss_50fc8c04e12a2f59027287995557ceff.json`
- `archive/overview/static/favicon.png` **Drive**
- `archive/overview/static/js/svg-pan-zoom.min.js`

### archive/zigbee

- `archive/zigbee/README.md`
- `archive/zigbee/events.graphml` **Drive**
- `archive/zigbee/images/demo.gif` **Drive**
- `archive/zigbee/images/events.svg` **Drive**
- `archive/zigbee/images/startup.svg` **Drive**
- `archive/zigbee/py_to_dot/.gitignore`
- `archive/zigbee/py_to_dot/cfg.py`
- `archive/zigbee/py_to_dot/config.json`
- `archive/zigbee/py_to_dot/config_WassDell.json`
- `archive/zigbee/py_to_dot/mqtt.py`
- `archive/zigbee/py_to_dot/python3.cmd`
- `archive/zigbee/py_to_dot/requirements.txt`
- `archive/zigbee/py_to_dot/z2m_graph.py`
- `archive/zigbee/startup.graphml` **Drive**
- `archive/zigbee/zigbee2mqtt_calls.graphml` **Drive**

### archive/zigbee_graph_view

- `archive/zigbee_graph_view/.gitignore`
- `archive/zigbee_graph_view/css/background.css`
- `archive/zigbee_graph_view/css/bootstrap.min.css`
- `archive/zigbee_graph_view/deploy.sh`
- `archive/zigbee_graph_view/favicon.ico` **Drive**
- `archive/zigbee_graph_view/index.html`
- `archive/zigbee_graph_view/js/Detector.js`
- `archive/zigbee_graph_view/js/bootstrap.bundle.min.js`
- `archive/zigbee_graph_view/js/bootstrap.min.js`
- `archive/zigbee_graph_view/js/d3-graphviz.min.js`
- `archive/zigbee_graph_view/js/d3.min.js`
- `archive/zigbee_graph_view/js/mqttws31.min.js`
- `archive/zigbee_graph_view/js/viz.js`
- `archive/zigbee_graph_view/manifest.json`
- `archive/zigbee_graph_view/package-lock.json`
- `archive/zigbee_graph_view/package.json`
- `archive/zigbee_graph_view/src/main.js`
- `archive/zigbee_graph_view/src/mqtt_app.js`

### py/thread_tags

- `py/thread_tags/.gitignore`
- `py/thread_tags/Dockerfile`
- `py/thread_tags/cfg.py`
- `py/thread_tags/config.json`
- `py/thread_tags/config_matter.json`
- `py/thread_tags/config_silent.json`
- `py/thread_tags/mqtt.py`
- `py/thread_tags/requirements.txt`
- `py/thread_tags/setup.sh`
- `py/thread_tags/thread_tags.py`
- `py/thread_tags/thread_tags.service`
- `py/thread_tags/thread_tags_homeassistant.py`
- `py/thread_tags/thread_tags_mqtt.py`
- `py/thread_tags/utils.py`

### Thread and Pi install

- `get_raspi.sh`
- `matter/form.sh`
- `setup.sh`
- `setup_border_router.sh`
- `setup_thread_services.sh`

### py/energy

- `py/energy/.gitignore` **Drive**
- `py/energy/.ipynb_checkpoints/df_timing-checkpoint.ipynb` **Drive**
- `py/energy/.ipynb_checkpoints/energy_analysis-checkpoint.ipynb` **Drive**
- `py/energy/.ipynb_checkpoints/energy_days_months-checkpoint.ipynb` **Drive**
- `py/energy/collect_months.py` **Drive**
- `py/energy/df_timing.ipynb` **Drive**
- `py/energy/energy_analysis.ipynb` **Drive**
- `py/energy/energy_config.json` **Drive**
- `py/energy/energy_days_months.ipynb` **Drive**
- `py/energy/energy_utils.py` **Drive**
- `py/energy/requirements.txt` **Drive**
- `py/energy/run_jupyter.cmd` **Drive**
- `py/energy/utils.py` **Drive**

### design

- `design/bed_heating.png` **Drive**
- `design/devices.png` **Drive**
- `design/esp_32_bed_heater.png` **Drive**
- `design/forum.png` **Drive**
- `design/heat_windows.png` **Drive**
- `design/home automation devices.graphml` **Drive**
- `design/home automation devices.svg` **Drive**
- `design/home automation.graphml` **Drive**
- `design/home automation.svg` **Drive**
- `design/home-next.gif` **Drive**
- `design/hover_chat.png` **Drive**
- `design/hugo_md_file.png` **Drive**
- `design/hugo_menu.png` **Drive**
- `design/hugo_shortcodes.png.png` **Drive**
- `design/led_panel_app.jpg` **Drive**
- `design/ledpanel.jpg` **Drive**
- `design/meta_website.png` **Drive**
- `design/openthread environment.graphml` **Drive**
- `design/openthread environment.svg` **Drive**
- `design/shelly_status.png` **Drive**
- `design/smart_home_3d.png` **Drive**
- `design/software.png` **Drive**
- `design/website.webp` **Drive**

### py/influx, old tools

- `py/influx/Dockerfile`
- `py/influx/backup.sh`
- `py/influx/backup_config.json`
- `py/influx/check_influx.py`
- `py/influx/check_pandas_Flora1.py`
- `py/influx/config.json`
- `py/influx/config_lifo.json`
- `py/influx/config_ryzen.json`
- `py/influx/copy_series.sh`
- `py/influx/csv_2_import.py`
- `py/influx/drop_measurements.sh`
- `py/influx/export_csv.sh`
- `py/influx/influx_mqtt.service`
- `py/influx/influx_to_pandas_pkl.py`
- `py/influx/influx_utils.py`
- `py/influx/inject_pandas_mismatch.py`
- `py/influx/inject_timestamp_c_long_fail.py`
- `py/influx/measurements.json`
- `py/influx/measurements_silent.json`
- `py/influx/mqtt_info.json`
- `py/influx/nrf_mesh_info.json`
- `py/influx/restore.sh`
- `py/influx/salon_mqtt_info.json`
- `py/influx/setup.sh`
- `py/influx/test.py`
- `py/influx/test.sh`

### Docker and nginx era

- `compose.yaml`
- `example_run_docker.sh`
- `example_start_services.sh`
- `nginx/.gitignore`
- `nginx/nginx.conf`
- `readme-docker-compose.md`

### zigbee2mqtt

- `zigbee2mqtt/data/configuration.yaml`
- `zigbee2mqtt/data/database.db`

### Small leftovers

- `.vscode/launch.json`
- `.vscode/settings.json`
- `js/pc_control/Dockerfile`
- `js/pc_control/logger-prev.js`
- `js/pc_control/reboot.js`
- `manifest.json`
- `py/blink/blink_create_credentials.py`
- `py/blink/list_cameras.py`
- `py/blink/time_image.py`
- `py/blink/utils.py`
- `py/hue/setup.sh`
- `py/hue/unused.py`
- `readme-wifi.md`
- `requirements.txt`
- `status.sh`

### esphome

- `esphome/.gitignore`
- `esphome/activate.bat`
- `esphome/bedroom-env/.gitignore`
- `esphome/bedroom-env/config.yaml`
- `esphome/mini/.gitignore`
- `esphome/mini/config.yaml`
- `esphome/pm-c3/config.yaml`
- `esphome/pm-ttgo/.gitignore`
- `esphome/pm-ttgo/config.yaml`
- `esphome/pms-mini/.gitignore`
- `esphome/pms-mini/config.yaml`
- `esphome/readme.md`
- `esphome/requirements.txt`
- `esphome/sdcx-mini/.gitignore`
- `esphome/sdcx-mini/config.yaml`

### archive/home-web

- `archive/home-web/README.md`
- `archive/home-web/home-web.service`
