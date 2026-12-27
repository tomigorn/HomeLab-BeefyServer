# Air-day check: new weekly episodes on their release day

Owner OK 2026-12-27 (option A: right away, regardless of "Can wait"). Built 2026-12-27.

## Problem
New episodes of a weekly series arrive only with the 04:17 night search or by chance while beefy is awake (RSS), and then wait in the night queue: Harry Potter S01E01/E02 were on usenet 2026-12-25 08:59, grabbed 09:56 (beefy happened to be awake), imported 22:21. Every request is "Can wait" by default, and `download-now` is removed after a series' first import, so later episodes always wait for 22:00.

## What it does
| Part | What |
|---|---|
| Which episodes | monitored, no file, series monitored and requested in Seerr (any request, not declined), Sonarr air date (`airDateUtc`) on today in Europe/Zurich |
| beefy `scripts/air-day.py count` | every 15 min (`air-day-count.timer`) and after every search: `~/.local/state/movie-downloads/air-day.json` `{updated, day, pending, episodes}`; pending = today's episodes not yet found, not stopped, under 9 tries, series not skipped |
| fastpi `beefy-night-jobs poll` | copies `air-day.json` next to `waiting-files.json` while beefy is up (never wakes) |
| fastpi `beefy-air-day.timer` | 07:00, 09:00 … 23:00 Europe/Zurich → `beefy-night-jobs air-day`: cached `day` = today and `pending` > 0 → wake beefy (maintenance wake) if it sleeps, then `ssh beefy-direct …/air-day.py search`; its answer updates the cache. Anything else (0, other day, no cache) = no wake (fail closed: the night search stays the fallback) |
| beefy `air-day.py search` | per pending episode: in the queue → night category: Seerr "Download now" (tag + moved to the normal clients), normal: done; else interactive search (`GET /release?episodeId`), only releases Sonarr mapped to the episode count (no "Unknown Series" junk): an allowed release → series tagged `download-now` + Sonarr's own `EpisodeSearch` (grab guards apply; tag removed again when nothing is grabbed); releases but none allowed → stopped for today (reasons logged), a temporary reason (queue, delay, minimum age) → next slot; none → one try more. The queue is checked first (a night client = Download now, also after a grab); an episode not aired yet waits (`later`, fastpi wakes once it has aired). 3+ episodes of one season on one day: one season search, only a full-season pack is grabbed |
| Right away | the series tag `download-now` sends the grab to the normal clients; the existing import hook removes the tag after the import ("first download only"), so later downloads wait for the night again |
| Budget | Treasure Maps: same bar and rule as the night search (`AD_TM_MAX` 20 per run, `AD_TM_MAX_PCT` 70 %, fallback 3) |
| Learning | `air-day-log.jsonl`: per episode the result, release published time and the delay to the air time; a series whose last 2 searched air days (tries > 0) within 28 days ended without a find is skipped (ends by itself after 28 days) (`skipped` in `air-day.json`, journal line) |
| Not touched | films, older episodes, the night search, the night window |

## Done-list
- ✅ Tests (beefy `tests/test_air_day.py` 32, fastpi `test_beefy_night_jobs.py` 32): candidates (day in Zurich, requested only, file / unmonitored / other day out), queue handling (normal done, night → press), decision (allowed → grab lowest releaseWeight, rejected → stop with reasons, none → try), 9-try cap, season drop, learning skip, budget, count JSON; fastpi: wake only for today + pending, fail closed, search answer updates the cache
- ✅ Real check: `air-day.py count`, `search --dry-run` with live data as on 2026-12-30 (Stick S02E10: nothing found) and 2027-01-04 (Harry Potter S01E03, Yellowjackets S04E07); first run found the "Unknown Series" junk that would have stopped them, fixed with a test; fastpi `beefy-air-day.service` end to end over ssh (cache updated from the answer)
- ✅ Harsh review 2026-12-27 (separate reviewer): fixed night-queue episodes never waking (core Harry Potter case), permanent learning skip, searches before the air time, grab guards bypassed by `POST /release` (now Sonarr's own search), grabbed episodes left in the night queue, one API error aborting the run, tag left after a failed grab, temporary rejections stopping the day, budget-blocked pending, season drop without fallback, stale list across midnight (one refresh wake at 07:00), sshd not up after the wake (retries), DST day length, lock blocking the count; 32 + 32 tests
- ➖ Digest note for a skipped series: only `skipped` in the list and the journal, not in the morning digest yet
- Next: live on Stick S02E10 on Wed 2026-12-30 (air 06:00), then Harry Potter / Yellowjackets on Mon 2027-01-04

## Decisions
- 2026-12-27 owner: only on the release day (Zurich), every 2 h 07:00–23:00, at most 9 tries, then the night search; download right away regardless of "Can wait" (A); stop rules from the review (rejected → stop, queued = found, fresh list, learning per series, shared budget).
