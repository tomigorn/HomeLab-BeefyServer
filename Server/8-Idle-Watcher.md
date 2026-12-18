# Beefy idle-watcher — self-monitored sleep (design)

> **Status:** design / spec. Implements the "idle → sleep" half of wake-on-demand.
> The "request → wake" half is **done** on fastpi (`Docker/Beefy-Waker` +
> Traefik `beefy-wake` forwardAuth middleware). Together they close the loop:
> beefy powers itself off when idle, and any request to a beefy service wakes it.

This revises [§8 of `5-Sleep-and-WOL.md`](5-Sleep-and-WOL.md): the idle-detection
side is **beefy-driven** (beefy watches its own activity), not Traefik-driven.
Only the *wake* is driven from fastpi. Rationale: beefy has the ground truth
about what's actually happening on it (connections, logins, jobs, disk), so the
"am I idle?" decision lives where the evidence is.

## Goal

beefy runs only when it's doing something. When nothing has used it for **15
minutes**, it `systemctl poweroff`s (S5). WOL stays armed across poweroff
(netplan `wakeonlan: true`, see 5-Sleep-and-WOL.md §3.1), so the next request
re-wakes it via the fastpi Traefik path. Saves the ~20 W idle draw measured in
5-Sleep-and-WOL.md §4.

## What it is

A **host-level systemd service** on beefy — `beefy-idle-watcher` — a single
Python-stdlib daemon running as **root** (so it can read all connections,
`/proc/diskstats`, run `docker`, and call `systemctl poweroff`). Not a container:
powering off the host and seeing all host activity is the host's own job;
containerising it would need privileged + host net/pid + docker.sock for no gain.

Lives in this repo under `Server/8-Idle-Watcher/`:

| File | Purpose |
|------|---------|
| `beefy-idle-watcher.py` | The daemon. Stdlib only. |
| `beefy-idle-watcher.service` | systemd unit (root, restart on failure). |
| `beefy-idle.conf` | Tunables (thresholds, idle window, **dry-run flag**). |
| `install.sh` | Copies unit+config into place; prints the one sudo step. |

## The loop

Every `SAMPLE_INTERVAL` (default 60 s):

1. Evaluate the four probes below; each returns **busy** or **idle**.
2. If **any** probe is busy → reset `idle_since = now`.
3. If **all** probes have been idle continuously for ≥ `IDLE_MINUTES` (15) →
   log the verdict, and:
   - **dry-run on (default):** log `WOULD power off (idle 15m)` and keep running.
   - **dry-run off (armed):** `systemctl poweroff`.

Rate-based probes (CPU, disk, net) compare two samples across the interval, so
the loop's own cadence provides the deltas — no extra sampling threads.

## The four probes

Each is small and independent; a probe answers exactly "is *this* signal busy?"

1. **Inbound service connections** — established TCP whose *local* port is one of
   beefy's own listening service ports (discovered live from `ss -ltn`), excluding
   `22`. This is "someone is connected to a service" (a stream, a UI). Using the
   listening-port set means no per-app config and it ignores beefy's *outbound*
   connections (e.g. apt, telemetry to `:443`) and its automation SSH.

   **Bridged containers (v1.2.0):** every app here is a bridged container, and
   connections DNAT'ed into them never appear in the host's `ss`. The probe therefore
   also counts `ESTABLISHED` flows in the conntrack table (`conntrack -L`, package
   `conntrack`) whose original destination is a beefy address and a port in
   `docker ps` (published ports), minus `EXCLUDE_PORTS`. A flow idle longer than
   `CT_MAX_IDLE` (300 s) is ignored: conntrack keeps `ESTABLISHED` for 5 days, so a
   peer that vanished without FIN must not pin beefy awake. Log shows `conns=host+ct`.
   `9001` (Portainer agent, held open by fastpi permanently) is excluded.

   **Heartbeats don't count (v1.7.0, 2026-11-01):** a Jellyfin/Moonfin app left open holds a websocket (`/socket`) and an event stream (`/Moonfin/Settings/Stream`) through Traefik around the clock; their keep-alives refreshed the flows, so beefy never slept. The unit enables `nf_conntrack_acct` (`ExecStartPre`), and a flow with byte counters counts only if it moved at least `CT_MIN_BYTES` (1024) since the last sample. Heartbeats are ~30-200 B/min; any real request, playback or progress report is above. Flows without counters (opened before the sysctl) fall back to the `CT_MAX_IDLE` rule.

