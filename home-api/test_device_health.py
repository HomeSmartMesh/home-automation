import unittest

from unittest import mock

import device_health
from device_health import DeviceHealth, expected_cluster_counts, input_cluster_count


def device(ieee, model, clusters, kind="EndDevice"):
    return {"ieee_address": ieee, "type": kind, "definition": {"model": model},
            "endpoints": {"1": {"clusters": {"input": clusters, "output": ["genBasic"]}}}}


class ClusterCountTest(unittest.TestCase):
    def test_peer_sets_expected_input_clusters(self):
        full = ["genBasic", "genIdentify", "65535", "genOnOff"]
        registry = {
            "a": device("a", "MCCGQ11LM", full),
            "b": device("b", "MCCGQ11LM", []),
            "s": device("s", "WXKG12LM", []),
            "c": device("c", "zStack3x0", ["genBasic"], "Coordinator"),
        }
        expected = expected_cluster_counts(registry)
        self.assertEqual(expected["MCCGQ11LM"], 4)
        self.assertEqual(input_cluster_count(registry["b"]), 0)
        self.assertEqual(expected["WXKG12LM"], 0)
        self.assertNotIn("zStack3x0", expected)

    def test_missing_endpoint_data_counts_zero(self):
        self.assertEqual(input_cluster_count({"endpoints": {"1": {}}}), 0)
        self.assertEqual(input_cluster_count({}), 0)


FULL = ["genBasic", "genIdentify", "65535", "genOnOff"]


class InterviewTest(unittest.TestCase):
    def setUp(self):
        self.health = DeviceHealth("lzig", None, {})
        self.health.observe_registry([device("0xa", "MCCGQ11LM", FULL), device("0xb", "MCCGQ11LM", []),
                                      device("0xc", "zStack3x0", [], "Coordinator")])
        self.sent = []

    def publish(self, topic, payload):
        self.sent.append((topic, payload))
        return True

    def result(self):
        with self.health.registry_lock:
            return self.health.interview_result(self.health.registry,
                                                expected_cluster_counts(self.health.registry))

    def test_request_is_targeted_and_single(self):
        self.assertEqual(self.health.start_interview("0xb", self.publish), "running")
        topic, payload = self.sent[0]
        self.assertEqual(topic, "lzig/bridge/request/device/interview")
        self.assertEqual(payload["id"], "0xb")
        self.assertEqual(self.health.start_interview("0xb", self.publish), "running")
        self.assertEqual(self.health.start_interview("0xa", self.publish), "busy")
        self.assertEqual(len(self.sent), 1)

    def test_rejects_unknown_and_coordinator(self):
        self.assertEqual(self.health.start_interview("0xd", self.publish), "unknown_device")
        self.assertEqual(self.health.start_interview("0xc", self.publish), "unknown_device")

    def test_bridge_ok_with_empty_descriptors_is_missing(self):
        self.health.start_interview("0xb", self.publish)
        transaction = self.sent[0][1]["transaction"]
        self.health.observe_interview({"status": "ok", "transaction": "other"})
        self.assertEqual(self.result()["status"], "running")
        self.health.observe_interview({"status": "ok", "transaction": transaction})
        self.assertEqual(self.result()["status"], "checking")
        self.health.interview["finishedAt"] -= 10
        self.assertEqual(self.result()["status"], "descriptors_missing")
        self.assertEqual(self.result()["clustersBefore"], 0)
        self.health.observe_registry([device("0xa", "MCCGQ11LM", FULL), device("0xb", "MCCGQ11LM", FULL)])
        self.assertEqual(self.result()["status"], "descriptors_obtained")

    def test_bridge_error_and_timeout(self):
        self.health.start_interview("0xb", self.publish)
        self.health.observe_interview({"status": "error", "error": "Timeout",
                                       "transaction": self.sent[0][1]["transaction"]})
        self.assertEqual(self.result()["status"], "failed")
        self.assertEqual(self.result()["error"], "Timeout")
        self.health.start_interview("0xb", self.publish)
        with mock.patch.object(device_health.time, "monotonic",
                               return_value=device_health.time.monotonic() + 1000):
            self.assertEqual(self.result()["status"], "timed_out")



