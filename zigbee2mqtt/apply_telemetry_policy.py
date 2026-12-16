"""Reconcile Silent reporting options with the Home Automation policy."""

import argparse
import json
import logging
from pathlib import Path
from queue import Empty, Queue
import time
from uuid import uuid4

import paho.mqtt.client as mqtt
import yaml


LOG = logging.getLogger(__name__)
BASE = "lzig/bridge"


class Bridge:
    def __init__(self):
        self.registry = {}
        self.config = None
        self.replies = Queue()
        self.lifecycle = Queue()
        self.client = mqtt.Client()
        self.client.on_connect = self.connect
        self.client.on_message = self.receive
        self.client.connect("127.0.0.1")
        self.client.loop_start()

    def connect(self, client, userdata, flags, result):
        if result == 0:
            client.subscribe([(f"{BASE}/{suffix}", 0)
                              for suffix in ("devices", "info", "event", "response/device/#")])

    def receive(self, client, userdata, message):
        try:
            data = json.loads(message.payload)
        except ValueError:
            return
        if message.topic == f"{BASE}/devices":
            self.registry = {item["ieee_address"]: item for item in data}
        elif message.topic == f"{BASE}/info":
            self.config = data["config"].get("devices", {})
        elif message.topic == f"{BASE}/event" and not message.retain:
            pair = data.get("data", {})
            if data.get("type") == "device_interview" and pair.get("status") == "successful":
                self.lifecycle.put(pair["ieee_address"])
            elif data.get("type") == "device_joined":
                LOG.info("Joined %s, waiting for interview", pair.get("ieee_address"))
        elif not message.retain and data.get("transaction"):
            self.replies.put(data)

    def ready(self):
        deadline = time.monotonic() + 10
        while self.config is None or not self.registry:
            if time.monotonic() > deadline:
                raise TimeoutError("Zigbee2MQTT registry unavailable")
            time.sleep(0.1)

    def request(self, operation, body):
        transaction = uuid4().hex
        self.client.publish(f"{BASE}/request/device/{operation}",
                            json.dumps({**body, "transaction": transaction}))
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            try:
                reply = self.replies.get(timeout=max(0, deadline - time.monotonic()))
            except Empty:
                break
            if reply.get("transaction") == transaction:
                if reply["status"] != "ok":
                    raise RuntimeError(reply.get("error", operation))
                return reply["data"]
        raise TimeoutError(operation)


def reporting_rules(policy, device):
    profile = policy["socket_reporting_profiles"]["zigbee_metering"]
    model = (device.get("definition") or {}).get("model")
    desired = {}
    if model in policy["reconciliation"]["metering_models"]:
        desired.update({(rule["cluster"], rule["attribute"]): rule for rule in profile["rules"]})
    for key in ("battery", "internal_device_temperature"):
        config = policy["reporting_defaults"][key]
        cluster, attribute = ("genPowerCfg", "batteryPercentageRemaining") if key == "battery" else (
            "genDeviceTempCfg", "currentTemperature")
        desired[cluster, attribute] = config
    for endpoint, data in device.get("endpoints", {}).items():
        # A saved supported rule supplies the encoding and threshold. Do not invent
        # a threshold or configure a manufacturer-specific cluster by name.
        attributes = {}
        for saved in data.get("configured_reportings", []):
            key = saved["cluster"], saved["attribute"]
            if key in desired and type(saved.get("reportable_change")) in (int, float):
                attributes[key] = saved
        for (cluster, attribute), saved in attributes.items():
            target = desired[cluster, attribute]
            if (saved["minimum_report_interval"], saved["maximum_report_interval"]) == (
                    target["minimum_interval_seconds"], target["maximum_interval_seconds"]):
                continue
            before = {k: saved[k] for k in ("minimum_report_interval", "maximum_report_interval", "reportable_change")}
            yield {
                "endpoint": int(endpoint), "cluster": cluster, "attribute": attribute,
                "minimum_report_interval": target["minimum_interval_seconds"],
                "maximum_report_interval": target["maximum_interval_seconds"],
                "reportable_change": saved["reportable_change"],
            }, before


