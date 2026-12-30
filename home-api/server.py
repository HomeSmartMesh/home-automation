import argparse
import hmac
import json
import os
import threading
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import paho.mqtt.client as mqtt
import yaml

from agent_chat import AgentChat
from app_release import app_release
from attestation import Attestation, Unavailable
from battery_changes import BatteryChanges
from battery_detection import BatteryDetection
from battery_monitor import BatteryMonitor
from device_health import DeviceHealth
from devices import Devices, parts
from radiator_health import RadiatorHealth
from heating_control import HeatingControl, ValveRecovery
from hue_read import HueReader
from lighting import Lighting
from retro_light import RetroLight
from outdoor_weather import OutdoorWeather
from socket_history import HISTORY_PERIODS, SocketHistory
from room_history import RoomHistory
from service_health import ServiceHealth
from state import HomeState, RequestError
from warning_store import WarningStore
from window_drops import WindowDrops
from zigbee_health import ZigbeeHealth
from zigbee_join import ZigbeeJoin


PREFIX = "/api/home/v1"
AGENTS = "/api/agents/v1/"
LAN_PRINCIPAL = "home-lan"
SIGN_IN = {prefix + "devices/" + call for prefix in (PREFIX + "/", AGENTS) for call in ("challenge", "hello", "login")}


