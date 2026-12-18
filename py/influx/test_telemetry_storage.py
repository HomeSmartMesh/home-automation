import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from field_types import FieldTypes
from telemetry_storage import TelemetryStorage

import yaml

TYPES = yaml.safe_load((Path(__file__).parents[2] / "devices.yaml").read_text(encoding="utf-8"))["influx_fields"]

POLICY = {
    "sockets": {},
    "reconciliation": {"metering_models": [], "polling_models": []},
    "event_storage": {"heating_observations": {"fields": [
        "pi_heating_demand", "current_heating_setpoint", "occupied_heating_setpoint",
        "local_temperature", "window_override"]}},
}


class ValveHistoryTest(unittest.TestCase):
    def setUp(self):
        self.lines = []
        self.storage = TelemetryStorage(
            POLICY, lambda points: self.lines.extend(point.to_line_protocol() for point in points), lambda item: None,
            FieldTypes(TYPES))
        self.send("lzig/bridge/devices", [
            {"ieee_address": "0x1", "friendly_name": "living trv", "definition": {"model": "SBTR-001AEU"}},
            {"ieee_address": "0x2", "friendly_name": "office heat", "definition": {"model": "SPZB0001"}},
        ])

    def send(self, topic, body, retain=False):
        self.lines.clear()
        return self.storage.consume(SimpleNamespace(topic=topic, payload=json.dumps(body).encode(), retain=retain))

    def test_numbers_are_stored_as_floats(self):
        self.send("lzig/telemetry/observation", {
            "name": "living trv", "ieee": "0x1", "model": "SBTR-001AEU", "source": "attributeReport",
            "observedAtMs": int(time.time() * 1000),
            "fields": {"occupied_heating_setpoint": 21, "local_temperature": 20, "pi_heating_demand": 30,
                       "window_override": False}})
        self.assertEqual([line.split("source=attributeReport ")[1].split()[0] for line in self.lines], [
            "local_temperature=20,occupied_heating_setpoint=21,pi_heating_demand=30,window_override=false"])

    def test_values_without_a_matching_type_are_not_stored(self):
        types = FieldTypes(TYPES)
        with self.assertLogs("field_types", "ERROR") as logs:
            self.assertEqual(types.apply({"battery": "87", "power": "on", "contact": 1, "brand_new": 5,
                                          "voltage": float("nan"), "runin": True}), {"battery": 87.0, "runin": True})
        self.assertEqual(len(logs.output), 4)
        self.assertIs(type(types.convert("linkquality", 120)), float)

    def test_window_commands_are_recognised_for_both_makes(self):
        for name, resume in (("living trv", "heat"), ("office heat", "auto")):
            with self.subTest(name=name):
                self.send(f"lzig/{name}/set", {"system_mode": "off"})
                self.assertIn("requested_window_override=true", self.lines[0])
                self.send(f"lzig/{name}/set", {"system_mode": resume})
                self.assertIn("requested_window_override=false", self.lines[0])

    def test_cached_valve_state_is_not_stored(self):
        self.assertTrue(self.send("lzig/living trv", {"local_temperature": 20}))
        self.assertEqual(self.lines, [])


if __name__ == "__main__":
    unittest.main()
