# Embedded tracks: only the languages we use

Status: 🔨 spec OK 2026-12-16 (incl. language and sync check on every download), building.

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
1. Tests first: keep/drop rules per track (language, forced, hi, commentary, original, `subs-`/`audio-` tags), names, flags, never the last audio, MP4 → MKV.
2. Dry run over the library: files touched, tracks dropped, disk space saved (HDD/SSD), time estimate.
3. Test run on 5 files incl. a Disney+ MP4 and an anime MKV, played in the web player and the TV app; restore tried once.
4. Night timer and import hook; post-update check; CUSTOMIZATIONS, README, night schedule.
5. Wiki "Audio & subtitles": fewer tracks, which ones stay.

## Open questions
- Language detection tool: a small offline detector over the subtitle text (no cloud). Which one, and its accuracy on short lines, is the first research step of the build.
- Sync threshold: re-sync above ±0.5 s? ⭐ yes, report above ±5 s instead of guessing.
- Keep German forced/hi tracks when German is not the original and nobody asked for German? ⭐ yes (household language).
- Backup 30 days or forever (PGS backups are forever, ~11.5 MB disk space per subtitle track; audio tracks are 100–700 MB each)? ⭐ 30 days, audio is large.

## Decisions
- 2026-12-16 owner: spec OK; all ⭐: German forced and SDH tracks are kept on every title; removed tracks backed up 30 days; re-sync above ±0.5 s, report above ±5 s.
- 2026-12-16 (owner): clean embedded subtitles and audio to English, German and the original (plus per-title choices) with a backup; Jellyfin preferred subtitle language English for every user (done); Wonder Man replaced, QHstudIo blocked (done).
