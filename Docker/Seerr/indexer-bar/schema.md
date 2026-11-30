# Shared bar: config and data

One codebase for the bar above Seerr (beefy) and AudioBookRequest (fastpi).

| | Where |
|---|---|
| canonical | HomeLab-BeefyServer `Docker/Seerr/indexer-bar/www/bar-early.js`, `bar.js`, `bar.css`, this file |
| vendored copy (identical) | HomeLab-FastPi `Docker/Audiobook-Requests/books-proxy/www/bar/bar-early.js`, `bar.{js,css}`, `abr-bar/indexer-bar-schema.md` |
| sync | fastpi `Docker/Audiobook-Requests/scripts/sync-bar.sh` (copy), `--check` (hash compare, post-update check `books.bar-shared`) |

Rule: change the bar only here (beefy), run both test suites, then `sync-bar.sh` on fastpi. App wording lives in each collector, never in `bar.js`.

## Config: attributes on the `<script src=".../bar.js">` tag

| Attribute | Required | Seerr | ABR |
|---|---|---|---|
| `data-ib-data` | yes (else no bar) | `/_indexer-bar/usage.json` | `/_hg/bar/usage.json` |
| `data-ib-quota` | no | – | `/_hg/bar/my-quota.json` |
| `data-ib-no-bar` | no | `^/(login\|setup\|resetpassword)\b` | `^/(login\|auth\|init)\b` |
| `data-ib-lang-hook` | no | `hgNightLabel` (global with `lang()`) | – |
| `data-ib-lang-probe`, `data-ib-lang-de` | no | `a[href="/discover/tv"]`, `Serien` | – |

`bar-early.js`: its own `<script>` tag first in `<head>`, without `defer`, with the same `data-ib-no-bar`; sets `ib-on` (and `ib-mini` when collapsed) on `<html>` before the first paint, `bar.css` then shows an empty dark strip until `bar.js` draws the bar.

Language: hook, else probe text contains `data-ib-lang-de`, else browser language (`de*` = German).

Auth: the bar exists only after a 200 from `data-ib-data`; 401, 403 or a redirect (fetch with `redirect: "manual"`) hides it (and the strip `bar-early.js` reserved) and retries every 4 s; while the first answer is pending nothing is drawn and the strip stays; never on `data-ib-no-bar` paths. The data paths need an app session (proxy `auth_request`).

## usage.json

| Field | Type | Meaning |
|---|---|---|
| `ok` | bool | false = Prowlarr not reachable ("usage unavailable"), rest still valid |
| `generated` | ISO UTC | older than 10 min = shown as unavailable |
| `indexers[]` | list | `name`, `limited`, `window` (`rolling`/`day`), `level`, `searches`/`downloads` = {`used`, `limit` (null = ∞), `level`, `resetsAt`}, optional `premium` |
| `showUnlimited` | bool, optional | unlimited indexers also in the bar (not only under more) |
| `subscriptions[]` | list | `name`, `kind`, `lifetime`, `expires`, `daysLeft`, `expired`, `level`, optional `premium`. **more** groups them by `kind` (heading `indexer` → Indexers/Indexer, `Usenet provider` → Usenet, `VPN` → VPN, other kinds as written, none → Other/Weitere), soonest end first, lifetime last |
| `storage[]` | list | `name`, `id` (optional, chip key), `total`/`used`/`free` bytes, `pct`, `level`, `yellow`/`orange`/`red` % (level thresholds; meter marks at `yellow` and `red` only), optional `freeToLimit` bytes until `red` (≥ 0; absent: bar computes total × red − used), optional `parts` (% per member) + `partsLabel`, `label`/`sub`/`hint` = {`en`, `de`} |
| `note` | {`en`, `de`} or string, optional | last line of the panel |
| `subtitles[]` | list, optional | subtitle providers: `name`, `id`, `window` (`utc-day`), `status` (`ok`/`paused`), `statusText` (paused: reason + retry), `level`, `searches`/`downloads` = {`used`, `limit` (null = no limit shown), `level`, `resetsAt`, `approx` (true = estimate, shown with ≈)}, optional `premium` |
| `apis[]`, `apisTitle` | list, {`en`, `de`}; optional | APIs with a daily request limit, rows shaped like `subtitles[]` plus `kind` = {`en`, `de`} (first hint line, default "Subtitle provider") and an optional metric `word` = {`en`, `de`} (default searches/downloads); chips `data-ib-api`, **more** section titled `apisTitle` (default "APIs") |
| `subtitlesOk` | bool, optional | false = Bazarr not reachable ("Subtitle usage unavailable"); absent = app without subtitles |

`premium` = {`lifetime`, `expires` (YYYY-MM-DD or null), `expired`}: paid account/subscription, ★ after the name with "Paid account (lifetime)" / "Paid subscription until …" / "Paid subscription, ended …" / "Paid account" (DE too) as title and label; absent = free.

Levels: `ok`, `yellow`, `warn`, `orange`, `full` (green → red).

## Quota (optional)

`{used, limit, days, freesAt}`: the viewer's own count only; `freesAt` (ISO UTC) when used up.
