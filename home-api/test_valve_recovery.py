import unittest
from threading import Lock
from types import SimpleNamespace

from heating_control import ValveRecovery
from state import RequestError


class ValveRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.now = 1_000
        self.commands = []
        self.state = SimpleNamespace(clock=lambda: self.now, broker_connected=lambda: True, zigbee_healthy=True,
                                     config={"allow_heating_writes": True}, publish=self.publish,
                                     heating_by_id={"bedroom": {"topic": "lzig/bedroom heat"}})
        self.recovery = ValveRecovery("lzig", {"bedroom": "bedroom heat"},
                                      SimpleNamespace(state=self.state, lock=Lock()), timeout=0.01)

    def record(self, kind, seconds, room="bedroom"):
        path = f"recovery/{kind}" if kind in ("observer", "frame", "report") else kind
        self.recovery.observe(f"lzig/valve-diagnostics/{room}/{path}",
                              {"startedAtMs": 900_000, "observedAtMs": seconds * 1000}, True)

    def publish(self, topic, body):
        self.commands.append((topic, body))
        if topic.endswith("/get"):
            self.recovery.observe("lzig/valve-diagnostics/bedroom/current_heating_setpoint",
                                  {"kind": "readResponse", "valueC": 18, "observedAtMs": 1_000_000}, False)
            return True
        reply = {"transaction": body["transaction"], "status": "ok", "data": {"id": "bedroom heat"}}
        self.recovery.observe(self.recovery.response_topic, reply, True)
        self.recovery.observe(self.recovery.response_topic, dict(reply, transaction="unrelated"), False)
        self.assertIsNone(self.recovery.reply)
        self.recovery.observe(self.recovery.response_topic, reply, False)
        return True

    def test_expired_frame_and_other_rooms_cannot_trigger_reconfigure(self):
        self.record("observer", 990)
        self.record("frame", 800)
        self.assertEqual(self.recovery.submit({"id": "bedroom"}), {"status": "not_ready"})
        with self.assertRaises(RequestError):
            self.recovery.submit({"id": "office"})
        self.assertEqual(self.commands, [])

    def test_acknowledgement_is_distinct_from_a_new_demand_report(self):
        self.record("observer", 990)
        self.record("frame", 995)
        self.assertEqual(self.recovery.submit({"id": "bedroom"}), {"status": "awaiting_report"})
        self.assertEqual(self.commands[0][0], "lzig/bridge/request/device/configure")
        self.assertEqual(self.recovery.status("bedroom")["lastResult"], "awaiting_report")
        self.assertEqual(self.recovery.submit({"id": "bedroom"}), {"status": "not_ready"})
        self.now += 2
        self.record("heating_demand", 1001)
        self.assertEqual(self.recovery.status("bedroom")["lastResult"], "reporting_restored")
        self.assertFalse(self.recovery.status("bedroom")["canReconfigure"])

    def test_read_only_and_coordinator_failure_block_the_action(self):
        self.record("observer", 990)
        self.record("frame", 995)
        self.state.config["allow_heating_writes"] = False
        self.assertFalse(self.recovery.status("bedroom")["canReconfigure"])
        self.state.config["allow_heating_writes"] = True
        self.state.zigbee_healthy = False
        self.assertFalse(self.recovery.status("bedroom")["canReconfigure"])

    def test_kitchen_evidence_and_cooldowns_are_separate_from_bedroom(self):
        self.state.heating_by_id["kitchen"] = {"topic": "lzig/kitchen heat"}
        self.recovery = ValveRecovery("lzig", {"bedroom": "bedroom heat", "kitchen": "kitchen heat"},
                                      SimpleNamespace(state=self.state, lock=Lock()), timeout=0.01)
        self.record("observer", 990)
        self.record("observer", 990, "kitchen")
        self.record("frame", 995, "kitchen")
        self.assertFalse(self.recovery.status("bedroom")["canReconfigure"])
        self.assertTrue(self.recovery.status("kitchen")["canReconfigure"])
        self.record("frame", 995)
        self.record("heating_demand", 998, "kitchen")
        self.assertFalse(self.recovery.status("kitchen")["canReconfigure"])
        self.assertTrue(self.recovery.status("bedroom")["canReconfigure"])
        self.assertEqual(self.recovery.submit({"id": "bedroom", "action": "check"}), {"status": "reachable"})
        self.assertTrue(self.recovery.status("kitchen")["canCheck"])

    def test_connection_check_reads_only_the_current_target(self):
        self.record("observer", 990)
        self.assertEqual(self.recovery.submit({"id": "bedroom", "action": "check"}), {"status": "reachable"})
        self.assertEqual(self.commands, [("lzig/bedroom heat/get", {"current_heating_setpoint": ""})])
        self.assertEqual(self.recovery.status("bedroom")["currentValveTargetC"], 18)
        self.assertFalse(self.recovery.status("bedroom")["canCheck"])
