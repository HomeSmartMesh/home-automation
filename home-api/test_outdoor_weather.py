from datetime import date
import unittest
from zoneinfo import ZoneInfo
from outdoor_weather import parse_astronomy


class AstronomyTest(unittest.TestCase):
    def setUp(self):
        self.day = date(2026, 12, 12)
        self.zone = ZoneInfo("Europe/Berlin")
        self.data = {
            "year": 2026, "month": 12, "day": 12,
            "curphase": "Waxing Crescent", "fracillum": "10%",
            "sundata": [
                {"phen": "Begin Civil Twilight", "time": "07:19"},
                {"phen": "Rise", "time": "07:55"},
                {"phen": "Set", "time": "16:19"},
                {"phen": "End Civil Twilight", "time": "16:56"},
            ],
        }
        self.response = {"properties": {"data": self.data}}

    def test_solar_and_lunar_data_use_the_requested_local_date(self):
        result = parse_astronomy(self.response, self.day, self.zone)
        times = result["twilight"]
        self.assertEqual(times["sunriseAt"] - times["dawnAt"], 36 * 60)
        self.assertEqual(times["duskEndsAt"] - result["sunsetAt"], 37 * 60)
        self.assertEqual(result["moonPhase"], {"illuminatedPct": 10, "waxing": True, "date": "2026-12-12"})

    def test_missing_sunrise_keeps_lunar_data(self):
        self.data["sundata"][1]["time"] = None
        self.data.update(curphase="Full Moon", fracillum="100%")
        result = parse_astronomy(self.response, self.day, self.zone)
        self.assertNotIn("twilight", result)
        self.assertEqual(result["moonPhase"]["illuminatedPct"], 100)

    def test_response_for_a_different_date_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_astronomy(self.response, date(2026, 12, 13), self.zone)
