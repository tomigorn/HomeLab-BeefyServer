#!/usr/bin/env python3
"""Air-day check (docs/specs/air-day-check.md): new episodes of requested series on their release day (Sonarr air date, Europe/Zurich), searched and downloaded right away.
`count`: today's episodes -> air-day.json {updated, day, pending, episodes, later, skipped} for fastpi (beefy-night-jobs poll), every 15 min.
`search [--dry-run]`: fastpi's beefy-air-day.timer (07:00-23:00 every 2 h) runs it over ssh. Per aired episode: in a night client -> Seerr Download now; in a normal client or with a file -> found; else interactive search: an allowed release of this episode -> series tagged download-now + Sonarr's own EpisodeSearch (its grab guards apply); only rejected -> stopped for today; nothing -> one try more (9 at most). Prints the new air-day.json.
Usage: scripts/air-day.py count | search [--dry-run]; test another time: AD_NOW=2026-12-30T08:00:00+00:00 scripts/air-day.py search --dry-run"""
import datetime
import fcntl
import importlib.util
import json
import os
import pathlib
import re
import sys
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

ZURICH = ZoneInfo("Europe/Zurich")
HERE = pathlib.Path(__file__).resolve().parent
STATE_DIR = pathlib.Path.home() / ".local" / "state" / "movie-downloads"
FOUND = {"grabbed", "queued", "moved", "found"}
TEMPORARY = re.compile(r"queue|delay|minimum age|not old enough|wait", re.I)
KEEP_DAYS = 35
SKIP_DAYS = 28
RELEASE_TIMEOUT = 180

_ns = importlib.util.spec_from_file_location("night_search", HERE / "night-search.py")
ns = importlib.util.module_from_spec(_ns)
_ns.loader.exec_module(ns)


def parse_ts(ts):
    t = ts if isinstance(ts, datetime.datetime) else datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=datetime.timezone.utc)


def zurich_day(ts):
    return parse_ts(ts).astimezone(ZURICH).date().isoformat()


def day_bounds(today):
    """UTC start and end of a Zurich day (23 or 25 h on a clock change)."""
    d = datetime.date.fromisoformat(today)
    start = datetime.datetime.combine(d, datetime.time(), ZURICH)
    end = datetime.datetime.combine(d + datetime.timedelta(days=1), datetime.time(), ZURICH)
    return start.astimezone(datetime.timezone.utc), end.astimezone(datetime.timezone.utc)


def label(e):
    return f"{(e.get('series') or {}).get('title', '?')} S{e.get('seasonNumber', 0):02d}E{e.get('episodeNumber', 0):02d}"


def season_monitored(e):
    seasons = (e.get("series") or {}).get("seasons")
    return True if not seasons else any(x.get("seasonNumber") == e.get("seasonNumber") and x.get("monitored") for x in seasons)


def todays(calendar, requested, today):
    """Episodes of requested, monitored series and seasons with a Zurich air date today (with or without a file)."""
    out = []
    for e in calendar:
        s = e.get("series") or {}
        if (e.get("airDateUtc") and zurich_day(e["airDateUtc"]) == today and e.get("monitored") and s.get("monitored")
                and s.get("tvdbId") in requested and season_monitored(e)):
            out.append(e)
    return out


def candidates(calendar, requested, today):
    return [e for e in todays(calendar, requested, today) if not e.get("hasFile")]


def mapped(r, episode_ids):
    """Sonarr mapped the release to one of these episodes (indexers that ignore a query send their newest uploads: 'Unknown Series', never counted)."""
    return bool({m.get("id") for m in r.get("mappedEpisodeInfo") or []} & set(episode_ids))


def reasons_of(r):
    return [x.get("reason") if isinstance(x, dict) else str(x) for x in r.get("rejections") or []]


def decide(releases, season=False, episode_ids=()):
    """('allowed', best) / ('rejected', reasons) / ('temporary', reasons) / ('none', None) for the releases Sonarr mapped to these episodes."""
    releases = [r for r in releases if mapped(r, episode_ids)]
    ok = [r for r in releases if not r.get("rejections") and r.get("downloadAllowed", True) and (r.get("fullSeason") or not season)]
    if ok:
        return "allowed", min(ok, key=lambda r: r.get("releaseWeight", 0))
    if season or not releases:
        return "none", None
    reasons = []
    for r in releases:
        for x in reasons_of(r):
            if x not in reasons:
                reasons.append(x)
    if any(all(TEMPORARY.search(x) for x in reasons_of(r)) for r in releases):
        return "temporary", reasons
    return "rejected", reasons


