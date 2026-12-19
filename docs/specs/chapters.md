# Chapters for series and films

Status: 🔨 done-list 1–3 done 2026-12-03 (gap fix rerun, owner OK); 4, 5 and the docs of 8 built 2026-12-03; library run armed 2026-12-03 (first run 2026-12-04 01:55); 7 measured 2026-12-19 (9 of 2,214 without chapters); 6 is the owner's, wiki when 6 is done

## Goal
Films and episodes without chapters get coarse, disc-like chapters at real breaks in the video: the Intro Skipper markers (recap, intro, credits) plus a few fade-to-black breaks. They are written into the mkv header, so every Jellyfin app shows them.

## How it works
- Only mkv files with at most 1 chapter; Nosferatu (TMDB 653) is never touched.
- Breaks: Intro Skipper segments from Jellyfin (`MediaSegments`, read-only) + ffmpeg `blackdetect` over the whole file; black breaks kept only when at least ~4 min from the previous chapter and away from the segment edges.
- Dense runs (≥ 6 fades each ≤ 20 s apart, e.g. credits) give no chapters; one reaching the file end ends the content.
- Gap fix: a gap > 10 min (also the last chapter → end of content) gets the strongest scene cut (`scdet` ≥ 10) with an audio silence (−40 dB, ≥ 0.3 s) within 1 s, in the middle half of the gap and ≥ 4 min from both ends; no silent cut: the strongest cut; repeated until no gap > 10 min or no cut fits. Same ffmpeg pass as `blackdetect`.
- Unnamed chapters ("Chapter 1, 2…"); written with `mkvpropedit --chapters` (header edit), then a Jellyfin metadata refresh of that item so the DB picks them up.
- Runs like `original-audio`: media lock (only around the header edit), never on a file in use (playing), seeding (hard links) or just imported (changed < 1 h), per-file chapter backup (old chapter XML, or "none") so a file can be restored; Movie-Downloads `scripts/`.
- Library run: `chapters.timer` 01:55 and 04:47 → `chapters.py --library`: list from Jellyfin (mkv, ≤ 1 chapter, not Nosferatu), SSD titles first (looked up on the SSD branches only), HDD titles only while the HDD already spins (`smartctl -n standby`); windows 01:55–03:55 (fastpi wakes beefy 01:50, only when `waiting-files` counts chapters files on the SSD; unknown or older than 26 h: wakes), 04:47–05:50, Sunday 04:47–22:00, no file whose estimate ends after its window, no file cap; waits while upscale runs and, on Sunday, while someone watches; lowest priority (Nice 19, idle I/O, container `--cpu-shares 2`); one log line per file. `--dry-run` lists file, SSD/HDD, est. minutes and totals; `--count` the files without chapters; `--restore FILE` puts the backup back.

## Done-list
1. 🔨 (run 2026-12-03, owner OK open) Test run on 3–5 files (one network TV episode, one streaming-original episode, one film; Nosferatu excluded) on the SSD: the chapter list per file goes to the owner (times + screenshot of the chapter view in the web player and on a phone) **before any library-wide run**. Owner OK recorded here.
2. ✅ Per test file: CPU time and wall time of the detection measured (with and without Intel QSV decode); written here.
3. ✅ Tests first: break selection (segments + black intervals → chapters, minimum gap, edge cases: no segments, no black frames, very short file, existing chapters skipped, Nosferatu skipped) and the chapter XML writer.
4. 🔨 (built and armed 2026-12-03, first run 2026-12-04 01:55) Library run (after OK of item 1): only in the night window, SSD titles first, the pool not woken outside it; a per-night cap; log line per file; a `--dry-run` that lists what would change.
5. ✅ (2026-12-03, Curb S01E04: restore → file and Jellyfin 0 chapters, mtime kept → written again → same 6 chapters as the gap fix rerun) Restore: one command puts a file's old chapters back (or removes added ones); tried on a test file.
6. Jellyfin shows the new chapters after the refresh: checked in the web player and the Android TV app for one episode and one film (screenshots).
7. ✅ (2026-12-19: `chapters.py --count` 9 of 2,214, films 1 of 304, episodes 8 of 1,910; the run keeps adding new files) Measure after: count of real files without chapters (before 614 of 1,346; `chapters.py --count` 2026-12-03 before the library run: 607 of 1,339, films 45 of 189, episodes 562 of 1,150).
8. 🔨 (README, night table, roadmap done 2026-12-03; wiki prepared) README (Movie-Downloads), night table (`Server/9-Night-Schedule.md`), roadmap, wiki what's new + the "Watching" page (how to jump between chapters per app).

