#!/usr/bin/env python3
"""Import chain (docs/specs/import-chain.md): right after track cleanup, per imported file: Intro Skipper analyses the file's season (a film: the film), chapters are written for that one file from the fresh markers, then Jellyfin refreshes the item. The night runs (Intro Skipper 22:05/04:13, chapters 01:55/04:47) stay as catch-up.
Intro Skipper 12.0.8.0 API (VisualizationController, elevated): POST /Intros/ScanSeason/{seriesId}/{seasonId} (a film: its id twice) queues a manual scan of that season only (its automatic segments and cache are erased first, user segments kept), GET /Intros/ScanStatus/{seasonId} -> isQueued false once it ran; the segments then reach Jellyfin's MediaSegments through the plugin's projection worker.
Skips: the test film Nosferatu. Several files of one season in a batch: one scan.
Usage: scripts/import-chain.py --queue     the files track cleanup handed on (/srv/appdata/import-chain/queue), until the queue is empty
       scripts/import-chain.py FILE...     single files (root, host paths under /srv/video/media); one JSON line per file"""
import importlib.util
import json
import os
import pathlib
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


def claim(queue):
    """Takes the queue (renamed first, so track cleanup can keep appending) and returns its unique paths under the media tree, in order."""
    queue = pathlib.Path(queue)
    work = pathlib.Path(str(queue) + ".work")
    if queue.exists():
        with open(work, "a") as w:
            w.write(queue.read_text())
        queue.unlink()
    if not work.exists():
        return []
    root = pathlib.Path(MEDIA)
    paths = []
    for line in work.read_text().splitlines():
        p = line.strip()
        if not p.startswith("/"):
            continue
        if not pathlib.Path(os.path.normpath(p)).is_relative_to(root) or os.path.normpath(p) != p:
            print(json.dumps({"path": p, "skip": "outside the media tree"}), flush=True)
            continue
        if p not in paths:
            paths.append(p)
    work.unlink()
    return paths


def api(method, path, body=None):
    return ch.jellyfin(method, path, body)


def live_deps():
    image = ch.jellyfin_image()
    state = ch.read_state()

    def chapters(path, item):
        r = ch.handle(path, False, True, image, item, fresh=True)
        if ch.remember(state, r, os.stat(path)):
            ch.write_state(state)
        return r
    return Deps(find=lambda p: find_item(api, p), scan=lambda k: scan_season(api, k), segments=lambda i: wait_segments(api, i),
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
        rc = 0
        while True:
            paths = claim(QUEUE)
            if not paths:
                return rc
            rc |= log(run(paths, live_deps()))
    files = [a for a in argv if not a.startswith("--")]
    if not files:
        print(__doc__, file=sys.stderr)
        return 2
    return log(run([str(pathlib.Path(f).resolve()) for f in files], live_deps()))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
