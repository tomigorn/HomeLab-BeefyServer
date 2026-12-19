# Embedded tracks: only the languages we use

Status: ✅ built and tested 2026-12-16, import hook live; owner played Vox Machina S01E01 and Leftovers S01E01 in the web player 2026-12-17 ("track cleanup ok", TV checked by simulation); night timer `track-cleanup.timer` enabled 2026-12-17 00:40 (first run 22:16).

## Why
- Streaming releases carry every language: 20–30 subtitle tracks and up to 29 audio tracks per episode (Vox Machina, Clone Wars, The Boys, Invincible, Ted Lasso, …). Jellyfin lists every track in the file and cannot hide any.
- Some repacks name every track in another script and flag an odd default (Wonder Man by QHstudIo: all names Chinese, Chinese subtitles default; replaced 2026-12-16, group blocked).
- Today only the release choice (audio) and Bazarr (external EN + DE + original subtitles) follow the language rules; tracks inside the file are never touched.

## What
| | Rule |
|---|---|
| Keep subtitles | English, German, the title's original language, every `subs-xx` language of the title; forced tracks of those; hearing-impaired of those |
| Keep audio | English, German, the original language, every `audio-xx` language of the title; commentary tracks of those |
| Drop | every other embedded subtitle and audio track; never the last audio track; a file with only dropped audio languages is left alone and reported |
| Names and flags | track names set from the language (e.g. "English", "German (forced)"), no foreign-script names; default flag: original audio, no default subtitle (Jellyfin's Smart + English picks) |
| Format | MP4 and MKV, written as MKV with `mkvmerge` (picture, chapters, attachments kept); Sonarr/Radarr renamed so they keep tracking the file |
| Backup | removed tracks + the original track list per file in `/srv/appdata/track-cleanup/backup/<path>/` (like `pgs-subtitles`), kept 30 days; `restore FILE…` puts them back |
| When | night job in a free slot of the night schedule, idle priority, only files with tracks to drop, a per-night limit; new downloads after import |
| Order with PGS job | after `pgs-subtitles` (OCR first, then the language cleanup) |
| Language check (owner 2026-12-16) | every kept text subtitle is read (language detection on its lines), embedded and external; a track whose text is another language than its tag is re-tagged or, if not a wanted language, dropped; picture subtitles after the PGS OCR |
| Sync check (owner 2026-12-16) | every kept subtitle is checked against the picture/audio timing (ffsubsync offset estimate); off by more than a threshold → re-synced (Bazarr already syncs its own downloads) or reported |
| On download (owner 2026-12-16) | all of the above runs automatically right after import, not only in the night pass over the old library |

## Done-list
1. ✅ Tests first: keep/drop rules per track (language, forced, hi, commentary, original, `subs-`/`audio-` tags), names, flags, never the last audio, MP4 → MKV; plus language check, sync thresholds, backup, restore, expiry, library filter: `tests/test_track_cleanup.py` 78 tests, `tests/test_original_audio_hook.sh` 24 (2 new).
2. ✅ Dry run over the library (2026-12-16): 716 SSD files, 1086 audio + 13 807 subtitle tracks, 203.6 GB SSD disk space freed, ~1484 min (~25 h); 8 MP4 → MKV; 32 HDD files (335 GB file size) left out (HDD never touched).
3. 🔨 Test run on 5 files incl. an MP4 and an anime MKV: done 2026-12-16 (below), file check ok, Jellyfin lists the new tracks; restore tried once (Clone Wars S01E01) and re-run. Played in the web player 2026-12-17 (owner), TV by simulation.
4. ✅ Night timer (installed, off) and import hook (live); post-update checks `md.track-cleanup`, `md.track-cleanup-ffsubsync`; CUSTOMIZATIONS, README "Embedded tracks", night schedule 22:16.
5. ✅ Wiki "Audio & subtitles": fewer tracks, which ones stay.

## Build (2026-12-16)
- Code: `Docker/Movie-Downloads/scripts/track-cleanup.py` (Python like `pgs-subtitles.py`, reuses its helpers and `original-audio.py`'s queue/ClamAV wait), image `scripts/track-lang/`, units `systemd/track-cleanup{,-import}.*`, hook line in `scripts/original-audio-hook.sh`.
- Language detection: **lingua** 2.2.0 (lingua-py, official README): offline once installed, 75 languages, made for short text (German: 74 % single words, 99.7 % sentences), confidence per language, a few dozen MB RAM. Run over the whole track text, acted on at ≥ 0.8 and ≥ 200 characters. langdetect/fastText: weaker on short text or a 126 MB model download; CLD3 needs protobuf builds.
- Sync check: the ffsubsync Bazarr bundles (0.5.0, `/app/bazarr/bin/libs`), run throw-away from Bazarr's own image: speech of the original audio read once (`--serialize-speech`), each subtitle measured against it (`--no-fix-framerate`, offset only); ~7 s speech per 25-min episode, < 1 s per subtitle.
- Scratch test 2026-12-16 (copy outside the library): German track tagged English → re-tagged; English track made 2.0 s late → measured −1.92 s, re-synced, next check −0.01 s; Chinese text named `.de.srt` → removed; restore brought back all 51 tracks, the wrong tag, the 2 s lag and the file.
- Test run 2026-12-16 (backup checked before each change: every removed track present with its byte count):

| File | Before → after | Backup (disk space) | File size |
|---|---|---|---|
| Vox Machina S01E01 (AMZN) | 13 audio + 37 subs → 2 audio (German, English Original) + 3 subs (English, English SDH, German) | 1452 MB | 2556 → 1105 MB |
| The Leftovers S01E01 (HMAX) | 6 audio + 13 subs → 2 + 3 | 415 MB | 3166 → 2752 MB |
| Clone Wars S01E01 (Disney+ MKV) | 2 audio + 14 subs → 2 + 1 (English SDH; German external stays) | 0.3 MB | 1521 → 1521 MB |
| DAN DA DAN S01E01 (anime MKV) | 2 audio + 6 PGS → 2 + 3 PGS (English SDH, English, English signs & songs; names were `[Judas] ENG Stereo`, `English[CC](PGS)`) | 8.6 MB | 595 → 587 MB |
| Avengers Infinity War (MP4, Blu-ray; no Disney+ MP4 in the library) | MP4 → MKV, `English (Original)`; Radarr tracks the MKV | – | 18 835 → 18 835 MB |

- All sync offsets ≤ 0.4 s, all languages matched their tags; quality check (ffprobe, `quality_check.py`) ok on all 5. First MP4 try refused by the verification (MP4 header says 6 channels for the E-AC-3 7.1 stream), original kept; fixed (channel count not compared for MP4 sources), second try ok.
- Restore: Clone Wars S01E01 back to 17 tracks, mtime kept, then cleaned again.
- Import path tested with a queue line (The Leftovers S01E01): run fine, nothing to change.

## Decisions
- 2026-12-19 fix: Amelie failed every night with "backup not verified": the source PGS tracks are stored zlib-compressed, so their `tag_number_of_bytes` counts compressed bytes while removed.mkv holds them uncompressed (13.1 MB vs 23.5 MB); not unicode, not the path. A track with `content_encoding_algorithms` is now checked by its cue count (`num_index_entries`) instead of bytes.
- 2026-12-17 owner: web player test of Vox Machina S01E01 and Leftovers S01E01 ok ("track cleanup ok"), TV checked by simulation; `track-cleanup.timer` enabled 00:40, first run 22:16.
- 2026-12-17 fix: a track named "SDH" always gets the hearing-impaired flag and a flagged one is always named SDH (the name came from the flag or the name text, but the flag itself was never written: Vox Machina's "English (SDH)" had no flag, Leftovers' had it from the release). Flag set with the other edits (`--hearing-impaired-flag` / `flag-hearing-impaired`), checked after writing, restored with `restore`; Vox Machina S01E01 fixed through the script.
- 2026-12-16 build: language detection lingua (offline), sync check Bazarr's ffsubsync; Python like the PGS job (the repo's Rust default yields to the owner's brief); night slot 22:16–01:50 after the PGS run, 40 files a night; forced subtitles get no sync check (few lines, as Bazarr); a converted MP4 stays MKV after a restore; backups per run, removed after 30 days by the night run.
- 2026-12-16 owner: spec OK; all ⭐: German forced and SDH tracks are kept on every title; removed tracks backed up 30 days; re-sync above ±0.5 s, report above ±5 s.
- 2026-12-16 (owner): clean embedded subtitles and audio to English, German and the original (plus per-title choices) with a backup; Jellyfin preferred subtitle language English for every user (done); Wonder Man replaced, QHstudIo blocked (done).
