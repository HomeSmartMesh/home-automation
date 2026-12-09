import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from heating_control import HeatingControl
from state import HomeState, RequestError


class HeatingControlTest(unittest.TestCase):
    def setUp(self):
        config = json.loads(Path(__file__).with_name("config.silent.json").read_text())
        config["allow_heating_writes"] = True
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.published = []
        self.responding = {room["topic"] for room in [config["heating"], *config["heating_rooms"]]}
        self.state = HomeState(config, Path(directory.name) / "state.db", self.publish)
        self.addCleanup(self.state.db.close)
        self.state.broker_status(True)
        self.control = HeatingControl(self.state)

    def publish(self, topic, payload):
        self.published.append((topic, payload))
        device, action = topic.rsplit("/", 1)
        if device in self.responding:
            if action == "get":
                self.state.observe(device, {"occupied_heating_setpoint": 19, "system_mode": "off"}, False)
            else:
                self.state.observe(device, payload, False)
        return True

    def test_room_refreshes_before_writing_and_keeps_window_mode(self):
        command = {"scope": "room", "requestId": str(uuid4()), "id": "bedroom", "valueC": 20.5}
        expected = {"results": [{"id": "bedroom", "status": "confirmed"}]}
        self.assertEqual(self.control.submit("test", command), expected)
        self.assertEqual(self.control.submit("test", command), expected)
        self.assertEqual(self.published, [
            ("lzig/bedroom heat/get", {"occupied_heating_setpoint": ""}),
            ("lzig/bedroom heat/set", {"occupied_heating_setpoint": 20.5}),
        ])
        room = self.state.room_snapshot(self.state.heating_by_id["bedroom"])
        self.assertEqual(room["mode"]["value"], "off")

    def test_away_uses_server_value_and_reports_an_unavailable_thermostat(self):
        self.responding.remove("lzig/bathroom heat")
        command = {"scope": "away", "requestId": str(uuid4()), "valueC": 26}
        with patch.object(self.state.changed, "wait_for", side_effect=lambda predicate, timeout: predicate()):
            result = self.control.submit("test", command)["results"]
        statuses = {item["id"]: item["status"] for item in result}
        self.assertEqual(statuses["bathroom"], "unavailable")
        self.assertEqual(sum(status == "confirmed" for status in statuses.values()), 4)
        writes = [(topic, payload) for topic, payload in self.published if topic.endswith("/set")]
        self.assertEqual(len(writes), 4)
        self.assertTrue(all(payload == {"occupied_heating_setpoint": 12} for _, payload in writes))

    def test_device_feedback_in_the_command_second_confirms_the_write(self):
        self.state.clock = lambda: 100.75
        self.state.observe("lzig/living heat", {"occupied_heating_setpoint": 19,
                                               "last_seen": "1970-01-01T00:01:39Z"}, False)
        self.state.publish = lambda topic, payload: True
        command = {"requestId": str(uuid4()), "entityId": "livingroom", "value": 20}
        receipt = self.state.submit("test", command, dedicated_heating=True)
        self.assertEqual(receipt["status"], "pending")
        # The previous device report fell in second 99, the new one in second 100.
        self.state.observe("lzig/living heat", {"occupied_heating_setpoint": 20,
                                               "last_seen": "1970-01-01T00:01:40Z"}, False)
        self.assertEqual(self.state.command("test", command["requestId"])["status"], "confirmed")

    def test_invalid_controls_do_not_contact_devices(self):
        command = {"scope": "room", "requestId": str(uuid4()), "id": "office", "valueC": 20.2}
        with self.assertRaises(RequestError):
            self.control.submit("test", command)
        self.assertEqual(self.published, [])
