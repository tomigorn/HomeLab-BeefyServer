# Runs inside floppy (manage.py shell) for scripts/discover-refresh.py: the request on stdin, one RESULT line out.
# Ops: check (are the Floppy internals still there), detect (library fingerprint per user and media type), covers (fill missing Discover covers, hide coming-soon junk, optionally rebuild the tab first).
import json
import re
import sys
import time
from urllib.parse import urlparse

COVERS = "https://covers.openlibrary.org"
OPENLIBRARY = "https://openlibrary.org"
EDITION_ID = re.compile(r"OL\d{1,12}M")
WORK_KEY = re.compile(r"/works/OL\d{1,12}W")
ISBN = re.compile(r"\d{9}[\dX]|\d{13}")
ISBN10 = re.compile(r"\d{9}[\dX]")
AMAZON_IMAGES = "https://images-na.ssl-images-amazon.com/images/P"
MAX_COVER_BYTES = 2 * 1024 * 1024
MIN_COVER_BYTES = 1000
USER_AGENT = "Mozilla/5.0 (compatible; cover-check/1.0)"
HOST_GAP_SECONDS = 1.5
CACHE_PREFIX = "floppy-discover-refresh:v2"
JAN_FIRST = re.compile(r"(?:\d{4}-01-01|(?:jan(?:uary)?\.? 1,? \d{4})|(?:1 jan(?:uary)? \d{4})|(?:0?1/0?1/\d{4}))", re.I)
POSITIVE_SECONDS = 30 * 86400
NEGATIVE_SECONDS = 24 * 3600
DETECT_MODELS = [
    ("movie", "Movie"), ("tv", "TV"), ("tv", "Season"), ("anime", "Anime"), ("manga", "Manga"), ("game", "Game"),
    ("boardgame", "BoardGame"), ("book", "Book"), ("comic", "Comic"), ("music", "Music"), ("podcast", "Podcast"),
]
REQUIRED = {
    "app.discover.tab_cache": ["refresh_tab_cache", "get_tab_cache", "_cache_set", "_tab_cache_key", "DISCOVER_TAB_TIMEOUT", "get_enabled_discover_media_types"],
    "app.discover.artwork": ["_supports_provider_artwork_hydration"],
    "app.providers.services": ["get_media_metadata"],
    "app.image_cache": ["cover_bytes"],
    "app.local_covers": ["store_bytes", "is_local"],
    "integrations.safe_fetch": ["safe_fetch"],
    "app.models": ["DiscoverRowCache", "Status"],
}


def is_edition_id(value):
    return bool(EDITION_ID.fullmatch(str(value)))


def merge_fingerprints(a, b):
    if a is None:
        return list(b)
    return [a[0] + b[0], a[1] + b[1], a[2] + b[2], max(a[3], b[3]), max(a[4], b[4])]


def books_handled_upstream(supports):
    from types import SimpleNamespace
    return bool(supports(SimpleNamespace(media_type="book", source="openlibrary")))


def _cover_id_urls(covers):
    return [f"{COVERS}/b/id/{c}-L.jpg?default=false" for c in covers or [] if isinstance(c, int) and c > 0]


def ol_cover_urls(edition, fetch_work):
    urls = _cover_id_urls(edition.get("covers"))
    for work in edition.get("works") or []:
        key = work.get("key", "") if isinstance(work, dict) else ""
        if WORK_KEY.fullmatch(key):
            urls += _cover_id_urls((fetch_work(key) or {}).get("covers"))
    for isbn in [*(edition.get("isbn_13") or []), *(edition.get("isbn_10") or [])]:
        if isinstance(isbn, str) and ISBN.fullmatch(isbn):
            urls.append(f"{COVERS}/b/isbn/{isbn}-L.jpg?default=false")
    return urls


def isbn13_to_10(value):
    digits = str(value or "").replace("-", "")
    if not re.fullmatch(r"978\d{10}", digits):
        return None
    core = digits[3:12]
    check = (11 - sum((10 - i) * int(d) for i, d in enumerate(core)) % 11) % 11
    return core + ("X" if check == 10 else str(check))


