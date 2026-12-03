# Subtitles: picture subtitles (PGS) to text, then out of the files

Status: 📋 spec OK by the owner 2026-12-03, build next; step 0 done 2026-12-03

## Goal
Picture subtitles (PGS, some VobSub) force a full video transcode with burn-in in the web and TV apps. Each picture track becomes a checked text subtitle (SRT) once; then the mkv is remuxed without the picture tracks, so no player can pick one.

## Measured 2026-12-03 (Jellyfin API, real files under /media/)
| | Files | With picture subs | A language only as picture | All picture langs also as text |
|---|---|---|---|---|
| Episodes | 1,150 | 228 | 149 | 79 |
| Films | 189 | 88 | 58 | 30 |

- 977 picture tracks: eng 475, deu 218, spa 50, fra 49, por 26, zho 19, nld/jpn/ita 16 each, rest < 10. Only as picture (no text twin): eng 265, deu 120, spa 45, fra 39, …
- Most: Black Clover 60, Slime 45, Bleach 36, Eminence in Shadow 19, Frieren 16, Dan Da Dan 12, Redo of Healer 12, Yellowjackets 10, Westworld 10, House of the Dragon 8; films one each (Blu-ray releases).
- **Westworld S01E04**: German + English PGS only, no text. Cause = our Bazarr settings, not only the release: `use_embedded_subs: true` with `ignore_pgs_subs: false`, so the embedded PGS count as "has German/English" and Bazarr looks only for forced ones (`missing_subtitles = en:forced, de:forced`).

## How it works (proposal)
- Like `original-audio`: media lock, skip files still seeding (hard links) or playing, night window, Jellyfin refresh after the change, Nosferatu (TMDB 653) untouched.
- Per picture track: extract (`mkvextract`), OCR to SRT (tool picked in the build: pgsrip/Tesseract or Subtitle Edit CLI, both offline), automatic check, SRT next to the video (`<name>.<lang>[.forced].srt`, the Bazarr/Jellyfin naming).
- Track with a text twin in the same language (embedded or external): no OCR, the PGS is just dropped.
- Remux without the picture tracks (`mkvmerge`, mtime kept), the old tracks (`.sup`) kept forever as backup.
- Bazarr: `ignore_pgs_subs: true` so new downloads with only PGS get text from the providers too.

## Done-list
0. ✅ (2026-12-03: Westworld S01E04 now missing de + en) Bazarr `ignore_pgs_subs: true` (backup of `config.yaml` first); check Westworld S01E04 then lists de/en as missing and Bazarr searches them.
1. Tests first: track selection (twin → drop only, no twin → OCR, forced flag kept, Nosferatu/seeding/playing skipped), the SRT check, the naming.
2. Test run on 5 files (Westworld S01E04, one anime episode, one film, one German-only PGS, one forced track): SRT per track, the check result, remuxed file; owner looks at the subtitles in the web player and the TV app (no transcode: Activity shows direct play). STOP for the owner's OK.
3. Restore: one command puts the old picture tracks back from the backup; tried on a test file.
4. Library run in the night window with a per-night cap and `--dry-run` list; disk space of the backups measured before (estimate, measured in the test run).
5. Measure after: files with picture subs (before 316).
6. README (Movie-Downloads), night table, roadmap, wiki what's new.

## Untouched
- Audio and video data, text subtitles already in the file, Bazarr's language profiles, Nosferatu.

## Decisions
- 2026-12-03 (owner): "checked" = the automatic check (OCR confidence, line count vs. picture events, timing coverage, no garbage characters); a failed check keeps the PGS.
- 2026-12-03 (owner): languages outside the Bazarr profile are OCR'd too, so no PGS is left.
- 2026-12-03 (owner): Bazarr `ignore_pgs_subs: true` now, as step 0.
- 2026-12-03 (owner): the old picture tracks are kept forever as backup (est. 15-20 GB disk space for all 977).
- 2026-12-03 (owner): OCR each PGS track to SRT once, then remux the mkv without the PGS tracks, backup of the old tracks until the SRT is checked; runs like original-audio.

## Open questions
- none
