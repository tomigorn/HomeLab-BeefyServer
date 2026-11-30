#!/usr/bin/env python3
"""Reject replace (README "Burnt-in check", docs/specs/burnin-check.md): a new own reject format (`Bad Group: …`, `Hardcoded subs`) also replaces the library files it matches.
Radarr/Sonarr rank quality before score, so a reject-scored 2160p file is never upgraded by a clean 1080p release. Each matching file's quality is set to Unknown (the file stays, nothing is deleted or blocklisted): any allowed release is then an upgrade, the title is searched, the normal import replaces the file.
New = a format name not seen in a run before; the first run treats every own reject as new. At most RR_MAX titles per run, the rest the next night. The test film is never touched.
Usage: scripts/reject-replace.py [--dry-run]   (systemd/reject-replace.timer 04:23, after the 04:15 Recyclarr sync)
       scripts/reject-replace.py --list        every library file matching an own reject now, changes nothing
       scripts/reject-replace.py -h | --help"""
import importlib.util
import json
import os
import pathlib
import re
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("language_block", HERE / "language-block.py")
lb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lb)

STATE = pathlib.Path(os.environ.get("RR_STATE", lb.STATE_DIR / "reject-replace.json"))
MAX = int(os.environ.get("RR_MAX", "20"))
OWN = re.compile(r"^(Bad Group: .+|Hardcoded subs)$")
BATCH = 100


def own_rejects(api):
    return sorted(c["name"] for c in api("GET", "/customformat") or [] if OWN.match(c.get("name") or ""))


def matches(app, api):
    """(title id, title, file id, path, quality, [own reject names], episode ids) of every library file that matches an own reject."""
    out = []
    if app == "radarr":
        movies = {m["id"]: m for m in api("GET", "/movie") or [] if m.get("hasFile") and m.get("tmdbId") != lb.TEST_FILM}
        ids = sorted(movies)
        for i in range(0, len(ids), BATCH):
            q = "&".join(f"movieId={x}" for x in ids[i:i + BATCH])
            for f in api("GET", f"/moviefile?{q}") or []:
                own = [c["name"] for c in f.get("customFormats") or [] if OWN.match(c.get("name") or "")]
                if own:
                    m = movies.get(f.get("movieId"), {})
                    out.append((f.get("movieId"), f"{m.get('title')} ({m.get('year')})", f["id"], f.get("path"), (f.get("quality") or {}).get("quality", {}).get("name"), own, []))
        return out
    for s in api("GET", "/series") or []:
        files = [f for f in api("GET", "/episodefile", {"seriesId": s["id"]}) or [] if any(OWN.match(c.get("name") or "") for c in f.get("customFormats") or [])]
        if not files:
            continue
        eps = {}
        for e in api("GET", "/episode", {"seriesId": s["id"]}) or []:
            if e.get("episodeFileId"):
                eps.setdefault(e["episodeFileId"], []).append(e["id"])
        for f in files:
            own = [c["name"] for c in f["customFormats"] if OWN.match(c.get("name") or "")]
            out.append((s["id"], f"{s.get('title')} ({s.get('year')})", f["id"], f.get("path"), (f.get("quality") or {}).get("quality", {}).get("name"), own, sorted(eps.get(f["id"], []))))
    return out


def unknown(api):
    q = next(d["quality"] for d in api("GET", "/qualitydefinition") or [] if d["quality"]["name"] == "Unknown")
    return {"quality": q, "revision": {"version": 1, "real": 0, "isRepack": False}}


def replace(app, api, todo):
    """Quality Unknown for the files, one search per title (Radarr) or for the episodes (Sonarr)."""
    q = unknown(api)
    fids = [t[2] for t in todo]
    if app == "radarr":
        api("PUT", "/moviefile/editor", body={"movieFileIds": fids, "quality": q})
        api("POST", "/command", body={"name": "MoviesSearch", "movieIds": sorted({t[0] for t in todo})})
    else:
        api("PUT", "/episodefile/editor", body={"episodeFileIds": fids, "quality": q})
        api("POST", "/command", body={"name": "EpisodeSearch", "episodeIds": sorted({e for t in todo for e in t[6]})})


def load(path):
    p = pathlib.Path(path)
    data = json.loads(p.read_text()) if p.exists() else {}
    if not isinstance(data, dict):
        raise ValueError(f"{p.name}: not an object")
    return {"formats": dict(data.get("formats") or {}), "queue": dict(data.get("queue") or {}), "done": list(data.get("done") or [])}


def run(apis, state, now, dry=False, limit=MAX):
    """New formats queue their matching files; up to limit titles per run are replaced. Returns printed lines."""
    lines = []
    left = limit
    for app, api in apis.items():
        names = own_rejects(api)
        new = [n for n in names if n not in state["formats"].get(app, [])]
        queue = state["queue"].setdefault(app, [])
        found = matches(app, api) if new or queue else []
        if new:
            for t in found:
                if set(t[5]) & set(new) and t[2] not in queue:
                    queue.append(t[2])
            lines.append(f"{app}: new own reject(s) {', '.join(new)}: {len(queue)} file(s) to replace")
        by_file = {t[2]: t for t in found}
        todo, titles = [], set()
        for fid in list(queue):
            t = by_file.get(fid)
            if t is None or t[4] == "Unknown":
                queue.remove(fid)
                continue
            if t[0] not in titles and len(titles) >= left:
                continue
            titles.add(t[0])
            todo.append(t)
        for t in todo:
            lines.append(f"{app}: {t[1]}: {os.path.basename(t[3] or '')}: {', '.join(t[5])}: quality {t[4]} -> Unknown, searched" + (" (dry run)" if dry else ""))
        if todo and not dry:
            replace(app, api, todo)
            for t in todo:
                queue.remove(t[2])
                state["done"].append({"at": lb.ts(now), "app": app, "title": t[1], "file": t[3], "formats": t[5], "quality": t[4]})
        left -= len(titles)
        if not dry:
            state["formats"][app] = names
    state["done"] = state["done"][-500:]
    return lines


def main(argv):
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv not in ([], ["--dry-run"], ["--list"]):
        print("usage: scripts/reject-replace.py [--dry-run | --list] | -h", file=sys.stderr)
        return 2
    apis = {}
    for app in ("radarr", "sonarr"):
        try:
            apis[app] = lb.client(os.environ.get(f"LB_{app.upper()}_CONFIG", f"/srv/appdata/{app}/config.xml"))
        except OSError as e:
            print(f"reject-replace: {app}: {e}", file=sys.stderr)
            return 1
    try:
        if argv == ["--list"]:
            for app, api in apis.items():
                found = matches(app, api)
                print(f"{app}: {len(found)} library file(s) match an own reject ({', '.join(own_rejects(api))})")
                for t in found:
                    print(f"  {t[1]}: {os.path.basename(t[3] or '')}: {', '.join(t[5])}, quality {t[4]}")
            return 0
        state = load(STATE)
        for line in run(apis, state, time.time(), dry=argv == ["--dry-run"]):
            print(line, flush=True)
        if argv != ["--dry-run"]:
            lb.save_state(STATE, state)
    except (lb.ApiError, OSError, ValueError, StopIteration) as e:
        print(f"reject-replace: {type(e).__name__}: {e}; next: scripts/reject-replace.py --list", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
