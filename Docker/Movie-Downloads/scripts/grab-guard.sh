#!/usr/bin/env bash
# Radarr + Sonarr Connect "Custom Script" (On Grab): an indexer that tags a search result with the searched title's IDs makes the app grab a same-titled release from another year (Treasure Maps: the 1990 remake for the 1968 Night of the Living Dead, or a same-named older/newer series). A grab more than 2 years off is removed, blocklisted and searched again; one that never reaches the queue is marked failed through the grab history instead. A grab whose title is on the dub-only list (scripts/nfo-scout.py: the NFO lists two or more languages but not the title's original one) gets the same removal. A grab of a 720p/1080p WEB or Blu-ray release below its codec minimum per minute of runtime (scripts/guard-size.jq: x264 25, x265/AV1 15 MB/min) gets the same removal too, unless a person picked it (grab history releaseSource InteractiveSearch / ReleasePush, or the title tagged override). Each case leaves an event file for scripts/queue-watchdog.py to send as a Telegram (README "Wrong-film guard", "Codec minimum size").
# Radarr compares the release year against the movie's year and secondary year. Sonarr compares the year parsed from the release title against the series' start year (±2), the series' run (start year to last-aired year, or the current year while it continues) and the air years of the grabbed episodes (±1): groups name a season pack with the season's air year (The.Boys.2024.S04), a legitimately old episode of a long-running series is kept.
# Both apps write the grab history and list the queue item only after this script returns, so the removal runs detached (GG_DETACH=0 runs it inline). The year rule is scripts/guard-year.jq, shared with scripts/queue-watchdog.py.
# Runs inside the Radarr/Sonarr container (bash, curl, jq); registered by scripts/language-policy.sh.
set -euo pipefail

if [ "${radarr_eventtype:-}" = Grab ]; then
  app=radarr; id=$radarr_movie_id; title=$radarr_release_title; dlid=${radarr_download_id:-}
  quality=${radarr_release_quality:-}; size=${radarr_release_size:-0}; episodes=1
elif [ "${sonarr_eventtype:-}" = Grab ]; then
  app=sonarr; id=$sonarr_series_id; title=$sonarr_release_title; dlid=${sonarr_download_id:-}
  quality=${sonarr_release_quality:-}; size=${sonarr_release_size:-0}; episodes=${sonarr_release_episodecount:-1}
else
  exit 0
fi
WAIT=${GG_WAIT:-300}
RULE=${GG_YEAR_RULE:-$(dirname "$0")/guard-year.jq}
SIZE_RULE=${GG_SIZE_RULE:-$(dirname "$0")/guard-size.jq}
SEASON_RULE=${GG_SEASON_RULE:-$(dirname "$0")/guard-season.jq}
CAUGHT=${GG_CAUGHT:-/config/numbering-caught.json}
LOG=${GG_LOG:-/config/grab-guard.log}
EVENTS=${GG_EVENTS:-/config/guard-events}
DUBONLY=${GG_DUBONLY:-/config/dub-only.json}

CONFIG=${LP_CONFIG:-/config/config.xml}
xml() { sed -n "s:.*<$1>\(.*\)</$1>.*:\1:p" "$CONFIG"; }
KEY=$(xml ApiKey)
URL="http://localhost:$(xml Port)$(xml UrlBase)/api/v3"
api() { local path=$1; shift; curl -sf -m 10 -H @<(printf 'X-Api-Key: %s\n' "$KEY") "$URL$path" "$@"; }

