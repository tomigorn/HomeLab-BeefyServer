#!/usr/bin/env bash
# Runs prune-backups.sh against a fixture tree with fake mtimes. Usage: scripts/test_prune_backups.sh
HERE=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL+1)); echo "  FAIL $1 ${2:-}"; }
exists() { [[ -e $2 ]] && ok "$1" || bad "$1" "missing $2"; }
gone()   { [[ ! -e $2 ]] && ok "$1" || bad "$1" "still there: $2"; }
mk() { # mk <days-old> <path>: file or dir (path ending /) with all mtimes set
  local d=$1 p=$2; if [[ $p == */ ]]; then mkdir -p "$p"; echo x > "$p/f"; else mkdir -p "${p%/*}"; echo x > "$p"; fi
  find "$p" -exec touch -h -d "$d days ago" {} +
}
R=$T/b; mkdir -p "$R"
# dated layout: project dirs under date folders
mk 60 "$R/2026-10-01/proj-a/"; mk 50 "$R/2026-10-11/proj-a/"; mk 60 "$R/2026-10-01/proj-b/"; mk 5 "$R/2026-12-18/proj-c/"
mk 90 "$R/2026-09-01-majors/proj-d/"; touch -d "90 days ago" "$R/2026-09-01-majors" "$R/2026-10-01" "$R/2026-10-11"
# flat layout: kind = first word
mk 70 "$R/pre-one-2026-10-10/"; mk 45 "$R/pre-two-2026-11-01/"; mk 3 "$R/pre-three-2026-12-20/"
mk 80 "$R/dt-2026-10-01.dump"; mk 40 "$R/dt-2026-11-01.dump"; mk 90 "$R/.env.bak-2026-09-01"; mk 61 "$R/20261001-120000-seerr-x/"
mk 90 "$R/pending/x/"; mk 90 "$R/skipme/x/"
# a symlink to a folder outside: must survive, target untouched
mkdir -p "$T/outside"; echo keep > "$T/outside/f"; touch -d "200 days ago" "$T/outside/f"; ln -s "$T/outside" "$R/old-link"; touch -h -d "200 days ago" "$R/old-link"
# newest file inside makes a unit young
mk 90 "$R/inner-2026-09-01/"; touch -d "2 days ago" "$R/inner-2026-09-01/f"

echo "dry run"
out=$(bash "$HERE/prune-backups.sh" --dry-run "$R" skipme); rc=$?
[[ $rc == 0 ]] && ok "dry run exits 0" || bad "dry run exit" "$rc"
exists "dry run deletes nothing" "$R/2026-10-01/proj-b"
grep -q "^DELETE.*proj-a.*2026-10-01/proj-a" <<< "$out" && ok "lists old proj-a" || bad "lists old proj-a" "$out"
grep -q "SUMMARY.*delete=4 .*dry_run=1" <<< "$out" && ok "summary counts" || bad "summary counts" "$(tail -1 <<< "$out")"
echo "real run"
out=$(bash "$HERE/prune-backups.sh" "$R" skipme); rc=$?
[[ $rc == 0 ]] && ok "run exits 0" || bad "run exit" "$rc"
gone   "old proj-a deleted" "$R/2026-10-01/proj-a"
exists "newest proj-a kept although > 30 days" "$R/2026-10-11/proj-a"
exists "only proj-b kept (newest of kind)" "$R/2026-10-01/proj-b"
exists "only proj-d kept (newest of kind)" "$R/2026-09-01-majors/proj-d"
exists "recent proj-c kept" "$R/2026-12-18/proj-c"
gone   "pre-one deleted" "$R/pre-one-2026-10-10"
gone   "pre-two deleted" "$R/pre-two-2026-11-01"
exists "pre-three (newest, recent) kept" "$R/pre-three-2026-12-20"
gone   "old dt dump deleted" "$R/dt-2026-10-01.dump"
exists "newest dt dump kept (40 days)" "$R/dt-2026-11-01.dump"
exists "only .env.bak kept (newest of kind env)" "$R/.env.bak-2026-09-01"
exists "only seerr kept after stamp strip" "$R/20261001-120000-seerr-x"
exists "pending skipped" "$R/pending/x"
exists "named skip honoured" "$R/skipme/x"
exists "unit with a young file kept" "$R/inner-2026-09-01"
[[ -L $R/old-link ]] && ok "symlink kept" || bad "symlink kept"
exists "symlink target untouched" "$T/outside/f"
[[ ! -d $R/2026-10-01 ]] && bad "date folder with a kept unit stays" || ok "date folder with a kept unit stays"
echo "empty date folders are removed"
mk 90 "$R/2026-08-01/proj-a/"; mk 90 "$R/2026-08-01/proj-z/"; mk 1 "$R/2026-12-22/proj-z/"; touch -d "90 days ago" "$R/2026-08-01"
bash "$HERE/prune-backups.sh" "$R" skipme >/dev/null
gone "empty date folder removed" "$R/2026-08-01"
echo "guards"
bash "$HERE/prune-backups.sh" "$T/outside/f" >/dev/null 2>&1; [[ $? == 2 ]] && ok "refuses a non-directory" || bad "refuses a non-directory"
ln -s "$R" "$T/rootlink"; bash "$HERE/prune-backups.sh" "$T/rootlink" >/dev/null 2>&1; [[ $? == 2 ]] && ok "refuses a symlink root" || bad "refuses a symlink root"
KEEP_DAYS=1 bash "$HERE/prune-backups.sh" --dry-run "$R" skipme | grep -q "^DELETE.*pre-two\|SUMMARY" && ok "KEEP_DAYS override" || bad "KEEP_DAYS override"
echo "$PASS passed, $FAIL failed"; [[ $FAIL == 0 ]]