class FieldContractTest(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        import yaml
        self.policy = yaml.safe_load(Path(__file__).with_name("..").joinpath("telemetry-policy.yaml")
                                     .read_text(encoding="utf-8"))

    def test_socket_profiles_become_field_contracts(self):
        models, sockets = device_health.field_contracts(self.policy)
        tv = sockets["0xa4c1384cac03c4d4"]
        self.assertEqual(tv["voltage"], {"min": 600, "max": 3600})
        self.assertEqual(tv["state"], {"onChange": True})
        self.assertEqual(sockets["0xa4c138f28ef03998"]["power"], {"poll": 30})
        self.assertEqual(sockets["0xa4c138f28ef03998"]["energy"], {})
        self.assertEqual(sockets["0xcc86ecfffe4e9bc0"]["energy"], {"min": 60, "max": 3600})
        poster = sockets["0xcc86ecfffe4e9bc0"]["current"]
        self.assertEqual(poster, {"min": 600, "max": 3600, "poll": 30})
        fridge = sockets["0x901f09fffe32976f"]
        self.assertIn("total_energy", fridge)
        self.assertNotIn("state", fridge)
        self.assertEqual(models["SNZB-02B"]["temperature"], {"min": 10, "max": 3600})
        self.assertEqual(models["MCCGQ11LM"]["battery"], {})

    def test_lateness_uses_poll_before_report_maximum(self):
        self.assertEqual(device_health.late_after({"min": 600, "max": 3600}), 3960)
        self.assertEqual(device_health.late_after({"min": 600, "max": 3600, "poll": 30}), 120)
        self.assertIsNone(device_health.late_after({"onChange": True}))

    def test_snapshot_reports_fields_lqi_and_late(self):
        import json
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder, "state.json")
            state.write_text(json.dumps({"0xa4c1384cac03c4d4": {"linkquality": 69}}))
            health = DeviceHealth("lzig", None, {}, policy=self.policy, state_path=state,
                                  fields_path=Path(folder, "fields.json"))
            health.observe_registry([device("0xa4c1384cac03c4d4", "TS011F_plug_1", ["genBasic"], "Router")])
            now = 2_000_000_000
            health.observations.since = now - 7200
            with mock.patch("time.time", return_value=now):
                health.observations.clock = lambda: now
                health.observe_fields({"ieee": "0xa4c1384cac03c4d4", "observedAtMs": (now - 60) * 1000,
                                       "fields": {"power": 12, "voltage": 231, "linkquality": 80}})
                health.observe_fields({"ieee": "0xa4c1384cac03c4d4", "observedAtMs": (now - 9000) * 1000,
                                       "fields": {"energy": 1.5}})
                row = health.snapshot(True, True, now)["devices"][0]
            self.assertEqual(row["linkQuality"], 69)
            fields = {field["name"]: field for field in row["fields"]}
            self.assertEqual(fields["power"]["value"], 12)
            self.assertFalse(fields["power"]["late"])
            self.assertNotIn("linkquality", fields)
            self.assertIsNone(fields["energy"]["at"])
            self.assertTrue(fields["energy"]["late"])
            self.assertTrue(fields["current"]["late"])
            self.assertFalse(fields["state"]["late"])
            self.assertFalse(fields["current"]["stale"])
            self.assertEqual(row["status"], "registered")
            health.observations.since = now - 3 * 3960 - 1
            with mock.patch("time.time", return_value=now):
                row = health.snapshot(True, True, now)["devices"][0]
            self.assertTrue({field["name"]: field for field in row["fields"]}["current"]["stale"])
            self.assertEqual(row["status"], "field_stale")



