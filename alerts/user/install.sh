#!/bin/sh
# Installs or updates the timer. The code runs from this checkout.
set -eu
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
mkdir -p ~/.config/systemd/user
install -m 644 "$source_dir/home-alerts.service" "$source_dir/home-alerts.timer" ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable home-alerts.timer
systemctl --user restart home-alerts.timer
