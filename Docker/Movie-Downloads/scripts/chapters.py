#!/usr/bin/env python3
"""Chapters for films and episodes without them (docs/specs/chapters.md): Intro Skipper segments from Jellyfin + fade-to-black breaks (ffmpeg blackdetect), then gaps over 10 min split at the strongest scene cut with a short silence (scdet + silencedetect, same pass), become unnamed chapters in the mkv header (mkvpropedit), then Jellyfin re-probes the item.
Skips: not mkv, 2+ chapters, still seeding (hard links), imported under an hour ago (not in the import chain, scripts/import-chain.py), playing now, the test film Nosferatu. The old chapters (or "none") are saved under BACKUP before a file is changed; --restore puts them back.
Usage:
  scripts/chapters.py --library [--dry-run]   the run in the low tariff windows (01:55-03:55, 04:47-05:50, Sunday 04:47-22:00): SSD titles first, HDD titles only while the HDD spins, no file that would end after its window, none while upscale runs or (Sunday) someone watches (dry run: the list with SSD/HDD and est. minutes, plus totals; touches no file)
  scripts/chapters.py --count                 real files without chapters (Jellyfin)
  scripts/chapters.py --restore FILE...       the file's old chapters back (or none), mtime kept
  scripts/chapters.py [--dry-run] [--no-qsv] FILE...   single files (host paths under /srv/video/media; one JSON line per file)"""
import datetime
import fcntl
import itertools
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

DATA_HOST = os.environ.get("CH_DATA_HOST", "/srv/video")
BACKUP = pathlib.Path(os.environ.get("CH_BACKUP", "/srv/appdata/chapters/backup"))
JELLYFIN = os.environ.get("CH_JELLYFIN", "http://127.0.0.1:8096")
JELLYFIN_KEY = pathlib.Path(os.environ.get("CH_JELLYFIN_KEY", pathlib.Path(__file__).resolve().parent.parent.parent / "Jellyfin" / "secrets" / "api-key"))
FFMPEG_USER = os.environ.get("CH_FFMPEG_USER", "65108:1100")
FFMPEG = "/usr/lib/jellyfin-ffmpeg/ffmpeg"
TEST_FILM_TMDB = "653"
SSD_BRANCHES = os.environ.get("CH_SSD_BRANCHES", "/srv/.disks/ssd-hot /srv/.disks/ssd-hot2").split()
HDD_DISK = os.environ.get("CH_HDD_DISK", "/dev/disk/by-id/ata-ST30000NM004K-3RM133_K1S05Y9M")
MEDIA_LOCK = os.environ.get("CH_MEDIA_LOCK", "/run/lock/beefy-media.lock")
STATE = pathlib.Path(os.environ.get("CH_STATE", "/srv/appdata/chapters/state.json"))
NO_BREAKS = "no breaks found"
# low tariff only (22:00-06:00, all Sunday), around the maintenance window 03:55-04:47, never 02:00-03:00 starts (DST)
WINDOWS = [("01:55", "03:55"), ("04:47", "05:50")]
SUNDAY_END = "22:00"
TZ = ZoneInfo("Europe/Zurich")
UTC = datetime.timezone.utc
JELLYFIN_WAIT = 300  # after the 01:50 wake Jellyfin may still be starting
BUSY_WAIT = 60
IMPORT_AGE = 3600    # a file changed this recently may still be imported
RATE_HD = 3.0        # detection seconds per minute of video up to 1920 wide (QSV, measured 2026-12-03)
RATE_UHD = 9.5       # wider than 1920
OVERHEAD = 15        # container start, header edit, Jellyfin refresh

MIN_FILE = 600       # shorter files get no chapters
MIN_GAP = 240        # a black break at least this far from every other chapter
MERGE = 5            # segment points closer than this are one chapter
SEGMENT_END = 30     # segment points this close to the end are dropped
BLACK_END = 120      # black breaks this close to the end are dropped
MAX_GAP = 600       # longer gaps get a chapter at a scene cut
SILENCE_NEAR = 1.0  # a cut this close to a silence counts as "with silence"
DENSE_SPACING = 20  # fades this close to each other chain into a run
DENSE_COUNT = 6     # a run this long is credits or a montage: no chapters from it
BLACKDETECT = "blackdetect=d=0.4:pix_th=0.10:pic_th=0.98"
SCDET = "scdet=threshold=10"
SILENCEDETECT = "silencedetect=n=-40dB:d=0.3"