2. **Interactive presence** — busy if EITHER:
   - an interactive SSH login exists: an OpenSSH per-session title
     `sshd-session: <user>@pts/N` in `ps -eo args` (a real pty shell), OR
   - **VS Code Remote** is attached: a `.vscode-server/.../out/server-main.js` node
     process is running.

   (`who`/utmp is **empty** on this systemd box — utmp is deprecated — so the obvious
   `who` probe is blind; verified. `loginctl` was also rejected: it labels automation
   SSH and `manager` sessions the same as real logins, so it over-counts.)
   Non-interactive automation (`ssh host 'cmd'`, fastpi's poweroff key) is `@notty`
   with no VS Code server, so it is correctly ignored. **VS Code Remote counts as
   in-use by policy** (the primary way the box is operated); VS Code's own
   `--enable-remote-auto-shutdown` drops the connection when the user is away, which
   then lets beefy sleep. Logged as separate `ssh=` and `vscode=` fields.

3. **Background jobs** — CPU utilisation across the interval > `CPU_BUSY_PCT`, OR
   LAN throughput (`/proc/net/dev` delta on the primary NIC) > `NET_BUSY_KBPS`.
   Catches transcodes / library imports / byte-heavy work with no client attached.

   **Torrent uploads don't count (v1.3.0, owner 2026-10-25):** beefy isn't a seedbox, so seeding never keeps it awake. Traffic of the VPN container (`VPN_CONTAINER`, its netns `/proc/<pid>/net/dev`) is subtracted except what arrives on the tunnel (`VPN_TUNNEL` rx = downloads, torrent and Usenet, still count). The same upload rate is subtracted from the disk probe: seeded bytes are read from the data disks first, through mergerfs, so per-process counters can't attribute them. Downloads' writes still count. Unreadable container or a restart in between subtracts nothing (stays awake). Logged as `ignored-vpn-up=`.

4. **Active disk I/O** — sustained read+write across the data disks
   (`/proc/diskstats` delta) > `DISK_BUSY_KBPS`. Catches an in-progress download
   writing to disk. Aligns with HDD spindown: a parked disk does no I/O = idle.

**Keep-awake holds** (since v1.11.0): beefy counts as busy while `INHIBIT_FILE` (default `/run/beefy-keep-awake`) or any file in `/run/beefy-keep-awake.d/` exists (an unreadable dir counts as held). tmpfs: a reboot clears all.

| Who | Hold | Release |
|---|---|---|
| A job or unit | `beefy-keep-awake on <holder>` → `/run/beefy-keep-awake.d/<holder>` | `beefy-keep-awake off <holder>` (only its own) |
| Sessions, batches (shared file) | `beefy-keep-awake on` → `/run/beefy-keep-awake` | `beefy-keep-awake off` |
| mover / ssd-rebalance / apt | own file `mover`, `ssd-rebalance`, `apt` in the dir | at the end |

**Loopback is no user** (v1.13.0, 2026-12-18): an inbound connection from 127.0.0.0/8 or ::1 never counts as `conns`: it is beefy's own job calling an app (Radarr/Sonarr through docker-proxy on 127.0.0.1). Found 2026-12-18 (23 h awake): from 11:10 the idle count reached 13-14 min again and again and was reset by such calls and by the Radarr/Sonarr CPU of `quality-block`/`burnin-check` every 15 min (now every 20 min, `Docker/Movie-Downloads/README.md` "Quality check"). Rule: a job that runs while beefy is awake and costs CPU must not repeat every 15 min or faster (`IDLE_MINUTES`).

**Search = busy** (v1.12.0, 2026-12-17): a Radarr/Sonarr `*Search` command queued or running (`/api/v3/command`, keys from `ARR_CONFIGS`) holds beefy, each at most `SEARCH_MAX_HOURS` (4) from its start; an unreachable app holds nothing. Why: indexer traffic runs through the VPN, which the net probe ignores, so a long anime search read as idle; a poweroff orphans the command and Sonarr never resumes it. Found 2026-12-16: two poweroffs orphaned six `SeriesSearch` commands; whole requested seasons were never searched (Kaguya-sama S03, Mob Psycho 100 S03, Code Geass S02, Black Clover S01E52+). Log `search=1`, metric `beefy_idle_busy{reason="search"}`.

**Failed probe = busy** (since v1.11.1): a probe command (`ss`, `conntrack`, `ip`, `docker ps`, `ps`) that exits non-zero, times out or is missing counts as busy (`probe_error`), never as idle.

Helper: `Server/8-Idle-Watcher/beefy-keep-awake` → `/usr/local/sbin/` (install.sh, sudoers rule for buntu); `beefy-keep-awake status` lists the holds. Test: `bash Server/8-Idle-Watcher/test_beefy_keep_awake.sh`.

## Config (`/etc/beefy-idle.conf`)

Shell-style `KEY=value`, sourced by the daemon. Defaults:

```sh
DRY_RUN=1                 # 1 = log only (default until validated); 0 = actually poweroff
IDLE_MINUTES=15
SAMPLE_INTERVAL=60        # seconds
CPU_BUSY_PCT=15           # whole-host CPU% over the interval
NET_BUSY_KBPS=200         # primary-NIC throughput
DISK_BUSY_KBPS=2000       # data-disk read+write
PRIMARY_NIC=enp6s0
DATA_DISKS="sda sdb sdc"  # basenames in /proc/diskstats (tune to actual data disks)
EXCLUDE_PORTS="22 9001 8095"   # ports the inbound-conn probe ignores (8095 = activity gate, fastpi polls it while beefy is up)
CT_MAX_IDLE=300           # s a conntrack flow may idle and still count as in use
CT_MIN_BYTES=1024         # bytes per sample a counted flow must move (heartbeats stay below)
INHIBIT_FILE=/run/beefy-keep-awake
VPN_CONTAINER=movie-gluetun  # empty = off; its uploads are ignored
VPN_UPLINK=auto           # the container's default-route NIC (Docker numbers NICs by attach order); guarded by post-update check host.idle-vpn-uplink (8-Idle-Watcher/check-vpn-uplink.py)
VPN_TUNNEL=tun0
ARR_CONFIGS="/srv/appdata/radarr/config.xml /srv/appdata/sonarr/config.xml"  # running searches keep beefy awake; empty = off
SEARCH_MAX_HOURS=4        # a search running longer stops holding
```

Thresholds are first-guess and **will be tuned from real dry-run logs** before
arming. All defaults are deliberately conservative (err toward "busy").

## Observability

Every cycle logs a one-line verdict to journald (`journalctl -u
beefy-idle-watcher`), e.g.:

```
idle=12m  conns=0+0 ssh=0 cpu=3% net=4kbps disk=0kbps inhibit=0  -> idle
busy: disk=5300kbps                                            -> reset (download)
WOULD power off (idle 15m, dry-run)                            -> stay up
```

Since v1.4.0 each cycle also writes `/run/beefy-idle.prom` (atomic, `METRICS_FILE`): `beefy_idle_busy{reason=conns|ssh|vscode|cpu|net|disk|inhibit|probe_error}` 0/1, `beefy_idle_info{detail}` (reason words and the peer ip only since v1.6.0: "conn from 192.168.1.50", "keep-awake file", "cpu, disk"; bounded label), `beefy_idle_cpu_percent` / `beefy_idle_net_kbytes_per_second` / `beefy_idle_disk_kbytes_per_second` (the measured values), `beefy_idle_cpu_temp_celsius` (coretemp Package id 0) / `beefy_idle_pch_temp_celsius` (pch_cometlake) read from `/sys/class/hwmon` (fastpi dashboard panel Temperatures; gone while beefy sleeps), `beefy_idle_updated_timestamp_seconds` and (since v1.5.0) `beefy_boot_time_seconds` (`btime` from `/proc/stat`). fastpi pulls it every 5 min (`beefy-idle-pull.timer`) for the `BeefyAwakeLong` alert (beefy up 6 h); `inhibit` = the `/run/beefy-keep-awake` file or a holder file in `/run/beefy-keep-awake.d/`.

Since v1.8.0 each cycle also writes `/run/beefy-activity/resources.json` (`RESOURCES_FILE`, empty = off) for fastpi's activity page, served by the activity gate (`Docker/Activity-Gate`). Numbers only, averaged over the cycle; a figure that cannot be read is left out:

| Field | Source |
|---|---|
| `cpu_pct` | `/proc/stat`, whole host (the cpu probe's value) |
| `jellyfin_cpu_pct` | cgroup `cpu.stat` `usage_usec` of `JELLYFIN_CONTAINER` (`jellyfin`, transcodes included), as a share of the whole host |
| `gpu_pct` | i915 PMU engine busy counters (`rcs0`, `bcs0`, `vcs0`, `vecs0`; what `intel_gpu_top` reads), opened once at start; the busiest engine |
| `mem_used_bytes`, `mem_total_bytes` | `/proc/meminfo` MemTotal − MemAvailable, MemTotal |
| `jellyfin_mem_bytes` | cgroup `memory.current` − `inactive_file` (as `docker stats`) |
| `up_kbps` | `PRIMARY_NIC` tx in kbit/s (everything beefy sends: streams, also through fastpi's tunnel, seeding) |
| `streams` (v1.9.0) | per stream ffmpeg in the Jellyfin cgroup (argv writes to `/transcodes/`): `key` = first 16 hex of sha256 of its `-i file:` path (fastpi matches it to the session's item path; no titles in the file), `cpu_pct` (`/proc/<pid>/stat` utime+stime, share of the host), `gpu_pct` (DRM fdinfo `drm-engine-*` ns per client ÷ capacity, busiest engine); a process started in the cycle counts over its own lifetime; `[]` = measured, none running |
| `background` (v1.9.0) | Jellyfin's other ffmpeg/ffprobe by job, from their arguments: `preview images` (trickplay, `%08d.jpg`), `chapter images` (`-vframes`), `intro/credits detection` (chromaprint, blackframe, silencedetect), `keyframe extraction` (ffprobe `nokey`/`-show_packets`), `media probing` (other ffprobe), `other ffmpeg`; same CPU/GPU figures |
| `dl_cpu_pct`, `dl_mem_bytes` (v1.9.0) | cgroups of `DOWNLOAD_CONTAINERS` (`movie-sabnzbd movie-qbittorrent movie-gluetun`) summed, as for Jellyfin |
| `dl_down_kbps` (v1.9.0) | rx of `VPN_TUNNEL` in `VPN_CONTAINER`'s netns (both download clients share it) |
| `disk_write_kbps` (v1.9.0) | `DATA_DISKS` sectors written, kbit/s |
| `cores_pct` (v1.10.0) | `/proc/stat` `cpuN` lines, busy % per logical CPU |
| `swap_used_bytes`, `swap_total_bytes` (v1.10.0) | `/proc/meminfo` SwapTotal − SwapFree, SwapTotal |
| `down_kbps` (v1.10.0) | `PRIMARY_NIC` rx in kbit/s |
| `disks` (v1.10.0) | one entry per `DATA_DISKS` disk: `kind` `ssd`/`hdd` (`/sys/block/<disk>/queue/rotational`), `n` numbered per kind by mount point (`/proc/mounts`; stable when sdX names change), `busy_pct` (io_ticks, Task Manager's active time), `read_kbps`/`write_kbps` (sectors); `used_bytes`/`total_bytes` (statvfs of the branch mount); `yellow_pct`/`orange_pct`/`limit_pct` from `DISK_LIMITS_SSD`/`_HDD` (default 70 75 80 / 80 85 90, the indexer bar's; a unit test keeps them equal); `asleep` only for an HDD whose last `SPINSTATE_LOG` line (`hdd-spinstate.sh`, `smartctl -n standby`) says parked and whose sector counters still equal the logged ones; `busy_hist`. All from kernel memory: verified 2026-11-16 that the parked HDD stays in STANDBY with unchanged counters |
| `hist` (v1.10.0) | the last `HISTORY_SAMPLES` (15) cycles of `cpu_pct`, `mem_pct`, `gpu_pct`, `down_kbps`, `up_kbps` (in the watcher's memory, lost on restart) |
| `sab_post` (v1.9.0) | `unpacking` (unrar, 7z, 7zz, 7za) or `verifying` (par2) running in `SAB_CONTAINER`'s cgroup |
| `updated`, `interval_s` | write time, length of the cycle |

Never part of the idle decision; a failure only logs `WARN: resources failed` (`WARN: resource snapshot failed` for the /proc reads). One `docker inspect` per cycle for all resource containers.

So every decision — and every *near* decision — is auditable. This is what makes
threshold tuning data-driven rather than guesswork.

## Safety / edge cases

- **Dry-run first (default).** Ships log-only. We watch a real day of verdicts,
  confirm it would only have slept at genuinely-idle times, tune thresholds, then
  flip `DRY_RUN=0`. This is why building+installing it carries no shutdown risk.
- **Mid-shutdown request** is lost, but the next request re-wakes beefy via
  Traefik. The 15-min window makes sleep/wake flapping after a boot impossible in
  practice.
- **Never sleeps** while an interactive SSH session exists or the inhibit file is
  present — you can't get powered off from under your own shell.
- **Seeding is ignored on purpose** (v1.3.0): beefy uploads only while it is awake for something else.

## Install (the usual split — I stage, you run the one sudo step)

```sh
# files are already in ~/Projects/Server/8-Idle-Watcher/ (committed)
cd ~/Projects/Server/8-Idle-Watcher
sudo ./install.sh        # cp unit+conf into place, daemon-reload, enable --now
# observe (still dry-run):
journalctl -u beefy-idle-watcher -f
```

`install.sh` copies `beefy-idle-watcher.py` to `/usr/local/sbin/`, the unit to
`/etc/systemd/system/`, and `beefy-idle.conf` to `/etc/` (only if absent, so it
never clobbers tuned values), then `systemctl daemon-reload && enable --now`.

## Rollout

1. Install in **dry-run** (default). 
2. Watch `journalctl` across a representative day; confirm "would sleep" only at
   real idle and never during use/downloads. Tune thresholds in
   `/etc/beefy-idle.conf` (then `systemctl restart beefy-idle-watcher`).
3. Once confident, set `DRY_RUN=0`, restart, verify a real idle → poweroff, and
   that a request wakes it back (closes the loop with `Beefy-Waker`).
4. Update 5-Sleep-and-WOL.md §8 to "done" (and the project's working notes).

## Operations & known limitations

**Current state:** ARMED — `DRY_RUN=0` in `/etc/beefy-idle.conf`, `IDLE_MINUTES=15`, daemon
**v1.1.0** (monotonic idle clock). beefy powers off (S5) after 15 min fully idle; WoL wakes it.

**Controls**
- **Logs:** `journalctl -u beefy-idle-watcher -f` (live) or `-b | grep start:` (version banners).
- **Keep awake** (unattended job): `sudo beefy-keep-awake on <holder>`; release: `sudo beefy-keep-awake off <holder>` (clears on reboot).
- **Disarm:** `DRY_RUN=1` in `/etc/beefy-idle.conf` + `sudo systemctl restart beefy-idle-watcher`.
- **Tune:** change `IDLE_MINUTES` / thresholds in the same file + restart.
- **SSH in (auto-wake):** `ssh beefy` (scp/rsync/git too) auto-wakes the box if it's asleep — see the client `~/.ssh/config` block in the Beefy-Waker README (`HomeLab-FastPi` -> `Docker/Beefy-Waker/README.md`, section "SSH wake").

**Known limitations** (full cross-system review on fastpi:
`HomeLab-FastPi` -> `Docker/Beefy-Waker/docs/2026-06-26-power-management-review.md`)
- **Sleeps mid-job** if a detached job is below all thresholds (CPU<15% / net<200kB/s /
  disk<2000kB/s) with no SSH and no inbound conn — including a paused `apt`/`dpkg` (can corrupt
  the package DB). Mitigation: holder file `/run/beefy-keep-awake.d/apt`; **installed** via an apt `DPkg::Pre-Invoke`/`Post-Invoke` hook
  (`/etc/apt/apt.conf.d/99-beefy-keep-awake`; copy in `8-Idle-Watcher/apt-99-beefy-keep-awake.conf`).
- **Never sleeps** if a persistent connection to a service port lingers (keepalive monitor,
  left-open browser tab, idle WebSocket).
- **`DATA_DISKS=sda,sdb,sdc`** (sda ssd-hot, sdb ssd-hot2, sdc hdd-cold; checked by `host.idle-disks`) are hardcoded basenames — verify they match beefy's real data
  disks (`lsblk`); a mismatch silently blinds the disk probe.
- **Probe regexes** (`@pts/N`, `server-main.js`) can break silently across OpenSSH / VS Code
  upgrades — re-verify after major updates.
- **No second confirmation** before poweroff (the 15-min *continuous*-idle requirement is the
  safety). A confirmation re-check is a possible future hardening.

## Nightly window hold

`beefy-maintenance-window.service` (03:58, `Server/9-Night-Schedule.md`) holds `INHIBIT_FILE` until 04:45 and releases it after the window jobs, so the 15 idle minutes never cut the maintenance wake short.


## Clean-shutdown report (2026-11-03)

`beefy-shutdown-notify.service` (installed by `8-Idle-Watcher/install.sh`): its `ExecStop` POSTs to a Home Assistant webhook on fastpi just before every clean shutdown (idle poweroff, reboot, poweroff), while the network is still up. fastpi's plug watch then knows a power drop was clean; a drop with no report raises ⚡ `ServerPowerLost` (fastpi `Docker/Home-Assistant/README.md` "Plug watch").

| Piece | Where |
|---|---|
| unit | `Server/8-Idle-Watcher/beefy-shutdown-notify.service` → `/etc/systemd/system/` |
| webhook id | `/etc/beefy-shutdown-notify.conf` (`HA_WEBHOOK=…`, root 600), same value as fastpi HA `secrets.yaml` `beefy_shutdown_webhook` |
| test | `sudo systemctl stop beefy-shutdown-notify && sudo systemctl start beefy-shutdown-notify` → HA `sensor.beefy_clean_shutdown` = now |
