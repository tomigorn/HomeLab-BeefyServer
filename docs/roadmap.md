# Roadmap

## Media
- 🔨 Suggestion lists: Intriguing shows, Horror & thriller series → [spec](specs/suggestion-lists.md) (built 2026-11-30; web verified, Moonfin and owner answers open)

## Server
- 🔨 Update automation, beefy part: OS packages, pins, `kernel-reboot.timer`; bump tool open → fastpi spec `docs/working/specs/update-automation.md` (fastpi repo, not committed)

## Open questions
- Title status in Seerr: keep ⭐ A (band) or switch to B (pill) / C (solid band + banner)? Pick at https://claude-mockups.holy-grail.ch/seerr-title-status/ → [spec](specs/archive/title-status.md)
- Suggestion lists: genre match, row place, rank numbers, release check of a whole-series request → [spec](specs/suggestion-lists.md) "Open questions"
- Burnt-in check: what to do with library hits (report only so far), and a hit right after an upgrade → [spec](specs/burnin-check.md)
- Docker engine on beefy (29.10.1 waits): update automatically in the night window with check + rollback ⭐ (fastpi stays by hand, an engine restart there restarts the edge) · keep by hand. Spec: fastpi `docs/working/specs/update-automation.md`.

## By hand
- ✋ Suggestion lists: check both collections in Moonfin (Collections & Trending) → [spec](specs/suggestion-lists.md)
- ✋ Title status: on a phone with Moonfin, tap ▶ Play on Jellyfin on an In-library title page: Moonfin should open that title → [spec](specs/archive/title-status.md)
- ✋ Docker engine 29.10.1 waits on beefy (blacklisted from unattended-upgrades): apply by hand when nobody streams, then check the stacks are up
- ✋ Old scratch from November in `/home/buntu/.cache/claude-work` (1.8 GB of disk space, seerr-build etc.): delete when you like

## Done
- ✅ Server: Telegram only for what needs the owner, queue-watchdog part (blocked downloads one message per app, disabled indexers digest first) → fastpi spec `docs/working/archive/telegram-owner-only.md`, README `Docker/Movie-Downloads`
- ✅ Media: original-audio waits for each file's ClamAV scan, per-file steps → [spec](specs/archive/original-audio-per-file.md)
- ✅ Media: Seerr Discover "Recent Requests" newest first, size sort only on Requests (833f422)
- ✅ Media: Jellyfin emptied Continue Watching row shows its heading once (10a270c)
- ✅ Media: Burnt-in check (logos, burnt-in subtitles), Hardcoded subs format, reject re-search → [spec](specs/burnin-check.md)
- ✅ Media: Title status on Seerr posters, hover cards and title pages → [spec](specs/archive/title-status.md)
- ✅ Media: My library page in Seerr, one Keep forever / Delete early rule set → [spec](specs/archive/my-library.md)
- ✅ Media: Recently watched: include unfinished → [spec](specs/archive/watched-unfinished.md)
