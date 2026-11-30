#!/usr/bin/env python3
"""Rows of the three tabs of "Popular movies" / "Popular shows" (docs/specs/popular-tabs.md): Popular, Classics & gems, Intriguing, each for films and series.
Per tab: Top (20, ranked), one row per streaming service (20, ranked), genre rows and region rows (40 each, unique among their kind of row, shuffled stable for the ISO week, hidden below MIN_SHOWN).
Popular: what streams flatrate in CH on one of the services, by TMDB popularity (Seerr discover, watch region CH); Top = Netflix CH Top 10 (popular.py's list and matches, read only) then the next by popularity.
Classics & gems / Intriguing: a TMDB candidate pool (Seerr discover, at least PREFILTER TMDB votes) rated by IMDb through MDBList batch lookups, ordered by weighted rating; service rows = tab titles streaming flatrate on that service in CH.
Intriguing = released in the last 3 years (series: last aired episode, from Seerr details); Classics & gems = released at least 3 years ago (series: first air date) minus every Intriguing title.
Refresh in stages (services = Top + services, genres, regions), one stage per run, each cached in state["tabs"] for STAGE_TTL; MDBList requests count against mdblist's daily cap (state["mdblist"]).
Usage: popular_tabs.py --dry-run [--out FILE]  (builds every stage at once, changes nothing; ratings and providers cached in SCRATCH, report to FILE)"""
import datetime
import importlib.util
import itertools
import json
import pathlib
import random
import sys
import time
import urllib.error
import urllib.parse

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import popular  # noqa: E402
import mdblist  # noqa: E402
from mdblist import Capped  # noqa: E402,F401

_spec = importlib.util.spec_from_file_location("region_rows", HERE / "region-rows.py")
rr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rr)

KINDS = ("movie", "tv")
TABS = ("popular", "classics", "intriguing")
STAGES = ("services", "genres", "regions")
STAGE_TTL = datetime.timedelta(days=7)
RATING_TTL = mdblist.RATING_TTL
TOP_SIZE = 20
SERVICE_SIZE = 20
GROUP_SIZE = 40
MIN_SHOWN = 8
# Service rows left out (kind, TMDB provider): Sky films share most of their titles with blue TV films.
NO_ROW = {("movie", 210)}
NETFLIX_TOP = 10
# TMDB discover reads at most this many pages of one query; larger queries are split by date.
PAGE_LIMIT = 500
# Popular: union pages read for the genre rows (in rounds), for the Top, per service row and per region.
POP_PAGES = 100
POP_ROUND = 10
TOP_PAGES = 4
SERVICE_PAGES = 10
REGION_PAGES = 10
# older: released at least that many years ago; newer: released (series: last episode aired) within that many years.
RULES = {"classics": {"rating": 7.5, "votes": {"movie": 10000, "tv": 10000}, "older": 3},
         "intriguing": {"rating": 6.4, "votes": {"movie": 10000, "tv": 5000}, "newer": 3}}
# Minimum TMDB votes of the candidate pool (measured against the IMDb cutoffs, see the dry run).
PREFILTER = {"movie": 100, "tv": 20}
TOP_NAMES = {"popular": ("Top Switzerland", "Top Schweiz"), "classics": ("Top Classics & gems", "Top Klassiker & Geheimtipps"),
             "intriguing": ("Top Intriguing", "Top Spannend")}
# (key, English, German, TMDB film genres, TMDB series genres, MDBList genre names); a title goes to the first match.
GENRES = [
    ("horror", "Horror", "Horror", {27}, set(), {"horror"}),
    ("documentary", "Documentary", "Dokumentationen", {99}, {99}, {"documentary"}),
    ("animation", "Animation", "Animation", {16}, {16}, {"animation", "anime"}),
    ("family", "Kids & Family", "Kinder & Familie", {10751}, {10762, 10751}, {"family", "kids", "children"}),
    ("thriller", "Thriller", "Thriller", {53}, set(), {"thriller"}),
    ("crime", "Crime", "Krimi", {80}, {80}, {"crime"}),
    ("mystery", "Mystery", "Mystery", {9648}, {9648}, {"mystery"}),
    ("scifi", "Sci-Fi & Fantasy", "Sci-Fi & Fantasy", {878, 14}, {10765}, {"science fiction", "sci-fi", "fantasy", "sci-fi & fantasy"}),
    ("action", "Action", "Action", {28}, {10759}, {"action"}),
    ("romance", "Romance", "Romantik", {10749}, set(), {"romance"}),
    ("comedy", "Comedy", "Komödie", {35}, {35}, {"comedy"}),
    ("drama", "Drama", "Drama", {18}, {18}, {"drama"}),
]
GENRE_KEYS = [g[0] for g in GENRES]
# (key, TMDB original languages, TMDB genre) of the Popular tab's region discover; names from region-rows.py.
REGIONS = [("nordic", "da|sv|no|nb|nn|fi|is|fo", None), ("french", "fr", None), ("spanish", "es", None), ("swiss", "de", None), ("anime", "ja", "16"), ("japanese", "ja", None)]
REGION_KEYS = [r[0] for r in REGIONS]
# Free services (TMDB "free", which Seerr's details leave out): the discover hit counts.
FREE = {691}
SCRATCH = pathlib.Path("/home/buntu/.cache/claude-work/popular-tabs")


