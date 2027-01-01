# Our own nRF52 radio

2018 to 2022. Not running. Battery sensors with our own protocol on nRF52 chips, before Thread and Zigbee. Firmware and protocol: [nRF52_Mesh](https://github.com/nRFMesh/nRF52_Mesh).

## Gateway

A USB dongle received the radio messages and wrote them as text lines to a serial port at 460800 baud. A Python service turned them into MQTT.

```text
pid:10;ctrl:0x81;src:92;temp:21.22;hum:54.053;press:964.37
```

| Part | Meaning |
| --- | --- |
| `pid` | Kind of message. 5 alive, 6 button, 7 light, 8 temperature, 10 BME280, 19 acceleration, 21 voltage |
| `ctrl` | Starts with `0x8` for a broadcast. Everything else is an answer to one node |
| `src` | Node number. `nodes.json` gave it a name |

The service published JSON on `nrf/<name>`, such as `{"temperature": 21.22, "humidity": 54.05, "pressure": 964.37}`.

To the dongle went `cmd:0x...` for itself and `msg:0x...` for the radio, as hex bytes ending in CR LF. Command bytes: 1 and 2 set and get the node id, 3 and 4 the channel, 5 and 6 the transmit power. The home used channel 2.

**When values stopped:** the service stayed active, but the log ended after the last message. Restarting the service fixed it. Open the port with `cu -l /dev/ttyACM0 -s 460800` to see whether the dongle still writes.

Code: [`archive/nrf_mesh`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/nrf_mesh)

## Rover

The same radio steered a small rover with brushless motors. `{"alpha": 2, "norm": 0.3}` on `jNodes/75/rov` set angle and strength, and encoder positions came back on `jNodes/75/encoder`.

Two web pages plotted the values live. The Epoch chart library ignored the timestamps and drew points at equal distances, so it is no use for time series. Plotly worked.

Code: [`archive/rover`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/rover)
