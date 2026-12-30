"""Bounded local service diagnostics for the read-only Home API."""

from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import threading
import time


SERVICES = {
    "home-api.service": ("Home API", True),
    "zigbee2mqtt.service": ("Zigbee2MQTT", False),
    "hue.service": ("Hue automation", False),
    "mosquitto.service": ("MQTT broker", False),
    "influxdb.service": ("InfluxDB", False),
    "influx_mqtt.service": ("MQTT to InfluxDB", True),
    "heat_cut.service": ("Heat Cut", True),
    "bathroom.service": ("Bathroom automation", True),
    "pc_power.service": ("PC Power", True),
    "telemetry-policy.service": ("Telemetry policy", True),
    "home-api-gateway.service": ("Home API gateway", True),
    "home-web.service": ("Home Webapp", True),
    "home-3d.service": ("Home 3D", True),
    "agent-runner.service": ("Agents", True),
}
WINDOW = 86400
INTERVAL = 30
FIRST_READ_TIMEOUT = 60  # A day of the journal takes several seconds.
OVERLAP = 10  # Seconds read twice, so that no line between two reads is missed.
CGROUP = Path("/sys/fs/cgroup")


def systemd_info(user):
    units = [unit for unit, (_, local) in SERVICES.items() if local == user]
    properties = ("Id", "ActiveState", "ControlGroup", "InvocationID", "NRestarts")
    command = ["systemctl"] + (["--user"] if user else [])
    output = subprocess.run(
        [*command, "show", *["-p" + key for key in properties], "--", *units],
        capture_output=True, text=True, timeout=4, check=False,
    )
    return {
        row["Id"]: row for group in output.stdout.split("\n\n")
        if (row := dict(line.split("=", 1) for line in group.splitlines() if "=" in line)).get("Id") in units
    }


def counters(group):
    if not group or not group.startswith("/"):
        return None, None
    path = CGROUP / group.lstrip("/")
    try:
        cpu = int(dict(line.split() for line in (path / "cpu.stat").read_text().splitlines())["usage_usec"])
    except (OSError, KeyError, ValueError):
        cpu = None
    try:
        memory = int((path / "memory.current").read_text())
    except (OSError, ValueError):
        memory = None
    return cpu, memory


def scope_units(user):
    return {unit for unit, (_, local) in SERVICES.items() if local == user}


