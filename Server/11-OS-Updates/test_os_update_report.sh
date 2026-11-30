#!/usr/bin/env bash
# Runs os-update-report.sh against stubbed apt, dpkg, needrestart and docker. Usage: ./test_os_update_report.sh
HERE=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL+1)); echo "  FAIL $1 ${2:-}"; }
has() { grep -qF -- "$2" "$T/out.prom" && ok "$1" || bad "$1" "missing: $2"; }
hasnt() { grep -qF -- "$2" "$T/out.prom" && bad "$1" "unexpected: $2" || ok "$1"; }

mkdir -p "$T/bin" "$T/modules/6.18.60+rpt-rpi-2712" "$T/modules/6.18.70+rpt-rpi-2712" "$T/modules/6.18.70+rpt-rpi-v8"
stub() { printf '#!/usr/bin/env bash\n%s\n' "$2" > "$T/bin/$1"; chmod +x "$T/bin/$1"; }
stub apt 'cat "$FAKE_UPGRADABLE"'
stub needrestart 'cat "$FAKE_NR"'
stub dpkg '[[ $1 == --audit ]] && { cat "$FAKE_AUDIT" 2>/dev/null; exit 0; }; exec /usr/bin/dpkg "$@"'
stub dpkg-query 'case "${@: -1}" in docker-compose-plugin) echo "5.8.0-1~debian.13~trixie" ;; tofu) echo "1.13.10" ;; *) exit 1 ;; esac'
stub apt-cache 'case "${@: -1}" in tofu) echo "      tofu | 2.0.0 | https://packages.opentofu.org/opentofu/tofu/any any/main arm64 Packages"; echo "      tofu | 1.13.10 | x" ;; docker-compose-plugin) echo " docker-compose-plugin | 5.8.1-1~debian.13~trixie | x" ;; *) : ;; esac'
stub docker 'echo "docker $*" >> "$T_LOG"; [[ -n ${FAKE_DOCKER_FAIL:-} && "$*" == *compose* ]] && exit 1; echo ok'
stub apt-get 'echo "apt-get $*" >> "$T_LOG"'
stub apt-mark 'echo "apt-mark $*" >> "$T_LOG"'
export PATH="$T/bin:$PATH" T_LOG="$T/log"

cat > "$T/history" <<'EOF'
Start-Date: 2026-11-29  05:19:52
Commandline: /usr/bin/unattended-upgrade
Upgrade: libc6:arm64 (2.41-12+rpt1+deb13u4, 2.41-12+rpt1+deb13u5)
End-Date: 2026-11-29  05:20:00

Start-Date: 2026-11-30  05:15:40
Commandline: apt-get install needrestart
Install: needrestart:arm64 (3.11-1.1~deb13u2)
End-Date: 2026-11-30  05:15:41

Start-Date: 2026-11-30  05:16:00
Commandline: /usr/bin/unattended-upgrade
Upgrade: docker-compose-plugin:arm64 (5.8.0-1~debian.13~trixie, 5.8.1-1~debian.13~trixie), docker-ce-cli:arm64 (5:29.10.0-1~debian.13~trixie, 5:29.10.1-1~debian.13~trixie)
End-Date: 2026-11-30  05:16:09

Start-Date: 2026-11-30  05:16:20
Commandline: /usr/bin/unattended-upgrade
Upgrade: linux-image-6.18.70+rpt-rpi-2712:arm64 (6.18.60, 6.18.70)
End-Date: 2026-11-30  05:16:30
EOF
cat > "$T/upgradable" <<'EOF'
Listing...
docker-ce/trixie 5:29.10.1-1~debian.13~trixie arm64 [upgradable from: 5:29.10.0-1~debian.13~trixie]
containerd.io/trixie 2.4.3-1~debian.13~trixie arm64 [upgradable from: 2.4.2-4~debian.13~trixie]
foo-tool/stable 2.0 arm64 [upgradable from: 1.0]
EOF
printf '%s\n' 'NEEDRESTART-VER: 3.11' 'NEEDRESTART-KSTA: 3' 'NEEDRESTART-SVC: docker.service' 'NEEDRESTART-SVC: containerd.service' 'NEEDRESTART-SESS: pi @ user manager' > "$T/nr"
printf '%s\n' 'Package: tofu' 'Pin: version 1.*' 'Pin-Priority: 990' '' 'Package: docker-compose-plugin' 'Pin: version 5.*' 'Pin-Priority: 990' > "$T/pins"
export FAKE_UPGRADABLE="$T/upgradable" FAKE_NR="$T/nr" FAKE_AUDIT="$T/audit"
export OSR_HOST=fastpi OSR_PROM="$T/out.prom" OSR_HISTORY="$T/history" OSR_SINCE="2026-11-30 05:15:00" OSR_PINS="$T/pins" \
       OSR_MODULES="$T/modules" OSR_KERNEL="6.18.60+rpt-rpi-2712" OSR_REBOOT_FILE="$T/reboot-required" OSR_NOW=1800000000

