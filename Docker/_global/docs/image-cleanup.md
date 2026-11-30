# Image cleanup

| | |
|---|---|
| What | `scripts/image-cleanup.sh`: removes images no container (running or stopped) uses, and build cache, both after 14 days; then caps the build cache at `BUILD_CACHE_MAX` (5GB disk space, least recently used first: a cache record stays while a newer child uses it, so the age prune alone let it grow to 103 GB). Never volumes, networks or containers. Cache shared with images is not freed by a prune (~33 GB on 2026-11-25). |
| When | `image-cleanup.timer`, Sun 04:20 inside the maintenance wake (a night asleep is skipped, never a wake of its own). Install: `_global/install-image-cleanup.sh` |
| Unused clock | own state `/var/lib/image-cleanup/first-seen` (image ID, first seen unused); `prune --filter until` dates by build time and would delete an image the day it was superseded |
| Rollback | `update-project.sh` tags the previous image `rollback.invalid/<repo>:<date>-<project>` (one prefix Cup excludes, `Cup-Agent/README.md`), so the previous version stays. Of those tags only the newest `ROLLBACK_KEEP` (1) per repo and project on an unused image stays, whatever its age (a tag on a running image is no previous version); older ones go at once. Old `<repo>:rollback-*` tags (moved by `scripts/migrate-rollback-tags.sh`): kept 14 days from the date in the tag (else the tag time), then cleaned. Kept always: images of any container, other tags containing `rollback`, images referenced in compose files and scripts of this repo. First run: dangling images and older tags of a repo in use start their 14 days then |
| Metrics | `docker_image_cleanup_*` (`_build_cache_bytes`: build cache size after the prune) in `/var/lib/auto-update/textfile/image_cleanup.prom` |
| Last run | `journalctl -u image-cleanup`: it runs every Sunday 04:20. `systemctl list-timers` shows LAST `-` after the timer was restarted or re-enabled (`Persistent=false` keeps no stamp), which is no sign it never ran |
| By hand | `scripts/image-cleanup.sh --dry-run`; `sudo systemctl start image-cleanup.service`; `KEEP_DAYS=7` env changes the age |
| Test | `scripts/test_image_cleanup.sh` (fake docker) |
