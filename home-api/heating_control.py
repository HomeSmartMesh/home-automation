"""Batch heating controls over the existing durable per-thermostat command store."""

import threading
from uuid import UUID, uuid4, uuid5

from state import RequestError, number


class HeatingControl:
    def __init__(self, state):
        self.state = state
        self.lock = threading.Lock()

    def submit(self, principal, body):
        if not isinstance(body, dict):
            raise RequestError(400, "Expected a JSON object")
        try:
            request_id = UUID(body["requestId"])
        except (KeyError, ValueError, TypeError, AttributeError):
            raise RequestError(400, "Expected requestId UUID") from None
        scope = body.get("scope")
        if scope == "mode":
            return self.submit_mode(body)
        if scope == "away":
            value = self.state.config.get("heating_away_c")
            rooms = self.state.heating_rooms
        elif scope == "room":
            value = body.get("valueC")
            rooms = [room for room in self.state.heating_rooms if room["id"] == body.get("id")]
            if not rooms:
                raise RequestError(404, "Unknown thermostat")
        else:
            raise RequestError(400, "Invalid heating scope")
        if not number(value):
            raise RequestError(400, "Expected a numeric heating setpoint")
        if not self.state.config.get("allow_heating_writes") or not self.state.broker_connected():
            raise RequestError(409, "Heating control is unavailable")
        for room in rooms:
            self.state.validate_heating_target(room, value, dedicated=True)
        if not self.lock.acquire(blocking=False):
            raise RequestError(409, "Another heating command is in progress")
        try:
            return self.apply(principal, rooms, request_id, value)
        finally:
            self.lock.release()

    def submit_mode(self, body):
        """Override the window pause for one room, or end that override.

        Heat Cut still decides when windows pause and resume a room. It acts only when the last window
        closes or the first one opens, so an override lasts until every window of the room has closed.
        """
        state = self.state
        room = state.heating_by_id.get(body.get("id")) if isinstance(body.get("id"), str) else None
        if room is None:
            raise RequestError(404, "Unknown thermostat")
        action = body.get("action")
        if action not in ("resume", "pause"):
            raise RequestError(400, "Expected action resume or pause")
        if not state.config.get("allow_heating_writes") or not state.broker_connected():
            raise RequestError(409, "Heating control is unavailable")
        if not self.lock.acquire(blocking=False):
            raise RequestError(409, "Another heating command is in progress")
        try:
            with state.changed:
                # Pausing only ends an override. Without an open window nothing would resume the room.
                if action == "pause" and not state.window_open(room):
                    raise RequestError(409, "No window is open in this room")
                wanted = state.heating_mode(room, action == "resume")
                field = state.room_field(room, "mode")
                # Zigbee2MQTT reports last_seen in whole seconds.
                since = int(state.clock())
                if not state.publish(room["topic"] + "/set", {"system_mode": wanted}):
                    return {"results": [{"id": room["id"], "status": "unavailable"}]}

                def confirmed():
                    value, observed, _ = state.observations.get(field, (None, None, None))
                    return value == wanted and observed is not None and observed >= since

                state.changed.wait_for(lambda: confirmed() or not state.connected,
                                       timeout=state.command_timeout(room["id"]))
                return {"results": [{"id": room["id"], "status": "confirmed" if confirmed() else "unconfirmed"}]}
        finally:
            self.lock.release()

    def apply(self, principal, rooms, request_id, value):
        state = self.state
        entries = [(room, str(uuid5(request_id, room["id"]))) for room in rooms]
        results, outstanding = {}, {}

        with state.changed:
            for room, command_id in entries:
                entity = room["id"]
                try:
                    prior = state.command(principal, command_id)
                except RequestError as error:
                    if error.status != 404:
                        raise
                    outstanding[entity] = room
                else:
                    if prior["value"] != value:
                        raise RequestError(409, "Request ID was used for a different setpoint")
                    results[entity] = prior

        # A stale thermostat only receives a read request until it reports live.
        with state.changed:
            stale = [room for room in outstanding.values() if not state.room_snapshot(room)["targetC"]["fresh"]]
        for room in stale:
            state.publish(room["topic"] + "/get", {state.setpoint_property(room): ""})
        with state.changed:
            state.changed.wait_for(
                lambda: not state.connected or all(state.room_snapshot(room)["targetC"]["fresh"]
                                                   for room in outstanding.values()), timeout=6)

        for room, command_id in entries:
            entity = room["id"]
            if entity not in outstanding:
                continue
            try:
                results[entity] = state.submit(principal, {
                    "requestId": command_id, "entityId": entity, "value": value,
                }, dedicated_heating=True)
            except RequestError as error:
                if error.status != 409:
                    raise
                results[entity] = {"status": "unavailable"}

        pending = {entity for entity, item in results.items() if item["status"] == "pending"}
        if pending:
            def confirmed():
                for entity in tuple(pending):
                    result = state.command(principal, results[entity]["requestId"])
                    if result["status"] != "pending":
                        results[entity] = result
                        pending.remove(entity)
                return not pending or not state.connected

            with state.changed:
                state.changed.wait_for(confirmed, timeout=max(map(state.command_timeout, pending)))
                confirmed()
        return {"results": [
            {"id": entity, "status": "unconfirmed" if item["status"] == "pending" else item["status"]}
            for entity, item in results.items()
        ]}