class ReportingRecoveryTest(unittest.TestCase):
    VALVE = "0x00158d0001922d10"
    VALVE_FIELDS = {"local_temperature": 19.5, "pi_heating_demand": 0,
                    "current_heating_setpoint": 12, "window_override": False}

    def setUp(self):
        from pathlib import Path
        import yaml
        policy = yaml.safe_load(Path(__file__).with_name("..").joinpath("telemetry-policy.yaml")
                                .read_text(encoding="utf-8"))
        self.health = DeviceHealth("lzig", None, {}, policy=policy)
        self.health.seeded = True  # No journal in tests.
        valve = device(self.VALVE, "SPZB0001", ["genBasic", "hvacThermostat"])
        valve["friendly_name"] = "bathroom heat"
        self.health.observe_registry([valve])
        self.sent = []

    def publish(self, topic, payload):
        self.sent.append((topic, payload))
        return True

    def test_journal_seed_sets_field_times(self):
        import json
        now = 2_000_000_000
        line = ("\x1b[32mdebug\x1b[39m: z2m: Received Zigbee message from 'bathroom heat', type 'attributeReport', "
                "cluster 'hvacThermostat', data '{\"localTemp\":2220,\"16387\":1200}' from endpoint 1 with groupID 0")
        output = json.dumps({"MESSAGE": list(line.encode()), "__REALTIME_TIMESTAMP": str((now - 80000) * 1_000_000)})
        result = mock.Mock(returncode=0, stdout=output + "\n")
        with mock.patch("subprocess.run", return_value=result), mock.patch("time.time", return_value=now):
            self.health.seed_from_journal(self.health.registry)
        seen = self.health.observations.device(self.VALVE)
        self.assertEqual(seen["local_temperature"]["at"], now - 80000)
        self.assertEqual(seen["current_heating_setpoint"]["at"], now - 80000)
        self.assertLessEqual(self.health.observations.since, now - 80000)

    def snapshot(self, now, last_seen):
        with mock.patch.object(self.health, "database_rows",
                               return_value={self.VALVE: {"lastSeen": last_seen * 1000}}):
            return self.health.snapshot(True, True, now)

    def test_alive_device_with_stale_fields_needs_reconfigure(self):
        now = 2_000_000_000
        self.health.observations.since = now - 86400
        self.assertEqual(self.snapshot(now, now - 60)["devices"][0]["status"], "reporting_stopped")
        self.assertEqual(self.snapshot(now, now - 7200)["devices"][0]["status"], "field_stale")

    def test_configure_waits_for_a_contracted_report(self):
        now = int(__import__("time").time())
        self.health.observations.since = now - 86400
        self.assertEqual(self.health.start_configure(self.VALVE, self.publish), "running")
        self.assertEqual(self.sent[0][0], "lzig/bridge/request/device/configure")
        self.assertEqual(self.health.start_configure("0xother", self.publish), "busy")
        transaction = self.sent[0][1]["transaction"]
        self.health.observe_configure({"status": "ok", "transaction": transaction})
        self.assertEqual(self.snapshot(now, now - 30)["configure"]["status"], "awaiting_report")
        self.health.observations.clock = lambda: now + 5
        self.health.observe_fields({"ieee": self.VALVE, "observedAtMs": (now + 5) * 1000,
                                    "fields": dict(self.VALVE_FIELDS, pi_heating_demand=3)})
        result = self.snapshot(now + 5, now + 5)
        self.assertEqual(result["configure"]["status"], "reporting_restored")
        self.health.configure["finishedAt"] = now - 5000  # Past the 1 h interval of the stalled fields.
        self.health.observations.fields = {}
        self.assertEqual(self.snapshot(now, now - 30)["configure"]["status"], "no_report")

    def test_configure_waits_for_every_stalled_field(self):
        now = int(__import__("time").time())
        self.health.observations.since = now - 86400
        self.health.observations.clock = lambda: now - 20000
        self.health.observe_fields({"ieee": self.VALVE, "observedAtMs": (now - 20000) * 1000,
                                    "fields": {"window_override": False}})
        self.health.start_configure(self.VALVE, self.publish)
        self.health.observe_configure({"status": "ok", "transaction": self.sent[0][1]["transaction"]})
        self.health.observations.clock = lambda: now + 5
        others = {name: value for name, value in self.VALVE_FIELDS.items() if name != "window_override"}
        self.health.observe_fields({"ieee": self.VALVE, "observedAtMs": (now + 5) * 1000, "fields": others})
        row = self.snapshot(now + 5, now + 5)
        self.assertEqual(row["configure"]["status"], "awaiting_report")
        self.health.configure["finishedAt"] = now - 1000  # past 15 min, inside the 1 h report interval
        self.assertEqual(self.snapshot(now + 5, now + 5)["configure"]["status"], "awaiting_report")
        self.health.observe_fields({"ieee": self.VALVE, "observedAtMs": (now + 5) * 1000,
                                    "fields": {"window_override": False}})
        self.assertEqual(self.snapshot(now + 5, now + 5)["configure"]["status"], "reporting_restored")


