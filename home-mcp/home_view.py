"""Turn the Home API state into rooms with plain names and short values."""

import time

ALL = "all"


class NotFound(Exception):
    """A name does not exist. The message lists the valid ones."""


def key(name):
    return "".join(str(name).casefold().split())


def age(seconds):
    if seconds < 3600:
        return f"{max(1, round(seconds / 60))} min"
    if seconds < 172800:
        return f"{round(seconds / 3600)} h"
    return f"{round(seconds / 86400)} days"


def sky(code):
    if code == 0:
        return "clear"
    if code in (1, 2):
        return "partly cloudy"
    if code == 3:
        return "overcast"
    if 45 <= code <= 48:
        return "fog"
    if 71 <= code <= 77 or code in (85, 86):
        return "snow"
    if code >= 95:
        return "thunderstorm"
    return "rain" if code >= 51 else "unknown"


def tidy(value):
    if isinstance(value, float):
        value = round(value, 1)
        return int(value) if value.is_integer() else value
    return value


class Home:
    """One snapshot, joined by room."""

    def __init__(self, state, names, now=None):
        self.state = state
        self.now = time.time() if now is None else now
        self.light_names = names.get("lights", {})
        self.group_names = names.get("groups", {})
        self.rooms = {}
        for room in state.get("lightingRooms", []):
            self.room(room)["lighting"] = room
        for room in state["roomClimate"]:
            self.room(room)["climate"] = room
        for room in state["heatingRooms"]:
            self.room(room)["heating"] = room
        for room in state["roomApertures"]:
            if room["id"] in self.rooms:
                self.rooms[room["id"]]["contacts"] = room["contacts"]
        by_name = {key(room["name"]): room for room in self.rooms.values()}
        lights = {light["id"] for room in state.get("lightingRooms", []) for light in room["lights"]}
        for meter in state["socketMeters"]:
            # Lamps on a socket are already listed as lights.
            if meter["id"] not in lights and key(meter["room"]) in by_name:
                by_name[key(meter["room"])].setdefault("sockets", []).append(meter)

    def room(self, source):
        return self.rooms.setdefault(source["id"], {"id": source["id"], "name": source["name"]})

    def names(self, part=None):
        return [room["name"] for room in self.rooms.values() if part is None or part in room]

    def find_room(self, name):
        for room in self.rooms.values():
            if key(name) in (key(room["name"]), key(room["id"])):
                return room
        raise NotFound(f"No room called '{name}'. Rooms: {', '.join(self.names())}.")

    def light_name(self, light):
        return self.light_names.get(light["id"], light["name"])

    def group_name(self, group):
        return self.group_names.get(group["id"], group["name"])

    def find_light(self, room, name):
        """Return (scope, id, lights) for a light or group, by its clean or its current name."""
        lighting = room["lighting"]
        lights, groups = lighting["lights"], lighting["groups"]
        # Clean names win over current ones, so a name that moves between lights stays unambiguous.
        for item, found, scope in (
            *((light, self.light_name(light), "light") for light in lights),
            *((group, self.group_name(group), "group") for group in groups),
            *((light, light["name"], "light") for light in lights),
            *((group, group["name"], "group") for group in groups),
        ):
            if key(name) == key(found):
                members = [item] if scope == "light" else [
                    light for light in lights if light["id"] in item["lightIds"]]
                return scope, item["id"], members
        known = [self.light_name(light) for light in lights]
        text = f"No light called '{name}' in {room['name']}. Lights: {', '.join(known)}."
        if groups:
            text += f" Groups: {', '.join(self.group_name(group) for group in groups)}."
        raise NotFound(text)

    # Values

    def reading(self, reading):
        """A fresh value alone, an old one with its age, a missing one as 'unknown'."""
        value = tidy(reading["value"])
        if value is None:
            return "unknown"
        if reading["fresh"]:
            return value
        seen = reading["observedAt"]
        return f"{value}, {age(self.now - seen)} ago" if seen else f"{value}, age unknown"

    @staticmethod
    def light(light):
        on = light.get("on")
        if not light["available"] or not on or on["value"] is None:
            return "not reachable"
        if not on["value"]:
            return "off"
        level = (light.get("brightness") or {}).get("value") if light["dimmable"] else None
        return "on" if level is None else f"{level} %"

    def lights_summary(self, lights):
        values = [self.light(light) for light in lights]
        lost = values.count("not reachable")
        reached = len(values) - lost
        on = reached - values.count("off")
        if not reached:
            return "not reachable"
        text = "off" if not on else "on" if on == reached else f"{on} of {reached} on"
        return f"{text}, {lost} not reachable" if lost else text

    def contact(self, contact):
        closed = contact["closed"]["value"]
        if closed is None:
            return "unknown"
        if closed:
            return "closed, but the sensor has gone silent" if contact["silent"] else "closed"
        opened = contact["openedAt"]
        text = f"open for {age(self.now - opened)}" if opened else "open"
        return text + ", but the sensor has gone silent" if contact["silent"] else text

    @staticmethod
    def open_contacts(room):
        return [item["name"] for item in room.get("contacts", []) if item["closed"]["value"] is False]

    def heating_state(self, room):
        heating = room["heating"]
        if heating["paused"]:
            return "paused, window open" if self.open_contacts(room) else "paused"
        demand = heating["valveDemandPct"]
        if demand["value"] is None or not demand["fresh"]:
            return "unknown"
        return "heating" if demand["value"] > 0 else "idle"

    def target(self, room):
        """The target in use, or the one a paused radiator returns to."""
        heating = room["heating"]
        value = tidy(heating["resumeTargetC"])
        if value is None:
            return "unknown"
        if heating["paused"]:
            return value
        return self.reading({**heating["targetC"], "value": value})

    def climate(self, room):
        climate = room.get("climate")
        return {} if not climate else {
            "temperature_c": self.reading(climate["temperatureC"]),
            "humidity_pct": self.reading(climate["humidityPct"]),
        }

    # Screens

    def overview(self):
        rooms = {}
        for room in self.rooms.values():
            entry = self.climate(room)
            if "heating" in room:
                entry["heating"] = f"{self.heating_state(room)}, target {self.target(room)}"
            if "lighting" in room:
                entry["lights"] = self.lights_summary(room["lighting"]["lights"])
            if opened := self.open_contacts(room):
                entry["open"] = opened
            rooms[room["name"]] = entry
        return {"outside": self.outside(), "rooms": rooms, "attention": self.attention()}

    def outside(self):
        weather = self.state.get("outdoorWeather")
        if not weather:
            return "unknown"
        result = {"temperature_c": tidy(weather["temperatureC"]), "sky": sky(weather["weatherCode"]),
                  "daylight": weather["daylight"]}
        if self.now - weather["observedAt"] > 3600:
            result["seen"] = f"{age(self.now - weather['observedAt'])} ago"
        return result

    def attention(self):
        notes = []
        if not self.state["brokerConnected"]:
            notes.append("The Home API has lost its device connection, so readings are old")
        elif self.state.get("zigbee2mqttHealthy") is False:
            notes.append("The Zigbee network is not responding. Radiators, sensors and sockets may be out of date")
        if self.state["hue"].get("configured") and not self.state["hue"]["reachable"]:
            notes.append("The Hue bridge is not responding, so most lights cannot be seen or switched")
        for room in self.rooms.values():
            for contact in room.get("contacts", []):
                if contact["closed"]["value"] is False:
                    note = f"{room['name']}: {contact['name']} {self.contact(contact)}"
                    if room.get("heating", {}).get("paused"):
                        note += ", heating paused"
                    notes.append(note)
        return notes

    def details(self, room):
        result = {"room": room["name"], **self.climate(room)}
        if "heating" in room:
            result["heating"] = {
                "state": self.heating_state(room), "target_c": self.target(room),
                "presets": {item["name"]: tidy(item["targetC"])
                            for item in room["heating"]["control"]["presets"]},
            }
        if room.get("contacts"):
            result["windows"] = {item["name"]: self.contact(item) for item in room["contacts"]}
        if "lighting" in room:
            lighting = room["lighting"]
            result["lights"] = {self.light_name(light): self.light(light) for light in lighting["lights"]}
            if lighting["groups"]:
                result["light_groups"] = {
                    self.group_name(group): [self.light_name(light) for light in lighting["lights"]
                                             if light["id"] in group["lightIds"]]
                    for group in lighting["groups"]}
            if not lighting["controllable"]:
                result["note"] = "The light here can be seen but not switched"
        if "sockets" in room:
            result["sockets"] = {meter["name"]: self.socket(meter) for meter in room["sockets"]}
        return result

    def socket(self, meter):
        on, power = meter["on"], meter["powerW"]
        if on["value"] is False and on["fresh"]:
            return "off"
        watts = self.reading(power)
        if watts == "unknown":
            return "unknown"
        return f"{watts} W" if power["fresh"] else f"{tidy(power['value'])} W, {watts.split(', ', 1)[1]}"
