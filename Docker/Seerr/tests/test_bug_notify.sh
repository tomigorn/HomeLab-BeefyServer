#!/usr/bin/env bash
# Runs scripts/bug-notify.sh against a fake bugs.json and a fake curl: one Telegram per new bug report, HTML escaped, sent ones never again, a failed send retried.
# Usage: tests/test_bug_notify.sh
HERE=$(cd "$(dirname "$0")" && pwd)
SCRIPT="$HERE/../scripts/bug-notify.sh"
PASS=0; FAIL=0
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT

ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n' "$1"; [ -n "$2" ] && printf '       %s\n' "$2"; }
assert_eq() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1" "expected [$2] got [$3]"; fi; }
assert_has() { if grep -qF -- "$2" <<<"$3"; then ok "$1"; else bad "$1" "[$2] not in [$3]"; fi; }
assert_not() { if grep -qF -- "$2" <<<"$3"; then bad "$1" "[$2] found"; else ok "$1"; fi; }

mkdir -p "$T/bin" "$T/state" "$T/creds"
printf 'tok123\n' > "$T/creds/telegram"
cat > "$T/bin/curl" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$CURL_LOG"
for a in "$@"; do case "$a" in text=*) printf '%s\n---\n' "${a#text=}" >> "$CURL_LOG.text";; esac; done
[ -f "$CURL_FAIL" ] && exit 22
exit 0
FAKE
chmod +x "$T/bin/curl"
bug() { printf '"%s":{"id":"%s","user":"%s","device":"%s","text":%s,"status":"open"}' "$1" "$1" "$2" "$3" "$4"; }
printf '{"bugs":{%s,%s},"sent":{}}' "$(bug aaaaaaaaaaaa jane 'Samsung TV' '"Skipping fails\nsecond line"')" "$(bug bbbbbbbbbbbb ben '' '"<b>bold</b> & co"')" > "$T/bugs.json"

run() { PATH="$T/bin:$PATH" CURL_LOG="$T/log" CURL_FAIL="$T/fail" BUGS_FILE="$T/bugs.json" STATE_DIRECTORY="$T/state" CREDENTIALS_DIRECTORY="$T/creds" CHAT_ID=42 bash "$SCRIPT"; }

echo "first run"
run; rc=$?
assert_eq "exit 0" 0 "$rc"
assert_eq "two messages" 2 "$(grep -c sendMessage "$T/log")"
texts=$(cat "$T/log.text")
assert_has "user, device and first line" "🐞 New bug report from jane (Samsung TV): Skipping fails" "$texts"
assert_not "only the first line" "second line" "$texts"
assert_has "html escaped" "&lt;b&gt;bold&lt;/b&gt; &amp; co" "$texts"
assert_has "no device, no brackets" "from ben: " "$texts"
assert_has "link to the page" "https://report.holy-grail.ch/?view=bug" "$texts"
assert_has "token in the URL, chat id sent" "bottok123/sendMessage" "$(cat "$T/log")"
assert_has "chat id" "chat_id=42" "$(cat "$T/log")"

echo "second run: nothing new"
run
assert_eq "still two messages" 2 "$(grep -c sendMessage "$T/log")"

echo "send fails: retried next time"
printf '{"bugs":{%s},"sent":{}}' "$(bug cccccccccccc anna '' '"Login loops"')" > "$T/bugs.json"
touch "$T/fail"; run; rc=$?
assert_eq "failed send exits 1" 1 "$rc"
rm "$T/fail"; run
assert_eq "sent on the retry" 4 "$(grep -c sendMessage "$T/log")"
run
assert_eq "and only once" 4 "$(grep -c sendMessage "$T/log")"

echo "no file yet"
rm "$T/bugs.json"; run; rc=$?
assert_eq "missing file is fine" 0 "$rc"

echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
