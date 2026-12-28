# Checks of the home

`check.py` looks once at the home and its server and prints the problems as JSON. It changes nothing and keeps nothing. Whoever runs it decides what to do with a problem. On the home server the timer `home-alerts` runs it every 5 minutes, and [keeps and notifies the warnings](../alerts/README.md). All scripted checks of the home belong here, also those that start an agent.

```json
{"problems": [{"key": "device:0x00", "text": "bedroom window is silent since 27.12. 08:10", "urgent": false}], "unknown": []}
```

`urgent` means that somebody should look into it now. `unknown` lists the kinds of problems that cannot be seen at the moment, for example all devices while Zigbee is offline.

| Checked | Urgent |
| --- | --- |
| A service is not running, keeps restarting or does not answer | Yes |
| MQTT or Zigbee is offline, or many devices are silent together | Yes |
| A radiator is hot although its valve should be closed | Yes |
| The disk or the memory is nearly full | Yes |
| One device is silent, or a battery needs attention | No |
| Updates wait for a restart of the server | No |

The Home API decides which batteries need attention, see [Batteries](../home-api/README.md#batteries). `config.json` holds the other limits, and in `expected_silent` the devices that are silent on purpose, each with the reason. The services come from [service_health.py](../home-api/service_health.py) and from `EXTRA_SERVICES` in `check.py`, and device data from the running Home API.

Tests: `python3 -m unittest` in this folder.
