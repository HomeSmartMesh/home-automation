"""Passive radiator evidence and a user-requested, verified Spirit close.

Nothing here is saved to disk. A warning holds only while current readings support it, and a valve's
override is read from the valve itself, so a restart can neither revive an old warning nor forget
that a valve sits in direct control: it starts from what the sensors and the valve report next.
"""

import logging
import math
import threading
import time
from collections import deque

from state import RequestError


MINUTE = 60
COOLDOWN = 45 * MINUTE
# A warning is raised at RAISE_EXCESS above the room and holds until the radiator is within
# CLEAR_EXCESS of it, so a radiator hovering near the threshold does not flap.
RAISE_EXCESS = 5
CLEAR_EXCESS = 3
# Fast rule: a radiator jumping by its room's fast_rise_c within FAST_WINDOW while its valve has asked
# for no heat, and no one has commanded or touched it, for QUIET. A year of history (2025-12-17 to
# 2026-12-17) shows commanded heating lifting Bedroom and Office radiators by 5 C within about
# 10 minutes, and 54 Bedroom and 16 Living rises of 1.5 C or more in one report while the valve
# confirmed no demand. Living's sensor sits on the back of the radiator and rises more slowly.
FAST_WINDOW = 11 * MINUTE
QUIET = 90 * MINUTE
FAST_RISE = 1.5
LOW_DEMAND = 2
THERMOSTAT_AGE = 66 * MINUTE
SENSOR_AGE = 35 * MINUTE
TRV_FIELDS = {"trv_mode", "valve_position", "pi_heating_demand", "current_heating_setpoint",
              "occupied_heating_setpoint", "local_temperature", "window_override"}
VERIFY = {"trv_mode": 1, "valve_position": 0}
# A Spirit head can accept and read back position 0 without moving its motor. Driving it fully open
# first makes it run its whole stroke to the closing stop. pi_heating_demand follows the motor.
OPEN = {"trv_mode": 1, "valve_position": 255}
OPEN_DEMAND = 80
CLOSE_ATTEMPTS = 3
AUTO = 2
# Close results that an explicit return to automatic regulation brings to an end.
ENDABLE = {"verified", "unverified", "override_lost"}
BUSY = {"working", "restoring"}
# The mode only changes on a command, a keypad change or a restart, so it is read back this often to
# know, also after an API restart, whether a valve has been left out of automatic regulation.
MODE_REFRESH = 30 * MINUTE
MODE_CHECK = MINUTE
LOGGER = logging.getLogger(__name__)


