# Floppy Discover: fresh per user, covers filled in

Status: 📋 spec for the owner's OK (2026-12-16), not built.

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
1. Tests first: change detection per user and media type, the command call, cover lookup and storage, off-switch when Floppy covers books itself.
2. Real check: a canary user finishes a book in Floppy → within 15 min its Discover book rows are rebuilt and show covers (screenshot), other users untouched.
3. Post-update check, CUSTOMIZATIONS row, Floppy README section.

## Decisions
- 2026-12-16 owner, all ⭐: wait for Floppy for its own book artwork, but our job recalculates per user on change (Floppy's own command) and fills in missing covers; unchanged users keep Floppy's 1-hour cache.
