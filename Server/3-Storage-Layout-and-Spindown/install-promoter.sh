#!/usr/bin/env bash
# Install/refresh the beefy promoter. Run with sudo on beefy.
#
# NOTE: the detail-view TRIGGER is not built (see the module docstring). The nightly
# retention-delete run (04:31) calls it for series seasons; by hand:
#   curl -XPOST localhost:9002/promote -d '{"path":"media/movies/Some Film"}'
set -euo pipefail
D=$(cd "$(dirname "$0")" && pwd)
install -m 0755 "$D/beefy_promoter.py"      /usr/local/sbin/beefy_promoter.py
install -m 0644 "$D/beefy-promoter.service" /etc/systemd/system/beefy-promoter.service
[ -f /etc/beefy-promoter.conf ] || install -m 0644 "$D/beefy-promoter.conf" /etc/beefy-promoter.conf
systemctl daemon-reload
systemctl enable beefy-promoter.service
systemctl restart beefy-promoter.service
echo "installed. DRY_RUN in /etc/beefy-promoter.conf (installed only when missing; repo: 0, armed 2026-12-03)"
echo "  follow:  journalctl -u beefy-promoter -f"
echo "  status:  curl -s localhost:9002/status | python3 -m json.tool"
