#!/usr/bin/env python3
"""Lists of the pages "Popular movies" / "Popular shows" (3 tabs each: Popular, Classics & gems, Intriguing; rows built by popular_tabs.py, docs/specs/popular-tabs.md) and the 6 home rows (the Top row of every tab, home-placeholders/popular.js).
Popular tab Top: Netflix's official weekly Top 10 for Switzerland (TSV, matched to TMDB through Seerr), then the next by TMDB popularity in CH. The tab rows are rebuilt one stage per run (Top + services, genres, regions; each cached a week), so a week's refresh is spread over several runs.
Every listed title is shown; one not in the library is requestable only when a suitable release exists: Prowlarr searches (never grabs) on NzbPlanet / NZBgeek (by id) and Knaben (by name), throttled (SEARCH_MAX per run, in priority order: the Top rows, then the first 5 of every row, then the rest), cached (no release: again the next night; found: weekly; owned: never).
Writes the JavaScript Injector entry "Currently popular" (window.HssPopular: the 6 home rows), tabs-<kind>-<tab>.json (the Popular pages, served by the popular backend), the request allow-list (opaque entry ids; the backend accepts nothing else),
lists.json (the TV lists for the trending sync: Top Switzerland, the Top of the other two tabs, the Popular tab's service and genre rows) and details.json (the details overlay of every listed title not owned, by its own opaque id; tmdb_details.py).
The household's own lists (Seerr "Collections" page, /srv/appdata/seerr-collections/lists.json) become lists.json "user" rows with their own search budget; never on the web Popular page.
--user-lists: the own lists published at once from what is cached, no searches (no Netflix fetch, no tab refresh), run again when they changed meanwhile; titles never checked are "pending".
--user-checks: the same, but the own lists' release checks run (daily budget, at least USER_GAP s after the previous checks run). Runs wait for each other (lock).
Never prints API keys. Usage: popular.py [--dry-run] [--user-lists | --user-checks] [--tsv FILE]  (FILE: the Netflix TSV downloaded elsewhere, when netflix.com is unreachable from beefy)"""
import datetime
import fcntl
import io
import json
import os
import pathlib
import re
import secrets
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mdblist  # noqa: E402
import tmdb_details  # noqa: E402

NAME = "Currently popular"
PLUGIN = "JavaScript Injector"
# Placeholder folders of trending.py (Trending items, Trending shows): never owned titles.
TRENDING_PATH = "/config/trending/"
COUNTRY = "CH"
TSV_URL = "https://www.netflix.com/tudum/top10/data/all-weeks-countries.tsv"
SEERR = "http://127.0.0.1:5055"
SEERR_KEY = HERE.parent.parent / "Seerr" / "secrets" / "api-key"
PROWLARR = ("http://127.0.0.1:9696", "/srv/appdata/prowlarr/config.xml")
STATE_FILE = pathlib.Path.home() / ".local" / "state" / "jellyfin-popular.json"
# popular_tabs' cached stages, MDBList ratings and CH providers (kept apart: the state file is saved during the run)
TABS_FILE = pathlib.Path.home() / ".local" / "state" / "jellyfin-popular-tabs.json"
ALLOW_FILE = pathlib.Path("/srv/appdata/jellyfin-popular/allow.json")
PROM_FILE = pathlib.Path.home() / ".local" / "state" / "jellyfin-popular.prom"
OVERRIDES = HERE / "popular-overrides.tsv"
USER_FILE = pathlib.Path("/srv/appdata/seerr-collections/lists.json")
# Movie-Downloads' storage retention (README "Storage retention"): "Leaving soon" and "Left the server" as own lists; written only once deletion is switched on
RETENTION_FILE = pathlib.Path("/home/buntu/.local/state/movie-downloads/retention-lists.json")
LOCK_FILE = STATE_FILE.with_name("jellyfin-popular.lock")
LOCK_WAIT = 2400
USER_SEARCH_MAX = int(os.environ.get("POP_USER_SEARCH_MAX", "150"))
# indexer searches for the own lists per day, all users together; runs of --user-checks at least USER_GAP s apart (changes in between are taken together)
USER_DAILY_MAX = int(os.environ.get("POP_USER_DAILY_MAX", "300"))
USER_GAP = 600
OWNER_OK = re.compile(r"^[\w ,.!?'&()+:-]{1,60}$")
USER_ID = re.compile(r"^user-[a-z0-9-]{1,40}$")
USER_ITEMS = 100
# Streaming services in Switzerland (TMDB watch provider ids, region CH), one row each, in this order.
SERVICES = [(8, "Netflix"), (119, "Prime Video"), (337, "Disney+"), (350, "Apple TV+"), (210, "Sky"), (691, "Play Suisse"), (531, "Paramount+"), (150, "blue TV")]
KINDS = ("movie", "tv")
TABS = ("popular", "classics", "intriguing")
TOP_SIZE = 20
# rows of the TV lists (lists.json): at most this many titles
TV_ROW = 20
SEARCH_MAX = int(os.environ.get("POP_SEARCH_MAX", "300"))
SEARCH_DELAY = float(os.environ.get("POP_SEARCH_DELAY", "2"))
INDEXERS = ["NzbPlanet", "NZBgeek", "Knaben"]
# Runs at 04:39 and 22:20: a title without a release is searched once per night, a found one once a week.
RECHECK_NONE = datetime.timedelta(hours=20)
RECHECK_FOUND = datetime.timedelta(days=7)
# A found release not re-checked for this long (search budget used up) is no longer offered.
FOUND_MAX_AGE = datetime.timedelta(days=14)
# Failures of single titles (Seerr / TMDB) are skipped; more than this share of the titles failing fails the run and keeps the published lists.
FAIL_SHARE = 0.2
FAIL_MIN = 3
FAILURES = (OSError, urllib.error.URLError, ValueError, KeyError, TypeError)
LISTS_TTL = datetime.timedelta(days=7)
DETAILS_TTL = datetime.timedelta(days=7)
# TMDB details fetched per run (3 Seerr calls each), in release-check order; the rest keep their cached details or wait for the next run
DETAILS_MAX = int(os.environ.get("POP_DETAILS_MAX", "1500"))
SAVE_EVERY = 60
POSTER_TTL = datetime.timedelta(days=1)
MIN_GB = {"movie": 1.5, "episode": 0.3, "pack": 1.0}
ANIME_KEYWORD = 210024  # TMDB keyword "anime": Seerr adds such a series with its anime profile and folder
SEASON_RE = re.compile(r"\b(?:season|series|staffel)\s+(\d+)\b", re.I)
BAD = {"cam", "camrip", "hdcam", "ts", "hdts", "telesync", "tc", "hdtc", "telecine", "scr", "screener", "dvdscr", "workprint"}
LANG_TOKENS = {"german": "de", "deutsch": "de", "french": "fr", "vff": "fr", "vf": "fr", "truefrench": "fr", "italian": "it", "ita": "it", "spanish": "es", "esp": "es",
               "latino": "es", "castellano": "es", "hindi": "hi", "russian": "ru", "rus": "ru", "polish": "pl", "dutch": "nl", "turkish": "tr", "portuguese": "pt",
               "english": "en", "eng": "en"}
