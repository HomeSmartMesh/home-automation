import unittest

from zigbee_join import JOIN_SECONDS, ZigbeeJoin

COORDINATOR, ROUTER, SENSOR, OTHER = "0x01", "0x02", "0x03", "0x04"
REGISTRY = {
    COORDINATOR: {"type": "Coordinator", "friendly_name": "Coordinator"},
    ROUTER: {"type": "Router", "friendly_name": "sonos front"},
    SENSOR: {"type": "EndDevice", "friendly_name": "balcony window left"},
}
NAMES = {ROUTER: "sonos front", SENSOR: "balcony window left"}


class ZigbeeJoinTest(unittest.TestCase):
    def setUp(self):
        self.now = 1_000_000.0
        self.sent = []
        self.join = ZigbeeJoin("lzig", self.publish, wall=lambda: self.now, clock=lambda: self.now)

    def publish(self, topic, payload):
        self.assertEqual(topic, "lzig/bridge/request/permit_join")
        self.sent.append(payload)
        return True

    def start(self, router=ROUTER, expected=SENSOR):
        return self.join.start(router, expected, REGISTRY, NAMES)

    def respond(self, status="ok", **extra):
        self.join.observe_response({"transaction": self.sent[-1]["transaction"], "status": status, **extra})

    def opened(self, **kwargs):
        self.assertEqual(self.start(**kwargs), "running")
        self.respond()
        self.join.observe_info({"permit_join": True, "permit_join_end": (self.now + JOIN_SECONDS) * 1000})

    def event(self, kind, ieee, **data):
        self.join.observe_event({"type": kind, "data": {"ieee_address": ieee, "friendly_name": ieee, **data}})

    def session(self):
        return self.join.snapshot()["session"]

    def test_window_is_bounded_and_a_repeat_does_not_extend_it(self):
        self.opened()
        self.assertEqual((self.sent[0]["time"], self.sent[0]["device"]), (JOIN_SECONDS, ROUTER))
        ends = self.session()["endsAt"]
        self.now += 60
        self.assertEqual(self.start(), "running")
        self.assertEqual(self.start(router=COORDINATOR), "busy")
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.session()["endsAt"], ends)

    def test_expected_device_closes_the_window_after_its_interview(self):
        self.opened()
        self.event("device_joined", SENSOR)
        self.event("device_interview", SENSOR, status="started")
        self.assertEqual(len(self.sent), 1)
        self.event("device_interview", SENSOR, status="successful")
        self.assertEqual(self.sent[-1]["time"], 0)
        self.join.observe_info({"permit_join": False})
        self.respond()
        session = self.session()
        self.assertEqual(session["status"], "finished")
        self.assertEqual([(row["phase"], row["expected"]) for row in session["devices"]], [("interviewed", True)])
        self.assertFalse(self.join.snapshot()["open"])

    def test_different_device_is_unexpected_and_keeps_the_window_open(self):
        self.opened()
        self.event("device_announce", OTHER)  # an ordinary power-up elsewhere
        self.event("device_interview", OTHER, status="successful")
        self.assertEqual(self.session()["devices"], [])
        self.event("device_joined", OTHER)
        self.event("device_interview", OTHER, status="successful")
        self.assertEqual([row["expected"] for row in self.session()["devices"]], [False])
        self.assertEqual((self.session()["status"], len(self.sent)), ("open", 1))

    def test_rejoin_announce_counts_for_the_expected_device(self):
        self.opened()
        self.event("device_announce", SENSOR)
        self.assertEqual(self.session()["devices"][0]["phase"], "joined")

    def test_events_from_an_earlier_session_do_not_count(self):
        self.opened()
        self.now += JOIN_SECONDS
        self.assertEqual(self.session()["status"], "expired")
        self.event("device_joined", SENSOR)
        self.assertEqual(self.session()["devices"], [])

    def test_interview_may_finish_after_expiry(self):
        self.opened()
        self.event("device_joined", SENSOR)
        self.now += JOIN_SECONDS
        self.join.observe_info({"permit_join": False})
        self.event("device_interview", SENSOR, status="failed")
        self.assertEqual((self.session()["status"], self.session()["devices"][0]["phase"]),
                         ("expired", "interview_failed"))
        self.assertEqual(len(self.sent), 1)

    def test_waiting_ends_even_when_an_interview_never_does(self):
        self.assertFalse(self.join.snapshot()["waiting"])
        self.opened()
        self.event("device_joined", OTHER)
        self.now += JOIN_SECONDS
        self.join.observe_info({"permit_join": False})
        self.assertTrue(self.join.snapshot()["waiting"])
        self.now += 181
        self.assertFalse(self.join.snapshot()["waiting"])

    def test_errors_timeouts_and_unrelated_responses(self):
        self.start()
        self.join.observe_response({"transaction": "other", "status": "ok"})
        self.assertEqual(self.session()["status"], "opening")
        self.respond("error", error="Device does not exist")
        self.assertEqual(self.session()["status"], "failed")
        self.start()
        self.now += 20
        self.assertEqual(self.session()["status"], "timed_out")

    def test_manual_close_and_close_from_elsewhere(self):
        self.opened(expected=None)
        self.assertEqual(self.join.stop(), "closing")
        self.assertEqual(self.start(expected=None), "busy")
        self.respond()
        self.assertEqual(self.session()["status"], "closed")
        self.join.observe_info({"permit_join": False})
        self.opened()
        self.join.observe_info({"permit_join": False})
        self.assertEqual(self.session()["status"], "closed")

    def test_restart_sees_an_open_window_and_can_close_it(self):
        self.join.observe_info({"permit_join": True, "permit_join_end": 1_000_100_000})
        snapshot = self.join.snapshot()
        self.assertEqual((snapshot["open"], snapshot["endsAt"], snapshot["session"]), (True, 1_000_100, None))
        self.assertEqual(self.start(), "busy")
        self.assertEqual(self.join.stop(), "closing")
        self.assertEqual(self.sent[-1]["time"], 0)

    def test_targets_are_validated_and_coordinator_is_named(self):
        self.assertEqual(self.start(router=SENSOR), "unknown_router")
        self.assertEqual(self.start(expected=OTHER), "unknown_device")
        self.assertEqual(self.join.start(ROUTER, None, None, {}), "unavailable")
        self.assertEqual(self.sent, [])
        self.start(router=COORDINATOR)
        self.assertEqual(self.sent[-1]["device"], "Coordinator")


if __name__ == "__main__":
    unittest.main()
