"""Persist selected live observations with the Silent telemetry policy."""

import json
import logging
import math
import time
from threading import RLock

from influxdb_client import Point, WritePrecision


LOG = logging.getLogger(__name__)
SHELLY_VALVE = "SBTR-001AEU"
VALVE_MODELS = ("SPZB0001", SHELLY_VALVE)
TEMPERATURES = ("current_heating_setpoint", "occupied_heating_setpoint", "local_temperature")


class TelemetryStorage:
    def __init__(self, policy, write, add_tags):
        self.policy = policy
        self.write = write
        self.add_tags = add_tags
        self.lock = RLock()
        self.windows = {}
        self.previous = {}
        self.valves = {}
        self.contact_names = set()
        self.known_sockets = {item["ieee"]: item for item in policy["sockets"].values() if "ieee" in item}
        self.meters = self.known_sockets
        self.socket_topics = {item["mqtt_topic"] for item in self.meters.values()}
        self.shelly_topics = {
            item["mqtt_topic_prefix"]: item["history_name"]
            for item in policy["sockets"].values() if "mqtt_topic_prefix" in item
        }

    def point(self, measurement, group, name, fields, stamp, tags=None):
        item = {"tags": {"group": group, "name": name, **(tags or {})}}
        self.add_tags(item)
        point = Point(measurement).time(stamp, WritePrecision.NS)
        for key, value in item["tags"].items():
            point.tag(key, value)
        for key, value in fields.items():
            point.field(key, value)
        return point

    def changed(self, key, value):
        if self.previous.get(key) == value:
            return False
        self.previous[key] = value
        return True

    def store_socket(self, group, name, fields, stamp, relay=True):
        events = []
        if relay and fields.get("state") in ("ON", "OFF") and self.changed((group, name, "relay"), fields["state"]):
            events.append(self.point("socket_event", group, name, {"relay_on": fields["state"] == "ON"}, stamp))
        for field in ("power", "energy"):
            value = fields.get(field)
            if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
                continue
            width = self.policy["socket_storage"][field]["window_seconds"] * 10**9
            end = (stamp // width + 1) * width
            key = group, name, field
            if field == "energy":
                previous = self.previous.get(key)
                self.previous[key] = value
                if previous is not None and value < previous:
                    events.append(self.point("socket_event", group, name,
                                             {"energy_before": float(previous), "energy_after": float(value)}, stamp))
            window_key = (*key, end)
            old = self.windows.get(window_key)
            if old is None or (value > old[0] if field == "power" else stamp >= old[1]):
                self.windows[window_key] = value, stamp
        return events

    def flush(self, through=None):
        # A small grace allows closely spaced observations to land before a window closes.
        through = time.time_ns() - 2 * 10**9 if through is None else through
        with self.lock:
            completed = {key: value for key, value in self.windows.items() if key[-1] <= through}
            points = [self.point("socket", group, name, {field: float(value)}, end - 1)
                      for (group, name, field, end), (value, _) in completed.items()]
            if points:
                try:
                    self.write(points)
                except Exception:
                    LOG.exception("Socket history flush failed")
                    # Bound memory if Influx is down for an extended period.
                    for key in completed:
                        if key[-1] < through - 3600 * 10**9:
                            del self.windows[key]
                else:
                    for key in completed:
                        del self.windows[key]

    def observed(self, packet):
        name, ieee, fields = packet["name"], packet["ieee"], packet["fields"]
        stamp = packet["observedAtMs"] * 10**6
        if not isinstance(stamp, int) or abs(stamp - time.time_ns()) > 60 * 10**9:
            return []
        meter = self.meters.get(ieee)
        events = []
        if meter:
            # Use the configured history key across renames.
            if source := meter.get("energy_source_field"):
                fields = {**fields, "energy": fields.get(source)}
            events.extend(self.store_socket("lzig", meter["mqtt_topic"].split("/", 1)[1], fields, stamp,
                                            meter.get("store_relay_state", True)))
        if type(fields.get("contact")) is bool:
            events.append(self.point("network", "lzig", name, {"contact": fields["contact"]}, stamp))
        if isinstance(fields.get("action"), str) and fields["action"]:
            events.append(self.point("button_event", "lzig", name, {"action": fields["action"]}, stamp))
        if type(fields.get("battery")) in (int, float) and 0 <= fields["battery"] <= 100:
            events.append(self.point("battery_observation", "lzig", ieee, {"percentage": float(fields["battery"])}, stamp))
        if packet.get("model") in VALVE_MODELS and packet["source"] in ("attributeReport", "readResponse"):
            keys = self.policy["event_storage"]["heating_observations"]["fields"]
            values = {key: fields[key] for key in keys if type(fields.get(key)) in (bool, int, float)}
            # JSON drops the decimals of a whole degree, and Influx rejects a field that changes type
            # within a weekly shard. Separate points keep such a rejection from losing the other fields.
            for key in TEMPERATURES:
                if key in values:
                    events.append(self.point("heating_observation", "lzig", name, {key: float(values.pop(key))},
                                             stamp, {"source": packet["source"]}))
            if "error_status" in fields and self.changed((ieee, "error_status"), fields["error_status"]):
                values["error_status"] = fields["error_status"]
            if values:
                events.append(self.point("heating_observation", "lzig", name, values, stamp,
                                         {"source": packet["source"]}))
        return events

    def consume(self, message):
        """Return true for a message handled by the telemetry policy."""
        topic = message.topic
        if topic == "lzig/bridge/devices":
            devices = json.loads(message.payload)
            models = set(self.policy["reconciliation"]["metering_models"] +
                         self.policy["reconciliation"]["polling_models"])
            self.meters = {item["ieee_address"]: {"mqtt_topic": f'lzig/{item["ieee_address"]}'}
                           for item in devices if item.get("interview_state") == "SUCCESSFUL"
                           and (item.get("definition") or {}).get("model") in models}
            self.meters.update(self.known_sockets)
            self.socket_topics = {f'lzig/{item["friendly_name"]}' for item in devices
                                  if item["ieee_address"] in self.meters}
            self.socket_topics.update(item["mqtt_topic"] for item in self.meters.values())
            self.valves = {f'lzig/{item[key]}': item["definition"]["model"] for item in devices
                           if (item.get("definition") or {}).get("model") in VALVE_MODELS
                           for key in ("friendly_name", "ieee_address")}
            self.contact_names = {item[key] for item in devices
                                  if any(entry.get("property") == "contact" for entry in
                                         (item.get("definition") or {}).get("exposes", []))
                                  for key in ("friendly_name", "ieee_address")}
            return True
        with self.lock:
            events = []
            if topic == "lzig/telemetry/observation":
                if not message.retain:
                    events = self.observed(json.loads(message.payload))
            elif topic in self.socket_topics or topic in self.valves:
                return True
            elif topic.rsplit("/", 1)[0] in self.shelly_topics:
                prefix, field = topic.rsplit("/", 1)
                if not message.retain and field in ("power", "energy"):
                    events = self.store_socket("shellies", self.shelly_topics[prefix],
                                               {field: float(message.payload)}, time.time_ns())
            elif topic in self.shelly_topics:
                if not message.retain and message.payload in (b"on", b"off"):
                    events = self.store_socket("shellies", self.shelly_topics[topic],
                                               {"state": message.payload.decode().upper()}, time.time_ns())
            elif topic.endswith("/set") and topic[:-4] in self.valves:
                if not message.retain:
                    fields = json.loads(message.payload)
                    logged = {f"requested_{key}": float(fields[key]) for key in
                              ("current_heating_setpoint", "occupied_heating_setpoint", "trv_mode", "valve_position")
                              if type(fields.get(key)) in (int, float)}
                    mode = fields.get("system_mode")
                    # Heat Cut resumes a Shelly valve with heat and a Eurotronic with auto.
                    if mode in ("off", "heat" if self.valves[topic[:-4]] == SHELLY_VALVE else "auto"):
                        logged["requested_window_override"] = mode == "off"
                    elif isinstance(mode, str):
                        logged["requested_mode"] = mode
                    if logged:
                        events.append(self.point("heating_command", "lzig", topic[5:-4], logged, time.time_ns()))
            else:
                return False
            if events:
                self.write(events)
            return True
