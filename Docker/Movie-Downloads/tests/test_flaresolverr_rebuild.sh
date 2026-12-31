#!/usr/bin/env bash
# Runs scripts/flaresolverr-rebuild.sh against a fake docker: build, swap, verify, rollback.
# Usage: tests/test_flaresolverr_rebuild.sh
HERE=$(cd "$(dirname "$0")" && pwd)
SCRIPT="$HERE/../scripts/flaresolverr-rebuild.sh"
PASS=0; FAIL=0
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT

ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n' "$1"; [ -n "$2" ] && printf '       %s\n' "$2"; }
assert_eq() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1" "expected [$2] got [$3]"; fi; }

mkdir -p "$T/bin"
cat > "$T/bin/docker" <<'SH'
#!/usr/bin/env bash
echo "$*" >> "$FAKE_LOG"
case "$1 $2" in
  "buildx imagetools") echo '"sha256:feed"' ;;
  "image inspect") echo "sha256:prev-${5##*:}" ;;
  "build "*) [ -z "$FAKE_BUILD_FAIL" ] || exit 1 ;;
  "inspect -f") echo healthy ;;
  "exec movie-flaresolverr")
    case "$*" in
      */health*) [ -z "$FAKE_FS_HEALTH_FAIL" ] || exit 1; echo '{"status": "ok"}' ;;
      */v1*) [ -z "$FAKE_FS_REQ_FAIL" ] || exit 1; echo '{"status": "ok", "message": ""}' ;;
    esac ;;
  "run --rm")
    img=${5}
    case "$4" in
      sh) v="FAKE_FP_${img##*:}"; echo "${!v:-fp-$img}" ;;
      cat) echo "driver-of-$img" ;;
    esac ;;
esac
exit 0
SH
chmod +x "$T/bin/docker"

cat > "$T/bin/curl" <<'SH'
#!/usr/bin/env bash
# fake Prowlarr: FAKE_IDX_<id> = ok | challenge | timeout | other decides the indexer test
out=; wcode=; url=
while [ $# -gt 0 ]; do
  case "$1" in -o) out=$2; shift ;; -w) wcode=1; shift ;; -H|-X|-d|-m) shift ;; -*) ;; *) url=$1 ;; esac
  shift
done
body=; code=200
case "$url" in
  */indexerproxy/test) cat >/dev/null ;;
  */indexerproxy) body='[{"implementation":"FlareSolverr","id":1}]' ;;
  */tag) body='[{"label":"flaresolverr","id":1}]' ;;
  */indexer/test)
    id=$(grep -o '"id": *[0-9]*' | head -1 | grep -o '[0-9]*$'); v=FAKE_IDX_$id
    echo "$id" >> "$FAKE_TESTS"
    case "${!v:-ok}" in
      ok) ;;
      challenge) code=400; body='[{"errorMessage":"Unable to access x, FlareSolverr: Error solving the challenge. Timeout after 60.0 seconds."}]' ;;
      hang) exec sleep 30 ;;
      timeout) [ -z "$wcode" ] || printf 000; exit 28 ;;
      ended) code=400; body='[{"errorMessage":"Unable to connect to indexer. An error occurred while sending the request.","detailedDescription":"The response ended prematurely. (ResponseEnded)"}]' ;;
      other) code=400; body='[{"errorMessage":"Name or service not known"}]' ;;
    esac ;;
  */indexer/*) echo "{\"id\":${url##*/}}" ; exit 0 ;;
  */indexer) echo "$FAKE_INDEXERS" ; exit 0 ;;
esac
if [ -n "$out" ]; then printf '%s' "$body" > "$out"; else printf '%s' "$body"; fi
[ -z "$wcode" ] || printf '%s' "$code"
SH
chmod +x "$T/bin/curl"
printf '<Config><ApiKey>k</ApiKey></Config>\n' > "$T/prowlarr.xml"
printf '#!/bin/sh\nexit "${FAKE_POSTCHECK_RC:-0}"\n' > "$T/postcheck"; chmod +x "$T/postcheck"
export FAKE_INDEXERS='[{"id":4,"enable":true,"tags":[1]},{"id":6,"enable":true,"tags":[1]},{"id":9,"enable":true,"tags":[1]},{"id":5,"enable":true,"tags":[]},{"id":7,"enable":false,"tags":[1]}]'