def isbn10_of(edition):
    for isbn in edition.get("isbn_10") or []:
        if isinstance(isbn, str) and ISBN10.fullmatch(isbn):
            return isbn
    for isbn in edition.get("isbn_13") or []:
        converted = isbn13_to_10(isbn) if isinstance(isbn, str) else None
        if converted:
            return converted
    return None


def amazon_cover_url(isbn10):
    return f"{AMAZON_IMAGES}/{isbn10}.01.LZZZZZZZ.jpg" if isinstance(isbn10, str) and ISBN10.fullmatch(isbn10) else None


def valid_cover_image(content_type, body):
    """Amazon answers a missing cover with a 43-byte 1x1 gif; only a real, sized JPEG counts."""
    return (content_type or "").split(";")[0].strip().lower() == "image/jpeg" and body[:3] == b"\xff\xd8\xff" and MIN_COVER_BYTES <= len(body) <= MAX_COVER_BYTES


def download_cover(url, fetch, store):
    """Download a picture into Floppy's own cover store; returns the same-origin path, so no host is added to Floppy."""
    got = fetch(url) if url else None
    if not got or not valid_cover_image(*got):
        return None
    try:
        return store(got[1])
    except Exception:
        return None


def amazon_cover(isbn10, fetch, store):
    return download_cover(amazon_cover_url(isbn10), fetch, store)


def cover_candidates(edition, fetch_work):
    """Cover sources in order: Open Library (edition, work, ISBN), then Amazon by ISBN-10."""
    found = [("openlibrary", url) for url in ol_cover_urls(edition, fetch_work)]
    isbn10 = isbn10_of(edition)
    return found + [("amazon", isbn10)] if isbn10 else found


def is_junk_edition(edition):
    """An entry nobody can look up (no ISBN) or whose only date is a January 1 placeholder; an unreadable edition is never junk."""
    if not edition:
        return False
    isbns = [i for i in [*(edition.get("isbn_13") or []), *(edition.get("isbn_10") or [])] if isinstance(i, str) and ISBN.fullmatch(i.replace("-", ""))]
    date = edition.get("publish_date")
    return not isbns or (isinstance(date, str) and bool(JAN_FIRST.fullmatch(date.strip())))


class Spacer:
    def __init__(self, gap, clock=time.monotonic, sleep=time.sleep):
        self.gap, self.clock, self.sleep, self.last = gap, clock, sleep, {}

    def wait(self, host):
        due = self.last.get(host, float("-inf")) + self.gap
        if self.clock() < due:
            self.sleep(due - self.clock())
        self.last[host] = self.clock()


def _idents(row):
    return {(i["media_type"], i["source"], str(i["media_id"])) for key in ("items", "reserve_items") for i in row.get(key) or []}


def _hide(row, hidden):
    def keep(item):
        return (item["media_type"], item["source"], str(item["media_id"])) not in hidden
    size = len(row.get("items") or [])
    row["items"] = [i for i in row.get("items") or [] if keep(i)]
    if "reserve_items" in row:
        row["reserve_items"] = [i for i in row["reserve_items"] or [] if keep(i)]
        while len(row["items"]) < size and row["reserve_items"]:
            row["items"].append(row["reserve_items"].pop(0))


