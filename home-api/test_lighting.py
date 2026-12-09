import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock

from hue_read import parse_lights
from lighting import Lighting
from state import HomeState, RequestError
from zigbee_health import ZigbeeHealth


class FixtureHue:
    def __init__(self, state):
        self.state = state
        self.calls = []
        self.lights = {
            "18": {"name": "Bed Malm", "state": {"on": True, "bri": 127, "reachable": True}},
            "28": {"name": "malms 1", "state": {"on": True, "bri": 127, "reachable": True}},
            "31": {"name": "LivingTop1", "state": {"on": True, "bri": 127, "reachable": True}},
            "20": {"name": "Kitchen", "state": {"on": True, "bri": 127, "reachable": False}},
            "26": {"name": "corridor", "state": {"on": True, "bri": 127, "reachable": False}},
            "12": {"name": "Entrance White 1", "state": {"on": False, "bri": 127, "reachable": True}},
            "45": {"name": "Toilet1", "state": {"on": False, "bri": 1, "reachable": True}},
            "43": {"name": "Toilet", "state": {"on": True, "bri": 127, "reachable": False}},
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
        self.assertNotIn("hue:26", results)
        self.assertNotIn("pc", results)
        self.assertNotIn("sonos-front", results)
        self.assertTrue(all(topic in ("lzig/poster socket/set", "lzig/lifx socket/set")
                            for topic, _ in self.published))
        self.assertFalse(self.state.snapshot()["heating"]["writable"])

    def test_room_ignores_unreachable_cached_power_and_monitor_only_lights(self):
        rooms = {room["id"]: room for room in self.state.snapshot()["lightingRooms"]}
        self.assertFalse(rooms["hallway"]["on"])
        self.assertFalse(rooms["toilet"]["on"])
        self.assertIsNone(rooms["corridor"]["on"])
        self.assertFalse(rooms["corridor"]["controllable"])

    def test_hue_power_on_recovers_from_wall_switch_minimum_brightness(self):
        results = self.command("room", "toilet", "on", True)
        self.assertEqual(self.hue.calls, [("45", "brightness", 50)])
        self.assertEqual(results["hue:45"], "confirmed")
        self.assertEqual(results["hue:43"], "unavailable")

    def test_group_scope_controls_only_its_room_members(self):
        state = self.state.snapshot()
        living = next(room for room in state["lightingRooms"] if room["id"] == "livingroom")
        self.assertEqual([group["name"] for group in living["groups"]], ["Malms", "Living Top"])
        results = self.command("group", "livingroom-malms", "on", False)
        self.assertEqual(self.hue.calls, [("28", "on", False)])
        self.assertEqual(set(results), {"hue:28", "hue:30", "hue:29", "hue:37"})
        self.hue.calls.clear()
        self.command("group", "livingroom-top", "brightness", 60)
        self.assertEqual(self.hue.calls, [("31", "brightness", 60)])

    def test_write_gate_and_invalid_scope_send_nothing(self):
        for request in [("all", "", "on", True), ("light", "pc", "on", False)]:
            with self.assertRaises(RequestError):
                self.command(*request)
        self.state.lighting.writes = False
        with self.assertRaises(RequestError):
            self.command("room", "bedroom", "on", False)
        self.assertEqual(self.published, [])
        self.assertEqual(self.hue.calls, [])


class ZigbeeHealthTest(unittest.TestCase):
    def test_only_accepts_a_live_response_to_the_current_probe(self):
        state = Mock()
        state.broker_connected.return_value = True
        probe = ZigbeeHealth("lzig", state)
        done = threading.Event()
        state.report_zigbee_health.side_effect = lambda _: done.set()

        def publish(topic, data):
            self.assertEqual(topic, "lzig/bridge/request/health_check")
            healthy = {"status": "ok", "data": {"healthy": True}}
            probe.observe({**healthy, "transaction": "previous"}, retained=False)
            probe.observe({**healthy, **data}, retained=True)
            self.assertIsNone(probe.reply)
            probe.observe({**healthy, **data}, retained=False)
            return True

        state.publish.side_effect = publish
        probe.start()
        self.addCleanup(probe.stop)
        self.assertTrue(done.wait(2))
        state.report_zigbee_health.assert_called_once_with(True)
