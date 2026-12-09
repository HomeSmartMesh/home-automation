import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from hue_read import parse_lights
from state import HomeState, RequestError


class SharedStateTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.database = Path(self.directory.name) / "state.db"
        self.config = json.loads(Path(__file__).with_name("config.silent.json").read_text())
        self.config["allow_writes"] = True
        self.published = []
        self.now = 100.0
        self.state = self.start()

    def start(self):
        state = HomeState(self.config, self.database,
                          lambda topic, payload: not self.published.append((topic, payload)),
                          lambda: self.now)
        self.addCleanup(state.db.close)
        state.broker_status(True)
        return state

    def live(self):
        self.state.observe(self.config["light"]["topic"], {"state": "OFF"}, False)
        self.state.observe(self.config["heating"]["topic"], {"occupied_heating_setpoint": 20}, False)
        self.state.observe(self.config["heating"]["ambient_topic"], {"temperature": 18.5}, False)

    def test_retained_cannot_unlock_writes_or_confirm(self):
        self.state.observe(self.config["light"]["topic"], {"state": "OFF"}, True)
        self.assertFalse(self.state.snapshot()["light"]["writable"])
        self.live()
        command = {"requestId": str(uuid4()), "entityId": "poster", "value": True}
        self.assertEqual(self.state.submit("user", command)["status"], "pending")
        self.state.observe(self.config["light"]["topic"], {"state": "ON"}, True)
        self.assertEqual(self.state.command("user", command["requestId"])["status"], "pending")
        self.state.observe(self.config["light"]["topic"], {"state": "ON"}, False)
        self.assertEqual(self.state.command("user", command["requestId"])["status"], "confirmed")
        self.assertEqual(self.state.submit("user", command)["status"], "confirmed")
        self.assertEqual(len(self.published), 1)

    def test_heating_limits_and_integer_feedback(self):
        self.live()
        command = {"requestId": str(uuid4()), "entityId": "livingroom", "value": 21.5}
        with self.assertRaises(RequestError):
            self.state.submit("user", command)
        command["value"] = 21
        self.state.submit("user", command)
        self.assertEqual(self.published[-1][1], {"occupied_heating_setpoint": 21})
        self.state.observe(self.config["heating"]["topic"], {"occupied_heating_setpoint": 21}, False)
        self.assertEqual(self.state.command("user", command["requestId"])["status"], "confirmed")
        self.assertEqual(self.state.snapshot()["heating"]["temperatureC"]["value"], 18.5)

    def test_restart_recovers_values_without_replaying(self):
        self.live()
        command = {"requestId": str(uuid4()), "entityId": "poster", "value": True}
        self.state.submit("user", command)
        recovered = self.start()
        self.assertEqual(recovered.command("user", command["requestId"])["status"], "unresolved")
        self.assertEqual(recovered.snapshot()["light"]["on"],
                         {"value": False, "observedAt": 100, "timestampSource": "server", "fresh": False})
        self.assertEqual(len(self.published), 1)

    def test_device_timestamp_survives_retained_replay(self):
        heating = self.config["heating"]
        report = {"occupied_heating_setpoint": 20, "local_temperature": 18,
                  "system_mode": "auto", "last_seen": "1970-01-01T00:01:35Z"}
        self.state.observe(heating["topic"], report, True)
        snapshot = self.state.snapshot()["heating"]
        self.assertEqual(snapshot["targetC"],
                         {"value": 20, "observedAt": 95, "timestampSource": "device", "fresh": False})
        self.assertEqual(snapshot["thermostatC"]["value"], 18)
        self.assertEqual(snapshot["mode"]["value"], "auto")
        self.now += 3
        self.state.observe(heating["topic"], report, True)
        self.assertEqual(self.state.snapshot()["heating"]["targetC"], snapshot["targetC"])

    def test_hue_bridge_failure_keeps_previous_aged_values(self):
        lights = parse_lights({"1": {"name": "Hall", "state": {"on": True, "reachable": True}}}, 98)
        self.state.update_hue(lights)
        self.state.update_hue(None)
        hue = self.state.snapshot()["hue"]
        self.assertFalse(hue["reachable"])
        self.assertEqual(hue["lights"][0]["on"],
                         {"value": True, "observedAt": 98, "timestampSource": "bridge", "fresh": False})

    def test_additional_rooms_keep_their_own_readings(self):
        self.live()
        bedroom = self.config["heating_rooms"][0]
        self.state.observe(bedroom["topic"], {"occupied_heating_setpoint": 18,
                                             "local_temperature": 17, "system_mode": "auto"}, False)
        self.state.observe(bedroom["ambient_topic"], {"temperature": 16.5}, False)
        state = self.state.snapshot()
        rooms = {room["id"]: room for room in state["heatingRooms"]}
        self.assertEqual(len(rooms), 5)
        self.assertEqual(rooms["bedroom"]["temperatureC"]["value"], 16.5)
        self.assertEqual(rooms["bedroom"]["targetC"]["value"], 18)
        self.assertEqual(rooms["bedroom"]["thermostatC"]["value"], 17)
        self.assertEqual(rooms["livingroom"]["targetC"], state["heating"]["targetC"])
        self.assertIsNone(rooms["bathroom"]["temperatureC"]["value"])

    def test_expired_request_stays_timed_out_after_late_report(self):
        self.live()
        command = {"requestId": str(uuid4()), "entityId": "poster", "value": True}
        self.state.submit("user", command)
        self.now += self.config["command_timeout_seconds"]
        self.state.observe(self.config["light"]["topic"], {"state": "ON"}, False)
        self.assertEqual(self.state.command("user", command["requestId"])["status"], "timed_out")
        self.assertTrue(self.state.snapshot()["light"]["on"]["value"])
