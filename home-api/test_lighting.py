import json
import tempfile
import unittest
from pathlib import Path

from hue_read import parse_lights
from lighting import Lighting
from state import HomeState, RequestError


class FixtureHue:
    def __init__(self, state):
        self.state = state
        self.calls = []
        self.lights = {
            "18": {"name": "Bed Malm", "state": {"on": True, "bri": 127, "reachable": True}},
            "20": {"name": "Kitchen", "state": {"on": True, "bri": 127, "reachable": False}},
        }

    def refresh(self):
        self.state.update_hue(parse_lights(self.lights, self.state.clock()))

    def set_light(self, entity, field, value):
        self.calls.append((entity, field, value))
        target = self.lights[entity]["state"]
        if field == "on":
            target["on"] = value
        else:
            target.update(on=True, bri=round(value * 254 / 100))
        return True


class LightingTest(unittest.TestCase):
    def setUp(self):
        config = json.loads(Path(__file__).with_name("config.silent.json").read_text())
        config.update(allow_writes=False, allow_lighting_writes=True)
        self.published = []
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = HomeState(config, Path(directory.name) / "state.db", self.publish)
        self.addCleanup(self.state.db.close)
        self.hue = FixtureHue(self.state)
        self.state.lighting = Lighting(self.state, self.hue)
        self.state.broker_status(True)
        self.state.observe("lzig/poster socket", {"state": "ON"}, False)
        self.state.observe("lzig/pc socket", {"state": "ON", "power": 37.4}, False)
        self.hue.refresh()

    def publish(self, topic, payload):
        self.published.append((topic, payload))
        self.state.observe(topic.removesuffix("/set"), payload, False)
        return True

    def command(self, scope, entity, field, value):
        return {
            result["id"]: result["status"] for result in self.state.lighting.submit(
                {"scope": scope, "id": entity, "field": field, "value": value})["results"]
        }

    def test_room_brightness_uses_only_hue_and_power_is_in_watts(self):
        self.assertEqual(self.command("room", "bedroom", "brightness", 74), {"hue:18": "confirmed"})
        self.assertEqual(self.hue.calls, [("18", "brightness", 74)])
        self.assertEqual(self.published, [])
        snapshot = self.state.snapshot()
        bedroom = next(room for room in snapshot["lightingRooms"] if room["id"] == "bedroom")
        self.assertEqual(bedroom["lights"][0]["brightness"]["value"], 74)
        pc = next(outlet for outlet in snapshot["outlets"] if outlet["id"] == "pc")
        self.assertEqual(pc["powerW"]["value"], 37.4)

    def test_all_off_only_targets_lighting_and_reports_unavailable_lights(self):
        results = self.command("all", "", "on", False)
        self.assertEqual(results["poster"], "confirmed")
        self.assertEqual(results["hue:18"], "confirmed")
        self.assertEqual(results["hue:20"], "unavailable")
        self.assertNotIn("pc", results)
        self.assertNotIn("sonos-front", results)
        self.assertTrue(all(topic in ("lzig/poster socket/set", "lzig/lifx socket/set")
                            for topic, _ in self.published))
        self.assertFalse(self.state.snapshot()["heating"]["writable"])

    def test_write_gate_and_invalid_scope_send_nothing(self):
        for request in [("all", "", "on", True), ("light", "pc", "on", False)]:
            with self.assertRaises(RequestError):
                self.command(*request)
        self.state.lighting.writes = False
        with self.assertRaises(RequestError):
            self.command("room", "bedroom", "on", False)
        self.assertEqual(self.published, [])
        self.assertEqual(self.hue.calls, [])
