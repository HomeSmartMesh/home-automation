import argparse
import hmac
import json
import os
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import paho.mqtt.client as mqtt

from battery_monitor import BatteryMonitor
from heating_control import HeatingControl, ValveRecovery
from hue_read import HueReader
from lighting import Lighting
from socket_history import LONG_PERIODS, SocketHistory
from state import HomeState, RequestError
from zigbee_health import ZigbeeHealth


PREFIX = "/api/home/v1"
LAN_PRINCIPAL = "home-lan"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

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

    def handle_api(self, method):
        url = urlsplit(self.path)
        path = url.path
        try:
            if path == "/healthz" and method == "GET":
                self.json_response(200, {
                    "brokerConnected": self.server.state.broker_connected()
                })
                return
            self.check_origin()
            principal = LAN_PRINCIPAL
            state = self.server.state
            if method == "GET" and path == PREFIX + "/health":
                self.json_response(200, {"brokerConnected": state.broker_connected()})
            elif method == "GET" and path == PREFIX + "/state":
                self.json_response(200, state.snapshot(principal))
            elif method == "GET" and path == PREFIX + "/batteries":
                self.json_response(200, self.server.batteries.snapshot(self.server.battery_hue))
            elif method == "GET" and path == PREFIX + "/sockets/history":
                params = parse_qs(url.query, keep_blank_values=True)
                periods = params.get("period")
                entities = params.get("id")
                if periods is not None and (len(periods) != 1 or periods[0] not in LONG_PERIODS):
                    raise RequestError(400, "Invalid socket history period")
                if periods is None:
                    self.json_response(200, self.server.socket_history.snapshot())
                else:
                    if not entities or len(entities) != 1 or entities[0] not in self.server.socket_history.ids:
                        raise RequestError(404, "Unknown socket history ID")
                    self.json_response(200, self.server.socket_history.snapshot(periods[0], entities[0]))
            elif method == "GET" and path.startswith(PREFIX + "/heating/recovery/"):
                room = path.rsplit("/", 1)[-1]
                self.json_response(200, self.server.valve_recovery.status(room))
            elif method == "GET" and path == PREFIX + "/events":
                self.events(principal)
            elif method == "GET" and path.startswith(PREFIX + "/commands/"):
                self.json_response(200, state.command(principal, path.rsplit("/", 1)[-1]))
            elif method == "POST" and path in (
                PREFIX + "/commands", PREFIX + "/lighting/commands", PREFIX + "/heating/commands",
                PREFIX + "/heating/recovery", PREFIX + "/sockets/commands",
            ):
                self.authorize_write()
                if self.headers.get_content_type() != "application/json":
                    raise RequestError(415, "Expected application/json")
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 4096:
                        raise RequestError(400, "Invalid command body length")
                    body = json.loads(self.rfile.read(length))
                except (ValueError, UnicodeError):
                    raise RequestError(400, "Invalid JSON command") from None
                if path == PREFIX + "/lighting/commands":
                    self.json_response(200, state.lighting.submit(body))
                elif path == PREFIX + "/sockets/commands":
                    self.json_response(200, state.lighting.submit_socket(body))
                elif path == PREFIX + "/heating/commands":
                    self.json_response(200, self.server.heating.submit(principal, body))
                elif path == PREFIX + "/heating/recovery":
                    self.json_response(200, self.server.valve_recovery.submit(body))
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
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=config["client_id"])
    if "HOME_API_MQTT_USERNAME" in os.environ:
        client.username_pw_set(os.environ["HOME_API_MQTT_USERNAME"],
                               os.environ.get("HOME_API_MQTT_PASSWORD"))

    def publish(topic, payload):
        # The HTTP request ID and device feedback drive confirmation. Keep MQTT
        # delivery ephemeral so reconnect does not retransmit a timed-out write.
        return client.publish(topic, json.dumps(payload), qos=0).rc == mqtt.MQTT_ERR_SUCCESS

    state = HomeState(config, args.database, publish)
    inventory = args.config.with_name("battery-inventory.yaml")
    if not inventory.is_file():
        inventory = Path(__file__).with_name("battery-inventory.yaml")
    batteries = BatteryMonitor.load(state, inventory)
    cache_path = config.get("battery_zigbee_state_path", "/opt/zigbee2mqtt/data/state.json")
    if cache_path:
        try:
            batteries.seed_zigbee(Path(cache_path))
        except (OSError, ValueError, TypeError, AttributeError):
            print("Battery inventory started without the Zigbee cache", flush=True)

    zigbee_base = config.get("zigbee_base_topic")
    zigbee = ZigbeeHealth(zigbee_base, state) if zigbee_base else None
    heating = HeatingControl(state)
    recovery = ValveRecovery(zigbee_base, config.get("valve_recovery_rooms", {}) if zigbee else {}, heating)

    state_subscription = None

    def on_connect(client, userdata, flags, result, properties):
        nonlocal state_subscription
        if not result.is_failure:
            topics = [*state.routes]
            if zigbee:
                topics.append(zigbee.response_topic)
            if recovery.rooms:
                topics.extend([recovery.response_topic, *recovery.topics])
            _, state_subscription = client.subscribe([(topic, 1) for topic in dict.fromkeys(topics)])
            battery_topics = [topic for topic in batteries.topics if topic not in topics]
            if battery_topics:
                client.subscribe([(topic, 1) for topic in battery_topics])

    def on_subscribe(client, userdata, message_id, reasons, properties):
        if message_id == state_subscription:
            state.broker_status(bool(reasons) and all(not reason.is_failure for reason in reasons))

    def on_disconnect(client, userdata, flags, result, properties):
        state.broker_status(False)

    def on_message(client, userdata, message):
        try:
            data = json.loads(message.payload)
        except (ValueError, UnicodeError):
            if state.scalar_routes.get(message.topic) != "relay_status":
                return
            data = message.payload.decode("ascii", errors="ignore")
        if zigbee and message.topic == zigbee.response_topic:
            zigbee.observe(data, message.retain)
        elif message.topic == recovery.response_topic:
            recovery.observe(message.topic, data, message.retain)
        else:
            if message.topic in recovery.topics:
                recovery.observe(message.topic, data, message.retain)
            state.observe(message.topic, data, message.retain)
            batteries.observe(message.topic, data, message.retain)

    hue_bridge = os.environ.get("HOME_API_HUE_BRIDGE")
    hue_pairing = os.environ.get("HOME_API_HUE_PAIRING_FILE")
    hue = HueReader(hue_bridge, hue_pairing, state.update_hue) if hue_bridge and hue_pairing else None

    state.lighting = Lighting(state, hue)

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    with ThreadingHTTPServer(("127.0.0.1", config["listen_port"]), Handler) as server:
        server.state = state
        server.batteries = batteries
        server.battery_hue = hue
        server.heating = heating
        server.valve_recovery = recovery
        server.socket_history = SocketHistory(state.socket_monitors, config.get("socket_history"),
                                              args.config.with_name("influx-read-token"))
        server.origin = os.environ.get("HOME_API_ORIGIN")
        server.write_token = os.environ.get("HOME_API_WRITE_TOKEN")
        client.connect_async(config["broker"], config["port"])
        client.loop_start()
        if hue:
            hue.start()
        if zigbee:
            zigbee.start()
        try:
            server.serve_forever()
        finally:
            if zigbee:
                zigbee.stop()
            client.disconnect()
            client.loop_stop()
            if hue:
                hue.stop()


if __name__ == "__main__":
    main()
