#!/usr/bin/env bash
# Install/refresh the monthly transcode-limits timer. Run as buntu on beefy (uses sudo).
set -euo pipefail
D=$(cd "$(dirname "$0")" && pwd)
sudo install -m 0644 "$D/systemd/transcode-limits.service" /etc/systemd/system/transcode-limits.service
sudo install -m 0644 "$D/systemd/transcode-limits.timer" /etc/systemd/system/transcode-limits.timer
sudo systemctl daemon-reload
sudo systemctl enable --now transcode-limits.timer
systemctl list-timers transcode-limits.timer --no-pager
