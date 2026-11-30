"""Suggestion lists of the Popular system (README "Suggestion lists"): series that stream on a subscription service in one of REGIONS, filtered by IMDb rating, IMDb votes and genre, newest first air date first.
Candidates: Seerr's TMDB discover per region (every provider of the region, any original language, newest first), read page by page until every list is full.
Ratings, votes and genres: MDBList batch lookup (up to BATCH TMDB ids per request), cached per title for RATING_TTL. A title qualifies by its TMDB genres or its MDBList genres (TMDB has no horror or thriller genre for series).
Subscription: the title's Seerr details (flatrate in one of REGIONS), checked by the caller (subs).
MDBList free plan: 1,000 requests per day, reset 00:00 UTC. Own cap DAILY_MAX (POP_MDBLIST_DAILY_MAX, 800) counted in the state; at the cap only cached ratings count and titles without one wait for the next run. The key is read from KEY_FILE and sent only in the request URL, never printed."""
import datetime
import json
import os
import pathlib
import urllib.error
import urllib.parse
import urllib.request

MDBLIST = "https://api.mdblist.com"
KEY_FILE = pathlib.Path(__file__).resolve().parent.parent / "secrets" / "mdblist.apikey"
DAILY_MAX = int(os.environ.get("POP_MDBLIST_DAILY_MAX", "800"))
PLAN_LIMIT = 1000
BATCH = 200
RATING_TTL = datetime.timedelta(days=7)
REGIONS = ("CH", "DE", "GB", "US", "SE", "NO", "DK")
SIZE = 50
# Discover pages per region read in one round, and at most in one build.
STEP = 5
MAX_PAGES = int(os.environ.get("POP_SUGGEST_PAGES", "200"))
LISTS = [
    {"id": "suggest-intriguing-tv", "en": "Intriguing shows", "de": "Spannende Serien",
     "tmdb": {80, 9648, 18, 10765}, "genres": {"crime", "thriller", "mystery", "drama", "science fiction", "fantasy"}, "rating": 6.4, "votes": 5000},
    {"id": "suggest-horror-tv", "en": "Horror & thriller series", "de": "Horror- & Thriller-Serien",
     "tmdb": {9648}, "genres": {"horror", "mystery", "thriller"}, "rating": 6.0, "votes": 2000},
]


class Capped(Exception):
    pass


def utc_day(now):
    return now.astimezone(datetime.timezone.utc).date().isoformat()


