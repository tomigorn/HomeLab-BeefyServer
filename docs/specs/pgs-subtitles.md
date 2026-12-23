# Subtitles: picture subtitles (PGS) to text, then out of the files

Status: 🔨 built 2026-12-04 (`Docker/Movie-Downloads/scripts/pgs-subtitles.py`, 100 tests; verifier findings fixed 2026-12-04; italic I as `/` caught by the check and signs/songs its own kind 2026-12-04; machine-translated SRTs no twin 2026-12-04); test run on 5 files done, waiting for the owner's look; library timer installed, off until the owner arms it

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
1. ✅ (2026-12-04) Tests first: track selection (twin → drop only, no twin → OCR, forced flag kept, Nosferatu/seeding/playing skipped), the SRT check, the naming.
2. 🔨 (test run done 2026-12-04, see "Test run"; owner's look open) Test run on 5 files (Westworld S01E04, one anime episode, one film, one German-only PGS, one forced track): SRT per track, the check result, remuxed file; owner looks at the subtitles in the web player and the TV app (no transcode: Activity shows direct play). STOP for the owner's OK.
3. ✅ (2026-12-04) Restore: one command puts the old picture tracks back from the backup; tried on a test file.
4. 🔨 (dry run, service and timer built 2026-12-04; timer off until the owner arms it) Library run in the night window with a per-night cap and `--dry-run` list; disk space of the backups measured before (estimate, measured in the test run).
5. Measure after: files with picture subs (before 316).
6. README (Movie-Downloads), night table, roadmap, wiki what's new.

## Built (2026-12-04)
| | |
|---|---|
| Twin | same language, forced flag, SDH flag (track flag or SDH/CC in the title, `.sdh/.hi/.cc` in an external name) **and** variant (when either title names one: Castilian/European/Iberian, Latin American, Brazilian, Parisian, Canadian, Simplified, Traditional, Cantonese, Mandarin, Flemish; region codes like `pt-BR`, `es-419` in external names) **and** signs/songs (title with Signs, Songs, S&S, e.g. "Signs / Songs"; `signs`/`songs` in an external name): a signs/songs text track is no twin of a dialogue PGS and the other way round; embedded text track or external `.srt/.ass/.ssa/.vtt` (`.sup/.sub/.idx` are pictures, no twin). Subtitle-Translate's machine translations are no twin: `<name>.German (translated).de[.hi].srt` / `<name>.English (translated).en[.hi].srt`, matched with the translator's own name pattern (its `MARK`; it writes only external files, no embedded tracks). Anything else is OCR'd |
| Naming | `<name>.<2-letter>[.<variant>][.signs-songs][.sdh][.forced].srt` (Bazarr's codes, 3 letters where none exists; variant = the word in the title, e.g. `.es.castilian.sdh.srt`); a name already taken: `<name>.<lang>.<title slug>[.forced].srt`, else `track<id>`; Jellyfin shows the variant/slug as the title and `.sdh` as hearing impaired |
| OCR | own PGS decoder (bright fill → dark ink on white, outline and transparency → paper, objects composed at their positions), Tesseract 5.5 `--psm 6` with the **tessdata_best** models (pinned commit, 1.19 GB image size) in `pgs-ocr:local` (nobody, no network, read-only, `OMP_THREAD_LIMIT=1`, `--cpu-shares 2`); `|` → `I`; Latin-script languages get a **second pass with Debian's fast English model**: a word that ends in l/I in the main reading and in `!` in the second one (same line, same position, same length) gets the `!` |
| Check | confidence ≥ 75 (character-weighted), lines ≥ 95 % of the picture events, timing coverage ≥ 95 %, garbage ≤ 0.5 %, **suspects ≤ 1 % of the picture events** (word ending in l/I that is not in the model's word list while the word without that letter is: an unread `!`; real words missing from the list, like "Spitzel", count too), **`/` garbage ≤ 1 % of the picture events** (a lone `/` or a `/` at a word start, after no letter or digit: an italic capital I; `and/or`, `1/2`, `km/h` don't count); failed: PGS stays, `track<id>….rejected.srt` in the backup folder |
| SRT | one cue per picture event at the picture's timing (identical adjacent events stay separate cues) |
| Backup | `/srv/appdata/pgs-subtitles/backup/<library path>/track<id>.<lang>[.forced].sup` + `tracks.json` (original `mkvmerge -J`, removed tracks, SRT names); converting a restored file again rewrites `tracks.json`; a partly converted file (a track kept after a failed check) is refused until it is restored |
| Remux | temp file on the file's mergerfs branch, verified (no removed track left, every other track unchanged incl. uid, container length ±1 s or every kept track with its old length and frame count) before the SRTs are written and the file replaced; owner, mode, mtime kept; verified again after |
| Restore | `pgs-subtitles.py restore FILE`: `.sup` tracks back in the original order with language, name, forced and default flags; verified against `tracks.json`; the SRTs written for them are **removed** (the file is as before; the `.sup` backup stays) |
| Library | `library [--dry-run] [--until HH:MM] [--limit N]`: Jellyfin items with PGS, SSD files only, one at a time, media lock per file, estimate vs. `--until`; files with a failed check are read again only once changed (`state.json`) |
| Timer | `pgs-subtitles.timer` 22:15 Europe/Zurich → `library --until 01:45` (stop time in Zurich wall clock, compared in real time, so a clock change can't stretch it, like chapters); needs fastpi's 22:10 wake (fastpi repo, `Docker/Beefy-Waker`) to run every night; skipped while upscale runs; Nice 19, idle I/O; keep-awake hold while running. Installed, **disabled** |

## Test run (2026-12-04)
All files on the SSD, one hard link, not playing. No remux failed verification. Westworld, Kneecap and Sirāt were restored and converted again after the verifier's findings (final results below); Sirāt's Galician track fails the check and keeps its PGS.

| File | PGS track | What | Check (events → lines, conf) | SRT |
|---|---|---|---|---|
| Westworld S01E04 | deu | OCR | 694 → 694, 94.9 | `.de.srt` |
| | eng | OCR | 694 → 694, 95.4 | `.en.srt` |
| Eminence in Shadow S01E01 (anime) | eng "Signs / Songs" | OCR | 21 → 21, 94.7 | `.en.signs-songs.srt` |
| | eng "Dialogue" | OCR, **check failed** (13 words `/` for an italic I, 4.6 % > 1 %) | 283 → 283, 94.7 | none: PGS stays, `track4.eng.rejected.srt` in the backup |
| The Insider (German-only PGS) | deu | OCR | 1300 → 1300, 95.0 | `.de.srt` |
| Kneecap (forced) | deu forced | OCR | 522 → 522, 94.9 | `.de.forced.srt` |
| | deu | OCR | 1160 → 1160, 95.0 | `.de.srt` |
| Sirāt (film) | eng forced | OCR | 606 → 606, 93.3 | `.en.forced.srt` (606 cues) |
| | cat | OCR | 200 → 200, 93.5 | `.ca.srt` |
| | glg | OCR, **check failed** (2 suspects "Merdal" for "Merda!", 1.05 % > 1 %) | 190 → 190, 94.2 | none: PGS stays, `track15.glg.rejected.srt` in the backup |
| | spa "Castilian PGS" | OCR (only a Latin American text twin) | 187 → 187, 95.4 | `.es.castilian.srt` |
| | spa "Castilian SDH PGS" | OCR | 778 → 778, 95.2 | `.es.castilian.sdh.srt` |
| | eng SDH, fra Parisian, deu | dropped (twin: SDH / Parisian / plain text) | - | - |

- Coverage 100 % and garbage 0 % on every track (after `|` → `I`; before it the Westworld English track failed with 0.6 % garbage).
- Remuxed files keep every non-PGS track; Sirāt keeps its Galician PGS, Eminence its English Dialogue PGS (the only ones left).
- Remuxed files (`mkvmerge -J` vs. `tracks.json`): no PGS left, audio and video tracks unchanged (codec, language, name, flags, uid), duration unchanged, mtime, owner (65106:1100) and mode 664 kept.
- Backup: 171.7 MB disk space (SSD) of `.sup` files for 15 tracks (Westworld 32.5, Eminence 8.6, Insider 37.5, Kneecap 31.5, Sirāt 61.6 MB), ~11.4 MB per track; of these, Sirāt's Galician track (3.2 MB) and, since the `/` check, Eminence's Dialogue track are still in the file too. Folder total with `tracks.json` and rejected SRTs 171.8 MB.
- Time end to end (best models + second pass): Westworld (10 GB, 2 tracks) 167 s, Kneecap (14.8 GB, 2 tracks) 195 s, Sirāt (29 GB, 5 tracks OCR'd) 378 s; with the fast models Eminence (1.8 GB) took 29 s.
- Jellyfin after the refresh lists the SRTs as external subtitles with language, forced flag and title.
- PlaybackInfo (web profile with HEVC + AC3, German AC3 audio, each new SRT selected): Westworld S01E04 `SupportsDirectPlay: true`, subtitle delivery `External` (vtt), no transcoding URL. The Insider (plain Chrome profile): subtitle `External`, transcode only for the DTS audio (`AudioCodecNotSupported`), not for the subtitle.
- Restore tried on Eminence S01E01: all 5 tracks back with codec, language, name, flags and frame counts as before, mtime and owner kept, both SRTs removed; then converted again (same result as above).

### Verifier findings, before → after (2026-12-04)
Root cause of `!` → `l`: not the picture (clean, ~40 px text; upscaling 2-3×, contrast stretch, binarization, extra padding and psm 7 changed nothing), but the recognition model: Debian's fast models misread it, `tessdata_best` fixes German, and Catalan/Galician misread it in both; Debian's fast English model reads it right as a second pass, the best English model missed 3 "Pipa!" (→ "Pipal") on its own.

| SRT | `!` before → after | Named misreads before → after | Suspects before → after |
|---|---|---|---|
| Westworld `.de` | 24 → 30 | Ohl 1, Hüal 4 → 0 | 2 → 0 |
| Kneecap `.de` | 52 → 53 | Gestehel 1, zul 1 → 0 | 6 → 6 (woll, Spitzel, heikel: real words missing from the list) |
| Kneecap `.de.forced` | 22 → 22 | zul 1 → 0 | 3 → 3 (same false positives) |
| Sirāt `.ca` | 0 → 26 | imbècill 1, Holal 2, Ajudal 1, Som-hil 2 → 0 | 21 → 0 |
| Sirāt `.gl` | 44 → 44 | Merdal 2 → 2 | 2 → 2: check fails now, PGS stays |
| Sirāt `.en.forced` | 120 → 120 | - | 0 → 0; 605 → 606 cues (no merge) |

### Italic I read as `/`, before → after (2026-12-04)
Eminence S01E01 restored from its backup and converted again with the `/` check.

| | before (SRT kept) | after |
|---|---|---|
| English "Dialogue": cues with `/` garbage | 14 cues, 15 words (first conversion; 13 lines after the `!` fix) | 12 cues, 13 words: check fails, **PGS stays**, SRT only as `track4.eng.rejected.srt` in the backup |
| English "Signs / Songs" | 0 | 0: passes, `.en.signs-songs.srt` |

Sirāt: Galician still fails (suspects 1.05 %, no special case in the code) and keeps its PGS.

## Library dry run (2026-12-04, after translated SRTs left out of the twins)
303 files, **749 tracks to OCR, 151 to drop**, est. 928 min, est. backup 12.22 GB disk space (SSD), 0 errors. Against the run below: 6 files changed, 6 tracks from drop to OCR, exactly the ones the translated SRTs had dropped: Aftersun, Starship Troopers, The Godfather Part II, United 93 (deu → `.de.srt`), Pearl (deu SDH → `.de.sdh.srt`), Westworld S01E02 (eng → `.en.srt`). List: beefy `~/.cache/claude-work/pgs/dry-run4.jsonl`.

| Translated SRT next to the OCR'd one | |
|---|---|
| Names | no clash: the OCR'd SRT gets the plain name (`.de.srt`, `.de.sdh.srt`, `.en.srt`), the translation keeps `.German (translated).de.srt`; the taken-name rule (title slug, `track<id>`) is not needed |
| Jellyfin | lists both as external subtitles of that language: the OCR'd one as plain German/English, the translation with the title `German (translated)` / `English (translated)` |
| Afterwards | Subtitle-Translate's existing rule (a human subtitle wins) deletes its translation in its next night run once Bazarr lists the OCR'd SRT; this feature deletes no SRT |

### Dry run after signs/songs as its own kind (2026-12-04)
303 files, **743 tracks to OCR, 157 to drop**, est. 923 min, est. backup 12.22 GB disk space (SSD), 0 errors. Against the run below: 25 files changed, 25 tracks from drop to OCR: Slime S03E01–E24 (the "Signs & Songs [USBD]" PGS was dropped against the full-dialogue ASS; its only signs text twin is flagged forced, the PGS not, so it is OCR'd to `.en.signs-songs.srt`) and Eminence S01E01 (the Dialogue PGS was dropped against our `.en.signs-songs.srt`; refused anyway as partly converted). List: beefy `~/.cache/claude-work/pgs/dry-run3.jsonl`.

### Dry run after the `/` check (2026-12-04)
303 files, 718 tracks to OCR, 182 to drop, est. 922 min (~15.4 h, ~5 nights at 22:15–01:45), est. backup 12.22 GB disk space (SSD); all on the SSD; 0 errors. Sirāt (glg) and Eminence S01E01 (Dialogue) are listed but refused as partly converted. Against the first dry run (302 / 724 / 175): +1 file Eminence; 6 tracks moved from OCR to drop because new `German (translated).de.srt` / `English (translated).en.srt` files (subtitle translation) now count as text twins (Aftersun, Pearl, Starship Troopers, The Godfather Part II, United 93: deu; Westworld S01E02: eng). List: beefy `~/.cache/claude-work/pgs/dry-run2.jsonl`.

## Bazarr search for failed tracks (✅ built 2026-12-04)

### Goal
A PGS track that fails the check keeps its PGS today. If its language is outside the title's Bazarr profile, Bazarr searches that language once; a found subtitle is a text twin, so the next run drops that PGS.

### How it works
- In the run, after a track fails the check: language in the title's profile (en, de, original) → nothing (Bazarr searches those itself since `ignore_pgs_subs`); else one search per track, never repeated (`state.json`: path, size, mtime, track, date).
- Language not enabled in Bazarr → enable it, the others kept (`POST /api/system/settings`, `languages-enabled` = all enabled + the new one), and add it to `/srv/appdata/pgs-subtitles/bazarr-languages.txt`.
- Search: `PATCH /api/movies/subtitles` (`radarrid`) or `/api/episodes/subtitles` (`seriesid`, `episodeid`) with `language` (2 letters), `forced` and `hi` from the track's flags. Bazarr runs it as a job; a found subtitle is synced and checked like every download.
- `language-policy.sh` keeps every language in `bazarr-languages.txt` enabled (today it disables everything outside en, de and `languages.tsv`).
- A downloaded subtitle is a twin: the next run drops that PGS (backup `.sup` stays, `restore` brings it back). Not yet for partly converted or unchanged files, see Open questions.

### Done-list
1. ✅ (2026-12-04, 8 tests) Tests first: failed track outside the profile → one call with language, forced, hi; inside the profile → no call; searched before → no call; disabled language → enabled, the others unchanged.
2. ✅ (2026-12-04: enabled before = after = 24, the 23 + gl; profiles identical) `language-policy.sh`: run it; the enabled languages = the 23 + `bazarr-languages.txt` (gl), profiles unchanged (diff of `GET /api/system/languages` and the profiles before/after).
3. ✅ (2026-12-04) Live: one failed track outside the profile goes through the real run (Sirāt Galician: the search job shows in Bazarr's jobs, `state.json` records it, a second run does not search again).
4. ✅ (2026-12-04; roadmap: owner) `Docker/CUSTOMIZATIONS.md` (Bazarr enabled languages kept by script) + post-update check, README, roadmap.

### Untouched
- Bazarr's profiles and its other settings, the 23 enabled languages, Subtitle-Translate.

### Built (2026-12-04)
| | |
|---|---|
| Where | `handle()` after the remux (or "nothing removed"): `search_failed()` → `bazarr_search()` per track with op `keep`; errors land in the run's JSON (`bazarr`), the conversion stands |
| Title | Bazarr `/api/movies` (film) or `/api/series` + `/api/episodes` (episode) matched by path (`/srv/video` = `/data`); profile languages from `/api/system/languages/profiles` (no profile: en, de) |
| Skipped | no 2-letter code or not a Bazarr language; language in the profile; same path, size, mtime and track searched before |
| Enable | not enabled → `POST /api/system/settings` `languages-enabled` = enabled + new; the code is added to `bazarr-languages.txt` (0644) whenever it is not listed yet, also when it was already enabled |
| State | `state.json` key `bazarr-searches`: path, size, mtime_ns, track, lang, date; read-modify-write (`update_state()`), the library run writes its entries the same way |
| `language-policy.sh` | enabled = en, de, `languages.tsv`, `bazarr-languages.txt` (deduplicated, printed) |
| Check | `md.bazarr-pgs-languages` → `kept: gl; missing: none` |
| Tests | 100 (8 new: `BazarrSearch` 7, `State` 1) |

Live 2026-12-04, Sirāt: run 1 OCR'd the Galician track (fails as before, "Merdal" ×2), searched (`Searching GL for Sirāt`, completed, nothing found), `state.json` recorded track 11; run 2 `skipped: searched before`, no new job. The mkv and its folder unchanged; the backup folder got `track11.glg.rejected.srt` (the track's id after the first conversion, was 15).

### Test 2026-12-04
- `PATCH /api/movies/subtitles` works: Sirāt Spanish (in its profile) found and downloaded `.es.hi.srt` (opensubtitlescom, 90.56 %), synced.
- Galician disabled: job "Searching GL for Sirāt" ended in 0.5 s. Enabled (24 languages, before-list in `~/.cache/claude-work/bazarr-gl/enabled-before.txt`): ended in ~1 s, nothing found. The code path has no profile filter (`movie_download_specific_subtitles` → `generate_subtitles` with the given language); SubDL lists Galician. Most likely no provider has Galician for Sirāt (not provable without Bazarr's debug log).

## Untouched
- Audio and video data, text subtitles already in the file, Bazarr's language profiles, Nosferatu.

## Decisions
- 2026-12-04 (owner): a failed track outside the profile gets one Bazarr search; its language is enabled in Bazarr if needed; a downloaded subtitle drops the PGS; an OCR'd SRT replaces our translation (Subtitle-Translate's "human wins" rule stays).
- 2026-12-04 (owner): the files-waiting count leaves out what the run never converts: `refused()` (partly converted, not mkv, Nosferatu; opens only files with a backup) and failed-check files unchanged since (`state.json`). Live: 303 → 301 (Sirāt, Eminence S01E01 partly converted).
- 2026-12-04 (owner): fastpi wakes beefy at 22:10 for the run every night, but only when PGS files wait (`scripts/waiting-files.py`: SSD files with PGS not handled since they changed); unknown or stale (26 h) count wakes (fail open). After a 22:05 downloads wake it does nothing. Installed off, armed with this timer.
- 2026-12-03 (owner): "checked" = the automatic check (OCR confidence, line count vs. picture events, timing coverage, no garbage characters); a failed check keeps the PGS.
- 2026-12-03 (owner): languages outside the Bazarr profile are OCR'd too, so no PGS is left.
- 2026-12-03 (owner): Bazarr `ignore_pgs_subs: true` now, as step 0.
- 2026-12-03 (owner): the old picture tracks are kept forever as backup (est. 15-20 GB disk space for all 977).
- 2026-12-03 (owner): OCR each PGS track to SRT once, then remux the mkv without the PGS tracks, backup of the old tracks until the SRT is checked; runs like original-audio.

- 2026-12-04 (build): thresholds of the check as in "Built"; VobSub tracks stay (no decoder); HDD files are left out of the library run; restore removes the SRTs it wrote.
- 2026-12-04 (coordinator, verifier findings): conservative twin rule (language, forced, SDH, variant); `!` fixed through the OCR (best models + fast English second pass), no text heuristic; the check counts suspects; one cue per picture event.
- 2026-12-04 (owner): italic I read as `/`: the check counts a lone `/` and a `/` at a word start as garbage; a track failing it keeps its PGS (limit 1 % of the picture events, like the suspects: build choice).
- 2026-12-04 (owner): Sirāt's Galician track keeps its PGS (failed check), no special case.
- 2026-12-04 (coordinator): signs/songs is its own kind in the twin rule (like forced, SDH, variant), and a signs/songs SRT is always named `.signs-songs`.
- 2026-12-04 (owner): machine-translated SRTs (Subtitle-Translate's `… (translated).<lang>[.hi].srt`) are no text twins: the PGS of that language is OCR'd.
- 2026-12-04 (owner): the `/` limit stays at 1 % of the picture events.
- 2026-12-04 (owner): slot 22:15–01:45 nightly, with a fastpi wake at 22:10; the owner arms the timer after his look at the test files.

## Open questions
- A subtitle Bazarr finds for a failed track does not drop that PGS on its own yet: a partly converted file (another track removed before, e.g. Sirāt) is refused until restored, and a "nothing removed" file is read again only when the mkv changes (`state.json`), not when a new SRT appears. Restore + convert again by hand, or build a re-check?
- ✋ Owner arms the library timer (`sudo systemctl enable --now pgs-subtitles.timer`) after his look, together with fastpi's `sudo systemctl enable --now beefy-pgs-wake.timer` (22:10, built 2026-12-04, installed and off).
- HDD files: none today; later only while the HDD spins (like chapters)?