## Untouched
- Files that already have 2+ chapters, Nosferatu, the audio/subtitle tracks and video data (header edit only), Intro Skipper's own segments and settings, Jellyfin's `DummyChapterDuration` (stays 0), chapter images (stay off), the night jobs already in the table.

## Decisions
- 2026-12-01: disc-like chapters, coarse is fine; all apps if possible; test film Nosferatu stays as it is.
- 2026-12-03: no fixed-interval chapters; real breaks = Intro Skipper markers + black-frame breaks, unnamed, written into the mkv; test on 3–5 files first, owner looks before library-wide.
- 2026-12-03 (owner OK): library run in the night window, SSD titles first, the pool only when it is up anyway; chapter images stay off.
- 2026-12-03 (owner): ignore black breaks inside a dense run (credits); keep it coarse; one huge chapter in the middle is not OK: any gap > ~10 min gets a chapter at the strongest scene cut with a short silence near the gap middle, repeated (scdet + silencedetect in the same pass).
- 2026-12-03: not inside the maintenance window: it has no free 45 min for a QSV/CPU job (Intro Skipper 04:13, trickplay 04:24, backup 04:26 and the mover share it).
- 2026-12-03 ~00:00 (owner): (1) low tariff only (22:00–06:00, all Sunday), lowest priority (Nice 19, idle I/O); (2) night start 01:55 with a fastpi wake 01:50 (not 02:00–03:00, DST), beefy stays up into the window; (3) pause for the window: no file ending after 03:55, resume 04:47 until 05:50; (4) Sunday on until 22:00, no new file while Jellyfin plays something; (5) no file cap, only the windows; (6) no file while upscale runs (GPU), subtitle-translate alongside is fine. Built as one service with two timer times, the start time picks the window. Armed the same night.
- 2026-12-04 (owner): the 01:50 wake only when chapters files wait; beefy counts them every 15 min (`scripts/waiting-files.py`, SSD titles of the library list), fastpi pulls the count; unknown or stale (26 h) count wakes (fail open).
- 2026-12-04 (owner): the run remembers "no breaks found" per file (`/srv/appdata/chapters/state.json`: path, size, mtime) and skips those until they change; the files-waiting count leaves them out, so a count of 0 really skips the 01:50 wake.
- 2026-12-01 research: no live chapter database (ChapterDB offline, Plex mirror frozen; TheIntroDB/introdb.app hold only intro/credits markers); Sonarr/Radarr can't see chapters.

## Test run 2026-12-03 (done-list 1–3; chapters replaced by the gap fix rerun below)
Tests: `python3 tests/test_chapters.py` 18 OK. Written into 5 SSD files with `scripts/chapters.py FILE…` (QSV); old chapters ("none") saved in `/srv/appdata/chapters/backup/`; Jellyfin shows the same count after the refresh (file = Jellyfin for all 5). Owner OK for the library run: ✅ 2026-12-03 (after the gap fix rerun).

