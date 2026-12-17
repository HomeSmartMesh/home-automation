"""Passive radiator evidence and a user-requested, verified Spirit close."""

import json
import logging
import math
import threading
import time
from collections import deque

from state import RequestError


MINUTE = 60
COOLDOWN = 45 * MINUTE
THERMOSTAT_AGE = 66 * MINUTE
SENSOR_AGE = 35 * MINUTE
TRV_FIELDS = {"trv_mode", "valve_position", "pi_heating_demand", "current_heating_setpoint",
              "local_temperature", "window_override"}
VERIFY = {"trv_mode": 1, "valve_position": 0}
# A Spirit head can accept and read back position 0 without moving its motor. Driving it fully open
# first makes it run its whole stroke to the closing stop. pi_heating_demand follows the motor.
OPEN = {"trv_mode": 1, "valve_position": 255}
OPEN_DEMAND = 80
CLOSE_ATTEMPTS = 3
AUTO = 2
# Close results that an explicit return to automatic regulation brings to an end.
ENDABLE = {"verified", "unverified", "override_lost"}
LOGGER = logging.getLogger(__name__)


class RadiatorHealth:
    def __init__(self, base, rooms, heating, device_health, path, *, timeout=10, settle=2,
                 motor_timeout=60):
        self.base = base
        self.motor_timeout = motor_timeout
        self.rooms = rooms if base else {}
        self.heating = heating
        self.state = heating.state
        self.device_health = device_health
        self.path = path
        self.timeout = timeout
        self.settle = settle
        self.changed = threading.Condition()
        self.readings = {}
        self.readbacks = {}
        self.blocked_since = {}
        self.candidates = {room: deque(maxlen=128) for room in self.rooms}
        self.ids = {device: room for room, row in self.rooms.items() for device in row.values()}
        self.event_topic = f"{base}/bridge/event"
        self.command_topic = f"{base}/+/set"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.records = {room: data[room] for room in self.rooms if isinstance(data.get(room), dict)}
        except (OSError, ValueError, AttributeError):
            self.records = {}
        for record in self.records.values():
            action = record.get("action", {})
            if action.get("status") in {"working", "verified"}:
                action["status"] = "unverified"
                action.pop("confirmedAt", None)
            if record.get("alert"):
                record["alert"]["status"] = "evidence_stale"

    def save(self):
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.records), encoding="utf-8")
        temp.replace(self.path)

    def save_observation(self):
        try:
            self.save()
        except OSError:
            LOGGER.exception("Could not save radiator evidence")

    def device(self, room):
        ieee = self.rooms[room]["valve"]
        with self.device_health.registry_lock:
            row = (self.device_health.registry or {}).get(ieee, {})
        name = row.get("friendly_name")
        if (row.get("disabled") or (row.get("definition") or {}).get("model") != "SPZB0001"
                or not isinstance(name, str) or not name or "/" in name):
            return None
        return f"{self.base}/{name}"

    def can_close(self, room):
        return bool(self.state.config.get("allow_heating_writes") and self.state.broker_connected()
                    and self.state.zigbee_healthy is True and self.device(room))

    def observe_event(self, topic, payload):
        if topic == self.event_topic:
            if not isinstance(payload, dict) or payload.get("type") != "device_announce":
                return
            data = payload.get("data")
            ieee = data.get("ieee_address") if isinstance(data, dict) else None
            room = self.ids.get(ieee)
            if room is None or ieee != self.rooms[room]["valve"]:
                return
            with self.changed:
                self.interrupt(room)
                self.readings.pop(self.rooms[room]["valve"], None)
                self.readbacks.pop(room, None)
                self.invalidate_override(room, "unverified")
        elif topic.endswith("/set"):
            for room in self.rooms:
                ieee = self.rooms[room]["valve"]
                if topic == f"{self.base}/{ieee}/set" or topic.removesuffix("/set") == self.device(room):
                    with self.changed:
                        self.interrupt(room)
                        if isinstance(payload, dict) and payload.get("trv_mode") == AUTO:
                            self.end_override(room)
                    return

    def interrupt(self, room):
        self.blocked_since[room] = self.state.clock()
        self.candidates[room].clear()

    def end_override(self, room):
        # Someone handed the valve back to automatic regulation on purpose: the override ended as
        # intended, so it is no longer something to check. A later loss without this command is.
        action = self.records.get(room, {}).get("action", {})
        if action.get("status") in ENDABLE:
            action.update(status="restored", restoredAt=self.state.clock())
            action.pop("confirmedAt", None)
            self.save_observation()

    def invalidate_override(self, room, status):
        action = self.records.get(room, {}).get("action", {})
        if action.get("status") == "verified":
            action["status"] = status
            self.save_observation()

    def observe(self, packet):
        if not isinstance(packet, dict):
            return
        ieee = packet.get("ieee")
        room = self.ids.get(ieee)
        stamp = packet.get("observedAtMs")
        fields = packet.get("fields")
        source = packet.get("source")
        if room is None or type(stamp) is not int or not isinstance(fields, dict):
            return
        stamp = stamp / 1000
        if not 0 < stamp <= self.state.clock() + 1:
            return
        is_valve = ieee == self.rooms[room]["valve"]
        expected = {"attributeReport", "readResponse"} if is_valve else {"device_payload"}
        if source not in expected:
            return
        with self.changed:
            readings = self.readings.setdefault(ieee, {})
            for key, value in fields.items():
                if key not in (TRV_FIELDS if is_valve else {"temperature"}):
                    continue
                valid = type(value) is bool if key == "window_override" else (
                    type(value) in (float, int) and math.isfinite(value))
                if not valid or stamp <= readings.get(key, (0,))[0]:
                    continue
                readings[key] = (stamp, value)
                if is_valve and source == "readResponse" and key in VERIFY:
                    self.readbacks.setdefault(room, {})[key] = (stamp, value)
                if key in VERIFY and value != VERIFY[key]:
                    self.invalidate_override(room, "override_lost")
                if ieee == self.rooms[room].get("radiator"):
                    self.evaluate(room, stamp, value)
            if is_valve and not self.evidence(room, stamp)["lowDemand"]:
                self.candidates[room].clear()
            self.changed.notify_all()

    def evidence(self, room, at):
        row = self.rooms[room]
        result = {}

        def copy(ieee, key, label, maximum):
            stamp, value = self.readings.get(ieee, {}).get(key, (0, None))
            if -1 <= at - stamp <= maximum and value is not None:
                result[label] = value
                result[label + "At"] = stamp
                return value

        target = copy(row["valve"], "current_heating_setpoint", "targetC", THERMOSTAT_AGE)
        local = copy(row["valve"], "local_temperature", "valveC", THERMOSTAT_AGE)
        demand = copy(row["valve"], "pi_heating_demand", "demand", THERMOSTAT_AGE)
        window = copy(row["valve"], "window_override", "windowOverride", THERMOSTAT_AGE)
        copy(row["valve"], "trv_mode", "mode", THERMOSTAT_AGE)
        copy(row.get("radiator"), "temperature", "radiatorC", SENSOR_AGE)
        copy(row.get("ambient"), "temperature", "ambientC", SENSOR_AGE)
        since = self.blocked_since.get(room, 0)
        result["lowDemand"] = (target is not None and demand is not None and 0 <= demand <= 2
                               and min(result["targetCAt"], result["demandAt"]) >= since
                               and (window is True or (local is not None and local >= target + 1)))
        return result

    def evaluate(self, room, stamp, temperature):
        evidence = self.evidence(room, stamp)
        ambient = evidence.get("ambientC")
        run = self.candidates[room]
        record = self.records.setdefault(room, {})
        alert = record.get("alert")
        if ambient is None or temperature - ambient < 5 or not evidence["lowDemand"]:
            run.clear()
            if alert and ambient is not None and temperature - ambient < 3 and alert["status"] != "cooled":
                record["alert"] = {**alert, "status": "cooled", "updatedAt": stamp}
                self.save_observation()
            return
        if run and stamp - run[-1] > SENSOR_AGE:
            run.clear()
        run.append(stamp)
        if len(run) >= 3 and stamp - run[0] >= COOLDOWN and stamp - self.blocked_since.get(room, 0) >= COOLDOWN:
            record["alert"] = {"status": "active", "since": run[0], "evidence": evidence, "updatedAt": stamp}
            self.save_observation()

    def status(self, room):
        if room not in self.rooms:
            return None
        with self.changed:
            now = self.state.clock()
            record = self.records.get(room, {})
            action = dict(record.get("action", {}))
            evidence = self.evidence(room, now)
            if action.get("status") == "verified" and not self.state.broker_connected():
                action["status"] = "unverified"
            alert = dict(record.get("alert", {}))
            if alert.get("status") == "active" and (
                "radiatorC" not in evidence or not evidence["lowDemand"] or
                alert["updatedAt"] < self.blocked_since.get(room, 0)
            ):
                alert["status"] = "evidence_stale"
            baseline = action.get("radiatorC")
            latest = evidence.get("radiatorC")
            thermal = None
            if action.get("status") == "verified":
                thermal = "waiting"
                if baseline is not None and latest is not None and evidence["radiatorCAt"] > action["confirmedAt"]:
                    if latest <= baseline - 1:
                        thermal = "cooling"
                    elif now - action["confirmedAt"] >= COOLDOWN:
                        thermal = "still_warm"
            return {"roomId": room, "canClose": self.can_close(room),
                    "alert": alert or None, "action": dict(action) or None,
                    "thermal": thermal, "evidence": evidence}

    def attach(self, snapshot):
        by_ieee = {row["valve"]: room for room, row in self.rooms.items()}
        for device in snapshot["devices"]:
            if device["id"] in by_ieee:
                device["radiatorHealth"] = self.status(by_ieee[device["id"]])
        return snapshot

    def start_close(self, room):
        if not isinstance(room, str) or room not in self.rooms:
            raise RequestError(404, "Force close is unavailable for this heater")
        if not self.heating.lock.acquire(blocking=False):
            return {"status": "busy"}
        started = False
        try:
            with self.changed:
                if not self.can_close(room):
                    return {"status": "not_ready"}
                record = self.records.setdefault(room, {})
                status = record.get("action", {}).get("status")
                # A verified close whose radiator stayed warm may be retried: a further full stroke is
                # the only remote remedy known for a head that stopped short of its closing point.
                if status == "working" or (status == "verified" and self.status(room)["thermal"] != "still_warm"):
                    return {"status": status}
                record["action"] = {"status": "working", "startedAt": self.state.clock(),
                                    "radiatorC": self.evidence(room, self.state.clock()).get("radiatorC")}
                try:
                    self.save()
                except OSError:
                    record["action"]["status"] = "unverified"
                    raise RequestError(503, "Could not record the close request") from None
                threading.Thread(target=self.close, args=(room,), daemon=True).start()
                started = True
                return {"status": "working"}
        finally:
            if not started:
                self.heating.lock.release()

    def verify(self, room, topic, since, wanted):
        if self.device(room) != topic or not self.state.publish(topic + "/get", dict.fromkeys(VERIFY, "")):
            return {}

        def observed():
            return {key: value for key, (stamp, value) in self.readbacks.get(room, {}).items() if stamp >= since}

        self.changed.wait_for(
            lambda: not self.state.broker_connected() or
            (VERIFY.keys() <= observed().keys() and all(observed().get(k) == v for k, v in wanted.items())),
            timeout=self.timeout,
        )
        return observed()

    def demand_after(self, room, since, accept):
        ieee = self.rooms[room]["valve"]

        def seen():
            stamp, value = self.readings.get(ieee, {}).get("pi_heating_demand", (0, None))
            return stamp >= since and value is not None and accept(value)

        self.changed.wait_for(lambda: not self.state.broker_connected() or seen(), timeout=self.motor_timeout)
        return seen()

    def close(self, room):
        outcome = "unverified"
        observed = {}
        motor = {}
        try:
            with self.changed:
                topic = self.device(room)
                if not topic or not self.can_close(room):
                    outcome = "not_ready"
                    return
                previous = self.verify(room, topic, self.state.clock(), {})
                if VERIFY.keys() - previous.keys():
                    outcome = "no_read_reply"
                    return
                if not self.can_close(room) or self.device(room) != topic:
                    outcome = "not_ready"
                    return
                # Always run the full stroke, even when the head already reads position 0.
                opened_at = self.state.clock()
                if not self.state.publish(topic + "/set", OPEN):
                    outcome = "failed"
                    return
                motor["opened"] = self.demand_after(room, opened_at, lambda value: value >= OPEN_DEMAND)
                # Once the open write is out, the close must be sent whatever happened above.
                started = self.state.clock()
                sent = False
                for _ in range(CLOSE_ATTEMPTS):
                    if self.state.publish(topic + "/set", {"valve_position": 0}):
                        sent = True
                        break
                    self.changed.wait_for(lambda: False, timeout=self.settle or 0.01)
                if not sent:
                    LOGGER.error("Force close of %s left the valve commanded open", room)
                    motor["leftOpen"] = True
                    outcome = "failed"
                    return
                motor["closed"] = self.demand_after(room, started, lambda value: value == 0)
                self.changed.wait_for(lambda: not self.state.broker_connected(), timeout=self.settle)
                for _ in range(2):
                    observed = self.verify(room, topic, started, VERIFY)
                    if observed == VERIFY or not self.state.broker_connected():
                        break
                outcome = "verified" if observed == VERIFY and motor["closed"] else "unverified"
        finally:
            try:
                with self.changed:
                    action = self.records[room]["action"]
                    action.update(status=outcome, readback=observed, motor=motor, finishedAt=self.state.clock())
                    if outcome == "verified":
                        action["confirmedAt"] = action["finishedAt"]
                    self.save_observation()
            finally:
                self.heating.lock.release()
