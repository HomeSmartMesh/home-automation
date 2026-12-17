import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from lighting import Lighting
from socket_history import DAY, HOUR, SocketHistory, energy_edges, energy_history, power_detail, power_trend, total_energy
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

    def test_power_detail_keeps_stored_points_and_window(self):
        end = 1_800_000_000 // 30 * 30
        points = {end - DAY - 30: 9.0, end - DAY: 1.0, end - DAY + 30: 412.04, end - 600: 85.0, end: 3.0}
        detail = power_detail(points, end)
        self.assertEqual(detail["start"], end - DAY)
        self.assertEqual(detail["offsets"], [0, 30, DAY - 600])
        self.assertEqual(detail["watts"], [1.0, 412.0, 85.0])

    def test_power_detail_query_caps_at_30_s_maxima_for_one_meter(self):
        meters = [{"id": "pc", "history_group": "lzig", "history_name": "pc socket", "energy_unit": "kwh"},
                  {"id": "tv", "history_group": "lzig", "history_name": "tv socket", "energy_unit": "kwh"}]
        history = SocketHistory(meters, {"bucket": "mqtt"}, Path("unused"))
        query = history.query(1_800_000_000, "24h", "pc")
        self.assertIn('every: 30s, fn: max, createEmpty: false, timeSrc: "_start"', query)
        self.assertIn('r._field == "power"', query)
        self.assertIn('"pc socket"', query)
        self.assertNotIn('"tv socket"', query)

    def test_trend_needs_variation_and_preserves_missing_hours(self):
        end = 24 * HOUR
        calm = {end: 12, end - HOUR: 12, end - 2 * HOUR: 13}
        self.assertEqual(power_trend(calm, end), [])
        changed = {**calm, end - 2 * HOUR: 900, end - 4 * HOUR: 300}
        self.assertEqual(power_trend(changed, end)[-5:], [300, None, 900, 12, 12])

    def test_energy_bars_reconcile_and_preserve_missing_zero_and_partial_buckets(self):
        end = int(datetime(2026, 12, 11, 10, tzinfo=timezone.utc).timestamp())
        daily = energy_edges(end, "30d")
        self.assertEqual(len(daily), 31)
        self.assertEqual(daily[-1], end // DAY * DAY)
        annual = energy_edges(end, "365d")
        self.assertEqual(annual[0], end - 365 * DAY)
        self.assertEqual(annual[-1], end)
        self.assertEqual(len(annual), 14)

        edge = 24 * HOUR
        total, bars = energy_history({
            **{stamp: 10 for stamp in range(0, edge, HOUR)},
            edge + HOUR: 12,
        }, [0, edge, 2 * edge, 3 * edge], "kwh", "30d")
        self.assertEqual(total, {"kWh": 2.0, "partial": True})
        self.assertEqual([bar["kWh"] for bar in bars], [1.0, 1.0, None])
        _, flat = energy_history({0: 42, HOUR: 42}, [0, HOUR, 2 * HOUR], "kwh", "30d")
        self.assertEqual([bar["kWh"] for bar in flat], [0.0, None])
        _, edge_bars = energy_history({stamp: 5 for stamp in range(annual[-1] - 12 * HOUR, end + HOUR, HOUR)},
                                     annual, "kwh", "365d")
        self.assertTrue(edge_bars[0]["partial"] and edge_bars[-1]["partial"])

    def test_socket_commands_require_allowlist_and_live_state(self):
        with tempfile.TemporaryDirectory() as work:
            config = json.loads(Path(__file__).with_name("config.silent.json").read_text())
            config["allow_lighting_writes"] = True
            sent = []

            def publish(topic, payload):
                sent.append((topic, payload))
                state.observe(topic.removesuffix("/set"), payload, False)
                return True

            state = HomeState(config, Path(work) / "state.db", publish)
            try:
                state.lighting = Lighting(state, None)
                state.broker_status(True)
                allowed = {meter["id"] for meter in state.snapshot()["socketMeters"] if meter["controllable"]}
                self.assertEqual(allowed, {"sonos-front", "sonos-rear", "wifi-mesh", "office-lifx", "poster"})
                for entity in {"tv", "routers-servers", "pc", "dishwasher", "microwave", "washing-machine", "dryer"}:
                    with self.assertRaises(RequestError) as rejected:
                        state.lighting.submit_socket({"id": entity, "on": False})
                    self.assertEqual(rejected.exception.status, 403)
                with self.assertRaises(RequestError) as unavailable:
                    state.lighting.submit_socket({"id": "sonos-front", "on": True})
                self.assertEqual(unavailable.exception.status, 409)
                self.assertEqual(sent, [])
                state.observe("lzig/sonos front socket", {"state": "OFF"}, False)
                result = state.lighting.submit_socket({"id": "sonos-front", "on": True})
                self.assertEqual(result["results"], [{"id": "sonos-front", "status": "confirmed"}])
                self.assertEqual(sent, [("lzig/sonos front socket/set", {"state": "ON"})])
            finally:
                state.db.close()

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
                self.assertTrue({"fridge", "freezer"}.isdisjoint(meters))
                sense = meters["fridge-freezer"]
                self.assertIs(sense["on"]["value"], True)
                self.assertEqual(sense["on"]["timestampSource"], "configuration")
                self.assertIsNone(sense["on"]["observedAt"])
                self.assertFalse(sense["on"]["fresh"])
                self.assertFalse(sense["controllable"])
                self.assertFalse(sense["writable"])
                self.assertIsNone(sense["powerW"]["value"])
                with self.assertRaises(RequestError):
                    state.submit("test", {"requestId": "c1b65adb-9bb4-4815-9121-41c8290595aa",
                                          "entityId": "washing-machine", "value": False})
            finally:
                state.db.close()
