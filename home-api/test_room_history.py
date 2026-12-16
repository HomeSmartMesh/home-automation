from datetime import datetime
from io import BytesIO
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from room_history import RoomHistory, contact_history, influx_epoch_seconds, observation_spans, union_duration


class RoomHistoryTest(unittest.TestCase):
    def test_repeated_reports_create_one_opening(self):
        _, events = contact_history([(980, True), (1020, False), (1030, False), (1080, True)], 1000, 1200)
        self.assertEqual(events, [{"start": 1020, "end": 1080, "openedAt": 1020, "closedAt": 1080}])
        self.assertEqual(union_duration(events + [{"start": 1060, "end": 1120}]), 100)

    def test_carry_in_and_missing_coverage_do_not_create_opening(self):
        spans, events = contact_history([(980, False), (15000, True)], 1000, 16000)
        self.assertEqual(events, [{"start": 1000, "end": 11780, "openedAt": None, "closedAt": None}])
        self.assertIn({"start": 11780, "end": 15000, "state": None}, spans)

    def test_no_contact_samples_is_unknown(self):
        self.assertEqual(contact_history([], 1000, 1200),
                         ([{"start": 1000, "end": 1200, "state": None}], []))

    def test_left_edge_transition_uses_fresh_previous_state(self):
        _, events = contact_history([(990, True), (1000, False)], 1000, 1200)
        self.assertEqual(events[0]["openedAt"], 1000)

    def test_history_uses_the_home_sensor_and_separates_contacts(self):
        state = SimpleNamespace(heating_rooms=[{"id": "office", "ambient_topic": "lzig/office weather"}],
                                climate_rooms=[], aperture_rooms={"office": ["office window left"]},
                                heating_by_id={"office": {"topic": "lzig/office heat"}})
        query = RoomHistory(state, {"bucket": "mqtt"}, None).query("office", 100000, 186400)
        self.assertIn('r.name == "office weather"', query)
        self.assertIn('r.name == "office window left"', query)
        self.assertIn('r.name == "office heat"', query)
        self.assertIn('r._measurement == "heating_observation"', query)
        self.assertIn('r._field == "pi_heating_demand"', query)
        self.assertIn('r.source == "attributeReport" or r.source == "readResponse"', query)

    def test_influx_timestamps_across_fractional_precisions(self):
        expected = int(datetime.fromisoformat("2026-12-16T12:51:19+00:00").timestamp())
        for fraction in ("", ".4", ".49", ".490", ".4900", ".49000", ".490000", ".490000001"):
            self.assertEqual(influx_epoch_seconds(f"2026-12-16T12:51:19{fraction}Z"), expected)

    def test_demand_preserves_a_short_peak_and_expires_observations(self):
        self.assertEqual(observation_spans([(90, 0), (110, 100), (112, 2), (165, 0)], 100, 170, 30), [
            {"start": 100, "end": 110, "value": 0},
            {"start": 110, "end": 112, "value": 100},
            {"start": 112, "end": 142, "value": 2},
            {"start": 142, "end": 165, "value": None},
            {"start": 165, "end": 170, "value": 0},
        ])

    def test_load_mixed_csv_schemas_and_fractional_timestamps(self):
        state = SimpleNamespace(heating_rooms=[{"id": "office", "ambient_topic": "lzig/office weather"}],
                                climate_rooms=[], aperture_rooms={"office": ["office window left"]},
                                heating_by_id={"office": {"topic": "lzig/office heat"}})
        reader = RoomHistory(state, {"bucket": "mqtt", "org": "test", "url": "http://localhost"},
                             SimpleNamespace(read_text=lambda **_: "test-token"))
        csv_body = (
            ",result,table,_time,_field,_value\n"
            ",climate,0,2026-12-16T12:51:00.2Z,temperature,19\n"
            ",result,table,_time,name,_value\n"
            ",contact,1,2026-12-16T12:51:19.49Z,office window left,false\n"
            ",result,table,_time,_value\n"
            ",demand,2,2026-12-16T12:51:20.123456789Z,0\n"
            ",demand,2,2026-12-16T12:51:22.49Z,100\n"
            ",demand,2,2026-12-16T12:51:24Z,2\n"
        )
        end = influx_epoch_seconds("2026-12-16T13:00:00Z")
        with patch("room_history.build_opener") as opener:
            opener.return_value.open.return_value = BytesIO(csv_body.encode())
            result = reader.load("office", end)
        self.assertEqual(len(result["temperature"]), 1)
        self.assertEqual(result["contacts"][0]["segments"][-1]["state"], "open")
        self.assertEqual([span["value"] for span in result["heatingDemand"]], [None, 0, 100, 2])
