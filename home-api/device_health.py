"""Zigbee device evidence and user-initiated parent scans for Home Console."""

import json
import re
import subprocess
import time
from threading import Lock, Thread
from uuid import uuid4


CONTACT_MODEL = "MCCGQ11LM"
CONTACT_GRACE_SECONDS = 3 * 3600
MAP_SCAN_TIMEOUT = 150
INTERVIEW_TIMEOUT = 120
REGISTRY_SETTLE_SECONDS = 5
RAW = re.compile(r"AF - incomingMsg(?:Ext)? - (\{.*\})$")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
CONTACT = re.compile(
    r"Received Zigbee message from '([^']+)', type 'attributeReport', "
    r"cluster 'genOnOff', data '\{\"onOff\":([01])\}' from endpoint (\d+)"
)
BOUNDARY = re.compile(r"Device '(0x[0-9a-f]{16})' (?:joined|left)", re.I)
# Zigbee2MQTT logs this for a new pairing, a re-pair and a requested reinterview.
INTERVIEW_STARTED = re.compile(r"Interview for '(0x[0-9a-f]{16})' started", re.I)
IEEE_NAME = re.compile(r"0x[0-9a-f]{16}$")
CONTACT_SCAN_SECONDS = 60
# The first scan reads what the journal still holds; later scans read only the new part.
CONTACT_HISTORY_DAYS = 7
FIELD_SAVE_SECONDS = 60
# A polled field is late after this many missed polls. A reported field gets a small grace past its maximum.
POLL_LATE_FACTOR = 4
METERING_FIELDS = {"activePower": "power", "currentSummDelivered": "energy",
                   "rmsCurrent": "current", "rmsVoltage": "voltage"}
NOT_FIELDS = {"linkquality", "last_seen"}
CONFIGURE_TIMEOUT = 60
# After a successful configure, wait this long for a contracted field before reporting no change.
CONFIGURE_REPORT_WAIT = 900
# A device heard this recently is alive, so its silent fields point at lost reporting, not power or radio.
ALIVE_SECONDS = 900
SEED_HOURS = 24
# Raw Zigbee attributes that seed contracted field times from the bridge journal after a restart.
SEED_ATTRIBUTES = {
    ("hvacThermostat", "localTemp"): "local_temperature",
    ("hvacThermostat", "pIHeatingDemand"): "pi_heating_demand",
    ("hvacThermostat", "currentHeatingSetpoint"): "current_heating_setpoint",
    ("hvacThermostat", "16387"): "current_heating_setpoint",
    ("hvacThermostat", "occupiedHeatingSetpoint"): "occupied_heating_setpoint",
    ("hvacThermostat", "hostFlags"): "window_override",
    ("hvacThermostat", "16392"): "window_override",
    ("msTemperatureMeasurement", "measuredValue"): "temperature",
    ("msRelativeHumidity", "measuredValue"): "humidity",
    ("haElectricalMeasurement", "activePower"): "power",
    ("haElectricalMeasurement", "rmsCurrent"): "current",
    ("haElectricalMeasurement", "rmsVoltage"): "voltage",
    ("seMetering", "currentSummDelivered"): "energy",
}
RECEIVED = re.compile(r"Received Zigbee message from '([^']+)', type '(?:attributeReport|readResponse)', "
                      r"cluster '(\w+)', data '(\{.*?\})' from endpoint")


def contract_rule(rule):
    rule = rule or {}
    return {key: rule[source] for key, source in (
        ("min", "minimum_interval_seconds"), ("max", "maximum_interval_seconds"),
        ("poll", "poll_interval_seconds"), ("onChange", "on_change"),
    ) if rule.get(source) is not None}


