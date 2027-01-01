# Grafana dashboards

What the dashboards on silent show, as read on 2027-01-01 from Grafana 13.4.1. They change often and live only in Grafana's database, so this page describes them instead of copying them. It is enough to build most of them again. Update it when a dashboard appears, disappears or gets another purpose, not for every edit.

The exact state is in the [backup of Grafana's database](../plans/2026-12/27/silent-backup/plan.md). Older JSON exports from 2023 are in [git history](https://github.com/HomeSmartMesh/home-automation/tree/c9a847a/grafana/provisioning/dashboards).

## Setup

- Dashboards are made by hand in the browser. Grafana loads no file from this repository.
- `/etc/grafana/grafana.ini`: visitors read without signing in, as `Viewer` of `Main Org.`, and pages may be embedded in other pages.
- No alert rules, variables or plugins. Warnings come from [alerts](../alerts/README.md).

| Data source | Type | Used for |
| --- | --- | --- |
| `InfluxDB`, default | InfluxDB with Flux, organization `hsm`, bucket `mqtt` | The home |
| `Telegraf` | The same with bucket `telegraf` | silent itself |
| `Loki` | Loki | Logs |

Each InfluxDB source needs its own read token.

## How the panels are built

Nearly every panel is this query with another filter:

```flux
from(bucket: "mqtt")
  |> range(start: v.timeRangeStart, stop: v.timeRangeStop)
  |> filter(fn: (r) => r.room == "kitchen" and r._field == "temperature")
  |> aggregateWindow(every: v.windowPeriod, fn: mean, createEmpty: false)
```

- **Tags:** `room`, `name`, `function`, `group`, `model`. Zigbee devices have the group `lzig`.
- **Functions:** `weather` is room climate, `heat-weather` a sensor on the radiator, `heat` a radiator valve. Others are `environment`, `socket`, `contact`, `switch` and `button`.
- **Room temperature:** leave out `heat-weather`, or the radiator counts as the room. Don't ask for `function == "weather"` alone: the bathroom sensor reports as `weather-weather`.
- **Power:** leave out the measurement `network`. The writer uses it for messages without a temperature or a current, such as from buttons and contacts.
- **Curves:** plain lines, one panel per row over the full width, no stacking. In heating curves the radiator is red, the valve light red and the setpoint grey.
- **Tiles:** last value, colored, with a small curve behind it, and means over 1 hour.

## Dashboards

| Folder | Dashboard | Range | Shows |
| --- | --- | --- | --- |
| Rooms | Bathroom, Bedroom, Hallway, Kitchen, Livingroom, Office | 24 h, Bedroom 6 h | Curves of temperature, humidity and power of one room. Details [below](#rooms) |
| General | All rooms (starred) | 2 days | Temperature and humidity of all rooms, one curve each |
| General | Power (starred) | 2 days | Three panels of `power`: living room, high power devices by name (washing machine, dryer, microwave, dish washer), and all others except the kitchen |
| General | Heating | 6 h | Office, bedroom and living room: `temperature`, `local_temperature` and `current_heating_setpoint` in one panel each |
| General | Home | 24 h | Temperature tiles for office, living room and balcony, a bar for the bedroom from 10 to 40 °C, and a list of starred and recent dashboards |
| General | Batteries Percent | 30 days | `battery` of all Zigbee devices, in percent. One panel for devices that send a temperature (measurement `weather`), one for the others (`network`) |
| General | Batteries Voltage | 30 days | The same with `voltage` divided by 1000 |
| General | PC Silent | 24 h, refresh 10 s | Internet ping loss and time, CPU (100 minus `usage_idle`), memory, disk `/`, dead processes |
| Status | Teamperature (spelled so) | 24 h | One temperature tile per room and the balcony |
| Status | Heating | 24 h | One row per room: temperature, `pi_heating_demand` from 0 to 100 %, and how much warmer the radiator is than the room |
| Status | Overview | 24 h | One row per room: temperature, humidity and heating demand |
| Logs | Smart Home | 15 min | Per service a bar chart `count_over_time({unit="hue.service"}[5m])` above its log. Services: heat_cut, pc_power, zigbee2mqtt, hue |

### Rooms

- **Livingroom** also shows the balcony in temperature and humidity.
- **Kitchen** uses the maximum for power instead of the mean, so short peaks stay visible.
- **Bathroom** adds energy in kWh, and humidity turns red from 70 %.
- **Bedroom** adds the heating curves. Its power is the device `poster socket`.
- **Office** temperature puts five curves together: room, radiator and window sensor, and the temperature and setpoint of the valve.

### Radiator warmer than the room

Take the `heat-weather` temperature and the room temperature as 1 hour means, join them on `_time` and `room`, and subtract. Bedroom uses the room sensor, living room and office use `local_temperature` of the valve. Scale 0 to 30 °C.

## Not worth rebuilding

These had no data on 2027-01-01:

- **Thread Sensortags**, and **Air** except its humidity panel: their sensors are retired or silent, see [history](../doc/history/README.md).
- **Thingy 53**: last value on 2026-12-12. Its air quality and light panels in Overview, Bathroom and All rooms are empty too. Air quality (`iaq`) was green up to 80, yellow to 150, orange to 200, then red, and purple from 300.
- **Rovi**: a robot in the bucket `ros`, with battery, speed and motion sensors. No data for a year.
- **Test**: Grafana's sample data.
- The panels for `watchbots` and `astro` in Smart Home.

Two panels need a repair when somebody works on them. Power looks for the washing machine and the dryer under their old Shelly names, but they are `washing machine socket` and `dryer socket` now. Humidity of the hallway in Overview asks for a retired sensor by name instead of the room.
