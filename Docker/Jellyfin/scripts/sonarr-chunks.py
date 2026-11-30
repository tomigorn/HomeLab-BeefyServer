#!/usr/bin/env python3
"""Chunk requests of big seasons (over 30 episodes, chunks of 25) from the Popular pages: the internet-facing popular sidecar only queues them, this job does the Sonarr part.
Queue: /srv/appdata/jellyfin-popular-chunks/<ms>-<hex>.json (written by jellyfin-popular). Each record is checked against the published allow-list (entry, offered season, chunk bounds, ref); anything else is dropped.
Per chunk: the series is added to Sonarr the way Seerr adds one (Seerr's Sonarr settings: profile, root folder, series type, tags; anime by the TMDB keyword) with every season and episode unmonitored and no new items (addOptions.monitor none, monitorNewItems none); once Sonarr finished the add the series is monitored again (Sonarr unmonitors a series added with monitor none), so RSS later picks up the chunk's episodes that had no release at the first search.
Then exactly the chunk's episodes are monitored and searched (EpisodeSearch). A series already in Sonarr (Seerr, an earlier chunk) is never changed or unmonitored: only the chunk's episodes are monitored (download-now adds its tag).
download-now (⚡) puts Sonarr's download-now tag on the series. Result per chunk in /srv/appdata/jellyfin-popular/chunks.json (requested / owned / failed + why), read by the sidecar for the card state; a failed chunk can be asked again.
Usage: sonarr-chunks.py [--dry-run] [--refresh]   (--refresh: file counts of the requested chunks, all there = owned). Never prints API keys.
Unit: jellyfin-chunks.path (a file in the queue) -> jellyfin-chunks.service."""
import datetime
import fcntl
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
QUEUE = pathlib.Path("/srv/appdata/jellyfin-popular-chunks")
ALLOW_FILE = pathlib.Path("/srv/appdata/jellyfin-popular/allow.json")
STATE_FILE = ALLOW_FILE.with_name("chunks.json")
LOCK_FILE = pathlib.Path.home() / ".local/state/jellyfin-chunks.lock"
SONARR = "http://127.0.0.1:8989/api/v3"
SONARR_CONFIG = pathlib.Path("/srv/appdata/sonarr/config.xml")
SEERR = "http://127.0.0.1:5055"
SEERR_KEY = HERE.parent.parent / "Seerr" / "secrets" / "api-key"
CHUNK_OVER, CHUNK_SIZE = 30, 25  # same as popular/app.py
LIST_MAX_AGE = datetime.timedelta(days=9)
NAME_RE = re.compile(r"^[0-9]{10,}-[0-9a-f]{12}\.json$")
EPISODE_POLLS, EPISODE_POLL_S = 40, 3
TIMEOUT = 30


class Failed(Exception):
    pass


