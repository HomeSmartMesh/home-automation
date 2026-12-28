#!/usr/bin/env python3
"""Look at the home and this server once and print what is wrong, as JSON. Changes nothing. See README.md."""

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT.parent / "home-api"))
import service_health  # noqa: E402

service_health.WINDOW = 3600  # Reading a whole day of the journal takes seconds.

API = "http://127.0.0.1:8077/api/home/v1"
EXTRA_SERVICES = {  # Not on the Services page of the Home App. True is a user service.
    "home-mcp.service": ("Home MCP", True),
    "media-library.service": ("Media library", True),
    "media-library-drive.service": ("Drive mount of the media library", True),
    "photo-page.service": ("Photo page", True),
    "photo-page-drive.service": ("Drive mount of the photo page", True),
    "silent-dashboard.service": ("Dashboard of the server", True),
    "telegraf.service": ("Telegraf", False),
    "grafana-server.service": ("Grafana", False),
    "loki.service": ("Loki", False),
    "promtail.service": ("Promtail", False),
}
PROBES = [("Home API", 8077, "/healthz"), ("Zigbee2MQTT", 8030, "/"), ("InfluxDB", 8086, "/health"), ("Agents", 8095, "/healthz")]
DEVICE_KEYS = ["zigbee", "devices", "device:", "radiator:"]


def get(path):
    with urllib.request.urlopen(API + path, timeout=10) as reply:
        return json.load(reply)


def problem(key, text, urgent=False):
    return {"key": key, "text": text, "urgent": urgent}


def services(limits, states, restarts, probes, now):
    found = []
    for unit, (name, _) in service_health.SERVICES.items():
        state = states.get(unit, {}).get("ActiveState", "unknown")
        recent = [event for event in restarts.get(unit, []) if now - event["at"] < service_health.WINDOW]
        if len(recent) >= limits["restarts_per_hour"]:
            found.append(problem("restarts:" + unit, f"{name} keeps restarting ({recent[-1]['reason']})", True))
        elif state != "active":
            found.append(problem("service:" + unit, f"{name} is not running ({unit} is {state})", True))
    return found + [problem("answer:" + probe["name"], f"{probe['name']} does not answer ({probe['error'] or probe['status']})", True)
                    for probe in probes if not probe["ok"]]


def home(limits, expected, broker, health, batteries, now):
    """The problems of the home, and the kinds that cannot be seen at the moment."""
    found, silent = [], []
    for device in batteries["devices"]:
        percent = device["percent"]["value"]
        # Each recorded battery has its own key, so a new battery that runs low is a new problem.
        changed = next((change for change in device.get("changes", []) if change["status"] == "recorded"), None)
        if changed and (device["percent"].get("observedAt") or 0) < changed["effectiveAt"]:
            continue  # The value is from the old battery.
        if percent is not None and percent <= limits["battery_percent"] and device["name"] not in expected:
            found.append(problem("battery:" + device["id"] + (":" + changed["id"] if changed else ""),
                                 f"The battery of {device['name']} is low, {percent:g}%"))
    if not broker:
        return found + [problem("mqtt", "The Home API has no connection to MQTT", True)], DEVICE_KEYS
    if health["bridge"] == "offline":
        return found + [problem("zigbee", "Zigbee is offline", True)], DEVICE_KEYS[1:]
    for device in health["devices"]:
        if (device.get("radiatorHealth") or {}).get("alert"):
            found.append(problem("radiator:" + device["id"],
                                 f"The radiator of {device['name']} is hot although its valve should be closed", True))
        seen = device.get("lastSeenAt")
        if seen and device["name"] not in expected and now - seen > limits["silent_hours"] * 3600:
            silent.append(device)
    if len(silent) >= limits["silent_together"]:
        found.append(problem("devices", f"{len(silent)} Zigbee devices are silent: " + ", ".join(d["name"] for d in silent), True))
        return found, ["device:"]
    return found + [problem("device:" + device["id"], f"{device['name']} is silent since "
                            + time.strftime("%d.%m. %H:%M", time.localtime(device["lastSeenAt"]))) for device in silent], []


def server(limits):
    found = []
    disk = os.statvfs("/")
    used = 100 * (1 - disk.f_bavail / disk.f_blocks)
    if used > limits["disk_percent"]:
        found.append(problem("disk", f"The disk is {used:.0f}% full", True))
    memory = dict(line.split(":") for line in Path("/proc/meminfo").read_text().splitlines())
    free = 100 * int(memory["MemAvailable"].split()[0]) / int(memory["MemTotal"].split()[0])
    if free < limits["memory_free_percent"]:
        found.append(problem("memory", f"Only {free:.0f}% of the memory is available", True))
    if Path("/var/run/reboot-required").exists():
        found.append(problem("reboot", "Installed updates wait for a restart of the server"))
    return found


def main():
    config = json.loads((ROOT / "config.json").read_text())
    limits, now = config["limits"], int(time.time())
    service_health.SERVICES.update(EXTRA_SERVICES)
    states = service_health.systemd_info(False) | service_health.systemd_info(True)
    restarts = service_health.restart_events(False, now) | service_health.restart_events(True, now)
    found = server(limits) + services(limits, states, restarts, [service_health.http_probe(*probe) for probe in PROBES], now)
    try:
        at_home, unknown = home(limits, config["expected_silent"], get("/health")["brokerConnected"],
                                get("/device-health"), get("/batteries"), now)
    except (OSError, ValueError, KeyError, TypeError) as error:
        at_home = [problem("home-api", f"The device data of the Home API cannot be read ({type(error).__name__})", True)]
        unknown = ["mqtt", "battery:", *DEVICE_KEYS]
    print(json.dumps({"problems": found + at_home, "unknown": unknown}, indent=2))


if __name__ == "__main__":
    main()
