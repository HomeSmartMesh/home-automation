# Matter to MQTT bridge

Publishes Matter devices on MQTT in the style of Zigbee2MQTT, so the home services can use them the way they use Zigbee devices. Zigbee2MQTT and its `lzig` topics are not touched.

Status on 2026-12-30: the Matter Server and the bridge run on Silent, without a device. All tests pass there with a simulated device. The [border router](../border-router/README.md) runs beside them. Silent has no Bluetooth adapter for pairing, and no real device has been connected.

How it compares with the Zigbee side, with diagrams, is in [Zigbee and Matter to MQTT](../design/design.md).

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
| `matter/bridge/devices` | yes | Id, name, whether the name is stored on the device, model, firmware, availability, fields and battery cells of each device, and `unmapped_clusters` |
| `matter/bridge/event` | no | `device_joined`, `device_leave`, `device_renamed`, `set_failed` |
| `matter/bridge/request/<command>` | no | Answered on `matter/bridge/response/<command>` with the same `transaction` |

| Request | Payload |
| --- | --- |
| `device/commission` | `{"code": "<pairing code>", "name": "office weather"}` |
| `device/rename` | `{"id": "<name or id>", "to": "<new name>"}` |
| `device/remove`, `device/interview` | `{"id": "<name or id>"}` |
| `health_check` | `{}` |

Like Zigbee2MQTT, the bridge obeys every client of the broker, and Silent's broker accepts anonymous clients.

## Any device, bought or built

The bridge knows Matter clusters, not products. It has no list of vendors or models, and no rule for firmware of our own. A device of an unknown maker works as soon as its clusters are translated in `src/convert.mjs`. What a device offers beyond that is listed by number in `unmapped_clusters`.

- Vendor, model and serial number are only passed on and used to recognise a device that is paired again.
- Battery cells come from what the device says about itself.
- Uncertified devices need the setting for test certificates in the Matter Server. It is checked during pairing only.
- If a device needs special treatment because it breaks the specification, fix the firmware if it is ours. For a bought one, describe the fault here before adding a rule.
- Devices behind a Matter bridge of another maker are not separated yet. They would appear as one device.

## Freshness

- A Matter device sends a value when it changes. If nothing changes, its connection stays alive without data. So an old `last_seen` is normal, and **availability** tells whether the device is still there.
- A value from the server's memory is never published as an observation. A value that changed while the bridge was stopped is, with the time of the restart.
- A contact also sends an event for each opening and closing, if it supports that. The bridge publishes these as observations, even if the window was closed again within the same report. Late events never replace the current state.
- A button press older than 10 s is stored as an observation but not published as a command.
- The bridge reports what arrives. It cannot repair a sensor whose reports get stuck on the way, see the [risks in the plan](https://github.com/VectorMind/electro-context/blob/main/plans/2026-12/29/matter-thread-integration/plan.md#risks-that-shape-the-plan).

## Names

A device has one name. It is the Matter label (NodeLabel), which is stored on the device itself. The Matter Server's page shows and edits it, and the bridge uses it for the MQTT topics.

- **Rename on the server's page:** the topics move to the new name.
- **Rename over MQTT:** the bridge writes the label. If the device does not take it, nothing changes and the answer is an error.
- A rename changes the topic, as in Zigbee2MQTT. Services that use the old topic need the new one. `device_renamed` on `matter/bridge/event` tells both names.

When a label cannot be used as it is, the bridge corrects it on the device, so that both sides stay the same:

| Case | Result |
| --- | --- |
| No label, or only the product name | A new device is called by its product and the end of its id, such as `Thread light 05de`. A known one gets its last name back |
| The label of another device | A number is added: `desk light 2` |
| `/`, `+`, `#`, or the reserved `bridge` and `telemetry` | A space instead of the character, or a number: `bridge 2` |
| Label lost in a factory reset | The last name is written again, if the device was removed before it is paired again and has a serial number or unique id |
| Longer than 32 bytes | Refused, this is the limit of Matter |
| Device offline | A rename over MQTT is refused |
| Sleeping device that does not answer within 60 s | The rename is answered with an error. If the device takes the label later, the name follows. Corrections by the bridge are tried again when the device reports something |
| Device that cannot store a label | The name is kept by the bridge only, and the server's page does not show it |

`name_on_device` in `matter/bridge/devices` is `false` as long as the two differ.

The bridge keeps a copy of the names in `devices.json` in the state folder. It needs a backup, as does the storage of the Matter Server, which holds the keys of all devices. If a device was reset without being removed first, it gets a new name, because serial numbers are not always unique: development boards often share one. Remove the old entry and rename the new one. The name of a removed device is free for its replacement.

## Tests

```bash
cd matter/bridge && npm ci && npm test
```

The end-to-end test starts the real Matter Server, the bridge, a broker and a [simulated device](test/simulated-device.mjs), and takes about 10 s. The device joins over the local network, so Bluetooth and Thread are not covered. It is skipped on a machine without IPv6.

## Install

The user services are in `user/`. On Silent they were enabled by path on 2026-12-30:

```bash
systemctl --user enable --now ~/raspi/matter/bridge/user/matter-server.service ~/raspi/matter/bridge/user/matter-bridge.service
```

Settings of that machine are drop-ins in `~/.config/systemd/user/<service>.service.d`:

| File | Content |
| --- | --- |
| `node.conf`, both services | `PATH` that starts with the Node.js 22 in `~/.local/opt`, because the default Node.js on Silent is 20 |
| `test-devices.conf`, server | `ENABLE_TEST_NET_DCL=true`, to pair our own dongles |

The state folders are `~/.config/matter-server`, which holds the keys of all devices, and `~/.config/matter-bridge`. The bridge logs `WebSocket Error` until the server is up, which took about 15 s. The order of the steps, including the border router, is in the [plan](https://github.com/VectorMind/electro-context/blob/main/plans/2026-12/29/matter-thread-integration/plan.md).
