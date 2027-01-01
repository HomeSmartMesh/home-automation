# Air quality sensors with ESPHome

March 2024. Six small ESP32 boards. All are gone, as the owner said on 2027-01-01.

## Bring one back

```bash
python -m venv venv && . venv/bin/activate && pip install wheel esphome
esphome run <device>/config.yaml
```

Put `mqtt_broker`, `wifi_ssid`, `wifi_password` and `wifi_ap_password` into a `secrets.yaml` beside it. Start from this, and add one sensor from the table:

```yaml
esphome:
  name: sdcx-mini
esp32:
  board: esp32dev
  framework:
    type: arduino
i2c:
  scl: 16
  sda: 17
mqtt:
  broker: !secret mqtt_broker
  discovery: false
  topic_prefix: esphome/sdcx-mini/air
sensor:
  - platform: scd4x
    co2:
      name: "Workshop CO2"
      state_topic: esphome/sdcx-mini/air/co2
    measurement_mode: single_shot
ota:
  password: ""
wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  ap:
    ssid: "Fallback Hotspot"
    password: !secret wifi_ap_password
captive_portal:
```

This is for the ESPHome version of 2024. A newer one may want small changes, for example in `ota`.

| Device | Board | Sensor | Pins | Topics under `esphome/` |
| --- | --- | --- | --- | --- |
| `bedroom-env` | ESP32-C3 | SGP30 `0x58`, BH1750 `0x23`, BME280 `0x76` | SCL 10, SDA 1 | `bedroom env/co2_eq`, `tvoc`, `light`, `temperature`, `pressure`, `humidity` |
| `mini` | ESP32 | BME280 `0x76` | SCL 16, SDA 17, 400 kHz | `mini-env/temperature`, `pressure`, `humidity` |
| `sdcx-mini` | ESP32 | SCD4x for CO2, BME280 `0x76` | SCL 16, SDA 17 | `sdcx-mini/air/co2`, `sdcx-mini/env/temperature`, `humidity`, `pressure` |
| `pms-mini` | ESP32 | PMS5003T, as `pmsx003` of type `PMSX003` | UART TX 17, RX 21, 9600 baud | `pms5003t/air/pm1`, `pm25`, `pm10`, `pms5003t/env/temperature`, `humidity` |
| `pm-ttgo` | TTGO ESP32 | SDS011 | UART TX 27, RX 26, 9600 baud | `nova-air/air/pm25`, `pm10` |
| `pm-c3` | ESP32-C3 | SDS011 | UART TX 10, RX 1 | Same as `pm-ttgo` |

## What we learned

- The SDS011 gave no data on the ESP32-C3, so it moved to the TTGO board.
- The SCD4x measures better when it knows the air pressure. Give the BME280 pressure an `id` and name it in `ambient_pressure_compensation_source`.
- `pm-ttgo` also sent its PM10 value to an e-paper display on `esp/epaper/service` every 10 minutes.
- **InfluxDB:** the writer needs the topic form `esphome/<name>/<measurement>/<field>`. `bedroom-env` and `mini` have one part less, so their values are not stored. [influx_client.py](../../py/influx/influx_client.py) still has this code.

Code: [`esphome`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/esphome)
