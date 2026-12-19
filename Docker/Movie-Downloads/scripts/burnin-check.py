#!/usr/bin/env python3
"""Burnt-in check (README "Burnt-in check", docs/specs/burnin-check.md): a static corner logo or burnt-in subtitles in a video, found by looking at frames.
Frames: N keyframes spread over the film, grey 480x270, from the Jellyfin image's ffmpeg in a throw-away container (Jellyfin's uid, no network, no capabilities, read-only).
Logo: edges that stay in place in most frames, in a corner, after straight lines (letterbox, pillarbox) are dropped. Subtitles: an outlined bright text line, centred, in the lower part, at the same height in several frames; a frame with as much text higher up (an intertitle card) does not count.
New downloads (run): the clamav-queue worker's checked files (quality-results.jsonl, like quality-block). Hit still in the queue: removed with blocklist, searched again. Hit already imported: file kept, its quality set to Unknown in Radarr/Sonarr (any clean release is then an upgrade, also a lower resolution), release blocklisted, searched again. No new grab after 24 h: one short Telegram (file kept). The test film and hand imports are never acted on. BC_ACTION=log decides and records only.
Mark (mark): one library film ('Title (Year)'), episode ('Show S01E02') or file by hand, the same treatment as a download hit that was imported (set_unknown, grab blocklisted, searched again); the test film is refused, several matches are listed and refused.
Library (library run): report only, one file at a time, pauses during playback and 03:50-04:50, resumable.

Usage: scripts/burnin-check.py check <file>...            report only, prints the verdict (root: docker)
       scripts/burnin-check.py run [--dry-run]             new downloads (systemd/burnin-check.path and .timer, root)
       scripts/burnin-check.py status                      last download entries
       scripts/burnin-check.py library run [--limit N]     one-off library run, report only (sudo systemctl start burnin-library)
       scripts/burnin-check.py library status
       scripts/burnin-check.py mark <title|file> [--dry-run]   one library title or file: quality Unknown, grab blocklisted, searched again (file kept; no root)
       scripts/burnin-check.py -h | --help"""
import collections
import fcntl
import html
import importlib.util
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


lc = _load("library_check", HERE / "library-check.py")
qb = lc.qb
lb = qb.lb

W, H, N = 480, 270, 40
LIVE_RANGE, LIVE_MIN = 30, 10
EDGE, LOGO_SHARE, LOGO_MIN, LINE_SHARE = 24, 0.6, 60, 0.4
CORNER_W, CORNER_H = 0.3, 0.25
BRIGHT, DROP, STROKE_RUN = 150, 70, 6
STROKE_MIN, CENTRE, SUB_FRAMES, SUB_ROWS, BAND = 60, 0.1, 6, 16, 6
LOWER, MIDDLE = (0.6, 0.98), (0.2, 0.55)

STATE = pathlib.Path(os.environ.get("BC_STATE", "/home/buntu/.local/state/movie-downloads/burnin-check.json"))
LIBRARY_STATE = pathlib.Path(os.environ.get("BC_LIBRARY_STATE", "/home/buntu/.local/state/movie-downloads/burnin-library.json"))
RESULTS = pathlib.Path(os.environ.get("BC_RESULTS", "/var/lib/clamav-scan/textfile/quality-results.jsonl"))
EVENTS = pathlib.Path(os.environ.get("BC_EVENTS", "/home/buntu/.local/state/movie-downloads/burnin-events"))
ACTION = os.environ.get("BC_ACTION", "act")
ALERT = os.environ.get("BC_ALERT", str(HERE.parent.parent / "_global" / "scripts" / "oob-alert.sh"))
BRANCHES = os.environ.get("BC_BRANCHES", "/srv/.disks/ssd-hot:/srv/.disks/ssd-hot2:/srv/.disks/hdd-cold").split(":")
MOUNTS = (("/srv/dlpool", "/data"), ("/srv/video", "/video"))
FFMPEG, FFPROBE = "/usr/lib/jellyfin-ffmpeg/ffmpeg", "/usr/lib/jellyfin-ffmpeg/ffprobe"
PROBE_USER = "65108:1100"
LOCK = "/run/lock/burnin-check.lock"
LIBRARY_LOCK = "/run/lock/burnin-library.lock"
PENDING_HOURS, REPLACE_HOURS, MAX_TRIES, KEEP_DAYS = 24, 24, 3, 180
QUIET = (22, 7)
SKIP_NAMES = (" - 2160p upscale.",)
SAMPLE_STEM = re.compile(r"(^|[-. ])sample$", re.I)


def is_sample(path):
    """A release's sample clip (the apps never import it): stem `sample` or ending in -sample/.sample/ sample, or directly in a Sample(s) folder."""
    folder, _, name = path.rpartition("/")
    return bool(SAMPLE_STEM.search(name.rsplit(".", 1)[0])) or folder.rpartition("/")[2].lower() in ("sample", "samples")


def live_frames(frames):
    return [f for f in frames if f and len(f) == W * H and max(f) - min(f) > LIVE_RANGE]


