#!/usr/bin/env bash
# Retention for ad-hoc backup folders: deletes entries older than KEEP_DAYS (default 30), always keeps the newest entry per kind.
# Usage: prune-backups.sh [--dry-run] <root> [name-to-skip ...]
# Unit and kind: a top-level folder named YYYY-MM-DD[-suffix] is a container, each child is a unit and its name is the kind (project);
# any other top-level entry is a unit, its kind is the first word of the name (leading dots and a YYYYMMDD-HHMMSS- stamp dropped; split at - _ .).
# Age = newest mtime inside the unit. Never follows symlinks, never leaves the filesystem (find -xdev, rm --one-file-system), only touches units below <root>.
# Env: KEEP_DAYS, PRUNE_SKIP (space-separated names skipped at the top level, default "pending").
set -uo pipefail
dry=0; [[ ${1:-} == --dry-run ]] && { dry=1; shift; }
root=${1:?usage: prune-backups.sh [--dry-run] <root> [name-to-skip ...]}; shift
keep_days=${KEEP_DAYS:-30}; skip=" ${PRUNE_SKIP-pending} $* "
[[ -d $root && ! -L $root ]] || { echo "not a plain directory: $root" >&2; exit 2; }
root=$(cd "$root" && pwd -P)
kind_of() { local n=${1#"${1%%[!.]*}"}; n=${n#[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9]-}; n=${n%%[-_.]*}; echo "${n,,}"; }
rows=$(mktemp); trap 'rm -f "$rows"' EXIT
add() { # add <unit> <kind> <container>
  local m; m=$(find "$1" -xdev -printf '%T@\n' 2>/dev/null | sort -n | tail -1)
  printf '%s\t%s\t%s\t%s\n' "${m%.*}" "$2" "$1" "$3" >> "$rows"
}
while IFS= read -r -d '' c; do
  n=${c##*/}; [[ $skip == *" $n "* ]] && continue
  if [[ -d $c && $n =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2} ]]; then
    while IFS= read -r -d '' g; do add "$g" "${g##*/}" "$c"; done < <(find "$c" -mindepth 1 -maxdepth 1 -xdev ! -type l -print0 2>/dev/null)
  else add "$c" "$(kind_of "$n")" ""; fi
done < <(find "$root" -mindepth 1 -maxdepth 1 -xdev ! -type l -print0)
now=$(date +%s); cutoff=$((now - keep_days*86400)); total=0; del=0; bytes=0; fail=0
declare -A newest
sorted=$(sort -t$'\t' -k1,1nr -k3,3 "$rows")
while IFS=$'\t' read -r m kind u c; do [[ -n ${newest[$kind]+x} ]] || newest[$kind]=$u; done <<< "$sorted"
while IFS=$'\t' read -r m kind u c; do
  [[ -n $u ]] || continue
  total=$((total+1)); [[ -n $m ]] || m=$now
  age=$(( (now - m) / 86400 ))
  if [[ ${newest[$kind]} == "$u" ]]; then v="KEEP newest-of-kind"
  elif (( m >= cutoff )); then v="KEEP recent"
  else v=DELETE; fi
  sz=$(du -sxb "$u" 2>/dev/null | cut -f1); sz=${sz:-0}
  printf '%s\t%sd\t%s\t%s\t%s\n' "$v" "$age" "$sz" "$kind" "${u#"$root"/}"
  [[ $v == DELETE ]] || continue
  del=$((del+1)); bytes=$((bytes+sz))
  (( dry )) && continue
  if [[ $u == "$root"/* && $u != *..* ]] && rm -rf --one-file-system -- "$u" 2>/dev/null && [[ ! -e $u ]]; then
    [[ -n $c ]] && rmdir --ignore-fail-on-non-empty "$c" 2>/dev/null
  else echo "FAILED to delete: ${u#"$root"/}" >&2; fail=$((fail+1)); fi
done <<< "$sorted"
echo "SUMMARY root=$root units=$total delete=$del bytes=$bytes keep_days=$keep_days dry_run=$dry failed=$fail"
(( fail == 0 ))
