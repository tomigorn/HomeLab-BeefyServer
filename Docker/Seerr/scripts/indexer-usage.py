#!/usr/bin/env python3
"""Indexer bar (README "Indexer bar"): counts Prowlarr searches (queries + RSS) and grabs per indexer inside its limit window from indexer-bar/limits.toml, adds the subscription deadlines (fastpi Due-Dates, show = "seerr": https://due-dates.holy-grail.ch/due-dates.json over the LAN, cached in IB_DUE_CACHE and asked again after 10 min; fastpi down = the cached copy) and the SSD/HDD fill level (statvfs of each branch), and writes usage.json (names and counts only) for the bar the proxy shows above Seerr.
Subtitle providers (limits.toml [subtitles.*]) from Bazarr: downloads per UTC day from its history, paused providers from /api/providers. Exact usage and limits from the provider accounts (SubDL /api/v1/me every 5 min, OpenSubtitles /api/v1/infos/user every 10 min, keys in secrets/indexer-bar from scripts/subtitle-keys.sh, cache in IB_ACCOUNT_STATE); without them SubDL searches are estimated from Bazarr's finished jobs (≈, state in IB_SUB_STATE).
APIs (limits.toml [apis.*]): exact requests used / allowed per UTC day from the account (MDBList /user every 5 min, does not count as a request; key Jellyfin/secrets/mdblist.apikey), one chip each.
Premium (★): every row whose name has a subscription entry, or premium = true in limits.toml, or an OpenSubtitles VIP account.
Storage also goes to IB_STORAGE_PROM (default ~/.local/state/indexer-bar/storage.prom) for fastpi's alerts.
Prowlarr unreachable: usage.json says ok=false (the bar shows "usage unavailable"), subscriptions stay. Run by systemd/indexer-usage.timer.
Usage: scripts/indexer-usage.py"""
import datetime as dt
import hashlib
import http.client
import json
import os
import pathlib
import re
import socket
import ssl
import sys
import tempfile
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

ROOT = pathlib.Path(__file__).resolve().parent.parent
TZ = ZoneInfo("Europe/Zurich")
UTC = dt.timezone.utc
DAY = dt.timedelta(hours=24)
SEARCH_EVENTS = {"indexerQuery", "indexerRss"}
GRAB_EVENTS = {"releaseGrabbed"}
WINDOWS = {"rolling", "day"}
AMBER, RED = 0.70, 0.95
SUB_YELLOW_DAYS, SUB_ORANGE_DAYS, SUB_RED_DAYS = 30, 7, 0
RANK = {"ok": 0, "yellow": 1, "warn": 2, "orange": 3, "full": 4}
DISKS = [{"name": "SSD", "id": "ssd", "paths": ["/srv/.disks/ssd-hot", "/srv/.disks/ssd-hot2"], "yellow": 0.70, "orange": 0.75, "red": 0.80},
         {"name": "HDD", "id": "hdd", "paths": ["/srv/.disks/hdd-cold"], "yellow": 0.80, "orange": 0.85, "red": 0.90}]
# Bar texts (indexer-bar/schema.md): the shared bar.js has no Seerr wording.
DISK_TEXT = {
    "ssd": {"partsLabel": "SSDs", "sub": {"en": "fast tier, new downloads", "de": "schnell, neue Downloads"},
            "hint": {"en": "Above {yellow} % the night mover moves titles nobody played for 30 days (oldest first) to the HDD, down to 60 %; orange from {orange} %: the limit is close; from {red} % new downloads go straight to the HDD.",
                     "de": "Ab {yellow} % verschiebt der Nacht-Mover Titel, die 30 Tage niemand geschaut hat (älteste zuerst), auf die HDD, bis 60 %; ab {orange} % orange: die Grenze ist nah; ab {red} % landen neue Downloads direkt auf der HDD."}},
    "hdd": {"sub": {"en": "archive", "de": "Archiv"},
            "hint": {"en": "Archive for older titles. Orange from {orange} %: the limit is close. From {red} % new downloads are no longer imported.", "de": "Archiv für ältere Titel. Ab {orange} % orange: die Grenze ist nah. Ab {red} % werden neue Downloads nicht mehr importiert."}},
}
NOTE = {"en": "When a limited indexer is used up, requests may wait until it resets; the other indexers keep searching. Searches made by hand on the indexer websites are not counted.",
        "de": "Ist ein begrenzter Indexer aufgebraucht, warten Anfragen eventuell, bis er zurückgesetzt wird; die anderen Indexer suchen weiter. Von Hand auf den Indexer-Websites gemachte Suchen werden nicht gezählt."}
