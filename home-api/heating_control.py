"""Batch heating controls over the existing durable per-thermostat command store."""

import threading
from uuid import UUID, uuid5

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
                state.changed.wait_for(confirmed, timeout=state.config["command_timeout_seconds"])
                confirmed()
        return {"results": [
            {"id": entity, "status": "unconfirmed" if item["status"] == "pending" else item["status"]}
            for entity, item in results.items()
        ]}
