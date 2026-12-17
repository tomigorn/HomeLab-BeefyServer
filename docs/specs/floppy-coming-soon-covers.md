# Floppy "Coming soon": covers for every entry

Status: 📋 spec for owner OK (research 2026-12-17, nothing changed on beefy).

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
| Source order (books) | Floppy's own lookup (as now) → Open Library by edition, work, ISBN (as now) → **Amazon by ISBN-10** (new) → Google Books by ISBN, only once there is a key (open question) |
| Where it plugs in | the cover step of `discover-refresh.py` (built 2026-12-16, [spec](floppy-discover-refresh.md)); same 24 h memory of lookups, slow (1.5 s between requests), only entries still without a picture, so ~20 requests per day |
| Showing | entries with a cover or with an ISBN and a publisher stay, placeholder if no cover; junk: see open question 1 |
| TV | nothing to fetch today (no source has a poster); the entries refill themselves when TMDB gets one, the existing sweep does that |
| Not done | scraping Orell Füssli or Amazon pages, anything that gets around a bot check |

## Done-list
1. Tests first (in `test_discover_refresh.py`): ISBN-13 → ISBN-10 incl. check digit and 979 skipped, Amazon "1x1 gif = none", source order, request spacing, junk rule.
2. Count before/after with the same read-only listing (Floppy's `DiscoverRowCache`, entries without a picture): before 32 books + 2 TV; after, books ≤ 19, TV 2 (junk hidden: ≤ 13 + 2 shown without cover, if question 1 says so).
3. A canary entry (blank one cover of a book that Amazon has) refills from Amazon; log line shows the source.
4. `verifier` screenshots of Discover books "Coming soon" and TV "Upcoming" of a real user: covers instead of grey boxes, no broken images, junk as decided.
5. README section, CUSTOMIZATIONS row if the approved-host list is touched, post-update check, roadmap.

## Untouched
Floppy's code and its artwork for films, series, anime, games; the refresh and rebuild logic of the 15-minute job; entries that already have a cover; the Floppy CSP (unless question 2 says otherwise); fastpi's edge.

## Decisions
- 2026-12-17 owner: show the "coming soon" entries without a cover too, "but i think we should be able to fetch all, from amazon for instance or orellfüssli."
  Finding: Amazon yes (12 of 32), Orell Füssli no (blocked by Cloudflare), "all" is not possible: 19 books and both series have no cover at any reachable source.

## Open questions
1. Junk (6 of 32: 4 without ISBN, 2 old reprints with the 2027-01-01 placeholder): keep all, as you said · ⭐ show them only if they have a cover, i.e. hide those 6 (they have no ISBN and no cover anywhere; real upcoming books without a cover stay) · hide every entry without a cover (hides 19 books, also real ones).
2. Amazon's image host is not on Floppy's approved list and not in the page's `img-src` (a foreign image would not render): ⭐ our job downloads the jpg into Floppy's own cover cache (no Floppy change, nothing to re-apply after an update) · add the host to Floppy's approved list (a customization, re-checked after every update, widens the CSP) · skip Amazon (13 → 1 cover). Also: the URL pattern is an undocumented legacy path, not a supported API; it can stop working. Amazon's supported route needs an affiliate account.
3. Google Books: ⭐ skip for now (Open Library and Amazon already cover 13; unknown gain) · you create a free API key (✋ Google Cloud console, one project) and it becomes step 4 of the order.
4. Orell Füssli: ⭐ drop (blocked, no API; not circumvented) · you point me to a feed or partner API they offer.
5. The 13 real books and the 2 series with no cover anywhere: ⭐ placeholder until a source gets one (the sweep retries daily) · generated title card as cover · TVDB key for the series (✋ register, uncertain gain, Floppy has none set).