def weighted(r, v, m, c):
    """IMDb weighted rating: v/(v+m)·R + m/(v+m)·C."""
    return v / (v + m) * r + m / (v + m) * c


def years_before(today, years):
    d = datetime.date.fromisoformat(today)
    try:
        return d.replace(year=d.year - years).isoformat()
    except ValueError:
        return d.replace(year=d.year - years, day=28).isoformat()


def rated_enough(tab, kind, rating):
    """The tab's IMDb rating and vote minimum."""
    rule = RULES[tab]
    if not rating or rating.get("r") is None or rating.get("v") is None:
        return False
    return rating["r"] >= rule["rating"] and rating["v"] >= rule["votes"][kind]


def qualifies(tab, kind, rating, date, today, last=None):
    """rated_enough and the tab's age: date = release or first air date, last = a series' last aired episode (None: unknown, the first air date counts)."""
    if not rated_enough(tab, kind, rating) or not date:
        return False
    rule = RULES[tab]
    if "older" in rule:
        return date <= years_before(today, rule["older"])
    return max(date, last or "") > years_before(today, rule["newer"])


def genre_keys(kind, info, rating):
    """Genre row keys of a title in first-match order, by TMDB genre ids or MDBList genre names."""
    tmdb, names = set(info.get("g") or []), set((rating or {}).get("g") or [])
    return [k for k, _, _, mg, tg, ng in GENRES if tmdb & (mg if kind == "movie" else tg) or names & ng]


def region_keys(kind, info, rating):
    """Region row keys of a title by region-rows.py's rules (original language first); Swiss-made titles go to the Swiss row first."""
    rating = rating or {}
    anime = 16 in (info.get("g") or []) or bool({"animation", "anime"} & set(rating.get("g") or []))
    f = {"lang": info.get("lang") or rating.get("l"), "countries": [rating["c"]] if rating.get("c") else [], "origin": list(info.get("origin") or []),
         "genres": {"Animation"} if anime else set(), "type": "Movie" if kind == "movie" else "Series"}
    keys = rr.regions(f)
    out = [k for k in REGION_KEYS if k in keys]
    if "swiss" in out and rr.swiss_made(f):
        out.remove("swiss")
        out.insert(0, "swiss")
    return out


def assign(order, keys_of, keys, size, ok=None):
    """{key: ids}: every id in order goes to its first key (dropped when that row is full); ok(id) is asked only when the row has room."""
    out = {k: [] for k in keys}
    for i in order:
        k = next((k for k in keys_of(i) or [] if k in out), None)
        if k is not None and len(out[k]) < size and (ok is None or ok(i)):
            out[k].append(i)
    return out


def shuffled(ids, rid, day):
    """ids in an order fixed for the ISO week of day and the row."""
    y, w, _ = day.isocalendar()
    out = list(ids)
    random.Random(f"{y}-W{w:02d}:{rid}").shuffle(out)
    return out


def info(x):
    return {"pop": x.get("popularity") or 0, "g": list(x.get("genreIds") or []), "lang": x.get("originalLanguage"), "origin": list(x.get("originCountry") or []),
            "d": x.get("releaseDate") or x.get("firstAirDate") or "", "vc": x.get("voteCount") or 0}


