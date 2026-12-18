# watchbots

> **Deprecated on 2026-12-18.** The Home Console app's health views replaced these alerts. The service is stopped and disabled on Silent. The list of installed valves now lives in `devices.yaml` under `valves`.

Telegram bots (Telegraf) that watch MQTT topics for:
- liveliness (topic not updated within a threshold)
- low battery (field drops below a threshold)

<img src="./watch_bots.png">

## How it works
- Subscribes to all topics listed in `config.yaml` under `mqtt.lists.*`.
- On each message:
  - if payload contains `last_seen` and it is “fresh” (basically *now*), it uses that timestamp,
  - otherwise it uses the local receive time.
- Every ~10 seconds it checks `alive_minutes_sensor` and sends Telegram alerts via `sensors_watch_bot`.

## Fanout (publishers)
You can enable/disable outbound publishers in `config.yaml`:
- `fanout.telegram`: `true`/`false`

## Setup
1) Create `watchbots/secrets.json` (this repo ignores it on purpose):
   - copy `watchbots/secret_template.json` → `watchbots/secrets.json`
   - fill `bots.sensors_watch_bot.token` + `chatId`
   - add your Telegram user id(s) to `users`

2) Edit `watchbots/config.yaml`:
   - set `mqtt.host`/`mqtt.port`
   - set your topic lists (e.g. `mqtt.lists.eurotronics`)
   - tune `alive_minutes_sensor` thresholds

`config.json` is still accepted as a fallback for older deployments, but `config.yaml` takes precedence when present.

## Install (systemd, same convention as Loki/Promtail)
From repo root:
```bash
export RASPI_HOME=/home/wass/raspi
source ./env.sh
install watchbots
```

This runs `watchbots/install` (does `npm ci` and creates `/var/log/watchbots`) and then installs/enables `watchbots/watchbots.service`.

Logs:
```bash
journalctl -u watchbots -f
```

## Notes for Eurotronic TRVs (Zigbee2MQTT)
- Add TRV topics to `mqtt.lists.eurotronics` as `lzig/<friendly name>`.
- Set `alive_minutes_sensor.eurotronics` to slightly above the expected reporting cadence.
- If TRVs “take set but don’t report”, run: `eurotronic reconfigure` (see repo root `env.sh`).