MULTI = {"dl", "dual", "multi", "2audio", "dualaudio"}


def norm(text):
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower().replace("&", " and ")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def title_key(text):
    """Case and spacing folded only: titles that differ in accents or punctuation stay apart."""
    return " ".join(unicodedata.normalize("NFC", str(text or "")).casefold().split())


def ref(kind, tmdb, season):
    return f"movie/{tmdb}" if kind == "movie" else f"tv/{tmdb}/s{season}"


def parse_week(lines, country):
    """Rows of the newest week of `country`: {week, movie: [...], tv: [...]}, entries {rank, title, season (Netflix season title or None)}."""
    rows, head = [], None
    for line in lines:
        cols = line.rstrip("\r\n").split("\t")
        if head is None:
            head = {c: i for i, c in enumerate(cols)}
            continue
        if len(cols) >= len(head) and cols[head["country_iso2"]] == country:
            rows.append(cols)
    if not rows:
        return None
    week = max(r[head["week"]] for r in rows)
    out = {"week": week, "movie": [], "tv": []}
    for r in rows:
        if r[head["week"]] == week:
            season = r[head["season_title"]]
            out["movie" if r[head["category"]] == "Films" else "tv"].append(
                {"rank": int(r[head["weekly_rank"]]), "title": r[head["show_title"]], "season": None if season in ("", "N/A") else season})
    return merge_week(out)


def merge_week(week):
    """Netflix ranks each season of a show on its own: keeps a title once at its best rank (its season) and closes the ranks up."""
    for kind in ("movie", "tv"):
        seen, kept = set(), []
        for e in sorted(week[kind], key=lambda e: e["rank"]):
            if title_key(e["title"]) not in seen:
                seen.add(title_key(e["title"]))
                kept.append({**e, "rank": len(kept) + 1})
        week[kind] = kept
    return week


def due_week(now):
    """The newest Netflix week (ending Sunday) that should be out: Netflix publishes it on the Tuesday after."""
    day = now.date() - datetime.timedelta(days=2)
    return (day - datetime.timedelta(days=(day.weekday() + 1) % 7)).isoformat()


def load_overrides(text):
    out = {}
    for line in text.splitlines():
        if line.strip() and not line.startswith("#"):
            kind, title, tmdb = line.split("\t")[:3]
            out[(kind.strip(), norm(title))] = int(tmdb)
    return out


def pick(title, results, kind):
    want = norm(title)
    names = ("title", "originalTitle") if kind == "movie" else ("name", "originalName")
    hits = [r for r in results if r.get("mediaType") == kind and want in {norm(r.get(n)) for n in names}]
    return max(hits, key=lambda r: r.get("popularity") or 0) if hits else None


def season_number(show, season_title, seasons, today):
    regular = [s for s in seasons or [] if (s.get("seasonNumber") or 0) > 0]
    if not regular:
        return None
    if season_title:
        m = SEASON_RE.search(season_title)
        if m:
            n = int(m.group(1))
            return n if any(s["seasonNumber"] == n for s in regular) else None
        rest = re.sub(r"^\s*" + re.escape(show) + r"\s*[:\-–]\s*", "", season_title, flags=re.I)
        for s in regular:
            if norm(s.get("name")) in (norm(season_title), norm(rest)):
                return s["seasonNumber"]
        if len(regular) == 1:
            return regular[0]["seasonNumber"]
    aired = [s for s in regular if s.get("airDate") and s["airDate"] <= today]
    return max(aired or regular, key=lambda s: s["seasonNumber"])["seasonNumber"]


def offered_seasons(seasons, today, listed=None):
    """[[season, episodes], ...] a series card offers: regular seasons with episodes, aired (no air date before the latest aired one counts as aired), plus the listed season."""
    regular = [s for s in seasons or [] if (s.get("seasonNumber") or 0) > 0 and s.get("episodeCount")]
    aired = [s["seasonNumber"] for s in seasons or [] if s.get("airDate") and s["airDate"] <= today]
    last = max(aired, default=0)
    return [[s["seasonNumber"], s["episodeCount"]] for s in sorted(regular, key=lambda s: s["seasonNumber"])
            if (s["airDate"] <= today if s.get("airDate") else s["seasonNumber"] < last) or s["seasonNumber"] == listed]