def http(method, path, body=None, key_file=None, timeout=60):
    """One MDBList call; the key stays out of every error text."""
    key = pathlib.Path(key_file or KEY_FILE).read_text().strip()
    sep = "&" if "?" in path else "?"
    req = urllib.request.Request(MDBLIST + path + sep + urllib.parse.urlencode({"apikey": key}), method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Accept": "application/json", "Content-Type": "application/json", "User-Agent": "holy-grail-popular"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        e.close()
        raise urllib.error.HTTPError(MDBLIST + path, e.code, e.reason, None, None) from None
    except urllib.error.URLError as e:
        raise urllib.error.URLError(type(e.reason).__name__) from None


def account(call):
    """(requests used today, daily limit) of the whole MDBList account from GET /user (does not count as a request)."""
    u = call("GET", "/user")
    return int(u["api_requests_count"]), int(u["api_requests"])


class Ratings:
    """IMDb rating, votes and genres per TMDB series id, cached in state["mdblist"]; requests counted per UTC day against cap."""

    def __init__(self, call, state, now, cap=DAILY_MAX):
        self.call, self.now, self.cap, self.capped = call, now, cap, False
        m = state.setdefault("mdblist", {})
        if m.get("day") != utc_day(now):
            m.update(day=utc_day(now), n=0)
        self.m, self.cache = m, m.setdefault("ratings", {})
        self.stamp = now.isoformat(timespec="seconds")
        for k in [k for k, v in self.cache.items() if now - datetime.datetime.fromisoformat(v["at"]) >= 4 * RATING_TTL]:
            del self.cache[k]

    def fresh(self, tmdb):
        c = self.cache.get(str(tmdb))
        return bool(c) and self.now - datetime.datetime.fromisoformat(c["at"]) < RATING_TTL

    def get(self, tmdb):
        return self.cache.get(str(tmdb))

    def lookup(self, ids):
        """Looks up every id without a fresh rating, BATCH per request, until the cap; raises Capped when titles had to wait."""
        todo = [i for i in dict.fromkeys(ids) if not self.fresh(i)]
        for start in range(0, len(todo), BATCH):
            if self.capped or self.m["n"] >= self.cap:
                self.capped = True
                raise Capped
            chunk = todo[start:start + BATCH]
            self.m["n"] += 1
            try:
                items = self.call("POST", "/tmdb/show", {"ids": chunk})
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    self.capped = True
                    raise Capped from None
                raise
            got = {}
            for it in items if isinstance(items, list) else []:
                tmdb = (it.get("ids") or {}).get("tmdb")
                imdb = next((r for r in it.get("ratings") or [] if r.get("source") == "imdb"), {})
                got[tmdb] = {"r": imdb.get("value"), "v": imdb.get("votes"), "g": sorted({str(g.get("title") or "").lower() for g in it.get("genres") or [] if g.get("title")})}
            for i in chunk:
                self.cache[str(i)] = dict(got.get(i) or {"r": None, "v": None, "g": []}, at=self.stamp)


def qualifies(spec, title, rating):
    """The IMDb cutoff of the list and one of its genres (TMDB genre ids of the discover result or MDBList genre names)."""
    if not rating or rating.get("r") is None or rating.get("v") is None:
        return False
    if rating["r"] < spec["rating"] or rating["v"] < spec["votes"]:
        return False
    return bool(set(title.get("g") or []) & spec["tmdb"]) or bool(set(rating.get("g") or []) & spec["genres"])


def build(seerr, ratings, subs, today, lists=LISTS, size=SIZE, regions=REGIONS, max_pages=MAX_PAGES, step=STEP):
    """{list id: [TMDB ids, newest first air date first]} (at most size each) and a note on how it ended.
    seerr(path) -> Seerr JSON, ratings: Ratings, subs(tmdb) -> True when it streams on a subscription service in one of regions (None = unknown, left out).
    Discover is read newest first in every region at once; titles at or after the oldest date every unfinished region has reached are complete, so the lists only take those."""
    provs = {r: "|".join(str(p["id"]) for p in seerr(f"/api/v1/watchproviders/tv?watchRegion={r}") or []) for r in regions}
    pool, page, last, done, sub = {}, dict.fromkeys(regions, 0), dict.fromkeys(regions), {r for r in regions if not provs[r]}, {}
    picked, note = {}, "lists full"
    while True:
        for r in [r for r in regions if r not in done]:
            for _ in range(step):
                page[r] += 1
                q = (f"/api/v1/discover/tv?page={page[r]}&watchRegion={r}&watchProviders={urllib.parse.quote(provs[r], safe='')}"
                     f"&sortBy=first_air_date.desc&firstAirDateLte={today}")
                res = seerr(q)
                for x in res.get("results") or []:
                    if x.get("firstAirDate") and x.get("id"):
                        pool.setdefault(x["id"], {"d": x["firstAirDate"], "g": list(x.get("genreIds") or [])})
                        last[r] = min(last[r] or x["firstAirDate"], x["firstAirDate"])
                if not res.get("results") or page[r] >= (res.get("totalPages") or 0) or page[r] >= max_pages:
                    done.add(r)
                    break
        open_ = [last[r] for r in regions if r not in done and last[r]]
        frontier = max(open_) if open_ else ""
        known = sorted((i for i, t in pool.items() if t["d"] >= frontier), key=lambda i: (pool[i]["d"], i), reverse=True)
        try:
            ratings.lookup(known)
        except Capped:
            note = f"MDBList cap {ratings.cap} reached: cached ratings only"
        for spec in lists:
            out = []
            for i in known:
                if len(out) >= size:
                    break
                if not qualifies(spec, pool[i], ratings.get(i)):
                    continue
                if i not in sub:
                    sub[i] = subs(i)
                if sub[i]:
                    out.append(i)
            picked[spec["id"]] = out
        if all(len(picked[s["id"]]) >= size for s in lists):
            break
        if len(done) == len(regions):
            if not ratings.capped:
                note = "every region read to its end" if all(page[r] < max_pages for r in regions) else f"stopped at {max_pages} pages per region"
            break
    return picked, {"note": note, "pages": sum(page.values()), "pool": len(pool), "frontier": frontier}