class ToolError(Exception):
    pass


class LockBusy(ToolError):
    """The media lock stayed busy: a retryable skip (deferred), not a failure."""


def failure(path, e):
    return {"path": path, "deferred": str(e)} if isinstance(e, LockBusy) else {"path": path, "error": str(e)}


def run_summary(results, why, left):
    """Last log line and exit code of a library run: deferrals (lock busy) are no failure."""
    n = lambda k: sum(1 for r in results if r.get(k))
    written = sum(1 for r in results if r.get("starts") and not r.get("skip") and not r.get("error") and not r.get("deferred"))
    failed, deferred = n("error"), n("deferred")
    skipped = len(results) - written - failed - deferred
    return f"stopped: {why}; {written} written, {skipped} skipped, {deferred} deferred, {failed} failed, {left} left", 1 if failed else 0


def is_test_film(path, tmdb):
    return str(tmdb or "") == TEST_FILM_TMDB or f"[tmdbid-{TEST_FILM_TMDB}]" in str(path)


def decide(path, chapters, tmdb, nlink, age=None):
    if not str(path).lower().endswith(".mkv"):
        return {"action": "skip", "reason": "not mkv"}
    if is_test_film(path, tmdb):
        return {"action": "skip", "reason": "test film Nosferatu"}
    if chapters >= 2:
        return {"action": "skip", "reason": f"has {chapters} chapters"}
    if nlink > 1:
        return {"action": "skip", "reason": "still seeding (hard links), later"}
    if age is not None and age < IMPORT_AGE:
        return {"action": "skip", "reason": "imported under an hour ago, later"}
    return {"action": "do", "reason": ""}


def import_age(st, fresh, now):
    """Seconds since the file changed; None for the import chain, which runs right after the import on purpose."""
    return None if fresh else now - st.st_mtime


def segment_points(segments):
    pts = []
    for s in segments:
        pts.append(s["start"])
        if s["type"] in ("Recap", "Intro"):
            pts.append(s["end"])
    return pts


def dense_runs(blacks):
    """(first, last) black midpoints of each run of at least DENSE_COUNT fades, each within DENSE_SPACING of the next."""
    mids, runs, run = sorted((a + b) / 2 for a, b in blacks), [], []
    for m in mids:
        if run and m - run[-1] > DENSE_SPACING:
            if len(run) >= DENSE_COUNT:
                runs.append((run[0], run[-1]))
            run = []
        run.append(m)
    if len(run) >= DENSE_COUNT:
        runs.append((run[0], run[-1]))
    return runs


def inside(t, runs):
    return any(a <= t <= b for a, b in runs)


def best_cut(lo, hi, cuts, silences, runs):
    mid = (lo + hi) / 2
    pool = [(t, score) for t, score in cuts if lo <= t <= hi and not inside(t, runs)]
    if not pool:
        return None
    silent = lambda t: any(s - SILENCE_NEAR <= t <= e + SILENCE_NEAR for s, e in silences)
    return max(pool, key=lambda c: (silent(c[0]), c[1], -abs(c[0] - mid)))[0]


def fill_gaps(chosen, content_end, cuts, silences, runs):
    """Split every gap over MAX_GAP at the strongest silent scene cut in its middle half (at least MIN_GAP from both ends), until none is left or no cut fits."""
    todo, out = list(zip(chosen, chosen[1:] + [content_end])), list(chosen)
    while todo:
        a, b = todo.pop()
        if b - a <= MAX_GAP:
            continue
        margin = max(MIN_GAP, (b - a) / 4)
        t = best_cut(a + margin, b - margin, cuts, silences, runs)
        if t is not None:
            out.append(t)
            todo += [(a, t), (t, b)]
    return sorted(out)