class Ratings:
    """IMDb rating, votes, genres, language and country per title from MDBList, cached in cache ("movie/1": ...) for RATING_TTL; requests counted in counter (per UTC day) against cap."""

    def __init__(self, call, counter, cache, now, cap=mdblist.DAILY_MAX):
        self.call, self.counter, self.cache, self.now, self.cap, self.spent = call, counter, cache, now, cap, 0
        if counter.get("day") != mdblist.utc_day(now):
            counter.update(day=mdblist.utc_day(now), n=0)
        self.stamp = now.isoformat(timespec="seconds")
        for k in [k for k, v in cache.items() if now - datetime.datetime.fromisoformat(v["at"]) >= 4 * RATING_TTL]:
            del cache[k]

    def get(self, kind, tmdb):
        return self.cache.get(f"{kind}/{tmdb}")

    def fresh(self, kind, tmdb):
        c = self.get(kind, tmdb)
        return bool(c) and self.now - datetime.datetime.fromisoformat(c["at"]) < RATING_TTL

    def lookup(self, kind, ids):
        """Looks up every id without a fresh rating, mdblist.BATCH per request; raises Capped at the cap."""
        todo = [i for i in dict.fromkeys(ids) if not self.fresh(kind, i)]
        for start in range(0, len(todo), mdblist.BATCH):
            if self.counter["n"] >= self.cap:
                raise Capped
            chunk = todo[start:start + mdblist.BATCH]
            self.counter["n"] += 1
            self.spent += 1
            try:
                items = self.call("POST", "/tmdb/movie" if kind == "movie" else "/tmdb/show", {"ids": chunk})
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    self.counter["n"] = max(self.counter["n"], self.cap)
                    raise Capped from None
                raise
            got = {}
            for it in items if isinstance(items, list) else []:
                imdb = next((r for r in it.get("ratings") or [] if r.get("source") == "imdb"), {})
                got[(it.get("ids") or {}).get("tmdb")] = {"r": imdb.get("value"), "v": imdb.get("votes"), "l": it.get("language") or None,
                                                          "c": str(it.get("country") or "").upper() or None,
                                                          "g": sorted({str(g.get("title") or "").lower() for g in it.get("genres") or [] if g.get("title")})}
            for i in chunk:
                self.cache[f"{kind}/{i}"] = dict(got.get(i) or {"r": None, "v": None, "l": None, "c": None, "g": []}, at=self.stamp)


def sync_account(ratings):
    """Raises the day's count to what the whole MDBList account used today (GET /user is free); returns that."""
    used, _ = mdblist.account(ratings.call)
    ratings.counter["n"] = max(ratings.counter["n"], used)
    return used


class Providers:
    """Flatrate provider ids in CH and a series' last air date per title (one Seerr details call), cached in cache for STAGE_TTL; None when the details failed."""

    def __init__(self, seerr, cache, now):
        self.seerr, self.cache, self.now, self.calls = seerr, cache, now, 0
        for k in [k for k, v in cache.items() if now - datetime.datetime.fromisoformat(v["at"]) >= STAGE_TTL]:
            del cache[k]

    def details(self, kind, tmdb):
        key = f"{kind}/{tmdb}"
        c = self.cache.get(key)
        if c is None or kind == "tv" and "la" not in c:
            self.calls += 1
            try:
                d = self.seerr(f"/api/v1/{'movie' if kind == 'movie' else 'tv'}/{int(tmdb)}")
            except popular.FAILURES:
                return None
            p = sorted({x.get("id") for w in d.get("watchProviders") or [] if isinstance(w, dict) and w.get("iso_3166_1") == popular.COUNTRY
                        for x in w.get("flatrate") or [] if isinstance(x, dict)})
            c = self.cache[key] = {"p": p, "at": self.now.isoformat(timespec="seconds")}
            if kind == "tv":
                c["la"] = d.get("lastAirDate") or None
        return c

    def flat(self, kind, tmdb):
        c = self.details(kind, tmdb)
        return None if c is None else set(c["p"])

    def last_aired(self, kind, tmdb):
        c = self.details(kind, tmdb)
        return None if c is None else c.get("la")


def discover(seerr, kind, params, page, pages):
    pages[0] += 1
    q = urllib.parse.urlencode(dict(params, page=page))
    return seerr(f"/api/v1/discover/{'movies' if kind == 'movie' else 'tv'}?{q}")


def discover_all(seerr, kind, params, pages, start="1870-01-01", end=None, limit=PAGE_LIMIT):
    """{id: info} of every discover result, the date range split in halves while a query has more than limit pages."""
    end = end or datetime.date.today().isoformat()
    lo, hi = ("primaryReleaseDateGte", "primaryReleaseDateLte") if kind == "movie" else ("firstAirDateGte", "firstAirDateLte")
    out = {}

    def take(res):
        for x in res.get("results") or []:
            if x.get("id"):
                out.setdefault(x["id"], info(x))

    def walk(a, b):
        p = dict(params, sortBy="vote_count.desc", **{lo: a, hi: b})
        res = discover(seerr, kind, p, 1, pages)
        total = res.get("totalPages") or 0
        if total > limit and a < b:
            da, db = datetime.date.fromisoformat(a), datetime.date.fromisoformat(b)
            mid = da + (db - da) // 2
            walk(a, mid.isoformat())
            walk((mid + datetime.timedelta(days=1)).isoformat(), b)
            return
        take(res)
        for n in range(2, min(total, limit) + 1):
            take(discover(seerr, kind, p, n, pages))

    walk(start, end)
    return out


