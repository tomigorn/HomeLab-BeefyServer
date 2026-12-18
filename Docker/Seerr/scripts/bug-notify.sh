#!/usr/bin/env bash
# New bug reports (README "Bug reports") → one Telegram each. Started by seerr-bug-notify.path (root, sandboxed); bot token as a systemd credential, CHAT_ID from oob-alert.env.
set -euo pipefail
bugs="${BUGS_FILE:-/srv/appdata/seerr-download-now/bugs.json}"
seen="${STATE_DIRECTORY:?}/seen"
[ -f "$bugs" ] || exit 0
token="$(cat "${CREDENTIALS_DIRECTORY:?}/telegram")"
touch "$seen"
failed=0
while IFS=$'\t' read -r id msg; do
  text="$(jq -r . <<<"$msg")"
  if curl -sS --fail --max-time 20 --doh-url https://1.1.1.1/dns-query "https://api.telegram.org/bot${token}/sendMessage" \
      --data-urlencode "chat_id=${CHAT_ID:?}" --data-urlencode "text=${text}" --data "parse_mode=HTML" --output /dev/null; then
    printf '%s\n' "$id" >> "$seen"
  else
    echo "bug-notify: sending $id failed" >&2
    failed=1
  fi
done < <(jq -r --rawfile seen "$seen" '($seen | split("\n")) as $s | .bugs[] | select(.id as $i | $s | index($i) | not)
  | "\(.id)\t" + ("🐞 New bug report from \(.user | @html)" + (if (.device // "") != "" then " (\(.device | @html))" else "" end)
    + ": \(.text // "" | split("\n")[0] | .[0:120] | @html)\nhttps://report.holy-grail.ch/?view=bug" | @json)' "$bugs")
exit "$failed"