def patch_rows(rows, resolve, none, budget, is_junk=None):
    """Fill every missing image in the rows' items and reserve items; one lookup per distinct item, at most `budget` lookups. A book without a cover that is_junk() names leaves the coming_soon rows."""
    found, lookups = {}, 0
    stats = {"missing": 0, "filled": 0, "none": 0, "deferred": 0, "hidden": 0, "changed": False}
    for row in rows:
        for key in ("items", "reserve_items"):
            for item in row.get(key) or []:
                if item.get("image") and item["image"] != none:
                    continue
                ident = (item["media_type"], item["source"], str(item["media_id"]))
                if ident not in found:
                    stats["missing"] += 1
                    if lookups >= budget:
                        found[ident] = None
                        stats["deferred"] += 1
                    else:
                        lookups += 1
                        try:
                            found[ident] = resolve(*ident, item.get("title"))
                        except Exception:
                            found[ident] = None
                        stats["filled" if found[ident] else "none"] += 1
                if found[ident]:
                    item["image"] = found[ident]
                    stats["changed"] = True
    if is_junk:
        junk = {ident for ident, url in found.items() if not url and ident[0] == "book" and is_junk(ident)}
        removed = set()
        for row in rows:
            if junk and row.get("key") == "coming_soon":
                present = _idents(row)
                _hide(row, junk)
                removed |= present - _idents(row)
        stats["hidden"] = len(removed)
        stats["changed"] = stats["changed"] or bool(removed)
    return stats


def check():
    import importlib
    missing = []
    for module, names in REQUIRED.items():
        try:
            mod = importlib.import_module(module)
        except Exception:
            missing.append(module)
            continue
        missing += [f"{module}.{n}" for n in names if not hasattr(mod, n)]
    try:
        from django.apps import apps
        from django.conf import settings
        from django.core.management import get_commands
        if "manage_discover_cache" not in get_commands():
            missing.append("manage_discover_cache")
        if not getattr(settings, "IMG_NONE", None):
            missing.append("settings.IMG_NONE")
        for name in [n for _t, n in DETECT_MODELS] + ["Episode"]:
            fields = {f.name for f in apps.get_model("app", name)._meta.get_fields()}
            need = ("related_season", "status", "score") if name == "Episode" else ("user", "status", "score")
            missing += [f"{name}.{f}" for f in need if f not in fields]
    except Exception as e:
        missing.append(f"models: {e.__class__.__name__}")
    if missing:
        return {"ok": False, "missing": missing}
    from app.discover import artwork
    return {"ok": True, "upstream_books": books_handled_upstream(artwork._supports_provider_artwork_hydration)}


def detect():
    from django.apps import apps
    from django.db.models import Count, F, Max, Q
    from app.models import Status
    from users.models import User

    users = {str(u.id): {"username": u.username, "types": {}} for u in User.objects.filter(is_active=True)}

    def aggregate(media_type, model_name, uid_field):
        model = apps.get_model("app", model_name)
        names = {f.name for f in model._meta.get_fields()}
        extra = {}
        if "end_date" in names:
            extra["last_end"] = Max("end_date")
        if "scored_at" in names:
            extra["last_scored"] = Max("scored_at")
        rows = model.objects.order_by().values(uid=F(uid_field)).annotate(
            n=Count("id"),
            done=Count("id", filter=Q(status=Status.COMPLETED.value)),
            scored=Count("id", filter=Q(score__isnull=False)),
            **extra,
        )
        for row in rows:
            uid = str(row["uid"])
            if uid in users:
                fp = [row["n"], row["done"], row["scored"], str(row.get("last_end") or ""), str(row.get("last_scored") or "")]
                types = users[uid]["types"]
                types[media_type] = merge_fingerprints(types.get(media_type), fp)

    for media_type, name in DETECT_MODELS:
        aggregate(media_type, name, "user_id")
    aggregate("tv", "Episode", "related_season__user_id")
    return {"users": users}