def row(tab, kind, typ, key, en, de, ids):
    return {"id": f"tab-{tab}-{kind}-{typ}" + (f"-{key}" if key is not None else ""), "type": typ, "en": en, "de": de, "ranked": typ in ("top", "service"), "ids": list(ids)}


def group_rows(tab, kind, typ, picked, day):
    names = {g[0]: (g[1], g[2]) for g in GENRES} if typ == "genre" else {k: rr.ROWS[k] for k in REGION_KEYS}
    out = []
    for key, ids in picked.items():
        rid = f"tab-{tab}-{kind}-{typ}-{key}"
        out.append(row(tab, kind, typ, key, *names[key], shuffled(ids, rid, day)))
    return out


class Ctx:
    def __init__(self, seerr, ratings, providers, tops, now, services, prefilter):
        self.seerr, self.ratings, self.providers, self.tops, self.now = seerr, ratings, providers, tops, now
        self.services, self.prefilter, self.today, self.pages = services, prefilter, now.date().isoformat(), [0]


def popular_rows(ctx, kind, stages, st):
    """Rows of the Popular tab: everything streams flatrate in CH on one of the services."""
    seerr, ratings, prov = ctx.seerr, ctx.ratings, ctx.providers
    ids_ = {p for p, _ in ctx.services}
    union = {"watchRegion": popular.COUNTRY, "watchProviders": "|".join(str(p) for p, _ in ctx.services), "sortBy": "popularity.desc"}
    pool = {}

    def streams(i):
        return bool((prov.flat(kind, i) or set()) & ids_)

    def read(params, first, last):
        got, end = [], False
        for n in range(first, last + 1):
            res = discover(seerr, kind, params, n, ctx.pages)
            for x in res.get("results") or []:
                if x.get("id"):
                    pool.setdefault(x["id"], info(x))
                    got.append(x["id"])
            if not res.get("results") or n >= (res.get("totalPages") or 0):
                end = True
                break
        return got, end

    rows = []
    if "services" in stages:
        top = list(dict.fromkeys(ctx.tops.get(kind) or []))[:NETFLIX_TOP]
        page = 0
        while len(top) < TOP_SIZE and page < TOP_PAGES:
            got, end = read(union, page + 1, page + 1)
            page += 1
            top += [i for i in dict.fromkeys(got) if i not in top and streams(i)][:TOP_SIZE - len(top)]
            if end:
                break
        rows.append(row("popular", kind, "top", None, *TOP_NAMES["popular"], top))
        for p, name in ctx.services:
            if (kind, p) in NO_ROW:
                continue
            got, _ = read(dict(union, watchProviders=str(p)), 1, SERVICE_PAGES)
            ids = []
            for i in dict.fromkeys(got):
                if len(ids) >= SERVICE_SIZE:
                    break
                if p in FREE or p in (prov.flat(kind, i) or set()):
                    ids.append(i)
            rows.append(row("popular", kind, "service", p, name, name, ids))
    if "genres" in stages:
        order, page, end = [], 0, False
        while True:
            got, end = read(union, page + 1, min(page + POP_ROUND, POP_PAGES))
            page = min(page + POP_ROUND, POP_PAGES)
            new = [i for i in dict.fromkeys(got) if i not in order]
            order += new
            ratings.lookup(kind, new)
            picked = assign(order, lambda i: genre_keys(kind, pool[i], ratings.get(kind, i)), GENRE_KEYS, GROUP_SIZE, ok=streams)
            if end or page >= POP_PAGES or all(len(v) >= GROUP_SIZE for v in picked.values()):
                break
        st["genre_pool"], st["genre_pages"] = len(order), page
        rows += group_rows("popular", kind, "genre", picked, ctx.now.date())
    if "regions" in stages:
        for key, langs, genre in REGIONS:
            params = dict(union, language=langs, **({"genre": genre} if genre else {}))
            for n in range(1, REGION_PAGES + 1):
                got, end = read(params, n, n)
                ratings.lookup(kind, got)
                mine = [i for i in got if (region_keys(kind, pool[i], ratings.get(kind, i)) or [None])[0] == key]
                st.setdefault("region_found", {})[key] = st.get("region_found", {}).get(key, 0) + len(mine)
                if end or st["region_found"][key] >= GROUP_SIZE * 1.5:
                    break
        order = sorted(pool, key=lambda i: (-pool[i]["pop"], i))
        ratings.lookup(kind, order)
        picked = assign(order, lambda i: region_keys(kind, pool[i], ratings.get(kind, i)), REGION_KEYS, GROUP_SIZE, ok=streams)
        rows += group_rows("popular", kind, "region", picked, ctx.now.date())
    st["pool"] = len(pool)
    return rows


