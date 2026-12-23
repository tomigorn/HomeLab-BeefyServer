#!/usr/bin/env bash
# update-project.sh <compose-dir> <mode> [backup-paths...]
#   mode: pull | build | recreate (always force-recreates) | snapshot (saves compose + .env BEFORE you edit an image ref; the next run restores it on rollback)
# Follows _global/UPDATE-RUNBOOK.md: snapshot image IDs, pull/build, stop and back up stateful paths
# (bind dirs or "vol:<name>"), start/recreate, wait, verify every container of the
# project is running (and healthy if it has a healthcheck) with no crash loop;
# on failure restore compose/.env from the snapshot (a plain up then also reverts services whose config changed without an image change), re-tag the old images (tag refs) and recreate on the old image ids, pinned when compose still names another ref (automatic rollback).
# Before any change every old image gets rollback.invalid/<repo>:<date>-<project> (a dangling prune cannot take it; one namespace Cup excludes, sorted after the real tags); the last ROLLBACK_KEEP (3) per repo and project stay.
# After a successful run it reports other projects' running containers made from the same tag that still run the old image ("shared tag:" lines, with the command that recreates them).
# Everything it writes under ~/backups is owner-only (umask 077, dirs 0700, files 0600): the backups hold databases and secrets.
# Env: SERVICES (pull/build/recreate only these, --no-deps; every name must be a service of the project (docker compose config --services), else exit 2 before anything changes; the verify still covers the whole project), WAIT (45), CHECK (functional check, a shell command; retried CHECK_TRIES=6 times 10 s apart),
#      POST_CHECK=0 (skip the customization check: post-update-check.sh runs after CHECK whenever _global/post-update.d/<dir name>.sh exists, Docker/CUSTOMIZATIONS.md),
#      TEST_FORCE_FAIL=1 (the verify fails: rollback drill). Exit 0 ok, 1 rolled back, 2 nothing changed (no project, the build failed, a backup failed or a backup path is missing), 3 rollback did not verify or the data restore failed.
# Backups (bind paths and volumes both go through the helper container, no sudo: the units run with NoNewPrivileges): a failed or empty backup, or a missing path, aborts before up -d (old images re-tagged, stopped containers started again). A rollback after an image change restores this run's backups first (the failed data stays next to it as <path>.failed-update-<time>, a volume's as vol-<name>.failed-update-<time>.tgz); if that restore fails the services stay stopped (exit 3): the old image never starts on migrated data.
set -uo pipefail
umask 077
# beefy: buntu is outside the docker group on purpose; by hand it goes through sudo, the auto-update service has the group.
if ! docker info >/dev/null 2>&1 && sudo -n docker info >/dev/null 2>&1; then docker() { sudo -n docker "$@"; }; export -f docker; fi
dir=$1; mode=$2; shift 2
here=$(cd "$(dirname "$0")" && pwd)
cd "$dir" || { echo "FAIL $dir: no such dir"; exit 2; }
proj=$(docker compose config --format json 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])' 2>/dev/null)
[[ -n $proj && $proj != */* && $proj != .* ]] || { echo "FAIL $dir: docker compose config gave no project name, nothing changed"; exit 2; }
if [[ $mode != snapshot && -n ${SERVICES:-} ]]; then
  valid=$(docker compose config --services 2>/dev/null | tr '\n' ' '); valid=${valid% }
  [[ -n $valid ]] || { echo "FAIL $dir: docker compose config --services gave no services, nothing changed"; exit 2; }
  for s in $SERVICES; do [[ " $valid " == *" $s "* ]] || unknown+=" $s"; done
  [[ -z ${unknown:-} ]] || { echo "ABORTED $proj: SERVICES names${unknown} not a service of this project (valid: $valid), nothing changed"; exit 2; }
fi
bk="$HOME/backups/pre-update/$(date +%F)/$proj"; mkdir -p "$bk"; chmod 700 "$HOME/backups/pre-update" "${bk%/*}" "$bk"
pending="$HOME/backups/pre-update/pending/$proj"
name=$(basename "$(pwd -P)")
# tar helper for volume backups and restores, pinned by digest (multi-arch index: fastpi arm64, beefy amd64)
HELPER_IMAGE=${HELPER_IMAGE:-alpine:3.24.3@sha256:be2656061b536c1883c4034790e21d0a09c5aaaf51968b89368a3c0371ea2c9a}

# The files that define the image refs: the compose files the containers were started from (or the default names here) and .env.
compose_files() {
  local ids f; ids=$(docker compose ps -q 2>/dev/null)
  [[ -n $ids ]] && docker inspect -f '{{index .Config.Labels "com.docker.compose.project.config_files"}}' $ids 2>/dev/null | tr ',' '\n' | sort -u | grep -v '^$' && return
  for f in compose.yaml compose.yml docker-compose.yaml docker-compose.yml; do [[ -f $f ]] && { echo "$PWD/$f"; break; }; done
  for f in compose.override.yaml compose.override.yml docker-compose.override.yaml docker-compose.override.yml; do [[ -f $f ]] && echo "$PWD/$f"; done
}
take_snapshot() {  # take_snapshot <dir>: copies the files with their absolute paths under <dir>/root, list in <dir>/files
  local to=$1 f; rm -rf "$to"; mkdir -p "$to/root"; chmod 700 "$to"
  { compose_files; [[ -f .env ]] && echo "$PWD/.env"; } | sort -u > "$to/files"
  while read -r f; do [[ -f $f ]] && { cp --parents "$f" "$to/root" 2>/dev/null || sudo -n cp --parents "$f" "$to/root"; }; done < "$to/files"
  touch "$to/taken"; chmod -R go-rwx "$to" 2>/dev/null || sudo -n chmod -R go-rwx "$to"
}
restored=0
restore_snapshot() {
  local f n=0; [[ -f $snap/files ]] || return 0
  while read -r f; do
    [[ -f $snap/root$f ]] && ! cmp -s "$snap/root$f" "$f" 2>/dev/null || continue
    { cp "$snap/root$f" "$f" 2>/dev/null || sudo -n cp "$snap/root$f" "$f"; } && { echo "  rollback: restored $f"; n=$((n + 1)); }
  done < "$snap/files"
  (( n )) || echo "  rollback: compose/.env unchanged since the snapshot"
  restored=$n
}

if [[ $mode == snapshot ]]; then
  take_snapshot "$pending"; echo "snapshot $proj: $(wc -l < "$pending/files") files -> $pending (edit the image refs now, then run pull|build|recreate within 12 h)"; exit 0
fi
echo "=== $proj ($dir) mode=$mode"
for b in "$@"; do [[ $b == vol:* || -e $b ]] || { echo "  backup: FAIL $b(missing)"; echo "ABORTED $proj: backup path missing, nothing changed"; exit 2; }; done
stamp=$(date +%H%M%S); snap="$bk/compose-snapshot-$stamp"; from_pending=0
if [[ -f $pending/taken ]] && (( $(date +%s) - $(stat -c %Y "$pending/taken") < 43200 )); then
  mv "$pending" "$snap"; from_pending=1; echo "  snapshot: the one taken before the edit -> $snap"
else
  [[ -d $pending ]] && { echo "  snapshot: pending one is stale (> 12 h), not used"; rm -rf "$pending"; }
  take_snapshot "$snap"; echo "  snapshot: compose/.env -> $snap"
fi
custom=""
[[ ${POST_CHECK:-1} != 0 && -f ${POST_UPDATE_DIR:-$here/../post-update.d}/$name.sh ]] && custom="$here/post-update-check.sh $name"
# custom_check: the project's customizations (post-update-check.sh), retried like CHECK; on failure prints the missing ids.
custom_check() {
  local out i
  for i in $(seq 1 "${CHECK_TRIES:-6}"); do out=$(bash -c "$custom" 2>&1) && { echo "  custom: OK ($name)"; return 0; }; (( i < ${CHECK_TRIES:-6} )) && sleep 10; done
  echo "  custom: FAIL $(sed -n 's/^FAILED: //p' <<<"$out" | tail -1)"; grep -E '^  FAIL ' <<<"$out" | head -8 | sed 's/^/  /'; return 1
}

# snapshot: container -> "ref|imageid|containerid|restartcount|service|rollbacktag". The container id
# and RestartCount are the baseline: RestartCount is a LIFETIME counter, so the
# verify must compare the DELTA during this update, not demand it be 0 - a project
# member that restarted once days ago and is NOT recreated here would otherwise
# trip a false rollback.
declare -A oldid rbid
while read -r cname ref id rc svc _; do
  iid=$(docker inspect -f '{{.Image}}' "$cname")
  repo=${ref%%@*}; [[ ${repo##*/} == *:* ]] && repo=${repo%:*}
  rb="rollback.invalid/${repo//:/-}:$(date +%F)-$proj"; [[ -n ${rbid[$rb]:-} && ${rbid[$rb]} != "$iid" ]] && rb+="-$cname"
  if [[ -n $iid && $ref != sha256:* ]] && docker tag "$iid" "$rb" 2>/dev/null; then rbid[$rb]=$iid; else rb=""; fi
  oldid[$cname]="$ref|$iid|$id|$rc|$svc|$rb"
