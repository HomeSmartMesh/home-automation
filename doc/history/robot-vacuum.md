# Roborock with Valetudo and Telegram

2020 to 2022. Not running. The vacuum ran [Valetudo](https://github.com/Hypfer/Valetudo), so it took commands over MQTT instead of a cloud.

| Topic | Message |
| --- | --- |
| `valetudo/rockrobo/command` | `start`, `return_to_base` |
| `valetudo/rockrobo/custom_command` | `{"command": "zoned_cleanup", "zone_ids": ["..."]}` |

These topics are from the Valetudo version of 2020. Newer versions use others.

A Python service listened to `lzig/hover button`. `on` started cleaning, any other click sent the vacuum home.

Code: [`archive/hover`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/archive/hover)

## Telegram bot

A Node.js bot with [Telegraf](https://github.com/telegraf/telegraf) offered a keyboard to choose a room. It answered only the Telegram user ids listed in its secret file. The rooms only had sample answers and never reached the vacuum. It read its settings from Windows paths, so it ran on a PC. An earlier try with `python-telegram-bot` did not work.

Code: [`js/telegraf`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/js/telegraf), [`py/telegram`](https://github.com/HomeSmartMesh/home-automation/tree/e276979/py/telegram)