| File | Source | Chapters (start) | Where they come from |
|---|---|---|---|
| Ted Lasso S01E01 (31 min) | streaming original, 2160p HDR | 0:00 · 5:45 · 6:07 · 30:19 | intro start/end, credits |
| The Office (UK) S01E03 (30 min) | TV network, 1080p | 0:00 · 0:32 · 24:46 · 28:52 | intro end, one black break, credits |
| Curb Your Enthusiasm S01E04 (27 min) | cable, 1080p | 0:00 · 26:25 | credits only (no intro marker, no black break ≥ 4 min apart) |
| The Dictator (83 min) | film, Blu-ray 1080p | 0:00 · 10:56 · 15:51 · 72:28 · 77:12 · 81:26 | black breaks only (no Intro Skipper markers); 77:12 and 81:26 sit in the end credits |
| Leviticus (88 min) | film, 2160p DV | 0:00 · 4:03 · 23:58 · 58:25 · 65:05 · 72:26 · 81:59 | black breaks, credits |

Seen in Jellyfin web: chapter ticks on the seek bar, hover bubble "Chapter 3 · 24:55" (desktop and 390 px width). The item page shows no chapter list (chapter images are off). Not checked: Moonfin / Android TV app (no way to drive them from here).

### Detection time (ffmpeg blackdetect over the whole video, in a throw-away Jellyfin-image container)

| File | Without QSV: wall / CPU | With QSV: wall / CPU |
|---|---|---|
| Ted Lasso 2160p HEVC | 435 s / 4,259 s | 177 s / 192 s |
| The Office 1080p H.264 | 61 s / 553 s | 57 s / 34 s |
| Curb 1080p H.264 | 72 s / 702 s | 53 s / 34 s |
| The Dictator 1080p H.264 | 147 s / 1,298 s | 123 s / 92 s |
| Leviticus 2160p HEVC | 1,042 s / 10,576 s | 417 s / 415 s |

QSV: 2–2.5× faster on 4K, ~10–25× less CPU everywhere; it is the default (`--no-qsv` only for timing). Rough library estimate with QSV: ~1 min per 1080p episode, ~3–7 min per 4K file; 614 files fit in about 4–6 nights' worth of hours, so with a per-night cap in the 45-min window roughly 3–5 weeks.

## Gap fix rerun 2026-12-03 evening
Tests 38 OK (18 new: gap fill, dense runs, scdet/silence parsing, one pass). The 5 files put back to their backup ("none", mtime kept), then written again; file = Jellyfin for all 5. Owner OK for the library run: ✅ 2026-12-03 (after the gap fix rerun).

| File | Chapters (start) | Max gap (before) |
|---|---|---|
| Ted Lasso S01E01 | 0:00 · 5:45 · 6:07 · 10:09 · 17:24 · 22:39 · 30:18 | 7:39 (24:12) |
| The Office (UK) S01E03 | 0:00 · 0:32 · 8:18 · 13:37 · 19:11 · 24:46 · 28:52 | 7:46 (24:14) |
| Curb S01E04 | 0:00 · 5:53 · 11:59 · 16:01 · 21:39 · 26:24 | 6:06 (26:25) |
| The Dictator | 0:00 · 6:08 · 10:55 · 15:50 · 24:47 · 30:11 · 36:11 · 44:14 · 51:51 · 58:47 · 62:57 · 67:45 · 75:10 | 8:56 (56:37); no chapter in the credits (75:10 = credits start; verifier frames: 75:00 film, 75:30 cast roll). First pass had 77:12 mid-credits: two card steps of 15.2/15.9 s broke the dense run, spacing 15 → 20 s, rerun |
| Leviticus | 0:00 · 4:03 · 9:49 · 14:44 · 23:57 · 30:27 · 38:16 · 44:50 · 54:22 · 58:24 · 65:04 · 72:26 · 81:59 | 9:32 (34:27) |

Detection with QSV, one pass (before: blackdetect only): Ted Lasso 293 s (177), Office 100 s (57), Curb 94 s (53), Dictator 215 s (123), Leviticus 813 s (417): about 1.7–2× longer, CPU 67–652 s. Library estimate: ~1.5–2 min per 1080p episode, ~5–14 min per 4K file.

