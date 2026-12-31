#!/usr/bin/env bash
#
# Install the non-waking cold-HDD power-state logger (1-minute systemd timer).
# Run as root:  sudo bash install-hdd-spinlog.sh
#
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Must run as root (sudo)."; exit 1; }
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"

apt-get install -y -qq hdparm

install -m 0755 "$SRC_DIR/hdd-spinstate.sh" /usr/local/sbin/hdd-spinstate
install -m 0755 "$SRC_DIR/hdd-spinwatch"    /usr/local/bin/hdd-spinwatch   # live spinner view

# Make both logs world-readable so you can review them without sudo.
touch /var/log/hdd-spinstate.log && chmod 0644 /var/log/hdd-spinstate.log
chmod 0644 /var/log/hd-idle.log 2>/dev/null || true   # hd-idle's own spindown/spinup events

install -m 0644 "$SRC_DIR/hdd-spinstate.service" "$SRC_DIR/hdd-spinstate.timer" /etc/systemd/system/

systemctl daemon-reload
systemctl enable --now hdd-spinstate.timer
systemctl start hdd-spinstate.service   # take one sample immediately

echo "Installed. Timer:"
systemctl status hdd-spinstate.timer --no-pager | grep -E "Active|Trigger" || true
echo
echo "Live spinner view:      hdd-spinwatch            (icon spins constantly; checks-seen ticks each minute)"
echo "Current state:          tail -n 1 /var/log/hdd-spinstate.log"
echo "Plain follow:           tail -f /var/log/hdd-spinstate.log"
echo "hd-idle transitions:    less /var/log/hd-idle.log"
echo
echo "Latest sample:"
tail -n 2 /var/log/hdd-spinstate.log || true