def chunk_count(episodes):
    return -(-episodes // CHUNK_SIZE) if episodes > CHUNK_OVER else 0


def load_json(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def save_json(path, data):
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
    tmp.chmod(0o644)
    os.replace(tmp, path)


def allow_entries(path, now):
    data = load_json(path, {})
    try:
        upd = datetime.datetime.fromisoformat(data["updated"])
        upd = upd if upd.tzinfo else upd.astimezone()
    except (KeyError, TypeError, ValueError):
        return {}
    return data.get("entries") or {} if now - upd <= LIST_MAX_AGE else {}


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def check(rec, entries):
    """(entry, ref, first, last episode) of a valid queue record, else raises Failed with the reason."""
    if not isinstance(rec, dict):
        raise Failed("not a record")
    e = entries.get(rec.get("entry")) if isinstance(rec.get("entry"), str) else None
    if not e or e.get("kind") != "tv" or not is_int(e.get("tvdb")):
        raise Failed("entry not in the published list")
    season, chunk = rec.get("season"), rec.get("chunk")
    if not is_int(season) or not is_int(chunk) or rec.get("mode") not in ("night", "now"):
        raise Failed("bad season, chunk or mode")
    eps = {n: c for n, c in e.get("seasons") or [] if is_int(n) and is_int(c)}.get(season)
    if eps is None or season < 1 or not 0 <= chunk < chunk_count(eps):
        raise Failed("season or chunk not offered")
    ref = f"tv/{e['tmdb']}/s{season}/c{chunk}"
    if rec.get("ref") != ref:
        raise Failed("ref does not match")
    return e, ref, chunk * CHUNK_SIZE + 1, min(eps, (chunk + 1) * CHUNK_SIZE)


def arr_key(path=SONARR_CONFIG):
    m = re.search(r"<ApiKey>([^<]+)</ApiKey>", path.read_text())
    if not m:
        raise SystemExit(f"no ApiKey in {path}")
    return m.group(1)


def http_json(url, headers, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=dict(headers, **({"Content-Type": "application/json"} if data else {})))
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        raw = r.read()
    return json.loads(raw) if raw else None


def make_sonarr():
    key = arr_key()
    return lambda method, path, body=None: http_json(SONARR + path, {"X-Api-Key": key}, method, body)


def seerr_settings():
    key = SEERR_KEY.read_text().strip()
    return http_json(SEERR + "/api/v1/settings/sonarr", {"X-Api-Key": key})


def add_profile(settings, anime):
    """What Seerr would send for this series (MediaRequestSubscriber: anime = TMDB keyword 210024; profile, folder, tags, series type)."""
    s = next((x for x in settings if x.get("isDefault") and not x.get("is4k")), None)
    if not s:
        raise Failed("Seerr has no default Sonarr")
    return {"qualityProfileId": (anime and s.get("activeAnimeProfileId")) or s["activeProfileId"],
            "rootFolderPath": (anime and s.get("activeAnimeDirectory")) or s["activeDirectory"],
            "seriesType": (s.get("animeSeriesType") or "anime") if anime else (s.get("seriesType") or "standard"),
            "tags": list((s.get("animeTags") if anime else s.get("tags")) or []), "seasonFolder": bool(s.get("enableSeasonFolders"))}


def now_tag(sonarr):
    tag = next((t["id"] for t in sonarr("GET", "/tag") or [] if t.get("label") == "download-now"), None)
    if tag is None:
        raise Failed("Sonarr has no download-now tag")
    return tag


def ensure_series(sonarr, settings, e, mode, say):
    """The Sonarr series (added with nothing monitored if missing); download-now adds the tag."""
    tag = now_tag(sonarr) if mode == "now" else None
    found = sonarr("GET", f"/series?tvdbId={e['tvdb']}") or []
    if found:
        s = found[0]
        if tag is not None and tag not in (s.get("tags") or []):
            s["tags"] = (s.get("tags") or []) + [tag]
            s = sonarr("PUT", f"/series/{s['id']}", s)
        return s, False
    look = next((x for x in sonarr("GET", f"/series/lookup?term=tvdb:{e['tvdb']}") or [] if x.get("tvdbId") == e["tvdb"]), None)
    if not look:
        raise Failed(f"Sonarr lookup found no TVDB {e['tvdb']}")
    body = dict(look, **add_profile(settings, bool(e.get("anime"))))
    body.update(monitored=True, monitorNewItems="none", seasons=[{"seasonNumber": x["seasonNumber"], "monitored": False} for x in look.get("seasons") or []],
                addOptions={"monitor": "none", "searchForMissingEpisodes": False, "searchForCutoffUnmetEpisodes": False, "ignoreEpisodesWithFiles": True})
    if tag is not None:
        body["tags"] = body["tags"] + [tag]
    s = sonarr("POST", "/series", body)
    say(f"added {e['title']!r} to Sonarr (series {s['id']}, profile {body['qualityProfileId']}, {body['seriesType']}, nothing monitored)")
    return s, True


def wait_added(sonarr, sid, sleep):
    """The series once Sonarr applied addOptions (monitor none, after its first refresh, then dropped); monitoring before that would be undone."""
    for _ in range(EPISODE_POLLS):
        s = sonarr("GET", f"/series/{sid}") or {}
        if not s.get("addOptions"):
            return s
        sleep(EPISODE_POLL_S)
    raise Failed("Sonarr did not finish adding the series")


def monitor_new(sonarr, s):
    """A series this job added: monitored (Sonarr's monitor none unmonitored it), seasons as they are (unmonitored), no new items."""
    if s.get("monitored") and s.get("monitorNewItems") == "none":
        return s
    return sonarr("PUT", f"/series/{s['id']}", dict(s, monitored=True, monitorNewItems="none"))


def season_episodes(sonarr, sid, season, sleep, wait):
    for _ in range(EPISODE_POLLS if wait else 1):
        eps = sonarr("GET", f"/episode?seriesId={sid}&seasonNumber={season}") or []
        if eps:
            return eps
        sleep(EPISODE_POLL_S)
    return []


def request_chunk(sonarr, settings, e, rec, first, last, sleep, say):
    s, new = ensure_series(sonarr, settings, e, rec["mode"], say)
    if new:
        s = monitor_new(sonarr, wait_added(sonarr, s["id"], sleep))
    eps = [x for x in season_episodes(sonarr, s["id"], rec["season"], sleep, new) if first <= (x.get("episodeNumber") or 0) <= last]
    if not eps:
        raise Failed(f"Sonarr has no episodes {first}-{last} of season {rec['season']}")
    ids = [x["id"] for x in eps]
    sonarr("PUT", "/episode/monitor", {"episodeIds": ids, "monitored": True})
    missing = [x["id"] for x in eps if not x.get("hasFile")]
    if missing:
        sonarr("POST", "/command", {"name": "EpisodeSearch", "episodeIds": missing})
    return {"state": "requested" if missing else "owned", "series": s["id"], "episodes": len(ids), "files": len(ids) - len(missing), "searched": len(missing)}


def refresh(sonarr, chunks, say):
    for ref, c in sorted(chunks.items()):
        if c.get("state") != "requested" or not is_int(c.get("series")):
            continue
        season = int(ref.split("/")[2][1:])
        eps = [x for x in sonarr("GET", f"/episode?seriesId={c['series']}&seasonNumber={season}") or [] if c["from"] <= (x.get("episodeNumber") or 0) <= c["to"]]
        files = sum(1 for x in eps if x.get("hasFile"))
        c["files"] = files
        if eps and files == len(eps):
            c["state"] = "owned"
            say(f"{ref}: all {files} episodes there, owned")


def run(argv, sonarr, settings, queue, allow_file, state_file, out, sleep, now):
    dry = "--dry-run" in argv
    say = lambda msg: print(msg, file=out, flush=True)
    data = load_json(state_file, {})
    chunks = data.setdefault("chunks", {})
    before = json.dumps(chunks, sort_keys=True)
    failed = 0
    if "--refresh" in argv:
        try:
            refresh(sonarr, chunks, say)
        except (urllib.error.URLError, OSError, ValueError) as e:
            say(f"refresh failed: {type(e).__name__} {getattr(e, 'code', '')}".rstrip())
            failed = 1
    else:
        entries = allow_entries(allow_file, now())
        conf = None
        files = sorted(f for f in queue.iterdir() if NAME_RE.match(f.name))
        for f in files:
            try:
                try:
                    rec = json.loads(f.read_text())
                    e, ref, first, last = check(rec, entries)
                except (OSError, ValueError, Failed) as err:
                    say(f"{f.name}: refused, {err if isinstance(err, Failed) else 'unreadable'}")
                    continue
                what = f"{ref} {e['title']} S{rec['season']:02d}E{first:02d}-E{last:02d}"
                if (chunks.get(ref) or {}).get("state") in ("requested", "owned"):
                    say(f"{what}: already {chunks[ref]['state']}")
                    continue
                if dry:
                    say(f"{what}: would add/monitor/search ({rec['mode']}, asked by {rec.get('user')})")
                    continue
                stamp = now().isoformat(timespec="seconds")
                try:
                    conf = conf if conf is not None else settings()
                    res = request_chunk(sonarr, conf, e, rec, first, last, sleep, say)
                    chunks[ref] = dict(res, at=stamp, mode=rec["mode"], user=rec.get("user"), **{"from": first, "to": last})
                    say(f"{what}: {res['state']}, {res['searched']} searched ({rec['mode']}, asked by {rec.get('user')})")
                except Failed as err:
                    chunks[ref] = {"state": "failed", "error": str(err), "at": stamp, "from": first, "to": last}
                    say(f"{what}: failed, {err}")
                    failed = 1
                except urllib.error.HTTPError as err:
                    err.close()
                    chunks[ref] = {"state": "failed", "error": f"Sonarr HTTP {err.code}", "at": stamp, "from": first, "to": last}
                    say(f"{what}: failed, HTTP {err.code}")
                    failed = 1
                except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as err:
                    chunks[ref] = {"state": "failed", "error": f"Sonarr error {type(err).__name__}", "at": stamp, "from": first, "to": last}
                    say(f"{what}: failed, {type(err).__name__}")
                    failed = 1
            finally:
                if not dry:
                    try:
                        f.unlink()
                    except FileNotFoundError:
                        pass
    if not dry and json.dumps(chunks, sort_keys=True) != before:
        save_json(state_file, data)
    if failed:
        say("next: journalctl --user -u jellyfin-chunks.service; the person can ask again from the card (not charged twice)")
    return failed


def main(argv, sonarr=None, settings=seerr_settings, queue=QUEUE, allow_file=ALLOW_FILE, state_file=STATE_FILE, out=sys.stdout, sleep=time.sleep,
         now=lambda: datetime.datetime.now(datetime.timezone.utc), lock_file=None):
    if "-h" in argv or "--help" in argv:
        print(__doc__, file=out)
        return 0
    if set(argv) - {"--dry-run", "--refresh"}:
        print(f"unknown option {sorted(set(argv) - {'--dry-run', '--refresh'})[0]}; see sonarr-chunks.py --help", file=out)
        return 2
    lock = None
    if lock_file:
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        lock = open(lock_file, "w")
        fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        return run(argv, sonarr or make_sonarr(), settings, queue, allow_file, state_file, out, sleep, now)
    finally:
        if lock:
            lock.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], lock_file=LOCK_FILE))