# The NVMe root filesystem (SABnzbd temporary download folder): beefy_nvme_* in storage.prom for BeefyNvmeLow.
NVME_PATH = "/srv/scratch/sabnzbd"
PROM = pathlib.Path.home() / ".local/state/indexer-bar/storage.prom"
SUB_STATE = pathlib.Path.home() / ".local/state/indexer-bar/subtitle-searches.json"
ACCOUNT_STATE = pathlib.Path.home() / ".local/state/indexer-bar/subtitle-accounts.json"
SECRETS = ROOT / "secrets" / "indexer-bar"
DUE_HOST = "due-dates.holy-grail.ch"
DUE_ADDR = "192.168.1.2"
DUE_CACHE = pathlib.Path.home() / ".local/state/indexer-bar/due-dates.json"
DUE_TTL = 600
SUBDL_ME = "https://api.subdl.com/api/v1/me"
OPENSUBS_API = "https://api.opensubtitles.com/api/v1"
USER_AGENT = "indexer-bar v1"
SUBDL_TTL, OPENSUBS_TTL = 300, 600
ACCOUNT_RETRY = 90
MDBLIST_USER = "https://api.mdblist.com/user"
MDBLIST_TTL = 300
API_TEXT = {"mdblist": {"kind": {"en": "Ratings for the Jellyfin suggestion lists (IMDb rating and votes)", "de": "Bewertungen für die Jellyfin-Vorschlagslisten (IMDb-Bewertung und Stimmen)"},
                        "word": {"en": "requests", "de": "Anfragen"}}}
APIS_TITLE = {"en": "Data sources", "de": "Datenquellen"}
OPENSUBS_TOKEN_AGE = dt.timedelta(hours=12)
BAZARR_TZ = TZ
SUB_DOWNLOAD_ACTIONS = {1, 2, 3}
# Provider calls per searched item: a movie is one search, an episode is searched per language with season fallback.
MOVIE_CALLS, EPISODE_CALLS = 1, 3
SEARCH_JOBS = [(re.compile(r"^Downloaded missing subtitles for .* \(\d{4}\)$"), "movie-once"),
               (re.compile(r"^Downloaded missing subtitles for "), "episode"),
               (re.compile(r"^Searched for missing movies subtitles$"), "movie"),
               (re.compile(r"^Searched for missing series subtitles$"), "episode"),
               (re.compile(r"^Tried to upgrade movies subtitles$"), "movie"),
               (re.compile(r"^Tried to upgrade episodes subtitles$"), "episode"),
               (re.compile(r"^Searched \S+ for "), "once")]
PAUSE_TEXT = {"DownloadLimitExceeded": "download limit reached", "APIThrottled": "rate limited", "TooManyRequests": "rate limited",
              "ServiceUnavailable": "service down", "AuthenticationError": "login failed"}


class ApiError(Exception):
    def __init__(self, msg, code=None):
        super().__init__(msg)
        self.code = code


def iso(t):
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if t else None