done < <(ids=$(docker compose ps -q); [[ -n $ids ]] && docker inspect -f '{{.Name}} {{.Config.Image}} {{.Id}} {{.RestartCount}} {{index .Config.Labels "com.docker.compose.service"}} {{index .Config.Labels "com.docker.compose.project.config_files"}}' $ids | sed 's|^/||')
# the config's service list (honouring SERVICES): a removed service is not verified (no rollback for it), a new one is checked after up
cfgsvcs=" $(docker compose config --services 2>/dev/null | tr '\n' ' ')"
if [[ $cfgsvcs != " " ]]; then
  for n in "${!oldid[@]}"; do
    IFS='|' read -r _ _ _ _ svc _ <<< "${oldid[$n]}"
    [[ $cfgsvcs == *" $svc "* ]] || { echo "  removed: $n (service $svc is no longer in the config)"; unset "oldid[$n]"; }
  done
fi
oldsvcs=" "; for n in "${!oldid[@]}"; do IFS='|' read -r _ _ _ _ svc _ <<< "${oldid[$n]}"; oldsvcs+="$svc "; done
newsvcs=""; for s in $cfgsvcs; do [[ $oldsvcs == *" $s "* || ( -n ${SERVICES:-} && " $SERVICES " != *" $s "* ) ]] || newsvcs+=" $s"; done
for n in "${!oldid[@]}"; do echo "  before: $n ${oldid[$n]}"; done
# keep the newest ROLLBACK_KEEP rollback tags per repo for this project
for rb in "${!rbid[@]}"; do
  docker image ls --format '{{.Repository}}:{{.Tag}}' "${rb%:*}" 2>/dev/null | grep -E ":[0-9]{4}-[0-9]{2}-[0-9]{2}-$proj\$" | sort -r | tail -n +$(( ${ROLLBACK_KEEP:-3} + 1 )) | xargs -r docker image rm >/dev/null 2>&1
