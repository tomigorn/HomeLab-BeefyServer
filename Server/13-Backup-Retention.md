# 13 - Backup retention

`~/backups` holds ad-hoc copies taken before changes (DB dumps, configs, firewall rules, `update-project.sh` runs). Owner decision 2026-12-23: delete what is older than 30 days, always keep the newest per kind.

| Part | What |
|---|---|
| Rule | an entry is deleted when its newest mtime is older than 30 days and it is not the newest of its kind; kind = first word of the name (leading dots and a `YYYYMMDD-HHMMSS-` stamp dropped, split at `-` `_` `.`: `pre-sonarr-…` and `pre-qbit-…` are kind `pre`, `dt-….dump` is `dt`, `seerr-….tgz` is `seerr`); in a `YYYY-MM-DD[-suffix]` folder each child is a unit and its name is the kind |
| Areas | one run each: `~/backups` top level, `pre-update/` (date folders), `jellyfin/`, `seerr/`, `movie-downloads/` (old `.env` and config copies, moved out of the repo tree `Docker/Movie-Downloads/backups/`, mode 700); never touched: `fastpi-restic`, `decommissioned` |
| Script | `Docker/_global/scripts/prune-backups.sh [--dry-run] <root> [name-to-skip …]` (`KEEP_DAYS`, default 30; same script as fastpi); no symlinks followed, stays on the filesystem, only units directly below the root |
| Timer | `beefy-backup-retention.timer` daily 04:42 Europe/Zurich (maintenance window, `9-Night-Schedule.md`), `Persistent=false`; service as root (some backups belong to container uids) from `/usr/local/sbin/beefy-prune-backups` |
| Install | `Server/13-Backup-Retention/install.sh` |
| What would it do | `sudo /usr/local/sbin/beefy-prune-backups --dry-run ~/backups pre-update jellyfin seerr movie-downloads fastpi-restic decommissioned` |
| Test | `Docker/_global/scripts/test_prune_backups.sh` |
