# Matter to MQTT bridge

Publishes Matter devices on MQTT in the style of Zigbee2MQTT, so the home services can use them the way they use Zigbee devices. Zigbee2MQTT and its `lzig` topics are not touched.

Status on 2026-12-29: written and tested with a simulated device. Not installed on Silent, and no real device has been connected.

Two processes, both Node.js 22.13 or newer:

| Process | Source | Task |
| --- | --- | --- |
| `matter-server` | npm package of the [Open Home Foundation](https://github.com/matter-js/matterjs-server) | Pairs devices, keeps their connections, updates firmware, has a dashboard on port 5580 |
| `matter-bridge` | `src/` | Turns its WebSocket messages into MQTT topics and back |

They are separate so that a restart of the bridge does not cut the connections to sleeping sensors. The versions are pinned in `package.json`. Update `matter-server` and `@matter-server/ws-client` together.

## Topics

| Topic | Retained | Content |
| --- | --- | --- |
| `matter/<name>` | yes | Current state with Zigbee2MQTT's field names and `last_seen`. A button press adds `action` to an unretained message |
| `matter/<name>/availability` | yes | `{"state":"online"}` or `offline` |
| `matter/<name>/set` | no | `state`, `occupied_heating_setpoint`, `system_mode` |
| `matter/telemetry/observation` | no | Only what the device just sent: `id`, `name`, `model`, `observedAtMs`, `fields`, `source` |
| `matter/bridge/state` | yes | `offline` also when the Matter Server is gone |
| `matter/bridge/devices` | yes | Id, name, model, firmware, availability and fields of each device |
| `matter/bridge/event` | no | `device_joined`, `device_leave`, `set_failed` |
| `matter/bridge/request/<command>` | no | Answered on `matter/bridge/response/<command>` with the same `transaction` |

| Request | Payload |
| --- | --- |
| `device/commission` | `{"code": "<pairing code>", "name": "office weather"}` |
| `device/rename` | `{"id": "<name or id>", "to": "<new name>"}` |
| `device/remove`, `device/interview` | `{"id": "<name or id>"}` |
| `health_check` | `{}` |

Like Zigbee2MQTT, the bridge obeys every client of the broker, and Silent's broker accepts anonymous clients.

## Freshness

- A Matter device sends a value when it changes. If nothing changes, its connection stays alive without data. So an old `last_seen` is normal, and **availability** tells whether the device is still there.
- A value from the server's memory is never published as an observation. A value that changed while the bridge was stopped is, with the time of the restart.
- A contact also sends an event for each opening and closing, if it supports that. The bridge publishes these as observations, even if the window was closed again within the same report. Late events never replace the current state.
- A button press older than 10 s is stored as an observation but not published as a command.
- The bridge reports what arrives. It cannot repair a sensor whose reports get stuck on the way, see the [risks in the plan](https://github.com/VectorMind/electro-context/blob/main/plans/2026-12/29/matter-thread-integration/plan.md#risks-that-shape-the-plan).

## Names

Names are kept in `devices.json` in the state folder and need a backup, as does the storage of the Matter Server, which holds the keys of all devices. A device keeps its name and id when it is paired again.

## Tests

```bash
cd matter/bridge && npm ci && npm test
```

The end-to-end test starts the real Matter Server, the bridge, a broker and a [simulated device](test/simulated-device.mjs), and takes about 10 s. The device joins over the local network, so Bluetooth and Thread are not covered. It is skipped on a machine without IPv6.

## Install

The user services are in `user/`. They are prepared and have never run on Silent. The order of the steps, including the border router, is in the [plan](https://github.com/VectorMind/electro-context/blob/main/plans/2026-12/29/matter-thread-integration/plan.md).