def select_breaks(duration, segments, blacks, cuts=(), silences=()):
    """Chapter starts in seconds: 0, the segment edges, fade-to-black breaks outside dense runs (longest first) that keep MIN_GAP to every chapter, then scene cuts in long gaps. Fewer than 2 = nothing to write."""
    if duration < MIN_FILE:
        return []
    runs = dense_runs(blacks)
    chosen = []
    for p in sorted([0.0, *segment_points(segments)]):
        if p < duration - SEGMENT_END and all(abs(p - c) >= MERGE for c in chosen):
            chosen.append(p)
    for start, end in sorted(blacks, key=lambda b: (-(b[1] - b[0]), b[0])):
        mid = (start + end) / 2
        if mid <= duration - BLACK_END and not inside(mid, runs) and all(abs(mid - c) >= MIN_GAP for c in chosen):
            chosen.append(mid)
    content_end = min([duration, *(s["start"] for s in segments if s["type"] == "Outro"), *(a for a, b in runs if b >= duration - BLACK_END)])
    chosen = fill_gaps(sorted(chosen), content_end, cuts, silences, runs)
    return chosen if len(chosen) >= 2 else []


BLACK_LINE = re.compile(r"black_start:\s*([0-9.]+)\s+black_end:\s*([0-9.]+)")


def parse_blackdetect(stderr):
    return [(float(a), float(b)) for a, b in BLACK_LINE.findall(stderr)]


SCDET_LINE = re.compile(r"lavfi\.scd\.score:\s*([0-9.]+),\s*lavfi\.scd\.time:\s*([0-9.]+)")
SILENCE_LINE = re.compile(r"silence_(start|end):\s*(-?[0-9.]+)")


def parse_scdet(stderr):
    return [(float(t), float(s)) for s, t in SCDET_LINE.findall(stderr)]


def parse_silence(stderr):
    out, start = [], None
    for kind, v in SILENCE_LINE.findall(stderr):
        if kind == "start":
            start = float(v)
        elif start is not None:
            out.append((start, float(v)))
            start = None
    return out


def parse_segments(api):
    return [{"type": s["Type"], "start": s["StartTicks"] / 1e7, "end": s["EndTicks"] / 1e7} for s in api.get("Items", [])]


def timestamp(sec):
    ns = round(sec * 1e9)
    h, rest = divmod(ns, 3600 * 10**9)
    m, rest = divmod(rest, 60 * 10**9)
    s, frac = divmod(rest, 10**9)
    return f"{h:02d}:{m:02d}:{s:02d}.{frac:09d}"


def chapter_xml(starts):
    atoms = "".join(
        f"<ChapterAtom><ChapterUID>{i}</ChapterUID><ChapterTimeStart>{timestamp(t)}</ChapterTimeStart>"
        f"<ChapterDisplay><ChapterString>{escape(f'Chapter {i}')}</ChapterString><ChapterLanguage>eng</ChapterLanguage></ChapterDisplay></ChapterAtom>"
        for i, t in enumerate(starts, 1))
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<Chapters><EditionEntry>{atoms}</EditionEntry></Chapters>\n'


def jellyfin(method, path, body=None):
    key = JELLYFIN_KEY.read_text().strip()
    headers = {"Authorization": f'MediaBrowser Token="{key}"'}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(JELLYFIN + path, data=None if body is None else json.dumps(body).encode(), method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r) if method == "GET" else None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise ToolError(f"Jellyfin {method} {path}: {e}") from None


def library_items():
    admin = next(u["Id"] for u in jellyfin("GET", "/Users") if u["Policy"]["IsAdministrator"])
    q = urllib.parse.urlencode({"userId": admin, "Recursive": "true", "IncludeItemTypes": "Movie,Episode", "Fields": "Path,Chapters,ProviderIds,MediaStreams"})
    return jellyfin("GET", f"/Items?{q}")["Items"]


