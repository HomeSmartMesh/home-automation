# Our own ESP32 devices

2018 to 2022. None of the services here runs. The firmware is in [esp32_iot](https://github.com/HomeSmartMesh/esp32_iot). The air quality sensors with ESPHome have [their own page](esphome-sensors.md).

## Bed heater

An ESP32 switched a heating blanket in steps, behind a Shelly 1PM as a safe way to cut the power.

| Topic | Direction | Content |
| --- | --- | --- |
| `esp/bed heater/1h` | to the device | Level 0 to 10, for one hour |
| `esp/bed heater/heating` | from the device | Current level |
| `esp/bed heater/timer` | from the device | Time left in steps of 10 s, so 360 is one hour |
| `esp/bed heater/status` | from the device | Status |
| `shellies/shelly1pm-C45303/relay/0/command` | to the Shelly | `on`, `off` |

A button added 4 on a click, took 4 away on hold, and switched off on a double click. The service changed its own idea of the level at once, without waiting for the device, so fast clicks counted.

Code: page [`archive/bed_heating`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/bed_heating), button [`py/esp32`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/py/esp32)

## LED panel

A panel of LEDs named `curvy`, with effects computed on the device.

| Topic | Content |
| --- | --- |
| `esp/curvy/pixels/all` | `{"red": 0, "green": 0, "blue": 25}` |
| `esp/curvy/pixels/one` | the same with `"index": 3` |
| `esp/curvy/pixels/list` | `{"leds": [r, g, b, r, g, b, ...]}` |
| `esp/curvy/panel` | `{"action": "off"}`, or `flash` or `wave` with `duration_ms`, `r`, `g`, `b`, and for `wave` also `freq` and `length` |

Two waves in opposite directions made the nicest effect, called Ocean: `off` first, then after 0.5 s green `#000A00` with `freq` 0.2, and after another 0.5 s blue `#00000A` with `freq` -0.3, both with `length` 16 for three hours. Very dark colours are bright enough.

Code: [`archive/leds_panel`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/leds_panel)

## LED strip as a gauge

Seven LEDs on `esp/rgb led/list` showed a percentage from `status/percent`, or the bed temperature from 17 to 30 °C. The LED at the border is mixed from both colours, so seven LEDs show more than seven steps.

Code: [`py/esp32`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/py/esp32)

## Time lapse camera

An ESP32 camera published JPEG pictures on `esp/camera/jpg`. A Node.js service wrote each message into a file named after the time. The MQTT message is the picture itself, without any text encoding.

Code: [`js/camera_lapse`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/js/camera_lapse)
