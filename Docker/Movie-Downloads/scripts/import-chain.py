#!/usr/bin/env python3
"""Import chain (docs/specs/import-chain.md): right after track cleanup, per imported file: Intro Skipper analyses the file's season (a film: the film), chapters are written for that one file from the fresh markers, then Jellyfin refreshes the item. The night runs (Intro Skipper 22:05/04:13, chapters 01:55/04:47) stay as catch-up.
Intro Skipper 12.0.8.0 API (VisualizationController, elevated): POST /Intros/ScanSeason/{seriesId}/{seasonId} (a film: its id twice) queues a manual scan of that season only (its automatic segments and cache are erased first, user segments kept), GET /Intros/ScanStatus/{seasonId} -> isQueued false once it ran; the segments then reach Jellyfin's MediaSegments through the plugin's projection worker.
Skips: the test film Nosferatu. A season pack arrives file by file (each after its ClamAV scan): its files are held while more of that folder wait in track cleanup (max 60 min), then one scan.
Bounded runs: one service run takes one folder (a season, a film) of at most MAX_FILES files, then ends; the claimed files stay in queue.work until done (a killed run loses nothing, its folder runs again), and import-chain.path starts the next run while queue or queue.work exist.
Usage: scripts/import-chain.py --queue     one step of the files track cleanup handed on (/srv/appdata/import-chain/queue): one folder, or wait for a held one
       scripts/import-chain.py FILE...     single files (root, host paths under /srv/video/media); one JSON line per file"""
import fcntl
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.parse
from dataclasses import dataclass
from typing import Callable

HERE = pathlib.Path(__file__).resolve().parent
QUEUE = pathlib.Path(os.environ.get("IC_QUEUE", "/srv/appdata/import-chain/queue"))
MEDIA = os.environ.get("IC_MEDIA", "/srv/video/media")
TEST_FILM = "[tmdbid-653]"
ITEM_WAIT = 600      # Jellyfin may still be adding or probing the new file
ITEM_STEP = 15
SCAN_TIMEOUT = 3600  # a long season on a busy night
SCAN_STEP = 10
SEGMENT_WAIT = 120   # plugin rows -> Jellyfin MediaSegments (projection worker)
SEGMENT_STEP = 5
HOLD_MAX = 3600      # a season whose files are still in track cleanup waits at most this long for its one scan
HOLD_STEP = 60
MAX_FILES = 30       # per run: a full season, the run stays far below TimeoutStartSec
ERROR_PAUSE = 300    # a failed run waits before the path unit starts the next (no restart loop while Jellyfin is down)
DATA_HOST = os.environ.get("IC_DATA_HOST", "/srv/video")
TC_DIRS = [pathlib.Path(d) for d in os.environ.get("IC_TC_DIRS", "/srv/appdata/radarr /srv/appdata/sonarr").split()]


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ch = _load("chapters", "chapters.py")
ToolError = ch.ToolError


@dataclass
class Deps:
    find: Callable
    scan: Callable
    segments: Callable
    chapters: Callable
    refresh: Callable
    clock: Callable = time.time


def season_key(item):
    """(series id, season id) Intro Skipper scans: an episode's season, a film on its own."""
    if item.get("Type") == "Movie":
        return item["Id"], item["Id"]
    if item.get("Type") == "Episode" and item.get("SeriesId") and item.get("SeasonId"):
        return item["SeriesId"], item["SeasonId"]
    return None


def scan_season(api, key, clock=time.time, sleep=time.sleep, timeout=SCAN_TIMEOUT, step=SCAN_STEP):
    series, season = (urllib.parse.quote(k, safe="") for k in key)
    t0 = clock()
    api("POST", f"/Intros/ScanSeason/{series}/{season}")
    while True:
        st = api("GET", f"/Intros/ScanStatus/{season}") or {}
        if not st.get("isQueued"):
            return {"result": "failed" if st.get("failed") else "done", "seconds": round(clock() - t0)}
        if clock() - t0 >= timeout:
            return {"result": "timeout", "seconds": round(clock() - t0)}
        sleep(step)


def wait_segments(api, item_id, clock=time.time, sleep=time.sleep, limit=SEGMENT_WAIT, step=SEGMENT_STEP):
    """Jellyfin's segment types once it holds as many as the plugin stored (or what it holds after the limit)."""
    want = len(api("GET", f"/Episode/{item_id}/Segments") or [])
    t0 = clock()
    while True:
        have = [s["Type"] for s in (api("GET", f"/MediaSegments/{item_id}") or {}).get("Items", [])]
        if len(have) >= want or clock() - t0 >= limit:
            return have
        sleep(step)