def field_contracts(policy):
    """Expected fields per model and per socket IEEE address, from the telemetry policy."""
    policy = policy or {}
    models = {
        model: {field: contract_rule(rule) for field, rule in (fields or {}).items()}
        for model, fields in ((policy.get("health_field_contracts") or {}).get("models") or {}).items()
    }
    profiles = policy.get("socket_reporting_profiles") or {}

    def expand(name):
        profile = profiles.get(name) or {}
        method, fields = profile.get("method"), {}
        if method == "configure_reporting":
            for rule in profile.get("rules", ()):
                if field := METERING_FIELDS.get(rule.get("attribute")):
                    fields[field] = contract_rule(rule)
        elif method == "zigbee2mqtt_polling":
            fields = {field: {"poll": profile["measurement_poll_interval_seconds"]}
                      for field in profile.get("polled_fields", ("power", "current", "voltage"))}
            fields.setdefault("energy", {})
        elif method == "configure_reporting_and_polling":
            for part in (profile.get("reporting_profile"), profile.get("polling_profile")):
                for field, rule in expand(part).items():
                    fields.setdefault(field, {}).update(rule)
        elif method == "observe_device_reports":
            fields = {"power": {}, "energy": {}}
        return fields

    sockets = {}
    for socket in (policy.get("sockets") or {}).values():
        fields = expand(socket.get("reporting")) if socket.get("ieee") else {}
        if not fields:
            continue
        if source := socket.get("energy_source_field"):
            fields[source] = fields.pop("energy", {})
        if socket.get("store_relay_state", True):
            fields["state"] = {"onChange": True}
        sockets[socket["ieee"]] = fields
    return models, sockets


def late_after(rule):
    if rule.get("poll"):
        return rule["poll"] * POLL_LATE_FACTOR
    if rule.get("max"):
        return rule["max"] + max(60, rule["max"] // 10)
    return None


class FieldObservations:
    """Latest value and time of each field a device actually sent, from the telemetry observer."""

    def __init__(self, path=None, clock=time.time):
        self.path = path
        self.clock = clock
        self.lock = Lock()
        self.fields = {}
        self.since = None
        self.saved_at = clock()
        if path:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data.get("since"), int) and isinstance(data.get("fields"), dict):
                    self.since, self.fields = data["since"], data["fields"]
            except (OSError, ValueError, AttributeError):
                pass
        if self.since is None:
            self.since = int(clock())

    def observe(self, packet):
        if not isinstance(packet, dict):
            return
        ieee, fields, stamp = packet.get("ieee"), packet.get("fields"), packet.get("observedAtMs")
        if not isinstance(ieee, str) or not isinstance(fields, dict) or type(stamp) is not int:
            return
        now = self.clock()
        at = stamp // 1000
        if abs(at - now) > 300:
            return
        with self.lock:
            device = self.fields.setdefault(ieee, {})
            for name, value in fields.items():
                if name in NOT_FIELDS or not isinstance(name, str):
                    continue
                if value is not None and type(value) not in (str, bool, int, float):
                    value = None
                if at >= (device.get(name) or {}).get("at", 0):
                    device[name] = {"at": at, "value": value}
            if self.path and now - self.saved_at >= FIELD_SAVE_SECONDS:
                self.saved_at = now
                self.save()

    def save(self):
        # Called with the lock held.
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps({"since": self.since, "fields": self.fields}), encoding="utf-8")
            temporary.replace(self.path)
        except OSError:
            print("Could not save Zigbee field observations", flush=True)

    def seed(self, times, covered_since):
        """Fill field times missed while the API was stopped. Observed values always win."""
        with self.lock:
            for (ieee, name), at in times.items():
                device = self.fields.setdefault(ieee, {})
                if at > (device.get(name) or {}).get("at", 0):
                    device[name] = {"at": at, "value": None}
            self.since = min(self.since, covered_since)
            if self.path:
                self.save()

    def device(self, ieee):
        with self.lock:
            return dict(self.fields.get(ieee) or {})