def logo(frames):
    """(corner, pixels) of the strongest static corner mark, pixels = edge pixels present in LOGO_SHARE of the frames, lines dropped."""
    cw, ch = int(W * CORNER_W), int(H * CORNER_H)
    best = (None, 0)
    for name, (x0, y0) in (("top left", (0, 0)), ("top right", (W - cw, 0)), ("bottom left", (0, H - ch)), ("bottom right", (W - cw, H - ch))):
        cnt = collections.Counter()
        for f in frames:
            for y in range(y0 + 1, y0 + ch - 1):
                r, up, dn = y * W, (y - 1) * W, (y + 1) * W
                for x in range(x0 + 1, x0 + cw - 1):
                    if abs(f[r + x + 1] - f[r + x - 1]) + abs(f[dn + x] - f[up + x]) >= EDGE:
                        cnt[(x, y)] += 1
        need = LOGO_SHARE * len(frames)
        half = [k for k, v in cnt.items() if v >= need / 2]
        rows = collections.Counter(y for _, y in half)
        cols = collections.Counter(x for x, _ in half)
        line_rows = {y + d for y, c in rows.items() if c >= cw * LINE_SHARE for d in (-1, 0, 1)}
        line_cols = {x + d for x, c in cols.items() if c >= ch * LINE_SHARE for d in (-1, 0, 1)}
        n = sum(1 for (x, y), v in cnt.items() if v >= need and y not in line_rows and x not in line_cols)
        if n > best[1]:
            best = (name, n)
    return best


def strokes(f, y):
    """Short bright runs with a steep drop on both sides in row y (text strokes): count and their x centres."""
    r = y * W
    row = f[r:r + W]
    n, xs, x = 0, [], 2
    while x < W - 3:
        v = row[x]
        if v >= BRIGHT and (row[x - 1] < v - DROP or row[x - 2] < v - DROP):
            e = x
            while e < W - 3 and row[e + 1] >= BRIGHT and e - x < STROKE_RUN:
                e += 1
            if e - x < STROKE_RUN and (row[e + 1] < row[e] - DROP or row[e + 2] < row[e] - DROP):
                n += 1
                xs.append((x + e) / 2)
            x = e + 1
        else:
            x += 1
    return n, xs


def text_line(f):
    """(row, strokes, centre share) of the densest BAND-row window in the lower part; (None, 0, 0) when it is no subtitle line (off centre or an intertitle card)."""
    y0, y1 = int(H * LOWER[0]), int(H * LOWER[1])
    prof = [strokes(f, y) for y in range(y0, y1)]
    best, by = 0, 0
    for y in range(len(prof) - BAND):
        s = sum(p[0] for p in prof[y:y + BAND])
        if s > best:
            best, by = s, y
    if best < STROKE_MIN:
        return None, best, 0
    xs = [x for p in prof[by:by + BAND] for x in p[1]]
    cx = sum(xs) / len(xs) / W
    if abs(cx - 0.5) > CENTRE:
        return None, best, cx
    m0, m1 = int(H * MIDDLE[0]), int(H * MIDDLE[1])
    for yy in range(m0, m1 - BAND, 3):
        if sum(strokes(f, y)[0] for y in range(yy, yy + BAND)) * 2 >= best:
            return None, best, cx
    return y0 + by, best, cx


