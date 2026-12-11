"""Exercise the API against a disposable, loopback-only Mosquitto instance."""

import json
import os
import queue
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4

import paho.mqtt.client as mqtt


ROOT = Path(__file__).resolve().parent


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(check):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        try:
            result = check()
        except (ConnectionError, urllib.error.URLError, OSError):
            result = None
        if result:
            return result
        time.sleep(0.1)
    raise AssertionError("Timed out waiting for isolated broker or API")


def main(directory):
    broker_port, web_port = free_port(), free_port()
    while web_port == broker_port:
        web_port = free_port()
    (directory / "mosquitto.conf").write_text(
        f"listener {broker_port} 127.0.0.1\nallow_anonymous true\n", encoding="utf-8")
    config = json.loads((ROOT / "config.silent.json").read_text())
    config.update(port=broker_port, listen_port=web_port, allow_writes=True,
                  allow_lighting_writes=True, allow_heating_writes=True)
    (directory / "config.json").write_text(json.dumps(config), encoding="utf-8")
    root_url = f"http://127.0.0.1:{web_port}/api/home/v1"
    origin = f"http://127.0.0.1:{web_port}"

    token = os.environ.get("HOME_API_WRITE_TOKEN")

    def request(path, body=None, requested_origin=origin, authorize=True):
        headers = {"Content-Type": "application/json", "Origin": requested_origin}
        if token and body is not None and authorize:
            headers["Authorization"] = "Bearer " + token
        data = json.dumps(body).encode() if body is not None else None
        return urllib.request.urlopen(urllib.request.Request(root_url + path, data=data, headers=headers),
                                      timeout=5)

    def read(path, body=None):
        with request(path, body) as response:
            return json.load(response)

    def snapshot(stream):
        while line := stream.readline():
            if line.startswith(b"data: "):
                return json.loads(line[6:])
        raise AssertionError("SSE stream disconnected")

    broker = subprocess.Popen([os.environ.get("MOSQUITTO", "mosquitto"),
                               "-c", str(directory / "mosquitto.conf")])
    backend = None
    device = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    subscribed = threading.Event()
    writes = queue.Queue()
    device.on_subscribe = lambda *args: subscribed.set()
    device.on_message = lambda client, userdata, message: writes.put(
        (message.topic, json.loads(message.payload)))
    try:
        def listen():
            with socket.create_connection(("127.0.0.1", broker_port), timeout=1):
                return True

        wait_for(listen)
        backend = subprocess.Popen(
            [sys.executable, str(ROOT / "server.py"), "--config", str(directory / "config.json"),
             "--database", str(directory / "state.db")],
            env={**{key: value for key, value in os.environ.items() if not key.startswith("HOME_API_HUE_")},
                 "HOME_API_ORIGIN": origin})
        wait_for(lambda: read("/state")["brokerConnected"])

        try:
            request("/state", requested_origin="https://other.invalid")
        except urllib.error.HTTPError as error:
            assert error.code == 403, error.code
        else:
            raise AssertionError("Cross-origin request should have been rejected")

        assert read("/health") == {"brokerConnected": True}
        assert read("/state")["brokerConnected"]
        if token:
            try:
                request("/commands", {"requestId": str(uuid4()), "entityId": "poster", "value": True},
                        authorize=False)
            except urllib.error.HTTPError as error:
                assert error.code == 401, error.code
                assert error.headers["WWW-Authenticate"] == "Bearer"
            else:
                raise AssertionError("Token-gated write should have been rejected")

        device.connect("127.0.0.1", broker_port)
        device.loop_start()
        light_topic = config["light"]["topic"]
        heat_topic = config["heating"]["topic"]
        bedroom_config = next(room for room in config["heating_rooms"] if room["id"] == "bedroom")
        bedroom_topic = bedroom_config["topic"]
        bedroom_target = "lzig/valve-diagnostics/bedroom/current_heating_setpoint"
        heat_target = "lzig/valve-diagnostics/livingroom/current_heating_setpoint"
        device.subscribe([(topic, 0) for topic in (
            light_topic + "/set", heat_topic + "/set", bedroom_topic + "/get", bedroom_topic + "/set",
        )])
        assert subscribed.wait(5)
        for topic, data in ((light_topic, {"state": "OFF"}),
                            (heat_target, {"valueC": 20, "observedAtMs": int(time.time() * 1000), "kind": "attributeReport"}),
                            (config["heating"]["ambient_topic"], {"temperature": 18.5})):
            device.publish(topic, json.dumps(data), qos=1).wait_for_publish(2)
        wait_for(lambda: read("/state")["heating"]["writable"])

        with request("/events") as web, request("/events") as android:
            assert snapshot(web)["light"]["on"]["value"] is False
            assert snapshot(android)["heating"]["targetC"]["value"] == 20
            command = {"requestId": str(uuid4()), "entityId": "poster", "value": True}
            result = read("/commands", command)
            assert result["status"] == "pending", result
            assert writes.get(timeout=5) == (light_topic + "/set", {"state": "ON"})
            assert snapshot(web)["light"]["command"]["status"] == "pending"
            assert snapshot(android)["light"]["command"]["status"] == "pending"
            device.publish(light_topic, '{"state":"ON"}', qos=1).wait_for_publish(2)
            assert snapshot(web)["light"]["on"]["value"] is True
            assert snapshot(android)["light"]["command"]["status"] == "confirmed"
            assert read("/commands/" + command["requestId"])["status"] == "confirmed"
        heat_command = {"requestId": str(uuid4()), "entityId": "livingroom", "value": 21}
        assert read("/commands", heat_command)["status"] == "pending"
        assert writes.get(timeout=5) == (heat_topic + "/set", {"current_heating_setpoint": 21})
        device.publish(heat_target, json.dumps({
            "valueC": 21, "observedAtMs": int(time.time() * 1000), "kind": "attributeReport",
        }), qos=1).wait_for_publish(2)
        wait_for(lambda: read("/commands/" + heat_command["requestId"])["status"] == "confirmed")
        assert read("/state")["light"]["on"]["value"] is True
        previous_handler = device.on_message

        def simulated_feedback(client, userdata, message):
            previous_handler(client, userdata, message)
            if message.topic == light_topic + "/set":
                client.publish(light_topic, message.payload, qos=1)
            if message.topic == bedroom_topic + "/get":
                client.publish(bedroom_topic, '{"occupied_heating_setpoint":21,"system_mode":"auto"}', qos=1)
                client.publish(bedroom_target, json.dumps({
                    "valueC": 18, "observedAtMs": int(time.time() * 1000), "kind": "readResponse",
                }), qos=1)
            if message.topic == bedroom_topic + "/set":
                client.publish(bedroom_target, json.dumps({
                    "valueC": json.loads(message.payload)["current_heating_setpoint"],
                    "observedAtMs": int(time.time() * 1000), "kind": "attributeReport",
                }), qos=1)

        device.on_message = simulated_feedback
        lighting = {"scope": "room", "id": "bedroom", "field": "on", "value": False}
        result = read("/lighting/commands", lighting)
        statuses = {item["id"]: item["status"] for item in result["results"]}
        assert statuses == {
            "hue:18": "unavailable", "hue:19": "unavailable",
            "hue:6": "unavailable", "poster": "confirmed",
        }, statuses
        assert writes.get(timeout=5) == (light_topic + "/set", {"state": "OFF"})
        assert read("/state")["light"]["on"]["value"] is False
        adjustment = {"scope": "room", "requestId": str(uuid4()), "id": "bedroom", "valueC": 20.5}
        assert read("/heating/commands", adjustment) == {
            "results": [{"id": "bedroom", "status": "confirmed"}],
        }
        assert writes.get(timeout=5) == (bedroom_topic + "/get", {"current_heating_setpoint": ""})
        assert writes.get(timeout=5) == (bedroom_topic + "/set", {"current_heating_setpoint": 20.5})
        bedroom = next(room for room in read("/state")["heatingRooms"] if room["id"] == "bedroom")
        assert bedroom["targetC"]["value"] == 20.5 and bedroom["mode"]["value"] == "auto"
        print("Isolated MQTT, lighting and heating HTTP, and two-client SSE smoke passed")
    finally:
        device.disconnect()
        device.loop_stop()
        if backend is not None:
            backend.terminate()
            backend.wait(timeout=5)
        broker.terminate()
        broker.wait(timeout=5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        main(Path(work))
