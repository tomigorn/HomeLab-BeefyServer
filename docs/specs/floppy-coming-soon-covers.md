# Floppy "Coming soon": covers for every entry

Status: 🔨 owner OK 2026-12-17 "as recommended" (all ⭐), built and live 2026-12-17; waits for the owner's hand test. Amazon covers need a Google Books key since 2026-12-17 (Decisions): without the key file there are none.

## Goal
Floppy's Discover "coming soon" rows show a real cover wherever one exists anywhere, and the entries that are junk are handled on purpose. Today 32 of 60 book entries and 2 of 19 TV entries have the grey placeholder.

## Measured 2026-12-17 (34 entries, read-only, ≤ 1 request per 1.5 s per site, generic User-Agent)
Books (32), the entries are Open Library editions, all dated 2027 (the placeholder date is 2027-01-01):

| Source | Covers | Notes |
|---|---|---|
| Open Library by ISBN (today's step) | 1 | `covers.openlibrary.org/b/isbn/<isbn13>-L.jpg` |
| Amazon image by ISBN-10 | 12 | `images-na.ssl-images-amazon.com/images/P/<isbn10>.01.LZZZZZZZ.jpg`: public, no login, real jpg (24-36 KB); a 43-byte 1x1 gif means none. Needs an ISBN-10, so the 4 ISBN-13s starting 979 can't be asked. Not an API, not documented by Amazon |
| Google Books API | not measurable | keyless quota is 0 per day ("Queries per day … limit 0", HTTP 429 on every call); needs a free API key |
| Orell Füssli | 0, not allowed | every URL incl. `robots.txt` and the terms page answers 403 with a Cloudflare "security check"; no API found. Fetching it means defeating bot protection: not done, not proposed |
| Any of the above | 13 of 32 | 12 Amazon + 1 Open Library, no overlap; 19 stay without |

TV (2):

| Source | Covers | Notes |
|---|---|---|
| TMDB (what Floppy uses) | 0 of 2 | `Ashfall` and `Shinbi House`: 0 posters, 0 backdrops, 0 logos in any language (images endpoint); the series exist, dated 2027-01-29 and 2027-01-13 |
| TVDB, Trakt | not measured | Floppy has no key for either (`TVDB_API_KEY`, `TRAKT_API` empty); both need a registered key |

The 19 books without a cover:
| Kind | Count | Entries |
|---|---|---|
| No ISBN anywhere (Open Library edition has only a title and a publisher string) | 4 | "why does youtube keep pausing" (publisher "standsapp"), "The Justice of One", "Préposé", "Pro Claim" |
| Old reprints with the placeholder date | 2 | Springer, ISBN 3-540-… ("Die Krankheiten der Nägel", "Morphologie … Spirochaeta pallida"): not upcoming books |
| Real ISBN and publisher, just no cover yet | 13 | e.g. Orbit, Headline, Hodder, Gallery, Harper, Pegasus (4 of them 979-ISBNs) |
So **junk = 6 of 32** books (4 no ISBN + 2 old reprints), none of them has a cover at any source. 3 more have an ISBN but a blank, "Unknown" or self-published publisher ("TimeLess", "Cemetery of Stars", "Entrepreneurship Glossary"); they stay (2 of them have a cover).

## What
| | Rule |
|---|---|
| Source order (books) | Floppy's own lookup (as now) → Open Library by edition, work, ISBN (as now) → **Amazon by ISBN-10 only when Google Books confirms it** (owner 2026-12-17: title matches and Google's own cover looks like Amazon's; else Google's own image or none). No key file: no Amazon, no Google |
| Where it plugs in | the cover step of `discover-refresh.py` (built 2026-12-16, [spec](floppy-discover-refresh.md)); same 24 h memory of lookups, slow (1.5 s between requests), only entries still without a picture, so ~20 requests per day |
| Showing | entries with a cover or with an ISBN and a publisher stay, placeholder if no cover; junk: see open question 1 |
| TV | nothing to fetch today (no source has a poster); the entries refill themselves when TMDB gets one, the existing sweep does that |
| Not done | scraping Orell Füssli or Amazon pages, anything that gets around a bot check |