def reconcile(bridge, policy, selected, apply, audit):
    pending = 0
    options_target = policy["socket_reporting_profiles"]["zigbee_poll_30"]["measurement_poll_interval_seconds"]
    for ieee, device in sorted(bridge.registry.items()):
        if selected and ieee not in selected:
            continue
        if device.get("interview_state") != "SUCCESSFUL" or device.get("disabled"):
            continue
        definition = device.get("definition") or {}
        model = definition.get("model")
        name = device["friendly_name"]
        if model in policy["reconciliation"]["polling_models"] and any(
                option.get("property") == "measurement_poll_interval" for option in definition.get("options", [])):
            previous = bridge.config.get(ieee, bridge.config.get(name, {})).get("measurement_poll_interval", 60)
            if previous != options_target:
                body = {"id": ieee, "options": {"measurement_poll_interval": options_target}}
                LOG.info("%s polling %ss → %ss", name, previous, options_target)
                pending += 1
                if apply:
                    audit({"name": name, "operation": "options", "before": previous, "request": body})
                    try:
                        reply = bridge.request("options", body)
                        LOG.info("%s poll option acknowledged, restart_required=%s", name, reply["restart_required"])
                    except (TimeoutError, RuntimeError) as error:
                        LOG.warning("%s poll option pending: %s", name, error)
        for target, before in reporting_rules(policy, device):
            body = {"id": ieee, **target}
            LOG.info("%s %s %s/%s → %s/%s", name, target["attribute"],
                     before["minimum_report_interval"], before["maximum_report_interval"],
                     target["minimum_report_interval"], target["maximum_report_interval"])
            pending += 1
            if apply:
                audit({"name": name, "operation": "reporting/configure", "before": before, "request": body})
                try:
                    bridge.request("reporting/configure", body)
                    reply = bridge.request("reporting/read", {k: body[k] for k in ("id", "endpoint", "cluster")} |
                                           {"configs": [{"attribute": body["attribute"]}]})
                    if not any(row.get("status") == 0 and
                               (row.get("minRepIntval"), row.get("maxRepIntval"), row.get("repChange")) ==
                               (body["minimum_report_interval"], body["maximum_report_interval"],
                                body["reportable_change"]) for row in reply["configs"]):
                        LOG.warning("%s %s device readback differs: %s", name, body["attribute"], reply["configs"])
                    else:
                        LOG.info("%s %s device readback verified", name, body["attribute"])
                except (TimeoutError, RuntimeError) as error:
                    LOG.warning("%s %s pending: %s", name, body["attribute"], error)
        if selected and not definition:
            LOG.warning("%s has no supported definition", name)
    LOG.info("Evaluated reporting policy, %s proposed changes", pending)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", type=Path, default=Path(__file__).with_name("telemetry-policy.yaml"))
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--device", action="append", default=[])
    parser.add_argument("--audit", type=Path, default=Path.home() / ".local/state/telemetry-policy/changes.jsonl")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    def audit(entry):
        args.audit.parent.mkdir(parents=True, exist_ok=True)
        with args.audit.open("a", encoding="utf-8") as file:
            file.write(json.dumps({"time": time.time(), **entry}) + "\n")

    bridge = Bridge()
    bridge.ready()
    policy = yaml.safe_load(args.policy.read_text())
    reconcile(bridge, policy, set(args.device), args.apply and not args.watch, audit)
    if not args.watch:
        return
    while True:
        try:
            ieee = bridge.lifecycle.get(timeout=policy["reconciliation"]["interval_seconds"])
        except Empty:
            # Drift checks are passive. Repeated timeouts must not create periodic radio writes.
            reconcile(bridge, yaml.safe_load(args.policy.read_text()), set(), False, audit)
            continue
        time.sleep(8)
        batch = {ieee}
        while not bridge.lifecycle.empty():
            batch.add(bridge.lifecycle.get_nowait())
        reconcile(bridge, yaml.safe_load(args.policy.read_text()), batch, args.apply, audit)


if __name__ == "__main__":
    main()
