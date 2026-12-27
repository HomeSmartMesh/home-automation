#!/usr/bin/env bash
# Exports the sensor history on silent to ~/backups/sensor-history. Finished months are skipped.
# Arguments go to export_parquet.py, for example --check or --from 2026-11 --force.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
venv="$HOME/.local/share/influx-export/venv"
if [ ! -x "$venv/bin/python" ]; then
    "$HOME/.local/bin/uv" venv -q "$venv"
fi
"$HOME/.local/bin/uv" pip install -q --python "$venv/bin/python" -r "$here/requirements.txt"
# The token stays in the collector's own private file.
set -a; . "$HOME/raspi/py/influx/.env"; set +a
exec nice -n 15 ionice -c 3 "$venv/bin/python" "$here/export_parquet.py" --out "$HOME/backups/sensor-history" "$@"
