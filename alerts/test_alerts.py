"""Offline tests of the warnings. Run with: python3 -m unittest"""

import json
import tempfile
import time
import unittest
from pathlib import Path

import alerts

CONFIG = json.loads((alerts.ROOT / "config.json").read_text())


class AlertsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = alerts.connect(Path(folder.name) / "state.db")
        self.addCleanup(self.db.close)
        self.sent, self.works = [], True
        self.at(10)

    def at(self, hour, minute=0, day=28):
        self.now = int(time.mktime((2026, 12, day, hour, minute, 0, 0, 0, -1)))

    def run_once(self, *keys, unknown=(), minutes=5, text=None):
        """Lower case keys are not urgent. Returns the titles that were sent."""
        self.now += minutes * 60
        problems = [{"key": key, "text": text or key, "urgent": key.isupper()} for key in keys]
        alerts.update(self.db, {"home": {"problems": problems, "unknown": list(unknown)}}, self.now, CONFIG)

        def send(title, body, tag, seconds):
            self.sent.append((title, body, tag, seconds))
            return self.works
        before = len(self.sent)
        alerts.announce(self.db, self.now, CONFIG, send)
        return [sent[0] for sent in self.sent[before:]]

    def states(self):
        return [row["state"] for row in self.db.execute("SELECT state FROM warnings ORDER BY id")]

    def test_a_value_around_its_limit_is_notified_once(self):
        self.run_once("battery")
        self.assertEqual(self.run_once("battery", text="15%"), ["15%"])
        for _ in range(20):
            self.assertEqual(self.run_once(), [])
            self.assertEqual(self.run_once("battery", text="5%"), [])
            self.assertEqual(self.run_once("battery", text="5%"), [])
        self.assertEqual([tuple(row) for row in self.db.execute("SELECT state, text FROM warnings")], [("open", "5%")])

    def test_an_open_warning_is_never_repeated(self):
        self.run_once("DOWN")
        self.assertEqual(self.run_once("DOWN"), ["DOWN"])
        for _ in range(40):
            self.assertEqual(self.run_once("DOWN", minutes=1440), [])

    def test_the_night_waits_for_nine_also_for_urgent_ones(self):
        self.at(20, 50)
        self.run_once("DOWN")
        self.at(20, 56)
        self.run_once()
        self.run_once("DOWN", "disk", "hiccup")
        self.assertEqual(self.run_once("DOWN", "disk"), [])
        self.at(8, 54, day=29)
        self.assertEqual(self.run_once("DOWN", "disk"), [])
        self.assertEqual(self.run_once("DOWN", "disk", minutes=1), ["2 warnings from home"])
        self.assertEqual(self.sent[-1][1], "- DOWN\n- disk")
        self.assertEqual(self.run_once("DOWN", "disk"), [])

    def test_what_is_over_by_morning_is_not_notified(self):
        self.at(2)
        self.run_once("DOWN")
        self.run_once("DOWN")
        self.run_once()
        self.at(9, 0, day=28)
        self.assertEqual(self.run_once(), [])

    def test_the_hours(self):
        for hour, minute, left in ((8, 59, 0), (9, 0, 43200), (20, 59, 60), (21, 0, 0), (0, 0, 0)):
            self.at(hour, minute)
            self.assertEqual(alerts.seconds_left(self.now, CONFIG), left)

    def test_what_was_read_in_the_app_is_not_notified(self):
        self.at(7)
        self.run_once("disk")
        self.run_once("disk")
        with self.db:
            self.db.execute("UPDATE warnings SET read_at=1")
        self.at(9, 0)
        self.assertEqual(self.run_once("disk"), [])

    def test_a_hiccup_leaves_nothing(self):
        self.run_once("DOWN")
        self.run_once()
        self.assertEqual(self.states(), [])

    def test_a_warning_ends_after_a_day_and_can_be_new_again(self):
        self.run_once("DOWN", "battery")
        self.run_once("DOWN", "battery")
        self.run_once()
        self.run_once(minutes=1435)
        self.assertEqual(self.states(), ["gone", "gone"])
        self.run_once()
        self.assertEqual(self.states(), ["ended", "ended"])
        self.run_once("DOWN")
        self.assertEqual(self.run_once("DOWN"), ["DOWN"])

    def test_unknown_neither_ends_nor_confirms(self):
        self.run_once("device:1")
        self.assertEqual(self.run_once(unknown=["device:"]), [])
        self.assertEqual(self.states(), ["new"])
        self.assertEqual(self.run_once("device:1"), ["device:1"])
        self.run_once(unknown=["device:"], minutes=30 * 1440)
        self.assertEqual(self.states(), ["open"])

    def test_a_refused_notification_is_tried_again(self):
        self.works = False
        self.run_once("disk")
        self.assertEqual(self.run_once("disk"), ["disk"])
        self.works = True
        self.assertEqual(self.run_once("disk"), ["disk"])
        self.assertEqual(self.run_once("disk"), [])

    def test_a_crash_while_sending_does_not_repeat(self):
        self.run_once("disk")
        self.run_once()
        self.run_once("disk")
        alerts.update(self.db, {"home": {"problems": [{"key": "disk", "text": "disk", "urgent": False}], "unknown": []}}, self.now, CONFIG)
        with self.assertRaises(KeyboardInterrupt):
            def crash(*_):
                raise KeyboardInterrupt
            alerts.announce(self.db, self.now, CONFIG, crash)
        self.assertEqual(self.run_once("disk"), [])

    def test_other_programs_get_the_open_ones_with_a_lasting_id(self):
        with self.assertRaises(SystemExit):
            alerts.problems(self.db, self.now)
        self.run_once("battery", "DOWN")
        self.assertEqual(alerts.problems(self.db, self.now), [])
        self.run_once("battery", "DOWN")
        found = alerts.problems(self.db, self.now)
        self.assertEqual([(p["text"], p["urgent"]) for p in found], [("DOWN", True), ("battery", False)])
        self.run_once("battery")
        self.assertEqual(len(alerts.problems(self.db, self.now)), 1)
        self.run_once("battery", "DOWN")
        self.assertEqual(alerts.problems(self.db, self.now + 600), found)
        with self.assertRaises(SystemExit):
            alerts.problems(self.db, self.now + 901)

    def test_a_broken_check_is_a_warning_itself(self):
        found = alerts.run_check(["/missing/check"])
        self.assertEqual((found["problems"][0]["key"], found["unknown"]), ("check", [""]))


if __name__ == "__main__":
    unittest.main()