def jellyfin_item(host_path):
    jf = "/media/" + str(pathlib.Path(host_path).relative_to(pathlib.Path(DATA_HOST) / "media"))
    for it in library_items():
        if it.get("Path") == jf:
            return it
    raise ToolError(f"not in Jellyfin: {jf}")


def real_files(items):
    return [it for it in items if (it.get("Path") or "").startswith("/media/")]


def count(items):
    real = real_files(items)
    films = [it for it in real if it.get("Type") == "Movie"]
    episodes = [it for it in real if it.get("Type") == "Episode"]
    none = lambda xs: sum(1 for it in xs if not it.get("Chapters"))
    return {"real": len(real), "without": none(real), "films": len(films), "films_without": none(films), "episodes": len(episodes), "episodes_without": none(episodes)}


def video_width(item):
    return next((s.get("Width") or 0 for s in item.get("MediaStreams") or [] if s.get("Type") == "Video"), 0)


def estimate_seconds(runtime, width):
    return OVERHEAD + runtime / 60 * (RATE_UHD if width > 1920 else RATE_HD)


def library_candidates(items):
    """Jellyfin's view (no disk access): mkv files under /media with at most 1 chapter, never the test film."""
    out = []
    for it in real_files(items):
        path = it["Path"]
        if not path.lower().endswith(".mkv") or len(it.get("Chapters") or []) > 1 or is_test_film(path, (it.get("ProviderIds") or {}).get("Tmdb")):
            continue
        runtime, width = (it.get("RunTimeTicks") or 0) / 1e7, video_width(it)
        out.append({"path": str(pathlib.Path(DATA_HOST) / path.lstrip("/")), "id": it["Id"], "item": it, "runtime": runtime, "width": width, "est": estimate_seconds(runtime, width)})
    return out


def ssd_copy(path):
    """The file on an SSD branch, or None; only the SSD branches are looked at, so the HDD is never touched."""
    rel = pathlib.Path(path).relative_to(DATA_HOST)
    return next((pathlib.Path(b) / rel for b in SSD_BRANCHES if (pathlib.Path(b) / rel).exists()), None)


def tier(path):
    return "SSD" if ssd_copy(path) else "HDD"


def ssd_stat(path):
    copy = ssd_copy(path)
    return os.stat(copy) if copy else None


