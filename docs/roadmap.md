# Roadmap

## Media
- 🔨 Popular pages with 3 tabs (Popular, Classics & gems, Intriguing) + 6 new home rows → [spec](specs/popular-tabs.md) (live 2026-11-30: tabs on both Popular pages, 6 home rows, TV / Moonfin lists, weekly rotation; season picker + parts of 25 live; More seasons on owned series live; release checks stay at 300 searches per run; next: owner hand test)
- 🔨 Chapters for series and films: Intro Skipper markers + black-frame breaks written into the mkv → [spec](specs/chapters.md) (test run on 5 SSD files 2026-12-03, gap fix rerun, owner OK; library mode, dry run, restore and count built 2026-12-03; armed 2026-12-03 in the low tariff windows 01:55–03:55, 04:47–05:50, Sunday until 22:00 (fastpi wake 01:50, since 2026-12-04 only when chapters files wait: `waiting-files` count), 72 tests; est. 10 nights, last 2026-12-13; next: first runs, TV-app check, count after, wiki)
- 🔨 Subtitles: picture subtitles (PGS) to text (OCR), then out of the files; Bazarr ignores PGS since 2026-12-03 → [spec](specs/pgs-subtitles.md) (built 2026-12-04, 100 tests; machine-translated SRTs are no twins (owner 2026-12-04); italic I read as `/` fails the check (Eminence's English Dialogue keeps its PGS); signs/songs tracks are their own kind for twins; test run on 5 files, verifier findings fixed (stricter twins, best models + English second pass for `!`, one cue per picture): 10 tracks OCR'd to SRT, 2 kept as PGS after a failed check (Sirāt glg, Eminence Dialogue), 3 dropped, 171.7 MB backup; restore tried and re-converted; library dry run 303 files, 749 OCR, 151 drop, ~928 min, ~12.2 GB backup; timer 22:15–01:45 installed, off until the owner arms it; next: owner looks at the SRTs in the web player and TV app, arms the timer together with fastpi's 22:10 wake (built 2026-12-04, wakes only when PGS files wait, installed off); Bazarr search for failed tracks outside the profile built 2026-12-04 (one search per track, language enabled and kept by language-policy; Sirāt Galician: nothing found))
- 🔨 Storage retention (SSD → HDD → delete, Keep forever) → spec `docs/working/specs/2026-11-15-storage-retention-design.md` (deletion on since 2026-11-16; follow-ups 2026-12-03: default keep stored once reached, 19:00 digest lists titles leaving within 7 days, series promotion armed, promoter judges by video files and holds beefy awake while copying; next: first real promotion once a series lives on the HDD)
- 🔨 Wrong-numbered episodes: grab guard (not aired, Blu-ray of a young season, pack of an airing season) + reports for several episodes, 5 per day → [spec](specs/wrong-numbering-reports.md) (guard live 2026-12-14, extended 2026-12-15; multi-episode reports + 5 per day live 2026-12-15; next: Black Clover E05–E11 imports, whole-season check)
- 📋 Floppy Discover: recalculated per user on change, missing covers filled in → [spec](specs/floppy-discover-refresh.md) (spec for OK 2026-12-16)
- 📋 Ready right after download: one import chain (tracks → Intro Skipper incl. recap → chapters → refresh) + recap button default → [spec](specs/import-chain.md) (spec OK 2026-12-16)
- 🔨 Embedded tracks: only English, German, original and per-title languages, backup → [spec](specs/embedded-track-cleanup.md) (built 2026-12-16: 78 tests + 2 hook tests, language check lingua, sync check Bazarr's ffsubsync; test run on 5 files incl. an MP4 and an anime MKV, restore tried and re-run; import hook live; library dry run 716 SSD files, 203.6 GB SSD disk space, ~25 h; night timer 22:16 installed, off until the owner arms it; next: owner plays the 5 files in the web player and TV app, arms the timer)
- 🔨 Delete download on the manual interaction page for downloads that are only "not an upgrade" (no new search), watchdog alert after 24 h → [spec](specs/delete-download.md) (built, documented and deployed 2026-12-01; next: live check on a natural "not an upgrade" download)

## Server
- 🔨 Update automation, beefy part: OS packages, pins, `kernel-reboot.timer`, `docker-engine-update.timer` 04:44, weekly version bump Sun 04:27 (2026-11-30); Docker engine 29.10.1 installed 2026-12-01; digest lines (pulled to fastpi), Docker Hub login, lockfiles wait 7 days 2026-12-04; next: first real run Sun 6 Dec 04:27, ✋ Docker Hub token in Docker/_global/secrets/dockerhub.env (read-only access token) → [fastpi spec](https://github.com/tomigorn/HomeLab-FastPi/blob/main/docs/specs/update-automation.md)

## Open questions
- Burnt-in check, a hit right after an upgrade (no clear pick): keep the new file at Unknown and search, as built · restore the earlier file from the recycle bin (deletes the new one) → [spec](specs/burnin-check.md)
- PGS subtitles: HDD files later while the HDD spins? → [spec](specs/pgs-subtitles.md)
- PGS subtitles: a subtitle Bazarr finds for a failed track does not drop the PGS of a partly converted or unchanged file: restore + convert by hand, or build a re-check? → [spec](specs/pgs-subtitles.md)

## By hand
- ✋ Popular tabs: on the website open Popular movies, switch Popular → Classics & gems → Intriguing; on the home the rows Top Switzerland / Top Classics & gems / Top Intriguing (series after Recently added, movies after Recently watched series); on the TV / in Moonfin the new lists under Collections & Trending → [spec](specs/popular-tabs.md)
- ✋ More seasons: on the website open Popular shows, on Star Wars: The Clone Wars (in the library, seasons 3-7 missing) tap ＋ More seasons: only seasons 3-7 listed, tonight / now; Cancel (a real tick + button requests and downloads) → [spec](specs/popular-tabs.md) "More seasons"
- ✋ Title status: on a phone with Moonfin, tap ▶ Play on Jellyfin on an In-library title page: Moonfin should open that title → [spec](specs/archive/title-status.md)
- ✋ Embedded tracks: play the 5 test files in the web player and the TV app (Vox Machina S01E01, The Leftovers S01E01, Clone Wars S01E01, DAN DA DAN S01E01, Avengers Infinity War, now MKV): audio/subtitle menus show only English, German, the original; then arm the night run `sudo systemctl enable --now track-cleanup.timer` (beefy, ~/Projects/Docker/Movie-Downloads) → [spec](specs/embedded-track-cleanup.md)
- ✋ Old scratch from November in `/home/buntu/.cache/claude-work` (1.8 GB of disk space, seerr-build etc.): delete when you like

## Done
- ✅ Media: Keep forever only suggested by the rules (unticked box with the reason, no weekly mark used; 232 earlier keeps stay) → [spec](specs/keep-forever-suggestion.md)
- ✅ Jellyfin: transcode limits measured monthly → [README](../Docker/Jellyfin/transcode-limits/README.md), fastpi spec activity-transcode-marks (measured 2026-12-04: 4K 5, HDR 4, subtitles 9, audio ≥ 24)
- 🗑️ Media: Suggestion lists (Intriguing shows, Horror & thriller series), replaced by the Popular tabs 2026-11-30 → [spec](specs/archive/suggestion-lists.md)
- ✅ Server: Telegram only for what needs the owner, queue-watchdog part (blocked downloads one message per app, disabled indexers digest first) → [fastpi spec](https://github.com/tomigorn/HomeLab-FastPi/blob/main/docs/specs/archive/telegram-owner-only.md), README `Docker/Movie-Downloads`
- ✅ Media: original-audio waits for each file's ClamAV scan, per-file steps → [spec](specs/archive/original-audio-per-file.md)
- ✅ Media: Seerr Discover "Recent Requests" newest first, size sort only on Requests (833f422)
- ✅ Media: Jellyfin emptied Continue Watching row shows its heading once (10a270c)
- ✅ Media: Burnt-in check (logos, burnt-in subtitles), Hardcoded subs format, reject re-search → [spec](specs/burnin-check.md); `mark` by hand for library hits (2026-12-01)
- ✅ Media: Title status on Seerr posters, hover cards and title pages → [spec](specs/archive/title-status.md)
- ✅ Media: My library page in Seerr, one Keep forever / Delete early rule set → [spec](specs/archive/my-library.md)
- ✅ Media: Recently watched: include unfinished → [spec](specs/archive/watched-unfinished.md)