def rated_rows(ctx, kind, tabs, stages, st):
    """Rows of Classics & gems and Intriguing (one candidate pool for both)."""
    seerr, ratings, prov = ctx.seerr, ctx.ratings, ctx.providers
    vote_min = ctx.prefilter[kind]
    pool = discover_all(seerr, kind, {"voteCountGte": vote_min}, ctx.pages, end=ctx.today)
    st["candidates"] = len(pool)
    ratings.lookup(kind, list(pool))
    cutoff = years_before(ctx.today, RULES["intriguing"]["newer"])

    def last(i):
        # A series first aired within the window is recent anyway: details only for older ones.
        if kind != "tv" or not pool[i]["d"] or pool[i]["d"] > cutoff or not rated_enough("intriguing", kind, ratings.get(kind, i)):
            return None
        return prov.last_aired(kind, i)
    recent = {i for i in pool if qualifies("intriguing", kind, ratings.get(kind, i), pool[i]["d"], ctx.today, last(i))}
    on = {}
    out = {}
    for tab in tabs:
        m = RULES[tab]["votes"][kind]
        if tab == "intriguing":
            q = [i for i in pool if i in recent]
        else:
            q = [i for i in pool if i not in recent and qualifies(tab, kind, ratings.get(kind, i), pool[i]["d"], ctx.today)]
        c = sum(ratings.get(kind, i)["r"] for i in q) / len(q) if q else 0
        wr = {i: weighted(ratings.get(kind, i)["r"], ratings.get(kind, i)["v"], m, c) for i in q}
        order = sorted(q, key=lambda i: (-wr[i], -ratings.get(kind, i)["v"], i))
        st.setdefault("qualifying", {})[tab] = len(q)
        st.setdefault("mean", {})[tab] = round(c, 3)
        rows = []
        if "services" in stages:
            rows.append(row(tab, kind, "top", None, *TOP_NAMES[tab], order[:TOP_SIZE]))
            for p, name in ctx.services:
                if (kind, p) in NO_ROW:
                    continue
                if p not in on:
                    on[p] = set(discover_all(seerr, kind, {"watchRegion": popular.COUNTRY, "watchProviders": str(p), "voteCountGte": vote_min}, ctx.pages, end=ctx.today))
                ids = []
                for i in order:
                    if len(ids) >= SERVICE_SIZE:
                        break
                    if i in on[p] and (p in FREE or p in (prov.flat(kind, i) or set())):
                        ids.append(i)
                rows.append(row(tab, kind, "service", p, name, name, ids))
        if "genres" in stages:
            rows += group_rows(tab, kind, "genre", assign(order, lambda i: genre_keys(kind, pool[i], ratings.get(kind, i)), GENRE_KEYS, GROUP_SIZE), ctx.now.date())
        if "regions" in stages:
            rows += group_rows(tab, kind, "region", assign(order, lambda i: region_keys(kind, pool[i], ratings.get(kind, i)), REGION_KEYS, GROUP_SIZE), ctx.now.date())
        out[tab] = rows
    return out


def build(seerr, ratings, providers, tops, now, kinds=KINDS, tabs=TABS, stages=STAGES, services=None, prefilter=None):
    """({kind: {tab: [row]}}, stats) of the given stages; rows {id, type (top|service|genre|region), en, de, ranked, ids (TMDB)}, small rows included.
    tops: {kind: Netflix CH Top 10 TMDB ids}. Raises Capped when MDBList's cap stops it."""
    ctx = Ctx(seerr, ratings, providers, tops, now, popular.SERVICES if services is None else services, PREFILTER if prefilter is None else prefilter)
    rows = {k: {t: [] for t in tabs} for k in kinds}
    stats = {}
    for kind in kinds:
        st = stats.setdefault(kind, {})
        phases = [("popular", ["popular"])] if "popular" in tabs else []
        rated = [t for t in tabs if t != "popular"]
        if rated:
            phases.append(("rated", rated))
        for phase, ts in phases:
            p0, m0, d0, t0 = ctx.pages[0], ratings.spent, providers.calls, time.monotonic()
            ph = st.setdefault(phase, {})
            if phase == "popular":
                rows[kind]["popular"] = popular_rows(ctx, kind, stages, ph)
            else:
                rows[kind].update(rated_rows(ctx, kind, ts, stages, ph))
                st["candidates"] = ph["candidates"]
            ph.update(pages=ctx.pages[0] - p0, mdblist=ratings.spent - m0, details=providers.calls - d0, seconds=round(time.monotonic() - t0, 1))
    return rows, stats


