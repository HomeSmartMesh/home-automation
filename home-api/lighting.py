"""Server-owned inventory and desired-state commands for configured house lights."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from state import RequestError


class Lighting:
    def __init__(self, state, hue, retro=None):
        self.retro = retro
        self.state = state
        self.hue = hue
        self.rooms = state.config.get("lighting_rooms", [])
        self.writes = state.config.get("allow_lighting_writes") is True
        self.control = threading.Lock()
        self.outlets = {item["id"]: item for item in (state.light, *state.outlets)}
        self.socket_outlets = {item["id"]: item for item in state.socket_monitors
                               if item.get("controllable") is True and item.get("topic")}

    def room_snapshot(self, snapshot):
        hue = {f"hue:{item['id']}": item for item in snapshot["hue"]["lights"]}
        outlets = {item["id"]: item for item in snapshot["outlets"]}
        rooms = []
        for room in self.rooms:
            controllable = not room.get("monitor_only", False)
            lights = []
            for entry in room["lights"]:
                entity = entry["id"]
                dimmable = entity.startswith("hue:")
                source = hue if dimmable else outlets
                device = source.get(entity, {})
                available = (
                    snapshot["hue"]["reachable"] and device.get("on", {}).get("fresh", False)
                    if dimmable else snapshot["brokerConnected"] and entity in self.outlets
                )
                on = device.get("on")
                lights.append({
                    "id": entity, "name": device.get("name", entry["name"]),
                    "on": on, "brightness": device.get("brightness"),
                    "available": bool(available),
                    "dimmable": dimmable and device.get("dimmable", False),
                    "writable": controllable and self.writes and bool(available),
                })
            known = [light["on"]["value"] for light in lights
                     if light["available"] and light["on"] and light["on"]["fresh"]]
            room_state = {
                "id": room["id"], "name": room["name"], "controllable": controllable,
                "on": any(known) if known else None, "lights": lights, "groups": room.get("groups", []),
            }
            if self.retro and room["id"] == self.retro.room:
                room_state["retroLight"] = self.retro.snapshot(controllable and self.writes)
            rooms.append(room_state)
        return rooms

    def submit(self, body):
        if not isinstance(body, dict):
            raise RequestError(400, "Expected a JSON object")
        scope, entity, field, value = (body.get(key) for key in ("scope", "id", "field", "value"))
        if scope not in ("all", "room", "group", "light") or not isinstance(entity, str):
            raise RequestError(400, "Invalid lighting target")
        if field == "curve":
            if not self.retro or scope != "light" or entity != self.retro.id:
                raise RequestError(404, "Unknown curve light")
            if not self.writes or not any(room["id"] == self.retro.room and not room.get("monitor_only", False)
                                          for room in self.rooms):
                raise RequestError(409, "Lighting control is disabled")
            return self.retro.submit(value)
        if field == "on" and type(value) is bool:
            if scope == "all" and value:
                raise RequestError(400, "The house-wide action only switches off lights")
        elif field != "brightness" or type(value) is not int or not 1 <= value <= 100 or scope == "all":
            raise RequestError(400, "Invalid lighting value")
        if not self.writes:
            raise RequestError(409, "Lighting control is disabled")
        if not self.control.acquire(blocking=False):
            raise RequestError(409, "Another lighting command is in progress")
        try:
            targets = [
                light for room in self.state.snapshot()["lightingRooms"]
                if room["controllable"]
                for light in room["lights"]
                if scope == "all" or (scope == "room" and room["id"] == entity)
                or (scope == "light" and light["id"] == entity)
                or (scope == "group" and any(group["id"] == entity and light["id"] in group["lightIds"]
                                             for group in room["groups"]))
                if field == "on" or light["dimmable"]
            ]
            if not targets:
                raise RequestError(404, "No configured lights match this command")
            return self.apply(targets, field, value)
        finally:
            self.control.release()

    def submit_socket(self, body):
        if not isinstance(body, dict) or not isinstance(body.get("id"), str) or type(body.get("on")) is not bool:
            raise RequestError(400, "Expected a socket ID and on as a Boolean")
        entity = body["id"]
        if entity not in self.socket_outlets:
            raise RequestError(403, "Socket is read-only or unknown")
        if not self.control.acquire(blocking=False):
            raise RequestError(409, "Another relay command is in progress")
        try:
            socket = next(meter for meter in self.state.snapshot()["socketMeters"] if meter["id"] == entity)
            if not socket["writable"]:
                raise RequestError(409, "Socket control is unavailable")
            return self.apply([socket], "on", body["on"], socket_command=True)
        finally:
            self.control.release()

    def apply(self, targets, field, value, socket_command=False):
        # Hue restores its previous level on a plain ON, including a barely visible
        # setting left by the existing wall-switch fade or DIM action.
        commands = {
            light["id"]: ("brightness", 50)
            if field == "on" and value and light.get("dimmable")
            and (light.get("brightness") or {}).get("value") == 1
            else (field, value)
            for light in targets
        }

        def send(light):
            entity = light["id"]
            if not light["writable"]:
                return "unavailable"
            if entity.startswith("hue:"):
                return "pending" if self.hue and self.hue.set_light(entity[4:], *commands[entity]) else "failed"
            outlet = (self.socket_outlets if socket_command else self.outlets)[entity]
            accepted = self.state.publish(outlet["topic"] + "/set", {"state": "ON" if value else "OFF"})
            return "pending" if accepted else "failed"

        started = int(self.state.clock())
        with ThreadPoolExecutor(max_workers=5) as pool:
            results = dict(zip((light["id"] for light in targets), pool.map(send, targets)))

        deadline = time.monotonic() + 4
        while "pending" in results.values():
            if self.hue and any(entity.startswith("hue:") and status == "pending"
                                for entity, status in results.items()):
                self.hue.refresh()
            with self.state.changed:
                snapshot = self.state.snapshot()
                readings = (snapshot["socketMeters"] if socket_command else
                            (light for room in snapshot["lightingRooms"] for light in room["lights"]))
                for light in readings:
                    entity = light["id"]
                    if results.get(entity) == "pending" and self.matches(light, *commands[entity], started):
                        results[entity] = "confirmed"
                remaining = deadline - time.monotonic()
                if remaining <= 0 or "pending" not in results.values():
                    break
                self.state.changed.wait(timeout=min(remaining, 0.6))
        return {"results": [
            {"id": entity, "status": "unconfirmed" if status == "pending" else status}
            for entity, status in results.items()
        ]}

    @staticmethod
    def matches(light, field, value, started):
        reading = light.get(field) or {}
        return (reading.get("fresh") is True and reading.get("value") == value
                and reading.get("observedAt") is not None and reading["observedAt"] >= started
                and (field == "on" or (light.get("on") or {}).get("value") is True))
