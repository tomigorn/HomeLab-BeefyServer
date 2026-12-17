# Floppy Discover: fresh per user, covers filled in

Status: 🔨 owner OK 2026-12-16, built 2026-12-17 (see Build).

## Why
Floppy's Discover (upstream, "under construction") recalculates only when its own 1-hour row cache expires, not when a user finishes something; and it fetches covers only for films, series, anime, board games and music (`app/discover/artwork.py`), so book rows show grey placeholders.

## What
| | Rule |
|---|---|
| Trigger | a job on beefy every 15 min while beefy is awake (like `floppy-abs-push`): which users finished or rated something (film, episode, book, game, …) since the last run, read from Floppy's own data |
| Recalculate | for each such user and media type: Floppy's own `manage_discover_cache --user-id <id> --media-type <type>` (clear + rebuild); nothing patched in Floppy |
| Covers | Discover entries still without a picture (books first; comics and podcasts if the same) get a cover looked up at Open Library or Hardcover (both already in the page's `img-src`) and stored in Floppy's own cover cache, so the page shows it |
| Unchanged users | Floppy's own 1-hour cache stays; no extra nightly rebuild |
| Floppy fixes it upstream | our cover step is switched off (a check tells when Floppy's `artwork.py` starts handling books) |
| Update safety | the job uses Floppy internals (like the ABS push): a post-update check fails when the parts it uses change, the job then does nothing instead of breaking |

## Done-list
1. ✅ Tests first: change detection per user and media type, the command call, cover lookup and storage, off-switch when Floppy covers books itself.
2. ◐ Real check: a canary user finishes a book in Floppy → within 15 min its Discover book rows are rebuilt and show covers (screenshot), other users untouched.
3. ✅ Post-update check, CUSTOMIZATIONS row, Floppy README section.

## Decisions
- 2026-12-16 owner, all ⭐: wait for Floppy for its own book artwork, but our job recalculates per user on change (Floppy's own command) and fills in missing covers; unchanged users keep Floppy's 1-hour cache.

## Build (2026-12-17)
- `Docker/Floppy/scripts/discover-refresh.py` (host, root, `floppy-discover-refresh.timer` every 15 min) + `discover-refresh-apply.py` (runs inside Floppy via `manage.py shell`), root-owned copy in `/usr/local/lib/floppy-discover-refresh/`. Python like the ABS push, because it calls Floppy's own Python code. 29 tests (`test_discover_refresh.py`), written first.
- Change = fingerprint per user and media type (entries, completed, rated, newest end date, newest rating) from Floppy's own tables; first sight of a user is a baseline, at most 6 rebuilds per run. Rebuild = Floppy's `manage_discover_cache` + `refresh_tab_cache`, so the page shows it at once. Floppy already invalidates on its own saves (signals); this adds imports and the cover step.
- Covers: every run, for every user, all Discover entries (items and reserve, row cache and tab cache, all rows and media types, no special row) without a picture: Floppy's metadata lookup, then Open Library (edition, work, ISBN), then Amazon (see Later). Hardcover only through Floppy and only with an instance token (none set). Found URLs are on approved hosts, so Floppy's image cache and the CSP serve them. Off-switch: Open Library step skipped when Floppy's own `artwork.py` hydrates books.
- Verified 2026-12-17: canary (3 images blanked each in movie, boardgame, book rows of one user) refilled from the real providers; a rating set by queryset update on one entry of one user rebuilt only that user's movie rows (log `refresh user=<name> types=movie rebuilt`), the other user untouched; set back, rebuilt again. Rendered Discover pages of both real users: movie 0 placeholders, tv 1, book 9.
- Finding: the placeholders left are pre-release titles (Open Library editions dated 2027 with no cover, TMDB series without a poster yet); no source has a picture, so nothing can be fetched. The lookup result is remembered 24 h (first lookup of 33 items takes ~3 min, later runs seconds).

## Later
- 2026-12-17: junk now stays out of Floppy's own rebuilds (Floppy's "Not interested" list), see [spec](floppy-coming-soon-covers.md) "Junk stays out".
- 2026-12-17: covers from Amazon by ISBN-10 and Open Library downloads, junk hidden in Coming soon → [spec](floppy-coming-soon-covers.md). The open question about entries with no picture anywhere is answered there: real books keep the placeholder, retried daily.
