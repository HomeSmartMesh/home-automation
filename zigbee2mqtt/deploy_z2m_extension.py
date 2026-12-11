"""Install or remove a Home Automation extension through the local Zigbee2MQTT bridge."""

import argparse
import json
import re
import time
from pathlib import Path
from queue import Empty, Queue
from threading import Event
from uuid import uuid4

import paho.mqtt.client as mqtt


class Bridge:
    def __init__(self, base, timeout):
        self.base = base
        self.timeout = timeout
        self.messages = Queue()
        self.ready = Event()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.client.on_connect = self.on_connect
        self.client.on_subscribe = self.on_subscribe
        self.client.on_message = self.on_message

    def on_connect(self, client, userdata, flags, reason, properties):
        if not reason.is_failure:
            client.subscribe([(f"{self.base}/bridge/extensions", 0),
                              (f"{self.base}/bridge/response/extension/+", 0)])

    def on_subscribe(self, client, userdata, message_id, reasons, properties):
        if reasons and all(not reason.is_failure for reason in reasons):
            self.ready.set()

    def on_message(self, client, userdata, message):
        try:
            payload = json.loads(message.payload)
        except ValueError:
            return
        self.messages.put((message.topic, payload, message.retain))

    def receive(self, predicate):
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            try:
                item = self.messages.get(timeout=max(0, deadline - time.monotonic()))
            except Empty:
                break
            if predicate(*item):
                return item[1]
        raise TimeoutError("Zigbee2MQTT did not return the expected response")

    def extensions(self, retained=None):
        data = self.receive(lambda topic, value, flag: topic == f"{self.base}/bridge/extensions"
                            and isinstance(value, list) and (retained is None or flag == retained))
        return {entry["name"]: entry["code"] for entry in data}

    def change(self, action, name, code=None):
        transaction = uuid4().hex
        body = {"name": name, "transaction": transaction}
        if code is not None:
            body["code"] = code
        root = f"{self.base}/bridge"
        result = self.client.publish(f"{root}/request/extension/{action}", json.dumps(body), retain=False)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError("Unable to publish the extension request")
        # The extension list can arrive before the operation reply.
        registry = None

        def matches(topic, payload, retained):
            nonlocal registry
            if topic == f"{root}/extensions" and isinstance(payload, list) and not retained:
                registry = {entry["name"]: entry["code"] for entry in payload}
            return (topic == f"{root}/response/extension/{action}" and not retained
                    and isinstance(payload, dict) and payload.get("transaction") == transaction)

        reply = self.receive(matches)
        if reply.get("status") != "ok":
            raise RuntimeError(reply.get("error", "Zigbee2MQTT rejected the extension request"))
        if registry is None:
            registry = self.extensions(retained=False)
        if registry.get(name) != code:
            raise RuntimeError("The bridge extension registry did not reflect the requested change")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-topic", default="lzig")
    parser.add_argument("--timeout", type=float, default=15)
    modes = parser.add_subparsers(dest="action", required=True)
    install = modes.add_parser("install")
    install.add_argument("source", type=Path)
    install.add_argument("--replace", action="store_true", help="Replace an existing version with different source")
    remove = modes.add_parser("remove")
    remove.add_argument("name")
    args = parser.parse_args()
    name = args.source.name if args.action == "install" else args.name
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*\.js", name):
        parser.error("Expected a simple JavaScript extension filename")
    code = args.source.read_text(encoding="utf-8") if args.action == "install" else None
    bridge = Bridge(args.base_topic, args.timeout)
    bridge.client.connect("127.0.0.1", 1883)
    bridge.client.loop_start()
    try:
        if not bridge.ready.wait(args.timeout):
            raise TimeoutError("Could not subscribe to the local Zigbee2MQTT bridge")
        previous = bridge.extensions(retained=True).get(name)
        if previous == code:
            print(f"{name} already matches the requested state")
            return
        if code is not None and previous is not None and not args.replace:
            raise RuntimeError("A different version is installed. Review it before passing --replace.")
        bridge.change("remove" if code is None else "save", name, code)
        print(f"Verified {args.action} of {name} in the Zigbee2MQTT registry")
    except (RuntimeError, TimeoutError) as exc:
        parser.exit(1, f"{exc}\n")
    finally:
        bridge.client.disconnect()
        bridge.client.loop_stop()


if __name__ == "__main__":
    main()