def prune(state, today):
    days = state.setdefault("days", {})
    cut = (datetime.date.fromisoformat(today) - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    for d in [d for d in days if d < cut]:
        del days[d]
    return days


def skipped_series(state, today):
    """Series whose last 2 searched air days within SKIP_DAYS ended without a find. A day counts only when the check searched (tries > 0) or found something."""
    cut = (datetime.date.fromisoformat(today) - datetime.timedelta(days=SKIP_DAYS)).isoformat()
    per = {}
    for day in sorted(state.get("days", {})):
        if not cut <= day < today:
            continue
        for st in state["days"][day].values():
            sid = st.get("seriesId")
            if sid is None:
                continue
            if st.get("status") in FOUND:
                per.setdefault(sid, {})[day] = True
            elif st.get("tries", 0) > 0:
                per.setdefault(sid, {}).setdefault(day, False)
    return {sid for sid, days in per.items() if len(days) >= 2 and not any(days[d] for d in sorted(days)[-2:])}


def calendar_for(sonarr, today):
    start, end = day_bounds(today)
    q = urllib.parse.urlencode({"start": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"), "unmonitored": "false", "includeSeries": "true"})
    return sonarr("GET", f"/calendar?{q}") or []


def queue_by_episode(sonarr):
    recs = (sonarr("GET", "/queue?pageSize=500&includeUnknownSeriesItems=false") or {}).get("records") or []
    return {r.get("episodeId"): r for r in recs if r.get("episodeId")}


def in_night(rec):
    return "night" in str(rec.get("downloadClient", "")).lower()


def status(eps, queue, state, today, now, max_tries, skipped):
    """[(episode, entry, what)]: what = found, night, done, skipped, later, capped, search. The queue is checked first."""
    day = state.setdefault("days", {}).setdefault(today, {})
    out = []
    for e in eps:
        st = day.setdefault(str(e["id"]), {"tries": 0, "status": "searching", "seriesId": e["seriesId"], "series": (e.get("series") or {}).get("title"), "label": label(e), "air": e["airDateUtc"]})
        if e.get("hasFile"):
            st["status"] = st["status"] if st["status"] in FOUND else "found"
            what = "found"
        elif e["id"] in queue:
            if in_night(queue[e["id"]]):
                what = "night"
            else:
                st["status"] = st["status"] if st["status"] in FOUND else "queued"
                what = "found"
        elif st["status"] == "rejected" or st["status"] in FOUND:
            what = "done"
        elif e["seriesId"] in skipped:
            what = "skipped"
        elif parse_ts(e["airDateUtc"]) > now:
            what = "later"
        elif st["tries"] >= max_tries:
            what = "capped"
        else:
            what = "search"
        out.append((e, st, what))
    return out


def summary(now, rows, today):
    pending = [label(e) for e, st, what in rows if what in ("search", "night")]
    later = [{"episode": label(e), "air": e["airDateUtc"]} for e, st, what in rows if what == "later"]
    names = sorted({st.get("series") or "?" for e, st, what in rows if what == "skipped"})
    return {"updated": now.astimezone(ZURICH).isoformat(timespec="seconds"), "day": today, "pending": len(pending), "episodes": pending, "later": later, "skipped": names}


def rows_now(now, sonarr, seerr, state, cfg, today):
    skipped = skipped_series(state, today)
    return status(todays(calendar_for(sonarr, today), seerr.requested(), today), queue_by_episode(sonarr), state, today, now, cfg["max_tries"], skipped)


def count(now, sonarr, seerr, state, cfg):
    today = now.astimezone(ZURICH).date().isoformat()
    prune(state, today)
    return summary(now, rows_now(now, sonarr, seerr, state, cfg, today), today)


def hours(a, b):
    return round((parse_ts(a) - parse_ts(b)).total_seconds() / 3600, 1)


def download_now_tag(sonarr):
    tag = next((t["id"] for t in sonarr("GET", "/tag") or [] if t.get("label") == "download-now"), None)
    if tag is None:
        raise ns.ApiError("Sonarr has no tag download-now")
    return tag


def set_tag(sonarr, series_id, tag, on):
    """Adds or removes the tag; True when it changed something."""
    s = sonarr("GET", f"/series/{series_id}")
    tags = s.get("tags") or []
    if on == (tag in tags):
        return False
    sonarr("PUT", f"/series/{series_id}", dict(s, tags=tags + [tag] if on else [t for t in tags if t != tag]))
    return True


def run_command(sonarr, body, wait_max, poll, sleep):
    cmd = sonarr("POST", "/command", body) or {}
    waited = 0
    while cmd.get("id") is not None and waited < wait_max:
        cur = sonarr("GET", f"/command/{cmd['id']}") or {}
        if cur.get("status") in ns.DONE:
            return cur.get("status")
        sleep(poll)
        waited += poll
    return "timeout"


def search(now, sonarr, seerr, usage, state, cfg, log=print, journal=None, dry_run=False, sleep=time.sleep):
    today = now.astimezone(ZURICH).date().isoformat()
    prune(state, today)
    rows = rows_now(now, sonarr, seerr, state, cfg, today)

    def note(e, st, result, **extra):
        log(f"air-day: {label(e)}: {result}" + (f" ({extra.get('reason') or extra.get('release')})" if extra.get("reason") or extra.get("release") else ""))
        if journal and not dry_run:
            line = {"at": now.isoformat(timespec="seconds"), "day": today, "episode": label(e), "air": e["airDateUtc"], "result": result, "try": st["tries"]} | extra
            with open(journal, "a", encoding="utf-8") as f:
                f.write(json.dumps(line) + "\n")

    for e, st, what in rows:
        if what == "skipped":
            log(f"air-day: {label(e)}: skipped, the last 2 searched air days of this series ended without a find")
        elif what == "night":
            tmdb = (e.get("series") or {}).get("tmdbId")
            if not tmdb:
                log(f"air-day: {label(e)}: in the night queue, series has no TMDB id: left there")
                continue
            try:
                if not dry_run:
                    seerr.press(tmdb)
                    st["status"] = "moved"
                note(e, st, "moved from the night queue (Download now)")
            except ns.ApiError as err:
                log(f"air-day: {label(e)}: Download now failed: {err}")

    groups = {}
    for e, st, what in rows:
        if what == "search":
            groups.setdefault((e["seriesId"], e["seasonNumber"]), []).append((e, st))
    units = []
    for (sid, season), items in groups.items():
        if len(items) >= cfg["season_min"]:
            units.append(("season", sid, season, items))
        else:
            units += [("episode", sid, season, [it]) for it in items]
    budget = ns.tm_budget(usage, now, cfg["cap"], cfg["pct"], cfg["fallback"]) if usage is not None else cfg["fallback"]
    tag = None
    while units:
        kind, sid, season, items = units.pop(0)
        cost = cfg["cost_season"] if kind == "season" else cfg["cost_episode"]
        try:
            queue = queue_by_episode(sonarr)
            for e, st in [it for it in items if it[0]["id"] in queue]:
                st["status"] = "queued"
                note(e, st, "queued meanwhile")
            items = [it for it in items if it[0]["id"] not in queue]
            if not items:
                continue
            if 2 * cost > budget:
                for e, st in items:
                    st["tries"] += 0 if dry_run else 1
                    note(e, st, f"skipped (budget, {budget} Treasure Maps searches left)")
                continue
            budget -= cost
            for e, st in items:
                st["tries"] += 0 if dry_run else 1
            query = f"seriesId={sid}&seasonNumber={season}" if kind == "season" else f"episodeId={items[0][0]['id']}"
            releases = sonarr("GET", f"/release?{query}", timeout=RELEASE_TIMEOUT) or []
            what, x = decide(releases, season=kind == "season", episode_ids={e["id"] for e, _ in items})
            if what == "none" and kind == "season":
                units = [("episode", sid, season, [it]) for it in items] + units
                log(f"air-day: {', '.join(label(e) for e, _ in items)}: no full-season pack, searching the episodes")
                continue
            if what == "allowed":
                if dry_run:
                    for e, st in items:
                        note(e, st, "would grab", release=x.get("title"))
                    continue
                tag = tag if tag is not None else download_now_tag(sonarr)
                added = set_tag(sonarr, sid, tag, True)
                body = {"name": "SeasonSearch", "seriesId": sid, "seasonNumber": season} if kind == "season" else {"name": "EpisodeSearch", "episodeIds": [e["id"] for e, _ in items]}
                budget -= cost
                result = run_command(sonarr, body, cfg["wait_max"], cfg["poll"], sleep)
                queue = queue_by_episode(sonarr)
                got = [(e, st) for e, st in items if e["id"] in queue]
                for e, st in got:
                    st["status"] = "grabbed"
                    note(e, st, "grabbed", release=queue[e["id"]].get("title"), published_h=hours(x["publishDate"], e["airDateUtc"]) if x.get("publishDate") else None,
                         found_h=hours(now, e["airDateUtc"]))
                if not got:
                    if added:
                        set_tag(sonarr, sid, tag, False)
                    for e, st in items:
                        note(e, st, f"an allowed release was seen, Sonarr's own search grabbed nothing ({result})", release=x.get("title"))
            elif what == "rejected":
                for e, st in items:
                    if not dry_run:
                        st["status"], st["reason"] = "rejected", "; ".join(x[:3])
                    note(e, st, "rejected, stopped for today", reason="; ".join(x[:3]))
            elif what == "temporary":
                for e, st in items:
                    note(e, st, "held back for now, next slot tries again", reason="; ".join(x[:3]))
            else:
                for e, st in items:
                    note(e, st, "nothing found")
        except ns.ApiError as err:
            log(f"air-day: {', '.join(label(e) for e, _ in items)}: Sonarr/Seerr error, next slot tries again: {err}")
    return summary(now, rows if dry_run else rows_now(now, sonarr, seerr, state, cfg, today), today)


def arr(config):
    xml = pathlib.Path(config).read_text()
    get = lambda k: (re.search(f"<{k}>([^<]*)</{k}>", xml) or [None, ""])[1]
    base = f"http://localhost:{get('Port')}{get('UrlBase')}/api/v3"

    def call(method, path, body=None, timeout=60):
        data = json.dumps(body).encode() if body is not None else None
        return ns._open(urllib.request.Request(base + path, data=data, method=method, headers={"X-Api-Key": get("ApiKey"), "Content-Type": "application/json"}), timeout=timeout)
    return call


class SeerrClient:
    def __init__(self, base, key, origin):
        self.base, self.key, self.origin = base, key, origin

    def _call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"X-Api-Key": self.key, "Content-Type": "application/json", "Origin": self.origin}  # leak-check: ok
        return ns._open(urllib.request.Request(self.base + path, data=data, method=method, headers=headers), timeout=150)

    def requested(self):
        d = self._call("GET", "/api/v1/request?take=1000&skip=0&filter=all") or {}
        return {(r.get("media") or {}).get("tvdbId") for r in d.get("results") or [] if r.get("type") == "tv" and r.get("status") != 3} - {None}

    def press(self, tmdb_id):
        return self._call("POST", "/_download-now/api", {"type": "tv", "tmdbId": tmdb_id})


def write_json(path, data):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1) + "\n")
    tmp.replace(path)


