#!/bin/sh
set -eu

lighting=keep
heating=keep
refresh=false
for option in "$@"; do
    case "$option" in
        --refresh) refresh=true ;;
        --enable-lighting) lighting=true ;;
        --enable-heating) heating=true ;;
        --disable-heating) heating=false ;;
        --read-only) lighting=false; heating=false ;;
        *) printf '%s\n' 'Usage: sh user/update-lighting.sh [--refresh] [--enable-lighting] [--enable-heating|--disable-heating|--read-only]' >&2; exit 2 ;;
    esac
done
if [ "$lighting" = keep ] && [ "$heating" = keep ] && [ "$refresh" = false ]; then
    printf '%s\n' 'Select a control flag or --refresh before deploying.' >&2
    exit 2
fi

source_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
runtime="$HOME/.local/share/home-automation-api/runtime"
config="$HOME/.config/home-automation-api/config.json"
backup=$(mktemp -d "$HOME/.local/share/home-automation-api/before-lighting.XXXXXXXX")
files="server.py state.py hue_read.py lighting.py zigbee_health.py heating_control.py socket_history.py"
unit=home-automation-api.service

cp -p "$config" "$backup/config.json"
for file in $files; do
    if [ -f "$runtime/$file" ]; then cp -p "$runtime/$file" "$backup/$file"; fi
done

completed=false
rollback() {
    if [ "$completed" = true ]; then return; fi
    cp -p "$backup/config.json" "$config"
    for file in $files; do
        if [ -f "$backup/$file" ]; then cp -p "$backup/$file" "$runtime/$file"; fi
    done
    systemctl --user restart "$unit"
}
trap rollback EXIT

python3 - "$source_dir/config.silent.json" "$config" "$lighting" "$heating" <<'PY'
import json
import os
import sys
from pathlib import Path

template = json.loads(Path(sys.argv[1]).read_text())
path = Path(sys.argv[2])
config = json.loads(path.read_text())
outlets = {item["id"]: item for item in config.get("outlets", [])}
for record in template["outlets"]:
    outlets[record["id"]] = {**record, **outlets.get(record["id"], {})}
config.update(lighting_rooms=template["lighting_rooms"], outlets=list(outlets.values()),
              zigbee_base_topic=template["zigbee_base_topic"],
              heating_away_c=template["heating_away_c"],
              socket_monitors=template["socket_monitors"],
              socket_history=template["socket_history"])
rooms = {item["id"]: item for item in config.get("heating_rooms", [])}
for room in template["heating_rooms"]:
    rooms[room["id"]] = {**room, **rooms.get(room["id"], {}),
                         "presets": room["presets"], "control_step_c": room["control_step_c"]}
config["heating_rooms"] = list(rooms.values())
for key in ("presets", "control_step_c"):
    config["heating"][key] = template["heating"][key]
for key, value in zip(("allow_lighting_writes", "allow_heating_writes"), sys.argv[3:]):
    if value != "keep":
        config[key] = value == "true"
temporary = path.with_suffix(".lighting-next")
os.umask(0o077)
temporary.write_text(json.dumps(config, indent=2) + "\n")
temporary.replace(path)
PY

for file in $files; do
    install -m 644 "$source_dir/$file" "$runtime/$file.next"
    mv -f "$runtime/$file.next" "$runtime/$file"
done
systemctl --user restart "$unit"

python3 - "$config" <<'PY'
import json
import sys
import time
from pathlib import Path
from urllib.request import urlopen

config = json.loads(Path(sys.argv[1]).read_text())
url = f"http://127.0.0.1:{config['listen_port']}/api/home/v1/state"
for attempt in range(10):
    try:
        with urlopen(url, timeout=3) as response:
            snapshot = json.load(response)
        expected = [room["id"] for room in config["lighting_rooms"]]
        assert [room["id"] for room in snapshot["lightingRooms"]] == expected
        assert "pc" in [item["id"] for item in snapshot["outlets"]]
        assert len(snapshot["socketMeters"]) == len(config["socket_monitors"])
        assert snapshot["heatingAway"]["targetC"] == config["heating_away_c"]
        assert all("control" in room for room in snapshot["heatingRooms"])
        break
    except (OSError, ValueError, AssertionError, KeyError):
        if attempt == 9:
            raise
        time.sleep(1)
print("Verified lighting inventory, PC socket and heating controls through the loopback API.")
PY

completed=true
printf 'Rollback files saved in %s\n' "$backup"