class ContactTestTest(unittest.TestCase):
    LEFT = "0x00158d000272623b"
    DOOR = "0x00158d0002518c83"

    def setUp(self):
        import tempfile
        from pathlib import Path
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name, "contacts.json")
        self.health = self.make()

    def tearDown(self):
        self.folder.cleanup()

    def make(self):
        health = DeviceHealth("lzig", None, {}, contacts_path=self.path)
        health.seeded = True  # No journal threads in tests.
        left, door = device(self.LEFT, "MCCGQ11LM", FULL), device(self.DOOR, "MCCGQ11LM", FULL)
        left["friendly_name"], door["friendly_name"] = "balcony window left", "balcony door"
        plug = device("0xa4c1384cac03c4d4", "TS011F_plug_1", ["genOnOff"], "Router")
        plug["friendly_name"] = "tv"
        health.observe_registry([left, door, plug])
        return health

    @staticmethod
    def journal(*lines):
        import json
        return mock.Mock(returncode=0, stdout="".join(
            json.dumps({"MESSAGE": list(text.encode()), "__REALTIME_TIMESTAMP": str(at * 1_000_000)}) + "\n"
            for at, text in lines))

    @staticmethod
    def report(name, value):
        return (f"\x1b[34mdebug\x1b[39m: z2m: Received Zigbee message from '{name}', type 'attributeReport', "
                f"cluster 'genOnOff', data '{{\"onOff\":{value}}}' from endpoint 1 with groupID 0")

    def scan(self, result, now):
        with mock.patch("subprocess.run", return_value=result) as run:
            self.assertTrue(self.health.scan_contacts(now))
        return run.call_args[0][0]

    def status(self, now):
        rows = {row["id"]: row for row in self.health.snapshot(True, True, now)["devices"]}
        return rows

    def test_interview_without_a_later_transition_needs_a_test(self):
        now = 2_000_000_000
        command = self.scan(self.journal(
            (now - 9000, self.report(self.LEFT, 1)),  # logged under its IEEE before the rename
            (now - 8000, f"info: zh:controller: Interview for '{self.LEFT}' started"),
            (now - 7000, self.report("balcony door", 0)),
            (now - 6000, self.report("tv", 1)),
        ), now)
        self.assertIn("7 days ago", command)
        with mock.patch.object(self.health, "contact_events", return_value={}):
            rows = self.status(now)
        left = rows[self.LEFT]
        self.assertEqual(left["status"], "contact_test_needed")
        self.assertEqual(left["contactTransition"], {"at": now - 9000, "closed": False})
        self.assertEqual(left["lastInterviewAt"], now - 8000)
        # A door with an old transition and no interview is not flagged however long it stays shut.
        self.assertEqual(rows[self.DOOR]["status"], "registered")
        self.assertIsNone(rows["0xa4c1384cac03c4d4"]["contactTransition"])
        self.assertNotIn("0xa4c1384cac03c4d4", self.health.contacts.devices)

        command = self.scan(self.journal((now + 30, self.report("balcony window left", 0))), now + 60)
        self.assertIn(f"@{now - 60}", command)
        with mock.patch.object(self.health, "contact_events", return_value={}):
            left = self.status(now + 60)[self.LEFT]
        self.assertEqual(left["status"], "registered")
        self.assertEqual(left["contactTransition"], {"at": now + 30, "closed": True})

        # The evidence survives an API restart, and the next scan continues where it stopped.
        self.health = self.make()
        self.assertEqual(self.health.contacts.device(self.LEFT)["transition"]["at"], now + 30)
        command = self.scan(mock.Mock(returncode=1, stdout=""), now + 120)
        self.assertIn(f"@{now}", command)

    def test_failed_journal_read_keeps_the_scan_position(self):
        with mock.patch("subprocess.run", return_value=mock.Mock(returncode=2, stdout="")):
            self.assertFalse(self.health.scan_contacts(2_000_000_000))
        self.assertIsNone(self.health.contacts.scanned_to)


if __name__ == "__main__":
    unittest.main()
