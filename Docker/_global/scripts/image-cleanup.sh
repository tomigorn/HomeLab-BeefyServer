#!/usr/bin/env bash
# Weekly Docker image cleanup. Removes images no container (running or stopped) uses once they have been unused for KEEP_DAYS,
# plus build cache not used for KEEP_DAYS, then the least recently used cache over BUILD_CACHE_MAX. Never touches volumes, networks or containers.
# Rollback safety: update-project.sh rolls back by re-tagging the previous image ID, so a superseded image must stay until the update is long verified.
# First run (no state yet): only images of repositories no container uses are dated by build/pull time; dangling images and older tags of a repository in use (the likely previous versions) start their window now.
# A plain "image prune --filter until" dates by image build time, not by when it became unused, so this keeps its own first-seen-unused clock per image ID.
# Previous version: update-project.sh tags every old image rollback.invalid/<repo>:<date>-<project>. The newest ROLLBACK_KEEP (1) of those per repo and project on an unused image stay whatever their age; older ones go at once.
# The older <repo>:rollback-<date>-<project> form keeps its image for KEEP_DAYS from the date in the tag (else the tag time), then the tag is cleaned like any other.
# Any other tag with "rollback" in it (deliberate manual rollback tags) is never removed.
# Images whose reference appears as a whole word in the repo's compose files or scripts (REPO_DIR) are kept as well: they are something the stack pulls or runs on demand (scanners, parked projects).
# A repo:${VAR} line or a bare repo name (for :latest) only protects repositories no container uses; for a repository in use those name the tag in use, so its other tags are old tags and go.
# IMAGE_CLEANUP_KEEP: space-separated repositories to always keep (images another host's scheduled job runs here).
# Usage: image-cleanup.sh [--dry-run]
# Env: KEEP_DAYS (14), BUILD_CACHE_MAX (5GB, build cache disk space kept), ROLLBACK_KEEP (1, previous versions kept per repo and project), REPO_DIR (the repo root), IMAGE_CLEANUP_STATE (/var/lib/image-cleanup), IMAGE_CLEANUP_TEXTFILE (/var/lib/node-exporter/textfile), DOCKER (docker command)
set -uo pipefail
KEEP_DAYS=${KEEP_DAYS:-14}
BUILD_CACHE_MAX=${BUILD_CACHE_MAX:-5GB}
STATE=${IMAGE_CLEANUP_STATE:-/var/lib/image-cleanup}
TEXTFILE=${IMAGE_CLEANUP_TEXTFILE:-/var/lib/node-exporter/textfile}
usage() { echo "Usage: image-cleanup.sh [--dry-run]"; }
DRY=0
case "$*" in
  "") ;;
  --dry-run) DRY=1 ;;
  -h|--help) usage; exit 0 ;;
  *) echo "image-cleanup.sh: unknown arguments: $*" >&2; usage >&2; exit 2 ;;
