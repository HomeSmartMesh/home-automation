import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from battery_monitor import BatteryMonitor, CONTACT_TTL
from state import HomeState


class BatteryMonitorTest(unittest.TestCase):
    def setUp(self):
        source = Path(__file__).parent
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = source / "battery-inventory.yaml"
        self.database = Path(directory.name) / "state.db"
        self.config = json.loads((source / "config.silent.json").read_text())
        self.now = 1800000000
        self.monitor = self.start()

    def start(self):
        state = HomeState(self.config, self.database, lambda *_: self.fail("Battery monitor published"), lambda: self.now)
        self.addCleanup(state.db.close)
        state.broker_status(True)
        return BatteryMonitor.load(state, self.path)

    def device(self, name, hue=None):
        return next(device for device in self.monitor.snapshot(hue)["devices"] if device["name"] == name)

    def test_inventory_and_zigbee_observation_persistence(self):
        self.assertNotIn("thread", {device["transport"] for device in self.monitor.devices})
        self.assertEqual(self.device("bathroom weather")["model"], "SNZB-02B")
        self.monitor.observe("lzig/kitchen weather", {"battery": 0, "voltage": 2830}, False)
        observed = self.now
        self.now += 60
        self.monitor.observe("lzig/kitchen weather", {"battery": 0, "voltage": 2830}, False)
        self.monitor = self.start()
        device = self.device("kitchen weather")
        self.assertEqual(device["percent"], {"value": 0, "observedAt": observed, "timestampSource": "zigbee-cache"})
        self.assertEqual(device["voltageV"]["value"], 2.83)
        self.assertEqual(device["lastSeenAt"], self.now)
        self.assertEqual((device["typeLabel"], device["cellCount"], device["cell"]), ("Weather sensor", 2, "AAA"))
        self.assertTrue(device["fresh"])
        self.now += CONTACT_TTL
        self.assertFalse(self.device("kitchen weather")["fresh"])

    def test_zigbee_retained_payload_does_not_set_contact(self):
        self.monitor.observe("lzig/kitchen weather", {"battery": 41}, True)
        self.assertIsNone(self.device("kitchen weather")["lastSeenAt"])

    def test_hue_match_survives_resource_renumbering_and_disconnection(self):
        accessory = {
            "uniqueid": "00:17:88:01:04:f7:d9:e8-02-fc00",
            "config": {"battery": 0, "reachable": True},
            "state": {"lastupdated": "2027-01-15T07:59:50"},
        }
        hue = SimpleNamespace(request=lambda _: {"700": accessory})
        device = self.device("Bathroom hue Switch", hue)
        self.assertTrue(device["fresh"])
        self.assertEqual(device["percent"]["value"], 0)
        self.assertEqual(device["percent"]["observedAt"], self.now)
        self.assertEqual(device["lastSeenAt"], self.now - 10)
        self.now += 31
        accessory["config"]["reachable"] = False
        device = self.device("Bathroom hue Switch", hue)
        self.assertFalse(device["fresh"])
        self.assertEqual(device["percent"]["value"], 0)
