# Office retro light

The office wall switch powers the light, as observed on 2026-12-15. An M5 Atom Lite is the documented Wi-Fi bridge. A Blue Pill STM32F103 owns the eight TRIAC channels. The older Shelly 1PM and Zigbee button were part of the power-control automation. The Shelly’s historical address was `10.0.0.21` and it was unreachable with the light on. The ESP32 candidate at `10.0.0.134` answered 10 of 10 pings but had no MQTT session on Silent. The candidate’s role, flashed versions, and mapping from channel numbers to lamps still need physical confirmation.

## From MQTT to the channels

```text
Home Automation or an MQTT client
  -> Silent MQTT broker
  -> esp/dimmer/request
  -> M5 Atom Lite ESP32
  -> UART at 115200 baud, 8N1
  -> STM32F103 JSON parser and eight level latches
  -> sync interrupt loads TIM1, TIM2 and TIM3 compare registers
  -> eight TRIAC outputs
```

The [ESP32 source](https://github.com/ESP32Home/mqtt_serial/blob/a5fa3a73c85a1bbf817535117091d64b50460d84/src/main.cpp#L17-L105) forwards MQTT payloads to its secondary UART with a newline. It forwards data received from the STM32 to `esp/dimmer/response`. On each successful MQTT connect or reconnect it publishes `{"status":"running","time":...}` on `esp/dimmer`, where `time` is ESP uptime in milliseconds, then asks the STM32 for status. The Atom button also requests status over UART. The ESP has no periodic heartbeat or MQTT last will in this revision. It waits in blocking retry loops for Wi-Fi and MQTT, and uses stream reads with no explicit frame timeout on the ESP side.

The [STM32 command parser](https://github.com/STM32Libs/f103_serial_dimmer/blob/e37c778c7301fdc99d0ff9cd5e183681047ba403/src/main.cpp#L175-L213) handles one JSON object per serial read and replies with `{"alive":true,"list":[...]}` containing all eight latched levels. `alive` reflects whether sync interrupts were observed in the STM32's 200 ms sampling window. It does not measure Wi-Fi, MQTT, individual lamp current or visible output. The STM32 sets a 200 ms stream timeout and uses `readString()`. The ESP also uses `readString()` to collect replies. Back-to-back messages can share a read because a newline does not terminate either read.

| Request published to `esp/dimmer/request` | Effect |
| --- | --- |
| `{"get":"status"}` | Return the current sync flag and eight levels. |
| `{"L2":2400,"L5":3200}` | Update channels 2 and 5, leaving the other latches at their current values. |
| `{"list":[1200,2400,3600,4800,6000,7200,8400,9600]}` | Set all eight channels in order. A shorter list updates the leading channels only. |
| `{"all":3000}` | Give all eight channels the same level. |

Use one request form per message. The parser chooses `all` before `list`, then `get`, then individual channel keys. It does not check the JSON parse result or send an explicit rejection or correlation ID. The reply is an observation of the current latches. It can arrive after a manual button press, a reconnect status request or another publisher's write.

The [STM32 output code](https://github.com/STM32Libs/f103_serial_dimmer/blob/e37c778c7301fdc99d0ff9cd5e183681047ba403/src/main.cpp#L49-L153) maps `L1–L4` to TIM1 compare channels 1–4, `L5–L6` to TIM2 compare channels 1–2 and `L7–L8` to TIM3 compare channels 3–4. A rising sync edge copies current latches into the timer compare registers and starts the one-pulse countdowns. Higher values move the trigger earlier in the half-cycle. The timer is configured around a 50 Hz half-cycle. The accepted level range is **185–9900 raw timing units**. A command with level zero is clamped to 185, so **zero is not a true per-channel off command**. The STM32 enables its onboard relay during setup and sets all channels to 800. The status reply contains latch values, not measured intensity. Multi-channel writes update latches in sequence, so a sync edge can fall during an update.

### Existing startup automation

The startup behavior is intentional. The STM32 starts at 800 on all channels so the light comes up dim on its own. The running [pc_power handler](../js/pc_control/pc.js) raises all channels to 3000 once a status report reaches the server with sync present and channel 1 at 800. The original rule uses that report as evidence that the controller is responding.

A later status report can satisfy the same condition, including during a reconnect or when a scene deliberately sets channel 1 to 800. When scenes are introduced, keep the low standalone startup and define when the server should apply its startup brightness. The future handler should validate all eight reported levels and distinguish a new dimmer startup from routine status traffic. An ESP reconnect by itself does not establish that the STM32 rebooted.

Ownership is open. The retro-light policy can stay in `pc_power` if that service remains its sole writer. If Home Automation's lighting service takes over scenes and channel state, it can also own startup brightness. Move both together when changing owners so one service makes automatic brightness decisions. The first ESP32 reflash keeps the current behavior available for verification.

## First recovery

1. Build the ESP32 target `m5stack-atom` for `silent.speedport.ip:1883`. The Speedport DNS server at `10.0.0.1` resolves that name to `10.0.0.91`, and Silent reached its MQTT listener by that name. Verify resolution from the Atom after flashing. The current checkout hard-codes `10.0.0.31`; an older website example uses `10.0.0.42`. From Silent, both old addresses timed out on MQTT while the current listener accepted a connection. Confirm the Wi-Fi credentials through the project's local override. Record the source revision, build tools and firmware artifact. Keep an existing known-good binary or commit and its settings for rollback if available.
2. Arrange USB access to the Atom and upload only the ESP32 firmware at the bench. Keep the existing UART and MQTT contract for the first reflash. Use the 115200 baud USB console to distinguish Wi-Fi association from MQTT connection.
3. Before powering the light, start a live subscriber to `esp/dimmer`, `esp/dimmer/response` and `esp/dimmer/request`. Check for a fresh bridge startup message and the STM32's eight-value status. Record any legacy 800-to-3000 write. If the bridge connects but the STM32 stays silent, investigate the UART path next. If a valid STM32 reply reports `alive:false`, investigate sync separately.
4. Save the reported levels, change one observed channel by a small amount, wait for a fresh eight-value response and confirm that only the intended lamp changed. Restore the saved levels and verify the reply. Repeat to map channel numbers to physical lamps, then confirm one eight-value scene, wall-switch power cycling and recovery after a Wi-Fi interruption. Record whether the intentional startup behavior restored a default or a scene. This also establishes which version and IP are on the installed Atom.

## Is MQTT enough for flexible lighting?

**Yes for direct control and scenes.** One request and one response topic can already control an individual channel, a subset, every channel independently or all channels together. Eight separate MQTT topics would add configuration without improving that capability. Start with one Office Retro group and eight named channels once their physical mapping is known. Put presets and labels in Home Automation. Send one batch per scene, keep one command in flight, coalesce slider updates or submit on release, and show brightness as confirmed only after a fresh matching response. With the current protocol, another publisher's response can look identical, so treat confirmation as best-effort while multiple publishers are active. Never retain brightness requests or queue them for replay after downtime.

For Home Console, the phone trial exposes one Retro light controller under Lights → Office. It shows a master slider and an expandable two-edge curve with a midpoint that activates on touch. It hides individual channels. The Home API samples the curve into one eight-value MQTT batch and checks fresh STM32 readback. The trial uses raw levels 1000–3000 and assumes channel 1 is on the left. Wall power stays separate from brightness.

## Broker changes without USB access

For planned moves, prefer a stable local DNS name for the broker after the first recovery, provided it resolves on the Atom's network. Routing that name to the new broker avoids a device setting change on ordinary server moves.

If remote reconfiguration is still useful, add a separate, restricted configuration topic to the ESP32. Keep it separate from `esp/dimmer/request` so it cannot reach the STM32 parser. An authorized publisher on the current broker sends a non-retained request with a unique ID and the new host and port. The bridge validates the request, persists the candidate separately from the active broker, acknowledges receipt on the old broker and attempts the candidate with a deadline. Verify the same device from the new broker and send an explicit commit there. If connection or confirmation fails, or the device reboots during the trial, fall back to the last known broker. Use broker ACLs for configuration and keep Wi-Fi credentials out of the MQTT payload. A bridge that already lost its only known broker cannot receive the migration request. Keep USB as recovery and defer this feature until the existing light control is verified.
