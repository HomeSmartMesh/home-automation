#!/bin/sh
# Install or update Home MCP as a user service on Silent. No sudo, and the Home API is not restarted.
set -eu

source_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
runtime="$HOME/.local/share/home-mcp"
units="$HOME/.config/systemd/user"
uv=$(command -v uv || printf '%s' "$HOME/.local/bin/uv")

install -d -m 700 "$runtime"
install -d "$units"
install -m 644 "$source_dir/server.py" "$source_dir/home_api.py" "$source_dir/home_view.py" \
    "$source_dir/lights.toml" "$source_dir/pyproject.toml" "$source_dir/uv.lock" "$runtime/"
"$uv" sync --project "$runtime" --frozen
install -m 644 "$source_dir/user/home-mcp.service" "$units/"

systemctl --user daemon-reload
systemctl --user enable home-mcp.service
systemctl --user restart home-mcp.service
