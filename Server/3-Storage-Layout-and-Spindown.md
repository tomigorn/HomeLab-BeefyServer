# Storage Layout & HDD Spindown

Full storage design for **beefy** and how the 28 TB HDD is kept asleep almost all
of the time.

> **Supersedes the earlier "SSD as cache for HDD" (bcache) approach.** For a
> spin-down-first media server, a block cache (bcache/dm-cache) is the *wrong* tool:
> it keeps the HDD structurally in the I/O path (cache misses, metadata eviction, and
> writeback flushes all wake it), and writeback couples the HDD's integrity to the
> cache SSD. We use **mergerfs tiering** instead — independent filesystems unioned into
> one mount — so the HDD is a self-contained archive the system only touches for an
> actual cold-content read.

> ⚠️ **This process wipes all data drives.** Only the NVMe OS disk is left untouched.

## Storage — current state (2026-10-28)

| Branch | Disk | Size | Role | mergerfs minfreespace |
|---|---|---|---|---|
| `/srv/.disks/ssd-hot` | 870 QVO 8 TB `…A00268B`, ext4, `-m 0` | 7.2 TiB | hot tier, first | 1479G (20 %) |
| `/srv/.disks/ssd-hot2` | 870 QVO 8 TB `…909892P` (ex-audio, added 2026-10-28), ext4 label `ssd-hot2`, `-m 0` | 7.2 TiB | hot tier, second | 1479G (20 %) |
| `/srv/.disks/hdd-cold` | Exos 30 TB `…K1S05Y9M`, xfs | 27.3 TiB | cold tier | 2800G (10 %) |

- Pool `/srv/video` = `ssd-hot : ssd-hot2 : hdd-cold` in `/etc/fstab`, `category.create=ff`: new files go to the first branch with more free than its minfreespace. Existing data never moves by itself. Branches can be changed live: `sudo setfattr -n user.mergerfs.branches -v '<list>' /srv/video/.mergerfs` (+ the same list in `/etc/fstab`).
- **Branch order** (2026-11-17, owner): `beefy-branch-order.timer` (every 15 min, 2 min after boot) puts the emptier SSD first in both views (`/srv/video`, `/srv/dlpool`), runtime only via the xattr: swaps the two SSDs when the first is fuller by more than 2 points (`1 − f_bavail/f_blocks`), the HDD always last. statvfs of the SSDs only, the HDD is never touched; logs only a swap. Install `sudo ./install-branch-order.sh`; log `journalctl -u beefy-branch-order`; state `beefy-branch-order --check`; tests `./test_beefy_branch_order.py`; check `host.branch-order`. Off: `sudo systemctl disable --now beefy-branch-order.timer` (fstab order returns at the next mount).
- **Download view** `/srv/dlpool` (2026-11-17, owner): a second mergerfs mount of the same branches with the pool's options (`fsname=mergerfs-dl`), at idle I/O class, for SABnzbd, qBittorrent and clamav-queue, so streams win the disks. `sudo ./install-dlpool.sh` (fstab line built from the pool's, refuses when the pool's live `category.create` is not in fstab; tests `./test-install-dlpool`). Why, numbers, rollback: `Docker/Movie-Downloads/README.md` "Disk priority".
- Hardlinks after an overflow work: a download created on ssd-hot2 or the HDD gets its library hardlink on the same branch (mergerfs clones the folder there; tested 2026-10-28 with 2 and 3 branches).
- `tier-move`, `tier-report` and the promoter take `HOT` as a space-separated list of hot branches (default both SSDs): demote drains a title from all of them, promote lands on the first with room (above minfreespace), the report shows each branch. The nightly subtitle-check scans both; `host.idle-disks` and `md.subtitle-scan-branches` in the post-update check guard the idle watcher disks and the scan units.
- "% used" everywhere (bar, mover, alerts, mergerfs) = `1 − f_bavail/f_blocks` per branch; "SSD" = both SSDs together.
- **SSD rebalance** (`ssd_rebalance.py`, first run 2026-11-17, ssd-hot 80 % → ~46 %, ssd-hot2 11 % → ~46 %): moves whole titles (movie folder, TV season) from the fuller SSD to the emptier one, each file with every hardlink of its inode at the same relative paths, so pool paths and links stay. Copy → verify read back → link into place → source unchanged? → delete; journal `/var/lib/ssd-rebalance/journal.json` for a kill or power cut. Skips open, < 24 h old and conflicting titles; pauses while Jellyfin plays, 03:50–04:50 and while the mover runs; takes the media lock per title; stops within 2 % or at 75 % on the target. Idempotent.

| Step | Command (beefy) |
|---|---|
| Plan | `sudo ./ssd_rebalance.py --dry-run` |
| Run / resume | `sudo install -D -m755 ssd_rebalance.py tier_helper.py -t /usr/local/lib/ssd-rebalance/ && sudo systemd-run --unit=ssd-rebalance -p IOSchedulingClass=idle -p Nice=10 -p TimeoutStopSec=900 -p RuntimeMaxSec=86400 /usr/local/lib/ssd-rebalance/ssd_rebalance.py` |
| Progress | `tail /var/log/ssd-rebalance.log` |
| Stop (safe, rolls back the current file) | `sudo systemctl stop ssd-rebalance` |
| Tests | `./test_ssd_rebalance.py` |

| Limit | Value | Where |
|---|---|---|
| Mover starts / stops | SSD tier ≥ 70 % → ≤ 60 % | `/etc/beefy-mover.conf` |
| Media lock wait per file | 600 s (`TIER_LOCK_WAIT`), so the mover alternates with other media jobs during a download wave | `/etc/beefy-mover.conf` |
| Mover takes | titles nobody played and nobody added for 30 days; from 75 % also > 7 days | same |
| Hard stop SSD | each SSD keeps 20 % free for new files (mergerfs) | fstab |
| Hard stop HDD | 2800G free (mergerfs) | fstab |
| Soft stop downloads/imports | pool free < 5758 GiB: Radarr/Sonarr refuse imports, SABnzbd pauses, qBittorrent held | Movie-Downloads README "Storage limits" |
| Alerts (fastpi) | SSD ≥ 80 %, HDD ≥ 80 % warn / ≥ 90 % critical, mover failed/not run, overflow, verify failures | HomeLab-FastPi `Docker/grafana/README.md` |
| Seerr bar | SSD green < 70, yellow 70-80, red ≥ 80; HDD 80/90 | `Docker/Seerr/README.md` "Indexer bar" |
| hd-idle | HDD parks after 20 min (1200 s, since 2026-12-23; 5 min 2026-11-18 to 12-23) | `/etc/default/hd-idle` |
| Retention (deletion on since 2026-11-16) | SSD 30 days → HDD → temporary titles' files deleted at day 90 (HDD > 85 %: earlier, down to 80 %); the mover does the moves, `retention-delete` (04:31) deletes | `Docker/Movie-Downloads/README.md` "Storage retention" |

### The mover (§5, built 2026-10-28)

