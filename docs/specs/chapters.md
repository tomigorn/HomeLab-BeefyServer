# Chapters for series and films

Status: 🔨 spec OK 2026-12-03 (owner); building done-list 1–3 (tests, test run on 3–5 SSD files), library run waits for the owner's OK

## Goal
Films and episodes without chapters get coarse, disc-like chapters at real breaks in the video: the Intro Skipper markers (recap, intro, credits) plus a few fade-to-black breaks. They are written into the mkv header, so every Jellyfin app shows them.

## How it works
- Only mkv files with at most 1 chapter; Nosferatu (TMDB 653) is never touched.
- Breaks: Intro Skipper segments from Jellyfin (`MediaSegments`, read-only) + ffmpeg `blackdetect` over the whole file; black breaks kept only when at least ~4 min from the previous chapter and away from the segment edges.
- Unnamed chapters ("Chapter 1, 2…"); written with `mkvpropedit --chapters` (header edit), then a Jellyfin metadata refresh of that item so the DB picks them up.
- Runs like `original-audio`: lock, never on a file in use or being imported, per-file chapter backup (old chapter XML, or "none") so a file can be restored; Movie-Downloads `scripts/`.

## Done-list
1. Test run on 3–5 files (one network TV episode, one streaming-original episode, one film; Nosferatu excluded) on the SSD: the chapter list per file goes to the owner (times + screenshot of the chapter view in the web player and on a phone) **before any library-wide run**. Owner OK recorded here.
2. Per test file: CPU time and wall time of the detection measured (with and without Intel QSV decode); written here.
3. Tests first: break selection (segments + black intervals → chapters, minimum gap, edge cases: no segments, no black frames, very short file, existing chapters skipped, Nosferatu skipped) and the chapter XML writer.
4. Library run (after OK of item 1): only in the night window, SSD titles first, the pool not woken outside it; a per-night cap; log line per file; a `--dry-run` that lists what would change.
5. Restore: one command puts a file's old chapters back (or removes added ones); tried on a test file.
6. Jellyfin shows the new chapters after the refresh: checked in the web player and the Android TV app for one episode and one film (screenshots).
7. Measure after: count of real files without chapters (before 614 of 1,346).
8. README (Movie-Downloads), night table (`Server/9-Night-Schedule.md`), roadmap, wiki what's new + the "Watching" page (how to jump between chapters per app).

## Untouched
- Files that already have 2+ chapters, Nosferatu, the audio/subtitle tracks and video data (header edit only), Intro Skipper's own segments and settings, Jellyfin's `DummyChapterDuration` (stays 0), chapter images (stay off), the night jobs already in the table.

## Decisions
- 2026-12-01: disc-like chapters, coarse is fine; all apps if possible; test film Nosferatu stays as it is.
- 2026-12-03: no fixed-interval chapters; real breaks = Intro Skipper markers + black-frame breaks, unnamed, written into the mkv; test on 3–5 files first, owner looks before library-wide.
- 2026-12-03 (owner OK): library run in the night window, SSD titles first, the pool only when it is up anyway; chapter images stay off.
- 2026-12-01 research: no live chapter database (ChapterDB offline, Plex mirror frozen; TheIntroDB/introdb.app hold only intro/credits markers); Sonarr/Radarr can't see chapters.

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
