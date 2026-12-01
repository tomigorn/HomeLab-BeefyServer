# Popular pages with 3 tabs, new home rows

Popular movies / Popular shows each get 3 tabs, the home gets 6 rows of 20 (2 replace the Top 10 rows), 2 suggestion rows go. Agreed and pre-approved by the owner 2026-11-30 (daytime batch). Replaces [suggestion-lists](archive/suggestion-lists.md). Built 2026-11-30: Jellyfin README "Tabs and home rows".

## Home (only changes; all other rows stay)
| Row (EN) | DE | Replaces | Source |
|---|---|---|---|
| Top Switzerland: Movies (20) | Top Schweiz: Filme | Top 10 Movies in Switzerland, same slot | Popular tab, Top row (movies) |
| Top Switzerland: Series (20) | Top Schweiz: Serien | Top 10 Shows in Switzerland, same slot | Popular tab, Top row (series) |
| Top Classics & gems: Movies (20) | Top Klassiker & Geheimtipps: Filme | – | Classics & gems tab, Top row |
| Top Classics & gems: Series (20) | Top Klassiker & Geheimtipps: Serien | Intriguing shows (slot) | same |
| Top Intriguing: Movies (20) | Top Spannend: Filme | – | Intriguing tab, Top row |
| Top Intriguing: Series (20) | Top Spannend: Serien | Horror & thriller series (slot) | same |
- Removed: Intriguing shows (50), Horror & thriller series (50).
- The 4 Classics & gems / Intriguing rows are covered by the existing "Suggestion rows on the home" hide setting (web Settings → Home; Moonfin own row settings). No emoji in row names.

## Pages
Popular movies / Popular shows (TV: 🎬 / 📺): 3 tabs each, **Popular** · **Classics & gems** (DE Klassiker & Geheimtipps) · **Intriguing** (DE Spannend). No new menu entries.

| Tab | Pool | Must stream in CH |
|---|---|---|
| Popular | popular now (TMDB popularity, watch region CH) | yes (as today) |
| Classics & gems | IMDb ≥ 7.5, ≥ 10,000 votes, released ≥ 3 years ago | no |
| Intriguing | series IMDb ≥ 6.4 with ≥ 5,000 votes; movies IMDb ≥ 6.4 with ≥ 10,000 votes | no |
A title may appear in several tabs.

## Rows of every tab (same on all 6 pages)
| Row | Size | Order | Rank numbers | Uniqueness |
|---|---|---|---|---|
| Top | 20 | Popular: Netflix CH Top 10, then the next 10 by TMDB CH popularity across all services (data by JustWatch); other tabs: weighted rating | yes | – |
| Netflix, Prime Video, Disney+, Apple TV+, Sky (series only), Play Suisse, Paramount+, blue TV | 20 each | Popular: popularity; other tabs: weighted rating | yes | may repeat other rows |
| Genres: Horror, Documentary, Animation, Kids & Family, Thriller, Crime, Mystery, Sci-Fi & Fantasy, Action, Romance, Comedy, Drama | 40 each | shuffled once per refresh (stable for the week) | no | unique among genre rows: a title goes to the first match in this order (Drama last = catch-all) |
| Regions: Nordic, French, Spanish-language, Swiss & German, Anime, Japanese (at most 6) | 40 each | shuffled once per refresh | no | unique among region rows; may repeat genre rows |
- Any row but the Top with fewer than 8 titles is hidden (genre, region and service rows; changed 2026-11-30).
- Per tab up to 27 rows / 900 items; all 6 tabs up to 162 rows / 5,400 items.
- Weighted rating (IMDb formula): WR = v/(v+m)·R + m/(v+m)·C; m = the tab's vote minimum, C = the mean rating of the tab's pool.
- Series genres from MDBList/IMDb (TMDB has no horror/thriller for series); horror series is a must. Movie genres: TMDB genre ids or MDBList genres.
- Services in Classics & gems / Intriguing: titles of that tab streaming on the service in CH (flatrate), by weighted rating.