# Duplicate job: while three long searches hold the app's three command slots, RefreshMonitoredDownloads does not run, the app's queue is empty and it sends a release already waiting in SABnzbd (paused for the night) again. The new job is deleted in SABnzbd; the first one stays. Two grabs at once see each other: a job goes only if the other one is ahead of it (position in the SABnzbd queue), so exactly one survives.
if [ -n "$dlid" ] && ! [[ $dlid =~ ^[0-9a-fA-F]{40}$|^[0-9a-fA-F]{64}$ ]] && [ -r "${GG_SAB_KEY:-/secrets/sabnzbd.apikey}" ]; then
  sk=$(tr -d '[:space:]' < "${GG_SAB_KEY:-/secrets/sabnzbd.apikey}")
  sab() { curl -sf -m 10 -G "${GG_SAB_URL:-http://gluetun:8081}/api" --data-urlencode apikey@<(printf %s "$sk") "$@"; }
  first=$(sab -d mode=queue -d output=json -d limit=10000 | jq -r --arg t "$title" --arg d "$dlid" \
    '[.queue.slots | to_entries[]] as $e | ($e | map(select(.value.nzo_id == $d)) | first.key // null) as $me
     | [$e[] | select(.value.filename == $t and .value.nzo_id != $d and ($me == null or .key < $me)) | .value.nzo_id][0] // empty') || first=
  if [ -n "$first" ] && sab -d mode=queue -d name=delete -d "value=$dlid" -d del_files=1 -d output=json >/dev/null; then
    noun=movie; [ "$app" = sonarr ] && noun=series
    echo "$noun $id: grabbed '$title' is already queued in SABnzbd as $first: duplicate job $dlid removed"
    exit 0
  fi
fi

enc=$(jq -rn --arg t "$title" '$t | @uri')
case $app in
  radarr)
    noun=movie; qparam=includeUnknownMovieItems; hparam=movieId; first=0; last=0; ended=true; airyears=
    got=$(api "/parse?title=$enc" | jq -r '.parsedMovieInfo.year // 0')
    meta=$(api "/movie/$id")
    second=$(jq -r '.secondaryYear // 0' <<<"$meta")
    ;;
  sonarr)
    noun=series; qparam=includeUnknownSeriesItems; hparam=seriesId; second=0
    parsed=$(api "/parse?title=$enc")
    got=$(jq -r '.parsedEpisodeInfo.seriesTitleInfo.year // 0' <<<"$parsed")
    full=$(jq '.parsedEpisodeInfo.fullSeason // false' <<<"$parsed")
    meta=$(api "/series/$id")
    first=$(jq -r '(.firstAired // "")[0:4] | tonumber? // 0' <<<"$meta")
    last=$(jq -r '(.lastAired // "")[0:4] | tonumber? // 0' <<<"$meta")
    ended=$(jq '.status == "ended"' <<<"$meta")
    airyears=$(printf '%s' "${sonarr_release_episodeairdates:-}" | tr ',' '\n' | sed -n 's/^\([0-9]\{4\}\)-.*/\1/p')
    seps='[]'
    if [ -n "${sonarr_release_seasonnumber:-}" ]; then
      seps=$(api "/episode?seriesId=$id&seasonNumber=$sonarr_release_seasonnumber" | jq -c '[.[] | select(.seasonNumber == ($n | tonumber)) | .airDate]' --arg n "$sonarr_release_seasonnumber") || seps='[]'
    fi
    if [ -z "$airyears" ]; then
      airyears=$(jq -r '.[] // empty | .[0:4]' <<<"$seps")
    fi
    ;;
esac

tid=$(jq -r '(if .tmdbId then .tmdbId else .tvdbId end) // 0' <<<"$meta")
year=$(jq -r '.year // 0' <<<"$meta")
mtitle=$(jq -r '.title // ""' <<<"$meta")