run() { : > "$T_LOG"; bash "$HERE/os-update-report.sh" > "$T/stdout" 2>&1; echo $? > "$T/rc"; }

echo "== a good run"
run
[[ $(cat "$T/rc") == 0 ]] && ok "exit 0" || bad "exit 0" "$(cat "$T/stdout")"
has "run ok" 'os_updates_run_ok{host="fastpi"} 1'
has "timestamp" 'os_updates_last_run_timestamp_seconds{host="fastpi"} 1800000000'
has "two runs since the start, three packages" 'os_updates_installed{host="fastpi",packages="docker-compose-plugin docker-ce-cli linux-image-6.18.70+rpt-rpi-2712"} 3'
hasnt "an older run and a manual install are not counted" 'libc6'
hasnt "a manual install is not counted" 'needrestart '
has "docker engine waits (blacklist)" 'os_updates_held{host="fastpi",reason="engine",packages="docker-ce 5:29.10.1-1~debian.13~trixie, containerd.io 2.4.3-1~debian.13~trixie"} 2'
has "major held by the pin" 'os_updates_held{host="fastpi",reason="major",packages="tofu 2.0.0"} 1'
has "anything else left upgradable" 'os_updates_held{host="fastpi",reason="other",packages="foo-tool 2.0"} 1'
hasnt "a newer version inside the pin is not a major" 'docker-compose-plugin 5.8.1'
has "new kernel of the running flavour" 'os_updates_reboot_required{host="fastpi",kernel="6.18.70+rpt-rpi-2712"} 1'
has "services left for an attended restart" 'os_updates_restart_pending{host="fastpi",services="docker.service containerd.service"} 2'
grep -q 'docker compose version' "$T_LOG" && ok "docker client checked after its update" || bad "docker client checked" "$(cat "$T_LOG")"
grep -q 'apt-get' "$T_LOG" && bad "no rollback on a good check" "$(cat "$T_LOG")" || ok "no rollback on a good check"

echo "== failed docker check rolls the client packages back and holds them"
FAKE_DOCKER_FAIL=1 run
[[ $(cat "$T/rc") == 1 ]] && ok "exit 1" || bad "exit 1" "rc=$(cat "$T/rc")"
has "run not ok" 'os_updates_run_ok{host="fastpi"} 0'
has "failed check named" 'os_updates_check_failed{host="fastpi",check="docker-client"} 1'
grep -q 'apt-get install -y --allow-downgrades docker-compose-plugin=5.8.0-1~debian.13~trixie docker-ce-cli=5:29.10.0-1~debian.13~trixie' "$T_LOG" && ok "downgrade to the old versions" || bad "downgrade" "$(cat "$T_LOG")"
grep -q 'apt-mark hold docker-compose-plugin docker-ce-cli' "$T_LOG" && ok "held until the owner looks" || bad "held" "$(cat "$T_LOG")"

echo "== unattended-upgrades failed, dpkg half-configured"
echo "The following packages are only half configured" > "$T/audit"
SERVICE_RESULT=exit-code run
has "run not ok" 'os_updates_run_ok{host="fastpi"} 0'
has "service result named" 'os_updates_check_failed{host="fastpi",check="unattended-upgrade"} 1'
has "dpkg audit named" 'os_updates_check_failed{host="fastpi",check="dpkg-audit"} 1'
rm -f "$T/audit"

echo "== nothing new, no kernel, reboot file"
printf 'Listing...\n' > "$T/upgradable"; printf 'NEEDRESTART-VER: 3.11\n' > "$T/nr"
OSR_SINCE="2026-12-01 00:00:00" OSR_KERNEL="6.18.70+rpt-rpi-2712" run
has "nothing installed" 'os_updates_installed{host="fastpi",packages=""} 0'
has "running newest kernel" 'os_updates_reboot_required{host="fastpi",kernel=""} 0'
has "nothing pending" 'os_updates_restart_pending{host="fastpi",services=""} 0'
touch "$T/reboot-required"
OSR_SINCE="2026-12-01 00:00:00" OSR_KERNEL="6.18.70+rpt-rpi-2712" run
has "reboot-required file counts (firmware, libc)" 'os_updates_reboot_required{host="fastpi",kernel=""} 1'
ls "$T" | grep -q 'out.prom.' && bad "no temp file left" || ok "no temp file left"

echo "== bare file for a copy next to fastpi's own series"
OSR_BARE=1 run
grep -q '^#' "$T/out.prom" && bad "no HELP/TYPE with OSR_BARE=1" || ok "no HELP/TYPE with OSR_BARE=1"
has "samples still there" 'os_updates_run_ok{host="fastpi"} 1'

echo "== --help"
bash "$HERE/os-update-report.sh" --help | grep -q 'Usage' && ok "--help prints usage" || bad "--help"

echo "passed $PASS, failed $FAIL"
[[ $FAIL == 0 ]]