class ValveRecovery:
    """Manual reporting repair for a configured, recently heard valve."""

    def __init__(self, base, rooms, heating, timeout=16):
        self.heating = heating
        self.state = heating.state
        self.timeout = timeout
        self.rooms = rooms
        self.request_topic = f"{base}/bridge/request/device/configure"
        self.response_topic = f"{base}/bridge/response/device/configure"
        self.topics = {
            f"{base}/valve-diagnostics/{room}/{kind}": (room, kind)
            for room in rooms for kind in ("heating_demand", "current_heating_setpoint")
        }
        self.topics.update({
            f"{base}/valve-diagnostics/{room}/recovery/{kind}": (room, kind)
            for room in rooms for kind in ("observer", "frame", "report")
        })
        self.changed = threading.Condition()
        self.evidence = {room: {} for room in rooms}
        self.attempts = {}
        self.checks = {}
        self.pending = None
        self.reply = None

    def observe(self, topic, payload, retained):
        if not isinstance(payload, dict):
            return
        with self.changed:
            if topic == self.response_topic:
                self.observe_reply(payload, retained)
                return
            room, kind = self.topics[topic]
            stamp = payload.get("observedAtMs")
            if type(stamp) is not int or not 0 < stamp <= self.state.clock() * 1000:
                return
            existing = self.evidence[room].get(kind, {})
            if stamp >= existing.get("observedAtMs", 0):
                self.evidence[room][kind] = payload
                self.changed.notify_all()

    def observe_reply(self, payload, retained):
        if retained or self.pending is None or payload.get("transaction") != self.pending[0]:
            return
        data = payload.get("data")
        if payload.get("status") == "ok" and isinstance(data, dict) and data.get("id") == self.pending[1]:
            self.reply = "awaiting_report"
        elif payload.get("status") == "error":
            self.reply = "failed"
        else:
            return
        self.changed.notify_all()

    def status(self, room):
        if room not in self.rooms:
            return {"enabled": False}
        with self.changed:
            now = self.state.clock()
            observations = self.evidence[room]
            observer = observations.get("observer", {})
            started = observer.get("startedAtMs")
            observer_live = isinstance(started, int) and now - observer["observedAtMs"] / 1000 < 150

            def stamp(kind):
                record = observations.get(kind, {})
                value = record.get("observedAtMs")
                if value is None or (kind != "heating_demand" and record.get("startedAtMs") != started):
                    return None
                return value / 1000

            frame, report, demand = (stamp(kind) for kind in ("frame", "report", "heating_demand"))
            valve_target = observations.get("current_heating_setpoint", {}).get("valueC")
            attempt = self.attempts.get(room, {})
            result = attempt.get("status")
            if result == "awaiting_report" and demand is not None and demand >= attempt["finished"]:
                result = "reporting_restored"
            recent = frame is not None and now - frame < 120
            demand_missing = demand is None or now - demand >= 3_900
            healthy = self.state.broker_connected() and self.state.zigbee_healthy is True
            return {
                "enabled": True, "observerLive": observer_live, "bridgeHealthy": healthy,
                "lastFrameAt": frame, "lastReportAt": report, "lastDemandAt": demand,
                "currentValveTargetC": valve_target if number(valve_target) and 5 <= valve_target <= 30 else None,
                "canCheck": healthy and observer_live and now >= self.checks.get(room, now - 30) + 30,
                "canReconfigure": healthy and self.state.config.get("allow_heating_writes", False)
                and observer_live and recent and demand_missing and self.pending is None
                and now >= attempt.get("started", 0) + (300 if attempt else 0),
                "lastResult": result,
            }

    def submit(self, body):
        room = body.get("id") if isinstance(body, dict) else None
        if not isinstance(room, str) or room not in self.rooms:
            raise RequestError(404, "Valve recovery is unavailable for this room")
        action = body.get("action", "configure")
        if action == "check":
            return self.check(room)
        if action == "configure":
            return self.reconfigure(room)
        raise RequestError(400, "Unknown valve diagnostic action")

    def check(self, room):
        if not self.heating.lock.acquire(blocking=False):
            return {"status": "busy"}
        try:
            with self.changed:
                if not self.status(room)["canCheck"]:
                    return {"status": "not_ready"}
                started = self.state.clock()
                self.checks[room] = started
                topic = self.state.heating_by_id[room]["topic"] + "/get"
                if not self.state.publish(topic, {"current_heating_setpoint": ""}):
                    return {"status": "failed"}

                def answered():
                    reading = self.evidence[room].get("current_heating_setpoint", {})
                    return (reading.get("kind") == "readResponse"
                            and reading.get("observedAtMs", 0) >= int(started * 1000))

                return {"status": "reachable" if self.changed.wait_for(answered, timeout=12) else "no_read_reply"}
        finally:
            self.heating.lock.release()

    def reconfigure(self, room):
        if not self.heating.lock.acquire(blocking=False):
            return {"status": "busy"}
        try:
            with self.changed:
                if not self.status(room)["canReconfigure"]:
                    return {"status": "not_ready"}
                device = self.rooms[room]
                transaction = str(uuid4())
                self.attempts[room] = {"status": "working", "started": self.state.clock()}
                self.pending = (transaction, device)
                self.reply = None
                try:
                    if self.state.publish(self.request_topic, {"id": device, "transaction": transaction}):
                        self.changed.wait_for(lambda: self.reply is not None, timeout=self.timeout)
                        outcome = self.reply or "timeout"
                    else:
                        outcome = "failed"
                    self.attempts[room].update(status=outcome, finished=self.state.clock())
                    return {"status": outcome}
                finally:
                    self.pending = None
        finally:
            self.heating.lock.release()
