from datetime import datetime
import json
from pathlib import Path
from queue import Queue
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from eurotronic_reconfigure import _configure_devices, _wait_for_reply
from valve_reports import summarize


class ValveRecoveryTest(unittest.TestCase):
    def test_only_matching_transaction_and_device_can_succeed(self):
        messages = Queue()
        messages.put({"transaction": "previous", "status": "ok", "data": {"id": "living heat"}})
        messages.put({"transaction": "current", "status": "ok", "data": {"id": "office heat"}})
        matching = {"transaction": "current", "status": "ok", "data": {"id": "living heat"}}
        messages.put(matching)
        self.assertEqual(_wait_for_reply(messages, "current", "living heat", 0.1), matching)

    def test_bridge_error_and_timeout_are_distinct(self):
        messages = Queue()
        rejection = {"transaction": "current", "status": "error", "error": "bind timeout"}
        messages.put(rejection)
        self.assertEqual(_wait_for_reply(messages, "current", "living heat", 0.1), rejection)
        self.assertIsNone(_wait_for_reply(messages, "current", "living heat", 0.01))

    def test_retained_reply_cannot_mask_live_bridge_error(self):
        class Client:
            def __init__(self, client_id):
                self.request = None

            def connect(self, *args, **kwargs):
                pass

            def loop_start(self):
                pass

            def loop_stop(self):
                pass

            def disconnect(self):
                pass

            def subscribe(self, topic, qos):
                self.on_subscribe(self, None, 1, [0])
                return 0, 1

            def publish(self, topic, payload, qos, retain):
                self.request = (topic, json.loads(payload), retain)
                response = {"transaction": self.request[1]["transaction"]}
                accepted = dict(response, status="ok", data={"id": "living heat"})
                failed = dict(response, status="error", error="not reachable")
                for message, retained in ((accepted, True), (failed, False)):
                    self.on_message(self, None, SimpleNamespace(
                        payload=json.dumps(message).encode(), retain=retained,
                    ))
                return SimpleNamespace(rc=0)

        modules = {name: ModuleType(name) for name in ("paho", "paho.mqtt", "paho.mqtt.client")}
        modules["paho"].mqtt = modules["paho.mqtt"]
        modules["paho.mqtt"].client = modules["paho.mqtt.client"]
        client = Client("test")
        modules["paho.mqtt.client"].Client = lambda client_id: client
        modules["paho.mqtt.client"].MQTT_ERR_SUCCESS = 0
        with patch.dict(sys.modules, modules):
            result, = _configure_devices(host="localhost", port=1883, base_topic="lzig",
                                         devices=["living heat"], timeout_s=0.1)
        topic, request, retained = client.request
        self.assertEqual(topic, "lzig/bridge/request/device/configure")
        self.assertEqual(request["id"], "living heat")
        self.assertFalse(retained)
        self.assertFalse(result.ok)
        self.assertEqual(result.payload["error"], "not reachable")

    def test_reports_require_an_inbound_thermostat_attribute_report(self):
        def line(seconds, device, kind, cluster, payload):
            return (f"[2026-12-09 19:05:{seconds:02d}] debug: z2m: Received Zigbee message "
                    f"from '{device}', type '{kind}', cluster '{cluster}', data '{payload}' "
                    "from endpoint 1 with groupID 0\n")

        with TemporaryDirectory() as directory:
            first = Path(directory) / "log1.log"
            second = Path(directory) / "log2.log"
            first.write_text(line(50, "living heat", "attributeReport", "hvacThermostat", '{"localTemp":2200}')
                             + line(59, "office heat", "attributeReport", "hvacThermostat", '{"localTemp":2200}'),
                             encoding="utf-8")
            second.write_text(line(10, "living heat", "attributeReport", "hvacThermostat", '{"localTemp":2200}')
                              + line(53, "living heat", "readResponse", "hvacThermostat", '{"localTemp":2300}')
                              + line(55, "living heat", "attributeReport", "genPowerCfg", '{"battery":70}')
                              + "[2026-12-09 19:05:58] MQTT publish: topic 'lzig/living heat' \n", encoding="utf-8")
            observed = summarize((first, second), "living heat")

        self.assertEqual(observed["observedThroughLocal"], datetime(2026, 12, 9, 19, 5, 59))
        self.assertEqual(observed["lastFrameLocal"], datetime(2026, 12, 9, 19, 5, 55))
        self.assertEqual(observed["lastThermostatReportLocal"], datetime(2026, 12, 9, 19, 5, 50))
        self.assertEqual(observed["maxObservedReportGapSeconds"], 40)
        self.assertEqual(observed["thermostatAttributes"], {"localTemp": 2})


if __name__ == "__main__":
    unittest.main()