def subtitles(frames):
    """(frames with a subtitle line at one height, that height as a share of the picture)."""
    rows = [r for r, _, _ in (text_line(f) for f in frames) if r is not None]
    if not rows:
        return 0, None
    mid = sorted(rows)[len(rows) // 2]
    near = [r for r in rows if abs(r - mid) <= SUB_ROWS]
    return len(near), round(mid / H, 2)


def analyse(frames):
    live = live_frames(frames)
    if len(live) < LIVE_MIN:
        return {"verdict": "error", "why": f"only {len(live)} usable frames", "frames": len(live)}
    corner, pixels = logo(live)
    subs, row = subtitles(live)
    out = {"verdict": "clean", "frames": len(live), "logo": None, "subtitles": None, "logoPixels": pixels, "subtitleFrames": subs}
    if pixels >= LOGO_MIN:
        out["logo"] = {"corner": corner, "pixels": pixels}
    if subs >= SUB_FRAMES:
        out["subtitles"] = {"frames": subs, "row": row}
    if out["logo"] or out["subtitles"]:
        out["verdict"] = "hit"
    return out


def describe(res):
    parts = []
    if res.get("logo"):
        parts.append(f"logo {res['logo']['corner']}")
    if res.get("subtitles"):
        parts.append(f"burnt-in subtitles ({res['subtitles']['frames']} of {res['frames']} frames)")
    return ", ".join(parts) or res.get("why") or "clean"


def inside(path):
    for host, mnt in MOUNTS:
        if path == host or path.startswith(host + "/"):
            return mnt + path[len(host):]
    if path.startswith("/data/"):
        return path
    raise ValueError(f"not under {', '.join(h for h, _ in MOUNTS)} or /data: {path}")


class Sampler:
    """ffmpeg in a throw-away container of the Jellyfin image: Jellyfin's uid, no network, no capabilities, the pool read-only (/srv/dlpool at /data, /srv/video at /video)."""

    def __init__(self, name, image=None):
        self.name, self.image = name, image

    def start(self):
        image = self.image or lc.jellyfin_image()
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True)
        vols = [a for host, mnt in MOUNTS for a in ("-v", f"{host}:{mnt}:ro")]
        subprocess.run(["docker", "run", "-d", "--rm", "--name", self.name, "--network", "none", "--user", PROBE_USER, "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                        "--read-only", "--cpu-shares", "2", "--pids-limit", "64", "--memory", "1g", *vols, "--entrypoint", "sleep", image, "infinity"],
                       check=True, capture_output=True, text=True)

    def run(self, *args, timeout=120):
        return subprocess.run(["docker", "exec", self.name, "nice", "-n", "19", "ionice", "-c", "3", *args], capture_output=True, timeout=timeout)

    def alive(self):
        p = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", self.name], capture_output=True, text=True)
        return p.stdout.strip() == "true"

    def frames(self, path):
        p = inside(path)
        r = self.run(FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "json", p, timeout=60)
        try:
            duration = float(json.loads(r.stdout)["format"]["duration"])
        except (ValueError, KeyError, TypeError):
            if not self.alive():
                raise lc.ProbeGone(f"sampler container {self.name} is gone") from None
            return None
        out = []
        for i in range(N):
            t = duration * (0.04 + 0.92 * (i + 0.5) / N)
            try:
                r = self.run(FFMPEG, "-v", "error", "-skip_frame", "nokey", "-ss", f"{t:.2f}", "-i", p, "-frames:v", "1",
                             "-vf", f"scale={W}:{H}:flags=area,format=gray", "-f", "rawvideo", "-")
            except subprocess.TimeoutExpired:
                out.append(None)
                continue
            out.append(r.stdout if len(r.stdout) == W * H else None)
        return out

    def check(self, path):
        try:
            frames = self.frames(path)
        except ValueError as e:
            return {"verdict": "error", "why": str(e)[:200]}
        if frames is None:
            return {"verdict": "error", "why": "ffprobe could not read the duration"}
        return analyse(frames)

    def stop(self):
        subprocess.run(["docker", "rm", "-f", self.name], capture_output=True)


def load_state(path):
    p = pathlib.Path(path)
    data = json.loads(p.read_text()) if p.exists() else {}
    if not isinstance(data, dict):
        raise ValueError(f"{p.name}: not an object")
    return {"entries": list(data.get("entries") or []), "seen": dict(data.get("seen") or {}), "pending": dict(data.get("pending") or {})}


def quiet(now):
    h = time.localtime(now).tm_hour
    return h >= QUIET[0] or h < QUIET[1]


def unknown_quality(app, api):
    q = next(d["quality"] for d in api("GET", "/qualitydefinition") or [] if d["quality"]["name"] == "Unknown")
    return {"quality": q, "revision": {"version": 1, "real": 0, "isRepack": False}}


def set_unknown(app, api, file_id):
    """The file stays; Radarr/Sonarr rank any allowed release above Unknown, so the next search replaces it (quality before score)."""
    if app == "radarr":
        api("PUT", "/moviefile/editor", body={"movieFileIds": [int(file_id)], "quality": unknown_quality(app, api)})
    else:
        api("PUT", "/episodefile/editor", body={"episodeFileIds": [int(file_id)], "quality": unknown_quality(app, api)})


def search(app, api, title_id, episodes):
    api("POST", "/command", body={"name": "MoviesSearch", "movieIds": [title_id]} if app == "radarr" else {"name": "EpisodeSearch", "episodeIds": episodes})


def tries(state, key, now):
    return sum(1 for e in state["entries"] if e.get("key") == key and e.get("acted") and (lb.epoch(e.get("at")) or now) >= now - 30 * 86400)


def entry_for(app, title, x, res, now, file_name, download_id, release, episodes=()):
    kind = "movie" if app == "radarr" else "tv"
    key = f"{kind}/{title['tmdbId']}" if title.get("tmdbId") else f"{app}:{title.get('id')}"
    if episodes:
        key += "/e" + ",".join(str(e) for e in sorted(episodes))
    return {"at": lb.ts(now), "app": app, "key": key, "arrId": title.get("id"), "title": title.get("title"), "year": title.get("year"), "fileName": file_name,
            "downloadId": download_id or None, "release": (release or "")[:200] or None, "found": describe(res), "logo": res.get("logo"), "subtitles": res.get("subtitles"),
            "episodes": sorted(episodes), "file": "kept", "acted": False, "blocked": False, "searched": False, "state": "noted", "note": "", "checkedAt": x.get("at")}


def act_queue(app, api, q, e, dry, action):
    if dry or action == "log":
        e["note"] = "dry run" if dry else "log only"
        return
    api("DELETE", f"/queue/{q['id']}", {"removeFromClient": "true", "blocklist": "true", "skipRedownload": "false"})
    e.update(file="never imported", acted=True, blocked=True, searched=True, state="searching")


def act_imported(app, api, rec, title, e, dry, action, state, now):
    if not rec.get("downloadId"):
        e["note"] = "imported by hand (no download id): kept"
        return
    if tries(state, e["key"], now) >= MAX_TRIES:
        e.update(state="kept", note=f"{MAX_TRIES} burnt-in releases in 30 days: kept, nothing searched")
        return
    if dry or action == "log":
        e["note"] = "dry run" if dry else "log only"
        return
    path = rec["data"].get("importedPath")
    if app == "radarr":
        files = api("GET", "/moviefile", {"movieId": title["id"]}) or []
    else:
        files = api("GET", "/episodefile", {"seriesId": title["id"]}) or []
    fid = next((f["id"] for f in files if f.get("path") == path), None)
    notes = []
    if fid is None:
        notes.append("file not found in the app: quality not changed")
    else:
        try:
            set_unknown(app, api, fid)
            e["file"] = "kept, quality Unknown"
        except (lb.ApiError, StopIteration) as err:
            notes.append(f"quality not changed: {err}")
    grab = lb.find_grab(api, rec["downloadId"])
    if grab is None:
        notes.append("no grab event: not blocklisted")
    else:
        try:
            api("POST", f"/history/failed/{grab['id']}")
            e["blocked"] = True
        except lb.ApiError as err:
            notes.append(f"not blocklisted: {err}")
    try:
        search(app, api, title["id"], e["episodes"])
        e["searched"] = True
    except lb.ApiError as err:
        notes.append(f"search failed: {err}")
    e.update(acted=True, state="searching", note="; ".join(notes))


def locate(apis, path):
    """('queue', app, api, record) or ('imported', app, api, history records) or None."""
    for app, api in apis.items():
        q = qb.queue_match(api, path)
        if q:
            return "queue", app, api, q
        recs = qb.import_matches(api, path)
        if recs:
            return "imported", app, api, recs
    return None


def file_on_disk(where, x, exists=os.path.exists):
    if exists(host_path(x["path"])):
        return x["path"]
    if where and where[0] == "imported":
        return where[3][0]["data"].get("importedPath")
    return None


def host_path(path):
    if path.startswith("/data/"):
        return "/srv/dlpool" + path[len("/data"):]
    return path


def handle(apis, x, state, check, now, dry=False, action=ACTION, exists=os.path.exists):
    """One result line: ('done', entry or None) or ('pending', None)."""
    path = x["path"]
    if x.get("verdict") not in ("ok", "note") or path.startswith(qb.PHONE_DIR) or any(s in path for s in SKIP_NAMES) or is_sample(path):
        return "done", None
    try:
        where = locate(apis, path)
    except lb.ApiError as err:
        print(f"burnin-check: {path}: {err}, retried later", file=sys.stderr)
        return "pending", None
    if where is None:
        first = state["pending"].setdefault(qb.line_key(x), lb.ts(now))
        return ("done" if now - (lb.epoch(first) or now) > PENDING_HOURS * 3600 else "pending"), None
    target = file_on_disk(where, x, exists)
    if not target:
        return "done", None
    res = check(host_path(target) if target.startswith("/data/") else target)
    if res.get("verdict") != "hit":
        return "done", None
    kind, app, api, data = where
    try:
        if kind == "queue":
            title = api("GET", ("/movie/" if app == "radarr" else "/series/") + str(data.get("movieId") or data.get("seriesId")))
            eps = [data["episodeId"]] if data.get("episodeId") else []
            e = entry_for(app, title, x, res, now, os.path.basename(path), data.get("downloadId"), data.get("title"), eps)
            if app == "radarr" and title.get("tmdbId") == lb.TEST_FILM:
                e["note"] = "test film: kept"
            else:
                act_queue(app, api, data, e, dry, action)
            return "done", e
        rec = data[0]
        title = api("GET", ("/movie/" if app == "radarr" else "/series/") + str(rec.get("movieId") or rec.get("seriesId")))
        eps = sorted({r["episodeId"] for r in data if r.get("episodeId")})
        e = entry_for(app, title, x, res, now, os.path.basename(target), rec.get("downloadId"), rec.get("sourceTitle"), eps)
        if app == "radarr" and title.get("tmdbId") == lb.TEST_FILM:
            e["note"] = "test film: kept"
        else:
            act_imported(app, api, rec, title, e, dry, action, state, now)
        return "done", e
    except lb.ApiError as err:
        print(f"burnin-check: {path}: {err}, retried later", file=sys.stderr)
        return "pending", None


def grabbed_since(app, api, e):
    since = lb.epoch(e["at"]) or 0
    if app == "radarr":
        recs = api("GET", "/history/movie", {"movieId": e["arrId"], "eventType": "grabbed"}) or []
    else:
        recs = api("GET", "/history/series", {"seriesId": e["arrId"], "eventType": "grabbed"}) or []
    for r in recs:
        at = lb.epoch(str(r.get("date") or "")[:19] + "Z")
        if at and at > since and str(r.get("downloadId") or "").lower() != str(e.get("downloadId") or "").lower() and (app == "radarr" or not e["episodes"] or r.get("episodeId") in e["episodes"]):
            return r
    return None


def follow_up(apis, state, now, send, dry=False):
    """Entries still searching: a new grab = replacement on its way; none after REPLACE_HOURS = kept, one short Telegram (held in quiet hours)."""
    for e in state["entries"]:
        if e.get("state") != "searching" or e.get("app") not in apis:
            continue
        try:
            g = grabbed_since(e["app"], apis[e["app"]], e)
        except lb.ApiError as err:
            print(f"burnin-check: {e['title']}: history not readable: {err}", file=sys.stderr)
            continue
        if g:
            e.update(state="replacing", replacement=(g.get("sourceTitle") or "")[:200])
        elif now - (lb.epoch(e["at"]) or now) > REPLACE_HOURS * 3600:
            e["state"] = "kept"
    if dry or quiet(now):
        return
    for e in state["entries"]:
        if e.get("state") == "kept" and not e.get("told"):
            e["told"] = send(f"🖼️ Burnt-in: <b>{html.escape(str(e['title']))}</b> ({e['found']}): no clean release found, file kept. "
                             "Check: <code>scripts/burnin-check.py status</code>")


def sender(script):
    def send(text):
        r = subprocess.run([str(script), text], capture_output=True, text=True, timeout=60)
        if r.returncode:
            print(f"burnin-check: Telegram not sent: {r.stderr.strip()}", file=sys.stderr)
        return r.returncode == 0
    return send


def prune(state, now):
    state["entries"] = [e for e in state["entries"] if (lb.epoch(e.get("at")) or now) >= now - KEEP_DAYS * 86400]
    state["seen"] = {k: v for k, v in state["seen"].items() if (lb.epoch(v) or now) >= now - 30 * 86400}
    state["pending"] = {k: v for k, v in state["pending"].items() if k not in state["seen"]}


def run(apis, check, results, state_path, now, send, dry=False, action=ACTION):
    first = not pathlib.Path(state_path).exists()
    state = load_state(state_path)
    lines = qb.new_lines(results, state)
    if first:
        for x in lines:
            state["seen"][qb.line_key(x)] = lb.ts(now)
        print(f"burnin-check: first run: {len(lines)} earlier result(s) marked as seen, only new downloads are checked", flush=True)
        lines = []
    for x in lines:
        status, e = handle(apis, x, state, check, now, dry, action)
        if status == "pending":
            continue
        state["seen"][qb.line_key(x)] = lb.ts(now)
        if e:
            state["entries"].append(e)
            print(f"{e['app']}: {e['title']} ({e.get('year')}): {e['fileName']}: {e['found']}; file {e['file']}"
                  f"{', blocklisted' if e['blocked'] else ''}{', searched again' if e['searched'] else ''}{'; ' + e['note'] if e['note'] else ''}", flush=True)
    follow_up(apis, state, now, send, dry)
    if not dry:
        prune(state, now)
        lc.save(state_path, state)
    return state


def status(path):
    try:
        state = load_state(path)
    except (OSError, ValueError) as e:
        print(f"burnin-check: {path} unreadable: {e}", file=sys.stderr)
        return 1
    if not state["entries"]:
        print("burnt-in check: no hits yet")
    for e in state["entries"][-30:]:
        print(f"{e['at']} {e['app']}: {e['title']} ({e.get('year')}): {e['found']}: {e['state']}, file {e['file']}{'; ' + e['note'] if e.get('note') else ''}")
    print(f"{len(state['pending'])} checked file(s) not in Radarr/Sonarr yet" if state["pending"] else "next: journalctl -u burnin-check -n 20")
    return 0


def walk(branches):
    files = [(p, v) for p, v in lc.walk(branches) if not any(s in p for s in SKIP_NAMES)]
    cold = [b for b in branches if "hdd" in b]
    # the HDD last, in one go: it spins up once
    return sorted(files, key=lambda f: (any(f[1][2].startswith(b + "/") for b in cold), f[0]))


def library_entry(res, size, mtime, title, at, seconds):
    e = {"size": size, "mtime": mtime, "verdict": res.get("verdict") or "error", "found": describe(res), "logo": res.get("logo"), "subtitles": res.get("subtitles"),
         "logoPixels": res.get("logoPixels"), "subtitleFrames": res.get("subtitleFrames"), "checkedAt": at, "seconds": round(seconds, 1),
         "app": title.get("app"), "key": title.get("key"), "title": title.get("title"), "year": title.get("year")}
    if res.get("why"):
        e["why"] = str(res["why"])[:200]
    return e


def hit_title(e, path):
    """'Film A subtitles', 'Series S01E02 logo' (digest line)."""
    m = re.search(r"S\d{2}E\d{2}", os.path.basename(path), re.I)
    what = " + ".join(w for w, on in (("logo", e.get("logo")), ("subtitles", e.get("subtitles"))) if on)
    return " ".join(x for x in (str(e.get("title") or lc.folder_title(path)["title"]), m.group(0).upper() if m else "", what) if x)


def hit_event(events, e, path, now):
    """One digest event for queue-watchdog.py (kind burnin_hit); the folder belongs to the state dir's owner, which runs the watchdog."""
    events.mkdir(parents=True, exist_ok=True)
    owner = events.parent.stat()
    if events.stat().st_uid != owner.st_uid:
        os.chown(events, owner.st_uid, owner.st_gid)
    f = events / f"{int(now * 1000)}-{os.getpid()}-{abs(hash(path)) % 10**6}.json"
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(json.dumps({"app": "burnin-check", "kind": "burnin_hit", "title": hit_title(e, path), "path": path, "ts": int(now)}, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o644)
    tmp.replace(f)


def library_unchanged(e, size, mtime):
    return isinstance(e, dict) and e.get("size") == size and e.get("mtime") == mtime and e.get("verdict") in ("clean", "hit")


def library_run(deps, limit=None, events=None):
    state = lc.load(deps.state)
    files = walk(deps.branches)
    here = {p for p, _ in files}
    # unreadable files are tried again, so they count only once tried in this run
    state["files"] = {p: e for p, e in state["files"].items() if p in here and e.get("verdict") != "error"}
    todo = [(p, v) for p, v in files if not library_unchanged(state["files"].get(p), v[0], v[1])]
    names = lc.titles(deps.apis) if todo else {}
    r = state["run"]
    now = deps.clock()
    done = lambda: sum(1 for e in state["files"].values() if e.get("verdict") in ("clean", "hit"))
    r.update(state="checking", since=lb.ts(now), updated=lb.ts(now), total=len(files), checked=done())
    r.setdefault("started", lb.ts(now))
    r.pop("finished", None)
    lc.save(deps.state, state)
    n = 0
    try:
        for p, (size, mtime, host) in todo:
            if limit is not None and n >= limit:
                r.update(state="stopped", since=lb.ts(deps.clock()))
                break
            lc.wait(deps, state)
            try:
                st = os.stat(host)
            except OSError:
                state["files"].pop(p, None)
                continue
            if r.get("state") != "checking":
                r.update(state="checking", since=lb.ts(deps.clock()))
            r.update(current=os.path.basename(p), updated=lb.ts(deps.clock()))
            began = time.monotonic()
            res = deps.check(p)
            was_hit = (state["files"].get(p) or {}).get("verdict") == "hit"
            state["files"][p] = library_entry(res, st.st_size, st.st_mtime_ns, names.get(p) or lc.folder_title(p), lb.ts(deps.clock()), time.monotonic() - began)
            r.update(checked=done(), updated=lb.ts(deps.clock()))
            lc.save(deps.state, state)
            n += 1
            e = state["files"][p]
            if e["verdict"] == "hit" and not was_hit:
                hit_event(events or EVENTS, e, p, deps.clock())
            if e["verdict"] != "clean":
                print(f"{e['verdict']}: {e.get('title')}: {os.path.basename(p)}: {e['found']}", flush=True)
        else:
            r.update(state="done", since=lb.ts(deps.clock()), finished=lb.ts(deps.clock()))
    except lc.ProbeGone as e:
        r.update(state="error", since=lb.ts(deps.clock()), why=str(e)[:200])
        raise
    except (KeyboardInterrupt, SystemExit):
        r.update(state="stopped", since=lb.ts(deps.clock()))
        raise
    finally:
        r.pop("current", None)
        r["updated"] = lb.ts(deps.clock())
        lc.save(deps.state, state)
    return state


def library_status(path):
    try:
        state = lc.load(path)
    except (OSError, ValueError) as e:
        print(f"burnin-check: {path} unreadable: {e}", file=sys.stderr)
        return 1
    r, files = state["run"], state["files"]
    if not r:
        print("burnt-in library check: not started\nnext: sudo systemctl start burnin-library")
        return 0
    count = collections.Counter(e.get("verdict") for e in files.values())
    print(f"burnt-in library check: {r.get('state')} since {r.get('since')} · {r.get('checked', 0)} of {r.get('total', 0)} checked · {count['hit']} hits · "
          f"{count['error']} could not be read · updated {r.get('updated')}")
    done = [e for e in files.values() if e.get("seconds")]
    left = r.get("total", 0) - r.get("checked", 0)
    if r.get("state") != "done" and done and left > 0:
        print(f"left: {left} files · about {left * sum(e['seconds'] for e in done) / len(done) / 3600:.1f} h, plus pauses")
    for v in ("hit", "error"):
        for p, e in sorted(files.items(), key=lambda x: (str(x[1].get("title")), x[0])):
            if e.get("verdict") == v:
                print(f"{v}: {e.get('title')} ({e.get('year')}): {os.path.basename(p)}: {e.get('found')}")
    print("next: journalctl -u burnin-library -f   (watch) · sudo systemctl start burnin-library   (resume)" if r.get("state") != "done" else "report only: nothing was changed")
    return 0


class MarkError(Exception):
    pass


EPISODE = re.compile(r"^(.+?)\s+S(\d{1,2})E(\d{1,3})$", re.I)
TITLE_YEAR = re.compile(r"^(.+?)\s*\((\d{4})\)$")
VIDEO = (".mkv", ".mp4", ".avi", ".m4v", ".m2ts", ".ts", ".mov", ".wmv")
LIBRARY_MOUNTS = ("/srv/dlpool", "/srv/video")


def squash(s):
    return re.sub(r"[\W_]+", "", str(s).casefold())


def as_in_app(path):
    for host in LIBRARY_MOUNTS:
        if path.startswith(host + "/"):
            return "/data" + path[len(host):]
    return path


def title_matches(rows, name, year):
    key = squash(name)
    found = [r for r in rows if squash(r.get("title")) == key] or [r for r in rows if key and key in squash(r.get("title"))]
    return [r for r in found if not year or r.get("year") == year]


def movie_items(api, keep):
    out = []
    for m in api("GET", "/movie") or []:
        f = m.get("movieFile") or {}
        if m.get("hasFile") and f.get("id") and keep(m, f):
            out.append({"app": "radarr", "api": api, "title": m, "file": f, "episodes": [], "label": f"{m.get('title')} ({m.get('year')})"})
    return out


def episode_items(api, series, keep):
    """Episodes of the series whose file passes keep(episode, file); a file shared by several episodes is one item."""
    files = {f["id"]: f for f in api("GET", "/episodefile", {"seriesId": series["id"]}) or [] if f.get("id")}
    out = {}
    for e in api("GET", "/episode", {"seriesId": series["id"]}) or []:
        f = files.get(e.get("episodeFileId"))
        if f and keep(e, f):
            item = out.setdefault(f["id"], {"app": "sonarr", "api": api, "title": series, "file": f, "episodes": [], "labels": []})
            item["episodes"].append(e["id"])
            item["labels"].append(f"S{e['seasonNumber']:02d}E{e['episodeNumber']:02d}")
    return [dict(i, label=f"{series.get('title')} {'+'.join(i['labels'])}") for i in out.values()]


def resolve(apis, query):
    """Library items (app, api, title, file, episode ids, label) for a title ('Film (2025)'), 'Show S01E02' or a file path / file name."""
    q = query.strip()
    if "/" in q or q.lower().endswith(VIDEO):
        path = as_in_app(q)
        same = (lambda p: p == path) if "/" in q else (lambda p: os.path.basename(p) == q)
        out = []
        if "radarr" in apis:
            out += movie_items(apis["radarr"], lambda m, f: same(f.get("path") or ""))
        if "sonarr" in apis:
            for s in apis["sonarr"]("GET", "/series") or []:
                out += episode_items(apis["sonarr"], s, lambda e, f: same(f.get("path") or ""))
        return out
    m = EPISODE.match(q)
    if m:
        name, season, number = m.group(1), int(m.group(2)), int(m.group(3))
        ym = TITLE_YEAR.match(name)
        name, year = (ym.group(1), int(ym.group(2))) if ym else (name, None)
        out = []
        if "sonarr" in apis:
            for s in title_matches(apis["sonarr"]("GET", "/series") or [], name, year):
                out += episode_items(apis["sonarr"], s, lambda e, f: (e.get("seasonNumber"), e.get("episodeNumber")) == (season, number))
        return out
    ym = TITLE_YEAR.match(q)
    name, year = (ym.group(1), int(ym.group(2))) if ym else (q, None)
    if "radarr" not in apis:
        return []
    wanted = {m["id"] for m in title_matches(apis["radarr"]("GET", "/movie") or [], name, year)}
    return movie_items(apis["radarr"], lambda m, f: m["id"] in wanted)


def import_download_id(app, api, item):
    """Download id of the import that put this file in the library, from the app's history; None when there is none (hand import)."""
    path, key = ("/history/movie", "movieId") if app == "radarr" else ("/history/series", "seriesId")
    for r in api("GET", path, {key: item["title"]["id"], "eventType": "downloadFolderImported"}) or []:
        if (r.get("data") or {}).get("importedPath") == item["file"].get("path") and r.get("downloadId"):
            return r["downloadId"]
    return None


def mark(apis, query, state, now, dry=False):
    """One library file marked for a clean replacement, the way a burnt-in hit is (set_unknown, grab blocklisted, searched again); the file stays. Returns the printed lines."""
    items = resolve(apis, query)
    if not items:
        raise MarkError(f"no library file matches {query!r} (a film: 'Title (Year)', an episode: 'Show S01E02', or a file path)")
    if len(items) > 1:
        raise MarkError(f"{len(items)} library files match {query!r}, narrow it (add the year, the episode or the file name):\n" + "\n".join(f"  {i['label']}: {os.path.basename(i['file'].get('path') or '')}" for i in items))
    i = items[0]
    app, api, title, f = i["app"], i["api"], i["title"], i["file"]
    if app == "radarr" and title.get("tmdbId") == lb.TEST_FILM:
        raise MarkError(f"{i['label']} is the test film: never marked")
    name = os.path.basename(f.get("path") or "")
    old = ((f.get("quality") or {}).get("quality") or {}).get("name")
    line = f"{app}: {i['label']}: {name}: quality {old} -> Unknown"
    dl = import_download_id(app, api, i)
    if dry:
        return [line + (f", grab {dl} blocklisted" if dl else ", no grab record: not blocklisted") + ", searched (dry run, nothing changed)"]
    set_unknown(app, api, f["id"])
    e = entry_for(app, title, {}, {}, now, name, dl, None, i["episodes"])
    e.update(found="marked by hand", file="kept, quality Unknown", acted=True, state="searching")
    notes = []
    grab = lb.find_grab(api, dl) if dl else None
    if grab is None:
        notes.append("no grab record: not blocklisted")
    else:
        try:
            api("POST", f"/history/failed/{grab['id']}")
            e.update(blocked=True, release=(grab.get("sourceTitle") or "")[:200] or None)
        except lb.ApiError as err:
            notes.append(f"not blocklisted: {err}")
    try:
        search(app, api, title["id"], i["episodes"])
        e["searched"] = True
    except lb.ApiError as err:
        notes.append(f"search failed: {err}")
    e["note"] = "; ".join(notes)
    state["entries"].append(e)
    return [line + (", grab blocklisted" if e["blocked"] else "") + (", searched again" if e["searched"] else "") + ("; " + e["note"] if e["note"] else "")]


def mark_args(args):
    """(query, dry) or None."""
    rest = [a for a in args if a != "--dry-run"]
    return (rest[0], "--dry-run" in args) if len(rest) == 1 and not rest[0].startswith("-") and len(args) - len(rest) <= 1 else None


def mark_command(apis, args, state_path, now):
    parsed = mark_args(args)
    if parsed is None:
        print("usage: scripts/burnin-check.py mark <title|file> [--dry-run]   (a film 'Title (Year)', an episode 'Show S01E02', or a file path; see -h)", file=sys.stderr)
        return 2
    query, dry = parsed
    fresh = {"entries": [], "seen": {}, "pending": {}}
    try:
        lines = mark(apis, query, fresh, now, dry)
        if fresh["entries"]:
            state = load_state(state_path)
            state["entries"] += fresh["entries"]
            lc.save(state_path, state)
    except MarkError as err:
        print(f"burnin-check: {err}\nnext: scripts/burnin-check.py mark <title|file> --dry-run", file=sys.stderr)
        return 1
    except (lb.ApiError, OSError, ValueError, KeyError, StopIteration) as err:
        print(f"burnin-check: {type(err).__name__}: {err}\nnext: check Radarr/Sonarr, then scripts/burnin-check.py mark {query!r} --dry-run", file=sys.stderr)
        return 1
    print("\n".join(lines))
    print("next: scripts/burnin-check.py mark " + repr(query) if dry else "next: scripts/burnin-check.py status   (the new file is grabbed within the day; no clean release: file kept, one Telegram)")
    return 0


def lock_or_exit(path):
    fh = open(path, "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return None
    return fh


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    if argv == ["status"]:
        return status(STATE)
    if argv == ["library", "status"]:
        return library_status(LIBRARY_STATE)
    if argv[0] == "mark":
        if mark_args(argv[1:]) is None:
            return mark_command({}, argv[1:], STATE, time.time())
        return mark_command(lc.real_apis(), argv[1:], STATE, time.time())
    library = argv[:2] == ["library", "run"] and (len(argv) == 2 or len(argv) == 4 and argv[2] == "--limit" and argv[3].isdigit())
    if not (argv[0] == "check" and len(argv) > 1 or argv in (["run"], ["run", "--dry-run"]) or library):
        print("usage: " + __doc__.split("Usage: ", 1)[1].split("\n")[0] + " … (see -h)", file=sys.stderr)
        return 2
    if os.geteuid() != 0:
        print("burnin-check: needs root (docker); next: sudo scripts/burnin-check.py " + " ".join(argv), file=sys.stderr)
        return 1
    if argv[0] == "check":
        s = Sampler("burnin-check-cli")
        try:
            s.start()
            rc = 0
            for f in argv[1:]:
                res = s.check(os.path.abspath(f))
                print(json.dumps({"file": f, **res}, ensure_ascii=False), flush=True)
                rc |= res["verdict"] == "hit"
            return rc
        finally:
            s.stop()
    lock = lock_or_exit(LIBRARY_LOCK if library else LOCK)
    if lock is None:
        print("burnin-check: already running; next: scripts/burnin-check.py " + ("library status" if library else "status"), file=sys.stderr)
        return 1
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    s = Sampler("burnin-library" if library else "burnin-check")
    try:
        if library:
            s.start()
            state = library_run(lc.Deps(BRANCHES, LIBRARY_STATE, s.check, lc.jellyfin_sessions, time.time, time.sleep, lc.real_apis()),
                                int(argv[3]) if len(argv) == 4 else None)
            r = state["run"]
            print(f"burnt-in library check {r['state']}: {r['checked']} of {r['total']} checked\nnext: scripts/burnin-check.py library status")
            return 0
        started = []

        def check(path):
            if not started:
                s.start()
                started.append(1)
            return s.check(path)
        run(lc.real_apis(), check, RESULTS, STATE, time.time(), sender(ALERT), dry=argv[1:] == ["--dry-run"])
        return 0
    except lc.ProbeGone as e:
        print(f"burnin-check: {e}", file=sys.stderr)
        return 1
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        print(f"burnin-check: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    finally:
        s.stop()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
