#!/usr/bin/env bash
# Install the weekly version bump units on beefy (fastpi repo Server/4-Security-Monitoring/auto-updates.md "Version bumps"). Idempotent.
set -euo pipefail
HERE=/home/buntu/Projects/Docker/_global
command -v skopeo >/dev/null || sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends skopeo
sudo install -m 0644 "$HERE"/systemd/version-bump.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now version-bump.timer
systemctl list-timers version-bump.timer --no-pager
echo "Dry run: python3 $HERE/scripts/auto_update.py --bump --dry-run [project]"
