# Ready right after download: one import chain

Status: 🔨 built 2026-12-16 (done-list 1 ✅, 2 real import checked via API (web/TV look open), 3 ✅); spec OK 2026-12-16 (owner: "all as recommended").

## Why
A new episode is only fully ready hours later: Intro Skipper analysis runs at 04:13 and 22:05, chapters only in the night run, so skip buttons and chapters are missing right after a download. The recap/preview skip button is off on every device by default.

## What
| Step (per imported file, in this order) | What |
|---|---|
| 1 Track cleanup | `scripts/track-cleanup.py --queue` (live since 2026-12-16): languages, language check, sync check, names, defaults |
| 2 Intro Skipper | analyse only the file's season (Intro Skipper plugin API / its scheduled task limited to the item), intro, credits, **recap**, preview, commercial |
| 3 Chapters | the chapters job (`docs/specs/chapters.md`) for this one file, using the fresh Intro Skipper markers |
| 4 Jellyfin | refresh the item so buttons and chapters show |
| Night runs | stay as catch-up for anything a step missed |
| Recap button default | web player (web, Android/iOS app, Samsung TV app all run jellyfin-web): a small injected script sets Recap and Preview segment action to "Ask to skip" where the device has no choice yet (an existing choice stays); same injection as the home rows / report link; Moonfin checked separately |

## Done-list
1. ✅ Tests first for the chain order, the per-file Intro Skipper call, the chapters single-file mode, the recap default script (unset → ask to skip, set → unchanged).
2. A real download (canary request of a public-domain or short episode) shows skip buttons (intro, credits, recap) and chapters within minutes of the import, in the web player and on a TV.
3. ✅ Post-update checks, CUSTOMIZATIONS, Jellyfin + Movie-Downloads README, night schedule, wiki "Skip intro" / What's new.

## Decisions
- 2026-12-16 owner: one chain right after import (track cleanup → Intro Skipper → chapters → refresh), recap included; recap/preview "Ask to skip" set as the default in the web player.
- 2026-12-17 finding: the chain is not the media-lock holder (its Intro Skipper scans run without the lock; only the chapter header edit takes it). The 04:20 original-audio failure came from the SSD->HDD mover holding the lock 04:02–04:52; lock waiters now retry after 5 min (Movie-Downloads README "Media lock waiters"). Separate: `import-chain.service` has `TimeoutStartSec=4h` and was killed at 04:01 after a 4 h run of season scans (the path unit restarted it 04:53).

## Bounded runs 2026-12-17 (owner: "all as recommended")
- Root cause: `--queue` worked until the queue was empty, so a backlog (Expanse S02, season scans ~5 min each) ran into `TimeoutStartSec=4h` (killed 04:01, path unit restarted 04:53); `claim()` deleted `queue.work` right away, so the killed run's claimed files were lost.
- Now: one folder per run (≤ 30 files), `queue.work` keeps path + first-seen until each folder is done, `import-chain.path` uses `PathExists` on `queue` and `queue.work`, the Jellyfin item wait is 10 min per run, a crashed run waits 5 min. Tests: import chain 31 (queue survives, one folder per run, cap, crash keeps files, path unit). Real: two folders queued → two runs (10:16, 10:18); a run killed mid-scan → path unit restarted it, file done, `queue.work` gone. Check `md.import-chain-steps`.

## Retries and time budget 2026-12-17 (owner: "fix any bugs, as you recommend")
- Bugs: `done()` removed a file after any result, so a lock-busy chapter step ("media lock busy, later", Mare of Easttown, 11:17) was never retried; a run with an error exited 1 and the path unit restarted it at once (`StartLimitIntervalSec=0`); 30 files x `ITEM_WAIT` plus scans could exceed `TimeoutStartSec=4h`.
- Now: lock busy = deferral (`chapters.LockBusy`; stays queued, no try, log `deferred`); a real error stays queued with a try count (`queue.work` 3rd column) until `MAX_ATTEMPTS` = 3, then dropped with log `gave_up`, a line in `queue.gave-up`, exit 1 and `beefy_import_chain_gave_up_total`; a run that leaves files for a retry sleeps `ERROR_PAUSE` before ending; a run takes no new file after `RUN_BUDGET` = 3 h (rest deferred, no pause), unit comment fixed. Tests: import chain 42 (`Deferred`, `Retries`, `Main`), media metrics 14.

## Build 2026-12-16
- `Movie-Downloads/scripts/import-chain.py` + `systemd/import-chain.{path,service}` (queue `/srv/appdata/import-chain/queue`, written by `track-cleanup.py --queue` per handled file); `chapters.py` `fresh` (no import-age skip in the chain). Tests: import chain 24, chapters 91, track cleanup 81.
- Intro Skipper 12.0.8.0 (installed; README said 12.0.6.0): `POST /Intros/ScanSeason/{seriesId}/{seasonId}` (film: id twice), `GET /Intros/ScanStatus/{seasonId}` until `isQueued` false (source `IntroSkipper/Controllers/VisualizationController.cs`, `docs/analysis.md` "Manual scan"). No non-erasing per-item call exists: the scan erases the season's automatic segments first.
- Real path finding: a season pack reaches the chain file by file (per-file ClamAV wait), each file re-ran the erasing scan → files are held while more of the same folder wait in track cleanup (max 60 min), then one scan (The Expanse S01 E07–E10: one scan, 170 s).
- Recap default: `Jellyfin/segment-defaults/segment-defaults.js` (8 JS tests), localStorage `<userId>-segmentTypeAction__Recap|Preview` = `AskToSkip` only when unset (jellyfin-web 12.4 `mediaSegmentSettings.ts`, `appSettings.js`). Verifier with canary login: fresh device → both AskToSkip, Recap set to None → stays None. Moonfin: own `mediaSegmentActions` setting, not changed.
- Real imports (normal download path, night queue): The Expanse S01 (10 files): season scan 130–170 s after each file's track cleanup, all 10 episodes with credits, intro on E1/E9/E10; chapters skipped (release has 10–15). Battleship Potemkin (Radarr 226, imported 22:38) still in the ClamAV queue behind 13 4K episodes at report time; its chain line (segments + written chapters) still to read: `journalctl -u import-chain | grep Potemkin`. Delete the test title afterwards (public-domain-tests.md).
