# OS updates and headless state (beefy)

| What | Setting | Why |
|---|---|---|
| unattended-upgrades | Ubuntu, `-security`, `-updates`, ESM, Docker (client tools), CISOfy (Lynis): drop-in `11-OS-Updates/52unattended-upgrades-local`. Runs with `apt-daily-upgrade.timer` (04:34, maintenance window) | `-updates` are Ubuntu SRUs (staged, tested); security-only left kernel and fixes pending for weeks |
| Docker engine | `docker-ce`, `docker-ce-rootless-extras`, `containerd.io` blacklisted in unattended-upgrades; `docker-engine-update.timer` 04:44 installs the candidate set (with `docker-ce-cli`) once it is 3 days old (first seen by the script), within the major, only with no playback, no marker or hold other than the window, no window job running (waits up to 10 min) and the previous versions still in Docker's repository. Check: `containerd` and `docker` active, engine reports the new version, every container that ran runs again (started if needed), none newly unhealthy, Jellyfin `/health`. Failure: the previous versions installed again (`--allow-downgrades`), the version is not retried, Telegram (`oob-alert.sh`); rollback failed: Telegram "down", exit 2. Result in `/var/lib/os-updates/docker_engine_update.prom` | an engine restart stops every container: only at night, nobody watching, with a way back |
| Majors | `homelab-hold-majors.pref` → `/etc/apt/preferences.d/`: Docker, compose, buildx, containerd, Lynis stay in their major; a newer one is reported | majors are applied attended |
| Services | `needrestart` with `needrestart-homelab.conf`: restarts only stateless host daemons (ssh, cron, journald, udevd, resolved, rsyslog, chrony, thermald, …); Docker, containerd, network, own units and running jobs are reported | a restart of a running window job would cut it off |
| Report | `os-update-report` (ExecStopPost of `apt-daily-upgrade.service`, also on failure): `dpkg --audit`, Docker client check → on failure downgrade + `apt-mark hold`; writes `/var/lib/os-updates/os_updates.prom`, fastpi's `beefy-idle-pull` copies it. Alerts: fastpi `grafana/prometheus/rules/os-updates.yml` (digest; `OsUpdateFailed` Telegram) | the script is a verbatim copy of fastpi's `Server/4-Security-Monitoring/apt/os-update-report.sh` (change there, test, copy) |
| Reboot | `kernel-reboot.timer` 04:40: reboots only when `/var/run/reboot-required` is older than 12 h (beefy did not power off since the install), nobody plays in Jellyfin (`Docker/Jellyfin/scripts/no-playback.py`), no `/run/beefy-keep-awake` marker or hold other than the window, and no window job runs (waits up to 10 min); else deferred, it logs why | beefy powers off every night (idle-watcher), so a new kernel is normally active after the next power-on; the timer covers nights beefy stays up |
| Desktop and leftovers | Purged 2026-12-23 (BB-20): `ubuntu-desktop-minimal`, `gdm3`, `gnome-*`, `ubuntu-session`, all snaps and `snapd`, `modemmanager`, `bluez`, `sssd`, `cloud-init`, `kdump-tools`, `apport`, `power-profiles-daemon`, `openvpn`, `ubuntu-drivers-common` (gpu-manager), plus about 340 autoremoved dependencies. Default target `multi-user.target`. Kept on purpose: NetworkManager (renders the wired interface via netplan), `wpasupplicant`, `fwupd`, `unattended-upgrades`, `update-notifier-common`, `initramfs-tools`, `libpam-pwquality`, `jq`, `zip`, `unzip` | attack surface, boot time (8-15 boots a day), ~5 GB of disk space, 512 MB RAM (kdump reservation, released at the next reboot) |
| Restore | Backup on beefy `~/backups/bb20-2026-12-23/` (`selections.txt`, `manual.txt`, `snap.txt`, `enabled.txt`, `sim-*.txt`): `sudo dpkg --set-selections < selections.txt && sudo apt-get dselect-upgrade` | |
| Follow-ups | NetworkManager to systemd-networkd needs a netplan renderer switch plus a reboot; the kdump `crashkernel=` RAM reservation stays in the stale `/boot/grub/grub.cfg` until `sudo update-grub`, then is released at the next reboot | |

| Action | Command |
|---|---|
| Install / update | `Server/11-OS-Updates/install.sh` (as buntu; replaced files → `/var/backups/os-updates/<date>/`) |
| Dry run | `Server/11-OS-Updates/install.sh --check` (u-u dry run + `KR_DRY_RUN=1 kernel-reboot` + `docker-engine-update --check`) |
| Engine: what would it install | `sudo docker-engine-update --check` (version, rollback version, age, guards; changes nothing) |
| Tests | `bash Server/11-OS-Updates/test_os_update_report.sh`, `bash Server/11-OS-Updates/test-kernel-reboot`, `bash Server/11-OS-Updates/test-docker-engine-update` |
| Pause the reboot | `sudo systemctl disable --now kernel-reboot.timer` |
| Pause the engine update | `sudo systemctl disable --now docker-engine-update.timer` |
| Log | `journalctl -u apt-daily-upgrade -u kernel-reboot -u docker-engine-update` |

Verify: `apt-config dump | grep -- -updates`, `sudo unattended-upgrade --dry-run -d`; post-update checks `host.os-updates`, `host.headless`.