def _names_it(tokens, title, year, kind, season):
    want = norm(title).split()
    if tokens[:len(want)] != want:
        return False
    rest = tokens[len(want):]
    if kind == "movie":
        return bool(rest) and rest[0].isdigit() and len(rest[0]) == 4 and year is not None and abs(int(rest[0]) - year) <= 1
    i = 0
    while i < 2 and i < len(rest) and ((rest[i].isdigit() and len(rest[i]) == 4) or (len(rest[i]) == 2 and rest[i].isalpha())):
        i += 1
    return i < len(rest) and re.fullmatch(rf"s0*{season}(e\d+)*", rest[i]) is not None


def suitable(r, kind, lang, title, year, season, text):
    """The release's resolution ("2160p" / "1080p") when it fits the library rules (1080p or better, no cam/TS, plausible size, no dub without the original audio, a seeder), else None.
    text: found by name, so the name must start with the title (+ year / season)."""
    tokens = norm(r.get("title")).split()
    words = set(tokens)
    res = "2160p" if words & {"2160p", "4k", "uhd"} else "1080p" if "1080p" in words else None
    if not res or words & BAD:
        return None
    langs = {LANG_TOKENS[w] for w in words if w in LANG_TOKENS}
    if langs and lang not in langs and not words & MULTI and "dual audio" not in " ".join(tokens):
        return None
    episode = kind == "tv" and any(re.fullmatch(r"s\d+e\d+", w) for w in words)
    size = (r.get("size") or 0) / 1e9
    if size < MIN_GB["movie" if kind == "movie" else "episode" if episode else "pack"]:
        return None
    if r.get("protocol") == "torrent" and (r.get("seeders") or 0) < 1:
        return None
    if text and not _names_it(tokens, title, year, kind, season):
        return None
    return res


def best(results, kind, lang, title, year, season, text):
    found = {suitable(r, kind, lang, title, year, season, text) for r in results or []} - {None}
    return "2160p" if "2160p" in found else "1080p" if found else None


def read_user_lists(path):
    """The own lists of the Seerr Collections page: [{id, name, owner, query, items: [(kind, tmdb)]}], odd entries left out; None when the file is missing or unreadable (only a valid file can remove lists)."""
    try:
        data = json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("lists"), list):
        return None
    out = []
    for l in data["lists"]:
        if not isinstance(l, dict) or not isinstance(l.get("id"), str) or not USER_ID.match(l["id"]) or any(l["id"] == o["id"] for o in out):
            continue
        name = " ".join(str(l.get("name") or "").split())[:60] if isinstance(l.get("name"), str) else ""
        if not name:
            continue
        items = []
        for i in l.get("items") or []:
            if isinstance(i, dict) and i.get("k") in ("movie", "tv") and isinstance(i.get("id"), int) and not isinstance(i.get("id"), bool) and i["id"] > 0 and (i["k"], i["id"]) not in items:
                items.append((i["k"], i["id"]))
        owner = l.get("ownerName") if isinstance(l.get("ownerName"), str) and OWNER_OK.match(l["ownerName"]) else ""
        out.append({"id": l["id"], "name": name, "owner": owner, "query": str(l.get("query") or "")[:300], "items": items[:USER_ITEMS]})
    return out


class Busy(Exception):
    pass


def run_lock(path, wait):
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a")
    deadline = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except BlockingIOError:
            if time.monotonic() >= deadline:
                f.close()
                raise Busy
            time.sleep(min(1.0, max(0.01, deadline - time.monotonic())))


def file_stamp(path):
    try:
        st = os.stat(path)
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def check_due(cache, now):
    if not cache:
        return True
    age = now - datetime.datetime.fromisoformat(cache["at"])
    return age >= (RECHECK_FOUND if cache.get("res") else RECHECK_NONE)


def script(data):
    return "window.HssPopular = " + json.dumps(data, ensure_ascii=False, sort_keys=True).replace("</", "<\\/") + ";\n"


def upsert(config, source):
    from importlib import util
    spec = util.spec_from_file_location("tracker_link", HERE / "tracker-link.py")
    tl = util.module_from_spec(spec)
    spec.loader.exec_module(tl)
    return tl.upsert_script(config, NAME, source)


def _key(path):
    return re.search(r"<ApiKey>([^<]+)</ApiKey>", pathlib.Path(path).read_text()).group(1)


