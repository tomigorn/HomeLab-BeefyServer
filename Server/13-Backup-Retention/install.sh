#!/usr/bin/env bash
# Installs the backup retention on beefy (run as buntu, uses sudo). Idempotent.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
sudo install -m 0750 -o root -g root "$HERE/../../Docker/_global/scripts/prune-backups.sh" /usr/local/sbin/beefy-prune-backups
sudo install -m 0644 "$HERE/beefy-backup-retention.service" "$HERE/beefy-backup-retention.timer" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now beefy-backup-retention.timer
systemctl list-timers beefy-backup-retention.timer --no-pager
