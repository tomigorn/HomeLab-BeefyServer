# Jellyfin — media playback on beefy

Serves the movie library that `../Movie-Downloads` fills, with **QuickSync
hardware transcoding** on the i5-11400's UHD 730. Public at
`https://jellyfin.holy-grail.ch`, and a request **wakes beefy** if it is asleep.

Live since 2026-10-09; the Traefik half lives in the *other* repo (HomeLab-FastPi).

Deliberately a separate compose project from the download stack: restarting the
downloaders has no business interrupting playback, and the library outlives any
particular acquisition tooling.

## Prerequisites (sudo)

**The Docker boot-order drop-in (storage doc §6 / §14.2-F) applies here too** — the
snippet is in `../Movie-Downloads/README.md`. Jellyfin only reads the library so it
cannot delete anything itself, but the guard must exist before *any* container
bind-mounts `/srv/video`. Skip whichever steps you have already done:

```bash
# Jellyfin runs as its own uid 65108 (PUID) and reads the library through its
# other-read bits; the library itself belongs to group media (Movie-Downloads README).
sudo mkdir -p /srv/appdata/jellyfin
sudo chown -R 65108:1000 /srv/appdata/jellyfin
sudo chmod 2770 /srv/appdata/jellyfin

# Confirm the render gid still matches RENDER_GID in .env (it is assigned
# dynamically and can shift across OS upgrades).
getent group render                                  # expected: render:x:990:
```

## Deploy

```bash
cd ~/Projects/Docker/Jellyfin
docker compose up -d
docker compose logs -f jellyfin
```

Then verify hardware transcoding is genuinely active, rather than assuming:

```bash
# The container must be able to open the render node.
docker exec jellyfin ls -la /dev/dri/renderD128

# Start a transcode in the UI, then watch the GPU actually do work.
sudo intel_gpu_top          # apt install intel-gpu-tools
```

The full transcoding settings, verification commands and measured results are in
**Hardware transcoding** below. If the Video Engine
row in `intel_gpu_top` stays at 0% while a transcode runs, it fell back to
software — check `RENDER_GID` first, that is almost always the cause.

Why this matters more than usual here: software transcoding pins the CPU, and on a
host that sleeps when idle, a pegged CPU is the difference between "sleeps shortly
after you stop watching" and "never sleeps again".

## Hardware transcoding

**Status: on and verified (2026-10-18).** Intel QuickSync on the i5-11400's UHD 730
(Rocket Lake, Xe-LP gen12). Decodes H.264, HEVC 8/10/12-bit (incl. 4:2:2/4:4:4
RExt), VP9 8/10-bit, AV1, MPEG-2, VC-1; encodes H.264 and HEVC. **No AV1 encode.**

### What makes it work

| Piece | Where | Why |
|---|---|---|
| `/dev/dri` passed through + `group_add: ${RENDER_GID}` | `docker-compose.yaml` | Container can open `renderD128` (inside it shows as group `groupdma3` - that is just the name for gid 990, harmless) |
| `Dockerfile` (OpenCL debs from the `jellyfin-opencl-intel` mod image, pinned by digest) | `Dockerfile` | The LSIO image ships **no Intel OpenCL** (only `nvidia.icd`). Docker Mods do not run in linuxserver non-root mode, so the mod's `legacy1` + current runtime debs are installed at build time. Only used as the tone-mapping fallback for Dolby Vision / HLG - HDR10 goes through VPP. Bump: new digest of `lscr.io/linuxserver/mods:jellyfin-opencl-intel`, then `docker compose up -d --build` |
| `i915.enable_guc=2` | `/etc/default/grub.d/i915-guc.cfg` (host, **not in this repo**) | Loads the HuC firmware, which the low-power (VDEnc) encoders need. Kernel 7.0 leaves RKL at `0` (HuC off). GuC *submission* stays off. Backup of the original: `/etc/default/grub.bak-2026-10-18-pre-guc` |

Verify the host side after a kernel/OS upgrade:

```bash
cat /proc/cmdline | grep -o 'i915.enable_guc=[0-9]'      # i915.enable_guc=2
sudo dmesg | grep -i huc                                  # "HuC: authenticated for all workloads"
getent group render                                       # still gid 990 = RENDER_GID?
docker exec jellyfin ls /etc/OpenCL/vendors/              # intel.icd intel_legacy1.icd (mod applied)
```

`dmesg` also says `Setting dangerous option enable_guc - tainting kernel`. That is
printed for *any* non-default value of the parameter and is expected.

To undo GuC/HuC: `sudo rm /etc/default/grub.d/i915-guc.cfg && sudo update-grub &&
sudo systemctl reboot`, then untick the two low-power boxes below (LP encode
without HuC fails).

### Settings (Dashboard -> Playback -> Transcoding, stored in `/config/encoding.xml`)

- Hardware acceleration: **Intel QuickSync (QSV)**, device left default (`/dev/dri/renderD128`)
- Hardware decoding: **H264, HEVC, MPEG2, VC1, VP9, AV1** + HEVC 10-bit, VP9 10-bit,
  HEVC RExt 8/10-bit, HEVC RExt 12-bit
- Prefer OS native DXVA/VA-API decoders: on (default)
- **Enable hardware encoding**: on. **Intel low-power H.264 / HEVC encoder**: on (needs HuC, above)
- **Allow encoding in HEVC**: on. AV1 encoding: off (no hardware for it)
- **Enable VPP tone mapping**: on (brightness 16, contrast 1 - defaults).
  **Enable tone mapping** (OpenCL): on, as fallback for what VPP cannot do
- **Throttle transcodes**: on (180 s). **Delete segments**: on (720 s)
- Transcode path: default `/config/cache/transcodes` = `/srv/appdata/jellyfin/cache/transcodes`
  on the **NVMe** - transcoding never touches the HDD pool, so it cannot keep disks spinning

Scripted changes go through the API (`GET`, edit, `POST` the *whole* object to
`/System/Configuration/encoding`). The header must be
`Authorization: MediaBrowser Token="<key>"` - `X-Emby-Token` is rejected. An API key
named "automation (hw-transcode setup)" lives in `secrets/api-key` (gitignored, 600);
delete it in Dashboard -> API Keys if you no longer want it. A second key, "avatar-sync", lives on fastpi (`HomeLab-FastPi` `Avatar-Picker/secrets/jellyfin_api_key`) and sets user images after an avatar pick.

### Pipeline Jellyfin picks (4K HDR10 HEVC -> 1080p SDR H.264)

From `/config/log/FFmpeg.Transcode-*.log` - VA-API decode, VPP scale + VPP tone map,
QSV low-power encode, all on the GPU with no frame ever copied to system RAM:

```
-init_hw_device vaapi=va:,vendor_id=0x8086,driver=iHD -init_hw_device qsv=qs@va -init_hw_device opencl=ocl@va
-hwaccel vaapi -hwaccel_output_format vaapi
-vf setparams=...bt2020/smpte2084...,scale_vaapi=w=1920:h=1080,procamp_vaapi=b=16,
    tonemap_vaapi=format=nv12:p=bt709:t=bt709:m=bt709,hwmap=derive_device=qsv,format=qsv
-codec:v:0 h264_qsv -low_power 1 -preset veryfast
```

### Measured (2026-10-18)

Test file: synthetic 90 s 3840x2160 HEVC Main10 HDR10 (BT.2020/PQ), 40 Mbps, with
noise so it is not trivially compressible - the library was still empty. It is kept
at `/srv/appdata/jellyfin/hwtest/` (450 MB, NVMe) for re-testing; it is not in any
library. Transcodes were started through the real HLS API (`/Videos/<id>/master.m3u8`,
8 Mbps, max 1920x1080, H.264 + AAC) so Jellyfin built the command itself.

| Test | fps per stream | Realtime | Host CPU | GPU (intel_gpu_top) |
|---|---|---|---|---|
| 1 stream, LP off | 113 | 4.7x | ~13 % | Video 80 %, VideoEnhance 70 %, Render 72 % |
| 1 stream, LP on | 117 | 4.9x | ~13 % | Video 95 %, VideoEnhance 77 %, Render 55 % |
| **2 streams, LP on** | **57 + 57** | **2.4x each** | ~11 % | Video 99 %, VideoEnhance 80 %, Render 66 % |
| 1 stream, HEVC out, LP on | 124 | 5.2x | - | - |

Target was 2 concurrent 4K HDR -> 1080p SDR: met with ~2.4x headroom. The Video
engine (decode of a 40 Mbps 10-bit stream + encode) is the bottleneck, so LP mode
barely changes throughput but takes ~25 % load off the Render/EU engine. Host CPU
is mostly AAC audio encoding and Jellyfin itself. No errors in any transcode log.
Real films have far less noise than the test clip, so expect equal or better.

### Re-test

```bash
# Watch the GPU (any engine at 0 % during a transcode = software fallback):
sudo intel_gpu_top

# Jellyfin's exact pipeline on the test clip, to /dev/null - expect ~115 fps:
docker exec jellyfin /usr/lib/jellyfin-ffmpeg/ffmpeg -hide_banner -loglevel error -stats \
  -init_hw_device vaapi=va:,vendor_id=0x8086,driver=iHD -init_hw_device qsv=qs@va -filter_hw_device qs \
  -hwaccel vaapi -hwaccel_output_format vaapi -i "/config/hwtest/HW Test 4K HDR10 (2026).mkv" -an \
  -vf "setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc,scale_vaapi=w=1920:h=1080:extra_hw_frames=24,procamp_vaapi=b=16,tonemap_vaapi=format=nv12:p=bt709:t=bt709:m=bt709:extra_hw_frames=32,hwmap=derive_device=qsv,format=qsv" \
  -c:v h264_qsv -low_power 1 -preset veryfast -b:v 8M -maxrate 8M -bufsize 16M -f null -

# After a real playback: which pipeline ran, and did anything fail?
L=$(ls -t /srv/appdata/jellyfin/log/FFmpeg.Transcode-*.log | head -1)
grep -m1 '^/usr/lib/jellyfin-ffmpeg/ffmpeg' "$L" | grep -o -- '-codec:v:0 [a-z0-9_]*\|tonemap_[a-z]*'
grep -ci error "$L"
```

### Gotchas

- **Silent software fallback** is the failure mode: wrong `RENDER_GID` after an OS
  upgrade, or the OpenCL mod failing to download. Check `intel_gpu_top`, not the UI.
- The OpenCL mod is installed on container **create** (pulled from ghcr). A
  `--force-recreate` while ghcr is unreachable gives a container without OpenCL -
  HDR10 still works via VPP, Dolby Vision tone mapping would not.
- LP boxes ticked but HuC not loaded (kernel param lost) = transcodes **fail**, not
  fall back. Re-check `dmesg | grep -i huc` after kernel changes.
- Enabling HEVC encoding lets HEVC-capable clients receive HEVC transcodes; if a
  specific client misbehaves, untick "Allow encoding in HEVC".
- `X-Emby-Token` header is rejected by this Jellyfin version; use `Authorization: MediaBrowser Token=...`.

## Routing — the other half lives on fastpi

Traefik and the Cloudflare tunnel run on **fastpi**, so publishing this is a
change to the `HomeLab-FastPi` repo, not this one. Two pieces:

1. A dynamic config, e.g. `Traefik/.../dynamic/jellyfin.yml`, routing
   `jellyfin.holy-grail.ch` → `http://192.168.1.102:8096`.
2. The existing **`beefy-wake` forwardAuth middleware** attached to that router,
   so a request to a sleeping beefy returns the "waking up" page, fires the WoL
   packet, and succeeds on retry ~60–90 s later. This middleware has existed since
   June and has never been attached to anything — Jellyfin is its first real
   consumer. Use the `?port=8096` readiness override so the gate waits for
   Jellyfin itself rather than merely for SSH, otherwise a cold boot answers 502
   for the seconds between sshd and Jellyfin being ready.

Also add the Cloudflare DNS record and tunnel ingress for the hostname.

### Two deliberate decisions

**No Authentik forwardAuth on this route.** Jellyfin's native apps (TV, mobile)
cannot follow an interactive auth redirect, so putting Authentik in front breaks
every client that is not a browser. Protection is Jellyfin's own authentication
plus the standard public-route chain already applied to every other service:
CrowdSec enforcement, rate limiting, secure headers. Use a strong admin password
and disable Jellyfin's "allow remote connections without authentication".

**Cloudflare's TOS discourages proxying video** through the tunnel (§2.8,
non-HTML content). Plenty of homelabs do it and the realistic worst case is a
warning rather than a ban, but it is a known risk accepted knowingly. If it ever
bites, the fallback is to keep the tunnel for the UI and move the stream path to
a direct DNS record, or restrict the route to LAN + WireGuard — you already have
working VPN access from outside.

## Storage

| Mount | Path | Mode |
|---|---|---|
| Library | `/srv/video/media` → `/media` | **read-only** |
| Config, DB, artwork cache | `/srv/appdata/jellyfin` → `/config` | read-write |

| Library | Path | Filled by |
|---|---|---|
| Movies | `/media/movies` | Radarr (`../Movie-Downloads`) |
| Shows (added 2026-10-19 via `POST /Library/VirtualFolders`, same options as Movies: real-time monitor, trickplay during scan, `en`/`CH` metadata) | `/media/tv` | Sonarr |

The library is read-only on purpose: Radarr and Sonarr own that tree, and `:ro` means no
metadata misconfiguration can rewrite or delete a file. A new, empty library is not
watched until its first full scan (see the gotcha in `../Movie-Downloads/README.md`). Config sits on the NVMe
rather than `/srv/video` because it is small, written constantly, and would
otherwise keep the media disks spinning.

## Related

- `../Movie-Downloads` — fills `/srv/video/media/movies` and `/srv/video/media/tv`
- `../Seerr` — requests, reads availability from this server
- `../../Server/8-Idle-Watcher.md` — what keeps beefy awake
- `HomeLab-FastPi` → `Docker/Beefy-Waker/` — the wake gate and its README

## Network, previews and subtitle font (2026-10-18)

Set via the API (they live in /config, not in this repo):

- **Networking:** Known proxies `192.168.1.2` (Traefik on fastpi), LAN networks
  `192.168.1.0/24` + `172.24.255.5/32` (the wg-easy VPN NAT address, moved from 172.24.0.5 on 2026-10-20). Without this every
  client looked like fastpi, so internet viewers counted as "local". No remote bitrate
  limit on purpose: most viewers are remote.
- **Trickplay (seek previews):** hardware decode + hardware MJPEG encode, key frames only,
  generated **during library scans** (non-blocking). The default nightly 03:00 task would
  never run because beefy sleeps at night.
- **Scheduled tasks moved into beefy's maintenance window 03:58–04:45 (2026-10-26, was 04:00–06:00 on 2026-10-19)** so the cold
  HDD wakes once a night and no task waits for a wake that never reaches its interval. `scripts/night-tasks.py` sets them (idempotent, `--dry-run`; tests `python3 -m unittest test_night_tasks`):
  IMDb ratings 04:08, Scan Media Library 04:10, Intro Skipper analysis 04:13 (and 22:05), Trickplay 04:24, Chapter Images 04:30, Media Segment Scan 04:33,
  subtitles 04:35, audio normalization 04:36, lyrics 04:37, channels 04:38, guide 04:39, cache/log/transcode clean 04:40-04:42, Update Plugins 04:43, Optimize database 04:44, Sunday: Refresh People 04:31, upcoming episodes 04:32.
  The startup triggers of Clean Transcode and Update Plugins are gone (they ran on every day wake); JavaScript Injector Startup keeps its own. New movies do not wait for these: Radarr
  Connect triggers a refresh of the new folder on import (see
  `../Movie-Downloads/README.md` "Download → library pipeline"), and real-time
  monitoring stays on.
- **Subtitle fallback font:** `/config/fonts/NotoSansJP-Regular.otf` (Noto Sans JP subset,
  SIL OFL) for ASS/SSA subtitles with CJK glyphs; `EnableFallbackFont` on.

## SSO only: "Sign In with Holy Grail" (2026-10-18)

Jellyfin has **no password login for anyone**, like every other homelab app. Users
sign in through Authentik; TV/phone apps use **Quick Connect**. There is deliberately
**no break-glass login over the web**, not even from the LAN or VPN.

Plugin: **OIDC Authentication 0.3.4.0** (`edmogeor/jellyfin-plugin-oidc`, repo
`https://raw.githubusercontent.com/edmogeor/jellyfin-plugin-oidc/manifest-release/manifest.json`),
config in `/config/data/plugins/configurations/Jellyfin.Plugin.Oidc.xml` (holds the
client secret; not in this repo). Authentik app `jellyfin`, groups `streaming-users`
(sign in) and `streaming-admins` (Jellyfin administrator). The plugin sets or removes
administrator at every OIDC sign-in (`OidcUserProvisioner.cs`, v0.3.4.0); it reads only
direct groups from the token, so the groups are independent (HomeLab-FastPi
`Authentik/scripts/provision-media-groups.py`). Losing every allowed group blocks new
sign-ins only; running sessions stay until revoked in Dashboard -> Devices.

| Setting (Dashboard -> Plugins -> OIDC Authentication) | Value | Why |
|---|---|---|
| Provider / Provider name | **Other** / **Holy Grail** | Button reads "Sign In with Holy Grail", matching the Authentik brand and Audiobookshelf. A named provider (Authentik) forces its own name and ignores Provider name |
| Local password sign-in | **Disable for all users** | Server-side: every user is switched to `Jellyfin.Plugin.Oidc.Identity.OidcPasswordDisabledProvider`, so even a correct password is refused. The plugin also hides the password form, user tiles, "Manual login" and "Forgot Password"; "Use Quick Connect" stays |
| Redirect sign-in page to provider | off | Keeps the Jellyfin sign-in page so "Use Quick Connect" stays reachable |
| Automatic linking | Match email to Jellyfin username | New SSO users are provisioned on first sign-in |

**Help links:** side menu "Help Holy Grail" -> `https://wiki.holy-grail.ch/apps/jellyfin/` and "Holy Grail" -> `https://sso.holy-grail.ch/` (`Dockerfile`, `menuLinks`); sign-in page "Need help?" -> the same wiki page (signed-in wiki; only the account sign-up links the public guide) (`scripts/login-help.py`, tests `python3 -m unittest test_login_help`). Shown wherever the app loads Jellyfin's web client (browser, phone apps, Samsung/LG TV, desktop player); native apps (Android TV, Swiftfin, Findroid) ignore both.

