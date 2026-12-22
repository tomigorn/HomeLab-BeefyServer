# Seerr rebuild: retry the lockfile step

## Goal
The weekly Seerr rebuild (`Docker/Seerr/scripts/seerr-rebuild.sh`, Tue 04:27) no longer alerts on a short network outage during the lockfile step. On 2026-12-22 04:27 `pnpm install --lockfile-only` failed with `EAI_AGAIN` (a few-minute DNS outage, fastpi saw 1.1.1.1 timeouts too) and the current image was kept.

## What it does
- The lockfile step (`corepack pnpm install --lockfile-only` in the Dockerfile's node image, downloads from the npm registry) fails: log line, wait `SR_LOCK_RETRY_DELAY` seconds (default 120), run it once more.
- Retry succeeds: the build goes on as before, no alert.
- Retry fails: one Telegram alert ("failed twice … current image kept"), exit 1, nothing built or swapped; `lockfile.log` holds both attempts.
- Any failure counts, not only `EAI_AGAIN`: the retry costs 2 min inside the 03:58–04:45 window (unit timeout 40 min).

## Done-list
- [x] Test first, watched failing: lockfile fails once with `EAI_AGAIN`, then succeeds → one retry after the delay (`sleep 0` in tests), build goes on, no alert (`Docker/Seerr/tests/test_seerr_rebuild.sh`; 5 checks failed before the fix).
- [x] Fails twice → exit 1, one alert, current image kept (nothing built, tagged or restarted), `EAI_AGAIN` in `lockfile.log`.
- [x] All 73 rebuild tests, repo suite (169 passed), shellcheck (0 to fix).
- [x] Seerr README "Own image" step 4, `Docker/CUSTOMIZATIONS.md` own-image row.
- [ ] Real check: the next timer run Tue 2026-12-29 04:27 (`journalctl -u seerr-rebuild -o cat`): rebuilds or says unchanged, no lockfile alert; a retry shows as `lockfile failed, retry in 120 s`. Not run by hand: no real rebuild, Seerr image not replaced.

## Untouched
- Keep-on-failure behaviour of every other step (GitHub API, apply, build, tests, backup, rollback).
- Timer, unit, timeout, night schedule slot.

## Decisions (2026-12-22)
- One retry after 2 min, then the alert (owner, item 26 of the 2026-12-19 open list).
- The delay is injectable (`SR_LOCK_RETRY_DELAY`), 0 in tests.