def read_state():
    try:
        return json.loads(STATE.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def write_state(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    os.replace(tmp, STATE)


def known_no_breaks(entry, st):
    """The last run found no breaks in this file and it has not changed since."""
    return bool(entry) and st is not None and entry.get("result") == NO_BREAKS and entry.get("size") == st.st_size and entry.get("mtime_ns") == st.st_mtime_ns


def remember(state, r, st):
    if r.get("skip") != NO_BREAKS:
        return False
    state[r["path"]] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "result": NO_BREAKS}
    return True


def drop_known(files, state, stat):
    """The list without files known to give no breaks (stat only for files with an entry; None keeps the file)."""
    return [f for f in files if not (f["path"] in state and known_no_breaks(state[f["path"]], stat(f["path"])))]


def ordered(cands):
    files = [dict(c, tier=tier(c["path"])) for c in cands]
    return sorted(files, key=lambda f: (f["tier"] != "SSD", f["path"]))


def hdd_spinning_from(smartctl_out):
    if re.search(r"(STANDBY|SLEEP) mode", smartctl_out):
        return False
    m = re.search(r"Power mode (?:was|is):\s*(\S+)", smartctl_out)
    return bool(m and m.group(1).upper().startswith(("ACTIVE", "IDLE")))


def hdd_spinning():
    """smartctl -n standby never spins a parked disk up."""
    r = subprocess.run(["smartctl", "-n", "standby", "-i", HDD_DISK], capture_output=True, text=True)
    return hdd_spinning_from(r.stdout + r.stderr)


def hhmm(day, text):
    h, m = map(int, text.split(":"))
    return datetime.datetime.combine(day, datetime.time(h, m), tzinfo=TZ)


def zurich(now):
    """Aware Europe/Zurich time; a naive one is taken as Zurich wall clock."""
    return now.replace(tzinfo=TZ) if now.tzinfo is None else now.astimezone(TZ)


def windows(day):
    out = [(hhmm(day, a), hhmm(day, b)) for a, b in WINDOWS]
    if day.weekday() == 6:
        out[-1] = (out[-1][0], hhmm(day, SUNDAY_END))
    return out


def window_end(now):
    """End of the window now is in, None outside every window. Compared in UTC: same-zone aware datetimes compare by wall clock."""
    now = zurich(now)
    t = now.astimezone(UTC)
    return next((b for a, b in windows(now.date()) if a.astimezone(UTC) <= t < b.astimezone(UTC)), None)


def window_deadline(now):
    """Epoch seconds of the end of the window now is in (real elapsed time across DST), None outside."""
    end = window_end(now)
    return None if end is None else end.timestamp()


def wait_for_jellyfin(ping, clock, sleep, deadline, limit=JELLYFIN_WAIT, step=15):
    """True once ping answers; False after limit seconds or at the deadline."""
    give_up = min(clock() + limit, deadline)
    while True:
        try:
            ping()
            return True
        except (ToolError, OSError):
            if clock() + step > give_up:
                return False
            sleep(step)


def busy_reason(now, upscale, watching):
    if upscale:
        return "upscale running"
    if watching and now.weekday() == 6:
        return "Sunday: someone is watching"
    return None


def finish(files, now):
    """(nights, last day) when the files fill the coming windows in order, as the run does; a window already started is skipped."""
    now = zurich(now)
    i, days, day = 0, set(), now.date()
    while i < len(files) and day < now.date() + datetime.timedelta(days=3650):
        for a, b in windows(day):
            a, b = a.astimezone(UTC), b.astimezone(UTC)
            if a < now:
                continue
            t = a
            while i < len(files) and t + datetime.timedelta(seconds=files[i]["est"]) <= b:
                t += datetime.timedelta(seconds=files[i]["est"])
                i += 1
                days.add(day)
        day += datetime.timedelta(days=1)
    return len(days), max(days, default=None)


def run_library(files, handle, clock, deadline, busy, hdd_up, sleep=time.sleep):
    """Handles files in order until the stop time (no file starts whose estimate ends after deadline) or a spun-down HDD; waits while busy. Returns (results, why it stopped)."""
    results = []
    for f in files:
        while True:
            if clock() + f["est"] > deadline:
                return results, "stop time: next file would end after it"
            why = busy()
            if not why:
                break
            sleep(BUSY_WAIT)
        if f["tier"] == "HDD" and not hdd_up():
            return results, "HDD spun down, its titles wait"
        results.append(handle(f))
    return results, "list done"


def clock_time(sec):
    m, s = divmod(int(sec), 60)
    return f"{m}:{s:02d}"


def log_line(r):
    if r.get("error"):
        return f"error {r['path']}: {r['error']}"
    if r.get("deferred"):
        return f"deferred {r['path']}: {r['deferred']}"
    if r.get("skip"):
        return f"skip {r['path']}: {r['skip']}"
    wall = (r.get("timing") or {}).get("wall")
    return f"done {r['path']}: {len(r['starts'])} chapters {' '.join(clock_time(t) for t in r['starts'])}" + (f" ({wall:.0f} s)" if wall is not None else "")


def dry_run_report(files, now):
    lines = [f"{f['tier']}  {f['est'] / 60:4.1f} min  {f['path']}" for f in files]
    ssd = [f for f in files if f["tier"] == "SSD"]
    hdd = [f for f in files if f["tier"] == "HDD"]
    hours = lambda xs: sum(f["est"] for f in xs) / 3600
    lines += ["", f"files: {len(files)} (SSD {len(ssd)}, HDD {len(hdd)})",
              f"est. time: {hours(files):.1f} h (SSD {hours(ssd):.1f} h, HDD {hours(hdd):.1f} h)",
              nights_line(finish(files, now), now)]
    return lines


def nights_line(done, now):
    nights, last = done
    if not nights:
        return "nights: 0"
    weeks = ((last - now.date()).days + 1) / 7
    return f"nights: {nights}, last {last} (~{weeks:.1f} weeks if upscale never blocks, nobody watches on Sundays and the HDD titles find it spinning)"


def playing(item_id):
    return any((s.get("NowPlayingItem") or {}).get("Id") == item_id for s in jellyfin("GET", "/Sessions?ActiveWithinSeconds=600"))


def mkv_info(path):
    r = subprocess.run(["mkvmerge", "-J", path], capture_output=True, text=True)
    if r.returncode > 1:
        raise ToolError(f"mkvmerge {path}: {r.stderr.strip() or r.stdout.strip()}")
    info = json.loads(r.stdout)
    chapters = sum(c.get("num_entries", 0) for c in info.get("chapters", []))
    duration = (info.get("container", {}).get("properties", {}).get("duration") or 0) / 1e9
    return chapters, duration


def jellyfin_image():
    return subprocess.run(["docker", "inspect", "jellyfin", "--format", "{{.Config.Image}}"], capture_output=True, text=True, check=True).stdout.strip()


def render_gid():
    import grp
    try:
        return grp.getgrnam("render").gr_gid
    except KeyError:
        return 0


def ffmpeg_args(name, qsv):
    audio = ["-map", "0:a:0?", "-af", SILENCEDETECT, "-f", "null", "-"]
    if qsv:
        return ["-hide_banner", "-nostats", "-benchmark", "-hwaccel", "qsv", "-hwaccel_output_format", "qsv", "-i", f"/in/{name}",
                "-map", "0:v:0", "-vf", f"vpp_qsv=w=480:h=270:format=nv12,hwdownload,format=nv12,{BLACKDETECT},format=yuv420p,{SCDET}", *audio]
    return ["-hide_banner", "-nostats", "-benchmark", "-i", f"/in/{name}", "-map", "0:v:0", "-vf", f"scale=480:-2,{BLACKDETECT},{SCDET}", *audio]


BENCH = re.compile(r"bench: utime=([0-9.]+)s stime=([0-9.]+)s rtime=([0-9.]+)s")


_runs = itertools.count(1)
# measured 2026-12-17 on a 4K HEVC episode: anon 475 MiB with QSV, 740 MiB in the software fallback (6 cores); page cache is reclaimed. Limit about 2x
MEM, SWAP, CPUS = "1536m", "3g", "4"


def docker_cmd(path, qsv, image):
    """Lowest CPU weight (--cpu-shares 2): the container is outside the unit's Nice, streams win. Named and memory-limited (host.mem-limits)."""
    p = pathlib.Path(path)
    return ["docker", "run", "--rm", "--name", f"chapters-{os.getpid()}-{next(_runs)}", "--network", "none", "--memory", MEM, "--memory-swap", SWAP, "--cpus", CPUS, "--cpu-shares", "2", "--user", FFMPEG_USER, "--group-add", str(render_gid()), "--device", "/dev/dri",
            "--security-opt", "no-new-privileges", "--cap-drop", "ALL", "-v", f"{p.parent}:/in:ro", "--entrypoint", FFMPEG, image, *ffmpeg_args(p.name, qsv)]


def detect(path, qsv, image):
    t0 = time.monotonic()
    r = subprocess.run(docker_cmd(path, qsv, image), capture_output=True, text=True)
    if r.returncode != 0 and qsv:
        # QSV cannot decode H.264 High 10 (10-bit anime releases): software pass
        qsv = False
        r = subprocess.run(docker_cmd(path, qsv, image), capture_output=True, text=True)
    wall = time.monotonic() - t0
    if r.returncode != 0:
        raise ToolError(f"ffmpeg {path}: {r.stderr.strip()[-400:]}")
    b = BENCH.search(r.stderr)
    cpu = float(b.group(1)) + float(b.group(2)) if b else None
    return {"blacks": parse_blackdetect(r.stderr), "cuts": parse_scdet(r.stderr), "silences": parse_silence(r.stderr)}, {"wall": round(wall, 1), "cpu": None if cpu is None else round(cpu, 1), "qsv": qsv}


def backup_path(path):
    return BACKUP / (str(pathlib.Path(path).relative_to(pathlib.Path(DATA_HOST) / "media")) + ".xml")


def save_backup(path):
    dest = backup_path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        return dest
    r = subprocess.run(["mkvextract", path, "chapters", "-"], capture_output=True, text=True)
    if r.returncode > 1:
        raise ToolError(f"mkvextract {path}: {r.stderr.strip() or r.stdout.strip()}")
    dest.write_text(r.stdout if r.stdout.strip() else "none\n")
    return dest


def restore_mtime(path, ns):
    """Files of the apps' uids need CAP_FOWNER, which mergerfs drops, so those go to the file's branch path (as original-audio.py)."""
    try:
        os.utime(path, ns=(ns, ns))
    except PermissionError as denied:
        try:
            branch = os.getxattr(path, "user.mergerfs.fullpath").decode()
        except OSError:
            raise denied from None
        os.utime(branch, ns=(ns, ns))


def write_chapters(path, starts):
    with tempfile.NamedTemporaryFile("w", suffix=".xml") as xml:
        xml.write(chapter_xml(starts))
        xml.flush()
        st = os.stat(path)
        r = subprocess.run(["mkvpropedit", path, "--chapters", xml.name], capture_output=True, text=True)
        restore_mtime(path, st.st_mtime_ns)
    if r.returncode != 0:
        raise ToolError(f"mkvpropedit {path}: {r.stdout.strip()} {r.stderr.strip()}")


def refresh(item_id):
    jellyfin("POST", f"/Items/{item_id}/Refresh?MetadataRefreshMode=FullRefresh&ImageRefreshMode=Default&ReplaceAllMetadata=false&ReplaceAllImages=false")


class media_lock:
    """The shared media lock (mover, original-audio, retention): held only for the header edit, not the detection."""
    def __enter__(self):
        # read-only: root may not open another user's file in /run/lock for writing (fs.protected_regular)
        if not os.path.exists(MEDIA_LOCK):
            pathlib.Path(MEDIA_LOCK).touch()
        self.f = open(MEDIA_LOCK)
        for _ in range(120):
            try:
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                time.sleep(1)
        self.f.close()
        raise LockBusy("media lock busy, later")

    def __exit__(self, *exc):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def fingerprint(st):
    return st.st_ino, st.st_size, st.st_mtime_ns


def handle(path, dry, qsv, image, item=None, fresh=False):
    item = item or jellyfin_item(path)
    chapters, duration = mkv_info(path)
    st = os.stat(path)
    plan = decide(path, chapters, (item.get("ProviderIds") or {}).get("Tmdb"), st.st_nlink, import_age(st, fresh, time.time()))
    if plan["action"] == "skip":
        return {"path": path, "skip": plan["reason"]}
    if playing(item["Id"]):
        return {"path": path, "skip": "playing right now, later"}
    segments = parse_segments(jellyfin("GET", f"/MediaSegments/{item['Id']}"))
    found, timing = detect(path, qsv, image)
    blacks = found["blacks"]
    starts = select_breaks(duration, segments, blacks, found["cuts"], found["silences"])
    out = {"path": path, "item": item["Id"], "duration": round(duration, 1), "segments": segments, "blacks": [round((a + b) / 2, 1) for a, b in blacks],
           "dense": [[round(a, 1), round(b, 1)] for a, b in dense_runs(blacks)], "cuts": len(found["cuts"]), "silences": len(found["silences"]), "starts": [round(s, 2) for s in starts], "timing": timing, "qsv": timing["qsv"]}
    if not starts:
        out["skip"] = NO_BREAKS
        return out
    if not dry:
        with media_lock():
            if fingerprint(os.stat(path)) != fingerprint(st):
                out["skip"] = "file changed during detection, later"
                return out
            out["backup"] = str(save_backup(path))
            write_chapters(path, starts)
        refresh(item["Id"])
    return out


def restore_args(path, xml_path):
    """mkvpropedit arguments that put the backed-up chapters back: none = remove all chapters."""
    b = backup_path(path)
    if not b.exists():
        raise ToolError(f"no backup: {b}")
    return [path, "--chapters", "" if b.read_text().strip() == "none" else xml_path]


def restore(path):
    with tempfile.NamedTemporaryFile("w", suffix=".xml") as xml, media_lock():
        args = restore_args(path, xml.name)
        if args[-1]:
            xml.write(backup_path(path).read_text())
            xml.flush()
        st = os.stat(path)
        r = subprocess.run(["mkvpropedit", *args], capture_output=True, text=True)
        restore_mtime(path, st.st_mtime_ns)
    if r.returncode != 0:
        raise ToolError(f"mkvpropedit {path}: {r.stdout.strip()} {r.stderr.strip()}")
    refresh(jellyfin_item(path)["Id"])
    chapters, _ = mkv_info(path)
    return {"path": path, "restored": chapters}


def upscale_running():
    return subprocess.run(["systemctl", "is-active", "--quiet", "upscale.service"]).returncode == 0


def watching():
    """Jellyfin unreachable counts as watching: no new file then."""
    try:
        return any(s.get("NowPlayingItem") for s in jellyfin("GET", "/Sessions?ActiveWithinSeconds=600"))
    except ToolError:
        return True


def library(dry, qsv):
    now = datetime.datetime.now(TZ)
    if dry:
        files = drop_known(ordered(library_candidates(library_items())), read_state(), ssd_stat)
        for line in dry_run_report(files, now):
            print(line)
        print("next: systemctl list-timers chapters.timer   (runs 01:55 and 04:47; log: journalctl -u chapters)")
        return 0
    deadline = window_deadline(now)
    if deadline is None:
        print("outside the chapter windows (01:55-03:55, 04:47-05:50, Sunday 04:47-22:00): nothing to do")
        return 0
    if not wait_for_jellyfin(lambda: jellyfin("GET", "/System/Info/Public"), time.time, time.sleep, deadline):
        print(f"Jellyfin did not answer within {JELLYFIN_WAIT // 60} min: nothing done, next window tries again", flush=True)
        return 0
    state = read_state()
    try:
        files = drop_known(ordered(library_candidates(library_items())), state, ssd_stat)
    except (ToolError, OSError, StopIteration, KeyError) as e:
        print(f"Jellyfin library list failed: {e}; nothing done, next window tries again", flush=True)
        return 1
    image = jellyfin_image()

    def one(f):
        try:
            r = handle(f["path"], False, qsv, image, f["item"])
        except (ToolError, OSError) as e:
            r = failure(f["path"], e)
        print(log_line(r), flush=True)
        if remember(state, r, os.stat(f["path"])):
            write_state(state)
        return r
    busy = lambda: busy_reason(datetime.datetime.now(TZ), upscale_running(), datetime.datetime.now(TZ).weekday() == 6 and watching())
    results, why = run_library(files, one, time.time, deadline, busy, hdd_spinning)
    line, rc = run_summary(results, why, len(files) - len(results))
    print(line, flush=True)
    return rc


def main(argv):
    dry, qsv = "--dry-run" in argv, "--no-qsv" not in argv
    files = [a for a in argv if not a.startswith("--")]
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0
    if "--count" in argv:
        c = count(library_items())
        print(f"real files without chapters: {c['without']} of {c['real']} (films {c['films_without']} of {c['films']}, episodes {c['episodes_without']} of {c['episodes']})")
        return 0
    if "--library" in argv:
        return library(dry, qsv)
    if not files:
        print(__doc__, file=sys.stderr)
        return 2
    rc = 0
    if "--restore" in argv:
        for f in files:
            try:
                print(json.dumps(restore(f)), flush=True)
            except (ToolError, OSError) as e:
                print(json.dumps({"path": f, "error": str(e)}), flush=True)
                rc = 1
        return rc
    image = jellyfin_image()
    for f in files:
        try:
            print(json.dumps(handle(f, dry, qsv, image)), flush=True)
        except (ToolError, OSError) as e:
            r = failure(f, e)
            print(json.dumps(r), flush=True)
            rc = rc or int("error" in r)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
