# Auto-fix workflow for stuck downloads

Status: 🔨 built 2026-12-18 (done-list 1–4 ✅); one owner question open (superseded downloads). Owner 2026-12-18: "fix the manual import downloads. figure out why they are broken and what could have fixed those. improve our auto download, auto fix workflow"; earlier: "fix any bugs, no need to ask, do all as best practice or as you recommend".

## Why (2026-12-18 inventory: 15 items, all fixed by hand the same night, 0 left)
| Class | Items | Root cause | Fixed by hand |
|---|---|---|---|
| Superseded "not an upgrade" | 12: Radarr Clayface, Camp Miasma (CYBER iTA-ENG torrents, 101–240 h); Sonarr Psycho-Pass S01E01, E07, E13–E21 | a later grab of the same title imported first: slow torrent overtaken by a usenet upgrade; Psycho-Pass replacements grabbed 2026-12-15 17:01 for downloads reported failed at 14:36 that came back through the 12-15/16 re-grab storm and imported 12-17 | Delete download (`removeFromClient&blocklist&skipRedownload`), library file kept |
| Sample hides the reason | same 10 Psycho-Pass ANiHLS items | the `…-sample.mkv` group ("Sample") came first: the manual page showed no Delete download, the watchdog alerted after 30 min instead of 24 h | code fix (below) |
| Misread anime pack, matched by ID | 1: `[CBM] Psycho-Pass 1-22 Complete` | Sonarr parses "Psycho-Pass 1" + absolute episode 22 (`/parse`): a 22-episode pack grabbed for E22 only; watchdog refused (title "Psycho-Pass 1") | E22 imported by hand (name "Perfect World" = E22, 22.9 min vs 25 min listed, eng + jpn audio), pack removed + blocklisted |
| Orphan without a title | 1: `RingThing-compare-The.Ring.Thing…` (SABnzbd `movies`, since 2026-11-18) | test leftover in a production category, folder already gone, "Movie title mismatch" | client entry removed, no blocklist |

## What (states → automatic action → when the owner is asked)
| Queue state | Automatic action | Owner asked |
|---|---|---|
| fake (exe, encrypted) | removed + blocklisted + search (as before) | only when the removal fails |
| matched by ID, wrong year | removed + blocklisted + search (as before) | only when the removal fails |
| matched by ID, everything agrees | ManualImport (as before) | refused: Telegram line names the reason |
| partial season pack | import + search missing (as before) | refused: Telegram line names the reason |
| no title, folder gone (pool mounted) | **new** client entry removed, no blocklist, no search; digest `orphan_removed` | never |
| not an upgrade, library has it, a later download imported after this grab | **new** Delete download (same flags as the page), digest `superseded_removed`; **only with `QW_DELETE_SUPERSEDED=1`** (off: owner 2026-12-01 "no auto-delete") | off: Telegram after 24 h, page button |
| not an upgrade + a sample file beside it | **fixed** counted as not an upgrade (watchdog 24 h, page button) | Telegram after 24 h |
| anything else blocked | none | Telegram after 30 min: up to 10 titles per app, each with a one-line reason |

## Not automated
- Misread absolute-range packs (1 case): the import needs a person (season 0, title "… 1", other files rejected as unexpected); the Telegram line shows the refusal reason.
- Test downloads: use a category no arr watches (RingThing-compare sat a month in `movies`).

## Done-list
1. ✅ Tests first: watchdog 203 (sample beside, orphans 6, superseded 7, reasons 1, grouping updated), manual page 244 (sample beside, real sample kept).
2. ✅ Live: inventory 15 → 0; watchdog `--dry-run` clean; real history shape checked (import events carry `downloadId`, Sonarr `/history?episodeId=` works).
3. ✅ Post-update checks `md.superseded-history`, `seerr.manual-sample`; `seerr-download-now` restarted.
4. ✅ Docs: Movie-Downloads README "Queue watchdog", Seerr README "Not an upgrade", CUSTOMIZATIONS.
5. Owner answers the question below; on yes: `Environment=QW_DELETE_SUPERSEDED=1` in `systemd/queue-watchdog.service`, install, first digest line checked.

## Open question
- Superseded downloads: delete them automatically? The 2026-12-01 decision says no auto-delete; 12 of today's 15 items were this case, each proven by the title's history (another download imported after this one was grabbed), the library file is never touched. ⭐ yes, turn on `QW_DELETE_SUPERSEDED=1` (fewer Telegrams, no tap, disk space (SSD) freed at once) · no, keep the 24 h Telegram + Delete download on the page.

## Decisions
- 2026-12-01 owner: Delete download on the page, no auto-delete, watchdog alert after 24 h (spec `delete-download.md`).
- 2026-12-17 owner: ID-match title also without its subtitle; numbering guard unchanged.
- 2026-12-18 (owner's "as recommended"): sample files never decide a download's reason; orphans with no title and no folder are removed without blocklist; blocked Telegram lists reasons; superseded auto-delete built but off until the owner answers.
