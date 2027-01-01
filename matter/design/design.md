# Zigbee and Matter to MQTT

How devices of both kinds reach the home services, side by side. Zigbee runs today. As of 2026-12-30 the border router, the Matter Server and the bridge run on Silent and are tested with a simulated device. No real device is paired.

## The two paths

![Two columns with the same layers. Zigbee devices reach the Sonoff dongle, and one process, Zigbee2MQTT, does the network, device control and translation. Matter devices reach the Nordic dongle, and three processes share the work: the OpenThread Border Router container, the Matter Server and our bridge. Bluetooth is needed for pairing only and is missing on Silent. Both sides publish to the same Mosquitto broker, on lzig and on matter, and the home services read from there. Commands travel back the same way.](processes.svg)

The two sides share only the broker. They have separate radios, channels, processes and topics, so Matter can be stopped or removed without touching Zigbee.

| Layer | Zigbee | Matter | Written by us |
| --- | --- | --- | --- |
| Radio | Sonoff dongle, `/dev/silent-zigbee` | Nordic nRF52840 dongle | Nothing |
| Network | Dongle firmware, driven by Zigbee2MQTT | `otbr`, OpenThread Border Router | Nothing |
| Device control | Zigbee2MQTT | `matter-server` | Nothing |
| Translation | Zigbee2MQTT converters, one definition per model | `matter-bridge`, one mapping per standard cluster | The bridge. For Zigbee, [extensions and one converter](../../doc/zigbee-data-flow.md#our-code-inside-zigbee2mqtt) |
| Broker | Mosquitto, `lzig/…` | Mosquitto, `matter/…` | Nothing |

The services are drawn as the common target. Today they read `lzig` only, and [each needs a change or a setting](https://github.com/VectorMind/electro-context/blob/main/plans/2026-12/29/matter-thread-integration/plan.md#what-changes-in-the-existing-services) before it uses a Matter device.

## Why Matter has more processes

**Why not inside Zigbee2MQTT?** It handles Zigbee only. Matter has a different network, pairing and encryption, and a ready-made server for them.

**Why a border router of its own?** Thread is an IP network. The router only passes packets between Thread and Silent's network, and OpenThread provides it as a finished program. In Zigbee, the dongle and Zigbee2MQTT do this together.

**Why are the Matter Server and our bridge separate?** The server holds a connection to every sensor. Battery sensors sleep, so rebuilding these connections takes time. The bridge is our own code and will change often. Kept apart, it can be restarted or fail while the connections stay up. The cost is one more service and a local WebSocket.

| Restart of | Effect |
| --- | --- |
| Zigbee2MQTT | Zigbee is interrupted for about 12 s |
| `matter-bridge` | The connections to the devices stay up. Missed state changes are published at the start, missed button presses are lost |
| `matter-server` | It has to connect to every device again. How long this takes with sleeping sensors is not measured |
| `otbr` | Silent cannot reach any Thread device until it is back. Not measured |
| Mosquitto | Both sides reconnect |

## One reading on both paths

![The same measurement of 21.5 degrees on both paths. Both devices send cluster 0x0402 with the value 2150. The Zigbee dongle decrypts it, zigbee-herdsman decodes it and a converter for this model names it. The Thread border router only forwards it, the Matter Server decrypts it and our bridge names it by cluster. Both end as a retained state topic and a fresh observation topic with the same field names.](reading.svg)

Matter took many cluster definitions from Zigbee, so a temperature has the same cluster number and unit in both. The payloads are shortened, and all topics are in the [bridge README](../bridge/README.md#topics).

- **Current state** repeats every known field. Use it for display and control. An old value can still be in it.
- **Observation** holds only what the device just sent. Use it for history and to judge freshness.

## What stays different

| Topic | Zigbee | Matter |
| --- | --- | --- |
| Silence of a device | Reports come at regular intervals, so a missing one is a warning | A steady value sends nothing. `matter/<name>/availability` tells whether the device is there |
| Who can read the data | The dongle removes the network encryption | Encrypted from the device to the Matter Server |
| Unknown device | Needs a definition for its model | Works for every cluster the bridge maps. The rest is listed in `unmapped_clusters` |
| Identity | IEEE address, `ieee` | Vendor and serial number, `id` |
| Pairing | Join window in Zigbee2MQTT | Pairing code, over Bluetooth for a new Thread device |

## What to back up

| Side | Data |
| --- | --- |
| Zigbee | The data folder of Zigbee2MQTT: devices, names and network key |
| Thread | The Docker volume `otbr-data`: the network and its key |
| Matter | The state folder of `matter-server`: the keys of all devices. Without it every device must be paired again |
| Bridge | `devices.json` in its state folder: ids and a copy of the names. The [name itself](../bridge/README.md#names) is stored on the device |

The installation steps are in the [plan](https://github.com/VectorMind/electro-context/blob/main/plans/2026-12/29/matter-thread-integration/plan.md#steps). Details of the Zigbee side are in [Zigbee data flow](../../doc/zigbee-data-flow.md).