def main(argv):
    if argv[:1] not in (["count"], ["search"]):
        print(__doc__, file=sys.stderr)
        return 2
    dry = "--dry-run" in argv
    if os.environ.get("AD_NOW") and not (argv[0] == "search" and dry):
        print("AD_NOW only with search --dry-run", file=sys.stderr)
        return 2
    cfg = dict(max_tries=ns.env_int("AD_MAX_TRIES", 9), cap=ns.env_int("AD_TM_MAX", 20), pct=ns.env_int("AD_TM_MAX_PCT", 70), fallback=ns.env_int("AD_TM_FALLBACK", 3),
               season_min=ns.env_int("AD_SEASON_MIN", 3), cost_episode=ns.env_int("NS_COST_EPISODE", 1), cost_season=ns.env_int("NS_COST_SEASON", 3),
               wait_max=ns.env_int("AD_WAIT_MAX", 600), poll=ns.env_int("AD_POLL", 10))
    state_path = pathlib.Path(os.environ.get("AD_STATE", STATE_DIR / "air-day-state.json"))
    out_path = pathlib.Path(os.environ.get("AD_OUT", STATE_DIR / "air-day.json"))
    journal = pathlib.Path(os.environ.get("AD_LOG", STATE_DIR / "air-day-log.jsonl"))
    sonarr = arr(os.environ.get("NS_SONARR_CONFIG", "/srv/appdata/sonarr/config.xml"))
    seerr_dir = pathlib.Path(os.environ.get("AD_SEERR_DIR", pathlib.Path.home() / "Projects" / "Docker" / "Seerr"))
    seerr = SeerrClient(os.environ.get("AD_SEERR_URL", "http://127.0.0.1:5055"), (seerr_dir / "secrets" / "api-key").read_text().strip(), "https://requests.holy-grail.ch")  # leak-check: ok
    now = parse_ts(os.environ["AD_NOW"]) if os.environ.get("AD_NOW") else datetime.datetime.now(datetime.timezone.utc)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    with open(state_path.with_suffix(".lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (fcntl.LOCK_NB if argv[0] == "count" else 0))
        except BlockingIOError:
            print("air-day: a search is running, it writes the list itself")
            return 0
        try:
            state = json.loads(state_path.read_text()) if state_path.exists() else {}
        except ValueError:
            state = {}
        try:
            if argv[0] == "count":
                out = count(now, sonarr, seerr, state, cfg)
            else:
                try:
                    usage = json.loads(pathlib.Path(os.environ.get("NS_USAGE", ns.USAGE)).read_text())
                except (OSError, ValueError):
                    usage = None
                out = search(now, sonarr, seerr, usage, state, cfg, journal=journal, dry_run=dry)
        finally:
            if not dry:
                write_json(state_path, state)
        if not dry:
            write_json(out_path, out)
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
