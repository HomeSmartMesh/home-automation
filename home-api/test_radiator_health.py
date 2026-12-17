import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from radiator_health import RadiatorHealth


class RadiatorHealthTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.now = 10_000
        self.valve = {"trv_mode": 2, "valve_position": 60}
        self.writes = []
        self.gets = 0
        self.read_source = "readResponse"
        self.correct_device = True
        self.position_changes = True
        self.motor_reports = True
        self.config = {"office": {"valve": "0x1", "radiator": "0x2", "ambient": "0x3"}}
        self.state = SimpleNamespace(config={"allow_heating_writes": True}, broker_connected=lambda: True,
                                     zigbee_healthy=True, clock=lambda: self.now, publish=self.publish)
        self.heating = SimpleNamespace(state=self.state, lock=threading.Lock())
        self.registry = SimpleNamespace(registry_lock=threading.Lock(),
            registry={"0x1": {"friendly_name": "office heat", "definition": {"model": "SPZB0001"}}})
        self.path = Path(temp.name) / "radiator.json"
        self.health = self.create()

    def create(self):
        return RadiatorHealth("lzig", self.config, self.heating, self.registry, self.path,
                              timeout=0.02, settle=0, motor_timeout=0.02)

    def packet(self, ieee, fields, source):
        self.health.observe({"ieee": ieee, "fields": fields, "observedAtMs": int(self.now * 1000),
                             "source": source})

    def publish(self, topic, payload):
        self.assertIn(topic, {"lzig/office heat/get", "lzig/office heat/set"})
        self.now += 0.125
        if topic.endswith("/get"):
            self.gets += 1
            self.packet("0x1" if self.correct_device else "0xffff", self.valve, self.read_source)
        else:
            self.writes.append(dict(payload))
            self.valve.update({k: v for k, v in payload.items() if k != "valve_position" or self.position_changes})
            if "valve_position" in payload and self.position_changes and self.motor_reports:
                demand = round(payload["valve_position"] * 100 / 255)
                self.packet("0x1", {"pi_heating_demand": demand}, "attributeReport")
        return True

    def close(self):
        self.assertEqual(self.health.start_close("office"), {"status": "working"})
        self.assertTrue(self.heating.lock.acquire(timeout=2))
        self.heating.lock.release()
        return self.health.status("office")["action"]

    OPEN = {"trv_mode": 1, "valve_position": 255}
    SHUT = {"valve_position": 0}

    def test_confirmed_close_opens_fully_then_closes_and_survives_as_unverified_after_restart(self):
        result = self.close()
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["readback"], {"trv_mode": 1, "valve_position": 0})
        self.assertEqual(result["motor"], {"opened": True, "closed": True})
        self.assertEqual(self.writes, [self.OPEN, self.SHUT])
        self.assertEqual(self.health.start_close("office"), {"status": "verified"})
        self.assertEqual(len(self.writes), 2)
        self.assertEqual(self.create().status("office")["action"]["status"], "unverified")
        self.now += 1
        self.packet("0x1", {"trv_mode": 2}, "attributeReport")
        self.assertEqual(self.health.status("office")["action"]["status"], "override_lost")

    def test_partial_close_is_reported_without_repeating_the_write(self):
        self.position_changes = False
        result = self.close()
        self.assertEqual(result["status"], "unverified")
        self.assertEqual(result["readback"], {"trv_mode": 1, "valve_position": 60})
        self.assertEqual(self.writes, [self.OPEN, self.SHUT])

    def test_head_already_reading_closed_still_runs_the_full_stroke(self):
        # Living, 2026-12-16: direct mode and position 0 read back while the radiator stayed hot.
        self.valve = {"trv_mode": 1, "valve_position": 0}
        result = self.close()
        self.assertEqual(result["status"], "verified")
        self.assertEqual(self.writes, [self.OPEN, self.SHUT])

    def test_close_without_motor_feedback_is_unverified_but_still_sent(self):
        self.motor_reports = False
        result = self.close()
        self.assertEqual(result["status"], "unverified")
        self.assertEqual(result["readback"], {"trv_mode": 1, "valve_position": 0})
        self.assertEqual(result["motor"], {"opened": False, "closed": False})
        self.assertEqual(self.writes, [self.OPEN, self.SHUT])

    def test_stale_closed_demand_does_not_confirm_the_motor(self):
        self.packet("0x1", {"pi_heating_demand": 0}, "attributeReport")
        self.motor_reports = False
        self.assertEqual(self.close()["motor"]["closed"], False)

    def test_verified_close_can_be_repeated_only_when_the_radiator_stays_warm(self):
        self.packet("0x2", {"temperature": 40}, "device_payload")
        self.assertEqual(self.close()["status"], "verified")
        self.now += 60
        self.packet("0x2", {"temperature": 39.5}, "device_payload")
        self.assertEqual(self.health.start_close("office"), {"status": "verified"})
        self.now += 45 * 60
        self.packet("0x2", {"temperature": 39.8}, "device_payload")
        self.assertEqual(self.health.status("office")["thermal"], "still_warm")
        self.assertEqual(self.close()["status"], "verified")
        self.assertEqual(self.writes, [self.OPEN, self.SHUT, self.OPEN, self.SHUT])

    def test_failed_close_publish_is_retried_and_reported_as_left_open(self):
        def refuse_close(topic, payload):
            if payload == self.SHUT:
                self.writes.append("refused")
                return False
            return original(topic, payload)
        original, self.state.publish = self.state.publish, refuse_close
        result = self.close()
        self.assertEqual(result["status"], "failed")
        self.assertTrue(result["motor"]["leftOpen"])
        self.assertEqual(self.writes, [self.OPEN, "refused", "refused", "refused"])

    def test_wrong_device_or_non_readback_cannot_authorize_write(self):
        for correct, source in ((False, "readResponse"), (True, "attributeReport")):
            with self.subTest(correct=correct, source=source):
                self.correct_device, self.read_source = correct, source
                self.assertEqual(self.close()["status"], "no_read_reply")
                self.assertEqual(self.writes, [])

    def test_concurrent_close_is_busy(self):
        self.heating.lock.acquire()
        try:
            self.assertEqual(self.health.start_close("office"), {"status": "busy"})
            self.assertEqual(self.writes, [])
        finally:
            self.heating.lock.release()

    def test_announce_invalidates_verified_override(self):
        self.assertEqual(self.close()["status"], "verified")
        self.health.observe_event("lzig/bridge/event",
                                  {"type": "device_announce", "data": {"ieee_address": "0x1"}})
        self.assertEqual(self.health.status("office")["action"]["status"], "unverified")

    def test_explicit_auto_restore_ends_the_override_instead_of_losing_it(self):
        # Living, 2026-12-16: Auto was restored 18 s after a verified close and stayed flagged.
        self.assertEqual(self.close()["status"], "verified")
        self.now += 18
        self.health.observe_event("lzig/office heat/set", {"trv_mode": 2})
        self.now += 26
        self.packet("0x1", {"trv_mode": 2}, "readResponse")
        action = self.health.status("office")["action"]
        self.assertEqual(action["status"], "restored")
        self.assertEqual(action["restoredAt"], self.now - 26)
        self.assertEqual(self.create().status("office")["action"]["status"], "restored")
        self.assertEqual(self.close()["status"], "verified")

    def test_auto_restore_clears_an_already_lost_override_but_other_writes_do_not(self):
        self.assertEqual(self.close()["status"], "verified")
        self.now += 1
        self.packet("0x1", {"trv_mode": 2}, "attributeReport")
        self.health.observe_event("lzig/office heat/set", {"current_heating_setpoint": 19})
        self.assertEqual(self.health.status("office")["action"]["status"], "override_lost")
        self.health.observe_event("lzig/0x1/set", {"trv_mode": 2})
        self.assertEqual(self.health.status("office")["action"]["status"], "restored")

    def test_warning_requires_sustained_real_measurements_and_does_not_send_commands(self):
        self.packet("0x1", {"current_heating_setpoint": 5, "window_override": True,
                            "pi_heating_demand": 2}, "attributeReport")
        for delta, temperature, source in [(0, 36.9, "device_payload"),
                                            (10 * 60, 37, "merged_state"),
                                            (10 * 60, 37.1, "device_payload"),
                                            (20 * 60, 37.3, "device_payload")]:
            self.now += delta
            self.packet("0x3", {"temperature": 21}, "device_payload")
            self.packet("0x2", {"temperature": temperature}, source)
        self.assertIsNone(self.health.status("office")["alert"])
        self.now += 15 * 60
        self.packet("0x3", {"temperature": 21}, "device_payload")
        self.packet("0x2", {"temperature": 37.6}, "device_payload")
        self.assertEqual(self.health.status("office")["alert"]["status"], "active")
        self.now += 35 * 60
        self.assertEqual(self.health.status("office")["alert"]["status"], "evidence_stale")
        self.packet("0x3", {"temperature": 21}, "device_payload")
        self.packet("0x2", {"temperature": 23}, "device_payload")
        self.assertEqual(self.health.status("office")["alert"]["status"], "cooled")
        self.assertEqual(self.writes, [])
        self.assertEqual(self.gets, 0)


if __name__ == "__main__":
    unittest.main()
