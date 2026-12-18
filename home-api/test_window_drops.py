from pathlib import Path
import unittest

from window_drops import WindowDrops, find_drops

T = 1_800_000_000
OPENING = [(T - 900, 18.4), (T, 18.4), (T + 40, 18.2), (T + 80, 17.8), (T + 130, 17.3), (T + 300, 16.2)]


class WindowDropsTest(unittest.TestCase):
    def evaluate(self, samples, contacts, now, outdoor=()):
        drops = WindowDrops({"bedroom": "lzig/bedroom window weather"}, {"bedroom": ["bedroom window"]},
                            {"bedroom": "Bedroom"}, "lzig/balcony weather", None, None)
        return drops.evaluate({"bedroom window weather": dict(samples), "balcony weather": dict(outdoor)},
                              {"bedroom window": dict(contacts)}, now)

    def test_missed_opening_warns_with_its_readings(self):
        result = self.evaluate(OPENING, [(T - 600, True)], T + 310, [(T - 100, 3.0)])
        event, = result["events"]
        self.assertEqual((event["startedAt"], event["detectedAt"], event["fromC"], event["lowestC"]),
                         (T, T + 130, 18.4, 16.2))
        self.assertEqual((event["contacts"], event["outdoorC"], event["endedAt"]), ("closed", 3.0, None))
        self.assertTrue(result["sensors"][0]["fresh"])

    def test_reported_opening_is_not_a_warning(self):
        for contacts in ([(T - 600, True), (T + 5, False)],      # opened during the drop
                         [(T - 4000, False)],                    # open since before it
                         [(T + 5, False), (T + 60, True)]):      # opened and closed again
            self.assertEqual(self.evaluate(OPENING, contacts, T + 310)["events"], [])

    def test_silent_contact_is_named(self):
        for contacts in ([], [(T - 12_000, True)], [(T - 12_000, False)]):
            self.assertEqual(self.evaluate(OPENING, contacts, T + 310)["events"][0]["contacts"], "silent")

    def test_slow_cooling_and_small_steps_are_ignored(self):
        self.assertEqual(find_drops([(T + i * 600, 20 - i * 0.4) for i in range(20)]), [])
        self.assertEqual(find_drops([(T, 20.0), (T + 60, 19.1)]), [])

    def test_episode_ends_on_recovery_and_counts_once(self):
        samples = OPENING + [(T + 500, 16.4), (T + 600, 16.8), (T + 700, 17.2)]
        drop, = find_drops(samples)
        self.assertEqual(drop["endedAt"], T + 600)

    def test_quiet_sensor_ends_the_episode(self):
        event, = self.evaluate(OPENING, [(T - 600, True)], T + 2000)["events"]
        self.assertEqual(event["endedAt"], T + 300)

    def test_stale_outdoor_and_sensor_are_not_presented_as_current(self):
        result = self.evaluate(OPENING, [(T - 600, True)], T + 9000, [(T - 9000, 3.0)])
        self.assertIsNone(result["events"][0]["outdoorC"])
        self.assertFalse(result["sensors"][0]["fresh"])

    def test_no_configured_sensor_turns_detection_off(self):
        # No history configuration is needed, so this also shows that nothing is queried.
        result = WindowDrops({}, {}, {}, "lzig/balcony weather", None, None).snapshot()
        self.assertEqual((result["available"], result["sensors"], result["events"]), (True, [], []))

    def test_unreadable_history_is_unavailable(self):
        drops = WindowDrops({"bedroom": "lzig/x"}, {}, {}, None, {"bucket": "mqtt"}, Path("missing-token"))
        self.assertFalse(drops.snapshot()["available"])


if __name__ == "__main__":
    unittest.main()
