#!/usr/bin/env bash
# Upgrades Grafana on silent from 9.5.2 to 13.4.1, or goes back. Touches no other package.
#   sudo bash grafana_upgrade.sh
#   sudo bash grafana_upgrade.sh --rollback
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run it with sudo"; exit 1; }
old=9.5.2 new=13.4.1
data=/var/lib/grafana saved=/var/lib/grafana.before-$new

wait_ready() {
  for _ in $(seq 90); do
    curl -s -m 2 http://localhost:3000/api/health | grep -q "\"version\": *\"$1\"" && { echo "Done: Grafana $1 is running"; return; }
    sleep 2
  done
  echo "Grafana $1 does not answer. Log: journalctl -u grafana-server -n 50"; exit 1
}

if [ "${1:-}" = --rollback ]; then
  [ -d "$saved" ] || { echo "No saved data in $saved"; exit 1; }
  apt-get install -y -q --allow-downgrades --download-only grafana=$old
  systemctl stop grafana-server
  apt-get install -y -q --allow-downgrades -o Dpkg::Options::=--force-confold grafana=$old
  systemctl stop grafana-server
  mv "$data" "$data.from-$new-$(date +%F-%H%M%S)"
  cp -a "$saved" "$data"
  systemctl start grafana-server
  wait_ready $old
  exit
fi

[ "$(dpkg-query -W -f='${Version}' grafana)" = $old ] || { echo "Grafana $old is not installed, nothing done"; exit 1; }
[ ! -e "$saved" ] || { echo "$saved exists already, nothing done"; exit 1; }
apt-get install -y -q --only-upgrade --download-only grafana=$new
systemctl stop grafana-server
trap 'systemctl start grafana-server' ERR
cp -a "$data" "$saved"
trap - ERR
apt-get install -y -q --only-upgrade -o Dpkg::Options::=--force-confold grafana=$new
systemctl daemon-reload
systemctl start grafana-server
wait_ready $new
