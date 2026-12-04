# Transcode limits

How many streams of each kind beefy transcodes at once, each at least 1.2× realtime. Read by fastpi's Activity page (the Watching marks) and the evening digest; spec: fastpi repo `docs/specs/activity-transcode-marks.md`.

| Kind (part) | Test file (picked by `capture`, SSD only) | What Jellyfin does |
|---|---|---|
| `4k` | 4K HEVC SDR | scales to 1080p (`VideoResolutionNotSupported`) |
| `hdr` | 4K HEVC HDR10 | tone-maps to 1080p SDR (`VideoRangeTypeNotSupported`) |
| `subtitles` | 1080p H.264 with picture (PGS) subtitles | burns them in (`SubtitleCodecNotSupported`) |
| `audio` | 1080p H.264 with EAC3 | copies the video, EAC3 → AAC (`AudioCodecNotSupported`) |

## How it measures

| Step | What |
|---|---|
| Command | Jellyfin's own ffmpeg command per kind, copied from its transcode log of a real play (`capture`) into `commands.json` with the file's item id; output to null instead of HLS, the input looped |
| Copies | 1, 2, 3 … at once (audio 1, 2, 4, 6, 8, 12, 16, 20, 24, then narrowed down), each in a throw-away container of the Jellyfin image (`/dev/dri`, Jellyfin's uid, no network, no capabilities, media read-only), 3 min per step |
| Limit | the most copies at once where every copy stays ≥ 1.2× realtime (after a 30 s warm-up); "+" (`capped`) = even the top step was fast enough. CPU, GPU (busiest iGPU engine) and RAM per step from the idle watcher's `/run/beefy-activity/resources.json`; "ran out" = GPU or CPU ≥ 85 % on the first slow step |
| Free | only while no Jellyfin stream plays and no other job runs (`chapters.py`, PGS, `tesseract`, `mkvmerge`, `mkvextract`, any other ffmpeg, `chapters`, `pgs-subtitles`, `upscale`, `subtitle-translate` units while active or starting); checked before every step and every 10 s in it: a step stops at once when someone starts watching and is repeated when free (checks every 2 min) |
| Result | `/var/lib/transcode-limits/limits.prom`, written after each part (parts not measured keep their last value) and `steps.json` (every step); fastpi's `beefy-idle-pull` copies the file |

## Commands (on beefy)

| What | Command |
|---|---|
| Run now (waits up to 150 min for free) | `sudo systemctl start transcode-limits.service`, follow: `journalctl -u transcode-limits -f` |
| Last result as a table ("running" during a run, "no run yet" without one) | `sudo ./transcode-limits.py show` |
| New command after a Jellyfin update, or when the test file is gone | `sudo ./transcode-limits.py capture hdr` (also `4k`, `subtitles`, `audio`), then commit `commands.json` |
| Test transcodes (Activity page checks) | `./canary-transcodes.py start` (4K HDR + picture subtitles and an audio-only play, 15 min; `--minutes N`, kinds `hdr-subs audio hdr 4k subtitles`), `./canary-transcodes.py status`, `./canary-transcodes.py stop` |
| Timer | `./install.sh`: `transcode-limits.timer` first Sunday of the month 04:48 (after the night window, `Server/9-Night-Schedule.md`); holds `beefy-keep-awake on transcode-limits` while running, gives up waiting at 07:18, stops by 08:48 |
| Tests | `python3 -m unittest test_limits` |

Test plays use the Jellyfin user `canary-test`: enabled only while they run (`Policy.IsDisabled`), disabled again on stop, on the time limit and on failure; each kind signs in its own device `activity-test-<kind>` by Quick Connect and signs it out at the end (devices are never deleted).
