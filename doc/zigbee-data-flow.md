# Zigbee data flow

This page describes how a Zigbee reading travels from a device to InfluxDB, the Home API and Home Console, and how commands travel back. Read it before changing a Zigbee2MQTT extension or converter, the Influx writer, or a Home API module that consumes Zigbee data.

Everything runs on Silent. The source for each component is in this repository, and the runtime location is listed in [Where things live](#where-things-live).

## Overview

![Zigbee devices send frames to the coordinator. Zigbee2MQTT decodes each frame (stage 1), converts it to named fields (stage 2) and merges it into the cached device state (stage 3). Our extensions read stages 1 and 2. Everything goes through the Mosquitto broker to the Influx writer, Home API, reporting reconciler and PC control. Commands and bridge requests travel back through the broker.](zigbee-data-flow.svg)

## The three stages of one reading

Zigbee2MQTT exposes a reading at three stages. Each stage gives a different answer to the question "what did the device just send?". Choose the stage deliberately.

| Stage | How to read it | Contains | Trust it for |
| --- | --- | --- | --- |
| **1. Raw frame** | `eventBus.onDeviceMessage` in an extension | The cluster, frame type (`attributeReport`, `readResponse`, …) and raw attribute values of exactly one received frame. Values are unscaled: for example, `rmsCurrent` is in device units before the divisor is applied. | Proof that the device sent something now. Values that need no scaling, and model-specific attributes that converters drop. |
| **2. Converted payload** | `eventBus.onPublishEntityState` in an extension | Named, scaled fields such as `power`, `current` and `temperature`, produced by the device definition's converters from that frame. Only the fields of this message. | Fresh values in engineering units, provided the converter publishes them faithfully. See [Converter behaviour](#converter-behaviour). |
| **3. Merged MQTT state** | Subscribe to `lzig/<friendly name>` | The converted fields merged into the cached device state (`cache_state: true`), plus `last_seen` and `linkquality`. Every message repeats every cached field. | The current value of a field for display or control. **Never as evidence of freshness**: a field can sit unchanged in the cache for hours after the device stopped sending it. |

Our extensions exist to publish stages 1 and 2 on MQTT, so consumers outside Zigbee2MQTT never infer freshness from stage 3.

## Our code inside Zigbee2MQTT

Extensions observe and publish. They never change what Zigbee2MQTT publishes on `lzig/<name>`. One extension, `shelly_valve_delivery.js`, also repeats commands to a sleepy valve. The external converter is the one place where we change how Zigbee2MQTT decodes a device.

| File in `zigbee2mqtt/` | Kind | Reads | Publishes | Used by |
| --- | --- | --- | --- | --- |
| `telemetry_observer.js` | extension | Stage 2 for all devices: `power`, `energy`, `total_energy`, `current`, `voltage`, `state`, `contact`, `action`, `battery`, `temperature`, `humidity`, `pressure`, `illuminance`, `device_temperature`. Stage 1 for radiator valve thermostat attributes (SPZB0001 and Shelly BLU TRV). | `lzig/telemetry/observation` with `ieee`, `observedAtMs`, `fields` and `source`. A retained heartbeat on `lzig/telemetry/observer` every 60 s. | Influx writer (socket power and energy, contacts, actions, battery, heating). Home API Health (field ages). |
| `battery_voltage_telemetry.js` | extension | Stage 1: battery voltage carried by a spontaneous frame | `lzig/battery-observation/<ieee>` | Influx writer (`battery_observation`) |
| `office_valve_attributes.js` | extension | Stage 1: Eurotronic SPZB0001 and Shelly BLU TRV frames | `lzig/valve-diagnostics/<room>/…` and `…/recovery/…` | Home API heating controls and valve recovery |
| `shelly_valve_delivery.js` | extension | `/set` and `/get` for Shelly BLU TRVs, their converter delivery record and thermostat frames | Nothing on MQTT. It repeats the command or read inside Zigbee2MQTT every 3 s until the valve confirms, for at most 2 minutes. | Heat Cut, Home API, every other sender |
| `pc_socket_observation.js` | extension | Stage 1: PC socket electrical frames | `lzig/pc-observation` | PC control (fresh-power cutoff) |
| `tuya_plug_immediate_zero.js` | external converter | Not applicable | Changes stage 2 for four plugs. See below. | All stage 2 and stage 3 consumers |

Tests live next to the source as `*.test.cjs` and run with `node --test`.

## Converter behaviour

Converters come from `zigbee-herdsman-converters`, which ships with Zigbee2MQTT. A converter can hold back, synthesize or drop values. Such behaviour changes stages 2 and 3 but never stage 1.

**Zero hold on Tuya metering plugs.** The stock `TS011F_plug_1` converter, which also covers the `NAS-WR01B` white label, publishes non-zero power, current and voltage immediately. A zero is held back for 2 × the saved minimum report interval + 1 s, and every new report restarts the hold. With our 600 s `rmsCurrent` minimum, a steady zero current was never published, and zero power arrived about 61 s late. The stock converter also writes `power: 0` while the relay is OFF, even when the plug did not report power.

`tuya_plug_immediate_zero.js` removes both behaviours for our plugs. It reuses the stock definition and replaces only that converter with the standard `fz.electrical_measurement`, so each reported value is published as received. It matches `TS011F` with manufacturer `_TZ3000_w0qqde0g` or `_TZ3000_gjnozsaz`, at fingerprint priority -2. That covers the TV, Entrance, Wi-Fi mesh and Sonos Front sockets. The washing machine plug shares `_TZ3000_w0qqde0g` but matches a `TS011F_plug_3` fingerprint with priority -1, so it keeps its stock polled definition. Model, options and definition version are inherited, so loading the converter does not reconfigure the plugs. In `lzig/bridge/devices`, the four plugs show `"source": "external"`.

After a Zigbee2MQTT upgrade, confirm that the log contains `Loaded external converter 'tuya_plug_immediate_zero.js'`. If the stock definition changes shape, the converter refuses to load and the plugs fall back to the zero hold.

## MQTT topics

All Zigbee topics use the base topic `lzig`.

| Topic | Producer | Retained | Meaning |
| --- | --- | --- | --- |
| `lzig/<friendly name>` | Zigbee2MQTT | yes | Merged device state (stage 3) |
| `lzig/<friendly name>/set`, `/get` | Home API, PC control | no | Device command or read request, for example relay state or valve setpoint |
| `lzig/bridge/devices` | Zigbee2MQTT | yes | Registry: IEEE address, model, definition, endpoints, configured reporting |
| `lzig/bridge/state`, `lzig/bridge/event` | Zigbee2MQTT | state yes | Bridge online state; joins, leaves, interviews |
| `lzig/bridge/request/…`, `lzig/bridge/response/…` | Home API, reconciler; Zigbee2MQTT | no | Network map, interview, configure, reporting configure and read, options, health check. Matched by `transaction`. |
| `lzig/telemetry/observation` | `telemetry_observer.js` | no | One fresh observation per converted message (stage 2), or per thermostat frame (stage 1) |
| `lzig/telemetry/observer` | `telemetry_observer.js` | yes | Observer heartbeat |
| `lzig/battery-observation/<ieee>` | `battery_voltage_telemetry.js` | no | Battery voltage from a spontaneous frame |
| `lzig/valve-diagnostics/<room>/…` | valve extensions | yes | Per-room valve readings and recovery evidence |
| `lzig/pc-observation` | `pc_socket_observation.js` | no | PC socket power from actual frames |

## Consumers

### Influx writer

`py/influx/influx_client.py` passes every message to `py/influx/telemetry_storage.py` first. The storage rules come from [telemetry-policy.yaml](../telemetry-policy.yaml).

- **Zigbee sockets and meters** are stored only from `lzig/telemetry/observation`. Their own `lzig/<name>` topics are consumed and ignored, so cached values never become new samples. Power is stored as the 30 s window maximum and energy as the last value per 60 s window. Empty windows are omitted. Current, voltage, link quality and internal temperature are not stored.
- **Valves:** `lzig/<valve>` state is ignored. Thermostat observations become `heating_observation` (temperatures always as floats), and `/set` commands become `heating_command`.
- **Contacts, actions and battery percentage** come from observations.
- **Battery voltage** comes from `lzig/battery-observation/<ieee>`.
- **Other Zigbee devices**, such as temperature and humidity sensors, are still written from `lzig/<name>` by `construct_lzig`. The measurement is chosen by field (`temperature` → `weather`, `linkquality` or `contact` → `network`). Stale `last_seen` and retained messages are discarded.

### Home API

`home-api/server.py` subscribes to:

- the device state topics configured for lights, outlets and socket monitors, which provide live state and power on Home Console;
- the bridge registry, responses, observations and valve diagnostics topics.

| Module | Zigbee inputs | Output |
| --- | --- | --- |
| `state.py`, `lighting.py` | `lzig/<name>` merged state | Live light, outlet and socket power; `/set` commands |
| `device_health.py` | `lzig/bridge/devices`, `lzig/telemetry/observation`, network map responses, Zigbee2MQTT `state.json` (link quality), and the `zigbee2mqtt.service` journal (contact frames and a 24 h seed of field times after a restart) | Health snapshot, field ages and contracts, parent scan, interview and configure requests. Persists `zigbee-parents.json` and `zigbee-fields.json`. |
| `heating_control.py`, `radiator_health.py` | `lzig/valve-diagnostics/…`, `lzig/bridge/event`, `/set` | Heating controls and valve recovery |
| `zigbee_health.py` | `lzig/bridge/response/health_check` | Coordinator and bridge health |
| `zigbee_join.py` | `lzig/bridge/info`, `lzig/bridge/event`, `lzig/bridge/response/permit_join` | Bounded join window through one router, and the devices that joined |
| `battery_monitor.py`, `battery_detection.py` | Battery topics and InfluxDB history | Batteries screen |
| `socket_history.py`, `room_history.py` | InfluxDB | History charts |
| `window_drops.py` | InfluxDB window-side temperature and contacts | Window warnings, recomputed on request |

Health field contracts come from `health_field_contracts` and `socket_reporting_profiles` in [telemetry-policy.yaml](../telemetry-policy.yaml).

### Reporting reconciler

`zigbee2mqtt/apply_telemetry_policy.py` runs as `telemetry-policy.service`. It reads `lzig/bridge/devices` and applies the reporting intervals and device options from [telemetry-policy.yaml](../telemetry-policy.yaml) through `lzig/bridge/request/device/reporting/configure` and `…/options`. It reads the result back. It runs when a device is interviewed and audits all saved settings hourly. It only adjusts reporting rules already saved for a device and never removes one.

### PC control

`js/pc_control/pc.js` runs as `pc_power.service`. It reacts to button actions on `lzig/<button>`, switches the PC and Sonos sockets, and reads the PC relay with `/get`. It uses `lzig/pc-observation` to decide when the PC has actually shut down.

## Commands back to devices

Commands use the same broker in the other direction. Zigbee2MQTT turns them into ZCL frames.

- **Device state:** the Home API and PC control publish to `lzig/<name>/set`, and PC control reads its relay with `lzig/<name>/get`.
- **Bridge operations:** the Home API sends network map, interview and configure requests. The reconciler sends reporting configure and read, and options. Each request carries a `transaction` and is answered on `lzig/bridge/response/…`.

## Where things live

| Component | Source in this repository | Runtime on Silent |
| --- | --- | --- |
| Zigbee2MQTT | Not applicable | `~/.local/share/zigbee2mqtt-staging/2.14.4/app`, data in `…/live-data` (`configuration.yaml`, `database.db`, `state.json`) |
| Extensions | `zigbee2mqtt/*.js` | `…/live-data/external_extensions/` |
| External converter | `zigbee2mqtt/tuya_plug_immediate_zero.js` | `…/live-data/external_converters/` |
| Influx writer | `py/influx/`, `telemetry-policy.yaml` | `~/.local/share/influx-mqtt/current` (release per deploy) |
| Reconciler | `zigbee2mqtt/apply_telemetry_policy.py` | Runs from `~/raspi` |
| Home API | `home-api/` | `~/.local/share/home-automation-api/runtime` |
| PC control | `js/pc_control/` | Runs from `~/raspi` |

To deploy an extension or the external converter, install the reviewed file from `~/raspi` into its runtime folder. Back up the previous file, then restart the bridge with an empty message on `lzig/bridge/request/restart`. For the observer, `py/influx/user/deploy-telemetry.sh` does this together with an Influx writer release. Loading code over MQTT is disabled on Silent (see below). The full procedure is in [zigbee2mqtt/README.md](../zigbee2mqtt/README.md).

## What we customise in Zigbee2MQTT

| Customisation | Where | Purpose |
| --- | --- | --- |
| External extensions | `live-data/external_extensions/` | The five observers listed in [Our code inside Zigbee2MQTT](#our-code-inside-zigbee2mqtt) |
| External converter | `live-data/external_converters/` | Immediate zero readings for four Tuya plugs |
| Patch to Zigbee2MQTT itself | `…/2.14.4/local-extensions-only.patch`, applied to `app/dist/extension/externalJS.js` | Silent's broker accepts anonymous clients, so the patch stops MQTT clients from adding, replacing or removing extension and converter code. Only files in the folders are loaded. Reapply and verify it after every Zigbee2MQTT upgrade. [Migration record](https://github.com/VectorMind/electro-context/blob/main/plans/2026-12/13/zigbee2mqtt-migration/plan.md) |
| Service drop-in | `/etc/systemd/system/zigbee2mqtt.service.d/90-staged-2.14.4.conf` | Runs the staged 2.14.4 install with its own Node and data folder, instead of `/opt/zigbee2mqtt` |
| Per-device options | `live-data/configuration.yaml` | `measurement_poll_interval: 30` on the six polled plugs, `debounce: 0.5` on three devices, `retain` and `optimistic` flags, a 2-entry `blocklist`. External JS is enabled with `advanced.enable_external_js`. |

`/opt/zigbee2mqtt/data` is the frozen pre-migration 1.x data folder and is not used by the running service. The `./z2m` backup and restore tools resolve the live folder from the service environment.

## Rules for new consumers

- Judge freshness from stage 1 or stage 2: `lzig/telemetry/observation` or a dedicated extension topic. Do not judge it from `lzig/<name>`, `last_seen` or retained messages.
- Treat a missing field in a converted payload as "not published", which may differ from "not sent". Check stage 1 before concluding that a device stopped reporting.
- Keep extensions passive. They observe and publish, and do not send device commands.
- Only publish a value that a frame carried. Do not fill in a value the device did not report.
- Before overriding a converter, check its fingerprint against every device in `database.db`, and keep the inherited definition version so the device is not reconfigured.