esac
DOCKER=${DOCKER:-docker}
if ! $DOCKER info >/dev/null 2>&1 && sudo -n docker info >/dev/null 2>&1; then DOCKER="sudo -n docker"; fi
mkdir -p "$STATE" "$TEXTFILE" 2>/dev/null
now=$(date +%s); keep=$((KEEP_DAYS * 86400)); seen="$STATE/first-seen"
REPO_DIR=${REPO_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)}
corpus=$(mktemp)
find "$REPO_DIR" -type f \( -name '*.yaml' -o -name '*.yml' -o -name '*.sh' -o -name '*.py' -o -name 'Dockerfile*' -o -name '*.service' \) ! -path '*/.git/*' ! -path '*/www/*' ! -path '*/tests/*' ! -name 'test_*' -exec cat {} + > "$corpus" 2>/dev/null
isrb() { [[ $1 == rollback.invalid/* || $1 == *:* && ${1##*:} == rollback-* ]]; }
# a reference counts only as a whole word (influxdb:2.9 is not influxdb:2.9.1); repo:${VAR} and a bare repo name only protect repos no container uses (for a repo in use they name the tag in use, the rest are old tags)
named() { local e; e=$(sed 's/[][\.*^$+?(){}|/]/\\&/g' <<<"$1"); grep -qE -- "(^|[^A-Za-z0-9._/-])$e([^A-Za-z0-9._-]|\$)" "$corpus"; }
protected() { local r tag; for r in ${1//,/ }; do isrb "$r" && continue; [[ $r == *rollback* ]] && return 0; for k in ${IMAGE_CLEANUP_KEEP:-}; do [[ ${r%:*} == "$k" ]] && return 0; done; tag=${r##*:}; [[ $tag == "$r" || $r == */*:* && $tag == */* ]] && tag=latest
  named "$r" && return 0; [[ -n ${usedrepo[${r%:*}]:-} ]] && continue; grep -qF -- "${r%:*}:\${" "$corpus" && return 0; [[ $tag == latest ]] && grep -qF -- "${r%:*}" "$corpus" && return 0; done; return 1; }
bootstrap=0; [[ -f $seen ]] || bootstrap=1
log() { echo "$(date '+%F %T') $*"; }
bytes() { local v=${1%B}; [[ -z $v || $v == 0 ]] && { echo 0; return; }; numfmt --from=si "$v" 2>/dev/null || echo 0; }
images_size() { bytes "$($DOCKER system df --format '{{.Type}}|{{.Size}}' | awk -F'|' '$1=="Images"{print $2}')"; }

before=$(images_size)
declare -A used first
while read -r id; do [[ -n $id ]] && used[$id]=1; done < <($DOCKER container ls -a -q | xargs -r $DOCKER inspect -f '{{.Image}}')
[[ -f $seen ]] && while read -r id ts; do first[$id]=$ts; done < "$seen"

removed=0 failed=0 pending=0 newseen=$(mktemp)
mapfile -t ids < <($DOCKER image ls -a -q --no-trunc | sort -u)
if ((${#ids[@]})); then
  mapfile -t rows < <($DOCKER image inspect -f '{{.Id}}|{{.Created}}|{{.Metadata.LastTagTime}}|{{.Size}}|{{join .RepoTags ","}}' "${ids[@]}")
  declare -A usedrepo
  for row in "${rows[@]}"; do IFS='|' read -r id _ _ _ tags <<<"$row"; [[ -n ${used[$id]:-} && -n $tags ]] && for r in ${tags//,/ }; do usedrepo[${r%:*}]=1; done; done
  # rollback.invalid/<repo>:<date>-<project> on unused images (a tag on a running image is no previous version): only the newest ROLLBACK_KEEP per repo and project stay (any age), the rest are excess
  declare -A excess
  while read -r _ r; do excess[$r]=1; done < <(for row in "${rows[@]}"; do IFS='|' read -r id _ _ _ tags <<<"$row"; [[ -n ${used[$id]:-} ]] && continue; for r in ${tags//,/ }; do
      [[ $r =~ ^rollback\.invalid/(.+):([0-9]{4}-[0-9]{2}-[0-9]{2})-(.+)$ ]] && echo "${BASH_REMATCH[1]}|${BASH_REMATCH[3]} ${BASH_REMATCH[2]} $r"; done; done \
    | sort -k1,1 -k2,2r | awk -v n="${ROLLBACK_KEEP:-1}" '{ if (++c[$1] > n) print $1, $3 }')
  for row in "${rows[@]}"; do
    IFS='|' read -r id created tagged size tags <<<"$row"
    [[ -n ${used[$id]:-} ]] && continue
    c=$(date -d "$created" +%s 2>/dev/null || echo "$now"); t=$(date -d "$tagged" +%s 2>/dev/null || echo 0); ((t < 0)) && t=0
    young=0; rest=""; expired=()
    for r in ${tags//,/ }; do
      tg=${r##*:}
      if isrb "$r"; then
        if [[ ${tg#rollback-} =~ ^([0-9]{4})-?([0-9]{2})-?([0-9]{2}) ]] && at=$(date -d "${BASH_REMATCH[1]}-${BASH_REMATCH[2]}-${BASH_REMATCH[3]}" +%s 2>/dev/null); then :
        elif ((t > 0)); then at=$t; else at=${first[$id]:-$now}; fi
        if [[ $r == rollback.invalid/* ]]; then [[ -z ${excess[$r]:-} ]] && young=1 || expired+=("$r")
        elif ((now - at < keep)); then young=1; else expired+=("$r"); fi
      else rest+=",$r"; fi
    done
    rest=${rest#,}
    if ((young)); then log "kept $tags (previous version, rollback tag)"; echo "$id ${first[$id]:-$now}" >> "$newseen"; pending=$((pending + 1)); continue; fi
    if ((${#expired[@]})) && [[ -n $rest ]]; then
      if ((DRY)); then log "would untag ${expired[*]} (rollback tag older than $KEEP_DAYS d)"
      elif $DOCKER image rm "${expired[@]}" >/dev/null 2>&1; then log "untagged ${expired[*]} (rollback tag older than $KEEP_DAYS d)"
      else log "could not untag ${expired[*]}"; fi
      tags=$rest
    fi
    if [[ -n $tags ]] && protected "$tags"; then log "kept $tags (referenced by the repo)"; echo "$id $now" >> "$newseen"; pending=$((pending + 1)); continue; fi
    if ((${#expired[@]})) && [[ -z $rest ]]; then since=$((now - keep)); elif [[ -n ${first[$id]:-} ]]; then since=${first[$id]}; elif ((bootstrap)) && [[ -n $tags && -z ${usedrepo[${tags%%[:,]*}]:-} ]]; then since=$(( c > t ? c : t )); else since=$now; fi
    ((since > now)) && since=$now
    if ((now - since >= keep)); then
      ref=${tags:-$id}
      if ((DRY)); then log "would remove $ref $size bytes (unused $(( (now - since) / 86400 )) d)"; removed=$((removed + 1)); echo "$id $since" >> "$newseen"; continue; fi
      if [[ -n $tags ]]; then IFS=, read -ra rmargs <<<"$tags"; else rmargs=("$id"); fi
      if $DOCKER image rm "${rmargs[@]}" >/dev/null 2>&1; then
        log "removed $ref $size bytes (unused $(( (now - since) / 86400 )) d)"; removed=$((removed + 1))
      else log "could not remove $ref (kept)"; failed=$((failed + 1)); echo "$id $since" >> "$newseen"; fi
    else ((DRY)) && log "pending ${tags:-$id} $size bytes (unused $(( (now - since) / 86400 )) d, goes from $(date -d @$((since + keep)) +%F))"; pending=$((pending + 1)); echo "$id $since" >> "$newseen"; fi
  done
fi
((DRY)) || mv "$newseen" "$seen"; rm -f "$newseen" "$corpus"

cache=0
pruned() { bytes "$(awk '/^Total/{print $NF}' <<<"$1" | tail -1)"; }
if ((DRY)); then log "dry run: build cache not pruned"; else
  # a record stays while a newer child uses it, so the age prune alone lets the cache grow: the size cap drops the least recently used
  out=$($DOCKER builder prune -f --filter "until=$((KEEP_DAYS * 24))h" 2>&1); aged=$(pruned "$out")
  out=$($DOCKER builder prune -f --max-used-space "$BUILD_CACHE_MAX" 2>&1); capped=$(pruned "$out")
  cache=$((aged + capped))
  log "build cache freed $cache bytes (unused $KEEP_DAYS d: $aged, over $BUILD_CACHE_MAX: $capped)"
fi
cache_size=$(bytes "$($DOCKER system df --format '{{.Type}}|{{.Size}}' | awk -F'|' '$1=="Build Cache"{print $2}')")
after=$(images_size); img=$((before - after)); ((img < 0)) && img=0; freed=$((img + cache))
log "done: $removed images removed, $pending unused images still within $KEEP_DAYS d, $failed failed, $freed bytes freed (images $img, build cache $cache)"
((DRY)) && exit 0
{
  echo "# TYPE docker_image_cleanup_freed_bytes gauge"; echo "docker_image_cleanup_freed_bytes $freed"
  echo "# TYPE docker_image_cleanup_removed_images gauge"; echo "docker_image_cleanup_removed_images $removed"
  echo "# TYPE docker_image_cleanup_rollback_window_images gauge"; echo "docker_image_cleanup_rollback_window_images $pending"
  echo "# TYPE docker_image_cleanup_failed_images gauge"; echo "docker_image_cleanup_failed_images $failed"
  echo "# TYPE docker_image_cleanup_build_cache_bytes gauge"; echo "docker_image_cleanup_build_cache_bytes $cache_size"
  echo "# TYPE docker_image_cleanup_last_run_timestamp_seconds gauge"; echo "docker_image_cleanup_last_run_timestamp_seconds $now"
} > "$TEXTFILE/.image_cleanup.prom.tmp"
chmod 644 "$TEXTFILE/.image_cleanup.prom.tmp"; mv "$TEXTFILE/.image_cleanup.prom.tmp" "$TEXTFILE/image_cleanup.prom"