The password form needs no custom CSS: in "Disable for all users" mode the plugin does the
hiding itself (it is the plugin's documented SSO-only mode).

**Unlink is blocked; break-glass = shell on host.** Traefik on fastpi answers the unlink calls with 403 (`sso-unlink-block.yml`), `scripts/unlink-hide.py` (`--beta` for the beta) hides the Unlink buttons with Branding custom CSS.

**Second layer, in Traefik on fastpi** (`HomeLab-FastPi` ->
`Docker/Traefik/traefik/dynamic/jellyfin.yml`, router `jellyfin-password-login-block`):
`/Users/AuthenticateByName`, `/Users/{id}/Authenticate` and `/Users/ForgotPassword*`
answer **403 for every client** (any case, `/emby` prefix, trailing slash). Quick
Connect (`/QuickConnect/*`, `/Users/AuthenticateWithQuickConnect`) is not matched.

Users at the switch: only `admin` (local, administrator, last used 2026-10-14) - it
is now password-disabled too. The first Authentik sign-in by a `streaming-admins`
member creates that person's own Jellyfin administrator account.

Automation still works: the API key in `secrets/api-key` is a token, not a password
login, and is unaffected.

### Recovery when Authentik is down (server shell only)

Playback with existing sessions and Quick Connect approvals from an already
signed-in browser keep working; only *new* sign-ins need Authentik. If you really
need a password login, use the plugin's documented emergency recovery on beefy and
reach Jellyfin **directly, not through Traefik** (Traefik refuses password logins):

```bash
cd ~/Projects/Docker/Jellyfin && docker compose stop jellyfin
C=/srv/appdata/jellyfin/data
sudo cp -a $C/plugins/configurations/Jellyfin.Plugin.Oidc.xml{,.bak-recovery}
sudo sed -i 's#<Enabled>true</Enabled>#<Enabled>false</Enabled>#' $C/plugins/configurations/Jellyfin.Plugin.Oidc.xml
sudo sqlite3 $C/data/jellyfin.db ".backup $C/data/jellyfin.db.bak-recovery"
sudo sqlite3 $C/data/jellyfin.db "UPDATE Users SET AuthenticationProviderId='Jellyfin.Server.Implementations.Users.DefaultAuthenticationProvider' WHERE Name='<admin-user>' AND AuthenticationProviderId='Jellyfin.Plugin.Oidc.Identity.OidcPasswordDisabledProvider';"
docker compose start jellyfin
```

Then, from your PC: `ssh -L 8096:127.0.0.1:8096 beefy` and open
`http://localhost:8096` (the LAN address is firewalled to fastpi only). The local `admin` user was deleted on
2026-10-19 (Holy Grail is the only login), so first give the admin a password (replace `<admin-user>` with the admin account's user name):
`sudo sqlite3 $C/data/jellyfin.db "UPDATE Users SET Password=NULL WHERE Name='<admin-user>';"`
(empty password, set a new one right after signing in). Sign in as `<admin-user>`. Fix
the problem, then put it back: Plugins -> OIDC Authentication -> enable, "Local
password sign-in" = **Disable for all users**, save (the plugin switches the user
back to the disabled provider). Check with
`GET /Users` that every user shows `OidcPasswordDisabledProvider`.

Backups taken at the switch: `Jellyfin.Plugin.Oidc.xml.bak-2026-10-18-pre-oidc-only`
and `data/data/jellyfin.db.bak-2026-10-18-pre-oidc-only`.

### Direct port 8096

Published on `0.0.0.0:8096` because Traefik on fastpi connects over the LAN. The firewall (`../_global/docs/container-hardening.md`, Firewall) lets only fastpi reach it over IPv4 and nothing over IPv6. VPN clients reach it through fastpi (NAT to 192.168.1.2).
Checked 2026-10-20 from a second LAN address: every app port times out, from fastpi they answer.

## Audio and subtitle language per user (2026-10-20)
Server-side per user, so every client that takes the server's track choice follows it.

| Setting (web: profile -> Settings) | Page | Default for new users |
|---|---|---|
| Preferred audio language | Playback | **empty = original language** (the track flagged default; `original-audio.py` flags the original track) |
| Play default audio track regardless of language | Playback | **on** (the track flagged default is played) |
| Remember audio selections | Playback | on |
| Preferred subtitle language | Subtitles | empty: pick yours |
| Subtitle mode | Subtitles | **Smart**: subtitles when the audio is not in your subtitle language, otherwise forced only |
| Remember subtitle selections | Playback | on |

- "Remember": a track you pick is stored per user **per film/episode** and used next time; the next episode in a queue keeps your pick (web/phone). A new episode otherwise starts with your language settings.
- Jellyfin has no default user settings: `scripts/user-defaults.py` (user timer `systemd/jellyfin-user-defaults.timer`, every minute) gives each NEW user the column above once and never touches them again. Users present at install were only switched to "remember" (jane already was: audio preference empty, play default track on, subtitles empty, mode Default).
- Every existing user has **Preferred subtitle language English** and mode Smart (set 2026-12-16, owner: a release's own default subtitle, e.g. Chinese, is never shown by itself). New members: set **Preferred subtitle language** the same way, otherwise Smart shows forced subtitles only.

| Client | Uses these settings | Where to change them |
|---|---|---|
| Web, Jellyfin Android app, Jellyfin iOS app (wrap the web client) | yes | in the app: Settings -> Playback / Subtitles |
| Android TV app (0.19.10) | yes, server's default tracks; inside one play queue it keeps the audio language you picked | no settings page: change them in web or phone |
| Swiftfin (iOS, 1.6.1) | yes, server's default tracks | no settings page in 1.6.1: web or phone |

Sources: jellyfin v12.1 `MediaSourceManager.cs` / `MediaStreamSelector.cs`, jellyfin-androidtv v0.19.10 `PlaybackController.java`, jellyfin-android `JellyfinMediaSource.kt`, Swiftfin 1.6.1 `MediaPlayerItem.swift`.

| Task | Command (in `scripts/`) |
|---|---|
| Install timer | `cp ../systemd/jellyfin-user-defaults.* ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now jellyfin-user-defaults.timer` |
| What it would do | `./user-defaults.py --dry-run` |
| Handled users | `cat ~/.local/state/jellyfin-user-defaults.json` (delete = re-adopt everyone, changes nothing) |
| Log | `journalctl --user -u jellyfin-user-defaults.service --since today` |
| Tests | `python3 -m unittest -v test_user_defaults` |

### Pick the audio track by hand (e.g. Swiss German vs High German)
A Swiss German track is often tagged `ger` like High German, so "Preferred audio language" cannot tell them apart: pick it by its title (e.g. "Schweizerdeutsch").

| Client | Before playing | While playing |
|---|---|---|
| Web, Android app, iOS app (web wrapper) | film page: **Audio** dropdown under the Play button (active with 2+ tracks) | bottom bar: **Audio** button (note icon, left of volume/gear) -> pick the track |
| Android TV | – | playback overlay: **Select audio track** button -> list; optional: Settings -> remote "Audio track button" |

Sources: jellyfin-web v10.10.7 `controllers/itemDetails/index.html` (`selectAudio`), `controllers/playback/video/index.html` (`btnAudio`), jellyfin-androidtv `SelectAudioAction.kt`, `strings.xml`.

## Playback
Server side is done (Dashboard -> Playback): QSV decode + low-power encode, VPP tone mapping, HEVC encoding allowed, throttling + segment deletion, fallback font, trickplay, no remote bitrate limit, known proxy fastpi so LAN/VPN vs internet is judged right. No per-film playback profile exists in Jellyfin; per film only the remembered tracks (above) and, for films with several versions, the version menu.

Per device (stored on the device, not on the server):

| Client | Recommended |
|---|---|
| Web | Settings -> Playback: max streaming bitrate **Auto** (kept separately for home and away), "Prefer fMP4-HLS" **on** (default), audio channels **Auto**, DTS/TrueHD **off** (browsers cannot pass them through) |
| Android TV | Settings -> Playback: max bitrate default 100 Mbps; raise it at home for 4K remuxes, lower it away if it buffers. Audio: **Direct stream** with an AV receiver/soundbar, **Downmix to stereo** on TV speakers; AC3 bitstream on (default); player ExoPlayer (default) |
| Phone apps | max bitrate **Auto** |

Direct play (no transcode) is always best; the server transcodes only what the device cannot play.

## Capacity, measured (2026-11-03)

Wiki page for members: "Our machines" > "How many can watch at once".

**Expected format** (Recyclarr default profile `4K HDR - UHD Bluray + WEB (1080p fallback)`, `../Movie-Downloads/recyclarr/recyclarr.yml`): Bluray-2160p encode > WEB 2160p > Bluray-1080p > WEB 1080p; HDR scored far above everything else (4K SDR still beats 1080p HDR); remuxes allowed but `Remux: smaller encode wins` -6000, so they rarely land. Library on 2026-11-03 (855 items):

| | 2160p (216) | 1080p (638) |
|---|---|---|
| Bitrate median / p90 / max | 18.2 / 25.1 / 44.5 Mbit/s | 8.4 / 14.0 / 32.4 Mbit/s |
| Codec, range | HEVC; DV+HDR10+ 89, DV+HDR10 64, HDR10+ 21, HDR10 11 | mostly H.264 SDR |

**Measured limits** (test titles: real 4K DV/HDR10+ WEB-DL):

| Path | Measured | 4K median (18) | 4K p90 (25) | 1080p median (8.4) |
|---|---|---|---|---|
| SSD tier (870 QVO, caches dropped) | ~4,500 Mbit/s flat from 2 to 24 readers (SATA limit) | ~245 | ~180 | ~535 |
| HDD tier (raw `sdc`) | 2,280 (1 reader) → 1,250 Mbit/s (24) | ~70 | ~50 | ~150 |
| LAN: Jellyfin `/Videos/<id>/stream?static=true` from fastpi | ~930 Mbit/s flat 1–64 streams (1 GbE) | **~50** | **~37** | **~110** |
| Internet: client on a 926 Mbit/s line (Ookla) via Cloudflare tunnel → Traefik | 550–770 Mbit/s (peak at 2 streams) | **~30–42** | **~22–30** | **~65–90** |

Transcode 4K HDR → 1080p SDR (`hevc_qsv` + `vpp_qsv` tonemap + `h264_qsv` 10 Mbit/s), slowest stream vs real time: 1: 3.70×, 2: 2.46×, 3: 1.69×, **4: 1.21×**, 5: 0.99×, 6: 0.84×, 8: 0.63× → **4 at once**.

- Bottlenecks: direct play = the network (home: beefy 1 GbE; outside: most likely the Cloudflare tunnel, Traefik did 924 Mbit/s with TLS); transcoding = the UHD 730 media engine (load ≤ 3.5 on 12 threads).
- RAM per transcode ~135 MB (3 parallel: ~0.4 GB); Jellyfin itself ~0.45 GB. The 16 GB `mem_limit` (raised from 8 GB 2026-11-16 for more page cache: posters, repeated reads) is ample; transcode segments go to `/config/cache/transcodes` on the NVMe, not RAM.
- Home and outside viewers share beefy's 1 GbE (~930 Mbit/s total). A round trip measured from fastpi itself (fastpi → Cloudflare → fastpi) shows only ~360 Mbit/s because the data crosses the home line twice; measure from a real outside client.

## Playback watch (2026-11-02)
Service `playback-watch` (system unit, user buntu, `playback-watch/`): polls `/Sessions?ActiveWithinSeconds=60` every 5 s at the Jellyfin container's bridge IP (never `localhost`/beefy's own addresses, so the idle watcher does not count it), records stutter and eases it. qBittorrent/SABnzbd are called at movie-gluetun's bridge IP for the same reason (never 127.0.0.1: if it fails, that client is skipped). After a failed poll the Jellyfin IP is re-resolved at most every 60 s.

| Incident | Rule |
|---|---|
| `stall` | between two client check-ins the position falls ≥ 3 s behind wall time (2 in a row; seeks, pauses ignored) |
| `silent` | check-ins resume after a gap ≥ 45 s (seconds = the gap); a session that goes silent and disappears (TV off, app killed) records nothing |
| `slow_transcode` | encoder fps < 0.95 × source fps and < 30 s transcoded ahead, 2 polls in a row |

Auto-fixes, only while a stutter episode (incident within 2 min) runs with someone playing (paused or silent sessions do not count); reverted 10 min after the last playback ends or pauses, on service stop and at start (saved state). A weight restore that fails is retried while the unit is still loaded:

| Action | Change | Revert |
|---|---|---|
| `downloads_slow` | qBittorrent alternative speed on, alt download 2 MiB/s, alt upload = normal upload (seeding unchanged); SABnzbd limit 2M | saved values back |
| `background_low` | `CPUWeight=10 IOWeight=10` (runtime) for running subtitle-translate, clamav, mover, original-audio, promoter units and their containers; only the CPU part acts: `IOWeight` needs BFQ or io.cost, the data disks run mq-deadline (Movie-Downloads README "Disk priority") | saved weights back |

Conversion report (2026-11-15): every playback (one session + item pair; gaps under 5 min and seeks stay one playback) is recorded in `plays.jsonl` (0600, 90 days, no IPs) with the worst method seen, from the same `/Sessions` poll (no extra API call):

| Method | Rule |
|---|---|
| `direct` | PlayMethod DirectPlay |
| `remux` | DirectStream, or Transcode with video and audio direct (a Transcode without TranscodingInfo counts as remux) |
| `audio` | Transcode with video direct, audio converted |
| `video` | Transcode with video not direct (worst; `video` > `audio` > `remux` > `direct`) |

`hdr_to_sdr` = `yes` when the method is `video`, the source `VideoRangeType` (item MediaStreams) is not SDR/unknown, and the output is SDR: output codec h264 (no HDR h264 output), `VideoRangeTypeNotSupported` in the reasons, or output codec hevc while server tone mapping is on (`/srv/appdata/jellyfin/encoding.xml`: any of `EnableTonemapping`, `EnableVppTonemapping`, `EnableVideoToolboxTonemapping` true; re-read when the file changes, unreadable = off, h264 rule only); sticky for the playback. Known limit: a rare HDR to HDR hevc bitrate transcode with tone mapping on is counted as SDR (seen 2026-11-15: HDR10Plus hevc source, hevc_qsv + tonemap_vaapi, reasons only ContainerNotSupported, VideoCodecTagNotSupported). Reasons = `TranscodeReasons`, raw names, all seen during the playback.

Metrics in `playback.prom`: `jellyfin_playback_plays_24h{method}` (all four always present) and `jellyfin_playback_converted_info{user,client,device,title,method,reasons,hdr_to_sdr,started}` = 1 for audio/video playbacks started in the last 24 h (newest 20). An open playback is saved in `plays-open.json` so a service restart does not split it.

Files in `~/.local/state/jellyfin-playback/`: `incidents.jsonl` (incidents with context + one summary per playback, 0600, 5 MB × 3), `state.json` (counters), `autofix.json` (what is applied), `plays.jsonl` + `plays-open.json` (playbacks), `playback.prom` (metrics, pulled by fastpi).

```bash
systemctl status playback-watch                      # status
journalctl -u playback-watch -n 50                   # incidents and auto-fix log (no users/titles)
ssh beefy playback-watch report --since 24h         # incident table (s/m/h/d), also from fastpi
ssh beefy playback-watch report --plays --since 7d  # playbacks with method and reasons, conversions first
~/Projects/Docker/Jellyfin/playback-watch/install.sh # install / update
sudo systemctl disable --now playback-watch          # rollback: stopping reverts every auto-fix
cd ~/Projects/Docker/Jellyfin/playback-watch && python3 -m unittest -q   # tests
```

## Tracker (Floppy): watch history per member (2026-10-27)
Jellyfin posts each member's playback to their own Floppy account (`../Floppy/`, README "Integrations"). One webhook per Jellyfin user, bound by `UserId`, so one member's playback never lands in another member's Tracker.

| Plugin | Repo | Version | Config |
|---|---|---|---|
| Webhooks (shemanaev) | `https://raw.githubusercontent.com/shemanaev/jellyfin-plugin-repo/master/manifest.json` | 3.10.0.120000 (Jellyfin shows 3.10.0.0) | `/config/data/plugins/configurations/Jellyfin.Webhooks.xml`, holds the members' Floppy tokens (full API keys), not in git |
| JavaScript Injector (n00bcodr) | `https://raw.githubusercontent.com/n00bcodr/jellyfin-plugins/main/12/manifest.json` | 4.2.0.0 (auto-update 2026-12-07; serves each script as a JSON string `var code = "…"` run from a script element, so quotes and + show as `\u0022` / `\u002B` in `private.js`: the post-update checks grep the decoded source, `scripts/injected-source.py`) | `/config/data/plugins/configurations/Jellyfin.Plugin.JavaScriptInjector.xml`, entry "Rate in Tracker" written by `tracker-link.py`. Every script that writes the config (`tracker-link.py` and its users `popular-ui.py` / `home-placeholders.py`, `popular.py`, `studio-logos.py`, `upcoming-popularity.py`) reads, changes and writes it under one shared lock `~/.local/state/jellyfin-injector.lock` (`flock`, waits up to 5 min): the 04:38 and 04:39 runs overlap and would lose each other's entry |

- Not the official "Webhook" plugin: its payload has only the episode's own ids, and 12.1 episodes have no TMDB id. shemanaev's "Default" format nests the series with its TMDB id, so episodes land on their show.
- Route: `http://192.168.1.102:8012/webhook/jellyfin/<token>`, beefy's own published Floppy port (hairpin), never Traefik: `/webhook/` is 403 there. DOCKER-USER lets only the `jellyfin` subnet and fastpi reach that port.
- Hook per member: name `Tracker <user>`, format Default, events Play, Stop, MarkPlayed, MarkUnplayed.

### Add a household member
1. Member is in Holy Grail (`streaming-users`, automatic on invite) and has signed in to Jellyfin and to the Tracker tile once (creates both users).
2. Owner on beefy (reads the member's token from Floppy itself, nothing to copy):
   ```bash
   cd ~/Projects/Docker/Jellyfin/scripts && python3 tracker-webhook.py add <jellyfin-user> [<floppy-user>]
   ```
3. Test: member marks a film played (or watches to the end) → it shows as completed in their Tracker.

| Task | Command (in `scripts/`) |
|---|---|
| List hooks (URLs masked) | `python3 tracker-webhook.py list` |
| New token (rotated in Floppy) | `python3 tracker-webhook.py add <user>` again, replaces the hook |
| Remove a member | `python3 tracker-webhook.py remove <user>` |
| Tests | `python3 -m unittest -v` |
| Not arriving | `sudo docker logs jellyfin 2>&1 \| grep -i webhook \| tail` here, `sudo docker logs floppy 2>&1 \| grep webhook_finished \| tail` |

### "Rate in Tracker" link
Film, series, season and episode pages in Jellyfin web get a "Rate in Tracker" link next to the TMDB/IMDb links. It opens `https://tracker.holy-grail.ch/go/tmdb/<movie|show>/<id>?title=…`; Traefik redirects it to Floppy's TMDB details page (HomeLab-FastPi `Traefik/traefik/dynamic/tracker.yml`, router `tracker-go`). Episodes and seasons link to their show. No TMDB id = no link. Web only, apps and TV have none.

- Script: `tracker-link/rate-in-tracker.js`, served by JavaScript Injector from `private.js` (signed-in users only).
- Not johnpc's Custom JavaScript: deprecated, and it rewrites `index.html` on disk (root-owned in the LSIO image). JavaScript Injector rewrites the response.

| Task | Command (in `Docker/Jellyfin/`) |
|---|---|
| Tests (JS) | `sudo docker run --rm -v "$PWD":/w -w /w node:24-alpine node --test "tracker-link/*.test.mjs"` |
| Tests (upsert) | `cd scripts && python3 -m unittest -v test_tracker_link` |
| Push a changed script | `python3 scripts/tracker-link.py` → `upserted Rate in Tracker`, then reload the browser |
| Check it is served | `curl -s localhost:8096/web/index.html \| grep -c -i injector` → ≥ 1 |

### "Report a problem" link
Film, series, season and episode pages in Jellyfin web get a "⚠ Report a problem" link (DE "⚠ Problem melden", by the page language) next to the TMDB/IMDb links. It opens `https://report.holy-grail.ch/?type=movie&tmdb=<id>` or `?type=tv&tvdb=…&tmdb=…&season=…&episode=…` (episodes pre-select their episode, seasons and series the series); the report site (Seerr README "Problem reports") resolves it to the library title. No TMDB/TVDB id = no link. Web only, apps and TV have none (phone: open report.holy-grail.ch directly).

- Script: `report-link/report-problem.js`, served by JavaScript Injector from `private.js` (signed-in users only), next to "Rate in Tracker".

| Task | Command (in `Docker/Jellyfin/`) |
|---|---|
| Tests (JS) | `sudo docker run --rm -v "$PWD":/w -w /w node:24-alpine node --test "report-link/*.test.mjs"` |
| Tests (upsert) | `cd scripts && python3 -m unittest -v test_report_link` |
| Push a changed script | `python3 scripts/report-link.py` → `upserted Report a problem`, then reload the browser |

### Rating on TV and phone
Jellyfin's TV and phone apps have only the heart (favourite) and "played"; no app has stars (jellyfin-androidtv `ItemMutationRepository.kt`), and Floppy has no native app.

- Phone: open `https://tracker.holy-grail.ch`, browser menu -> **Install app** / **Add to Home screen**. Floppy is a PWA; its manifest and icons are reachable without sign-in for that (HomeLab-FastPi `Traefik/traefik/dynamic/tracker.yml`, router `tracker-pwa`).
- TV: rate later on the phone; the TV app has no rating.
- Not built: hearts -> Tracker. The webhook events carry no favourite change.

## Home screen sections (2026-10-27)
A Netflix-like home screen for every user. The plugin replaces the home screen wholesale, so the vanilla rows are re-created by it.

| Plugin (IAmParadox27) | Version | Why |
|---|---|---|
| Home Screen Sections | 3.0.3.0 (targetAbi 12.2) | the sections |
| File Transformation | 3.0.2.0 | required: rewrites the served web client in memory, no file on disk changes |
| Plugin Pages | 3.0.2.0 | required: the user's "Modular Home" settings page |

- Repo: `https://www.iamparadox.dev/jellyfin/plugins/manifest.json` ("IAmParadox27"). The nightly "Update Plugins" task (04:43) updates them like the other plugins.
- Config: `/config/data/plugins/configurations/Jellyfin.Plugin.HomeScreenSections.xml` (600). It holds the **Sonarr and Radarr API keys** (full keys: the arrs have no read-only key), not in git. Admins see them in Dashboard -> Plugins -> Home Screen Sections.
- Set by `scripts/home-sections.py` (idempotent, `--dry-run`, never prints keys; tests `python3 -m unittest test_home_sections`). Rerun after changing the order or rotating an arr key. `--check` → `all N users ok` (what every user actually gets).

Groups (owner 2026-10-29): the wide-card rows and the My List band divide the home into groups. Order = `home-sections.py` `ORDER` (plugin rows) plus `home-layout.js` `LAYOUT` (where our rows go).

| # | Row | Shows |
|---|---|---|
| 1 | Continue Watching (`ContinueWatching`) | as vanilla |
| 2 | Next Up (`NextUp`) | as vanilla |
| 3 | Coming soon / Demnächst (injector, `HssComingSoon`) | Upcoming Shows + Upcoming Movies in one row: one card per series (its next episode, `S03E05 · Wed 11 Nov`), films `Movie · <date>`; soonest week first, most popular (TMDB) first within a week; in the library = link to its Jellyfin page, else the details overlay |
| 4 | My List ♥ (`MyList`) | the user's favourites (♥) as a tinted full-width band with compact posters (divider) |
| 5 | Recently Added Movies (`RecentlyAddedMovies`) | vanilla "Latest" for Movies |
| 6 | Recently Added Shows (`RecentlyAddedShows`) | vanilla "Latest" for Shows |
| 7 | Studios / Studios (injector) | divider; big studios (`MAJOR_TIER` in `studio-logos.py`) always, the other `MAJOR_STUDIOS` only with 2+ titles the user can see; each film under one studio, most films first, max 20; white logo on a dark card (name without logo), film count in the corner |
| 8 | Recently Watched Movies / Kürzlich angesehene Filme (injector) | films played to the end in the last 60 days, newest first, max 20 |
| 9 | Recently Watched TV Series & Collections / Kürzlich angesehene Serien & Filmreihen (injector) | series watched completely (every regular episode with a file; specials and unaired ignored), last episode in the last 60 days; film collections with every film played, last one in the last 60 days; newest first, max 20 |
| 10 | Networks / Sender (injector) | divider; well-known networks only (`NETWORKS` in `studio-logos.py`: global streamers, major US/UK/DE/CH broadcasters, Crunchyroll), each series under one network, most series first, max 20 |
| 11 | Because you watched X / Weil du X geschaut hast (injector, `HssBecauseYouWatched`) | unwatched films and series similar to X (`/Items/X/Similar`, the user's library); X = a new random pick on every home load |
| 12 | Hidden Gems (`HiddenGems`) | rated 7.5+ (IMDb rating), not watched yet |
| 13 | Movie Genres / Film-Genres (injector) | divider; film genres, most films first, max 20; name over a duotone backdrop (best rated film of the genre) |
| 14 | Finish These Collections (`FinishTheseCollections`) | started collections, closest to done first |
| 15 | Collections (`CollectionsSection`) | film collections |
| 16 | Series Genres / Serien-Genres (injector) | same as Movie Genres for series; closes the page |

- Layout script `home-placeholders/home-layout.js`, JavaScript Injector entry "Home layout": hooks into `empty-sections.js` (`window.HssHomeExt`: layout, names, hints, skeleton state, row sync with its card markup), so placeholders, skeletons and slots work the same for its rows. Styles: My List band (Jellyfin blue to purple tint, uppercase heading, pink heart, posters about 70 % size; phone 27vw; `MyList` view mode Portrait, set by `home-sections.py`), a hairline above each wide-card row.
- Because you watched: seed pool = played films, completely watched series and series with a played episode (3 requests, cached 10 min); weight liked x4 (favourite, thumbs up or rating 7+) and watched in the last 30 days x2; never the previous seed again (`localStorage` `hss-byw:<user id>`); a seed with fewer than 3 unwatched similar titles is replaced (3 tries). Replaces the plugin row: films only, the last 15 played, no preference for liked titles.
- Coming soon: the plugin's two Upcoming results (`/HomeScreen/Section/UpcomingShows` and `UpcomingMovies`, the user's session; they answer while the sections are switched off), cached per user in the browser (shown up to 6 h, refreshed after 10 min). Popularity: `scripts/upcoming-popularity.py` reads the Sonarr/Radarr calendars (next 100 days; like the plugin only monitored entries without a file, so the TV list `Coming soon` from `coming-list.json` drops a downloaded film the way the web row does, 2026-12-16, check `jf.coming-not-downloaded`), asks Seerr for each title's details (popularity, overlay data) and writes the injector entry "Home upcoming" (`window.HssUpcomingPop` + `window.HssUpcomingInfo` with the provider ids and details id, no keys in the browser) and `coming.json` (details overlay); runs after the studio logos (`jellyfin-studio-logos.service`, 04:38; `--dry-run`). Date as before: `Wed 11 Nov` / `Mi., 11. Nov.`, year only when not this year.
  - Card click: in the library (earlier seasons, the film) = Jellyfin's details page (`#/details?id=…`; desktop link, TV item button). Match: the arr's TMDB / TVDB / IMDb ids (`window.HssUpcomingInfo`, written by `upcoming-popularity.py`: the plugin's items carry only Sonarr/Radarr ids) against the user's library `ProviderIds`, same type; by name only when no ids are known. Not in the library = the details overlay (below), without request buttons (already in Sonarr/Radarr). The library list is loaded once per 10 min with the user's session.
  - Next episode: the series' soonest upcoming episode (`IndexNumber`), whatever order the plugin sends.
  - The plugin returns at most 16 upcoming episodes: a series dropping more than that in a month pushes later series out.
- Public path: Cloudflare caches `/web/*` files. File Transformation rewrites them but keeps the original ETag, so a cached copy revalidated to 304 forever and public users kept a pre-plugin bundle ("Modular Home" errored, home vanilla; 2026-10-27). Fix in HomeLab-FastPi `Traefik/traefik/dynamic/jellyfin.yml` (router `jellyfin-web` drops If-None-Match/If-Modified-Since). Still stale: Cloudflare → Caching → Custom Purge the `/web/` URL.
- Off on purpose: My Media (library tiles; removed 2026-10-28, owner: the nav buttons above do the same), Watch Again (removed 2026-10-27, owner), Starring and Directed by (removed 2026-10-28, owner), By Studio (2026-10-29, owner: duplicates Studios), the plugin's Because You Watched and Upcoming Shows/Movies (2026-10-29, replaced by our rows; the arrs stay configured), Jellyseerr Discover / Trending / My Requests, Genre, Decade, and every other section.
- Empty sections stay visible: heading plus a grey one-line hint (English, German if the UI language is German). HSS itself hides empty sections.
  - Script `home-placeholders/empty-sections.js`, JavaScript Injector entry "Empty home sections" (signed-in users). It reads the user's enabled sections (`/ModularHomeViews/UserSettings`, in config order: `home-sections.py` stores them sorted) and the names (`/ModularHomeViews/Sections`), adds a placeholder where a section is missing or empty, and removes it when the section fills. No HSS markup = does nothing.
  - Recently Watched Movies + TV Series & Collections: same script, built in the browser with the user's own session (`/Users/<id>/Items`), Jellyfin's own card markup, right after Recently Added Shows, where Watch Again used to sit (`RECENT_AFTER`, films first), locked like the rest (no user setting). Not via HSS `RegisterSection`: the plugin would POST user ids, unauthenticated, to a path on the public URL. Shows a finished title on the next home load (refreshed in the background after 60 s).
    - Queries: played films and played episodes (`IsPlayed`, `SortBy=DatePlayed`), all collections; then one `Ids=` request for the candidate series (their `UnplayedItemCount`), only if one has unwatched episodes the unwatched specials (`ParentIndexNumber=0`) and unaired ones, and one `Limit=1` request per fully watched collection (the API has no multi-parent filter). 3 requests with nothing played.
  - Studios, Networks, Movie Genres, Series Genres (2026-10-28, like Seerr's Discover): same script, user's own session, 4 requests (`UserViews`, films and series with `Fields=Studios,Genres`, one `Ids=` request for the logo tags). Genre click = Jellyfin's own list (`#/list?genreId=…`, `parentId` = the Movies or Shows library). Studio/network click = our own full-screen list of exactly that card's titles (`openList`, one `Ids=` request with the user's session, sorted by name; Escape / TV back / × closes, picking a title opens it; TV: focus stays inside). Jellyfin's studio page is not used: it would also list the titles counted under a bigger studio. Only what the user can see, sorted by title count.
    - One card per title (owner 2026-10-28): `MAJOR_STUDIOS` / `NETWORKS` are in precedence order (bigger first), aliases grouped into one card (Warner Bros. Pictures + Entertainment + Animation = "Warner Bros."). A title counts only for its first listed studio/network (Harry Potter: Warner Bros., not 1492 Pictures or Heyday; a Pixar film with Walt Disney Pictures: Pixar; Marvel Studios and Lucasfilm also come before Walt Disney). Titles without a listed one are not in the row. Matched by TMDB id; the TMDB name only for a title whose TMDB lookup failed (e.g. the Harry Potter Collection item, a TMDB collection id). Placed by `home-layout.js` (`LAYOUT`) as dividers between the groups.
    - Logos: `scripts/studio-logos.py` (user timer `jellyfin-studio-logos.timer`, 04:38 in the maintenance window, after the library scan). It asks Seerr (its built-in TMDB access, no own key, nothing in the browser) for each new title's companies and networks, downloads TMDB's white logo (`w500_filter(duotone,ffffff,bababa)`, like Seerr) once and stores it as the studio's **Logo** image in Jellyfin (same origin, scaled and cached by Jellyfin). Logos without a transparent background are skipped (they would be a white box). It also writes the injector entry "Home networks" (`window.HssNetworks`: Jellyfin keeps networks and production companies in the same Studios list). The entry also holds `window.HssStudios`; both are the cards with their Jellyfin studio ids in precedence order. Lists: `MAJOR_STUDIOS` and `NETWORKS` at the top of the script; small studios and stations (e.g. 30 Japanese local TV stations of one anime) stay out. Add one: id from themoviedb.org/search/company (or /network), rerun the script. Every film and series is looked up once (cached). A changed list reloads the browser-cached rows on the next home load. Lookups cached in `~/.cache/jellyfin-studio-logos.json` (delete it to look everything up again). `--dry-run` shows what it would do; tests `python3 -m unittest test_studio_logos`.
    - Genre colours: fixed per genre (`GENRE_COLORS`, German names mapped), unknown genres get a stable spare colour. Duotone in CSS (greyscale backdrop × light colour, lightened with the dark colour).
  - Speed and no jumping:
    - Every enabled row has its slot from the first paint: a section that has not answered yet shows a skeleton row of its card shape (portrait/landscape from the catalogue) instead of the hint, so rows fill in place instead of popping in. The script sees a plugin section answer through the browser's resource timing (nothing patched); an answer counts when it started after this home load's section list request (`/HomeScreen/Sections`), also when the script draws long after it (2026-11-15: empty rows stayed grey skeletons for 4 s, then the page jumped up); a section that answered with titles (answer over 200 bytes; an empty one is under 100) keeps its skeleton until the plugin has drawn them, so no "Nothing here yet" flash on a slow row; a section that answered empty on the last load (remembered in the browser cache below) shows its hint until it answers, not a skeleton that collapses; after 4 s a missing section shows its hint. Once the plugin has listed its sections, a section it left out shows its hint at once (no skeleton, no late jump).
    - No spinner at the bottom: with pagination on (fresh page hash, see below) the plugin asks for page 2 whenever the page is scrolled to the very bottom, shows a spinner under the last row and pins the scroll until the empty answer arrives (the reported flicker). Page 1 already holds every section (14 < 30), so the script marks the plugin's paging finished (`HssPageMeta.Finished`) as soon as page 1 holds fewer sections than a page: no page-2 request, no spinner.
    - Coming soon has a skeleton slot until its data is there (or paints at once from the browser cache); the plugin's Upcoming rows are off, so no raw episode cards flash.
    - Our rows (recently watched, studios, networks, genres) and the section list are cached per user in the browser (`localStorage` `hss-home:<user id>`): the home paints at once from the last load and reloads in the background (section list and watched rows after 1 min; studios/networks/genres after 24 h), repainting only what changed. The layout (section list) and studios/networks/genres paint from the cache at any age, watched rows only up to 10 min (older: skeleton until reloaded). Without a cache the layout is drawn as soon as the section list is there (2 small requests), every row in its final slot, the slower rows as skeletons (2026-11-15: before, ~15 rows were inserted at once 2.5 s later, above visible content). Not a nightly server-side preload: that would store everyone's watch data on the server and need an admin key; the browser cache keeps it per user and fresh.
    - Measured 2026-10-28 (LAN, owner): before, plugin rows appeared one by one 4.0-5.1 s after navigation and our rows at 6.6 s (page jumped as each arrived); after, a reload paints every slot at 1.1 s and the slow plugin rows fill their skeleton by 1.4-1.6 s; first-ever load: all slots at 4.7 s.
    - Remaining delay: 5 of the 15 plugin requests per home load wait about 1.1 s on the public path (direct to Jellyfin they take < 0.3 s). Cause: the fastpi Beefy-Waker gate (Traefik `forwardAuth` on every Jellyfin request) runs Python's `ThreadingHTTPServer` with the default listen backlog of 5, so a burst of parallel requests gets SYNs dropped and retried after 1 s. Fix belongs in HomeLab-FastPi (`Docker/Beefy-Waker/app/waker.py`: `request_queue_size` 64).
  - Leaving the home (fixed 2026-10-29): Jellyfin calls `pause()` on every `.itemsContainer` in the home tab, unguarded. One plain div of ours there (Top 10 rows, skeletons) threw `t.value.pause is not a function`: React error panel, Favourites tab never loaded, logo/Home dead, TV home button gone (`noHomeButtonHeader` stuck). Rule: our rows use no plain `.itemsContainer` (Top 10: `hssTopScroll`); skeletons get no-op `pause`/`resume`, `pausable()` stubs any other on every pass. The placeholder logic counts a `hssTopScroll` with cards as filled (2026-10-29 03:30 to 04:05 each Top 10 row got a second "Nothing here yet" row and the rows after Top 10 Movies jumped to the top of the home).
  - DOM changes are handled once per frame (`requestAnimationFrame`), not once per change: a home visit fired ~800 observer calls, ~400 ms of script; now ~120 ms.
  - TV layout (Samsung app): its clock changes the page every second, so the script runs at the latest 2.5 s after the first change instead of waiting for silence.
  - Push a changed script: `python3 scripts/home-placeholders.py` → `upserted Empty home sections` + `upserted Home layout`, then reload (browser Ctrl+Shift+R, Samsung app: close fully). No restart.
  - Tests: in `home-placeholders/` `sudo docker run --rm --network host -u $(id -u):$(id -g) -e npm_config_cache=/tmp/npm -v "$PWD":/w -w /w node:24-alpine sh -c "npm ci && node --test"`; upsert, order, popularity: `cd scripts && python3 -m unittest test_home_placeholders test_home_sections test_upcoming_popularity`.
- Locked for all users, current and new (`home-sections.py`):
  - Server-side: `AllowUserOverride` off globally and on every section. The plugin then ignores the user's "Enable Modular Home" pref and their section ticks; Plugin Pages drops the "Modular Home" menu entry. Each user also gets `useModularHome=true` (display prefs `usersettings`/`emby`).
  - Hidden only (cosmetic, injector script `lockHomeSettings`): the 10 "Home screen section" pickers in Settings → Home. They do nothing under Modular Home. "Hide watched content", library order and folder groups stay.
  - Exception: the four rows Top Classics & gems and Top Intriguing (series, movies) can be hidden per person in Settings → Home ("Tabs and home rows").
  - Pagination on, 30 sections per page (`LazyLoadEnabled`, `NumSectionsPerPage`): the client sends a fresh page hash per home load, so new watch history shows on the next load. Without it the plugin reuses one section list per user while the home is opened within the hour.
- Coming soon data: Jellyfin calls `http://192.168.1.102:8989` / `:7878`, beefy's own published ports (DNAT bridge to bridge, no firewall rule, no shared network).

| Client | Shows the sections |
|---|---|
| Web, Jellyfin Android / iOS app (load the server's web client) | yes (force-reload once) |
| Samsung TV (Tizen) app | no: it bundles its own jellyfin-web in the app package (jellyfin-tizen builds, installed with Apps2Samsung), so File Transformation and injected scripts never reach it; vanilla home, no Popular pages (upstream design, not re-checked on the TV) |
| Android TV app, Swiftfin, Infuse (native) | no, vanilla home |

| Task | Command (in `Docker/Jellyfin/`) |
|---|---|
| Studio logos + Moonfin studio cards | `python3 scripts/studio-logos.py && bash scripts/backup-config.sh studio-cards && python3 scripts/studio-cards.py` (both `--dry-run`); timer install: `cp systemd/jellyfin-studio-logos.* ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now jellyfin-studio-logos.timer` |
| Library options | `python3 scripts/library-options.py` (`--check`): automatic movie collections on the Movies library (franchises become BoxSets, e.g. Harry Potter Collection; a set can match the wrong TMDB collection by name, e.g. LOTR got 1173608 "The Making of …" instead of 119, fixed 2026-10-30 (`../CUSTOMIZATIONS.md`); since 2026-11-16 `scripts/collection-ids.py` puts every franchise set on the TMDB collection all its members name (nightly in `jellyfin-studio-logos.service`, `--dry-run`, `--check`, tests `test_collection_ids`), e.g. X Collection 1083423 "X-Deal" → 950289; check `jf.franchise-collection-ids`); after adding films a library scan creates them; tests `python3 -m unittest test_library_options` in `scripts/` |
| Check | `../_global/scripts/post-update-check.sh Jellyfin` (ids `jf.plugin-home-sections`, `jf.home-sections-*`; `../CUSTOMIZATIONS.md`) |
| Rollback | stop jellyfin, remove `/srv/appdata/jellyfin/data/plugins/{Home Screen Sections,Plugin Pages,File Transformation}_*`, start. Pre-change backup: `/srv/appdata/jellyfin-pre-hss-2026-10-27.tgz` (root, 600) |

## Popular movies and shows (2026-10-29)
What streams in Switzerland right now, the best rated classics and the best rated current titles (3 tabs, "Tabs and home rows" below). Every title is shown; a title not in the library can be requested only when a suitable release exists. Nothing is downloaded automatically; a user's button press makes a normal Seerr request.

| Where | What |
|---|---|
| Top bar (desktop), app drawer (phone), header buttons next to search (TV layout) | two entries, library order: **Popular movies** / **Beliebte Filme**, **Popular shows** / **Beliebte Serien** (drawer 📈 for both; TV icons `movie` / `live_tv`) → page under the header (injector overlay, Escape / TV back / × / any nav link closes, the logo too). While open its entries are selected (`Mui-selected` / `navMenuOption-selected`, `aria-current`) and Jellyfin's own selected entry (Home) loses its look via `body.hssPopularOpen` CSS (survives React re-renders); close restores it |
| Page | title = the entry, then the tabs **Popular** · **Classics & gems** · **Intriguing** (DE Beliebt · Klassiker & Geheimtipps · Spannend; Popular open first), then the open tab's rows: Top (20), one per service, genre rows, region rows ("Tabs and home rows"). A tab's rows come from the backend (`GET /hss-popular/tabs`, once per 10 min per tab); while it loads its Top row shows from the injected data with "Loading…" |
| Row ids | `tab-<tab>-<kind>-top`, `tab-<tab>-<kind>-service-<provider>`, `tab-<tab>-<kind>-genre-<key>`, `tab-<tab>-<kind>-region-<key>` (tab `popular` / `classics` / `intriguing`, kind `movie` / `tv`) |
| Home | 6 rows, the Top of every tab: **Top Switzerland: Series**, **Top Classics & gems: Series**, **Top Intriguing: Series** after Recently Added Shows; **Top Switzerland: Movies**, **Top Classics & gems: Movies**, **Top Intriguing: Movies** after Recently Watched TV Series & Collections (DE Top Schweiz / Top Klassiker & Geheimtipps / Top Spannend: Serien / Filme; slots via `window.HssExtraRows` in `empty-sections.js`, ids `TopShows`, `ClassicsShows`, `IntriguingShows`, `TopMovies`, `ClassicsMovies`, `IntriguingMovies`); a row is built only in its slot or after its anchor, never before they exist (2026-11-15: Top 10 Movies landed at the top of the home for a moment). Replaced 2026-11-30: Top 10 Shows / Movies in Switzerland, Intriguing shows, Horror & thriller series |
| Card | Netflix look: big outlined rank number (outer outline only: fill in the page colour #101010, override with `--hss-rank-bg`), the poster covering a quarter of it (#10 almost not), TMDB poster, German poster/title in a German UI. In the library = normal card, opens the Jellyfin item. Not in the library: the poster (a button) opens the details overlay. Release found = dimmed, `1080p`/`2160p`, buttons **🌙 Download tonight** (Can wait, night download, second line "lower electricity cost") and **⚡ Download now** (`download-now` tag, "daytime electricity price"); German cards "Heute Nacht laden" / "Jetzt laden", the overlay "Heute Nacht herunterladen" / "Jetzt herunterladen" ("günstigerer Strom" / "Tagesstrompreis"); on cards the second line shows only on posters ≥ 150 px (container query), phones show the main line only; TV layout: icon-only 🌙 / ⚡ (the labels did not fit the TV poster width), the row title shows what they mean, the full hint stays in the accessible label; the page remembers the poster size per window width, so a repeat open sets it before attaching the page (one layout instead of two; 6× CPU TV test: freeze on open 0.9 s → 0.55 s); after the request the state (🌙 / 🔍 / 📅 / ⬇️ from `request-state.json`). Series: 🌙 / ⚡ open the season choice ("Seasons and parts" below), the card then says `✓ 2 requested` while other seasons are still open. No release = greyscale with a bold red diagonal banner across the poster, **Not able to download** / **Nicht herunterladbar**, buttons disabled, hint "checked 29 Oct · rechecked daily" (not in the allow-list, so the backend refuses it too); not checked yet = dimmed, no banner, buttons disabled, hint "not checked yet" / "noch nicht geprüft". Rank numbers only on Top and service rows; genre and region rows are plain posters (`hssTopNoRank`) |
| Size | ≥ 700 px wide: posters as wide as Jellyfin's own portrait cards (Hidden Gems), same breakpoints (`fitPoster`, e.g. 200 px at 1920, 238 px at 2560); rows scroll. Narrower (phone): 7rem default, scrolls |
| Updates | sidecar `popular` (python base image, code mounted read-only from `./popular`): nightly auto-update since 2026-11-11 (`_global/auto-update.conf`, check `/hss-popular/health` locally and through `jellyfin.holy-grail.ch`, then `post-update.d/Jellyfin.sh`); Jellyfin itself stays notify (local build) |

### Details overlay (2026-10-29)
A Jellyfin-like details page on top of the page, for titles not in the library. Script `home-placeholders/details.js`, injector entry "Title details" (`window.HssDetails`), used by `popular.js` and `home-layout.js`.

| | |
|---|---|
| Opens from | Popular pages and Top 10 rows: non-owned cards (release found or not), with the card's 🌙 / ⚡ buttons and states (same `/state` refresh after a press). Coming soon: titles not in the library, no buttons |
| Shows | backdrop, poster, title, year, genres, runtime (series: seasons, minutes per episode), CH certification, overview (UI language, else English), scores (films: IMDb, Rotten Tomatoes critics + audience, TMDB; series: Rotten Tomatoes + TMDB), cast top 10 with photo and role, IMDb (`tt…` only) and TMDB links, trailer |
| Data | precomputed by `scripts/tmdb_details.py` from Seerr (en + de details, `ratingscombined` for films, `/tv/{id}/ratings` for series): `popular.py` keeps it in its weekly details cache and writes `/srv/appdata/jellyfin-popular/details.json` (every listed title not owned); `upcoming-popularity.py` writes `coming.json` (every calendar title). Trailers: YouTube Trailer/Teaser of the en and de answers, at most 5 per language; the browser orders Trailer first, then UI language, then English, larger first |
| Backend | `GET /hss-popular/details?id=<opaque id>`: only ids of the two sidecars (`?id=` and nothing else, 16-64 chars), never a TMDB id, so no open TMDB proxy; Coming-soon and details ids are never requestable (`/request` reads only `allow.json`). Same Jellyfin `/Users/Me` check, `Cache-Control: no-store`, 60 per user per minute (own budget, not the 10 POSTs), sidecar older than 9 days = 404. Unknown id or error: minimal overlay (poster, title, year, buttons) |
| Trailer | click to play: TMDB backdrop + play button, nothing from YouTube before the click (also no focus-trapping iframe on a TV); then `youtube-nocookie.com/embed/<key>?enablejsapi=1&origin=…` (key `^[A-Za-z0-9_-]{11}$`); player error 100/101/150 (IFrame API `onError`) = next trailer; all failed = thumbnail + "Open on YouTube" (new tab) |
| Keys, focus | Escape / Backspace / TV back close only the overlay (the Popular page stays), focus back on the card (found again by its key after a repaint); TV: focus starts on the first button, the overlay is a `focuscontainer`, cast cards are buttons so the row scrolls; phone: one column; any route change closes everything |
| History | no history entry (same as the Popular page). Jellyfin's router (`@remix-run/router` history) keeps its own `idx` in `history.state`; a foreign entry would make its back/forward deltas wrong. Hardware back of the Android app is a route change there: overlay and page close |
| Security | every TMDB text via `textContent`; image paths `^/[A-Za-z0-9_.-]+$` (checked when written and in the browser); external links `rel="noopener noreferrer"`; no key in the browser |

### Play on TV (2026-10-30, everywhere 2026-10-31)
Starts a title on one of the user's TVs (e.g. Moonfin on the Apple TV). Code in `home-placeholders/details.js` (`window.HssPlayTv`, injector entry "Title details").

| | |
|---|---|
| Where | **Title details** (`#/details`): TV icon in the action row right after play/resume, label "Play on TV" / "Auf TV abspielen" from 50em width. **Cards** (Continue watching, Next Up, Recently added, library grids, search, collections, seasons): desktop = TV icon first in Jellyfin's hover overlay (bottom right); touch screens (`hover: none`) = round TV icon top left in the image, tappable. **Episode rows** (season page): TV icon first in the row's buttons. **Player** (`#/video`): TV icon before the settings button = "Continue on TV" / "Auf TV weiterschauen". **Popular pages, Top 10 rows** (owned titles): the same card icon in the poster (desktop hover overlay bottom right, touch round icon top left). **Coming soon**: none (nothing new to watch; the card opens the show). Details overlay: the ▶ Play on TV button, as before. Hidden in the TV layout |
| Which items | Movie, Series, Season, Episode, Video. Not: folders, collections, people, genres, studios, Trending placeholders (`window.HssTrendingHide.items`, also the seasons on a placeholder show's page): they keep their download flow |
| TVs | always the "Play on" menu, also with one TV (no auto-play). `GET /Sessions?ControllableByUserId=<me>`, then only the user's own sessions (`UserId`): active, `SupportsRemoteControl`, not the browser's own device (`ApiClient.deviceId()`); label `DeviceName · Client`, a busy TV shows "now playing: …". None = "No TV online. Open Moonfin on the TV first." |
| Plays | film, episode: from its resume point (`UserData.PlaybackPositionTicks`); series: episode in progress (`/Users/<me>/Items/Resume?ParentId=`), else Next Up, else the first regular episode; season: its episode in progress, else its first unwatched episode, else its first episode; `POST /Sessions/<id>/Playing?playCommand=PlayNow&itemIds=…[&startPositionTicks=…]`. Then "Playing on …" for 4 s |
| Continue on TV | item = the browser's own session (`/Sessions?DeviceId=`), else the id in a direct stream URL; position = `<video>.currentTime` + Jellyfin's `transcodingOffsetTicks` rule (`StartTimeTicks` of a progressive transcode without `copyTimestamps`; HLS and direct play 0). After PlayNow: Jellyfin's back button (else `history.back()`), which stops playback and sends `PlaybackStopped` with the position (checked live: stop report = PlayNow position). Toast "Playing on …" |
| Auth | `Authorization: MediaBrowser Token="…"`: this Jellyfin has `EnableLegacyAuthorization` off, `X-Emby-Token` gets 401 (Play on TV did not work until 2026-10-31) |
| SPA | one MutationObserver, element additions only, batched (120 ms); idempotent (`data-hss-tv` = item id, `-<id>` = no icon), re-adds icons that React grids re-render away, follows a card reused for another item; item types looked up once per id |
| Keys | Escape / TV back close only the menu (focus back on the button); a second press, a click elsewhere, scrolling or any URL change closes it; the card link is not followed. The studio list stays open on a TV icon (`empty-sections.js`) |
| Not built | "Open remote": Jellyfin's remote page needs its internal playback manager, which an injected script cannot reach; use the cast icon in the header |
| Deploy | `bash scripts/backup-config.sh play-on-tv && python3 scripts/popular-ui.py && python3 scripts/home-placeholders.py`, then reload the browser |
| Tests | jsdom, `home-placeholders/` (command under "Home screen sections"): `play-on-tv.test.mjs` (placements, target resolution, several TVs, Continue on TV position and stop, no duplicates, big grids), `details.test.mjs` "play on TV", `popular.test.mjs` "owned card: the subtle TV icon" + "the TV icon opens the TV picker", `home-layout.test.mjs` "coming soon: no Play on TV". Live check: Playwright with mocked `/Sessions` (fake TVs, PlayNow and playback reports never reach the server), screenshots `claude-mockups.holy-grail.ch/play-on-tv-everywhere/` |

### Remove from Continue watching (2026-10-31)
For a title you are no longer interested in: it leaves Continue watching, nothing else changes. Code in `home-placeholders/continue-remove.js` (injector entry "Continue watching remove").

| | |
|---|---|
| Where | web Continue watching cards: home row (Home Screen Sections `ContinueWatching`), Movies / Shows tab rows (`#resumableItems`). Desktop: crossed-eye icon in the card's hover buttons; phone: own tap target top right in the image. Not in the TV layout |
| Does | `GET /UserItems/{id}/UserData` (old position), then `POST /UserItems/{id}/UserData` `{PlaybackPositionTicks: 0}` with the user's token; the card leaves the row at once, Jellyfin's own refresh follows |
| Undo | toast "Removed from Continue watching" / "Aus «Weiterschauen» entfernt" with Undo for 5 s: writes the old position back, the card returns in its place |
| Unchanged | played, play count, last played date, favourite, My List and other playlists, collections, other users. Next Up keeps the series (keyed by the last played date). A removed episode shows up in web Next Up (that row leaves out episodes in progress) |
| Not "Mark unplayed" | `DELETE /UserPlayedItems` also sets play count 0 and last played empty: a series with only that episode started drops out of Next Up, a rewatched title loses its Watched mark (measured live 2026-10-31) |
| Resume rule (12.4) | Resume = items with `PlaybackPositionTicks > 0`, newest `LastPlayedDate` first; `MinResumePct` / `MaxResumePct` only apply when playback stops |
| Last card removed | the emptied row keeps Jellyfin's heading, so `empty-sections.js` hides it (class `hide` + `data-hss-covered`) while its placeholder shows the heading and hint once; Undo restores the row (2026-11-30: was two headings) |
| Moonfin | own long-press entry "Hide from Continue Watching", see "Moonfin (Moonbase plugin)" |
| Deploy | `bash scripts/backup-config.sh continue-remove && python3 scripts/home-placeholders.py`, then reload the browser |
| Tests | jsdom `home-placeholders/continue-remove.test.mjs`; `cd scripts && python3 -m unittest test_continue_remove_check test_home_placeholders`; live `python3 scripts/continue-remove-check.py` (canary-test only, also in the post-update check `jf.continue-remove-api`) |
| Live check film | the permanent test film *Nosferatu* (1922, TMDB 653, matched by TMDB id, not the remakes); missing → the first real film whose runtime fits, never a failure (a missing film rolled back every Jellyfin update until 2026-11-12). The ok line names it: `ok Nosferatu: …` or `ok fallback film <name> (Nosferatu missing): …`. Missing film = queue watchdog digest line `test film missing` (Movie-Downloads README "Queue watchdog") |

### Sources

| Rows | Source | Terms |
|---|---|---|
| Top 10 Shows / Movies | Netflix Top 10, official weekly per-country list, `https://www.netflix.com/tudum/top10/data/all-weeks-countries.tsv` (country `CH`, published Tuesdays) | public download offered on top10.netflix.com |
| Services, genres | TMDB discover via Seerr (`/api/v1/discover/movies|tv`, `watchRegion=CH`, `watchProviders`, `genre`, `sortBy=popularity.desc`; Seerr's TMDB access, no own key) | TMDB API; streaming availability is JustWatch data via TMDB: credited on the page |
| Netflix rows per season | Netflix lists a show once per ranked season (Lupin Part 1, 3, 4): `popular.py` keeps each title once at its best rank, with that entry's season, and closes the ranks up (fewer than 10 shows is possible: no refill from other sources) | |
| Netflix title → TMDB id | Seerr search, exact title (also original title), most popular of the type; series season from Netflix's season name (`Season 4`, a TMDB season name, `Limited Series` = the only season, else the latest aired). Wrong or missing match: `scripts/popular-overrides.tsv` (`kind<TAB>Netflix title<TAB>TMDB id`) | |

### Tabs and home rows (2026-11-30)
Spec `docs/specs/popular-tabs.md`. Rows built by `scripts/popular_tabs.py`, published by `scripts/popular.py`.

| Tab | Pool | Order |
|---|---|---|
| Popular | streams flatrate in CH on one of the services (TMDB discover via Seerr, watch region CH) | Top: Netflix CH Top 10 (matched titles, their Netflix season), then the next by TMDB popularity in CH, 20 in all; services and regions by popularity |
| Classics & gems | IMDb ≥ 7.5 and ≥ 10,000 votes, released 3+ years ago (series: first air date), minus every Intriguing title | weighted IMDb rating WR = v/(v+m)·R + m/(v+m)·C (m = the vote minimum, C = the tab's mean rating) |
| Intriguing | films IMDb ≥ 6.4 and ≥ 10,000 votes, series ≥ 6.4 and ≥ 5,000; released in the last 3 years (series: last aired episode) | weighted IMDb rating |

| | |
|---|---|
| Rows per tab | Top 20; one per service (`SERVICES`: Netflix, Prime Video, Disney+, Apple TV+, Sky, Play Suisse, Paramount+, blue TV; no Sky films row on any tab, `NO_ROW` in `popular_tabs.py`, it shared most titles with blue TV films) 20, flatrate in CH (Play Suisse from discover); genres (Horror, Documentary, Animation, Kids & Family, Thriller, Crime, Mystery, Sci-Fi & Fantasy, Action, Romance, Comedy, Drama) and regions (Nordic, French, Spanish-language, Swiss & German, Anime, Japanese) 40 each, a title in the first matching genre / region only (Drama last), shuffled once per ISO week; every row but the Top (service rows too) hidden below 8 titles. Series genres from MDBList (TMDB has no horror or thriller for series) |
| Ratings | IMDb rating, votes, genres, language, country from MDBList (`scripts/mdblist.py`): batch lookup `POST /tmdb/movie|show` (200 ids per request), cached per title for 7 days in `~/.local/state/jellyfin-popular-tabs.json` (with each title's CH flatrate providers and a series' last air date, Seerr details, 7 days). Free plan 1,000 requests per UTC day; own cap `POP_MDBLIST_DAILY_MAX` 800, counted in the state (`mdblist.n`, raised to the account's count from `GET /user`); cap reached or 429 = the stage keeps its cached rows. Key `secrets/mdblist.apikey` (buntu, 0600), only in the request URL, never logged |
| Refresh | weekly rotation, one stage per run of `popular.py` (04:39, 22:20): `services` (Top + service rows), `genres`, `regions`; a missing stage first, else the oldest one older than 7 days; a failed stage keeps its cached rows (`tabs: skipped this run`). Measured 2026-11-30 (dry run 2, warm caches): all stages 242 s, 0 MDBList requests |
| Release checks | `POP_SEARCH_MAX` (300) per run in priority order: the 6 Top rows (position by position), then the first 5 of every other row, then the rest; cached as before (no release: next night; found: weekly). About 2,900 titles not owned: most wait for later runs ("not checked yet") |
| Details | TMDB details (overlay, poster, seasons) fetched for at most `POP_DETAILS_MAX` (1,500) titles per run, in the same order; a title without details yet stays off its rows until a later run |
| Published | `window.HssPopular` (injector entry "Currently popular"): the 6 Top rows only (home); `tabs-<kind>-<tab>.json` in `/srv/appdata/jellyfin-popular/` (6 files, rows with item keys + every title once), served by `GET /hss-popular/tabs?kind=&tab=`; `lists.json`: the TV lists ("Native TV" below); `allow.json`, `details.json` for every listed title |
| Home, web | the 6 Top rows (Popular section "Home"); missing titles dimmed with 🌙 / ⚡ and the band, owned = the real item |
| Hide, web | on for everyone; each person unticks Top Classics & gems / Top Intriguing (series, movies) in Settings → Home, block **Suggestion rows on the home** / **Vorschlagsreihen auf der Startseite** (first on the page; Jellyfin's own section pickers stay hidden); Top Switzerland stays. Stored per Jellyfin user, server-side: display preferences id `hss-home`, client `hss`, CustomPrefs `hiddenRows` (comma list of the row ids above), written with the user's own session; browser copy `localStorage` `hss-rows-hidden:<user id>` paints at once, re-read every 5 min. A row hidden before 2026-11-30 (Intriguing shows, Horror & thriller series) is gone, its id dropped |
| Home, Moonfin | Top Switzerland · Shows, Top Classics & gems · Shows, Top Intriguing · Shows after Recently added, the three Movies lists after Rewatch in the default layout (`moonbase.py`); profiles still on the previous default moved; each person hides a row in Moonfin's own home row settings (an own layout stays) |
| Requests | like every row: web = the season choice, TV clip and Moonfin = the listed (latest aired) season; same limits, audit and paths |
| Dry run | `scripts/popular_tabs.py --dry-run [--out FILE]`: every stage at once, nothing changed, overlap report (beefy `~/.cache/claude-work/popular-tabs/`) |

### Seasons and parts (2026-11-30)
Owner 2026-11-30 (spec `docs/specs/popular-tabs.md` "Series requests per season"): on the web a series is requested per season; a season over 30 episodes (One Piece) per part of 25 episodes.

| | |
|---|---|
| Choice | series card or details overlay, 🌙 / ⚡ → dialog "<title>: which seasons?" (DE "welche Staffeln?"): one box per aired regular season (`Season 2 · 10 episodes`), a season over 30 episodes as parts (`Episodes 1–25`, `26–50`, …, the last one shorter); owned / requested / queued ones show their state instead of a box, a failed part can be ticked again; no more boxes than requests left; Escape / TV back / Cancel close only the dialog. Films and cards without a season list (data published before) request at once as before |
| Seasons offered | `popular.py` `offered_seasons`: TMDB seasons ≥ 1 with episodes, aired (no air date before the latest aired season counts as aired), plus the listed season; in `allow.json` (`seasons: [[n, episodes], …]`, `tvdb`, `anime`) and on the card (`ss`) |
| More seasons (2026-11-30, owner D4) | a series in the library keeps its normal card (link to the Jellyfin item) and gets **＋ More seasons** / **＋ Weitere Staffeln** (TV layout: ＋) while a season or part is left to ask; it opens the same choice with only the seasons and parts not in the library and not asked yet (a failed part again) and two buttons 🌙 / ⚡. Fully owned, or the rest on its way: no button. `popular.py` gives such a series an entry `owned: true`, `res: null` in `allow.json` and the card `m` (not `x`); the backend takes it only with a season (`more()`), never on the TV clip or Moonfin paths (`allow()`, `allow_index()`). No release check for these seasons (as for the other seasons of the choice) |
| Season | one Seerr request `seasons: [n]` per season, as the person (same attribution, limits, audit, `origins.json`) |
| Part | the sidecar has no Sonarr key: it checks the part (entry id, offered season, index within `ceil(episodes / 25)`), reserves the request and writes one JSON into `/srv/appdata/jellyfin-popular-chunks/` (`/chunks`, audit `queued`); the user path unit `jellyfin-chunks.path` starts `scripts/sonarr-chunks.py` (as buntu, Sonarr key from Sonarr's `config.xml`): record checked against `allow.json` again, series added to Sonarr as Seerr would add it (Seerr's `settings/sonarr`: profile, root folder, tags, series type; anime = TMDB keyword 210024 → anime profile/folder/type) with every season and episode unmonitored (`addOptions.monitor: none`, `monitorNewItems: none`); once Sonarr finished the add (`addOptions` gone) the series is monitored again (Sonarr's `monitor: none` also unmonitors the series), then exactly the part's episodes (by episode number in Sonarr's season) monitored (`PUT /episode/monitor`) and searched (`EpisodeSearch`, episodes without a file; 25 episode searches took over 10 min on 2026-11-30). A part episode without a release at that search is picked up later by RSS; nothing else is monitored: a new episode of an existing season comes in with that season's monitored flag (unmonitored; Sonarr `RefreshEpisodeService.GetMonitoredStatus`), a new season follows `monitorNewItems: none`. A series already in Sonarr (Seerr's season request, an earlier part) is never changed or unmonitored: only the part's episodes are monitored and searched (⚡ adds the tag) ⚡ adds Sonarr's `download-now` tag to the series (as `request-tags.sh` does), 🌙 waits for the night like any Can wait download |
| Result | `/srv/appdata/jellyfin-popular/chunks.json` (buntu, 0644): per part `requested` / `owned` / `failed` + why (e.g. "Sonarr has no episodes 176-197 of season 21": Sonarr numbers by TVDB, the parts by TMDB); the card state reads it. A failed part asked again by the same person within 7 days is not charged twice (audit `queued: retry, not charged`). Nightly `sonarr-chunks.py --refresh` (in `jellyfin-popular.service`) marks a part owned once every episode has a file |
| State | `GET state`: a series entry is `requestable` while any offered season or part is, plus `requested` (how many are on their way), `seasons` (`"n": {state, badge}`) and `chunks` (`"n:i": {state}`) for the ones that are not requestable; badges per series from `request-state.json` |
| Not offered | TV clips and Moonfin: no choice, the listed season as before. A partly downloaded big season: Seerr shows it partly available, the other parts stay open |

| Task | Command (in `Docker/Jellyfin/`) |
|---|---|
| Install | `sudo install -d -o buntu -g 65128 -m 2775 /srv/appdata/jellyfin-popular-chunks && cp systemd/jellyfin-chunks.* systemd/jellyfin-popular.service ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now jellyfin-chunks.path`, then `sudo docker compose up -d --no-deps popular` (mount + `POP_CHUNK_DIR`) and `python3 scripts/popular-ui.py` |
| By hand | `scripts/sonarr-chunks.py` (`--dry-run`: what it would do, queue kept; `--refresh`); log `journalctl --user -u jellyfin-chunks.service` |
| Undo a part | Sonarr: unmonitor the part's episodes (Series → season → episodes), remove its queue items; the `chunks.json` line stays until the next request of that part |
| Tests | `cd scripts && python3 -m unittest test_popular test_sonarr_chunks`; `cd popular && python3 -m unittest test_app test_facade` (`SeasonPicker`, `MoreSeasons`); JS `popular.test.mjs` ("season choice …", "More seasons …") |

### Release check (never grabs)

| | |
|---|---|
| Scope | only the listed season of a series is checked (Netflix's season, else the latest aired); the season choice also offers the other aired seasons without their own check (owner 2026-11-30) |
| How | Prowlarr search only (no Radarr/Sonarr entry, no download): NzbPlanet, NZBgeek by IMDb id / TVDB id + season, then Knaben by name; first suitable release wins. Treasure Maps is not used (night-search budget) |
| Suitable | 1080p or 2160p; no CAM/TS/TC/screener; ≥ 1.5 GB film, ≥ 0.3 GB episode, ≥ 1 GB season pack; a dub without the original audio is refused (a language tag other than the original without DL/DUAL/MULTI); torrents ≥ 1 seeder; name search: name must start with the title + year (±1) / season |
| Throttle | ≤ `POP_SEARCH_MAX` (300) searches per run, `POP_SEARCH_DELAY` 2 s apart, in priority order (Top rows, then the first 5 of every row, then the rest; "Tabs and home rows"). A check is cached per title and shared by every row it is in; what the budget leaves unchecked is checked a later run (22:20 / 04:39) |
| Errors | one title failing (Seerr/TMDB error, timeout) is skipped for this run and keeps its cached details, so its button stays; more than 20 % of the lookups (at least 4) failing = the run fails and the published lists and allow-list stay as they were. fastpi alerts `JellyfinPopularFailed` (success 0) and `JellyfinPopularStale` (no run for 2 days), HomeLab-FastPi `Docker/grafana/prometheus/rules/jellyfin-popular.yml` |
| Cache | `~/.local/state/jellyfin-popular.json`: no release → again the next night (20 h), found → weekly, owned → never; a title whose release shows up flips to the buttons on that run; lists and TMDB details rebuilt weekly. Search budget used up: a found title keeps its old check date; not re-checked for 14 days = no longer offered |
| Metrics | `~/.local/state/jellyfin-popular.prom` (atomic, every run incl. failure, not `--dry-run`): `jf_popular_last_run_timestamp_seconds`, `jf_popular_last_run_success` (1/0), `jf_popular_errors` (titles skipped this run), `jf_popular_items{list}`, `jf_popular_items_available{list}` (release found or owned; lists `home-shows`, `home-movies` (Top Switzerland), every tab row `tab-<tab>-<kind>-…`), `jf_popular_searches_total`, `jf_popular_mdblist_requests` / `jf_popular_mdblist_limit` (MDBList account, today); fastpi `beefy-idle-pull` copies it |
| Schedule | user timer `jellyfin-popular.timer` 04:39 (maintenance window) and 22:20 (only when beefy is awake for night downloads; never wakes it). Netflix list fetched only when a new week is due (Tuesday) |

### Requests: backend and threat model

Any signed-in Jellyfin user may press a button; no Seerr login or `streaming-requesters` group needed (owner's choice: the page is meant to download for everyone).

| | |
|---|---|
| Endpoints | `POST request`, `POST tv-code` (Code for TV, see "Samsung TV: sign in with a one-time code"), `GET state`, `GET details?id=` (overlay, see above), `GET tabs?kind=movie|tv&tab=popular|classics|intriguing` (a Popular page tab: same Jellyfin check, own 60 per user per minute, file older than 9 days = 404), `GET health` |
| Path | `https://jellyfin.holy-grail.ch/hss-popular/` → fastpi Traefik (`HomeLab-FastPi` `Docker/Traefik/traefik/dynamic/jellyfin-popular.yml`: jellyfin-wake, rate limit, secure headers) → container `jellyfin-popular` (`popular/app.py`, python alpine, uid 65128, read-only, no caps, 128 MB (the tab files and details of about 3,000 titles in memory), port 8097 answers only fastpi: DOCKER-USER) |
| Who | the caller's own Jellyfin token (`X-Emby-Token`) checked with Jellyfin `/Users/Me` (cached 30 s); invalid, an API key (no user) → 401, disabled user → 403 |
| What | body `{"id", "mode": night|now, "check", "season", "chunk"}` only (season and part optional, see "Seasons and parts": only a season of the entry's `seasons` list, a part only of a season over 30 episodes and within its bounds, else 403; no season = the listed one). `id` = opaque random entry id from the current allow-list `/srv/appdata/jellyfin-popular/allow.json` (written by `popular.py`: kind, TMDB id, the season shown, the found resolution). Unknown/tampered id → 403; any other field (tmdb, season, title …) → 400; list older than 9 days → 403; entry without a found release → 403; owned / requested / declined in Seerr → 409 |
| Limits | each season and each part counts as one request (films: one); 10 requests per user per 7 days (`POPULAR_LIMIT`, `POPULAR_DAYS` in `.env`; the button shows "Limit reached"); Jellyfin administrators (`Policy.IsAdministrator`, read with the Jellyfin sign-in check) have no per-user limit (page `left: null`, Moonfin quota `limit: 0`), their requests still count toward the daily cap; 30 per day for everyone (`POPULAR_DAILY_MAX`, a day = midnight to midnight Europe/Zurich; used up = buttons off with "Today's requests for everyone are used up"), 10 POSTs per user per minute, body ≤ 2 KB, JSON only, `Origin` must be `https://jellyfin.holy-grail.ch`. Counted in `/srv/appdata/jellyfin-popular-state/state.db` (SQLite, rows older than 30 days pruned): the check and a reservation are one step, so parallel presses cannot pass a cap; a failed Seerr call gives the slot back |
| As whom | Seerr API key (`secrets/popular/seerr.apikey`, buntu:65128 0640) with `X-Api-User` = the caller's own Seerr account: found in this order (audit `match`): 1. `jellyfin`: Seerr's Jellyfin link (`jellyfinUserId`); 2. `subject`: the one Seerr account without a Jellyfin link whose Holy Grail sign-in has the same OIDC subject as the Jellyfin user's (stable when an Authentik username changes; map `identity.json`, see Identity map); 3. `name`, fallback only for Seerr accounts whose subject is not in the map yet: the one Holy Grail sign-in (`GET /user/<id>/settings/linked-accounts`, cached 5 min) with the Jellyfin user name, logged `attribution by name fallback`. Used only when it may request the kind (ADMIN, REQUEST or REQUEST_MOVIE/REQUEST_TV) **and** is auto-approved for it (ADMIN, AUTO_APPROVE or AUTO_APPROVE_MOVIE/TV), so nothing waits for approval; Seerr then counts it in that user's own quota (none set). Else (no account, two accounts with the name, no request right, no auto-approve) the local Seerr user **Jellyfin popular** (`jellyfin-popular`, permissions 160 = REQUEST + AUTO_APPROVE, random unused password, local login is off; created on first use) requests, and the audit + `origins.json` keep the real person. Permissions are never changed here. Tags: only `download-now` for ⚡ |
| Audit | `/srv/appdata/jellyfin-popular-state/audit.jsonl` (uid 65128, rotated at 1 MiB, 3 old files `.1`–`.3`): signed-in callers only: time, Jellyfin user + id, entry id, title, mode, decision, Seerr user, `via` (`linked Seerr user` / `service user: no Seerr account` / `service user: ambiguous Seerr account` / `service user: sign-in accounts unreadable` / `service user: linked Seerr user may not request` / `service user: linked Seerr user not auto-approved`; `seerrVia` when the line's `via` is `moonfin`/`tv`), `person` (the matched Seerr account), `match` (`jellyfin` / `subject` / `name`), `source` (`jellyfin` page / `moonfin` / `tv`), request id. Unauthenticated, wrong-origin, non-JSON and oversized hits get no line: counted per day and reason in `state.db` (`rejects`) and one stdout line `refused …` per minute at most (`docker logs jellyfin-popular`). Tokens are never logged |
| Server | 16 worker threads + 32 queued connections (more are closed at once; `pids_limit` 64), 10 s socket timeout (slow or silent clients are dropped), Content-Length checked (invalid → 400), Seerr/Jellyfin calls 8 s; a request holds only its own user's lock, so a slow Seerr blocks nobody else |
| Accepted | the backend is reachable from the internet (no Authentik on `/hss-popular/`, Jellyfin apps have no SSO) and holds Seerr's admin API key (Seerr has no scoped keys): high-value, so the pre-auth surface is health + refusals only. A user can spend their own 10 requests on listed titles; an admin removes or declines in Seerr as usual (declined titles stay refused). `POST request` needs the browser Origin `https://jellyfin.holy-grail.ch` (`POP_ORIGINS` = `PUBLISHED_SERVER_URL`); `GET state` / `details` check only the token. `/hss-popular/` exists only on the public path, so a client on LAN-direct `:8096` gets Jellyfin's 404 there. The Samsung Tizen app bundles its own web client (no injected scripts, and its page origin is not the server: a request would get 403) |
| Origins | every request made here: `state.db` `user_requests` (+ source, Jellyfin name, Seerr user, person, service; older rows filled from the audit once) → `/srv/appdata/jellyfin-popular-export/origins.json` (65128, 0644, written at start, after each request and every 5 min when a name changed): Seerr request id → `{source, name, seerrUser, person, service}`; `name` = the current Jellyfin user name, else the current Seerr display name, else the stored one (never one with `@`); no Jellyfin ids, no mail addresses. Read by Seerr's `download-now` (`/_download-now/origins`, Seerr README "Request origin") |
| Identity map | `scripts/identity-map.py` (user timer `jellyfin-identity.timer`, every minute) → `/srv/appdata/jellyfin-popular/identity.json` (buntu, 0644, only on change): Jellyfin user id → subject (OIDC plugin `IdentityLinks` of issuer `sso.holy-grail.ch/application/o/jellyfin`, via the API) and Seerr user id → subject (Seerr DB `linked_accounts`, provider `holy-grail`, read-only); ids and subjects only. Both Authentik providers use the subject mode "hashed user ID" (install-wide, same value for both apps; checked 2026-10-31). `--check`: in sync and every human Seerr user reached by link or subject. Install: `cp systemd/jellyfin-identity.* ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now jellyfin-identity.timer`; tests `cd scripts && python3 -m unittest test_identity_map` |
| TV hook | second listener `:8098` in `jellyfin-popular` (POST only, Docker network only), path `/hook/<secret>`; trusts only that secret, user from the event; same `send()` as the page (allow-list, limits, audit `via: tv`); a stop at runtime − 2 s … runtime + 30 s requests, anything else only resets; a `MarkPlayed` (Jellyfin UserDataSaved, a client's "mark played") of a placeholder only resets. Key `hss-popular-hook` resets the placeholder and is a full-admin Jellyfin key (Jellyfin has no narrower key) in a container that serves 8097 publicly; dry-run flag `/state/hook-dry-run` (testing only) |
| Seerr facade | second listener `:8099` in `jellyfin-popular` (`popular/facade.py`), `jellyfin` network only, not published, no Traefik route: Seerr API subset for Moonfin, see "Moonfin requests (Seerr facade)". Identity only from its own signed cookie (HMAC key `secrets/popular/facade.secret`); sign-in = a real Jellyfin Quick Connect code that Moonbase approves in-process as the calling user, or the Jellyfin username + a one-time TV code, Jellyfin re-checked every 60 s; passwords are never checked or forwarded; reads by a non-admin Seerr service user, deny-by-default path list, user fields scrubbed; never Seerr user id 1 or the ADMIN bit; the only write is `POST request`, through the same `send()` (allow-list, limits, audit); body ≤ 2 KiB, own pool 8 + 16, 10 s socket timeout, Seerr 8 s; tokens/cookies/handles/queries never logged. Accepted: the Seerr admin key stays in the container, as today; another container on the `jellyfin` network (seerr) needs a valid cookie, and a sign-in needs an in-Jellyfin approval |
| Watch history | third listener `:8100` in `jellyfin-popular`, `jellyfin` network only, not published, no Traefik route: `GET /watched?user=<name>` (header `X-Watched-Secret`, `secrets/popular/watched.secret`, made by Seerr `scripts/watched-setup.sh`) returns `{"movie": [TMDB ids], "tv": [TVDB ids]}` of the Jellyfin user with that name (exactly one), newest play first, max 200 each; asked only by `seerr-download-now` for the report site's "Recently watched" sort (Seerr README "Problem reports"). Uses the existing Jellyfin key, so download-now needs none; off without the secret file; the user name is never logged |
| Edge | CrowdSec already covers the route: `real-ip@file` + `crowdsec@file` sit on the `websecure` entrypoint (HomeLab-FastPi `Traefik/traefik/traefik.yml`), the router adds `default-rate-limit@file`. Prepared, not applied (edge change, attended): a tighter limit for `/hss-popular/request` only (own `rateLimit` middleware, e.g. average 10/min, burst 5, per real client IP) in `jellyfin-popular.yml`. The backend counts refusals instead of logging them, so a flood costs no disk |
| Verified 2026-10-29 | public path → `{"ok": true}`; real browser button press (owner session, Quick Connect test device, request rewritten to `check`) → 200 requestable with the browser's Origin; tampered id 403, extra `season` 400, no token 401, API key as token 401. A real Seerr request was not made in the test (it would have downloaded at once in the low tariff) |

| Task | Command (in `Docker/Jellyfin/`) |
|---|---|
| Lists now | `scripts/popular.py` (`--dry-run`: no searches, no writes; `--tsv FILE`: Netflix TSV downloaded elsewhere when netflix.com is unreachable; `--user-lists` / `--user-checks`: only the own lists, see Native TV "Own lists") |
| UI scripts | `python3 scripts/popular-ui.py` → `upserted Currently popular UI` + `upserted Title details` (injector entries, signed-in users); data entry "Currently popular" (`window.HssPopular`) is written by `popular.py`, "Home upcoming" by `upcoming-popularity.py` |
| Backend | `sudo docker compose up -d --no-deps popular`, after a code change (`popular/*.py`, a mounted dir: `up -d` keeps the running process) `sudo docker compose restart popular`; `curl -s localhost:8097/hss-popular/health` |
| Timer | `cp systemd/jellyfin-popular.* ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now jellyfin-popular.timer` |
| Audit | `sudo tail /srv/appdata/jellyfin-popular-state/audit.jsonl`; refusal counters `sudo docker exec jellyfin-popular python3 -c 'import sqlite3; print(sqlite3.connect("/state/state.db").execute("select * from rejects").fetchall())'` |
| Tests | `cd scripts && python3 -m unittest test_popular test_popular_tabs test_mdblist test_sonarr_chunks test_popular_ui test_tmdb_details test_upcoming_popularity test_injector_lock`; `cd popular && python3 -m unittest test_app`; JS: `node --test popular.test.mjs details.test.mjs play-on-tv.test.mjs home-layout.test.mjs` in `home-placeholders/` (same docker command as above). `test_studio_logos` needs Pillow (`python3-pil`, installed on beefy), else that test is skipped |

## Native TV: Collections & Trending (2026-10-29)
The Popular lists on the TV apps, which cannot run the injected page. Same lists as Popular movies and shows, as normal Jellyfin collections with placeholder titles.

| Where | What |
|---|---|
| TV, phone apps | Media / My media → **Collections & Trending** → a list (grid: `Top Switzerland · Movies`, `· Shows` (the Popular tab's Top, 20), `Top Classics & gems · Movies|Shows`, `Top Intriguing · Movies|Shows` (2026-11-30), one per service and one per genre of the Popular tab (at most 20 each, the genres shown on the web; genre lists give no list marks), `Coming soon` (sort title `90 …`), `Hidden Gems` (`91 …`), then the real collections; a real collection whose name starts with a number sorts among the numbered lists) → film → **Version** → Play; series → **Specials** → episode → Play |
| Web browser (2026-11-16) | the household's own lists (Seerr Collections page, also Leaving soon / Left the server) show in the grid, the automatic lists (Top, services, genres, Coming soon) stay hidden: the web has the Popular pages (owner 2026-11-16). `trending.py` writes the own-list BoxSet ids as `HssTrendingHide.user`; `popular.js` `hideTrending` hides the two trending libraries, the placeholders and every other list BoxSet; on an own list's page its placeholders show with the band. The Top 10 rows and Popular page cards (TMDB posters) draw the same `⬇ Not downloaded yet` band in CSS (`.hssTopBand`, de "Noch nicht heruntergeladen"); owned cards none. After a change: `python3 scripts/popular-ui.py` (+ `systemctl --user start jellyfin-trending.service` for the data entry), then Ctrl+Shift+R. Check `jf.web-band-collections` |
| Films | versions `⬇ Download movie now` (listed first) and `🌙 Download movie tonight · lower power cost`. Not downloadable yet: one clip, no download versions |
| Series | real Series (rows "Series" in Swiftfin, "TV series" on Android TV): Specials = `S00E01 ⬇ Download series now`, `S00E02 🌙 Download series tonight · lower power cost`. Not downloadable / requested / coming soon: one episode with that state as title |
| No TMDB match (`"u": true`, no id) | title-only placeholder at its list rank, never requestable: from a movie list a film (`movie.nfo`, the unavailable clip, no versions), from a shows list a series in `Trending shows` (`tvshow.nfo`, Specials with one "Not able to download yet" episode = the unavailable clip); title poster with the red band. Key `u/<title, case and spacing folded>` (accents and punctuation kept, so "Amélie"/"Amelie" stay two placeholders; the Netflix match cache is keyed the same way); once TMDB matches, the normal placeholder replaces it |
| Clip | 10 s, plays to the end → request. Back or stop earlier cancels. Requested titles show `✓ Requested` until they arrive |
| Rule | request only when position ≥ runtime − 2 s (a stop up to runtime + 30 s counts); same allow-list, limits (10 per user per 7 days, 30 per day for all), audit log and Seerr code as the Popular page |
| Libraries | `Trending items` (movies) and `Trending shows` (tvshows), hidden for every user, never ticked in Seerr. A title already in the library is the real item inside the collection: at its rank in the Top lists and Coming soon (`DisplayOrder` Default, members kept in rank order), after the placeholders in the other lists (`DisplayOrder` SortName). Placeholder NFOs carry `<dateadded>2000-01-01</dateadded>`: they never top "Recently added". Both libraries are in every user's `MyMediaExcludes` (tile) and `LatestItemsExcludes` (Latest without a `parentId`, e.g. web "Recently Added Shows" and Moonfin: with only the first, 5 placeholder series topped it, 2026-10-31); `trending-setup.py` and `user-defaults.py` set both, check `jf.trending-hidden` and `jf.trending-latest` (no placeholder in any user's Latest) |
| Art (`trending_art.py`) | List poster 2:3: service / genre colour, logo (Swiss cross for Top Switzerland, calendar for Coming soon), name large, the first 3 posters fanned. List backdrop: the #1 title's backdrop darkened, logo + name. Placeholder: top-left pill `Requested` / `Downloading` (a downloadable one has none since 2026-11-15: the band says it), red diagonal banner when not downloadable, and on every placeholder (2026-11-15) a bottom band `⬇ Not downloaded yet` (128 px of 900, amber top edge, dark translucent fill, white Liberation Sans Narrow Bold; date pill and title-only titles sit above it). Same band on a 1280×720 Thumb (`landscape.jpg`, from the backdrop, title on a gradient without one): Moonfin Smart-TV v2 home rows show the Primary at rest and the Thumb (else the Backdrop) on the focused card. English only: one image for all users, no per-user UI language is stored (server `en-US`, Moonfin `languageOverride` system). Owned titles never get the band (rendered without it); both images are drawn from the untouched TMDB cache on every sync, so nothing is badged twice; the libraries read only local images, so a refresh keeps them. Backdrops (`fanart.jpg`, details background) stay clean. Library tile: name + Top 10 posters. The top-right corner (x ≥ 480, y ≤ 120 of 600×900) stays free for the clients' played / unplayed marker |
| List marks | one pill per list the title is in, stacked top right below the corner: icon + `#rank` (108 px pill, 80 px number on 600×900). Order: Top Switzerland first, then best rank; at most 4, then `+N`. Icons: 🇨🇭 Top Switzerland, 🏆 Top Classics & gems, ✨ Top Intriguing, the service logo (cached TMDB logo; fallback: initial on the service colour), genre emoji (Noto Color Emoji, distro package `fonts-noto-color-emoji`): 💥 Action, 🎨 Animation, 😂 Comedy, 🎥 Documentaries, 🎭 Drama, 🧸 Kids & Family, 👻 Horror, ❤️ Romance, 🚀 Sci-Fi & Fantasy, 🔪 Thriller, 🕵️ Crime, 🔍 Mystery (same for Movies and Shows; genre lists themselves give no marks since 2026-11-30). Coming soon has no mark; its members get a date pill bottom left instead: `📅 Wed 4 Nov · S01E07` (series: next episode) or `📅 Thu 5 Nov` (film: its first home release, digital or disc, from the Radarr calendar; once that has passed the film is out and gets no pill, the cinema date only when no home release is known), en-GB like the web cards, year only when not this year, below the marks; gone the day after the date or when the title leaves Coming soon (season/episode from `coming-list.json` `s`/`e`, written by `upcoming-popularity.py` from the Sonarr calendar). Not downloadable + marks: the red band runs steep on the left (title-only posters: title at the bottom). Primary only, backdrops stay clean |
| Owned titles | the real item's Jellyfin Primary carries the marks and, for a series, the Coming soon date pill too (an owned film plays, so no date pill), everywhere (Movies / Shows tabs, search; owner accepted 2026-10-30). Before the first upload the original Primary is kept in `trending/originals/<id>.jpg` (+ `<id>.badged`); rebuilt when the marks change or the image tag changed (e.g. a "Replace all images" refresh: the next sync re-applies it from the kept original). Out of every list: the original is uploaded back and both files removed; original lost: Primary deleted and refreshed from the providers. A poster picked by hand while the title is listed is replaced by the kept original. Library posters are 600×900 JPEG while listed. The web Popular pages keep TMDB posters (no marks) |
| Own lists (2026-11-15) | the household's lists from Seerr's **Collections** page (Seerr README "Collections"): one collection each after Hidden Gems (sort `92 <name>`, tags `hss-trending` + `hss-user-list`, members in the list's order, overview "List by <creator>: <query>"), owned titles real, missing ones placeholders with the same band, versions and request rules (allow-list, 10 per user per 7 days, 30 per day, audit) as Top 10; no list marks on posters; list art fuchsia with 🎬 and "BY <CREATOR>". `popular.py` reads `/srv/appdata/seerr-collections/lists.json` (group buntu), writes lists.json `user` (never the web Popular page); release checks of their titles have their own budget (`POP_USER_SEARCH_MAX` 150 per run and `POP_USER_DAILY_MAX` 300 per day for all users together, state `userSearches`; never-checked titles first). Only a valid list file counts: missing or unreadable keeps the published lists (log `own lists unreadable`), and `trending.py` deletes own BoxSets only when lists.json has its `user` key. A change of the file (save, delete, night refresh 04:00–04:40) starts `jellyfin-user-lists.path` → `popular.py --user-lists` (publishes at once from what is cached, no searches, no Netflix fetch, no list refresh; again when the file changed meanwhile) → `trending.py` (the collection is there within about a minute; titles never checked are **pending** placeholders: band only, no red banner, plot "⏳ Release check pending …") → `popular.py --user-checks` (the release checks of the own lists, at least 10 min after the previous checks run, waiting otherwise, so changes in between are taken together; every popular.py run waits for the others via `~/.local/state/jellyfin-popular.lock`) → `trending.py` → `moonbase.py`. Both services log unbuffered (`PYTHONUNBUFFERED=1`), so the journal shows a run's progress while it runs. A deleted list: `trending.py` deletes its BoxSet (only with both tags) and the placeholders no other list uses. Storage retention (`../Movie-Downloads/README.md` "Storage retention", deletion on since 2026-11-16): `popular.py` adds `~/.local/state/movie-downloads/retention-lists.json` as two more own lists, **Leaving soon** (real items) and **Left the server** (deleted titles as requestable placeholders); missing file = none (deletion off) |
| Moonfin detail order | Moonfin 2.6+ sorts a collection page by release year unless `GET /Moonfin/Collections/{id}/Order` returns a list (Moonbase 2.5, per-user file `Moonfin/collections/<userId>/<collectionId>.json`, read on every request). `collection_order.py` writes every member in rank order (owned titles at their rank) for every enabled user (disabled ones get none) and every film-only trending list (`trending.py`) and Hidden Gems, newest first (`hidden-gems.py`), when it holds no series; lists with a series get no file (an order makes Moonfin 2.6 load the home row recursively and show every season, e.g. "Harry Potter — Specials", as its own card): their home row keeps the BoxSet's rank order, their detail page sorts by release; only when the content changes, as the plugin user 65108 (`sudo -n setpriv --reuid=65108 …` per step: mkdir, tee to `.tmp`, chmod, `mv -T`; dirs 2775, files 0664); files of gone lists or users removed, other collections' files never touched. Moonfin 2.6/2.7 drop members missing from the list. An order a user sets in the app for these lists is overwritten on the next run. A failure is logged, the unit goes on. State `~/.local/state/jellyfin-collection-order.json` |

| What | Where |
|---|---|
| Placeholders, clips, cache, originals | `/srv/appdata/jellyfin/trending/{library,shows,clips,cache,originals}` (each placeholder folder: `poster.jpg` + `landscape.jpg` banded, `fanart.jpg` clean; `/config/trending/library` films, `/config/trending/shows` series: `<Title> (<year>)/tvshow.nfo`, `Season 00/S00E0n….mp4` + `.nfo`) |
| Request index | `/srv/appdata/jellyfin-popular/trending-index.json` (film, version and episode ids → `{x, t, modes, rt}`; `rt` = that placeholder's clip runtime, used when the event has none; `parents` = series and season ids of the show placeholders, the only seasons/series the hook unmarks) |
| Hook | Webhooks destination "Trending requests" → `jellyfin-popular:8098` (internal), secret `secrets/popular/hook.secret`, key `hss-popular-hook` |
| Sync | `jellyfin-trending.service`: after `popular.py` (04:39, 22:20) and, via `jellyfin-trending.path`, after each request |
| Own lists sync | `jellyfin-user-lists.path` (file `/srv/appdata/seerr-collections/lists.json`) → `jellyfin-user-lists.service`; install `cp systemd/jellyfin-user-lists.* ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now jellyfin-user-lists.path`; log `journalctl --user -u jellyfin-user-lists.service` |

| Task | Command (in `Docker/Jellyfin/`) |
|---|---|
| Libraries, hiding, rename | `python3 scripts/trending-setup.py` (missing folders incl. `originals/`, libraries, full scan for a new one; `--check`, `--dry-run`; `--force-tile` replaces Jellyfin's auto-collage tile of Collections & Trending) |
| Sync | `python3 scripts/trending.py` (`--dry-run`) or `systemctl --user start jellyfin-trending.service` |
| Band check | `python3 scripts/trending.py --check-band` (`--sample N`, default 6 per library): read only, sampled placeholders serve Primary + Thumb with the band and no top-left `Download` pill, owned titles (marked ones first) a Primary without it; post-update check `jf.trending-band` |
| Clips | `python3 scripts/trending-clips.py` (`--force` rebuilds) |
| Webhook | `python3 scripts/trending-webhook.py add\|remove\|check\|list` (events Play, Progress, Pause, Resume, Stop, MarkPlayed) |
| Unwatched sweep | `python3 scripts/trending-unwatched.py` (`--dry-run`, `--check` = placeholders still played): unmarks every placeholder for every user; a failing user (HTTP error, timeout) is counted (`n users failed`), the rest still swept, exit 1; nightly in `jellyfin-popular.service` after `trending.py` |
| Device views | `python3 scripts/trending-device-views.py` (`--out DIR`): the requests of Swiftfin tvOS and Android TV as a non-admin Quick Connect user (media, collections, Movies and Shows lists, details, series page, Recently added, search), saved to `~/.cache/trending-device-views/<date>/` |
| Backup before any change | `bash scripts/backup-config.sh <label>` |
| Tests | `cd scripts && python3 -m unittest discover`; `cd popular && python3 -m unittest test_app` |

### Traps
- Item queries that must see films inside the sets need `CollapseBoxSetItems=false` (`popular.py`, `studio-logos.py`, `trending.py`), else a BoxSet replaces its films.
- Renaming Collections needs one full "Scan Media Library" run to resolve; the same run is needed when a trending library was created or emptied (rollback) and scans ran: the per-library refresh may stop working until then. A new library: `trending-setup.py` creates its folder (owned like `library/`), the library, runs that full scan and hides it as soon as it resolves (same run); `trending.py` exits 1 and writes nothing while a trending library is unresolved.
- Swiftfin's "Recently added" and home hero sort all Movie/Series by `DateCreated`, hidden libraries included: hence the old `<dateadded>`; an item refresh with `ReplaceAllMetadata` re-reads it.
- Swiftfin's TV Shows tab lists every Series, the trending ones too (accepted).
- Migration order (series): new folders and refresh first, then the collections, then old folders removed and their library refreshed.
- Jellyfin auto-generates a collage tile for collection folders: `trending-setup.py` replaces it only with `--force-tile`.
- Swiftfin's Media tab ("Random image", on by default) builds a library tile from the Backdrop of 3 random items inside, not from the library's Primary: every list needs a Backdrop (`/Images/Backdrop/0`; a plain `/Images/Backdrop` POST appends), else the tile is grey with the name only.
- The lilac folded corner on Swiftfin posters is Swiftfin's unplayed indicator (Settings → Customize → Indicators), not our art.
- Stored sort names are normalized (no the/a/an, accents, punctuation; numbers padded): compare with `sort_key`.
- `lsiown` stays non-recursive on `/srv/appdata/jellyfin/trending` (the clips are hard links shared by all placeholders).
- `MinResumeDurationSeconds` is 300: any stop past 5 % of a 10 s clip marks it Played, so `Played` means nothing; the hook uses the tracked position.
- Jellyfin clears `Session.PlayState` before the Stop event: the hook works from the tracked Play/Progress data.
- The hook unmarks the placeholder for that user after every Stop and MarkPlayed, again after 5 s and 30 s (Jellyfin or the client may write Played after the first reset; one worker thread, a new event refreshes the times, at most 500 pending, log `reset queue full, dropped n`; log `reset markplayed n` per MarkPlayed): film + played version, or episode + season + series (only ids in the index), with `DELETE /UserPlayedItems/{id}?userId=` (clears Played, play count, last played, position). 12.4 ignores `Played` in `POST /UserItems/{id}/UserData` (200, still played).
- The DELETE fires `MarkUnplayed` to the members' Floppy hooks: Floppy skips it (placeholders have no provider ids). Our hook never subscribes `MarkUnplayed`, so no loop.
- `/Items?Ids=` leaves out alternate versions and gives 414 from about 100 ids: the sweep reads 60 per request, the missing ones one by one.
- A downloaded title is a new item (own ItemId in the real library, UserData keyed by ItemId): it starts unwatched whatever happened to the placeholder.
- Folder collision: a film and a series with the same name and year get distinct, stable folders.
- Local-path `.strm` files are blocked: placeholders are real `.mp4` hard links.
- List rows removed from the layout leave their tagged BoxSets behind: delete them by hand, tagged only (`jf.trending-collections` stays red until then).
- `jellyfin_quickconnect.logout` never deletes devices (owner rule): only `POST /Sessions/Logout`. `GET /Devices?userId=` ignores its filter, never bulk-delete.
- Never `POST /Users/New` (401 but creates), never `DELETE /Library/VirtualFolders`.
- Own "Trending" library: not possible (live test 2026-10-30, not migrated). A homevideos library of folder BoxSets (`X [boxset]/collection.xml`) resolves them, Android TV, Swiftfin and Moonfin list them, but the web lists nothing (its tabs filter `Folder,Photo,PhotoAlbum,Video` / `Folder,Movie,Series`), the lists still show in Collections & Trending on web, Moonfin and Swiftfin (`IncludeItemTypes=BoxSet` returns every BoxSet server-wide), and without `SortBy` their titles come in date order, not rank. The lists stay in Collections & Trending.

### Rollback
| Piece | How |
|---|---|
| Requests from the TV | `python3 scripts/trending-webhook.py remove` |
| Sync | `systemctl --user disable --now jellyfin-trending.path`; remove the second ExecStart from `jellyfin-popular.service` |
| Own lists | `systemctl --user disable --now jellyfin-user-lists.path`; their BoxSets: delete the lists on Seerr's Collections page (or empty `lists.json` there), the next sync deletes them |
| Placeholders | empty `/srv/appdata/jellyfin/trending/library` and `…/shows`, run a full Scan Media Library, keep the libraries hidden |
| Rename | `POST /Library/VirtualFolders/Name?name=Collections%20%26%20Trending&newName=Collections&refreshLibrary=false`, then scan |
| Library removal | only with a DB restore from `backup-config.sh` (attended, Jellyfin stopped) |

## Region rows (2026-11-22)
Netflix-style rows by region on the home, global (not per user). Research: notes page "Streaming region rows".

| | |
|---|---|
| Rows | Nordic, Spanish-language, French, Swiss & German-language (owner's four, always first), then the biggest of: Korean, Japanese, Anime, British, Italian, Latin American, Indian, Chinese-language, Eastern European; region + genre (Nordic Noir, International Thrillers, Asian Action Films) only when a slot is left |
| Region | TMDB original language first (Seerr details, cached in `~/.cache/jellyfin-region-rows.json`): an English film with a French co-producer is not French. Country second: Swiss = CH in origin country, or CH co-production in de/fr/it/rm; Latin American = es/pt and the first production country in Latin America; British = English and only GB. No TMDB details: Jellyfin's ProductionLocations (one country stands in for the language) |
| Size | a row needs ≥ 4 titles (fills a phone screen and most of a TV row), at most 6 rows (one group, home ≈ 22 rows), 20 titles each, newest added first (Swiss-made first in the Swiss row); a row ≥ 75 % inside a row already shown is left out. Films and series together: only Money Heist and the anime are non-English series, separate series rows would stay empty |
| Where | web home after Hidden Gems (injector entry "Home regions": `window.HssRegionRows` + `home-placeholders/region-rows.js`, an `HssHomeExt` row of `empty-sections.js`, the user's own session, Jellyfin's cards, EN/DE names); Moonfin after Hidden Gems (`moonbase.py` default layout, every profile still on the default); Collections & Trending grid (`93 <name>`, teal 🌍 art). Samsung TV app, Swiftfin, Android TV: no (same as the other home rows) |
| Sets | BoxSets tagged `hss-region` + `hss-region-<key>`; a row no longer shown has its set deleted (only tagged ones); Moonfin detail order for film-only rows (`collection_order.py`, scope `regions`) |
| Refresh | nightly in `jellyfin-popular.service` (04:39, 22:20) after `hidden-gems.py`, before `moonbase.py`; a failure does not stop the unit |
| Commands | `python3 scripts/region-rows.py` (`--dry-run`, `--counts`: every candidate row with its titles, `--check`), then `python3 scripts/moonbase.py`; backup first: `bash scripts/backup-config.sh region-rows` |
| Check | `jf.region-rows` |
| Tests | `cd scripts && python3 -m unittest test_region_rows test_moonbase test_trending_art`; JS: `region-rows.test.mjs` with the home-placeholders tests |
| Undo | remove the `region-rows.py` line from `jellyfin-popular.service`, delete the BoxSets tagged `hss-region` and the injector entry "Home regions", run `moonbase.py` (backup `~/backups/jellyfin/20261122-121655-region-rows`) |

## TMDB primary posters (2026-11-19)
Every film, series and season poster in Movies and Shows is TMDB's primary poster (Seerr's `posterPath`, en), not Jellyfin's pick (Jellyfin sorts TMDB's images by average rating only: Drive got a 10.0 from 6 votes instead of the primary). Owner decision 2026-11-19.

| | |
|---|---|
| Script | `scripts/tmdb-posters.py`: TMDB through Seerr (no own key, cached 7 days in `~/.local/state/jellyfin-tmdb-posters.json`), poster set with `POST /Items/{id}/RemoteImages/Download?Type=Primary` (TMDB `original`) |
| Already on it | same poster = 24×36 grey thumbnails differ < 2.0 on average (re-encodes ≤ 1.5, title-text variants ≥ 2.9, measured 2026-11-19); then remembered by image tag, not looked at again |
| Left alone | seasons without a TMDB season poster (they show the series poster), items without TMDB id, a TMDB primary with title text in another language than en (Jellyfin's TMDB list shows the language; logged `… has ja text, kept`), backdrops, logos, thumbs, our collection/list art, the trending libraries |
| List marks | a title with trending list marks gets the TMDB poster as its kept original (`trending/originals/<id>.jpg`); `trending.py` re-marks it |
| Placeholders | `trending.py` already renders the `⬇ Not downloaded yet` posters from details `p.en` = Seerr's `posterPath` (TMDB primary; `popular.py` checks it daily, one Seerr call per listed title, `POSTER_TTL`, the rest of the details weekly); the beta band (`Jellyfin-Beta/scripts/band_render.py`) takes prod's placeholder images as its originals, no change there |
| Nightly | `jellyfin-popular.service` runs it before `trending.py` (04:39 and 22:20), so new titles get it the same night; a failure does not stop the lists (`ExecStart=-`) |
| Backup | first replaced poster of each item: `~/.local/state/jellyfin-tmdb-posters/backup/<id>.jpg` (kept original of a marked title: `<id>.original.jpg`) |
| Commands | `scripts/tmdb-posters.py --dry-run` (counts + 10 examples `title: current TMDB file → primary`), `scripts/tmdb-posters.py` (apply), `--check [movie/64690]` (read only) |
| Rollback | `scripts/tmdb-posters.py --rollback` (backups back, later runs do nothing), then `systemctl --user start jellyfin-trending.service` for marked titles; undo: `--enable` |
| Check | `jf.tmdb-primary-poster`: Drive's Primary = TMDB primary |
| Tests | `cd scripts && python3 -m unittest test_tmdb_posters` |
| Units after a change | `cp systemd/jellyfin-popular.service ~/.config/systemd/user/ && systemctl --user daemon-reload` |

## Skip intro / credits buttons: Intro Skipper (2026-10-27)
Episodes and films get **"Skip intro" / "Skip credits"** buttons. Buttons only, nothing is skipped automatically.

| Plugin | Repo | Version | Config |
|---|---|---|---|
| Intro Skipper (intro-skipper) | `https://intro-skipper.org/manifest.json` | 12.0.8.0 (installed by the auto-update; defaults file below is from 12.0.6.0) | `/config/data/plugins/configurations/IntroSkipper.xml`; defaults kept in `~/backups/jellyfin/IntroSkipper.xml.default-12.0.6.0` |

- Detects intros, credits, recaps, previews (also from subtitles: "Previously on", "Was bisher geschah"), commercials. It writes them as Jellyfin's native **media segments**; Intro Skipper is the only segment provider (both libraries, default on).
- Changed from the defaults: automatic analysis of new items **off** (it would run in the day), subtitle recap/preview detection **on**. Auto skip intro/credits stays **off**, File Transformation injection stays **off**: the client's native button is the only one.
- Analysis: right after each import the import chain scans that file's season (Movie-Downloads README "Import chain": `POST /Intros/ScanSeason/{seriesId}/{seasonId}`), so buttons are there minutes after the download. Catch-up: task "Detect and Analyze Media Segments" daily **22:05** (night downloads) and **04:13** (window, after the 04:10 library scan), set by `scripts/night-tasks.py`. Already analysed seasons are skipped, so a night run only does new episodes. The idle watcher sees the run as CPU/disk load (15 % / 2 MB/s); 04:13 is inside the window hold.
- Re-analyse a series: Dashboard -> Intro Skipper (main menu) -> series / season -> erase its segments, then Dashboard -> Scheduled Tasks -> "Detect and Analyze Media Segments" -> run (in the evening; beefy's CPU is busy for minutes per season).

| Client | Button |
|---|---|
| Web, Jellyfin Android / iOS app, Samsung TV (Tizen) app (all run jellyfin-web) | yes: Intro and Credits default to "Ask to skip" |
| Android TV app | own media segment setting (Settings -> Playback), not tested here |
| Recap, Preview | "Ask to skip" by default since 2026-12-16 (web, Android/iOS app): injector entry "Recap and preview: ask to skip" (`segment-defaults/segment-defaults.js`) sets jellyfin-web's per-device setting `<userId>-segmentTypeAction__Recap` / `__Preview` in localStorage (jellyfin-web 12.4 `src/apps/legacy/features/playback/utils/mediaSegmentSettings.ts`, `src/scripts/settings/appSettings.js`) only where the device has none; a choice made in Settings -> Playback -> Advanced stays. Push: `bash scripts/backup-config.sh segment-defaults && python3 scripts/segment-defaults.py`; tests `cd scripts && python3 -m unittest test_segment_defaults`, JS `sudo docker run --rm -v "$PWD":/w -w /w node:24-alpine node --test "segment-defaults/*.test.mjs"` |
| Commercial | off by default on every device (Settings -> Playback -> Advanced) |
| Moonfin | own setting `mediaSegmentActions` (Moonfin-Core `lib/preference/user_preferences.dart`, default `intro:askToSkip,outro:askToSkip`, synced through Moonbase); not changed here: recap/preview by hand in Moonfin's settings |

| Task | Command (in `Docker/Jellyfin/`) |
|---|---|
| Check | `../_global/scripts/post-update-check.sh Jellyfin` (ids `jf.plugin-intro-skipper`, `jf.intro-skipper-*` incl. `jf.intro-skipper-scan-api`, `jf.segment-provider`, `jf.segment-defaults`) |
| Rollback | stop jellyfin, remove `/srv/appdata/jellyfin/data/plugins/Intro Skipper_*`, start. Pre-change backup: `~/backups/jellyfin/jellyfin-config-pre-introskipper-2026-10-27-210156.tar.gz` |

## Moonfin (Moonbase plugin) (2026-10-30)
Test of the **Moonfin** TV apps (Apple TV, Android TV). The server plugin **Moonbase** sets their defaults for every user.

| Plugin | Repo | Version | Config |
|---|---|---|---|
| Moonbase (Moonfin-Client, GPL-3.0) | `https://raw.githubusercontent.com/Moonfin-Client/Plugin/refs/heads/master/manifest.json` | 3.0.0.0 (targetAbi 10.10; 2.5.0 renumbered, same code, verified 2026-10-31) | `/config/data/plugins/configurations/Moonfin.Server.xml`; per-user settings (JSON) in `.../configurations/Moonfin/` |

- Defaults (`scripts/moonbase.py`, idempotent, `--dry-run`, `--check`): left navigation, media bar default from Movies + Shows (newest unwatched films, auto-advance: Jellyfin Latest; no trailer autoplay (owner 2026-11-09: it also played placeholders); no series, 12.4 answers Latest with `IncludeItemTypes=Series` empty), replaced per user by the "For you" set (Media bar per user, below), modern home rows and details, backdrops on, collection rows in each collection's own order (`playlistOrder`: Top 10 by rank, Hidden Gems newest first, Harry Potter / Lord of the Rings by release; a user's own drag-and-drop order in the app wins for that user, except on the trending lists and Hidden Gems: their detail order is rewritten nightly, see Moonfin detail order).
- Home rows in the web order: Continue Watching, Next Up (separate rows: the merged row dedupes by episode, so a show in progress showed twice), Coming soon, Favourite movies, Favourite series, Recently added (Movies, Shows), Top 10 Switzerland · Shows, Intriguing shows, Horror & thriller series, Studios, Rewatch, Top 10 Switzerland · Movies, Since you watched, Hidden Gems, the region rows (below, "Region rows"), Genres (movie genres), Harry Potter Collection, The Lord of the Rings Collection. Collections missing or empty for a non-admin user are left out.
- Studios row preset (`studiosRowSelectedIds`) = the studio and network ids of the web cards (injector entry "Home networks", `scripts/studio-logos.py`). Studio cards: Moonfin draws each studio as a 16:9 card from its **Primary** image (name only without one), at a fixed size (modern style: wide rows ×2.5, one card per phone width; no setting makes only this row smaller). `scripts/studio-cards.py` (idempotent, `--dry-run`, `--check`; after `studio-logos.py` in `jellyfin-studio-logos.service`, 04:38) uploads a 1280×720 card per studio of the web cards: its white Logo centred on a dark gradient like the web card, or the card name without a logo. Redrawn only when the logo, name or design (`DESIGN`) changes or the Primary is no longer ours (state `~/.local/state/jellyfin-studio-cards.json`); a Primary that was not ours is kept first in `~/.local/state/jellyfin-studio-cards/originals/<id>`. Tap = Moonfin's own studio page (all titles of that Jellyfin studio). Tests `python3 -m unittest test_studio_cards`. Not on home: the service and genre lists (they stay in Collections & Trending). Per-genre series rows: not possible, Moonfin uses one item filter (`genresRowItemFilter` = movies) for the Genres row and every genre row.
- Defaults only fill what a user has not set: a choice in the app (setup wizard, settings) wins. A stored value that is still the previous default (layout: same enabled rows) is no choice: `moonbase.py` moves it to the new default. Moonfin's own default of a key new here (the apps write those back) is replaced once per user, profile and key (markers in `~/.local/state/jellyfin-moonbase.json`), so a later choice of the same value stays. State file lost (a sibling `.written` shows markers existed), corrupt or odd: every marker counts as done (fail safe, logged), only previous defaults still move. Users are written before the plugin config; a failed user write is logged, the run exits 1 and the user is retried next run against the defaults it was compared with (`pending` in the state file); with a lost state its markers are kept too, so no app default is adopted on the retry. `[]` and null of a default (`homeRowOrder`) count as equal in `--check`. One run at a time (`flock` on `jellyfin-moonbase.lock`, both units). Both writes: (`POST /Moonfin/Settings/{userId}`, merge, only those keys). Not used: `PushDefaults` (writes every set default over the user's values, also with `overwrite=false`).
- The apps skip a wizard question when its setting comes from the server (navigation, media bar, row style, details style).
- Seerr points at our facade `http://jellyfin-popular:8099` (display name "Requests", rows on by default, no "Requests" entry in the navigation: `showSeerrButton` off, request buttons and Discover rows stay; see "Moonfin requests (Seerr facade)"); the real Seerr is never configured in Moonbase, and `SeerrWebhookSecret` is never touched. Off on purpose: push notifications (relay `push.moonfin.io` = third-party cloud), Moonfin Recommends (would replace Similar for every client), IMDb/MDBList lists and studio logos (no keys). No TMDB/MDBList key stored: Moonbase hands the server keys to every signed-in user.
- Updates: the nightly auto-update installs new Moonbase versions. 3.0.0 (2026-10-31) = 2.5.0 renumbered (source diff: version only): config, per-user settings, order files, Seerr facade and webhook secret unchanged, no client update needed. `jf.plugin-moonbase` accepts 3.0.x and 3.1.x (3.1.0.0 installed by the auto-update 2026-11-12, config checks green); a 3.2+ goes red until its notes are checked.
- Side effect: a Moonfin button in the stock web header (File Transformation). The web app itself is at `/Moonfin/Web/`.
- Hide from Continue Watching (Moonfin 2.3+, long press on a card in progress, only for titles not yet watched): on Jellyfin Moonfin marks the title unwatched (`DELETE /UserPlayedItems`: resume point, play count and last played cleared) and keeps a hidden list synced through Moonbase (per user, all Moonfin devices; an episode hides its whole series until it is played again). Side effect: a series with only that episode started also leaves Next Up. The web icon ("Remove from Continue watching") changes only the position. Upstream fix to propose: Jellyfin path via `POST /UserItems/{id}/UserData` `{PlaybackPositionTicks: 0}`.
- **Media bar per user** (`scripts/media-bar.py`, idempotent, `--dry-run`, `--check`; user timer `jellyfin-media-bar.timer`, every 15 min): every user with Moonfin settings gets a BoxSet "For you" (tags `hss-media-bar` + `hss-media-bar-<userId>`, sort title `99 For you`) of up to 40 random real titles: unwatched films (not played, no resume position) and series with no episode played or started; backdrop required, no trending placeholders. Watched titles leave within 15 min, the set is refilled, a fresh random draw once a day. The user's bar reads it: `mediaBarSourceType` random, `mediaBarLibraryIds` [], `mediaBarCollectionIds` [set], in every profile still on the old default, Moonfin's default or one of our sets (an own choice in the app stays). Moonfin 2.6–2.8 reads up to 40 titles of the set, shuffles them and shows `mediaBarItemCount` (10): a new mix each time the app starts or the user signs in, not on every return to Home (the bar loads once per app session).
- Privacy: every other user's policy `BlockedTags` holds the owner tag, so a set is visible only to its owner (grid, search; a user token gets 401). The owner sees one "For you" tile at the end of Collections & Trending: hiding the own set too is not possible (Jellyfin then answers its items with 401). A user new to Moonfin has the Latest default until the next run. Not possible: a playlist (Jellyfin stores a series as its episodes, the bar asks for `Movie,Series`), a played filter in the bar (Moonfin sends none).
- Runs after each trending sync (`moonbase.py` in `jellyfin-popular.service` and `jellyfin-trending.service`, after `trending.py`), so collection rows follow the lists; a failure fails the unit (`journalctl --user -u jellyfin-popular`). Accepted: if `trending.py` fails in the nightly unit, `hidden-gems.py` and `moonbase.py` do not run that night (next run catches up).
- Collection **Hidden Gems** (`scripts/hidden-gems.py`, idempotent, `--dry-run`, nightly in `jellyfin-popular.service` before `moonbase.py`): the 20 newest-added films and series of Movies + Shows with community rating ≥ 7.5, newest first (BoxSet `DisplayOrder` Default = insertion order; updates add new titles first, so the set is never empty; no matching title at all leaves the collection unchanged, logged). Only the BoxSet tagged `hss-hidden-gems` is touched; not per user (the web row also hides watched titles). Grid sort title `91 Hidden Gems` (after Coming soon). Art like the trending lists (`trending_art.py`, key `gems`): emerald, 💎 mark, the first 3 posters fanned (a marked library poster's kept original from `trending/originals/`), backdrop = the first member's; uploaded when it changes (`~/.local/state/jellyfin-hidden-gems.json`). Order or art failures are logged, the run still exits 0.

| Task | Command (in `Docker/Jellyfin/`) |
|---|---|
| Apply defaults | `bash scripts/backup-config.sh moonbase && python3 scripts/moonbase.py` |
| Units after a change | `cp systemd/jellyfin-popular.service systemd/jellyfin-trending.service ~/.config/systemd/user/ && systemctl --user daemon-reload` |
| Media bar sets | `bash scripts/backup-config.sh media-bar && python3 scripts/media-bar.py` (tests `cd scripts && python3 -m unittest test_media_bar`) |
| Media bar timer | `cp systemd/jellyfin-media-bar.* ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now jellyfin-media-bar.timer` |
| Check | `../_global/scripts/post-update-check.sh Jellyfin` (ids `jf.plugin-moonbase`, `jf.moonbase-config`, `jf.moonbase-nav`, `jf.media-bar`, `jf.media-bar-timer`) |
| Rollback | Dashboard → Plugins → Moonbase → Uninstall, restart (`sudo docker compose restart jellyfin`); remove the Moonbase repository. Pre-change backup: `~/backups/jellyfin/20261030-014107-pre-moonbase` |

## Moonfin app prompt (2026-11-15)

Phone browsers (any browser on iPhone/iPad/Android) that cannot play our usual files get a dark full-screen prompt to install Moonfin. Signed-in pages only (injector entry "Moonfin app banner", `RequiresAuthentication`).

| When | Shows | Buttons |
|---|---|---|
| every page start | "Watch in the Moonfin app" | **Yes, get Moonfin** · **No, I'm only browsing**; at the bottom a small link "Connect a TV with a Quick Connect code" |
| every play (nothing remembered, also the next episode) | same text | **Yes, get Moonfin**; a faint "More options" link reveals **Play in the browser anyway**; **← Back** (top left) cancels the play and stays on the page |

- Who: `storeFor`: iPhone/iPad (also iPad desktop mode) → App Store `id6761283970`, Android → Google Play `org.moonfin.androidtv`. Desktops, TVs (Tizen, webOS, Google/Android TV, Fire TV) and Jellyfin's own apps (`window.NativeShell`) get nothing.
- Only when the browser misses one of `FORMATS`: MKV, HEVC 10-bit, Dolby Digital Plus (most of the library: 83 % MKV, EAC3 in most files, 2026-11-15). iOS browsers never play MKV, Android Chrome usually lacks EAC3.
- Never on Quick Connect pages (`routeKind`): the TV QR code `/web/#/quickconnect?code=…` (Moonfin, `Moonfin-Core` `quickConnectApprovalUrl`), the user menu's Quick Connect, and the sign-in page that redirects there (`#/login?…&url=%2Fquickconnect…`); no start prompt, no play prompt. Sign-in pages wait; the start prompt shows on the first normal page, and closes unanswered when the app moves on to Quick Connect. A skip is no "No": the next normal page still prompts.
- Quick Connect link (start prompt only, owner 2026-11-16): closes the prompt and opens `#/quickconnect` (enter the TV code by hand). Not a "No": the next normal page prompts again. The prompt scrolls when the screen is too short; the link stays below the buttons, inside the safe area.
- Play is caught at `POST /Items/{id}/PlaybackInfo`, both `fetch` (old API client) and `XMLHttpRequest` (the SDK via axios, which the web player uses). "Get Moonfin" opens the store, "Back" closes the prompt; both abort that request.
- Files: `app-banner/app-banner.js`; install `python3 scripts/app-banner.py` (also after editing the JS). Tests: `sudo docker run --rm -u $(id -u):$(id -g) -v "$PWD":/w -w /w node:24-alpine node --test "app-banner/*.test.mjs"`, `cd scripts && python3 -m unittest test_app_banner`.
- Switch off: Dashboard → Plugins → JavaScript Injector → "Moonfin app banner" → disable.
- Moonbase's "Open Moonfin" button in the web header is hidden in every browser (owner 2026-11-15): injector entry "Hide Moonfin header button" (`app-banner/hide-header-button.js`, CSS `.headerMoonfinButton{display:none!important}`; Moonbase has no setting and re-adds a removed button). Public entry (`RequiresAuthentication` off, only this CSS): index.html loads `public.js` at once, the signed-in bundle arrives seconds after the button. Installed by the same `scripts/app-banner.py`.

## Phone versions (2026-11-20; quality mapping 2026-11-22)
Download quality in a phone app and in Moonfin on a computer (owner 2026-11-22): **Original** = the full original file; **any smaller quality** (Moonfin High/Medium/Low/Mobile) = the same 1080p phone version of a 4K film or episode (Movie-Downloads README "Phone versions": pick, fetch, check, place). Single tap, no warning.

| What | Where |
|---|---|
| Who asks what | Moonfin is the only phone app with a quality choice (Moonfin-Core `download_quality.dart`, `download_service.dart` `_buildDownloadUrl`, read 2026-11-22 at b315be2): Original = `/Items/<id>/Download`, smaller = `/Videos/<id>/stream?Static=false&videoCodec=hevc&videoBitRate=…&maxWidth=…&container=mp4&audioCodec=aac&audioChannels=2&AudioStreamIndex=…&PlaySessionId=…&DeviceId=…` (same in the Traefik access log 2026-11-20). Jellyfin Android (`DownloadQueue.kt`) and Findroid download the original only; Swiftfin iOS has no downloads (2026-11-22) |
| Original | fastpi router `jellyfin-phone-download` (HomeLab-FastPi `Docker/Traefik/traefik/dynamic/jellyfin-phone.yml`): `/Items/<id>/Download` and `/File` without `hssPhone=1` → `jellyfin-popular:8097`, path unchanged (failover to Jellyfin while popular is down) → `popular/app.py` `phone_download`: a TV is refused ("TV downloads off"), everything else gets a 302 back with `hssPhone=1` → Jellyfin serves the file |
| Smaller quality | fastpi router `jellyfin-converted-download-block` (`jellyfin.yml`, `Static=false` without `hssPhone=1`) → `/hss-popular/converted/<id>`, query unchanged → `converted_download`. Phone app (as below) on a 4K title: phone version ready → 302 to `/Videos/<phone version>/stream?…&Static=false&videoCodec=hevc,h264&hssPhone=1`: the client's audio choices and session kept, its video limits dropped, so Jellyfin copies the phone picture into the fragmented MP4 Moonfin expects (tested: `-codec:v:0 copy`, ~110x real time); `AudioStreamIndex` moves to the phone version's track of the same language, else Jellyfin's default. Being prepared → pop-up with the progress (one per device per 2 min), 503; new → request file in `/phone/requests`, pop-up "being prepared", 503 (one request per item per 5 min). Not 4K, `nothing`, `not-needed`, `failed`, any error → the title's own file the same way. A TV → TV refusal; any other client (Moonfin for Web, unknown apps) → the old refusal ("Moonfin converted downloads off") |
| Phone or not | a `Client="…"` in the auth header decides (Moonfin's downloader sends none and a browser-like `User-Agent`: no signal); else the token user's most recently active Jellyfin device (`/Devices`, within 15 min: the app fetches the item right before it downloads) must be a phone or desktop app (`client_kind` `phone`: `PHONE_CLIENTS` Moonfin for Android/iOS, Jellyfin Android/iOS, Swiftfin iOS, Findroid; `desktop`: see "Desktop downloads"). The pop-up goes to the device's live session when it has one |
| Why 503 | Traefik turns it into 403 there (`jellyfin-download-refuse`); Moonfin never falls back on a smaller-quality download (`_shouldRetryWithFallback`: transcoded = no fallback), it retries a few times and shows the error |
| On-demand time | release found: 5–15 min (downloads 2026-11-20/21); own conversion: about 1/7 of the running time (Rings of Power S01E02, 68 min, in 9.5 min) |
| Mount | `/srv/appdata/phone-versions` → `/phone` (state.json read, requests/ written, `sent.jsonl` appended, pruned to the last 14 days: one line per phone version sent, for "Phone lists"; 65128 group-writable), env `POP_PHONE_BOX=/phone` |
| Tested | 2026-11-22 through `jellyfin.holy-grail.ch` (Cloudflare), canary user signed in by Quick Connect as each app, Moonfin's exact URLs: phone Original Godzilla Minus One → the 4K file (29.4 GB); phone Medium → 302 to the phone version, MP4, video copied from `… - Phone 1080p.mkv`; phone High Nosferatu (1080p) → its own file, MP4, video copied; phone Original Nosferatu → original; Moonfin for Android TV: Original 503, smaller 403; Moonfin for Windows: Original → original, smaller → 403 "choose Original". Still to test on a real phone: the on-demand flow, iPhone |
| Logs | `sudo docker logs jellyfin-popular \| grep "converted download"` → `phone version sent` / `refused` / `own file sent` |
| Tests | `cd popular && python3 -m unittest test_app.PhoneDownload test_app.ConvertedDownload`; checks `jf.popular-phone-download`, `jf.popular-converted-download`, fastpi `traefik.converted-download-remux` |

## TV downloads off (2026-11-22)
A TV client's Original download is refused with a short pop-up; streaming (static stream, HLS) is untouched. Same route as "Phone versions": nothing changed on fastpi. A TV's smaller-quality download gets the same refusal (2026-11-22).

| What | Where |
|---|---|
| Route | the existing `jellyfin-phone-download` router sends `/Items/<id>/Download` and `/File` to `jellyfin-popular`, so TV requests already arrive there |
| Classification | `popular/app.py` `client_kind(app, device)` → `tv` / `phone` / `desktop` / none: one place for every client decision. TV: `TV_CLIENTS` (Moonfin for Android TV / tvOS / Tizen, Jellyfin Android TV, Swiftfin tvOS, Jellyfin for Tizen / WebOS, names from `/Devices` 2026-11-22 and the app sources) and the web client (`Jellyfin Web`) with a TV device name (`TV_WEB_DEVICES`: Samsung Smart TV, LG Smart TV, Xbox One, Sony PS4). A browser in TV layout on a PC is a plain `Jellyfin Web`: not detectable |
| Decision | a `Client="…"` in the auth header decides; a downloader without one (Moonfin) is judged by the user's latest active device within 15 min, as for phones. A phone used after the TV wins |
| Answer | 503, never 4xx: Moonfin falls back to the plain stream (the file) on a 4xx and stops on a 5xx. Phone and desktop downloads are unchanged |
| Pop-up | "📺 Download" in the caller's own session on that device (token checked, one per device per 2 min), text by the Jellyfin display language (`DisplayPreferences` `language`: German = DE, else EN): EN "Downloads are not available on TV. Please download on your phone or computer." / DE "Downloads sind auf dem Fernseher nicht möglich. Bitte lade auf dem Handy oder Computer herunter." A TV without a live session gets the refusal only |
| Logs | `sudo docker logs jellyfin-popular \| grep "tv download"` → `refused`; `download notice` as for the other pop-ups |
| Tests | `cd popular && python3 -m unittest test_app.ClientKind test_app.PhoneDownload`; check `jf.popular-tv-download` |

## Desktop downloads (2026-11-22)
A computer gets the same choice as a phone (owner 2026-11-22): the full file or the 1080p phone version (Movie-Downloads README "Phone versions"); a missing phone version is ordered on demand, same flow as phones.

| Client | How it downloads (source read 2026-11-22) | Choice |
|---|---|---|
| Moonfin for Windows / macOS / Linux | same as Moonfin on a phone: qualities Original … Mobile (Moonfin-Core `download_service.dart`) | as "Phone versions": Original = full file, any smaller quality = phone version |
| Jellyfin web in a desktop browser | ⋮ → Download / Download all: `/Items/<id>/Download?api_key=…` through a hidden `<a download>` (jellyfin-web v12.4 `itemContextMenu.js`, `multiDownload.js`), no quality choice | injector entry "Download choice": a window **Full file** / **Phone version** |
| Jellyfin Media Player 1.x / Jellyfin Desktop 2.x | loads the server's web client; Download = `NativeShell.downloadFile` → opens the URL in the system browser (jellyfin-desktop `native/nativeshell.js`) | the same window |

| What | Where |
|---|---|
| Why an injector window | jellyfin-web has no quality choice and no hook for one; the download is a plain file URL, so a 302 to a chooser page would be saved as a file. The window sits in front of the download call itself (`HTMLAnchorElement.prototype.click` for `<a download>` to `/Items/<id>/Download`, `NativeShell.downloadFile`): one place for the details page, cards and Download all, no Traefik change (`/hss-popular/` is already routed) |
| Window | `download-choice/download-choice.js` (injector entry "Download choice", signed-in only; install `python3 scripts/download-choice.py`): asks `POST /hss-popular/download-choice {"items": [ids]}` with the web client's own `Authorization` header; `{"choice": false}` or any error → Jellyfin's download as before. Shown only when a title can have a phone version (4K, not `nothing`/`failed`/`not-needed`): **Full file** `4K HDR · 29.4 GB` (preselected) / **Phone version** `1080p HDR · 4.4 GB`, *smaller, made on request (usually 5–30 min)* or *being prepared: 42 % downloaded*. Download all: one window for all episodes (links gathered until 400 ms pass without one; more than 50 = full files, no window). EN/DE by the page language |
| Phone version picked | `POST … {"items", "pick": "phone"}` → per title: ready = the phone version's own file (`/Items/<phone item>/Download`: the MKV, no remux; one `sent.jsonl` line for "Phone lists"), being prepared = note in the window, new = request file as for a phone (one per item per 5 min) + note "you get a ✅ message", not 4K = its own file |
| Who gets it | `client_kind` `desktop`: `DESKTOP_CLIENTS` (Moonfin for Windows / macOS / Linux, Jellyfin Media Player, Jellyfin Desktop) and `Jellyfin Web` with a desktop browser name (`DESKTOP_WEB_DEVICES`: Chrome, Edge Chromium, Edge, Firefox, Opera, Safari, Web Browser; phone browsers add " iPhone" / " iPad" / " Android"). The header names are URL-decoded (jellyfin-web sends `Client="Jellyfin%20Web"`). Titles are read as the caller (`userId`), so only their own titles count |
| Refusals | Origin must be `https://jellyfin.holy-grail.ch`, JSON only, ≤ 2 KiB, the caller's own token (401), disabled user 403, 30 calls per user per minute (429), only `{items: 1–50 ids, pick: "phone"}` (400), Jellyfin unreachable 502 |
| Logs | `sudo docker logs jellyfin-popular \| grep "download choice"` |
| Tested | 2026-11-22 through `jellyfin.holy-grail.ch`, canary user: real jellyfin-web in Chromium (Godzilla Minus One: window, Phone version → `… - Phone 1080p.mkv`, Full file → the 4K file; Download all of A Knight of the Seven Kingdoms S1 → one window, 6 phone files); API as Jellyfin Media Player and Jellyfin Desktop → phone file; Moonfin for Windows Medium → phone version MP4; phone browsers and a Samsung TV browser → no window; phone and TV unchanged. Not tested on real hardware: Jellyfin Media Player, Moonfin on a Mac / Linux |
| Tests | `cd popular && python3 -m unittest test_app.ClientKind test_app.DownloadChoice test_app.ConvertedDownload`; `node --test download-choice/download-choice.test.mjs` (Node 18+, e.g. on fastpi); `cd scripts && python3 -m unittest test_download_choice`; checks `jf.download-choice`, `jf.popular-download-choice` |
| Undo | Dashboard → Plugins → JavaScript Injector → "Download choice" → disable (Jellyfin's plain download again) |

## Phone lists (2026-11-20)
Two private rows on top of the home in the Moonfin phone, tablet and desktop apps (desktop 2026-11-22).

| Row | Shows | Order | Gone when |
|---|---|---|---|
| 📱 Your phone version requests · 📱 Deine angefragten Handy-Versionen | titles **you** asked a phone version of: being prepared (entry with ⏳ band: searching / downloading x % / converting soon / converting x % / checking / almost ready), ready (the title itself), nothing smaller found (band "No smaller version") | newest request first | you downloaded it (moves to the next row), 14 days after ready; nothing smaller: 2 days |
| 📲 On your phone · 📲 Auf deinem Handy | what the download hook sent to **your** phone (`/phone/sent.jsonl`) | newest first | 14 days after the download |

| What | Where |
|---|---|
| Sync | `scripts/phone-lists.py` (`--dry-run`, `--check`): inputs `/srv/appdata/phone-versions/state.json` (Movie-Downloads `phone-fetch.py` export, with `requestedBy`) and `sent.jsonl`; one BoxSet per user and row (made on the first entry, then kept: Moonfin hides an empty collection row), private like "For you" (owner tag `hss-phone-u-<userId>` in every other user's `BlockedTags`); a title being prepared is its own small entry set (the real title inside) with an uploaded poster + thumb carrying the status band, so no shared poster changes. Lock shared with `moonbase.py` / `media-bar.py` |
| Where it shows | Moonfin's `mobile` and `desktop` profile `homeSections`, rows 1–2: Moonfin uses `mobile` on every Android and iOS phone **and tablet**, `desktop` on Windows, macOS and Linux, `tv` on TV (Moonfin-Core `plugin_sync_service.dart` `_profileName`, `platform_detection.dart`, read 2026-11-20 and 2026-11-22); a profile's own `homeSections` replace the global ones (Moonbase `ResolveHomeLayout`), so TV and the web client never see them. Empty rows are hidden by the app (`home_view_model.dart`). `moonbase.py` counts the two rows as no own choice and keeps them on top when it moves a user to a new default layout. Jellyfin's own phone apps (web client) share the web home: not there |
| Set ids | Jellyfin keeps a set in the folder `<name> [boxset]` and derives its id from that path, so a shown name alone gave two users one set (2026-11-22: the canary's set took over the owner's). Each set is made under its own folder name `hss-phone <userId> sent` / `ready` / `entry <itemId>` and renamed at once (a rename keeps the folder); a new set that comes back as another phone set is not taken over (logged). Sets made before keep their folder (no move needed: no new set uses a shown name) |
| Series and seasons | 2+ episodes of one series are one card in both rows: the season when all are from one season, else the series. All ready → that season or series itself (season: tap → season page → Download All, "All episodes"); else an entry set "<Series> S01" (or "<Series>") with the band "4 of 6 ready · Downloading 40 %" (the slowest episode names the state) or "5 of 6 ready · 1 no smaller version"; a downloaded episode leaves the group, a single one left is shown on its own (owner 2026-11-21; series grouping 2026-11-21) |
| Tap | ready title: its own page, Download → a smaller quality gets the phone version (Original = the full file, 2026-11-22); an entry being prepared: a page with the title in it (one more tap) and the status in its text |
| Language | row names per user from the Jellyfin display language (web Settings → Display, `DisplayPreferences` `language`): German = DE, else EN; the poster bands and entry texts are English for everyone (owner 2026-11-20) |
| Updates | `jellyfin-phone-lists.path` after each `state.json` export (phone-fetch runs every 2 min while awake) or a new `sent.jsonl` line; `jellyfin-phone-lists.timer` hourly (expiry). Same inputs within 50 min = skipped. The app reloads the rows' content on start and on return to the app; a row new to the layout (a user's first entry) shows only after the app is fully closed and reopened (owner phone 2026-11-20: resume fetched the sets but did not draw them) |
| Install | `cp systemd/jellyfin-phone-lists.* ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now jellyfin-phone-lists.path jellyfin-phone-lists.timer`; log `journalctl --user -u jellyfin-phone-lists.service` |
| Tested | Moonfin for Android (owner phone 2026-11-20 12:22): both rows on top after an app restart, newest first, MaXXXine (failed release) with the "No smaller version" band, Rings of Power S03E06 ready; 2026-11-21 Download All of A Knight of the Seven Kingdoms S1: the 6 episodes refused while preparing (Moonfin goes on with the next), all 6 ready in ~8 min. A collection page (row title) offers Download All as "All movies" on every collection: hard-coded in Moonfin (`item_detail_screen.dart`) |
| Tested (set ids) | 2026-11-22: canary + owner both with "📲 On your phone" → two sets, own folders, each visible only to its owner, the owner's items and home rows unchanged; canary set deleted, canary disabled again |
| Tests | `cd scripts && python3 -m unittest test_phone_lists test_moonbase test_media_bar test_trending_art`; checks `jf.phone-lists`, `jf.phone-lists-units`, `jf.popular-phone-sent` |
| Undo | `systemctl --user disable --now jellyfin-phone-lists.path jellyfin-phone-lists.timer`; delete the BoxSets tagged `hss-phone` and drop the two rows from each user's `mobile.homeSections` (backup `~/backups/jellyfin/*-phone-lists`) |

## Moonfin converted downloads off (2026-11-19)
Moonfin's download qualities High/Medium/Low/Mobile (`/Videos/{id}/stream?Static=false`) never reach Jellyfin as asked. Since 2026-11-22 a phone app and Moonfin on a computer get the phone version instead ("Phone versions"), a TV the TV refusal; every other client (Moonfin for Web, unknown apps) is still refused as below. Original download, direct play and HLS transcoding stay.

| What | Where |
|---|---|
| Refusal | fastpi Traefik router `jellyfin-converted-download-block` (HomeLab-FastPi `Docker/Traefik/traefik/dynamic/jellyfin.yml`) → `jellyfin-popular:8097/hss-popular/converted/<id>` (until 2026-11-22 `/hss-popular/download-blocked`, still answered), never Jellyfin; beefy asleep or `popular` down → bodiless 403 (no wake) |
| Pop-up | `popular/app.py` `download_blocked` (from `converted_download` for a client that is no phone app or TV): 403; in the background the caller's own session on the request's `DeviceId` (token `ApiKey` checked with `/Users/Me`, session `UserId` must match) gets `POST /Sessions/{id}/Message` "📱 Download / Converted downloads are switched off. Please choose 'Original'. …", 15 s |
| De-dup | one pop-up per `DeviceId` per 2 min (in memory, max 256 devices); the URL is logged without its query (it holds the `ApiKey`) |
| Logs | `sudo docker logs jellyfin-popular \| grep "download notice"` → `sent` / `no session` / `bad token` |
| Tests | `cd popular && python3 -m unittest test_app.DownloadBlocked test_app.ConvertedDownload`; checks `jf.popular-download-blocked`, fastpi `traefik.moonfin-converted-download-block`, `traefik.download-notice` |

## Moonfin requests (Seerr facade) (2026-10-30)
Moonfin's Seerr screens (discover, details, request dialog, my requests) talk to the facade instead of Seerr. Every request still follows the Popular rules (allow-list, 10 per user per 7 days, 30 per day, audit). Moonbase's Seerr URL is `http://jellyfin-popular:8099`, set by `scripts/moonbase.py` (live, no Jellyfin restart; check `GET /Moonfin/Seerr/Config`).

| | |
|---|---|
| Where | `popular/facade.py`, listener `:8099` in `jellyfin-popular`, `jellyfin` network only (no `ports`, no labels). Off (`facade off: no key` in the log) when `secrets/popular/facade.secret` is missing |
| Who | signed-in Jellyfin users, by Quick Connect (Moonbase approves the code) or, Smart-TV Moonfin, Jellyfin username + one-time TV code (below); every user gets Seerr permissions 8224 (request) and a synthetic id ≥ 1000001, never admin |
| Endpoints | `GET` discover, search, details, genres, quota, own requests, service info; `POST request` (movie, TV season on the allow-list); sign-in/out under `auth/`; everything else 404 (GET) or 403 |
| Errors | JSON only, never HTML, never a redirect: 400 bad body, 401 not signed in, 403 refused (4K, title not listed, quota, other write), 404 unknown or unsupported path, 409 already requested or available, 413 body too big, 415 wrong content type, 429 rate limit (sign-in limits, more than 10 requests per minute), 502 Seerr error, 503 Jellyfin unreachable or "Requests are not set up" |
| Quota | the quota row shows the Popular limit (administrators: `limit: 0` = unlimited, restricted only when the daily cap is used up); `restricted` makes Moonfin disable Submit and show "Request limit reached" |
| Refused request | Moonfin's details page shows nothing when a request is refused; the visible signal is the quota row (`restricted`) |
| Smart-TV / Samsung Moonfin | password-only sign-in: the password is a one-time code, see "Samsung TV: sign in with a one-time code" |
| Deviation | deny-by-default: only the listed read paths exist, other Seerr screens stay empty on purpose |
| Owned films | `GET movie/{id}` of a film in the library (media status 4/5) has no `collection`: Moonfin otherwise resolves a list BoxSet (no own TMDB id) through its first member's franchise and shows the franchise's other films as missing ("Netflix · Movies" listed The Two Towers). Franchise BoxSets use their own TMDB id and keep their missing titles; cost: no collection banner in the Seerr tab of an owned film |
| Search (2026-11-19) | a title search drops titles already available (media status 5): Moonfin's search lists them under the library rows, "Requests" (and its count) shows only what can still be requested. Partly available series (4), requested and processing titles stay. `totalResults` shrinks by the dropped hits, paging unchanged. A query that is an IMDb id (`tt…`) stays whole: Moonfin resolves a library item's Seerr details through it. Moonfin falls back to a title search only for an item without a TMDB id or when a details lookup fails (every library title has a TMDB id, 2026-11-19); such a fallback finds no owned title |
| Seerr service user | `jellyfin-popular`: local Seerr user, permissions 160 (REQUEST + AUTO_APPROVE), created once (2026-10-30, owner-approved) via `core.service_user(create=True)`. Random password `secrets.token_urlsafe(32)`, never stored or logged; the facade and Popular use the Seerr API key + `X-Api-User` impersonation, so no password file exists |
| Recreate service user | `sudo docker exec -w /app jellyfin-popular python3 -c 'import app; s = app.make_core().service_user(create=True); print(s["id"], s["permissions"], s.get("userType"))'` |
| Stray device | a sign-in that times out after Jellyfin issued the token can leave an `hss-seerr-*` device row; accepted. The facade always calls `/Sessions/Logout` with the token it got (in a `finally`), so no valid token lingers. Devices are never deleted |

| Task | Command (in `Docker/Jellyfin/`) |
|---|---|
| Tests | `cd popular && python3 -m unittest test_app test_facade` |
| Deploy | `bash scripts/backup-config.sh seerr-facade && sudo docker compose up -d --no-deps popular && sudo docker compose restart popular` |
| Check | `../_global/scripts/post-update-check.sh Jellyfin` (ids `jf.facade-*`) |
| Logs | `sudo docker logs jellyfin-popular \| grep facade` (`facade refused …` = a Moonfin path we do not serve) |
| Rotate key | replace `secrets/popular/facade.secret` (64 hex, 600, uid 65128), redeploy: everyone is signed out and signs in again |

### Samsung TV: sign in with a one-time code (2026-10-30)
Smart-TV Moonfin (Samsung/Tizen) has no Quick Connect: it sends username + password to Jellyfin `POST /Moonfin/Seerr/Login`, and Moonbase posts them server-side to the facade `auth/jellyfin` (`{username, password}`) or `auth/local` (`{email, password}`). The facade takes the password only as a one-time code.

1. On a phone or computer: Jellyfin web, Popular movies or shows, **Code for TV** (top right).
2. On the TV in Moonfin: Settings, Requests sign-in, method Jellyfin account: username = your Jellyfin username, password = the code (case, spaces and dashes do not matter).

| | |
|---|---|
| Code | 10 characters from `ABCDEFGHJKMNPQRSTUVWXYZ23456789` (no 0/O/1/I/L), `secrets.choice` (CSPRNG), about 49 bits; valid 10 min, once; a new code replaces the previous one; when it runs out the page shows "Code expired" instead |
| Issue | `POST /hss-popular/tv-code` body `{}`, the user only from their own token (`/Users/Me`), browser Origin only, never a user id from the client; 5 codes per user per hour (429, counted in the refusal counters, not one audit line each); shares the 10 POSTs per user per minute of `request` |
| Storage | memory only, HMAC-SHA256 under a random per-process key, bound to the Jellyfin user id and name; consumed atomically under a lock. A restart drops every code (codes live 10 min, nothing worth persisting, nothing on disk) |
| Sign-in | username matched case-insensitively against the code's user, then Jellyfin is asked for that user id (disabled/deleted → 403, renamed → 401); same session, cookie, permissions and 5 sign-ins per hour as Quick Connect, never admin |
| Brute force | constant-time compare, also for unknown names; one generic 401 for every wrong name or code; 5 failures per name in 15 min lock that name for 15 min and burn its code (unknown names too); a new code lifts the lock. An empty name or code is a plain 401 and never counted (the post-update check posts `{}`). Every TV sign-in reaches the facade from the Jellyfin container, so a per-IP limit would be global: instead 20 failures per minute brake all code sign-ins for that minute (short, so one user cannot lock everyone out for long) |
| Targeted lockout | accepted, availability only: anyone who can reach the sign-in (any signed-in Jellyfin user via Moonbase) can lock a named user's TV code sign-in for 15 min with 5 wrong codes, or brake everyone's for a minute; the victim issues a new code to lift their lock. Quick Connect is unaffected |
| Identity | Moonbase does not send the calling Jellyfin user to the facade, so the TV's Jellyfin user is not compared with the code's user: a code typed on someone else's TV signs that TV in as the code's owner (accepted: the owner handed out the code) |
| Logs | audit.jsonl: `tv code: issued`, `tv code: sign-in`, `tv code: refused: …`, `tv code: brake` (no name); container log: `facade tv code failed <tag>` / `lockout`, tag = 8 hex of a keyed hash of the name (repeats of one name line up; a code typed as the name never shows), not in audit.jsonl, so a flood cannot rotate request history out. Never the typed name, the code, tokens or cookies |
| Deploy | backend: `bash scripts/backup-config.sh tv-code && sudo docker compose up -d --no-deps popular && sudo docker compose restart popular`; page button: `bash scripts/backup-config.sh tv-code-ui && python3 scripts/popular-ui.py` |
| Check | `jf.popular-tv-code-refusals` (no token 401, foreign Origin 403, API key 401) |

## IMDb link and rating (2026-10-25)
- Film and series pages (web) show an **IMDb** and **TMDB** link row (`ExternalUrls`, built from `ProviderIds`); all 9 items have both IDs, nothing to fix. Apps show no link row.
- IDs come from the TMDb provider on library scan / refresh. New item without IMDb link: Refresh metadata (not "Replace all") on the item.
- Rating shown is the IMDb rating: plugin **IMDb Ratings NG 6.1.0** (repo `https://verybadsoldier.github.io/jellyfin-plugin-imdbratings-ng/manifest.json`, targetAbi 12.0.0.0). It reads IMDb's public datasets (`datasets.imdbws.com`, personal non-commercial use), no account or key, and writes CommunityRating.
- Enabled as metadata downloader on Movies (Dashboard -> Libraries -> Movies); Shows use the defaults, which include it. Scheduled task "Update IMDb Ratings" runs daily at 03:00; ratings also apply on Refresh metadata.
- Verified: Ikiru 8.314 -> 8.3, The Secret in Their Eyes 7.965 -> 8.2 (= IMDb dataset).
- Rollback: stop jellyfin, remove `/srv/appdata/jellyfin/data/plugins/IMDb Ratings NG_*`, start. Pre-change backup: `/srv/appdata/jellyfin-pre-imdb-2026-10-25.tgz` (root, mode 600).

**Rebuild** (`jellyfin-local`, FROM `lscr.io/linuxserver/jellyfin` + the OpenCL mods image by digest): weekly by `rebuild-local` (Sat 04:27, `Docker/_global/rebuild-local.conf`): OpenCL image test, `/health` check, rollback; deferred while anyone plays (`scripts/no-playback.py`, test `scripts/test_no_playback.py`). The post-update check first waits (max 180 s, `scripts/wait-ready.py`) until every checked plugin is loaded: right after a restart `/Plugins` is empty. New linuxserver tag: bump it in `Dockerfile`, then `sudo docker compose up -d --build --pull`.
