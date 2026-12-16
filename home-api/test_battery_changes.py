import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from battery_changes import BatteryChanges, event_time
from battery_detection import DAY, SCAN_INTERVAL, BatteryDetection, influx_stamp, voltage_steps
from state import RequestError


DEVICE = ("zigbee", "0x00158d0001e7a12b")
WEATHER = ("zigbee", "0xa4c138d7bd6548ba")
NOW = int(datetime(2026, 12, 12, 18, tzinfo=timezone.utc).timestamp())
INVENTORY = {
    "devices": [{"transport": transport, "id": device, "profile": profile}
                for (transport, device), profile in ((DEVICE, "coin"), (WEATHER, "aaa"))],
    "profiles": {"coin": {"cell": "CR2032", "cell_count": 1}, "aaa": {"cell": "AAA", "cell_count": 2}},
}


class BatteryChangeTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / "state.db"
        self.changes = self.open()

    def open(self):
        db = sqlite3.connect(self.database)
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        return BatteryChanges(SimpleNamespace(db=db, changed=threading.Condition(), clock=lambda: NOW), INVENTORY)

    def body(self, action="record", identity=DEVICE, **fields):
        return {"action": action, "requestId": str(uuid4()), "transport": identity[0], "deviceId": identity[1],
                "date": "2026-12-10", "time": "11:12:13", "zone": "Europe/Berlin", **fields}

    def history(self, identity=DEVICE):
        return self.changes.snapshot()[1].get(identity, [])

    def step(self, verified=True):
        # Typical downward drift followed by a clear and sustained step.
        curve = [2.91, 2.87, 2.84, 2.80, 2.76, 3.13, 3.12, 3.11]
        points = [(NOW - (9 - i) * DAY, value) for i, value in enumerate(curve)]
        return next(voltage_steps(points, verified, "Europe/Berlin"))

    def test_record_retry_and_restart_and_date_only_correction(self):
        request = self.body(brand="Panasonic")
        result = self.changes.submit(request)
        self.assertEqual(self.changes.submit(request), result)
        with self.assertRaises(RequestError):
            self.changes.submit({**request, "brand": "Grundig"})
        self.changes = self.open()
        self.assertEqual(self.changes.submit(request), result)
        row, = self.history()
        self.assertEqual(row["time"], "11:12:13")
        self.assertEqual(datetime.fromtimestamp(row["effectiveAt"], timezone.utc).hour, 10)
        self.assertEqual(row["cells"], {"format": "CR2032", "count": 1, "brand": "Panasonic"})
        self.changes.submit(self.body("correct", eventId=result["id"], time=None))
        self.assertIsNone(self.history()[0]["time"])
        self.changes.submit(self.body("remove", eventId=result["id"]))
        self.assertEqual(self.history(), [])

    def test_presets_are_seeded_and_edits_do_not_rewrite_old_cells(self):
        presets = self.changes.snapshot()[0]
        self.assertEqual(len(presets), 3)
        amazon = next(p for p in presets if p["id"] == "amazon-basics-800")
        self.assertIsNone(amazon["format"])
        self.changes.submit(self.body("preset", presetId=amazon["id"], format="AAA",
                                      brand="Amazon Basics", chemistry="NiMH", rechargeable=True,
                                      nominalV=1.2, capacityMah=800))
        new_preset = self.changes.submit(self.body("preset", format="AA", brand="Spares", capacityMah=2400))
        self.changes.submit(self.body(identity=WEATHER, brand="Amazon Basics", chemistry="NiMH",
                                      rechargeable=True, nominalV=1.2, capacityMah=800))
        self.changes.submit(self.body("preset", presetId=amazon["id"], format="AAA",
                                      brand="Amazon Basics", capacityMah=900))
        self.changes = self.open()
        self.assertEqual(self.history(WEATHER)[0]["cells"]["capacityMah"], 800)
        self.assertTrue(any(p["id"] == new_preset["id"] for p in self.changes.snapshot()[0]))

    def test_automatic_record_deduplicates_and_manual_record_takes_precedence(self):
        step = self.step()
        self.changes.detect(DEVICE, step)
        self.changes.detect(DEVICE, step)
        auto, = self.history()
        self.assertEqual((auto["source"], auto["status"]), ("automatic", "recorded"))
        self.changes.submit(self.body(date="2026-12-08", time=None))
        row, = self.history()
        self.assertEqual(row["source"], "manual")
        self.changes.detect(DEVICE, step)
        self.assertEqual(len(self.history()), 1)

    def test_candidate_can_be_confirmed_or_dismissed_without_resurrection(self):
        step = self.step(False)
        self.changes.detect(DEVICE, step)
        candidate, = self.history()
        self.assertEqual(candidate["status"], "candidate")
        self.changes.submit(self.body("dismiss", eventId=candidate["id"]))
        self.changes = self.open()
        self.changes.detect(DEVICE, self.step())
        self.assertEqual(self.history(), [])
        self.changes.detect(WEATHER, step)
        candidate, = self.history(WEATHER)
        self.changes.submit(self.body("confirm", WEATHER, eventId=candidate["id"]))
        confirmed, = self.history(WEATHER)
        self.assertEqual((confirmed["status"], confirmed["source"]), ("recorded", "confirmed"))

    def test_detector_rejects_flat_rebound_sparse_and_duplicate_reports(self):
        for curve in ([3.005, 3.025] * 6,
                      [2.91, 2.87, 2.84, 2.80, 2.76, 3.13, 2.78, 2.76],
                      [2.5] * 5 + [2.8, 2.5, 2.8]):
            points = [(NOW - (12 - i) * DAY, value) for i, value in enumerate(curve)]
            self.assertEqual(list(voltage_steps(points, True, "Europe/Berlin")), [])
        self.assertEqual(list(voltage_steps([(NOW - i * 60, 2.8) for i in range(120)], True, "Europe/Berlin")), [])
        self.assertEqual(self.step()["confidence"], "high")
        self.assertEqual(self.step(False)["confidence"], "possible")

    def test_influx_fractional_precision_and_one_bad_row_do_not_block_detection(self):
        samples = ["2026-12-12T12:35:23.54Z", "2026-12-12T12:35:23.5Z",
                   "2026-12-12T12:35:23.540810123Z", "2026-12-12T13:35:23.54+01:00"]
        self.assertEqual(len({influx_stamp(stamp) for stamp in samples}), 1)
        detector = BatteryDetection(self.changes, {}, None, {})
        curve = [2910, 2870, 2840, 2800, 2760, 3130, 3120, 3110]
        rows = [{"result": "direct", "name": DEVICE[1], "_time": f"2026-12-{day:02d}T12:35:23.54Z",
                 "_value": value} for day, value in enumerate(curve, start=3)]
        rows.insert(3, {**rows[0], "_time": "malformed"})
        detector.load = lambda: iter(rows)
        summary, candidates = detector.evaluate()
        self.assertEqual(summary["rejectedRows"], 1)
        self.assertEqual(summary["reports"], 8)
        self.assertEqual(summary["highConfidenceMatches"], 1)
        self.assertEqual(candidates[0][0], DEVICE)
        self.assertEqual(self.history(), [])
        detector.scan()
        self.assertEqual(self.history()[0]["source"], "automatic")

    def test_scheduled_scan_waits_after_api_restart(self):
        detector = BatteryDetection(self.changes, {}, None, {})
        self.assertEqual(detector.initial_delay(), 0)
        self.changes.mark_scan_complete()
        self.changes = self.open()
        self.changes.state.clock = lambda: NOW + DAY
        detector = BatteryDetection(self.changes, {}, None, {})
        self.assertEqual(detector.initial_delay(), SCAN_INTERVAL - DAY)
        self.changes.state.clock = lambda: NOW + 4 * DAY
        self.assertEqual(detector.initial_delay(), 0)

    def test_rejects_nonexistent_local_time_and_preserves_dst_fold(self):
        now = int(datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp())
        with self.assertRaises(RequestError):
            event_time(self.body(date="2026-03-29", time="02:15:00"), now)
        first = event_time(self.body(date="2026-10-25", time="02:15:00", offsetSeconds=7200), now)
        second = event_time(self.body(date="2026-10-25", time="02:15:00", offsetSeconds=3600), now)
        self.assertEqual(second[3] - first[3], 3600)


if __name__ == "__main__":
    unittest.main()
