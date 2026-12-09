import json
import math
import sqlite3
import threading
import time
from datetime import datetime
from uuid import UUID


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
        self.heating_rooms = [self.heating, *config.get("heating_rooms", [])]
        self.heating_by_id = {room["id"]: room for room in self.heating_rooms}
        self.command_entities = {"on": self.light["id"], **{
            self.room_field(room, "targetC"): room["id"] for room in self.heating_rooms
        }}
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
        for room in self.heating_rooms:
            self.routes.setdefault(room["topic"], []).extend([
                (self.room_field(room, "targetC"), self.setpoint_property(room)),
                (self.room_field(room, "thermostatC"), "local_temperature"),
                (self.room_field(room, "mode"), "system_mode"),
            ])
            self.routes.setdefault(room["ambient_topic"], []).append(
                (self.room_field(room, "temperatureC"), "temperature"),
            )

    def room_field(self, room, field):
        # Keep the existing primary-zone database keys and command tracking.
        return field if room is self.heating else f"heating:{room['id']}:{field}"

    def setpoint_property(self, room):
        return room.get("setpoint_property", self.heating["setpoint_property"])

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
        return {
            "id": room["id"],
            "name": room.get("name", "Living room"),
            **{field: self.reading(self.room_field(room, field), ttl)
               for field in ("temperatureC", "targetC", "thermostatC", "mode")},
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
            changed = False
            for field, key in routes:
                value = message.get(key)
                if key == "state" and value in ("ON", "OFF"):
                    value = value == "ON"
                elif key == "system_mode" and isinstance(value, str) and value:
                    pass
                elif key == "relay_status" and value in ("on", "off", "overpower"):
                    pass
                elif key in ("state", "system_mode", "relay_status") or not number(value):
                    continue
                else:
                    value = float(value)
                changed |= self.observe_field(field, value, message.get("last_seen"), retained)
            if changed:
                self.notify()

    def observe_field(self, field, value, last_seen, retained):
        received = self.clock()
        stamp = device_report_time(last_seen, received)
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
                (entity, json.dumps(value), self.config["command_timeout_seconds"], observed),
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
                "socketMeters": [{
                    "id": meter["id"], "name": meter["name"], "room": meter["room"],
                    "powerW": self.reading(f"power:{meter['id']}", 900),
                    "on": self.reading("on" if meter["id"] == self.light["id"] else meter["id"], 900),
                    "relayStatus": self.reading(f"relay:{meter['id']}", 900),
                    "configured": "topic" in meter or "relay_topic" in meter,
                } for meter in self.socket_monitors],
                "hue": self.hue,
                "heatingRooms": heating_rooms,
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
                                 self.clock() + self.config["command_timeout_seconds"]))
            if status == "pending" and not self.publish(entity["topic"] + "/set", payload):
                with self.db:
                    self.db.execute("UPDATE commands SET status='unresolved' WHERE principal=? AND id=?",
                                    (principal, request_id))
            self.notify()
            return self.command(principal, request_id)