def read_journal(user, since, timeout=5):
    """The restart lines since a time, or None when the journal could not be read."""
    units = scope_units(user)
    command = ["journalctl"] + (["--user"] if user else [])
    for unit in sorted(units):
        command += ["-u", unit]
    args = [*command, "--since", "@" + str(since), "--no-pager", "-o", "json",
            "-g", "Scheduled restart job|Main process exited|heap out of memory|Failed with result"]
    try:
        output = subprocess.run(args, text=True, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        if user:
            return None
        # Restrict the fallback to systemd lifecycle events so chatty units
        # cannot prevent CPU, memory and HTTP diagnostics from being sampled.
        try:
            output = subprocess.run([*args, "_PID=1"], text=True, capture_output=True,
                                    timeout=2, check=False)
        except subprocess.TimeoutExpired:
            return None
    if output.returncode not in (0, 1):
        return None
    rows = []
    for line in output.stdout.splitlines():
        try:
            row = json.loads(line)
            unit = next((row.get(key) for key in ("UNIT", "USER_UNIT", "_SYSTEMD_UNIT", "_SYSTEMD_USER_UNIT")
                         if isinstance(row.get(key), str) and row[key] in units), None)
            ts = int(row["__REALTIME_TIMESTAMP"]) // 1000000
        except (ValueError, KeyError, TypeError):
            continue
        msg = row.get("MESSAGE", "")
        if unit and isinstance(msg, str):
            rows.append((row.get("__CURSOR"), ts, unit, msg))
    return rows


def find_restarts(user, rows):
    events = {unit: [] for unit in scope_units(user)}
    reasons = {}
    for _, ts, unit, msg in rows:
        if "heap out of memory" in msg.lower():
            reasons[unit] = (ts, "JavaScript heap exhausted")
        elif "Main process exited" in msg or "Failed with result" in msg:
            old_ts, old = reasons.get(unit, (0, ""))
            if old == "JavaScript heap exhausted" and ts - old_ts < 30:
                continue
            status = re.search(r"status=([0-9]{1,3})(?:/([A-Z]{2,12}))?", msg)
            if status:
                reasons[unit] = (ts, f"Process exited with status {status[1]}" +
                                 (f" ({status[2]})" if status[2] else ""))
            elif "Failed with result" in msg:
                result = re.search(r"'(exit-code|signal|core-dump|timeout|watchdog|oom-kill|start-limit-hit)'", msg)
                if result and (not old or ts - old_ts > 30):
                    reasons[unit] = (ts, f"systemd reported {result[1]}")
        elif "Scheduled restart job" in msg:
            last, reason = reasons.pop(unit, (0, ""))
            events[unit].append({"at": ts, "reason": reason if ts - last <= 600 else "Reason unavailable"})
    return events


def restart_events(user, now):
    rows = read_journal(user, now - WINDOW)
    return {} if rows is None else find_restarts(user, rows)


class RestartLog:
    """Reads the whole window once, then only what the journal added since."""

    def __init__(self, user):
        self.user = user
        self.rows = {}
        self.read_until = None

    def events(self, now):
        first = self.read_until is None
        since = now - WINDOW if first else max(now - WINDOW, min(self.read_until, now) - OVERLAP)
        rows = read_journal(self.user, since, FIRST_READ_TIMEOUT if first else 5)
        if rows is None:
            return {}
        self.read_until = now
        self.rows.update((row[0], row) for row in rows)
        self.rows = {cursor: row for cursor, row in self.rows.items() if row[1] >= now - WINDOW}
        return find_restarts(self.user, self.rows.values())


def http_probe(label, port, path):
    start = time.monotonic()
    status = None
    error = None
    with closing(HTTPConnection("127.0.0.1", port, timeout=2)) as conn:
        try:
            conn.request("GET", path)
            status = conn.getresponse().status
        except TimeoutError:
            error = "Timed out"
        except (OSError, HTTPException):
            error = "Connection failed"
    return {"name": label, "status": status, "ok": status is not None and 200 <= status < 300,
            "ms": round((time.monotonic() - start) * 1000), "error": error}


class ServiceHealth:
    def __init__(self, path, api_port):
        self.path = path
        self.probes = [("Home API health", api_port, "/healthz"),
                       ("Zigbee2MQTT web", 8030, "/"), ("InfluxDB health", 8086, "/health")]
        self.previous = {}
        self.restarts = RestartLog(False), RestartLog(True)
        self.latest = None
        self.done = threading.Event()
        self.worker = threading.Thread(target=self.monitor, daemon=True)

    def start(self):
        self.worker.start()

    def stop(self):
        self.done.set()
        self.worker.join(timeout=3)

    def snapshot(self):
        return self.latest or {"observedAt": None, "services": [], "http": []}

    def monitor(self):
        while not self.done.is_set():
            try:
                self.latest = self.collect()
            except (OSError, sqlite3.Error, subprocess.SubprocessError):
                print("Service health sample unavailable", flush=True)
            self.done.wait(INTERVAL)

    def collect(self):
        now = int(time.time())
        statuses = systemd_info(False) | systemd_info(True)
        events = self.restarts[0].events(now) | self.restarts[1].events(now)
        services = []
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS samples (unit TEXT, at INTEGER, cpu REAL, memory INTEGER, PRIMARY KEY(unit, at))")
            db.execute("DELETE FROM samples WHERE at <= ?", (now - WINDOW,))
            for unit, (name, _) in SERVICES.items():
                info = statuses.get(unit, {})
                cpu = None
                used, memory = counters(info.get("ControlGroup"))
                invocation = info.get("InvocationID")
                clock = time.monotonic()
                old = self.previous.pop(unit, None)
                if used is not None and invocation:
                    self.previous[unit] = invocation, clock, used
                    if old and invocation == old[0] and 0 < clock - old[1] <= 90 and used >= old[2]:
                        cpu = round((used - old[2]) / ((clock - old[1]) * 10000), 1)
                if cpu is not None or memory is not None:
                    db.execute("INSERT OR REPLACE INTO samples VALUES (?, ?, ?, ?)", (unit, now, cpu, memory))
                cpu_avg, memory_avg, samples = db.execute(
                    "SELECT AVG(cpu), AVG(memory), COUNT(*) FROM samples WHERE unit = ?", (unit,)).fetchone()
                journal = events.get(unit)
                restarts = info.get("NRestarts", "")
                services.append({
                    "name": name, "state": info.get("ActiveState", "unknown"), "cpuPct": cpu,
                    "cpuAvgPct": round(cpu_avg, 1) if cpu_avg is not None else None, "memoryBytes": memory,
                    "memoryAvgBytes": int(memory_avg) if memory_avg is not None else None, "samples": samples,
                    "restartCount": len(journal) if journal is not None else None,
                    "systemdRestarts": int(restarts) if restarts.isdigit() else None,
                    "recentRestarts": list(reversed(journal[-3:])) if journal else [],
                })
        return {"observedAt": now, "intervalSeconds": INTERVAL, "services": services,
                "http": [http_probe(*probe) for probe in self.probes]}