class RadiatorHealth:
    def __init__(self, base, rooms, heating, device_health, *, timeout=10, settle=2, motor_timeout=60):
        self.base = base
        self.motor_timeout = motor_timeout
        self.rooms = rooms if base else {}
        self.heating = heating
        self.state = heating.state
        self.device_health = device_health
        self.timeout = timeout
        self.settle = settle
        self.changed = threading.Condition()
        self.readings = {}
        self.readbacks = {}
        self.blocked_since = {}
        self.candidates = {room: deque(maxlen=128) for room in self.rooms}
        # Live, in-memory only: the warning each room's readings currently support, and the result of
        # a close run by this process. Both start empty after a restart.
        self.alerts = {}
        self.actions = {}
        self.recent = {room: deque(maxlen=16) for room in self.rooms}
        self.demand_seen = {}
        self.mode_requested = {}
        self.stopping = threading.Event()
        self.ids = {device: room for room, row in self.rooms.items() for key, device in row.items()
                    if key in {"valve", "radiator", "ambient"}}
        self.event_topic = f"{base}/bridge/event"
        self.command_topic = f"{base}/+/set"

    def target_field(self, room):
        # A Shelly valve regulates to its occupied setpoint. Direct-control actions stay Eurotronic only.
        return self.rooms[room].get("target_field", "current_heating_setpoint")

    def start(self):
        if self.rooms:
            threading.Thread(target=self.refresh_modes, name="radiator-modes", daemon=True).start()

    def stop(self):
        self.stopping.set()

    def refresh_modes(self):
        while not self.stopping.wait(MODE_CHECK):
            self.request_modes()

    def request_modes(self):
        """Read the mode of each valve whose last known mode is older than MODE_REFRESH. A read only."""
        with self.changed:
            if not self.state.broker_connected():
                return
            now = self.state.clock()
            for room, row in self.rooms.items():
                known = self.readings.get(row["valve"], {}).get("trv_mode", (0,))[0]
                topic = self.device(room)
                if topic and now - max(known, self.mode_requested.get(room, 0)) >= MODE_REFRESH:
                    self.mode_requested[room] = now
                    self.state.publish(topic + "/get", dict.fromkeys(VERIFY, ""))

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
                self.mode_requested.pop(room, None)  # a rejoined head may come back in another mode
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
        # A command or a rejoin changes what the valve is doing, so earlier evidence no longer explains
        # the radiator: drop the warning and require a fresh sustained run before raising it again.
        self.blocked_since[room] = self.state.clock()
        self.candidates[room].clear()
        self.alerts.pop(room, None)

    def end_override(self, room):
        # Someone handed the valve back to automatic regulation on purpose: the override ended as
        # intended, so it is no longer something to check. A later loss without this command is.
        action = self.actions.get(room, {})
        if action.get("status") in ENDABLE:
            action.update(status="restored", restoredAt=self.state.clock())
            action.pop("confirmedAt", None)

    def invalidate_override(self, room, status):
        action = self.actions.get(room, {})
        if action.get("status") == "verified":
            action["status"] = status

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
                previous = readings.get(key, (0, None))[1]
                readings[key] = (stamp, value)
                if is_valve and source == "readResponse" and key in VERIFY:
                    self.readbacks.setdefault(room, {})[key] = (stamp, value)
                if key in VERIFY and value != VERIFY[key]:
                    self.invalidate_override(room, "override_lost")
                if is_valve and key == "pi_heating_demand" and value > LOW_DEMAND:
                    self.demand_seen[room] = stamp
                if (is_valve and key == self.target_field(room) and previous is not None
                        and previous != value and source == "attributeReport"):
                    # A target the valve reports changing on its own was set at the valve, by hand.
                    # Treat it as a command: the person there is the reason for any heat that follows.
                    self.interrupt(room)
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

        target = copy(row["valve"], self.target_field(room), "targetC", THERMOSTAT_AGE)
        local = copy(row["valve"], "local_temperature", "valveC", THERMOSTAT_AGE)
        demand = copy(row["valve"], "pi_heating_demand", "demand", THERMOSTAT_AGE)
        window = copy(row["valve"], "window_override", "windowOverride", THERMOSTAT_AGE)
        # The mode and position hold until the valve reports otherwise, so their age is not limited.
        copy(row["valve"], "trv_mode", "mode", math.inf)
        copy(row["valve"], "valve_position", "position", math.inf)
        copy(row.get("radiator"), "temperature", "radiatorC", SENSOR_AGE)
        copy(row.get("ambient"), "temperature", "ambientC", SENSOR_AGE)
        since = self.blocked_since.get(room, 0)
        result["lowDemand"] = (target is not None and demand is not None and 0 <= demand <= 2
                               and min(result["targetCAt"], result["demandAt"]) >= since
                               and (window is True or (local is not None and local >= target + 1)))
        return result

    def evaluate(self, room, stamp, temperature):
        recent = self.recent[room]
        recent.append((stamp, temperature))
        evidence = self.evidence(room, stamp)
        ambient = evidence.get("ambientC")
        # How far the radiator sits above the room while the valve says it is not asking for heat.
        # None when that cannot be judged: no fresh room reading, or the valve is calling for heat.
        excess = temperature - ambient if ambient is not None and evidence["lowDemand"] else None
        run = self.candidates[room]
        alert = self.alerts.get(room)
        if alert:
            if excess is None or excess < CLEAR_EXCESS:
                del self.alerts[room]
            else:
                alert.update(evidence=evidence, updatedAt=stamp)
        if excess is None or excess < RAISE_EXCESS:
            run.clear()
            return
        if run and stamp - run[-1] > SENSOR_AGE:
            run.clear()
        run.append(stamp)
        if room in self.alerts:
            return
        if (len(run) >= 3 and stamp - run[0] >= COOLDOWN
                and stamp - self.blocked_since.get(room, 0) >= COOLDOWN):
            self.alerts[room] = {"status": "active", "kind": "sustained", "since": run[0],
                                 "evidence": evidence, "updatedAt": stamp}
            return
        quiet_since = max(self.blocked_since.get(room, 0), self.demand_seen.get(room, 0))
        lowest = min(value for at, value in recent if stamp - at <= FAST_WINDOW)
        rise = temperature - lowest
        if stamp - quiet_since >= QUIET and rise >= self.rooms[room].get("fast_rise_c", FAST_RISE):
            self.alerts[room] = {"status": "active", "kind": "rising", "since": stamp, "riseC": round(rise, 2),
                                 "evidence": evidence, "updatedAt": stamp}

    def derived_action(self, evidence):
        # With no close run by this process (for instance after a restart), the valve's own reported
        # mode tells whether it is held in direct control. Its closed position is not proven here.
        if evidence.get("mode") != VERIFY["trv_mode"]:
            return {}
        readback = {"trv_mode": evidence["mode"]}
        if "position" in evidence:
            readback["valve_position"] = evidence["position"]
        return {"status": "unverified", "readback": readback, "derived": True}

    def status(self, room):
        if room not in self.rooms:
            return None
        with self.changed:
            now = self.state.clock()
            evidence = self.evidence(room, now)
            action = dict(self.actions.get(room) or self.derived_action(evidence))
            if action.get("status") == "verified" and not self.state.broker_connected():
                action["status"] = "unverified"
            # A warning stands only while the readings that raised it are still current.
            if room in self.alerts and ("radiatorC" not in evidence or "ambientC" not in evidence
                                        or not evidence["lowDemand"]):
                del self.alerts[room]
            alert = dict(self.alerts.get(room, {}))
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
            # True or False from the valve's last reported mode; None until the valve has reported it.
            auto = None if "mode" not in evidence else evidence["mode"] == AUTO
            can_close = self.can_close(room)
            return {"roomId": room, "canClose": can_close, "auto": auto,
                    "canRestore": can_close and auto is False and action.get("status") not in BUSY,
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
                status = self.actions.get(room, {}).get("status")
                # A verified close whose radiator stayed warm may be retried: a further full stroke is
                # the only remote remedy known for a head that stopped short of its closing point.
                if status in BUSY or (status == "verified" and self.status(room)["thermal"] != "still_warm"):
                    return {"status": status}
                self.actions[room] = {"status": "working", "startedAt": self.state.clock(),
                                      "radiatorC": self.evidence(room, self.state.clock()).get("radiatorC")}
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
                    action = self.actions[room]
                    action.update(status=outcome, readback=observed, motor=motor, finishedAt=self.state.clock())
                    if outcome == "verified":
                        action["confirmedAt"] = action["finishedAt"]
            finally:
                self.heating.lock.release()

    def start_restore(self, room):
        """Hand a valve back to automatic regulation, on the user's request."""
        if not isinstance(room, str) or room not in self.rooms:
            raise RequestError(404, "Restoring Auto is unavailable for this heater")
        if not self.heating.lock.acquire(blocking=False):
            return {"status": "busy"}
        started = False
        try:
            with self.changed:
                if not self.status(room)["canRestore"]:
                    return {"status": "not_ready"}
                self.actions[room] = {"status": "restoring", "startedAt": self.state.clock()}
                threading.Thread(target=self.restore, args=(room,), daemon=True).start()
                started = True
                return {"status": "restoring"}
        finally:
            if not started:
                self.heating.lock.release()

    def restore(self, room):
        # Not every head accepts a remote Auto: on 2026-12-16 Bedroom answered INVALID_VALUE and kept
        # direct mode until a battery was refitted. Only a fresh read-back of mode 2 counts as restored.
        outcome = "restore_unverified"
        observed = {}
        try:
            with self.changed:
                topic = self.device(room)
                if not topic or not self.can_close(room):
                    outcome = "not_ready"
                    return
                started = self.state.clock()
                if not self.state.publish(topic + "/set", {"trv_mode": AUTO}):
                    outcome = "failed"
                    return
                self.changed.wait_for(lambda: not self.state.broker_connected(), timeout=self.settle)
                for _ in range(2):
                    observed = self.verify(room, topic, started, {"trv_mode": AUTO})
                    if observed.get("trv_mode") == AUTO or not self.state.broker_connected():
                        break
                if observed.get("trv_mode") == AUTO:
                    outcome = "restored"
                elif "trv_mode" in observed:
                    outcome = "restore_rejected"
        finally:
            try:
                with self.changed:
                    action = self.actions[room]
                    action.update(status=outcome, readback=observed, finishedAt=self.state.clock())
                    if outcome == "restored":
                        action["restoredAt"] = action["finishedAt"]
            finally:
                self.heating.lock.release()
