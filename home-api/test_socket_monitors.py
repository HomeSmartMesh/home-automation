import json
import tempfile
import unittest
from pathlib import Path

from socket_history import HOUR, power_trend, total_energy
from state import HomeState, RequestError


class SocketMonitorsTest(unittest.TestCase):
    def test_energy_units_and_reset_coverage(self):
        end = 24 * HOUR
        counters = {hour * HOUR: 60000 + hour * 600 for hour in range(25)}
        self.assertEqual(total_energy(counters, end, 24, "wmin"), {"kWh": 0.24, "partial": False})
        self.assertEqual(total_energy({time: value / 60000 for time, value in counters.items()},
                                      end, 24, "kwh"), {"kWh": 0.24, "partial": False})

        reset = {stamp: value if stamp < 12 * HOUR else value - 65000 for stamp, value in counters.items()}
        self.assertEqual(total_energy(reset, end, 24, "wmin"), {"kWh": 0.23, "partial": True})
        self.assertIsNone(total_energy({0: 0, end: 100}, end, 24, "kwh"))

    def test_trend_needs_variation_and_preserves_missing_hours(self):
        end = 24 * HOUR
        calm = {end: 12, end - HOUR: 12, end - 2 * HOUR: 13}
        self.assertEqual(power_trend(calm, end), [])
        changed = {**calm, end - 2 * HOUR: 900, end - 4 * HOUR: 300}
        self.assertEqual(power_trend(changed, end)[-5:], [300, None, 900, 12, 12])

    def test_monitoring_reads_distinct_sources_without_exposing_relay_controls(self):
        with tempfile.TemporaryDirectory() as work:
            config = json.loads(Path(__file__).with_name("config.silent.json").read_text())
            state = HomeState(config, Path(work) / "state.db", lambda *args: False)
            try:
                state.broker_status(True)
                state.observe("lzig/washing machine socket", {"power": 1700, "state": "ON"}, False)
                state.observe("shellies/microwave/relay/0", "overpower", True)
                state.observe("shellies/dishwasher/relay/0/power", 24.7, False)
                meters = {item["id"]: item for item in state.snapshot()["socketMeters"]}
                self.assertEqual(meters["washing-machine"]["powerW"]["value"], 1700)
                self.assertEqual(meters["dishwasher"]["powerW"]["value"], 24.7)
                self.assertEqual(meters["microwave"]["relayStatus"]["value"], "overpower")
                self.assertFalse(meters["microwave"]["relayStatus"]["fresh"])
                self.assertFalse(meters["fridge"]["configured"])
                with self.assertRaises(RequestError):
                    state.submit("test", {"requestId": "c1b65adb-9bb4-4815-9121-41c8290595aa",
                                          "entityId": "washing-machine", "value": False})
            finally:
                state.db.close()
