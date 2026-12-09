"""Native Hue Bridge access using Silent's existing paired credential."""

import json
import threading
import time
from pathlib import Path
from urllib.parse import quote
from urllib.request import ProxyHandler, Request, build_opener


def percent(brightness):
    return max(1, round(brightness * 100 / 254))


def parse_lights(payload, observed):
    if not isinstance(payload, dict):
        raise ValueError("Unexpected Hue response")
    lights = []
    for light_id, item in payload.items():
        if not isinstance(item, dict):
            continue
        state = item.get("state")
        name = item.get("name")
        if not isinstance(state, dict) or not isinstance(name, str) or type(state.get("on")) is not bool:
            continue
        reachable = state.get("reachable") is True
        reading = {"observedAt": observed if reachable else None, "timestampSource": "bridge", "fresh": reachable}
        brightness = state.get("bri")
        dimmable = type(brightness) is int and 1 <= brightness <= 254
        lights.append({
            "id": light_id, "name": name, "on": {"value": state["on"], **reading}, "dimmable": dimmable,
            **({"brightness": {"value": percent(brightness), **reading}} if dimmable else {}),
        })
    return sorted(lights, key=lambda item: item["name"].casefold())


class HueReader:
    def __init__(self, bridge, pairing_file, update):
        self.bridge = bridge
        self.pairing_file = Path(pairing_file).expanduser()
        self.update = update
        self.poll_lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.monitor, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.thread.join(timeout=5)

    def request(self, path, body=None):
        pairing = json.loads(self.pairing_file.read_text())
        username = pairing[self.bridge]["username"]
        url = f"http://{self.bridge}/api/{quote(username, safe='')}/{path}"
        request = Request(url)
        if body is not None:
            request = Request(url, method="PUT", data=json.dumps(body).encode(),
                              headers={"Content-Type": "application/json"})
        with build_opener(ProxyHandler({})).open(request, timeout=3) as response:
            return json.load(response)

    def refresh(self):
        with self.poll_lock:
            try:
                self.update(parse_lights(self.request("lights"), time.time()))
            except (OSError, KeyError, TypeError, ValueError):
                # The credential appears in the upstream URL. Keep errors generic.
                self.update(None)

    def set_light(self, light_id, field, value):
        body = {"on": value, "transitiontime": 0} if field == "on" else {
            "on": True, "bri": max(1, round(value * 254 / 100)), "transitiontime": 0,
        }
        try:
            result = self.request(f"lights/{quote(light_id, safe='')}/state", body)
            return isinstance(result, list) and bool(result) and all(
                isinstance(item, dict) and "success" in item for item in result)
        except (OSError, KeyError, TypeError, ValueError):
            return False

    def monitor(self):
        while not self.stop_event.is_set():
            self.refresh()
            self.stop_event.wait(20)