def make_resolver(skip_open_library):
    import requests
    from django.conf import settings
    from django.core.cache import cache
    from app import image_cache, local_covers
    from app.providers import services
    from integrations import safe_fetch

    spacer = Spacer(HOST_GAP_SECONDS)
    sources = {}

    def junk_key(media_id):
        return f"{CACHE_PREFIX}:junk:{media_id}"

    def usable(url):
        spacer.wait("covers.openlibrary.org")
        return image_cache.cover_bytes(url) is not None

    def fetch_json(url):
        spacer.wait("openlibrary.org")
        r = requests.get(url, timeout=10, headers={"User-Agent": USER_AGENT})
        return r.json() if r.status_code == 200 else {}

    def fetch_image(url):
        spacer.wait(urlparse(url).hostname)
        try:
            response, body = safe_fetch.safe_fetch(url, headers={"Accept": "image/jpeg", "User-Agent": USER_AGENT}, max_bytes=MAX_COVER_BYTES, total_timeout=15)
        except Exception:
            return None
        return (response.headers.get("Content-Type", ""), body) if response.status_code == 200 else None

    def lookup(media_type, source, media_id):
        """(picture, where it came from, junk verdict or None when the edition could not be read)"""
        try:
            image = (services.get_media_metadata(media_type, media_id, source) or {}).get("image")
        except Exception:
            image = None
        if image and image != settings.IMG_NONE:
            return image, "floppy", None
        junk = None
        if source == "openlibrary" and not skip_open_library and is_edition_id(media_id):
            edition = fetch_json(f"{OPENLIBRARY}/books/{media_id}.json")
            junk = is_junk_edition(edition) if edition else None
            for where, value in cover_candidates(edition, lambda key: fetch_json(f"{OPENLIBRARY}{key}.json")):
                if where == "openlibrary":
                    url = value if usable(value) else download_cover(value, fetch_image, local_covers.store_bytes)
                else:
                    url = amazon_cover(value, fetch_image, local_covers.store_bytes)
                if url:
                    return url, where, junk
        return None, None, junk

    def resolve(media_type, source, media_id, _title):
        key = f"{CACHE_PREFIX}:cover:{media_type}:{source}:{media_id}"
        cached = cache.get(key)
        if cached is not None:
            return cached or None
        url, where, junk = lookup(media_type, source, media_id)
        ttl = POSITIVE_SECONDS if url else NEGATIVE_SECONDS
        cache.set(key, url or "", ttl)
        if junk is not None:
            cache.set(junk_key(media_id), "1" if junk else "0", ttl)
        if url:
            sources[where] = sources.get(where, 0) + 1
        return url

    def is_junk(ident):
        return cache.get(junk_key(ident[2])) == "1"

    return resolve, is_junk, sources


def covers(req):
    from django.conf import settings
    from app.discover import tab_cache
    from app.models import DiscoverRowCache
    from users.models import User

    user = User.objects.get(id=req["user_id"], is_active=True)
    media_types = req.get("media_types") or tab_cache.get_enabled_discover_media_types(user)
    resolve, is_junk, sources = make_resolver(bool(req.get("skip_open_library")))
    budget = int(req.get("max_lookups", 80))
    out = {}
    for media_type in media_types:
        total = {"missing": 0, "filled": 0, "none": 0, "deferred": 0, "hidden": 0}
        if req.get("rebuild"):
            tab_cache.refresh_tab_cache(user, media_type, show_more=False)
        for cache_row in DiscoverRowCache.objects.filter(user=user, media_type=media_type):
            payload = cache_row.payload
            if patch_rows([payload], resolve, settings.IMG_NONE, budget, is_junk)["changed"]:
                cache_row.payload = payload
                cache_row.save(update_fields=["payload"])
        for show_more in (False, True):
            payload, _stale = tab_cache.get_tab_cache(user.id, media_type, show_more=show_more)
            if not payload:
                continue
            stats = patch_rows(payload.get("rows") or [], resolve, settings.IMG_NONE, budget, is_junk)
            if stats.pop("changed"):
                tab_cache._cache_set(tab_cache._tab_cache_key(user.id, media_type, show_more=show_more), payload, timeout=tab_cache.DISCOVER_TAB_TIMEOUT)
            for k in total:
                if k != "hidden" or not show_more:
                    total[k] += stats[k]
        out[media_type] = total
    return {"types": out, "sources": sources}


def main():
    req = json.load(sys.stdin)
    handlers = {"check": lambda: check(), "detect": lambda: detect(), "covers": lambda: covers(req)}
    result = handlers[req["op"]]() if req.get("op") in handlers else {"error": f"unknown op {req.get('op')}"}
    print("RESULT " + json.dumps(result))


if __name__ != "discover_refresh_apply":
    main()
