# pc_control – functional specification

This file defines the **wanted behavior** of the `pc_control` service. Code changes should start here: update the requirement, then make the code conform.

Each requirement has an ID and a status:
- **met**: the current code behaves as specified
- **gap**: specified but not yet implemented; the current behavior is described alongside

## 1. Scope

The service reacts to Zigbee buttons, sensors and smart sockets (via zigbee2mqtt), and to a Shelly relay and an ESP dimmer (via MQTT), to control:

| Load | Controlled through |
|---|---|
| Office PC | `pc socket` (Zigbee smart plug with power metering) |
| Sonos front and rear speakers | `sonos front socket`, `sonos rear socket` |
| Retro light | Shelly relay (on/off) and ESP dimmer (brightness) |

Topic names are configured in `config.json`. The PC and Sonos button handlers read Zigbee2MQTT `action` from the existing device topics and fall back to the legacy `click` field when `action` is absent.

The Zigbee2MQTT extension `zigbee2mqtt/pc_socket_observation.js` publishes unretained relay and power observations on `lzig/pc-observation` from endpoint 1 of the Office PC socket. The controller checks relay freshness using `lzig/pc socket/get` and sends PC commands without queuing them through a disconnect. If the observer is unavailable, the button can still request ON and automatic cutoff has no evidence to act.

## 2. Environment facts

These were measured on 2026-09-19 from InfluxDB history (bucket `mqtt`, measurement `socket`, tag `name="pc socket"`) and the service log. The requirements depend on them. If the hardware changes, re-check these facts before relying on the requirements.

| ID | Fact | Evidence |
|---|---|---|
| ENV-1 | The PC socket reports power as either **0 W or at least 40 W**, never in between. In this measured history the PC drew at least 40 W while running. | 551,901 samples in 2026 |
| ENV-2 | A sleeping PC and a switched-off PC can't be told apart by power alone. Both are expected to read 0 W (see ENV-1). | follows from ENV-1 |
| ENV-3 | The socket publishes its full state (state, power, voltage, …) on every report. A message can carry an **old power value** that was already published. | payload inspection |
| ENV-4 | When idle, the socket reports every ~40–60 s. | median gap 38 s |
| ENV-5 | After a switch command the socket can send **bursts of 5 to 140 messages per second**, all with the old `power: 0` and possibly an old `state`. Each command immediately returns about 3 echo messages. | 2026-09-19 12:36, 2026-08-30 17:40 |
| ENV-6 | A switch command can take **4–20 s** to reach the device. The first real power reading can come **up to ~50 s** after a turn-on. | 2026-09-19 12:36–12:40 |

## 3. PC power

### 3.1 Manual control

| ID | Requirement | Status |
|---|---|---|
| PC-1 | A non-retained single press on `pc button` sends a literal ON request. This is safe with the relay ON, OFF, or unknown. | met |
| PC-2 | A press sends ON without waiting for relay history. It logs the request and a fresh Zigbee relay observation confirms ON. | met |
| PC-3 | Every ON request from the button clears idle evidence and starts a new startup grace on confirmed ON. | met |

### 3.2 Automatic on

| ID | Requirement | Status |
|---|---|---|
| PC-10 | A tilt or vibration event from `office chair vibration` turns the PC socket ON when automation is enabled. | met (no chair events have been observed in the logs since 2024) |
| PC-11 | Automation can be enabled and disabled at runtime. | **gap**: always enabled; there is no way to disable it |

### 3.3 Automatic off (ghost current)

Goal: cut mains power to the PC once it has really stopped using power (shut down from the OS), without ever cutting a PC that is in use or starting up.

| ID | Requirement | Status |
|---|---|---|
| PC-20 | Auto-off uses fresh, valid numeric power below 10 W in a confirmed ON session. | met |
| PC-21 | Auto-off requires seven wall-clock minutes of continuous observed idle. A gap over 90 seconds clears idle evidence. | met |
| PC-22 | A reading of at least 10 W restarts the idle time. | met |
| PC-23 | Only actual endpoint power frames count. Retained MQTT messages, delayed observations and cached values in merged socket state cannot start or confirm idle. | met |
| PC-24 | With each newly confirmed ON session or ON request, the controller waits 120 seconds before starting to collect idle evidence. | met |
| PC-25 | **Cooldown:** after an automatic cut-off, no further automatic cut-off is issued for **60 s**. | met (added 2026-09-19 after the double cut on 2026-08-30 17:40:02/03) |
| PC-26 | After an unconfirmed cut-off, the controller waits at least 60 seconds and requires a new complete idle interval before retrying. | met |
| PC-27 | An OFF report discards idle history. A new ON session starts at startup grace. | met |
| PC-28 | An automatic cut-off is logged at info level with relay state, idle duration, and the most recent watts and reading age. | met |

### 3.4 State tracking

| ID | Requirement | Status |
|---|---|---|
| PC-30 | The relay state comes from actual on/off reports and read responses. Unknown or stale relay state prevents a cutoff. | met |
| PC-31 | Missing, null, and invalid power do not contribute evidence. The maximum gap applies between valid observations. | met |

### 3.5 Open question

- **OQ-1: sleep.** Per ENV-2, a sleeping PC reads 0 W and is cut off after the ghost timeout. It is not yet decided whether sleep should survive. Keeping sleep would need a signal from the PC itself, such as a heartbeat over MQTT, because the socket's power reading can't tell sleep from off.

## 4. Sonos

| ID | Requirement | Status |
|---|---|---|
| SN-1 | A single click on `sonos button` toggles both sonos sockets together. | met |
| SN-2 | The toggle direction follows the sockets' reported state: if either socket is on, both are switched off; otherwise both are switched on. | **gap**: the service remembers its own last command, so it drifts when the sockets are switched from anywhere else |

## 5. Retro light

| ID | Requirement | Status |
|---|---|---|
| RL-1 | A single click on `retro button` toggles the Shelly relay, based on the relay's reported state. | met |
| RL-2 | When the dimmer reports alive with its first channel at the power-on default (800), all channels are set to the preferred level (3000). | met |
| RL-3 | A dimmer report without a channel list is ignored. It must not cause an error. | **gap**: such a report raises an error that is caught and logged |

## 6. Operational

| ID | Requirement | Status |
|---|---|---|
| OP-1 | Logs roll over to a new dated file every day. | **gap**: the file name is fixed when the service starts |
| OP-2 | Topic names, the ghost threshold, the ghost timeout, the startup grace and the cooldown are set in `config.json`. | **gap**: topics are in config.json, but some topics and all the timing values are hard-coded |
| OP-3 | The service logs MQTT connect and disconnect and discards idle evidence on disconnect and Zigbee2MQTT state changes. | met |
| OP-4 | Retained messages do not contribute idle evidence or replay PC button presses. | met |
