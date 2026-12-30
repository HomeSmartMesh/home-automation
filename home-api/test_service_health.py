import json
import subprocess
import unittest
from unittest.mock import patch

import service_health
from service_health import RestartLog, WINDOW, restart_events

NOW = 1_800_000_000
UNIT = "zigbee2mqtt.service"


def line(at, message, cursor=None):
    return json.dumps({"UNIT": UNIT, "__REALTIME_TIMESTAMP": str(at * 1000000),
                       "__CURSOR": cursor or f"{at}-{message}", "MESSAGE": message})


class Journal:
    """Stands in for journalctl and returns the lines since the time it is asked for."""

    def __init__(self, *lines):
        self.lines = list(lines)
        self.calls = []
        self.fail = []

    def __call__(self, args, timeout, **_):
        since = int(args[args.index("--since") + 1][1:])
        self.calls.append((since, timeout, "_PID=1" in args))
        failure = self.fail.pop(0) if self.fail else None
        if failure == "timeout":
            raise subprocess.TimeoutExpired(args, timeout)
        found = [text for text in self.lines if int(json.loads(text)["__REALTIME_TIMESTAMP"]) >= since * 1000000]
        return subprocess.CompletedProcess(args, 2 if failure else 0 if found else 1, "\n".join(found), "")


class RestartLogTest(unittest.TestCase):
    def use(self, *lines):
        journal = Journal(*lines)
        patcher = patch.object(service_health.subprocess, "run", journal)
        patcher.start()
        self.addCleanup(patcher.stop)
        return journal, RestartLog(False)

    def test_reads_the_window_once_and_then_only_new_lines(self):
        journal, log = self.use()
        for step in (0, 30, 60):
            self.assertEqual(log.events(NOW + step)[UNIT], [])
        self.assertEqual([since for since, _, _ in journal.calls], [NOW - WINDOW, NOW - 10, NOW + 20])
        self.assertEqual([timeout for _, timeout, _ in journal.calls], [60, 5, 5])

    def test_overlap_counts_a_restart_once_and_the_window_drops_it(self):
        journal, log = self.use(line(NOW - 5, "Scheduled restart job, restart counter is at 1."))
        self.assertEqual(len(log.events(NOW)[UNIT]), 1)
        self.assertEqual(len(log.events(NOW + 1)[UNIT]), 1)
        self.assertEqual(log.events(NOW + WINDOW)[UNIT], [])

    def test_a_reason_from_an_earlier_read_belongs_to_the_later_restart(self):
        journal, log = self.use(line(NOW - 20, "FATAL ERROR: JavaScript heap out of memory"),
                                line(NOW - 15, "Main process exited, code=dumped, status=6/ABRT"))
        log.events(NOW)
        journal.lines.append(line(NOW + 5, "Scheduled restart job, restart counter is at 1."))
        self.assertEqual(log.events(NOW + 30)[UNIT], [{"at": NOW + 5, "reason": "JavaScript heap exhausted"}])

    def test_a_failed_read_is_unknown_and_loses_no_lines(self):
        journal, log = self.use()
        log.events(NOW)
        journal.lines.append(line(NOW + 20, "Scheduled restart job, restart counter is at 1."))
        journal.fail = ["error"]
        self.assertEqual(log.events(NOW + 30), {})
        self.assertEqual(len(log.events(NOW + 60)[UNIT]), 1)

    def test_a_slow_first_read_falls_back_to_systemd_lines(self):
        journal, log = self.use(line(NOW - 50, "Scheduled restart job, restart counter is at 1."))
        journal.fail = ["timeout"]
        self.assertEqual(len(log.events(NOW)[UNIT]), 1)
        self.assertEqual([systemd_only for _, _, systemd_only in journal.calls], [False, True])

    def test_restart_events_still_reads_the_whole_window(self):
        journal, _ = self.use(line(NOW - 50, "Scheduled restart job, restart counter is at 1."))
        self.assertEqual(len(restart_events(False, NOW)[UNIT]), 1)
        self.assertEqual(journal.calls, [(NOW - WINDOW, 5, False)])


if __name__ == "__main__":
    unittest.main()
