#!/bin/sh
set -eu

if [ "$#" -ne 2 ]; then
    printf '%s\n' 'Usage: sh user/install.sh /path/to/verified/caddy /path/to/wheels' >&2
    exit 2
fi

source_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
runtime="$HOME/.local/share/home-automation-api/runtime"
config="$HOME/.config/home-automation-api"
units="$HOME/.config/systemd/user"
install -d -m 700 "$runtime" "$config"
install -d "$units"
python3 -m venv "$runtime/.venv"
"$runtime/.venv/bin/python" -m pip install --no-index --find-links "$2" -r "$source_dir/requirements.txt"
install -m 644 "$source_dir/server.py" "$source_dir/app_release.py" "$source_dir/state.py" "$source_dir/outdoor_weather.py" "$source_dir/hue_read.py" "$source_dir/lighting.py" "$source_dir/retro_light.py" "$source_dir/zigbee_health.py" "$source_dir/zigbee_join.py" "$source_dir/window_drops.py" "$source_dir/warning_store.py" "$source_dir/devices.py" "$source_dir/roles.json" "$source_dir/attestation.py" "$source_dir/attestation-roots.pem" "$source_dir/agent_chat.py" "$source_dir/heating_control.py" "$source_dir/radiator_health.py" "$source_dir/socket_history.py" "$source_dir/room_history.py" "$source_dir/battery_monitor.py" "$source_dir/battery_changes.py" "$source_dir/battery_detection.py" "$source_dir/device_health.py" "$source_dir/battery-inventory.yaml" "$source_dir/../telemetry-policy.yaml" "$runtime/"
install -m 755 "$1" "$runtime/caddy"
if [ ! -e "$config/config.json" ]; then
    install -m 600 "$source_dir/config.silent.json" "$config/config.json"
fi
if [ ! -e "$config/environment" ]; then
    install -m 600 "$source_dir/user/silent.env.example" "$config/environment"
fi
if [ ! -e "$config/Caddyfile" ]; then
    install -m 600 "$source_dir/user/silent.Caddyfile" "$config/Caddyfile"
fi
install -m 644 "$source_dir/user/home-api.service" \
    "$source_dir/user/home-api-gateway.service" "$units/"

systemctl --user daemon-reload
systemctl --user enable home-api.service home-api-gateway.service
systemctl --user restart home-api.service home-api-gateway.service
