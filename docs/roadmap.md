# Roadmap

## Media
- 🔨 Popular pages with 3 tabs (Popular, Classics & gems, Intriguing) + 6 new home rows → [spec](specs/popular-tabs.md) (started 2026-11-30; season picker + parts of 25 live 2026-11-30; tabs on hold: Classics vs Intriguing overlap, see Open questions; list builder `popular_tabs.py` with dry run, not wired yet)
- 🔨 Suggestion lists: Intriguing shows, Horror & thriller series → [spec](specs/suggestion-lists.md) (built 2026-11-30, home rows on the web and in Moonfin too; Moonfin hand check and 4 owner answers open)

## Server
- 🔨 Update automation, beefy part: OS packages, pins, `kernel-reboot.timer`; bump tool open → [fastpi spec](https://github.com/tomigorn/HomeLab-FastPi/blob/main/docs/specs/update-automation.md)

## Open questions
- Owned series have no season choice (normal card), so a second part of One Piece can't be asked once the first part landed: ⭐ a "More seasons" button on owned series cards with the same choice · keep → [spec](specs/popular-tabs.md) "Series requests per season"
- Popular tabs ON HOLD (dry run 2026-11-30, the batch's stop rule): Classics & gems and Intriguing come out ~90 % the same (Top rows share 18 of 20, service rows 17-20 of 20, genre/region rows 616 of 720 films / 483 of 573 series), because both are ordered by weighted rating. Options: ⭐ Intriguing ordered newest first (release / first air date, like the old Intriguing shows list), filters unchanged · Intriguing leaves out titles that are in Classics & gems · Intriguing only titles from the last 3 years. Dry run: beefy `~/.cache/claude-work/popular-tabs/dry-run.md` → [spec](specs/popular-tabs.md)
- Title status in Seerr: keep ⭐ A (band) or switch to B (pill) / C (solid band + banner)? Pick at https://claude-mockups.holy-grail.ch/seerr-title-status/ → [spec](specs/archive/title-status.md)
- Suggestion lists, 4 questions (built option ⭐) → [spec](specs/suggestion-lists.md) "Open questions":
  - genre match: ⭐ TMDB or MDBList genre (widest) · MDBList only · keep, but no documentaries/animation in Intriguing shows
  - rows: ⭐ at the end of Popular shows · right after Top 10 Shows
  - rank numbers 1–50 on web cards: ⭐ keep · hide on these two rows
  - release check of a whole-series request: ⭐ latest aired season · season 1 · both
- Old Popular service and genre rows ask Seerr with `language=en`, so they only show English-original titles (CH: 6,110 of 13,339): ⭐ switch to any language like the suggestion lists · keep → `Docker/Jellyfin/scripts/popular.py`
- Burnt-in check, library hits (report only so far, first: Rick and Morty S08E07): ⭐ quality Unknown + search per title the owner confirms, file kept until a replacement · leave them → [spec](specs/burnin-check.md)
- Burnt-in check, a hit right after an upgrade (no clear pick): keep the new file at Unknown and search, as built · restore the earlier file from the recycle bin (deletes the new one) → [spec](specs/burnin-check.md)
- Docker engine on beefy (29.10.1 waits): update automatically in the night window with check + rollback ⭐ (fastpi stays by hand, an engine restart there restarts the edge) · keep by hand. Spec: [fastpi](https://github.com/tomigorn/HomeLab-FastPi/blob/main/docs/specs/update-automation.md).

## By hand
- ✋ Suggestion lists: check both collections in Moonfin (Collections & Trending) and the two home rows after Top 10 Shows → [spec](specs/suggestion-lists.md)
- ✋ Title status: on a phone with Moonfin, tap ▶ Play on Jellyfin on an In-library title page: Moonfin should open that title → [spec](specs/archive/title-status.md)
- ✋ Docker engine 29.10.1 waits on beefy (blacklisted from unattended-upgrades): apply by hand when nobody streams, then check the stacks are up
- ✋ Old scratch from November in `/home/buntu/.cache/claude-work` (1.8 GB of disk space, seerr-build etc.): delete when you like

## Done
- ✅ Server: Telegram only for what needs the owner, queue-watchdog part (blocked downloads one message per app, disabled indexers digest first) → [fastpi spec](https://github.com/tomigorn/HomeLab-FastPi/blob/main/docs/specs/archive/telegram-owner-only.md), README `Docker/Movie-Downloads`
- ✅ Media: original-audio waits for each file's ClamAV scan, per-file steps → [spec](specs/archive/original-audio-per-file.md)
- ✅ Media: Seerr Discover "Recent Requests" newest first, size sort only on Requests (833f422)
- ✅ Media: Jellyfin emptied Continue Watching row shows its heading once (10a270c)
- ✅ Media: Burnt-in check (logos, burnt-in subtitles), Hardcoded subs format, reject re-search → [spec](specs/burnin-check.md)
- ✅ Media: Title status on Seerr posters, hover cards and title pages → [spec](specs/archive/title-status.md)
- ✅ Media: My library page in Seerr, one Keep forever / Delete early rule set → [spec](specs/archive/my-library.md)
- ✅ Media: Recently watched: include unfinished → [spec](specs/archive/watched-unfinished.md)
