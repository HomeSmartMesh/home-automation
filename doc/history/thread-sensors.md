# Thread sensors over UDP

2021 to 2026. Retired on 2026-12-12. The bathroom now has a Zigbee sensor. The border router runs again since 2026-12-30, [for Matter](../../matter/border-router/README.md).

## How it worked

Our [Thread SensorTag](https://github.com/HomeSmartMesh/nrf52_thread_sensortag) and two Nordic Thingy:53 sent UDP packets over IPv6 to the home server on port **4141**. A packet is a topic directly followed by JSON:

```text
thread_tags/7009D837C7BB557A{"alive":8589,"voltage":3.245,"light":2266.7,"temperature":21.5,"humidity":59.1,"pressure":1027.4}
```

The bridge split the packet at the first `{`, replaced device ids in the topic with names from `devices.yaml`, and published the rest. That is all it did:

```python
sock = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
sock.bind(("::", 4141))
while True:
    message = sock.recvfrom(1024)[0].decode()
    topic = message.split("{")[0]
    mqtt.publish(topic, message[len(topic):])
```

For Home Assistant it also sent discovery messages to `homeassistant/sensor/<id>/<kind>/config`, retained, one for each value.

## Why it ended

Battery life was short, larger units warmed their own sensors when plugged in, pairing over the command line was unreliable, and the USB radio sometimes had to be plugged in again.

## Bring it back

- Use the border router that runs today. Its network differs from the old one, so each tag has to join again. The old network data is in the private backup on silent.
- The [notes on dormancy](https://github.com/VectorMind/electro-context/blob/main/projects/home-automation/spec.md#bathroom-weather-and-thread-dormancy) say what to restore, and the [device list before retirement](https://github.com/HomeSmartMesh/home-automation/blob/8c834c7/devices.yaml) has the six names.
- A new network by hand: `ot-ctl dataset init new`, set channel, PAN id, name and key, `dataset commit active`, `ifconfig up`, `thread start`. Then `ot-ctl state` should say `leader`.

Code: [`py/thread_tags`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/py/thread_tags), installation [`setup_thread_services.sh`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/setup_thread_services.sh), [`setup_border_router.sh`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/setup_border_router.sh), [`matter/form.sh`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/matter/form.sh)
