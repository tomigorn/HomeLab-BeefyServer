# 9 - Night schedule: the maintenance window 03:58-04:45

beefy sleeps (S5) and its timers cannot wake it. Everything recurring runs in one window, or runs live only while beefy is awake anyway. Rule: nothing recurring 06:00-22:00 except the live pollers; nothing 02:00-03:00 (DST); all times `Europe/Zurich`.

| Part | What |
|---|---|
| Wake | fastpi `beefy-maintenance-wake` 03:55 (`Docker/Beefy-Waker`); fastpi `beefy-chapters-wake` 01:50 for the chapters run and `beefy-pgs-wake` 22:10 (off until the PGS run is armed), each only when its job has files waiting (`waiting-files`, `Docker/Movie-Downloads/README.md` "Night jobs: files waiting"); beefy stays up while files run, when the run ends early it may sleep and the 03:55 wake wakes it again |
| Hold | `beefy-maintenance-window.timer` 03:58 → `.service` holds `beefy-keep-awake on maintenance-window` (its own file, other holds stay), sleeps 47 min (to 04:45), then waits until none of the window jobs runs (cap 45 min) and releases. Cost about 0.50 CHF/year |
| Install | `Server/9-Night-Schedule/install.sh` (idempotent; drop-ins `dropins/<unit>.d/night-window.conf`, user ones in `user-dropins/`). A timer restart may run its job once at install time |
| Test | `Server/9-Night-Schedule/test-beefy-maintenance-window` |
| Rule for new timers | fixed (exception: jobs that hold the media lock for minutes sit outside 04:00-06:00, e.g. original-audio 23:30) `OnCalendar=… Europe/Zurich` in the window, `Persistent=false`, no `OnBootSec` (a daytime boot must not run it) |

## Timeline (local time)

