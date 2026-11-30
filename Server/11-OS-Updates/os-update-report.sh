#!/usr/bin/env bash
# After each unattended-upgrades run (ExecStopPost of apt-daily-upgrade.service, root): checks the run, rolls a broken Docker client update back, writes os_updates.prom for the daily digest.
set -uo pipefail

usage() {
  cat <<'EOF'
Usage: os-update-report.sh            check the last unattended-upgrades run and write the metrics (root, run by apt-daily-upgrade.service)
       os-update-report.sh -h|--help
Environment: OSR_HOST (host label, default: short hostname), OSR_PROM (output file), OSR_BARE=1 (no HELP/TYPE lines: a file fastpi copies next to its own os_updates_*), OSR_SINCE ("YYYY-MM-DD HH:MM:SS", default: start of apt-daily-upgrade.service), OSR_PINS (apt preferences file with the major pins).
Result: os_updates_* metrics (Server/4-Security-Monitoring/auto-updates.md "OS packages"); exit 1 when the run or a check failed.
Next: cat /var/lib/node-exporter/textfile/os_updates.prom
EOF
}
[[ ${1:-} == -h || ${1:-} == --help ]] && { usage; exit 0; }
[[ $# -eq 0 ]] || { usage >&2; exit 2; }

HOST=${OSR_HOST:-$(hostname -s)}
PROM=${OSR_PROM:-/var/lib/node-exporter/textfile/os_updates.prom}
HISTORY=${OSR_HISTORY:-/var/log/apt/history.log}
PINS=${OSR_PINS:-/etc/apt/preferences.d/homelab-hold-majors.pref}
MODULES=${OSR_MODULES:-/lib/modules}
KERNEL=${OSR_KERNEL:-$(uname -r)}
REBOOT_FILE=${OSR_REBOOT_FILE:-/run/reboot-required}
NOW=${OSR_NOW:-$(date +%s)}
RESULT=${SERVICE_RESULT:-success}
ENGINE="docker-ce docker-ce-rootless-extras containerd.io"
CLIENT="docker-ce-cli docker-compose-plugin docker-buildx-plugin"
SINCE=${OSR_SINCE:-$(date -d "$(systemctl show -P ExecMainStartTimestamp apt-daily-upgrade.service)" '+%Y-%m-%d %H:%M:%S' 2>/dev/null || date -d '-2 hours' '+%Y-%m-%d %H:%M:%S')}

in_list() { [[ " $2 " == *" $1 "* ]]; }
label() { local s=${1//\\/}; s=${s//\"/}; ((${#s} > 300)) && s="${s:0:297}..."; printf '%s' "$s"; }
join() { local IFS=,; local s="$*"; printf '%s' "${s//,/, }"; }

# Upgrades and installs of unattended-upgrade runs since SINCE: "pkg old new" per line (old "-" for a new install).
upgrades=$(awk -v since="$SINCE" '
  /^Start-Date:/ { take = ($2 " " $3 >= since); uu = 0; next }
  /^Commandline:/ { uu = ($0 ~ /unattended-upgrade/); next }
  take && uu && /^(Upgrade|Install):/ {
    sub(/^[A-Za-z]+: /, "")
    n = split($0, parts, /\), /)
    for (i = 1; i <= n; i++) {
      p = parts[i]; sub(/\)$/, "", p)
      split(p, a, / \(/); name = a[1]; sub(/:.*/, "", name)
      m = split(a[2], v, /, /)
      if (m == 2) print name, v[1], v[2]; else print name, "-", v[1]
    }
  }' "$HISTORY" 2>/dev/null)
installed_names=$(awk '{print $1}' <<< "$upgrades" | xargs)
installed_count=$(wc -w <<< "$installed_names")

declare -A failed=()
[[ $RESULT == success ]] || failed[unattended-upgrade]=1
[[ -z $(dpkg --audit 2>/dev/null) ]] || failed[dpkg-audit]=1

# Docker client packages: check them, roll back to the old version and hold it when a check fails.
client_rows=$(while read -r name old new; do [[ -n $name ]] && in_list "$name" "$CLIENT" && echo "$name $old $new"; done <<< "$upgrades")
if [[ -n $client_rows ]]; then
  if ! { docker version >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 && docker buildx version >/dev/null 2>&1; }; then
    failed[docker-client]=1
    back=(); names=()
    while read -r name old _; do [[ $old != - ]] && back+=("$name=$old") && names+=("$name"); done <<< "$client_rows"
    if ((${#back[@]})); then
      echo "docker client check failed, rolling back: ${back[*]}" >&2
      { DEBIAN_FRONTEND=noninteractive apt-get install -y --allow-downgrades "${back[@]}" && apt-mark hold "${names[@]}"; } >&2 || failed[docker-rollback]=1
    fi
  fi
fi

# Waiting: blacklisted engine packages, majors held by the pins, anything else left upgradable.
engine=(); other=(); major=()
while read -r line; do
  [[ $line == */*"[upgradable from:"* ]] || continue
  name=${line%%/*}; ver=$(awk '{print $2}' <<< "$line")
  if in_list "$name" "$ENGINE"; then engine+=("$name $ver"); else other+=("$name $ver"); fi
done < <(apt list --upgradable 2>/dev/null)
if [[ -r $PINS ]]; then
  while IFS=$'\t' read -r pat pkgs; do
    for p in $pkgs; do
      have=$(dpkg-query -W -f='${Version}' "$p" 2>/dev/null) && [[ -n $have ]] || continue
      newest=$(apt-cache madison "$p" 2>/dev/null | awk -F'|' 'NR == 1 { gsub(/ /, "", $2); print $2 }')
      # shellcheck disable=SC2053
      [[ -n $newest && $newest != $pat ]] && dpkg --compare-versions "$newest" gt "$have" && major+=("$p $newest")
    done
  done < <(awk '/^Package:/ { sub(/^Package:[ \t]*/, ""); pk = $0 } /^Pin:[ \t]*version/ { print $3 "\t" pk }' "$PINS")
fi

# Reboot: the reboot-required flag (kernel, firmware, libc) or a newer kernel of the running flavour.
flavour=$(sed -E 's/^[0-9.]+[-+][^-]+-//' <<< "$KERNEL")
newest_kernel=$(find "$MODULES" -mindepth 1 -maxdepth 1 -printf '%f\n' 2>/dev/null | grep -E -- "^[0-9.]+[-+][^-]+-${flavour}\$" | sort -V | tail -1)
kernel=""; reboot=0
[[ -n $newest_kernel && $newest_kernel != "$KERNEL" ]] && [[ $(printf '%s\n%s\n' "$KERNEL" "$newest_kernel" | sort -V | tail -1) == "$newest_kernel" ]] && { kernel=$newest_kernel; reboot=1; }
[[ -e $REBOOT_FILE ]] && reboot=1

# Services that still run old libraries (needrestart restarts only its allowlist, the rest is attended).
services=$(needrestart -b -r l 2>/dev/null | awk '/^NEEDRESTART-SVC:/ { print $2 }' | xargs)

ok=1; ((${#failed[@]})) && ok=0
tmp=$(mktemp "$PROM.XXXXXX") || exit 1
trap 'rm -f "$tmp"' EXIT
{
  echo "# HELP os_updates_run_ok 1 when the last unattended-upgrades run and its checks passed (Server/4-Security-Monitoring/apt/os-update-report.sh)."
  echo "# TYPE os_updates_run_ok gauge"
  echo "os_updates_run_ok{host=\"$HOST\"} $ok"
  echo "# HELP os_updates_last_run_timestamp_seconds When the report last ran."
  echo "# TYPE os_updates_last_run_timestamp_seconds gauge"
  echo "os_updates_last_run_timestamp_seconds{host=\"$HOST\"} $NOW"
  echo "# HELP os_updates_check_failed A failed check of the last run."
  echo "# TYPE os_updates_check_failed gauge"
  for c in "${!failed[@]}"; do echo "os_updates_check_failed{host=\"$HOST\",check=\"$c\"} 1"; done
  echo "# HELP os_updates_installed Packages unattended-upgrades installed in the last run."
  echo "# TYPE os_updates_installed gauge"
  echo "os_updates_installed{host=\"$HOST\",packages=\"$(label "$installed_names")\"} $installed_count"
  echo "# HELP os_updates_held Packages waiting for an attended update: engine (Docker daemon restart), major (pinned), other (left upgradable)."
  echo "# TYPE os_updates_held gauge"
  echo "os_updates_held{host=\"$HOST\",reason=\"engine\",packages=\"$(label "$(join "${engine[@]}")")\"} ${#engine[@]}"
  echo "os_updates_held{host=\"$HOST\",reason=\"major\",packages=\"$(label "$(join "${major[@]}")")\"} ${#major[@]}"
  echo "os_updates_held{host=\"$HOST\",reason=\"other\",packages=\"$(label "$(join "${other[@]}")")\"} ${#other[@]}"
  echo "# HELP os_updates_reboot_required 1 when a reboot is pending (reboot-required flag or a newer kernel); kernel = the newer kernel."
  echo "# TYPE os_updates_reboot_required gauge"
  echo "os_updates_reboot_required{host=\"$HOST\",kernel=\"$(label "$kernel")\"} $reboot"
  echo "# HELP os_updates_restart_pending Services still running old libraries, left for an attended restart."
  echo "# TYPE os_updates_restart_pending gauge"
  echo "os_updates_restart_pending{host=\"$HOST\",services=\"$(label "$services")\"} $(wc -w <<< "$services")"
} | { if [[ ${OSR_BARE:-0} == 1 ]]; then grep -v '^#'; else cat; fi; } > "$tmp"
chmod 0644 "$tmp"
mv "$tmp" "$PROM"
trap - EXIT
echo "os-update-report: $HOST ok=$ok installed=$installed_count engine=${#engine[@]} major=${#major[@]} other=${#other[@]} reboot=$reboot restart=$(wc -w <<< "$services") failed=${!failed[*]}"
[[ $ok == 1 ]]
