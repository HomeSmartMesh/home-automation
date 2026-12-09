import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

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
                         {"value": False, "observedAt": 100, "fresh": False})
        self.assertEqual(len(self.published), 1)

    def test_expired_request_stays_timed_out_after_late_report(self):
        self.live()
        command = {"requestId": str(uuid4()), "entityId": "poster", "value": True}
        self.state.submit("user", command)
        self.now += self.config["command_timeout_seconds"]
        self.state.observe(self.config["light"]["topic"], {"state": "ON"}, False)
        self.assertEqual(self.state.command("user", command["requestId"])["status"], "timed_out")
        self.assertTrue(self.state.snapshot()["light"]["on"]["value"])