done

# Traefik: the new tag must load the local plugins before it may replace the edge (Traefik README "Updating Traefik").
if [[ -x scripts/traefik-plugin-test.sh ]]; then
  t=$(docker compose config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["services"]["traefik"]["image"].rsplit(":",1)[1])')
  (umask 022; scripts/traefik-plugin-test.sh "$t") || { echo "FAIL $proj: plugin test failed on traefik:$t, nothing changed"; (( from_pending )) && [[ ! -e $pending ]] && mv "$snap" "$pending"; exit 2; }
fi

# build_images: compose v5 always builds through bake, which refuses a "build: network: host" without --allow=network.host and compose build cannot pass it; such projects get compose's own bake definition (--print) built with that entitlement
build_images() {
  local def; def=$(docker compose build --pull --print ${SERVICES:-} 2>/dev/null)
  if [[ -n $def ]] && python3 -c 'import json,sys; sys.exit(not any(t.get("network") == "host" for t in json.load(sys.stdin).get("target", {}).values()))' <<<"$def" 2>/dev/null; then
    docker buildx bake -f - --allow=network.host --progress quiet <<<"$def"
  else
    docker compose build --pull -q ${SERVICES:-}
  fi
}
case $mode in
  pull)     pout=$(docker compose pull -q --ignore-buildable ${SERVICES:-} 2>&1); prc=$?
            grep -viE 'pulling|pulled|^$' <<<"$pout" | head -5
            if (( prc )); then
              echo "  pull: FAIL (exit $prc)"
              for n in "${!oldid[@]}"; do IFS='|' read -r ref iid _ _ _ _ <<< "${oldid[$n]}"; [[ $ref == *@* || $ref == sha256:* ]] || docker tag "$iid" "$ref" 2>/dev/null; done
              (( from_pending )) && [[ ! -e $pending ]] && mv "$snap" "$pending"
              echo "ABORTED $proj: pull failed, nothing updated"; exit 2
            fi ;;
  build)    bout=$(build_images 2>&1); brc=$?
            grep -vE '^\s*$' <<<"$bout" | tail -3
            if (( brc )); then
              echo "  build: FAIL (exit $brc)"
              for n in "${!oldid[@]}"; do IFS='|' read -r ref iid _ _ _ _ <<< "${oldid[$n]}"; [[ $ref == *@* || $ref == sha256:* ]] || docker tag "$iid" "$ref" 2>/dev/null; done
              (( from_pending )) && [[ ! -e $pending ]] && mv "$snap" "$pending"
              echo "ABORTED $proj: build failed, nothing updated (old images re-tagged, nothing recreated)"; exit 2
            fi ;;
  recreate) : ;;