def shown(r):
    return r["type"] == "top" or len(r["ids"]) >= MIN_SHOWN


def dropped(kind, r):
    return r["type"] == "service" and any(r["id"].endswith(f"-{kind}-service-{p}") for k, p in NO_ROW if k == kind)


def due_stage(tabs, now):
    missing = [s for s in STAGES if not (tabs.get(s) or {}).get("at")]
    if missing:
        return missing[0]
    stale = [s for s in STAGES if now - datetime.datetime.fromisoformat(tabs[s]["at"]) >= STAGE_TTL]
    return min(stale, key=lambda s: tabs[s]["at"]) if stale else None


def refresh(state, build_stage, now):
    """Rebuilds the one stage that is due (missing first, then the oldest older than STAGE_TTL) into state["tabs"]; at the MDBList cap the cached rows stay. Returns a note."""
    tabs = state.setdefault("tabs", {})
    stage = due_stage(tabs, now)
    if stage is None:
        return "tabs: every stage fresh"
    try:
        rows = build_stage(stage)
    except Capped:
        return f"tabs: {stage} not rebuilt, MDBList cap reached (cached rows kept)"
    tabs[stage] = {"at": now.isoformat(timespec="seconds"), "rows": rows}
    return f"tabs: {stage} rebuilt"


def stage_builder(seerr, ratings, providers, tops, now, **kw):
    """build_stage for refresh: builds one stage for every kind and tab."""
    return lambda stage: build(seerr, ratings, providers, tops, now, stages=(stage,), **kw)[0]


def lists(state, hide=True):
    """{kind: {tab: [row]}} from the cached stages in page order (Top, services, genres, regions); hide: rows below MIN_SHOWN left out (Top excepted); NO_ROW rows always left out."""
    out = {k: {t: [] for t in TABS} for k in KINDS}
    for stage in STAGES:
        for kind, tabs in ((state.get("tabs") or {}).get(stage) or {}).get("rows", {}).items():
            for tab, rows in tabs.items():
                out.setdefault(kind, {}).setdefault(tab, []).extend(r for r in rows if not dropped(kind, r) and (not hide or shown(r)))
    return out


def netflix_ids(state, overrides, seerr):
    """{kind: TMDB ids of the Netflix CH Top 10} from popular.py's state (overrides, cached matches, else a Seerr search that is not stored)."""
    out = {}
    for kind in KINDS:
        ids = []
        for e in sorted((state.get("top") or {}).get(kind) or [], key=lambda e: e.get("rank") or 0):
            t = overrides.get((kind, popular.norm(e["title"]))) or (state.get("matches") or {}).get(f"{kind}|{popular.title_key(e['title'])}")
            if not t:
                try:
                    h = popular.pick(e["title"], seerr(f"/api/v1/search?query={urllib.parse.quote(e['title'], safe='')}&page=1&language=en").get("results") or [], kind)
                except popular.FAILURES:
                    h = None
                t = h and h["id"]
            if t and t not in ids:
                ids.append(t)
        out[kind] = ids[:NETFLIX_TOP]
    return out


def check_order(tiers, key=lambda x: x):
    """Release-check priority: tier by tier, inside a tier position by position across its rows (every row's first, then every row's second, ...); each title once, at its first place."""
    seen, out = set(), []
    for rows in tiers:
        for column in itertools.zip_longest(*rows):
            for x in column:
                if x is not None and key(x) not in seen:
                    seen.add(key(x))
                    out.append(x)
    return out


def overlap(rows):
    """(row a, row b, shared, shared in both top 5, a's top 5 in b, b's top 5 in a) of every pair."""
    out = []
    for a, b in itertools.combinations(rows, 2):
        sa, sb, ta, tb = set(a["ids"]), set(b["ids"]), set(a["ids"][:5]), set(b["ids"][:5])
        out.append((a["id"], b["id"], len(sa & sb), len(ta & tb), len(ta & sb), len(tb & sa)))
    return out


def cross_tab(rows):
    """{kind: titles in both Classics & gems and Intriguing (all rows)}."""
    return {kind: len({i for r in tabs.get("classics") or [] for i in r["ids"]} & {i for r in tabs.get("intriguing") or [] for i in r["ids"]}) for kind, tabs in rows.items()}


