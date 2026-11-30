#!/usr/bin/env bash
# Install the OS update setup on beefy (Server/11-OS-Updates.md). Run on beefy as buntu (uses sudo). Idempotent; replaced files are kept once a day in /var/backups/os-updates/.
# Usage: Server/11-OS-Updates/install.sh            install
#        Server/11-OS-Updates/install.sh --check    dry run of unattended-upgrades, kernel-reboot and docker-engine-update (changes nothing)
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)

if [[ ${1:-} == --check ]]; then
  sudo unattended-upgrade --dry-run --debug 2>&1 | grep -E 'Allowed origins|Packages that will be upgraded|blacklist|No packages found' || true
  sudo KR_DRY_RUN=1 /usr/local/sbin/kernel-reboot
  sudo DEU_WAIT_SECS=0 /usr/local/sbin/docker-engine-update --check
  exit 0
fi

backup() { [[ -e $1 && ! -e /var/backups/os-updates/$(date +%F)$1 ]] && sudo install -D -m 0644 "$1" "/var/backups/os-updates/$(date +%F)$1" || true; }

command -v needrestart >/dev/null || sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends needrestart
for f in /etc/apt/apt.conf.d/52unattended-upgrades-local /etc/apt/preferences.d/homelab-hold-majors.pref /etc/needrestart/conf.d/50-homelab.conf; do backup "$f"; done
sudo install -m 0644 "$HERE/52unattended-upgrades-local" /etc/apt/apt.conf.d/52unattended-upgrades-local
sudo install -m 0644 "$HERE/homelab-hold-majors.pref" /etc/apt/preferences.d/homelab-hold-majors.pref
sudo install -d -m 0755 /etc/needrestart/conf.d /var/lib/os-updates /etc/systemd/system/apt-daily-upgrade.service.d
sudo install -m 0644 "$HERE/needrestart-homelab.conf" /etc/needrestart/conf.d/50-homelab.conf
sudo install -m 0755 "$HERE/os-update-report.sh" /usr/local/sbin/os-update-report
sudo install -m 0755 "$HERE/kernel-reboot" /usr/local/sbin/kernel-reboot
sudo install -m 0755 "$HERE/docker-engine-update" /usr/local/sbin/docker-engine-update
sudo install -m 0644 "$HERE/apt-daily-upgrade.service.d/os-update-report.conf" /etc/systemd/system/apt-daily-upgrade.service.d/os-update-report.conf
sudo install -m 0644 "$HERE/kernel-reboot.service" "$HERE/kernel-reboot.timer" "$HERE/docker-engine-update.service" "$HERE/docker-engine-update.timer" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now kernel-reboot.timer docker-engine-update.timer
echo "Next: $0 --check"