def jf_path(host_path):
    return "/media/" + str(pathlib.Path(host_path).relative_to(MEDIA))


def find_item(api, host_path, clock=time.time, sleep=time.sleep, limit=ITEM_WAIT, step=ITEM_STEP):
    """The Jellyfin item of the file once it is there and probed (runtime known), or None after the limit."""
    want, t0 = jf_path(host_path), clock()
    admin = next(u["Id"] for u in api("GET", "/Users") if u["Policy"]["IsAdministrator"])
    q = urllib.parse.urlencode({"userId": admin, "Recursive": "true", "IncludeItemTypes": "Movie,Episode", "Fields": "Path,ProviderIds"})
    while True:
        it = next((i for i in api("GET", f"/Items?{q}")["Items"] if i.get("Path") == want), None)
        if it and it.get("RunTimeTicks"):
            return it
        if clock() - t0 >= limit:
            return None
        sleep(step)


def run(paths, deps):
    """The chain for these files, in order; one Intro Skipper scan per season. One result dict per file."""
    out, found, seen = {}, [], set()
    for p in paths:
        if p in seen:
            continue
        seen.add(p)
        t0 = deps.clock()
        if TEST_FILM in p:
            out[p] = {"path": p, "skip": "test film Nosferatu"}
            continue
        try:
            item = deps.find(p)
        except (ToolError, OSError, KeyError, StopIteration) as e:
            out[p] = {"path": p, "error": f"Jellyfin lookup: {e}"}
            continue
        if not item:
            out[p] = {"path": p, "error": "not in Jellyfin (or not probed) yet, the night runs catch up"}
            continue
        out[p] = {"path": p, "item": item["Id"], "t0": t0}
        found.append((p, item))
    groups = {}
    for p, item in found:
        groups.setdefault(season_key(item), []).append((p, item))
    for key, files in groups.items():
        scan = None
        if key:
            try:
                scan = deps.scan(key)
            except (ToolError, OSError) as e:
                scan = {"result": "error", "error": str(e)}
        for p, item in files:
            r = out[p]
            r["scan"] = scan
            try:
                r["segments"] = deps.segments(item["Id"]) if key else []
                c = deps.chapters(p, item)
                r["chapters"] = c.get("starts") if not c.get("skip") else None
                if c.get("skip"):
                    r["chapters_skip"] = c["skip"]
                if not r["chapters"]:
                    deps.refresh(item["Id"])
                r["refreshed"] = True
            except (ToolError, OSError, KeyError, ValueError) as e:
                r["error"] = str(e)
            r["seconds"] = round(deps.clock() - r.pop("t0"))
    for r in out.values():
        r.pop("t0", None)
        r.setdefault("seconds", 0)
    return [out[p] for p in dict.fromkeys(paths)]


def pending_dirs(dirs=None):
    """Folders (a season, a film) with files still waiting in track cleanup (its queue, claimed batch and ClamAV wait file): their season gets its scan after the last file."""
    out = set()
    for d in TC_DIRS if dirs is None else dirs:
        for name in ("track-cleanup.queue", "track-cleanup.queue.work", "track-cleanup.wait"):
            try:
                text = (pathlib.Path(d) / name).read_text()
            except OSError:
                continue
            for line in text.splitlines():
                parts = line.split("\t")
                if len(parts) >= 2 and parts[1].startswith("/data/"):
                    out.add(os.path.dirname(DATA_HOST + parts[1][len("/data"):]))
    return out


def track_cleanup_running():
    return subprocess.run(["systemctl", "is-active", "--quiet", "track-cleanup-import.service"]).returncode == 0


def split_ready(paths, first_seen, now, pending, cleaning):
    """(ready, held): a folder is held while track cleanup runs or still has files of it waiting, at most HOLD_MAX from its first file."""
    folders = {}
    for p in paths:
        folders.setdefault(os.path.dirname(p), []).append(p)
    ready, held = [], []
    for folder, files in folders.items():
        waited = now - min(first_seen[p] for p in files)
        (held if (cleaning or folder in pending) and waited < HOLD_MAX else ready).extend(files)
    return [p for p in paths if p in ready], [p for p in paths if p in held]


def _work(queue):
    return pathlib.Path(str(queue) + ".work")