class Io:
    """Everything that leaves the script; tests use a fake."""

    def tsv(self, known):
        """(lines or None when Last-Modified is still `known`, Last-Modified). ~33 MB without conditional GET support: the body is read only when it changed."""
        resp = urllib.request.urlopen(urllib.request.Request(TSV_URL, headers={"User-Agent": "Mozilla/5.0 (holy-grail popular)"}), timeout=60)
        lm = resp.headers.get("Last-Modified")
        if known and lm == known:
            resp.close()
            return None, lm
        with resp:
            return io.TextIOWrapper(resp, encoding="utf-8").read().splitlines(), lm

    def seerr(self, path):
        req = urllib.request.Request(SEERR + path, headers={"X-Api-Key": SEERR_KEY.read_text().strip()})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())

    def _prowlarr(self, path):
        req = urllib.request.Request(PROWLARR[0] + path, headers={"X-Api-Key": _key(PROWLARR[1])})
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read())

    def indexers(self):
        return {i["name"]: i["id"] for i in self._prowlarr("/api/v1/indexer") if i.get("enable")}

    def search(self, params):
        return self._prowlarr("/api/v1/search?" + urllib.parse.urlencode(params))

    def owned(self):
        import jellyfin_api
        items = jellyfin_api.api("GET", "/Items?Recursive=true&IncludeItemTypes=Movie,Series&CollapseBoxSetItems=false&Fields=ProviderIds,Path&EnableImages=false&EnableUserData=false")["Items"]
        return {("movie/" if i["Type"] == "Movie" else "tv/") + i["ProviderIds"]["Tmdb"]: i["Id"] for i in items
                if (i.get("ProviderIds") or {}).get("Tmdb") and not (i.get("Path") or "").startswith(TRENDING_PATH)}

    def _plugin_path(self):
        import jellyfin_api
        pid = next(p["Id"] for p in jellyfin_api.api("GET", "/Plugins") if p["Name"] == PLUGIN)
        return jellyfin_api, f"/Plugins/{pid}/Configuration"

    def injector_get(self):
        ja, path = self._plugin_path()
        return ja.api("GET", path)

    def injector_put(self, config):
        ja, path = self._plugin_path()
        ja.api("POST", path, config)

    def injector_lock(self):
        import jellyfin_api
        return jellyfin_api.injector_lock()

    def mdblist(self, method, path, body=None):
        return mdblist.http(method, path, body)


def load_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def save_json(path, data, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False))
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def fresh(entry, ttl, now):
    return entry and now - datetime.datetime.fromisoformat(entry["at"]) < ttl


def follow_poster(io_, d, kind, tmdb, now):
    """Cached details keep TMDB's current primary poster (en): checked once per POSTER_TTL, one Seerr call; a failed check keeps the cached one."""
    if now - datetime.datetime.fromisoformat(d.get("posterAt") or d["at"]) < POSTER_TTL:
        return d
    try:
        poster = tmdb_details._img(io_.seerr(f"/api/v1/{kind}/{int(tmdb)}?language=en").get("posterPath"))
    except tmdb_details.FAILURES:
        return d
    d["posterAt"] = now.isoformat(timespec="seconds")
    if poster and poster != d.get("poster"):
        p = d["info"]["p"]
        if d.get("posterDe") == d.get("poster"):
            d["posterDe"] = p["de"] = poster
        d["poster"] = p["en"] = poster
    return d


def details_fresh(d, kind, now):
    return bool(fresh(d, DETAILS_TTL, now)) and "info" in d and (kind != "tv" or ("subs" in d and "anime" in d))


def details(io_, state, kind, tmdb, now):
    key = f"{kind}/{tmdb}"
    d = state.setdefault("details", {}).get(key)
    if details_fresh(d, kind, now):
        return follow_poster(io_, d, kind, tmdb, now)
    en, info = tmdb_details.fetch(io_.seerr, kind, tmdb)
    de = {"title": info["t"]["de"], "posterPath": info["p"]["de"]}
    ext = en.get("externalIds") or {}
    title = en.get("title") or en.get("name") or ""
    d = {"at": now.isoformat(timespec="seconds"), "title": title, "de": de.get("title") or de.get("name") or title,
         "poster": en.get("posterPath"), "posterDe": de.get("posterPath") or en.get("posterPath"), "lang": en.get("originalLanguage"),
         "year": int((en.get("releaseDate") or en.get("firstAirDate") or "0")[:4] or 0) or None,
         "imdb": en.get("imdbId") or ext.get("imdbId"), "tvdb": ext.get("tvdbId"),
         "seasons": [{"seasonNumber": s.get("seasonNumber"), "name": s.get("name"), "airDate": s.get("airDate"), "episodeCount": s.get("episodeCount")} for s in en.get("seasons") or []], "info": info}
    if kind == "tv":
        d["anime"] = any(isinstance(k, dict) and k.get("id") == ANIME_KEYWORD for k in en.get("keywords") or [])
        d["subs"] = sorted({w.get("iso_3166_1") for w in en.get("watchProviders") or [] if isinstance(w, dict) and w.get("flatrate") and isinstance(w.get("iso_3166_1"), str)})
    state["details"][key] = d
    return d


def search_plan(kind, d, season, ix):
    plan = []
    if kind == "movie":
        if d.get("imdb"):
            plan += [(ix.get(n), {"query": "{ImdbId:%s}" % d["imdb"], "type": "movie", "categories": "2000"}, False) for n in INDEXERS[:2]]
        plan.append((ix.get(INDEXERS[2]), {"query": f"{d['title']} {d.get('year') or ''}".strip(), "type": "search", "categories": "2000"}, True))
    else:
        if d.get("tvdb"):
            plan += [(ix.get(n), {"query": "{TvdbId:%s}{Season:%s}" % (d["tvdb"], season), "type": "tvsearch", "categories": "5000"}, False) for n in INDEXERS[:2]]
        plan.append((ix.get(INDEXERS[2]), {"query": f"{d['title']} S{season:02d}", "type": "search", "categories": "5000"}, True))
    return [(i, p, t) for i, p, t in plan if i is not None]


class Budget(Exception):
    pass


def check(io_, kind, d, season, ix, budget, sleep):
    for ixid, params, text in search_plan(kind, d, season, ix):
        if budget[0] <= 0:
            raise Budget
        budget[0] -= 1
        try:
            results = io_.search(dict(params, indexerIds=ixid))
        except (OSError, urllib.error.URLError, ValueError):
            results = []
        sleep(SEARCH_DELAY)
        res = best(results, kind, d.get("lang"), d["title"], d.get("year"), season, text)
        if res:
            return res
    return None