| Part | What |
|---|---|
| `beefy_mover.py` → `/usr/local/sbin/beefy-mover` | timer 04:00 (+≤5 min); below 70 % it exits without touching the HDD. Reads Jellyfin (LastPlayedDate of every user over the title's movie/episodes) and Radarr `movieFile.dateAdded` / Sonarr newest `episodeFile.dateAdded` once at the start; an API down, no user, or < 90 % of the SSD videos known to Jellyfin → nothing moves (fails closed). Unit = movie folder / whole series folder, oldest last use first. Skips hardlinked (seeding), open, changed < 24 h, `.partial~`, pinned (`/etc/beefy-mover-pins`) |
| Bounds | `tier-move --until`: no file starts that would not finish by 04:40 (from 75 % SSD fill: 05:50, `DEADLINE_FULL`, the rest of the 04:00–06:00 mover window) at 1.5 × its size over the rate measured in the run (`RATE_MIB_S` 80 before the first file; measured copy + verify: see "Mover speed 2026-12-18"); it stops between files, the title's rest moves next night; ≤ 600 GiB per run; HDD keeps 10 %; 2 h hard stop |
| Half-moved title | stays whole: each file is on an SSD or on the HDD at the same `/srv/video` path, Jellyfin/Sonarr see no change |
| `tier-move` + `tier_helper.py` (`/usr/local/sbin/tier-helper`) | per file: rsync -aHAX (≈ 195 MB/s cap) into `<dst>/.tier-staging/`, fsync, page cache dropped, compare read back from disk, source (inode, size, ctime) unchanged, atomic rename into place, fsync of the destination dirs, then delete the source (no UPS: a power cut never leaves the only copy unnamed). Before moving, `tier-helper recover` handles staging leftovers: original still on another branch = removed, only copy = put in place, anything unclear = kept in `<dst>/.tier-recovered/` (counted in `beefy_mover_staging_orphans`). Sidecars stay on the SSD. The compare reads the SSD source and the HDD copy at the same time (the HDD sets the pace). Exit 3 = media lock busy (only without `--until`), 4 = source changed (both skipped, tried next night), 6 = time limit (stopped between files, also when the lock stayed busy until then). Every exit after the first copy prints `tier-move: totals: N file(s), B bytes`. New dirs on the HDD get the permission bits of the SSD dir and the setgid bit from their parent (the unit's `RestrictSUIDSGID=yes` refuses a chmod with setgid) |
| Lock | `/run/lock/beefy-media.lock`, shared by tier-move (mover, promoter, manual) and the import checks (original-audio, language-block, quality-block, phone-fetch: `flock -w 1800`); tier-move takes it per file; after a file it pauses 2 s only when another job is blocked on it (`/proc/locks`), so that job gets in. With `--until` it waits for the lock as long as the next file still fits, else `TIER_LOCK_WAIT` (600 s, manual runs) |
| I/O class | best-effort 7 (since 2026-12-18; idle before) |
| Fixes 2026-12-17 | EPERM on every new HDD dir since 2026-10-28 (`clone_dirs` chmod 2775 under `RestrictSUIDSGID`): each title failed once per new dir, 17 failures, 0 moved the last 3 nights, 20 HDD dirs left 2755 (repaired to the SSD's 2775). 04:01–04:52 overrun: the whole-title estimate (1.5 × size / 200 MiB/s) vs 23 MB/s real (HDD 80 % busy with imports that spilled onto it, mover at idle I/O) and the lock held for the whole title |
| Mover speed 2026-12-18 | see the table below |
| Night slot (2026-12-18) | `beefy-mover-night.timer` 00:35 → `beefy-mover --night-slot`: only while beefy is up anyway (night downloads, a stream; a timer never wakes it from S5), only from 75 % SSD (`NIGHT_SLOT_START_PCT`, else it exits before the API reads, HDD untouched, `mover.prom` kept), no file that would end after 03:45 (`NIGHT_SLOT_DEADLINE`). Same rules and guards as the 04:00 run. Why: see "Capacity 2026-12-18". Off: `sudo systemctl disable --now beefy-mover-night.timer` |
| Duplicates | `beefy_mover_duplicates` = videos at the same path on an SSD and the HDD, counted again after the moves (a move overwrites the HDD copy with the verified one and deletes the SSD copy); the log names up to 10 (`on both an SSD and the HDD: …`). Before 2026-12-18 it was counted before the moves only: the catch-up run resolved the one duplicate but the metric kept saying 1 until the next run |
| Output | `journalctl -u beefy-mover` (summary: titles moved = completed + in progress, files, bytes, MB/s); `/var/lib/beefy-mover/mover.prom` (fastpi alerts + morning digest): `moved_titles` (any file moved), `completed_titles`, `partial_titles` (stopped between files, rest next night), `moved_files`, `moved_bytes` (real bytes, also of partly moved titles), `duration_seconds`; `/var/lib/beefy-mover/smart-cycles.log` (HDD Start_Stop / Power_Cycle per night, to compare spin-ups per boot) |

```bash
sudo beefy-mover --plan                                    # every title in move order: size, last played, added, skip reason
sudo beefy-mover --dry-run --no-deadline                   # what tonight would move
sudo beefy-mover --only "media/movies/X (2020) [tmdbid-1]" # move one title now (file guards stay, dates ignored)
./test_beefy_mover.py && ./test_tier_helper.py && ./test-tier-move
```

Pause it: `DRY_RUN=1` or `MAX_MOVE_GIB=0` in `/etc/beefy-mover.conf`. Install/update: `sudo bash 3-Storage-Layout-and-Spindown/install-mover.sh`.

#### Mover speed 2026-12-18

Night 2026-12-18 04:04–05:48: 16 files, 121 GB in 104 min = **19 MB/s**; "The Boys" stopped at the deadline, the summary said "0 moved" (a partly moved title was not counted).

| Cause (evidence) | Share | Fix |
|---|---|---|
| Idle I/O class: the HDD was 75–80 % busy (sar) reading 100–160 MB/s for the import wave (3690 download files had spilled onto the HDD) through `/srv/video` at best-effort; mq-deadline serves idle only when nothing else waits, the mover wrote 20–30 MB/s. Test with one best-effort reader on the HDD: idle 8.5 MB/s (14.8 GB in 29 min, the read back stalled under 1 MB/s while the reader ran), best-effort 23 MB/s (11.2 GB in 8 min) | main | `IOSchedulingClass=best-effort`, priority 7 (owner 2026-12-18); copy still capped by `TIER_BWLIMIT` |
| Media lock: the 04:20 original-audio sweep held it 04:26–04:37; the mover gave up after 600 s and skipped the rest of "Money Heist"; one 4.5 GB file took 13 min | ~20 of 104 min | with `--until` the wait lasts as long as the next file fits; a lock busy until the deadline is a time-limit stop, not a skip |
| 2 s pause after every file | 30 s | only when a job is blocked on the lock (`/proc/locks`) |
| Verify reads the HDD copy back in full (doubles HDD work) | half the HDD time | kept (only a read back from disk proves the HDD copy; rsync's checksum covers the stream, not the platter); SSD source and HDD copy now read at the same time |
| Rate estimate (1.5 × size at the run's rate) | ~1 min | none needed: it stopped 05:48 before a 7.9 GB file that would have ended after 05:50 |

Quiet HDD (11.8 GB, service hardening via `systemd-run`, idle class): copy 130 MB/s, read back 133–264 MB/s, 62 MB/s per file. Catch-up run with the fixes (10:11–11:10, import wave running): 35 files, 205 GB (Money Heist completed, The Boys in progress) at **58 MB/s**, 0 failed, SSD 79.4 → 78.1 % (downloads kept landing); moved files open under `/srv/video` in Jellyfin and Sonarr.

#### Capacity 2026-12-18

| Figure | Value |
|---|---|
| SSD tier | 2 × 7.3 TB, 78.1 % used; mergerfs limit 80 % = ~0.3 TB left; target 60 % = 2.8 TB to move |
| Imports (Radarr + Sonarr history) | 2026-12-08 to 12-14: 12-147 GB/day (≈ 60); 12-15 to 12-17: 505, 1191, 1179 GB/day (Sonarr backfill: Black Clover, Diplomatische Beziehungen S01-04, …) |
| Still queued | Sonarr 202 items, 5.5 TB (night categories) |
| Mover per night | 04:00-05:50 at 58 MB/s (HDD busy) ≈ 380 GB; ≤ 600 GiB cap |
| Night slot | 00:35-03:45 ≈ 190 min ≈ 650 GB more at the same rate: ≈ 1 TB/night together |
| Movable | 258 titles, 6.4 TiB eligible (`--plan`); 76 titles, 4.1 TiB held back (played or added in the last 7 days, changed < 24 h) |
| On the HDD from the downloads | `hdd_overflow_files` 2120 = SABnzbd job folders in `usenet/incomplete` (1.7 GB, made at grab time while the SSDs sat at their limit); their articles land on the SSD again once it has room (`ff`) |

Result: during a backfill the inflow (≈ 1.2 TB/day) is larger than any mover window, so downloads spill onto the HDD until the queue is through (≈ 5 nights). The night slot roughly matches that rate; normal weeks (≈ 60 GB/day) need the 04:00 run only.

Applied 2026-12-18 (owner yes): SABnzbd `incomplete` on the NVMe, details in `Docker/Movie-Downloads/README.md` "SABnzbd scratch on the NVMe". Options not applied (need the owner, storage rules: pool changes need a yes):

| Option | Effect | Cost / risk |
|---|---|---|
| **Applied 2026-12-18:** SABnzbd `incomplete` on the NVMe (`/srv/scratch/sabnzbd`, `/`, 683 G free) | articles and RARs (≈ 2 × each download) no longer written to the pool SSDs; unpack still writes the final file into `usenet/complete` on the pool | NVMe space during a backfill (one job at a time: ≤ 2 × the largest job); SABnzbd folder change + a bind mount; no pool change |
| Lower `minfreespace` on the SSDs (20 % → 15 %) | ~0.7 TB more SSD before the spill | a pool change (needs a yes); QVO write speed drops when nearly full |
| Mover thresholds 70/60 → lower | none during a backfill (the mover is time-bound, not threshold-bound) | more HDD wakes in normal weeks |

Alert: `BeefyNvmeLow` (fastpi `Docker/grafana/prometheus/rules/beefy-storage.yml`) warns below 250 GB free on the NVMe; the figures `beefy_nvme_size_bytes` / `beefy_nvme_avail_bytes` come from `Docker/Seerr/scripts/indexer-usage.py` (`storage.prom`, statvfs of `/srv/scratch/sabnzbd`). SABnzbd itself pauses below 150 GB (`download_free`).

Order stays oldest last use first (LRU, like any cache eviction): sorting by size or small titles first would put newer titles on the HDD while older ones stay hot. A big title does not block the night: each file moves atomically, a stop between files leaves the title whole under `/srv/video`, the rest goes first next night; the bytes freed per night are the same.

---

## 0. Status — as-built (2026-06-17)

**LIVE on beefy now** (built via `3-Storage-Layout-and-Spindown/setup-storage.sh`; see Appendix A for captured proof):

- ✅ Three data drives wiped (incl. old bcache/LVM signatures), GPT-partitioned, formatted:
  ext4 `ssd-hot`, ext4 `audio`, xfs `hdd-cold`.
- ✅ Mounted by **UUID** via the managed `/etc/fstab` block; mergerfs pool `/srv/video`
  reports **35 TB** (8 TB hot + 27 TB cold). The 7.3 TB audio SSD was retired 2026-07-03.
- ✅ Spin-down: **`hd-idle` active + enabled**, parking only the cold HDD by serial after
  20 min (owner 2026-12-23: longer than the 15 min idle power-off, because unmounting a parked HDD at shutdown spins it up again, a second start per wake; 5 min 2026-11-18 to 12-23) (`-s 1 -i 0 -a /dev/disk/by-id/ata-ST30000NM004K-3RM133_K1S05Y9M -i 1200`).
- ✅ `smartd` active (HDD `-n standby`), `fstrim.timer` enabled, `user_allow_other` set.
- ✅ **Spin-state logger active** — checks via `smartctl` every minute, logs to
  `/var/log/hdd-spinstate.log` **only on state change**, rotates at 15k lines (§11).

**Fixes applied during build (for the record):**
- First mount attempt failed because `commit=60` is an **ext4-only** option that XFS rejects
  → removed; the cold tier mounts with `noatime` only.
- `setup-storage.sh` gained a re-runnable **`--configure`** mode (mounts/services without
  re-wiping) used to recover from that failed mount.
- hd-idle initially never spun the drive down: `-a` was given the by-id **basename**, which
  hd-idle can't resolve to a device, so it silently applied its default (never spin down).
  Fixed to the **full `/dev/disk/by-id/...` path** + `-s 1` (runtime symlink resolution).
- `hdparm -C` returns `unknown` on this HAMR Exos → the spin-state logger uses `smartctl`.

**PLANNED — not yet implemented** (later migration phases): the tiering **mover** (§5), the
Docker mount-ordering drop-in (§6), **promote-on-detail-view** (§7), integrity/backup (§9),
Samba shares, and the remaining services (download/seed stack, Jellyfin). Ownership of
`/srv/video` is still `root:root` — set per service when wired.

> **Update 2026-07-03 — audio tier REMOVED.** The `/srv/audio` tier has been **retired**: its
> content was deleted and the tier is removed from the storage config. This commit narrows
> `setup-storage.sh` to the video pool only (it no longer provisions, mounts, or references the
> audio SSD). Apply the one-time **live** removal on beefy as root:
>
> ```bash
> sudo umount /srv/audio
> sudo sed -i '\#[[:space:]]/srv/audio[[:space:]]#d' /etc/fstab   # drop the audio fstab line
> sudo rmdir /srv/audio                                          # remove the empty mountpoint
> sudo systemctl daemon-reload && sudo mount -a                  # must NOT re-add /srv/audio
> ```
>
> **2026-10-28:** this SSD is the second hot branch `ssd-hot2` now (top of this doc).
>
> The former **audio SSD** (Samsung 870 QVO 8 TB, serial `…909892P`, UUID `9a2d3432…`) becomes
> an **unused spare** — still installed and SMART-monitored, but **not wiped, mounted, or
> referenced by `setup-storage.sh`**. Its ext4 filesystem is left intact (nothing wiped), so
> re-adding it later is trivial. The **video pool (`/srv/video` = mergerfs of `ssd-hot` +
> `hdd-cold`, since 2026-10-28 `ssd-hot` + `ssd-hot2` + `hdd-cold`) and the entire spin-down stack are unaffected.**
>
> ⚠️ **All `/srv/audio` content elsewhere in this doc is now historical** — §2 (audio-SSD row),
> §3 (audio mount line), §8C, §13.1 / §13.2 / §13.8 (Lidarr / Readarr / Audiobookshelf + audio
> paths), §14.0 / §14.3 (audio ownership, categories, e-books), and the Appendix — describe the
> removed tier and **no longer apply**. Audiobookshelf will never move to beefy (owner decision
> 2026-10-23); it stays on fastpi. (beefy hibernates S5 + WoL, so an empty `docker ps`
> while idle is normal.)

---

## 1. Goals (in priority order)

1. **The 28 TB HDD sleeps almost always** — only a genuinely cold video read wakes it.
2. **No wait when starting playback** for the common case.
3. **One unified namespace** (`/srv/video`) for apps and the network share — they never
   see the SSD/HDD split.
4. Best-practice mounts: `/srv`, UUID-based, ordered before Docker.

---

## 2. Hardware & roles

| Device (role) | Size | Type | Purpose |
|---|---|---|---|
| NVMe (`nvme0n1`) | 1 TB | Samsung 970 EVO | OS root + Docker + **all container config/state and DBs** |
| Audio SSD (`sdX`) | 8 TB | Samsung 870 QVO (SATA) | ~~`/srv/audio` — audiobooks / music / future cloud~~ **RETIRED 2026-07-03 (see §0)** — now an unused spare |
| Hot SSD (`sdX`) | 8 TB | Samsung 870 QVO (SATA) | mergerfs **hot tier** of the video pool |
| Cold HDD (`sdX`) | ~28 TB | Seagate ST30000NM004K (HAMR Exos, SATA/AHCI) | mergerfs **cold tier** of the video pool |

Notes:
- The two 870 QVO SSDs share an **identical model string** — always identify by **UUID
  or serial**, never by `/dev/sdX` (which can reorder across reboots).
- 870 QVO is **QLC**: ~2,880 TBW endurance per 8 TB. Sustained writes drop to ~80 MB/s
  once the SLC cache fills (a *speed* limit, not a longevity problem). The **former audio SSD was
  read-dominant**; the **hot SSD is not** (it absorbs downloads + prefetch copies + mover
  rewrites) — still fine for ~a decade.
- The cold HDD is a **new HAMR platform**: spin-up/ready is ~15–30 s, not the ~8 s of
  classic drives. Controller is native **Intel AHCI** (not USB), so software standby works.

**Concrete assignment (bound to drive serial — re-cable to any SATA slot freely):**

| Role | Drive serial (`/dev/disk/by-id/...`) |
|---|---|
| Hot SSD (with cold HDD) | `ata-Samsung_SSD_870_QVO_8TB_S5SSNF0WA00268B` |
| Audio SSD | `ata-Samsung_SSD_870_QVO_8TB_S5SSNF0W909892P` |
| Cold HDD | `ata-ST30000NM004K-3RM133_K1S05Y9M` |

Nothing references `/dev/sdX` or a SATA port: drives are wiped/partitioned by `by-id`
serial, mounted by filesystem `UUID`, and hd-idle/smartd target the HDD by serial. See
`3-Storage-Layout-and-Spindown/setup-storage.sh`.

---

## 3. Final mount layout

```
/                       nvme0n1p2   ext4               OS, Docker, container config/state + DBs
# /srv/audio            <audio-ssd> ext4  noatime      REMOVED 2026-07-03 (audio tier retired — see §0)
/srv/.disks/ssd-hot     <hot-ssd>   ext4  relatime     mergerfs hot branch
/srv/.disks/hdd-cold    <cold-hdd>  xfs   noatime             mergerfs cold branch
/srv/.disks/ssd-hot2    <hot-ssd-2> ext4  relatime     mergerfs hot branch (added 2026-10-28)
/srv/video              mergerfs    union(ssd-hot, ssd-hot2, hdd-cold)   <-- apps + Samba use THIS
```

- **`noatime` is the load-bearing spin-down option** on the cold tier — it stops reads
  from writing an access-time back to the disk. Note: `commit=N` is an **ext4-only**
  option; XFS rejects it (it broke the first mount attempt). XFS has no equivalent flag,
  and on an idle read-only cold disk there's nothing to flush anyway, so `noatime`
  suffices (optional `logbsize=256k` would batch log writes if ever needed).
- `relatime` on the **hot SSD** so the mover can tell what was recently watched.
- Cold tier is **xfs** (handles very large volumes / large files / fsck time better, and
  delayed-logging coalesces metadata writes).
- Apps and Samba **only ever use `/srv/video`** — never the raw branches.

---

## 4. Build steps

> **These steps are implemented and automated by `3-Storage-Layout-and-Spindown/setup-storage.sh`** (which is how
> the live system was built). Run it as root: `sudo bash 3-Storage-Layout-and-Spindown/setup-storage.sh --provision hot|hot2|cold ...` wipes and
> formats only the named blank drives (refuses a mounted, partitioned or labelled drive; the serial is typed back per drive; tests `./test-setup-storage`), then `sudo bash 3-Storage-Layout-and-Spindown/setup-storage.sh --configure` to (re)apply mounts/services
> without wiping. The drive serial→role assignment and all options are baked into that script.
> The manual steps below explain what it does and why.

### 4.1 Identify drives by stable ID

```bash
lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT,MODEL,SERIAL
ls -l /dev/disk/by-id      # stable, serial-based names — use these in scripts
sudo blkid                 # UUIDs (for fstab)
```

Record the **serial → role** mapping before doing anything destructive (both SSDs have
the same model string, so serial is the only safe discriminator).

### 4.2 Wipe old signatures (bcache / LVM)

The drives currently hold old signatures (`LVM2_member`, `bcache`). A plain `mkfs` does
**not** remove a bcache superblock — it can be re-claimed on reboot. Wipe explicitly:

```bash
# For each data drive and partition (use by-id paths!):
sudo wipefs -a /dev/disk/by-id/<...>          # clears FS/RAID/bcache/LVM signatures
# belt-and-suspenders for bcache:
sudo dd if=/dev/zero of=/dev/disk/by-id/<...> bs=1M count=16 conv=fsync
```

### 4.3 Partition & format

```bash
# One GPT partition per data drive (align to 1 MiB; tools default to this):
sudo parted -s /dev/disk/by-id/<hot-ssd>   mklabel gpt mkpart primary 0% 100%
sudo parted -s /dev/disk/by-id/<cold-hdd>  mklabel gpt mkpart primary 0% 100%

sudo mkfs.ext4 -L ssd-hot /dev/disk/by-id/<hot-ssd>-part1
sudo mkfs.xfs  -L hdd-cold /dev/disk/by-id/<cold-hdd>-part1
```

### 4.4 Mount via systemd (ordering is safety-critical)

Mount by **UUID** via `/etc/fstab` (systemd turns every line into a `.mount` unit). The branches
carry `nofail` and a device timeout so a missing disk never drops the headless box into emergency
mode; Docker is gated on the pool by a drop-in instead — see §6 for why this matters.

`/etc/fstab` example:

```fstab
UUID=<hot-uuid>     /srv/.disks/ssd-hot   ext4  relatime,nofail,x-systemd.device-timeout=30s   0 2
UUID=<cold-uuid>    /srv/.disks/hdd-cold  xfs   noatime,nofail,x-systemd.device-timeout=30s    0 2
```

```bash
sudo mkdir -p /srv/.disks/ssd-hot /srv/.disks/hdd-cold /srv/video
sudo systemctl daemon-reload
sudo mount -a
```

### 4.5 Install & configure mergerfs

```bash
sudo apt install -y mergerfs
```

`/etc/fstab` mergerfs line (branches: hot first so reads/creates prefer SSD):

```fstab
/srv/.disks/ssd-hot:/srv/.disks/hdd-cold  /srv/video  fuse.mergerfs  \
  defaults,nofail,allow_other,cache.files=partial,dropcacheonclose=true,\
category.create=ff,minfreespace=50G,moveonenospc=true,statfs=base,\
fsname=mergerfs,x-systemd.requires=/srv/.disks/ssd-hot,\
x-systemd.requires=/srv/.disks/hdd-cold  0 0
```

Key options and why:
- **`category.create=ff`** with the SSD branch listed first → all new writes (downloads)
  land on the **SSD**; `moveonenospc=true` spills to HDD only if the SSD genuinely fills.
- **Read** is first-found → a file present on SSD is read from SSD; the HDD is touched
  only for files that exist *only* on the cold branch.
- **`statfs=base`** so qBittorrent/SABnzbd free-space checks aren't confused by aggregated
  free space (otherwise downloads can refuse/misreport).
- Large attr/entry/readdir caches (defaults are fine; tune up given 61 GB RAM) reduce
  *repeat* HDD wakes from browsing.

### 4.6 FUSE prerequisites for containers

```bash
# Allow non-root containers to read the FUSE mount:
sudo sed -i 's/^#user_allow_other/user_allow_other/' /etc/fuse.conf

# Mount propagation so a mergerfs remount reaches running containers:
sudo mount --make-rshared /
```

In Docker, bind-mount `/srv/video` into containers with **`bind-propagation: rslave`**.

### 4.7 Spin-down stack

```bash
sudo apt install -y hd-idle smartmontools
```

- **`hd-idle`** parks the cold HDD after ~20 min of *actual* zero I/O (preferred over
  `hdparm -S`, whose firmware APM timer some Exos ignore; hd-idle watches
  `/proc/diskstats`). Target **only the cold HDD**, and pass the **full
  `/dev/disk/by-id/...` path** to `-a` (a bare basename won't resolve → hd-idle silently
  applies its default of *never spin down*); add `-s 1` for runtime symlink resolution.
- The drive's **write-back cache is on**, so `fsync`/journal FLUSH commands wake a parked
  drive — this is why writes to the cold tier are *batched* by the mover (§5).
- **`smartd -n standby`** so SMART polls don't wake it; schedule self-tests off-standby.
- **`fstrim.timer`** weekly on all three SSDs (do **not** use the `discard` mount option):
  ```bash
  sudo systemctl enable --now fstrim.timer
  ```
- **Exclude the cold branch from everything that walks files:** `updatedb`/`mlocate`
  PRUNEPATHS, scheduled Plex/Jellyfin deep scans (prefer inotify or schedule into the
  mover window), Portainer/Glances/Scrutiny disk-usage walks, and backup nightly scans.

---

## 5. Tiering mover (nightly systemd timer)

Keeps the SSD hot tier as the *active working set* and demotes cold content to the HDD.

> **The "mover window" = nightly `04:00–06:00` (DECIDED).** This is the single batched period when
> the HDD is allowed to wake: demotion runs here, and **every other HDD-waking task** (Jellyfin /
> Bazarr / arr deep rescans, the §9 integrity hash scan, bulk renames) is scheduled into the *same*
> window so the drive wakes **once per night** instead of being trickle-woken all day. Every
> "schedule it into the mover window" reference elsewhere in this doc means this 04:00–06:00 slot.
> The mover is built (2026-10-28, "Storage — current state" at the top); the promoter is built and armed (2026-12-03, §7), its detail-view trigger is not.

- **Demotes** large video files SSD → HDD when old / not-recently-accessed and the SSD is
  filling. Paths in `/srv/video` **never change** when a file moves between tiers.
- **Crash-safe (no UPS):** copy → `fsync` → verify → **then** delete the source. A power
  cut mid-move leaves the original intact.
- **Cross-tier moves are copy+verify+delete**, never `rename` (mergerfs `rename` across
  branches returns `EXDEV`).
- **Skips open files** (in playback or actively seeding) and runs demotions in a **tight
  batched window** (then `sync` + idle) so journal/FLUSH activity doesn't trickle-wake the
  HDD all night.
- **Pin list** (keep-on-SSD) for favorites.
- **Seeding torrents are pinned to SSD** — sustained seeding reads fundamentally conflict
  with spin-down; demote only after seeding stops (ratio/time cap reached).
- **Never demotes sidecars** (`.nfo`, posters, subtitles) — they stay on the SSD branch so
  the directory skeleton is SSD-represented and browsing mostly avoids the HDD.
- **arr download dir and library live on the same branch/tree** so hardlink-based atomic
  imports work (cross-branch falls back to full copies).

---

## 6. Boot-order safety (the most dangerous failure mode)

If Docker starts **before** mergerfs is mounted, a container bind-mounts an **empty**
`/srv/video` — and an *arr app can then mark the entire library "missing" and delete
entries. Prevent it:

- A `docker.service` drop-in (`10-require-srv-video.conf`, spec in §14.2-F) with
  `RequiresMountsFor=/srv/video`, `Requires=srv-video.mount` and `After=srv-video.mount`, so
  **Docker refuses to start** ("dependency failed") if the pool isn't up.
- The fstab lines carry `nofail` + `x-systemd.device-timeout` (§4.4, §4.5): a missing disk no
  longer blocks the boot in emergency mode (no ssh on a headless box). That is safe **only**
  because of the drop-in; never use `nofail` on these mounts without it.
- Recovery after a failed boot: fix the disk, `sudo mount -a`, `sudo systemctl start docker`.

---

## 7. Promote-on-detail-view (instant cold play, HDD stays asleep)

| Today (2026-12-03) | |
|---|---|
| Engine | `beefy_promoter.py`, service `beefy-promoter`, loopback `127.0.0.1:9002`, armed (`DRY_RUN=0` in `/etc/beefy-promoter.conf`) |
| Caller | retention-delete 04:31 (`Docker/Movie-Downloads/README.md` "Storage retention"): the season played in the last 24 h and the next, series only, none after 04:40, waits for the copies until 04:44 |
| Tier | by the video files (tier-move's list): cold when one video is only on the HDD, "already hot" when all are on an SSD; sidecars the mover left on the SSD and own phone versions (`… - Phone 1080p.mkv`, kept on the HDD on purpose) don't count; `tier-move promote` copies only the cold videos and leaves both where they are |
| Refused | all videos already on an SSD, no video files, rate limit 6/h, same path within 1 h |
| Keep awake | while a copy is queued or running: `beefy-keep-awake on promoter` (own hold, never the shared file), off when the queue is empty, after a failed copy and on exit (`ExecStopPost` for a crash) |
| Not built | the detail-view trigger below; films are never promoted |

The naive "stream from HDD while copying to SSD" does **not** spin the drive down mid-film:
the player's open file handle stays bound to the HDD branch for the whole session. The fix
is **pre-promotion** — copy the title to SSD *before* the user presses play:

- **Trigger on the media server's detail page** (when you open a movie and read its
  synopsis). Because the copy finishes before play, the player opens the file and mergerfs
  serves it **from SSD from the first byte** — the HDD spun up during browsing, then parks,
  and **playback never touches the HDD.**
- **Distinguish detail-view from grid-scroll** (both read artwork): a `fanotify` watcher
  fires only on a *burst* of reads from one folder (poster + backdrop + logo + media-info
  within ~2 s = detail view; a single small thumbnail = grid tile). Debounced, cold-only.
  Alternative: a Jellyfin webhook/plugin on the item-page `PlaybackInfo` request.
- **Atomic copy:** write to a temp name on the SSD branch, `fsync`, then `rename` into
  place — the player never opens a half-copied file.
- **Fallback:** if the user plays before the copy finishes, that session stays HDD-bound
  (rare, acceptable); the promotion still completes so the *next* play is hot.
- Also pre-promote predictable next watches (next unwatched episodes of an in-progress
  series, watchlist).

Realistic copy throughput: the QVO write cliff caps sustained SSD writes at ~80 MB/s, so a
50 GB title is ~7–10 min (still far faster than ~7 MB/s playback).

---

## 8. Access scenarios (documented behavior)

**A. Hot movie (already on SSD):** media server reads from SSD; **HDD never touched,
stays asleep; instant start.**

**B. Cold movie (promote-on-detail-view, §7):** browsing the detail page copies it to SSD;
by the time you press play it's hot → instant, HDD parks. Without pre-promotion, a truly
cold play keeps the HDD awake for that film.

**C. Audiobook / music:** not on beefy (audio tier retired 2026-07-03; Audiobookshelf stays on fastpi).

**D. New download:** downloader writes into `/srv/video`; mergerfs places it on the **SSD
hot branch** → fast writes, **HDD stays asleep during downloading**; the mover demotes it
later once cold (and not seeding).

**E. `ls -la /srv/video` (root):** root entries are top-level dirs whose skeleton lives on
the SSD branch → served from SSD + cache, **HDD not spun up**. (A deep `ls -la` into a cold
file's folder can `stat` that file and wake the HDD once, then served from cache.)

> **Cache nuance:** "served from cache" here means the **metadata** caches — mergerfs's
> attr/entry/readdir caches and the kernel dentry/inode cache — which persist and absorb *repeat*
> `stat`/`readdir` traffic so browsing rarely re-wakes the HDD. It does **not** mean cold file
> **data** stays resident: `dropcacheonclose=true` (§4.5) deliberately drops a file's page-cache
> data on close (so QLC writes/reads don't evict hot pages). So a repeated *browse* is cache-served
> and HDD-quiet; re-*reading the bytes* of a cold file after its handle closed can wake the HDD
> again. This is fine — it's exactly what promote-on-detail-view (§7) exists to pre-empt.

**F. Seeding (uploading to peers):** active torrents always seed **from SSD, never the cold
HDD** — peers issue random reads at unpredictable times, so seeded data on the HDD would
keep it awake constantly. Movie/series torrents seed from the **SSD hot tier** of `/srv/video`; the mover
**pins actively-seeding files to the SSD** and demotes to the cold HDD only *after* seeding
stops (ratio/time cap). The cold HDD therefore holds only finished, non-seeding content.
**Caveat:** the live-seeding set must fit on the SSD — bound it with seed-ratio/time limits
so finished torrents stop seeding and demote. (Exact download-dir / category save-path /
import-hardlink layout is defined in the download-stack phase.)

---

## 9. Integrity & backup

Neither ext4 nor xfs checksums file *data*, so silent bitrot is undetectable, and these are
single drives (no redundancy). Full data-checksumming (ZFS/btrfs) conflicts with this
spin-down/mergerfs design, and SnapRAID parity needs a spare ≥28 TB drive we don't have.
Therefore:

- **Movies → detection-only:** a periodic hash scan flags anything that rotted; re-download
  it. No parity drive needed.

---

## 10. No UPS

A UPS isn't available, so we engineer around power loss:

- Journaled xfs/ext4 recover to a **consistent** state (you lose at most very recent
  writes, never the library).
- The **mover is crash-safe** (copy → fsync → verify → delete source).
- Downloads are **resumable** (qBittorrent/SABnzbd recheck and continue after a reboot).
- Drive write-cache stays **on** (disabling it would hurt spin-down/perf for marginal
  safety). Residual risk: lose an in-flight download (auto-resumed) or seconds of recent
  writes.

---

## 11. Verifying spin-down (non-waking power-state log)

`3-Storage-Layout-and-Spindown/hdd-spinstate.sh` + `3-Storage-Layout-and-Spindown/install-hdd-spinlog.sh` install a systemd timer that
checks the cold HDD's power state **every minute** but only appends to
`/var/log/hdd-spinstate.log` **when the state changes** (so every line is a real
transition) — and **without waking it**. The log is rotated to the most recent 15,000 lines.

> **Note:** this HAMR Exos returns `unknown` to `hdparm -C`, so the logger uses **`smartctl`**
> instead. `smartctl -n standby` checks the power mode (ATA *CHECK POWER MODE*, non-data) and
> aborts without spinning a parked drive up — i.e. non-waking. `/proc/diskstats` is read from
> memory. Neither resets hd-idle's timer.

The log shows a plain-language state with the raw ATA mode in brackets:

| Log label | Meaning | Raw ATA |
|---|---|---|
| **`SPUN-DOWN`** | motor off — parked / asleep **(the goal)** | `STANDBY` |
| `SLEEP` | deepest state, interface off | `SLEEP` |
| `IDLE-LOWRPM` | spinning at reduced RPM | `IDLE_C` |
| `IDLE-SPINNING` | idle, platters at full RPM | `IDLE_A`/`IDLE_B` |
| `ACTIVE` | spinning and in use | `ACTIVE` |
| `UNKNOWN` | could not be determined | — |

Review over a day or two to confirm the drive reads `SPUN-DOWN` whenever idle and isn't being
woken by background activity. hd-idle's own spindown/spinup *transition* events are in
`/var/log/hd-idle.log` (made world-readable by the installer).

### 11.1 How to check the log (no sudo needed — both logs are world-readable)

The spin-state log only appends **on a state change**, so the **last line is the current state**.

**Watch it live with a spinner — `hdd-spinwatch`** (the nice way). Shows the current state plus an
old-school icon ( `| / - \` ) that **spins continuously** (~7 fps) so you can see the monitor is
live, while the **`checks seen` counter increments and the `last … ago / next ~…` countdown resets
each time the minute-checker actually runs** — that pair is the proof the checks are happening.

Sample line:

```
 -  SPUN-DOWN     since 2026-06-18T11:18:45+02:00  |  checks seen: 12  last 7s ago  next ~53s
```

**Run it** (unprivileged — only reads the world-readable log + queries systemctl; Ctrl-C to stop):

```bash
hdd-spinwatch                       # on beefy (if installed to /usr/local/bin)
# or run straight from the repo clone, no install needed:
bash ~/Projects/Server/3-Storage-Layout-and-Spindown/hdd-spinwatch
# from fastpi (the -t is required for the live redraw):
ssh -t buntu@beefy hdd-spinwatch
```

**Install / update it** (idempotent — also re-run after a `git pull` to update to a new version):

```bash
git -C ~/Projects/Server pull
sudo bash ~/Projects/Server/3-Storage-Layout-and-Spindown/install-hdd-spinlog.sh
```

It leaves the log **untouched** — `tail -n 1` still shows the true last state — because the
"a check just ran" heartbeat is read from systemd's own record of the timer firing
(`ExecMainStartTimestamp`), not written into the log. (Why not make plain `tail -f` animate a
spinner? It can't: `tail -f` only reacts to *appended* bytes and `tail -n 1` reads the file's end,
so you can't have a per-minute in-place spinner there without either growing the file every minute
or breaking `tail -n 1`. Hence the dedicated viewer.)

Or read the raw log directly:

```bash
# --- current state (the most recent transition) ---
tail -n 1 /var/log/hdd-spinstate.log

# --- recent history (last N transitions) ---
tail -n 20 /var/log/hdd-spinstate.log

# --- watch live: new transitions appear as they happen (Ctrl-C to stop) ---
tail -f /var/log/hdd-spinstate.log

# --- whole log, paged (q to quit) ---
less /var/log/hdd-spinstate.log

# --- only the spin-downs (did it actually park, and when?) ---
grep SPUN-DOWN /var/log/hdd-spinstate.log | tail

# --- just today's transitions ---
grep "$(date +%F)" /var/log/hdd-spinstate.log

# --- hd-idle's own spindown/spinup events ---
tail -n 20 /var/log/hd-idle.log
tail -f     /var/log/hd-idle.log
```

Is the logger even running, and when did it last/next fire?

```bash
systemctl status hdd-spinstate.timer --no-pager
systemctl list-timers hdd-spinstate.timer --no-pager   # last + next trigger times
```

Force a fresh sample **right now** instead of waiting for the 1-min timer (still non-waking; only
writes a line if the state actually changed):

```bash
sudo systemctl start hdd-spinstate.service
tail -n 1 /var/log/hdd-spinstate.log
```

**From fastpi (remote, over SSH)** — the logs are world-readable, so no sudo:

```bash
ssh buntu@beefy 'tail -n 20 /var/log/hdd-spinstate.log'
ssh buntu@beefy 'tail -f  /var/log/hdd-spinstate.log'   # live follow over SSH
```

Install:  `sudo bash ~/Projects/Server/3-Storage-Layout-and-Spindown/install-hdd-spinlog.sh`

## 12. Honest spin-down expectation

Not "untouched for weeks." Realistically: **asleep most of the time between cold-content
accesses**, with a wake (a) per cold-movie play — for the whole film unless pre-promoted —
and (b) per deep library scan (mitigated, not eliminated). The OS, all configs/DBs,
browsing of hot content, and every download live on SSD/NVMe and never
touch the HDD.

---

## 13. Per-component responsibilities — what each service must know about the storage

**This section is the authoritative reference for wiring up any single service** (a future
Claude setting up Sonarr, Jellyfin, qBittorrent, etc. should read *this* before touching that
app's config).

**The one-sentence rule:** the SSD/HDD split is hidden behind mergerfs, so **almost every
service needs to know nothing about it** — it uses `/srv/video` (mixed, unified) and
treats it as an ordinary folder. The split is real only to two
**host-level** daemons — the **mover** (§5) and the **promoter** (§7) — which are the *only*
things allowed to touch the raw branches `/srv/.disks/ssd-hot`, `/srv/.disks/ssd-hot2` and `/srv/.disks/hdd-cold`.
Everything else that "just works" does so because of three mergerfs/mount facts already in
place, **not** because the app is tier-aware:

- new writes auto-land on the SSD branch (`category.create=ff`, §4.5);
- a file is read from whatever branch holds it (HDD touched only for cold-only files);
- `statfs=base` makes free-space checks report the SSD branch sanely (§4.5).

### 13.0 Universal rules (apply to EVERY container — do these regardless of app)

1. **Only ever mount `/srv/video`.** **NEVER** bind-mount the raw branches
   (`/srv/.disks/ssd-hot`, `/srv/.disks/ssd-hot2`, `/srv/.disks/hdd-cold`) into any container (the antivirus scanner is the one reviewed exception: read-only scan roots plus quarantine). A container that writes
   to a raw branch defeats placement, breaks the unified namespace, and can corrupt mover/promoter
   assumptions.
2. **Bind-mount with `bind-propagation: rslave`** (§4.6) so a mergerfs remount on the host
   reaches the running container.
3. **Config / database / cache / transcode-temp live on the NVMe OS disk**, never on the pool
   (use a named volume or a bind under the OS disk). The pool is for *media payload only*.
4. **Mount the download tree and the library tree as ONE volume** (a single `/data`-style root),
   not two separate mounts. This is what makes arr imports **atomic hardlinks** instead of
   full copies — see §13.7. It is a *path-layout* rule, **not** tier knowledge.
5. **Never run on an empty mount.** Docker is ordered after the pool (§6) precisely so an arr
   never sees an empty `/srv/video` and mass-deletes the library. Don't override that ordering.
6. **Ownership / identity — DECIDED convention:** every media container runs as
   **`PUID=1000` / `PGID=1000`** (the `buntu` user/group), and `/srv/video` (plus
   everything under it) is **`chown -R 1000:1000`** owned by `buntu`. One shared identity across
   the arr + download client + Jellyfin set is what lets hardlinks and cross-container reads work.
   Set **`UMASK=002`** in each container so new files are group-writable. (`/srv/video` is still
   `root:root` —
   apply the `chown` when the video stack is wired.) See §14 for the full rationale and the
   one-time commands.

### 13.1 Quick-reference matrix

| Component | Storage it uses | Touches the **cold HDD**? | Needs to know the SSD/HDD split? | One-line responsibility |
|---|---|---|---|---|
| **qBittorrent** (torrents) | `/srv/video/torrents` | Only if it seeds a demoted file — **don't** (mover pins seeders to SSD) | **No** | Save into the pool; bound seed ratio/time so finished torrents stop & become demotable |
| **SABnzbd / NZBGet** (usenet) | `/srv/video/usenet` | No (no seeding) | **No** | Download+unpack into the pool; no seeding ⇒ imports demote freely once cold |
| **Prowlarr** (indexer manager) | *none* (config on NVMe) | No | **No — zero storage at all** | Talks to indexers + pushes configs to the arrs; never sees a media path |
| **Sonarr** (TV) / **Radarr** (movies) | `/srv/video` (downloads + `media/`) | Only during a full rescan of cold files (avoid) | **No** (but must follow the hardlink path rule, §13.7) | Single-mount `/srv/video`, hardlink imports, event-driven rescans only |
| **Lidarr** / **Readarr** / **Audiobookshelf** | retired 2026-07-03 (no audio tier; Audiobookshelf stays on fastpi) | — | — | — |
| **Bazarr** (subtitles) | `/srv/video/media` (video only) | Only on a full library sub-scan (limit it) | **No** | Writes subtitle **sidecars** (kept on SSD, never demoted); drive it by webhook, not periodic disk sweeps |
| **Jellyfin** (media server) | `/srv/video` (read); NVMe for metadata/transcode | Yes on deep scans / image-extraction of cold files (mitigate) | **No** | Real-time monitoring instead of deep scans; metadata+transcode on NVMe; relies on the promoter for instant cold play |
| **mover** (§5, host daemon, *not yet built*) | raw branches `ssd-hot` + `ssd-hot2` + `hdd-cold` | **Yes — by design** | **YES — fully tier-aware** | Demotes cold/non-seeding files SSD→HDD in a batched window |
| **promoter** (§7, host daemon, armed 2026-12-03; detail-view trigger not built) | raw branches | **Yes — wakes it to pre-copy** | **YES — fully tier-aware** | Copies cold series seasons to SSD in the night window after plays (retention-delete) |
| **Traefik / fastpi** (edge, the Pi) | *none* | No | **No — never, see §13.12** | Reverse-proxies HTTP only; never touches files |

### 13.2 Recommended on-pool directory layout (the basis for everything below)

A single TRaSH-style root per pool, so download and library are the **same filesystem** and the
arrs hardlink instead of copy:

```
/srv/video/                      (mergerfs union — SSD hot + HDD cold)
  torrents/{movies,tv}/          qBittorrent video save paths (seeded ⇒ pinned to SSD by the mover)
  usenet/
    incomplete/                  SAB/NZBGet scratch (SSD; heavy unpack writes — NVMe scratch is an option)
    complete/{movies,tv}/        SAB/NZBGet finished, pre-import
  media/{movies,tv}/             Jellyfin library (arr-managed; sidecars .nfo/posters/subs kept on SSD)
```

Mount **`/srv/video`** (not its subfolders separately) into the video apps. Same root = same filesystem = atomic hardlink imports.

### 13.3 qBittorrent (torrent download client)

- **Knows about the split: no.** Point category save paths inside the pool
  (`/srv/video/torrents/{movies,tv}`). New data auto-lands
  on SSD; it never sees a branch.
- Current state (2026-11-09): nothing seeds on beefy, torrents stop at completion and are removed after the import (Movie-Downloads README "No seeding"), so the live-seeding set is empty.
- **The single thing you MUST get right — bound the live-seeding set.** Active torrents are
  **pinned to the SSD** by the mover (§8F): peers do random reads at random times, so seeding
  from the cold HDD would keep it awake permanently. The cold HDD therefore only ever holds
  *finished, non-seeding* content. So set **seed ratio / seed-time limits** so torrents stop
  seeding and the file becomes demotable — and make sure the *simultaneously-seeding* set fits
  on the SSD hot tier. This is a capacity bound on qBittorrent's behavior, **not** a path it
  configures.
- **Why a seeding torrent blocks SSD reclamation (mechanics the mover relies on):** after import
  the file has **two hardlinks** — `torrents/…` (held by qBittorrent for seeding) and `media/…`
  (the library). The mover demotes via copy→verify→**delete source** (§5); deleting only the
  library link leaves the data on SSD because the torrent link still references the inode
  (link-count > 0). SSD space is only reclaimable once qBittorrent removes its link (seeding
  stopped). Hence: **don't auto-delete on import, do cap seeding.**
- Free-space checks: `statfs=base` already makes these sane — no qBittorrent setting needed.
- **Do not** enable anything that walks the whole library; qBittorrent only ever touches its own
  save dirs.

### 13.4 SABnzbd / NZBGet (usenet download client)

- **Knows about the split: no.** Incomplete/unpack scratch + completed output under the pool
  (`/srv/video/usenet/...`).
- **No seeding** ⇒ none of the qBittorrent pin/reclaim complications. Once the arr imports and
  the usenet copy is cleaned up, only the single library link remains and the mover can demote it
  the moment it goes cold.
- Heavy unpack writes hit the QVO SLC cliff (§2). Keeping `incomplete/` on SSD (default via
  `category.create=ff`) is fine; an NVMe scratch dir (done 2026-12-18, `/srv/scratch/sabnzbd`) is the one place a usenet
  client uses a non-pool path (still not tier knowledge — just a faster scratch).

### 13.5 Prowlarr (the Servarr indexer manager)

- **Knows about the split: nothing. It has no media paths at all.** Prowlarr only manages
  indexer definitions and pushes them to Sonarr/Radarr/Lidarr. Its config/DB lives on NVMe.
- When a future Claude sets up Prowlarr: **do not** give it any `/srv` mount. If you're adding a
  storage volume to Prowlarr, you've made a mistake.

### 13.6 Sonarr (TV) / Radarr (movies) — the "search/PVR" clients

(You called Sonarr a "search client"; precisely it's the PVR/library manager — it searches via
Prowlarr's indexers, sends grabs to the download client, then **imports** the result into the
library. The import step is where storage matters.)

- **Knows about the split: no — but it is the component most sensitive to the *path layout*.**
- **Hardlink/atomic-move is the critical rule (§13.7).** Mount **one** volume `/srv/video` so the
  download dir and `media/` library are the **same filesystem**. Enable **"Use Hardlinks instead
  of Copy."** Then import is an instant hardlink/atomic rename on the SSD branch — no second copy,
  **no HDD wake**. If you instead mount downloads and library as two separate volumes, Sonarr
  thinks they're different filesystems and does a full copy (slow on QVO, and a cross-branch move
  returns `EXDEV` → full copy anyway — §5).
- **Remote path mapping must match the download client's paths** (or, simplest, mount the same
  `/srv/video` at the same path in both containers).
- **Library/import rescans wake the HDD** because they `stat` cold files (§4.7, §12). Mitigate:
  prefer **import-on-completion + folder monitoring**; turn **off** aggressive periodic
  "Rescan Series/Movie" full sweeps, or schedule them into the nightly **mover window** so the
  one wake is shared. Do **not** point the arr at the cold branch for any scan.
- **Sidecars** the arr writes (`.nfo`, posters) are **never demoted** (§5) — they stay on the SSD
  branch so the directory skeleton is SSD-represented and browsing avoids the HDD. No config
  needed; just don't relocate metadata off the library tree.
- **Boot-order / mass-delete safety (§6):** an arr on an empty mount can mark the whole library
  "missing" and delete DB entries. The Docker-after-pool drop-in prevents it — keep it; the
  `nofail` on the mounts is safe only while that drop-in exists.

### 13.7 The hardlink rule, stated once (applies to all arrs)

mergerfs can only hardlink **within one branch**. The chain that keeps imports instant and the
HDD asleep:

1. Download lands on the **SSD** branch (`category.create=ff`).
2. arr imports with **hardlink** → the library link is created **on the same SSD branch** →
   instant, no copy, HDD untouched.
3. The mover later demotes the file SSD→HDD **only after** all other links are gone (usenet:
   immediately; torrents: after seeding stops). Demotion is copy+delete (`rename` across branches
   is `EXDEV`), so a demoted file naturally drops its hardlink relationship — which is fine
   because by then nothing else links it.

If a future Claude sees imports doing full copies or the HDD waking on import, the cause is
almost always a **split mount** (downloads and library on different volumes/filesystems) — fix
the mount layout, not the app's copy setting.

#### 13.7.1 Two names, one file — original torrent name *and* the Servarr naming convention

This is the property you're relying on, and it's worth stating precisely because it's the whole
reason hardlinks (not "atomic move") are used here.

**What a hardlink is:** two (or more) **directory entries — i.e. two names/paths — pointing at
the same inode** (the same physical data blocks on disk). It is **not** a copy and **not** a
shortcut/symlink: there is exactly **one** copy of the data, and each name is an equal, first-class
reference to it. The data is freed only when the **last** name is removed (link count → 0). On the
union, mergerfs reports consistent inode numbers (always on since 2.35; the old `use_ino` option
is gone) so apps correctly see the two paths as the same file.

**How that gives you both names at once:**

- The **download** keeps its **original release name and folder structure** exactly as the tracker
  expects, e.g.
  `…/torrents/tv/Some.Show.S01E01.1080p.WEB.h264-GROUP/Some.Show.S01E01.…h264-GROUP.mkv`.
  qBittorrent keeps seeding **this** path untouched — the bytes, the filename, and the folder all
  match the `.torrent`, so piece verification passes and seeding continues.
- The arr creates a **second name** for the **same inode** under the library, applying its
  **Servarr naming convention**, e.g.
  `…/media/tv/Some Show/Season 01/Some Show - S01E01 - Episode Title [WEBDL-1080p][h264].mkv`.
  Jellyfin reads **this** organized name.
- Both names exist simultaneously, on the same SSD branch, costing **one** copy of the data.
  qBittorrent sees its original; Jellyfin/arr see the renamed one; neither disturbs the other.

**Where do the two names physically live — SSD or HDD?** This is the most common point of
confusion, so state it flatly:

- **`/srv/video` is not a disk** — it's the mergerfs *union view*, with no storage of its own.
  Every path under it physically resides on exactly one branch: `/srv/.disks/ssd-hot/…` or `/srv/.disks/ssd-hot2/…` (SSD) or
  `/srv/.disks/hdd-cold/…` (HDD). `/srv/video/X` is just the logical name for whichever branch
  actually holds `X`.
- **A hardlink can never span two filesystems** (kernel rule, not a mergerfs quirk). So the two
  names **must** sit on the **same branch**, sharing one inode — you can *never* have one leg on
  SSD and the other on HDD.
- **In practice both legs are on the SSD.** The download lands on SSD (`category.create=ff`), and
  the arr's hardlink import creates the second name on that **same SSD branch** (mergerfs issues
  the `link()` on that branch, `ssd-hot` or, once it is full, `ssd-hot2`). So `…/torrents/…` and `…/media/…` both resolve to
  `/srv/.disks/ssd-hot/…` (or `ssd-hot2`), link count 2, one copy of the data, on the SSD.
- **The HDD never holds a hardlink.** Demotion is **copy→verify→delete** (not move) and runs only
  once all-but-one name is gone (torrent removed / seeding stopped, §5); the surviving name is
  copied to the HDD as a **fresh, lone file** (link count 1, no longer linked to anything). So:
  *hot/seeding → two hardlinked names on SSD; cold → one ordinary file on HDD; never a link
  straddling both.*

**Do we have to manage this? Almost never — it's automatic, with one exception (the mover):**

- **Containers (qBittorrent / SAB / the arrs):** nothing to manage. One `/srv/video` mount +
  "Use Hardlinks" ON, and placement (`category.create=ff`) guarantees both legs land on the SSD.
- **The mover (§5) is the *only* component that must be link-aware:** it must **never demote a
  file whose inode still has another link on the SSD** (e.g. a still-seeding torrent). It checks
  link count / seeding status before copy+delete. If it ignored this, demoting a still-linked file
  would break the hardlink and store the data **twice** (seeding copy on SSD + demoted copy on
  HDD) — which is precisely what the seeding-pin rule (§8F) prevents. Correct hardlink handling
  therefore lives in the **mover's design**, nowhere else.

**Why hardlink, not "atomic/instant move":** Sonarr/Radarr have *both* behaviors when source and
destination are the same filesystem. An **atomic move** is a `rename` — it **relocates the single
name** into the library and the original path **disappears**, which **breaks seeding** (the torrent
can no longer find its files). A **hardlink** **adds** the library name while **keeping** the
original, so seeding survives. For a seeding torrent client you therefore want **"Use Hardlinks
instead of Copy" = ON** (the default, and what TRaSH recommends) — that is what produces the
dual-name behavior. Usenet has no seeding, so move-vs-hardlink is immaterial there (the original is
cleaned up after import anyway).

#### 13.7.2 Impact on naming / library organization (the practical consequences)

- **The Servarr rename applies only to the library link.** You can use any Sonarr/Radarr naming
  format you like for `/srv/video/media/...` — the torrent's original name is never modified, so
  **renaming never risks your seeding**. Rename freely; only the library entry changes.
- **No double disk usage and no HDD wake to rename.** Because rename = "create a second directory
  entry," there's no data copy. A 50 GB episode imported + renamed still consumes ~50 GB, on the
  SSD branch, instantly — the QVO write cliff and the cold HDD are both irrelevant to the import.
- **Sidecars follow the *library* names, and stay on SSD.** `.nfo`, posters, and Bazarr subtitles
  are written next to the **renamed** library file (matching its basename) and are **never demoted**
  (§5) — so the browsable, correctly-named skeleton lives on the SSD branch and Jellyfin browsing
  avoids the HDD.
- **Both names must stay on the same branch for the link to hold.** `category.create=ff` puts the
  download on SSD and the hardlink import lands the library name on that same SSD branch — good. If
  a future layout ever caused the two to land on different branches, mergerfs can't hardlink across
  branches → you'd silently get a full **copy** (2× space) instead. Keep download + library under
  the **one** `/srv/video` mount (§13.2).
- **Renaming/editing after demotion.** Once a file is on the cold HDD (seeding stopped, torrent
  link gone, only the library name left), a Servarr **rename or file edit** rewrites/moves that file
  on the **HDD** and **will wake it**. So bulk "Rename Files" / format-migration sweeps across the
  whole library are a cold-HDD wake event — run them in the **mover window** or accept the spin-up,
  exactly like a deep rescan (§13.6, §12). New imports (still on SSD) are unaffected.
- **Don't let the download client "move on completion" out of the pool.** If qBittorrent/SAB is
  set to move finished data to a path that isn't on `/srv/video`, you break same-filesystem and the
  arr falls back to copying. Keep completed downloads inside the pool tree (§13.2).

### 13.8 Lidarr / Readarr / Audiobookshelf (audio stack, retired)

- Audio tier retired 2026-07-03. Audiobookshelf will never move to beefy (owner decision 2026-10-23); it stays on fastpi. No audio apps on beefy.

### 13.9 Bazarr (subtitles)

- **Knows about the split: no.** Bazarr handles **video subtitles only** (it pairs with
  Sonarr/Radarr, not the audio stack) — so it mounts **`/srv/video` only**. It
  writes subtitle files as **sidecars** next to the media in `/srv/video/media`. Sidecars are
  **never demoted** (§5), so they live on the SSD branch — Bazarr's writes stay on SSD
  automatically.
- **The behavior to watch:** Bazarr's *full library disk scans* `stat` cold files and wake the
  HDD. Drive Bazarr from **arr webhooks / event-driven sync** for new items; keep any scheduled
  full "scan disk for missing subtitles" sweeps rare or inside the mover window.

### 13.10 Jellyfin (media server)

- **Knows about the split: no** — it reads `/srv/video` like any folder. But its
  *background behaviors* are the biggest non-playback source of HDD wakes, so it needs the most
  care:
  - **Metadata, images, and the transcode/temp dir → NVMe**, never the pool. (Jellyfin config is
    on NVMe per §2 already; make sure transcoding temp isn't pointed at `/srv`.)
  - **Disable deep periodic library scans; use Real-Time Monitoring (inotify).** A scheduled
    "scan all libraries" stats every cold file → wakes the HDD (§4.7, §12). New files arriving on
    SSD are picked up by monitoring without a full sweep. If a periodic scan is unavoidable,
    schedule it into the nightly **mover window** so it shares the one wake.
  - **Turn off (or window) cold-content image work:** chapter-image extraction, trickplay/BIF
    generation, and "extract on scan" all read full files and will wake the HDD across the cold
    library. Generate these at import time (file still on SSD) or in the mover window.
- **Instant cold play depends on the promoter (§7), not Jellyfin.** Jellyfin does **not** copy or
  cache files itself — the host-level promoter pre-copies a title to SSD when you open its
  **detail page**, so by the time you press play mergerfs serves it from SSD and the HDD stays
  parked. Jellyfin's only involvement is providing the trigger (a `fanotify` read-burst on the
  artwork folder, or a Jellyfin webhook/plugin on the item-page `PlaybackInfo` request). There is
  **no "stream-from-HDD-while-caching"** mode — that doesn't spin the drive down mid-film (§7), so
  don't configure one.
- **Demotion does NOT reset watch progress, and Jellyfin does NOT re-add the title as new.** The
  mover's copy→verify→delete moves bytes between branches *underneath* the union — **the
  `/srv/video/...` path Jellyfin sees never changes.** This is safe because:
  - Jellyfin keys each library item (and its per-user **played/unplayed state, resume position, and
    series season/episode tracking**) on the **path**, stored in its DB on the NVMe. Stable path →
    stable item ID → progress preserved. Moving bytes between SSD and HDD doesn't touch the DB.
  - The file **never disappears from the union** during a demotion (copy *then* delete → it's on
    both branches mid-move, the HDD after). An item only loses its watch state if its file is
    *gone* during a scan and the item gets removed — that window does not exist here. So even a
    scan running mid-demotion sees the file present and changes nothing.
  - **Requirement this imposes on the mover (§5/§13.11):** it must copy to the **identical relative
    path** on the cold branch (`…/ssd-hot/media/X` → `…/hdd-cold/media/X`) so the union path is
    unchanged, and **preserve mtime** (`cp -p`/`rsync -t`). Preserving mtime isn't needed to keep
    *progress* (that's path-based and always safe) — it just stops Jellyfin from noticing a
    "changed" file and needlessly re-reading media info / regenerating images. Worst case if mtime
    *isn't* preserved: a one-file in-place metadata re-scan; **your watch state still survives.**

### 13.11 The mover and the promoter (host daemons — the ONLY tier-aware components)

Listed for completeness; both are **PLANNED, not yet built** (§0, §5, §7). Unlike everything
above, these run on the **host** (not in containers) and **are fully aware of the SSD/HDD split**
— they read/write the raw branches `/srv/.disks/ssd-hot`, `/srv/.disks/ssd-hot2` and `/srv/.disks/hdd-cold` directly and
own all promotion/demotion policy (batched windows, seeding pins, sidecar exclusion, crash-safe
copy→fsync→verify→delete). **No containerized service should ever replicate their job.** When a
future Claude builds them, this is where tier logic lives — and nowhere else.

### 13.12 Traefik on fastpi (and fastpi in general) — never needs to know

**Traefik / the Pi never needs to know anything about the HDD/SSD split — not now, not ever.**
Traefik is an HTTP(S) reverse proxy: it terminates Cloudflare-tunnelled traffic and routes by
hostname/path to a **service port** on beefy. It never opens, reads, or writes a media file, so
the storage architecture is completely invisible and irrelevant to it.

- The **only** thing fastpi needs about beefy is **network reachability to beefy's published
  service ports** (e.g. Jellyfin's port) — and even that routing is **not set up yet** (per the
  homelab notes, the Pi→beefy path is still to be built). That is a *networking* concern, not a
  storage one.
- Concretely: when wiring a service through the Pi, give Traefik the hostname → `beefy:<port>`
  mapping (plus any auth/headers/rate-limit middleware). Do **not** add storage paths, mounts, or
  tier hints to any Traefik or fastpi config — there is nothing there for it to use.

---

## 14. Operational scenarios, current limitations & open decisions

§13 explains *what each service must know*. This section closes the gaps a fresh review found:
**(14.0)** the decided values, **(14.1)** what happened before the mover and promoter were built,
**(14.2)** scenarios §13 didn't spell out, and **(14.3)** the remaining open decisions. Read this
before deploying any service.

### 14.0 Decided values (use these verbatim)

| Decision | Value | Notes |
|---|---|---|
| **Container identity** | `PUID=1000` / `PGID=1000` (the `buntu` user) | One shared identity for **all** media containers (arrs, download clients, Jellyfin, Bazarr). |
| **Pool ownership** | `chown -R 1000:media /srv/video`, dirs 2775 | Group `media` (1100) is how the apps share it, see `Docker/Movie-Downloads/README.md` "Identity". |
| **Umask** | `UMASK=002` in every media container | New files group-writable → cross-container hardlinks/edits work. |
| **Mover window** | nightly **`04:00–06:00`** | The one batched HDD-wake slot; *all* HDD-waking scans schedule into it (§5). |
| **Seeding bound** | ratio **2.0** *or* **30 days** then stop, **+** hot-seed cap (see 14.2-A) | Conservative defaults so the live-seeding set fits the ~7.3 TB usable hot SSD. |

One-time ownership/identity setup (run when the first media service is wired):

```bash
# buntu is uid/gid 1000:1000 already; just take ownership of the pool trees:
sudo chown -R 1000:media /srv/video
# (each container then sets PUID=1000, PGID=1000, UMASK=002 in its .env / compose environment)
```

### 14.1 Interim reality — before the mover and promoter were built

> Historical. The mover runs since 2026-10-28, the promoter is armed since 2026-12-03 (series seasons, nightly, §7); missing: the detail-view trigger, so a cold film play still wakes the HDD.

Until §5 (mover) and §7 (promoter) exist, the "it just works" guarantees in §13 are only **partly**
true. What is actually live today (§0):

- **Placement works:** new writes land on the SSD (`category.create=ff`); reads come from whichever
  branch holds the file; hd-idle parks the cold HDD. So downloads, hot playback, and
  browsing already stay off the HDD.
- **Nothing demotes:** the SSD hot tier only ever *fills*. There is no automatic SSD→HDD migration,
  no seeding pin enforcement, and **no promote-on-detail-view** (so a cold-content play wakes the
  HDD for the whole session — expected, §8B/§12).
- **The danger to watch in the interim — SSD fill → `moveonenospc` spill:** when the SSD hits
  `minfreespace=50G`, mergerfs `moveonenospc=true` starts placing **new writes directly on the cold
  HDD** (waking it), and nothing moves them back. So in the interim you must **manually** keep the
  hot SSD below its limit (move finished/cold titles off, or hand-place them on the cold branch
  during the mover window) — or accept that a full SSD degrades into HDD writes. **Don't run the
  download stack unattended at scale before the mover exists.**
- **The Docker mount-ordering safeguard (§6) must be built before the first arr runs** — see 14.2-F;
  it is independent of the mover and is a hard prerequisite, not optional.

### 14.2 Scenarios §13 didn't fully cover

**A. SSD seeding budget (the number behind "bound the seeding set", §13.3).** Usable hot SSD is
**~7.3 TB**. Reserve `minfreespace`=50 GB + download/unpack scratch headroom (say ~0.5–1 TB) + the
hot *library* working set; whatever remains is the **simultaneous-seeding cap**. Enforce it in
qBittorrent with **ratio 2.0 OR 30-day** seed limits (whichever first → then stop) so finished
torrents stop seeding and become demotable, *plus* keep an eye on total active-seeding size against
that cap. If the seeding set would exceed the cap, tighten the limits — don't let seeding push the
SSD into spill (14.1).

**B. `minfreespace` / download-bigger-than-free-SSD spill.** A large season pack (and its temporary
unpack copy) can blow past the 50 GB headroom and spill to HDD. Mitigations: set **per-category disk
space limits** in qBittorrent/SABnzbd so a job won't start without room; keep the SAB **unpack/incomplete
dir** small/rotated (an **NVMe scratch dir** for usenet `incomplete/` is the clean fix — §13.4). Once
the mover exists, it relieves pressure nightly; until then this is manual (14.1).

**C. Upgrades / replacements while seeding.** When an arr grabs a better release, it imports the new
file and removes the old library link. If the **old** file is still seeding (its torrent link
persists), removing the library link does **not** free the SSD until the old torrent is removed
(link-count, §13.3) — and qBittorrent may keep seeding the now-superseded release. Decision baked in:
let seed limits (14.0) retire the old torrent naturally; don't force-delete a seeding torrent's data
on upgrade. Set the arr's behavior to import-and-keep (don't hard-delete the download).

**D. arr Recycle Bin.** Point each arr's **Recycle Bin to an SSD-resident path inside the pool**
(e.g. `/srv/video/.recyclebin`, which `category.create=ff` keeps on the SSD branch) and set a short
auto-cleanup (e.g. 7 days). Rationale: deletes/upgrades then **don't wake the HDD**, and you keep a
brief undo window. Never point it at a cold-branch path. Sidecars/empty-dir cleanup runs on SSD.

**E. Manual imports / importing an existing library.** Any source **outside `/srv/video`** crosses
filesystems → full copy (and possibly an HDD wake if the destination resolves to the cold branch).
For manual imports, stage the files **inside** `/srv/video` first (so it's same-filesystem → hardlink/
instant) and run large bulk imports during the **mover window**. Importing a pre-existing library that
already lives on the pool is fine (same filesystem).

**F. Docker boot-order drop-in (the §6 safeguard) — concrete spec.** `/srv/video` mounted via
`/etc/fstab` gives systemd the auto-generated unit name **`srv-video.mount`**. Gate Docker on it so a
container can never bind an empty `/srv/video` and mass-delete a library:

```ini
# /etc/systemd/system/docker.service.d/10-require-srv-video.conf
[Unit]
RequiresMountsFor=/srv/video
After=srv-video.mount
Requires=srv-video.mount
```

Repo copy: `3-Storage-Layout-and-Spindown/10-require-srv-video.conf`.

```bash
sudo install -d /etc/systemd/system/docker.service.d && sudo install -m 0644 ~/Projects/Server/3-Storage-Layout-and-Spindown/10-require-srv-video.conf /etc/systemd/system/docker.service.d/
sudo systemctl daemon-reload && sudo systemctl restart docker
systemctl show docker -p Requires -p RequiresMountsFor -p After   # must list srv-video.mount
```

The mounts carry `nofail` so a missing disk does not block the boot; this drop-in is what makes
that safe (§6). It is the only drop-in needed; `/srv/audio` is retired (§0). Build this **before**
the first arr container.

**G. Season packs / multi-file torrents.** A pack seeds as a unit: the arr hardlinks each episode
into the library individually, but **all** episode links share the pack's seeding lifetime, so the
mover can't demote *any* episode in the pack until the **whole pack** stops seeding (link-count is
per-file, but the seeding *torrent* holds a link on every file). Budget the seeding cap (14.2-A) in
whole-pack units.

**H. Integrity hash scan (§9) wakes the entire cold library.** Reading every byte of every cold file
is the single biggest HDD-wake event. **Run it inside the mover window, infrequently** (e.g. monthly),
as one deliberate spin-up — never on a daily/continuous schedule. It's detection-only; a slow monthly
pass is fine.

**I. Jellyfin whole-file background tasks.** Beyond deep scans (§13.10): **chapter-image / trickplay
(BIF) generation**, **embedded-subtitle extraction**, and **Intro-Skipper / credit detection** all read
whole media files → wake the cold HDD across the library. Generate/run them on **import (file still on
SSD)** or **inside the mover window**, and disable "extract on play/scan" for cold content. Playlists/
collections are DB-only (safe). Bazarr likewise: prefer downloaded sidecars over forcing embedded-sub
extraction from cold files.

**J. `relatime` recency resolution (for the future mover).** The hot SSD uses `relatime` (§3), which
only updates atime once per ~24 h (or when atime < mtime/ctime). So the mover's "recently watched"
signal is **day-granular, not true LRU** — it can tell "watched in the last day" but not "an hour ago
vs this morning." Design demotion policy around day-level recency (+ the open-file/seeding checks),
not fine-grained access order. (Note: Jellyfin reads do bump atime since hot isn't `noatime`, but
transcode/seek patterns make raw atime a coarse proxy for "watched.")

### 14.3 Remaining open decisions (still TODO — not blockers for the *paths*, but needed to finish)

- **Download-client categories & save-paths (download-stack phase, §8).** Proposed concrete defaults
  to confirm: qBittorrent categories `radarr→/srv/video/torrents/movies`, `sonarr→/srv/video/torrents/tv`; SAB categories `movies/tv→/srv/video/usenet/...`. **Ports** for every service are unassigned — pick a scheme when the
  compose stack is authored.
- **Samba shares (§0/§1).** No share definitions, users, or permission model yet. When built: shares
  expose `/srv/video` (never raw branches); SMB writes land on SSD via
  `category.create=ff` and carry the same `minfreespace` spill caveat as 14.2-B (a huge SMB copy can
  spill to HDD).
- **E-books / Readarr (§13.8).** Retired with the audio tier (2026-07-03).
- **Mover & promoter implementation (§5/§7).** Both built: the mover (2026-10-28), the promoter armed 2026-12-03 and called by retention-delete for series seasons. Still open: the detail-view trigger (§7).

---

## Appendix A — As-built verification (captured 2026-06-17)

Live state on beefy after running `setup-storage.sh` (+ `--configure` to fix the XFS mount).

### Drives, partitions, UUIDs (bound by serial)

| Role | Drive serial (`/dev/disk/by-id/...`) | Part | FS | Label | UUID |
|---|---|---|---|---|---|
| Hot SSD (with cold HDD) | `ata-Samsung_SSD_870_QVO_8TB_S5SSNF0WA00268B` | sda1 | ext4 | ssd-hot | `5e19e1fd-ce5c-4c1d-80ba-d87983494e46` |
| Audio SSD *(retired 2026-07-03 → unused spare)* | `ata-Samsung_SSD_870_QVO_8TB_S5SSNF0W909892P` | sdb1 | ext4 | audio | `9a2d3432-cfc8-4844-b4b1-e0dddfb5ef4b` |
| Cold HDD | `ata-ST30000NM004K-3RM133_K1S05Y9M` | sdc1 | xfs | hdd-cold | `b805bc03-6217-41ea-9161-2b55281e0313` |

(`/dev/sdX` shown for reference only — nothing depends on it.)

### `/proc/mounts`

```
/dev/sdb1 /srv/audio ext4 rw,noatime 0 0
/dev/sda1 /srv/.disks/ssd-hot ext4 rw,relatime 0 0
/dev/sdc1 /srv/.disks/hdd-cold xfs rw,noatime,inode64,logbufs=8,logbsize=32k,noquota 0 0
mergerfs /srv/video fuse.mergerfs rw,relatime,user_id=0,group_id=0,default_permissions,allow_other 0 0
```

### Capacity

```
mergerfs       fuse.mergerfs   35T  535G   34T   2%  /srv/video
/dev/sdb1      ext4           7.3T  2.1M  6.9T   1%  /srv/audio
```

> **2026-07-03 — audio tier removed.** The three captures above (drives table, `/proc/mounts`,
> capacity) are the **2026-06-17 snapshot** and still list `/srv/audio` for history. As of
> **2026-07-03** the audio tier is **retired**: `/srv/audio` is unmounted and its `/etc/fstab`
> line deleted (see the §0 apply commands), the audio SSD (`…909892P`, `9a2d3432…`) is now an
> **unused spare** — SMART-monitored, ext4 left intact, not mounted — and `setup-storage.sh` no
> longer provisions it. The `/srv/video` pool, its branches, and the spin-down stack are
> **unchanged**. The managed `/etc/fstab` block below is the current, audio-free version.
> *(The cold-branch `df` reports ~535 G "used" against an otherwise-empty XFS root — unchanged
> since 2026-06-17; cause not chased, to avoid waking the parked HDD.)*

### Live `/etc/fstab` managed block

```
# >>> beefy-storage (managed by setup-storage.sh) >>>
UUID=5e19e1fd-ce5c-4c1d-80ba-d87983494e46    /srv/.disks/ssd-hot   ext4  relatime,nofail,x-systemd.device-timeout=30s   0 2
UUID=b805bc03-6217-41ea-9161-2b55281e0313   /srv/.disks/hdd-cold  xfs   noatime,nofail,x-systemd.device-timeout=30s    0 2
/srv/.disks/ssd-hot:/srv/.disks/hdd-cold  /srv/video  fuse.mergerfs  defaults,nofail,allow_other,cache.files=partial,dropcacheonclose=true,category.create=ff,minfreespace=50G,moveonenospc=true,statfs=base,fsname=mergerfs,x-systemd.requires=/srv/.disks/ssd-hot,x-systemd.requires=/srv/.disks/hdd-cold  0 0
# <<< beefy-storage (managed by setup-storage.sh) <<<
# (audio line removed 2026-07-03 — audio tier retired; SSD …909892P is now an unused spare)
```

### Services

| Item | State |
|---|---|
| `hd-idle` | **active + enabled** — `-s 1 -i 0 -a /dev/disk/by-id/ata-ST30000NM004K-3RM133_K1S05Y9M -i 1200 -l /var/log/hd-idle.log` (idle=1200 s / 20 min since 2026-12-23; **full by-id path** required) |
| `smartmontools` (smartd) | active (`-n standby` on the HDD) |
| `fstrim.timer` | enabled (weekly TRIM, all SSDs) |
| `user_allow_other` in `/etc/fuse.conf` | set |
| `smart-exporter.timer` | **active + enabled** (2026-10-29) — every 30 min while awake, root: `smart_exporter.py --host beefy` → `/var/lib/smart-exporter/smart_beefy.prom` (`smartctl -n standby`: the parked HDD is skipped, never woken, its last values stay with `smart_standby 1`); fastpi pulls it (`beefy-idle-pull.sh` → `smart_beefy.prom`) for the SMART alerts and dashboard `homelab-morning`. Verbatim copy of HomeLab-FastPi `Docker/grafana/smart-exporter/smart_exporter.py` (change it there, re-copy). Install: `sudo install -m 0644 smart-exporter.{service,timer} /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now smart-exporter.timer`; test `python3 test_smart_exporter.py` |
| `hdd-spinstate.timer` | **active + enabled** (installed 2026-06-18) — 1-min non-waking power-state logger → `/var/log/hdd-spinstate.log`; see §11.1 for how to read it |

### Scripts (in `~/Projects/Server/3-Storage-Layout-and-Spindown/`)

- `setup-storage.sh` — wipe/partition/format/mount + mergerfs + hd-idle/smartd/fstrim (`--configure` = no-wipe).
- `hdd-spinstate.sh` — one non-waking power-state sample (`hdparm -C` + `/proc/diskstats`).
- `install-hdd-spinlog.sh` — installs the 1-min spin-state logger timer + `hdd-spinwatch`.
- `smart_exporter.py` — SMART health of every disk as Prometheus textfile, never wakes a parked disk (copy of the fastpi source, see Services); `install-smart-exporter.sh` installs the root copy `/usr/local/lib/smart-exporter/` and the hardened unit (caps SYS_RAWIO + SYS_ADMIN only, disks read-only, no network).
- `ssd_rebalance.py` — evens out the two hot SSDs by moving whole titles with their hardlinks (see the top of this doc); tests `test_ssd_rebalance.py`.
- `hdd-spinwatch` — live view: a constantly-spinning icon + a `checks seen` counter that ticks each minute a check runs (§11.1). Unprivileged.

### Validation

- ✅ **Reboot persistence** — confirmed: after `sudo reboot` the pool auto-mounted via
  systemd (mergerfs `/srv/video` 35 TB), and hd-idle / hdd-spinstate / smartd / fstrim all
  came back active+enabled.
- ✅ **Physical spin-down** — confirmed (after the by-id-path fix): the cold HDD reaches
  `STANDBY` when idle, and the spin-state log records `SPUN-DOWN [STANDBY]` with the
  read/written counters unchanged (proving `smartctl` reads it non-wakingly). The SCSI
  spindown command works on this drive (no `-c ata` needed). `hdparm -C` reports `unknown`
  here, which is why the logger uses `smartctl`.