class ContactHistory:
    """Last real open or close report and last interview start of each contact sensor.

    A check-in also carries the contact state, but only an On/Off report shows that the
    sensor saw its magnet come or go. The journal keeps a few days, so this is saved.
    """

    def __init__(self, path=None):
        self.path = path
        self.lock = Lock()
        self.devices = {}
        self.scanned_to = None
        if path:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data.get("devices"), dict):
                    self.devices = data["devices"]
                    self.scanned_to = data.get("scannedTo") if isinstance(data.get("scannedTo"), int) else None
            except (OSError, ValueError, AttributeError):
                pass

    def record(self, transitions, interviews, scanned_to):
        with self.lock:
            for ieee, (at, closed) in transitions.items():
                device = self.devices.setdefault(ieee, {})
                if at >= (device.get("transition") or {}).get("at", 0):
                    device["transition"] = {"at": at, "closed": closed}
            for ieee, at in interviews.items():
                device = self.devices.setdefault(ieee, {})
                device["interviewAt"] = max(at, device.get("interviewAt") or 0)
            self.scanned_to = scanned_to
            if self.path:
                temporary = self.path.with_suffix(".tmp")
                try:
                    temporary.write_text(json.dumps({"scannedTo": scanned_to, "devices": self.devices}),
                                         encoding="utf-8")
                    temporary.replace(self.path)
                except OSError:
                    print("Could not save contact history", flush=True)

    def device(self, ieee):
        with self.lock:
            return dict(self.devices.get(ieee) or {})


def contact_test_needed(history):
    """True when the sensor was interviewed and has not reported an open or close since."""
    interviewed = history.get("interviewAt")
    transition = history.get("transition")
    return bool(interviewed) and not (transition and transition["at"] >= interviewed)


def input_cluster_count(device):
    return sum(len((endpoint.get("clusters") or {}).get("input") or ())
               for endpoint in (device.get("endpoints") or {}).values())


def expected_cluster_counts(registry):
    """Largest input-cluster count seen per model, so a peer that completed discovery sets the bar."""
    expected = {}
    for device in registry.values():
        model = (device.get("definition") or {}).get("model")
        if model and device.get("type") != "Coordinator":
            expected[model] = max(expected.get(model, 0), input_cluster_count(device))
    return expected