def parse_time(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(UTC)


def local_date(now):
    return now.astimezone(TZ).date()


def local_midnight(day):
    return dt.datetime.combine(day, dt.time(0), TZ).astimezone(UTC)


def utc_midnight(now, days=0):
    return dt.datetime.combine(now.astimezone(UTC).date() + dt.timedelta(days=days), dt.time(0), UTC)


def window_start(window, now):
    return now - DAY if window == "rolling" else local_midnight(local_date(now))


def since(limits, now):
    return min([now - DAY] + [window_start(c.get("window", "rolling"), now) for c in limits.values()])


def level(used, limit):
    if limit is None:
        return "ok"
    if limit <= 0 or used / limit >= RED:
        return "full"
    return "warn" if used / limit >= AMBER else "ok"


def metric(times, limit, window, now):
    times = sorted(times)
    used = len(times)
    resets = None
    if limit is not None and times:
        resets = times[max(0, used - limit)] + DAY if window == "rolling" else local_midnight(local_date(now) + dt.timedelta(days=1))
    return {"used": used, "limit": limit, "level": level(used, limit), "resetsAt": iso(resets)}


def usage(indexers, history, limits, now):
    events = {}
    for e in history:
        try:
            events.setdefault(e["indexerId"], []).append((e["eventType"], parse_time(e["date"])))
        except (KeyError, TypeError, ValueError):
            continue
    order = list(limits)
    rows = []
    for ix in indexers:
        if not ix.get("enable", True):
            continue
        cfg = limits.get(ix["name"], {})
        window = cfg.get("window", "rolling")
        start = window_start(window, now)
        inside = [(kind, t) for kind, t in events.get(ix["id"], []) if (t > start if window == "rolling" else t >= start) and t <= now]
        searches = metric([t for kind, t in inside if kind in SEARCH_EVENTS], cfg.get("searches"), window, now)
        downloads = metric([t for kind, t in inside if kind in GRAB_EVENTS], cfg.get("downloads"), window, now)
        rows.append({"name": ix["name"], "protocol": ix.get("protocol"), "limited": "searches" in cfg or "downloads" in cfg, "window": window,
                     "level": max(searches["level"], downloads["level"], key=RANK.get), "searches": searches, "downloads": downloads})
    rows.sort(key=lambda r: (0, order.index(r["name"])) if r["limited"] else (1, r["name"].lower()))
    return {"indexers": rows}


def job_requests(job):
    name, items = job.get("job_name") or "", job.get("progress_max") or 0
    for pattern, kind in SEARCH_JOBS:
        if pattern.search(name):
            if kind == "movie-once":
                return MOVIE_CALLS if items else 0
            if kind == "once":
                return MOVIE_CALLS
            return items * (EPISODE_CALLS if kind == "episode" else MOVIE_CALLS)
    return 0


def count_searches(jobs, state, now):
    day = now.astimezone(UTC).date().isoformat()
    seen = dict(state.get("seen", {})) if state.get("day") == day else {}
    start = utc_midnight(now)
    for j in jobs:
        if j.get("status") not in ("completed", "failed"):
            continue
        try:
            when = parse_time(j["last_run_time"])
        except (KeyError, TypeError, ValueError):
            continue
        if not start <= when <= now:
            continue
        key = hashlib.sha1(f'{j.get("job_id")}|{j.get("job_name")}|{j["last_run_time"]}'.encode()).hexdigest()[:16]
        seen.setdefault(key, job_requests(j))
    return sum(seen.values()), {"day": day, "seen": seen}


def history_downloads(rows, provider, now):
    start, n = utc_midnight(now), 0
    for r in rows:
        if r.get("provider") != provider or r.get("action") not in SUB_DOWNLOAD_ACTIONS:
            continue
        try:
            when = dt.datetime.strptime(r["parsed_timestamp"], "%m/%d/%y %H:%M:%S").replace(tzinfo=BAZARR_TZ)
        except (KeyError, TypeError, ValueError):
            continue
        n += start <= when.astimezone(UTC) <= now
    return n


def sub_metric(used, limit, approx, now):
    m = {"used": used, "limit": limit, "level": level(used, limit), "resetsAt": iso(utc_midnight(now, 1)) if limit is not None else None}
    if approx:
        m["approx"] = True
    return m


def subtitles(cfg, status, downloads, searches_used, now, accounts=None):
    state = {s.get("name"): s for s in status}
    rows = []
    for pid, c in cfg.items():
        approx, acc = set(c.get("approx", [])), (accounts or {}).get(pid, {})
        if "searches" in acc:
            searches = sub_metric(acc["searches"]["used"], acc["searches"]["limit"], False, now)
        else:
            searches = sub_metric(searches_used if c.get("searches") is not None or "searches" in approx else 0, c.get("searches"), "searches" in approx, now)
        if "downloads" in acc:
            dls = sub_metric(max(acc["downloads"]["used"], downloads.get(pid, 0)), acc["downloads"]["limit"], False, now)
        else:
            dls = sub_metric(downloads.get(pid, 0), c.get("downloads"), "downloads" in approx, now)
        row = {"name": c.get("name", pid), "id": pid, "window": "utc-day", "status": "ok", "searches": searches, "downloads": dls}
        s = state.get(pid, {})
        if s.get("status") and s["status"] != "Good":
            retry = s.get("retry")
            row.update(status="paused", reason=s["status"], retry=retry,
                       statusText=PAUSE_TEXT.get(s["status"], f'paused ({s["status"]})') + (f", retry {retry}" if retry and retry != "-" else ""))
        row["level"] = "full" if row["status"] == "paused" else max(searches["level"], dls["level"], key=RANK.get)
        rows.append(row)
    return rows


def bazarr_usage(cfg, api, state_path, now, accounts=None):
    status = api("/providers").get("data", [])
    jobs = api("/system/jobs").get("data", [])
    rows = []
    for kind in ("movies", "episodes"):
        rows += api(f"/{kind}/history?start=0&length=500").get("data", [])
    state = {}
    try:
        state = json.loads(pathlib.Path(state_path).read_text())
    except (OSError, ValueError):
        pass
    used, state = count_searches(jobs, state, now)
    pathlib.Path(state_path).parent.mkdir(parents=True, exist_ok=True)
    write(state_path, state)
    return subtitles(cfg, status, {pid: history_downloads(rows, pid, now) for pid in cfg}, used, now, accounts)


def http_json(url, headers, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=dict(headers, **{"User-Agent": USER_AGENT, "Accept": "application/json"},
                                                              **({"Content-Type": "application/json"} if data else {})))
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise ApiError(f"HTTPError {e.code}", e.code) from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ApiError(type(e).__name__) from None


def subdl_account(me):
    k = me["apiKey"]
    return {"searches": {"used": int(k["requestUsage"]["today"]), "limit": int(k["requestUsage"]["limit"])},
            "downloads": {"used": int(k["downloadUsage"]["today"]), "limit": int(k["downloadUsage"]["limit"])}}


def opensubs_account(info):
    d = info["data"]
    out = {"downloads": {"used": int(d["downloads_count"]), "limit": int(d["allowed_downloads"])}}
    if d.get("vip"):
        out["premium"] = {"lifetime": False, "expires": (d.get("vip_expiry") or "")[:10] or None, "expired": False}
    return out


def mdblist_account(user):
    return {"requests": {"used": int(user["api_requests_count"]), "limit": int(user["api_requests"])}}


def mdblist_fetcher(key, http=http_json):
    return lambda entry, now: mdblist_account(http(MDBLIST_USER + "?" + urllib.parse.urlencode({"apikey": key}), {}))


def apis(cfg, now, accounts=None):
    """One row per [apis.*] entry with account numbers (shaped like a subtitle row, usage.json "apis"); without numbers the entry is left out."""
    rows = []
    for pid, c in cfg.items():
        acc = (accounts or {}).get(pid, {}).get("requests")
        if not acc:
            continue
        m = sub_metric(acc["used"], acc["limit"], False, now)
        text = API_TEXT.get(pid, {})
        if text.get("word"):
            m["word"] = text["word"]
        row = {"name": c.get("name", pid), "id": pid, "window": "utc-day", "status": "ok", "searches": m, "downloads": sub_metric(0, None, False, now), "level": m["level"]}
        if text.get("kind"):
            row["kind"] = text["kind"]
        rows.append(row)
    return rows


def subdl_fetcher(key, http=http_json):
    return lambda entry, now: subdl_account(http(SUBDL_ME, {"Authorization": "Bearer " + key}))


def opensubs_fetcher(creds, http=http_json):
    def login(entry, now):
        r = http(OPENSUBS_API + "/login", {"Api-Key": creds["api_key"]}, {"username": creds["username"], "password": creds["password"]})
        entry.update(token=r["token"], tokenAt=iso(now), host=r.get("base_url") or "api.opensubtitles.com")

    def info(entry):
        return http(f'https://{entry["host"]}/api/v1/infos/user', {"Api-Key": creds["api_key"], "Authorization": "Bearer " + entry["token"]})

    def fetch(entry, now):
        if not entry.get("token") or now - parse_time(entry["tokenAt"]) >= OPENSUBS_TOKEN_AGE:
            login(entry, now)
            return opensubs_account(info(entry))
        try:
            return opensubs_account(info(entry))
        except ApiError as e:
            if e.code != 401:
                raise
        login(entry, now)
        return opensubs_account(info(entry))
    return fetch


def accounts(fetchers, state_path, now):
    """Provider account usage per subtitle id, each refreshed once per ttl (a failure retries after ACCOUNT_RETRY seconds); only today's (UTC) numbers count."""
    state = {}
    try:
        state = json.loads(pathlib.Path(state_path).read_text())
    except (OSError, ValueError):
        pass
    day, out = now.astimezone(UTC).date().isoformat(), {}
    for pid, (ttl, fetch) in fetchers.items():
        entry = state.setdefault(pid, {})
        tried = entry.get("tried")
        wait = ttl if entry.get("data") and entry.get("day") == day else ACCOUNT_RETRY
        if not tried or now - parse_time(tried) >= dt.timedelta(seconds=wait) or tried[:10] != day:
            entry["tried"] = iso(now)
            try:
                entry.update(data=fetch(entry, now), day=day)
            except (ApiError, KeyError, TypeError, ValueError) as e:
                entry.pop("data", None)
                print(f"indexer-usage: {pid} account unavailable: {e if isinstance(e, ApiError) else type(e).__name__}", file=sys.stderr)
        if entry.get("data") and entry.get("day") == day:
            out[pid] = entry["data"]
    pathlib.Path(state_path).parent.mkdir(parents=True, exist_ok=True)
    write(state_path, state, mode=0o600)
    return out


def premium(cfg, subs, today, accounts):
    """name -> premium info, from the subscriptions, premium = true in limits.toml and VIP provider accounts."""
    out = {}
    for s in subs:
        lifetime = bool(s.get("lifetime"))
        exp = None if lifetime else s["expires"]
        out[s["name"]] = {"lifetime": lifetime, "expires": exp.isoformat() if exp else None, "expired": bool(exp and exp < today)}
    plain = {"lifetime": False, "expires": None, "expired": False}
    for name, c in cfg.get("indexers", {}).items():
        if c.get("premium"):
            out.setdefault(name, plain)
    for pid, c in cfg.get("subtitles", {}).items():
        name = c.get("name", pid)
        if c.get("premium"):
            out.setdefault(name, plain)
        if (accounts or {}).get(pid, {}).get("premium"):
            out.setdefault(name, accounts[pid]["premium"])
    return out


def mark_premium(data, paid):
    for key in ("indexers", "subtitles", "subscriptions"):
        for r in data.get(key) or []:
            if r["name"] in paid:
                r["premium"] = paid[r["name"]]


def subscriptions(subs, today):
    out = []
    for s in subs:
        if s.get("lifetime"):
            out.append({"name": s["name"], "kind": s.get("kind"), "lifetime": True, "expires": None, "daysLeft": None, "expired": False, "level": "ok"})
            continue
        expires = s.get("expires")
        if not isinstance(expires, dt.date):
            raise ValueError(f"subscription {s.get('name')!r}: needs expires = YYYY-MM-DD or lifetime = true")
        left = (expires - today).days
        lvl = "full" if left <= SUB_RED_DAYS else "orange" if left <= SUB_ORANGE_DAYS else "yellow" if left <= SUB_YELLOW_DAYS else "ok"
        out.append({"name": s["name"], "kind": s.get("kind"), "lifetime": False, "expires": expires.isoformat(), "daysLeft": left, "expired": left < 0, "level": lvl})
    return out


def storage(disks, statvfs=os.statvfs):
    out = []
    for d in disks:
        sizes = []
        for path in d["paths"]:
            try:
                st = statvfs(path)
            except OSError:
                continue
            sizes.append((st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize))
        if not sizes:
            continue
        total, free = sum(t for t, _ in sizes), sum(f for _, f in sizes)
        used = total - free
        ratio = used / total if total else 0
        lvl = "full" if ratio >= d["red"] else "orange" if ratio >= d["orange"] else "yellow" if ratio >= d["yellow"] else "ok"
        out.append({"name": d["name"], "id": d["id"], "total": total, "used": used, "free": free, "pct": round(100 * ratio, 1),
                    "level": lvl, "yellow": round(100 * d["yellow"]), "orange": round(100 * d["orange"]), "red": round(100 * d["red"]),
                    "freeToLimit": max(0, round(total * d["red"]) - used)})
        if len(d["paths"]) > 1:
            out[-1]["parts"] = [round(100 * (t - f) / t, 1) if t else 0 for t, f in sizes]
    return out


def bar_disk(d):
    t = DISK_TEXT.get(d["id"], {})
    out = {k: v for k, v in d.items() if k != "id"}
    if "sub" in t:
        out["sub"] = t["sub"]
    if "hint" in t:
        out["hint"] = {lang: text.format(yellow=d["yellow"], orange=d["orange"], red=d["red"]) for lang, text in t["hint"].items()}
    if "partsLabel" in t:
        out["partsLabel"] = t["partsLabel"]
    return out


def nvme(statvfs=os.statvfs):
    try:
        st = statvfs(NVME_PATH)
    except OSError:
        return None
    return st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize


def storage_prom(disks, now, nvme_figures=None):
    lines = []
    for metric, key in (("size", "total"), ("avail", "free")):
        lines += [f'beefy_storage_{metric}_bytes{{branch="{d["id"]}"}} {d[key]}' for d in disks]
    if nvme_figures:
        lines += [f"beefy_nvme_size_bytes {nvme_figures[0]}", f"beefy_nvme_avail_bytes {nvme_figures[1]}"]
    lines.append(f"beefy_storage_updated_timestamp_seconds {int(now.timestamp())}")
    return "\n".join(lines) + "\n"


def parse_due(text, bar="seerr"):
    """fastpi's due-dates.json -> the entries shown on this bar, as limits.toml-style subscriptions."""
    try:
        items = json.loads(text)["items"]
    except (ValueError, KeyError, TypeError) as e:
        raise ValueError(f"not a due-dates list: {e}") from None
    out = []
    for i in items:
        if bar not in i.get("show", []):
            continue
        if "title" not in i or not (i.get("lifetime") or i.get("date")):
            raise ValueError(f"due-dates entry {i.get('id')!r}: needs title and date or lifetime")
        s = {"name": i["title"], "kind": i.get("category")}
        if i.get("lifetime"):
            s["lifetime"] = True
        else:
            s["expires"] = dt.date.fromisoformat(i["date"])
        out.append(s)
    return out


def fetch_due(host=DUE_HOST, addr=DUE_ADDR, timeout=5):
    """GET https://<host>/due-dates.json from fastpi's LAN address (the name has no public DNS record); None on any error."""
    try:
        raw = socket.create_connection((addr, 443), timeout=timeout)
        conn = http.client.HTTPSConnection(host, timeout=timeout)
        conn.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
        conn.request("GET", "/due-dates.json", headers={"User-Agent": USER_AGENT})
        r = conn.getresponse()
        body = r.read().decode()
        conn.close()
        return body if r.status == 200 else None
    except (OSError, http.client.HTTPException, UnicodeDecodeError) as e:
        print(f"indexer-usage: due dates from fastpi unavailable: {type(e).__name__}", file=sys.stderr)
        return None


def due_subscriptions(fetch, cache, now, ttl=DUE_TTL):
    """Subscriptions from fastpi's Due-Dates list, cached (beefy may wake before fastpi answers); None without any copy."""
    cache = pathlib.Path(cache)
    try:
        fresh = now - cache.stat().st_mtime < ttl
    except OSError:
        fresh = False
    if not fresh:
        text = fetch()
        try:
            if text is not None:
                parse_due(text)
                cache.parent.mkdir(parents=True, exist_ok=True)
                write(cache, text)
        except ValueError as e:
            print(f"indexer-usage: due dates from fastpi ignored: {e}", file=sys.stderr)
    try:
        return parse_due(cache.read_text())
    except (OSError, ValueError):
        return None


def load_config(path):
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    limits = cfg.get("indexers", {})
    for name, c in limits.items():
        if c.get("window", "rolling") not in WINDOWS:
            raise ValueError(f"indexer {name!r}: window must be one of {sorted(WINDOWS)}")
        for k in ("searches", "downloads"):
            if k in c and (not isinstance(c[k], int) or c[k] < 0):
                raise ValueError(f"indexer {name!r}: {k} must be a whole number")
    subs = cfg.get("subscriptions", [])
    subscriptions(subs, dt.date.today())
    api_cfg = cfg.get("apis", {})
    subtitle_cfg = cfg.get("subtitles", {})
    for pid, c in subtitle_cfg.items():
        for k in ("searches", "downloads"):
            if k in c and (not isinstance(c[k], int) or c[k] < 0):
                raise ValueError(f"subtitles {pid!r}: {k} must be a whole number")
    for kind, entries in (("indexer", limits), ("subtitles", subtitle_cfg)):
        for name, c in entries.items():
            if not isinstance(c.get("premium", False), bool):
                raise ValueError(f"{kind} {name!r}: premium must be true or false")
    return {"indexers": limits, "subscriptions": subs, "subtitles": subtitle_cfg, "apis": api_cfg}


def write(path, data, mode=0o644):
    path = pathlib.Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".usage-")
    with os.fdopen(fd, "w") as f:
        if isinstance(data, str):
            f.write(data)
        else:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def run(cfg, api, out, now, disks=DISKS, statvfs=os.statvfs, prom=None, bazarr=None, sub_state=SUB_STATE, sub_accounts=None):
    disk_rows = storage(disks, statvfs)
    data = {"ok": True, "generated": iso(now), "indexers": [], "subscriptions": subscriptions(cfg["subscriptions"], local_date(now)),
            "storage": [bar_disk(d) for d in disk_rows], "note": NOTE}
    try:
        indexers = api("/indexer")
        history = api("/history/since?date=" + urllib.parse.quote(iso(since(cfg["indexers"], now)), safe=":"))
        data.update(usage(indexers, history, cfg["indexers"], now))
    except ApiError as e:
        data["ok"] = False
        print(f"indexer-usage: Prowlarr unavailable: {e}", file=sys.stderr)
    acc = sub_accounts(now) if sub_accounts and (cfg.get("subtitles") or cfg.get("apis")) else {}
    if cfg.get("apis"):
        data["apis"], data["apisTitle"] = apis(cfg["apis"], now, acc), APIS_TITLE
    if bazarr and cfg.get("subtitles"):
        try:
            data["subtitles"] = bazarr_usage(cfg["subtitles"], bazarr, sub_state, now, acc)
            data["subtitlesOk"] = True
        except (ApiError, AttributeError) as e:
            data["subtitles"], data["subtitlesOk"] = [], False
            print(f"indexer-usage: Bazarr unavailable: {e}", file=sys.stderr)
    mark_premium(data, premium(cfg, cfg["subscriptions"], local_date(now), acc))
    write(out, data)
    if prom and disk_rows:
        pathlib.Path(prom).parent.mkdir(parents=True, exist_ok=True)
        write(prom, storage_prom(disk_rows, now, nvme(statvfs)))
    return data


