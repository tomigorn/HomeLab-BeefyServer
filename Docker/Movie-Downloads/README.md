# Movie-Downloads — VPN, torrents, usenet, Radarr and Sonarr on beefy

Everything needed to acquire a movie or a series and file it into the library:
**gluetun** (ProtonVPN) wrapping **qBittorrent**, **Prowlarr** and **SABnzbd**, plus
**Radarr**, **Sonarr** and **Bazarr** outside the tunnel. The folder keeps its
original name although it handles series too (since 2026-10-19); requests come in
via `../Seerr`. Playback is a separate project — see
`../Jellyfin`.

**Deployed 2026-10-09.** The prerequisites below are kept as the rebuild recipe.
How a finished download becomes a correctly named, subtitled, scanned library
item is in [Download → library pipeline](#download--library-pipeline).

## Ports

| Service | URL | Published on |
|---|---|---|
| qBittorrent | `http://192.168.1.102:8080` | gluetun (shares its namespace) |
| Prowlarr | `http://192.168.1.102:9696` | gluetun (shares its namespace) |
| SABnzbd | `http://192.168.1.102:8081` | gluetun (shares its namespace; 8081 inside too, qBittorrent has 8080) |
| VPN status | https://vpn-status-beefy.holy-grail.ch (Holy Grail, homelab-admins) | itself, `:8087` (fastpi only) — see [VPN status](#vpn-status) |
| Radarr | `http://192.168.1.102:7878` | itself |
| Sonarr | `http://192.168.1.102:8989` | itself |
| Bazarr | `http://192.168.1.102:6767` | itself |

## Prerequisites (sudo — these are the only steps that need root)

### 0. The one that can destroy the library — do this FIRST

Storage doc §6 / §14.2-F. If Docker starts **before** mergerfs is mounted, a
container bind-mounts an **empty** `/srv/video`, and an arr will conclude the whole
library is missing and delete its entries. The doc calls this *"a hard
prerequisite, not optional"*.

```bash
sudo install -d /etc/systemd/system/docker.service.d
sudo tee /etc/systemd/system/docker.service.d/10-require-srv-video.conf >/dev/null <<'EOF'
[Unit]
RequiresMountsFor=/srv/video
After=srv-video.mount
Requires=srv-video.mount
EOF
sudo systemctl daemon-reload && sudo systemctl restart docker
```

Do **not** add `nofail` to the merged mount — failing closed is correct here. (The
doc's original snippet also referenced `/srv/audio`; that tier was retired
2026-07-03, so it is left out.)

### 1. The rest

```bash
# Docker always runs as `sudo docker …`: buntu is deliberately not in the docker group.

# Every container has its own uid (table in "Identity" below). /srv/video is shared
# through group `media` (1100); setgid (2775) so new dirs inherit the group.
sudo groupadd -g 1100 media
sudo groupadd -g 65117 hook-secret
sudo groupadd -g 65118 textfile-writers
sudo usermod -aG media,hook-secret buntu
sudo mkdir -p /srv/video/torrents/{movies,tv} \
             /srv/video/usenet/incomplete \
             /srv/video/usenet/complete/{movies,tv} \
             /srv/video/media/{movies,tv} \
             /srv/video/.recyclebin \
             /srv/appdata/{gluetun,qbittorrent,prowlarr,sabnzbd,radarr,sonarr,bazarr,recyclarr}
sudo chown -R 1000:media /srv/video
sudo chmod -R 2775 /srv/video
sudo chown -R 1000:1000 /srv/appdata
sudo chmod 2770 /srv/appdata/{gluetun,qbittorrent,prowlarr,sabnzbd,radarr,sonarr,bazarr,recyclarr}
for a in radarr:65101 sonarr:65102 prowlarr:65103 bazarr:65104 qbittorrent:65105 \
         sabnzbd:65106 recyclarr:65107 gluetun:65116; do
    sudo chown -R "${a#*:}" "/srv/appdata/${a%%:*}"
done

# psmisc gives tier-move its open-file guard (it REFUSES to run without it, since
# it deletes the source after copying); attr gives getfattr for tier queries
sudo apt install -y psmisc attr

# Reclaim ext4's 5% root reserve on the hot SSD. It exists to stop a full disk
# locking out a ROOT filesystem; on a pure media volume it is ~372G of nothing.
# Online, instant, no data touched.
sudo tune2fs -m 1 /dev/sda1
```

Then fill in `.env` and the secret files ("Secrets" below) — at minimum `secrets/wireguard_private_key`, which must be a **second,
separate** ProtonVPN WireGuard key. Reusing fastpi's key makes both tunnels drop
intermittently as the two endpoints fight over one session. Pick a server that
supports **port forwarding** or torrents will never connect.

## Secrets

Files under `secrets/` (gitignored), never in `.env`: `docker inspect` stays clean. How-to: `../_global/docs/secrets-as-files.md`.

| File | Read by | Owner / mode | Mechanism |
|---|---|---|---|
| `secrets/wireguard_private_key` | gluetun | `root:root 0400` | `WIREGUARD_PRIVATE_KEY_SECRETFILE` |
| `secrets/recyclarr.yml` (`radarr_api_key: '…'`, `sonarr_api_key: '…'`) | recyclarr | `65107:65107 0400` | mounted as `/config/secrets.yml`, `!secret` in `recyclarr/recyclarr.yml` |
| `secrets/vpn-status.apikey` | vpn-status, gluetun healthcheck | `65111 0400` | bind `:ro` |
| `secrets/hook/*.apikey` | Radarr/Sonarr hooks | `buntu:hook-secret 0640` | bind `:ro` |
| `secrets/qbit-webui.password` (qBittorrent WebUI user `admin`) | host scripts: night-downloads, clamav-hooks.sh, ../Seerr download-now-setup.sh; containers (read-only mount `/run/secrets/qbit-webui.password`): gluetun `qbit-port.sh`, qBittorrent autorun (`../Antivirus/hook/qbit_session.py`); clear-data-wipe → title-wipe-hook, night-downloads-setup (also writes it into Radarr/Sonarr's qBittorrent clients), post-update check | `65105:buntu 0440` (qBit reads it) | read from the file, sent only as POST body (`scripts/qbit-api.sh`, `night-downloads.py` `qbit_client`): login on 403, `QBT_SID_8080` cookie |

Check: `sudo docker inspect movie-gluetun movie-recyclarr --format '{{range .Config.Env}}{{println .}}{{end}}' | cut -d= -f1` (`WIREGUARD_PRIVATE_KEY` is the image's empty default).

## Deploy

```bash
cd ~/Projects/Docker/Movie-Downloads
docker compose up -d
docker compose logs -f gluetun        # wait for the tunnel + a forwarded port
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/api/v2/app/version   # 403: qBittorrent answers, wants the login
```

Confirm the tunnel is actually carrying traffic before adding a single torrent:

```bash
docker exec movie-gluetun wget -qO- https://ipinfo.io/ip   # must NOT be your WAN IP
docker exec movie-sabnzbd curl -s https://ipinfo.io/ip      # same VPN IP (also movie-qbittorrent, movie-prowlarr)
```

## Storage — one mount, or Radarr copies instead of hardlinking

Every container that touches media gets the **same** `/data` mount
(`/srv/video`), and all paths live underneath it:

The layout is storage doc §13.2 — that doc describes every app in terms of these
paths, so don't improvise alternatives:

```
/srv/video/                     -> /data in every container
├── torrents/movies/            qBittorrent save path (radarr category)
├── torrents/tv/                qBittorrent save path (sonarr category)
├── usenet/
│   ├── incomplete/             unused since 2026-12-18 (SABnzbd scratch is on the NVMe, see below)
│   └── complete/{movies,tv}/   SABnzbd finished, pre-import (categories movies, tv)
├── media/movies/               <- Radarr root folder; Jellyfin reads this :ro
├── media/tv/                   <- Sonarr root folder; Jellyfin reads this :ro
└── .recyclebin/                arr recycle bin — stays on SSD, so deletes and
                                upgrades never wake the HDD (§14.2-D)
```

Separate `/downloads` and `/movies` mounts are the classic mistake: Radarr sees two
unrelated filesystems and every import becomes a full byte-for-byte copy rather
than an instant hardlink. Configure the apps with these **container** paths:

| App | Setting | Value |
|---|---|---|
| qBittorrent | category `radarr` save path | `/data/torrents/movies` |
| qBittorrent | Default Torrent Management Mode | **Automatic** (`auto_tmm_enabled`, 2026-12-19): only then do the category save paths apply; with Manual every torrent went to the default `/data/torrents/movies`, Sonarr's too. Set: `qbit_api … /app/setPreferences --data-urlencode 'json={"auto_tmm_enabled":true}'` (as in [No seeding](#no-seeding)); before: `~/.cache/seerr-decisions/qbit-prefs-before-auto-tmm.json` on beefy (not in git) |
| qBittorrent | seed limits | **no seeding: ratio 0 / 0 min, then stop; upload 5 MiB/s while downloading (1 KiB/s in playback alt mode)** ([No seeding](#no-seeding)) |
| movie-downloads bridge | `ip_range` | subnet `172.28.10.0/24`, dynamic addresses only in `.0/25` (2026-10-28, review S-13): the pinned `.201`-`.205` can never go to another container. Changing it recreates the network: `docker compose down` Seerr, Antivirus, Movie-Downloads, then `up -d` in reverse |
| qBittorrent | no-password bypass | only vpn-status .203, ClamAV queue worker .204 (stops/tags an infected torrent; pinned in compose, added by `scripts/clamav-hooks.sh`), Seerr download-now .205 (moves/starts night torrents; added by `../Seerr/scripts/download-now-setup.sh`), and 192.168.1.2 (Traefik; accepted 2026-11-01, review S-14: fastpi is trusted and DOCKER-USER limits :8080 to it, a second qBittorrent login behind Authentik is not wanted); localhost has no bypass since 2026-10-31 (B-02: `qbit-port.sh` and the ClamAV autorun log in with `/run/secrets/qbit-webui.password`); everything else needs the password, including Radarr/Sonarr (their qBittorrent clients log in as `admin`; credentials written by `scripts/night-downloads-setup.sh` from the secret file), the host scripts and every other bridge (they arrive as the gateway .1, removed 2026-10-28, review S-01). Change: `app/setPreferences` key `bypass_auth_subnet_whitelist`; rollback: `backups/pre-qbit-password-2026-10-28/rollback.sh` (not in git, puts .1 back), `backups/pre-qbit-arr-creds-2026-10-28/rollback.sh` (puts .201/.202 back) |
| SABnzbd | incomplete / complete | `/incomplete` (NVMe, [scratch](#sabnzbd-scratch-on-the-nvme)) / `/data/usenet/complete/movies` |
| Radarr | root folder | `/data/media/movies` |
| Radarr | **Use Hardlinks instead of Copy** | **on** (§13.6) |
| Radarr | Recycle Bin | `/data/.recyclebin`, own cleanup ([Recycle bin](#recycle-bin)) |
| Radarr | qBittorrent client | host `gluetun`, port `8080` |
| Radarr | SABnzbd client | host `gluetun`, port `8081` |
| Sonarr | the same, with category `sonarr` / `tv`, root `/data/media/tv` | see [Series (Sonarr)](#series-sonarr) |
| **Prowlarr** | storage volumes | **none — it gets no `/srv` mount at all** (§13.5) |

No remote-path mapping is needed — every container sees the identical tree.

Two behaviours to set deliberately, both from §14.2:

- **No seeding** (owner 2026-11-09): qBittorrent stops a torrent at completion, Radarr/Sonarr import it and "Remove Completed" deletes the torrent and its download link; only the library copy stays. See [No seeding](#no-seeding).
- **Per-category disk-space limits** in qBittorrent and SABnzbd, so a large pack
  can't start without room and spill onto the cold HDD.

### The mergerfs catch, and why it matters here

`/srv/video` is a mergerfs union of `ssd-hot` and `ssd-hot2` (7.3T ext4 each) and `hdd-cold` (27.3T
xfs) with `category.create=ff`, so new files land on the SSDs (ssd-hot first, ssd-hot2 once it is below its minfreespace) and downloads and
library start life on the same filesystem. Hardlinks work.

**A hardlink cannot span the two branches** — they are separate filesystems on
separate disks. This has nothing to do with ext4 vs xfs and would **not** change if
both were reformatted to match: two ext4 filesystems cannot share hardlinks either.
Do not reach for `mkfs` over this. The moment a movie is demoted to `hdd-cold`, its
hardlink to the still-seeding download breaks and you are paying for two full
copies. Since 2026-11-09 nothing seeds ([No seeding](#no-seeding)), so the download side is gone right after the import.

The nightly mover (`Server/3-Storage-Layout-and-Spindown.md`, "Storage — current state") moves titles nobody played or added for 30 days from the SSDs to the HDD when the SSDs are ≥ 70 % (down to 60 %). It never touches a hardlinked (seeding) file. By hand:

```bash
sudo beefy-mover --plan                                                     # what would move, and why not
sudo ~/Projects/Server/3-Storage-Layout-and-Spindown/tier-move demote media/movies/Dune          # dry run
sudo ~/Projects/Server/3-Storage-Layout-and-Spindown/tier-move demote media/movies/Dune --apply
```

### Storage limits

`/data` is the whole pool (mergerfs `statfs=base`: free = ssd-hot + ssd-hot2 + hdd-cold), so the apps cannot see one disk. The hard stops are mergerfs per-branch minfreespace (each SSD 1479G, the HDD 2800G); the apps stop politely just before the pool has no room left anywhere: 1479 + 1479 + 2800 = **5758 GiB pool free**.

| App | Setting | Value |
|---|---|---|
| Radarr, Sonarr | Media Management → Minimum Free Space | 5896192 MB (= 5758 GiB): imports refused below |
| SABnzbd | Folders → Minimum free space: temporary (NVMe) / completed (pool), auto-resume | `150G` / `5758G`, `fulldisk_autoresume = 1` |
| qBittorrent | no own setting: `scripts/night-downloads.py` (every 2 min) stops every downloading torrent below 5758 GiB pool free and restarts the ones it stopped from 5858 GiB (night torrents follow the night rules again). State `disk_held` in `night-downloads.json`; env `ND_MIN_FREE_GIB` | 5758 GiB |

Hardlinks still work when a download lands on ssd-hot2 or the HDD: mergerfs creates the library folder on the download's branch (tested 2026-10-28).

### SABnzbd scratch on the NVMe

Since 2026-12-18 (owner yes) SABnzbd's temporary download folder is on the NVMe, so articles, RARs and par2 files no longer load the pool disks and unpack reads from the NVMe.

| What | Value |
|---|---|
| Host path | `/srv/scratch/sabnzbd` on the root filesystem (NVMe, ext4), `2775` `65106:media` |
| Container | `/srv/scratch/sabnzbd:/incomplete` in `docker-compose.yaml`; `sabnzbd.ini` `download_dir = /incomplete` |
| Unchanged | `complete_dir = /data/usenet/complete` on the pool, so Sonarr/Radarr paths, remote path mappings and hardlinks stay as they were |
| Why no cross-disk copy of the film | SABnzbd unpacks (also Direct Unpack) from the temporary folder into `_UNPACK_<job>` inside the completed folder and then renames it there: the film is written once, on the pool, and only the RARs live on the NVMe |
| Space | one job at a time: its RARs + par2 (≤ the largest job); SABnzbd pauses below `download_free = 150G` on the NVMe (auto-resume); `BeefyNvmeLow` (fastpi) warns below 250 GB free, figures from `Docker/Seerr/scripts/indexer-usage.py`; storage doc "Capacity 2026-12-18" |
| Old folder | `/srv/video/usenet/incomplete` stays empty; the 77 job folders of the paused queue were moved with SABnzbd stopped (queue ids identical after the restart) |
| Old job paths | see "Moving `download_dir` with a queue" below: queued jobs keep their old absolute path |
| Check | `md.sab-incomplete-nvme`, `md.sab-low-space` (post-update check) |
| Proof on the next night job | while it downloads: `ls /srv/scratch/sabnzbd/<job>` fills with `.rar`/`.par2` and grows, `/srv/video/usenet/incomplete` stays empty, a `_UNPACK_<job>` folder grows under `usenet/complete/<category>` (Direct Unpack), `iostat` shows the NVMe writing and the SSDs only the unpack |
| Roll back | stop `movie-sabnzbd`, restore `backups/pre-sab-nvme-2026-12-18/sabnzbd.ini` and the compose line, move the job folders back from `/srv/scratch/sabnzbd`, `docker compose up -d --no-deps sabnzbd` (backup folder not in git) |

**Incident 2026-12-18/19 (queue paused for 3.5 h):** `download_dir` moved to `/incomplete` at ~21:00, but the 75 queued jobs kept their own admin path `/data/usenet/incomplete/<job>`. At 22:00 the night script resumed them, SABnzbd got "Disk error on creating file /data/usenet/incomplete/<job>/….par2" (the folders had been moved away) and paused the **whole** queue. Nothing alerted: 0 downloads 22:00-01:31. Fixed by hand: one symlink per job `/srv/dlpool/usenet/incomplete/<job> -> /incomplete/<job>` (root:media) and `mode=resume`.

Moving `download_dir` with a queue (do it this way next time):

| Step | How |
|---|---|
| 1. Queue idle | pause the queue (`mode=pause`), wait until no job is `Downloading`/`Extracting`; no night run in between (not 22:00-06:00 or Sunday: the night script resumes jobs, so stop `night-downloads.timer` for the move) |
| 2. Back up | copy `sabnzbd.ini` and `ls` of the old incomplete folder first, check the copy |
| 3a. SABnzbd moves them | change `download_dir` through the UI/API (`mode=set_config&section=misc&keyword=download_dir&value=…`) while the queue is idle and check one job's path (`ls`, resume that one job, `mode=warnings`): on 2026-12-18 the setting change did NOT relocate queued jobs, they kept the old path, so only trust this after that check |
| 3b. or per-job links (what we did) | move the job folders, then for every job `ln -s /incomplete/<job> /srv/dlpool/usenet/incomplete/<job>` on the host: the container's old path `/data/usenet/incomplete/<job>` then lands in the new folder (`root:media`) |
| 4. Prove | resume ONE job, watch `ls` grow and `mode=warnings` stay empty, then resume the rest and the night timer |
| Clean-up | `night-downloads.py` removes a link once its job folder under `/srv/scratch/sabnzbd` is gone (job finished or deleted): once an hour, only symlinks into `/incomplete/`, never a real folder; `ND_LINK_DIR` / `ND_LINK_HOST` override the paths. Log: `removed the old incomplete link: <job>`. Tests: `tests/test_night_downloads.py` `IncompleteLinks` |

Alert when SABnzbd stops (since 2026-12-19): `night-downloads.py` in the low tariff, when SABnzbd is paused **as a whole** (the night script only pauses single jobs) or has a new ERROR warning that is a disk error (`Disk error`, `No space left`, `Permission denied`, `Read-only file system`, last 6 h): logs it every run and sends **one Telegram per pause or error** (`_global/scripts/oob-alert.sh`, env `ND_ALERT`; a failed send is retried next run) with the warning text. It does not resume SABnzbd: resuming without fixing the cause pauses it again. It also writes `night-downloads.prom` (`beefy_night_downloads_sab_paused_since_timestamp_seconds` while paused in the low tariff), pulled by `beefy-idle-pull` for fastpi's `SabnzbdPausedAtNight` (warning, paused > 15 min; Alertmanager mutes warnings 22:00-07:00, the Telegram from the script is the night message). Check after an update: `md.sab-not-error-paused`.

original-audio (mkvpropedit edits in place) takes the shared media lock `/run/lock/beefy-media.lock` (`flock -w 1800` in both units), so it never edits a file the mover is copying.

**Media lock waiters** (2026-12-17): `original-audio`, `original-audio-import`, `language-block-import`, `quality-block` and `phone-fetch` run `flock -w 1800 -E 75 …`. Since 2026-12-17 the SSD->HDD mover (`tier-move`) holds it per file and lets waiters in between files; before, it held it per title for the whole copy: on 2026-12-17 it kept it 04:02–04:52 (Money Heist, ended in a PermissionError), so these units failed after their 30 min wait (04:32/04:33 and original-audio 04:50). A timeout is exit 75 and the unit retries after 5 min (`Restart=on-failure`, `RestartSec=300`, `RestartPreventExitStatus=1 2`: the scripts' own failures still fail, `StartLimitIntervalSec=0`); no failed unit, no red `md.original-audio-units`. The import chain never holds the media lock while it waits for Jellyfin (only the chapter header edit does), so it was not the holder. Tests: `python3 tests/test_lock_waiters.py`; check `md.lock-retry`.

### Disk priority

Goal (owner 2026-11-17): a stream always wins the disk over downloads, imports, scans and the mover. Measured 2026-11-17, test notes below. Exception since 2026-12-18 (owner): the nightly mover runs at best-effort 7, on equal footing with streams, so it is not starved by the night imports; the copy stays capped.

**Result (2026-11-17, download view `/srv/dlpool` live):** under full download load a stream reads as if nothing else ran.

| Stream under full download load | Before | Now |
|---|---|---|
| Slowest reads (p99) | 51-73 ms | 9 ms |
| Read speed | 120-158 MB/s | 425-498 MB/s |
| Without any load (reference) | 7-10 ms, 529-550 MB/s | same |

| Fact | Consequence |
|---|---|
| Data disks run `mq-deadline` (kernel default), NVMe `none`; kernel has `io.prio.class` and `io.cost`, no `io.latency` | `io.weight` / systemd `IOWeight` / Docker `blkio_weight` do nothing (they need BFQ or io.cost); I/O classes (`ionice`, `IOSchedulingClass`, cgroup `io.prio.class`) do work |
| A container sees the pool through a mergerfs process (`system.slice/srv-video.mount`, 2.40.2, no passthrough) | the disk sees all its reads and writes as that mergerfs's: a class or weight on a container cannot reach the disk, only one on the mount's cgroup |
| The nightly ClamAV scan and the mover read and write the branches (`/srv/.disks/*`) directly | their own cgroup counts: the class works |

Live:

| What | How |
|---|---|
| Mover at best-effort 7 (2026-12-18; at idle it got 19 MB/s while the night imports read the HDD, storage doc §5 "Mover speed") | `beefy-mover.service`: `IOSchedulingClass=best-effort`, `IOSchedulingPriority=7`; the copy stays capped by `TIER_BWLIMIT` |
| Nightly scan at idle class | `clamav-scan.service`: `ExecStartPre=+` writes `idle` to the clamav container's `io.prio.class` before each run |
| Downloads behind streams | SABnzbd, qBittorrent, clamav-queue on the download view `/srv/dlpool` (below) |
| Checks | `host.io-sched`, `host.mover-io`, `av.scan-io-idle` (CUSTOMIZATIONS.md) |

Test: 12 GiB "stream" file and an 8 GiB read + 8 GiB write load on `ssd-hot2` (scratch folder, deleted), 3-7 rounds each, nobody playing. Stream = 2 MiB reads at 40 MB/s (latency) then an unthrottled read (MB/s); load = 150 MB/s buffered writes + an unthrottled read.

| Load | Stream reads > 100 ms (of 478) | Stream p99 | Unthrottled read |
|---|---|---|---|
| none | 0 | 7 ms | 551 MB/s |
| through the pool, default | 0-4 | 9-84 ms | 138-529 MB/s, median 272 |
| through the pool, load cgroup `idle` | 0-4 | 9-96 ms | 141-515 MB/s, median 142: no effect |
| on the branch, default (scan, mover) | 74-168 | 130-247 ms | 13-509 MB/s |
| on the branch, load cgroup `idle` | 2-3 | 37-91 ms | 145-523 MB/s |
| through a second mergerfs instance, default | 0-3 | 9-72 ms | 139-529 MB/s, median 158 |
| through a second mergerfs instance in its own cgroup, `idle` | 0-4 | 7-8 ms | 473-527 MB/s |

**Download view `/srv/dlpool`** (2026-11-17, owner yes): a second mergerfs mount of the same branches with the pool's options (`fsname=mergerfs-dl`, same `category.create`, built from the pool's fstab line), its mount unit's cgroup at idle class (`dlpool-ioprio.service`). SABnzbd and qBittorrent (`DL_ROOT` in `.env`) and clamav-queue mount it as `/data`; container paths are unchanged, Radarr/Sonarr/Bazarr/Jellyfin stay on `/srv/video`. Imports still hardlink: the file stays on its branch (tested 2026-11-17: a release written through the view, Radarr Copy import → same inode, 2 links). `docker.service` waits for it (`docker.service.d/11-require-dlpool.conf`); `beefy-branch-order` keeps the emptier SSD first in both views (`Server/3-Storage-Layout-and-Spindown.md`).

| | |
|---|---|
| Install | `sudo Server/3-Storage-Layout-and-Spindown/install-dlpool.sh`, then `sudo docker compose up -d --no-deps qbittorrent sabnzbd` here and `sudo docker compose up -d --no-deps clamav-queue` in `../Antivirus` (pause SABnzbd first) |
| Checks | `host.dlpool`, `host.branch-order`, `md.sab-dlpool`, `md.qbit-dlpool`, `av.queue-dlpool` |
| Rollback | `DL_ROOT=/srv/video` in `.env` and `source: /srv/video` for clamav-queue, recreate the three; `sudo rm /etc/systemd/system/docker.service.d/11-require-dlpool.conf`; `sudo systemctl disable --now dlpool-ioprio.service`; delete the `/srv/dlpool` line in `/etc/fstab` (backup `/etc/fstab.bak-dlpool-*`), `sudo systemctl daemon-reload && sudo umount /srv/dlpool` |

Re-measured on the real views 2026-11-17 (same test, 3 rounds; stream read through `/srv/video` as Jellyfin):

| Load | Reads > 100 ms | Stream p99 | Unthrottled read | its p99 |
|---|---|---|---|---|
| none | 0 | 7-10 ms | 529-550 MB/s | 4-10 ms |
| through `/srv/video` (before) | 3-4 | 51-73 ms | 120-158 MB/s | 330-465 ms |
| through `/srv/dlpool` (now) | 0-5 | 9-107 ms (two of three 9 ms) | 425-498 MB/s | 10 ms |

### Storage retention

Spec `docs/working/specs/2026-11-15-storage-retention-design.md` (owner 2026-11-15). **Deletion on since 2026-11-16** (`retention.conf`; switch on and off below). Moves SSD → HDD stay with the existing mover ([The mergerfs catch](#the-mergerfs-catch-and-why-it-matters-here)).

| Stage, from the clock: the later of the import (series: its latest import) and the last play by anyone (series: any episode; Jellyfin `LastPlayedDate`, owner 2026-11-16: watching resets it) | What |
|---|---|
| day 0–30 | SSD |
| from day 30 | may move to the HDD (every title, kept-forever ones too). Space-based: the mover moves only from 70 % SSD, so a title can stay on the SSD past day 30 |
| day 90 | temporary titles: media files deleted after 7 days of "Leaving soon" (title unmonitored + tagged `retention-deleted` first, then files only, its phone versions with them). "Deleted" = the recycle bin `/data/.recyclebin` for 7 days from the move ([Recycle bin](#recycle-bin)), so the space comes back only after its cleanup |
| HDD > 85 % | temporary titles past day 30 with bytes on the HDD (tier hdd/split, only those bytes counted) leave earlier, oldest import first, until 80 %; our deletions of the last 7 days (still in the recycle bin) count as free; at most 5 such deletions a night, none while the HDD did not drop after the previous night's |
| watching | any version counts (a phone version is its own Jellyfin item that item lists hide: `other_versions` reads it by id); resets the clock (no cap): a title played again leaves 3 months after that play; a reset ends "Leaving soon" and the 7 days start over when it is due again. Extra guard at delete time: nothing in someone's Continue Watching or Next Up or played in the last 14 days is deleted. Missing play data never makes a title look older: Jellyfin unreadable or knowing < 90 % of the files = no deletion that night |
| postponed | in a household collection (Seerr **Collections**): at most 30 days, then deleted anyway (spec) |
| switched on | the date shown is never earlier than switch-on + 14 days (grace for the existing library) |

| Keep forever suggested (`../Seerr/download-now/retention_rules.py`; until 2026-12-15 kept automatically, since then only suggested in Seerr: `suggested` in `retention.json`) | Rule |
|---|---|
| old | released ≥ 12 years ago (year, same as the old-or-niche hook) |
| niche | the hook's niche rule (≥ 2 years old and < 100 TMDB votes film / < 1000 votes series), tag `audio-swiss-german`, or the older-versions / Swiss German profile on a title that is not old. Rare languages: not detectable yet |
| goated | IMDb ≥ 8.0 with ≥ 25 000 votes (Radarr `ratings.imdb`; series: Sonarr `ratings`) |
| stored before 2026-12-15 | the 232 titles the rules had kept stay Keep forever (`default` in `retention.json`): `~/.local/state/movie-downloads/retention-kept.json` (key → first day, reasons); since 2026-12-15 nothing is added (owner: the rules only suggest) |
| never deleted | Keep forever (stored before 2026-12-15, can't be switched off; or someone's ⭐ fan-favourite mark in Seerr; both still move SSD → HDD), the test film Nosferatu (TMDB 653, tag `keep-test`), a series without a Seerr media row (unmapped) |
| choice | Seerr ⭐ fan-favourite marks (`../Seerr/README.md` "My library"), stored in `/srv/appdata/seerr-retention/keep.json` (`keep` = any mark; a series with its TVDB id too); an old "Let it leave" record (`keep: false`) no longer frees an automatic Keep forever title |
| ids | films by TMDB id; series by Seerr's TMDB id, mapped from Sonarr through Seerr's media rows (`externalServiceId`, else TVDB id): Sonarr and Seerr can disagree on a series' TMDB id (seen 2026-11-16: 319013 vs 312697). Protected (never temporary): a series without a TVDB id, without a Seerr row, matched by a row whose Sonarr id and TVDB id disagree, whose Sonarr or TVDB id is claimed by two rows, or that shares its key with another series. Two choices for one series under different ids: keep wins |

| Part | What |
|---|---|
| Classifier | `scripts/retention.py` (`systemd/retention.timer`: boot + every 30 min while awake, as buntu, never wakes beefy): Radarr/Sonarr titles, Seerr media rows, Jellyfin (resume, Next Up, plays, coverage), Seerr Collections, keep store; scans only the SSD branches (HDD: mount check + statvfs only, not mounted = nothing written). A data problem (keep store or `retention-kept.json` unreadable, including permission errors, or missing next to its `.bak`, or holding fewer choices than last seen (`retention-keep-count.json`; choices are never removed, only switched), clock not NTP-synced or its state unreadable (logged on every run), Collections unreadable, Seerr or Jellyfin unreadable, Jellyfin knows < 90 % of the files) is logged `WARNING …` and listed in `problems`: observe goes on, deletion is refused. History: `~/.local/state/movie-downloads/retention-soon.json` (first "Leaving soon" day per title), `retention-night.json` (last delete run, first day seen on; emptied by every run that sees the switch off), `retention-gone.json` (deleted titles), `retention-kept.json` (Keep forever by default once reached). Out `/srv/appdata/indexer-bar/retention.json` (per `movie\|tv/<tmdb>`: dates, default, reasons, tier, size, postponed; `summary`, `promote`) for the Seerr backend |
| Series promotion | an episode played in the last 24 h whose season (and the next) is not fully on the SSD: the 04:31 `--apply` run, after the deletions and the media lock, POSTs each season folder (`media/tv/<Series>/Season NN`) to the loopback promoter (`beefy-promoter`, `Server/3-Storage-Layout-and-Spindown.md` §7), only with `RETENTION_PROMOTE=1` (`retention.conf`), none after 04:40, then waits for its queue until 04:44. A season is cold when one of its videos is only on the HDD (sidecars on the SSD and phone versions on the HDD don't count; promote leaves phone versions on the HDD). Refusals (all videos already on an SSD, rate limit 6/h) are logged, not retried; while it copies the promoter holds beefy awake (`beefy-keep-awake on promoter`), also past 04:44; the log shows the real outcome. Other runs log `would promote …`. Films are never promoted |
| Placeholders after delete | once on, `~/.local/state/movie-downloads/retention-lists.json` (`Leaving soon`, `Left the server`) joins Jellyfin's own lists (`../Jellyfin/README.md` "Native TV: Collections & Trending"): owned titles real, deleted ones placeholders with the download versions. Seerr media rows are never deleted (no clear-data-wipe). Jellyfin's watched state of a deleted title is lost (new item); likes and ratings stay in Floppy |
| Evening digest | every non-dry run writes `~/.local/state/movie-downloads/retention-leaving.prom` (`beefy_retention_leaving_info{key,title,delete_on}` per temporary title leaving within 7 days, date never before 7 days of "Leaving soon"; `beefy_retention_leaving_titles`; none in observe mode); fastpi `beefy-idle-pull` copies it (kept while beefy sleeps), the 19:00 digest lists them ("🗑️ Leaving the server", max 6, by date) |
| Morning metrics | `media-metrics.py` → `beefy_retention_titles{state}`, `beefy_retention_leaving_7d`, `beefy_retention_delete_enabled`, `beefy_retention_bytes{state}` (keep/temporary: temporary = freed once deletion runs), `beefy_retention_leaving_7d_bytes` (from `summary` `keepBytes`/`temporaryBytes`/`leaving7dBytes`); fastpi dashboard `storage` |
| Check | `scripts/retention.py --plan` (every title: keep/delete date, tier, size, SSD until), `--dry-run`; `journalctl -u retention` |
| Tests | `python3 tests/test_retention.py`, `bash tests/test_unit_hardening.sh`; rules `python3 ../Seerr/tests/test_retention_rules.py` |

Switch deletion on (owner only):

1. `scripts/retention.py --dry-run` prints no `WARNING` line and `clock NTP-synced: yes`.
2. `retention.conf`: `RETENTION_DELETE=1`, `RETENTION_ENABLED_ON=<today>` (a date in the future or more than a day before the first run that sees it is refused); commit.
3. `sudo install -m 0644 systemd/retention-delete.service systemd/retention-delete.timer /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now retention-delete.timer`.
4. `sudo bash ~/Projects/Server/9-Night-Schedule/install.sh` (the installed window script then also waits for `retention-delete.service`; until then the window may release while a delete run is still going).
5. `sudo systemctl start retention.service`; the Seerr page then says "Cleanup is on", `md.retention-switch` expects `1 true`.

The delete run (`retention-delete.timer` 04:31, `--apply`) deletes only when: switched on, 04:00–04:40, clock NTP-synced, no data problem, the media lock `/run/lock/beefy-media.lock` free within 4 min, and per title: temporary, its date reached, 14 days of grace after switch-on, 7 uninterrupted days of "Leaving soon" counted from switch-on at the earliest, no queue item, no import in the last 6 h, the fetched title's TMDB/TVDB id matching. At most 20 attempts a night (5 for the space rule); the first error stops the run and the unit fails (exit 1; `retention-night.json` `failed` lists the title, `deleted` counts only the ones that went through), so does 04:40 (checked before every title, also after the lock wait). Each title: unmonitor + tag, then delete the files, then move its phone versions (`… - Phone 1080p.mkv`, [Phone versions](#phone-versions)) into the same bin the way the arrs do (rename; off the HDD branch copy, then remove: the bin lives on the SSDs); a failed move stops the run. Then, lock released, the series promotion above.

Off again: `RETENTION_DELETE=0` (commit), `sudo systemctl disable --now retention-delete.timer`, `sudo systemctl start retention.service` (clears the switch-on state: switching on later again starts a fresh 14-day grace and leaving-soon week; set `RETENTION_ENABLED_ON` to that new day).

### Recycle bin

Every deleted library file (retention, Delete a title, upgrades, language and quality block) sits in `/srv/video/.recyclebin` (`/data/.recyclebin`) for **7 days from the move into the bin**, then it is gone (2026-11-21).

| | |
|---|---|
| Why own | Radarr/Sonarr's cleanup compares each file's date (mtime). They touch the file after the move, but the files belong to SABnzbd (65106), Bazarr (65104) or buntu, so the touch is refused (`utimensat` with a time needs the owner) and swallowed (`RecycleBinProvider.cs` `SetLastWriteTime`; log `UnauthorizedAccessException … SetLastWriteTimeUtc`). Seen 2026-11-18: a file dated 11-11 moved in on 11-17 was purged the next morning |
| Rule | moved at = the later of the file's ctime (set by the rename into the bin, never set back) and its date; deleted once 7 days old. Empty folders go once a day old |
| Where | `scripts/recycle-bin.py`, `systemd/recycle-bin.{service,timer}` 04:37, as buntu, writes only the bin; the maintenance window waits for `recycle-bin.service` (`UNITS` in `Server/9-Night-Schedule/beefy-maintenance-window`). Radarr/Sonarr `RecycleBinCleanupDays` = 0 (backup `backups/pre-recycle-bin-2026-11-21/`, not in git) |
| Guards | the bin must be a real folder named `.recyclebin` on a mounted pool, clock NTP-synced; else nothing is deleted (exit 1). An undeletable file is logged, the rest goes on |
| Folder mode | a folder in `/srv/video/.recyclebin` must be group-writable (2775, group `media`), else `recycle-bin.service` (User=buntu) cannot delete its files. Open 2026-12-01: the test leftover `Invented Film (1901) [tmdbid-0]` (2755, created 2026-11-21) makes the nightly run fail; owner decides, not changed yet |
| Check | `scripts/recycle-bin.py --dry-run` (every file with its delete date), `journalctl -u recycle-bin`, `md.recycle-bin` |
| Install | `sudo install -m 0644 systemd/recycle-bin.service systemd/recycle-bin.timer /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now recycle-bin.timer` |
| Undo | `sudo systemctl disable --now recycle-bin.timer`, then Radarr and Sonarr Settings → Media Management → Recycling Bin Cleanup 7 (counts the file date again) |
| Tests | `python3 tests/test_recycle_bin.py` |

### Delete early

Seerr's **Delete early** button and My library (`../Seerr/README.md` "Delete early", "My library", owner 2026-11-22 / 2026-11-27) queue a job; `scripts/delete-early.py` (as buntu) carries it out.

| Job | What the runner does |
|---|---|
| delete | rules: Seerr's `retention_rules.delete_plan`. Refused: test film / `keep-test`, automatic Keep forever (`retention.json`), not in `retention.json`, no files, 11th delete of the user in 7 days. Asks first: a ⭐ fan-favourite mark someone else set (keep store) → each setter (an old mark without a setter → the owner, Seerr user 1); someone else mid-watch (Jellyfin: a film with a resume point on any version, a series or season with an episode played in the last 30 days and not every episode played) → that viewer (Jellyfin user → Seerr user by Seerr's Jellyfin link or the identity map's subject; none → the owner). Else, under the media lock: the same steps as retention (unmonitor + tag `retention-deleted`, files through Radarr/Sonarr into the [Recycle bin](#recycle-bin), phone versions moved the same way, `retention-gone.json` = *Left the server* list), side files (`<video>.de.srt`) recorded and moved with it; a season: only its files, season and its episodes unmonitored, no tag. A whole title's Seerr status goes to *unknown* (`POST /media/<id>/unknown`): a film shows **Request** at once, a series' seasons after the nightly availability sync; the Seerr row and its requests stay (no [Clear Data](#delete-a-title)) |
| answer | only an asked person counts; one no = denied, all yes = deleted; 7 days without an answer = expired (not deleted) |
| restore | the deleter, a requester or a manager, while in the bin: each file moved back to its old path (the newest copy in the bin, never over an existing file), monitored again, tag removed, `RescanMovie` / `RescanSeries`, Jellyfin told (`/Library/Media/Updated`), Seerr status *available*, off the *Left the server* list |

| Part | What |
|---|---|
| Units | `systemd/delete-early.path` (a job file appears), `delete-early.timer` (every 30 min while awake: expiry, approved deletes the media lock held back), `delete-early.service` (writes the state dir, the job folder, `/run/lock`, `/srv/video/media`, `/srv/video/.recyclebin`) |
| Notices | Jellyfin pop-up on the person's live sessions (Jellyfin display language EN/DE); Telegram (EN) for the owner through `_global/secrets/oob-alert.env`, others only when listed in `secrets/delete-early-telegram.json` (`{"<Seerr user id>": "<chat id>"}`, gitignored; nobody today) |
| State | `~/.local/state/movie-downloads/delete-early.json`, audit `delete-early-audit.jsonl` (one JSON line per event); every run `delete-early-watching.json` (`{key: [{uid, name}]}` from each Jellyfin user's 300 most recent plays, for the confirm preview in Seerr; Jellyfin down = old file kept) |
| Check | `scripts/delete-early.py --list`, `journalctl -u delete-early`, `md.delete-early`, `md.delete-early-watching` |
| Install | `sudo install -d -o 65127 -g buntu -m 2770 /srv/appdata/seerr-delete-early`, `sudo install -m 0644 systemd/delete-early.service systemd/delete-early.path systemd/delete-early.timer /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now delete-early.path delete-early.timer` |
| Off | `sudo systemctl disable --now delete-early.path delete-early.timer` (jobs then wait; the Seerr button still queues them) |
| Tests | `python3 tests/test_delete_early.py` |

### Retention guard

A title tagged `retention-deleted` (Delete early, retention) must stay unmonitored without a file until someone requests it again. Battleship Potemkin came back on 2026-12-16 (re-monitored + `UserInvokedSearch`, trigger never found); the guard catches that while the logs exist (owner OK 2026-12-29).

| Part | What |
|---|---|
| Run | `scripts/retention-guard.py` (buntu), `systemd/retention-guard.timer` every 10 min while beefy is awake (never wakes it; one Radarr and one Sonarr list, Seerr's request list only when a title is back) |
| Title back | tagged + monitored or with a file (Radarr `hasFile`, Sonarr episode files) |
| Seerr request in the last 24 h | tag removed (wanted again), one Telegram line with who; nothing else changes |
| No such request | ONE Telegram message (what changed, Radarr/Sonarr history of the last 24 h: eventType, `data.releaseSource`, `downloadClient`; Seerr requests ever) and the title is set to unmonitored; **a file is never deleted** |
| Once | `~/.local/state/movie-downloads/retention-guard.json`: the same title and state is reported once, forgotten when clean (a return is reported again) |
| Fail safe | Seerr unreadable: nothing changed, exit 1; untagged titles are never touched |
| Check | post-update `md.retention-guard`, `CUSTOMIZATIONS.md` row; `scripts/retention-guard.py --dry-run` shows what it would do |
| Tests | `python3 tests/test_retention_guard.py` |

## Download → library pipeline

What happens after Radarr grabs a release, end to end. Everything below is set
via the apps' APIs (it lives in `/srv/appdata`, not in git) **except** the
quality/naming policy, which is `recyclarr/recyclarr.yml` in this folder.

```
SABnzbd ─ /data/usenet/complete/movies/<job>/ ─┐  Radarr: completed download handling
qBit ──── /data/torrents/movies/<torrent>/ ────┤  (checks every 1 min)
                                               ▼
        usenet: MOVE (atomic rename) · torrent: HARDLINK (qBit stopped, link removed)
                                               ▼
  /data/media/movies/<Title> (<Year>) [tmdbid-<id>]/<Title> (<Year>) [tmdbid-<id>] - [<CF>][<Quality>][<Audio>][<HDR>][<Codec>]-<Group>.mkv
                    ┌──────────────────────────┴───────────────────────────┐
     Radarr Connect "Jellyfin" (Emby/Jellyfin type)       Radarr SignalR feed -> Bazarr
     on import/upgrade/rename/delete:                      (movie updated event, search NOT
     POST /Library/Media/Updated, /data/media/ -> /media/   deferred) -> immediate subtitle search
     + Jellyfin real-time monitor (inotify)
                    ▼                                                      ▼
     Jellyfin refreshes that folder: TMDB metadata,       <name>.en.srt / .de.srt /
     poster/backdrop, ffprobe media info, trickplay        .en.forced.srt next to the file
     (during the scan, while the file is still on SSD)     (Jellyfin real-time monitor sees them)
```

### Paths and hardlinks

| | host | container |
|---|---|---|
| SABnzbd complete (category `movies`, folder `movies`) | `/srv/video/usenet/complete/movies` | `/data/usenet/complete/movies` |
| qBittorrent category `radarr` save path | `/srv/video/torrents/movies` | `/data/torrents/movies` |
| Radarr root folder | `/srv/video/media/movies` | `/data/media/movies` |
| Jellyfin library `Movies` | `/srv/video/media/movies` | `/media/movies` (`:ro`) |

- One `/data` mount in qBit, SAB, Radarr and Bazarr → same filesystem as far as
  Radarr can tell, so **Use Hardlinks instead of Copy** works and no remote-path
  mapping exists. Jellyfin is the only one with a different view, hence the path
  mapping in the Jellyfin Connect entry.
- mergerfs (`category.create=ff`, non-path-preserving): `link()`/`rename()` are
  done on the branch the *source* file is on and the target directory is cloned
  there if missing. Downloads land on `ssd-hot` (or `ssd-hot2` after an overflow), so the library copy is created on
  that branch too — even for a movie whose older version was demoted to `hdd-cold`.
  A hardlink can therefore only fail if the download itself spilled to the HDD
  (per-branch `minfreespace`: 1479G on the SSDs, 2800G on the HDD); Radarr then falls back to a copy, which is correct.
- Verified 2026-10-19 through the Radarr container: `ln /data/torrents/movies/x
  /data/media/movies/x` → same inode, link count 2, both on `ssd-hot`.
  (`stat` *through mergerfs* can show a stale link count for ~1 s; check the
  branch, `/srv/.disks/ssd-hot/...` or `ssd-hot2`, when in doubt.)
- Usenet is always moved (nothing seeds). Torrents are hardlinked; qBit stops
  them at completion (no seeding), then Radarr's "Remove Completed" deletes the torrent
  and its download-side link — the library link is untouched.
- Identity: no container runs as `buntu` (1000, sudo). Each app has its own uid, in linuxserver non-root mode (no root PID1, `cap_drop: ALL`):

  | uid | App | Primary gid | Extra groups |
  |---|---|---|---|
  | 65101 | radarr | 1100 media | 65117 hook-secret |
  | 65102 | sonarr | 1100 media | 65117 hook-secret |
  | 65103 | prowlarr | 65103 | |
  | 65104 | bazarr | 1100 media | |
  | 65105 | qbittorrent | 1100 media | 65118 textfile-writers |
  | 65106 | sabnzbd | 1100 media | 65118 textfile-writers |
  | 65107 | recyclarr | 65107 | |
  | 65111 | vpn-status | 65111 | |
  | 65116 | gluetun (root, owns `/gluetun` files) | | |

  `media` is the primary gid because `/srv/video` is mergerfs: FUSE passes only the primary gid, `group_add` does not count there. `UMASK=002` keeps files group-writable, which the kernel's `protected_hardlinks` needs for Radarr's hardlinks. `/srv/appdata/<app>` is owned by the app, group `buntu` via setgid, so the host scripts still read the API keys; `o-rwx`. Radarr's own "Set Permissions" is off (not needed).
  SABnzbd "Permissions for completed downloads" = `775` (since 2026-10-20: files unpacked from RARs kept the archive's `644`).
- SABnzbd unwanted extensions (since 2026-10-20): `exe bat cmd com scr pif lnk msi msp ps1 vbs vbe js jse jar hta wsf wsh cpl reg dll apk` → job aborted (fake-video malware releases), on top of the ClamAV scan.

### Indexers (Prowlarr)

All Newznab, synced by Prowlarr to Radarr (movie categories 2000-2090) and Sonarr (TV 5000-5090, anime 5070).

| Indexer | Priority | Base URL | App profile | Limits (Prowlarr query/grab limit) | Added by |
|---|---|---|---|---|---|
| NZBgeek | 25 | `https://api.nzbgeek.info` | Standard (RSS + search) | none | UI |
| NzbPlanet | 26 | `https://api.nzbplanet.net` | Standard (RSS + search) | 20,000 API calls per day (query limit 20000, unit Day) | UI |
| Treasure Maps | 27 | `https://treasure-maps.com` | Standard (RSS + search) | Supporter until 2031-11-17: no search limit (query limit off), 400 downloads a day (grab 400, unit Day), max 5 requests/s ([rules](#treasure-maps-rules)) | `scripts/treasure-maps.sh` |

Priority (set 2026-10-26, owner):
- Only a tie-breaker: Radarr/Sonarr pick by quality and custom format score first; priority decides only between equal releases. Lower = preferred.
- Unlimited before limited: NZBgeek 25, NzbPlanet 26, Treasure Maps 27, torrents 40, NZBIndex 50 (owner 2026-10-28, Supporter: 400 grabs a day).
- Treasure Maps 27 (was 30): set by `PRIORITY` in `scripts/treasure-maps.sh`, re-run it.
- Change: Prowlarr -> Indexers -> edit -> Indexer Priority (or the API), then `ApplicationIndexerSync`; Radarr/Sonarr follow. Check: `GET /api/v3/indexer` on both shows the same numbers.
- The query/grab limits stop Prowlarr before the indexer blocks the account (Prowlarr counts a rolling 24 h for unit Day). The same limits feed the usage bar above Seerr: `../Seerr/README.md` "Indexer bar" (`../Seerr/indexer-bar/limits.toml`, keep both equal).

- Treasure Maps is the German source: tags German releases with the standard category too (`2040` + `Movies - DE/HD`), so the normal sync categories find them. Knives Out 2019: 31 `German.DL` releases, the other two indexers 0.
- RSS on since 2026-10-28 (Supporter, no search limit): profile "Standard" in the script; Radarr (30 min) and Sonarr (15 min) poll it, a few calls an hour, far under 5 requests/s. Prowlarr re-syncs enableRss from the profile.
- Prowlarr spaces requests to one indexer by its own fixed minimum interval (observed ≥ 1 s between two queries), far under 5/s; there is no per-indexer rate field to raise.
- `scripts/treasure-maps.sh` reads the key from `secrets/treasure-maps.apikey` (gitignored, 600) on every run, enables the indexer and is idempotent. New key: replace the file, re-run the script. A rejected key makes it exit 1 and change nothing.
- **Enabled and in use** (priority 27, RSS on, grab limit 400/day, no search limit). Account was replaced after the 2026-10-19 block (duplicate after the site migration).

### FlareSolverr
Local image `flaresolverr-local:current` (`flaresolverr/Dockerfile`): the newest upstream release plus every Debian upgrade. Upstream's image shipped Chromium 152 (8 critical, 292 high CVEs) and Chromium runs `--no-sandbox` on 1337x/EZTV pages, in gluetun's namespace next to qBittorrent and Prowlarr (security scan 2026-10-31). The nightly auto-update skips it (local build); a weekly job rebuilds it instead.

| Step | Command (in `Docker/Movie-Downloads`) |
|---|---|
| Weekly rebuild | timer `flaresolverr-rebuild` (Thu 04:27, maintenance window; buntu + docker group like auto-update) runs `scripts/flaresolverr-rebuild.sh`: resolves `ghcr.io/flaresolverr/flaresolverr:latest` to a digest, `docker build --network host --pull --no-cache` with `apt-get upgrade`, compares packages + app code with the running image; unchanged = nothing else happens |
| Swap | old image → `flaresolverr-local:rollback` (one kept, the one before it removed), new → `:current`, driver copy (undetected_chromedriver patches it in place, owned 65119) written by root in a throwaway container (old one kept as `chromedriver.rollback`), `docker compose up -d --no-deps flaresolverr` |
| Tests (through the VPN: FlareSolverr and Prowlarr live in gluetun's namespace) | the image, not one website: container healthy, FlareSolverr's `/health` ok, a FlareSolverr `request.get` of example.com (no Cloudflare) ok, Prowlarr FlareSolverr proxy test, then every enabled Prowlarr indexer tagged `flaresolverr` (1337x, EZTV and their old-rare twins): at least one must test ok (each test capped at 60 s, a timeout counts as blocked; the first ok ends the loop, so verify stays well under the unit's 20 min even when all are blocked, rollback re-verify included; env `FS_TEST_TIMEOUT`). All of them failing with an unsolved Cloudflare challenge (FlareSolverr's "Error solving the challenge. Timeout after 60 seconds", or Prowlarr's own timeout) while the rest passes = "image OK, sites blocked by Cloudflare": no rollback, no alert, one info line in the journal (upstream cannot solve Cloudflare's checkbox, FlareSolverr issue 1835); any other indexer error fails the rebuild. Last: `post-update-check.sh Movie-Downloads` (flaresolverr checks) |
| Failure | build failed: nothing changed; tests failed: `:rollback` + old driver back, recreate; Telegram (`_global/scripts/oob-alert.sh`) in both cases. Log `journalctl -u flaresolverr-rebuild`, build log `/var/lib/flaresolverr-rebuild/build.log` |
| By hand | `sudo systemctl start flaresolverr-rebuild` (only when changed); force a swap: `sudo systemd-run --wait --pipe -p User=buntu -p Group=buntu -p SupplementaryGroups=docker -p StateDirectory=flaresolverr-rebuild $PWD/scripts/flaresolverr-rebuild.sh --force` |
| Install | `sudo install -m 0644 systemd/flaresolverr-rebuild.* /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now flaresolverr-rebuild.timer` |
| Check | `sudo ../_global/scripts/post-update-check.sh Movie-Downloads` (`md.flaresolverr-chromium`: Chromium = driver major, at least 156; `md.flaresolverr-rebuild`: timer on, last run ok) |
| Test | `tests/test_flaresolverr_rebuild.sh` (fake docker, FlareSolverr and Prowlarr: unchanged, swap, rollback, build failure, `--force`, health / plain request / indexer outcomes incl. all indexers blocked by the challenge, hanging tests, first ok stops the loop) |

### Treasure Maps rules

Provider terms (owner, 2026-10-28), account upgraded to Supporter, valid until **2031-11-17**:

| Rule | What it means for us |
|---|---|
| Burst limit | max **5 requests/s** per user over all API + RSS endpoints; more = HTTP 429, repeated abuse = suspension. Prowlarr spaces its calls ≥ 1 s; `nfo-scout.py` waits `NS_CALL_DELAY` (1 s) between calls. Never add a parallel caller |
| Search limit | none for regular accounts (`t=user`: `apirequests` 999999); the 100/day was the 30-day trial only |
| NZB downloads | separate daily limit per tier. Supporter: **400/day** (`t=user` `downloadrequests`), = Prowlarr grab limit 400 + bar `downloads = 400` in `../Seerr/indexer-bar/limits.toml` |
| Newznab vs REST | `*arr` use Newznab (`?apikey=` in the URL, so a URL with the key is never logged or posted). The separate REST API (key in a header) is for custom scripts only, not for `*arr` |
| API key | personal: never in git or logs (`secrets/treasure-maps.apikey`, gitignored, 600); leaked = reset it on the site, replace the file, re-run `scripts/treasure-maps.sh` |
| Data | no re-hosting, mirroring or redistributing; no circumventing restrictions |

Self-set caps (not provider limits): night search ≤ 200 searches a night (`NS_TM_MAX`), NFO scout ≤ 50 getnfo calls and ≤ 100 searches per 24 h. Check the real numbers without printing the key: `t=user` on the Newznab endpoint (username, role, `apicurrent`, `downloadcurrent`, `downloadrequests`, expiry).

Torrent indexers (`scripts/torrent-indexers.sh`, idempotent, also the FlareSolverr proxy). Each one twice:

| Indexer | Priority | Min. seeders | App tag (Radarr/Sonarr) | Used for | Via |
|---|---|---|---|---|---|
| 1337x, EZTV (Sonarr only), The Pirate Bay, Knaben | 40 | 5 | none | every title | 1337x/EZTV: FlareSolverr (Prowlarr tag `flaresolverr`, Cloudflare); others direct; 1337x on the mirror `https://1337x.st/` (`BASE_1337X` in `scripts/torrent-indexers.sh`): `1337x.to` answers the VPN exit with Cloudflare error 1006 (IP banned, 2026-11-03), the mirrors only with the challenge FlareSolverr solves |
| same four, `<name> (old-rare)` | 40 | 1 | `old-rare` | only titles tagged `old-rare` (= on Any quality, [Old and rare titles](#old-and-rare-titles)) | same |

- RSS (2026-12-18): the `(old-rare)` twins of 1337x and EZTV use the Prowlarr app profile **Search only**: their feed is the main copy's, and Radarr (30 min) and Sonarr (15 min) polling both copies at the same second hit 1337x's Cloudflare limit (HTTP 429, error 1015: Prowlarr paused it 1-20 min, the digest showed "1337x paused: too many searches" ×4 and "works again"). Searches still use both. Check `md.prowlarr-twin-rss`.

- Owner 2026-10-26: 5 seeders for normal titles, 1 for old & rare (they may have one seeder). Usenet unchanged.
- Radarr/Sonarr: a tagged indexer is used only for titles with a matching tag; untagged indexers for all. An old-rare title sees both copies (same results, the min-1 copy keeps the 1-seeder ones).
- Prowlarr's sync (also "Sync App Indexers", forced) overwrites `minimumSeeders` in the apps but keeps app-side tags, and never pushes its own tags (tested 2026-10-26). So: seeders in Prowlarr (`appMinimumSeeders`), `old-rare` tag set app-side by the script after the sync. Change: `MINSEEDERS` / `RARE_MINSEEDERS` in the script, re-run it.
- Radarr refuses an indexer whose empty test query returns nothing in movie categories ("No Results in configured categories"); The Pirate Bay hits this now and then. Re-run the script later; Prowlarr retries on its own sync too.

### Wrong-film guard

Found 2026-10-20: Treasure Maps answers an ID search (`imdbid`/`tmdbid`/`tvdbid`) with every title match and stamps the *searched* IDs on all of them. Radarr/Sonarr trust indexer IDs over title + year, so a search for *Night of the Living Dead* (1968) grabbed the 1990 remake twice (NZBgeek/NzbPlanet return only the right film). The same risk hits Sonarr: a same-named series from another year.

The shared `scripts/grab-guard.sh` runs On Grab in both apps.

| | |
|---|---|
| Radarr | parses the release year (`/api/v3/parse`); more than 2 years off the movie's year *and* secondary year → queue item removed from SABnzbd/qBit, blocklisted, Radarr searches again |
| Sonarr | parses the year from the release title (`parsedEpisodeInfo.seriesTitleInfo.year`) and keeps it when it is within 2 years of the series start year, inside the series run (`firstAired` year to `lastAired` year, or the current year while it continues) or within 1 year of the grabbed episodes air years (`sonarr_release_episodeairdates`, else `/api/v3/episode` for `sonarr_release_seasonnumber`): groups name a season pack with the season air year (`The.Boys.2024.S04`, 2026-10-27). A same-named series outside the run → removed, blocklisted, re-searched |
| Kept | no year in the title, ±2 years (premiere vs release year: *Plan 9 from Outer Space* is 1957 on TMDB, 1959 in release names), unknown app-side year; Sonarr daily shows carry an air date, not a title year, so they are always kept |
| Cost | each wrong grab uses one of Treasure Maps' 400 grabs/day and a few seconds of download |
| Not covered | a remake / same-named show with the same title *and* year; a release whose title carries no year |
| Queue lookup | by download id over the whole queue with `includeUnknownMovieItems=true` (Sonarr `includeUnknownSeriesItems`), never the `movieIds`/`seriesIds` filter: a release the app cannot map to the title (the wrong year, *A Separation* 2026 vs 2011, 2026-10-24) is queued with `movieId` null, which the filter and the default listing both hide, so the guard never saw it |
| Detached | both apps write the grab history and list the queue item only after the script returns, so removals run in a detached background copy (`GG_DETACH=0` = inline, log `/config/grab-guard.log`); inline, the queue and history lookups could never succeed (Radarr until 2026-11-09: history and queue `added` = the second the inline guard gave up, 5 of 6 removals ended in `check by hand`) |
| Blocked groups (2026-12-16) | Sonarr release profile `block-groups: …` (global): `QHstudIo` (Chinese repacks of Disney+: every track named in Chinese, Chinese subtitles default); check `md.sonarr-block-groups` |
| Blocked terms per series (2026-12-17) | Sonarr release profile `block-terms: R2 (Code Geass sequel numbering)`, tag `block-r2` (only *Code Geass*): must not contain `/\bR2\b/i`. Sonarr reads `…R2.Ep.04…` as absolute episode 4 = S01E04 (R2 is season 2): two wrong grabs 2026-12-15, imported by hand as S02E04/05; season 2 releases are named `S02Exx`. Check `md.sonarr-block-r2` |
| Duplicate job (2026-12-17) | runs first, inline: a usenet grab whose release name is already in the SABnzbd queue under another job → the new job is deleted there (`mode=queue&name=delete`), the first one stays (two grabs at once: only the job later in the SABnzbd queue goes, exactly one survives) (paused night jobs stay paused); no blocklist, no new search, the app's queue untouched. Cause: Radarr/Sonarr run three commands at a time; three long searches (a bulk `SeriesSearch`, or searches requeued at Sonarr start after a cold boot) hold all three, `RefreshMonitoredDownloads` waits (41 min to 5 h on 2026-12-16), the app's queue stays empty and the next search sends the same release again (Barry, Slow Horses, Psycho-Pass, The Expanse: 82 jobs on 2026-12-15/16). Torrents: same info hash, qBittorrent keeps one. SABnzbd's own duplicate detection stays off (it also matches the history: a wanted re-download of the same name would be dropped). Key `/secrets/sabnzbd.apikey` (`GG_SAB_KEY`), `http://gluetun:8081` (`GG_SAB_URL`); SABnzbd not readable = grab kept. Check `md.radarr-sab-dupes`, `md.sonarr-sab-dupes` |
| Year rule | `scripts/guard-year.jq`, the one copy: the guard and the [watchdog backstop](#queue-watchdog) both run it |
| Season numbering (Sonarr, 2026-12-14) | `scripts/guard-season.jq`: a release in another numbering scheme (an old Blu-ray pack calling episodes 52–102 "S02", Black Clover) is removed like a wrong year when its episode airs more than 3 days later (streaming services release up to 2 days before TV), it is a Blu-ray/Remux of a season that started less than 90 days ago or is still airing, or it is a whole-season pack of a season still airing; a release group caught once stays refused for that series and season (`/config/numbering-caught.json`: series id, season, group, example, date; `/srv/appdata/sonarr/`); specials not checked; Telegram "Wrong-numbered release" |
| Fallback | queue DELETE failing or not in the queue after `GG_WAIT` (300 s) → the `grabbed` history record with the same download id is marked failed (`POST /history/failed/{id}`: blocklist + new search); no record or the call fails → `check by hand` |
| Telegram | every wrong-year or dub-only case (removed / marked failed / check by hand) writes `<config dir>/guard-events/*.json` (`/srv/appdata/radarr`, `/srv/appdata/sonarr`); [Queue watchdog](#queue-watchdog) handles it within 15 min (removed / marked failed → morning digest, check by hand → Telegram) and deletes the file. The containers hold no bot token: no secret mount, no outbound call from the apps |
| Dub-only | the grabbed release title is on `/config/dub-only.json` ([NFO scout](#nfo-scout): ≥ 2 languages in the NFO, the original missing) with the same title id and younger than 30 days → same removal as above (queue lookup, remove + blocklist + re-search, history fallback), whatever the year. Exact title match only; no list or an unreadable one = no action. Morning digest entry (`guard_removed`); `Dub-only release` Telegram only when it could not be removed |
| Registered by | `scripts/language-policy.sh` (both apps, idempotent) |
| Tests | `tests/test_grab_guard.sh`, `tests/test_grab_guard_sonarr.sh`; live: `sudo docker exec movie-radarr env radarr_eventtype=Grab radarr_movie_id=<id> radarr_release_title=<name> radarr_download_id=x GG_WAIT=0 GG_DETACH=0 bash /scripts/grab-guard.sh` (Sonarr: `movie-sonarr`, `sonarr_eventtype`, `sonarr_series_id`, `sonarr_release_title`, `sonarr_download_id`) |

### Codec minimum size

Owner rule 2026-11-16: the minimum size per minute of runtime depends on the codec. Radarr/Sonarr size limits are per quality only (custom-format sizes are absolute GB), so the native minimum is the lower value and `scripts/grab-guard.sh` (On Grab, [Wrong-film guard](#wrong-film-guard)) checks the codec.

| | |
|---|---|
| Minimum | x264 / H.264 / AVC **25 MB/min**; x265 / HEVC / AV1 **15 MB/min**; no codec in the release title = 25 |
| Qualities | WEBDL / WEBRip / Bluray 720p and 1080p. Not checked: 2160p, remux, HDTV, SD (native minimums stay) |
| Native minimum | Recyclarr `quality_definition`: Bluray-720p and Bluray-1080p 15 in both apps (TRaSH: Radarr 25.7 / 50.8, Sonarr 17.1 / 50.4); WEB stays TRaSH (Radarr 12.5, Sonarr 10 / 15) |
| Math | release size (MiB, as the apps) ÷ runtime: Radarr movie `runtime`; Sonarr series `runtime` × `sonarr_release_episodecount` (a season pack: size ÷ episodes ÷ episode runtime). Runtime or size unknown = kept |
| Below | same path as a wrong film: queue item removed, blocklisted, re-searched (history markAsFailed fallback); digest `guard_removed`, Telegram "Undersized release" only when it could not be removed |
| Kept | a person's pick: grab history `releaseSource` `InteractiveSearch` / `ReleasePush` (Seerr manual page, [Download anyway](../Seerr/README.md#download-anyway), Pick another release, the app's interactive search), a title tagged `override`, or no grab history record within `GG_WAIT`. A wrong year or dub-only release is reported as that |
| Rule | `scripts/guard-size.jq`, the one copy (guard and dry run) |
| Log | `/config/grab-guard.log`: `movie 5: grabbed '<release>' is x264 at 20.5 MB/min, below 25 MB/min: removed, …` / `…: kept, picked by hand` |
| Dry run | `scripts/codec-size-report.py [-n 15]`: existing files (mediaInfo codec, app runtime) below their codec minimum; report only, files are never touched |
| Tests | `tests/test_guard_size.sh`, `tests/test_grab_guard.sh`, `tests/test_grab_guard_sonarr.sh`, `python3 tests/test_codec_size_report.py`, `QualitySizes` in `tests/test_scoring_order.py` |

Dry run 2026-11-16 (existing files, per file): Radarr 68 checked (all x264), 0 below; Sonarr 615 checked, 15 below: 13 x264 WEB-DL 1080p at 21.8–25 MB/min (*Rick and Morty* S03–S04 German DL, *The Office* 2001), 2 x265 anime Blu-ray episodes (*The Eminence in Shadow* S02, 14.3 / 14.6 MB/min; their pack averages more). Anime: 2 of 204 below. 2160p files all above their native minimums except 9 Sonarr WEB-DL-2160p episodes (17.6–23.3 vs 25), so the 2160p minimums stay.

```bash
scripts/codec-size-report.py          # existing files below their codec minimum (report only)
bash tests/test_guard_size.sh         # rule
```

### Queue watchdog

`scripts/queue-watchdog.py` (beefy host, `systemd/queue-watchdog.timer`, every 15 min, first run 15 min after boot) sends **one** Telegram per item that needs a hand; what the apps handle themselves goes to fastpi's 06:30 morning digest instead.

| Message | Where | When |
|---|---|---|
| blocked: state `importBlocked` / `importPending` / `failedPending`, or status `warning` / `error` (needs a manual import) | Telegram | after `QW_BLOCKED_MIN` (30 min); several in one run = one message per app: up to 10 titles, each with a one-line reason (auto-import refusal, "not an upgrade … Delete download", else the first status message), count, queue link (2026-12-18); 22:00–07:00 held, sent on the first run from 07:00 if still blocked |
| blocked only as "not an upgrade" (every message of the download: not an upgrade / existing file; a sample file's group (`…-sample.mkv`: "Sample") is left out when the main file has messages, 2026-12-18; owner 2026-12-01) | Telegram, link to the Manual interaction page's **Delete download** ([Seerr README](../Seerr/README.md#manual-interaction)) instead of the queue | after 24 h (`Config.not_upgrade_hours`) instead of 30 min, once; never deleted automatically |
| guard "could not be removed: check by hand" | Telegram | at once; 22:00–07:00 held (event file kept), sent from 07:00 |
| indexers disabled after failures | digest `indexers_disabled`, Telegram once when still disabled after `QW_INDEXER_PAGE_HOURS` (24 h) | the apps re-enable an indexer after their backoff (at most 24 h), so shorter outages fix themselves (1337x: ~2 Telegrams a day until 2026-11-30); 22:00–07:00 held |
| guard removed / marked failed, re-searching (wrong film, dub-only, [undersized](#codec-minimum-size)) | digest `guard_removed` | at once |
| Radarr/Sonarr "matched to movie/series by ID" imported by the watchdog ([below](#id-matched-imports)) | digest `auto_imported` | at once |
| finished season pack with fewer episodes than the season: imported, missing ones searched ([below](#partial-season-packs)) | digest `partial_imported` (`<series> Sxx: imported 8 of 10, searching E09, E10`) | next run after the import landed |
| "matched … by ID" download of the wrong year ([backstop](#removals-backstop-and-fakes)) removed, blocklisted, re-searched | digest `guard_removed` | at once |
| fake download (executable / dangerous / encrypted file) removed, blocklisted, re-searched ([below](#removals-backstop-and-fakes)) | digest `malware_removed` | at once |
| download no title knows, its folder gone: client entry removed ([below](#removals-backstop-and-fakes)) | digest `orphan_removed` | at once |
| superseded "not an upgrade" download deleted, on (`QW_DELETE_SUPERSEDED=1` in the unit, [below](#removals-backstop-and-fakes)) | digest `superseded_removed` | at once |
| one of those removals failed | Telegram | at once, once per download; 22:00–07:00 held |
| failed (status `failed`, the app re-searches) | digest `failed` | at once |
| stalled (`downloading` / `queued`, `sizeleft` not smaller) | digest `stalled` | after `QW_STALL_HOURS` (6 h) |
| indexer disabled for a request limit (429, `API Request Limit reached`, too many requests; any indexer) | digest `indexer_rate_limited` | at once, once while it stays limited |
| indexers recovered | digest `indexer_recovered` | at once |
| subtitle repaired / suspect ([Subtitle check](#subtitle-check)) | digest `subtitle_repaired` / `subtitle_suspect` | at once |
| new burnt-in hit in the library ([Burnt-in check](#burnt-in-check)) | digest `burnin_hit`, written by `burnin-check.py library run` to `~/.local/state/movie-downloads/burnin-events` | at once |
| permanent test film *Nosferatu* (TMDB 653, [public-domain-tests.md](public-domain-tests.md)) not in Radarr, or no file and nothing queued / without tag `keep-test` | digest `test_film_missing` / `test_film_untagged` (never Telegram, never a check failure) | every run, one line per day |

| | |
|---|---|
| Indexers | `/health` of each app: digest at once, **one** Telegram when still disabled after 24 h (`IndexerStatusCheck`, `IndexerLongTermStatusCheck`: indexer names, disabled until / last error when `/indexerstatus` answers, fix `System → Status → test all indexers` or `POST /api/v3/indexer/testall`), recovery = digest. Never runs testall itself. State key `indexers/<app>` |
| Indexer exceptions | no alert for Treasure Maps backoffs (daily download limit or 429 burst: error empty or 429 / limit) and The Pirate Bay (flaky "no results", [Indexers](#indexers-prowlarr)); any other error on them alerts. Found 2026-10-26: 5 of 6 indexers sat in a 24 h backoff after 401s during a Prowlarr key rotation. Request limits on any indexer (1337x, Knaben: ~8 Telegrams a day until 2026-11-09) go to the digest: the error is `/indexerstatus` `lastError` or, when empty, the newest warning naming the indexer in `/api/v3/log`; a timeout or any other error still alerts |
| Message | app, title (+year / SxxExx), release, state, status messages, how long, hint `Radarr → Activity → Queue` (Sonarr: `Sonarr → …`) |
| Once | per app + download id + condition; again only after the condition cleared and came back (or a failed or held Telegram: retried next run) |
| Quiet hours | 22:00–07:00 Europe/Zurich (DST-safe); beefy asleep at 07:00 = the first run after it wakes |
| Digest | `~/.local/state/movie-downloads/watchdog-digest.prom`, rewritten every run: `beefy_watchdog_event_timestamp_seconds{kind,app,title}` (last 48 h, one series per kind + app + title, newest 40, title ≤ 80 chars) + `beefy_watchdog_digest_updated_timestamp_seconds`; events kept in `watchdog-digest.json` |
| Sends log | `~/.local/state/movie-downloads/watchdog-sends.log`: `<ISO time> <kind> sent\|held\|digest <title>`, last 1000 lines |
| State | `~/.local/state/movie-downloads/queue-watchdog.json`: first seen per condition, last `sizeleft`; entries of downloads that left the queue are dropped; an unreachable app keeps its entries (exit 1) |
| Telegram | `../_global/scripts/oob-alert.sh` (direct to api.telegram.org, no edge); the token stays in `_global/secrets/` |
| Env | `QW_AUTO_IMPORT` (`0` = off), `QW_DELETE_SUPERSEDED` (`1` = on, set in `systemd/queue-watchdog.service` since 2026-12-18; script default off; owner 2026-12-18 yes, see `docs/specs/auto-fix-workflow.md`), `QW_DATA_ROOT` (`/srv/video`, the host path of `/data`), `QW_BLOCKED_MIN`, `QW_STALL_HOURS`, `QW_INDEXER_PAGE_HOURS` (24; `0` = Telegram at once), `QW_STATE`, `QW_EVENTS` (colon-separated dirs; default the two `guard-events` dirs + `/srv/appdata/bazarr/subtitle-check/events` + `~/.local/state/movie-downloads/burnin-events`), `QW_ALERT`, `QW_RADARR_CONFIG`, `QW_SONARR_CONFIG`, `QW_QBIT_URL`, `QW_QBIT_PASS`, `QW_SAB_URL`, `QW_SAB_KEY` (download client check for partial packs; defaults `127.0.0.1:8080`, `secrets/qbit-webui.password`, `127.0.0.1:8081`, `secrets/hook/sabnzbd.apikey`) |
| Tests | `python3 tests/test_queue_watchdog.py` |

```bash
cd ~/Projects/Docker/Movie-Downloads/systemd
sudo install -m 0644 queue-watchdog.service queue-watchdog.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now queue-watchdog.timer
scripts/queue-watchdog.py; echo $?    # empty queue: no message, 0
scripts/queue-watchdog.py --dry-run    # only the removal and ID-match checks: would remove / would import / not imported + reason
```

#### Removals (backstop and fakes)

Once per download: `DELETE /api/v3/queue/{id}?removeFromClient=true&blocklist=true&skipRedownload=false` (files gone from SABnzbd/qBit, release blocklisted, the app searches again), digest entry, Telegram only when the DELETE fails (retried every run).

| | |
|---|---|
| Backstop (`guard_removed`) | state `importBlocked` / `importPending` with "matched to movie/series by ID" on every record, and the release-title year fails the guard year rule `scripts/guard-year.jq` ([Wrong-film guard](#wrong-film-guard), same file): Radarr `/parse` year vs movie year and secondary year ±2; Sonarr series start ±2, run, episode air years ±1. No year in the title = kept. Found 2026-11-08: four wrong films (*Analyze This* ← 2002 sequel, *Drive* 2011 ← 1997, *Drive My Car*, *A Separation* ← 2026 releases) sat completed for days |
| Fakes (`malware_removed`) | a status message `Found executable file`, `Found potentially dangerous file`, `contains executable file`, `Encrypted download detected`, password-protected; an output path ending in `.exe .scr .lnk .msi .bat .cmd .pif .vbs .ps1`; or a completed folder (read under `QW_DATA_ROOT`) with such files and no video. Not for status `failed` (the app handles those). Found 2026-11-05: a 1 GB `VisionQuest S01E08 … .exe` from a Knaben RSS grab sat 4 days |
| Orphans (`orphan_removed`, 2026-12-18) | finished and blocked, no movie / series on any record, the output folder (under `QW_DATA_ROOT`) gone while `QW_DATA_ROOT/media` is there (pool mounted): `DELETE /queue/{id}?removeFromClient=true&blocklist=false&skipRedownload=true` (only the client's history entry, nothing to blocklist or search). Found 2026-12-18: `RingThing-compare-…` test leftover in SABnzbd category `movies`, "Movie title mismatch" for a month |
| Superseded (`superseded_removed`, 2026-12-18, on via `QW_DELETE_SUPERSEDED=1` in the unit; owner 2026-12-18 yes) | blocked only as "not an upgrade", every title has a library file, and each title's history has a `downloadFolderImported` of another download dated after this download's grab (a later grab overtook it): the manual page's Delete download (`removeFromClient=true&blocklist=true&skipRedownload=true`), library file untouched. A library file from before the grab is no proof: stays for the page. Found 2026-12-18: Clayface / Camp Miasma CYBER torrents (grabbed as an upgrade, a usenet upgrade imported first), Psycho-Pass ANiHLS (replacements for downloads that came back) |
| Order | removals first (fakes, orphans, wrong year, superseded), then the ID-matched imports, then partial season packs, then the blocked alerts |
| Log | `journalctl -u queue-watchdog.service`: `guard_removed: <title>: <release>: release year …` / `malware_removed: …` |

#### ID-matched imports

Why: groups name a season pack with the season's air year (`The.Boys.2024.S04` for *The Boys (2019)*). Sonarr parses the title as "The Boys" + year 2024, finds no series with that year, and falls back to the grab history. When the grab came from an ID search (`seriesMatchType: Id`, not interactive), Sonarr refuses on purpose: "Found matching series via grab history, but release was matched to series by ID. Automatic import is not possible" (`CompletedDownloadService`, no setting; alternate titles / scene mappings do not cover a year suffix). The download sits `importBlocked` until someone imports it by hand.

The watchdog does that manual import (`POST /command` `ManualImport`, `importMode: auto`, Sonarr's own proposals) only when everything agrees:

| Check | Rule |
|---|---|
| Queue | every record of the download id `completed` + `importBlocked`, and the ID-match message (`matched to series by ID`, Radarr `matched to movie by ID`) is its only message |
| Series | one `seriesId`; every `grabbed` history record of the download id is that series, `seriesMatchType: Id`, same TVDB id |
| Episodes | grabbed episodes = queued episodes = episodes of Sonarr's proposals (each once); fewer proposed in a finished full-season pack: [partial season packs](#partial-season-packs) |
| Title | `/parse` title without year = series title or an alternate title, or the part of one before ` - ` / ` -X` / `:` (*Back Street Girls -GOKUDOLLS-* ← `Back.Street.Girls`, 2026-12-17; the grab history already proved the TVDB id, the year rules below still apply) (case, punctuation and a trailing year ignored); or, same year as the series exactly, whole words of the series title or an alternate title (`Company Retreat` 2026 in *Jury Duty Presents: Behind the Scenes of Company Retreat* (2026), 2026-11-09). Since 2026-12-27 ([spec](../../docs/specs/watchdog-id-match-titles.md)) also: **longer**, a series or alternate title of at least 2 words followed by more words that start with a joining word (and, of, the, in, a, und, der, die, das), release year = series year exactly; a spin-off (`The Boys Presents Diabolical`) stays refused (`Harry.Potter.and.the.Philosophers.Stone.2026.S01E03` for *Harry Potter* (2026); `Harry.Potter.Wizards.of.Baking` without a year stays refused); **shorter**, a series or alternate title of at least 2 words without its trailing number or Roman numeral (`Mob.Psycho.S03` for *Mob Psycho 100*; `Star Wars` for *Star Wars: The Clone Wars* stays refused), year none or within 1 year of the series or an air year (check below); **anime R seasons**, `… R2 Ep.05` that Sonarr reads as season 0 + absolute 5 counts as S02E05 (season and episode checks below still apply) |
| Year | none, or ±1 of the series year or an air year of the grabbed episodes |
| Season / episode | parsed season = queued season; a single-episode release: parsed episode numbers = queued |
| Files | every proposal: this series, no rejection (sample, quality, language …), inside the download folder |

| | |
|---|---|
| Once | per download id (`autoimport:sonarr:<id>` in the state, dropped when it leaves the queue); still blocked later = the normal blocked Telegram |
| Refused | nothing imported, the blocked Telegram adds `🤖 Auto-import: not done (<reason>)`; the reason is in the journal |
| Radarr (2026-11-09) | wrong-year ID matches are removed first (backstop). The rest is imported when: one movie; every `grabbed` record is that movie, `movieMatchType: Id`, same TMDB id; `/parse` year = movie year exactly; every word of the title, original title or an alternate title is in the parsed release title (*Traffic* ← `Traffic.-.Die.Macht.des.Kartells…2000`, *Avengers: Endgame* ← `Avengers.4.Endgame.2019`), or the parsed release title EQUALS such a title without its subtitle (the part before ` - ` / ` -X` / an en or em dash / `:`, a sequel number before the subtitle may be left out when 2 words or more remain: live `Die Tribute von Panem 1 – The Hunger Games` ← `Die.Tribute.von.Panem.2012…`, 2026-12-27; alternate `Die Tribute von Panem - Das Lied von Vogel und Schlange` ← `Die.Tribute.von.Panem.2023…`, 2026-12-17; equal, not contained: *Mission: Impossible* refuses `Mission.Accomplished`, *Alien: Covenant* refuses `Alien.Resurrection`; the exact-year check above comes first, so a subtitle match with another year stays refused). Sonarr: the stripped head is one more accepted series name, compared for equality like the full name, TVDB-id grab history required; Radarr proposals: this movie, no rejection, inside the download folder. Not covered: a same-year film whose title contains the whole title (*Drive* 2011 vs a 2011 *Drive Something*); another English title that is no alternate title (*The Tank* ← `The.Tiger.2025`, stays on the Manual page) |
| Log | `journalctl -u queue-watchdog.service`: `auto-import: <series> Sxx: <release> (n files, command id)`; digest `auto_imported` |

#### Partial season packs

Owner rule 2026-11-10. A season pack that holds fewer episodes than Sonarr grabbed it for (`Company.Retreat.2026.S01.Complete` with 8 of 10) is imported in part and the missing episodes searched, instead of staying blocked.

| Case | What the watchdog does |
|---|---|
| ID-matched pack ([above](#id-matched-imports)), Sonarr proposes fewer files than queued episodes | all ID-match checks, then `ManualImport` of the files it has |
| normal pack Sonarr imported in part itself: only status `One or more episodes expected in this release were not imported or missing`, no per-file message | nothing to import; history `downloadFolderImported` of the download id = distinct queued episodes, some missing |
| same, but the torrent had stopped at its seed limit: Sonarr moved the files and removed the folder, only `No files found are eligible for import in <folder>` and the folder gone (pool mounted) (*The Apothecary Diaries* `(E01-E12)` grabbed for all 24 of S01, 2026-12-19) | as above |
| next run: import landed (`/command/<id>` completed, every imported episode `hasFile`) | `DELETE /queue/<id>` with `removeFromClient=true`, `blocklist=false`, `skipRedownload=true` (the queue item would block the new grab; the download copy goes, as after a full import: [No seeding](#no-seeding)), then `EpisodeSearch` for the missing episodes; one digest line, no Telegram |

| Check | Rule (any fails = stays blocked, the blocked Telegram names the reason) |
|---|---|
| Finished | Sonarr `completed` + `importBlocked` / `importPending`, and the client: qBittorrent progress 100 % in `uploading` / `stalledUP` / `queuedUP` / `pausedUP` / `stoppedUP` / `forcedUP` (not `moving`, `checking*`); SABnzbd history `Completed` (not `Verifying`, `Repairing`, `Extracting`, `Moving`, `Running`, `Failed`) and not in its queue |
| Files | every Sonarr proposal: no rejection (sample, unparseable, quality …), at least one episode, all of them queued episodes of the parsed season, no episode twice; parsed release = full season |
| Fakes | the [removal path](#removals-backstop-and-fakes) runs first and wins |
| Import | command not completed within 2 h, failed, or an imported episode without a file: given up, the normal blocked Telegram follows |
| Once | `partial:sonarr:<id>` while it runs, `partialdone:sonarr:<id>` until the download leaves the queue |
| Log | `journalctl -u queue-watchdog.service`: `partial pack: <series> Sxx: imported 8 of 10, searching E09, E10` / `partial pack left blocked: …` |

### Can wait: downloads at night

Downloads wait for the low tariff (22:00-06:00, all Sunday) unless the title carries the tag `download-now`. The search still runs at once; only the download is held. Seerr's request dialog has the checkbox (`../Seerr/README.md` "Can wait").

| Download client (Radarr + Sonarr) | Tags | Category | Adds |
|---|---|---|---|
| `qBittorrent night` | none | `radarr-night` / `sonarr-night` | stopped (Initial State) |
| `SABnzbd night` | none | `movies-night` / `tv-night` | paused (priority Paused) |
| `qBittorrent`, `SABnzbd` | `download-now` | `radarr` / `sonarr`, `movies` / `tv` | started |

Radarr/Sonarr use a tagged client only for a title with a matching tag, otherwise the untagged ones. Every grab path (Seerr, RSS, scouts, `request-tags`, cutoff search) ends there. Night categories use the same folders, so imports and hardlinks are unchanged.

| Part | What |
|---|---|
| Resume | `scripts/night-downloads.py` (`systemd/night-downloads.timer`: boot, every 2 min, 22:05, as buntu), in the low tariff: |
| · Movies | every night movie resumes at once, in parallel. The clients limit it: qBittorrent queueing max 3 active downloads (global, all categories; extra ones wait `queuedDL`; a torrent under 2 KiB/s for 60 s, e.g. seedless, doesn't count), SABnzbd downloads its queue one job after the other |
| · TV | one series at a time across qBittorrent + SABnzbd, FIFO by its first grab (qBittorrent `added_on`, SABnzbd `time_added`); within it season, then episode (Sonarr queue `episode`, a season pack = its first episode; fallback `SxxEyy`/`Sxx` in the name, none = last). A torrent episode runs alone; the series' next SABnzbd episodes in that order (up to the next torrent or series) resume together and are sorted into episode order in the SABnzbd queue (`mode=switch`): SABnzbd downloads strictly top-down, so they still finish one after the other, without waiting up to 2 min for the next timer run between episodes (2026-12-18, [Night throughput](#night-throughput)). The next series starts when the current one has nothing left in the night categories. A later episode that runs anyway is paused back. The running TV torrent goes to the top of the qBittorrent queue (`topPrio`), so movies cannot hold it `queuedDL` |
| · Stall | a torrent `stalledDL`/`metaDL` for `STALL_MIN` (20, env `ND_STALL_MIN`) frees the TV slot: the next episode starts. Own logic, not qBittorrent queueing (global) or SABnzbd `top_only` (would hold `download-now` jobs behind night jobs) |
| 06:00 pause | outside the low tariff (not Sunday) every night item still downloading is paused, except ETA < `GRACE_MIN` (15 min; qBittorrent `eta`, SABnzbd `timeleft`; unknown, stalled or no speed = pause). Checked every run, so a grace item whose ETA grows to ≥ 15 min is paused too. Paused items keep their partial data and resume at the next low tariff (movies at once, TV in series order) |
| `download-now` | resumed any time, never paused or queued by this |
| Seedless override | a torrent of a title tagged `override` (a rejected release downloaded anyway on Seerr's manual page, `../Seerr/README.md` "Download anyway") with no seeds and no download speed seen for `SEEDLESS_H` (24 h, `seeded` in the state) never counts in `pending`: no 22:05 wake for it; paused at 06:00 like any night item. It still resumes whenever beefy is awake in the low tariff (every night in the 03:58–04:45 window) and can find seeders there; once seeds are seen it counts again (wake, 06:00 pause unless ETA < 15 min, next night). The idle watcher never counts a stalled torrent (no traffic). Log: `seedless overrides not counted: n`. Tests: class `Seedless` |
| SABnzbd paused | low tariff + SABnzbd paused as a whole or a new disk error: log + one Telegram, `night-downloads.prom` for the `SabnzbdPausedAtNight` alert (README "SABnzbd scratch on the NVMe", incident 2026-12-18/19) |
| State for fastpi | `~/.local/state/movie-downloads/night-downloads.json` (`pending`; `stalled` = stall clock per torrent; `seeded` = last time each torrent had seeds). fastpi copies it while beefy is awake and wakes beefy at 22:05 only when `pending > 0` (`HomeLab-FastPi` `Docker/Beefy-Waker/README.md` "Night downloads wake") |
| Seerr label | outside the low tariff the waiting download ids also go to `/srv/appdata/indexer-bar/night-waiting.json` (env `ND_PUBLIC`, empty = off): Seerr shows them as "Waiting for the night 🌙" (`../Seerr/README.md` "Night label") |
| Seerr icons | beside it `request-state.json`: open Seerr requests that are Can wait 🌙, searched without a release 🧭, not released 📅, searching 🔍, not searched yet 🔎, waiting for approval ⏳, queue state ◌/⚠️, imported ✅, series complete so far (Seerr API key `../Seerr/secrets/api-key`; env `ND_SEERR_URL`, `ND_SEERR_KEY`). `night-downloads.py --request-state` (`systemd/request-state.timer`, every 15 s, journal: errors only) rewrites only this file, only while a search runs or a request is from the last 5 min; shared lock with the 2-min run |
| Seerr request sizes | same file, `sizes`: every Seerr request's bytes on disk (movie file; series: requested seasons, episodes per season), runtime and remux flag, or queued download size, by request id, and `media`: every Radarr/Sonarr title's size (movie quality, series per season, runtime, remux) by `movie|tv/<tmdb id>`; 2-min run only (one `/movie` + `/series` call, `/episodefile` per series with files), the 15 s run keeps them ([Seerr README "Request sizes"](../Seerr/README.md#request-sizes)) |
| Nothing found | a `download-now` title that was searched, has nothing in the queue, no search running and no file loses the tag again (log "download-now removed: searched, nothing found"); a later grab downloads at night. A grab keeps it |
| First download only | Connect **Download now: first download only** (`scripts/download-now-hook.sh`, On Import/Upgrade) removes `download-now` after the first import; upgrades and later episodes wait again |
| Existing titles | `scripts/request-tags.sh` copies `download-now` only onto a title that was in Radarr/Sonarr before the request; the paused item then resumes within 2 min |
| Later changes | `request-tags.sh` remembers profile + `audio-*`/`subs-*` tags of every approved request's title (`request-tags.drift`); a change (Seerr "My request" card, by hand) runs the language hook (tags only) + one search. First sight and titles it changed itself are only remembered |
| Download now (Seerr) | title page → **⚡ Download now — at daytime power price** (admins on any title, everyone else on their own requests): tag + the title's night items move to the normal categories and start; nothing grabbed = search (`../Seerr/README.md` "Download now") |
| By hand | Radarr/Sonarr: add the tag `download-now` to the title. Resuming a night item in qBittorrent/SABnzbd lasts only until the next run (paused again by day, or FIFO at night) |
| Setup | `scripts/night-downloads-setup.sh` (tag, clients incl. the qBittorrent login from `secrets/qbit-webui.password`, categories; idempotent), `scripts/language-policy.sh` (Connect script) |
| Check | `scripts/night-downloads.py --dry-run` (+ the TV order table: series, SxxEyy, action, client); simulate a time: `ND_NOW=2026-10-27T22:10 scripts/night-downloads.py --dry-run` (`ND_NOW` refused without `--dry-run`) |
| Tests | `python3 tests/test_night_downloads.py`, `tests/test_download_now_hook.sh`, `tests/test_request_tags.sh` |

| Side effect | Behaviour |
|---|---|
| beefy sleep | paused items are idle (no net/disk traffic for the idle watcher): after 06:00 beefy sleeps once the grace items finished; seeding never keeps it awake; a resumed download does |
| Queue watchdog | `paused` is never stalled; the stall clock starts on resume |
| Completion scan, Delete a title | unchanged: the scan runs when the download finishes; the wipe reads the categories of all clients |
| Paused by hand in a night category | resumed at night like the rest (movies at once, TV in series order) |
| Daytime / `download-now` (normal categories) | not managed: run at once as the clients schedule them (qBittorrent ≤ 3 parallel, SABnzbd in queue order = Sonarr grab order, not episode order). Not counted in the night TV slot |

```bash
cd ~/Projects/Docker/Movie-Downloads/systemd
sudo install -m 0644 night-downloads.service night-downloads.timer request-state.service request-state.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now night-downloads.timer request-state.timer
```

#### Night throughput

Night 2026-12-17/18 (22:01-06:00, 478 min): 667 GB imported (SABnzbd 500 GB in 232 episodes, qBittorrent 166 GB in 14), ~140 Mbit/s average on beefy's 1 Gbit/s NIC (Realtek RTL8111, link 1000 Mb/s full).

| Where the time went | Evidence |
|---|---|
| SABnzbd idle between TV episodes (fixed 2026-12-18: SAB batch above) | 177 SAB jobs, median download 26 s, then median 105 s until the next 2-min run resumed the next episode: 270 of 478 min idle. While a job runs it gets 57-130 MB/s (hourly medians) |
| Downloads on the HDD | both SSDs at their mergerfs minfreespace (1513 / 1558 G free, limit 1479 G): from ~01:00 no writes on the SSDs, the HDD 60-85 % busy (read 100-170 MB/s, write 15-80 MB/s), iowait 25-45 %; 92 of 103 new library files landed on the HDD. Freed only by the mover (storage doc) |
| Failed usenet jobs | 25 incomplete / repair failed on the one provider, 20 marked failed; Sonarr grabbed again |

Next night: `sar -n DEV -f /var/log/sysstat/saDD` (rx per 10 min) and the time from SABnzbd "Starting Post-Processing" of one episode to the start of the next.

### Delete a title

| Seerr button (Manage panel, admin) | What goes |
|---|---|
| **Remove from Radarr** / **Remove from Sonarr** | the title in Radarr/Sonarr with its files, nothing else (torrent, SABnzbd history and Seerr request stay; Jellyfin drops the item when Radarr/Sonarr tell it the files are gone). Seerr calls Radarr directly: the `keep-test` tag does **not** protect here (nor a delete in Radarr's UI) |
| **Advanced → Clear Data** | everything: Seerr request, Radarr/Sonarr entry + files, qBittorrent torrent + files, SABnzbd history and Jellyfin item (within ~2 min) |

Clear Data after an earlier Remove from Radarr/Sonarr still removes the leftovers. A new request after Clear Data starts fresh.

Seerr has no event for Clear Data (it only deletes its media row), so `scripts/clear-data-wipe.sh` (timer `clear-data-wipe.timer`, every 2 min, as buntu) compares Seerr's media list with its last snapshot and runs `scripts/title-wipe-hook.sh wipe` for every row that is gone.

| Step | What |
|---|---|
| Record (On Grab / Import / Upgrade) | `title-wipe-hook.sh` (Connect → Custom Script **Title wipe**, both apps) appends `<tmdbId or tvdbId> <qbit/sab> <hash or nzo id>` to `/config/title-wipe.tsv` (`/srv/appdata/radarr`, `/srv/appdata/sonarr`). Deleting in Radarr/Sonarr wipes nothing |
| Detect | snapshot `~/.local/state/movie-downloads/seerr-media.tsv` (type, tmdbId, tvdbId, status, row id); a row gone, or back with a new id and no request (re-created by Seerr's own Jellyfin/Radarr/Sonarr sync), = Clear Data |
| Request cleared within 2 min | the Connect script **Language policy** writes `/config/title-added.stamp` on every add; `systemd/clear-data-wipe-added.path` runs the same script 5 s later (`clear-data-wipe-added.service`), so the new row is in the snapshot before it can be cleared. One run at a time (`flock` on `seerr-media.tsv.lock`) |
| Never wipes | a Radarr title tagged `keep-test` (the permanent test film, [public-domain-tests.md](public-domain-tests.md)): nothing at all, logged `kept (tag keep-test …)`, not retried, its re-created Seerr row stays; first run (snapshot only); Seerr list unreadable, empty or incomplete; row back in a second listing; title requested again; Seerr title details unreadable (error, timeout, empty reply: key stays pending, next run decides); more than 5 rows gone at once (`CW_MAX=<n> scripts/clear-data-wipe.sh` once by hand if intended); blocklisted rows (un-blocklisting deletes the row); series without tvdb id |
| Radarr/Sonarr | the title by exact tmdbId/tvdbId: `DELETE …?deleteFiles=true` (file to the recycle bin `/data/.recyclebin`, 7 days) |
| qBittorrent | the recorded hashes, only in the app's own category (`radarr` / `sonarr`): torrent **and its files**. fastpi's qBittorrent is never touched |
| SABnzbd | the recorded jobs: queue and history (`del_files=1`) |
| Jellyfin | the item with exactly that Tmdb/Tvdb provider id under `/media/movies/` or `/media/tv/`: waits 30 s for Radarr/Sonarr's own Jellyfin notification, then `DELETE /Items/<id>` |
| Seerr | a row its sync re-created meanwhile (no request) is removed |
| No record (grabbed before 2026-10-23, history gone) | name match in the app's category: film `<title> <year> …` only if exactly one torrent/job matches; series `<title> S01…`/`<title> <year>`/`Season`/`Complete`; skipped (logged) when ambiguous or another library title has the same name |
| Failures | retried on the next runs, given up after 5 tries (logged) |
| State prune | after a clean wipe the title's lines leave `title-wipe.tsv`; the live files belong to the app uids (65101/65102, 0644), so as buntu this is skipped and logged (`state not pruned`); stale lines are harmless (a re-request only adds new ones), ownership kept on purpose |
| Log | `~/.local/state/movie-downloads/clear-data-wipe.log`, `journalctl -u clear-data-wipe` |
| Keys | Seerr `../Seerr/secrets/api-key`, SABnzbd `secrets/hook/sabnzbd.apikey` (640, group `hook-secret`, written by `scripts/language-policy.sh` via `sudo -n`), Jellyfin `../Jellyfin/secrets/api-key` |
| Registered by | `scripts/language-policy.sh` (Connect script, both apps, idempotent) |
| Seed old grabs | `sudo docker exec movie-radarr bash /scripts/title-wipe-hook.sh seed radarr` (Sonarr: `movie-sonarr … seed sonarr`), from the apps' grab history, idempotent |
| Tests | `tests/test_title_wipe_hook.sh`, `tests/test_clear_data_wipe.sh` |

Install the timer:

```bash
cd ~/Projects/Docker/Movie-Downloads/systemd
sudo install -m 0644 clear-data-wipe.service clear-data-wipe.timer clear-data-wipe-added.path clear-data-wipe-added.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now clear-data-wipe.timer clear-data-wipe-added.path
```

Verified 2026-10-23 with throwaway *Night of the Living Dead* (1968) and *The General* (1926): Remove from Radarr → only the Radarr entry + file gone; then Clear Data → torrent + files and SABnzbd entry gone within one cycle; Clear Data alone → Radarr entry + file, torrent, SABnzbd entry, Jellyfin item gone, and the row Seerr's Jellyfin sync re-created seconds later removed; a 1990 decoy torrent in the same category stayed. Sonarr, same day: [Radarr / Sonarr parity](#radarr--sonarr-parity).

Verified 2026-10-28 with throwaway *The Great Train Robbery* (1903): requested, snapshot 5 s after the Radarr add, Clear Data 14 s after the request → Radarr entry and SABnzbd job wiped on the next timer run.

The records of a wiped title stay in `title-wipe.tsv`: the wipe runs as buntu and the file belongs to the app's uid (644). Harmless, those hashes and jobs no longer exist.

### Radarr settings that matter here

| Setting | Value | Why |
|---|---|---|
| Completed Download Handling | on, check every 1 min | the import trigger |
| Remove Completed (SAB + qBit) | on | SAB history/scratch is cleaned; torrents right after the import (qBit stops them at completion) |
| Use Hardlinks instead of Copy | on | |
| Import Extra Files | on, `srt,ass,ssa,sub,idx` | release-supplied subs are kept and renamed `<movie>.en.srt` |
| Rename Movies | on (Recyclarr) | |
| Propers and Repacks | Do not Prefer (Recyclarr) | the Repack/Proper custom formats score them instead |
| Rescan Movie Folder after Refresh | **After Manual Refresh** | the scheduled refresh would `stat` cold files and wake the HDD (storage doc §13.6) |
| Recycle Bin | `/data/.recyclebin`, cleanup **0 (off)** | its cleanup counts the file date; ours counts 7 days from the move ([Recycle bin](#recycle-bin)) |
| Metadata (Kodi/Emby NFO) | **all off** | Jellyfin fetches its own from TMDB; two writers = duplicate/conflicting artwork |
| Connect | `Jellyfin` (Emby/Jellyfin) | see below |
| Connect (Custom Script) | `Language policy`, `Wrong-film guard`, `Title wipe`, `Original audio`, `Download now: first download only`, `Seerr sync` | [Seerr availability](#seerr-availability-after-an-import), [Languages](#languages), [Wrong-film guard](#wrong-film-guard), [Delete a title](#delete-a-title), [Can wait](#can-wait-downloads-at-night) |

### Naming (TRaSH "Jellyfin", TMDB flavour)

```
Folder: {Movie CleanTitle} ({Release Year}) [tmdbid-{TmdbId}]
File:   {Movie CleanTitle} {(Release Year)} [tmdbid-{TmdbId}] - {{Edition Tags}} {[MediaInfo 3D]}{[Custom Formats]}{[Quality Full]}{[Mediainfo AudioCodec}{ Mediainfo AudioChannels]}{[MediaInfo VideoDynamicRangeType]}{[Mediainfo VideoCodec]}{-Release Group}
```

Recyclarr keys `jellyfin-tmdb` (folder + file). TMDB rather than IMDb because
Radarr is TMDB-native: every movie has a TMDB id, not every one has an IMDb id.
Jellyfin matches on `[tmdbid-…]`, so identification never guesses.
Real example (the test import): `Meridian (2016) [tmdbid-417407]/Meridian (2016)
[tmdbid-417407] - [WEBRip-2160p][EAC3 5.1][PQ][HEVC]-OpenContent.mkv`. `[PQ]` rather
than `[HDR10]` because that encode carries no mastering-display metadata; normal
HDR10 releases show `[HDR10]`, DV ones `[DV HDR10]`.

### Quality profiles — Recyclarr (TRaSH Guides)

`movie-recyclarr` (`ghcr.io/recyclarr/recyclarr`, pinned) syncs TRaSH custom
formats, scores, quality profiles, quality sizes and naming into Radarr every
night at `RECYCLARR_CRON` (04:15, inside the nightly window beefy is woken for).
**Edit `recyclarr/recyclarr.yml`, not the Radarr UI** — Recyclarr overwrites what
it manages. API keys: `secrets/recyclarr.yml` (`!secret radarr_api_key` / `sonarr_api_key`, "Secrets"). Own custom formats (Swiss German, resolution, `Bad: AI upscale`, `Bad Group: BlackBit`, `Bad Group: Vyndros`, `Bad Group: CSWEB`, `Hardcoded subs`): `recyclarr/custom-formats/radarr/*.json` and `…/sonarr/*.json` (same patterns, own ids; Sonarr has no `Resolution: DVD`, its DVD quality is 480p and counts as SD), loaded through `recyclarr/settings.yml` (local resource provider); both are mounted into the container.

Quality sizes: TRaSH's tables (Radarr `movie`, Sonarr `series`), except **Bluray-720p and Bluray-1080p minimum 15 MB/min** in both apps (TRaSH Radarr 25.7 / 50.8, Sonarr 17.1 / 50.4; the codec minimum on top is checked at grab time: [Codec minimum size](#codec-minimum-size), 2026-11-16) and, before that, Sonarr Bluray-1080p 15: Sonarr 4 has one size table for all profiles, and the series minimum rejected normal anime Blu-ray encodes (x265 10-bit, ~18 MB/min), so only bloated packs passed (2026-11-15: a 48 GB Eminence S2 torrent instead of a 5.4 GB pack). 15 = the WEB 1080p floor; Bluray-1080p is only allowed in the anime and older-versions profiles. Test `QualitySizes` in `tests/test_scoring_order.py`.

```bash
docker compose run --rm recyclarr sync --preview   # what would change
docker compose run --rm recyclarr sync             # apply now
docker compose run --rm recyclarr config list templates   # TRaSH templates
```

After the first sync on a rebuild, and after any sync that changes a Radarr profile (Recyclarr resets its language to Original; every Radarr profile needs Any, [Silent films](#silent-films)), run `scripts/language-policy.sh` (native language formats and their scores, profile language Any, tags, silent series, hook).

| Profile | Use | Qualities (top wins) | Upgrade until |
|---|---|---|---|
| **4K HDR - UHD Bluray + WEB (1080p fallback)** — default | everything | Bluray-2160p › WEB-2160p + Remux-2160p (one group, [Which version](#which-version-gets-downloaded)) › Bluray-1080p › WEB-1080p | Bluray-2160p, CF score 26000000 (HDR + original + English + a longer cut, see [Editions](#editions)) |
| 4K HDR - … (1080p fallback) - English original | English-original titles, set by `scripts/language-policy.sh` | same | Bluray-2160p, 21000000 (HDR + English + a longer cut; German DL wins at grab time, not chased); `Language: Original + English` 0 (see [Languages](#languages)) |
| 4K preferred · older versions allowed (+ `- English original` twin) | old/niche titles, set automatically on add ([Old and rare titles](#old-and-rare-titles)) or picked per request | Bluray-2160p › WEB-2160p + Remux-2160p › Bluray-1080p › WEB-1080p › HDTV-1080p › Bluray-720p › WEB-720p › HDTV-720p › Bluray-576p › Bluray-480p › WEB-480p › DVD › SDTV › Unknown | Bluray-2160p, 26000000 (twin 21000000); scores identical to the default |
| 4K preferred · older versions allowed - silent film | Sonarr only: series from before 1930, set by the hook and `language-policy.sh` ([Silent films](#silent-films)) | as Any quality | as Any quality; `Language: Not Original` 0 |
| Swiss German (Mundart) only - any quality | titles tagged `audio-swiss-german`, set by the hook ([Swiss German](#swiss-german)) | one group: Unknown, SDTV … Bluray-2160p, ranked by resolution scores (Unknown gets none, so it ranks last) | Swiss German + 2160p (score 1200000) |
| HD Bluray + WEB | space saver, pick per movie | Bluray-1080p › WEB-1080p › Bluray-720p | Bluray-1080p, 6000000 |
| Anime - 4K HDR (1080p fallback) | anime films, pick per movie (Seerr has no anime profile for movies) | Bluray-2160p › WEB-2160p › Bluray-1080p › WEB-1080p; no remux; 2160p without HDR rejected (`SDR`) | Bluray-2160p, 26000000; scoring like the 4K default (owner 2026-11-15) plus TRaSH `[Anime] Remux-1080p` group tiers; no Golden Rule (anime is x265 10-bit by default) |
| Anime - 4K HDR · older versions allowed | old/niche anime films, set by the hook ([Old and rare titles](#old-and-rare-titles)) | the same › HDTV-1080p › 720p … › DVD › SDTV › Unknown | as above |

Why this shape:

- **TRaSH "UHD Bluray + WEB"** = high-quality 4K *encodes* (20–60 GB), not remuxes
  (50–90 GB). With ~34 TB free that is roughly 1 000 movies; remuxes would halve it
  for a difference few screens show. A remux is the untouched disc stream (largest); good encodes look the same at a fraction of the size, so they win: Remux-2160p is allowed only as the last 2160p resort (owner 2026-10-31, [Which version](#which-version-gets-downloaded)).
- **1080p fallback in the same profile** is TRaSH's documented "combine profiles"
  option: a movie with no 4K release still gets 1080p now and is upgraded to 4K
  automatically when one appears. Radarr always ranks **quality before score**, so
  any acceptable 2160p beats any 1080p. The HD Bluray tier scores are added so the
  fallback picks a good 1080p group.
- **HDR**: 2160p SDR is allowed (owner 2026-10-26: 4K SDR beats 1080p HDR; quality ranks first). HDR (+20000000) beats SDR inside one quality, so a 4K HDR release wins over a 4K SDR one and later replaces it (cutoff). Marked upscales stay rejected (`Upscaled`); the profile names keep "4K HDR" (Seerr and the hooks use them).
  `DV (w/o HDR fallback)` (−50000000) rejects Dolby Vision Profile 5 (no HDR10 base
  layer → green/purple on non-DV clients, and Jellyfin's tone mapping of P5 is
  untested here). DV *with* HDR10 fallback (P7/P8, "DV HDR10") scores like HDR10. HDR outranks languages: [Release scoring](#release-scoring).
  DV Boost / HDR10+ Boost are **not** enabled — turn on `DV Boost` if every TV in
  the house does Dolby Vision.
- **Golden Rule**: x265 only for HDR/4K (`x265 (no HDR/DV)` −50000000); 1080p stays x264,
  which direct-plays everywhere. Not applied to the anime profiles.
- **Unwanted**: BR-DISK, LQ groups, 3D, AV1, upscaled, extras-only releases (Radarr: own `Extras: only`, Sonarr: TRaSH `Extras`), generated HDR, … −50000000. AV1 rejected: Sony and Apple TV can't decode it, 4K transcode measured 1.07× (2026-11-29).
- **Languages**: see [Release scoring](#release-scoring) and [Languages](#languages) — the same scores in every profile.
- Renamed 2026-10-27 from `Any quality - old & rare (upgrades to 4K)`: behaviour, IDs and scores unchanged; "Any quality" below means this profile (and its `- English original` twin). Scripts and Recyclarr match it by the new name.
- **Old and rare titles**<a id="old-and-rare-titles"></a>: the 4K profiles allow nothing below 1080p, so a film that only exists on DVD (e.g. *The Ring Thing*, 2004) is rejected. `4K preferred · older versions allowed` (Radarr and Sonarr) has every custom format and score of the default (languages, rejects, HDR rules, Golden Rule), but allows SDTV/DVD up to 2160p and upgrades until Bluray-2160p / WEB 2160p. Quality `Unknown` (e.g. `Title (2004) [XVID]`, no source in the name) is allowed but ranks lowest and is upgraded by any known quality; the same holds for the Swiss German profile. Not allowed: CAM/TS/screener, DVD-R/BR-DISK images, remuxes, Raw-HD. Its twin `… - English original` has `Language: Original + English` at 0, like the 4K twin.
  - **Automatic on add** (`language-policy-hook.sh`), only for titles added on the default 4K profile or its twin, and the anime profiles (to their `· older versions allowed` twin, no English-original twin; 2026-11-15); any other profile picked in Seerr stays:

    | Rule | Movies (Radarr) | Series (Sonarr) |
    |---|---|---|
    | old | `year` ≤ current year − 12 | `year` (first aired) ≤ current year − 12 |
    | niche | ≥ 2 years old and TMDB votes < 100 (none = 0) | ≥ 2 years old and votes < 1000 (Sonarr's rating, IMDb scale) |
    | unknown year (0) | stays | stays |

  - Why: Radarr ranks quality first, so on Any quality an old title still gets the best release that exists (4K if there is one) and keeps upgrading; the only difference is that a DVD-only title is grabbed instead of rejected. ≤ 2014 is before UHD Bluray (2016) and 4K streaming; titles that old with no 1080p are exactly the DVD-only case. Votes catch obscure newer titles (*The Ring Thing*: 19 TMDB votes, popular films have thousands); the 2-year gate keeps brand-new films (few votes yet, early 480p/720p WEB rips) on the 4K profile.
  - English originals go to the Any twin, the rest to Any; `language-policy.sh` swaps existing titles between Any and its twin like the 4K pair (no age rule for existing titles).
  - Tag `old-rare` = exactly the titles on Any or its twin (torrent indexers with min. 1 seeder, [Indexers](#indexers-prowlarr)): the hook sets it on add (and removes it when a title lands elsewhere, e.g. Swiss German); `language-policy.sh` does the same for every existing title. A profile changed by hand later: re-run `language-policy.sh`.
  - Verified 2026-10-20: *Nosferatu* (1922, German) added on the default -> `movie 9: profile 7 -> 11 (old: 1922)` in the debug log.
  - Golden Rule applies: an x265 SD/HD encode without HDR is rejected (−50000000), as in the 1080p tier.
  - Verified 2026-10-20: *The Ring Thing* (TMDB 10248) on this profile grabbed `The.Ring.Thing.Das.Ding.mit.dem.Ring.German.2004.AC3.DVDRiP.x264-IND` (DVD, score 20750 on the scale before 2026-10-26, 0.96 GB, SABnzbd); the DVD9 image was rejected (DVD-R not wanted).
- The six stock Radarr profiles (Any, SD, HD-720p, …) cannot be disabled (the
  API has no such flag). The six stock profiles were DELETED 2026-10-22 (they were
  Recyclarr does not touch them. Delete them in the UI if they are in the way.

### Upgrades

| | |
|---|---|
| Profiles | every Recyclarr profile `upgradeAllowed: true`; cutoff = best quality (Radarr Bluray-2160p, Sonarr WEB 2160p) + score 25000000 = HDR + original + English (twins 20000000; HD and anime series 5000000); Radarr + 1000000 for a longer cut (26000000 / 21000000 / 6000000, anime films 26000000, [Editions](#editions)). Minimum upgrade step 25 (Swiss German 1, owner 2026-10-31; anime 25 since 2026-11-15): below the cutoff every real improvement upgrades, the small bonuses alone never do, see [Which version gets downloaded](#which-version-gets-downloaded) |
| RSS | Radarr every 30 min, Sonarr every 15 min, NZBgeek + NzbPlanet + Treasure Maps. Runs only while beefy is awake: new releases that appear while it sleeps are missed by RSS |
| Night search | `systemd/night-search.timer`, daily 04:17 (inside the 03:55 wake, after Recyclarr 04:15): `scripts/night-search.py`, 1 Treasure Maps call per movie or episode, ~3 per season |
| Order | 1 episodes aired in the last 14 days without a file; 2 movies released (digital or physical) in the last 60 days without a file; 3 **backlog** (2026-12-29): older missing episodes, up to 5 seasons (`NS_BACKLOG_SEASONS`), and older missing available films, up to 5 (`NS_BACKLOG_FILMS`), each at most every 7 days (`NS_BACKLOG_GAP_DAYS`), from Sonarr/Radarr `wanted/missing`; before that, a title whose first search came at a bad time (indexer limits, 1337x 429 on 2026-12-15) was never searched again (Steins;Gate, Jujutsu Kaisen, Monster …); 4 cutoff-unmet: 5 movies + 5 episodes. Monitored only, not in the queue, not searched in the last 20 h, least recently searched first. 3+ missing episodes of one season = one `SeasonSearch`, else `EpisodeSearch` |
| Indexer budget | ≤ 200 Treasure Maps searches a night (`NS_TM_MAX`); with a search limit set in the bar also never above 70 % of its window (`NS_TM_MAX_PCT`); none set (Supporter) = just the cap; bar missing or older than 15 min = 10 (`NS_TM_FALLBACK`). Over budget: the rest is logged `skipped (budget)` and, being least recently searched, comes first next night. Radarr's own `CutoffUnmetMoviesSearch` has no cap, hence the script |
| Downloads | land in the untagged night clients, `night-downloads.timer` (every 2 min) resumes them at once in the low tariff; the idle watcher counts download traffic as busy, and the script waits for its searches (cap 30 min), so the window holds beefy awake |

```bash
cd ~/Projects/Docker/Movie-Downloads/systemd
sudo install -m 0644 night-search.service night-search.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now night-search.timer && sudo systemctl disable --now cutoff-search.timer
scripts/night-search.py --dry-run     # what it would search, TM estimate
sudo systemctl start night-search.service; journalctl -u night-search -n 20   # run now
```

- Knobs (`Environment=` in the service): `NS_TM_MAX`, `NS_TM_MAX_PCT`, `NS_CUTOFF_MOVIES`, `NS_CUTOFF_EPISODES` (0 = skip), `NS_NEW_EPISODE_DAYS`, `NS_NEW_FILM_DAYS`, `NS_SEASON_MIN`, `NS_MIN_GAP_HOURS`.
- Tests: `python3 tests/test_night_search.py`. Replaces the Sunday `cutoff-search.sh` (10 + 10): removed 2026-10-26.

### Which version gets downloaded

Owner 2026-10-31: swap for **any real improvement**, and only for one: the picture or the sound must get better. Extra dubs, bonus material and a season pack count only when choosing between new releases (small bonuses, below every real step and below the minimum upgrade step); size and bitrate score 0.

| Order | What wins | Notes |
|---|---|---|
| 1 | resolution / source (quality profile) | 2160p › 1080p; Radarr Bluray-2160p encode › WEB-2160p = Remux-2160p |
| 2 | HDR (DV with HDR10 fallback, HDR10, HDR10+) | › SDR, same quality |
| 3 | language rung | original + English + German › original + English › original + German › original ([Languages](#languages)) |
| 4 | Radarr: longer cut | [Editions](#editions) |
| 5 | audio, group tier, repack, IMAX / remaster | ladder below; TRaSH group tiers rank encode quality (steps of 50); REPACK/PROPER fixes a broken release (25, REPACK2 50, REPACK3 75); IMAX = more picture, remaster = new transfer (25) |
| 6 | bonuses, only a tie-breaker | Radarr extras 5 › Sonarr season pack 5 › each extra dub 1 (table below) |

Audio ladder (4K, Any, anime and Swiss German profiles, Radarr and Sonarr; the HD space savers do not rank audio):

| Score | Formats | Why |
|---|---|---|
| 3000 | TrueHD Atmos = DTS:X | lossless + height channels |
| 2750 | TrueHD = DTS-HD MA = FLAC = PCM/LPCM | lossless is the same as uncompressed, so they never swap |
| 2250 | DD+ Atmos = Atmos (codec unknown) | best lossy: DD+ with height channels (an unnamed Atmos is almost always streaming DD+) |
| 2000 | DTS-HD HRA | high-bitrate lossy |
| 1750 | DD+ (E-AC3) | |
| 1000 | DTS-ES | DTS core + 6.1 back channel |
| 750 | DD (AC3) = DTS core | |
| 500 | AAC | |
| 0 | MP3, Opus, none named | |

Remux (Radarr 4K and Any): a remux is the untouched disc stream (largest); good encodes look the same at a fraction of the size, so they win.

| | |
|---|---|
| Quality | Remux-2160p shares the `WEB 2160p + Remux` group (below Bluray-2160p, above every 1080p) |
| Score | own `Remux: smaller encode wins` −6000 (`recyclarr/custom-formats/radarr/remux.json`, quality modifier REMUX) > best audio 3000 + IMAX/IMAX Enhanced 1600 + remasters/Criterion 75 + repack 75 + extras and dubs; minimum score −10000 in these four profiles, so a plain SDR remux stays grabbable (every reject is −50000000) |
| Result | a 2160p encode (Bluray or WEB) of the same HDR, languages and cut always ranks at or above the remux; an encode is never upgraded to a remux; a remux is grabbed only when no 2160p encode exists, and later replaced by one (cutoff Bluray-2160p) |
| Trade-off | an x264 SDR Bluray-2160p encode still outranks an HDR remux (quality first, rare; x265 SDR is rejected anyway) |

Bonuses (owner 2026-10-31, 4K, Any, HD, silent and, since 2026-11-15, anime profiles; Swiss German none):

| Score | Custom format | Rule |
|---|---|---|
| 5 | Radarr own `Extras: included` (`recyclarr/custom-formats/radarr/extras-included.json`) | the film plus bonus material: `+Extras`, `incl./including/with/plus/and/&` + Extras, Bonus (Disc/Material/Features), Featurettes, Special Features, Behind the Scenes, or `Extras Included`, after the year |
| 5 | Sonarr own `Season Pack` | a complete season wins a tie over single episodes |
| 1 each | `Extra audio: <language>` | each dub beyond original, English, German; the original's own one fires too once a second language is there |
| 0 | size, bitrate | no scored format has a size condition (`scoring-check.py` checks it live) |
| reject | Radarr own `Extras: only` | an extras word after the year without an "included" marker (`Movie.2001.EXTRAS…`, `Bonus.Disc`, `Special.Features`): the bonus disc alone, as TRaSH `Extras` (left out of the Unwanted group); a word in the title (`Bonus.Track.2023`) never matches |

| Guarantee | Why it holds |
|---|---|
| a bonus is a gain | +1 per dub, +5 extras / pack at the same real quality |
| extras > a dub | 5 > 1 |
| any real step > all bonuses | HDR, rungs, cut, audio (smallest step 250) beat every dub (55) + extras + pack; repack 25, remaster 25, group tier 50, streaming 75 beat up to 18 dubs + extras or a pack (24) |
| no upgrade for bonuses alone | minimum upgrade step 25 > 24; release titles name a handful of languages |
| trade-off | a file whose own bonuses are high (many dubs from its media info) needs a little more than 25 to be replaced |

Radarr imports only the film from an `Extras: included` release (extra video files are not imported), so the bonus only picks the richer release.

Upgrades: minimum step 25 (Swiss German 1): below the cutoff any real improvement re-downloads once, the bonuses alone never; at or above the cutoff nothing does. Big upgrades go to the night clients ([Can wait](#can-wait-downloads-at-night)). Tests: `tests/test_scoring_order.py` (`RealQuality`, `Remux`, `Bonuses`, `Extras`, `SilentFilms`), live `scripts/scoring-check.py` (`(n)`, `(o)`, `(p)` checks). Rollback: `backups/pre-bonus-scores-2026-10-31/rollback.sh` (not in git; old config, scripts and custom formats, sync, titles back on their old profiles, Radarr languages Original, silent profile deleted, `language-policy.sh`), then commit the revert; the step before: `backups/pre-upgrade-policy-2026-10-31/rollback.sh`.

### Release scoring

Owner's order 2026-10-26, inside one quality (quality always ranks first: any allowed 2160p beats any 1080p). The same in Radarr and Sonarr, every profile except Swiss German (own scale, see [Swiss German](#swiss-german)).

| # | Wins first | Score | Custom format |
|---|---|---|---|
| 0 | hard language tags | filter, no score | `audio-<language>` release profiles, Swiss German profile ([Per-request audio and subtitles](#per-request-audio-and-subtitles)) |
| 1 | HDR (DV with HDR10 fallback, HDR10, HDR10+, HLG, PQ); SDR none (2160p SDR allowed) | 20000000 | TRaSH `HDR` (the only HDR format synced); DV without fallback rejected |
| 2 | language rung: original + English + German › original + English › original + German › original | 7000000 › 5000000 › 2000000 › 0 | `Language: Original + English` 5000000 + `German DL` / `German DL (undefined)` 2000000; twins: English + German 2000000 › English 0 ([Languages](#languages)) |
| 3 | Radarr: a longer cut | 1000000 | own `Edition: longer cut` ([Editions](#editions)) |
| 4 | audio format, group tier, streaming service, repack | 25 to < 7000 | audio ladder ([Which version gets downloaded](#which-version-gets-downloaded)); repacks 25/50/75; TRaSH defaults otherwise (Bluray tier 1800, WEB Tier 01 1700, streaming 75, …); the HD and anime templates score no audio formats |
| 5 | bonuses | 1 to 5 | Radarr `Extras: included` 5, Sonarr `Season Pack` 5, each `Extra audio: <language>` 1 (Radarr 55, Sonarr 44 formats); none in Swiss German |
| – | reject | −50000000 | dub only, no original audio, x265 without HDR below 2160p, DV without fallback, unwanted formats (upscaled, BR-DISK, LQ, …), VOSTFR (anime), own `Bad: AI upscale`, own `Bad Group: BlackBit` / `Bad Group: Vyndros` (4K SDR x265 re-encodes of HDR sources) / `Bad Group: CSWEB` (Chinese web releases: one untagged AAC 2.0 track, no subtitles, likely burnt-in Chinese subs), own `Hardcoded subs` (`HC`, `KORSUB`, `hardsub`, `hardcoded` in the name) |

| Guarantee | Why it holds |
|---|---|
| HDR beats any SDR release of the same quality (2160p too) | best without HDR: 7000000 + anime `Dual Audio` 5000000 + cut 1000000 + audio/group < 13010000 < 20000000 |
| rungs before cut, audio and group | smallest rung gap 2000000 > cut 1000000 + audio + group (< 7000) |
| equal real quality, equal score | size scores 0; lossless formats share one score; bonuses stay below the upgrade step |
| every real improvement upgrades | minimum upgrade step 25; smallest real steps repack 25, remaster 25, anime `v2` 25 (Swiss German: step 1) |
| rejects stay rejected | −50000000 + best positive (≈ 33000000) < minimum 0 (Radarr 4K and Any −10000 for the remux rule); sums stay far inside int32 |
| 2160p SDR allowed | `SDR` 0 in the 4K and Any profiles (TRaSH's `SDR` matches only 2160p without an HDR marker); any allowed 2160p beats any 1080p (quality first) |

Upgrades (400 grabs/day on Treasure Maps):

| | |
|---|---|
| Cutoff | Radarr adds 1000000 for a longer cut to each value here ([Editions](#editions)). 4K and Any: 2160p HDR + original + English 25000000; English-original twins: HDR + English only 20000000 (owner 2026-10-27: German DL keeps its +2000000 at grab time, so it still wins when both exist, but is never upgraded to afterwards). HD and anime (1080p top): original + English 5000000 (no HDR in the cutoff, see trade-offs). Swiss German 1200000 (unchanged) |
| Minimum upgrade step | 25 in both apps, Swiss German 1 (owner 2026-10-31, anime 25 since 2026-11-15; Radarr had 100000 on 2026-10-30, 1 earlier that night): below the cutoff any real improvement re-downloads — HDR, a language rung, a cut, better audio, group or repack. At or above the cutoff nothing upgrades. Dubs, extras and season packs (≤ 24) never upgrade alone |
| HDR | HDR wins at grab time. A 2160p SDR file stays below the cutoff (best SDR ≈ 7600000) and is replaced by a 2160p HDR release; a 2160p HDR file without English (original + German 22000000) keeps upgrading to original + English. |
| Trade-off | an SDR 4K is often an unmarked upscale or an HDR release that omits `HDR` in its name: it is taken now and replaced when a marked HDR 4K appears (one more download). A 2160p HDR file with original + English but without German is done (German is not chased, as before). |
| Trade-off HD / anime series | their top quality is 1080p, where HDR is rare (HD rejects x265, nearly every 1080p HDR is x265): a 25000000 cutoff would leave almost every file cutoff-unmet and the weekly search would chase it forever, so they keep 5000000. A 1080p HDR file there is done at once (also without English). |

Language detection (the apps see only the release name and the indexer):

- `ITALIAN.ENGLISH.GERMAN` = 3 languages; `German.DL` = German + original; `German.ML` = German + English + original.
- `MULTi`, `Multi-Audio` or no language word = the original only: no bonus. A multi release that lists no languages ranks like an original-only one, unless the [NFO scout](#nfo-scout) pushes it with the languages from its NFO.
- Language codes: the parser misses many (`JPN`, `CHI`, `DEU`, `Deutsch`; Sonarr also `GER`, `KOR`, `FRE`): `ITA-KOR-ENG` parses as Italian + English, the Korean original looks missing and the release is rejected. The scouts push such releases with the languages spelled out ([Language codes in the name](#language-codes-in-the-name)), only on their nightly runs, not on RSS grabs or the app's own searches.
- `Extra audio: <original>` fires only when another language is present too: a constant +1 on every multi-language release of that title, so an original-only release gets nothing (anime has minimum 0 like the rest since 2026-11-15; bad and low-quality groups stay rejected).

Change it:

| What | Where, then |
|---|---|
| HDR, `German DL`, `Anime Dual Audio`, rejects, cutoff, minimum upgrade step | `recyclarr/recyclarr.yml` → `docker compose run --rm recyclarr sync`. The container mounts the whole `recyclarr/` folder at `/config/homelab` (`recyclarr.yml`, `settings.yml`, `custom-formats` in `/config` are symlinks into it), so any edit is seen by the 04:15 sync. Single-file mounts kept old inodes and restored old scores on 2026-10-26 |
| `Language: Original + English`, extra-language score, which languages count | `scripts/language_formats.py` → `scripts/language-policy.sh`  |
| `Season Pack` (Sonarr), `Extras: included` / `Extras: only`, `Language: Not Original (sound film)` (Radarr) | definitions `recyclarr/custom-formats/{sonarr/season-pack,radarr/extras-*,radarr/language-not-original-sound-film}.json`, scores `recyclarr/recyclarr.yml` → `docker compose run --rm recyclarr sync` |
| Tests | `python3 tests/test_scoring_order.py` (offline, every profile) |
| Live check | `scripts/scoring-check.py` (`GET /parse`, never searches or grabs) |
| Audio ladder, remux | `recyclarr/recyclarr.yml` (+ `recyclarr/custom-formats/radarr/remux.json`) → `docker compose run --rm recyclarr sync` |

Recyclarr's nightly sync keeps the native scores (`except` / `except_patterns: ^Extra audio: `). After a rebuild: sync, then `scripts/language-policy.sh`.

Own reject `Bad: AI upscale` (owner 2026-12-17, `recyclarr/custom-formats/*/ai-upscale.json`, tests `tests/test_ai_upscale.py`): AI-upscaled or frame-interpolated releases. TRaSH `Upscaled` missed `American Beauty 1999 Open Matte 2160p AI WEB-DL 60FPS`. Matches `AI` + `upscale(d)` / `enhanced` / `remaster(ed)` / `restored` / `interpolated` (`AI.Upscaled`, `Ai-Upscale`, `AI-Enhanced`, `Ai-Remaster`), `RIFE 4.18` (frame interpolation), and a bare `AI` right beside a resolution, source or fps (`2160p AI WEB-DL`, `AI.60FPS`, `Open.Matte.AI`); not titles with the word (`A.I.Artificial.Intelligence`, `AI.Artificial.Intelligence`, `Ai.Weiwei…`). Plain `60fps` is no marker. −50000000 everywhere, Swiss German −2000000; `recyclarr sync` + `scripts/language-policy.sh` applied it. Check `md.radarr-ai-upscale` / `md.sonarr-ai-upscale`.

Own rejects `Bad Group: BlackBit` and `Bad Group: Vyndros` (`recyclarr/custom-formats/*/bad-group-{blackbit,vyndros}.json`): TRaSH `Bad Dual Groups` matches only a parsed group (`-BlackBit`), so 1337x names like `… H.265 BlackBit.mkv` escaped it (2026-10-26); Vyndros (4K SDR x265 re-encodes of HDR sources, ~2 GB/episode) added 2026-10-27. CSWEB added 2026-11-03 (`Xi.Bu.Shi.Jie.Westworld…-CSWEB`: one untagged AAC 2.0 track, no subtitles; the wrong-film guard had already refused the import). −50000000 everywhere, Swiss German −2000000. Release-title regex `(?<![A-Za-z0-9])<Group>(?![A-Za-z0-9])`, case-insensitive: matches with dash, space, dot, underscore, brackets/parentheses, at the end or before `.mkv`; no match inside longer words (`BlackBitter`, `XVyndros`, `Blackbitumen`) or on separated spellings (`Black Bit`). Checked by `tests/test_scoring_order.py` (`OwnRejects`) and `scripts/scoring-check.py` (l, live `/parse`); verified 2026-10-27: all checks passed. `Hardcoded subs` (`recyclarr/custom-formats/*/hardcoded-subs.json`, 2026-11-30): the phone picker's name rule for every grab, rejected the same way (test `HardcodedSubs`, live (l) checks, verified 2026-11-30: all checks passed); `BILI` and other Chinese web tags get no name rule (Black Clover S02E08 BILI had soft subtitles). A new own reject also replaces the library files it matches the next night ([Burnt-in check](#burnt-in-check), `reject-replace.py`).

Verified 2026-10-26 after extras 10 and `Season Pack` (scores before 2026-10-31: TRaSH audio, extras +10, pack 2000; current order: [Which version gets downloaded](#which-version-gets-downloaded)) (`scripts/scoring-check.py`, all 95 checks passed; Radarr *Io Capitano*, Italian, 4K profile, cutoff 25000000). Quality ranks first: every 2160p row beats every 1080p row whatever the score.

| Release (…-GRP) | Score |
|---|---|
| `ITALIAN.ENGLISH.GERMAN.2160p.UHD.BluRay.TrueHD.Atmos.7.1.HDR.x265` | 27005010 |
| `ITALIAN.ENGLISH.GERMAN.SPANISH.PORTUGUESE.2160p.UHD.BluRay.DDP5.1.HDR.x265` | 27001780 (audio beats 2 extras) |
| `ITALIAN.ENGLISH.SPANISH.PORTUGUESE.FRENCH.2160p.UHD.BluRay.DDP5.1.HDR.x265` | 25001790 |
| `ITALIAN.ENGLISH.2160p.UHD.BluRay.DDP5.1.HDR.x265` | 25001760 (cutoff) |
| `ITALIAN.GERMAN.SPANISH.2160p.UHD.BluRay.DDP5.1.HDR.x265` | 22001770 |
| `ITALIAN.2160p.UHD.BluRay.DDP5.1.HDR.x265` | 20001750 |
| `ITALIAN.ENGLISH.GERMAN.SPANISH.PORTUGUESE.2160p.UHD.BluRay.TrueHD.Atmos.7.1.x265` (SDR) | 7005030 (accepted, below the cutoff) |
| `ITALIAN.ENGLISH.2160p.UHD.BluRay.DDP5.1.x265` (SDR) | 5001760 (accepted) |
| `ITALIAN.ENGLISH.1080p.BluRay.DDP5.1.HDR.x265` | 25001760 (1080p: loses to any 2160p) |
| `ITALIAN.ENGLISH.GERMAN.1080p.BluRay.DDP5.1.x264` | 7001760 |
| `ITALIAN.ENGLISH.GERMAN.SPANISH.PORTUGUESE.1080p.BluRay.DDP5.1.x265` (x265 SDR 1080p) | −42998220 |
| `GERMAN.2160p.UHD.BluRay.DDP5.1.HDR.x265` (dub only) | −79998250 |

Sonarr (*Money Heist*, Spanish, 2160p NF WEB-DL) ranks the same: `SPANISH.ENGLISH.GERMAN.FRENCH.PORTUGUESE` HDR 27000180 › `SPANISH.ENGLISH` HDR season pack `S01` 25002160 › `SPANISH.ENGLISH` HDR from WEB Tier 01 (`-FLUX`) 25001860 › `SPANISH.ENGLISH.PORTUGUESE` HDR 25000170 › `SPANISH.ENGLISH` HDR 25000160 (cutoff) › `SPANISH.GERMAN.PORTUGUESE` HDR 22000170 › `SPANISH` HDR 20000150 › `SPANISH.ENGLISH.GERMAN.PORTUGUESE.FRENCH` SDR TrueHD Atmos 7000180 › `SPANISH.ENGLISH` SDR 5000160.

### Editions

Radarr only (owner 2026-10-30, option B): a longer cut wins whenever one exists in the same quality and languages, and existing films upgrade to it once.

| Custom format | Score | Rank |
|---|---|---|
| own `Edition: longer cut` (`recyclarr/custom-formats/radarr/edition-longer-cut.json`): Extended, Encore (owner 2026-11-09: Avengers: Endgame Encore), Director's Cut, Uncut, Unrated, Uncensored, Final Cut, Redux, Special / Ultimate Edition or Cut; not "Theatrical", "Extended Clip". Not TRaSH `Special Edition`: it also hits Anniversary, Collector's, Remastered, Limited Editions and TV / IMAX versions (the same cut, one more download each) | 1000000 (Swiss German 2000) | below HDR (20000000) and every language rung (smallest gap 2000000), above audio, group, streaming and extras (< 10000) |
| TRaSH `IMAX`, `IMAX Enhanced` | 800 | more picture: upgrades below the cutoff like audio or group |
| TRaSH `Remaster`, `4K Remaster`, `Criterion Collection` | 25 | new transfer: same |
| TRaSH `Theatrical Cut` | 0 | neutral |

| | |
|---|---|
| Cutoffs | old cutoff + 1000000: 4K and Any 26000000, twins 21000000, HD 6000000, anime films 26000000 (2026-11-15). A file at the old cutoff without a cut is cutoff-unmet and upgrades once a cut appears. Swiss German stays 1200000 with step 1: below it a cut (+2000) upgrades like better audio did, at the cutoff nothing does |
| Minimum upgrade step | 25 since 2026-10-31 (100000 on 2026-10-30): a cut upgrades like any other real improvement ([Which version gets downloaded](#which-version-gets-downloaded)). Quality upgrades (1080p → 2160p, WEB → Bluray) are not affected |
| No ping-pong | two cuts score the same, so Extended never swaps for a Director's Cut and back; equal real quality scores equal everywhere |
| Quality first | a WEB-2160p Extended file is still replaced by a Bluray-2160p theatrical one (quality upgrade), and that later by a Bluray Extended one: up to two more downloads |
| Language first | a cut in a lower rung loses (Extended original + German 3000000 < theatrical original + English 5000000); a file with German beyond the cutoff (4K original + English + German 27000000, twin English + German 22000000, HD and anime original + English + German 7000000) counts as done without the cut, because chasing the cut there would chase German too (not chased, owner 2026-10-27) |
| Night path | upgrades are grabbed by RSS and the night search (cutoff-unmet, 5 movies a night) into the untagged night clients; a title with `download-now` loses the tag after its first import ([Can wait](#can-wait-downloads-at-night)), so big upgrades download in the low tariff |
| Trade-off | almost every film is cutoff-unmet now (most have no cut): the night search cycles through them (5 a night, least recently searched first), RSS takes a cut when one is posted |
| Tests | `python3 tests/test_scoring_order.py` (`Editions`, `Upgrades`); live `scripts/scoring-check.py radarr` (`(m)` checks) |
| Rollback | `backups/pre-editions-2026-10-30/rollback.sh` (not in git): puts the pre-change `recyclarr.yml` back and syncs (the reset puts the new formats to 0); then commit the revert |

### Languages

Policy (2026-10-19, order changed by the owner 2026-10-25): audio = the original language plus German plus English; if
that does not exist, drop one (English first choice, German second); never a dub
without the original track. Subtitles = English + German + the original language, every new subtitle synced to the original-language audio by Bazarr (below). Films, series and anime alike; existing titles below the cutoff upgrade to the new order.
Lives in four places: `recyclarr/recyclarr.yml` (scores), `scripts/language-policy.sh`
(what Recyclarr cannot express: the native language formats from `scripts/language_formats.py`, tags, Bazarr profiles),
`scripts/request-tags.sh` (Seerr tags on existing titles), `../Seerr/scripts/configure.sh` (anime profile).

| Rung | Audio | Score | How it is detected |
|---|---|---|---|
| 1 | original + German + English | 7000000 | `German DL` + `Language: Original + English` |
| 2 | original + English (non-English title) | 5000000 | `Language: Original + English` (own CF: English, the original, and a language other than the original all present); anime also `Anime Dual Audio` 5000000 (title says "Dual Audio": the apps parse no language from it, so it is the only English signal there); 0 in the English-original profiles |
| 3 | original + German | 2000000 | TRaSH `German DL` (German + original audio), `German DL (undefined)`; the Swiss German profile keeps 20000 |
| 4 | original only | 0 | untagged releases count as the original language |
| + | each further language | 1 | `Extra audio: <language>`, a tie-breaker below the upgrade step ([Which version gets downloaded](#which-version-gets-downloaded)) |
| rejected | dub only (`German`, `Dubs Only`), no original track, every unwanted format | −50000000 | no original track: Radarr own `Language: Not Original (sound film)` (films from 1930 on), Sonarr TRaSH `Language: Not Original` (not on the silent profile); Radarr profile language Any since 2026-10-31 (the CF does the rule, so silent films pass) |

- Rungs, gaps and the reasons for the numbers: [Release scoring](#release-scoring). HDR ranks above the rungs; extra languages are a +1 tie-breaker.
- Silent films<a id="silent-films"></a> (owner 2026-10-31): no spoken language, so a release tagged with its intertitle language (`ENGLISH`, indexer language English) is not rejected as "not original". Every other reject (LQ, x265 below 2160p, too small, dub-only `German`) stays.

  | App | How | Silent = |
  |---|---|---|
  | Radarr | own `Language: Not Original (sound film)` = not original **and** `YearSpecification` 1930–3000; every profile language Any (`language-policy.sh`) | film year < 1930 (TMDB gives silent films a real original language, e.g. *Nosferatu* German, so the year is the robust signal) |
  | Sonarr | no year condition for custom formats: series before 1930 move to `4K preferred · older versions allowed - silent film` (hook on add, `language-policy.sh` for existing ones; 1930 or later moves back to Any), where `Language: Not Original` is 0 | series year < 1930 |

  Verified 2026-10-31: *The Vampires* (*Les Vampires*, 1915, Sonarr) moved to the silent profile; its only releases (`The.Vampires.1915.S01…x265-iVy`, NZBgeek says English) lost the language reject but stay rejected (LQ group, x265 1080p, below the minimum size), so nothing was grabbed. Live `scoring-check.py` `(p)`: `Nosferatu.1922.ENGLISH…` accepted, a 2009 film `ENGLISH` still rejected.
  End-to-end 2026-11-01: still only the rejected iVy releases, so the rules stay as they are; one episode (S01E02) grabbed by hand for the test (`POST /api/v3/release` with its guid) → SABnzbd night → imported → Jellyfin series and episode metadata, poster and thumb. Seerr is not part of it (PD serials have no TVDB id there).
- Anime: `Anime Dual Audio` and `Language: Original + English` add up when a title names the languages and says "Dual Audio" (10000000). Kept (owner 2026-11-15): "[Dual Audio]" alone parses as no language, so without it those releases would count as original only.
- Subtitle sync (Bazarr, set by `scripts/language-policy.sh`): every downloaded full subtitle is synced (ffsubsync) to the original-language audio track, with frame-rate correction limited to the standard ratios (24/23.976, 25/23.976, 25/24; fixes the slowly growing lag of PAL and NTSC subtitles). Limits and repairs: [Subtitle tracks and sync](#subtitle-tracks-and-sync).
- English originals: a custom format cannot see that the original *is* English, so `Language: Original + English` would fire on any extra dub (English + Portuguese). English-original titles therefore use the twin profiles `… - English original` (Radarr and Sonarr, 4K default and Any quality), identical except that CF at 0: English + German 2000000 › English (+ any dub) 0.
  - `scripts/language-policy.sh` moves English originals on the main 4K profile to the twin and others back (existing titles).
  - Titles added later (Seerr, Radarr/Sonarr UI, import lists): Connect → Custom Script **Language policy** runs `scripts/language-policy-hook.sh` (mounted at `/scripts:ro` in both containers, registered by `language-policy.sh`) and does the same move for that one title (plus old/niche -> Any quality, see [Old and rare titles](#old-and-rare-titles)), before its first search.

    | App | Trigger | Env | Runs |
    |---|---|---|---|
    | Radarr | On Movie Added | `radarr_eventtype=MovieAdded`, `radarr_movie_id` | inside the add (`POST /movie`), before the refresh that queues the search |
    | Sonarr | On Series Add | `sonarr_eventtype=SeriesAdd`, `sonarr_series_id` | after the first refresh, right before the search is queued |

    Both apps run the script synchronously, so there is no race: the search always sees the new profile, no re-search needed. A failed hook (exit ≠ 0, e.g. API unreachable) leaves the title on the profile it was added with; the apps ignore the exit code outside the Test button, so it shows only in the debug log (`Executed external script: … Status: 1`); `language-policy.sh` fixes it.
  - Check: add a film in Seerr or Radarr, open its page: an English original shows `… - English original` within seconds; log: `grep language-policy-hook /srv/appdata/radarr/logs/radarr.debug.txt`.
  - Tests: `tests/test_language_policy_hook.sh` (fake API, needs bash, curl, jq, python3).
- No German release for a title usually means the indexers do not carry one, not a filter: check with Prowlarr's search first.
- 2160p German scene releases often omit `HDR` in the name (`GERMAN.DL.2160P.UHD.BLURAY.HEVC-UNDERTAKERS`): since 2026-10-26 they are accepted as SDR 4K (ranked below a marked HDR release of the same quality, replaced by one later).
- Upgrade until score 25000000 = 2160p HDR + original + English reached (HD and anime series: 5000000 = original + English; anime films like the 4K default; Radarr + 1000000 for a longer cut, [Editions](#editions)). A release that also has
  German wins at grab time but is not chased afterwards.
- The TRaSH German guide uses profile language `Any` and accepts `German` dub-only
  (+10000); this setup deliberately does not.
- Anime: Seerr sends everything TMDB calls anime to the Sonarr profile
  **Anime - Bluray + WEB 1080p** with series type `anime`, same root folder `/data/media/tv`
  (one Jellyfin **Shows** library; a separate anime root would mean a second library
  for no gain). Owner 2026-11-15: series top 1080p, films top 4K HDR, no remux, Blu-ray encodes kept,
  x265 allowed, the scoring of the normal profiles plus the TRaSH anime group tiers; old/niche anime
  goes to the `· older versions allowed` twin on add. Anime films: pick the Radarr anime profile by hand.
- Tags: Radarr and Sonarr auto-tagging sets `lang-xx` (every language with `subs = yes` in `scripts/languages.tsv`) from the title's original language on add and on every refresh, except while a `subs-<language>` tag is present (see [Per-request audio and subtitles](#per-request-audio-and-subtitles)); Bazarr maps the tag to the matching subtitle profile. English originals carry no tag and keep **English + German**. New language: add a row to `scripts/languages.tsv` and re-run the script.
- Not built: **extra audio tracks by merging two downloads** (download EN+DE and
  EN+ES, copy the Spanish track into the first file). No maintained tool does this
  (Tdarr/Unmanic transcode, they do not add languages); it would be a bespoke
  mkvmerge pipeline with two grabs per title, audio offsets that differ between
  releases (different cuts, intros, frame rates), double disk and usenet use, and
  a file Radarr cannot account for. Multi-audio releases (`German DL`, `MULTi`,
  `Dual Audio`) are the standard way to get the extra lanes, and the scores above
  grab them whenever they exist.

Verified 2026-10-19 on the scale before 2026-10-26 (`GET /api/v3/parse?title=…`, never grabs; a title without a
language tag is parsed as the original language; current scores: [Release scoring](#release-scoring)):

| Title | Radarr (Knives Out, English) | Sonarr (Money Heist, Spanish) | Sonarr (Frieren, anime, Japanese) |
|---|---|---|---|
| untagged `1080p.NF.WEB-DL` / `CR.WEB-DL` | 0 (English) | 75 (Spanish) | 306 (Japanese, Anime Web Tier 04 + CR) |
| `German.DL` | 28500 (German + English = both rungs) | 20075 | 20000 |
| `German.ML` (German + original + English) | 28500 | **28075** | — |
| `English.Spanish` / `Dual.Audio` | — | 8075 | 8000 |
| `German` only | −99500 (`German`, `Not Original`) | −99925 | −100000 |
| `English` only (non-English title) / `English.Dubbed` | — | −49925 | −100000 (`Dubs Only`) |

English-original profile, Knives Out (2160p Bluray, same encode, scale before 2026-10-26):

| Title | Main profile | English original |
|---|---|---|
| `German.DL` | 30200 | 22200 |
| `English.Portuguese` | 11950 | 3950 |
| untagged | 3950 | 3950 |
| `German` only | −97800 | −97800 |

Bazarr after the sync: Pioneer One (English) → profile `English + German`; Money
Heist (Spanish, tag `lang-es`) → `English + German + Spanish`; Frieren (Japanese,
`lang-ja`) → `English + German + Japanese`. Money Heist and Frieren are in Sonarr
unmonitored, nothing was grabbed.

### Chapters
Films and episodes without chapters get unnamed ones at real breaks (Intro Skipper markers + fade-to-black, then scene cuts with a short silence in gaps over 10 min), written into the mkv header; spec [docs/specs/chapters.md](../../docs/specs/chapters.md). Library run armed 2026-12-03 (owner): low tariff windows only, lowest priority.

| | |
|---|---|
| Runs | `systemd/chapters.timer` 01:55 and 04:47 → `chapters.service` → `scripts/chapters.py --library`; the start time picks the window (Europe/Zurich, real elapsed time, so a DST night is 1 h or 3 h): 01:55–03:55 (fastpi wakes beefy 01:50 when chapters files wait, see "Night jobs: files waiting"), 04:47–05:50, Sunday 04:47–22:00; started elsewhere it does nothing. No file cap. The stop time is checked against the estimate, so a slow file can overrun by a few minutes |
| Jellyfin | after the wake it waits up to 5 min for Jellyfin to answer (never past the window end); no answer: one log line, nothing done, the next window tries again |
| Order and waits | SSD titles first, HDD titles only while the HDD already spins (`smartctl -n standby`, never wakes it); no new file while `upscale.service` runs (GPU) or, on Sunday, while Jellyfin has a playing session (checked every minute); holds beefy awake while files run; when the run ends early (list done, HDD parked, Jellyfin down), beefy may go to sleep and the 03:55 wake wakes it again; one log line per file (`journalctl -u chapters`) |
| Priority | unit `Nice=19`, `IOSchedulingClass=idle`; the detection container `--cpu-shares 2` (outside the unit's nice), named `chapters-<pid>-<n>`, `--memory 1536m --memory-swap 3g --cpus 4` (measured 2026-12-17: 475 MiB RAM with QSV, 740 MiB in the software fallback) |
| Dry run | `sudo scripts/chapters.py --library --dry-run`: each file with SSD/HDD and est. minutes, then totals (files, hours, nights filling the coming windows); from Jellyfin and the SSD branches only, touches no file |
| Count | `sudo scripts/chapters.py --count`: real files without chapters |
| Single files | `sudo scripts/chapters.py [--dry-run] [--no-qsv] FILE…` (host paths under `/srv/video/media`; one JSON line per file) |
| Restore | `sudo scripts/chapters.py --restore FILE…`: the backed-up chapters back (`none` = all removed), mtime kept, Jellyfin refreshed |
| Skips | not mkv, 2+ chapters, hard links (seeding, ClamAV queue), changed under an hour ago (import; not in the [Import chain](#import-chain)), playing now, Nosferatu; file changed during detection; "no breaks found" is remembered in `/srv/appdata/chapters/state.json` (path, size, mtime) and the file is left out of later runs until it changes |
| Deferred | media lock still busy after 2 min (per file, e.g. behind the mover): logged as `deferred`, the file waits for the next run; the unit exits 0 unless a file really failed (`error`) |
| Estimate | 15 s + 3.0 s per video minute (≤ 1920 wide) or 9.5 s (wider), QSV measured 2026-12-03 |
| Decoding | Quick Sync first; when that pass fails (QSV cannot decode H.264 High 10, 10-bit anime releases) the same pass runs in software, `"qsv": false` in the JSON line |
| Breaks | one ffmpeg pass: `blackdetect` + `scdet` (cuts ≥ 10) + `silencedetect` (−40 dB, ≥ 0.3 s); fades ≥ 4 min apart; a run of ≥ 6 fades each ≤ 20 s apart (credits) gives none and, at the file end, ends the content; a gap > 10 min gets the strongest cut with a silence within 1 s in its middle half (≥ 4 min from both ends; none silent: the strongest cut), repeated |
| Backup | old chapters per file in `/srv/appdata/chapters/backup/<path>.xml` (`none` = had none), written once, before the first change |
| Lock | the shared media lock (`/run/lock/beefy-media.lock`) only around the header edit |
| Install | `sudo install -m 0644 systemd/chapters.service systemd/chapters.timer /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now chapters.timer` (armed 2026-12-03); off: `sudo systemctl disable --now chapters.timer` + fastpi `beefy-chapters-wake.timer` |
| Tests | `python3 tests/test_chapters.py` |

### PGS subtitles
Picture subtitles (PGS) force a transcode with burn-in in the web and TV apps. Each PGS track becomes a checked SRT next to the video, then the mkv is remuxed without it; spec [docs/specs/pgs-subtitles.md](../../docs/specs/pgs-subtitles.md). Test run on 5 files 2026-12-04; **library timer off until the owner arms it.**

| | |
|---|---|
| Per track | text twin (same language, forced flag, SDH flag, variant such as Castilian/Latin American and signs/songs-only or not, embedded or external `.srt/.ass/.ssa/.vtt`; Subtitle-Translate's `… (translated).<lang>[.hi].srt` is no twin): dropped, no OCR; else OCR (Tesseract) → automatic check → `<name>.<lang>[.<variant>][.signs-songs][.sdh][.forced].srt` (Bazarr's 2-letter code; a name already taken gets the track title or `.track<id>` before the flag) |
| Check | mean word confidence ≥ 75, ≥ 95 % of the picture events gave text, ≥ 95 % of the display time covered, ≤ 0.5 % garbage characters (`|` is read as `I` first), ≤ 1 % suspects (word-final l/I for an unread `!`, from the model's word list), ≤ 1 % `/` garbage (a lone `/` or `/` at a word start: an italic I); failed: the PGS stays, the rejected SRT goes to the backup folder. One cue per picture event |
| Bazarr search | a failed track whose language is outside the title's Bazarr profile: one search for that language (`PATCH /api/movies/subtitles` or `/api/episodes/subtitles`, forced and hi from the track), never twice for the same file and track (`bazarr-searches` in `state.json`); a language not enabled in Bazarr is enabled first (others kept) and listed in `/srv/appdata/pgs-subtitles/bazarr-languages.txt`, which `scripts/language-policy.sh` keeps enabled; result in the run's JSON (`bazarr`) |
| OCR | image `pgs-ocr:local` (`scripts/pgs-ocr/Dockerfile`, Debian + Tesseract 5.5 with the tessdata_best models, 1.19 GB image size), throw-away container `pgs-subtitles-<pid>-<n>`: nobody, no network, read-only, `--cpu-shares 2`, `--memory 256m --memory-swap 512m --cpus 1` (measured 2026-12-17: 85 MiB RAM peak on a 1100-cue track); Latin-script languages get a second pass with the fast English model, which supplies `!` read as l/I; build `sudo docker build --network host -t pgs-ocr:local scripts/pgs-ocr` |
| Remux | `mkvmerge` without the removed tracks, temp file on the same mergerfs branch, verified (track list, audio/video; length: the container within 1 s, else (a dropped track ended last) every kept track with its old length and frame count, no statistics tags to compare = refused) before it replaces the file; owner, mode and mtime kept; Jellyfin item refresh |
| Refused file | the new file is not proven good: original kept, the run goes on and ends as failed (`SystemdUnitFailed`, once per file); remembered in `state.json`, tried again only when the file changes, or by hand. The run stops at once for a file found bad after it was replaced, and after 3 refusals in a row (script or disk fault; the next night goes past them) |
| Backup | removed tracks as `.sup` + the original `mkvmerge -J` (`tracks.json`) in `/srv/appdata/pgs-subtitles/backup/<path>/`, kept forever; ~11.5 MB disk space per track |
| Skips | not mkv, hard links (seeding), playing now, Nosferatu; VobSub left alone; library run: HDD files (would spin the disk) |
| Then | [Embedded tracks](#embedded-tracks) runs after it (OCR first); a file cleaned since cannot be restored here before its track-cleanup restore |
| Single files | `flock -w 1800 /run/lock/beefy-media.lock sudo scripts/pgs-subtitles.py [--dry-run] FILE…` (one JSON line per file) |
| Restore | `sudo scripts/pgs-subtitles.py restore FILE…`: the PGS tracks back in their place (language, name, flags), mtime kept, the SRTs written for them removed, Jellyfin refreshed |
| Library | `sudo scripts/pgs-subtitles.py library [--dry-run] [--until HH:MM] [--limit N]`: every film/episode with PGS (from Jellyfin), one at a time, media lock per file, no file whose estimate ends after `--until`; files with a failed check are read again only when changed (`/srv/appdata/pgs-subtitles/state.json`). `--dry-run`: file, tracks to OCR / drop, est. minutes, est. backup, totals (2026-12-04: 303 files, 749 OCR, 151 drop, ~928 min, ~12.2 GB disk space); a partly converted file is refused until restored |
| Estimate | 0.025 s per picture event and model pass (frames / 2 from mkvmerge's statistics) + 3 passes over the file at 250 MB/s (test runs 2026-12-04) |
| Timer | `systemd/pgs-subtitles.timer` 22:15 → `pgs-subtitles.service` → `library --until 01:45` (before chapters 01:55); skipped while `upscale.service` runs; `Nice=19`, idle I/O; holds beefy awake while it runs. Installed, **disabled**; arm: `sudo systemctl enable --now pgs-subtitles.timer` (beefy needs to be awake at 22:15: arm fastpi's `beefy-pgs-wake.timer` 22:10 with it, it wakes beefy when PGS files wait, see "Night jobs: files waiting"; the stop time is Zurich wall clock, safe across a clock change) |
| Tests | `python3 tests/test_pgs_subtitles.py` |

### Embedded tracks
Streaming releases carry every language (up to 29 audio and 50 subtitle tracks); Jellyfin lists all of them. `scripts/track-cleanup.py` keeps only the languages we use; spec [docs/specs/embedded-track-cleanup.md](../../docs/specs/embedded-track-cleanup.md). Test run on 5 files 2026-12-16, played by the owner 2026-12-17; **library timer enabled 2026-12-17 00:40** (first run 22:16), new imports are cleaned since 2026-12-16. A track named SDH always carries the hearing-impaired flag and a flagged one is named SDH; the same for forced (since 2026-12-23).

| | |
|---|---|
| Subtitles kept | English, German (Swiss German too), the original language, every `subs-<language>` tag of the title; their forced and SDH tracks; `und` text tracks until the language check names them |
| Audio kept | English, German, Swiss German, the original language, every `audio-<language>` tag; their commentaries; `und` |
| Never | the last audio: a file without any wanted audio language is left alone and reported; not mkv/mp4, hard links (seeding), playing now, Nosferatu, original language unknown (reported) |
| Names, flags | from the language: `English`, `German (forced)`, `English (SDH)`, `English (signs & songs)`, `Spanish (Latin American)`, `<Language> (Commentary)`, `<Language> (Original)` (as `original-audio.py`); original audio default (Swiss German for a German title that has it), no default subtitle |
| Language check | every kept text subtitle, embedded and external (`.srt/.ass/.ssa/.vtt`, not Subtitle-Translate's), read by [lingua](https://github.com/pemistahl/lingua-py) (offline, all 75 languages, built for short text; image `track-lang:local`, throw-away `track-cleanup-lang-<pid>-<n>`: nobody, no network, read-only, 512 MiB RAM / 1 GiB with swap, 2 CPUs; measured: under 256 MiB RAM); top language ≥ 0.8 and ≥ 200 characters, else left as is. Other language than the tag: re-tagged if wanted (external: renamed `.de.srt` → `.en.srt`; name taken → removed), else removed; a close relative of a wanted tag (Norwegian/Danish/Swedish, Serbian/Croatian/Bosnian, Malay/Indonesian, Czech/Slovak) keeps its tag. Picture subtitles: after the PGS OCR ([PGS subtitles](#pgs-subtitles)) |
| Sync check | every kept full text subtitle (≥ 20 cues; never forced ones, nor one with less than half the lines of the longest in its language, embedded or external: signs & songs) against the original audio with Bazarr's own ffsubsync (throw-away container `track-cleanup-ffsubsync-<pid>-<n>` of the Bazarr image, no network, 1 GiB RAM / 2 GiB with swap, 2 CPUs: a 3 h 22 min film peaked at ~130 MiB RAM for the speech extraction, ~35 MiB for the sync; every container has a memory limit, `host.mem-limits`; speech read once per file, `--no-fix-framerate`): ≤ 0.5 s nothing, 0.5–5 s re-synced (embedded: `mkvmerge --sync`; external `.srt`: shifted), > 5 s or no clear result (score ≤ 0) reported, never shifted |
| Write | `mkvmerge` without the removed tracks (picture, chapters, attachments kept), MP4 written as MKV and Radarr/Sonarr rescanned (run output `arr: tracked`); temp file on the same mergerfs branch, verified (tracks, names, flags, languages, frame counts; length: the container within 1 s, else (a dropped track ended last) every kept track with its old length and frame count, no statistics tags to compare = refused; MP4: size) before it replaces the file; owner, mode, mtime kept; only names/flags: `mkvpropedit` in place; Jellyfin refresh |
| Refused file | the new file is not proven good: original kept, the run goes on and ends as failed (`SystemdUnitFailed`, once per file); the library run remembers it in `state.json` and tries it again only when the file changes, or by hand (Single files); one refused on import is tried once more by the next library run. The run stops at once for a file found bad after it was replaced, and after 3 refusals in a row (script or disk fault; the next night goes past them) |
| Track order | the source order (`--track-order`): mkvmerge sorts by type without it (video first), and verify and restore count on the source order (Children of Heaven: audio, subtitles, video; the 22:16 run stopped on it 2026-12-18) |
| Backup | per run `/srv/appdata/track-cleanup/backup/<path>/<yyyymmdd-hhmm>/`: `removed.mkv` (every removed track, checked: tracks and bytes, before the change; a track stored compressed in the source is checked by its cue count, its byte tag counts the compressed size), `tracks.json` (original `mkvmerge -J`, edits, sync, externals), `externals/` (replaced subtitle files); **30 days**, then deleted by the night run |
| Restore | `sudo scripts/track-cleanup.py restore FILE…`: newest run back (tracks in their place, names, flags, languages, timing, external subtitles), mtime kept, run folder renamed `.restored`; refused when the file changed since (restore the later job first, e.g. a PGS conversion); a converted MP4 stays MKV (the MP4 itself is not kept: the MKV holds the same streams) |
| On import | `scripts/original-audio-hook.sh` also writes `/config/track-cleanup.queue` → `systemd/track-cleanup-import.path` → `track-cleanup.py --queue` (root, nice 19, idle I/O, media lock per file, own keep-awake hold), after the file's ClamAV scan (as original-audio; waiting files in `track-cleanup.wait`); then each handled file goes on to the [Import chain](#import-chain) |
| Library | `sudo scripts/track-cleanup.py library [--dry-run] [--until HH:MM] [--limit N]`: films/episodes whose Radarr/Sonarr media info lists a language to drop (or an MP4), SSD only (HDD never touched), unchanged files done before skipped (`state.json`); `--dry-run` per file and totals |
| Dry run 2026-12-16 | 716 SSD files, 1086 audio + 13 807 subtitle tracks, **203.6 GB SSD disk space freed**, ~1484 min (~25 h, about 3 nights at 40 files); 8 MP4 → MKV; 32 HDD files (335 GB file size) not in the run |
| Timer | `systemd/track-cleanup.timer` 22:16 → `track-cleanup.service` → `library --until 01:50 --limit 40`, ordered after `pgs-subtitles.service` (waits for it), skipped while upscale runs, `Nice=19`, idle I/O, holds beefy awake. **Enabled 2026-12-17 00:40** (`sudo systemctl enable --now track-cleanup.timer`; runs only when beefy is awake at 22:16: night downloads or the PGS wake) |
| Reports | `/srv/appdata/track-cleanup/reports.jsonl` (left alone, sync > 5 s or unclear, errors); run output one JSON line per file (journal) |
| Single files | `sudo scripts/track-cleanup.py [--dry-run] FILE…` |
| Image | `sudo docker build --network host -t track-lang:local scripts/track-lang` (lingua 2.2.0, ~565 MB image size) |
| Tests | `python3 tests/test_track_cleanup.py`, `bash tests/test_original_audio_hook.sh` |

### Import chain
Right after its track cleanup every imported film or episode gets its skip buttons and chapters, minutes after the import instead of the next night; spec [docs/specs/import-chain.md](../../docs/specs/import-chain.md).

| | |
|---|---|
| Steps | 1 [Embedded tracks](#embedded-tracks) (`track-cleanup.py --queue`) → 2 Intro Skipper scans the file's season (a film: itself): intro, credits, recap, preview, commercial → 3 [Chapters](#chapters) for that file from the fresh markers (the "imported under an hour ago" rule is skipped) → 4 Jellyfin item refresh (done by step 3 when it wrote chapters) |
| Runs | `track-cleanup.py` appends each handled file (changed, unchanged or skipped for now; not errors, not Nosferatu) to `/srv/appdata/import-chain/queue` → `systemd/import-chain.path` → `import-chain.service` → `scripts/import-chain.py --queue` (root, nice 19, idle I/O, own keep-awake hold) |
| Bounded runs | one run = one folder (a season, a film), at most 30 files (`MAX_FILES`), then it ends; claimed files stay in `queue.work` (path, first seen) until done, so a killed run loses nothing and its folder runs again; `import-chain.path` (`PathExists` on `queue` and `queue.work`) starts the next run until both are gone; a run that leaves files queued for a retry waits 5 min first (no restart loop while Jellyfin is down or the lock is busy), and takes no new file after 3 h (`RUN_BUDGET`; the 4 h `TimeoutStartSec` is only left for the file in flight; the rest stays queued). Before 2026-12-17 one run worked the whole backlog and the 4 h `TimeoutStartSec` killed it (Expanse S02, 04:01) |
| One scan per pack | the season scan erases that season's automatic segments before it analyses again (buttons of its other episodes are gone for the scan's 1–3 min), and a pack's files reach it one by one (each after its ClamAV scan). So a folder's files are held while track cleanup runs or still has files of that folder in `track-cleanup.queue`/`.queue.work`/`.wait` (log line `hold`), at most 60 min from its first file, then one scan for the season |
| Intro Skipper | 12.0.8.0 API (`VisualizationController`, source `IntroSkipper/Controllers/VisualizationController.cs`, docs `docs/analysis.md` "Manual scan"): `POST /Intros/ScanSeason/{seriesId}/{seasonId}` (film: its id twice) = the dashboard's season scan (automatic segments and cache of that season erased, user segments kept, then analysed), then `GET /Intros/ScanStatus/{seasonId}` every 10 s until `isQueued` is false (max 60 min); then up to 2 min until Jellyfin's `MediaSegments` hold the plugin's segments. Automatic analysis of new items stays off |
| Waits | the Jellyfin item: up to 10 min per run until it is listed and probed; not there: an error (retried, see Retries) |
| Retries | a step that stays lock-busy (media lock, 2 min wait) is a deferral: the file stays in `queue.work`, no try counted, retried by a later run (log key `deferred`). A real error (`error`) stays queued with its tries in `queue.work` (3rd column) and is retried; after `MAX_ATTEMPTS` = 3 tries it is dropped (log `gave_up`, the night runs catch up), one line `time<TAB>path<TAB>error` goes to `/srv/appdata/import-chain/queue.gave-up`, the run exits 1 (unit failed → `md.import-chain` red) and `beefy_import_chain_gave_up_total` (media-metrics) counts it: alert on an increase. A run exits 0 otherwise |
| Catch-up | unchanged: Intro Skipper task 22:05 / 04:13, chapters windows 01:55 / 04:47 |
| Log | one JSON line per file (`journalctl -u import-chain`): `scan` (result, seconds), `segments`, `chapters` (starts) or `chapters_skip`, `seconds` |
| Single files | `sudo scripts/import-chain.py FILE…` |
| Install | `sudo install -d -m 0750 -g buntu /srv/appdata/import-chain && sudo install -m 0644 systemd/import-chain.service systemd/import-chain.path /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now import-chain.path` |
| Tests | `python3 tests/test_import_chain.py`, `python3 tests/test_chapters.py`, `python3 tests/test_track_cleanup.py` |

### Air-day check: new episodes on their release day

Spec `../../docs/specs/air-day-check.md` (owner 2026-12-27). A new episode of a requested series is searched on its release day (Sonarr air date in Europe/Zurich) every 2 h 07:00–23:00 and downloaded right away, whatever "Can wait" says; not found by 23:00 = the night search as before.

| Part | What |
|---|---|
| Episodes | monitored, no file, series monitored and requested in Seerr (not declined), air date today in Zurich |
| List | `scripts/air-day.py count` (`systemd/air-day-count.timer`, every 15 min, as buntu; skipped while a search runs) → `~/.local/state/movie-downloads/air-day.json` `{updated, day, pending, episodes, later, skipped}`: pending = aired today and still missing, or waiting in a night client; `later` = today's episodes not aired yet (with their air time); fastpi copies it while beefy is up (`HomeLab-FastPi` `Docker/Beefy-Waker/README.md` "Air-day check") |
| Search | fastpi's `beefy-air-day.timer` wakes beefy when today's list has pending episodes or a `later` one has aired, and runs `scripts/air-day.py search` over ssh. Per episode, the queue first: in a night client (also after a grab) = Seerr "Download now" (`POST /_download-now/api`: tag + moved to the normal clients); in a normal client or with a file = found; not aired yet = untouched; else interactive search `GET /release?episodeId=` (180 s timeout); a Sonarr or Seerr error ends only that episode's try |
| Decision | only releases Sonarr mapped to the episode count (indexers that ignore a query send their newest uploads, "Unknown Series"); an allowed one → series tag `download-now` + Sonarr's own `EpisodeSearch` (so the grab guards apply: a grab by `POST /release` would count as picked by a person and skip the codec minimum size); nothing grabbed → the tag is removed again if this run set it; only rejected → stopped for today (reasons in the journal); rejected only for a temporary reason (in the queue, delay, minimum age) → next slot; none → one try more, 9 at most (a slot skipped for the budget counts too). 3+ episodes of one season on one day: one season search, only a full-season pack, else the episodes one by one |
| Right away | the tag `download-now` sends the grab to the normal clients; the Connect hook "Download now: first download only" removes it after the import |
| Budget | Treasure Maps bar as the night search: `AD_TM_MAX` 20 per run, `AD_TM_MAX_PCT` 70 %, fallback 3 |
| Learning | `~/.local/state/movie-downloads/air-day-log.jsonl`: result, release, `published_h` (release published vs air time, negative = before) and `found_h`; a series whose last 2 searched air days (tries > 0) within 28 days ended without a find is skipped; days found by RSS or never searched do not count, so the skip ends by itself after 28 days (`skipped` in the list) |
| State | `air-day-state.json` (per day and episode: tries, status, reason; 35 days kept), lock `air-day-state.lock` |

```bash
scripts/air-day.py count                                                  # today's list
scripts/air-day.py search --dry-run                                       # what a search would do (searches the indexers, grabs nothing)
AD_NOW=2027-01-04T08:00:00+00:00 scripts/air-day.py search --dry-run      # as on another day
python3 tests/test_air_day.py
sudo install -m 0644 systemd/air-day-count.* /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now air-day-count.timer
```

### Night jobs: files waiting
fastpi wakes beefy for the chapters run (01:50) and the PGS subtitles run (22:10) only when that job has files waiting (fastpi repo `Docker/Beefy-Waker/README.md` "Night jobs wake").

| | |
|---|---|
| Count | `scripts/waiting-files.py` → `~/.local/state/movie-downloads/waiting-files.json` `{"updated": "<time with zone>", "chapters": n, "pgs-subtitles": n}`: chapters = SSD titles of the chapters library list the run would work on; pgs-subtitles = SSD files with PGS not handled since they last changed and not refused. Jellyfin + a stat on the SSD branches only, never the HDD (~0.4 s CPU, ~6 s) |
| Runs | `systemd/waiting-files.timer` every 15 min while beefy is awake (`User=buntu`, sandboxed); fastpi's `beefy-night-jobs-poll` copies the file every 5 min, never wakes beefy |
| fastpi decides | count > 0: wake; fresh 0: no wake (logged); no count, a job left out (its count failed here) or older than 26 h: wake (fail open). The 03:55 wake refreshes it every night; a file imported after the last count waits at most one more night |
| Left out | chapters: files whose run found no breaks and that are unchanged since (`/srv/appdata/chapters/state.json`); pgs-subtitles: files `pgs-subtitles.py` refuses (`refused()`: partly converted, not mkv, Nosferatu) and failed-check files unchanged since. So a count of 0 really means nothing to do and the wake is skipped |
| Install | `sudo install -m 0644 systemd/waiting-files.service systemd/waiting-files.timer /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now waiting-files.timer` |
| Tests | `python3 tests/test_waiting_files.py`, `bash tests/test_unit_hardening.sh` |

### Per-request audio and subtitles

Tags picked in Seerr (request -> Advanced -> Tags) or set in Radarr/Sonarr. Defined in `scripts/languages.tsv`, created by `scripts/language-policy.sh`. Tags of a request for a title that is already in Radarr/Sonarr are copied over by `scripts/request-tags.sh` (below).

| Tag | Meaning | How |
|---|---|---|
| `audio-<language>` | the release **must** contain that audio language; not grabbed otherwise. Normal ranking on top; `audio-swiss-german` also switches to its own profile ([Swiss German](#swiss-german)) | tag-scoped Release Profile `audio-<language>: <Language> audio required`, required term = the regex in `languages.tsv`, matched against the release name |
| `subs-<language>` | Bazarr also fetches subtitles in that language (on top of EN + DE + original) | hook adds `bz-<original>-<requested…>` and creates the Bazarr profile `English + German + <Original> + <Requested…> (requested)` bound to it; last `subs-` tag removed → `bz-` tag removed |
| `profile-pinned` | set by the hook / My request, do not pick: the profile was picked by hand and stays on tag changes | [Tag changes](#tag-changes) |
| `lang-xx` | set automatically (original language), do not pick | auto-tagging |
| `bz-…` | set by the hook, do not pick | one per subtitle combination |

| Code | Language | `audio-` | `subs-` |
|---|---|---|---|
| `gsw` | Swiss German | ✓ (name match, see below) | – (no providers carry it; `de` is always fetched) |
| `de`, `en` | German, English | ✓ | – (always fetched) |
| `fr` `it` `es` `ja` `ko` `pt` `nl` `ru` `sv` `da` `nb` `zh` `pl` `tr` | | ✓ | ✓ |
| `fi` `cs` `hu` `el` `ar` `he` `uk` | | – | ✓ |

Friendly names (docs only: Radarr/Sonarr tag labels allow only `a-z 0-9 -`, Seerr shows the label):

| Tag | Friendly name |
|---|---|
| `audio-swiss-german` | Swiss German (Mundart) — hard filter, only this audio, everything else is skipped |
| `audio-german` / `audio-english` | German / English |
| `audio-french`, `audio-italian`, … | French, Italian, … (the language name) |
| `subs-french`, `subs-italian`, … | French subtitles, Italian subtitles, … |
| (none) `audio-orig` "Original language" | always required, no tag |
| (none) `subs-de` / `subs-en` "German / English subtitles" | always fetched, no tag |
| (none) `subs-forced` "Forced subtitles only" | forced EN + DE are always fetched, no tag |

- **Tag labels are the language name, lowercase with hyphens, from `languages.tsv` column 2** (`audio-swiss-german`, `audio-german`, `subs-french`, …); the `Code` column below is only the Bazarr/`lang-xx`/`bz-` code. The `bz-<codes>` and `lang-xx` tags stay code-based.
- Several `audio-` tags = all of them required (each release profile must match). Several `subs-` tags = one combined Bazarr profile.
- `audio-<original>` is dropped on add: the original audio is required anyway, and release names of e.g. English films rarely say `English`.
- Limits of name matching (release profiles see only the name, not the tracks):
  - **Swiss German** has no Radarr/Sonarr language. Real names (NZBgeek/NzbPlanet search, 2026-10-20 and 2026-10-23): `Swissgerman`, `SwissGerman`, `SWISSGERMAN`, `Swiss.German`, `SWISS.German`, `Schweizerdeutsch`, `Schweizerduetsch`, `Schwyzerduetsch`, `Schwyzerd&uuml;tsch`. The pattern is deliberately tolerant (spellings: [Swiss German](#swiss-german)). Nearly only Swiss productions are released that way; Radarr parses them as German.
  - `audio-english` also accepts `Dual Audio`; `audio-french` accepts `VFF/VFQ/VF2/TRUEFRENCH` but not plain `MULTi` (it does not say which languages) and not `VOSTFR` (French subtitles).
  - A language word in the film title (*The French Connection*) satisfies the term.
- **`audio-<language>` is a hard filter, not a score.** The release profile rejects every release without the term before scoring, so resolution cannot outrank it ("Does not contain one of the required terms").
- **Swiss German**: see [Swiss German](#swiss-german) (own profile, also for a Swiss German dub of a foreign film).
- **Tag labels are fixed:** Radarr/Sonarr only allow `a-z`, `0-9` and `-` in a tag label (API: "Allowed characters a-z, 0-9 and -"), so friendly names like "Swiss German (Mundart)" cannot be tag labels, and the scripts match on the `audio-<language>` / `subs-<language>` labels. There are no `audio-orig` or `subs-forced` tags (original audio is always required, forced subtitles are always fetched).
- **Seerr sends tags only when it adds a new title**; for one already in Radarr it logs "Movie is already monitored" and drops them. `scripts/request-tags.sh` (timer every 2 min while beefy is awake) copies them onto the title, runs the hook and searches; each request once (`~/.local/state/movie-downloads/request-tags.done`), so a tag removed by hand stays removed.

  ```bash
  cd ~/Projects/Docker/Movie-Downloads/systemd
  sudo install -m 0644 request-tags.service request-tags.timer /etc/systemd/system/
  sudo systemctl daemon-reload && sudo systemctl enable --now request-tags.timer
  journalctl -u request-tags -n 20     # "radarr: request 9, The Ring Thing: tags 13 added, searched"
  ```
- Tags or profile changed later (My request card, Radarr/Sonarr): [Tag changes](#tag-changes).
- Tags added to an existing title later: re-run `scripts/language-policy.sh` (runs the hook with `LP_TAGS_ONLY=1` for every title with a `subs-` tag, then rescans those titles in Bazarr: a profile changed by the sync keeps its old missing-subtitles list until then).
- The hook reads the Bazarr key from `secrets/hook/bazarr.apikey` (gitignored, written by the script, mounted at `/secrets:ro`) and reaches `http://bazarr:6767`. Rebuild: `mkdir -p secrets/hook` before the first `docker compose up` (otherwise Docker creates it root-owned), then run the script.
- Tests: `tests/test_language_policy_hook.sh` (hook), `tests/test_request_tags.sh` (Seerr tags), `python3 tests/test_audio_terms.py` (patterns against real names, Swiss German CF = `languages.tsv`). Live: `scripts/swiss-german-check.py`.

#### Tag changes

A requested title whose profile or `audio-*`/`subs-*` tags change (My request card, Radarr/Sonarr UI) is recomputed from scratch by `request-tags.sh` within 2 min: `language-policy-hook.sh` with `LP_RECOMPUTE=1`, told the previous profile and tags (`LP_PREV_PROFILE`, `LP_PREV_TAGS`, from `request-tags.drift`). Approved, failed and completed requests.

| Change | Result |
|---|---|
| tag removed | as if never set: `audio-swiss-german` → default profile, `subs-xx` → its language leaves the `bz-` tag (none left → `bz-` tag removed) |
| tag added | applied (`audio-swiss-german` → Swiss German profile, `subs-xx` → `bz-` tag + Bazarr profile, `audio-xx` → release profile) |
| profile picked, not the default | kept, tag `profile-pinned`; later tag changes keep it |
| default profile picked / `audio-swiss-german` added | `profile-pinned` removed |
| Swiss German profile picked | tag `audio-swiss-german` added (no pin) |
| other profile picked while `audio-swiss-german` stays | the pick wins, tag removed; picked and tag added together: Swiss German wins |
| anime (both apps) | old (≥ 12 y) or niche → `<anime profile> · older versions allowed`, no English-original twin; `old-rare` follows (2026-11-15) |
| other profiles (HD), not picked | kept |
| default | main 4K, old (≥ 12 y) or niche → `4K preferred · older versions allowed`, English original → its twin; `old-rare` follows the profile |
| search | once, only if profile or `audio-*` tags changed (subtitles: Bazarr only) |
| cleanup | each run deletes `bz-*` Bazarr profiles `… (requested)` that no Radarr/Sonarr title carries, and the unused `bz-*` tags (none used by a release profile, indexer, …); any API error → nothing deleted |
| pending request | My request adds `profile-pinned` to the request's tags for a picked non-Swiss profile; the add hook keeps a pinned profile |

Not recomputed: titles without a Seerr request; a profile chosen in Seerr's request dialog is treated as before on add (family kept) but reset to the default by a later tag change unless picked in My request.

Verified 2026-10-28 with throwaway *The Cabinet of Dr. Caligari* (1920): +`audio-swiss-german` +`subs-french` → Swiss German profile, `bz-fr` + Bazarr profile; −`audio-swiss-german` → back to `4K preferred · older versions allowed` + `old-rare`; −`subs-french` → `bz-fr` tag and Bazarr profile deleted, no search; profile 4K picked → `profile-pinned`, kept after +`subs-french`; default picked → pin removed.

#### Original audio is the default track

Jellyfin plays the user's preferred language, else the track flagged *default* in the file. German DL releases flag the German dub, so a user without the original language in their preferences got the dub. User preferences stay untouched; `scripts/original-audio.py` fixes the files instead.

- Every `.mkv` of Radarr / Sonarr: the one audio track in the original language (from the app) gets `flag-default` and the name `<existing name> (Original)` if it contains the language name, else `<Language> (Original)`, all other audio tracks lose `flag-default` (`mkvpropedit`, header edit in place via group `media` write, no remux, mtime restored). Idempotent.
- Swiss German (owner 2026-11-19): Swiss films are listed as German by TMDB. When the original language is German and the file has a `gsw` audio track, that track is the original (`Swiss German (Original)`, default) and the German one is a dub. Any other track still named `… (Original)` loses the suffix.
- mtime of a file owned by the Radarr/Sonarr uid: the units grant only `CAP_FOWNER` (ambient, `NoNewPrivileges` stays, no sudo). mergerfs drops that cap, so the script sets the time on the file's branch path (`user.mergerfs.fullpath` xattr).
- Skipped and reported: not mkv, link count > 1 from a seed (edited on a later run; a link in `/srv/video/.clamav-queue` is no seed, see below), no original-language track (dub only, `und`), several original-language tracks are not a skip: commentaries (name or flag) are dropped, then the track already flagged default wins, else the first; commentary tracks get `flag-commentary`.
- Jellyfin: the changed items are refreshed afterwards (FullRefresh, missing images fetched, existing ones kept; an item still named after its folder, e.g. `Stalker (1979) [tmdbid-1398]`, or without a poster gets all metadata). Items are listed as an administrator (without `userId` Jellyfin 12.4 lists only part of the library). Files Jellyfin does not know yet are reported by path (`/Library/Media/Updated`), never a library scan: during an import burst each scan request cancelled the running scan, and new films were left with the folder name and no poster (2026-11-15: Stalker, The Boondock Saints, The History of Sound, Souleymane's Story).
- `systemd/original-audio.timer`: daily 23:30, outside the 04:00-06:00 mover window (sweep of the whole library, holds the media lock for the whole run, about 11-17 min; only when beefy is awake: a night asleep is skipped, imports are handled live by the path unit; no boot trigger); `systemd/original-audio-import.path` runs `original-audio.py --queue` for the files Radarr/Sonarr queue on import/upgrade (Connect script `scripts/original-audio-hook.sh`, registered by `scripts/language-policy.sh`; a file still seeding, i.e. hard-linked outside the ClamAV queue, is dropped and left to the sweep). Import bursts: `original-audio-import.service` has `StartLimitIntervalSec=0`, so many imports in a row never trip the start limit (which disabled the path unit); a run takes the whole queue. Tests: `python3 tests/test_original_audio.py`, `tests/test_original_audio_hook.sh`. Install as above (`sudo install -m 0644 original-audio.service original-audio.timer /etc/systemd/system/`, `enable --now`). Needs `mkvtoolnix` (`sudo apt-get install -y mkvtoolnix`).
- **During the ClamAV scan** (2026-11-30): the clamav-queue worker hard-links every download into `/srv/video/.clamav-queue/<stamp>/<n>` until it is scanned, and the arrs import the whole pack at once (Westworld S01: 10 episodes, scans 2 min apart). `--queue` treats a queue link as no seed, but edits the file only after its own result line is in `quality-results.jsonl` (that line is written after the virus scan and quality check, right before the unlink: nothing reads the file any more). Before that the item goes to `<appdata>/<app>/original-audio.wait` and is retried on every new quality result: `original-audio-import.path` also watches `quality-results.jsonl`, so each episode is handled right after its own scan. Waiting items expire after 3 days (the 23:30 sweep still gets them). Any other extra link (a real seed) still skips.
- **Per file, not per pack**: the worker appends one `quality-results.jsonl` line per scanned file, so the event fires per file. `quality-block.py` handles each line on its own (`seen` per line) and `phone-fetch.py` looks up its own file's line; original-audio was the only step that needed the change. A file is done when each step has handled its line: quality-block marks it in `seen`, original-audio drops it from the wait list.
- A file that vanishes between the listing and its turn (Sonarr/Radarr replaced it, failed the 2026-11-30 run) is logged `skipped: file gone (replaced since listing)` and does not fail the run; any other error still does (2026-12-01).
- By hand: `scripts/original-audio.py --dry-run`, then for real through the unit (`sudo systemctl start original-audio.service`): a plain run lacks `CAP_FOWNER` and fails to restore the mtime of files owned by the app uids (the track edit itself is already written then). Tests: `python3 tests/test_original_audio.py`.

#### Language block

Owner 2026-11-16: an imported file's real audio must have German, English or one of the title's original languages (one is enough). None of them (a `MULTi` with only French + Italian for an English film, a mislabelled release) → blocked automatically right after the import.

| Part | What |
|---|---|
| Trigger | `scripts/original-audio-hook.sh` (Connect On Import/Upgrade, already registered) also writes `<id> <path> <file id> <download id> <isupgrade> <deleted paths> <recycle-bin paths>` to `/config/language-block.queue` (and, with the time, to `quality-block.imports`, "Quality check"); `systemd/language-block-import.path` → `scripts/language-block.py --queue` (buntu, media lock) |
| Tracks | `mkvmerge -J` on the library file (no ffprobe on the host; same track data); `und`/empty tags: the track name (`languages.tsv` patterns, language names), else unknown |
| Counts | German (`ger`, `deu`, `gsw`, `de-CH`: Swiss German too), English, the original language (Radarr/Sonarr `originalLanguage`; unknown → only German/English; anime: Japanese), TMDB's `original_language` and `spoken_languages` (e.g. Palestine 36: Arabic, Navalny: Russian, where Radarr says English); commentary tracks never |
| TMDB | asked only for a file that would be blocked: Seerr `GET /api/v1/movie/<tmdb>` or `/tv/<tmdb>` (Seerr proxies TMDB, key `Seerr/secrets/api-key`), cached per title 30 days in `~/.local/state/movie-downloads/language-block-tmdb.json`; Seerr not readable → unknown, not blocked |
| Never blocked | an unknown track language (the Manual page checks still show it), TMDB languages not readable, tag `override` (download anyway), the test film, films before 1930 (silent), a file without a grab (imported by hand) |
| Block | new title: file deleted via the API (arr recycle bin, 7 days); upgrade: the previous file and its subtitles back from `/data/.recyclebin` (only if it does not fail the rule too and its place is free), then the new file deleted and the title rescanned; nothing to put back → new file kept. Then `POST /history/failed/<grab id>` (blocklist, once per download) and `MoviesSearch` / `EpisodeSearch` |
| Shown | `~/.local/state/movie-downloads/language-block.json` (180 days) → Seerr Manual page, Done tab: "Blocked automatically: no German, English or original-language audio — searching again" (`../Seerr/README.md` "Manual interaction") |

```bash
scripts/language-block.py --library           # read-only: every file, from the arr's media info (no disk reads), lists block/unknown
scripts/language-block.py --queue --dry-run   # what the waiting imports would get, queue left in place
journalctl -u language-block-import -n 20     # what real imports got
sudo install -m 0644 systemd/language-block-import.{service,path} /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now language-block-import.path
```

- Tests: `python3 tests/test_language_block.py`, `tests/test_original_audio_hook.sh`.
- Library dry run 2026-11-16: with TMDB languages ok 1063, unknown 15 (no audio / `und` tags), block 0; before: block 2 (Palestine 36, Navalny).

#### Quality check

Owner 2026-11-18 (fastpi `reports/specs/2026-11-18-media-quality-check-design.md`, part 1): a broken download (2026-11-17: VisionQuest S01E08 by "cakes", timestamps jumped back from 280.9 s to 118.0 s, every player hung) never stays in the library.

| Part | What |
|---|---|
| Check | the `clamav-queue` worker, after the virus scan of each video (Antivirus README "Quality check") → `/var/lib/clamav-scan/textfile/quality-results.jsonl` |
| Trigger | `systemd/quality-block.path` (that file changed) and `quality-block.timer` (every 20 min while awake, for files Radarr/Sonarr have not picked up yet; 20, not 15: with `burnin-check.timer` its run keeps Radarr/Sonarr busy for about a minute (> 15 % CPU), and every 15 min that reset the idle watcher at 14 of its 15 idle minutes, so beefy never slept by day, 23 h awake on 2026-12-18) → `scripts/quality-block.py` (buntu, media lock) |
| Blocks | `broken` (timestamp jump back > 1 s, no video, no audio): still in the Radarr/Sonarr queue → `DELETE /queue/<id>?removeFromClient=true&blocklist=true&skipRedownload=false`, never imported, searched again; already imported → the language block's undo (`block_release` in `language-block.py`): new file deleted, or after an upgrade the previous file back from the recycle bin, release blocklisted, `MoviesSearch` / `EpisodeSearch` |
| Import data | `scripts/original-audio-hook.sh` also writes `<epoch> <language-block queue line>` to `/config/quality-block.imports` (file id, upgrade, deleted and recycle-bin paths); pruned after 14 days. No line → the file id from the app, no previous file put back (noted) |
| Notes only | a container read error; a duration off the TMDB/TVDB runtime (Radarr `runtime`, Sonarr per-episode `runtime`, summed for multi-episode files) by more than 10 % **and** more than 5 min (measured 2.5 % false hits: extended cuts, re-cut episodes) |
| Never blocked | the test film, a file without a download id (imported by hand), a download without a grab event; not found in either app for 24 h → recorded, nothing done |
| Shown | `~/.local/state/movie-downloads/quality-block.json` (180 days) → Seerr Manual page, Done tab: "Blocked automatically: the file is broken — searching again" or "Quality note" (`../Seerr/README.md` "Manual interaction") |
| Decide only | `QB_ACTION=log` (e.g. `sudo systemctl edit quality-block.service` → `Environment=QB_ACTION=log`): records what it would do, touches nothing |

```bash
scripts/quality-block.py --dry-run          # what the unread results would get, state left as it is
journalctl -u quality-block -n 20           # what real downloads got
sudo install -m 0644 systemd/quality-block.{service,path,timer} /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now quality-block.path quality-block.timer
```

- Tests: `python3 tests/test_quality_block.py`, `tests/test_original_audio_hook.sh`, `python3 tests/test_language_block.py` (shared block code).

#### Library check

Owner 2026-11-18 (fastpi `reports/specs/2026-11-18-media-quality-check-design.md`, part 4): every video already in the library gets the download quality check ("Quality check" above) once. **Report only**: nothing is replaced, blocked or deleted; the owner confirms on the Manual page, replacing comes later (night policy).

| Part | What |
|---|---|
| Files | every video on the two SSD branches (`/srv/.disks/ssd-hot{,2}/media`, read through `/srv/dlpool` at the apps' path `/data/media/...`); the HDD stays parked and is never read |
| Check | `Antivirus/hook/quality_check.py`: broken = timestamp jump back > 1 s, no video, no audio; note = container read error, duration off the Radarr/Sonarr runtime by more than 10 % and 5 min; error = ffprobe failed (retried on the next run) |
| How | `scripts/library-check.py run` via `systemd/library-check.service` (root for docker only, not enabled): ffprobe as Jellyfin's uid in a throw-away container `library-check` of the Jellyfin image, `nice 19`, `ionice -c 3`, no network, read-only, the library read-only; demux only, ~0.35 GB/s, 7.6 TB ≈ 6 h of reading |
| Pauses | before each file: while anyone plays in Jellyfin (`/Sessions`, a paused player too; sessions unreadable = pause) and 03:50-04:50 (night window); checks again every 60 s |
| Resume | a file already checked is skipped unless its size or mtime changed; files gone from the library leave the list. Stopped or beefy asleep: start it again |
| Awake | no keep-awake marker: the reads keep the idle watcher busy (data-disk probe), playback keeps beefy up during a pause; if beefy sleeps anyway, the next start goes on where it stopped |
| Result | `~/.local/state/movie-downloads/library-check.json` (`run`: state, total, checked; `files`: per path verdict, reasons, notes, title) → Seerr Manual page, tab **Library check** (admins; `../Seerr/README.md` "Manual interaction") |

```bash
sudo install -m 0644 systemd/library-check.service /etc/systemd/system/ && sudo systemctl daemon-reload
sudo systemctl start library-check            # start or resume
scripts/library-check.py status               # progress, time left, every file that is not ok
journalctl -u library-check -f                # watch (one line per broken file or note)
sudo systemctl stop library-check             # stop; start again to resume
sudo scripts/library-check.py run --limit 2   # by hand: two files, then stop
```

- Tests: `python3 tests/test_library_check.py` (fakes); real samples from ffmpeg's test pattern in the Jellyfin image (good, segments out of order, no audio, truncated tail): `sudo LC_REAL=1 python3 tests/test_library_check.py Real`.

#### Playback check

Owner 2026-11-18 (fastpi `reports/specs/2026-11-18-media-quality-check-design.md`, part 3): a safety net from playback. Nobody has to report a file that will not play.

| Part | What |
|---|---|
| Detector | Jellyfin's activity log (`/System/ActivityLog/Entries`, `VideoPlayback` / `VideoPlaybackStopped`): the same item started 3 times or more within 15 min, each stopped within 60 s; any client (Moonfin on the TV included), any user. A start is paired with the next stop of the same item, user and client; a start without a stop does not count. One burst = one hit. Measured on the real log 2026-10-14..11-21: 6 hits, 5 of them 2026-10-19..11-17 (1 real, the VisionQuest E08 file, 4 healthy) |
| Check | the file check only (`Antivirus/hook/quality_check.py`, same as "Library check": ffprobe as Jellyfin's uid in the throw-away container `playback-check`, `nice 19`, idle I/O). A file the library check already verified (same size and mtime) is not read again; the same unchanged file is not checked twice within 24 h |
| Healthy | never replaced. A Manual page note (Done tab, type Quality note): "file OK, probably the client", with the number of starts and the clients |
| Broken | timestamp jump back > 1 s, no video, no audio: the quality block's path (`quality-block.py` `imported()`): file removed or the previous one put back from the recycle bin, release blocklisted once, searched again. Held under the shared media lock; busy for 5 min = acts on the next run without reading the file again. The test film, hand imports and files without an import record are never blocked: they stay and show on the Manual page ("please check it") |
| Runs | `systemd/playback-check.timer`: 5 min after boot, then every 5 min while beefy is awake (no `Persistent`, never wakes beefy); `playback-check.service` (root for docker only, `nice 19`, idle I/O). One request to Jellyfin per run, at the container's bridge IP (never localhost: the idle watcher would count it, like `playback-watch`); the disks are touched only on a hit (the file the household just played). Nothing runs 03:50-04:50 |
| First run | looks back 40 min only: no history is checked on install. `replay` shows what the detector finds in the old log |
| Log | `~/.local/state/movie-downloads/playback-check.json` (`entries` shown on the Manual page, `queue`, `seenHits`, `checked`); entries 180 days |
| Modes | `PC_ACTION=log` in the unit (`Environment=`): decides and records, changes nothing |

```bash
sudo install -m 0644 systemd/playback-check.service systemd/playback-check.timer /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now playback-check.timer
scripts/playback-check.py replay --since all  # read only: the hits in the whole activity log, nothing checked
scripts/playback-check.py status              # last run, queue, last entries
journalctl -u playback-check -n 50            # hits, checks, blocks
sudo systemctl disable --now playback-check.timer   # off
```

- Tests: `python3 tests/test_playback_check.py` (detector, pairing, the whole run against fakes: healthy, broken, upgrade put-back, lock busy, night window).

#### Burnt-in check

Owner 2026-11-30 (`docs/specs/burnin-check.md`): Westworld S01 (CSWEB: Bilibili logo + burnt-in Chinese subtitles) stayed in the library after the CSWEB reject, because no check saw burnt-in content and a new reject never searched existing files again. Names rarely say it (name + mediainfo pass 2026-11-29, 1286 files: no name hit; Annie Hall had burnt-in Dutch subtitles): the frames are the detector.

| Part | What |
|---|---|
| Frames | `scripts/burnin-check.py`: 40 keyframes from 4 % to 96 % of the duration, grey 480×270, from the Jellyfin image's ffmpeg in a throw-away container (Jellyfin's uid, no network, no capabilities, `/srv/dlpool` and `/srv/video` read-only, `nice 19`, idle I/O); ~10-15 s per file |
| Logo | a corner (30 % × 25 %) with ≥ 60 edge pixels that stay in place in ≥ 60 % of the non-black frames; straight lines (letterbox, pillarbox, frame edges) are dropped first |
| Subtitles | a bright outlined text line (≥ 60 short strokes in 6 rows), centred (± 10 %), in the lower 40 %, at one height (± 16 rows) in ≥ 6 of 40 frames; a frame with as much text higher up (intertitle card, credits) does not count |
| New downloads | `systemd/burnin-check.path` on the clamav-queue result file (like the quality block) + `burnin-check.timer` every 20 min (not 15, see the quality check trigger) → `burnin-check.py run` (root for docker). The first run only marks earlier results as seen |
| Hit, still queued | removed with blocklist, searched again (never imported) |
| Hit, imported | **file kept**; its quality set to `Unknown` in Radarr/Sonarr, the grab marked failed (blocklist), searched again. Why Unknown: the apps rank quality before score, so a burnt-in 2160p is never upgraded by a clean 1080p on its own; at Unknown any allowed release is an upgrade and the normal import replaces the file (old one → recycle bin). No other release: it stays, cutoff-unmet, RSS and the night search keep looking |
| Limits | at most 3 burnt-in releases per title in 30 days, then kept; the test film, hand imports and phone downloads are never acted on; the 2160p upscale versions and sample clips (file name `sample` or ending in `-sample`/`.sample`/` sample`, or directly in a `Sample`/`Samples` folder; a title like *The Sample Man* is checked; Psycho-Pass S01E02 2026-12-17: a 1-minute sample hit, the clean release was blocklisted) are skipped |
| Told | no new grab within 24 h → one short Telegram "no clean release found, file kept" (`oob-alert.sh`, held 22:00-07:00); the rest only in the log and `status` |
| New reject | `scripts/reject-replace.py` (`systemd/reject-replace.timer` 04:23, after the 04:15 Recyclarr sync, buntu): a new own reject format (`Bad Group: …`, `Hardcoded subs`) sets every library file it matches to `Unknown` and searches it (≤ 20 titles a night); nothing blocklisted or deleted; state `~/.local/state/movie-downloads/reject-replace.json` |
| Library | `burnin-check.py library run` (`systemd/burnin-library.service`, not enabled): **report only**, SSDs first, the HDD last in one go, pauses during playback and 03:50-04:50, resumable; `~/.local/state/movie-downloads/burnin-library.json` |
| Digest | a library file that is a hit for the first time (new file, or clean before) writes `burnin-events/*.json` (state dir, `BC_EVENTS`; kind `burnin_hit`, title `Film A subtitles` / `Series S01E02 logo`) → [Queue watchdog](#queue-watchdog) → fastpi 19:00 digest line `Burnt-in: N new (…)` + `scripts/burnin-check.py library status`; a hit already known is not told again, zero new = no line. Download-path hits are not in the digest |
| Mark by hand | `scripts/burnin-check.py mark <title\|file> [--dry-run]` (buntu, no root): one library film `Title (Year)`, episode `Show S01E02` or file (path in the app or on the host, or the file name): quality `Unknown` (same `set_unknown`), the import's grab blocklisted, searched again, file kept; entry `marked by hand` in `burnin-check.json` (24 h follow-up as for a download hit). No match, several matches (listed) or the test film: refused, nothing changed. Marked 2026-12-01: Nouvelle Vague (2025), The Magicians S05E12 |
| Decide only | `BC_ACTION=log` (`sudo systemctl edit burnin-check.service` → `Environment=BC_ACTION=log`): records, changes nothing |

Measured 2026-11-30 (40 frames each): hits Annie Hall 2160p .m2ts (subtitles in 31/40 frames), Westworld S01E01/E02/E05 CSWEB (logo 393-396 px, subtitles 18-20 frames), Rick and Morty S08E07 FWB (German TV capture: `[adult swim]` and Comedy Central logos, 183 px); clean: Nosferatu (intertitles: 0 subtitle frames), Buddy, Black Clover S02E08, Annie Hall 1080p and 75 random library files (clean max: 0 logo px, 2 subtitle frames). Known limits: subtitles drawn dark on light, or only in a few scenes (forced foreign-language parts) are not seen; a logo that fades in and out is seen only when it is there in 60 % of the frames.

```bash
sudo scripts/burnin-check.py check "<file>"       # one file, report only (exit 1 = hit)
scripts/burnin-check.py status                    # download hits and their state
sudo scripts/burnin-check.py run --dry-run        # what the unread results would get, nothing changed
scripts/burnin-check.py mark "Nouvelle Vague (2025)" --dry-run   # one library title/episode ("Show S01E02") or file: what would be marked; without --dry-run it does it
scripts/burnin-check.py library status            # library run: progress, every hit
sudo systemctl start burnin-library               # start or resume the library run; stop: sudo systemctl stop burnin-library
scripts/reject-replace.py --list                  # library files matching an own reject now
sudo install -m 0644 systemd/burnin-check.{service,path,timer} systemd/burnin-library.service /etc/systemd/system/ && sudo install -m 0644 systemd/reject-replace.{service,timer} /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now burnin-check.path burnin-check.timer reject-replace.timer
```

- Tests: `python3 tests/test_burnin_check.py` (detector on synthetic frames, download path and follow-up against a fake app, library run, `mark`), `python3 tests/test_reject_replace.py`; real files: `sudo BC_REAL=1 BC_REAL_HITS=<a:b> BC_REAL_CLEAN=<c:d> python3 tests/test_burnin_check.py Real`.

#### Phone versions

Owner 2026-11-19 (fastpi `reports/specs/2026-11-19-phone-versions-design.md`): a phone download of a 4K title in a smaller quality (since 2026-11-22; Original = the full file) gets a smaller second download, kept on the HDD as a second Jellyfin version of the same item. Owner 2026-11-20/21: when no release fits or 3 fitting ones failed, beefy converts the server copy itself (fallback only).

| Step | What |
|---|---|
| Ask | a phone app downloads a 4K film or episode in a smaller quality than Original (owner 2026-11-22; Original = the full file): fastpi Traefik router `jellyfin-converted-download-block` → `jellyfin-popular` (Jellyfin README "Phone versions") → one JSON in `/srv/appdata/phone-versions/requests/` + pop-up "being prepared", answer 503. By hand: `scripts/phone-fetch.py request --movie <radarr id>` / `--episode <sonarr episode id>` / `--item <jellyfin id>` |
| Pick | `scripts/phone-version.py` (below) on Radarr/Sonarr's release search, **usenet only** (beefy never seeds) |
| Retry | a failed download, no video, a failed or missing quality check: the job is removed and the next fitting release (not tried before) is grabbed at once, at most 3 per title (`tried`, `failures` in the state) |
| Convert | none fits or 3 failed: job `/srv/dlpool/usenet/complete/phone/convert/<key>/job.json` → `systemd/phone-convert.path` → `phone-convert.service` (root for docker, beefy held awake while it runs) → `phone-fetch.py convert`: oldest job first, one at a time, a throw-away container of the Jellyfin image (`--network none`, Jellyfin's uid, no capabilities, library read-only, `/dev/dri`): Quick Sync HEVC low-power slow 5 Mbit/s (max 7.5), 1920 wide 10-bit, HDR10 kept (Dolby Vision dropped), lossy audio (EAC3/AC3/AAC) copied, a language without one gets its best track as EAC3 5.1 640 kbit/s, subtitles and fonts copied, chapters kept. Check: one video, ≥ 1 audio, duration within 1 %. Dolby Vision without HDR10 layer (profile 5): not converted (`nothing`). Result → `result.json` + `convert/.done` → `phone-fetch.path` places it like a download |
| Fetch | SABnzbd category `phone` (folder `/data/usenet/complete/phone`, priority High), at once, day or night; the usual completion hook: integrity, virus scan, quality check (Antivirus README "Quality check"); `quality-block.py` leaves these paths alone |
| Place | `scripts/phone-fetch.py run` (`systemd/phone-fetch.path`: a request file or a new quality result; `phone-fetch.timer` every 2 min while awake; buntu, media lock): the checked video copied onto the HDD branch `/srv/.disks/hdd-cold/media/…/<title folder>/` as `<folder> - Phone 1080p.mkv` (films) or `<episode file name up to SxxEyy> - Phone 1080p.mkv` (episodes, season folder), dirs 2775, file 0664 group media; the download job and its SABnzbd history entry removed; Jellyfin told (`/Library/Media/Updated`) |
| Ready | Jellyfin lists it as a version ("Phone 1080p"; the 2160p server copy stays the default, Jellyfin sorts versions by resolution) → state `ready` with the version's item id → pop-up "✅ Phone version ready" to every device that asked; its next smaller-quality Download gets the phone version |
| States | `searching`, `downloading` (%), `checking`, `placing`, `ready`, `queued` (waits for the converter), `converting` (%), `nothing` (Dolby Vision profile 5 or no server copy; asked again after 24 h), `not-needed` (server copy not 4K), `failed` (the conversion failed; asked again after 24 h) · `~/.local/state/movie-downloads/phone-fetch.json`, per Jellyfin item for the popular service and the Jellyfin phone lists in `/srv/appdata/phone-versions/state.json` (state, %, phone item, request time, who asked: `requestedBy` user + time) |
| Retention | the phone version belongs to its title ([Storage retention](#storage-retention), 2026-11-21): a play of either version counts and resets the clock; when retention deletes the title, its phone versions go into the same 7-day [Recycle bin](#recycle-bin) right after the arr files. The mover/promoter may move it with its title; deleting the title in Radarr/Sonarr moves the whole folder to the bin, phone version included |
| Arr side | Radarr/Sonarr see the extra file on a disk scan and reject it as "not an upgrade" (lower quality) while the server copy exists; if the server copy is gone they could take it over (Jellyfin/Radarr source research 2026-11-20). `phone-fetch.py run` checks every ready phone version hourly and notes it in `status` (and the journal) when an app tracks the phone file |

```bash
scripts/phone-fetch.py status                       # every request and its state
scripts/phone-fetch.py request --episode 130        # by hand (one release search, then a download)
scripts/phone-fetch.py forget --item <jellyfin id>  # drop the title's record (any state) from the list; a placed "- Phone 1080p" file stays, a later request searches afresh
journalctl -u phone-fetch -n 20
sudo install -m 0644 systemd/phone-fetch.{service,path,timer} systemd/phone-convert.{service,path} /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now phone-fetch.path phone-fetch.timer phone-convert.path
sudo install -d -o buntu -g media -m 2775 /srv/dlpool/usenet/complete/phone/convert
journalctl -u phone-convert -n 20                   # conversions
```

- Shared folder: `sudo install -d -o buntu -g 65128 -m 2775 /srv/appdata/phone-versions /srv/appdata/phone-versions/requests` (65128 = jellyfin-popular). SABnzbd category: `mode=set_config&section=categories&keyword=phone&dir=phone&priority=1&script=Default`.
- First real run 2026-11-20 03:12–03:20: Money Heist S02E01 (server copy 6.3 GB 4K DV) → `La.Casa.De.Papel.S02E01.1080p.NF.WEB-DL.DDP5.1.HDR.HEVC` 2.3 GB, downloaded, checked ok, placed, Jellyfin version "Phone 1080p", direct download of that version 206 ok.
- Tests: `python3 tests/test_phone_fetch.py`, `python3 tests/test_phone_version.py`.

#### Phone version release picker

| Option (strict order, owner 2026-11-20 15:00) | Rule |
|---|---|
| 1 | `WEBDL-1080p` with HDR (an HDR or DV-with-HDR10 format; `DV (w/o HDR fallback)` is a bad tag) |
| 2 | 1080p HDR encode: a TRaSH tier format (`… Tier 0x`), `10bit` + x265/HEVC, ≥ 15 MB per minute of runtime, `Bluray-1080p` or `WEBDL-1080p` |
| 3 | none fits: own conversion of the server copy (Phone versions, Convert) |
| 4 | the server copy, when it is not 4K |
| Never | 1080p without HDR, any 4K release (dropped 2026-11-20) |
| Every option | 1080p with HDR, not tried before for this title, smaller than the server copy (a 1080p WEB-DL can be bigger than a 4K encode: Rings of Power S01E01 12.3 GB vs 9.6 GB, 2026-11-20), no remux, no audio-description release, no hardcoded subtitles (`HC`, `KORSUB`, `hardsub` in the name; normal grabs: own format `Hardcoded subs`, [Burnt-in check](#burnt-in-check)), none of the title profile's negative formats (LQ, Upscaled, AV1, bad groups, …; the ones the order decides itself excluded), German, English or the original language present, not another title (the arr's "Unknown Movie" rejection). Inside an option: highest custom-format score, then the smaller file |

```bash
scripts/phone-version.py --movie <radarr id>       # one release search (indexer bar counts it), prints the pick and why the others failed; grabs nothing
scripts/phone-version.py --episode <sonarr episode id>
```

- Candidates: Radarr/Sonarr's own `GET /release` (their parsed quality, formats, languages); the picker never uses the arr's own rejections except a wrong title, since "existing file is better" is beside the point for a second version.
- Real runs 2026-11-20 (old order): Bad Apples (2026, 11.8 GB 4K) → 1080p AMZN WEB-DL without HDR 8.0 GB (no longer taken); Money Heist S02E01 (6.3 GB 4K) → option 1, 1080p NF WEB-DL HDR 2.5 GB.
- Open for the fetch step: season packs show up as candidates for one episode (a pack grab for one phone episode needs a rule), indexer budget per request.
- Tests: `python3 tests/test_phone_version.py`.
- Library 2026-11-16 (`--library`): 1082 files, 2 would be blocked (only Arabic / only Russian audio where Radarr says English: *Palestine 36*, *Navalny*; left alone, only new imports act), 15 unknown (no or untagged audio in the arr's media info).

#### Own conversions

Owner 2026-11-19 / 2026-11-22: a download phones and TVs cannot play directly gets its own compatible version next to it. An exception to "no own conversion", only for these formats. Both proven settings live here.

| Setting | 2160p upscale (`scripts/upscale.py`) | Phone version (`scripts/phone-fetch.py convert`) |
|---|---|---|
| For | MPEG-2, VC-1, XviD/DivX (`mpeg4`, `msmpeg4v1-3`), WMV (`wmv1-3`), any interlaced video (`field_order` tt/bb/tb/bt) | a 4K title asked for in a smaller quality, no fitting release ("Phone versions") |
| Proven on | The Ring Thing (DVD, 2026-11-19, owner picked "C · EWA Lanczos Sharp" of 5 test clips) | owner 2026-11-20 15:00 and 2026-11-21 |
| Scale | `hwupload,libplacebo=w=3840:h=2160:upscaler=ewa_lanczossharp:format=yuv420p,hwdownload,format=yuv420p,setsar=1` (Vulkan, `-init_hw_device vulkan`); other shapes keep their display aspect inside 3840×2160 (4:3 → 2880×2160) | `scale_vaapi=w=1920:h=-2:format=p010` (10-bit) |
| Video | `libx264 -preset medium -profile:v high -level 5.1 -pix_fmt yuv420p -crf 16`; `setfield=prog` marks the frames progressive (else Jellyfin calls the upscale interlaced) | Quick Sync `hevc_qsv -low_power 1 -preset slow -b:v 5M -maxrate 7500k -bufsize 15M`, HDR10 kept, Dolby Vision dropped (profile 5: not converted) |
| Audio | every track copied, plus AAC stereo 192 kbit/s of the original-language track (`… (Original)`, else the default one) as the only default track | lossy tracks (EAC3/AC3/AAC) copied; a language without one gets its best track as EAC3 5.1 640 kbit/s |
| Subtitles | copied, bitmap ones too (never burnt in); Bazarr's text subtitles of the original are copied onto the version's name on every run, Bazarr asked for missing ones after placing | copied, fonts too |
| Name | `<folder> - 2160p upscale.mkv` (episodes `<name up to SxxEyy> - 2160p upscale.mkv`) next to the original | `<folder> - Phone 1080p.mkv` on the HDD branch |
| Cost | ≈ 4.4 MB disk space per second of film (The Ring Thing: 20.1 GB for 77 min), ≈ 3 × the film's length on beefy (3 h 50 min) | — |

| Part | What |
|---|---|
| Detect | `systemd/upscale-detect.path` watches the import logs `/srv/appdata/{radarr,sonarr}/quality-block.imports` (written by `scripts/original-audio-hook.sh`) → `upscale-detect.service` (root for docker) → `upscale.py detect`: each new import probed with the Jellyfin image's ffprobe (codec, field order; Jellyfin's uid, no network, library read-only; container `upscale-probe-<pid>-<n>`, `--memory 64m --memory-swap 128m --cpus 2`, measured 31 MiB RAM). A file that already has its version is registered as done |
| Queue | `/var/lib/upscale/state.json` (`titles`: state `queued`, `converting`, `done`, `failed`, `gone`, reason, note; `pending` = waiting titles) |
| Night run | `systemd/upscale.timer` 22:10 (`Server/9-Night-Schedule.md`) → `upscale.service` (root for docker; holds beefy awake only when nobody holds it, releases only its own marker): oldest first, one at a time, only when it starts 22:00-06:00 and ends before 06:00 (3 × length), skipped (stays queued) when the file's disk would cross its floor (SSD 80 %, HDD 90 %, with the estimated size). Throw-away container `upscale-convert` of the Jellyfin image (Jellyfin's uid, `/dev/dri`, no network, no capabilities, the title folder read-only, `--memory 7g --memory-swap 14g --cpus 10`: a DVD source upscaled to 2160p measured 3.2 GiB RAM and 7.5 cores, 2026-12-17), work file in `<branch>/upscale-work/` on the original's disk |
| Check | one 2160p H.264 video, every audio track + AAC, duration within 1 %; else `failed`, the work file removed, nothing in the library |
| Place | under the media lock, renamed into the title folder on the same disk, owner like the original, 0664; Jellyfin told (`/Library/Media/Updated`); lists it as version "2160p upscale" (sorted first: higher resolution) |
| Retention | the version belongs to its title: `retention.py` moves it to the recycle bin with the title's files, like a phone version |

```bash
scripts/upscale.py status                         # every title, state, note; waiting count
sudo scripts/upscale.py add "<library file>"      # queue one by hand (or register its existing version); a failed one again
sudo systemctl start upscale.service              # run now (converts only 22:00-06:00)
journalctl -u upscale-detect -n 5; journalctl -u upscale -n 20
sudo install -m 0644 systemd/upscale-detect.{path,service} systemd/upscale.{service,timer} /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now upscale-detect.path upscale.timer
```

- Tests: `python3 tests/test_upscale.py` (detection matrix, command, sizes, night, disk floor, the run against fakes). Real runner test by day on a scratch folder: `sudo env UP_POOL=<scratch under /srv/video> UP_STATE=<scratch>/state.json UP_NOW=2026-11-22T22:10:00 scripts/upscale.py add|run` (30 s MPEG-2 clip of Nosferatu: 72 s, 2026-11-22).
- Wake: beefy is woken at 22:05 only for night downloads (fastpi `Beefy-Waker` reads `pending` of `night-downloads.json`); a queued upscale waits for a night beefy is awake at 22:10.
- The Ring Thing: made by hand 2026-11-19 (same video settings, no AAC stereo track, file flagged interlaced), registered as done 2026-11-22.

### Swiss German

`audio-swiss-german` = Swiss German audio is mandatory and outranks quality: a Swiss German DVD is taken over a High German 4K; no Swiss German release = nothing is grabbed.

| Part | What |
|---|---|
| Release profile `audio-swiss-german: …` | hard filter on the raw release name (spellings below; regex in `languages.tsv`) |
| Profile **Swiss German (Mundart) only - any quality** (Radarr and Sonarr) | language **Any** (Radarr; Sonarr profiles have no language: `German` and `Language: Not Original` are 0 there, so a Swiss German dub of a foreign film or series passes), all qualities Unknown, SDTV … Bluray-2160p in **one group** (a Swiss German release replaces any non-Swiss file, also a better one), cutoff Swiss German + 2160p |
| Scores in that profile | `Audio: Swiss German` 1000000 · `Resolution: 2160p/1080p/720p/SD/DVD` 200000/150000/100000/50000/50000 · `German`, `Language: Not Original` 0 · LQ/BR-DISK/upscaled/DV w/o HDR … −2000000 · x265 HD and SDR 4K −50000 (one resolution step, taken instead of rejected: Swiss German releases are rare) · the rest as in the default profile |
| Hook (on add, and on tags added later) | tag present → move to the profile, whatever was picked; added on the profile without the tag → tag added; profile language back to Any; tag removed later → back to the default profile ([Tag changes](#tag-changes)) |
| `request-tags.sh` (timer) | Seerr tags on titles already in Radarr/Sonarr; also puts the Radarr profile language back to Any (Recyclarr resets it to Original whenever it updates that profile) |
| File name | `Audio: Swiss German` is renamed into the file name (`{Custom Formats}`), so Jellyfin shows it |

Matched spellings (case-insensitive; one regex in `languages.tsv`, the same in the release profile and `Audio: Swiss German`; `tests/test_audio_terms.py` has 55 positive and 19 negative names):

| Kind | Matches |
|---|---|
| `Swiss` + `German`/`Ger` | `Swiss German`, `Swiss.German`, `Swiss-German`, `Swiss_German`, `Swissgerman`, `SwissGer`, `SWISS.GER` |
| `Schweizer`/`Schwyzer`/`Schwizer`/`Schwiizer`/`Shwizer`/`Swizer` + `deutsch`/`dütsch`/`tütsch` | separator space `.` `_` `-` or none: `Schweizerdeutsch`, `Schwyzerdütsch`, `Schwiizertüütsch`, `Schwiizer.Dütsch`, `Schwyzer-Duetsch`, `Schwizertütsch` |
| ü written as | `ü`, `ue`, `u`, `y`, doubled (`düütsch`), broken encodings `Ã¼` / `Ã` + any char, `?`, `�`, `&uuml;`, `%C3%BC`, or missing (`Schwyzerdtsch`: Radarr drops `?` before custom-format matching) |
| Alone | `Schwizer`, `Schwiizer`, `Shwizer`, `Swizer` (dialect spellings), `Mundart`, `gsw`, `de-CH` / `de_CH` / `deCH` |
| Not matched | `Swiss` alone (*Swiss Army Man*, *The Swiss Family Robinson*, `Swiss.Cheese`, `Swiss.Miss`), `Swiss.Germany`, `Schweiz`, `CH`, `German`, `Schwyzer` / `Schweizer` alone (place name, surname, *Die Schweizermacher*), `Schweizer.Deutschland`, `Mund Art`, `de.CH` |

- `Mundart` also matches other German dialects (rare in release names; accepted).
- Nothing found shows: Seerr keeps the request at *Requested/Processing* (not Available); Radarr/Sonarr → Wanted → Missing (or Cutoff Unmet when a non-Swiss file exists); Interactive Search lists "Does not contain one of the required terms". `scripts/swiss-german-check.py` prints "Waiting for a Swiss German release: …"; after 7 days a Telegram: [Swiss German not found alert](#swiss-german-not-found-alert).
- The weekly cutoff search keeps looking for titles with a non-Swiss file (cutoff unmet).
- Swiss German only in the description, not the name: [Description scout](#description-scout).
- `Audio: Swiss German` only ranks, it is not the filter: Radarr matches custom formats against the name minus the parsed film title, so in `Achtung.fertig.WK.Swissgerman.2013` the word counts as title and the format misses (the release profile still passes it; it then ranks by resolution like a non-Swiss file and may not replace an existing non-Swiss file).
- Sonarr: the same profile, release profile, hook and scores since 2026-10-23 (before: release profile only, a Swiss German dub of a foreign series was rejected by `Language: Not Original`).

```bash
./scripts/swiss-german-check.py      # Radarr and Sonarr (or: … sonarr): profile, scores, release profile, hook, timer, tagged titles, ranking; read-only
```

Verified 2026-10-23 (Interactive Search, `GET /api/v3/release?movieId=`, never grabs):

| Title (original) | Approved | Rejected (best non-Swiss) |
|---|---|---|
| *The Ring Thing* (German) | none: all 5 releases from the configured indexers are High German / Polish (re-checked with the tolerant pattern; a `Schwyzerd…` release is not on any of them) | `…German.2004.AC3.DVDRiP.x264-IND` (the file on disk), `…German.DL.COMPLETE.PAL.DVD9` — "Does not contain one of the required terms" |
| *The Divine Order* (German) | `…2017.Swissgerman.1080p.BluRay.x264-ETM` 1170000 › `…Swissgerman.German.720p.BluRay` 1120000 › `…Swissgerman.2017.AC3.BDRiP` 70750 | `The.Divine.Order.2017.GERMAN.1080p.BluRay`, German DL remuxes |
| *Babe* (English: Swiss German dub) | `…1995.German.Schwyzerduetsch.Oesterreichisch.DVDRip.x264` 1050000 | `Babe.1995.UHD.BluRay.2160p.DDP.5.1.DV.HDR.x265` 203950 — only for the missing Swiss German |

Hook live: both test films added on the default profile with the tag → `movie 15: profile 7 -> 13 (audio-swiss-german)`; removed again afterwards (no files).

Sonarr, verified 2026-10-23 (series added unmonitored with the tag, no search; `GET /api/v3/release?seriesId=&seasonNumber=`, never grabs; removed afterwards):

| Series | Hook | Approved | Rejected |
|---|---|---|---|
| *Tschugger* (2021, Swiss German original) | `series 8: profile 7 -> 13 (audio-swiss-german)` | none on the name: all 129 releases are High German / English names | `Tschugger.2021.S01.German.DL.EAC3.1080p.NF.WEB.H264-ZeroTwo`, `…S01.1080p.NF.WEB-DL…-playWEB` — "Does not contain one of the required terms" |
| *The Bachelor (CH)* (2012) | `series 9: profile 7 -> 13` | `Der.Bachelor.CH.S08E01.SWISSGERMAN.720p.WEB.x264-BTGTV` 1120000 (Swiss German + German DL + 720p) | the EZTV/1337x copies of the same names: "Unknown Series" (no alias `Der Bachelor CH` in Sonarr, they carry no TVDB id) |

`scripts/swiss-german-check.py`: all checks passed for both apps.

### Description scout

`audio-<language>` matches only the release **name**. `scripts/description-scout.py` (timer daily 04:14, in beefy's maintenance window; a request's search is done by `request-tags`) also reads the **description** of torrent releases, for Radarr and Sonarr: *The Ring Thing* TPB `The Ring Thing (2004) [XVID]` says `Language: Schwyzerdütsch` only in its description.

| Step | What |
|---|---|
| Titles | Radarr movies: monitored, no file; Sonarr series: monitored, with missing monitored episodes (`/wanted/missing`); both with a scouted `audio-` tag (`DS_LANGUAGES`, default `gsw`) |
| Search | Prowlarr `/api/v1/search`, torrent indexers only. Movies: `type=movie`, category 2000, `<title> <year>`, also the original title; by IMDb id only on indexers that support it (none today). Series: `type=search`, category 5000, the title without a `(CH)`-style suffix and its alternate titles (max 3); by TVDB id only on indexers that support it |
| Same title? | imdb id equal when the indexer or the description names one. Movies: Radarr `/parse` maps the name to that movie, parsed year = year or secondary year. Series: Sonarr `/parse` maps the name to that series (by name: a name without a Sonarr alias, e.g. `Der Bachelor CH` for *The Bachelor (CH)*, is skipped), a year in the name = the series' year, and at least one of its episodes (episode or season pack) is missing. Otherwise skipped, never fetched |
| Description | TPB and Knaben→TPB: `apibay.org/t.php?id=` field `descr`; 1337x: the page's description block only. Both through FlareSolverr (VPN namespace). Others: skipped |
| Match | the same `languages.tsv` regex, after decoding HTML entities and broken umlauts; a match after `Subtitles`/`Untertitel` on the same line does not count |
| Push | seeders ≥ 1 → `POST /api/v3/release/push` to Radarr (tmdb/imdb id) or Sonarr (tvdb id) with the magnet, name + `.<Language>.DESC` (`The Ring Thing (2004) [XVID].Swissgerman.DESC`; the release profile and `Audio: Swiss German` accept it, `.DESC` marks it). The app decides (profile, quality, wrong-film guard, which episodes) |
| Limits | 2 pushes and 15 description fetches per run, both apps together (`DS_MAX_PUSH`, `DS_MAX_FETCH`); each release pushed once; a failing fetch or push is retried 3 times, then dropped; a Prowlarr API error skips the run, a Radarr or Sonarr one skips that app; seeders 0 = not pushed, checked again next run (description not fetched again). `DS_APPS=radarr` scouts one app only |
| Language codes | in the same results, without a description fetch: a name whose codes give more languages than `/parse` → pushed with them spelled out + `.ABBR`, seeders ≥ 1, magnet only ([Language codes in the name](#language-codes-in-the-name)); counts against `DS_MAX_PUSH` |
| Not covered | usenet (no descriptions in NZB results; MULTi releases: [NFO scout](#nfo-scout)); series names Sonarr cannot map by name |

| File | |
|---|---|
| `~/.local/state/movie-downloads/description-scout.log` | every decision, timestamped (also `journalctl -u description-scout`) |
| `~/.local/state/movie-downloads/description-scout.json` | per release (btih): `match`/`no`/`failed`, pushed, approved; `abbr\|<btih>`: language-code candidates (`skip` with why, pushed). Delete an entry to re-check it |

```bash
cd ~/Projects/Docker/Movie-Downloads/systemd
sudo install -m 0644 description-scout.service description-scout.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now description-scout.timer
# dry run, one movie (never pushes, state unchanged); FlareSolverr has no published port, the unit resolves gluetun's IP as root first
sudo ../scripts/description-scout.py --resolve-flaresolverr /tmp/fs && DS_FLARESOLVERR=$(cat /tmp/fs) ../scripts/description-scout.py --dry-run --tmdb 10248
DS_FLARESOLVERR=$(cat /tmp/fs) ../scripts/description-scout.py --dry-run --tvdb 412881   # one series; with --dry-run an id also takes an unmonitored title
python3 ../tests/test_description_scout.py
```

- Another language: its `audio-` regex in `languages.tsv` must match the language name without spaces (`French`), then `Environment=DS_LANGUAGES=gsw,fr` in the service. Common words (`French`, `German`) appear in many descriptions as subtitle or menu lists: only add rare ones.
- Verified 2026-10-23 (series, dry run): *Tschugger* (unmonitored, tagged) → 10 torrent results; `Tschugger - S01 (Eng subs)` (TPB) and `Tschugger   season 1 (Eng subs)` (1337x) say Swiss German in the description → would push `….Swissgerman.DESC` to Sonarr with tvdb id 412881 (30 and 6 seeders); the `SUBBED XviD-AFG` episodes and `S01-S02.1080p.WEB-DL.PlaySuisse` do not. *The Bachelor (CH)*: 369 results, none mapped by name, nothing fetched.
- Verified 2026-10-23: *The Ring Thing* → TPB 3872789 description matches, seeders 0, not pushed. Payload checked with a push Radarr had to reject (original name, seeders 0): mapped to the movie, indexer `The Pirate Bay (Prowlarr)`, rejected for missing term, seeders < 1 and `Unknown is not wanted in profile`: an `[XVID]` name without source parses as quality Unknown, which the Swiss German profile does not allow.

### NFO scout

Radarr/Sonarr read languages only from the release name, so `MULTi` = the original only ([Release scoring](#release-scoring)). `scripts/nfo-scout.py` (timer daily 04:16, in beefy's maintenance window) reads the audio languages of MULTi-only usenet releases from the indexer and pushes them with the languages in the name. Not the per-indexer "Multi Languages" setting (owner).

| Step | What |
|---|---|
| Titles | Radarr: monitored movies missing or below the cutoff (`/wanted/missing`, `/wanted/cutoff`); Sonarr: monitored series with such episodes; `audio-swiss-german` titles skipped ([Description scout](#description-scout)) |
| Search | Prowlarr `/api/v1/search`, only the usenet indexers below; by IMDb id (movies) / TVDB id (series) where supported, else title (+ year). Treasure Maps max 100 searches/day (`NS_TM_MAX_SEARCH_DAY`), and below 70 % of its window if the bar sets a search limit |
| Candidate | name has `MULTi` / `Multi-Audio`, `/parse` gives fewer than 2 languages, same title (the description scout's guards: `/parse` maps it, year); best quality first |
| Source | NzbPlanet, Treasure Maps: `t=getnfo` (NFO text in the RSS item); NZBgeek: `t=details` `language` attributes (no getnfo: it answers with its newest releases). Direct to the indexer (Prowlarr's proxy: "No such function (getnfo)"), base URL + key from Prowlarr's DB, never logged; own user agent (Treasure Maps rejects a bare `Prowlarr`) |
| Parse | audio only: values of `Audio` / `Language` / `Sprache` / `Ton` / `Idioma` / … keys and their indented continuation lines, MediaInfo `Audio #n` blocks. Dropped: `Subs` / `Untertitel` / `Sous-titres` / MediaInfo `Text`, the rest of a list after a subtitle word, keys like `Audio/Subs`. Names in EN/DE/FR/ES/IT, ISO 639-2 (`ger`, `eng`, `spa`), `VFF`/`VFQ` = French, upper-case `DE`/`EN`/`FR`/`IT` |
| Push | ≥ 2 languages incl. the original → languages + `.NFO` after the marker: `The.Secret.In.Their.Eyes.2009.MULTi.French.Spanish.NFO.1080p.BluRay.x264-FHD`. `/parse` of the new name: exactly those languages, same quality, group and title, score ≥ 0 and higher than before, else not pushed. Extras the parser cannot name (Czech, Estonian) are dropped; original/English/German not nameable = no push. Same Prowlarr download link and indexer; the app decides |
| Dub-only | NFO / details list ≥ 2 languages but not the title's original (nameable, `Spanish (Latino)` counts as Spanish) → the release is written to `<app config dir>/dub-only.json` (`/srv/appdata/radarr`, `/srv/appdata/sonarr`; guid, exact title, indexer, languages, original, TMDB/TVDB id, time), read by the [Wrong-film guard](#wrong-film-guard). Also in a dry run; entries expire after 30 days. Never for releases without NFO data or with one language |
| Language codes | any result of the same search (MULTi or not), no indexer call: codes give more languages than `/parse` → pushed with them spelled out + `.ABBR`, checked before the MULTi path ([Language codes in the name](#language-codes-in-the-name)); same `NS_MAX_PUSH` |
| Not covered | NFOs without an audio list, a single listed language, Swiss German |
| Sandbox | NFO text is untrusted: `User=buntu` but `ProtectSystem=strict`, `ProtectHome=read-only`, writes only `~/.local/state/movie-downloads`, `/srv/appdata/radarr`, `/srv/appdata/sonarr` (dub-only.json), no capabilities, `@system-service` syscalls; `systemd-analyze security nfo-scout` 1.4 (was 8.7) |

| Env (unit) | Default | |
|---|---|---|
| `NS_MAX_PUSH` | 3 | pushes per run, both apps |
| `NS_MAX_FETCH` | 200 | NFO/details calls per indexer per run |
| `NS_TM_MAX_DAY` | 50 | Treasure Maps NFO calls per rolling 24 h (was 5 on the trial: 2026-10-26 it refused getnfo after 6 in minutes; recheck after the Supporter upgrade) |
| `NS_TM_MAX_PCT` | 70 | no Treasure Maps search or NFO call from searches used (bar, `/srv/appdata/indexer-bar/usage.json`) + own NFO calls ≥ 70 % of its limit; bar missing or older than 15 min = none |
| `NS_TM_MAX_SEARCH_DAY` | 100 | Treasure Maps searches per 24 h |
| `NS_CALL_DELAY` | 1 | seconds between calls to one indexer |
| `NS_APPS` | `radarr,sonarr` | one app only: `radarr` |

- NFO calls bypass Prowlarr: the bar does not count them (hence the own Treasure Maps budget).
- Refused (newznab 1xx / 5xx, e.g. `500 Request limit reached`): no calls to that indexer for 24 h. Not that release (`202 No such function`, a feed): indexer unsupported for 30 days. Failing call: 3 tries, then dropped.
- Each release read once (also in a dry run, so the real run does not fetch again) and pushed once.

| File | |
|---|---|
| `~/.local/state/movie-downloads/nfo-scout.log` | every decision (also `journalctl -u nfo-scout`) |
| `/srv/appdata/{radarr,sonarr}/dub-only.json` | dub-only list for the guard: in the app's `/config` (already mounted, read by the guard like `guard-events/`), no new mount, no restart; scripts/ is the git-tracked read-only code mount, not for state. Env `NS_RADARR_DUB_ONLY` / `NS_SONARR_DUB_ONLY` |
| `~/.local/state/movie-downloads/nfo-scout.json` | per release (`<indexer>\|<id>`): `langs`/`none`/`skip`/`failed`, languages, `lines` (the up to 5 NFO lines that named them, for Seerr's Manual interaction), pushed, approved; `abbr\|<indexer>\|<id>`: language-code candidates; `ondemand`: reads for Seerr (below); call counters, unsupported/refused indexers. Delete an entry to re-check it |

```bash
cd ~/Projects/Docker/Movie-Downloads/systemd
sudo install -m 0644 nfo-scout.service nfo-scout.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now nfo-scout.timer
../scripts/nfo-scout.py --dry-run --tmdb 25376     # one movie, never pushes (--tvdb for a series)
python3 ../tests/test_nfo_scout.py
```

Verified 2026-10-26 (dry run, 16 movies + 1 series, 74 MULTi-only releases; scores on the scale before extras became 10):

| Title | Release (indexer, source) | NFO audio | Score |
|---|---|---|---|
| *The Secret in Their Eyes* | `…2009.MULTi.1080p.BluRay.x264-FHD` (NZBgeek, details) | French, Spanish | 0 → 20000 |
| *A Separation* | `A.Separation.2011.MULTi.1080p.BluRay.x264-ROUGH` (NZBgeek, details) | French, Persian | 0 → 20000 |
| *The Hunt* | `Jagten.2012.MULTi.1080p.VFi…-XSHD` (NZBgeek, details) | Danish, French | −49989250 (French only = not original) → 20750 |
| *The Rivals of Amziah King* | `…2025.MULTi.CA.HDR.2160p.WEB.H265-SUPPLY` and 4 more (Treasure Maps, getnfo) | French, English | 0 → 10000 |
| *I'm Still Here*, *Blue Ruin*, *Kneecap*, *The Brutalist*, *Money Heist* (41 episodes) | NZBgeek / NzbPlanet | not named | not pushed |

#### Language codes in the name

Radarr/Sonarr miss many language codes (checked 2026-11-15 with `/parse`): Sonarr knows only `ENG ITA SPA ESP RUS HUN UKR TUR`, Radarr also `GER JAP KOR VIE FRE FRA TEL` but not `SPA ESP TUR`. Both scouts (`abbreviated_languages()` in `scripts/description-scout.py`) read these codes:

| Language | Codes |
|---|---|
| German | `GER` `DEU` `Deutsch` |
| Japanese | `JPN` `JAP` |
| Korean | `KOR` |
| Chinese | `CHI` `CHN` `ZHO` |
| French | `FRE` `FRA` |
| Dutch | `DUT` `NLD` |
| Czech | `CZE` `CES` |
| Greek | `GRE` `ELL` |
| Spanish | `SPA` `ESP` |
| one each | `VIE` Vietnamese, `POR` Portuguese, `POL` Polish, `SWE` Swedish, `NOR` Norwegian, `DAN` Danish, `FIN` Finnish, `ARA` Arabic, `HEB` Hebrew, `HIN` Hindi, `TAM` Tamil, `TEL` Telugu, `THA` Thai, `ENG` English, `ITA` Italian, `RUS` Russian, `HUN` Hungarian, `UKR` Ukrainian, `TUR` Turkish |

| Rule | |
|---|---|
| Token | whole token between `.` `-` `_` `+` space or brackets, any case; only after the title (first year, `S01E01` or resolution), never the release group |
| Left out | `CAN` `MAN` `IND` `MAL` `DE` `EN` `BRA` `TGL` and all two-letter codes: words and titles |
| Candidate | the codes add a language `/parse` missed, and an added one is the original, English or German |
| Push | the original must be there after adding, else not pushed (a dub; not written to dub-only). Languages spelled out + `.ABBR` after the last code: `Squid.Game.S02E01.720p.ITA-KOR-ENG.Italian.Korean.English.ABBR.MULTI.WEBRip.x265.AAC-GRP`. Then the NFO scout's guard: `/parse` gives exactly those languages, same quality, group and title, score ≥ 0 and higher than before; names the parser cannot write (Czech; Sonarr: Tamil, Telugu) are dropped, original/English/German not writable = no push |
| Limit | only the scouts' nightly runs, on titles they search (NFO scout: missing or below cutoff; description scout: `audio-` tagged); RSS grabs and the apps' own searches still see the codes as missing |

Verified 2026-11-15 (`/parse`, nothing pushed):

| App, title | Release | Before | After |
|---|---|---|---|
| Sonarr, *Frieren* (Japanese, anime) | `…S01E01.1080p.WEB-DL.JPN.ENG.GER.AAC2.0.H.264-GRP` | English, −49999500 | Japanese, English, German, 12000501 |
| Sonarr, *Frieren* | `…S01E01.1080p.WEB-DL.ITA-JPN-ENG.MULTI.AAC.x264-GRP` | Italian, English, −49999499 | + Japanese, 10000502 |
| Sonarr, *Frieren* | `…S01E01.1080p.WEB-DL.ENG.GER.AAC2.0.H.264-GRP` | English | no Japanese: not pushed |
| Radarr, *Ikiru* (Japanese) | `Ikiru.1952.1080p.BluRay.JPN.ENG.FLAC.x264-GRP` | English, −49997250 | Japanese, English, 5002751 |
| Radarr, *Chungking Express* (Chinese) | `…1994.2160p.UHD.BluRay.CHI.ENG.GER.DTS-HD.MA.HDR.x265-GRP` | English, German, −79997250 | + Chinese, 27002751 |
| Radarr, *Decision to Leave* (Korean) | `…2022.2160p.WEB-DL.ITA-KOR-ENG.DDP5.1.HDR.H.265-GRP` | Italian, Korean, English | Radarr reads `KOR`: no candidate |

### Scout requests

Seerr's Manual interaction shows per release what the scouts read ("📄 NFO: …", "📄 Description: …", the matching lines) and offers **Read description** for one not read yet (Seerr README "Manual interaction"). The indexer keys and FlareSolverr stay here: Seerr's `download-now` only writes a request file.

| Part | What |
|---|---|
| Request | `/srv/appdata/seerr-scout-requests/<16 hex>.req` (JSON: indexer, protocol, guid, infoUrl, title, Seerr user id; folder 65127:buntu 2770); answer `<id>.result.json` (`done` + languages, `refused` + why, `failed` + why), kept 7 days |
| Runner | `scripts/scout-requests.py`, started by `systemd/scout-requests.path` when a `.req` appears (`scout-requests.service`: buntu, sandboxed like nfo-scout, FlareSolverr URL resolved as root first like description-scout); waits while `nfo-scout` or `description-scout` run (same state files) |
| Usenet | NZBgeek / NzbPlanet / Treasure Maps through the NFO scout's own `languages()` (t=details / t=getnfo, its `Budget`: Treasure Maps 50 calls per 24 h and below 70 % of its window, refused/unsupported indexers, call delay) → `nfo-scout.json` `releases` with `langs` + `lines` |
| Torrents | TPB, Knaben→TPB, 1337x pages through the description scout's fetch (FlareSolverr in the VPN): languages from the NFO parser plus the description scout's `DS_LANGUAGES` regex (Swiss German) → `description-scout.json` `read\|<btih>` (`langs`, `lines`); the scout's own `btih:` verdicts are untouched |
| Limits | on top of the scouts' own: `SR_NFO_DAY` 30 NFO reads and `SR_DESC_DAY` 30 description reads per 24 h (`ondemand` in each state file); used up → "daily limit reached, try tomorrow". Seerr: at most 5 waiting reads per user, 30 in all |
| Log | `~/.local/state/movie-downloads/scout-requests.log`, `journalctl -u scout-requests` |

```bash
sudo install -d -o 65127 -g buntu -m 2770 /srv/appdata/seerr-scout-requests
cd ~/Projects/Docker/Movie-Downloads/systemd
sudo install -m 0644 scout-requests.service scout-requests.path /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now scout-requests.path
python3 ../tests/test_scout_requests.py
```

- Verified 2026-11-15: *The Ring Thing* `The.Ring.Thing.2004.PLDUB.DVDRiP.XviD-CNS` (TPB) read on demand in 2 s: "AUDiO LANGUAGE..: Polish".

### Subtitles (Bazarr)

- Radarr connection `radarr:7878`; the **SignalR live feed** is the trigger: on
  import Radarr pushes a movie event, Bazarr re-syncs that movie and searches at
  once (`defer_search_signalr: false`, the default). Measured: search started in the
  same second as the import.
- **No Radarr → Bazarr webhook, on purpose.** Tested 2026-10-19: Radarr fires it in
  the same instant as the import, before Bazarr knows the new file id, so Bazarr
  answers 200 "nothing to do" and never searches (twice in a row). SignalR does not
  have that race.
- Language profiles: **English + German** (en, de, en forced, de forced; forced only when the file has audio in that language) is the
  default for every new movie and series (`movie_default_profile`,
  `serie_default_profile`); **English + German + <Language>** (tag `lang-xx`) is
  chosen automatically from the Radarr/Sonarr tag (`movie_tag_enabled`,
  `serie_tag_enabled`), see [Languages](#languages). All of it is set by
  `scripts/language-policy.sh`.
- Files land next to the video: `<movie>.en.srt`, `<movie>.de.srt`,
  `<movie>.en.forced.srt` — the names Jellyfin understands.
- Embedded subtitle tracks count as present (`use_embedded_subs`), so a remux/encode
  that already carries en/de subs triggers no download.
- Providers (`enabled_providers`, set by `scripts/language-policy.sh`, check `md.bazarr-providers`):

  | Provider | Account | Limits (free) | Notes |
  |---|---|---|---|
  | **OpenSubtitles.com** | username/password in Bazarr | daily download limit | `use_hash` on; AI- and machine-translated **off** |
  | **SubDL** (since 2026-10-31) | API key in Bazarr (`subdl.api_key`, never in git) | ≈ 2000 API requests + 50 downloads per day, reset 00:00 UTC | AI-translated **off** (`include_ai_translated`, `ai_translate`): SubDL's machine translations (comment "KI-Maschinenübersetzung") are hidden, e.g. the only German one for *Kill Bill: The Whole Bloody Affair* |

  Both show in the indexer bar above Seerr ([Seerr README](../Seerr/README.md#indexer-bar) "Subtitles"). Dropped 2026-10-31: **YIFY Subtitles** (`yifysubtitles.ch` is a parked domain: HTTP 410, Bazarr SSL EOF all day). Still possible: **SubSource** (API key). Podnapisi is gone from Bazarr 1.6 (its settings section is deleted on start).
- Missing-subs search every 24 h for movies and series (series was still 6 h until 2026-10-20): providers that hash the file read it,
  which would wake the HDD for demoted movies.
- Minimum score: movies 80 (TRaSH; was 70: 3 of 7 subtitles below 80 were from another cut, measured 2026-10-31), series 90. Below it nothing is downloaded and the next search tries again.
- OpenSubtitles.com free account: daily download limit. Hit → `DownloadLimitExceeded`, Bazarr throttles the provider for 6 h (`/srv/appdata/bazarr/config/throttled_providers.dat`); subtitles of imports in that window come with the next search.

### Subtitle tracks and sync

Per language (profile items, `scripts/language-policy.sh` and `scripts/language-policy-hook.sh`):

| Track | When | File | Jellyfin shows |
|---|---|---|---|
| full | always (en, de, original, requested); a normal one preferred, HI when it is the best match | `<movie>.de.srt` / `<movie>.de.hi.srt` | `German` / `German - Hearing Impaired` |
| forced | only when the file has audio in that language (`audio_only_include`) and a forced one exists | `<movie>.de.forced.srt` | `German - Forced` |
| translated | German or English has no human subtitle 48 h after import; made at night from the best human one ([Subtitle-Translate](../Subtitle-Translate/README.md)) | `<movie>.German (translated).de.srt` (`.de.hi.srt` from an HI source) | `German (translated) - SRT - External` |

- Forced = only the lines not spoken in the audio language (foreign dialogue, signs). With a dub in another language it shows almost nothing, hence audio-bound since 2026-10-31.
- HI / SDH = full subtitle plus sound cues (`[music]`) and speaker names.
- Translated = machine translation (LibreTranslate, local), cue by cue with the timestamps of its source. Bazarr does not index it, so it keeps searching; a human subtitle found later replaces it (the translation is deleted that night). Never made from a Forced or a translated file.
- Jellyfin subtitle mode **Smart** (new-user default, `../Jellyfin/scripts/user-defaults.py`): audio in your language → forced track only; foreign audio → full track. Existing users keep their own choice.

| Sync limit | Effect | Fix |
|---|---|---|
| Bazarr never syncs forced subtitles | a forced track is off by the source's offset (*More Than Honey*: 1.65 s late) | `scripts/forced-sync.py` (nightly, below); by hand: Bazarr → the title → subtitle → Tools → Adjust Times |
| ffsubsync applies one offset + one speed factor | a subtitle from another cut (TV broadcast, other edition) is off after the cut | other subtitle, or shift per part |
| golden-section search (`gss`) | finds non-standard speed factors (1.02, 1.08) that wreck a subtitle; off since 2026-10-31 | `md.bazarr-subsync` checks it |

**Forced sync** (`scripts/forced-sync.py`, `systemd/forced-sync.timer` daily 04:23, `Persistent=false`, sandboxed like the subtitle check):

| | |
|---|---|
| What | each `*.forced.srt` on both SSD branches is shifted by one constant offset (no speed change) to the full subtitle of the same title: same language, else English, else German |
| Accepted when | per third of the cues the edges match the reference (≥ 50 %, clear peak) and the thirds agree within 0.3 s; under 0.15 s = in sync, nothing written |
| Left alone, reported once | no reference, fewer than 5 cues, no clear peak, thirds disagree, offset over 30 s (digest `subtitle_forced_synced` / `subtitle_forced_unverified`) |
| Original | `/srv/appdata/bazarr/subtitle-check/backup/` (same as the subtitle check) |
| State | `forced-sync-state.json` (file + reference mtime and size): a file is looked at again only when it or its reference changed; log `forced-sync.log`, last run `forced-sync-status.json` |
| By hand | `sudo systemctl start forced-sync.service`, or `scripts/forced-sync.py --dry-run --scan <branch>=<merged>` |
| Install | `sudo install -m 0644 systemd/forced-sync.service systemd/forced-sync.timer /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now forced-sync.timer` |
| Tests | `python3 tests/test_forced_sync.py` |
| Not done | no audio reference (needs audio reads, would spin up the HDD); a forced file without a text reference stays as it is |

- Re-sync one subtitle: Bazarr → the title → subtitle → Sync (reference = an audio track or another subtitle), or `PATCH /api/subtitles?action=sync&reference=a:<n>`.
- Wrong subtitle: Bazarr → History → blacklist it; Bazarr deletes it and searches again.
- Check by hand: compare the first and the last line with the audio; > 0.3 s is noticeable.

### Subtitle check

`scripts/subtitle-check.py` (Python stdlib only): broken text encoding in subtitle files. Found 2026-10-27: OpenSubtitles.com upload 955197 (*The Hunt*, 2012) had every ♪ as `в™Є` / `В™Є` (valid UTF-8, broken at the uploader); 1 of 62 files then.

| | |
|---|---|
| Finds | not UTF-8, U+FFFD, C1 control characters, mojibake (UTF-8 read as cp1252 / latin-1 / cp1251 and saved again: `в™Є` `В™Є` → ♪, `Ã¤` → ä, `Г¤` → ä, `â€™` → ’, also twice over) |
| Repairs | only when unambiguous: each sequence turned back into bytes must decode as UTF-8 to an expected character (Latin-1 letter or symbol after `Â` `Ã` `В` `Г`, typographic punctuation or ♪ after `â` `в`, emoji), and the file is written only when nothing suspicious is left. Cyrillic-language files: no cp1251 two-byte repairs |
| Reports only | everything else: not UTF-8, U+FFFD, leftovers (`â€` alone), C1 characters, UTF-16 |
| Skips | binary VobSub `.sub`, `.idx`, symlinks |
| Original | `/srv/appdata/bazarr/subtitle-check/backup/<date>_<time> <folder> -- <file>`: outside the library, so Jellyfin and Bazarr never see it; kept |
| Log | `/srv/appdata/bazarr/subtitle-check/hook.log` (every hook run), `scan.log` (nightly: findings + one summary line) |
| Digest | every repair and finding: `…/subtitle-check/events/*.json` → [Queue watchdog](#queue-watchdog) → fastpi 06:30 digest (`subtitle_repaired`, `subtitle_suspect`) |
| Hook | Bazarr post-processing, no score threshold: `/scripts/subtitle-check.py "{{subtitles}}" "{{provider}}" "{{subtitle_id}}"`; runs after ffsubsync for every downloaded, upgraded and uploaded subtitle; mount `./scripts:/scripts:ro` |
| Nightly | `systemd/subtitle-check.timer` 04:21 in the maintenance window (`Persistent=false`, no boot trigger), runs as buntu: `--scan /srv/.disks/ssd-hot/media=/srv/video/media /srv/.disks/ssd-hot2/media=/srv/video/media` = every subtitle whose mtime or ctime is newer than the last run (`scan-state.json`; first run: all). Reads both SSD branches only (new files land there, `category.create=ff`, and the mover leaves sidecars hot), so the cold HDD never spins up; repairs are written through mergerfs. Catches what the hook does not see: subtitles Radarr/Sonarr import from a release, a hook that failed |
| Bazarr mod | **common** only (Settings → Subtitles → Modifications, "Common Fixes": music symbols, double apostrophes, spacing). Off on purpose: `remove_HI` (would drop HI lines), `OCR_fixes` (only for OCR'd subtitles). Cannot read mojibake, hence the hook |
| Sandbox | subtitle files are untrusted: nightly unit `User=buntu` but `ProtectSystem=strict`, `ProtectHome=read-only`, `PrivateNetwork=yes`, writes only `/srv/appdata/bazarr/subtitle-check` and `/srv/video/media`, no capabilities, `@system-service` syscalls; `systemd-analyze security subtitle-check` 0.5 (was 8.7) |
| Setup | `scripts/subtitle-check-setup.sh` (idempotent: state dirs owned by Bazarr's uid 65104, group buntu; Bazarr settings through `/api/system/settings`; installs and enables the timer) |
| By hand | `sudo docker exec movie-bazarr /scripts/subtitle-check.py [--dry-run] "/data/media/…/<file>.en.srt"` |
| Tests | `python3 tests/test_subtitle_check.py` (fixtures in `tests/fixtures/subtitles/`) |

### Jellyfin

- Radarr Connect **Emby / Jellyfin** works with Jellyfin 12: Radarr 6 sends the
  `Authorization: MediaBrowser Token=…` header (the legacy `X-MediaBrowser-Token`
  / `api_key` forms are rejected by this server). Host `192.168.1.102:8096`,
  path mapping `/data/media/` → `/media/`, "Update Library" on, notifications off.
- Real-time monitoring stays on as a second trigger (picks up Bazarr's subtitles;
  measured: the new `.en.srt` showed up in Jellyfin about 60 s later, which is
  `LibraryMonitorDelay`).
- ⚠️ **Gotcha — an empty library is never watched.** Until the first full scan put
  an item in it, Jellyfin did not start the watcher for `/media/movies` (no
  "Watching directory" in the log), and `/Library/Media/Updated` from Radarr was
  accepted (204) and silently ignored. One manual *Scan All Libraries* fixed it for
  good. If the library is ever emptied and rebuilt: scan once by hand, then check
  `grep "Watching directory" /srv/appdata/jellyfin/log/log_*.log`.
- Upgrades get a new Jellyfin item id (the file name changes), so per-user watch
  state of the *old* file is not carried over. Jellyfin behaviour, not a bug here.
- Metadata/artwork: Jellyfin's own TMDB + OMDb fetchers, saved in `/config`
  (media is read-only). Radarr writes no NFO/images.
- HDD-friendly schedule (storage doc §13.10): trickplay is extracted during the
  scan, i.e. at import while the file is on SSD. The periodic tasks moved into the
  03:58–04:45 window (`../Jellyfin/scripts/night-tasks.py`, see the Jellyfin README): Scan Media Library daily 04:10, Trickplay
  04:24, Chapter Images 04:30, Media Segment Scan 04:33.

### Permanent test film

*Nosferatu* (1922, TMDB 653) always stays in the library: `jf.continue-remove-api` (Jellyfin post-update check) and the end-to-end pipeline tests use it. Radarr tag `keep-test`, Clear Data skips it, the queue watchdog digest reports it missing. Never delete it without the owner's yes: [public-domain-tests.md](public-domain-tests.md).

### Test the pipeline (no download client involved)

Uses an openly licensed film so nothing copyrighted is ever fetched.
Netflix Open Content **Meridian (2016)**, CC BY 4.0, TMDB 417407.

```bash
# 1. a "release" in SAB's completed folder
R=Meridian.2016.2160p.WEBRip.DDP5.1.HDR10.HEVC-OpenContent
mkdir -p /srv/video/usenet/complete/movies/$R && cp <file>.mkv /srv/video/usenet/complete/movies/$R/$R.mkv
# 2. add the movie (TMDB id) with the default profile, no search
# 3. import it exactly like completed download handling would:
curl -s -X POST -H "X-Api-Key: $RK" -H 'Content-Type: application/json' \
  http://127.0.0.1:7878/api/v3/command \
  -d "{\"name\":\"DownloadedMoviesScan\",\"path\":\"/data/usenet/complete/movies/$R\",\"importMode\":\"Move\"}"
```

Then check: the folder/file name under `/srv/video/media/movies`, the inode
(`stat`), `docker logs jellyfin | grep -i Library/Media/Updated` (or the item via
`/Items?searchTerm=…`), Bazarr's history, and a transcode
(`/Videos/<id>/master.m3u8?...&VideoBitrate=8000000&MaxHeight=1080`) in
`/srv/appdata/jellyfin/log/FFmpeg.Transcode-*.log`.

To check the *scoring* of a real title without downloading it: add the movie
**unmonitored** with "Start search" off, then
`GET /api/v3/release?movieId=<id>` (interactive search; it never grabs).

### Series (Sonarr)

Added 2026-10-19 (`lscr.io/linuxserver/sonarr:4.0.20`). Same pipeline as the movies,
configured via the API the same way; what differs:

| | Value |
|---|---|
| Root folder | `/data/media/tv`, Jellyfin library **Shows** on `/media/tv` |
| SABnzbd | category `tv` -> `/data/usenet/complete/tv`, priority -100 (same as movies) |
| qBittorrent | category `sonarr` -> `/data/torrents/tv` |
| Prowlarr | application `Sonarr` (`http://sonarr:8989`), fullSync, TV categories 5000-5090 |
| Auth | `External` (Authentik forward auth on `sonarr.holy-grail.ch`, group `streaming-admins`) |
| Media management | hardlinks, recycle bin `/data/.recyclebin` cleanup off ([Recycle bin](#recycle-bin)), extra files `srt,ass,ssa,sub,idx`, rescan after manual refresh, delete empty folders, no metadata writers |
| Episode Title Required | Only for Bulk Season Releases (Servarr's recommendation): a single new episode imports at once, even while its title is still TBA (the file name then says `TBA` until a series Rename; Jellyfin takes the title from its metadata); season packs still wait up to 48 h. Was Always: Black Clover S02E12 sat import-blocked, 2026-12-19 |
| Connect | `Jellyfin` (Emby/Jellyfin), `/data/media/` -> `/media/`, on import/upgrade/rename/delete |
| Bazarr | Sonarr `sonarr:8989`, SignalR feed (no webhook, same race as Radarr), profile **English + German** by default, `English + German + <Language>` via the `lang-xx` tag ([Languages](#languages)) |

Naming (Recyclarr `jellyfin-tvdb` series folder, TRaSH default season/episode):

```
{Series CleanTitleWithoutYear} {(Series Year)} [tvdbid-{TvdbId}]/Season {season:00}/
{Series CleanTitleWithoutYear} {(Series Year)} - S{season:00}E{episode:00} - {Episode CleanTitle:90} {[Custom Formats]}{[Quality Full]}{[Mediainfo AudioCodec}{ Mediainfo AudioChannels]}{[MediaInfo VideoDynamicRangeType]}{[Mediainfo VideoCodec]}{-Release Group}
```

Quality profiles (Recyclarr, `recyclarr/recyclarr.yml` section `sonarr`):

| Profile | Use | Qualities (top wins) | Why |
|---|---|---|---|
| **4K HDR - WEB-2160p (1080p fallback)** — default | everything | WEB 2160p › Bluray-2160p › WEB 1080p | TRaSH "WEB-2160p (Combined)": the TV counterpart of the movie profile. Bluray-2160p encodes (no remux) below WEB: older series exist in 4K only on disc (Westworld S01, owner 2026-11-29). 2160p SDR allowed and `DV (w/o HDR fallback)` rejected like the movies, Golden Rule UHD (x265 below 2160p only with HDR) |
| WEB-1080p | space saver, per series | WEB 1080p | plain TRaSH WEB-1080p, Golden Rule HD (x264) |
| 4K preferred · older versions allowed (+ `- English original` twin) | old/niche series, set automatically on add or picked per request | WEB 2160p › Bluray-2160p › WEB 1080p › Bluray-1080p › HDTV-1080p › WEB 720p › Bluray-720p › HDTV-720p › Bluray-576p › WEB 480p › Bluray-480p › DVD › SDTV › Unknown, upgrade until WEB 2160p | same scores as the default; see the movie [Old and rare titles](#old-and-rare-titles) note |
| Anime - Bluray + WEB 1080p | anime, set by Seerr (series type `anime`) | Bluray-1080p (encode, no remux) › WEB 1080p; top 1080p (2160p anime streams are upscales) | Bluray-1080p, 5000000; scoring like the 4K default (owner 2026-11-15: languages, audio ladder, bonuses, step 25) plus TRaSH anime group tiers and `[Streaming Services] Anime`; Anime Raws / LQ groups / Dubs Only / VOSTFR rejected; no Golden Rule; minimum 0 |
| Anime - Bluray + WEB 1080p · older versions allowed | old/niche anime series, set by the hook | the same › HDTV-1080p › 720p … › DVD › SDTV › Unknown | as above |
| Swiss German (Mundart) only - any quality | series tagged `audio-swiss-german`, set by the hook | one group: Unknown, SDTV … Bluray-2160p, ranked by resolution scores | Swiss German + 2160p (1200000); same as the movie profile, see [Swiss German](#swiss-german) |

Shared by all: the [Release scoring](#release-scoring) scores (HDR 20000000, `Language:
Original + English` 5000000, `German DL` 2000000, `Season Pack` 0, `Extra audio: <language>` 0, audio ladder (4K, Any, Swiss German), `Language: Not Original` and every reject −50000000),
`[Streaming Services] HD/UHD boost` + `General`, `[Unwanted] Unwanted Formats`,
TRaSH series size limits (one table per instance, `series`). The six stock Sonarr
stock profiles were deleted 2026-10-22 (unused; they only cluttered the Seerr dropdown).

#### Radarr / Sonarr parity

Every language, profile and delete feature works the same for movies and series (owner, 2026-10-23: "must be all the same for Sonarr as on Radarr").

| Feature | Radarr | Sonarr | Where |
|---|---|---|---|
| Swiss German profile (all qualities incl. Unknown in one group, resolution scores, cutoff Swiss German + 2160p) | ✓ | ✓ since 2026-10-23 | `recyclarr/recyclarr.yml`, `recyclarr/custom-formats/<app>/` |
| Profile language Any for that profile | ✓ (`language-policy.sh`, hook, `request-tags.sh`) | ➖ Sonarr profiles have no language; `German` / `Language: Not Original` 0 instead | |
| Tolerant Swiss German regex: release profile (hard filter) + `Audio: Swiss German` CF, both = `languages.tsv` | ✓ | ✓ | `language-policy.sh`, `tests/test_audio_terms.py` |
| `audio-` / `subs-` tags, hook switches the profile per tag (on add and for tags added later) | ✓ | ✓ (Swiss German move since 2026-10-23) | `language-policy-hook.sh` |
| Seerr tags onto existing titles | ✓ | ✓ | `request-tags.sh` |
| Remove from Radarr/Sonarr = only that app | ✓ | ✓ verified 2026-10-23 | Seerr |
| Clear Data wipe (torrents, SABnzbd, Jellyfin, files) | ✓ | ✓ verified 2026-10-23 | `clear-data-wipe.sh`, `title-wipe-hook.sh` |
| Description scout | ✓ | ✓ since 2026-10-23 (episodes and season packs) | `description-scout.py` |
| NFO scout (MULTi releases) | ✓ | ✓ new 2026-10-26 (episodes and season packs) | `nfo-scout.py`, [NFO scout](#nfo-scout) |
| Unknown quality in the old & rare profiles (+ twins) | ✓ | ✓ | `recyclarr/recyclarr.yml` |
| Wrong-film guard (finds unmapped queue items, history fallback, digest / Telegram) | ✓ year | ✓ series start year | `grab-guard.sh` |
| Queue watchdog (Telegram: blocked, check by hand, indexers; digest: the rest) | ✓ | ✓ new 2026-10-25 | `queue-watchdog.py`, [watchdog](#queue-watchdog) |
| Live check | ✓ | ✓ since 2026-10-23 | `swiss-german-check.py` |
| Swiss German not found alert (Telegram) | ✓ | ✓ new 2026-10-23 | `language-missing.py`, [alert](#swiss-german-not-found-alert) |
| Night search (new, cutoff-unmet) | ✓ movies | ✓ episodes | `night-search.py` |

Delete a title, verified 2026-10-23 with *Pioneer One* (TVDB 170551, added unmonitored without search) and fixtures that never download (a stopped magnet in category `sonarr`, recorded like a grab, plus an unrecorded decoy; a paused NZB in category `tv`, recorded): Seerr **Remove from Sonarr** → only the Sonarr entry gone, torrent, SABnzbd job and Seerr row kept; then **Clear Data** → within one cycle `torrent removed with files`, `SABnzbd queue entry … removed`, the stale Jellyfin item of the 2026-10-19 test removed, Seerr row gone; the decoy stayed.

Verified 2026-10-19 with *Pioneer One* (2010, CC BY-NC-SA, TVDB 170551), the
archive.org `S01E01 ... 720p.x264-VODO` mp4 placed in `/data/usenet/complete/tv/<release>/`:

| Step | Result |
|---|---|
| Add series (unmonitored, no search) | `/data/media/tv/Pioneer One (2010) [tvdbid-170551]` |
| Interactive search (never grabs) | 1080p AMZN WEB-DL scored 1725 accepted; two 720p HDTV releases rejected (not in profile) |
| `DownloadedEpisodesScan`, Move | `Season 01/Pioneer One (2010) - S01E01 - Earthfall [SDTV][AAC 2.0][x264]-VODO.mp4`, release folder removed, file on `ssd-hot` (the archive mp4 is really 640x360, so MediaInfo said SDTV, not the 720p of the name - correct) |
| Jellyfin | `/Library/Media/Updated` sent; the new Shows library needed one full scan first (empty-library gotcha), then TVDB/IMDb/TMDB ids, overview, poster, backdrop, trickplay, and `/media/tv` is watched |
| Bazarr | series synced with profile English + German, 4 missing subtitles listed; the search is a no-op because the only provider then (YIFY, since dropped) was movies-only; OpenSubtitles.com + SubDL added 2026-10-31 |

### Verified 2026-10-19

Test file: Netflix Open Content *Meridian* (CC BY 4.0). Netflix publishes no
ready-made HDR10 encode of it (only an untagged 8-bit H.264 preview and ≥100 GB
mezzanines), so the preview + the official 5.1 PCM track were re-encoded locally
with QSV to HEVC Main10, BT.2020/PQ, E-AC3 5.1, 1.4 GB — a legal derivative.

| Step | Result |
|---|---|
| Import (`DownloadedMoviesScan`, Move) | accepted as WEBRip-2160p, release folder deleted afterwards |
| Move, not copy | same inode before/after (`241369098`), link count 1, on `ssd-hot` |
| Name | `Meridian (2016) [tmdbid-417407]/Meridian (2016) [tmdbid-417407] - [WEBRip-2160p][EAC3 5.1][PQ][HEVC]-OpenContent.mkv` |
| Permissions | file `-rw-rw-r--`, folder `drwxrwsr-x`, `buntu:buntu` |
| Upgrade path | PROPER/REPACK copies imported as upgrades (CF score 2250→2255→…), old file to `.recyclebin` |
| Radarr → Jellyfin | `POST /Library/Media/Updated` → 204 on every import; item refreshed ~60 s later (after the empty-library gotcha above) |
| Jellyfin item | TMDB + IMDb ids, overview, poster/logo/thumb, 1 backdrop, genres, PG; video HEVC Main 10 3840×2160 `HDR10` bt2020/smpte2084, E-AC3 6 ch |
| Trickplay | 72 tiles at 320 px, created during the refresh in ~3 s (hardware, key frames only) |
| Bazarr | SignalR event → search at import; YIFY: 404 "No subtitles found" (no provider has this short). Official English CC subtitles (EBU STL from Netflix) converted to SRT and placed as `<movie>.en.srt`; Bazarr indexed it, Jellyfin shows it as external `subrip` `eng` |
| Transcode | HLS 1080p/8 Mbps: VA-API decode → `scale_vaapi` → `tonemap_vaapi` (HDR10→BT.709) → `h264_qsv -low_power 1`, 119 fps (2× real time for 4K60); stopped via `DELETE /Videos/ActiveEncodings` |

### Pipeline check

```bash
RK=$(grep -oP '(?<=<ApiKey>)[^<]+' /srv/appdata/radarr/config.xml)
curl -s -H "X-Api-Key: $RK" localhost:7878/api/v3/config/mediamanagement | jq '{copyUsingHardlinks,importExtraFiles}'
curl -s -H "X-Api-Key: $RK" localhost:7878/api/v3/config/downloadclient | jq '{enableCompletedDownloadHandling}'
curl -s -H "X-Api-Key: $RK" localhost:7878/api/v3/downloadclient | jq '.[] | {name,removeCompletedDownloads}'
curl -s -H "X-Api-Key: $RK" -H 'Content-Type: application/json' -X POST localhost:7878/api/v3/notification/test -d "$(curl -s -H "X-Api-Key: $RK" localhost:7878/api/v3/notification/1)"   # {} = Jellyfin reachable
curl -s -H "X-Api-Key: $RK" localhost:7878/api/v3/releaseprofile | jq -r '.[].name'
grep -a 'language-policy-hook\|grab-guard\|title-wipe' /srv/appdata/radarr/logs/radarr.debug.txt | tail
(QBIT_PASS_FILE=secrets/qbit-webui.password; . scripts/qbit-api.sh; qbit_api http://127.0.0.1:8080 /app/preferences; qbit_logout) | jq '{max_ratio,max_seeding_time,max_ratio_act,autorun_program}'
```

Same for Sonarr on `8989` with `/srv/appdata/sonarr/config.xml`.

### Seerr availability after an import
Seerr's 5-min "Recently Added Scan" only sees items by Jellyfin's `DateCreated`, which comes from the file date: a film with an old file date (Fellowship 2021, More Than Honey 2015) stayed "Processing" until the 04:22 full scan. Now every import refreshes Seerr within minutes.

| Step | What |
|---|---|
| Queue | Connect script **Seerr sync** (`scripts/seerr-sync-hook.sh`, On Import/Upgrade/Rename, both apps, registered by `language-policy.sh`) appends the file paths to `/config/seerr-sync.queue` (host `/srv/appdata/<app>/seerr-sync.queue`). No network from the container |
| Trigger | `systemd/seerr-sync.path` starts `seerr-sync.service` (`scripts/seerr-sync.sh`, as buntu) |
| Debounce | waits until 120 s after the last import, at most 600 s after the first, at least 600 s after the previous run: one run per burst, at most one per 10 min (`SS_QUIET`, `SS_CAP`, `SS_MIN_GAP`) |
| Jellyfin | only for files Jellyfin does not list yet (`/Items` by path, listed as an administrator: without `userId` Jellyfin 12.4 lists only part of the library): `POST /Library/Media/Updated`, waits up to 90 s |
| Import date | an imported item whose `DateCreated` is more than a day old (Jellyfin takes it from the file date, e.g. The Boondock Saints 2013) gets the time of this round (`POST /Items/<id>`, without the `Trickplay` field Jellyfin cannot read back), so it shows in Recently added (`SS_REDATE_AGE`, 86400 s). Never the test film Nosferatu (TMDB 653, by folder `[tmdbid-653]` or Jellyfin's TMDB id; `SS_REDATE_SKIP_TMDB`, comma-separated): pipeline tests re-import it and it must not show in Recently added (owner 2026-11-16). An upgraded file is a new item and shows there once more (owner 2026-11-16). Backfill 2026-11-16: 34 films + 41 episodes imported since 12 Nov got their Radarr/Sonarr import time, Nosferatu (test film) left out |
| Seerr | `POST /api/v1/settings/jobs/jellyfin-full-scan/run`, waits for it to finish (about 15 s for 3.5k films). Media Availability Sync alone does not flip these titles (tested 2026-10-28) |
| Queue safety | claimed files (`seerr-sync.queue.claimed.<pid>`) are deleted only after the Seerr scan request succeeded; on failure they go back into the queue (exit 1); a killed run's leftovers are taken by the next run. Imports during a round → another round (systemd ignores `PathChanged` while the service runs), up to 3.5 h (`SS_BUDGET`, unit timeout 4 h) |

- Log: `~/.local/state/movie-downloads/seerr-sync.log`; keys from `Seerr/secrets/api-key` and `Jellyfin/secrets/api-key` (never printed).
- Install: `cd systemd && sudo install -m 0644 seerr-sync.path seerr-sync.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now seerr-sync.path`; register the hook: `scripts/language-policy.sh`.
- Tests: `tests/test_seerr_sync.sh`, `tests/test_seerr_sync_hook.sh`. Check: `md.seerr-sync`.
- Verified 2026-10-28: a queued import line → the service ran 2 min later, full scan 16 s. More Than Honey and Fellowship flipped from Processing to Available.

### Verified 2026-10-20: Seerr request to Jellyfin

*His Girl Friday* (1940, public domain, TMDB 3085), requested with `POST /api/v1/request` (Seerr API key, owner):

| Time | Step | Evidence |
|---|---|---|
| 03:35:34 | Seerr → Radarr add, hook | `movie 12: profile 7 -> 12 (old: 1940, English original)` |
| 03:35:37 | search, grab | `His.Girl.Friday.(1940).(2160p.BluRay.x265.HEVC.10bit.DV.HDR.FLAC.2.0.r00t)`, Treasure Maps, 16.4 GB, CF 22750 |
| 03:37:46 | SABnzbd download done | ~110 MB/s |
| 03:39:57 | par2 verify + unpack done | |
| 03:42:19 | ClamAV hook done | 12 files scanned, 0 infected, the 12 GB main file skipped (over clamd's size limit) |
| 03:43:00 | import | moved (usenet): same inode `253466871261803363` in `complete/` and `media/`, link count 1 (hardlink count 2 is the torrent case); `His Girl Friday (1940) [tmdbid-3085] - [German DL][Bluray-2160p][FLAC 2.0][DV HDR10][x265]-r00t.mkv` |
| 03:43:00 | Connect → Jellyfin | `POST /Library/Media/Updated` 204 |
| 03:44:00 | Jellyfin refresh (+60 s `LibraryMonitorDelay`) | item `2747eb9158519689d8192afab4304774`, TMDB + IMDb ids, trickplay |
| 03:45:00 | Seerr "Jellyfin Recently Added Scan" | media status 5 (Available), request completed |
| | Bazarr | profile `English + German` (English original); EN + DE embedded (Criterion/Sony tracks) → nothing to download; forced EN/DE: no provider has them |

Tag path, *Plan 9 from Outer Space* (1957, TMDB 10513), requested with tags `audio-german` + `subs-french`: hook `profile 7 -> 12 (old: 1957, English original)`, `bz-fr` added, Bazarr profile created. No grab, correctly: every non-German release `Does not contain one of the required terms: /\b(german|deutsch|ger|deu)\b/i`, the German DL ones are from LQ group `msd` (−30000), the German-only ones dub-only (−100000).

`subs-` on an existing title (*His Girl Friday*): `subs-french` → `bz-fr` (French is embedded, nothing missing); `subs-polish` → `bz-fr-pl`, profile `English + German + French + Polish (requested)` → `….pl.srt` from OpenSubtitles.com (score 90 %).

Delete (cleanup): Radarr delete with files → Connect → the Jellyfin item was gone 60 s later.

### Swiss German not found alert

A title tagged `audio-swiss-german` (movie or series) that still has no Swiss German release after 7 days sends **one** Telegram: `[FIRING] AudioLanguageNotFound` / `Swiss German not found: <title> (<year>)`.

| | |
|---|---|
| Counts | tagged, monitored, no file (series: missing monitored episodes), searched at least once, not downloading |
| Since | first seen waiting (first run: the date the title was added); a file, unmonitor, untag or delete resets it |
| Notified | since + 7 days (`LM_DAYS`); again only when the state changes: a new failed or blocklisted grab = a new `failed` label = one new Telegram |
| beefy | `scripts/language-missing.py` (timer `language-missing.timer`, daily 04:18 in the maintenance window) → `~/.local/state/movie-downloads/media-language.prom` (+ `language-missing.json` state) |
| fastpi | `Server/4-Security-Monitoring/security_scan.py` group `media` (with `av`, 04:20/05:40/06:40) pulls it over ssh into node-exporter's textfile dir as `media_language_beefy.prom` → rule `grafana/prometheus/rules/media-language.yml` → Alertmanager route `AudioLanguageNotFound` → receiver `telegram-once` (no resolved message) |
| Why this path | beefy has no Prometheus/Alertmanager and no exporter; fastpi already pulls beefy's ClamAV textfile this way (no new port, no firewall change, works while beefy sleeps: the file stays on fastpi, so the series never go stale) |
| Once | the alert holds for 5 days after notify, then ends silently; the route's repeat interval is 168 h. A pull missed 5 days in a row loses it; two missed days already fire `SecurityScanStale` (subject `media-beefy`) |
| Metrics | `media_language_missing_since_timestamp_seconds`, `media_language_missing_notify_timestamp_seconds` {app, title, language, failed}, `media_language_missing_last_run_timestamp_seconds` |
| Tests | `python3 tests/test_language_missing.py`; fastpi: `promtool test rules tests/media-language_test.yml`, `amtool config routes test alertname=AudioLanguageNotFound` → `telegram-once` |

```bash
cd ~/Projects/Docker/Movie-Downloads/systemd
sudo install -m 0644 language-missing.service language-missing.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now language-missing.timer
cat ~/.local/state/movie-downloads/media-language.prom    # what fastpi will see
```

Verified 2026-10-23: *The Ring Thing* (tagged, searched, no file) → `since` 2026-10-23 10:56 (added), `notify` 2026-10-30; fastpi query returns it, rule `AudioLanguageNotFound` healthy and inactive until then.

### Morning dashboard metrics

| | |
|---|---|
| What | `scripts/media-metrics.py`: counts for fastpi's Grafana dashboard `homelab-morning` (fastpi `Docker/grafana/README.md`): Seerr `/request/count` → `beefy_requests{state}`, request-state.json → `beefy_request_badges{state}` + `beefy_downloads_queue{state}`, night-downloads.json `pending` → `beefy_downloads_night_pending`, night-waiting.json → `beefy_downloads_night_waiting`, Radarr/Sonarr imports (`/history/since`, eventType 3) of the last 22:00-06:00 window → `beefy_downloads_night_imported{,_bytes}{app}`, usage.json → `indexer_used`/`indexer_limit{host="beefy"}`, import chain `queue.gave-up` lines → `beefy_import_chain_gave_up_total`. Counts and sizes only, no titles or users |
| Library sizes | for fastpi dashboard `storage`: `beefy_library_bytes{kind=movie\|series,quality,tier}`, `beefy_library_titles{kind,quality}` (a series counts under the quality holding most of its bytes), `beefy_library_files{kind=series,quality}` (episode files), `beefy_library_updated_timestamp_seconds`. Quality: `4k_hdr` (2160p with `videoDynamicRange` HDR or a `videoDynamicRangeType`), `4k_sdr`, `1080p`, `other` (720p and below). Sizes from Radarr `/movie` and Sonarr `/episodefile` (their DB, no disk reads, no HDD spin-up); tier `ssd`/`hdd` split by the title's `hddBytes`/`size` in retention.json, `unknown` for titles retention does not list. Refreshed at most hourly (cache `~/.local/state/movie-downloads/library.prom`, a failed refresh keeps the old figures and counts in `beefy_media_metrics_errors`) |
| Out | `~/.local/state/movie-downloads/media-metrics.prom`; fastpi `beefy-idle-pull.sh` copies it every 5 min to `beefy_media.prom` (kept while beefy sleeps). A failed source is left out, `beefy_media_metrics_errors` counts it |
| When | `systemd/media-metrics.timer` every 5 min while awake (buntu), never wakes beefy |
| Install | `sudo install -m 0644 systemd/media-metrics.{service,timer} /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now media-metrics.timer` |
| Test | `python3 tests/test_media_metrics.py` |

## Download integrity

Every finished download is checked **on disk** before Sonarr/Radarr can import it: `../Antivirus/hook/download-integrity.py` runs first (SABnzbd post-processing script, qBittorrent "run on torrent finished"), then hands over to the ClamAV hook. Why: on 2026-10-28 two SABnzbd episodes came out 42 % / 99 % zeros in 8 MiB-aligned blocks although SABnzbd's quick-check said OK (it compares CRCs of the articles in memory, not the file on disk); one was imported.

| Step | What |
|---|---|
| Flush | every video file: `fsync` + drop from the page cache, so the check reads the disk, not memory |
| SABnzbd | par2 index of the set present (`enable_par_cleanup = 0`): `par2 verify` against the files; a `damaged` target = corrupt; OK = trusted, par2 files removed. No par2, none of the set's target files on disk (RARs deleted after unpack, obfuscated names: par2 would scan the whole video for nothing, hours on a 50 GB file), or no verdict: zero/header check |
| SABnzbd repair leftovers | par cleanup off also keeps the damaged originals of a repair beside the repaired files (`<name>.1`, after the deobfuscation `<stem>.2.mkv`): on par2 OK every such file of a par2 target's name and size is removed. Found 2026-12-19: *Mob Psycho 100* S03, 4 episodes twice, the `.2.mkv` copies with EBML errors, Sonarr refused the pack |
| qBittorrent | "Recheck torrents on completion" on (pieces hashed from disk), then the zero/header check |
| Zero/header check | video files (mkv, mp4, ts, avi, ...): container magic at the start (EBML, `ftyp`/`moov`/..., `RIFF AVI`, TS sync) and no 1 MiB-aligned block of zeros (`INTEGRITY_ZERO_MIB`, default 1). Library scan 2026-10-29: 629 video files, 2.9 TiB on the SSDs, not one such block, so no false positive at 1 MiB |
| Corrupt, SABnzbd | exit 1, job failed: Sonarr/Radarr blocklist the release and search again (`autoRedownloadFailed`, remove failed on); ClamAV not run |
| Corrupt, qBittorrent | recheck (bad pieces download again, the hardlinked library file is repaired in place) + tag `corrupt`; the hook runs again when it finishes |
| Not readable | job goes through, `download_integrity_errors_total` +1 (never blocks on its own error) |
| Removed by the import | every video is opened before the first is read: qBittorrent runs the hook on finish while Radarr/Sonarr import and remove the torrent (no seeding), an open file stays readable. A file gone before it was opened is logged `gone before the check`, no error. Before 2026-12-18 each removed file counted as an error (19 on 2026-12-17/18: Psycho-Pass S02, a sample) |
| SABnzbd write mode | `direct_write = 0` since 2026-10-29: articles are appended in order, no sparse file written from several threads (the corrupt files were direct-write) |
| Out | `/var/lib/clamav-scan/textfile/download-integrity.prom`: `download_integrity_{checked,corrupt,errors}_total{client}`, `download_integrity_last_{run,corrupt}_timestamp_seconds{client}`; `download-integrity-hits.tsv`: date TAB client TAB title TAB path TAB reason |
| Setup | `scripts/clamav-hooks.sh` (idempotent) |
| Tests | `python3 ../Antivirus/tests/test_integrity.py` |

```bash
# check files or folders by hand (report only, exit 1 = corrupt), unprivileged inside the container; a title on hdd-cold wakes the HDD
sudo docker exec movie-sabnzbd /clamav-hook/download-integrity.py --check "/data/media/tv/<Series>"
```

## Completion scan

Every finished download is scanned by ClamAV: after the [integrity check](#download-integrity), SABnzbd post-processing and qBittorrent "run on torrent finished" run `../Antivirus/hook/clamav-hook.py`, which streams executables, archives and unknown files to `clamav:3310` before the job ends (gluetun and the `clamav` container from `../Antivirus` share the internal `clamd` net, 172.28.18.0/24; Radarr, Sonarr and Bazarr are not on it, S-8) and hands media files to the background queue (`clamav-queue`, 1 file at a time), so SABnzbd post-processing no longer waits ~2 min/ep.

| | |
|---|---|
| Setup | `scripts/clamav-hooks.sh` (SABnzbd + qBittorrent APIs, idempotent); compose mounts `../Antivirus/hook` → `/clamav-hook:ro` and `/var/lib/clamav-scan/textfile` → `/clamav` in `sabnzbd` and `qbittorrent` |
| Failed SABnzbd job | not scanned, PP ends at once, Sonarr/Radarr see the failure and search again |
| Hit | file → `/data/quarantine` (`/srv/.disks/ssd-hot*/quarantine`, the branch holding the file), SABnzbd job failed (no import), torrent stopped + tagged `infected` |
| Background hit | already imported: library file and seeding copy removed, file quarantined, torrent stopped + tagged; `sudo docker logs clamav-queue` |
| clamd down | job passes, the nightly scan covers it |
| Test | `docker exec -u abc movie-sabnzbd /clamav-hook/clamav-hook.py /data/usenet/complete/movies/<job>` |

Details, restore and metrics: `../Antivirus/README.md`.

## Network topology

```
            ┌─ gluetun (ProtonVPN) ───────────────────┐
 LAN :8080 ─┤  qBittorrent    Prowlarr    SABnzbd     │   no leak if tunnel drops
 LAN :9696 ─┤  (no ports/networks of their own)       │
 LAN :8081 ─┤                                         │
            └───────────┬─────────────────────────────┘
                        │ movie-downloads bridge, 172.28.10.0/24
       ┌────────────────┼────────────────┬──────────────┐
   Radarr :7878   Sonarr :8989   Bazarr :6767   vpn-status :8087   clamav :3310   (+ Seerr :5055 from ../Seerr)
```

Every download client is inside the tunnel (SABnzbd since 2026-10-23, like `sabnzbd` behind `gluetun_nzb` on fastpi): trackers, peers, indexers and the usenet provider only see the VPN IP. Radarr, Sonarr and Bazarr only talk to the LAN and metadata APIs.

| | |
|---|---|
| Kill switch | gluetun's firewall: `OUTPUT` policy `DROP`; allowed only `tun0`, the WireGuard endpoint (UDP 51820, gluetun itself) and `FIREWALL_OUTBOUND_SUBNETS` (bridge only since 2026-10-24; replies to fastpi leave via eth0 because gluetun routes its own eth0 address there). Tunnel down = no internet for qBittorrent, Prowlarr and SABnzbd (bridge still reachable, so the WebUIs and Radarr keep working) |
| DNS | containers resolve through dockerd on the host (`127.0.0.53`, systemd-resolved → router). Compose `dns:` (AdGuard `192.168.1.2`, router second) was tried 2026-11-09 and reverted: DOCKER-USER drops container traffic into the LAN (`-d 192.168.1.0/24 -o enp6s0 -j DROP`, `_global/scripts/docker-user-guard.sh`), so every lookup failed |
| Reached as | qBittorrent `gluetun:8080`, Prowlarr `gluetun:9696`, SABnzbd `gluetun:8081` (Radarr/Sonarr download client host) |
| SABnzbd | `port = 8081` and `host_whitelist` += `gluetun` in `sabnzbd.ini` (not in git; backup `backups/pre-sab-vpn-2026-10-23/`); still reaches `clamav:3310` (gluetun's DNS resolves the container names) |
| Verified 2026-10-23 | egress of sab, qBit, Prowlarr = VPN IP (≠ WAN); Radarr/Sonarr client tests 200; SAB "test server" (eweka, 563 TLS) OK; clamav hook clean scan from sab; Prowlarr testall valid; `192.168.1.102:8081` from fastpi and `sabnzbd.holy-grail.ch` (302 to SSO) unchanged |
| Rollback | `backups/pre-sab-vpn-2026-10-23/`: compose, `sabnzbd.ini`, the two download-client JSONs (PUT back to `/api/v3/downloadclient/2`) | `FIREWALL_OUTBOUND_SUBNETS` in `.env`
**must** list the bridge subnet, or gluetun silently drops the arr apps' replies
and Radarr cannot see qBittorrent at all.

Port forwarding uses gluetun's own `VPN_PORT_FORWARDING_UP_COMMAND` hook
(`scripts/qbit-port.sh`: sets `listen_port`, then reannounces every torrent). That is why this stack has **no port-updater container**, unlike the older `mouse` stack on fastpi; the rest of port_updater's job is split up, see [Recovery](#recovery-parity-with-fastpis-mouse-stack).

The hook logs in as `admin` with `secrets/qbit-webui.password` (mounted read-only into gluetun and qBittorrent; owner 65105 = qBit, group buntu, 0440). "Bypass authentication for clients on localhost" is **off** (B-02, 2026-10-31): every process in gluetun's namespace (Prowlarr, SABnzbd, FlareSolverr) would otherwise drive the qBit API. Login refused = the hook exits 1 at once and the port stays wrong (looks like a dead tracker); `movie-vpn-status` (bypass .203) still fixes drift.

Restarting or recreating only `qbittorrent` resets its listen port to 6881 and gluetun does not re-run the hook; `movie-vpn-status` sets it back within 30 s (`port_fix` in the history). By hand: `sudo docker exec movie-gluetun /scripts/qbit-port.sh $(sudo docker exec movie-gluetun cat /tmp/gluetun/forwarded_port)`.

qBittorrent settings that matter here (in `/srv/appdata/qbittorrent`, not in git; set via `POST /api/v2/app/setPreferences`, same as fastpi's `qbittorrent_mouse`):

| Setting | Value | Why |
|---|---|---|
| `current_network_interface` | `tun0` | bound to the tunnel only (gluetun's WireGuard interface); without it qBit also listened on `eth0`/bridge and had 0 DHT nodes. Takes effect after a qBit restart |
| `status_bar_external_ip` | `true` | WebUI status bar shows the external IP qBit sees (= VPN IP) |
| ratio 0 / 0 min, action stop; `up_limit` 5242880 (5 MiB/s), `alt_up_limit` 1024 (1 KiB/s) | on | [No seeding](#no-seeding); mouse seeds (private tracker) |
| queueing, connection limits | on | public trackers |

### No seeding

Owner 2026-11-09: beefy never seeds. Only the library copy is kept.

| Step | What happens |
|---|---|
| While downloading | upload capped at 5 MiB/s (`up_limit`, bytes/s, owner 2026-12-17; was 1 KiB/s, which left peers with nothing to reciprocate: tit-for-tat choking sends data to peers that send data back). `alt_up_limit` stays 1 KiB/s (playback-watch switches to alt mode). BitTorrent cannot upload zero: `0` means unlimited. Only usenet uploads nothing. The qBittorrent wiki names no number; 5 MiB/s is far below the line and above what 3 slow swarms ask for. Measured 15 min before/after: [Upload while downloading](#upload-while-downloading) |
| Completion | ratio 0 / 0 min reached at once → qBit stops the torrent (`max_ratio_act` 0 = stop, never remove: Radarr/Sonarr must import first) |
| Import | Radarr/Sonarr hardlink into the library, then "Remove Completed" deletes the torrent and its download link (within ~1 min) |
| Not imported (wrong film, import blocked) | stays stopped in qBit with its files, nothing seeds; the queue watchdog reports it |

Indexers carry no own seed ratio/time (`seedCriteria` empty in Radarr/Sonarr), so qBit's global limits apply to every torrent. Applied live 2026-11-09 (6 seeding torrents stopped and removed, library copies intact). Previous preferences: `~/qbit-prefs-before-no-seeding-2026-11-09.json` (not in git).

#### Upload while downloading

Owner 2026-12-17: `up_limit` 1 KiB/s -> 5 MiB/s. Seeding stays off: the ratio/seed-time limits (0 / 0, action stop) stop a torrent at completion, Radarr/Sonarr import it and remove it, so upload happens only while a torrent downloads (the idle watcher ignores VPN uploads). Before the change: `~/.cache/seerr-decisions/qbit-prefs-before-upload.json` on beefy (not in git).

| 2026-12-17, 15 min each, same 4 night torrents resumed by hand by day (timer paused) | avg download | avg upload | seeds / leechers seen |
|---|---|---|---|
| `up_limit` 1 KiB/s | 104 KiB/s | 0 | 89 / 181 |
| `up_limit` 5 MiB/s | 75 MiB/s (~700x, best minutes 100+ MiB/s) | 1.7 MiB/s | 120 / 178 |

One run each on the same torrents, swarm and time of day drift, but the jump is far outside that.

```bash
(QBIT_PASS_FILE=secrets/qbit-webui.password; . scripts/qbit-api.sh; qbit_api http://127.0.0.1:8080 /app/setPreferences --data-urlencode 'json={"max_ratio_enabled":true,"max_ratio":0,"max_seeding_time_enabled":true,"max_seeding_time":0,"max_ratio_act":0,"up_limit":5242880,"alt_up_limit":1024}'; qbit_logout)
```

Verify: `md.qbit-tun0-no-seeding` in the post-update check.

### Recovery (parity with fastpi's mouse stack)

| Case | mouse (fastpi) | here |
|---|---|---|
| Forwarded port changes | port_updater sets it + reannounce (≤10 min) | gluetun hook, at once, + reannounce |
| qBit on the wrong port (restart, drift) | port_updater, ≤15 s | `movie-vpn-status`, ≤30 s, + reannounce |
| No forwarded port | 3 polls at 0 → port_updater restarts the stack | gluetun healthcheck (image check + `GET /v1/portforward` ≠ 0, 20 s × 9) → unhealthy after ~3 min → autoheal restarts gluetun |
| gluetun restarted, namespace members cut off | port_updater restarts qBit + mousehole | their healthcheck needs `tun0` in `/proc/net/dev` → unhealthy → autoheal restarts them into the new namespace (measured 2026-10-23: ~2 min) |
| A container hangs | autoheal-mouse | `movie-autoheal` (label `autoheal-movie=true`: gluetun, qBit, Prowlarr, SABnzbd, FlareSolverr, Radarr, Sonarr, vpn-status) |

- Docker API: `movie-autoheal` → `movie-socket-proxy-heal` (internal network `movie-heal`, `socket-proxy/autoheal-haproxy.cfg`, fastpi pattern with label `autoheal-movie`): default-deny, only the label-scoped unhealthy list and `POST /containers/<64-hex id>/restart`; inspect, names, stop, start, create, exec, kill, logs, images, volumes, networks = 403 (tested 2026-10-25). No app container has docker.sock.
- gluetun's healthcheck reads the vpn-status API key (`secrets/vpn-status.apikey`, mounted read-only).
- Proton without port forwarding for a long time = gluetun restarts every ~4 min, like mouse's stack restart.

## VPN status

`movie-vpn-status`: the status page of fastpi's `port_updater` (mouse stack). It watches, and re-applies the forwarded port (+ reannounce) when qBittorrent's differs; gluetun's hook does the normal updating. No docker access. Code: `vpn-status/web-server.py` (copy of `HomeLab-FastPi` `Docker/mouse/port-updater/web-server.py` plus a poller).

Status pages: https://vpn-status-beefy.holy-grail.ch and https://vpn-status-mouse.holy-grail.ch (fastpi's, Holy Grail, group `homelab-admins`, LAN/VPN only; tiles on sso.holy-grail.ch). The beefy route wakes beefy after the login. The ssh tunnels still work, local port 8187 so both pages can be open at once:

```bash
ssh -L 8187:127.0.0.1:8087 beefy      # beefy: http://localhost:8187/
ssh -L 8087:127.0.0.1:8087 fastpi     # fastpi mouse: http://localhost:8087/
ssh beefy curl -s localhost:8087/api/status   # vpn_ip, real_ip, forwarded_port, qbit_port, match, qbit_external_ip, qbit_connection, qbit_interface, dht_nodes
```

| Card | Source |
|---|---|
| Forwarded Port | gluetun control server `GET /v1/portforward` |
| qBittorrent Port | qBittorrent `listen_port` (`gluetun:8080`, bridge subnet is in qBit's auth whitelist); green ✓ = same as the forwarded port, red ✗ = mismatch |
| VPN IP | gluetun `GET /v1/publicip/ip` |
| Real IP | api.ipify.org from the bridge = beefy's WAN IP (must differ from the VPN IP) |
| qBittorrent External IP | `last_external_address_v4` of `/api/v2/transfer/info`: the IP qBit itself sees, ✓ = VPN IP |
| qBittorrent Connection | `connection_status` · listen interface · DHT nodes; `firewalled` with no torrents is normal (no incoming peers yet) |
| History | `/srv/appdata/vpn-status/port-history.json`: `startup`, `port_update`, `mismatch`, `port_fix` / `port_fix_failed`, `zero_port`, one line per change (polled every 30 s while beefy is awake). `mismatch` + `port_fix` right after a stack start is normal: qBit starts on 6881 |

- `8087` is published on the LAN for fastpi's Traefik (route `HomeLab-FastPi` `Docker/Traefik/traefik/dynamic/vpn-status-beefy.yml`) and is in the `DOCKER-USER` fastpi-only DROP rule (+ the IPv6 INPUT rule). The page has no login of its own, Authentik forward auth is the gate.
- uid 65111, `read_only`, `cap_drop: ALL`, image `python:3.15.3-alpine3.25` (no build).
- gluetun control server auth (since 2026-10-23): `/srv/appdata/gluetun/auth/config.toml` (600, not in git) gives role `vpn-status` (API key, header `X-API-Key`) only `GET /v1/portforward` and `GET /v1/publicip/ip`; every other route is 401, also `PUT /v1/vpn/status` (before, the routes were open to every container on the bridge). Key: `secrets/vpn-status.apikey` (gitignored, 400, uid 65111). New key: write both files, then `docker compose up -d --force-recreate gluetun qbittorrent prowlarr sabnzbd vpn-status` (the others share gluetun's namespace).
- Tests: `python3 tests/test_vpn_status.py`, `tests/test_qbit_port.sh` (the hook).

## Auth: Authentik is the only login

Every UI in this stack sits behind Authentik forward auth on fastpi's Traefik, and the
apps' own logins are turned off — Radarr/Sonarr/Prowlarr auth = `External`, Bazarr = `None`,
SABnzbd username/password empty, qBittorrent bypassed for vpn-status, ClamAV queue, Seerr and Traefik only, not localhost (Radarr/Sonarr, qbit-port.sh and the ClamAV autorun log in; password in `secrets/qbit-webui.password` for the rest). Full
setup, including the Authentik objects that must be created by hand, is in
`HomeLab-FastPi` → `Docker/Traefik/docs/2026-10-06-authentik-sso.md`.

⚠️ **The host ports below are an unauthenticated bypass of all that.** Traefik reaches
these apps at `192.168.1.102:<port>`, so the publications cannot simply be removed —
without them every route breaks. The firewall lets only fastpi reach them: `../_global/docs/container-hardening.md`, Firewall.

ufw was the wrong tool (Docker bypasses it); the DOCKER-USER rule is what is in place.

## No seeding on beefy

beefy never seeds (owner 2026-11-09, see [No seeding](#no-seeding)): torrents stop at completion and are removed after the import. That is fine on public trackers and would get you banned on a private one. Private-tracker content stays on fastpi's always-on `mouse` stack, which seeds; that split is deliberate.

## Related

- [public-domain-tests.md](public-domain-tests.md) — test titles for end-to-end pipeline tests, deleted after every test except the permanent test film *Nosferatu* (never delete)
- `../Jellyfin` — playback, reads `/srv/video/media` read-only
- `../Seerr` — requests from users, talks to Radarr and Sonarr over this bridge
- `../Antivirus` — ClamAV: completion scan (clamd on the internal `clamd` net) and nightly scan
- `../../Server/3-Storage-Layout-and-Spindown.md` — mergerfs tiers, demotion
- `../../Server/8-Idle-Watcher.md` — what counts as idle, and `beefy-keep-awake`