class DeviceHealth:
    def __init__(self, base_topic, database, inventory, parent_path=None, socket_monitors=(),
                 policy=None, state_path=None, fields_path=None, contacts_path=None):
        self.base_topic = base_topic
        self.registry_topic = f"{base_topic}/bridge/devices" if base_topic else None
        self.map_topic = f"{base_topic}/bridge/response/networkmap" if base_topic else None
        self.map_request_topic = f"{base_topic}/bridge/request/networkmap" if base_topic else None
        self.interview_topic = f"{base_topic}/bridge/response/device/interview" if base_topic else None
        self.interview_request_topic = f"{base_topic}/bridge/request/device/interview" if base_topic else None
        self.observation_topic = f"{base_topic}/telemetry/observation" if base_topic else None
        self.configure_topic = f"{base_topic}/bridge/response/device/configure" if base_topic else None
        self.configure_request_topic = f"{base_topic}/bridge/request/device/configure" if base_topic else None
        self.configure = None
        self.seeded = False
        self.model_contracts, self.socket_contracts = field_contracts(policy)
        self.attention_factor = ((policy or {}).get("health_field_contracts") or {}).get("attention_factor", 3)
        self.state_path = state_path
        self.observations = FieldObservations(fields_path)
        self.contacts = ContactHistory(contacts_path)
        self.socket_rooms = {
            entry["topic"]: entry["room"] for entry in socket_monitors
            if entry.get("topic") and entry.get("room")
        }
        self.database = database
        self.parent_path = parent_path
        self.parents = self.load_parents()
        self.expected = {
            entry["id"]: entry for entry in inventory.get("devices", ())
            if entry.get("transport") == "zigbee"
        }
        self.registry = None
        self.registry_lock = Lock()
        self.journal_lock = Lock()
        self.checked_at = 0
        self.journal = []
        self.scan = None
        self.interview = None

    def scan_status(self):
        # Called with the registry lock held. No timer or scheduled scan is needed.
        if self.scan and self.scan["status"] == "running" and time.monotonic() >= self.scan["deadline"]:
            self.scan["status"] = "timed_out"
        return self.scan["status"] if self.scan else None

    def start_scan(self, publish):
        with self.registry_lock:
            if self.scan_status() == "running":
                return "running"
            if self.registry is None or not self.map_request_topic:
                return "unavailable"
            transaction = str(uuid4())
            self.scan = {"transaction": transaction, "status": "running",
                         "deadline": time.monotonic() + MAP_SCAN_TIMEOUT}
            if not publish(self.map_request_topic, {"type": "raw", "routes": False,
                                                    "transaction": transaction}):
                self.scan["status"] = "failed"
            return self.scan["status"]

    def finish_scan(self, message, result):
        # Called with the registry lock held.
        if (self.scan_status() == "running"
                and message.get("transaction") == self.scan["transaction"]):
            self.scan["status"] = result

    def interview_status(self):
        # Called with the registry lock held.
        if (self.interview and self.interview["status"] == "running"
                and time.monotonic() >= self.interview["deadline"]):
            self.interview["status"] = "timed_out"
            self.interview["finishedAt"] = int(time.time())
        return self.interview["status"] if self.interview else None

    def start_interview(self, ieee, publish):
        """Request one targeted Zigbee2MQTT interview. Joining is left unchanged."""
        with self.registry_lock:
            if self.interview_status() == "running":
                return "running" if self.interview["id"] == ieee else "busy"
            if self.registry is None or not self.interview_request_topic:
                return "unavailable"
            device = self.registry.get(ieee)
            if not device or device.get("type") == "Coordinator":
                return "unknown_device"
            transaction = str(uuid4())
            self.interview = {
                "id": ieee, "transaction": transaction, "status": "running",
                "deadline": time.monotonic() + INTERVIEW_TIMEOUT,
                "startedAt": int(time.time()), "finishedAt": None, "error": None,
                "clustersBefore": input_cluster_count(device),
            }
            if not publish(self.interview_request_topic, {"id": ieee, "transaction": transaction}):
                self.interview.update(status="failed", error="Could not publish the request",
                                      finishedAt=int(time.time()))
            return self.interview["status"]

    def observe_interview(self, message):
        if not isinstance(message, dict):
            return
        with self.registry_lock:
            if (self.interview_status() != "running"
                    or message.get("transaction") != self.interview["transaction"]):
                return
            ok = message.get("status") == "ok"
            self.interview.update(status="bridge_ok" if ok else "failed", finishedAt=int(time.time()),
                                  error=None if ok else str(message.get("error") or "Interview failed"))

    def interview_result(self, registry, expected):
        # Called with the registry lock held. The bridge acknowledgement alone cannot show
        # discovery succeeded: LUMI fallbacks return ok with empty descriptors.
        status = self.interview_status()
        if status is None:
            return None
        item = self.interview
        result = status
        if status == "bridge_ok":
            device = registry.get(item["id"]) or {}
            model = (device.get("definition") or {}).get("model")
            target = expected.get(model)
            count = input_cluster_count(device)
            if target is not None and count >= target:
                result = "descriptors_obtained"
            elif time.time() - item["finishedAt"] < REGISTRY_SETTLE_SECONDS:
                result = "checking"  # The registry republish can trail the bridge response.
            else:
                result = "descriptors_missing"
        return {"id": item["id"], "status": result, "startedAt": item["startedAt"],
                "finishedAt": item["finishedAt"], "error": item["error"],
                "clustersBefore": item["clustersBefore"]}

    def configure_status(self):
        # Called with the registry lock held.
        item = self.configure
        if item and item["status"] == "running" and time.monotonic() >= item["deadline"]:
            item.update(status="timed_out", finishedAt=int(time.time()))
        return item["status"] if item else None

    def start_configure(self, ieee, publish):
        """Ask Zigbee2MQTT to bind and configure reporting again for one registered device."""
        with self.registry_lock:
            if self.configure_status() == "running":
                return "running" if self.configure["id"] == ieee else "busy"
            if self.registry is None or not self.configure_request_topic:
                return "unavailable"
            device = self.registry.get(ieee)
            if not device or device.get("type") == "Coordinator":
                return "unknown_device"
            transaction = str(uuid4())
            self.configure = {
                "id": ieee, "transaction": transaction, "status": "running",
                "deadline": time.monotonic() + CONFIGURE_TIMEOUT,
                "startedAt": int(time.time()), "finishedAt": None, "error": None,
            }
            if not publish(self.configure_request_topic, {"id": ieee, "transaction": transaction}):
                self.configure.update(status="failed", error="Could not publish the request",
                                      finishedAt=int(time.time()))
            return self.configure["status"]

    def observe_configure(self, message):
        if not isinstance(message, dict):
            return
        with self.registry_lock:
            if (self.configure_status() != "running"
                    or message.get("transaction") != self.configure["transaction"]):
                return
            ok = message.get("status") == "ok"
            self.configure.update(status="bridge_ok" if ok else "failed", finishedAt=int(time.time()),
                                  error=None if ok else str(message.get("error") or "Configure failed"))

    def configure_result(self, run, devices, now):
        # The bridge acknowledgement alone does not show that reports resumed. Every stalled
        # field must report again: a valve can resume temperature reports while one
        # manufacturer flag stays silent. A field reporting only at its maximum interval
        # may take that long, so the wait stretches to the slowest stalled field.
        if run is None:
            return None
        result = run["status"]
        if result == "bridge_ok":
            row = next((device for device in devices if device["id"] == run["id"]), {})
            fields = row.get("fields", ())
            stalled = [field for field in fields if field.get("stale")]
            resumed = not stalled and any(field["at"] and field["at"] >= run["finishedAt"] and late_after(field)
                                          for field in fields)
            wait = max([CONFIGURE_REPORT_WAIT] + [late_after(field) or 0 for field in stalled])
            result = ("reporting_restored" if resumed else
                      "awaiting_report" if now - run["finishedAt"] < wait else "no_report")
        return {"id": run["id"], "status": result, "startedAt": run["startedAt"],
                "finishedAt": run["finishedAt"], "error": run["error"]}

    def observe_registry(self, data):
        if isinstance(data, list) and all(
            isinstance(device, dict) and isinstance(device.get("ieee_address"), str)
            for device in data
        ):
            with self.registry_lock:
                self.registry = {device["ieee_address"]: device for device in data}
                first, self.seeded = not self.seeded, True
            if first and self.base_topic:
                Thread(target=self.seed_from_journal, args=(dict(self.registry),), daemon=True).start()
                Thread(target=self.watch_contacts, daemon=True).start()

    def seed_from_journal(self, registry):
        names = {device.get("friendly_name"): ieee for ieee, device in registry.items()}
        try:
            result = subprocess.run(
                ["journalctl", "-u", "zigbee2mqtt.service", "--since", f"{SEED_HOURS} hours ago",
                 "--no-pager", "-o", "json", "--output-fields=MESSAGE",
                 "--grep", "Received Zigbee message from .*type '(attributeReport|readResponse)'"],
                capture_output=True, text=True, timeout=120, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            print("Field history was not seeded from the bridge journal", flush=True)
            return
        if result.returncode != 0:
            return
        times, first = {}, None
        for line in result.stdout.splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            message, stamp = entry.get("MESSAGE"), entry.get("__REALTIME_TIMESTAMP")
            if isinstance(message, list):
                # journald returns messages with control characters as byte arrays.
                try:
                    message = bytes(message).decode(errors="replace")
                except (TypeError, ValueError):
                    continue
            if not isinstance(message, str) or not isinstance(stamp, str) or not stamp.isdecimal():
                continue
            at = int(stamp) // 1_000_000
            first = at if first is None else min(first, at)
            match = RECEIVED.search(ANSI.sub("", message))
            if not match or match[1] not in names:
                continue
            try:
                data = json.loads(match[3])
            except ValueError:
                continue
            for attribute in data if isinstance(data, dict) else ():
                if field := SEED_ATTRIBUTES.get((match[2], attribute)):
                    key = names[match[1]], field
                    times[key] = max(times.get(key, 0), at)
        covered = max(first or self.observations.since, int(time.time()) - SEED_HOURS * 3600)
        self.observations.seed(times, covered)
        print(f"Seeded {len(times)} field times from the bridge journal", flush=True)

    def watch_contacts(self):
        while True:
            self.scan_contacts()
            time.sleep(CONTACT_SCAN_SECONDS)

    def scan_contacts(self, now=None):
        """Record On/Off reports and interview starts of contact sensors from the bridge journal."""
        now = int(time.time()) if now is None else now
        with self.registry_lock:
            registry = dict(self.registry or {})
        sensors = {ieee for ieee, device in registry.items()
                   if (device.get("definition") or {}).get("model") == CONTACT_MODEL}
        names = {device.get("friendly_name"): ieee for ieee, device in registry.items()}
        since = self.contacts.scanned_to
        try:
            result = subprocess.run(
                ["journalctl", "-u", "zigbee2mqtt.service", "--no-pager", "-o", "json",
                 "--output-fields=MESSAGE",
                 "--since", f"@{since - 60}" if since else f"{CONTACT_HISTORY_DAYS} days ago",
                 "--grep", "cluster 'genOnOff'|Interview for '0x[0-9a-f]{16}' started"],
                capture_output=True, text=True, timeout=120, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            print("Contact history was not read from the bridge journal", flush=True)
            return False
        if result.returncode not in (0, 1):  # 1: nothing matched
            return False
        transitions, interviews = {}, {}
        for line in result.stdout.splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            message, stamp = entry.get("MESSAGE"), entry.get("__REALTIME_TIMESTAMP")
            if isinstance(message, list):
                try:
                    message = bytes(message).decode(errors="replace")
                except (TypeError, ValueError):
                    continue
            if not isinstance(message, str) or not isinstance(stamp, str) or not stamp.isdecimal():
                continue
            at = int(stamp) // 1_000_000
            message = ANSI.sub("", message)
            if started := INTERVIEW_STARTED.search(message):
                ieee = started[1].lower()
                if ieee in sensors:
                    interviews[ieee] = max(interviews.get(ieee, 0), at)
            elif contact := CONTACT.search(message):
                # Before it is renamed, a new device is logged under its IEEE address.
                ieee = names.get(contact[1]) or (contact[1].lower() if IEEE_NAME.match(contact[1]) else None)
                if ieee in sensors and at >= transitions.get(ieee, (0,))[0]:
                    transitions[ieee] = (at, contact[2] == "0")
        self.contacts.record(transitions, interviews, now)
        return True

    def load_parents(self):
        if self.parent_path:
            try:
                data = json.loads(self.parent_path.read_text(encoding="utf-8"))
                if isinstance(data.get("observedAt"), int) and isinstance(data.get("parents"), dict):
                    return data
            except (OSError, ValueError, AttributeError):
                pass
        return {"observedAt": None, "parents": {}}

    def observe_map(self, message, observed_at=None):
        if not isinstance(message, dict):
            return
        if message.get("status") == "error":
            with self.registry_lock:
                self.finish_scan(message, "failed")
            return
        if message.get("status") != "ok":
            return
        data = message.get("data")
        if not isinstance(data, dict) or data.get("type") != "raw":
            return
        network = data.get("value")
        if not isinstance(network, dict):
            return
        nodes, links = network.get("nodes"), network.get("links")
        if not isinstance(nodes, list) or not nodes or not isinstance(links, list):
            return
        by_ieee = {node["ieeeAddr"]: node for node in nodes
                   if isinstance(node, dict) and isinstance(node.get("ieeeAddr"), str)}
        if not by_ieee:
            return
        parents = {}
        conflicting = set()
        for link in links:
            if not isinstance(link, dict) or link.get("relationship") != 1:
                continue
            child, parent = link.get("sourceIeeeAddr"), link.get("targetIeeeAddr")
            if not isinstance(child, str) or not isinstance(parent, str) or child == parent:
                continue
            if by_ieee.get(child, {}).get("type") != "EndDevice":
                continue
            router = by_ieee.get(parent, {})
            if router.get("type") not in ("Router", "Coordinator"):
                continue
            if child in parents and parents[child]["id"] != parent:
                conflicting.add(child)
            parents[child] = {"id": parent, "name": router.get("friendlyName") or parent}
        for child in conflicting:
            parents.pop(child, None)
        observation = {"observedAt": int(time.time()) if observed_at is None else observed_at,
                       "parents": parents}
        with self.registry_lock:
            if (self.parents["observedAt"] is not None
                    and observation["observedAt"] < self.parents["observedAt"]):
                return
            self.parents = observation
            self.finish_scan(message, "complete")
            if self.parent_path:
                temporary = self.parent_path.with_suffix(".tmp")
                try:
                    temporary.write_text(json.dumps(observation), encoding="utf-8")
                    temporary.replace(self.parent_path)
                except OSError:
                    print("Could not save Zigbee parent evidence", flush=True)

    def disconnect(self):
        with self.registry_lock:
            self.registry = None

    def observe_fields(self, packet):
        self.observations.observe(packet)

    def link_qualities(self):
        try:
            cached = json.loads(self.state_path.read_text(encoding="utf-8")) if self.state_path else {}
        except (OSError, ValueError):
            return {}
        if not isinstance(cached, dict):
            return {}
        return {ieee: state["linkquality"] for ieee, state in cached.items()
                if isinstance(state, dict) and type(state.get("linkquality")) is int}

    def field_rows(self, ieee, model, active, now):
        contract = {**self.model_contracts.get(model, {}), **self.socket_contracts.get(ieee, {})}
        seen = self.observations.device(ieee)
        rows = []
        for name in [*contract, *sorted(field for field in seen if field not in contract)]:
            rule, observed = contract.get(name, {}), seen.get(name) or {}
            at = observed.get("at")
            limit = late_after(rule)
            age = now - (at or self.observations.since)
            rows.append({
                "name": name, "value": observed.get("value"), "at": at,
                "min": rule.get("min"), "max": rule.get("max"), "poll": rule.get("poll"),
                "onChange": bool(rule.get("onChange")), "expected": name in contract,
                # A field never seen is late once tracking has run longer than its limit.
                "late": bool(active and limit and age > limit),
                "stale": bool(active and limit and age > limit * self.attention_factor),
            })
        return rows

    def database_rows(self):
        try:
            return {
                row["ieeeAddr"]: row
                for row in (json.loads(line) for line in self.database.read_text().splitlines())
                if "ieeeAddr" in row
            } if self.database else {}
        except (OSError, ValueError, TypeError):
            return {}

    def contact_events(self, registry, now):
        with self.journal_lock:
            if now - self.checked_at >= 30:
                self.checked_at = now
                try:
                    result = subprocess.run(
                        ["journalctl", "-u", "zigbee2mqtt.service", "--since", "1 hour ago",
                         "--no-pager", "-o", "json", "--output-fields=MESSAGE",
                         "--grep", 'incomingMsg.*"clusterid":6,|attributeReport.*genOnOff|'
                         "Device '0x[0-9a-f]{16}' (joined|left)"],
                        capture_output=True, text=True, timeout=3, check=False,
                    )
                    self.journal = ([json.loads(line) for line in result.stdout.splitlines()]
                                    if result.returncode == 0 else [])
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    self.journal = []
            entries = self.journal

        by_name = {d.get("friendly_name"): (ieee, d.get("network_address"))
                   for ieee, d in registry.items()}
        events = {}
        previous = None
        for entry in entries:
            message = entry.get("MESSAGE", "")
            if isinstance(message, list):
                try:
                    message = bytes(message).decode(errors="replace")
                except (TypeError, ValueError):
                    message = None
            timestamp = entry.get("__REALTIME_TIMESTAMP")
            if not isinstance(message, str) or not isinstance(timestamp, str) or not timestamp.isdecimal():
                previous = None
                continue
            message = ANSI.sub("", message)
            timestamp = int(timestamp) / 1_000_000
            if boundary := BOUNDARY.search(message):
                events.pop(boundary[1].lower(), None)
            raw = RAW.search(message)
            contact = CONTACT.search(message)
            if contact and previous and contact[1] in by_name:
                ieee, short = by_name[contact[1]]
                packet_at, packet = previous
                if (0 <= timestamp - packet_at <= 1 and packet.get("srcaddr") == short
                        and packet.get("srcendpoint") == int(contact[3])):
                    events[ieee] = {"at": int(timestamp), "closed": contact[2] == "0"}
            previous = None
            if raw:
                try:
                    packet = json.loads(raw[1])
                    if isinstance(packet, dict):
                        previous = (timestamp, packet)
                except ValueError:
                    pass
        return events

    def snapshot(self, broker, healthy, now=None):
        now = int(time.time()) if now is None else now
        with self.registry_lock:
            known = self.registry
            topology = self.parents
            scan = self.scan_status()
            interview_run = self.interview_result(known or {}, expected_cluster_counts(known or {}))
            self.configure_status()
            configure_run = dict(self.configure) if self.configure else None
        bridge = "offline" if not broker or healthy is False else (
            "unknown" if known is None or healthy is None else "online"
        )
        registry = known or {}
        saved = self.database_rows()
        contacts = self.contact_events(registry, now) if bridge == "online" else {}
        cluster_targets = expected_cluster_counts(registry)
        qualities = self.link_qualities()
        devices = []
        for ieee, device in sorted(
            {**dict.fromkeys(self.expected, {}), **registry}.items(),
            key=lambda item: (item[1].get("friendly_name") or
                              self.expected.get(item[0], {}).get("name") or item[0]).casefold(),
        ):
            expected = self.expected.get(ieee, {})
            name = device.get("friendly_name") or expected.get("name") or ieee
            topic = f"{self.base_topic}/{name}" if self.base_topic else None
            room = expected.get("room") or self.socket_rooms.get(topic)
            model = (device.get("definition") or {}).get("model") or expected.get("model")
            endpoints = device.get("endpoints") or {}
            interview = device.get("interview_state")
            contact = contacts.get(ieee)
            history = self.contacts.device(ieee) if model == CONTACT_MODEL else {}
            last_seen = saved.get(ieee, {}).get("lastSeen")
            last_seen = int(last_seen / 1000) if isinstance(last_seen, (int, float)) and last_seen > 0 else None
            if contact:
                last_seen = max(last_seen or 0, contact["at"])
            if device.get("type") == "Coordinator":
                last_seen = None
            coordinator = device.get("type") == "Coordinator"
            active = bridge == "online" and bool(device) and not device.get("disabled") and not coordinator
            fields = [] if coordinator else self.field_rows(ieee, model, active, now)
            input_clusters = (endpoints.get("1", {}).get("clusters") or {}).get("input", [])
            incomplete_contact = model == CONTACT_MODEL and "genOnOff" not in input_clusters
            if bridge != "online":
                status = "unknown"
            elif not device:
                status = "join_needed"
            elif device.get("disabled"):
                status = "disabled"
            elif interview in ("PENDING", "IN_PROGRESS"):
                status = "interviewing"
            elif interview == "FAILED" or incomplete_contact:
                status = "interview_incomplete"
            elif model == CONTACT_MODEL and last_seen is not None and now - last_seen > CONTACT_GRACE_SECONDS:
                status = "overdue"
            elif model == CONTACT_MODEL and contact_test_needed(history):
                status = "contact_test_needed"
            elif any(field["stale"] for field in fields):
                alive = last_seen is not None and now - last_seen < ALIVE_SECONDS
                status = "reporting_stopped" if alive else "field_stale"
            elif contact:
                status = "contact_observed"
            else:
                status = "registered"
            devices.append({
                "id": ieee, "name": name, "room": room, "model": model, "type": device.get("type"),
                "networkAddress": device.get("network_address"), "registered": bool(device) if known is not None else None,
                "interview": interview, "endpointCount": len(endpoints),
                "clusterCount": input_cluster_count(device) if device else None,
                "expectedClusterCount": cluster_targets.get(model) if device and device.get("type") != "Coordinator" else None,
                "lastSeenAt": last_seen, "lastContactReport": contact, "status": status,
                # The last On/Off report, apart from the state a check-in repeats.
                "contactTransition": history.get("transition"),
                "lastInterviewAt": history.get("interviewAt"),
                "parent": topology["parents"].get(ieee) if device.get("type") == "EndDevice" else None,
                "linkQuality": None if coordinator else qualities.get(ieee),
                "fields": fields,
            })
        return {"bridge": bridge, "observedAt": now, "parentMapAt": topology["observedAt"],
                "fieldsTrackedSince": self.observations.since,
                "parentScan": scan, "interview": interview_run,
                "configure": self.configure_result(configure_run, devices, now), "devices": devices}
