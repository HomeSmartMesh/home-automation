# Shared Home Automation API

Versioned HTTP and SSE service for heating rooms, house lighting and metered sockets. The [Home Console specification](https://github.com/HomeSmartMesh/home-console/tree/main/specification) owns the cross-repo contract. This directory owns the executable API, the Silent mappings and the deployment examples. [Zigbee data flow](../zigbee-data-flow.md) shows which Zigbee topics and stages each module reads.

## Reproduce

Use Python 3.10 or later. Silent has Python 3.10.12. Dependencies are pinned in `requirements.txt`.

```sh
cd home-api
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest -v
# With Mosquitto installed, run the disposable loopback integration smoke.
.venv/bin/python smoke.py
```

For systemd, install `server.py`, `state.py`, `lighting.py`, `hue_read.py`, `zigbee_health.py` and the heating control module and the virtual environment under `/opt/home-automation-api`. Install `config.silent.json` as `/etc/home-automation-api/config.json` and the unit as `/etc/systemd/system/home-api.service`. Create the environment file if the broker needs credentials or when configuring ingress. Systemd creates the SQLite directory. Keep a database backup during updates and stop the service before copying the live SQLite database files or use SQLite's backup API.

| Setting | Owner and meaning |
| --- | --- |
| `config.silent.json` | Git-tracked device topics, broker, port, freshness and supported heating increments. Writes default to off. |
| `HOME_API_ORIGIN` | Exact LAN HTTPS origin, with no trailing slash. Required for browser requests carrying an Origin header. |
| `HOME_API_WRITE_TOKEN` | Optional opaque bearer token for commands. Omit for LAN-open access. Keep it outside Git. |
| `HOME_API_MQTT_USERNAME`, `HOME_API_MQTT_PASSWORD` | Optional broker credentials in the protected environment file. |
| `nginx-home.conf.example` | Reverse proxy example for API port 8077 and Astro port 4000. Provision a trusted TLS certificate for the LAN IP separately. |

Point both clients to the ingress origin. The sample proxy binds to Silent’s LAN IP and accepts only its local subnet. The API stays on loopback and uses one shared LAN caller for command history and deduplication. No login is needed. The ingress needs no CORS settings.

If a future rollout sets `HOME_API_WRITE_TOKEN`, command requests must carry `Authorization: Bearer <token>`. Reads and events remain open. The API supports this gate without a database migration. The web and Android controls need a way to enter or provision a token before enabling it for those clients.

## Silent LAN deployment

Silent runs `home-api.service` and `home-api-gateway.service` as systemd user services. The API remains on loopback. Caddy 2.11.9 serves `https://10.0.0.91:8443/api/home/v1/` only on the home subnet and renews its internal TLS certificate. The existing HTTP web services keep their listeners.

The gateway also sends `/api/agents/v1/`, the chat with the agents on Silent, to the Home API. See [Devices and notifications](#devices-and-notifications).

Verify the Caddy Linux binary against the [official release checksums](https://github.com/caddyserver/caddy/releases/tag/v2.11.9). Download the pinned dependency wheels from `requirements.txt`, then run `sh user/install.sh /path/to/verified/caddy /path/to/wheels` with the Silent user's systemd manager available. Existing live configuration and CA storage are preserved on reruns. The API defaults to read-only. Plan IP changes with the router's DHCP reservation.

For Android, copy only the public root from `~/.local/share/home-console-ingress/caddy/pki/authorities/local/root.crt` and package it with the app for the scoped Silent host. Keep Caddy's CA data directory protected and persistent. The [Home Console build instructions](https://github.com/HomeSmartMesh/home-console/tree/main/android) describe generating those resources.

The gateway also serves `/api/app/v1/`, the newest builds of the Home App from `~/.local/share/home-app`, to approved devices on the home subnet and the VPN. The app's own build fills that folder. Every `/api/home/v1/state` carries the newest version as `app`, with the fields of `version.json`, or `null` when there is none. After a change to `user/silent.Caddyfile`, copy it to `~/.config/home-automation-api/Caddyfile` and restart `home-api-gateway.service`. [Plan in Home Console](https://github.com/HomeSmartMesh/home-console/blob/main/plans/2026-12/27/in-app-updates/plan.md)

The five configured room reports are returned in `heatingRooms`. Each includes a `humidityPct` reading with a value from 0 to 100 and the usual observation metadata. Humidity comes from the same `ambient_topic` as room temperature and can update independently. If a gateway combines cached fields in one payload, its `last_seen` describes device activity and may be newer than an individual sensor measurement. Rooms with a sensor on the radiator metal set `radiator_topic` and also return `radiatorC`, which counts as fresh for 35 minutes. Other rooms omit the field. The legacy `heating` object still addresses the living room for existing clients. Room controls and presets are exposed separately from the legacy command path. Add new room mappings through `heating_rooms` in the deployment config.

Silent sets `heating_target_source` to `eurotronic_display` for all its rooms. The API derives each room's per-attribute Zigbee2MQTT topic from its room ID and uses the independently timestamped `current_heating_setpoint` for `targetC`, `effectiveTargetC`, commands and confirmation. A room configured with `"valve": "shelly"` uses `occupied_heating_setpoint` instead, because that is the target a Shelly BLU TRV regulates to. It can also set its own `command_timeout_seconds`. The API requests that valve's target on every broker connection, since the valve only reports hourly. A room with no independently observed target shows a missing target. The occupied setpoint stays in Zigbee diagnostics. The API uses the same per-attribute feed for the valve's thermometer. Install and verify the extension before deploying this configuration. [Thermostat extension deployment](../zigbee2mqtt/README.md#thermostat-extensions-on-silent)

Each heating room also exposes `valveDemandPct`. It comes from an unsolicited Eurotronic `pIHeatingDemand` observation on `<zigbee_base_topic>/valve-diagnostics/<room-id>/heating_demand`. It represents the valve's requested opening from 0 to 100%. An unknown value remains null. Other thermostat attributes cannot refresh this reading's timestamp.

The Hue reader uses the existing paired bridge credential from the path in `HOME_API_HUE_PAIRING_FILE` and bridge IP in `HOME_API_HUE_BRIDGE`. The API talks to the paired bridge directly for app commands. The existing worker continues handling wall switches and their automation. Device metadata uses a valid gateway `last_seen` timestamp when available, otherwise a live reception time or unknown time on a retained-only reading. Hue shows bridge check time rather than a device timestamp.

## Devices and notifications

The Home API is the one place that knows devices, keys and roles. They are in the table `devices` of its SQLite database. Everything behind it, such as agent-runner, only learns that a request is allowed. SSH and programs on Silent itself are not limited. [Concept, decisions and state](https://github.com/HomeSmartMesh/home-console/blob/main/plans/2026-12/30/device-keys-and-roles/plan.md)

### Two entrances

| Entrance | For | Asks for |
| --- | --- | --- |
| Port 8078, `gateway_port` | Other devices. Only the gateway uses it | A signed-in device. Without one, only `devices/challenge`, `devices/hello` and `devices/login` answer |
| Port 8077, `listen_port` | Programs on Silent | Nothing |

Both ports listen on loopback only. The gateway runs on Silent too, so its requests also come from loopback, and the address says nothing about where a request began. That is why the port decides, and not the address or a header. **A server that passes on requests of other devices to 8077 opens the Home API to them.**

| Program on Silent that uses 8077 | Reachable from other devices? |
| --- | --- |
| `monitor/check.py`, for the warnings and the agents | No |
| `home-mcp`, the tool for agents | Yes, without a key, for everything it offers |
| `home-3d`, the 3D view | Yes, without a key. It passes on the state, the events and light commands |
| `user/update-lighting.sh`, to check a deployment | No |

The last column is for a later step. The Home Webapp doesn't use the Home API today. It switches over MQTT.

### Devices and roles

A phone makes a key in its own secure hardware, proves that with [certificates from Google](https://developer.android.com/privacy-and-security/security-key-attestation) and shows a code. `attestation.py` checks the proof. It also refuses phones with an unlocked bootloader, and certificates on Google's list of revoked ones, which it reads once a day when a new phone comes. On Silent the owner picks the phone with that code from a list, and then its role:

```sh
agents devices
```

`user` is marked at first. The name comes from the model. Picking an approved phone changes its role or removes it, and both count from its next request. `agents` is a name of [agent-runner](https://github.com/VectorMind/agent-runner), which only passes this on to `~/raspi/home-api/devices.py`. For scripts, `devices.py` also takes `list`, `approve <code> --role <role>` and `remove <name>`.

[roles.json](roles.json) says what each role gets. The service reads it at every request, from its own copy beside `server.py`. `notify.py` reads the one in the checkout.

| Part | Contains |
| --- | --- |
| `home` | Everything of `/api/home/v1`, and the updates of the app |
| `agents` | The chat with the agents |
| `notifications` | Notifications on the phone, the dot for unread warnings, and marking them as read |

Keys that were approved before the proof existed can still use the agents through 8077, but nothing through 8078.

| Call | Does |
| --- | --- |
| `POST /devices/challenge` | Returns `{"challenge"}`, a number in base64. The device makes its key with it. It works once and for 10 minutes |
| `POST /devices/hello` | Body `{"key", "model"}` with the public key of the device, P-256, X.509 DER in base64. Returns `{"approved": true, "nonce"}`, or `{"approved": false}` while it waits for the owner. The owner can approve it for 15 minutes after its last call. `{"approved": false, "proof": true}` asks for a new key and its proof: the same call with `certificates`, the chain in base64 DER, and `challenge` |
| `POST /devices/login` | Body `{"nonce", "signature"}`, the signature in base64, ECDSA with SHA-256 in DER, over the text `agent-runner sign-in v1`, a line feed and the nonce. Returns `{"session", "seconds", "role", "parts"}`. The session is the bearer key for the other calls. Sign in again after a 401 |
| `GET /devices/me` | With a session. Returns `{"role", "parts"}`. The gateway asks it before it serves an update of the app |
| `POST /devices/push` | With a session. Body `{"token"}` with the Firebase token of the device. Send it after each start of the app and when Firebase changes it |
| Any other below `/api/agents/v1` | With a session and the part `agents`. The Home API passes it on to agent-runner, which keeps the chats and [describes the calls](https://github.com/VectorMind/agent-runner/blob/main/api.md). `agents` in `config.json` names its port and key |

The device calls work below `/api/home/v1` and, for installed apps, below `/api/agents/v1`. The code of a device is the first 12 characters of the base32 SHA-256 of its public key, as `ABCD-EFGH-JKLM`. A device computes it itself, and never shows one it was sent. A nonce works once and for a minute, a session for an hour. Sessions end when the service restarts.

`notify.py "Title" "Text"` is the only way from Silent to the phones, for the warnings and for the agents. It sends to approved devices whose role gets `notifications` through Firebase Cloud Messaging, so it arrives without a connection to Silent, and Google sees the text. Its hours are in `alerts/config.json`. It runs as a program and not as a call to the service, so that a warning about the Home API itself gets through. The channel is `answers`. With `--conversation` the data holds `conversation`, and a tap opens that chat. `--check` lets Firebase check everything without sending. The key of the Firebase service account is `~/.config/home-automation-api/firebase-key.json`, secret.

## Warnings

`GET /api/home/v1/warnings` returns the window warnings in `events` and all others in `warnings`, each with `present` and `read`. `POST /api/home/v1/warnings/read` with `{"ids": [1, 2]}` marks them as read, for all phones. `GET /api/home/v1/state` carries the number of unread ones as `unreadWarnings`. The table `warnings` is in the SQLite database of this service, [alerts](../alerts/README.md) fills it and `warning_store.py` reads it.

## Batteries

`GET /api/home/v1/batteries` returns the configured battery devices, room order, replacement metadata, last contact and separate percentage and voltage observations. Missing readings are null. Zigbee payloads can repeat cached fields, so battery timestamps mark when the API first observed that value. Hue battery timestamps record when the API first saw that bridge value. Hue device contact uses the accessory event timestamp. Devices are marked recent for up to seven days while their transport reports connectivity. `attention` says why a battery needs attention: `low` at 20% or below, `silent` after seven days without contact, `unknown` without any reading, otherwise null. The section in the Home App and the [warnings](../alerts/README.md) both follow it.

Maintain installation metadata in `battery-inventory.yaml`. The Silent runtime uses a copy beside `config.json` if present, or the inventory packaged with the service. When refreshing an existing runtime, install the pinned PyYAML dependency from your verified wheel directory into the service venv before running `user/update-lighting.sh --refresh`.

The Batteries snapshot includes `replacementHistory`, reusable `presets` and per-device `changes`. `POST /api/home/v1/batteries/changes` accepts `record`, `correct`, `remove`, `confirm`, `dismiss` and `preset`. It uses the same LAN origin and write authorization as the existing control routes. Use a UUID `requestId` and reuse it for a retry with the same body. Device actions use `transport` and `deviceId`. For manual entries provide an ISO local `date`, optional `time` as HH:MM:SS, and an IANA `zone`. The server uses the inventory for cell format and count. Include the Home API SQLite database in backups to preserve replacement history, presets and dismissed candidates.

The detector uses the existing Influx reader token and scans every 84 hours. SQLite retains the last successful scan time across service restarts. On Silent, run `battery_detection.py --config ~/.config/home-automation-api/config.json` with the Home API runtime Python for an on-demand preview. It leaves SQLite unchanged.

Load `zigbee2mqtt/battery_voltage_telemetry.js` through the Zigbee2MQTT extension manager, and run the matching Influx MQTT writer so `lzig/battery-observation/<IEEE>` is stored under `battery_observation`. Verify direct voltage points and source timestamps before relying on automatic history. The detector uses a 120-day lookback and needs at least five reporting days before and three after a possible step. Merged historical rows are eligible only for suggestions. An optional `battery_detection.verifiedHistory` list maps identity-verified alias periods with `id`, `name`, `measurement`, and Unix seconds `fromAt` and `toAt`. Keep unmapped history out of the scan. Use `battery_detection.zone` for detected event dates, which defaults to `Europe/Berlin`.

## Commissioning and rollback

1. Install the service with writes disabled and verify `GET /healthz` locally. Compare `GET /api/home/v1/state` via LAN HTTPS with the current web view. Once the service sees live observations, confirm the light and heater mappings and ambient values. A retained packet alone does not establish freshness.
2. Verify `GET /api/home/v1/health` through HTTPS ingress. HTTP 200 confirms API reachability, and `brokerConnected` reports broker status separately. Verify two `GET /api/home/v1/events` streams. Each starts with a complete snapshot and receives independently updated snapshots. Check browser HTTPS and phone DNS and certificate trust.
3. Before enabling writes, start the migrated web app with `HOME_AUTOMATION_SHARED=1`. Its legacy handlers now reject writes for these two controls. Verify that other controls still use their existing paths.
4. Verify the thermostat's window behavior before the first setpoint test. The live SPZB0001 definition exposes `current_heating_setpoint` at 5–30 °C and 0.5 °C increments. This installation keeps the existing web UI's 5–27 °C limits and whole-degree increments. It sets the valve display target and leaves `heat_cut.service` in charge of window behavior.
5. Once commissioning confirms the targets, set `allow_writes` to true and restart the API. Test one command at a time. Stop Astro briefly and verify direct API access through the proxy. Reopening either client starts from a complete snapshot.
6. To roll back, disable API writes and restart the API before reverting the web flag. Save logs and the SQLite database for diagnosis.

POST commands with a UUID request ID, entity ID and typed value. Retries reuse their request ID. The SQLite database retains IDs and outcomes in v1. A previously pending command becomes `unresolved` after restart and is never republished automatically. Fresh matching feedback confirms the observed result. A repeated request for a target already observed as fresh needs no MQTT publish.

## Lighting and sockets

`GET /api/home/v1/state` includes the server-configured `lightingRooms`. Legacy clients can still use `hue.lights` and `outlets`. The latter reports `powerW` for explicitly metered sockets, with the same observation metadata as the switch state.

`POST /api/home/v1/lighting/commands` accepts a JSON object with `scope` (`all`, `room`, `group` or `light`), `id` (empty for `all`), `field` (`on` or `brightness`), and `value` (Boolean or integer from 1 to 100). The house-wide command accepts only `on: false`. Room switching includes lighting outlets. Group switching and dimming use the configured members of that room group. Brightness applies only to dimmable Hue lights and turns them on at the requested level. Sonos and PC are outside the lighting inventory. Corridor has a status-only tile and is excluded from all lighting commands. Room power summarizes the available, verified members. Switching a Hue light on restores 50% brightness if its reported previous level was 1%, the setting left by the existing wall-switch fade or DIM action.

The API serializes lighting commands and returns a status for each targeted light. It uses Hue readback or a live Zigbee report to confirm the new state. An interrupted or unconfirmed request is never retried automatically. Room and house commands can partially succeed when some lights are unavailable. Wall-switch automation can still change lights after an app command.

Fresh installations default to read-only. For the existing Silent user deployment, run `sh user/update-lighting.sh --enable-lighting` to update the runtime and enable the lighting route. Use `--read-only` to deploy the same inventory with lighting and heating controls disabled. The script merges the new inventory into the live config, preserves heating's existing write setting, checks the API after restart and restores the previous files if the check fails. The optional bearer gate applies to both command routes.

When zigbee_base_topic is configured, Silent periodically requests Zigbee2MQTT's coordinator health check and reports the result in zigbee2mqttHealthy. A successful response must match the current transaction. The MQTT broker has its own independent status.

### Zigbee joining

`POST /api/home/v1/device-health/join` with `{"router": "<ieee>", "id": "<ieee>"}` opens joining for 180 seconds through one router or the coordinator. `id` is optional and names the device that is expected. The bridge closes the window itself, so it ends even if the API stops. Repeating the request returns the running session without extending it, and a different request gets 409 while joining is open. Joining closes early once the expected device has been interviewed. `POST /api/home/v1/device-health/join/close` with `{}` closes any open window, including one opened elsewhere.

The `join` object in `GET /api/home/v1/device-health` has `open` and `endsAt` from the retained bridge info, `waiting` while something can still change, and the latest `session` with the devices that joined. A device other than the expected one has `expected: false`. Sessions are kept in memory only.

### Window warnings (parked)

Detection is off: `window_temperature_sensors` is empty in config.silent.json, so the route returns no sensors and no events, and Home App hides its Warnings tab. The temperature rule was judged not reliable enough on 18 December 2026. It missed openings that cool slowly, and it did not work with the Living Room's 1 °C sensor. Turn it on again only with a better temperature drop model, by mapping room IDs to window-side temperature topics, such as `"bedroom": "lzig/bedroom window weather"`. The rest of this section describes the parked rule.

`GET /api/home/v1/warnings` lists sharp temperature drops at a window that no contact reported open, over the last seven days. A drop is 1.0 °C within 10 minutes on the room's window-side sensor. `contacts` is `closed`, or `silent` when a contact had no report for three hours. The list is recomputed from InfluxDB and nothing is saved. It never writes to a valve. Rooms and the outdoor reference are `window_temperature_sensors` and `outdoor_temperature_topic` in config.silent.json.

## Heating controls

GET /api/home/v1/state includes controls and presets for each configured room and the heatingAway target. Silent's Away target is 12 °C. Both settings and device topics are in config.silent.json.

POST /api/home/v1/heating/commands accepts a requestId UUID and either scope room with an id and valueC, or scope away. The server validates each room and uses the configured Away target for the house command. The new route uses half-degree increments within the commissioned 5–27 °C range. A target can also be set while an open window pauses the valve. The pause stays, and the valve uses the new target when it resumes. The route returns a result for each requested room and uses the existing SQLite command records for deduplication and confirmation.

Stale thermostats receive a read request before any write. The four Eurotronic rooms write the current setpoint and the Living Room's Shelly valve writes the occupied setpoint. The API blocks those writes when the valve reports Off. The `heat_cut.service` owns the window interlock and system mode. Bathroom participates in Away and has manual controls, with no room presets. A room that cannot provide a live target is reported as unavailable. Unconfirmed commands are never replayed automatically.

### Window override

Heat Cut pauses a valve when the first window of its room opens and resumes it when the last one closes. `{"scope":"mode","requestId":"<UUID>","id":"office","action":"resume"}` on the same route heats the room anyway. `"action":"pause"` ends that override and is accepted only while a window is open. The API sends the mode Heat Cut uses for that make of valve and waits for the valve to report it. Heat Cut keeps its own state, so an override lasts until every window of the room has closed, and the next opening pauses the room again. If Heat Cut restarts with a window open, it pauses the room at that window's next report.

Each entry of `heatingRooms` has `valve`, the make, because mode `heat` is normal operation on a Shelly valve and boost on a Eurotronic one. It also has `paused`, which is the valve's reported mode, and `resumeTargetC`, the target it will use. A paused Eurotronic valve reports 5 °C as its target, so clients should show `resumeTargetC`. Each contact in `roomApertures` has `openedAt` when its opening was observed, and `silent` when it has not reported for 3 hours.

Run sh user/update-lighting.sh --enable-heating to update an existing user deployment and enable the dedicated heating route. Use --disable-heating to turn it off. Either flag preserves the existing lighting and legacy write settings. Fresh deployments default to controls off. The optional bearer gate applies to this route as well.


## Valve reporting recovery

`GET /api/home/v1/heating/recovery/<room-id>` returns observer and Zigbee health, the last actual valve frame, spontaneous thermostat report and demand report, and the independently read valve display target. The `valve_recovery_rooms` mapping enables recovery for Bedroom, Kitchen, Bathroom and Office on Silent and resolves each room to its server-side Zigbee2MQTT device identity. Install the updated Zigbee2MQTT extension before running the API refresh. The refresh reads this mapping from the deployment template and preserves the current write permissions.

The POST route accepts `{"id":"bedroom","action":"check"}` for one read of the valve's current setpoint. It waits for the observer to see an actual read response and rate-limits checks to once every 30 seconds. A successful read can make the manual reconfigure action available if valve demand is still missing.

`POST /api/home/v1/heating/recovery` with `{"id":"bedroom"}` is the popup's manual action. It uses the existing write authorization and heating-write gate. A healthy coordinator, active observer, live valve frame within two minutes, and missing or overdue demand are required. The server serializes it against heating commands and rate-limits it per room to once every five minutes. It waits up to 16 seconds for the matching non-retained MQTT configure response. An acknowledged request waits for the next unsolicited demand report before reporting recovery. Setpoints, mode and joining remain under their existing owners.

## Read-only power meters

Socket rows are declared in config.silent.json under socket_monitors. GET /api/home/v1/state reports their room, watts, relay state, observation metadata, controllable capability, and current writable status.

POST /api/home/v1/sockets/commands takes a socket id and a Boolean on value. It uses the existing HTTP write authorization and relay write gate. Only a configured Zigbee socket explicitly marked controllable with a fresh relay observation is eligible. The response reports whether a subsequent device observation confirmed the change. The route shares the lighting command lock and leaves the lighting room and group inventory intact.

GET /api/home/v1/sockets/history returns hourlyPeaksW, with 24 completed hourly buckets including steady loads. It includes the trailing 24-hour energy total and the total for the last 30 completed UTC days. The energyPeriods flag advertises per-socket energy bars.

GET /api/home/v1/sockets/history?period=30d&id=pc returns a total and daily energyBars for the last 30 completed UTC days. The 365d period returns the total and bars for UTC calendar months intersecting the trailing 365 days. An edge month can be partial. Each bar includes a start timestamp, kWh, and partial flag. A null means no usable counter interval, and zero means measured zero. Totals and bars share the same validated counter increments. The API caches each socket and period independently.

The history route uses the configured Influx database. The legacy trendW field omits the line for steady readings. Missing buckets remain gaps. Energy uses increments from cumulative counters. Zigbee reports kWh and Shelly Gen 1 reports watt-minutes. Skip resets, implausible increments and gaps longer than three hours. Mark incomplete sums as partial and return no estimate when less than a quarter of the period is covered.

The history route needs a token scoped to read the mqtt bucket. Save it as influx-read-token beside the runtime config.json on Silent with owner-only permissions. An Influx administrator can provision it with user/provision-socket-history.py by passing the administrative credential in INFLUXDB_TOKEN. The script creates an independent reader and writes only the reader to the service config. Keep credentials outside Git. Live watt readings are independent of history access.

Run sh user/update-lighting.sh --refresh to update the inventory and runtime without changing current lighting or heating permissions.

### Rooms climate and outdoor weather

`roomClimate` in the state snapshot contains room IDs, display names, and the existing observation shape for `temperatureC` and `humidityPct`. The heating rooms reuse their ambient observations. `climate_rooms` configures additional read-only climate sources, including the Hallway square display and Balcony weather sensor. These rooms have no thermostat command scope.

Set `HOME_API_WEATHER_LOCATION` to a comma-separated decimal latitude and longitude in Silent's private environment to enable the Open-Meteo forecast for the surrounding area. Use town-centre coordinates. The API polls every 15 minutes and adds `outdoorWeather` to the state and state events with current temperature, relative humidity, weather code, daylight, observation time, sunset and the location's IANA time zone. The timestamps are Unix seconds. The payload is null until a fetch succeeds, and the Android app ages the last response. Upgrading an existing Silent installation requires merging `climate_rooms` into its active configuration.

For the same town-centre location, Silent caches one local day of Sun and Moon data from the U.S. Naval Observatory. The optional weather fields are `twilight` for civil dawn, sunrise, and end of civil dusk as Unix seconds, and `moonPhase` for illuminated percentage, waxing direction, and local date. When available, sunset uses the same solar source as twilight. Open-Meteo conditions continue if the astronomy request fails.

### Home aperture state

The state snapshot and events include `roomApertures` with a room ID and its list of contact names and `closed` readings. `true` means closed. The API accepts native Boolean contact reports and uses the same two-second replay check as the history collector when a Zigbee timestamp is present. Retained packets cannot confirm a contact. For an existing installation, merge the `aperture_rooms` mapping from the Silent configuration. The contact groups follow the heat-cut configuration and include the balcony door and both balcony windows under Living room.

## Office Retro light trial

Each eligible room snapshot can expose `retroLight` with `id`, `available`, `writable` and the most recently confirmed `curve`. The curve carries integer `master` (1–100), `left` and `right` (0–100), plus nullable `middle` (0–100). The client sends the same curve as `value` with `scope: "light"`, `id: "retro-light"` and `field: "curve"` to the authenticated `lighting/commands` endpoint. A null midpoint uses linear interpolation between the ends. Otherwise each half is interpolated separately. The API multiplies the sampled shape by the master and sends one non-retained eight-value batch, using the trial range 1000–3000. It reports confirmation only from a new matching STM32 reply with sync present.

The curve is separate from room, group and house power commands. The physical wall switch controls power, and `pc_power` still owns the original startup boost. The first trial assumes channel 1 is the left edge. Current curves are reconstructed from the observed output after an external change or service restart.

## Home room history

`GET /api/home/v1/rooms/<room>/history` reads the last 86,400 seconds for a configured Home room. Responses include query bounds as Unix seconds and live humidity and temperature samples from the same ambient sensor as the compact lane. Climate samples are the last observation in each five-minute bucket. The client treats gaps longer than one hour as incomplete coverage.

Room contacts use the existing aperture inventory and stored contact observations. Each lane includes closed, open and unknown intervals plus the observed opening and closing times where known. Hold a reported state for up to three hours as a provisional coverage limit. Gaps beyond that limit are unknown. Carry-in open time is counted inside the window, repeated values do not create openings, and overlapping contact interval durations are counted once. These observations are from the existing MQTT history. Historical valve demand remains unavailable until its source can be verified.
