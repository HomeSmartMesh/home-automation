"""Provision a read token for Home Console's Influx bucket."""

import json
import os
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener


def main():
    config_path = Path.home() / ".config/home-automation-api/config.json"
    key_path = config_path.with_name("influx-read-token")
    if key_path.exists():
        print("Socket history token already provisioned")
        return
    settings = json.loads(config_path.read_text(encoding="utf-8")).get("socket_history")
    if not settings:
        settings = {"url": "http://127.0.0.1:8086", "org": "hsm", "bucket": "mqtt"}
    admin = os.environ.get("INFLUXDB_TOKEN")
    if not admin:
        raise SystemExit("Set INFLUXDB_TOKEN in the provisioning environment")
    direct = build_opener(ProxyHandler({}))

    def request(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        url = settings["url"].rstrip("/") + "/api/v2/" + path
        with direct.open(Request(url, data=data, headers={
            "Authorization": "Token " + admin, "Content-Type": "application/json",
        }), timeout=8) as response:
            return json.load(response)

    buckets = request("buckets?" + urlencode({"name": settings["bucket"], "org": settings["org"]}))["buckets"]
    if len(buckets) != 1:
        raise SystemExit("Expected one Influx bucket for socket history")
    bucket = buckets[0]
    scoped = request("authorizations", {
        "orgID": bucket["orgID"],
        "description": "Home Console socket history (read only)",
        "permissions": [{"action": "read", "resource": {
            "type": "buckets", "id": bucket["id"], "orgID": bucket["orgID"],
        }}],
    })["token"]
    with key_path.open("x", encoding="utf-8", opener=lambda path, flags: os.open(path, flags, 0o600)) as file:
        file.write(scoped + "\n")
    print("Provisioned a read-only token for socket history")


if __name__ == "__main__":
    main()
