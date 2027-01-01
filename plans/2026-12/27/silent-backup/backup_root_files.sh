#!/usr/bin/env bash
# Copies the files of silent that only root can read into one archive, and changes nothing else.
# Run on silent: sudo bash backup_root_files.sh
# The archive holds secrets: grafana.ini may have passwords, grafana.db has the sign-ins.
set -euo pipefail
umask 077
[ "$(id -u)" = 0 ] || { echo "Run it with sudo"; exit 1; }
owner="${SUDO_USER:?Run it with sudo}"
out="$(getent passwd "$owner" | cut -d: -f6)/backups/root-files"
file="$out/silent-root-files-$(date +%F-%H%M%S).tar.gz"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# SQLite's own backup gives a consistent copy while Grafana runs
python3 - "/var/lib/grafana/grafana.db" "$tmp/grafana.db" <<'PY'
import sqlite3, sys
source = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
copy = sqlite3.connect(sys.argv[2])
source.backup(copy)
result = copy.execute("pragma integrity_check").fetchone()[0]
if result != "ok":
    sys.exit(f"The copy of grafana.db is damaged: {result}")
print("grafana.db copied,", copy.execute("select count(*) from dashboard").fetchone()[0], "dashboards and folders")
PY

install -d -m 700 -o "$owner" "$out"
tar -czf "$file" -C "$tmp" grafana.db -C / \
  etc/grafana etc/default/grafana-server \
  etc/sudoers.d/codex-hue etc/sudoers.d/codex-zigbee2mqtt
chown "$owner" "$file"
tar -tzf "$file" | grep -v '/$'
echo "Done: $file ($(du -h "$file" | cut -f1))"
