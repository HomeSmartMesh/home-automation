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
        self.rooms = {room["topic"]: room for room in [config["heating"], *config["heating_rooms"]]}
        self.responding = set(self.rooms)
        self.state = HomeState(config, Path(directory.name) / "state.db", self.publish)
        self.addCleanup(self.state.db.close)
        self.state.broker_status(True)
        self.control = HeatingControl(self.state)

    def publish(self, topic, payload):
        self.published.append((topic, payload))
        device, action = topic.rsplit("/", 1)
        if device in self.responding:
            attribute = self.state.setpoint_property(self.rooms[device])
            if action == "get":
                room = self.rooms[device]
                mode = "auto" if attribute == self.state.effective_property(room) else "off"
                payload = {attribute: 19, "system_mode": mode}
            self.state.observe(device, payload, False)
            if attribute not in payload:
                return True
            if base := self.state.valve_diagnostics_topic(self.rooms[device]):
                self.state.observe(f"{base}/{attribute}", {
                    "valueC": payload[attribute],
                    "observedAtMs": int(self.state.clock() * 1000),
                    "kind": "readResponse" if action == "get" else "attributeReport",
                }, False)
        return True

    def test_bedroom_refreshes_and_writes_the_display_target_without_changing_mode(self):
        command = {"scope": "room", "requestId": str(uuid4()), "id": "bedroom", "valueC": 20.5}
        expected = {"results": [{"id": "bedroom", "status": "confirmed"}]}
        self.assertEqual(self.control.submit("test", command), expected)
        self.assertEqual(self.control.submit("test", command), expected)
        self.assertEqual(self.published, [
            ("lzig/bedroom heat/get", {"current_heating_setpoint": ""}),
            ("lzig/bedroom heat/set", {"current_heating_setpoint": 20.5}),
        ])
        room = self.state.room_snapshot(self.state.heating_by_id["bedroom"])
        self.assertEqual(room["mode"]["value"], "auto")
        self.assertEqual(room["targetC"]["value"], 20.5)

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
        for topic, payload in writes:
            field = "occupied_heating_setpoint" if topic == "lzig/living trv/set" else "current_heating_setpoint"
            self.assertEqual(payload, {field: 12})

    def test_device_feedback_in_the_command_second_confirms_the_write(self):
        self.state.clock = lambda: 100.75
        topic = "lzig/valve-diagnostics/livingroom/occupied_heating_setpoint"
        self.state.observe(topic, {"valueC": 19, "observedAtMs": 99_500, "kind": "attributeReport"}, False)
        self.state.publish = lambda topic, payload: True
        command = {"requestId": str(uuid4()), "entityId": "livingroom", "value": 20}
        receipt = self.state.submit("test", command, dedicated_heating=True)
        self.assertEqual(receipt["status"], "pending")
        # The previous device report fell in second 99, the new one in second 100.
        self.state.clock = lambda: 100.9
        self.state.observe(topic, {"valueC": 20, "observedAtMs": 100_800, "kind": "attributeReport"}, False)
        self.assertEqual(self.state.command("test", command["requestId"])["status"], "confirmed")

    def mode(self, room, action):
        return self.control.submit("test", {"scope": "mode", "requestId": str(uuid4()), "id": room, "action": action})

    def test_resume_sends_the_mode_of_each_make_and_waits_for_the_valve(self):
        for room, mode in (("livingroom", "heat"), ("office", "auto")):
            topic = self.state.heating_by_id[room]["topic"]
            self.state.observe(topic, {"system_mode": "off"}, False)
            self.assertEqual(self.mode(room, "resume"), {"results": [{"id": room, "status": "confirmed"}]})
            self.assertEqual(self.published[-1], (topic + "/set", {"system_mode": mode}))
            self.assertFalse(self.state.heating_paused(self.state.heating_by_id[room]))

    def test_resume_is_unconfirmed_until_the_valve_reports_the_mode(self):
        self.state.publish = lambda topic, payload: True
        self.state.observe("lzig/living trv", {"system_mode": "off"}, False)
        with patch.object(self.state.changed, "wait_for", side_effect=lambda predicate, timeout: predicate()) as wait:
            self.assertEqual(self.mode("livingroom", "resume")["results"][0]["status"], "unconfirmed")
        self.assertEqual(wait.call_args.kwargs["timeout"], 30)

    def test_pause_only_ends_an_override_while_a_window_is_open(self):
        for invalid, status in ((("office", "pause"), 409), (("office", "off"), 400), (("attic", "resume"), 404)):
            with self.assertRaises(RequestError) as error:
                self.mode(*invalid)
            self.assertEqual(error.exception.status, status)
        self.assertEqual(self.published, [])
        self.state.observe("lzig/office window left", {"contact": False}, False)
        self.assertEqual(self.mode("office", "pause")["results"][0]["status"], "confirmed")
        self.assertEqual(self.published, [("lzig/office heat/set", {"system_mode": "off"})])

    def test_invalid_controls_do_not_contact_devices(self):
        command = {"scope": "room", "requestId": str(uuid4()), "id": "office", "valueC": 20.2}
        with self.assertRaises(RequestError):
            self.control.submit("test", command)
        self.assertEqual(self.published, [])
