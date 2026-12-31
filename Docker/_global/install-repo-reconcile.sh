#!/usr/bin/env bash
# Installs repo-reconcile on beefy (timer every 15 min while awake + path unit on .git/refs/heads/main). Idempotent; re-run after editing the units (repo-reconcile finds it by itself).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
install -d -m 0755 "$HOME/.local/state/repo-reconcile"
sudo install -m 0644 "$HERE"/systemd/repo-reconcile.{service,timer,path} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now repo-reconcile.timer repo-reconcile.path
systemctl list-timers repo-reconcile.timer --no-pager
echo "Run now: sudo systemctl start repo-reconcile.service; journalctl -u repo-reconcile -n 20"