class Entrance(ThreadingHTTPServer):
    """The way in for other devices, which need a key. Only the gateway uses it.

    The gateway runs on this machine too, so the address of a request doesn't tell where it came from. The port does.
    """
    needs_key = True

    def __init__(self, port, inside):
        self.inside = inside
        super().__init__(("127.0.0.1", port), Handler)

    def __getattr__(self, name):    # Everything else is shared with the server for programs on this machine.
        return getattr(self.__dict__["inside"], name)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def log_request(self, code="-", size="-"):
        # The open chat asks every second.
        if not (self.path.startswith(AGENTS) and code == 200):
            super().log_request(code, size)

    def json_response(self, status, value):
        payload = json.dumps(value, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        if status == 401:
            self.send_header("WWW-Authenticate", "Bearer")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def check_origin(self):
        origin = self.headers.get("Origin")
        if origin is not None and origin != self.server.origin:
            raise RequestError(403, "Unexpected origin")
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise RequestError(403, "Cross-site request")

    def authorize_write(self):
        token = self.server.write_token
        if not token:
            return
        scheme, _, supplied = self.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(supplied.encode(), token.encode()):
            raise RequestError(401, "A control token is required")

    def body(self, most):
        if self.headers.get_content_type() != "application/json":
            raise RequestError(415, "Expected application/json")
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= most:
                raise RequestError(400, "Invalid body length")
            return json.loads(self.rfile.read(length))
        except (ValueError, UnicodeError):
            raise RequestError(400, "Invalid JSON") from None

    def signed_in(self):
        """The device whose session the request carries."""
        scheme, _, key = self.headers.get("Authorization", "").partition(" ")
        device = self.server.devices.check(key) if scheme == "Bearer" and key else None
        if not device:
            raise RequestError(401, "A valid key is needed")
        return device

    def may(self, part):
        """Programs on this machine have no device and may do everything."""
        return self.device is None or part in parts(self.device["role"])

    def device_api(self, method, route):
        """Sign-in of devices with their own key, and the chat with the agents, which needs one."""
        body = self.body(100_000) if method == "POST" else None
        if method == "POST" and not isinstance(body, dict):
            raise RequestError(400, "Send a JSON object")
        devices = self.server.devices
        try:
            if method == "POST" and route == "devices/hello":
                return self.json_response(200, devices.hello(
                    body.get("key"), body.get("model"), body.get("certificates"), body.get("challenge")))
            if method == "POST" and route == "devices/challenge":
                return self.json_response(200, devices.challenge())
            if method == "POST" and route == "devices/login":
                session = devices.login(body.get("nonce"), body.get("signature"))
                if not session:
                    raise RequestError(401, "The device could not sign in")
                return self.json_response(200, session)
            device = self.signed_in()
            if method == "GET" and route == "devices/me":
                return self.json_response(200, {"role": device["role"], "parts": parts(device["role"])})
            if method == "POST" and route == "devices/push":
                devices.register_push(device["id"], body.get("token"))
                return self.json_response(200, {"ok": True})
        except ValueError as error:
            raise RequestError(400, str(error)) from None
        except Unavailable as error:
            raise RequestError(503, str(error)) from None
        if route.startswith("devices/") or self.server.agent_chat is None:
            raise RequestError(404, "Route not found")
        if "agents" not in parts(device["role"]):
            raise RequestError(403, "The role of this device doesn't get the agents")
        self.json_response(*self.server.agent_chat.forward(method, route, body))

    def events(self, principal):
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        state = self.server.state
        previous = None
        silent = 0
        while True:
            with state.changed:
                snapshot = state.snapshot(principal)
            if snapshot != previous:
                self.wfile.write(f"data: {json.dumps(snapshot, allow_nan=False)}\n\n".encode())
                previous = snapshot
                silent = 0
            elif silent == 4:
                self.wfile.write(b": heartbeat\n\n")
                silent = 0
            with state.changed:
                state.changed.wait_for(lambda: state.revision != snapshot["revision"], timeout=2)
            silent += 1
            if self.device and not self.server.devices.approved_id(self.device["id"]):
                return

    def handle_api(self, method):
        url = urlsplit(self.path)
        path = url.path
        self.device = None
        try:
            if path == "/healthz" and method == "GET":
                self.json_response(200, {
                    "brokerConnected": self.server.state.broker_connected()
                })
                return
            self.check_origin()
            if getattr(self.server, "needs_key", False) and path not in SIGN_IN:
                device = self.signed_in()
                if not device["hardware"]:
                    raise RequestError(403, "This phone needs the newest Home App and a new approval")
                self.device = device
                if not path.startswith(AGENTS) and not path.startswith(PREFIX + "/devices/") and not self.may("home"):
                    raise RequestError(403, "The role of this device doesn't get the home")
            principal = LAN_PRINCIPAL
            state = self.server.state
            if path.startswith(AGENTS):
                self.device_api(method, path[len(AGENTS):])
            elif path.startswith(PREFIX + "/devices/"):
                self.device_api(method, path[len(PREFIX) + 1:])
            elif method == "GET" and path == PREFIX + "/health":
                self.json_response(200, {"brokerConnected": state.broker_connected()})
            elif method == "GET" and path == PREFIX + "/state":
                self.json_response(200, {
                    **state.snapshot(principal), "app": app_release(self.server.app_release_path),
                    # There is one read mark for the whole home, and only devices that are notified see and set it.
                    "unreadWarnings": self.server.warning_store.unread() if self.may("notifications") else 0,
                })
            elif method == "GET" and path == PREFIX + "/device-health":
                snapshot = self.server.device_health.snapshot(state.broker_connected(), state.zigbee_healthy)
                snapshot["join"] = self.server.zigbee_join.snapshot()
                self.json_response(200, self.server.radiators.attach(snapshot))
            elif method == "GET" and path == PREFIX + "/warnings":
                warnings = self.server.warning_store.snapshot()
                if not self.may("notifications"):
                    warnings = [{**warning, "read": True} for warning in warnings]
                self.json_response(200, {**self.server.window_drops.snapshot(), "warnings": warnings})
            elif method == "GET" and path == PREFIX + "/services":
                if self.server.service_health is None:
                    raise RequestError(404, "Service diagnostics are disabled")
                self.json_response(200, self.server.service_health.snapshot())
            elif method == "GET" and path == PREFIX + "/batteries":
                snapshot = self.server.batteries.snapshot(self.server.battery_hue)
                presets, changes = self.server.battery_changes.snapshot()
                for device in snapshot["devices"]:
                    device["changes"] = changes.get((device["transport"], device["id"]), [])
                self.json_response(200, {**snapshot, "presets": presets, "replacementHistory": True})
            elif method == "GET" and path.startswith(PREFIX + "/rooms/") and path.endswith("/history"):
                room = path[len(PREFIX + "/rooms/"):-len("/history")]
                if room not in self.server.room_history.rooms:
                    raise RequestError(404, "Unknown history room")
                self.json_response(200, self.server.room_history.snapshot(room))
            elif method == "GET" and path == PREFIX + "/sockets/history":
                params = parse_qs(url.query, keep_blank_values=True)
                periods = params.get("period")
                entities = params.get("id")
                if periods is not None and (len(periods) != 1 or periods[0] not in HISTORY_PERIODS):
                    raise RequestError(400, "Invalid socket history period")
                if periods is None:
                    self.json_response(200, self.server.socket_history.snapshot())
                else:
                    if not entities or len(entities) != 1 or entities[0] not in self.server.socket_history.ids:
                        raise RequestError(404, "Unknown socket history ID")
                    self.json_response(200, self.server.socket_history.snapshot(periods[0], entities[0]))
            elif method == "GET" and path.startswith(PREFIX + "/heating/recovery/"):
                room = path.rsplit("/", 1)[-1]
                result = self.server.valve_recovery.status(room)
                result["radiatorHealth"] = self.server.radiators.status(room)
                self.json_response(200, result)
            elif method == "GET" and path == PREFIX + "/events":
                self.events(principal)
            elif method == "GET" and path.startswith(PREFIX + "/commands/"):
                self.json_response(200, state.command(principal, path.rsplit("/", 1)[-1]))
            elif method == "POST" and path in (
                PREFIX + "/commands", PREFIX + "/lighting/commands", PREFIX + "/heating/commands",
                PREFIX + "/heating/recovery", PREFIX + "/sockets/commands", PREFIX + "/batteries/changes",
                PREFIX + "/device-health/scan", PREFIX + "/device-health/interview",
                PREFIX + "/device-health/configure", PREFIX + "/device-health/join",
                PREFIX + "/device-health/join/close", PREFIX + "/warnings/read",
            ):
                if self.device is None:
                    self.authorize_write()
                elif path == PREFIX + "/warnings/read" and not self.may("notifications"):
                    raise RequestError(403, "The role of this device doesn't mark warnings as read")
                body = self.body(4096)
                if path == PREFIX + "/lighting/commands":
                    self.json_response(200, state.lighting.submit(body))
                elif path == PREFIX + "/sockets/commands":
                    self.json_response(200, state.lighting.submit_socket(body))
                elif path == PREFIX + "/heating/commands":
                    self.json_response(200, self.server.heating.submit(principal, body))
                elif path == PREFIX + "/heating/recovery":
                    if isinstance(body, dict) and body.get("action") in {"force_close", "restore_auto"}:
                        if set(body) != {"action", "id"}:
                            raise RequestError(400, "Expected one heater ID and action")
                        start = (self.server.radiators.start_close if body["action"] == "force_close"
                                 else self.server.radiators.start_restore)
                        self.json_response(200, start(body["id"]))
                    else:
                        self.json_response(200, self.server.valve_recovery.submit(body))
                elif path == PREFIX + "/batteries/changes":
                    self.json_response(200, self.server.battery_changes.submit(body))
                elif path == PREFIX + "/warnings/read":
                    ids = body.get("ids") if isinstance(body, dict) and set(body) == {"ids"} else None
                    if not isinstance(ids, list) or not all(type(id) is int and 0 < id < 2**53 for id in ids):
                        raise RequestError(400, "Expected warning ids")
                    self.json_response(200, self.server.warning_store.mark_read(ids))
                elif path == PREFIX + "/device-health/scan":
                    if body != {}:
                        raise RequestError(400, "Expected an empty scan request")
                    if not state.broker_connected() or state.zigbee_healthy is not True:
                        raise RequestError(503, "Zigbee is unavailable")
                    status = self.server.device_health.start_scan(self.server.publish_mqtt)
                    if status != "running":
                        raise RequestError(503, "Could not start the Zigbee scan")
                    self.json_response(200, {"status": status})
                elif path == PREFIX + "/device-health/interview":
                    ieee = body.get("id") if isinstance(body, dict) and set(body) == {"id"} else None
                    if not isinstance(ieee, str) or not ieee.startswith("0x"):
                        raise RequestError(400, "Expected a device id")
                    if not state.broker_connected() or state.zigbee_healthy is not True:
                        raise RequestError(503, "Zigbee is unavailable")
                    status = self.server.device_health.start_interview(ieee, self.server.publish_mqtt)
                    if status == "busy":
                        raise RequestError(409, "Another interview is running")
                    if status == "unknown_device":
                        raise RequestError(404, "Device is not registered")
                    if status != "running":
                        raise RequestError(503, "Could not start the interview")
                    self.json_response(200, {"status": status})
                elif path == PREFIX + "/device-health/configure":
                    ieee = body.get("id") if isinstance(body, dict) and set(body) == {"id"} else None
                    if not isinstance(ieee, str) or not ieee.startswith("0x"):
                        raise RequestError(400, "Expected a device id")
                    if not state.broker_connected() or state.zigbee_healthy is not True:
                        raise RequestError(503, "Zigbee is unavailable")
                    status = self.server.device_health.start_configure(ieee, self.server.publish_mqtt)
                    if status == "busy":
                        raise RequestError(409, "Another reconfiguration is running")
                    if status == "unknown_device":
                        raise RequestError(404, "Device is not registered")
                    if status != "running":
                        raise RequestError(503, "Could not start the reconfiguration")
                    self.json_response(200, {"status": status})
                elif path == PREFIX + "/device-health/join":
                    if (not isinstance(body, dict) or not {"router"} <= set(body) <= {"router", "id"}
                            or not all(isinstance(value, str) and value.startswith("0x") for value in body.values())):
                        raise RequestError(400, "Expected a router id and an optional device id")
                    if not state.broker_connected() or state.zigbee_healthy is not True:
                        raise RequestError(503, "Zigbee is unavailable")
                    status = self.server.zigbee_join.start(body["router"], body.get("id"),
                                                           *self.server.device_health.join_candidates())
                    if status == "busy":
                        raise RequestError(409, "Joining is already open")
                    if status in ("unknown_router", "unknown_device"):
                        raise RequestError(404, "Router or device is not known")
                    if status != "running":
                        raise RequestError(503, "Could not open joining")
                    self.json_response(200, {"status": status})
                elif path == PREFIX + "/device-health/join/close":
                    if body != {}:
                        raise RequestError(400, "Expected an empty close request")
                    # Closing is allowed even when the bridge health check is failing.
                    if not state.broker_connected() or self.server.zigbee_join.stop() != "closing":
                        raise RequestError(503, "Could not close joining")
                    self.json_response(200, {"status": "closing"})
                else:
                    result = state.submit(principal, body)
                    self.json_response(202 if result["status"] == "pending" else 200, result)
            else:
                raise RequestError(404, "Route not found")
        except RequestError as error:
            # A rejected request can leave bytes from an unread body.
            if method == "POST":
                self.close_connection = True
            self.json_response(error.status, {"error": str(error)})
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            self.close_connection = True

    def do_GET(self):
        self.handle_api("GET")

    def do_POST(self):
        self.handle_api("POST")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    service_health = ServiceHealth(args.database.with_name("service-health.sqlite3"), config["listen_port"]) \
        if config.get("service_diagnostics") is True else None
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=config["client_id"])
    if "HOME_API_MQTT_USERNAME" in os.environ:
        client.username_pw_set(os.environ["HOME_API_MQTT_USERNAME"],
                               os.environ.get("HOME_API_MQTT_PASSWORD"))

    def publish(topic, payload):
        # The HTTP request ID and device feedback drive confirmation. Keep MQTT
        # delivery ephemeral so reconnect does not retransmit a timed-out write.
        return client.publish(topic, json.dumps(payload), qos=0).rc == mqtt.MQTT_ERR_SUCCESS

    state = HomeState(config, args.database, publish)
    outdoor_weather = OutdoorWeather.configured(os.environ.get("HOME_API_WEATHER_LOCATION"),
                                                state.set_outdoor_weather)
    inventory = args.config.with_name("battery-inventory.yaml")
    if not inventory.is_file():
        inventory = Path(__file__).with_name("battery-inventory.yaml")
    batteries = BatteryMonitor.load(state, inventory)
    battery_changes = BatteryChanges(state, batteries.inventory)
    influx_token = args.config.with_name("influx-read-token")
    battery_detection = BatteryDetection(battery_changes, config.get("socket_history"),
                                         influx_token, config.get("battery_detection", {}))
    cache_path = config.get("battery_zigbee_state_path", "/opt/zigbee2mqtt/data/state.json")
    if cache_path:
        try:
            batteries.seed_zigbee(Path(cache_path))
        except (OSError, ValueError, TypeError, AttributeError):
            print("Battery inventory started without the Zigbee cache", flush=True)

    zigbee_base = config.get("zigbee_base_topic")
    zigbee = ZigbeeHealth(zigbee_base, state) if zigbee_base else None
    policy_path = args.config.with_name("telemetry-policy.yaml")
    if not policy_path.is_file():
        policy_path = Path(__file__).with_name("telemetry-policy.yaml")
    try:
        telemetry_policy = yaml.safe_load(policy_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        print("Device health started without the telemetry policy", flush=True)
        telemetry_policy = None
    device_health = DeviceHealth(
        zigbee_base, Path(cache_path).with_name("database.db") if cache_path else None,
        batteries.inventory, args.database.with_name("zigbee-parents.json"),
        config.get("socket_monitors", ()), policy=telemetry_policy,
        state_path=Path(cache_path) if cache_path else None,
        fields_path=args.database.with_name("zigbee-fields.json"),
    )
    zigbee_join = ZigbeeJoin(zigbee_base, publish)
    heating = HeatingControl(state)
    radiators = RadiatorHealth(zigbee_base, config.get("radiator_health_rooms", {}), heating, device_health)
    recovery = ValveRecovery(zigbee_base, config.get("valve_recovery_rooms", {}) if zigbee else {}, heating)

    retro_room = config.get("retro_light_room")
    retro = RetroLight(retro_room, publish) if retro_room else None
    retro_stop = threading.Event()

    def poll_retro():
        while not retro_stop.is_set():
            retro.refresh()
            retro_stop.wait(15)

    state_subscription = None

    def on_connect(client, userdata, flags, result, properties):
        nonlocal state_subscription
        if not result.is_failure:
            topics = [*state.routes]
            if retro:
                topics.append(retro.response_topic)
            if zigbee:
                topics.extend((zigbee.response_topic, device_health.registry_topic, device_health.map_topic,
                               device_health.interview_topic, device_health.observation_topic,
                               device_health.configure_topic, zigbee_join.response_topic,
                               zigbee_join.event_topic, zigbee_join.info_topic))
            if radiators.rooms:
                topics.extend((radiators.event_topic, radiators.command_topic))
            if recovery.rooms:
                topics.extend([recovery.response_topic, *recovery.topics])
            _, state_subscription = client.subscribe([(topic, 1) for topic in dict.fromkeys(topics)])
            battery_topics = [topic for topic in batteries.topics if topic not in topics]
            if battery_topics:
                client.subscribe([(topic, 1) for topic in battery_topics])

    def on_subscribe(client, userdata, message_id, reasons, properties):
        if message_id == state_subscription:
            connected = bool(reasons) and all(not reason.is_failure for reason in reasons)
            state.broker_status(connected)
            if connected:
                state.request_sleepy_targets()
            if retro:
                retro.broker_status(connected)

    def on_disconnect(client, userdata, flags, result, properties):
        state.broker_status(False)
        if retro:
            retro.broker_status(False)
        device_health.disconnect()
        zigbee_join.disconnect()

    def on_message(client, userdata, message):
        try:
            data = json.loads(message.payload)
        except (ValueError, UnicodeError):
            if state.scalar_routes.get(message.topic) != "relay_status":
                return
            data = message.payload.decode("ascii", errors="ignore")
        if retro and message.topic == retro.response_topic:
            retro.observe(data, message.retain)
        elif message.topic == device_health.registry_topic:
            device_health.observe_registry(data)
        elif message.topic == device_health.map_topic:
            if not message.retain:
                device_health.observe_map(data)
        elif message.topic == device_health.interview_topic:
            if not message.retain:
                device_health.observe_interview(data)
        elif message.topic == zigbee_join.info_topic:
            zigbee_join.observe_info(data)
        elif message.topic == zigbee_join.response_topic:
            if not message.retain:
                zigbee_join.observe_response(data)
        elif message.topic == zigbee_join.event_topic:
            if not message.retain:
                zigbee_join.observe_event(data)
        elif message.topic == device_health.observation_topic:
            if not message.retain:
                device_health.observe_fields(data)
                radiators.observe(data)
        elif radiators.rooms and (message.topic == radiators.event_topic or message.topic.endswith("/set")):
            if not message.retain:
                radiators.observe_event(message.topic, data)
        elif zigbee and message.topic == zigbee.response_topic:
            zigbee.observe(data, message.retain)
        elif message.topic in (recovery.response_topic, device_health.configure_topic):
            # Valve recovery and Health each match only their own transaction.
            recovery.observe(message.topic, data, message.retain)
            if not message.retain:
                device_health.observe_configure(data)
        else:
            if message.topic in recovery.topics:
                recovery.observe(message.topic, data, message.retain)
            state.observe(message.topic, data, message.retain)
            batteries.observe(message.topic, data, message.retain)

    hue_bridge = os.environ.get("HOME_API_HUE_BRIDGE")
    hue_pairing = os.environ.get("HOME_API_HUE_PAIRING_FILE")
    hue = HueReader(hue_bridge, hue_pairing, state.update_hue) if hue_bridge and hue_pairing else None

    state.lighting = Lighting(state, hue, retro)

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    with ThreadingHTTPServer(("127.0.0.1", config["listen_port"]), Handler) as server:
        server.state = state
        server.service_health = service_health
        server.batteries = batteries
        server.device_health = device_health
        server.zigbee_join = zigbee_join
        server.publish_mqtt = publish
        server.battery_changes = battery_changes
        server.battery_hue = hue
        server.heating = heating
        server.valve_recovery = recovery
        server.radiators = radiators
        server.room_history = RoomHistory(state, config.get("socket_history"), influx_token)
        server.warning_store = WarningStore(args.database)
        server.devices = Devices(args.database, Attestation())
        server.agent_chat = AgentChat(**config["agents"]) if config.get("agents") else None
        server.window_drops = WindowDrops(
            config.get("window_temperature_sensors"), state.aperture_rooms,
            {room["id"]: room["name"] for room in state.heating_by_id.values()},
            config.get("outdoor_temperature_topic"), config.get("socket_history"), influx_token)
        server.socket_history = SocketHistory(state.socket_monitors, config.get("socket_history"),
                                              influx_token)
        server.app_release_path = config.get("app_release_path", "~/.local/share/home-app/version.json")
        server.origin = os.environ.get("HOME_API_ORIGIN")
        server.write_token = os.environ.get("HOME_API_WRITE_TOKEN")
        client.connect_async(config["broker"], config["port"])
        client.loop_start()
        if retro:
            threading.Thread(target=poll_retro, name="retro-light-status", daemon=True).start()
        if hue:
            hue.start()
        if zigbee:
            zigbee.start()
        radiators.start()
        battery_detection.start()
        if outdoor_weather:
            outdoor_weather.start()
        if service_health:
            service_health.start()
        entrance = Entrance(config["gateway_port"], server) if config.get("gateway_port") else None
        if entrance:
            threading.Thread(target=entrance.serve_forever, name="gateway-entrance", daemon=True).start()
        try:
            server.serve_forever()
        finally:
            if entrance:
                entrance.shutdown()
                entrance.server_close()
            retro_stop.set()
            radiators.stop()
            if service_health:
                service_health.stop()
            if outdoor_weather:
                outdoor_weather.stop()
            battery_detection.stop()
            if zigbee:
                zigbee.stop()
            client.disconnect()
            client.loop_stop()
            if hue:
                hue.stop()


if __name__ == "__main__":
    main()