| Time | Job |
|---|---|
| 01:55-03:55 | chapters, first part (`Docker/Movie-Downloads/README.md` "Chapters"): chapters for films and episodes without them, SSD titles first, HDD titles only while the HDD spins, no file whose estimate ends after 03:55 (a slow file can overrun a few minutes), none while upscale runs; lowest priority, holds beefy awake while files run (ends early: beefy may sleep, the 03:55 wake wakes it again) |
| 03:58 | window opens |
| 04:00 | beefy-mover (+≤5 min; only when the SSDs are ≥ 70 %, starts no file that would end after 04:40, from 75 % after 05:50; holds its own keep-awake; media lock per file, waits for it as long as the next file still fits; best-effort I/O), Seerr radarr-scan |
| 04:01-04:06 | apt-daily, logrotate, dpkg-db-backup, Seerr download-sync-reset 04:03, clamav-scan 04:05, Seerr sonarr-scan 04:05, Wed beefy-restore-test 04:02 (database restore test, `10-Backup.md`; the window waits for it), sysstat-rotate/summary |
| 04:07-04:13 | clamav-hostscan 04:07 (resumable, scans until 04:40), Jellyfin IMDb 04:08, Jellyfin scan 04:10, auto-update 04:12, Jellyfin Intro Skipper analysis 04:13 |
| 04:14-04:20 | description-scout 04:14, Recyclarr 04:15, nfo-scout 04:16, night-search 04:17 (new episodes/films, backlog of older missing ones, cutoff-unmet; Treasure Maps ≤ 200), language-missing 04:18, repo-drift 04:19 (repo vs live compare, seconds, `Docker/_global/install-repo-drift.sh`), Sun image-cleanup 04:20 |
| 04:21-04:29 | subtitle-check 04:21 (subtitles changed since the last run, SSD only; findings to the queue-watchdog digest), Seerr jellyfin-full-scan 04:22, forced-sync 04:23 (`Docker/Movie-Downloads/README.md`, forced-subtitle sync, after subtitle-check), reject-replace 04:23 (library files matching a new own reject format: quality Unknown + search, seconds; `Docker/Movie-Downloads/README.md` "Burnt-in check"), Jellyfin trickplay 04:24, backup to fastpi 04:26 (`10-Backup.md`), Wed floppy-abs-key-rotate 04:27, Thu flaresolverr-rebuild 04:27, Tue seerr-rebuild 04:27, `rebuild-local` 04:27 (Mon Antivirus, Fri LibreTranslate (Subtitle-Translate), Sat Jellyfin; `Docker/_global/rebuild-local.conf`; window waits for all four jobs), Sun fstrim 04:26, Sun xfs/e2 scrub 04:28/04:29, Sun version-bump 04:27 (newer tags, digest pins, own base images and lockfiles after 3 days, with checks and rollback; the window waits for it; fastpi repo `Server/4-Security-Monitoring/auto-updates.md` "Version bumps") |
| 04:00-04:40 | Seerr download-anyway check (`seerr-download-now` loop every 10 min, once a night per title: looks for a version the profile allows, `Docker/Seerr/README.md` "Download anyway") |
| 04:30-04:44 | anacron 04:30 (`cron.daily` 04:35: chkrootkit, rkhunter), Jellyfin chapters 04:30, Seerr availability-sync 04:30, retention-delete 04:31 (on since 2026-11-16; holds the media lock, deletes nothing after 04:40; then promotes series seasons played in the last 24 h through beefy-promoter, none started after 04:40, waits for the copies until 04:44 (a copy still running holds beefy awake itself: `beefy-keep-awake on promoter`); the window waits for it; `Docker/Movie-Downloads/README.md` "Storage retention"), image-cache 04:32, segments 04:33, apt-daily-upgrade 04:34 (then the OS update report, `11-OS-Updates.md`), Sun blocklisted-tags 04:34, man-db 04:36, recycle-bin 04:37 (deletes what has been in `/srv/video/.recyclebin` for 7 days since its move, `Docker/Movie-Downloads/README.md` "Recycle bin"; the window waits for it), Jellyfin studio-logos 04:38, Jellyfin popular lists 04:39 (also 22:20; Prowlarr release checks, never grabs; then region rows, `Docker/Jellyfin/README.md` "Region rows"), tmpfiles-clean 04:40 (system and user), kernel-reboot 04:40 (only a kernel pending > 12 h, nobody streaming, no hold; waits up to 10 min for the window jobs, `11-OS-Updates.md`), update-notifier 04:41 (Sun motd 04:42), launchpadlib cache clean 04:43 (user), Jellyfin beta rows 04:43 (user `jellyfin-beta-rows.timer`, `Docker/Jellyfin-Beta`; **timer disabled while the beta is paused**), Jellyfin daily tasks 04:35-04:44, docker-engine-update 04:44 (a newer Docker engine once 3 days old, nobody streaming, no hold, after the window jobs; check + rollback; the window waits for it, `11-OS-Updates.md`) |
| 04:42 | `beefy-backup-retention` | deletes `~/backups` copies older than 30 days, newest per kind kept; seconds, no media lock (`13-Backup-Retention.md`) |
| 04:45 | window releases (after the listed jobs), idle watcher powers off ~15 min later |
| 04:46-05:50 | subtitle-translate (`Docker/Subtitle-Translate`): translated German/English subtitles, one title at a time, no new title after 05:50; holds beefy awake while it runs (only when nobody holds it) |
| 04:47-05:50 | chapters, second part (`Docker/Movie-Downloads/README.md` "Chapters"): no file that would end after 05:50; **Sunday until 22:00**, no new file while someone watches |
| first Sunday 04:48 | transcode-limits (`Docker/Jellyfin/transcode-limits`): how many transcodes of each kind beefy takes at once; waits until nobody watches and chapters/pgs-subtitles/upscale/subtitle-translate are done (until 07:18), holds `beefy-keep-awake on transcode-limits`, stops by 08:48; fastpi pulls the result with beefy-idle-pull |

