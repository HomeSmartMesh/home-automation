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
        self.observe_valve("livingroom", "occupied_heating_setpoint", 20, int(self.now * 1000))
        self.state.observe(self.config["heating"]["ambient_topic"], {"temperature": 18.5}, False)

    def observe_valve(self, room, attribute, value, millis, retained=False):
        self.state.observe(f"lzig/valve-diagnostics/{room}/{attribute}", {
            "valueC": value, "observedAtMs": millis, "kind": "attributeReport",
        }, retained)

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
        self.assertEqual(self.published[-1], ("lzig/living trv/set", {"occupied_heating_setpoint": 21}))
        self.state.observe(self.config["heating"]["topic"], {"occupied_heating_setpoint": 21}, False)
        self.assertEqual(self.state.command("user", command["requestId"])["status"], "pending")
        self.observe_valve("livingroom", "occupied_heating_setpoint", 21, 100_000)
        self.assertEqual(self.state.command("user", command["requestId"])["status"], "confirmed")
        self.state.observe(self.config["heating"]["topic"], {"system_mode": "off"}, False)
        # An open window pauses the valve. Its target can still be changed.
        self.assertTrue(self.state.snapshot()["heatingRooms"][0]["paused"])
        self.assertTrue(self.state.snapshot()["heating"]["writable"])
        paused = {"requestId": str(uuid4()), "entityId": "livingroom", "value": 20}
        self.assertEqual(self.state.submit("user", paused)["status"], "pending")
        self.assertEqual(self.published[-1], ("lzig/living trv/set", {"occupied_heating_setpoint": 20}))
        self.assertEqual(self.state.snapshot()["heating"]["temperatureC"]["value"], 18.5)

    def test_shelly_target_is_requested_on_connect_and_has_its_own_timeout(self):
        self.state.request_sleepy_targets()
        self.assertEqual(self.published, [("lzig/living trv/get", {"occupied_heating_setpoint": ""})])
        self.assertEqual(self.state.command_timeout("livingroom"), 30)
        self.assertEqual(self.state.command_timeout("office"), self.config["command_timeout_seconds"])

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
        self.state.observe(heating["topic"], {"system_mode": "auto"}, True)
        self.observe_valve("livingroom", "occupied_heating_setpoint", 20, 95_000, retained=True)
        self.observe_valve("livingroom", "local_temperature", 18, 95_000, retained=True)
        snapshot = self.state.snapshot()["heating"]
        self.assertEqual(snapshot["targetC"],
                         {"value": 20, "observedAt": 95, "timestampSource": "device", "fresh": False})
        self.assertEqual(snapshot["thermostatC"]["value"], 18)
        self.assertEqual(snapshot["mode"]["value"], "auto")
        self.now += 3
        self.observe_valve("livingroom", "occupied_heating_setpoint", 20, 95_000, retained=True)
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
        self.state.observe(bedroom["topic"], {"occupied_heating_setpoint": 21,
                                             "local_temperature": 17, "system_mode": "auto"}, False)
        base = "lzig/valve-diagnostics/bedroom"
        self.assertIsNone(self.state.room_snapshot(bedroom)["targetC"]["value"])
        for attribute, value in (("current_heating_setpoint", 18), ("local_temperature", 17)):
            self.state.observe(f"{base}/{attribute}", {
                "valueC": value, "observedAtMs": 99_000, "kind": "attributeReport",
            }, False)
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

    def test_rooms_climate_observes_hallway_and_balcony_without_creating_thermostats(self):
        self.state.broker_status(True)
        self.state.observe("lzig/weather squared display", {"temperature": 19.4}, False)
        self.state.observe("lzig/balcony weather", {"humidity": 76}, False)
        self.state.observe("lzig/balcony weather", {"humidity": 120, "temperature": 7.2}, False)
        snapshot = self.state.snapshot()
        climates = {room["id"]: room for room in snapshot["roomClimate"]}
        self.assertEqual(climates["hallway"]["temperatureC"]["value"], 19.4)
        self.assertIsNone(climates["hallway"]["humidityPct"]["value"])
        self.assertEqual(climates["balcony"]["humidityPct"]["value"], 76)
        self.assertTrue(climates["balcony"]["temperatureC"]["fresh"])
        self.assertEqual(climates["livingroom"]["temperatureC"], snapshot["heating"]["temperatureC"])
        self.assertNotIn("hallway", {room["id"] for room in snapshot["heatingRooms"]})
        self.assertNotIn("balcony", self.state.heating_by_id)
        self.state.broker_status(False)
        balcony = next(room for room in self.state.snapshot()["roomClimate"] if room["id"] == "balcony")
        self.assertEqual(balcony["temperatureC"]["value"], 7.2)
        self.assertFalse(balcony["temperatureC"]["fresh"])

    def test_apertures_map_to_living_room_and_require_current_boolean_reports(self):
        self.state.broker_status(True)
        def rooms():
            return {room["id"]: {contact["name"]: contact["closed"] for contact in room["contacts"]}
                    for room in self.state.snapshot()["roomApertures"]}

        self.assertEqual(set(rooms()), {"livingroom", "office", "bedroom", "kitchen"})
        self.state.observe("lzig/balcony door", {"contact": False}, True)
        self.state.observe("lzig/balcony window left", {"contact": 0}, False)
        self.state.observe("lzig/balcony window right", {"contact": True, "last_seen": "1970-01-01T00:01:00Z"}, False)
        self.assertTrue(all(reading["value"] is None for reading in rooms()["livingroom"].values()))
        self.state.observe("lzig/balcony door", {"contact": False}, False)
        self.state.observe("lzig/balcony window left", {"contact": True}, False)
        self.state.observe("lzig/entrance door", {"contact": False}, False)
        self.assertEqual(rooms()["livingroom"]["balcony window left"]["value"], True)
        self.assertEqual(rooms()["livingroom"]["balcony door"]["value"], False)
        self.assertTrue(rooms()["livingroom"]["balcony door"]["fresh"])
        self.assertFalse(rooms()["livingroom"]["balcony window right"]["fresh"])
        self.state.broker_status(False)
        self.assertFalse(rooms()["livingroom"]["balcony door"]["fresh"])

    def test_humidity_uses_only_the_ambient_topic_and_tracks_its_own_observation(self):
        heating = self.config["heating"]
        topic = heating["ambient_topic"]
        self.assertIsNone(self.state.snapshot()["heatingRooms"][0]["humidityPct"]["value"])
        self.state.observe(heating["topic"], {"humidity": 99}, False)
        self.state.observe("lzig/living heater weather", {"humidity": 99}, False)
        self.state.observe("lzig/balcony window left", {"humidity": 99}, False)
        self.assertIsNone(self.state.snapshot()["heatingRooms"][0]["humidityPct"]["value"])

        self.state.observe(topic, {"humidity": 0}, False)
        room = self.state.snapshot()["heatingRooms"][0]
        self.assertEqual(room["humidityPct"],
                         {"value": 0, "observedAt": 100, "timestampSource": "server", "fresh": True})
        self.assertIsNone(room["temperatureC"]["value"])
        self.now += 3
        self.state.observe(topic, {"temperature": 18.5}, False)
        for invalid in (-1, 101, "40", True, None, float("nan")):
            self.state.observe(topic, {"humidity": invalid}, False)
        self.assertEqual(self.state.snapshot()["heatingRooms"][0]["humidityPct"], room["humidityPct"])
        self.state.observe(topic, {"humidity": 100}, False)
        self.state.observe(topic, {"humidity": 55}, True)
        self.assertEqual(self.state.snapshot()["heatingRooms"][0]["humidityPct"]["value"], 100)
        recovered = self.start().snapshot()["heatingRooms"][0]["humidityPct"]
        self.assertEqual(recovered,
                         {"value": 100, "observedAt": 103, "timestampSource": "server", "fresh": False})

    def test_radiator_temperature_is_separate_and_only_on_rooms_with_a_sensor(self):
        self.state.observe("lzig/living heater weather", {"temperature": 46.5}, False)
        self.state.observe("lzig/bedroom heater weather", {"temperature": 21.3}, False)
        rooms = {room["id"]: room for room in self.state.snapshot()["heatingRooms"]}
        self.assertEqual(rooms["livingroom"]["radiatorC"],
                         {"value": 46.5, "observedAt": 100, "timestampSource": "server", "fresh": True})
        self.assertIsNone(rooms["livingroom"]["temperatureC"]["value"])
        self.assertEqual(rooms["bedroom"]["radiatorC"]["value"], 21.3)
        self.assertIsNone(rooms["office"]["radiatorC"]["value"])
        self.assertNotIn("radiatorC", rooms["kitchen"])
        self.assertNotIn("radiatorC", rooms["bathroom"])
        self.now += 35 * 60
        self.assertFalse(self.state.snapshot()["heatingRooms"][0]["radiatorC"]["fresh"])

    def test_bathroom_humidity_uses_the_configured_thread_topic(self):
        bathroom = next(room for room in self.config["heating_rooms"] if room["id"] == "bathroom")
        self.state.observe(bathroom["ambient_topic"], {"humidity": 54.2}, True)
        rooms = {room["id"]: room for room in self.state.snapshot()["heatingRooms"]}
        self.assertEqual(rooms["bathroom"]["humidityPct"]["value"], 54.2)
        self.assertFalse(rooms["bathroom"]["humidityPct"]["fresh"])
        self.assertIsNone(rooms["livingroom"]["humidityPct"]["value"])

    def test_all_rooms_ignore_legacy_targets_and_use_their_own_display_target(self):
        policy = self.config.pop("heating_target_source")
        self.config["heating"]["setpoint_property"] = "occupied_heating_setpoint"
        legacy = self.start()
        for room in legacy.heating_rooms:
            legacy.observe(room["topic"], {"occupied_heating_setpoint": 25}, False)
            self.assertEqual(legacy.room_snapshot(room)["targetC"]["value"], 25)
        del self.config["heating"]["setpoint_property"]
        self.config["heating_target_source"] = policy
        self.state = self.start()
        for number, room in enumerate(self.state.heating_rooms, start=16):
            with self.subTest(room=room["id"]):
                self.state.observe(room["topic"], {"occupied_heating_setpoint": 25}, False)
                self.assertIsNone(self.state.room_snapshot(room)["targetC"]["value"])
                self.observe_valve(room["id"], self.state.effective_property(room), number, 99_000)
                snapshot = self.state.room_snapshot(room)
                self.assertEqual(snapshot["targetC"], snapshot["effectiveTargetC"])
                self.assertEqual(snapshot["targetC"]["value"], number)
        self.assertEqual([r["targetC"]["value"] for r in self.state.snapshot()["heatingRooms"]],
                         list(range(16, 21)))

    def test_office_reads_and_writes_the_current_target(self):
        office = next(room for room in self.config["heating_rooms"] if room["id"] == "office")
        base = "lzig/valve-diagnostics/office"
        self.state.observe(office["topic"], {
            "occupied_heating_setpoint": 18, "local_temperature": 20,
        }, False)
        self.assertIsNone(self.state.room_snapshot(office)["targetC"]["value"])
        self.assertIsNone(self.state.room_snapshot(office)["thermostatC"]["value"])

        def observe(attribute, value, millis, retained=False):
            self.state.observe(f"{base}/{attribute}", {
                "valueC": value, "observedAtMs": millis, "kind": "readResponse",
            }, retained)

        observe("occupied_heating_setpoint", 16, 95_000)
        observe("current_heating_setpoint", 22, 96_000, retained=True)
        observe("local_temperature", 21.75, 99_000)
        observe("current_heating_setpoint", 27, 105_000)
        state = self.state.room_snapshot(office)
        self.assertEqual((state["targetC"]["value"], state["targetC"]["observedAt"]), (22, 96))
        self.assertEqual((state["effectiveTargetC"]["value"], state["effectiveTargetC"]["observedAt"]), (22, 96))
        self.assertFalse(state["effectiveTargetC"]["fresh"])
        self.assertEqual(state["thermostatC"]["observedAt"], 99)

        self.config["allow_heating_writes"] = True
        observe("current_heating_setpoint", 22, 99_500)
        command = {"requestId": str(uuid4()), "entityId": "office", "value": 20}
        self.assertEqual(self.state.submit("user", command, dedicated_heating=True)["status"], "pending")
        self.assertEqual(self.published[-1], (office["topic"] + "/set", {"current_heating_setpoint": 20}))
        observe("occupied_heating_setpoint", 20, 100_000)
        self.assertEqual(self.state.command("user", command["requestId"])["status"], "pending")
        observe("current_heating_setpoint", 20, 100_000)
        self.assertEqual(self.state.command("user", command["requestId"])["status"], "confirmed")
        self.state.observe(office["topic"], {"system_mode": "off"}, False)
        command = {"requestId": str(uuid4()), "entityId": "office", "value": 21}
        self.assertEqual(self.state.submit("user", command, dedicated_heating=True)["status"], "pending")
        self.assertEqual(self.published[-1], (office["topic"] + "/set", {"current_heating_setpoint": 21}))

    def test_a_paused_eurotronic_valve_shows_the_target_it_will_resume_at(self):
        def office():
            return next(room for room in self.state.snapshot()["heatingRooms"] if room["id"] == "office")

        self.observe_valve("office", "current_heating_setpoint", 18, 99_000)
        self.assertFalse(office()["paused"])
        self.state.observe("lzig/office heat", {"system_mode": "off"}, False)
        self.observe_valve("office", "current_heating_setpoint", 5, 99_500)
        self.assertEqual((office()["paused"], office()["targetC"]["value"], office()["resumeTargetC"]), (True, 5, 18))
        self.observe_valve("office", "current_heating_setpoint", 17, 100_000)
        self.assertEqual(office()["resumeTargetC"], 17)
        self.state = self.start()
        self.observe_valve("office", "current_heating_setpoint", 5, 100_000)
        self.assertEqual(office()["resumeTargetC"], 17)

    def test_contacts_report_when_they_opened_and_whether_they_went_silent(self):
        def door():
            rooms = {room["id"]: room["contacts"] for room in self.state.snapshot()["roomApertures"]}
            return next(contact for contact in rooms["livingroom"] if contact["name"] == "balcony door")

        self.assertEqual((door()["openedAt"], door()["silent"]), (None, True))
        self.state.observe("lzig/balcony door", {"contact": False}, False)
        self.assertEqual((door()["openedAt"], door()["silent"]), (None, False), "the opening itself was not seen")
        self.now += 10
        self.state.observe("lzig/balcony door", {"contact": True}, False)
        self.now += 10
        self.state.observe("lzig/balcony door", {"contact": False}, False)
        self.now += 3600
        self.state.observe("lzig/balcony door", {"contact": False}, False)
        self.assertEqual(door()["openedAt"], 120)
        self.state = self.start()
        self.assertEqual(door()["openedAt"], 120)
        self.now += 3 * 3600 + 1
        self.assertTrue(door()["silent"])
        self.state.observe("lzig/balcony door", {"contact": True}, False)
        self.assertEqual((door()["openedAt"], door()["silent"]), (None, False))

    def test_valve_demand_uses_its_own_report_and_distinguishes_zero_from_missing(self):
        room = self.config["heating"]
        base = self.config["zigbee_base_topic"]
        topic = f"{base}/valve-diagnostics/{room['id']}/heating_demand"
        self.assertIsNone(self.state.room_snapshot(room)["valveDemandPct"]["value"])
        self.state.observe(room["topic"], {"pi_heating_demand": 85}, False)
        self.assertIsNone(self.state.room_snapshot(room)["valveDemandPct"]["value"])
        self.state.observe(topic, {"valuePct": 0, "observedAtMs": 95_000, "kind": "attributeReport"}, True)
        self.state.observe(topic, {"valuePct": 255, "observedAtMs": 100_000, "kind": "attributeReport"}, False)
        first = self.state.room_snapshot(room)["valveDemandPct"]
        self.assertEqual((first["value"], first["observedAt"], first["fresh"]), (0, 95, False))
        self.state.observe(topic, {"valuePct": 100, "observedAtMs": 100_000, "kind": "attributeReport"}, False)
        self.assertEqual(self.state.room_snapshot(room)["valveDemandPct"]["value"], 100)
