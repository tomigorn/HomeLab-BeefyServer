# Delete download (manual interaction page)

Status: 🔨 built, tested and documented 2026-12-01; live check (done-list 6) waits for a natural "not an upgrade" download. Extends the manual interaction page (`docs/working/specs/2026-11-15-manual-interaction-page.md`): `Docker/Seerr/download-now/manual.py`, `Docker/Seerr/indexer-bar/www/manual.js`.

## Why
- 2026-11-29 to 12-01 beefy never slept: 61 Sonarr queue items could not import, Sonarr re-read their 47 GB (disk space) once a minute → idle watcher `BUSY (disk)`.
- Most were "not an upgrade": the library already had an equal or better file. The only button was "Wrong release — block it and search again", which searches again for something nobody needs (and on "matched by ID" items it re-grabbed the same release from another indexer: Back Street Girls, 2026-12-01).

## What
| | |
|---|---|
| Button | "Delete download" (DE "Download löschen") on an "import" problem |
| Shown when | every queue record of the download (same `downloadId`) has reason `not-upgrade` and its episode/film already has a library file |
| Mixed pack | not shown; the page says: import the good files first, then delete |
| Who | every user (the library file is never touched) |
| Does | `DELETE /queue/bulk?removeFromClient=true&blocklist=true&skipRedownload=true` with all queue ids of the download |
| Confirm | two taps, like block ("Tap again to delete") |
| Hint | "The library already has this in equal or better quality. Removes the download and its files, keeps the library file, no new search." |
| Record | action `delete-download`, resolves the problem (history "download deleted") |
| Auto | none: never deleted without a tap |
| Listed | also `importPending` downloads held back only as "not an upgrade" (the arrs keep those pending for good) |
| Block | hidden on a deletable download |

## Queue watchdog
- A download stuck only on "not an upgrade" skips the 30-min blocked Telegram (`QW_BLOCKED_MIN`) and alerts once after 24 h (one per app, as today), text names the title and the "Delete download" button with a link to the page.

## Not in scope
- Black Clover / Rings of Power style single "not an upgrade" items are covered by this button; "no files eligible" leftovers (Yellowjackets S03 pack, 2026-12-01) are not.

## Matched by ID
- An "import" problem whose reason is `id-match` shows Import first and no Block button (blocking re-grabbed the same release from another indexer: Back Street Girls 2026-12-01).

## Done-list
1. ✅ Backend tests (manual.py): button offered only for all-not-upgrade + library file; not for mixed packs, not when a file is missing; action calls the bulk delete with exactly those flags and all ids of the download; record and resolve.
2. ✅ JS tests (manual.js, jsdom): button, two-tap confirm, hint, EN/DE text, mixed-pack note.
3. ✅ Watchdog test: not-upgrade only: no Telegram at 30 min, one at 24 h; other blocked reasons unchanged (30 min).
4. ✅ Backend + JS tests: `id-match` import problem offers Import, no Block.
5. ✅ Docs: Seerr README section, `Docker/CUSTOMIZATIONS.md` row, post-update check; friends' wiki: What's new + detail page.
6. Deployed (`seerr-download-now` restarted: code is bind-mounted, not during 03:55–04:45), live check on a real "not an upgrade" download through `requests.holy-grail.ch`: verifier screenshots of the page (button, confirm, after), queue and client copy gone, library file still there.

## Decisions (owner, 2026-12-01)
- New action "Delete download" for imports rejected only as "not an upgrade", instead of block + search.
- Everyone may press it (library file never touched).
- Removes from client + blocklists, no new search: `removeFromClient=true&blocklist=true&skipRedownload=true`.
- Shown only when every file of the download is "not an upgrade"; mixed packs: import the good files first.
- No auto-delete. The queue watchdog alerts on a download stuck "not an upgrade" > 24 h.
- Watchdog: not-upgrade-only downloads skip the 30-min Telegram, one alert after 24 h with a link to the button (owner 2026-12-01).
- `id-match` problems: Import first, Block hidden (owner 2026-12-01).
- importPending not-upgrade downloads are listed, Block hidden on a deletable download, live check waits for a natural case, DE texts and Check files primary on `id-match` as built (owner 2026-12-01).
