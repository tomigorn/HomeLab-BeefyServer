#!/usr/bin/env python3
"""Chapters for films and episodes without them (docs/specs/chapters.md): Intro Skipper segments from Jellyfin + fade-to-black breaks (ffmpeg blackdetect), then gaps over 10 min split at the strongest scene cut with a short silence (scdet + silencedetect, same pass), become unnamed chapters in the mkv header (mkvpropedit), then Jellyfin re-probes the item.
Skips: not mkv, 2+ chapters, still seeding (hard links), the test film Nosferatu. The old chapters (or "none") are saved under BACKUP before a file is changed.
Usage: scripts/chapters.py [--dry-run] [--no-qsv] FILE...   (host paths under /srv/video/media; library-wide mode follows after the test run)"""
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

DATA_HOST = os.environ.get("CH_DATA_HOST", "/srv/video")
BACKUP = pathlib.Path(os.environ.get("CH_BACKUP", "/srv/appdata/chapters/backup"))
JELLYFIN = os.environ.get("CH_JELLYFIN", "http://127.0.0.1:8096")
JELLYFIN_KEY = pathlib.Path(os.environ.get("CH_JELLYFIN_KEY", pathlib.Path(__file__).resolve().parent.parent.parent / "Jellyfin" / "secrets" / "api-key"))
FFMPEG_USER = os.environ.get("CH_FFMPEG_USER", "65108:1100")
FFMPEG = "/usr/lib/jellyfin-ffmpeg/ffmpeg"
TEST_FILM_TMDB = "653"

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


def decide(path, chapters, tmdb, nlink):
    if not str(path).lower().endswith(".mkv"):
        return {"action": "skip", "reason": "not mkv"}
    if str(tmdb or "") == TEST_FILM_TMDB or f"[tmdbid-{TEST_FILM_TMDB}]" in str(path):
        return {"action": "skip", "reason": "test film Nosferatu"}
    if chapters >= 2:
        return {"action": "skip", "reason": f"has {chapters} chapters"}
    if nlink > 1:
        return {"action": "skip", "reason": "still seeding (hard links), later"}
    return {"action": "do", "reason": ""}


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


def jellyfin_item(host_path):
    jf = "/media/" + str(pathlib.Path(host_path).relative_to(pathlib.Path(DATA_HOST) / "media"))
    admin = next(u["Id"] for u in jellyfin("GET", "/Users") if u["Policy"]["IsAdministrator"])
    q = urllib.parse.urlencode({"userId": admin, "Recursive": "true", "IncludeItemTypes": "Movie,Episode", "Fields": "Path,Chapters,ProviderIds"})
    for it in jellyfin("GET", f"/Items?{q}")["Items"]:
        if it.get("Path") == jf:
            return it
    raise ToolError(f"not in Jellyfin: {jf}")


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


def detect(path, qsv, image):
    p = pathlib.Path(path)
    cmd = ["docker", "run", "--rm", "--network", "none", "--user", FFMPEG_USER, "--group-add", str(render_gid()), "--device", "/dev/dri",
           "--security-opt", "no-new-privileges", "--cap-drop", "ALL", "-v", f"{p.parent}:/in:ro", "--entrypoint", FFMPEG, image, *ffmpeg_args(p.name, qsv)]
    t0 = time.monotonic()
    r = subprocess.run(cmd, capture_output=True, text=True)
    wall = time.monotonic() - t0
    if r.returncode != 0:
        raise ToolError(f"ffmpeg {path}: {r.stderr.strip()[-400:]}")
    b = BENCH.search(r.stderr)
    cpu = float(b.group(1)) + float(b.group(2)) if b else None
    return {"blacks": parse_blackdetect(r.stderr), "cuts": parse_scdet(r.stderr), "silences": parse_silence(r.stderr)}, {"wall": round(wall, 1), "cpu": None if cpu is None else round(cpu, 1)}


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


def handle(path, dry, qsv, image):
    item = jellyfin_item(path)
    chapters, duration = mkv_info(path)
    plan = decide(path, chapters, (item.get("ProviderIds") or {}).get("Tmdb"), os.stat(path).st_nlink)
    if plan["action"] == "skip":
        return {"path": path, "skip": plan["reason"]}
    if playing(item["Id"]):
        return {"path": path, "skip": "playing right now, later"}
    segments = parse_segments(jellyfin("GET", f"/MediaSegments/{item['Id']}"))
    found, timing = detect(path, qsv, image)
    blacks = found["blacks"]
    starts = select_breaks(duration, segments, blacks, found["cuts"], found["silences"])
    out = {"path": path, "item": item["Id"], "duration": round(duration, 1), "segments": segments, "blacks": [round((a + b) / 2, 1) for a, b in blacks],
           "dense": [[round(a, 1), round(b, 1)] for a, b in dense_runs(blacks)], "cuts": len(found["cuts"]), "silences": len(found["silences"]), "starts": [round(s, 2) for s in starts], "timing": timing, "qsv": qsv}
    if not starts:
        out["skip"] = "no breaks found"
        return out
    if not dry:
        out["backup"] = str(save_backup(path))
        write_chapters(path, starts)
        refresh(item["Id"])
    return out


def main(argv):
    dry, qsv = "--dry-run" in argv, "--no-qsv" not in argv
    files = [a for a in argv if not a.startswith("--")]
    if not files:
        print(__doc__, file=sys.stderr)
        return 2
    image, rc = jellyfin_image(), 0
    for f in files:
        try:
            print(json.dumps(handle(f, dry, qsv, image)), flush=True)
        except (ToolError, OSError) as e:
            print(json.dumps({"path": f, "error": str(e)}), flush=True)
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