def report(rows, stats, owned, tops, meta):
    """The dry run's Markdown report."""
    lines = [f"# Popular tabs: dry run {meta['at']}", "",
             f"- MDBList: {meta['used_before']} requests used today before the run (whole account), {meta['spent']} spent by the run, {meta['used_after']} after; cap {meta['cap']}.",
             f"- TMDB prefilter of the candidate pools: films ≥ {meta['prefilter']['movie']} TMDB votes, series ≥ {meta['prefilter']['tv']}.",
             f"- Netflix CH Top 10 matched: films {len(tops.get('movie') or [])}, series {len(tops.get('tv') or [])} (week {meta.get('week')}).",
             f"- Runtime {meta['seconds']} s, Seerr discover pages {meta['pages']}, Seerr details (flatrate checks) {meta['details']}.", ""]
    flags = []
    lines += ["## 1. Rows per kind × tab", ""]
    for kind in KINDS:
        st = stats.get(kind, {})
        for tab in TABS:
            rs = rows.get(kind, {}).get(tab) or []
            ph = st.get("popular" if tab == "popular" else "rated", {})
            lines += [f"### {kind} · {tab}", ""]
            if tab == "popular":
                lines.append(f"- Pool: {ph.get('pool')} titles read (genre union pool {ph.get('genre_pool')} titles, {ph.get('genre_pages')} pages); "
                             f"region candidates found per region {ph.get('region_found')}.")
            else:
                lines.append(f"- Candidate pool (shared by Classics & gems and Intriguing): {ph.get('candidates')} titles; qualifying in this tab: {(ph.get('qualifying') or {}).get(tab)}, "
                             f"mean IMDb rating C = {(ph.get('mean') or {}).get(tab)}.")
            lines += [f"- Phase cost ({'popular' if tab == 'popular' else 'classics + intriguing together'}): {ph.get('pages')} discover pages, {ph.get('mdblist')} MDBList requests, "
                      f"{ph.get('details')} details calls, {ph.get('seconds')} s.", "",
                      "| Row | Type | Size | Shown | Top 5 (TMDB ids) |", "|---|---|---|---|---|"]
            for r in rs:
                lines.append(f"| {r['id']} ({r['en']}) | {r['type']} | {len(r['ids'])} | {'yes' if shown(r) else 'hidden (< 8)'} | {', '.join(map(str, r['ids'][:5]))} |")
                if r["type"] == "top" and len(r["ids"]) < TOP_SIZE:
                    flags.append(f"{r['id']}: Top has only {len(r['ids'])} titles")
                if r["type"] == "service" and not r["ids"]:
                    flags.append(f"{r['id']}: service row empty")
                elif r["type"] == "service" and len(r["ids"]) < SERVICE_SIZE:
                    flags.append(f"{r['id']}: service row only {len(r['ids'])}")
            hidden = [r["id"] for r in rs if not shown(r)]
            groups = [r for r in rs if r["type"] in ("genre", "region")]
            if groups and len(hidden) > len(groups) / 2:
                flags.append(f"{kind} · {tab}: {len(hidden)} of {len(groups)} genre/region rows hidden")
            lines.append("")
    horror = next((r for r in rows.get("tv", {}).get("intriguing") or [] if r["id"].endswith("genre-horror")), None)
    if horror is not None and len(horror["ids"]) < MIN_SHOWN:
        flags.append("Intriguing series: horror row below 8 titles")
    both = cross_tab(rows)
    lines += ["Titles in both Classics & gems and Intriguing: " + ", ".join(f"{k} {n}" for k, n in both.items()) + " (must be 0).", ""]
    flags += [f"{k}: {n} titles in both Classics & gems and Intriguing" for k, n in both.items() if n]
    lines += ["## 2. Overlap per tab", "", "Every pair of rows: shared titles in total, in both rows' top 5, of A's top 5 in B, of B's top 5 in A (top 5 = the first 5 shown, shuffled order for genre and region rows). Sorted by shared, then top 5.", ""]
    for kind in KINDS:
        for tab in TABS:
            rs = rows.get(kind, {}).get(tab) or []
            pairs = sorted(overlap(rs), key=lambda p: (-p[2], -p[3], -(p[4] + p[5]), p[0], p[1]))
            lines += [f"### Overlap {kind} · {tab} ({len(rs)} rows, {len(pairs)} pairs)", "", "| Row A | Row B | Shared | Both top 5 | A top 5 in B | B top 5 in A |", "|---|---|---|---|---|---|"]
            short = lambda rid: rid.split(f"-{kind}-", 1)[1]
            lines += [f"| {short(a)} | {short(b)} | {s} | {t} | {ta} | {tb} |" for a, b, s, t, ta, tb in pairs]
            lines.append("")
    lines += ["## 3. Unique titles and release-check load", "",
              "| Tab | Unique titles (shown rows) | Owned | Not owned | Searches at 3 per title (budget 300/run) |", "|---|---|---|---|---|"]
    every = set()
    for kind in KINDS:
        for tab in TABS:
            refs = {f"{kind}/{i}" for r in rows.get(kind, {}).get(tab) or [] if shown(r) for i in r["ids"]}
            every |= refs
            own = len([x for x in refs if owned is not None and x in owned]) if owned is not None else None
            lines.append(f"| {kind} · {tab} | {len(refs)} | {own} | {len(refs) - own if own is not None else '?'} | {3 * (len(refs) - own) if own is not None else '?'} |")
    own = len([x for x in every if x in owned]) if owned is not None else None
    lines += [f"| all 6 tabs | {len(every)} | {own} | {len(every) - own if own is not None else '?'} | {3 * (len(every) - own) if own is not None else '?'} |", ""]
    lines += ["## 4. Unexpected?", ""] + [f"- {f}" for f in flags] + [""]
    return "\n".join(lines)


