# Ready right after download: one import chain

Status: 📋 spec OK 2026-12-16 (owner: "all as recommended"), not built.

## Why
A new episode is only fully ready hours later: Intro Skipper analysis runs at 04:13 and 22:05, chapters only in the night run, so skip buttons and chapters are missing right after a download. The recap/preview skip button is off on every device by default.

## What
| Step (per imported file, in this order) | What |
|---|---|
| 1 Track cleanup | `scripts/track-cleanup.py --queue` (live since 2026-12-16): languages, language check, sync check, names, defaults |
| 2 Intro Skipper | analyse only the file's season (Intro Skipper plugin API / its scheduled task limited to the item), intro, credits, **recap**, preview, commercial |
| 3 Chapters | the chapters job (`docs/specs/chapters.md`) for this one file, using the fresh Intro Skipper markers |
| 4 Jellyfin | refresh the item so buttons and chapters show |
| Night runs | stay as catch-up for anything a step missed |
| Recap button default | web player (web, Android/iOS app, Samsung TV app all run jellyfin-web): a small injected script sets Recap and Preview segment action to "Ask to skip" where the device has no choice yet (an existing choice stays); same injection as the home rows / report link; Moonfin checked separately |

## Done-list
1. Tests first for the chain order, the per-file Intro Skipper call, the chapters single-file mode, the recap default script (unset → ask to skip, set → unchanged).
2. A real download (canary request of a public-domain or short episode) shows skip buttons (intro, credits, recap) and chapters within minutes of the import, in the web player and on a TV.
3. Post-update checks, CUSTOMIZATIONS, Jellyfin + Movie-Downloads README, night schedule, wiki "Skip intro" / What's new.

## Decisions
- 2026-12-16 owner: one chain right after import (track cleanup → Intro Skipper → chapters → refresh), recap included; recap/preview "Ask to skip" set as the default in the web player.