run_real() { # the real verify against the fakes
  : > "$T/log"; : > "$T/alerts"; : > "$T/tests"
  PATH="$T/bin:$PATH" FAKE_LOG="$T/log" FAKE_TESTS="$T/tests" FS_TEST_TIMEOUT=${FS_TEST_TIMEOUT:-1} FS_STATE="$T/state" FS_DRIVER_DIR=/srv/appdata/flaresolverr FS_ALERT="$T/alert" \
    FS_PROWLARR_CONFIG="$T/prowlarr.xml" FS_PROWLARR_URL=http://prowlarr FS_POST_CHECK="$T/postcheck" bash "$SCRIPT" "$@" > "$T/out" 2>&1
}

run() { # run <verify cmd> [args]
  : > "$T/log"; : > "$T/alerts"
  local v=$1; shift
  PATH="$T/bin:$PATH" FAKE_LOG="$T/log" FS_STATE="$T/state" FS_DRIVER_DIR=/srv/appdata/flaresolverr \
    FS_VERIFY="$v" FS_ALERT="$T/alert" bash "$SCRIPT" "$@" > "$T/out" 2>&1
}
printf '#!/bin/sh\necho "$1" >> "%s/alerts"\n' "$T" > "$T/alert"; chmod +x "$T/alert"
calls() { grep -E "^($1)" "$T/log" | tr '\n' ';'; }

echo "flaresolverr-rebuild.sh"
export FAKE_FP_candidate=same FAKE_FP_current=same
run true; rc=$?
assert_eq "unchanged image: exit 0" 0 "$rc"
assert_eq "builds from the newest upstream digest with Debian upgrades" "build --network host --pull --no-cache --build-arg FLARESOLVERR_BASE=ghcr.io/flaresolverr/flaresolverr@sha256:feed -t flaresolverr-local:candidate $(cd "$HERE/.." && pwd)/flaresolverr;" "$(calls "build ")"
assert_eq "unchanged image: nothing swapped or recreated" "" "$(calls 'tag|compose')"
assert_eq "unchanged image: candidate removed" "rmi flaresolverr-local:candidate;" "$(calls rmi)"

export FAKE_FP_candidate=new
run true; rc=$?
assert_eq "changed + verified: exit 0" 0 "$rc"
assert_eq "old image kept as rollback, candidate becomes current" "tag flaresolverr-local:current flaresolverr-local:rollback;tag flaresolverr-local:candidate flaresolverr-local:current;" "$(calls tag)"
assert_eq "recreates only flaresolverr" "compose up -d --no-deps flaresolverr;" "$(calls compose)"
assert_eq "driver copied from the new image as 65119, old one kept" "run --rm --user 0 --network none --entrypoint sh -v /srv/appdata/flaresolverr:/d flaresolverr-local:current -c cp -p /d/chromedriver /d/chromedriver.rollback && install -o 65119 -g 65119 -m 0755 /app/chromedriver /d/chromedriver;" "$(calls 'run --rm --user')"
assert_eq "no alert" "" "$(cat "$T/alerts")"
assert_eq "candidate tag and the previous rollback image removed" "rmi flaresolverr-local:candidate;rmi sha256:prev-rollback;" "$(calls rmi)"