## Refresh
- Weekly, results cached; spread over several nights in rotation (MDBList daily cap, batch lookups of 200 titles), e.g. night 1 Top + services, night 2 genres, night 3 regions.
- Nightly jobs only in beefy's night window (`Server/9-Night-Schedule.md`).

## Keep as is
- Request buttons and limits (10 per person per 7 days), card states, release check (never grabs).
- Moonfin / TV lists follow the same data.

## Series requests per season (owner 2026-11-30)
- Series 🌙 / ⚡ opens a season choice; each season = 1 of the 10 per 7 days (films: 1 request as before). Daily cap 30 for everyone stays.
- Season over 30 episodes (One Piece): offered in chunks of 25 episodes (1-25, 26-50, …), one chunk = 1 of the 10. Seerr can only request whole seasons, so a chunk goes to Sonarr directly: series monitored with every season unmonitored and no new items, only the chunk's episodes monitored and searched (decision below). The internet-facing popular sidecar gets no Sonarr key: it queues the chunk, a beefy-side job (not reachable from outside) does the Sonarr calls.
- TV / Moonfin clip (no picker): the latest aired season, as today.

### Season choice: done-list (built 2026-11-30, Jellyfin README "Seasons and parts")
- [x] Series 🌙 / ⚡ on the web (card + details overlay) open the season choice; each season = 1 of the 10 and of the 30/day; films unchanged; Seerr `seasons: [n]`.
- [x] Season over 30 episodes in parts of 25 (last shorter), 1 part = 1 of the 10; sidecar queues (no Sonarr key), user path unit `jellyfin-chunks.path` → `scripts/sonarr-chunks.py` adds the series like Seerr (profiles, folder, tags, anime by TMDB keyword), series monitored with every season unmonitored and no new items, monitors + searches the part (a series already in Sonarr only gets the part's episodes monitored); idempotent, logged; failed part shown on the card and not charged twice.
- [x] TV / Moonfin: the listed (latest aired) season; the whole-series (`all`) entries are gone, suggestion rows included.
- [x] Seasons from popular.py's cached details (+ TMDB `episodeCount`), aired regular seasons only; owned / requested / queued shown, not requestable.
- [x] Backend accepts only entry id + offered season + part index (bounds checked), same auth, limits, audit; release check stays the listed season's (README notes it).
- [x] Card states per season and part (`GET state`: `seasons`, `chunks`, `requested`).
- [x] Live 2026-11-30 as canary-test: season request (Number One on the Call Sheet S1) and part request (Peppa Pig S1 E1-25), both night; everything created removed again (Seerr request + media, 2 Sonarr series + 21 queued grabs (all paused for the night), 1 SABnzbd item, the part's chunks.json line, the 2 counter rows; canary disabled again).
- [ ] Verifier screenshots (web desktop + phone: series picker, part choice, film card unchanged).

### More seasons (owner 2026-11-30, D4 ⭐ b; built 2026-11-30, Jellyfin README "Seasons and parts")
- A series in the library keeps its normal card and gets **＋ More seasons** (DE **＋ Weitere Staffeln**, TV ＋) while a season or part is left to ask; same choice, but only seasons and parts not in the library and not asked yet (a failed part again); 🌙 and ⚡ in the dialog. Fully owned or the rest on its way: no button.
- [x] Owned series with a missing season shows the button; fully owned none (tests + live: Star Wars: The Clone Wars, seasons 3-7).
- [x] Choice lists only missing, not-yet-requested seasons / parts (tests + live: Black Clover S1 in 7 parts, S2 requested left out).
- [x] A request sends exactly the ticked seasons (tests; live with the request answered by a mock in the browser, and the real backend with `check: true`: S3 requestable, S1 owned 409, no season 403).
- [ ] Verifier screenshots (web desktop + phone).
- Builder's choices (best practice): allow-list entry `owned: true`, `res: null`, card key `m` instead of `x`, so the TV clip and Moonfin paths (`allow()`, `allow_index()`) never see it and Moonfin's "not listed" answer stays; the backend takes it only with a season. No release check for these seasons (the choice never checked the other seasons either).
- Note: One Piece is not in the library today (tv/37854 listed in Intriguing, no release for S21), so it shows the normal card; the button appears once any of it is in the library.

Open questions (owner):
- Sonarr numbers episodes by TVDB, the parts by TMDB: a part beyond Sonarr's season fails with the reason (shown on the card).

## Done-list
1. [x] Dry run builds all lists without changing anything and writes the full overlap table (every pair of rows per tab: shared total and in top 5).
2. [x] All 6 pages show 3 tabs with the rows above; rank numbers only on Top and service rows; genre/region rows < 8 titles hidden.
3. [x] Home: the 6 rows in place of the old Top 10 rows and suggestion rows; 4 hideable; no emoji.
4. [x] Requests, limits, card states unchanged (a button press makes a normal Seerr request).
5. [x] Weekly refresh in rotation inside the night window, MDBList cap respected.
6. [x] Moonfin / TV lists follow the new data.
7. [x] Tests, README, CUSTOMIZATIONS, wiki (jellyfin-home.md + What's new), spec, roadmap updated.
8. [ ] `verifier` screenshots: one Popular page per tab (desktop), phone, home rows.

## Build (2026-11-30)
| Part | Where |
|---|---|
| Rows | `popular_tabs.py` (stages), published by `popular.py`: one stage per run (04:39, 22:20), caches `~/.local/state/jellyfin-popular-tabs.json` |
| Web | `popular.js`: tab bar, a tab's rows from `GET /hss-popular/tabs?kind=&tab=` (backend `popular/app.py`, files `tabs-<kind>-<tab>.json`); `window.HssPopular` = the 6 Top rows (home) |
| TV / Moonfin | `lists.json` → `trending.py` collections, `moonbase.py` home layout |
| Checks | `post-update.d/Jellyfin.sh`: `jf.popular-tabs-refusals`, `jf.popular-tabs-files`, `jf.trending-collections` |

## Open questions
1. Answered 2026-11-30, see Decisions.

## Dry run (2026-11-30)
- All 6 tabs build; every Top 20 full, genre/region rows 40 (hidden < 8: Popular movies Documentary 6, Classics series Japanese 1). Horror series 40 in every tab.
- Cold build 639 s, 3,087 discover pages, 213 MDBList requests; warm 105 s, 2 requests.
- 2,518 unique titles over the 6 tabs, 86 owned: far over the release-check budget (300 searches per run), so checks need a priority order.
- Builder's choices: strict first-match genres (a title whose genre row is full drops out), Drama only drama-tagged, Swiss-made before its language row, TMDB prefilter 100 votes films / 20 series (drops ~2-6 %, mostly Hindi/Tamil/Turkish/Persian), Play Suisse trusted from discover (TMDB lists it as free), service rows checked against CH flatrate (rentals out).
- Full report: beefy `~/.cache/claude-work/popular-tabs/dry-run.md`.

## Dry run 2 (2026-11-30, owner's rules)
- Rules built (`popular_tabs.py`, tests): Intriguing = cutoffs + released after the day 3 years ago (films: release date; series: last aired episode, Seerr details `lastAirDate`); Classics & gems = cutoffs + released 3+ years ago (series: first air date) minus every Intriguing title. Titles in both tabs: 0 (films and series).
- Qualifying: films Classics 2,292 / Intriguing 362 (was 7,828); series Classics 1,244 (was 1,544) / Intriguing 1,027 (was 4,104).
- Row sizes: every Top 20 full. Hidden (< 8): Intriguing films Mystery 2, French 6, Spanish 6, Swiss 2, Anime 7, Japanese 3 (Nordic 8 shown); Intriguing series Japanese 5; Classics series French 6, Japanese 0; Popular films Documentary 6. Small: Intriguing films Family 10, Action 15, Documentary 19.
- Overlap inside a tab: genre rows share nothing, region rows share nothing (unique by design). Largest pairs: Sky / blue TV 16 of 20 (Intriguing films), 11-13 (other film tabs); Top / Netflix 10 shared, 3 in top 5 (Classics films); Animation / Anime up to 23 (Classics series). Every other pair ≤ 11 shared, ≤ 3 in top 5.
- Service rows short: Play Suisse 0-3 in the rated tabs; Apple TV+ 8-11 (Classics films and series, Intriguing films 9); Paramount+ 9 (Intriguing films).
- Cost: 242 s warm, 0 MDBList requests (ratings cached); series need about 3,200 Seerr details calls for the last air date (179 s), cached with the flatrate check for a week.
- Builder's choices: the 3-year day goes to Classics (released exactly 3 years ago = Classics); a series first aired in the window counts as recent without a details call; a series whose details fail counts by its first air date; C of Classics is the mean of the Classics pool after removing Intriguing.
- Full report: beefy `~/.cache/claude-work/popular-tabs/dry-run-2.md` (section 2: every pair of rows per tab, shared total and in top 5).

## Decisions (2026-11-30)
- Owner 2026-11-30 (evening, after dry run 2): service rows under 8 titles are hidden like genre and region rows (Play Suisse had 0-3 in the rated tabs); the Sky films row is dropped on every tab (it shared 11-16 of 20 titles with blue TV films; blue TV films stay, Sky series rows stay). `NO_ROW` in `popular_tabs.py`; `lists()` also drops a cached Sky films row, so no rebuild is needed; a TV / Moonfin collection of the dropped list is removed by the trending sync (list gone from lists.json).
- Build (builder, best practice, 2026-11-30; owner OK on dry run 2 and the Intriguing film vote minimum unchanged, 17:20):
  - Release checks (300 searches per run, about 2,900 titles not owned): the 6 Top rows first (position by position), then the first 5 of every other row, then the rest; TMDB details (3 Seerr calls a title) in the same order, at most 1,500 new per run (`POP_DETAILS_MAX`); a title without details yet waits off its row.
  - A title not checked yet: dimmed, no red "Not able to download" banner, hint "not checked yet" (most of the 2,900 wait for later runs).
  - Popular Top: the Netflix titles TMDB matched (their Netflix season), then the stage's popularity order without them; a Netflix title without a match is left out (was "Title not identified"). The stage stores popularity only, so a new Netflix week needs no rebuild.
  - The tabs are served by the backend (`GET /hss-popular/tabs`, signed-in users, 60 per minute), not injected: all tabs ≈ 2.8 MB would load with every page. The injected data holds only the 6 Top rows. Backend memory 64 → 128 MB.
  - TV / Moonfin lists: Top Switzerland (Movies, Shows), Top Classics & gems and Top Intriguing (Movies, Shows), the Popular tab's service and genre lists (at most 20 each, the genres shown on the web); no region lists (the TV has its own library region rows); ids of the earlier lists kept, so their collections stay; a list gone from lists.json loses its BoxSet (the suggestion lists, Thriller & Crime, a genre below 8 titles).
  - Hide setting: the 4 Classics & gems / Intriguing home rows; a hidden suggestion row (old id) is dropped.
  - Suggestion lists removed (rows, collections, code); the MDBList client stays as `scripts/mdblist.py`.
- Overlap (owner, after the dry run): Intriguing = current or nearly current titles; Classics & gems = the rest, every Intriguing title removed from it. Rules (owner 2026-11-30): Intriguing = IMDb cutoffs as above and released in the last 3 years (films: release date; series: last aired episode, so a running show with a new season counts); ordered by weighted rating. Classics & gems = its cutoffs (7.5+, 10,000+ votes, released 3+ years ago; series by first air date) minus every Intriguing title. Next: new dry run with the overlap table, owner OK, then build.
- Everything above: owner's agreed spec (daytime batch start).
- Season picker in this batch; TV / Moonfin latest aired season; giant seasons in chunks of 25 (owner OK 2026-11-30: chunks of 25 above 30 episodes, Sonarr through a beefy-side job).
- 2026-11-30 orchestrator: series monitored, only the part's episodes monitored, new items none; reason: episodes without a release at the first search get picked up by RSS later.
- Owner 2026-12-01: keep 300 searches per run (`POP_SEARCH_MAX`, indexer API limits); about 2 weeks until every title is checked once.