fits() {
  jq -e -f "$RULE" >/dev/null <<<"$(jq -n --arg app "$app" --argjson got "$got" --argjson year "$year" --argjson second "$second" --argjson first "$first" --argjson last "$last" \
    --argjson ended "$ended" --argjson now "$(date +%Y)" --argjson air "$(printf '%s\n' $airyears | jq -s .)" \
    '{app: $app, got: $got, year: $year, second: $second, first: $first, last: $last, ended: $ended, now: $now, air: $air}')"
}
# Sonarr: why the release's season numbering cannot be the series' own (guard-season.jq), empty when it fits or the season is unknown.
numbering() {
  [ -n "${sonarr_release_seasonnumber:-}" ] || return 0
  local group=${sonarr_release_releasegroup:-} caught=false why
  [ -n "$group" ] && caught=$(jq --argjson id "$id" --argjson s "$sonarr_release_seasonnumber" --arg g "$group" \
    'any(.[]; .seriesId == $id and .season == $s and (.group | ascii_downcase) == ($g | ascii_downcase))' "$CAUGHT" 2>/dev/null) || caught=false
  why=$(jq -n --arg today "${GG_TODAY:-$(date +%F)}" --argjson season "$sonarr_release_seasonnumber" --arg q "$quality" --argjson full "$full" \
    --argjson rel "$(printf '%s' "${sonarr_release_episodeairdates:-}" | jq -Rc 'split(",")')" --argjson eps "$seps" --arg group "$group" --argjson caught "${caught:-false}" \
    '{today: $today, season: $season, quality: $q, full: $full, rel: $rel, eps: $eps, group: $group, caught: $caught}' | jq -r -f "$SEASON_RULE" | jq -r '.why // empty')
  # remember the group for this series and season: the next one of the same pack is refused after the date rules stop applying
  if [ -n "$why" ] && [ -n "$group" ] && [ "$caught" != true ]; then
    ( umask 002; { cat "$CAUGHT" 2>/dev/null || echo '[]'; } | jq --argjson id "$id" --argjson s "$sonarr_release_seasonnumber" --arg g "$group" --arg t "$title" --arg at "$(date +%F)" \
      'if any(.[]; .seriesId == $id and .season == $s and .group == $g) then . else . + [{seriesId: $id, season: $s, group: $g, example: $t, at: $at}] end' > "$CAUGHT.tmp" && mv "$CAUGHT.tmp" "$CAUGHT" ) || true
  fi
  printf '%s' "$why"
}
# The exact release title, the same title id and at least two listed languages, younger than 30 days; no list or an unreadable one = no match.
dub=$(jq -c --arg t "$title" --argjson id "$tid" --argjson min "$(( $(date +%s) - 30 * 86400 ))" \
  '[.[] | select(.title == $t and (.langs | length) >= 2 and .at > $min and (.titleId == $id or .titleId == null or $id == 0))][0] // empty' "$DUBONLY" 2>/dev/null) || dub=
if [ -n "$dub" ]; then
  langs=$(jq -r '.langs | join(", ")' <<<"$dub"); orig=$(jq -r '.original' <<<"$dub")
  why="lists only dubbed audio ($langs), not the original $orig"
elif ! fits; then
  why="is from $got, not $year"
elif [ "$app" = sonarr ] && numbering=$(numbering) && [ -n "$numbering" ]; then
  why=$numbering
else
  sz=$(jq -n --arg q "$quality" --arg t "$title" --arg s "$size" --argjson r "$(jq '.runtime // 0' <<<"$meta")" --arg e "$episodes" \
    '{quality: $q, title: $t, size: $s, runtime: $r, episodes: $e}' | jq -c -f "$SIZE_RULE") || sz=
  [ -n "$sz" ] && [ "$(jq -r .ok <<<"$sz")" = false ] || exit 0
  why="is $(jq -r '"\(.codec) at \(.perMin) MB/min, below \(.min) MB/min"' <<<"$sz")"
  if [ "$(jq '.tags // [] | length' <<<"$meta")" -gt 0 ]; then
    ov=$(api /tag | jq -r '[.[] | select(.label == "override") | .id][0] // empty') || ov=
    if [ -n "$ov" ] && jq -e --argjson o "$ov" 'any(.tags[]; . == $o)' <<<"$meta" >/dev/null; then
      echo "$noun $id: grabbed '$title' $why: kept, title tagged override"
      exit 0
    fi
  fi
