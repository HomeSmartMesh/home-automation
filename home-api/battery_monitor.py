"""Handle battery inventory metadata and read-only observations."""

import json
import threading

from state import device_report_time, number


CONTACT_TTL = 7 * 86400
LOW_PERCENT = 20


def attention(percent, volts, last, now):
    """Why a battery needs attention, or None. The section in the Home App and the warnings both follow this."""
    if percent is not None and percent <= LOW_PERCENT:
        return "low"
    if last is None or now - last >= CONTACT_TTL:
        return "silent"
    return "unknown" if percent is None and volts is None else None


class BatteryMonitor:
    def __init__(self, state, inventory):
        self.state = state
        self.inventory = inventory
        self.devices = inventory.get("devices", [])
        self.hue_lock = threading.Lock()
        self.next_hue_check = 0
        self.hue_reachability = {}
        self.hue_names = {}
        self.mqtt_devices = {}
        topics = []
        seen = set()
        for device in self.devices:
            identity = device["transport"], device["id"]
            if identity in seen:
                raise ValueError(f"Duplicate battery identity: {identity}")
            seen.add(identity)
            if device["transport"] in {"zigbee", "thread"}:
                source = device["source"]
                if source in self.mqtt_devices:
                    raise ValueError(f"Duplicate battery topic: {source}")
                self.mqtt_devices[source] = device
                topics.append(source)
                if device["transport"] == "thread":
                    topics.append(source + "/+")
        self.topics = topics

    @classmethod
    def load(cls, state, path):
        if not path.is_file():
            return cls(state, {})
        import yaml

        inventory = yaml.safe_load(path.read_text(encoding="utf-8"))
        if inventory["schema_version"] != 1:
            raise ValueError("Unsupported battery inventory schema")
        return cls(state, inventory)

    @staticmethod
    def key(device, field):
        return f"battery:{device['transport']}:{device['id']}:{field}"

    def read(self, device, field):
        return self.state.observations.get(self.key(device, field), (None, None, "unknown"))

    def store(self, device, field, value, stamp, source, *, retained=False, changed_only=False):
        old, seen, _ = self.read(device, field)
        if seen is not None and (retained or stamp < seen or (changed_only and old == value)):
            return
        if seen == stamp and old == value:
            return
        key = self.key(device, field)
        self.state.db.execute("REPLACE INTO observations(field,value,observed,source) VALUES (?,?,?,?)",
                              (key, json.dumps(value), stamp, source))
        self.state.observations[key] = (value, stamp, source)

    def observe(self, topic, payload, retained):
        device = self.mqtt_devices.get(topic)
        if device is None:
            candidate = self.mqtt_devices.get(topic.rsplit("/", 1)[0])
            if candidate and candidate["transport"] == "thread":
                device = candidate
        if device is None or not isinstance(payload, dict) or not payload:
            return
        now = self.state.clock()
        reported = device_report_time(payload.get("last_seen"), now)
        if retained and reported is None:
            return
        stamp = reported if reported is not None else now
        origin = "device" if reported is not None else "receipt"
        merged = device["transport"] == "zigbee"
        with self.state.changed, self.state.db:
            _, last, _ = self.read(device, "contact")
            if last is not None and stamp < last:
                return
            self.store(device, "contact", stamp, stamp, origin)
            mapping = device.get("telemetry", {})
            percent = payload.get(mapping.get("percent"))
            if number(percent) and 0 <= percent <= 100:
                self.store(device, "percent", percent, stamp, "zigbee-cache" if merged else origin,
                           retained=retained, changed_only=merged)
            millivolts = payload.get(mapping.get("voltage_mv"))
            volts = millivolts / 1000 if number(millivolts) else payload.get(mapping.get("voltage_v"))
            if number(volts) and 0 < volts <= 20:
                self.store(device, "voltage", volts, stamp, "zigbee-cache" if merged else origin,
                           retained=retained, changed_only=merged)

    def seed_zigbee(self, path):
        if not path.is_file():
            return
        cached = json.loads(path.read_text(encoding="utf-8"))
        for topic, device in self.mqtt_devices.items():
            if device["transport"] == "zigbee":
                self.observe(topic, cached.get(device["id"]), retained=True)

    def refresh_hue(self, hue):
        if hue is None or not any(device["transport"] == "hue" for device in self.devices):
            return
        with self.hue_lock:
            now = self.state.clock()
            if now < self.next_hue_check:
                return
            self.next_hue_check = now + 30
            try:
                sensors = hue.request("sensors")
            except (OSError, KeyError, TypeError, ValueError):
                sensors = None
            by_id = {}
            for sensor in sensors.values() if isinstance(sensors, dict) else ():
                if not isinstance(sensor, dict) or not isinstance(sensor.get("uniqueid"), str):
                    continue
                config = sensor.get("config")
                if isinstance(config, dict):
                    by_id.setdefault(sensor["uniqueid"].split("-")[0].lower(), []).append(sensor)
            with self.state.changed, self.state.db:
                for device in self.devices:
                    if device["transport"] != "hue":
                        continue
                    accessories = by_id.get(device["id"].lower(), [])
                    switches = [sensor for sensor in accessories if sensor.get("type") == "ZLLSwitch"]
                    primary = switches or accessories
                    if primary and isinstance(primary[0].get("name"), str) and primary[0]["name"].strip():
                        self.hue_names[device["id"]] = primary[0]["name"]
                    connected = [sensor for sensor in accessories if sensor["config"].get("reachable") is True]
                    self.hue_reachability[device["id"]] = bool(connected)
                    for sensor in connected:
                        event = sensor.get("state")
                        last = event.get("lastupdated") if isinstance(event, dict) else None
                        if isinstance(last, str) and len(last) == 19:
                            last += "+00:00"
                        stamp = device_report_time(last, now)
                        if stamp is not None:
                            self.store(device, "contact", stamp, stamp, "hue-event")
                        percent = sensor["config"].get("battery")
                        if number(percent) and 0 <= percent <= 100:
                            self.store(device, "percent", percent, now, "hue-bridge", changed_only=True)

    def observation(self, device, field):
        value, stamp, source = self.read(device, field)
        return {"value": value, "observedAt": stamp, "timestampSource": source}

    def snapshot(self, hue=None):
        self.refresh_hue(hue)
        now = self.state.clock()
        result = []
        with self.state.changed:
            for device in self.devices:
                profile = self.inventory["profiles"][device["profile"]]
                cell = profile.get("cell")
                last, _, _ = self.read(device, "contact")
                live = (self.hue_reachability.get(device["id"], False) if device["transport"] == "hue"
                        else self.state.connected)
                result.append({
                    "id": device["id"], "name": self.hue_names.get(device["id"], device["name"]), "room": device["room"],
                    "model": device["model"], "transport": device["transport"],
                    "type": profile["type"], "typeLabel": self.inventory["device_types"][profile["type"]],
                    "cell": cell, "cellCount": profile.get("cell_count"), "cellEvidence": profile["verification"],
                    "percent": self.observation(device, "percent"), "voltageV": self.observation(device, "voltage"),
                    "lastSeenAt": last, "fresh": live and last is not None and 0 <= now - last < CONTACT_TTL,
                    "attention": attention(self.read(device, "percent")[0], self.read(device, "voltage")[0], last, now),
                })
        return {"available": bool(self.inventory), "rooms": self.inventory.get("room_order", []), "devices": result}