def _load(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, sort_keys=True))
    tmp.replace(path)


def main(argv, io_=None, now=None, state_file=popular.STATE_FILE, scratch=SCRATCH, services=None, prefilter=None, out=sys.stdout):
    args = list(argv)
    target = None
    if "--out" in args:
        i = args.index("--out")
        if i + 1 >= len(args):
            print(__doc__.strip(), file=sys.stderr)
            return 2
        target = pathlib.Path(args.pop(i + 1))
        args.pop(i)
    if args != ["--dry-run"]:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    now = now or datetime.datetime.now()
    io_ = io_ or popular.Io()
    target = target or scratch / "dry-run.md"
    state = popular.load_json(pathlib.Path(state_file))
    counter = {"day": mdblist.utc_day(now), "n": 0}
    m = state.get("mdblist") or {}
    if m.get("day") == counter["day"]:
        counter["n"] = int(m.get("n") or 0)
    rcache, pcache = _load(scratch / "ratings.json"), _load(scratch / "providers.json")
    ratings = Ratings(io_.mdblist, counter, rcache, now)
    try:
        before = sync_account(ratings)
    except popular.FAILURES as e:
        before = None
        print(f"MDBList account not read ({type(e).__name__}): own count {counter['n']}", file=out)
    if counter["n"] >= ratings.cap:
        print(f"MDBList: {counter['n']} requests used today, cap {ratings.cap}: nothing built", file=out)
        return 1
    providers = Providers(io_.seerr, pcache, now)
    overrides = popular.load_overrides(popular.OVERRIDES.read_text()) if popular.OVERRIDES.exists() else {}
    seen = [0]

    def seerr(path):
        seen[0] += "/discover/" in path
        return io_.seerr(path)
    providers.seerr = seerr
    tops = netflix_ids(state, overrides, seerr)
    t0 = time.monotonic()
    try:
        rows, stats = build(seerr, ratings, providers, tops, now, services=services, prefilter=prefilter)
    except Capped:
        print(f"MDBList cap {ratings.cap} reached after {ratings.spent} requests: no report", file=out)
        return 1
    finally:
        _save(scratch / "ratings.json", rcache)
        _save(scratch / "providers.json", pcache)
    seconds = round(time.monotonic() - t0, 1)
    try:
        owned = io_.owned()
    except popular.FAILURES as e:
        owned = None
        print(f"Jellyfin library not read ({type(e).__name__})", file=out)
    try:
        after = mdblist.account(io_.mdblist)[0]
    except popular.FAILURES:
        after = counter["n"]
    meta = {"at": now.isoformat(timespec="minutes"), "used_before": before, "used_after": after, "spent": ratings.spent, "cap": ratings.cap,
            "prefilter": PREFILTER if prefilter is None else prefilter, "week": (state.get("top") or {}).get("week"), "seconds": seconds, "pages": seen[0], "details": providers.calls}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(report(rows, stats, owned, tops, meta))
    _save(scratch / "dry-run.json", {"meta": meta, "stats": stats, "rows": rows, "tops": tops})
    for kind in KINDS:
        for tab in TABS:
            rs = rows[kind][tab]
            print(f"{kind} {tab}: {sum(shown(r) for r in rs)} rows shown, {sum(not shown(r) for r in rs)} hidden; " + ", ".join(f"{r['id'].split('-', 3)[3]} {len(r['ids'])}" for r in rs), file=out)
    print(f"MDBList {ratings.spent} requests ({after} used today); {seen[0]} discover pages; {seconds} s; report {target}", file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