esac

# backups: cold (services stopped after the pull), so a live database is never copied mid-write
if (( $# )); then docker compose stop ${SERVICES:-} 2>&1 | grep -E 'Stopped|Error|error' | head -8; fi
# one "<path or vol:name>|<tgz>" line per backup of this run: the rollback restores exactly these
manifest="$bk/backups-$stamp.list"; : > "$manifest"; bkfail=""
for b in "$@"; do
  if [[ $b == vol:* ]]; then v=${b#vol:}; f="$bk/vol-$v.tgz"; docker run --rm -v "$v":/from:ro "$HELPER_IMAGE" tar czf - -C /from . > "$f"
  elif [[ -e $b ]]; then f="$bk/$(basename "$b").tgz"; docker run --rm -v "$(dirname "$b")":/from:ro "$HELPER_IMAGE" tar czf - -C /from "$(basename "$b")" > "$f"
  else bkfail+=" $b(missing)"; continue; fi
  if (( $? == 0 )) && [[ -s $f ]]; then echo "$b|$f" >> "$manifest"; echo "  backup: $b -> $f"; else bkfail+=" $b"; fi
done
if [[ -n $bkfail ]]; then
  echo "  backup: FAIL$bkfail"
  for n in "${!oldid[@]}"; do IFS='|' read -r ref iid _ _ _ _ <<< "${oldid[$n]}"; [[ $ref == *@* || $ref == sha256:* ]] || docker tag "$iid" "$ref" 2>/dev/null; done
  docker compose start ${SERVICES:-} 2>&1 | grep -E 'Started|Error|error' | head -8
  (( from_pending )) && [[ ! -e $pending ]] && mv "$snap" "$pending"
  echo "ABORTED $proj: backup failed, nothing updated (old images re-tagged, stopped containers started again)"; exit 2
fi

# recreate means recreate: a change only in bind-mounted code is invisible to compose
force=""; [[ $mode == recreate ]] && force="--force-recreate"
docker compose up -d --remove-orphans $force ${SERVICES:+--no-deps $SERVICES} 2>&1 | grep -E 'Recreat|Creat|Error|error' | head -8
# compose keeps a container whose tag another project's pull already moved to a new image
stale=""
for n in "${!oldid[@]}"; do
  IFS='|' read -r _ _ _ _ svc _ <<< "${oldid[$n]}"
  [[ -n ${SERVICES:-} && " $SERVICES " != *" $svc "* ]] && continue
  read -r cref cimg < <(docker inspect -f '{{.Config.Image}} {{.Image}}' "$n" 2>/dev/null) || continue
  [[ -z $cref || $cref == *@* || $cref == sha256:* ]] && continue
  want=$(docker image inspect -f '{{.Id}}' "$cref" 2>/dev/null) || continue
  [[ -n $want && $want != "$cimg" && " $stale " != *" $svc "* ]] && stale+=" $svc"
done
if [[ -n $stale ]]; then
  echo "  stale :$stale (tag already on a newer image, force-recreated)"
  docker compose up -d --no-deps --force-recreate $stale 2>&1 | grep -E 'Recreat|Creat|Error|error' | head -8
fi

sleep "${WAIT:-45}"
ok=1; svcs=""; changed=0
for n in "${!oldid[@]}"; do
  IFS='|' read -r _ oldimg oldcid oldrc _ _ <<< "${oldid[$n]}"
  info=$(docker inspect -f '{{.State.Status}}|{{if index .State "Health"}}{{(index .State "Health").Status}}{{else}}nohc{{end}}|{{.Image}}|{{.Id}}|{{.RestartCount}}' "$n" 2>/dev/null || echo "missing|-|-|-|0")
  IFS='|' read -r status health newimg newcid newrc <<< "$info"
  # A recreated container is a NEW container (id changed) whose count starts at 0;
  # an untouched one keeps its old id and lifetime count. A crash loop shows up as
  # restarts DURING this window: >=2 on a fresh container, or any rise on an
  # untouched one.
  if [[ "$newcid" == "$oldcid" ]]; then crashloop=$(( newrc > oldrc )); else crashloop=$(( newrc >= 2 )); fi
  upd=$( [[ "$newimg" == "$oldimg" ]] && echo unchanged || echo UPDATED )
  echo "  after : $n $status $health rc=$oldrc->$newrc  image $upd"
  [[ $upd == UPDATED ]] && changed=1
  [[ $upd == UPDATED || $status != running ]] && svcs+=" $(docker inspect -f '{{index .Config.Labels "com.docker.compose.service"}}' "$n" 2>/dev/null)"
  [[ $status == running && ( $health == healthy || $health == nohc || $health == starting ) && $crashloop -eq 0 ]] || ok=0
done
for s in $newsvcs; do
  cid=$(docker compose ps -a -q "$s" 2>/dev/null | head -1)
  info=$([[ -n $cid ]] && docker inspect -f '{{.State.Status}}|{{if index .State "Health"}}{{(index .State "Health").Status}}{{else}}nohc{{end}}|{{.Image}}|{{.Id}}|{{.RestartCount}}' "$cid" 2>/dev/null || echo "missing|-|-|-|0")
  IFS='|' read -r status health _ _ newrc <<< "$info"
  echo "  after : new service $s $status $health rc=$newrc"
  svcs+=" $s"
  [[ $status == running && ( $health == healthy || $health == nohc || $health == starting ) && $newrc -lt 2 ]] || ok=0
done
if (( ok )) && [[ -n ${CHECK:-} ]]; then
  for i in $(seq 1 "${CHECK_TRIES:-6}"); do bash -c "$CHECK" >/dev/null 2>&1 && break; (( i < ${CHECK_TRIES:-6} )) && sleep 10; done \
    && echo "  check : OK ($CHECK)" || { echo "  check : FAIL ($CHECK)"; ok=0; }
fi
if (( ok )) && [[ -n $custom ]]; then custom_check || ok=0; fi
[[ ${TEST_FORCE_FAIL:-0} == 1 ]] && { echo "  check : FAIL (forced by TEST_FORCE_FAIL)"; ok=0; }
# shared_tags: other projects' running containers made from one of this project's tags that still run the image the tag pointed at before (compose never notices)
shared_tags() {
  local n ref want ids name cref cimg p wd svc; declare -A tagid=()
  for n in "${!oldid[@]}"; do
    read -r ref _ < <(docker inspect -f '{{.Config.Image}} {{.Image}}' "$n" 2>/dev/null) || continue
    [[ -z $ref || $ref == *@* || $ref == sha256:* || -n ${tagid[$ref]:-} ]] && continue
    want=$(docker image inspect -f '{{.Id}}' "$ref" 2>/dev/null) && [[ -n $want ]] && tagid[$ref]=$want
  done
  (( ${#tagid[@]} )) || return 0
  ids=$(docker ps -q 2>/dev/null); [[ -n $ids ]] || return 0
  while IFS='|' read -r name cref cimg p wd svc; do
    want=${tagid[$cref]:-}; name=${name#/}
    [[ -n $want && $cimg != "$want" && $p != "$proj" ]] || continue
    echo "  shared tag: $cref also runs in $name ($p/$svc) on the old image $(sid "$cimg"), the tag is on $(sid "$want"): SERVICES=$svc $here/update-project.sh $wd recreate"
  done < <(docker inspect -f '{{.Name}}|{{.Config.Image}}|{{.Image}}|{{index .Config.Labels "com.docker.compose.project"}}|{{index .Config.Labels "com.docker.compose.project.working_dir"}}|{{index .Config.Labels "com.docker.compose.service"}}' $ids 2>/dev/null)
}
sid() { local i=${1#sha256:}; echo "${i:0:12}"; }
if (( ok )); then shared_tags; echo "OK $proj"; exit 0; fi

echo "ROLLBACK $proj${svcs:+ (only:$svcs)}"
restore_snapshot
# a tag ref points at the old image again; a digest ref still names it
for n in "${!oldid[@]}"; do IFS='|' read -r ref iid _ _ _ _ <<< "${oldid[$n]}"; [[ $ref == *@* || $ref == sha256:* ]] || docker tag "$iid" "$ref" 2>/dev/null; done
# only what changed or is down; nothing changed (a forced drill) = SERVICES, else the whole project
svcs=${svcs:-${SERVICES:-}}
# restore_data: the new image may have migrated the data one way; put back this run's cold backups before the old image starts
restore_data() {
  local b f v fails=0
  docker compose stop ${SERVICES:-} 2>&1 | grep -E 'Error|error' | head -8
  while IFS='|' read -r b f; do
    if [[ $b == vol:* ]]; then v=${b#vol:}
      docker run --rm -v "$v":/from:ro "$HELPER_IMAGE" tar czf - -C /from . > "$bk/vol-$v.failed-update-$stamp.tgz" \
        && docker run --rm -i -v "$v":/to "$HELPER_IMAGE" sh -c 'find /to -mindepth 1 -delete && tar xzf - -C /to' < "$f" \
        && echo "  rollback: volume $v data restored from $f (failed data: $bk/vol-$v.failed-update-$stamp.tgz)" || { echo "  rollback: FAIL volume $v data restore"; fails=1; }
    else
      docker run --rm -v "$(dirname "$b")":/d "$HELPER_IMAGE" mv "/d/$(basename "$b")" "/d/$(basename "$b").failed-update-$stamp" \
        && docker run --rm -i -v "$(dirname "$b")":/d "$HELPER_IMAGE" tar xzf - -C /d < "$f" \
        && echo "  rollback: $b data restored from $f (failed data: $b.failed-update-$stamp)" || { echo "  rollback: FAIL $b data restore"; fails=1; }
    fi
  done < "$manifest"
  return $fails
}
if (( changed )) && [[ -s $manifest ]]; then
  restore_data || { echo "ROLLBACK FAILED $proj: data restore failed, services left stopped (the old image must not start on migrated data): restore by hand from $bk"; exit 3; }
  [[ -n ${SERVICES:-} ]] && svcs=$SERVICES || svcs=""
fi
# compose still naming another ref than the old container ran (edited without a snapshot): pin that service to its rollback tag
want=$(docker compose config --format json 2>/dev/null | python3 -c 'import json,sys; [print(k, v.get("image","")) for k, v in json.load(sys.stdin)["services"].items()]' 2>/dev/null)
pins=""
for n in "${!oldid[@]}"; do
  IFS='|' read -r ref _ _ _ svc rb <<< "${oldid[$n]}"
  [[ -z $svcs || " $svcs " == *" $svc "* ]] || continue
  now=$(awk -v s="$svc" '$1==s {print $2}' <<<"$want")
  [[ -n $now && $now != "$ref" ]] || continue
  if [[ -n $rb ]]; then pins+="  $svc:"$'\n'"    image: $rb"$'\n'"    pull_policy: never"$'\n'; echo "  rollback: WARN compose names $now for $svc, the old container ran $ref: pinned to $rb until you revert that edit (the next up -d moves it)"
  else echo "  rollback: WARN compose names $now for $svc, the old container ran $ref, and there is no rollback tag"; fi
done
fargs=()
if [[ -n $pins ]]; then
  printf 'services:\n%s' "$pins" > "$bk/rollback-override.yaml"
  while read -r f; do fargs+=(-f "$f"); done < <(compose_files)
  fargs=(-p "$proj" "${fargs[@]}" -f "$bk/rollback-override.yaml")
fi
docker compose "${fargs[@]}" up -d --force-recreate ${svcs:+--no-deps $svcs} 2>&1 | tail -3
# restored compose/.env: a plain up also reverts services outside that subset whose config changed without an image change
if (( restored )) && [[ -n $svcs ]]; then docker compose "${fargs[@]}" up -d ${SERVICES:+--no-deps $SERVICES} 2>&1 | grep -E 'Recreat|Creat|Error|error' | head -8; fi
sleep "${ROLLBACK_WAIT:-20}"
docker compose ps --format '{{.Name}} {{.Status}}'
back=1
for n in "${!oldid[@]}"; do
  IFS='|' read -r _ oldimg _ _ _ _ <<< "${oldid[$n]}"
  [[ $(docker inspect -f '{{.State.Status}} {{.Image}}' "$n" 2>/dev/null) == "running $oldimg" ]] || { echo "  rollback: $n not running on its old image"; back=0; }
done
if (( back )) && [[ -n ${CHECK:-} ]]; then
  for i in $(seq 1 "${CHECK_TRIES:-6}"); do bash -c "$CHECK" >/dev/null 2>&1 && break; (( i < ${CHECK_TRIES:-6} )) && sleep 10; done || { echo "  rollback: check still failing"; back=0; }
fi
if (( back )) && [[ -n $custom ]]; then custom_check || { echo "  rollback: customizations still missing"; back=0; }; fi
(( back )) && { echo "ROLLED BACK $proj"; exit 1; }
echo "ROLLBACK FAILED $proj"
exit 3
