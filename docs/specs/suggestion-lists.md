# Suggestion lists: Intriguing shows, Horror & thriller series

Two more lists in the Popular system (`Docker/Jellyfin/README.md` "Popular movies and shows", "Native TV: Collections & Trending"): suggestions with 🌙 / ⚡ download buttons, nothing downloaded in advance.

| | Intriguing shows / Spannende Serien | Horror & thriller series / Horror- & Thriller-Serien |
|---|---|---|
| Source | TMDB discover via Seerr (as now), IMDb rating + votes from MDBList | same |
| Type | series | series |
| Genres | crime, thriller, mystery, drama, sci-fi & fantasy | horror, mystery, thriller |
| Cutoff | IMDb ≥ 6.4, no upper limit, ≥ 5,000 votes | IMDb ≥ 6.0, ≥ 2,000 votes |
| Language | any | any |
| Streams | on a subscription service in CH, DE, GB, US, SE, NO or DK | same |
| Sort | first air date, newest first | same |
| Length | 50 | 50 |

- A title may be in both lists. Owned titles = the real item.
- Where: web Popular shows page (a row each), Collections & Trending on TV / Moonfin (a collection each); not on the home.
- Requests: everyone, existing Popular limits (10 per user per 7 days, 30 per day), whole series, existing language profiles.
- MDBList key: `Docker/Jellyfin/secrets/mdblist.apikey` (buntu, 600, gitignored). Free plan: 1,000 requests/day, reset 01:00 CET (00:00 UTC).

## MDBList limit tracking
| Where | What |
|---|---|
| Seerr indexer bar (`Docker/Seerr/indexer-bar/limits.toml`) | MDBList chip: used / 1,000, reset 01:00 CET, same colours as subtitle chips; exact from `GET https://api.mdblist.com/user` (`api_requests_count` / `api_requests`, `rate_limit_reset`; verified 2026-11-30) |
| `popular.py` | own cap `POP_MDBLIST_DAILY_MAX` = 800, counted in its state; cap reached = cached ratings only, unchecked titles wait; ratings cached weekly; check whether MDBList has a batch lookup |
| Metrics, alerts | `jf_popular_mdblist_requests`, `jf_popular_mdblist_limit` in `jellyfin-popular.prom`; fastpi alert at ≥ 90 % (`jellyfin-popular.yml`) and a daily digest line |

## Built (2026-11-30)
- `Docker/Jellyfin/scripts/suggest_lists.py` (discover, MDBList, filters), `popular.py` (rows, cap, metrics), `trending_model.py` / `trending_art.py` (collections), `popular/app.py` + `facade.py` (`"all": true` = Seerr `seasons: "all"`), `home-placeholders/popular.js` (no season badge); Seerr bar `apis[]` chip; fastpi `JellyfinPopularMdblistNearLimit` (digest). Details: Jellyfin README "Suggestion lists".
- MDBList has a batch lookup (`POST /tmdb/show`, 200 ids = 1 request); `GET /user` does not count. A full build from a cold cache: 10 requests.

## Done-list
1. Both lists hold 50 titles each matching the filters (spot-checked against IMDb).
2. Missing titles are placeholders with the band and working 🌙 / ⚡; owned titles are the real item.
3. Web Popular shows page and Moonfin show both lists (`verifier` screenshots).
4. A button press makes a normal Seerr request for the whole series.
5. Nightly refresh, metrics, failure alerts as for the existing lists; release-check budget still holds.
6. MDBList chip shows the real count; the cap stops lookups (tested with a low cap).
7. Tests, README, CUSTOMIZATIONS updated.

## Decisions (2026-11-30)
- Lists as part of the Popular system, placeholders for TV / Moonfin; suggestions only, no pre-download.
- Everyone may request; length 50; overlap allowed; English allowed.
- List 1: IMDb ≥ 6.4, no upper limit, newest first. List 2: IMDb ≥ 6.0, ≥ 2,000 votes.
- Regions CH, DE, GB, US plus Nordic (SE, NO, DK); newest = first air date.
- Names and genre sets as in the table.
- MDBList daily limit tracked everywhere limits are tracked (bar, budget, metrics, alerts).

## Open questions
1. **Genre match.** A title matches a list by a TMDB genre id **or** an MDBList genre name, because TMDB has no horror or thriller genre for series. So list 1 also holds e.g. a true-crime documentary (MDBList "crime") and anime (TMDB sci-fi & fantasy). Options: ⭐ keep TMDB or MDBList (built; widest, matches the spec's genre names); MDBList genres only (closer to IMDb's genres, drops TMDB-only matches); add excluded genres (documentary, animation) to list 1.
2. **Row place.** The two rows come after the genre rows on the Popular shows page (and sort after them in Collections & Trending). Options: ⭐ keep at the end (built); right after Top 10 Shows (more visible).
3. **Rank numbers.** Web cards show the big rank number 1–50, which here is only the date order. Options: ⭐ keep (same card everywhere); hide the number on these two rows.
4. **Release check of a whole-series request.** The button requests every season, but the release check (and 1080p / 2160p badge) is that of the latest aired season, as on the other series rows. Options: ⭐ keep; check season 1 instead (old shows); require both.