def _read_work(work):
    out = {}
    try:
        text = work.read_text()
    except FileNotFoundError:
        return out
    for line in text.splitlines():
        p, _, t = line.partition("\t")
        if p and p not in out:
            out[p] = float(t) if t else None
    return out


def _write_work(work, entries):
    if not entries:
        work.unlink(missing_ok=True)
        return
    tmp = work.with_name(work.name + ".tmp")
    tmp.write_text("".join(f"{p}\t{t:.0f}\n" for p, t in entries.items()))
    os.replace(tmp, work)


def claim(queue, now=None):
    """Moves the queue (renamed first, so track cleanup can keep appending) into queue.work and returns its unique paths under the media tree with their first-seen time, in order. queue.work stays until done()."""
    now = time.time() if now is None else now
    queue = pathlib.Path(queue)
    work, taking = _work(queue), pathlib.Path(str(queue) + ".claim")
    if queue.exists():
        if taking.exists():
            with open(taking, "a") as f:
                f.write(queue.read_text())
            queue.unlink()
        else:
            os.replace(queue, taking)
    entries = _read_work(work)
    new = taking.read_text().splitlines() if taking.exists() else []
    root = pathlib.Path(MEDIA)
    out = {}
    for p in list(entries) + [l.strip() for l in new]:
        if not p.startswith("/") or p in out:
            continue
        if not pathlib.Path(os.path.normpath(p)).is_relative_to(root) or os.path.normpath(p) != p:
            print(json.dumps({"path": p, "skip": "outside the media tree"}), flush=True)
            continue
        out[p] = entries.get(p) or now
    _write_work(work, out)
    taking.unlink(missing_ok=True)
    return out


def done(queue, paths):
    """Takes finished files off queue.work (gone when empty)."""
    work = _work(queue)
    entries = _read_work(work)
    for p in paths:
        entries.pop(p, None)
    _write_work(work, {p: t or time.time() for p, t in entries.items()})


def step(queue, run_chain, now, pending, cleaning, report=None):
    """One bounded run: ("done", rc) after the chain ran on one ready folder (at most MAX_FILES files), ("held", paths) while only held folders wait, ("empty", 0)."""
    first = claim(queue, now)
    if not first:
        return "empty", 0
    ready, held = split_ready(list(first), first, now, pending, cleaning)
    if not ready:
        return "held", held
    folder = os.path.dirname(ready[0])
    group = [p for p in ready if os.path.dirname(p) == folder][:MAX_FILES]
    rc = (report or log)(run_chain(group))
    done(queue, group)
    return "done", rc


def api(method, path, body=None):
    return ch.jellyfin(method, path, body)


def live_deps():
    """Deps of one run; the wait for files Jellyfin does not list yet is ITEM_WAIT for the whole run, not per file."""
    until = time.time() + ITEM_WAIT
    image = ch.jellyfin_image()
    state = ch.read_state()

    def chapters(path, item):
        r = ch.handle(path, False, True, image, item, fresh=True)
        if ch.remember(state, r, os.stat(path)):
            ch.write_state(state)
        return r
    return Deps(find=lambda p: find_item(api, p, limit=max(0, until - time.time())), scan=lambda k: scan_season(api, k), segments=lambda i: wait_segments(api, i),
                chapters=chapters, refresh=ch.refresh)


def log(results):
    rc = 0
    for r in results:
        print(json.dumps(r, ensure_ascii=False), flush=True)
        rc |= 1 if r.get("error") else 0
    return rc


def main(argv):
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0
    if "--queue" in argv:
        lock = open(str(QUEUE) + ".lock", "a")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(json.dumps({"skip": "another import chain run is busy"}), flush=True)
            return 0
        told = set()
        try:
            while True:
                kind, val = step(QUEUE, lambda paths: run(paths, live_deps()), time.time(), pending_dirs(), track_cleanup_running())
                if kind != "held":
                    return val
                for p in val:
                    if os.path.dirname(p) not in told:
                        told.add(os.path.dirname(p))
                        print(json.dumps({"folder": os.path.dirname(p), "hold": "more files of it still in track cleanup, one scan after the last"}, ensure_ascii=False), flush=True)
                time.sleep(HOLD_STEP)
        except Exception as e:
            print(json.dumps({"error": f"run failed, files stay queued: {type(e).__name__}: {e}"}), flush=True)
            time.sleep(ERROR_PAUSE)
            return 1
    files = [a for a in argv if not a.startswith("--")]
    if not files:
        print(__doc__, file=sys.stderr)
        return 2
    return log(run([str(pathlib.Path(f).resolve()) for f in files], live_deps()))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
