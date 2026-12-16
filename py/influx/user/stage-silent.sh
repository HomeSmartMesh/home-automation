#!/bin/sh
# Stage a reviewed writer while leaving the production collector running.
set -eu
umask 077

[ "$(id -un)" = wass ] && [ "$(hostname)" = silent ] || {
    echo 'Run as wass on Silent.' >&2
    exit 1
}
[ "$#" -eq 1 ] || { echo 'Usage: sh stage-silent.sh /path/to/reviewed/influx_client.py' >&2; exit 2; }
source_dir="$HOME/raspi/py/influx"
runtime="$HOME/.local/share/influx-mqtt"
units="$HOME/.config/systemd/user"
logs="$HOME/.local/state/influx-mqtt"
unit=influx_mqtt.service
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
writer="$1"

if [ "$(systemctl --user show "$unit" -p LoadState --value)" != not-found ] ||
   [ -e "$units/$unit" ] || [ -L "$units/$unit" ] ||
   [ -e "$runtime/current" ] || [ -L "$runtime/current" ]; then
    echo 'An existing user collector or runtime needs review before initial staging.' >&2
    exit 1
fi

install -d -m 0700 "$runtime" "$runtime/releases" "$logs"
install -d "$units"
test -r "$source_dir/.env"
test -x "$source_dir/venv/bin/python"

stage_release() {
    input=$1
    release=$(mktemp -d "$runtime/releases/$2.XXXXXXXX")
    target="$release/py/influx"
    install -d -m 0700 "$target"
    install -m 0600 "$input" "$target/influx_client.py"
    install -m 0600 "$source_dir/cfg.py" "$source_dir/mqtt.py" "$source_dir/utils.py" "$target/"
    install -m 0600 "$HOME/raspi/devices.yaml" "$release/devices.yaml"
    ln -s "$source_dir/.env" "$target/.env"
    "$source_dir/venv/bin/python" - "$source_dir/config_silent.json" "$target" "$logs" <<'PY'
import ast
import json
import sys
from pathlib import Path

from dateutil import parser
from dotenv import dotenv_values
from influxdb_client import InfluxDBClient, Point, WritePrecision
from paho.mqtt import client
import yaml

target = Path(sys.argv[2])
for source in target.glob("*.py"):
    ast.parse(source.read_bytes(), filename=str(source))
assert dotenv_values(target / ".env").get("INFLUXDB_TOKEN"), "No Influx writer credential in the existing collector environment"
yaml.safe_load((target.parents[1] / "devices.yaml").read_text())
config = json.loads(Path(sys.argv[1]).read_text())
assert "lzig/#" in config["mqtt"]["subscriptions"], "Expected the live Zigbee subscription"
config["log"]["logfile"] = str(Path(sys.argv[3]) / "influx_client_(date).log")
(target / "config_silent.json").write_text(json.dumps(config, indent=4) + "\n")
PY
    printf '%s\n' "$release"
}

previous=$(stage_release "$source_dir/influx_client.py" previous)
next=$(stage_release "$writer" battery)
ln -s "$previous" "$runtime/rollback"
ln -s "$next" "$runtime/current"
install -m 0644 "$script_dir/$unit" "$units/$unit"
systemd-analyze --user verify "$units/$unit"
systemctl --user daemon-reload
printf 'Staged %s, with rollback at %s. The user unit is disabled and inactive.\n' "$next" "$previous"
systemctl --user show "$unit" -p LoadState -p ActiveState -p UnitFileState