def write_prom(path, now, ok, stats):
    lines = ["# TYPE jf_popular_last_run_timestamp_seconds gauge", f"jf_popular_last_run_timestamp_seconds {now.timestamp():.0f}",
             "# TYPE jf_popular_last_run_success gauge", f"jf_popular_last_run_success {1 if ok else 0}",
             "# TYPE jf_popular_errors gauge", f"jf_popular_errors {stats.get('errors', 0)}"]
    if ok:
        lines += ["# TYPE jf_popular_items gauge"] + [f'jf_popular_items{{list="{k}"}} {n}' for k, (n, _) in stats["lists"].items()]
        lines += ["# TYPE jf_popular_items_available gauge"] + [f'jf_popular_items_available{{list="{k}"}} {a}' for k, (_, a) in stats["lists"].items()]
        lines += ["# TYPE jf_popular_searches_total gauge", f"jf_popular_searches_total {stats['searches']}"]
    if "mdblist" in stats:
        used, limit = stats["mdblist"]
        lines += ["# TYPE jf_popular_mdblist_requests gauge", f"jf_popular_mdblist_requests {used}", "# TYPE jf_popular_mdblist_limit gauge", f"jf_popular_mdblist_limit {limit}"]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def main(argv, io_=None, now=None, state_file=STATE_FILE, overrides_file=OVERRIDES, out=sys.stdout, sleep=time.sleep, allow_file=ALLOW_FILE, prom_file=PROM_FILE,
         user_file=None, lock_file=None, tabs_build=None, tabs_file=None):
    """tabs_build(stage) -> {kind: {tab: [row]}} replaces popular_tabs' builder (tests)."""
    now = now or datetime.datetime.now()
    user_file = USER_FILE if user_file is None else user_file
    args = list(argv)
    if "--tsv" in args:
        i = args.index("--tsv")
        args = args[:i] + args[i + 2:] if i + 1 < len(args) else ["--tsv"]
    if any(a not in ("--dry-run", "--user-lists", "--user-checks") for a in args):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        lock = run_lock(LOCK_FILE if lock_file is None else lock_file, LOCK_WAIT)
    except Busy:
        print(f"another run still busy after {LOCK_WAIT} s, nothing done", file=out)
        return 1
    fixed = now
    with lock:
        for again in (False, True):
            if "--user-checks" in argv:
                last = load_json(state_file).get("userRun")
                wait = USER_GAP - (now - datetime.datetime.fromisoformat(last)).total_seconds() if last else 0
                if wait > 0:
                    print(f"last own-list run {USER_GAP - wait:.0f} s ago, waiting {wait:.0f} s", file=out)
                    sleep(wait)
                    now = fixed or datetime.datetime.now()
            before = file_stamp(user_file)
            code = main_once(argv, io_, now, state_file, overrides_file, out, sleep, allow_file, prom_file, user_file, tabs_build, tabs_file)
            if again or code != 0 or not ({"--user-lists", "--user-checks"} & set(argv)) or file_stamp(user_file) == before:
                return code
            print("own lists changed during the run, once more", file=out)


def main_once(argv, io_, now, state_file, overrides_file, out, sleep, allow_file, prom_file, user_file, tabs_build=None, tabs_file=None):
    stats = {}
    try:
        code = run(argv, io_, now, state_file, overrides_file, out, sleep, allow_file, stats, user_file, tabs_build, tabs_file)
    except BaseException:
        if "--dry-run" not in argv:
            write_prom(prom_file, now, False, stats)
        raise
    if code == 0 and "lists" in stats:
        write_prom(prom_file, now, True, stats)
    elif code == 1 and "--dry-run" not in argv:
        write_prom(prom_file, now, False, stats)
    return code


def service_id(row):
    return int(row["id"].rsplit("-", 1)[1]) if row["type"] == "service" else None


