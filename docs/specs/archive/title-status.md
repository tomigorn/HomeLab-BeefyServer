# Title status in Seerr

Status of a requested or downloaded title on every poster, on hover and on the title page (owner, reminders 2026-11-30). Details: Seerr README "Title status".

## What it does
- Poster, always, every device: band at the bottom: `✓ In library`, `◐ 3 of 10` (series), `📅 Out 1 Feb`, `🌙 Tonight`, `⬇ On its way`, `⏳ Waiting for OK`, `🔍 Searching…`. Not requested: nothing. Top tags stay.
- Hover: full-width bar where Request would be: downloaded → `✓ In library` + green **▶ Play on Jellyfin**; requested → status bar (`📅 Waiting for release · 1 Feb`, `🔍 Searching…`).
- Title page: downloaded → `✓ In library` marker + Seerr's Play button in green; requested → status button next to Trailer (`🔍 Searching… · requested 12 Nov`, hint with every request).
- Play: laptop → Jellyfin web; phone / tablet → Moonfin app (`moonfin://item`).
- Requests by others show for everyone. EN/DE.

## Done-list
- ✅ JS tests `tests/js/title-status.test.mjs` (16), `inject.test.mjs`
- ✅ Live, canary, 1280 and 390 px: You Can See Everything (in library), Breeder (nothing), Godzilla Minus Zero (requested, unreleased), Buddy (title page, in library), Money Heist (series)
- ✅ Post-update check `seerr.title-status`, `seerr.proxy-inject`
- ✋ Moonfin link on a real phone

## Decisions
- 2026-11-30 owner: series in progress shows "3 of 10" (episodes in the library); requests by others show for everyone; Play opens Jellyfin web on a laptop, Moonfin elsewhere; the status shows on every poster, not only on hover.
- 2026-11-30 batch: option ⭐ A (dark band like Jellyfin's "Not downloaded yet" band) built; B (pill) and C (solid band + banner) on Claude-Mockups `seerr-title-status`, owner may switch.
- 2026-11-30 batch: Seerr's own Play split button is restyled green, not replaced (keeps its menu with Trailer / 4K).
- 2026-12-01 owner: keep option A (dark band); B and C not wanted.