run false; rc=$?
assert_eq "verify fails: exit 1" 1 "$rc"
assert_eq "rolled back to the old image" "tag flaresolverr-local:current flaresolverr-local:rollback;tag flaresolverr-local:candidate flaresolverr-local:current;tag flaresolverr-local:rollback flaresolverr-local:current;" "$(calls tag)"
assert_eq "recreated twice (new, then old)" "compose up -d --no-deps flaresolverr;compose up -d --no-deps flaresolverr;" "$(calls compose)"
assert_eq "driver written twice, the old one back last" "2 /d/chromedriver.rollback /d/chromedriver" "$(grep -c 'run --rm --user 0' "$T/log") $(grep 'run --rm --user 0' "$T/log" | tail -1 | sed 's/.*0755 //')"
assert_eq "alert sent" "1" "$(grep -c 'rolled back' "$T/alerts")"
assert_eq "failed candidate removed" "rmi flaresolverr-local:candidate;" "$(calls rmi)"

FAKE_BUILD_FAIL=1 run true; rc=$?
assert_eq "build fails: exit 1" 1 "$rc"
assert_eq "build fails: nothing swapped" "" "$(calls 'tag|compose')"
assert_eq "build fails: alert" "1" "$(grep -c 'build failed' "$T/alerts")"

export FAKE_FP_candidate=same
run true --force; rc=$?
assert_eq "--force swaps an unchanged image" "0 compose up -d --no-deps flaresolverr;" "$rc $(calls compose)"

echo "verify (health, plain request, tagged indexers)"
export FAKE_FP_candidate=new
run_real; rc=$?
assert_eq "all tagged indexers ok: exit 0, no alert" "0 0" "$rc $(grep -c . "$T/alerts")"
FAKE_IDX_4=ok run_real; rc=$?
assert_eq "first indexer ok: later ones are not tested" "0 4" "$rc $(tr '\n' ' ' < "$T/tests" | sed 's/ $//')"
FAKE_IDX_4=challenge FAKE_IDX_6=challenge FAKE_IDX_9=ok run_real; rc=$?
assert_eq "one indexer ok, others blocked: exit 0" "0" "$rc"
assert_eq "one ok: no info line" "0" "$(grep -c 'sites blocked' "$T/out")"
FAKE_IDX_4=challenge FAKE_IDX_6=timeout FAKE_IDX_9=challenge run_real; rc=$?
assert_eq "all blocked by the challenge, image fine: exit 0, no rollback" "0 0" "$rc $(grep -c 'rollback flaresolverr-local:current' "$T/log")"
assert_eq "no test passed: every indexer is tested" "4 6 9" "$(tr '\n' ' ' < "$T/tests" | sed 's/ $//')"
assert_eq "all blocked: one info line, no alert" "1 0" "$(grep -c 'image OK, sites blocked by Cloudflare' "$T/out") $(grep -c . "$T/alerts")"
assert_eq "only the enabled tagged indexers are tested" "3" "$(grep -c 'indexer .: Cloudflare challenge' "$T/out")"
start=$SECONDS
FAKE_IDX_4=hang FAKE_IDX_6=hang FAKE_IDX_9=hang run_real; rc=$?
assert_eq "hanging indexer tests: blocked, no rollback, capped per indexer" "0 1 1" "$rc $(grep -c 'image OK, sites blocked' "$T/out") $(( SECONDS - start < 10 ? 1 : 0 ))"
FAKE_IDX_4=ended FAKE_IDX_6=ended FAKE_IDX_9=ended run_real; rc=$?
assert_eq "all indexers: connection dropped by FlareSolverr (ResponseEnded) = blocked, no rollback" "0 1" "$rc $(grep -c "image OK, sites blocked" "$T/out")"
FAKE_IDX_4=other run_real; rc=$?
assert_eq "an indexer failing for another reason: rollback" "1" "$rc"
FAKE_FS_HEALTH_FAIL=1 run_real; rc=$?
assert_eq "health endpoint fails: rollback" "1 1" "$rc $(grep -c 'rolled back' "$T/alerts")"
FAKE_FS_REQ_FAIL=1 run_real; rc=$?
assert_eq "plain request through FlareSolverr fails: rollback" "1" "$rc"
FAKE_POSTCHECK_RC=1 run_real; rc=$?
assert_eq "post-update check fails: rollback" "1" "$rc"

echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
