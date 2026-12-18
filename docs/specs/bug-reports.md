# Bug reports on report.holy-grail.ch

Status: 🔨 built and live 2026-12-18; next: owner checks the admin view (status + reply).

## Goal
Signed-in users report problems that are not one title ("skipping doesn't work on our Samsung TV"), see their reports' status and the reply. Admins and Claude read all of them, work on them and mark them fixed. Same site, same login as the single-title report.

## Done-list
| # | What | Verified by |
|---|---|---|
| 1 | ✅ Form: text (required, ≤ 2000 chars) + device/app (optional, ≤ 100), EN/DE by browser language; saved in `bugs.json` beside `manual.json` (appdata `seerr-download-now`), not in Manual interaction | backend tests; real login sends one |
| 2 | ✅ Limit: 5 bug reports per user per day (local day), own counter, title reports' 5 unaffected; admins unlimited | backend tests; page shows "n more today" |
| 3 | ✅ "Your bug reports": own reports newest first with status chip (open, in progress, fixed, won't fix) and the reply; admins (`streaming-admins`) see all with the reporter's name | backend tests; screenshot user + admin |
| 4 | ✅ Edit and delete own report while open; in progress / fixed / won't fix: locked (API refuses, page hides the buttons) | backend tests; real login: edit, delete, locked one |
| 5 | 🔨 Admin on the page: status + reply (≤ 500 chars) per report, Save | screenshot; real admin login |
| 6 | ✅ Claude's command: `sudo docker exec seerr-download-now python3 /app/bugs.py list [--open] \| show <id> \| set <id> <status> "<reply>"` | real command on beefy |
| 7 | ✅ Telegram per new report (user, device, first line), nothing on edit or delete | real report → message arrives |
| 8 | ✅ Desktop (wide screen): the single-title report stays the wider main column; the bug report is a narrower side column ("Something else broken?"): "+ Report a bug" opens the form, "Your bug reports" below it | verifier screenshot |
| 9 | ✅ Mobile: choice screen "Report a single movie/episode" / "Report a bug", then that page with ← Back; Jellyfin links (`?type=…&tmdb=…`) skip the choice | verifier screenshots: choice, bug page, a Jellyfin link |
| 10 | ✅ Same security as today: `X-Report-Secret` + Authentik headers, every write is a POST (`/api/bugs`, `/edit`, `/delete`, `/status`) only with `Origin: https://report.holy-grail.ch` and JSON | backend tests (missing secret, wrong origin, other user's id → refused) |
| 11 | ✅ Docs: README "Problem reports" → "Bug reports" part; post-update check `seerr.report-bugs`; friends' wiki "Report a problem" + What's new (fastpi) | read through; post-update check green |

Verifier screenshots (≤ 5): desktop two columns, mobile choice, mobile bug page with statuses, admin view, Jellyfin link opening the title report.

Results 2026-12-18:
- Tests: `test_bugs.py` 19, `test_report.py` 53, `report.test.mjs` 15, `test_bug_notify.sh` 14, browser `test_report_layout.py` 5 (1280 / 390 px against the real backend: send, edit, delete, locked, admin status + reply, Jellyfin link, `?view=bug`); post-update check Seerr 110/110 (`seerr.report-bugs`).
- Real canary login (verifier): desktop side column ✅, phone choice ✅, `?view=bug` page with the test report (Open, Edit/Delete) ✅, `?view=title` ✅, Jellyfin link `?type=movie&tmdb=653` skips the choice ✅.
- Real report as `canary-test` → Telegram sent; command `bugs.py list` shows it; deleted afterwards (notifier sent nothing on the delete).
- Admin view with a real login: not possible with the canary (`streaming-admins` is not in its allow-list) → owner checks it (item 5).

## Untouched
- Single-title report: flow, reasons, limits, `manual.json`, Manual page, replacement logic.
- Jellyfin "⚠ Report a problem" links and their parameters.
- Authentik app `report`, groups, fastpi Traefik route `report.yml` (same host, API under `/api/`).

## Decisions
- 2026-12-18 (owner, all ⭐): text + optional device, no screenshots for now; statuses open → in progress → fixed / won't fix with a short reply; users see only their own, admins all; Telegram per new report; editable/deletable while open, locked after; own store `bugs.json`; admin buttons on the page + a command for Claude; own limit 5 per day; Claude works on reports when the owner asks (Telegram is the trigger), no nightly batch.
- 2026-12-18 (owner, mockup pick B): title report stays the wide main column, bug report in a narrower side column with the form behind "+ Report a bug". Mobile as in the brief.
- 2026-12-18: owner OK on the spec.
- 2026-12-18: `?view=bug|title` added: a `#bug` link loses its fragment on the way through the SSO login (seen in the verifier run), so outside links (Telegram) use the query.
- 2026-12-18: the notifier runs as root (sandboxed, root-owned script copy): 65127 has no user entry, `User=65127` fails (217/USER).
