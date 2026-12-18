#!/bin/sh
set -eu
umask 077

repo=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
runtime="$HOME/.local/share/influx-mqtt"
previous=$(readlink -f "$runtime/current")
python="$repo/py/influx/venv/bin/python"
extensions="$HOME/.local/share/zigbee2mqtt-staging/2.14.4/live-data/external_extensions"
observer=telemetry_observer.js
test "$(hostname)" = silent
test -r "$previous/py/influx/config_silent.json"
test -d "$extensions"

candidate=$(mktemp -d "$runtime/releases/telemetry.XXXXXXXX")
cp -a "$previous/." "$candidate/"
install -m 0600 "$repo/py/influx/influx_client.py" "$repo/py/influx/telemetry_storage.py" "$repo/py/influx/field_types.py" "$candidate/py/influx/"
install -m 0600 "$repo/telemetry-policy.yaml" "$repo/devices.yaml" "$candidate/"
install -m 0600 "$repo/py/influx/config_silent.json" "$candidate/py/influx/"
test -r "$candidate/py/influx/.env"
"$python" -m py_compile "$candidate/py/influx/influx_client.py" "$candidate/py/influx/telemetry_storage.py" "$candidate/py/influx/field_types.py"
if [ -e "$extensions/$observer" ]; then
    cp -p "$extensions/$observer" "$candidate/observer.before.js"
fi
started=$(date +%s)
install -m 0600 "$repo/zigbee2mqtt/$observer" "$extensions/$observer"
mosquitto_pub -h localhost -t lzig/bridge/request/restart -n

"$python" - "$started" <<'PY'
import json
import subprocess
import sys
import time

for _ in range(24):
    received = subprocess.run(["mosquitto_sub", "-h", "localhost", "-W", "2", "-C", "1",
                              "-t", "lzig/telemetry/observer"], capture_output=True, text=True)
    if received.returncode == 0:
        heartbeat = json.loads(received.stdout)
        if heartbeat.get("version") == 1 and heartbeat["observedAtMs"] >= int(sys.argv[1]) * 1000:
            break
    time.sleep(2)
else:
    raise SystemExit("New observer heartbeat missing, collector was left on its prior release")
PY

ln -s "$candidate" "$runtime/current.telemetry-next"
mv -T "$runtime/current.telemetry-next" "$runtime/current"
if ! systemctl --user restart influx_mqtt.service || ! systemctl --user is-active --quiet influx_mqtt.service; then
    ln -s "$previous" "$runtime/current.telemetry-revert"
    mv -T "$runtime/current.telemetry-revert" "$runtime/current"
    systemctl --user restart influx_mqtt.service
    exit 1
fi

printf 'Writer release %s; rollback %s\n' "$candidate" "$previous"