fi

# queue-watchdog.py turns the event file into the Telegram: the container holds no bot token.
event() {
  ( umask 002; mkdir -p "$EVENTS"; f=$EVENTS/$(date +%s)-$$.json
    jq -n --arg app "$app" --arg action "$1" --arg title "$mtitle" --argjson year "$year" --arg release "$title" --argjson releaseYear "$got" --argjson dub "${dub:-null}" --argjson size "${sz:-null}" --arg numbering "${numbering:-}" \
      '{app: $app, action: $action, title: $title, year: $year, release: $release, releaseYear: $releaseYear}
       + (if $dub then {reason: "dub-only", languages: $dub.langs, original: $dub.original} else {} end)
       + (if $size then {reason: "size", codec: $size.codec, perMin: $size.perMin, min: $size.min} else {} end)
       + (if $numbering != "" then {reason: "numbering", why: $numbering} else {} end)' > "$f.tmp" && mv "$f.tmp" "$f" ) || true
}

if [ "${GG_DETACH:-1}" != 0 ] && [ -z "${GG_DETACHED:-}" ]; then
  GG_DETACHED=1 setsid nohup bash "$0" </dev/null >>"$LOG" 2>&1 &
  echo "$noun $id: grabbed '$title' $why: removal scheduled"
  exit 0
fi

# A person's pick (Seerr manual page, Download anyway, the app's interactive search) is never removed for its size; the grab history record names the source.
if [ -n "${sz:-}" ]; then
  src=
  for _ in $(seq 0 5 "$WAIT"); do
    [ -n "$dlid" ] && src=$(api "/history/$noun?$hparam=$id" | jq -r --arg d "$dlid" '[.[] | select(.eventType == "grabbed" and .downloadId == $d)][0] | if . then .data.releaseSource // "none" else empty end') || src=
    [ -n "$src" ] && break
    sleep 5
  done
  case $src in
    InteractiveSearch|ReleasePush) echo "$noun $id: grabbed '$title' $why: kept, picked by hand"; exit 0 ;;
    '') echo "$noun $id: grabbed '$title' $why: kept, no grab history record to tell who picked it"; exit 0 ;;
  esac
fi

# The grab reaches the queue with the next download-client poll. A release the app cannot map to the title (the wrong year) is queued with no movie/series id: it is neither returned by the movieIds/seriesIds filter nor without includeUnknown*Items, so match on the download id over the whole queue.
qid=
for _ in $(seq 0 5 "$WAIT"); do
  qid=$(api "/queue?page=1&pageSize=1000&$qparam=true" | jq -r --arg d "$dlid" '.records[] | select(.downloadId == $d) | .id' | head -1) || qid=
  [ -n "$qid" ] && break
  sleep 5
done
if [ -n "$qid" ]; then
  if api "/queue/$qid?removeFromClient=true&blocklist=true&skipRedownload=false" -X DELETE >/dev/null; then
    event removed
    echo "$noun $id: grabbed '$title' $why: removed, blocklisted, searching again"
    exit 0
  fi
fi

# Not in the queue (a client slow to report): mark the grab failed through the history, which blocklists it and searches again.
hid=
[ -n "$dlid" ] && hid=$(api "/history/$noun?$hparam=$id" | jq -r --arg d "$dlid" '[.[] | select(.eventType == "grabbed" and .downloadId == $d)][0].id // empty') || hid=
if [ -n "$hid" ] && api "/history/failed/$hid" -X POST >/dev/null; then
  event marked-failed
  echo "$noun $id: grabbed '$title' $why: not in the queue, marked failed in history, blocklisted, searching again"
  exit 0
fi
event manual
echo "$noun $id: grabbed '$title' $why, but it is not in the queue or in history: remove it by hand" >&2
exit 1
