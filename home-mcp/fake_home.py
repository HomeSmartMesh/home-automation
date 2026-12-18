"""A small simulated Home API. Run it directly to try Home MCP without touching the home."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def reading(value, seen=10, fresh=True):
    return {"value": value, "observedAt": None if value is None else time.time() - seen,
            "timestampSource": "device", "fresh": fresh and value is not None}


def lamp(entity, name, level, dimmable=True, available=True):
    return {"id": entity, "name": name, "on": reading(level > 0), "available": available, "dimmable": dimmable,
            "brightness": reading(level or 50) if dimmable else None, "writable": available}


def heater(entity, name, target, demand, presets, paused=False):
    return {"id": entity, "name": name, "temperatureC": reading(20.04), "humidityPct": reading(55.3),
            "valveDemandPct": reading(demand), "targetC": reading(5 if paused else target),
            "resumeTargetC": target, "paused": paused,
            "control": {"minC": 5, "maxC": 27, "stepC": 0.5, "writable": True,
                        "presets": [{"name": item, "targetC": value} for item, value in presets.items()]}}


def meter(entity, name, room, watts, on=True):
    return {"id": entity, "name": name, "room": room, "powerW": reading(watts), "on": reading(on)}


def contact(name, closed, seen=60, silent=False):
    return {"name": name, "closed": reading(closed, seen), "silent": silent,
            "openedAt": time.time() - seen if closed is False else None}


def example():
    heating = [
        heater("livingroom", "Living room", 21.0, 0, {"Unoccupied": 16, "Cosy": 19, "Warm": 21}),
        heater("kitchen", "Kitchen", 20.0, 0, {"Unoccupied": 16, "Warm": 20}, paused=True),
        heater("bathroom", "Bathroom", 19.5, None, {}),
        heater("office", "Office", 18.0, 14, {"Cold": 16, "Cosy": 20, "Warm": 22}),
    ]
    return {
        "brokerConnected": True, "zigbee2mqttHealthy": True, "hue": {"configured": True, "reachable": True},
        "heatingRooms": heating,
        "roomClimate": [{field: room[field] for field in ("id", "name", "temperatureC", "humidityPct")}
                        for room in heating]
        + [{"id": "balcony", "name": "Balcony", "temperatureC": reading(4.2, 10800, False),
            "humidityPct": reading(None)}],
        "roomApertures": [
            {"id": "kitchen", "contacts": [contact("kitchen window", False, 2400)]},
            {"id": "office", "contacts": [contact("office window left", True, 14400, silent=True)]}],
        "outdoorWeather": {"temperatureC": 0.7, "weatherCode": 45, "daylight": False, "observedAt": time.time()},
        "heatingAway": {"targetC": 12, "writable": True},
        "lightingRooms": [
            {"id": "livingroom", "name": "Living room", "controllable": True,
             "lights": [lamp("hue:31", "LivingTop1", 50), lamp("hue:28", "malms 1", 0), lamp("hue:30", "malms 2", 0)],
             "groups": [{"id": "livingroom-malms", "name": "Malms", "lightIds": ["hue:28", "hue:30"]}]},
            {"id": "office", "name": "Office", "controllable": True, "groups": [],
             "lights": [lamp("hue:27", "office main", 80), lamp("hue:44", "Office desk", 0, available=False),
                        lamp("office-lifx", "LIFX lamp", 1, dimmable=False)]},
            {"id": "kitchen", "name": "Kitchen", "controllable": True, "groups": [],
             "lights": [lamp("hue:20", "Kitchen", 0)]},
            {"id": "corridor", "name": "Corridor", "controllable": False, "groups": [],
             "lights": [lamp("hue:26", "corridor", 60)]},
        ],
        "socketMeters": [meter("dryer", "Dryer", "Bathroom", 486.4), meter("pc", "PC", "Office", 94.0),
                         meter("office-lifx", "LIFX lamp", "Office", 25.0),
                         meter("sonos-rear", "Sonos Rear", "Living room", 0.0, on=False)],
    }


class FakeHome:
    def __init__(self, port=0):
        self.state = example()
        self.commands = []
        self.busy = 0            # answer this many commands with "in progress"
        self.delay = 0           # seconds before a command is answered
        self.unconfirmed = set()  # device IDs that accept a command and stay silent
        home = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except OSError:
                    pass

            def do_GET(self):
                self.answer(200, home.state)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if home.busy:
                    home.busy -= 1
                    return self.answer(409, {"error": "Another command is in progress"})
                route = self.path.removeprefix("/api/home/v1")
                home.commands.append((route, body))
                time.sleep(home.delay)
                results = home.light(body) if route == "/lighting/commands" else home.heat(body)
                self.answer(200, {"results": [{"id": entity, "status": status} for entity, status in results]})

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def start(self):
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        return self

    def light(self, body):
        for room in self.state["lightingRooms"]:
            group = next((item["lightIds"] for item in room["groups"] if item["id"] == body["id"]), [])
            for light in room["lights"]:
                wanted = (body["scope"] == "all" or body["id"] in (room["id"], light["id"]) or light["id"] in group)
                if not (wanted and room["controllable"] and (body["field"] == "on" or light["dimmable"])):
                    continue
                if not light["available"]:
                    yield light["id"], "unavailable"
                elif light["id"] in self.unconfirmed:
                    yield light["id"], "unconfirmed"
                else:
                    light["on"] = reading(bool(body["value"]))
                    if body["field"] == "brightness":
                        light["brightness"] = reading(body["value"])
                    yield light["id"], "confirmed"

    def heat(self, body):
        for room in self.state["heatingRooms"]:
            if body["scope"] == "away" or body["id"] == room["id"]:
                if room["id"] in self.unconfirmed:
                    yield room["id"], "timed_out"
                    continue
                value = body.get("valueC", self.state["heatingAway"]["targetC"])
                room["resumeTargetC"] = value
                if not room["paused"]:
                    room["targetC"] = reading(value)
                yield room["id"], "confirmed"


if __name__ == "__main__":
    fake = FakeHome(8077)
    print("Simulated Home API on", fake.url)
    fake.server.serve_forever()
