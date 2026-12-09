"""Read-only Hue Bridge adapter. The existing hue.service owns room commands."""

import json
import threading
import time
from pathlib import Path
from urllib.parse import quote
from urllib.request import ProxyHandler, build_opener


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
        lights.append({
            "id": light_id,
            "name": name,
            "on": {
                "value": state["on"],
                "observedAt": observed,
                "timestampSource": "bridge",
                "fresh": state.get("reachable") is True,
            },
        })
    return sorted(lights, key=lambda item: item["name"].casefold())


class HueReader:
    def __init__(self, bridge, pairing_file, update):
        self.bridge = bridge
        self.pairing_file = Path(pairing_file).expanduser()
        self.update = update
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.monitor, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.thread.join(timeout=5)

    def monitor(self):
        direct = build_opener(ProxyHandler({}))
        while not self.stop_event.is_set():
            try:
                pairing = json.loads(self.pairing_file.read_text())
                username = pairing[self.bridge]["username"]
                url = f"http://{self.bridge}/api/{quote(username, safe='')}/lights"
                with direct.open(url, timeout=4) as response:
                    lights = parse_lights(json.load(response), time.time())
                self.update(lights)
            except (OSError, KeyError, TypeError, ValueError):
                # The Hue credential appears in the upstream URL. Keep errors generic.
                self.update(None)
            self.stop_event.wait(20)