## Done-list
1. ✅ Tests first (in `test_discover_refresh.py`, 65 tests): ISBN-13 → ISBN-10 incl. check digit and 979 skipped, Amazon "1x1 gif = none", source order, request spacing, junk rule, no new host in Floppy's config.
2. ✅ Count before/after (Floppy's `DiscoverRowCache` + tab cache, row `coming_soon`, per user, both users alike): books 32 without picture → 13 (60 entries → 54 after 6 junk hidden); visible 12: 9 → 1; TV 2 → 2 (no source has a poster).
3. ✅ Canary: one cover blanked and its lookup forgotten refilled from Amazon, log `sweep user=… covers book:1/14 … sources amazon=1`.
4. ◐ Pages: the real rows render and every `/covers/…` picture answers 200 as an image through Floppy's own web layer (Django client as the user); no screenshot in a real browser yet (verifier step left out), owner hand test open.
5. ✅ README section, CUSTOMIZATIONS row, post-update check (selftest now also needs `local_covers.store_bytes` and `safe_fetch.safe_fetch`), roadmap, wiki What's new.

## Build (2026-12-17)
- Extends `Docker/Floppy/scripts/discover-refresh.py` + `discover-refresh-apply.py` ([spec](floppy-discover-refresh.md)), no new job.
- Order for a book edition without a picture: Floppy lookup → Open Library (edition, work, ISBN; downloaded by the job when Floppy's cache can't serve the redirect) → Amazon by ISBN-10. Downloads: Floppy's `safe_fetch`, 1.5 s per host, JPEG 1 KB to 2 MB, stored with `local_covers.store_bytes` → `/covers/<hash>.jpg`.
- Junk = edition without any ISBN, or publish date a January 1 (the 2 Springer reprints); hidden only in `coming_soon` and only while no cover is found; verdict remembered 24 h next to the miss.
- Real result: 12 covers from Amazon, 1 from Open Library by ISBN (a redirect Floppy's cache can't follow, so downloaded), 6 junk hidden, 13 real books keep the placeholder (4 of them 979-ISBNs: no ISBN-10).

## Junk stays out (2026-12-17 fix)
- Bug: the junk was only cut out of the cached rows, so Floppy's hourly rebuild (or a page load after a cache miss) put it back for up to 15 min until the next run.
- Fix at the source: Floppy filters its own per-user "Not interested" list (`DiscoverFeedback`, the dismiss button) in `_prepare_row_from_candidates` before it writes a row, in every tab incl. "all". The job puts every junk entry it hides there (`source_context=discover-refresh`, `row_key=coming_soon`), with Floppy's own minimal `Item`; a user's own dismissal is never overwritten. Rebuilds then never contain it.
- Released again (the job deletes only its own rows) when a cover turns up or Open Library now has an ISBN and a real date; checked daily with the same 24 h lookup memory; an unreadable edition or failing lookup keeps it hidden.
- Not possible earlier than the first sight: a junk entry that appears for the first time is visible until the next run (15 min), as before.
- Side effect, accepted: "Not interested" also feeds the user's taste profile (genres of the hidden item; junk has none) and a profile recompute once.
- Real check 2026-12-17: before, a forced rebuild (`manage_discover_cache --user-id 4 --media-type book`) took the Coming-soon row from 54 back to 60 (the 6 junk back); after the job ran, forced rebuilds for both users: 60 entries, 0 junk, row refilled by real books. Supported hooks looked at and not used: no provider setting or filter list for Discover, no signal after the row cache write; a trigger on the cache write would still leave a window.

## Untouched
Floppy's code and its artwork for films, series, anime, games; the refresh and rebuild logic of the 15-minute job; entries that already have a cover; the Floppy CSP and approved host list; fastpi's edge.

## Decisions
- 2026-12-17 owner: show the "coming soon" entries without a cover too, "but i think we should be able to fetch all, from amazon for instance or orellfüssli."
  Finding: Amazon yes (12 of 32), Orell Füssli no (blocked by Cloudflare), "all" is not possible: 19 books and both series have no cover at any reachable source.
- 2026-12-17 owner OK "as recommended" = all ⭐:
  1. Junk (6 of 32: 4 without ISBN, 2 old reprints dated January 1): hidden in coming-soon rows, only while no cover is found; real books stay, with a placeholder if there is no cover.
  2. Amazon (ISBN-10 image URL, after Open Library by ISBN): our job downloads the picture into Floppy's own cover store (`/covers/<hash>.jpg`, same origin); no new host in Floppy's CSP or approved list, no Floppy change.
  3. Google Books: skipped. 4. Orell Füssli: dropped.
  5. The 13 real books and 2 series with no cover anywhere: placeholder, the sweep retries daily (misses are remembered 24 h).
- 2026-12-17 owner (⭐ a) after the research (Amazon's ISBN-10 image sometimes shows another product: "The Uncanny X-Men: The Dark Phoenix Saga" showed "The Art of the Uncanny X-Men", "The Sixth Faction #2" showed "The Last Testimony"; Floppy's ISBNs are right): get a free Google Books API key (the owner creates it); an Amazon cover is used only when Google Books confirms it.
  Built: key in `Docker/Floppy/secrets/google_books_api_key` (0600, gitignored; no file = no Amazon covers, Open Library by ISBN stays). Google `volumes?q=isbn:` must return a volume with a matching title (normalised: case, accents, punctuation, articles; a subtitle or volume number after at least half of the words is fine, another volume or book is not) and its own cover; Amazon's picture is used only when an 8x8 difference hash of it is within 10 of 64 bits of Google's thumbnail (same cover 0-3, other books 24+ on the fixtures), else Google's own image (zoom 2 when it shows the same cover) or none. A volume without a thumbnail cannot confirm Amazon.
  Finding: for Dark Phoenix Google's own thumbnail is the same wrong picture as Amazon's (distance 0), so only the title check catches it; for Sixth Faction the picture check catches it (distance 29). Both are tests with the real pictures (`scripts/fixtures/`); the Google API answer for Dark Phoenix in the test is constructed from that finding, not recorded (no key yet).
  Stored Amazon covers are audited once per 30 days (pixel match with Amazon's image, then the same confirmation) and reset when unconfirmed.
  Result 2026-12-17 without key: 13 stored covers removed per user (12 Amazon + 1 Open Library picture identical to Amazon's), coming soon 54 entries, 25 without cover, 1 local cover left (Open Library by ISBN). The 13: the Emiya Family 7, TimeLess, The Pocket Shells, Unauthorized Bread, The Vault of Heaven, The Amazonian Odyssey, On Gramsci and Bourdieu, The Uncanny X-Men: The Dark Phoenix Saga, Steel Rain, The world is full of beautiful quiet things, Just One More Chapter, The Sixth Faction #2, Switch Words. With the key the confirmed ones come back, Google's own image for the wrong ones.
