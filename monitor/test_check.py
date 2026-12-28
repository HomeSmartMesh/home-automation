"""Offline tests of the checks. Run with: python3 -m unittest"""

import json
import unittest

import check

LIMITS = json.loads((check.ROOT / "config.json").read_text())["limits"]
NOW = 1_800_000_000


def device(name, age=0, alert=None):
    return {"id": name, "name": name, "lastSeenAt": NOW - age, "radiatorHealth": {"alert": alert}}


def home(devices=(), batteries=(), broker=True, bridge="online"):
    found, unknown = check.home(LIMITS, {"old valve": "no batteries"}, broker, {"bridge": bridge, "devices": devices},
                                {"devices": [{"id": n, "name": n, "percent": {"value": p}} for n, p in batteries]}, NOW)
    return {p["key"]: p["urgent"] for p in found}, unknown


class HomeTest(unittest.TestCase):
    def test_all_is_well(self):
        self.assertEqual(home([device("window", 3600)], [("window", 40), ("new", None)]), ({}, []))

    def test_one_silent_device_and_a_low_battery_are_not_urgent(self):
        self.assertEqual(home([device("window", 90000), device("old valve", 90000)], [("window", 5), ("old valve", 1)])[0],
                         {"device:window": False, "battery:window": False})

    def test_many_silent_devices_are_one_urgent_problem(self):
        self.assertEqual(home([device(str(n), 90000) for n in range(5)]), ({"devices": True}, ["device:"]))

    def test_hot_radiator_counts_even_for_an_expected_silent_valve(self):
        self.assertEqual(home([device("old valve", 0, {"kind": "rising"})])[0], {"radiator:old valve": True})

    def test_offline_hides_the_devices(self):
        self.assertEqual(home([device("window", 90000)], bridge="offline"), ({"zigbee": True}, ["devices", "device:", "radiator:"]))
        self.assertEqual(home([device("window", 90000)], broker=False)[0], {"mqtt": True})


    def test_a_new_battery_is_a_new_problem_once_it_reports(self):
        def key(observed, *changes):
            found, _ = check.home(LIMITS, {}, True, {"bridge": "online", "devices": []}, {"devices": [
                {"id": "x", "name": "x", "percent": {"value": 5, "observedAt": observed}, "changes": list(changes)}]}, NOW)
            return [p["key"] for p in found]
        old, new = ({"id": id, "status": "recorded", "effectiveAt": at} for id, at in (("old", NOW - 900), ("new", NOW - 100)))
        self.assertEqual(key(NOW - 500), ["battery:x"])
        self.assertEqual(key(NOW - 500, old), ["battery:x:old"])
        self.assertEqual(key(NOW - 500, new, old), [])
        self.assertEqual(key(NOW, {**new, "status": "candidate"}, old), ["battery:x:old"])
        self.assertEqual(key(NOW, new, old), ["battery:x:new"])


class ServicesTest(unittest.TestCase):
    def test_stopped_looping_and_not_answering(self):
        states = {unit: {"ActiveState": "active"} for unit in check.service_health.SERVICES}
        states["hue.service"] = {"ActiveState": "failed"}
        loops = {"heat_cut.service": [{"at": NOW - 60, "reason": "exit"}] * 3, "bathroom.service": [{"at": NOW - 7200, "reason": "exit"}] * 9}
        probes = [{"name": "InfluxDB", "ok": False, "status": 503, "error": None}, {"name": "Home API", "ok": True}]
        self.assertEqual([p["key"] for p in check.services(LIMITS, states, loops, probes, NOW)],
                         ["service:hue.service", "restarts:heat_cut.service", "answer:InfluxDB"])


if __name__ == "__main__":
    unittest.main()