def client(config_xml, base, key=None, prefix="/api/v1", header="X-Api-Key"):
    key = key or re.search(r"<ApiKey>([^<]+)</ApiKey>", pathlib.Path(config_xml).read_text()).group(1)

    def get(path):
        try:
            with urllib.request.urlopen(urllib.request.Request(base + prefix + path, headers={header: key}), timeout=20) as r:
                return json.load(r)
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise ApiError(type(e).__name__ + (f" {e.code}" if isinstance(e, urllib.error.HTTPError) else "")) from None
    return get


def main():
    cfg = load_config(os.environ.get("IB_CONFIG", ROOT / "indexer-bar" / "limits.toml"))
    due = due_subscriptions(lambda: fetch_due(os.environ.get("IB_DUE_HOST", DUE_HOST), os.environ.get("IB_DUE_ADDR", DUE_ADDR)),
                            os.environ.get("IB_DUE_CACHE", DUE_CACHE), dt.datetime.now(UTC).timestamp())
    if due is not None:
        cfg["subscriptions"] = cfg["subscriptions"] + due
    out = os.environ.get("IB_OUT", "/srv/appdata/indexer-bar/usage.json")
    try:
        api = client(os.environ.get("IB_PROWLARR_CONFIG", "/srv/appdata/prowlarr/config.xml"), os.environ.get("IB_PROWLARR_URL", "http://127.0.0.1:9696"))
    except (OSError, AttributeError):
        def api(path):
            raise ApiError("no Prowlarr API key")
    try:
        bkey = pathlib.Path(os.environ.get("IB_BAZARR_KEY", ROOT.parent / "Movie-Downloads" / "secrets" / "hook" / "bazarr.apikey")).read_text().strip()
        bazarr = client(None, os.environ.get("IB_BAZARR_URL", "http://127.0.0.1:6767"), key=bkey, prefix="/api", header="X-API-KEY")
    except OSError:
        def bazarr(path):
            raise ApiError("no Bazarr API key")
    secrets = pathlib.Path(os.environ.get("IB_SECRETS", SECRETS))
    fetchers = {}
    try:
        fetchers["subdl"] = (SUBDL_TTL, subdl_fetcher((secrets / "subdl.apikey").read_text().strip()))
    except OSError:
        pass
    try:
        fetchers["opensubtitlescom"] = (OPENSUBS_TTL, opensubs_fetcher(json.loads((secrets / "opensubtitles.json").read_text())))
    except (OSError, ValueError):
        pass
    if "mdblist" in cfg["apis"]:
        try:
            fetchers["mdblist"] = (MDBLIST_TTL, mdblist_fetcher(pathlib.Path(os.environ.get("IB_MDBLIST_KEY", ROOT.parent / "Jellyfin" / "secrets" / "mdblist.apikey")).read_text().strip()))
        except OSError:
            pass
    run(cfg, api, out, dt.datetime.now(UTC).replace(microsecond=0), prom=os.environ.get("IB_STORAGE_PROM", PROM),
        bazarr=bazarr, sub_state=os.environ.get("IB_SUB_STATE", SUB_STATE),
        sub_accounts=lambda now: accounts(fetchers, os.environ.get("IB_ACCOUNT_STATE", ACCOUNT_STATE), now))


if __name__ == "__main__":
    main()