def run(argv, io_, now, state_file, overrides_file, out, sleep, allow_file, stats, user_file=None, tabs_build=None, tabs_file=None):
    import popular_tabs as pt
    args = list(argv)
    tsv_file = None
    if "--tsv" in args:
        i = args.index("--tsv")
        if i + 1 >= len(args):
            print(__doc__.strip(), file=sys.stderr)
            return 2
        tsv_file = pathlib.Path(args.pop(i + 1))
        args.pop(i)
    if any(a not in ("--dry-run", "--user-lists", "--user-checks") for a in args):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    dry = "--dry-run" in args
    user_only = "--user-lists" in args or "--user-checks" in args
    publish_only = "--user-lists" in args
    io_ = io_ or Io()
    tabs_file = TABS_FILE if tabs_file is None else tabs_file
    stamp = now.isoformat(timespec="seconds")
    today = now.date().isoformat()

    def say(msg):
        print(msg, file=out)

    state = load_json(state_file)
    # replaced by the tabs (2026-11-30): the old service and genre rows and the suggestion lists
    for gone in ("lists", "suggest"):
        state.pop(gone, None)
    (state.get("mdblist") or {}).pop("ratings", None)
    overrides = load_overrides(overrides_file.read_text()) if overrides_file.exists() else {}
    saved = [time.monotonic()]

    def checkpoint():
        if not dry and time.monotonic() - saved[0] >= SAVE_EVERY:
            save_json(state_file, state)
            saved[0] = time.monotonic()

    top = state.get("top")
    if not user_only and (tsv_file or not top or (top.get("week") or "") < due_week(now)):
        try:
            lines, lm = (tsv_file.read_text().splitlines(), f"file {tsv_file.name}") if tsv_file else io_.tsv((state.get("tsv") or {}).get("lastModified"))
            parsed = parse_week(lines, COUNTRY) if lines is not None else None
            if parsed:
                top, state["tsv"] = parsed, {"lastModified": lm}
                say(f"Netflix {COUNTRY}: week {top['week']}")
            elif lines is None:
                say(f"Netflix list unchanged, week {top and top['week']} (due {due_week(now)})")
        except (OSError, urllib.error.URLError, ValueError) as e:
            say(f"Netflix list not fetched: {e}")
    state["top"] = merge_week(top) if top else {"week": None, "movie": [], "tv": []}

    tried, failed = set(), {}

    def failure(key, e):
        if key not in failed:
            failed[key] = type(e).__name__
            say(f"{key}: skipped this run ({type(e).__name__})")

    def mdblist_account():
        try:
            return mdblist.account(io_.mdblist)
        except FAILURES as e:
            say(f"MDBList account not read ({type(e).__name__}): own count")
            return None

    ts = load_json(tabs_file)
    counter = state.setdefault("mdblist", {})
    if not dry and not user_only:
        builder = tabs_build
        if builder is None:
            ratings = pt.Ratings(io_.mdblist, counter, ts.setdefault("ratings", {}), now)
            acc = mdblist_account()
            if acc:
                counter["n"] = max(counter["n"], acc[0])
            builder = pt.stage_builder(io_.seerr, ratings, pt.Providers(io_.seerr, ts.setdefault("providers", {}), now), {}, now)
        try:
            say(pt.refresh(ts, builder, now))
        except FAILURES as e:
            failure("tabs", e)
        save_json(tabs_file, ts)
        stats["mdblist"] = mdblist_account() or (counter.get("n", 0), mdblist.PLAN_LIMIT)
    tab_rows = pt.lists(ts)

    logos = state.get("logos")
    if not user_only and not fresh(logos, LISTS_TTL, now):
        try:
            logos = state["logos"] = {"at": stamp, "ids": {str(p["id"]): p.get("logoPath") for p in io_.seerr(f"/api/v1/watchproviders/movies?watchRegion={COUNTRY}")}}
        except FAILURES as e:
            failure("logos", e)
    logos = (logos or {}).get("ids") or {}

    owned = io_.owned()
    cache = state.setdefault("checks", {})
    ix = io_.indexers() if not dry else {}
    budget = [SEARCH_MAX]
    dbudget = [DETAILS_MAX]

    def status(r):
        kind, tmdb = r.split("/")[:2]
        if f"{kind}/{tmdb}" in owned:
            return "owned"
        c = cache.get(r)
        if not c:
            return None
        if c.get("res") and now - datetime.datetime.fromisoformat(c["at"]) > FOUND_MAX_AGE:
            return None
        return c.get("res") or "none"

    def safe_details(kind, tmdb):
        key = f"{kind}/{tmdb}"
        cached = state.setdefault("details", {}).get(key)
        if key in failed:
            return cached
        if not details_fresh(cached, kind, now):
            if dbudget[0] <= 0:
                return cached
            dbudget[0] -= 1
        tried.add(key)
        try:
            return details(io_, state, kind, tmdb, now)
        except FAILURES as e:
            failure(key, e)
            return cached

    def candidate(kind, tmdb, season_title=None, show=None):
        d = safe_details(kind, tmdb)
        if d is None:
            return None
        season = season_number(show or d["title"], season_title, d["seasons"], today) if kind == "tv" else None
        if kind == "tv" and not season:
            return None
        return {"kind": kind, "tmdb": tmdb, "season": season, "ref": ref(kind, tmdb, season), "d": d}

    memo = {}

    def cand(kind, tmdb):
        if (kind, tmdb) not in memo:
            memo[(kind, tmdb)] = candidate(kind, tmdb)
        return memo[(kind, tmdb)]

    def fill(cands, label, budget=budget, search=True):
        """Checks the release of every candidate that is due (search False: only what is cached)."""
        for c in cands:
            st = status(c["ref"])
            if st is None or (st == "none" and check_due(cache.get(c["ref"]), now)) or (st in ("1080p", "2160p") and check_due(cache.get(c["ref"]), now)):
                if not search:
                    continue
                if dry:
                    say(f"{label}: {c['ref']} {c['d']['title']!r}: unchecked")
                    continue
                try:
                    res = check(io_, c["kind"], c["d"], c["season"], ix, budget, sleep)
                except Budget:
                    continue
                cache[c["ref"]] = {"res": res, "at": stamp}
                say(f"{label}: {c['ref']} {c['d']['title']!r}: {res or 'no suitable release'}")
                checkpoint()

    netflix = {}
    for kind in KINDS:
        cands = []
        for e in state["top"][kind]:
            tmdb = overrides.get((kind, norm(e["title"])))
            mkey = f"{kind}|{title_key(e['title'])}"
            tmdb = tmdb or state.setdefault("matches", {}).get(mkey)
            if not tmdb:
                q = urllib.parse.quote(e["title"], safe="")
                tried.add(mkey)
                try:
                    h = pick(e["title"], io_.seerr(f"/api/v1/search?query={q}&page=1&language=en").get("results") or [], kind)
                except FAILURES as err:
                    failure(mkey, err)
                    h = None
                if h:
                    tmdb = state["matches"][mkey] = h["id"]
            c = candidate(kind, tmdb, e.get("season"), e["title"]) if tmdb else None
            if c is None:
                say(f"Netflix {kind} {e['rank']} {e['title']!r}: no match, left out")
                continue
            cands.append(c)
        netflix[kind] = cands
    checkpoint()

    def tab_row(kind, tab, typ):
        return next((r for r in tab_rows[kind][tab] if r["type"] == typ), None)

    def top_ids(kind, tab):
        r = tab_row(kind, tab, "top")
        ids = (r or {}).get("ids") or []
        if tab == "popular":
            nf = {c["tmdb"] for c in netflix[kind]}
            ids = [i for i in ids if i not in nf]
        return ids

    rest = [(kind, tab, r) for kind in KINDS for tab in TABS for r in tab_rows[kind][tab] if r["type"] != "top"]
    tops_ids = [[(kind, i) for i in top_ids(kind, tab)] for kind in KINDS for tab in TABS]
    rest_ids = [[(kind, i) for i in r["ids"]] for kind, _, r in rest]
    for kind, tmdb in pt.check_order([tops_ids, [r[:5] for r in rest_ids], rest_ids]):
        cand(kind, tmdb)

    tops = {}
    for kind in KINDS:
        for tab in TABS:
            found = [c for c in (cand(kind, i) for i in top_ids(kind, tab)) if c]
            tops[(kind, tab)] = ((netflix[kind] if tab == "popular" else []) + found)[:TOP_SIZE]
    rest_cands = [[c for c in (cand(kind, i) for i in r["ids"]) if c] for kind, _, r in rest]
    order = pt.check_order([list(tops.values()), [r[:5] for r in rest_cands], rest_cands], key=lambda c: c["ref"])
    fill(order, "lists", search=not user_only)

    user_lists = read_user_lists(user_file) if user_file else []
    if user_lists is None:
        prev = load_json(allow_file.with_name("lists.json")).get("user") or []
        user_lists = [{"id": r["id"], "name": r["name"]["en"], "owner": r.get("owner") or "", "query": r.get("query") or "", "items": [(i["k"], i["id"]) for i in r.get("items") or [] if i.get("id")]}
                      for r in prev if isinstance(r, dict) and r.get("id")]
        say(f"own lists unreadable ({user_file}): the {len(user_lists)} published ones kept")
    user_lists = user_lists + [r for r in read_user_lists(RETENTION_FILE) or [] if r["id"].startswith("user-retention-") and all(r["id"] != u["id"] for u in user_lists)]
    user_cands = {ul["id"]: [c for c in (cand(k, t) for k, t in ul["items"]) if c] for ul in user_lists}
    seen, todo = set(), []
    for c in [c for cs in user_cands.values() for c in cs]:
        if c["ref"] not in seen:
            seen.add(c["ref"])
            todo.append(c)
    todo.sort(key=lambda c: c["ref"] in cache)
    used = state.get("userSearches") if (state.get("userSearches") or {}).get("day") == today else {"day": today, "n": 0}
    ubudget = [max(0, min(USER_SEARCH_MAX, USER_DAILY_MAX - used["n"]))]
    start = ubudget[0]
    fill(todo, "own lists", budget=ubudget, search=not publish_only)
    if not dry:
        state["userSearches"] = {"day": today, "n": used["n"] + start - ubudget[0]}
        if "--user-checks" in args:
            state["userRun"] = stamp
        save_json(state_file, state)

    every = [c for cs in list(tops.values()) + rest_cands + list(user_cands.values()) for c in cs]
    tokens = state.setdefault("tokens", {})
    allow = {}
    details_file = allow_file.with_name("details.json")
    infos = {}
    for c in every:
        if status(c["ref"]) != "owned" and c["d"].get("info"):
            infos[f"{c['kind']}/{c['tmdb']}"] = c["d"]["info"]
    dtokens = tmdb_details.assign(details_file, infos)

    def item(c, rank):
        st = status(c["ref"])
        d = c["d"]
        checked = (cache.get(c["ref"]) or {}).get("at")
        it = {"k": c["kind"], "id": c["tmdb"], "s": c["season"], "r": rank, "y": d.get("year"), "t": {"en": d["title"], "de": d["de"]},
              "p": {"en": d.get("poster"), "de": d.get("posterDe")}, "o": st == "owned", "f": st if st in ("1080p", "2160p") else None,
              "c": checked[:10] if checked else None}
        it["n"] = not it["o"] and not it["f"]
        if not it["o"] and f"{c['kind']}/{c['tmdb']}" in dtokens:
            it["d"] = dtokens[f"{c['kind']}/{c['tmdb']}"]
        if it["f"] and not it["o"]:
            tok = tokens.get(c["ref"]) or secrets.token_urlsafe(18)
            tokens[c["ref"]] = it["x"] = tok
            allow[tok] = {"kind": c["kind"], "tmdb": c["tmdb"], "season": c["season"], "title": d["title"], "res": it["f"], "ref": c["ref"]}
            if c["kind"] == "tv":
                it["ss"] = offered_seasons(d["seasons"], today, c["season"])
                allow[tok].update(seasons=it["ss"], tvdb=d.get("tvdb"), anime=bool(d.get("anime")))
        elif it["o"] and c["kind"] == "tv":
            # "More seasons" of a series in the library: web season choice only (no x, so never the TV / Moonfin request paths)
            ss = offered_seasons(d["seasons"], today, c["season"])
            if ss:
                tok = tokens.get(c["ref"]) or secrets.token_urlsafe(18)
                tokens[c["ref"]] = it["m"] = tok
                it["ss"] = ss
                allow[tok] = {"kind": "tv", "tmdb": c["tmdb"], "season": c["season"], "title": d["title"], "res": None, "ref": c["ref"], "owned": True,
                              "seasons": ss, "tvdb": d.get("tvdb"), "anime": bool(d.get("anime"))}
        return it

    def name(kind, tab):
        r = tab_row(kind, tab, "top")
        en, de = (r["en"], r["de"]) if r else pt.TOP_NAMES[tab]
        return {"en": en, "de": de}

    def items(cands, ranked=True):
        return [item(c, i if ranked else None) for i, c in enumerate(cands, 1)]

    home_rows = [{"id": f"tab-{tab}-{kind}-top", "kind": kind, "tab": tab, "type": "top", "name": name(kind, tab), "items": items(tops[(kind, tab)])} for kind in KINDS for tab in TABS]
    data = {"week": state["top"].get("week"), "lists": max([(ts.get("tabs") or {}).get(s, {}).get("at") or "" for s in pt.STAGES]) or None, "rows": home_rows}

    pages = {}
    by_row = {}
    for (kind, tab, r), cands in zip(rest, rest_cands):
        by_row[r["id"]] = cands
    for kind in KINDS:
        for tab in TABS:
            rows, table = [], {}
            listed = [(f"tab-{tab}-{kind}-top", "top", name(kind, tab), True, tops[(kind, tab)])]
            listed += [(r["id"], r["type"], {"en": r["en"], "de": r["de"]}, r["ranked"], by_row[r["id"]]) for r in tab_rows[kind][tab] if r["type"] != "top"]
            for rid, typ, nm, ranked, cands in listed:
                for c in cands:
                    table.setdefault(c["ref"], {k: v for k, v in item(c, None).items() if k != "r"})
                rows.append({"id": rid, "type": typ, "name": nm, "logo": logos.get(str(service_id({"id": rid, "type": typ}))), "ranked": ranked, "keys": [c["ref"] for c in cands]})
            pages[(kind, tab)] = {"updated": stamp, "kind": kind, "tab": tab, "rows": rows, "items": table}

    tv_rows = [dict(next(r for r in home_rows if r["id"] == f"tab-{tab}-{kind}-top"), id=f"top-{tab}-{kind}", ranked=True, logo=None) for kind in KINDS for tab in TABS[1:]]
    for typ in ("service", "genre"):
        for kind in KINDS:
            for r in tab_rows[kind]["popular"]:
                if r["type"] == typ:
                    tv_rows.append({"id": f"{typ}-{r['id'].rsplit('-', 1)[1]}-{kind}", "kind": kind, "type": typ, "ranked": r["ranked"], "name": {"en": r["en"], "de": r["de"]},
                                    "logo": logos.get(str(service_id(r))), "items": items(by_row[r["id"]][:TV_ROW])})
    tv_rows = [{k: v for k, v in r.items() if k != "tab"} for r in tv_rows if r["items"]]
    tv = {"week": data["week"], "lists": data["lists"], "home": {"movies": home_rows[0]["items"], "shows": home_rows[len(TABS)]["items"]}, "rows": tv_rows}
    user_rows = [{"id": ul["id"], "kind": "mixed", "type": "user", "name": {"en": ul["name"], "de": ul["name"]}, "logo": None, "owner": ul["owner"], "query": ul["query"],
                  "items": items(user_cands[ul["id"]])} for ul in user_lists]
    say(f"home: " + ", ".join(f"{r['id']} {len(r['items'])}" for r in home_rows) + f"; tabs: {sum(len(p['rows']) for p in pages.values())} rows, {len({c['ref'] for c in every})} titles; "
        f"own lists {len(user_rows)}; searches {SEARCH_MAX - budget[0]}; details fetched {DETAILS_MAX - dbudget[0]}")
    stats["errors"] = len(failed)
    if dry:
        return 0
    if len(failed) > max(FAIL_MIN, int(len(tried) * FAIL_SHARE)):
        say(f"{len(failed)} of {len(tried)} lookups failed: published lists kept")
        save_json(state_file, state)
        return 1
    avail = lambda its: sum(1 for i in its if i["o"] or i["f"])
    stats["lists"] = {"home-movies": (len(tv["home"]["movies"]), avail(tv["home"]["movies"])), "home-shows": (len(tv["home"]["shows"]), avail(tv["home"]["shows"]))}
    for p in pages.values():
        for r in p["rows"]:
            stats["lists"][r["id"]] = (len(r["keys"]), avail([p["items"][k] for k in r["keys"]]))
    stats["searches"] = SEARCH_MAX - budget[0]
    for r in [r for r in list(tokens) if r not in {e["ref"] for e in allow.values()}]:
        del tokens[r]
    source = script(data)
    with io_.injector_lock():
        config = io_.injector_get()
        current = next((s for s in config.get("CustomJavaScripts") or [] if s.get("Name") == NAME), None)
        if not current or current.get("Script") != source or not current.get("Enabled") or not current.get("RequiresAuthentication"):
            io_.injector_put(upsert(config, source))
            say(f"upserted {NAME}")
    save_json(allow_file, {"updated": stamp, "entries": allow}, 0o644)
    for (kind, tab), page in pages.items():
        save_json(allow_file.with_name(f"tabs-{kind}-{tab}.json"), page, 0o644)
    save_json(allow_file.with_name("lists.json"), {"updated": stamp, **tv, "user": user_rows}, 0o644)
    tmdb_details.write_sidecar(details_file, stamp, infos, dtokens)
    save_json(state_file, state)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