fastpi pulls from beefy at 04:02-04:20 (never wakes it: `fetch_nowake`).

## Repo-vs-live drift

`repo-drift.timer` 04:19: `Docker/_global/scripts/repo_drift.py` compares running containers, systemd units, `/usr/local` scripts, `/etc` drop-ins and the uncommitted files of this repo with the repo, and writes `~/.local/state/repo-drift/drift.{prom,json}` (`drift_items{host="beefy",kind}`). fastpi copies the metric file with `beefy-idle-pull` (alert `RepoDriftPersists`) and lists the items on the architecture page. Runs as `buntu` with no sudo: Docker is read through the Cup agent's read-only socket proxy (`DRIFT_DOCKER_HOST=tcp://172.19.0.3:2375`). Install: `Docker/_global/install-repo-drift.sh`. Stock OS files and files another repo installs are listed in `Docker/_global/repo-drift-accepted.toml` (same file as fastpi). Details, kinds and test: fastpi repo `Docker/_global/scripts/README.md` "repo-drift".

`repo-reconcile.timer` (every 15 min, only while beefy is awake, never wakes it; not in the night table) and `repo-reconcile.path` (commit or pull on `.git/refs/heads/main`): `Docker/_global/scripts/repo_reconcile.py` (same file as fastpi, doc: fastpi `Docker/_global/scripts/README.md` "repo-reconcile") installs what `repo_drift.py` finds "differs from repo" with the installer that names it, runs `post-update-check.sh <Project>`, rolls back and sends one Telegram (`oob-alert.sh`) on failure; compose drift is recreated through `update-project.sh <dir> recreate`, except `Movie-Downloads` while SABnzbd or qBittorrent has jobs (reported once with the command). Skips while `auto-update.service` or an `update-project.sh` runs. State `~/.local/state/repo-reconcile/state.json`. Install: `Docker/_global/install-repo-reconcile.sh`. Dry run: `python3 Docker/_global/scripts/repo_reconcile.py --dry-run`.

## Night downloads (22:00-06:00)

| Time | What |
|---|---|
| 22:05 | fastpi `beefy-night-downloads-wake` wakes beefy only when paused downloads wait (`HomeLab-FastPi` `Docker/Beefy-Waker`); beefy awake anyway: `night-downloads.timer` 22:05 |
| 22:05 | Jellyfin Intro Skipper analysis (only when beefy is awake; new episodes only) |
| 22:10 | own conversions: `upscale.timer` (only when beefy is awake; 2160p upscale of queued MPEG-2/VC-1/XviD/WMV/interlaced titles, one at a time, none that would end after 06:00; holds beefy awake while it runs; `Docker/Movie-Downloads/README.md` "Own conversions") |
| 22:15-01:45 | PGS subtitles (`Docker/Movie-Downloads/README.md` "PGS subtitles"): **timer off until the owner arms it**; OCR of picture subtitles to SRT + remux, one file at a time, no file whose estimate ends after 01:45 (before chapters 01:55), skipped while upscale runs, lowest priority, holds beefy awake while it runs; needs fastpi's 22:10 wake (fastpi repo, `Docker/Beefy-Waker`) |
| 22:16-01:50 | Embedded track cleanup (`Docker/Movie-Downloads/README.md` "Embedded tracks"): **timer off until the owner arms it**; removes embedded audio/subtitle tracks outside the wanted languages, one SSD file at a time, at most 40 a night, no file whose estimate ends after 01:50; waits for a running PGS run (OCR first), skipped while upscale runs, lowest priority, holds beefy awake while it runs; runs only when beefy is awake at 22:16 |
| 22:20 | Jellyfin popular lists and region rows (only when beefy is awake; Netflix publishes on Tuesday evening) |
| 23:30 | original-audio sweep (`original-audio.timer`; only when beefy is awake, a night asleep is skipped, new imports are handled live by `original-audio-import.path`): holds the media lock for its whole run (11-17 min), so it sits outside 04:00-06:00 where it blocked the mover (2026-12-18); after the 22:10 upscale start and 22:16 track cleanup, before chapters 01:55 |
| 00:35-03:45 | mover night slot (`beefy-mover-night.timer`; only while beefy is awake, only from 75 % SSD, no file ending after 03:45; storage doc §5 "Night slot") |
| boot, every 2 min | `night-downloads.timer`: low tariff (22:00-06:00, all Sunday): one night download per client at a time, FIFO; after 06:00 (not Sunday) pauses night items still downloading unless ETA < 15 min, they resume the next night |