## Library dry run 2026-12-03
`sudo scripts/chapters.py --library --dry-run` (full list in the session): 601 files, all on the SSD (HDD 0), est. 46.5 h; first try (04:47–05:50, cap 30): 50 nights; with the owner's windows: 10 nights, last 2026-12-13 (~1.6 weeks, if upscale never blocks and nobody watches on Sunday). Restore test on Curb S01E04: file and Jellyfin 0 chapters after `--restore`, mtime unchanged; written again: 0:00 · 5:53 · 11:59 · 16:01 · 21:39 · 26:24 (= gap fix rerun), detection 91 s. Tests 80 OK (library selection, windows, stop time, waits for upscale and Sunday viewers, HDD only while spinning, dry run, count, restore, import age, unit priority; after the verifier 2026-12-04: DST nights 2027-03-28 / 2027-10-31 in real time, wait up to 5 min for Jellyfin after the wake). An early end lets beefy sleep before 03:55; the 03:55 wake is then a second wake (accepted, no extra hold).

## Measured 2026-12-01
614 of 1,346 real files without chapters (49 of 193 films, 565 of 1,153 episodes; 569 WEB-DL). Intro Skipper segments on 1,309 items. Details: see Findings below.

## Findings 2026-12-01

### Measure (beefy Jellyfin DB copy, read-only, 15:16; no pool access)
- Real files (/media/): films 193 (49 no chapters), episodes 1153 (565 none, 116 only 1-3). /config/ items = trending placeholders, ignore.
- By source: WEB-DL 889 (569 none), Bluray/Remux 422 (25 none), WEBRip 20 (14 none), other 14 (5), DVD 1 (1). 1331/1346 are mkv.
- Series with most missing: Curb Your Enthusiasm 117/120, Rick and Morty 56/91, Vox Machina 48/48, Clone Wars 44/44, Money Heist 40/40, Ted Lasso 32/44, FROM 30/40, Magicians 26/65, True Detective 20/30, Yellowjackets 20/28, Westworld 19/36, The Boys 16/40, Invincible 13/32, Stick 13/15, Jury Duty 12/16, The Paper 10/20, Widow's Bay 10/10, Wonder Man 8/8, HotD 7/26; anime mostly fine.
- Films without: 49 (list in session; e.g. Stalker, There Will Be Blood, Moonstruck, The Birdcage, Navalny, Tokyo Godfathers, Inland Empire …).
- Intro Skipper 12.0.8 already installed: 1309 items with MediaSegments (Intro 797, Outro 1303, Recap 206, Preview 28).
- Chapter names in DB: "Chapter 01..", "Intro", "Credits", "End Credits".

### Clients (source code, GitHub default branches)
| Client | Chapters | Media segments |
|---|---|---|
| jellyfin-web (+ Tizen wrapper) | chapter cards on item page, OSD chapter thumbs CSS; seek-bar markers unconfirmed; 12.0 release: chapter names in seek preview bubble | skip button, auto-skip setting |
| jellyfin-androidtv | chapter popup row in player overlay | skip/ask-to-skip |
| jellyfin-android phone (ExoPlayer) | prev/next chapter, ChapterMarking on seek bar | skip button/auto |
| Swiftfin | chapter list overlay | skip/ask |
| Moonfin-Core (Flutter) | seek-bar markers + chapter menu | skip/ask |
| Infuse | markers reportedly none | skip intro/credits |
| webOS | own wrapper, unconfirmed | unconfirmed |

### Server
- `DummyChapterDuration` (ServerConfiguration, default 0): >0 and file has <=1 chapter → CreateDummyChapters in DB (no file change), on Default/FullRefresh probe. UI label maybe "Chapter Images Interval" (unconfirmed).
- EnableChapterImageExtraction / ExtractChapterImagesDuringLibraryScan default false; CPU heavy.
- mkvpropedit --chapters replaces chapters (header edit); mkvmerge --generate-chapters interval:Nm (remux). ChapterDB: offline (unconfirmed).
- Rescan of changed chapters: RequiresRefresh on mtime; re-probe unconfirmed → plan a metadata refresh per item.
