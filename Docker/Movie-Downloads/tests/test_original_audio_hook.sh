#!/usr/bin/env bash
# Runs scripts/original-audio-hook.sh (Radarr/Sonarr Connect script on import/upgrade) against a temp queue file.
# Usage: tests/test_original_audio_hook.sh   (needs bash)
HERE=$(cd "$(dirname "$0")" && pwd)
HOOK="$HERE/../scripts/original-audio-hook.sh"
PASS=0; FAIL=0
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
export OAH_QUEUE="$T/original-audio.queue" OAH_LB_QUEUE="$T/language-block.queue" OAH_QB_IMPORTS="$T/quality-block.imports" OAH_TC_QUEUE="$T/track-cleanup.queue"

ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n' "$1"; [ -n "$2" ] && printf '       %s\n' "$2"; }
assert_eq() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1" "expected [$2] got [$3]"; fi; }
run() { rm -f "$OAH_QUEUE" "$OAH_LB_QUEUE" "$OAH_QB_IMPORTS" "$OAH_TC_QUEUE"; env -i PATH="$PATH" OAH_QUEUE="$OAH_QUEUE" OAH_LB_QUEUE="$OAH_LB_QUEUE" OAH_QB_IMPORTS="$OAH_QB_IMPORTS" OAH_TC_QUEUE="$OAH_TC_QUEUE" OAH_NOW=1763600000 "$@" bash "$HOOK" >/dev/null 2>&1; echo $?; }
queue() { [ -e "$OAH_QUEUE" ] && cat "$OAH_QUEUE" || echo "(none)"; }
qbimports() { [ -e "$OAH_QB_IMPORTS" ] && cat "$OAH_QB_IMPORTS" || echo "(none)"; }
tcqueue() { [ -e "$OAH_TC_QUEUE" ] && cat "$OAH_TC_QUEUE" || echo "(none)"; }
lbqueue() { [ -e "$OAH_LB_QUEUE" ] && cat "$OAH_LB_QUEUE" || echo "(none)"; }

assert_eq "radarr import queues id and path" "0" "$(run radarr_eventtype=Download radarr_movie_id=12 radarr_moviefile_path=/data/media/movies/A/A.mkv)"
assert_eq "radarr line" $'12\t/data/media/movies/A/A.mkv' "$(queue)"

run radarr_eventtype=Download radarr_movie_id=12 radarr_moviefile_path=/data/media/movies/A/A.mkv >/dev/null
env -i PATH="$PATH" OAH_QUEUE="$OAH_QUEUE" OAH_LB_QUEUE="$OAH_LB_QUEUE" OAH_QB_IMPORTS="$OAH_QB_IMPORTS" OAH_TC_QUEUE="$OAH_TC_QUEUE" radarr_eventtype=Download radarr_movie_id=13 radarr_moviefile_path=/data/B.mkv bash "$HOOK"
assert_eq "second import appends" $'12\t/data/media/movies/A/A.mkv\n13\t/data/B.mkv' "$(queue)"

assert_eq "sonarr multi-episode file queues one line per path" "0" "$(run sonarr_eventtype=Download sonarr_series_id=5 sonarr_episodefile_paths='/data/tv/S/1.mkv|/data/tv/S/2.mkv' sonarr_episodefile_path=/data/tv/S/1.mkv)"
assert_eq "sonarr lines" $'5\t/data/tv/S/1.mkv\n5\t/data/tv/S/2.mkv' "$(queue)"

run sonarr_eventtype=Download sonarr_series_id=5 sonarr_episodefile_path=/data/tv/S/3.mkv >/dev/null
assert_eq "sonarr single path fallback" $'5\t/data/tv/S/3.mkv' "$(queue)"

run sonarr_eventtype=Download sonarr_series_id=5 sonarr_episodefile_paths='/data/tv/S/1.mkv|/data/tv/S/2.mp4' >/dev/null
assert_eq "track-cleanup queue: one line per file" $'5\t/data/tv/S/1.mkv\n5\t/data/tv/S/2.mp4' "$(tcqueue)"
run radarr_eventtype=Grab radarr_movie_id=12 radarr_moviefile_path=/data/A.mkv >/dev/null
assert_eq "track-cleanup queue: nothing on grab" "(none)" "$(tcqueue)"

run radarr_eventtype=Download radarr_movie_id=12 radarr_moviefile_path=/data/media/movies/A/A.mkv radarr_moviefile_id=77 radarr_download_id=SABnzbd_nzo_1 radarr_isupgrade=True radarr_deletedpaths='/data/media/movies/A/old.mkv' radarr_deletedrecyclebinpaths='/data/.recyclebin/A/old.mkv' >/dev/null
assert_eq "radarr language-block line" $'12\t/data/media/movies/A/A.mkv\t77\tSABnzbd_nzo_1\tTrue\t/data/media/movies/A/old.mkv\t/data/.recyclebin/A/old.mkv' "$(lbqueue)"

assert_eq "quality-block import log: the language-block line after the time" $'1763600000\t12\t/data/media/movies/A/A.mkv\t77\tSABnzbd_nzo_1\tTrue\t/data/media/movies/A/old.mkv\t/data/.recyclebin/A/old.mkv' "$(qbimports)"

run radarr_eventtype=Download radarr_movie_id=12 radarr_moviefile_path=/data/media/movies/A/A.mkv >/dev/null
assert_eq "radarr language-block line without extras" $'12\t/data/media/movies/A/A.mkv\t\t\t\t\t' "$(lbqueue)"

run sonarr_eventtype=Download sonarr_series_id=5 sonarr_episodefile_path=/data/tv/S/3.mkv sonarr_episodefile_id=9 sonarr_download_id=abc sonarr_isupgrade=False >/dev/null
assert_eq "sonarr language-block line" $'5\t/data/tv/S/3.mkv\t9\tabc\tFalse\t\t' "$(lbqueue)"

run sonarr_eventtype=Download sonarr_series_id=5 sonarr_episodefile_paths='/data/tv/S/1.mkv|/data/tv/S/2.mkv' sonarr_episodefile_ids='8|9' sonarr_download_id=abc >/dev/null
assert_eq "sonarr multi-file import pairs paths and file ids" $'5\t/data/tv/S/1.mkv\t8\tabc\t\t\t\n5\t/data/tv/S/2.mkv\t9\tabc\t\t\t' "$(lbqueue)"

assert_eq "test event exits 0" "0" "$(run radarr_eventtype=Test)"
assert_eq "test event queues nothing" "(none)" "$(queue)"
assert_eq "grab event queues nothing" "0" "$(run radarr_eventtype=Grab radarr_movie_id=1 radarr_moviefile_path=/data/x.mkv)"
assert_eq "grab queue" "(none)" "$(queue)"
assert_eq "grab language-block queue" "(none)" "$(lbqueue)"
assert_eq "grab quality-block import log" "(none)" "$(qbimports)"
assert_eq "no path queues nothing" "0" "$(run radarr_eventtype=Download radarr_movie_id=1)"
assert_eq "no path queue" "(none)" "$(queue)"
assert_eq "not called by an app fails" "1" "$(run FOO=bar)"
assert_eq "an unwritable import log still queues for language-block" "0" "$(OAH_QB_IMPORTS=/nonexistent/dir/x run radarr_eventtype=Download radarr_movie_id=12 radarr_moviefile_path=/data/A.mkv OAH_QB_IMPORTS=/nonexistent/dir/x)"
assert_eq "language-block line despite the import log" $'12\t/data/A.mkv\t\t\t\t\t' "$(lbqueue)"

printf '\n%d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" = 0 ]
