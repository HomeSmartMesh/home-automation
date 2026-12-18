import json
import math
import sqlite3
import threading
import time
from datetime import datetime
from uuid import UUID

from device_health import CONTACT_GRACE_SECONDS


# A paused Eurotronic valve reports this in place of the target it will resume at.
PAUSED_TARGET_C = 5
# A radiator sensor reading counts as fresh for as long as in Radiator Health.
RADIATOR_FRESH_SECONDS = 35 * 60


class RequestError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def number(value):
    return type(value) in (float, int) and -1e6 <= value <= 1e6


def device_report_time(value, now):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        seconds = stamp.timestamp() if stamp.tzinfo is not None else -1
        return seconds if 0 < seconds <= now else None
    except (ValueError, OverflowError, OSError):
        return None


class HomeState:
    def __init__(self, config, database, publish, clock=time.time):
        self.config = config
        self.clock = clock
        self.publish = publish
        self.changed = threading.Condition()
        self.revision = 0
        self.connected = False
        self.zigbee_healthy = None
        self.live = set()
        self.db = sqlite3.connect(database, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS observations (
                field TEXT PRIMARY KEY, value TEXT NOT NULL, observed REAL NOT NULL,
                source TEXT NOT NULL DEFAULT 'server'
            );
            CREATE TABLE IF NOT EXISTS commands (
                principal TEXT NOT NULL, id TEXT NOT NULL, entity TEXT NOT NULL,
                value TEXT NOT NULL, status TEXT NOT NULL, deadline REAL NOT NULL,
                PRIMARY KEY (principal, id)
            );
        """)
        if "source" not in {record["name"] for record in self.db.execute("PRAGMA table_info(observations)")}:
            with self.db:
                self.db.execute("ALTER TABLE observations ADD COLUMN source TEXT NOT NULL DEFAULT 'server'")
        self.hue = {"configured": False, "reachable": False, "lights": []}
        # A previous process may have published before it stopped.
        with self.db:
            self.db.execute("UPDATE commands SET status='unresolved' WHERE status='pending'")
        self.observations = {
            row["field"]: (json.loads(row["value"]), row["observed"], row["source"])
            for row in self.db.execute("SELECT * FROM observations")
        }
        self.light = config["light"]
        self.lighting = None
        self.heating = config["heating"]
        self.eurotronic_display_target = config.get("heating_target_source") == "eurotronic_display"
        if self.eurotronic_display_target and not config.get("zigbee_base_topic"):
            raise ValueError("Eurotronic display targets require zigbee_base_topic")
        self.heating_rooms = [self.heating, *config.get("heating_rooms", [])]
        self.heating_by_id = {room["id"]: room for room in self.heating_rooms}
        self.climate_rooms = config.get("climate_rooms", [])
        self.aperture_rooms = config.get("aperture_rooms", {})
        self.outdoor_weather = None
        self.command_entities = {"on": self.light["id"], **{
            self.heating_target_field(room): room["id"] for room in self.heating_rooms
        }}
        self.valve_routes = {}
        self.outlets = config.get("outlets", [])
        self.routes = {
            self.light["topic"]: [("on", "state")],
            **{item["topic"]: [(item["id"], "state")] for item in self.outlets},
        }
        for outlet in self.outlets:
            if outlet.get("metered"):
                self.routes[outlet["topic"]].append((f"power:{outlet['id']}", "power"))
        self.socket_monitors = config.get("socket_monitors", [])
        self.scalar_routes = {}
        for meter in self.socket_monitors:
            entity = meter["id"]
            if "topic" in meter:
                topic = meter["topic"]
                readings = self.routes.setdefault(topic, [])
                for field in (("on" if entity == self.light["id"] else entity, "state"), (f"power:{entity}", "power")):
                    if field not in readings:
                        readings.append(field)
            elif "relay_topic" in meter:
                relay = meter["relay_topic"]
                for topic, field, key in ((relay, f"relay:{entity}", "relay_status"),
                                          (relay + "/power", f"power:{entity}", "power")):
                    self.scalar_routes[topic] = key
                    self.routes[topic] = [(field, key)]
        zigbee_base = config.get("zigbee_base_topic")
        for room in self.heating_rooms:
            if zigbee_base:
                topic = f"{zigbee_base}/valve-diagnostics/{room['id']}/heating_demand"
                self.valve_routes[topic] = ("valuePct", [self.room_field(room, "valveDemandPct")])
                self.routes.setdefault(topic, [])
            room_routes = self.routes.setdefault(room["topic"], [])
            room_routes.append((self.room_field(room, "mode"), "system_mode"))
            valve_topic = self.valve_diagnostics_topic(room)
            if valve_topic:
                # The per-attribute feed uses new keys so old cached observations cannot seed it.
                for attribute, field in (
                    (self.setpoint_property(room), self.heating_target_field(room)),
                    (self.effective_property(room), self.room_field(room, "effectiveTargetC")),
                    ("local_temperature", self.room_field(room, "valveTemperatureC")),
                ):
                    topic = f"{valve_topic}/{attribute}"
                    _, fields = self.valve_routes.setdefault(topic, ("valueC", []))
                    if field not in fields:
                        fields.append(field)
                    self.routes.setdefault(topic, [])
            else:
                room_routes.extend([
                    (self.heating_target_field(room), self.setpoint_property(room)),
                    (self.room_field(room, "thermostatC"), "local_temperature"),
                ])
            self.routes.setdefault(room["ambient_topic"], []).extend([
                (self.room_field(room, "temperatureC"), "temperature"),
                (self.room_field(room, "humidityPct"), "humidity"),
            ])
            if "radiator_topic" in room:
                self.routes.setdefault(room["radiator_topic"], []).append(
                    (self.room_field(room, "radiatorC"), "temperature"))

        for room in self.climate_rooms:
            self.routes.setdefault(room["ambient_topic"], []).extend([
                (f"climate:{room['id']}:temperatureC", "temperature"),
                (f"climate:{room['id']}:humidityPct", "humidity"),
            ])

        for contacts in self.aperture_rooms.values():
            for contact in contacts:
                topic = f"{zigbee_base}/{contact}"
                self.routes.setdefault(topic, []).append((f"contact:{contact}", "contact"))

    def set_outdoor_weather(self, weather):
        with self.changed:
            if weather != self.outdoor_weather:
                self.outdoor_weather = weather
                self.notify()

    def room_field(self, room, field):
        # Keep the existing primary-zone database keys and command tracking.
        return field if room is self.heating else f"heating:{room['id']}:{field}"

    def effective_property(self, room):
        """The attribute holding the target the valve regulates to."""
        return "occupied_heating_setpoint" if room.get("valve") == "shelly" else "current_heating_setpoint"

    def command_timeout(self, entity):
        """Seconds to wait for confirmation. A sleepy valve can need longer than the common default."""
        room = self.heating_by_id.get(entity, {})
        return room.get("command_timeout_seconds", self.config["command_timeout_seconds"])

    def request_sleepy_targets(self):
        """Ask for targets that would otherwise stay unconfirmed until an hourly report."""
        for room in self.heating_rooms:
            if room.get("valve") == "shelly":
                self.publish(room["topic"] + "/get", {self.setpoint_property(room): ""})

    def setpoint_property(self, room):
        if self.eurotronic_display_target:
            return self.effective_property(room)
        return room.get("setpoint_property", self.heating["setpoint_property"])

    def valve_diagnostics_topic(self, room):
        if self.eurotronic_display_target:
            return f"{self.config['zigbee_base_topic']}/valve-diagnostics/{room['id']}"
        return room.get("valve_diagnostics_topic")

    def heating_target_field(self, room):
        field = "targetC"
        if self.valve_diagnostics_topic(room):
            field = ("effectiveTargetC" if self.setpoint_property(room) == self.effective_property(room)
                     else "reportedCommandTargetC")
        return self.room_field(room, field)

    def heating_paused(self, room):
        mode, _, _ = self.observations.get(self.room_field(room, "mode"), (None, None, None))
        return self.setpoint_property(room) == self.effective_property(room) and mode == "off"

    def heating_mode(self, room, heating):
        """The system_mode that regulates or pauses this make of valve. Heat Cut sends the same ones."""
        if not heating:
            return "off"
        return "heat" if room.get("valve") == "shelly" else "auto"

    def resume_target(self, room):
        """The target a paused valve returns to, which a Eurotronic valve hides while paused."""
        target = self.observations.get(self.heating_target_field(room), (None,))[0]
        if target is None or target > PAUSED_TARGET_C:
            return target
        return self.observations.get(f"resume:{room['id']}", (None,))[0]

    def contact_snapshot(self, contact):
        closed = self.reading(f"contact:{contact}", math.inf)
        seen = closed["observedAt"]
        opened = self.observations.get(f"opened:{contact}", (None, None))[1]
        return {"name": contact, "closed": closed,
                "openedAt": opened if closed["value"] is False else None,
                "silent": seen is None or self.clock() - seen > CONTACT_GRACE_SECONDS}

    def window_open(self, room):
        return any(self.observations.get(f"contact:{contact}", (None,))[0] is False
                   for contact in self.aperture_rooms.get(room["id"], []))

    def heating_limits(self, room, dedicated):
        minimum = room.get("min_c", self.heating["min_c"])
        maximum = room.get("max_c", self.heating["max_c"])
        step = room.get("control_step_c", 0.5) if dedicated else self.heating["step_c"]
        return minimum, maximum, step

    def validate_heating_target(self, room, value, dedicated):
        minimum, maximum, step = self.heating_limits(room, dedicated)
        steps = (value - minimum) / step
        if not minimum <= value <= maximum or not math.isclose(steps, round(steps)):
            raise RequestError(400, "Setpoint outside supported limits or increment")

    def room_snapshot(self, room):
        ttl = room.get("fresh_seconds", self.heating["fresh_seconds"])
        diagnosed = self.valve_diagnostics_topic(room)
        sensed_field = "valveTemperatureC" if diagnosed else "thermostatC"
        return {
            "id": room["id"],
            "name": room.get("name", "Living room"),
            **{field: self.reading(self.room_field(room, field), ttl)
               for field in ("temperatureC", "humidityPct", "valveDemandPct", "mode")},
            "targetC": self.reading(self.heating_target_field(room), ttl),
            "thermostatC": self.reading(self.room_field(room, sensed_field), ttl),
            **({"effectiveTargetC": self.reading(self.room_field(room, "effectiveTargetC"), ttl)}
               if diagnosed else {}),
            **({"radiatorC": self.reading(self.room_field(room, "radiatorC"), RADIATOR_FRESH_SECONDS)}
               if "radiator_topic" in room else {}),
        }

    def notify(self):
        self.revision += 1
        self.changed.notify_all()

    def broker_status(self, connected):
        with self.changed:
            if self.connected != connected:
                self.live.clear()
                self.connected = connected
                self.zigbee_healthy = None
                self.notify()

    def observe(self, topic, message, retained):
        routes = self.routes.get(topic)
        if topic in self.scalar_routes:
            message = {self.scalar_routes[topic]: message}
        if routes is None or not isinstance(message, dict):
            return
        with self.changed, self.db:
            if not self.connected:
                return
            if topic in self.valve_routes:
                key, fields = self.valve_routes[topic]
                self.observe_valve_attributes(key, fields, message, retained)
                return
            changed = False
            for field, key in routes:
                value = message.get(key)
                if key == "state" and value in ("ON", "OFF"):
                    value = value == "ON"
                elif key == "contact":
                    if retained or type(value) is not bool:
                        continue
                    last_seen = message.get("last_seen")
                    if last_seen is not None:
                        now = self.clock()
                        observed = device_report_time(last_seen, now)
                        if observed is None or now - observed > 2:
                            continue
                elif key == "system_mode" and isinstance(value, str) and value:
                    pass
                elif key == "relay_status" and value in ("on", "off", "overpower"):
                    pass
                elif key in ("state", "system_mode", "relay_status") or not number(value):
                    continue
                elif key == "humidity" and not 0 <= value <= 100:
                    continue
                else:
                    value = float(value)
                opening = (key == "contact" and value is False
                           and self.observations.get(field, (None,))[0] is True)
                observed = self.observe_field(field, value, message.get("last_seen"), retained)
                if opening and observed:
                    self.observe_field(field.replace("contact:", "opened:", 1), True,
                                       message.get("last_seen"), retained)
                changed |= observed
            if changed:
                self.notify()

    def observe_valve_attributes(self, key, fields, message, retained):
        value = message.get(key)
        millis = message.get("observedAtMs")
        minimum = 0 if key == "valuePct" else -50
        if (message.get("kind") not in ("attributeReport", "readResponse")
                or not number(value) or not minimum <= value <= 100
                or type(millis) is not int or not 0 < millis <= self.clock() * 1000):
            return
        changed = False
        for field in fields:
            changed |= self.observe_field(field, float(value), None, retained, exact_time=millis / 1000)
            room = self.heating_by_id.get(self.command_entities.get(field))
            if room is not None and value > PAUSED_TARGET_C:
                self.observe_field(f"resume:{room['id']}", float(value), None, retained, exact_time=millis / 1000)
        if changed:
            self.notify()

    def observe_field(self, field, value, last_seen, retained, *, exact_time=None):
        received = self.clock()
        stamp = exact_time if exact_time is not None else device_report_time(last_seen, received)
        source = "device" if stamp is not None else "server"
        observed = stamp if stamp is not None else (None if retained else received)
        previous = self.observations.get(field)
        if field in self.live and retained:
            return False
        if previous is not None:
            old_value, old_time, old_source = previous
            if old_time is not None and (observed is None or observed < old_time):
                return False
            if retained and observed == old_time and old_value == value and old_source == source:
                return False
        if not retained:
            self.live.add(field)
        if observed is not None:
            self.db.execute(
                "REPLACE INTO observations (field,value,observed,source) VALUES (?, ?, ?, ?)",
                (field, json.dumps(value), observed, source),
            )
        self.observations[field] = (value, observed, source if observed is not None else "unknown")
        if not retained and field in self.command_entities:
            self.expire()
            entity = self.command_entities[field]
            # Zigbee2MQTT can report last_seen at whole-second precision.
            self.db.execute(
                """UPDATE commands SET status='confirmed'
                   WHERE entity=? AND value=? AND status='pending' AND CAST(deadline-? AS INTEGER)<=?""",
                (entity, json.dumps(value), self.command_timeout(entity), observed),
            )
        return True

    def update_hue(self, lights):
        with self.changed:
            if lights is not None:
                previous = {item["id"]: item for item in self.hue["lights"]}
                for light in lights:
                    old = previous.get(light["id"], {})
                    for field in ("on", "brightness"):
                        reading = light.get(field)
                        prior = old.get(field, {})
                        if reading and not reading["fresh"] and reading["value"] == prior.get("value"):
                            reading["observedAt"] = prior["observedAt"]
            updated = {
                "configured": True,
                "reachable": lights is not None,
                "lights": lights if lights is not None else [
                    {key: ({**value, "fresh": False} if key in ("on", "brightness") else value)
                     for key, value in item.items()} for item in self.hue["lights"]
                ],
            }
            if updated != self.hue:
                self.hue = updated
                self.notify()

    def expire(self):
        expired = self.db.execute(
            "UPDATE commands SET status='timed_out' WHERE status='pending' AND deadline<=?",
            (self.clock(),))
        if expired.rowcount:
            self.notify()

    def reading(self, field, ttl):
        value, observed, source = self.observations.get(field, (None, None, "unknown"))
        age = self.clock() - observed if observed is not None else -1
        fresh = self.connected and field in self.live and 0 <= age < ttl
        return {"value": value, "observedAt": observed, "timestampSource": source, "fresh": fresh}

    def report_zigbee_health(self, healthy):
        with self.changed:
            if self.connected and self.zigbee_healthy != healthy:
                self.zigbee_healthy = healthy
                self.notify()

    def broker_connected(self):
        with self.changed:
            return self.connected

    def socket_snapshot(self, meter, active):
        entity = meter["id"]
        on = self.reading("on" if entity == self.light["id"] else entity, 900)
        relay = self.reading(f"relay:{entity}", 900)
        controllable = meter.get("controllable") is True and bool(meter.get("topic"))
        if not controllable and meter.get("always_on") is True:
            on = {"value": True, "observedAt": None, "timestampSource": "configuration", "fresh": False}
        return {
            "id": entity, "name": meter["name"], "room": meter["room"],
            "powerW": self.reading(f"power:{entity}", 900),
            "on": on, "relayStatus": relay,
            "configured": "topic" in meter or "relay_topic" in meter,
            "controllable": controllable,
            "writable": (controllable and self.config.get("allow_lighting_writes") is True
                         and on["fresh"] and entity not in active
                         and relay["value"] != "overpower"),
        }

    def snapshot(self, principal=None):
        with self.changed, self.db:
            self.expire()
            light = self.reading("on", self.light["fresh_seconds"])
            active = {row["entity"] for row in self.db.execute(
                "SELECT entity FROM commands WHERE status='pending'")}
            heating_enabled = bool(self.config.get("allow_heating_writes")) and self.connected
            heating_rooms = []
            for room in self.heating_rooms:
                minimum, maximum, step = self.heating_limits(room, dedicated=True)
                heating_rooms.append({
                    **self.room_snapshot(room),
                    "valve": room.get("valve", "eurotronic"),
                    "paused": self.heating_paused(room),
                    "resumeTargetC": self.resume_target(room),
                    "control": {"minC": minimum, "maxC": maximum, "stepC": step,
                                "presets": room.get("presets", []),
                                "writable": heating_enabled and room["id"] not in active},
                })
            primary = heating_rooms[0]
            latest = {}
            for entity in (self.light, self.heating):
                row = self.db.execute(
                    """SELECT id, status FROM commands WHERE principal=? AND entity=?
                       ORDER BY rowid DESC LIMIT 1""", (principal, entity["id"])).fetchone()
                if row:
                    latest[entity["id"]] = {"requestId": row["id"], "status": row["status"]}
            writes = self.config["allow_writes"]
            result = {
                "revision": self.revision,
                "brokerConnected": self.connected,
                "zigbee2mqttHealthy": self.zigbee_healthy,
                "light": {
                    "id": self.light["id"], "on": light, "command": latest.get(self.light["id"]),
                    "writable": writes and light["fresh"] and self.light["id"] not in active
                },
                "outlets": [
                    {"id": self.light["id"], "name": self.light.get("name", "Poster Light"), "on": light},
                    *[{"id": item["id"], "name": item["name"],
                       "on": self.reading(item["id"], item["fresh_seconds"]),
                       **({"powerW": self.reading(f"power:{item['id']}", item["fresh_seconds"])}
                          if item.get("metered") else {})} for item in self.outlets],
                ],
                "socketMeters": [self.socket_snapshot(meter, active) for meter in self.socket_monitors],
                "hue": self.hue,
                "heatingRooms": heating_rooms,
                "roomClimate": [
                    {field: room[field] for field in ("id", "name", "temperatureC", "humidityPct")}
                    for room in heating_rooms
                ] + [
                    {"id": room["id"], "name": room["name"],
                     **{field: self.reading(f"climate:{room['id']}:{field}", room["fresh_seconds"])
                        for field in ("temperatureC", "humidityPct")}}
                    for room in self.climate_rooms
                ],
                "roomApertures": [
                    {"id": room, "contacts": [self.contact_snapshot(contact) for contact in contacts]}
                    for room, contacts in self.aperture_rooms.items()
                ],
                "outdoorWeather": self.outdoor_weather,
                "heatingAway": {"targetC": self.config.get("heating_away_c"), "writable": heating_enabled},
                "heating": {
                    **primary,
                    "command": latest.get(self.heating["id"]),
                    "minC": self.heating["min_c"], "maxC": self.heating["max_c"],
                    "stepC": self.heating["step_c"],
                    "writable": (writes and primary["targetC"]["fresh"] and primary["temperatureC"]["fresh"]
                                 and self.heating["id"] not in active)
                }
            }

            if self.lighting is not None:
                result["lightingRooms"] = self.lighting.room_snapshot(result)
            return result

    def command(self, principal, request_id):
        with self.changed, self.db:
            self.expire()
            row = self.db.execute(
                "SELECT * FROM commands WHERE principal=? AND id=?",
                (principal, request_id)).fetchone()
            if row is None:
                raise RequestError(404, "Request ID not found")
            return {"requestId": row["id"], "entityId": row["entity"],
                    "value": json.loads(row["value"]), "status": row["status"]}

    def submit(self, principal, body, dedicated_heating=False):
        if not isinstance(body, dict):
            raise RequestError(400, "Expected a JSON object")
        try:
            request_id = str(UUID(body["requestId"]))
            entity_id = body["entityId"]
            value = body["value"]
        except (KeyError, TypeError, ValueError, AttributeError):
            raise RequestError(400, "Expected requestId UUID, entityId and value")
        if not isinstance(entity_id, str):
            raise RequestError(400, "Invalid entity ID")
        heating = (self.heating_by_id.get(entity_id) if dedicated_heating
                   else self.heating if entity_id == self.heating["id"] else None)
        if not dedicated_heating and entity_id == self.light["id"] and type(value) is bool:
            kind = "light"
            entity = self.light
            field = "on"
            payload = {"state": "ON" if value else "OFF"}
        elif heating is not None and number(value):
            kind = "heating"
            entity = heating
            field = "targetC"
            self.validate_heating_target(heating, value, dedicated_heating)
            value = float(value)
            payload = {self.setpoint_property(heating): value}
        else:
            raise RequestError(400, "Unknown entity or invalid value")
        # JSON numbers have the same semantics regardless of integer encoding.
        encoded = json.dumps(value)
        with self.changed:
            try:
                previous = self.command(principal, request_id)
            except RequestError as error:
                if error.status != 404:
                    raise
            else:
                if previous["entityId"] != entity_id or previous["value"] != value:
                    raise RequestError(409, "Request ID was used for a different command")
                return previous
            if dedicated_heating:
                self.expire()
                reading = self.room_snapshot(entity)[field]
                active = self.db.execute(
                    "SELECT 1 FROM commands WHERE entity=? AND status='pending'", (entity_id,),
                ).fetchone()
                writable = self.config.get("allow_heating_writes") and reading["fresh"] and not active
            else:
                snapshot = self.snapshot()[kind]
                reading = snapshot[field]
                writable = snapshot["writable"]
            if not writable:
                raise RequestError(409, "Control is unavailable or has a pending command")
            status = "confirmed" if reading["value"] == value else "pending"
            with self.db:
                self.db.execute("INSERT INTO commands VALUES (?, ?, ?, ?, ?, ?)",
                                (principal, request_id, entity_id, encoded, status,
                                 self.clock() + self.command_timeout(entity_id)))
            if status == "pending" and not self.publish(entity["topic"] + "/set", payload):
                with self.db:
                    self.db.execute("UPDATE commands SET status='unresolved' WHERE principal=? AND id=?",
                                    (principal, request_id))
            self.notify()
            return self.command(principal, request_id)
