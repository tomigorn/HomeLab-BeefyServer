# beefy host customizations around the containers (Docker/CUSTOMIZATIONS.md "Host"): only in `post-update-check.sh all`, no compose project.
check host.docker-user-lan '^blocked$' "$(docker exec movie-sonarr nc -zw2 192.168.1.2 22 >/dev/null 2>&1 && echo open || echo blocked)"
check host.beefy-input '^blocked$' "$(gw=$(docker network inspect -f '{{range .IPAM.Config}}{{.Gateway}}{{end}}' movie-downloads); docker exec movie-sonarr nc -zw2 "$gw" 22 >/dev/null 2>&1 && echo open || echo blocked)"
check host.movie-ingress '^script=(log|drop) live=\1 persisted=\1$' "$(m() { case $1 in *'MOVIE-INGRESS drop'*) echo drop ;; *'MOVIE-INGRESS seen'*) echo log ;; *) echo none ;; esac; }; echo "script=$(sed -n 's/^MOVIE_INGRESS=\([a-z]*\).*/\1/p' "$DIR/../scripts/docker-user-guard.sh") live=$(m "$(sudo -n iptables -S DOCKER-USER 2>&1)") persisted=$(m "$(sudo -n cat /etc/iptables/rules.v4 2>&1)")")"
check host.sso-egress '^200$' "$(docker exec jellyfin curl -s -m 8 -o /dev/null -w '%{http_code}' https://sso.holy-grail.ch/application/o/jellyfin/.well-known/openid-configuration 2>&1)"
check host.idle-watcher '^active fresh probe_error=0$' "$(echo "$(systemctl is-active beefy-idle-watcher.service) $(find /run/beefy-idle.prom -mmin -5 2>/dev/null | grep -q . && echo fresh || echo stale) probe_error=$(sed -n 's/^beefy_idle_busy{reason="probe_error"} //p' /run/beefy-idle.prom)")"
check host.idle-search '^1$' "$(grep -c '^beefy_idle_busy{reason="search"} ' /run/beefy-idle.prom 2>&1)"
# resources.json for fastpi's activity page (CPU, GPU via the i915 PMU, RAM, Jellyfin's share, upload; per stream and background ffmpeg, download containers; since v1.10.0 per core, swap, NIC down, one entry per data disk, history), served by the activity gate
check host.idle-resources '^fresh cpu gpu mem jellyfin up streams background dl cores swap down disks hist$' "$(f=/run/beefy-activity/resources.json; find "$f" -mmin -5 2>/dev/null | grep -q . && echo -n fresh || echo -n stale; for k in cpu_pct gpu_pct mem_used_bytes jellyfin_cpu_pct up_kbps streams background dl_mem_bytes cores_pct swap_used_bytes down_kbps disks hist; do grep -q "\"$k\":" "$f" 2>/dev/null && echo -n " ${k%%_*}"; done; echo)"
check host.ct-acct '^1$' "$(cat /proc/sys/net/netfilter/nf_conntrack_acct 2>&1)"
check host.timers '^enabled enabled enabled$' "$(systemctl is-enabled beefy-maintenance-window.timer auto-update.timer image-cleanup.timer | xargs)"
check host.auto-update-timeout '^ok$' "$(cd "$(dirname "${BASH_SOURCE[0]}")/../scripts" && python3 -c 'import test_auto_update as t; t.test_registry_timeout_gives_no_digest_and_is_logged(); t.test_one_registry_timeout_skips_that_image_and_the_run_goes_on(); print("ok")' 2>&1 | tail -1)"
# seeding through the VPN stays invisible to the idle watcher only if its uplink (default route in movie-gluetun) resolves to a real NIC; 2026-11-03 a fixed eth0 had become an idle second network
check host.idle-vpn-uplink '^auto ok$' "$(sudo -n python3 "$(dirname "${BASH_SOURCE[0]}")/../../../Server/8-Idle-Watcher/check-vpn-uplink.py" 2>&1)"
check host.shutdown-notify '^enabled active 600$' "$(systemctl is-enabled beefy-shutdown-notify.service) $(systemctl is-active beefy-shutdown-notify.service) $(sudo -n stat -c %a /etc/beefy-shutdown-notify.conf)"
check host.idle-disks '^ok$' "$(for d in /srv/.disks/*; do p=$(findmnt -no SOURCE "$d" 2>/dev/null) || continue; k=$(lsblk -no PKNAME "$p" 2>/dev/null); grep -q "^DATA_DISKS=.*\b$k\b" /etc/beefy-idle.conf || echo "missing:$d"; done | xargs | sed 's/^$/ok/')"
# order-free: beefy-branch-order swaps the two SSDs at runtime (host.branch-order); values and fstab still pinned
check host.mergerfs-branches '^live=/srv/.disks/hdd-cold=RW,2800G /srv/.disks/ssd-hot2=RW,1479G /srv/.disks/ssd-hot=RW,1479G fstab=1$' "live=$(getfattr --only-values -n user.mergerfs.branches /srv/video/.mergerfs 2>/dev/null | tr : '\n' | LC_ALL=C sort | xargs) fstab=$(awk '$2 == "/srv/video"' /etc/fstab | grep -c '^/srv/.disks/ssd-hot=RW,1479G:/srv/.disks/ssd-hot2=RW,1479G:/srv/.disks/hdd-cold=RW,2800G ')"
check host.hd-idle '^-i 1200$' "$(ps -o args= -C hd-idle | grep -o 'K1S05Y9M -i [0-9]*' | cut -d' ' -f2-)"
check host.mover '^enabled 1$' "$(systemctl is-enabled beefy-mover.timer 2>&1) $(sed -n 's/^beefy_mover_last_run_success //p' /var/lib/beefy-mover/mover.prom 2>&1)"
# Mover new dirs: setgid from the parent, never by chmod (the unit's RestrictSUIDSGID made it EPERM, storage doc §5 "Mover fixes 2026-12-17")
check host.mover-setgid '^inherit=1 restrict=yes$' "inherit=$(grep -q 'os.umask(0)' /usr/local/sbin/tier-helper && echo 1) restrict=$(systemctl show -p RestrictSUIDSGID --value beefy-mover.service)"
# Mover per file: media lock per file, stops between files at the deadline (05:50 from 75 % SSD), 2 h hard stop
check host.mover-per-file '^until=1 lock=1 full=05:50 timeout=2h$' "until=$(grep -q -- '"--until"' /usr/local/sbin/beefy-mover && echo 1) lock=$(grep -q 'flock -u 8' /usr/local/sbin/tier-move && echo 1) full=$(sed -n 's/^DEADLINE_FULL=//p' /etc/beefy-mover.conf) timeout=$(systemctl show -p TimeoutStartUSec --value beefy-mover.service)"
# Mover speed 2026-12-18 (storage doc §5): lock wait up to the deadline, pause only for a waiting job, both copies read at once in the verify; the last run's metrics count partly moved titles
check host.mover-speed '^lockwait=1 gap=1 verify=1 prom=1$' "lockwait=$(grep -q 'lock_wait "$size"' /usr/local/sbin/tier-move && echo 1) gap=$(grep -q 'lock_waiters && sleep' /usr/local/sbin/tier-move && echo 1) verify=$(grep -q 'pool.submit(os.read' /usr/local/sbin/tier-helper && echo 1) prom=$(grep -cE '^beefy_mover_(partial_titles|moved_files) ' /var/lib/beefy-mover/mover.prom | sed 's/^2$/1/')"
# Night slot 00:35 while beefy is up for the night downloads (from 75 % SSD, until 03:45) and the duplicate count after the moves (storage doc §5 "Night slot", 2026-12-18)
check host.mover-night '^enabled installed 75 03:45 slot=1 dups=1$' "$(systemctl is-enabled beefy-mover-night.timer 2>&1) $(cmp -s "$DIR/../../../Server/3-Storage-Layout-and-Spindown/beefy-mover-night.service" /etc/systemd/system/beefy-mover-night.service && echo -n installed || echo -n differs) $(sed -n 's/^NIGHT_SLOT_START_PCT=//p' /etc/beefy-mover.conf) $(sed -n 's/^NIGHT_SLOT_DEADLINE=//p' /etc/beefy-mover.conf) slot=$(grep -q -- '--night-slot' /usr/local/sbin/beefy-mover && echo 1) dups=$(grep -q 'dups = duplicates(conf, units)' /usr/local/sbin/beefy-mover && echo 1)"
check host.backup '^enabled success waited$' "$(systemctl is-enabled beefy-backup.timer 2>&1) $(systemctl show -p Result --value beefy-backup.service 2>&1) $(grep -q '^UNITS=.*beefy-backup.service' /usr/local/sbin/beefy-maintenance-window && echo waited || echo missing)"
check host.rebuild-local '^enabled installed waited$' "$(systemctl is-enabled rebuild-local.timer 2>&1) $(cmp -s "$DIR/../systemd/rebuild-local.service" /etc/systemd/system/rebuild-local.service && echo installed || echo differs) $(grep -q '^UNITS=.*rebuild-local.service' /usr/local/sbin/beefy-maintenance-window && echo waited || echo missing)"
# Root runs only root-owned copies (S-10/S-11): each copy equals its repo file, and no root unit of ours executes from /home.
root_copies() {
  local r m="" src dst; r=$(cd "$DIR/../../.." && pwd)
  while read -r src dst; do sudo -n cmp -s "$r/$src" "$dst" 2>/dev/null || m+=" ${dst##*/}"; done <<EOF
Server/3-Storage-Layout-and-Spindown/tier-move /usr/local/sbin/tier-move
Server/3-Storage-Layout-and-Spindown/tier_helper.py /usr/local/sbin/tier-helper
Server/3-Storage-Layout-and-Spindown/beefy_mover.py /usr/local/sbin/beefy-mover
Server/3-Storage-Layout-and-Spindown/beefy_branch_order.py /usr/local/sbin/beefy-branch-order
Server/3-Storage-Layout-and-Spindown/tier-report /usr/local/sbin/tier-report
Server/3-Storage-Layout-and-Spindown/beefy_promoter.py /usr/local/sbin/beefy_promoter.py
Server/3-Storage-Layout-and-Spindown/hdd-spinstate.sh /usr/local/sbin/hdd-spinstate
Server/3-Storage-Layout-and-Spindown/smart_exporter.py /usr/local/lib/smart-exporter/smart_exporter.py
Server/3-Storage-Layout-and-Spindown/smart-exporter.service /etc/systemd/system/smart-exporter.service
Server/8-Idle-Watcher/beefy_idle_watcher.py /usr/local/sbin/beefy_idle_watcher.py
Server/9-Night-Schedule/beefy-maintenance-window /usr/local/sbin/beefy-maintenance-window
Server/10-Backup/beefy-backup.sh /usr/local/sbin/beefy-backup
Server/10-Backup/beefy-backup.service /etc/systemd/system/beefy-backup.service
Docker/_global/scripts/oob-alert.sh /usr/local/lib/beefy-oob/scripts/oob-alert.sh
Docker/Floppy/scripts/abs-push.py /usr/local/lib/floppy-abs-push/abs-push.py
Docker/Floppy/scripts/abs-push-apply.py /usr/local/lib/floppy-abs-push/abs-push-apply.py
Docker/Floppy/scripts/discover-refresh.py /usr/local/lib/floppy-discover-refresh/discover-refresh.py
Docker/Floppy/scripts/discover-refresh-apply.py /usr/local/lib/floppy-discover-refresh/discover-refresh-apply.py
EOF
  for f in /etc/systemd/system/*.service; do grep -q "^User=" "$f" && continue; grep -qE "^Exec[A-Za-z]*=[-+!@]*/[^ ]*/home/|^Exec[A-Za-z]*=.* -I /home/|^Exec[A-Za-z]*=.*/usr/bin/(python3|bash|sh) [^ ]*/home/" "$f" && m+=" home:${f##*/}"; done
  echo "${m:-ok}"
}
check host.root-copies "^ok$" "$(root_copies)"
check host.mem-limits '^none$' "$(docker ps --format '{{.Names}}' | while read -r c; do [ "$(docker inspect -f '{{.HostConfig.Memory}}' "$c")" = 0 ] && echo "$c"; done | xargs | sed 's/^$/none/')"
check host.os-updates '^installed false$' "$(cmp -s "$DIR/../../../Server/11-OS-Updates/52unattended-upgrades-local" /etc/apt/apt.conf.d/52unattended-upgrades-local && echo installed || echo differs) $(apt-config dump Unattended-Upgrade::Automatic-Reboot | sed -n 's/.*"\(.*\)";/\1/p')"
# OS update report, major pins, needrestart allowlist and the 04:40 kernel reboot (Server/11-OS-Updates.md)
check host.os-update-report '^ok$' "$(o="$DIR/../../../Server/11-OS-Updates"; for p in "os-update-report.sh /usr/local/sbin/os-update-report" "kernel-reboot /usr/local/sbin/kernel-reboot" "homelab-hold-majors.pref /etc/apt/preferences.d/homelab-hold-majors.pref" "needrestart-homelab.conf /etc/needrestart/conf.d/50-homelab.conf" "apt-daily-upgrade.service.d/os-update-report.conf /etc/systemd/system/apt-daily-upgrade.service.d/os-update-report.conf"; do set -- $p; cmp -s "$o/$1" "$2" || echo "$2"; done | xargs | sed 's/^$/ok/')"
check host.kernel-reboot '^enabled$' "$(systemctl is-enabled kernel-reboot.timer 2>&1)"
check host.sysctl-hardening '^installed ok$' "$(f="$DIR/../../../Server/12-Host-Hardening/90-hardening.conf"; cmp -s "$f" /etc/sysctl.d/90-hardening.conf && printf 'installed ' || printf 'differs '; grep -E '^[a-z]' "$f" | while IFS=' =' read -r k v; do [ "$(sysctl -n "$k" 2>&1)" = "$v" ] || echo "$k"; done | xargs | sed 's/^$/ok/')"
# apport purged 2026-12-23 (BB-20; it reset fs.suid_dumpable to 2 at every start)
check host.apport '^absent$' "$(dpkg-query -W -f='${Status}' apport 2>/dev/null | grep -q 'install ok installed' && echo installed || echo absent)"
# fwupd-refresh started fwupd + udisks2 at 04:04 every night and their disk probe spun up the parked HDD; firmware updates by hand
check host.fwupd-refresh '^masked inactive$' "$(systemctl is-enabled fwupd-refresh.timer 2>&1) $(systemctl is-active fwupd-refresh.timer 2>&1)"
# desktop, snapd, cloud-init, sssd, modemmanager, bluez purged 2026-12-23 (BB-20, Server/11-OS-Updates.md)
check host.headless '^multi-user.target absent$' "$(systemctl get-default) $(dpkg-query -W -f='${Package} ${Status}\n' gdm3 snapd cloud-init sssd modemmanager bluez 2>/dev/null | grep -q 'install ok installed' && echo present || echo absent)"
# Streams before background I/O (Movie-Downloads README "Disk priority"): the idle class of the downloads and the nightly scan only counts with an ioprio-aware scheduler on the data disks
check host.io-sched '^ok$' "$(for d in /srv/.disks/*; do k=$(lsblk -no PKNAME "$(findmnt -no SOURCE "$d")" 2>/dev/null); grep -qE "\[(mq-deadline|bfq)\]" /sys/block/$k/queue/scheduler 2>/dev/null || echo "$d"; done | xargs | sed "s/^$/ok/")"
# Mover at best-effort 7 since 2026-12-18 (idle starved behind the night imports reading the HDD, storage doc §5 "Mover speed")
check host.mover-io '^installed best-effort 7$' "$(cmp -s "$DIR/../../../Server/3-Storage-Layout-and-Spindown/beefy-mover.service" /etc/systemd/system/beefy-mover.service && echo -n installed || echo -n differs) $(systemctl show -p IOSchedulingClass --value beefy-mover.service | sed "s/^2$/best-effort/;s/^3$/idle/") $(systemctl show -p IOSchedulingPriority --value beefy-mover.service)"
# Download view /srv/dlpool (Movie-Downloads README "Disk priority"): mounted, idle I/O class, same branch set and options as the pool, docker waits for it
check host.dlpool '^fuse.mergerfs idle same docker$' "$(echo "$(findmnt -no FSTYPE /srv/dlpool) $(cat /sys/fs/cgroup/system.slice/srv-dlpool.mount/io.prio.class 2>&1) $(o() { for k in category.create func.link minfreespace moveonenospc cache.files dropcacheonclose statfs; do getfattr --only-values -n user.mergerfs.$k "$1/.mergerfs" 2>/dev/null; echo; done; getfattr --only-values -n user.mergerfs.branches "$1/.mergerfs" 2>/dev/null | tr : '\n' | LC_ALL=C sort; }; [ "$(o /srv/video)" = "$(o /srv/dlpool)" ] && echo same || echo differs) $(systemctl show -p RequiresMountsFor --value docker.service | grep -q /srv/dlpool && echo docker || echo no-docker-dep)")"
# Emptier hot SSD first (new files go there, category.create=ff), HDD last, in both views
check host.branch-order '^enabled /srv/video ok /srv/dlpool ok$' "$(systemctl is-enabled beefy-branch-order.timer 2>&1) $(/usr/local/sbin/beefy-branch-order --check 2>/dev/null | xargs)"
check host.repo-reconcile '^active active$' "$(systemctl is-active repo-reconcile.timer repo-reconcile.path | tr '\n' ' ' | sed 's/ $//')"