Details: `Docker/Movie-Downloads/README.md` "Can wait: downloads at night".

## Not a systemd timer

| What | How | Where |
|---|---|---|
| Seerr jobs | `Docker/Seerr/scripts/night-jobs.py` (API, persisted in Seerr's settings) | Seerr README |
| Jellyfin tasks | `Docker/Jellyfin/scripts/night-tasks.py` | Jellyfin README |
| original-audio | Radarr/Sonarr Connect script on import/upgrade + 23:30 sweep | Movie-Downloads README |
| track-cleanup on import | same Connect script (queue `track-cleanup.queue`) → `track-cleanup-import.path`, after the ClamAV scan | Movie-Downloads README "Embedded tracks" |
| import chain | after track cleanup (queue `/srv/appdata/import-chain/queue`) → `import-chain.path`, one folder per run until the queue is empty: Intro Skipper scan of the file's season, chapters, refresh; the 22:05/04:13 analysis and the chapters windows stay as catch-up | Movie-Downloads README "Import chain" |
| snap refresh | `snap set system refresh.timer=04:30-04:44` (install.sh) | - |
| anacron | `anacron.service` disabled (boot start would run `cron.daily` at once); the timer runs it 04:30 | - |

## Disabled (telemetry, ads, desktop notifiers)

| Unit | Why |
|---|---|
| `motd-news.timer` (masked) | fetches ads for the login banner |
| `apport-autoreport.timer/.path` (masked) | crash report upload |
| `ua-timer.timer` (masked) | Ubuntu Pro, not attached |
| `ubuntu-insights-collect/upload.timer` (user buntu, masked) | usage telemetry |
| `snap.firmware-updater.firmware-notifier.timer` (user, masked) | desktop notifier |
| `pro config set apt_news=false` | ads in `apt upgrade` |

Kept on purpose: the live pollers run only while beefy is awake and never wake it. `snapd.snap-repair` (snapd default 05/11/17/23 h, only while awake) is left as shipped. Radarr/Sonarr internal tasks and Bazarr's scheduler have fixed intervals and stay. Paths on events: `upscale-detect.path`, `track-cleanup-import.path` and `import-chain.path` (new imports). Timers, from `systemctl list-timers --all` (system and user buntu), 2026-12-23:

| Every | Timer |
|---|---|
| 15 s | request-state |
| 1 min | indexer-usage, hdd-spinstate, jellyfin-user-defaults (user), jellyfin-identity (user) |
| 2 min | night-downloads, clear-data-wipe, phone-fetch, request-tags |
| 5 min | playback-check, media-metrics (library sizes hourly, from the Radarr/Sonarr DB), job-heartbeat (user) |
| 10 min | sysstat-collect |
| 15 min | air-day-count (list for fastpi's air-day wakes 07:00–23:00, `Docker/Movie-Downloads/README.md` "Air-day check"), queue-watchdog, beefy-branch-order, floppy-abs-push, floppy-discover-refresh, waiting-files (files waiting for chapters and PGS, read by fastpi's night-job wakes), jellyfin-media-bar (user) |
| 20 min | burnin-check, quality-block |
| 30 min | retention, smart-exporter (never spins up a parked HDD), delete-early |
| 1 h | jellyfin-phone-lists (user) |

Floppy snapshots its SQLite itself at 04:20 inside the container (no systemd timer).
