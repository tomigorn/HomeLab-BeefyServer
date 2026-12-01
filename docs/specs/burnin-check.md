# Burnt-in check: logos, hardcoded subtitles, rejects that replace library files

Westworld S01 (CSWEB, Bilibili logo + burnt-in Chinese subs, grabbed 2026-10-30) stayed in the library after the CSWEB reject (2026-11-03): no check sees burnt-in content, and a new reject never re-searches existing files. Replaced by hand 2026-11-29.

| Part | What |
|---|---|
| Frame check | `scripts/burnin-check.py`: frames sampled with the Jellyfin image's ffmpeg (throw-away container, Jellyfin's uid, no network, read-only); a static corner logo (edges that stay in place across the film) and burnt-in subtitles (outlined text lines at one height in the lower part, not on intertitle cards) |
| New downloads | the clamav-queue "checked" line in `quality-results.jsonl` (like quality-block): hit still in the queue → removed with blocklist, searched again; hit already imported → file kept, its recorded quality set to `Unknown`, release blocklisted, searched again, so any clean release replaces it (also a lower resolution: quality ranks first). No replacement grabbed after 24 h → one short Telegram (file kept); the rest in the log and `burnin-check.py status` (digest line: open, below) |
| New reject | `scripts/reject-replace.py`: library files matching an own reject format (`Bad Group: …`, `Hardcoded subs`) get the same treatment once, the first night after the format reaches Radarr/Sonarr (after the 04:15 Recyclarr sync) |
| Names | own custom format `Hardcoded subs` (`HC`, `KORSUB`, `hardsub`, `hardcoded`) in Radarr and Sonarr, rejected like a bad group |
| Mark by hand | `burnin-check.py mark <title\|file> [--dry-run]` (no root): one library film (`Title (Year)`), episode (`Show S01E02`) or file (path in the app or on the host, or the file name) gets what an imported download hit gets: quality `Unknown` (`set_unknown`), the import's grab blocklisted, searched again; file kept. No match, several matches (listed) or the test film: refused, exit 1, nothing changed. `--dry-run` names the file and changes nothing. Written to `burnin-check.json` as `marked by hand`, so the 24 h follow-up (Telegram when no clean release comes) applies |
| Library | `burnin-check.py library run`: report only (no blocklist, no search, no delete), one file at a time, nice/idle I/O, pauses 03:50-04:50 and during playback, resumable |

## Done-list
1. Annie Hall (2160p .m2ts, burnt-in Dutch subs) and Westworld S01 CSWEB (logo) are hits; Nosferatu (intertitles), Buddy and Black Clover S02E08 are clean; false-positive rate measured on a library sample and documented.
2. Post-download path tested with fakes and a dry run (`--dry-run`), never on a real library title.
3. `Hardcoded subs` synced to Radarr and Sonarr, rejected in every profile (offline test + live `/parse`).
4. `reject-replace.py` lists matches (dry run on the live library).
5. One-off library run started, report only; job name and expected end reported.
6. Tests, README, CUSTOMIZATIONS, night schedule updated.
7. `mark` (2026-12-01): tests for film by title, file path, episode, no match, several matches, test film, `--dry-run`; dry run on both titles named the right files; real run: Nouvelle Vague (2025) and The Magicians S05E12 at `Unknown` in Radarr/Sonarr, grabs blocklisted, searches started; Westworld S02E05 and Rick and Morty untouched.

## Open
- Digest line for hits that are being replaced: needs the queue-watchdog digest to read `burnin-check.json` (or an events folder) and a `dg.name` line on fastpi (alert routing files, not changed here).
- A hit after an upgrade keeps the new burnt-in file (quality Unknown) instead of putting the previous clean file back from the recycle bin; the search usually finds the previous release again.

## Decisions (owner, 2026-11-30 backlog)
- HDR detection from the file: not needed.
- A hit with no other release: kept and reported.
- Never delete media; blocklist and search only for new downloads (post-download hook) and new rejects; the library run is report only.
- Thresholds are engineering: picked, measured, documented.
- `BILI` (Bilibili web) and other Chinese web tags get no name rule: Black Clover S02E08 BILI was clean; the frame check is the detector.
- 2026-12-01 owner: library hits are marked Unknown per title the owner confirms: Nouvelle Vague (2025) and The Magicians S05E12 yes; Westworld S02E05 and Rick and Morty no. The question about a hit right after an upgrade is still open.
- 2026-12-01 owner (D13): a `mark` subcommand does it, no hand-made API calls; the two confirmed library hits were marked with it (Westworld S02E05 and Rick and Morty not).
