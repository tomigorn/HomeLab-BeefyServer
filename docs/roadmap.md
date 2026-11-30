# Roadmap

## Media
- 🔨 Popular pages with 3 tabs (Popular, Classics & gems, Intriguing) + 6 new home rows → [spec](specs/popular-tabs.md) (live 2026-11-30: tabs on both Popular pages, 6 home rows, TV / Moonfin lists, weekly rotation; season picker + parts of 25 live; More seasons on owned series live; next: owner hand test, verifier screenshots, open questions)

## Server
- 🔨 Update automation, beefy part: OS packages, pins, `kernel-reboot.timer`, `docker-engine-update.timer` 04:44, weekly version bump Sun 04:27 (2026-11-30); next: results in the digest → [fastpi spec](https://github.com/tomigorn/HomeLab-FastPi/blob/main/docs/specs/update-automation.md)

## Open questions
- Title status in Seerr: keep ⭐ A (band) or switch to B (pill) / C (solid band + banner)? Pick at https://claude-mockups.holy-grail.ch/seerr-title-status/ → [spec](specs/archive/title-status.md)
- Popular tabs, release checks: 300 searches per run against about 2,900 titles not in the library, so a first check of every title takes about 2 weeks (the 6 Top rows and the first 5 of every row are checked first; the rest shows "not checked yet"): ⭐ keep 300 (indexer API limits, what is on screen first is checked first) · raise `POP_SEARCH_MAX` (e.g. 600) for two weeks, if the indexers allow it → [spec](specs/popular-tabs.md) "Decisions"
- Burnt-in check, library hits (report only so far, first: Rick and Morty S08E07): ⭐ quality Unknown + search per title the owner confirms, file kept until a replacement · leave them → [spec](specs/burnin-check.md)
- Burnt-in check, a hit right after an upgrade (no clear pick): keep the new file at Unknown and search, as built · restore the earlier file from the recycle bin (deletes the new one) → [spec](specs/burnin-check.md)

## By hand
- ✋ Popular tabs: on the website open Popular movies, switch Popular → Classics & gems → Intriguing; on the home the rows Top Switzerland / Top Classics & gems / Top Intriguing (series after Recently added, movies after Recently watched series); on the TV / in Moonfin the new lists under Collections & Trending → [spec](specs/popular-tabs.md)
- ✋ More seasons: on the website open Popular shows, on Star Wars: The Clone Wars (in the library, seasons 3-7 missing) tap ＋ More seasons: only seasons 3-7 listed, tonight / now; Cancel (a real tick + button requests and downloads) → [spec](specs/popular-tabs.md) "More seasons"
- ✋ Title status: on a phone with Moonfin, tap ▶ Play on Jellyfin on an In-library title page: Moonfin should open that title → [spec](specs/archive/title-status.md)
- ✋ Docker engine 29.10.1 on beefy: applied attended in phase 2 of the 2026-11-30 batch (`sudo docker-engine-update` needs 3 days of age, so by hand: `sudo apt-get install docker-ce=5:29.10.1-1~ubuntu.26.04~resolute docker-ce-rootless-extras=5:29.10.1-1~ubuntu.26.04~resolute` when nobody streams); later versions install themselves at 04:44 (`Server/11-OS-Updates.md`)
- ✋ Old scratch from November in `/home/buntu/.cache/claude-work` (1.8 GB of disk space, seerr-build etc.): delete when you like

## Done
- 🗑️ Media: Suggestion lists (Intriguing shows, Horror & thriller series), replaced by the Popular tabs 2026-11-30 → [spec](specs/archive/suggestion-lists.md)
- ✅ Server: Telegram only for what needs the owner, queue-watchdog part (blocked downloads one message per app, disabled indexers digest first) → [fastpi spec](https://github.com/tomigorn/HomeLab-FastPi/blob/main/docs/specs/archive/telegram-owner-only.md), README `Docker/Movie-Downloads`
- ✅ Media: original-audio waits for each file's ClamAV scan, per-file steps → [spec](specs/archive/original-audio-per-file.md)
- ✅ Media: Seerr Discover "Recent Requests" newest first, size sort only on Requests (833f422)
- ✅ Media: Jellyfin emptied Continue Watching row shows its heading once (10a270c)
- ✅ Media: Burnt-in check (logos, burnt-in subtitles), Hardcoded subs format, reject re-search → [spec](specs/burnin-check.md)
- ✅ Media: Title status on Seerr posters, hover cards and title pages → [spec](specs/archive/title-status.md)
- ✅ Media: My library page in Seerr, one Keep forever / Delete early rule set → [spec](specs/archive/my-library.md)
- ✅ Media: Recently watched: include unfinished → [spec](specs/archive/watched-unfinished.md)
