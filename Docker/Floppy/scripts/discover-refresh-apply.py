# Runs inside floppy (manage.py shell) for scripts/discover-refresh.py: the request on stdin, one RESULT line out.
# Ops: check (are the Floppy internals still there), detect (library fingerprint per user and media type), covers (fill missing Discover covers, hide coming-soon junk, optionally rebuild the tab first).
import io
import json
import re
import sys
import time
import unicodedata
from urllib.parse import quote, urlparse

COVERS = "https://covers.openlibrary.org"
OPENLIBRARY = "https://openlibrary.org"
EDITION_ID = re.compile(r"OL\d{1,12}M")
WORK_KEY = re.compile(r"/works/OL\d{1,12}W")
ISBN = re.compile(r"\d{9}[\dX]|\d{13}")
ISBN10 = re.compile(r"\d{9}[\dX]")
AMAZON_IMAGES = "https://images-na.ssl-images-amazon.com/images/P"
GOOGLE_API = "https://www.googleapis.com/books/v1/volumes"
GOOGLE_COVERS = "https://books.google.com/books/content"
GOOGLE_ID = re.compile(r"[A-Za-z0-9_-]{6,20}")
LOCAL_COVER = re.compile(r"/covers/[0-9a-f]{64}\.(?:jpg|png|webp)")
SAME_COVER_MAX_DISTANCE = 10
MAX_AUDITS_PER_RUN = 40
MAX_COVER_BYTES = 2 * 1024 * 1024
MIN_COVER_BYTES = 1000
USER_AGENT = "Mozilla/5.0 (compatible; cover-check/1.0)"
HOST_GAP_SECONDS = 1.5
CACHE_PREFIX = "floppy-discover-refresh:v3"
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
    "app.models": ["DiscoverRowCache", "DiscoverFeedback", "Item", "Status"],
    "app.discover.filters": ["get_feedback_keys_by_media_type"],
    "app.discover.service": ["_prepare_row_from_candidates"],
}
FEEDBACK_CONTEXT = "discover-refresh"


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


MAGIC = {"image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n"}


def valid_image(content_type, body, types=("image/jpeg",)):
    kind = (content_type or "").split(";")[0].strip().lower()
    return kind in types and body[:len(MAGIC[kind])] == MAGIC[kind] and MIN_COVER_BYTES <= len(body) <= MAX_COVER_BYTES


def valid_cover_image(content_type, body):
    """Amazon answers a missing cover with a 43-byte 1x1 gif; only a real, sized JPEG counts."""
    return valid_image(content_type, body)


def download_cover(url, fetch, store):
    """Download a picture into Floppy's own cover store; returns the same-origin path, so no host is added to Floppy."""
    got = fetch(url) if url else None
    if not got or not valid_cover_image(*got):
        return None
    try:
        return store(got[1])
    except Exception:
        return None


def cover_candidates(edition, fetch_work):
    """Open Library cover sources in order (edition, work, ISBN). Amazon is not here: it needs Google's confirmation (pick_cover)."""
    return [("openlibrary", url) for url in ol_cover_urls(edition, fetch_work)]


def tokens(text):
    text = unicodedata.normalize("NFKD", str(text or "")).casefold().replace("'", "").replace("\u2019", "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return [t for t in re.findall(r"\w+", text) if t not in ("the", "a", "an")]


def _variants(title):
    head = str(title or "").split(":", 1)[0]
    return [t for t in (tokens(title), tokens(head)) if t]


def titles_match(wanted, found):
    """Same title after case, accents, punctuation and articles; one may add a subtitle or volume after at least half of the other's words, never a different volume."""
    for a in _variants(wanted):
        for b in _variants(found):
            short, long = sorted((a, b), key=len)
            if a == b or (len(short) >= 2 and long[:len(short)] == short and len(short) * 2 >= len(long)):
                return True
    return False


def wanted_titles(edition, title):
    subtitle = edition.get("subtitle")
    own = edition.get("title")
    out = [title, own, f"{own}: {subtitle}" if own and subtitle else None]
    return [t for i, t in enumerate(out) if t and t not in out[:i]]


def google_query_url(isbn, key):
    return f"{GOOGLE_API}?q=isbn:{isbn}&maxResults=5&key={quote(key, safe='')}" if isinstance(isbn, str) and ISBN.fullmatch(isbn) and key else None


def google_image_url(volume_id, zoom):
    return f"{GOOGLE_COVERS}?id={volume_id}&printsec=frontcover&img=1&zoom={int(zoom)}" if isinstance(volume_id, str) and GOOGLE_ID.fullmatch(volume_id) else None


def google_volume(payload, wanted):
    """The first Google volume whose title (or title: subtitle) matches one of the wanted titles and that has a cover; None otherwise."""
    items = payload.get("items") if isinstance(payload, dict) else None
    for item in items if isinstance(items, list) else []:
        info = item.get("volumeInfo") if isinstance(item, dict) else None
        if not isinstance(info, dict) or not isinstance(info.get("title"), str) or not info.get("imageLinks") or not google_image_url(item.get("id"), 1):
            continue
        found = [info["title"]] + ([f"{info['title']}: {info['subtitle']}"] if isinstance(info.get("subtitle"), str) else [])
        if any(titles_match(w, f) for w in wanted for f in found):
            return {"id": item["id"], "title": info["title"]}
    return None


def distance(a, b):
    """Difference hash (9x8 grey, 64 bits) distance of two pictures, None when one is unreadable: same cover ~0-3, another cover 24+."""
    try:
        from PIL import Image
        bits = []
        for body in (a, b):
            grey = Image.open(io.BytesIO(body)).convert("L").resize((9, 8), Image.Resampling.LANCZOS)
            px = list(grey.getdata())
            bits.append([px[r * 9 + c] > px[r * 9 + c + 1] for r in range(8) for c in range(8)])
    except Exception:
        return None
    return sum(x != y for x, y in zip(*bits))


def same_cover(a, b):
    d = distance(a, b)
    return d is not None and d <= SAME_COVER_MAX_DISTANCE


def _isbns(edition):
    clean = [i.replace("-", "") for i in [*(edition.get("isbn_13") or [])[:1], *(edition.get("isbn_10") or [])[:1]] if isinstance(i, str)]
    return [i for n, i in enumerate(clean) if ISBN.fullmatch(i) and i not in clean[:n]]


def pick_cover(edition, titles, key, fetch_json, fetch_image):
    """(picture bytes, "amazon" | "google") or None. Needs the Google key. Google must know the book (title) and have its own cover; Amazon's picture counts only when it shows that cover, else Google's own (larger when it shows the same)."""
    if not key:
        return None
    volume = None
    for isbn in _isbns(edition):
        volume = google_volume(fetch_json(google_query_url(isbn, key)), titles)
        if volume:
            break
    if not volume:
        return None
    thumb = fetch_image(google_image_url(volume["id"], 1))
    if not thumb or not valid_cover_image(*thumb):
        return None
    amazon_url = amazon_cover_url(isbn10_of(edition))
    amazon = fetch_image(amazon_url) if amazon_url else None
    if amazon and valid_cover_image(*amazon) and same_cover(amazon[1], thumb[1]):
        return amazon[1], "amazon"
    large = fetch_image(google_image_url(volume["id"], 2))
    if large and valid_image(*large, types=("image/jpeg", "image/png")) and same_cover(large[1], thumb[1]):
        return large[1], "google"
    return thumb[1], "google"


def audit_cover(edition, titles, local_body, key, fetch_json, fetch_image):
    """For a stored cover: "remove" when it is Amazon's picture and Google does not confirm it (or there is no key), "amazon-ok" when confirmed, "keep" when it is not Amazon's picture."""
    amazon_url = amazon_cover_url(isbn10_of(edition))
    amazon = fetch_image(amazon_url) if amazon_url else None
    if not amazon or not valid_cover_image(*amazon) or not same_cover(local_body, amazon[1]):
        return "keep"
    picked = pick_cover(edition, titles, key, fetch_json, lambda url: amazon if url == amazon_url else fetch_image(url))
    return "amazon-ok" if picked and picked[1] == "amazon" else "remove"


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


def patch_rows(rows, resolve, none, budget, is_junk=None, audit=None):
    """Fill every missing image in the rows' items and reserve items; one lookup per distinct item, at most `budget` lookups. A book without a cover that is_junk() names leaves the coming_soon rows. audit(ident, image) judges a stored local book cover: "remove" resets it to missing (and looks it up again), "amazon-ok" is reported as kept, anything else leaves it."""
    found, lookups, verdicts = {}, 0, {}
    stats = {"missing": 0, "filled": 0, "none": 0, "deferred": 0, "hidden": 0, "hidden_entries": {}, "changed": False}
    if audit:
        stats["audit"] = {"kept": [], "removed": []}
    for row in rows:
        for key in ("items", "reserve_items"):
            for item in row.get(key) or []:
                ident = (item["media_type"], item["source"], str(item["media_id"]))
                if item.get("image") and item["image"] != none:
                    if not (audit and ident[0] == "book" and LOCAL_COVER.fullmatch(str(item["image"]))):
                        continue
                    if ident not in verdicts:
                        verdicts[ident] = audit(ident, item["image"])
                        if verdicts[ident] == "amazon-ok":
                            stats["audit"]["kept"].append(item.get("title"))
                        elif verdicts[ident] == "remove":
                            stats["audit"]["removed"].append(item.get("title"))
                    if verdicts[ident] != "remove":
                        continue
                    item["image"] = none
                    stats["changed"] = True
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
        titles = {(i["media_type"], i["source"], str(i["media_id"])): i.get("title") or "" for row in rows for k in ("items", "reserve_items") for i in row.get(k) or []}
        for row in rows:
            if junk and row.get("key") == "coming_soon":
                present = _idents(row)
                _hide(row, junk)
                removed |= present - _idents(row)
        stats["hidden"] = len(removed)
        stats["hidden_entries"] = {ident: titles.get(ident, "") for ident in removed}
        stats["changed"] = stats["changed"] or bool(removed)
    return stats


def junk_to_release(held, resolve, not_junk):
    """Entries we hid through Floppy's not-interested list that are worth showing again: a cover turned up, or the edition now has an ISBN and a real date. An unreadable edition or a failing lookup keeps them hidden."""
    out = []
    for ident, title in held.items():
        try:
            if resolve(*ident, title) or not_junk(ident) is True:
                out.append(ident)
        except Exception:
            continue
    return out


def hide_in_floppy(user, entries):
    """Floppy's own per-user "not interested" list (DiscoverFeedback), the one its row builders filter against before they write the cache. Same minimal Item as Floppy's dismiss button; a user's own choice stays theirs."""
    from app.models import DiscoverFeedback, Item
    made = 0
    for (media_type, source, media_id), title in entries.items():
        item, _ = Item.objects.get_or_create(media_id=media_id, source=source, media_type=media_type, season_number=None, episode_number=None, defaults={"title": title or "", "image": ""})
        _fb, created = DiscoverFeedback.objects.get_or_create(user=user, item=item, feedback_type="not_interested", defaults={"source_context": FEEDBACK_CONTEXT, "row_key": "coming_soon"})
        made += int(created)
    return made


def held_by_us(user):
    from app.models import DiscoverFeedback
    rows = DiscoverFeedback.objects.filter(user=user, feedback_type="not_interested", source_context=FEEDBACK_CONTEXT).select_related("item")
    return {(r.item.media_type, r.item.source, str(r.item.media_id)): r.item.title or "" for r in rows}


def release_in_floppy(user, idents):
    from app.models import DiscoverFeedback
    n = 0
    for media_type, source, media_id in idents:
        n += DiscoverFeedback.objects.filter(user=user, feedback_type="not_interested", source_context=FEEDBACK_CONTEXT, item__media_type=media_type, item__source=source, item__media_id=media_id).delete()[0]
    return n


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


def make_resolver(skip_open_library, google_key=None):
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

    def fetch_google_json(url):
        spacer.wait("www.googleapis.com")
        try:
            response, body = safe_fetch.safe_fetch(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT}, max_bytes=512 * 1024, total_timeout=15)
            return json.loads(body) if response.status_code == 200 else {}
        except Exception:
            return {}

    def lookup(media_type, source, media_id, title):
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
                url = value if usable(value) else download_cover(value, fetch_image, local_covers.store_bytes)
                if url:
                    return url, where, junk
            picked = pick_cover(edition, wanted_titles(edition, title), google_key, fetch_google_json, fetch_image)
            if picked:
                try:
                    return local_covers.store_bytes(picked[0]), picked[1], junk
                except Exception:
                    pass
        return None, None, junk

    def resolve(media_type, source, media_id, title):
        key = f"{CACHE_PREFIX}:cover:{media_type}:{source}:{media_id}"
        cached = cache.get(key)
        if cached is not None:
            return cached or None
        url, where, junk = lookup(media_type, source, media_id, title)
        ttl = POSITIVE_SECONDS if url else NEGATIVE_SECONDS
        cache.set(key, url or "", ttl)
        if junk is not None:
            cache.set(junk_key(media_id), "1" if junk else "0", ttl)
        if url:
            sources[where] = sources.get(where, 0) + 1
            if where in ("amazon", "google"):
                cache.set(f"{CACHE_PREFIX}:audit:{media_id}", "ok", ttl)
        return url

    memo = {}

    def audit(ident, image):
        """Judge a stored local book cover once per 30 days; None = not now (budget, Open Library not answering)."""
        _type, source, media_id = ident
        if source != "openlibrary" or not is_edition_id(media_id):
            return "keep"
        if ident in memo:
            return memo[ident]
        marker = f"{CACHE_PREFIX}:audit:{media_id}"
        if cache.get(marker):
            return "keep"
        if len(memo) >= MAX_AUDITS_PER_RUN:
            return None
        edition = fetch_json(f"{OPENLIBRARY}/books/{media_id}.json")
        path = local_covers.path_for(image.removeprefix(local_covers.COVER_URL_PREFIX))
        if not edition or not path:
            return None
        try:
            body = path.read_bytes()
        except OSError:
            return "keep"
        memo[ident] = verdict = audit_cover(edition, wanted_titles(edition, None), body, google_key, fetch_google_json, fetch_image)
        if verdict != "remove":
            cache.set(marker, verdict, POSITIVE_SECONDS)
        return verdict

    def is_junk(ident):
        return cache.get(junk_key(ident[2])) == "1"

    def not_junk(ident):
        verdict = cache.get(junk_key(ident[2]))
        return None if verdict is None else verdict == "0"

    return resolve, is_junk, sources, audit, not_junk


def note_audit(judged, stats):
    for kind, titles in stats.get("audit", {}).items():
        judged[kind] += [t for t in titles if t not in judged[kind]]


def covers(req):
    from django.conf import settings
    from app.discover import tab_cache
    from app.models import DiscoverRowCache
    from users.models import User

    user = User.objects.get(id=req["user_id"], is_active=True)
    media_types = req.get("media_types") or tab_cache.get_enabled_discover_media_types(user)
    resolve, is_junk, sources, audit, not_junk = make_resolver(bool(req.get("skip_open_library")), req.get("google_key") or None)
    judged = {"kept": [], "removed": []}
    budget = int(req.get("max_lookups", 80))
    out = {}
    released = {}
    if "book" in media_types:
        held = held_by_us(user)
        free = junk_to_release(held, resolve, not_junk)
        if free:
            release_in_floppy(user, free)
            released = {"book": len(free)}
    hidden_entries = {}
    for media_type in media_types:
        total = {"missing": 0, "filled": 0, "none": 0, "deferred": 0, "hidden": 0, "released": released.get(media_type, 0)}
        if req.get("rebuild") or total["released"]:
            tab_cache.refresh_tab_cache(user, media_type, show_more=False)
        for cache_row in DiscoverRowCache.objects.filter(user=user, media_type=media_type):
            payload = cache_row.payload
            row_stats = patch_rows([payload], resolve, settings.IMG_NONE, budget, is_junk, audit)
            note_audit(judged, row_stats)
            hidden_entries.update(row_stats["hidden_entries"])
            if row_stats["changed"]:
                cache_row.payload = payload
                cache_row.save(update_fields=["payload"])
        for show_more in (False, True):
            payload, _stale = tab_cache.get_tab_cache(user.id, media_type, show_more=show_more)
            if not payload:
                continue
            stats = patch_rows(payload.get("rows") or [], resolve, settings.IMG_NONE, budget, is_junk, audit)
            note_audit(judged, stats)
            hidden_entries.update(stats["hidden_entries"])
            if stats.pop("changed"):
                tab_cache._cache_set(tab_cache._tab_cache_key(user.id, media_type, show_more=show_more), payload, timeout=tab_cache.DISCOVER_TAB_TIMEOUT)
            for k in ("missing", "filled", "none", "deferred", "hidden"):
                if k != "hidden" or not show_more:
                    total[k] += stats[k]
        out[media_type] = total
    if hidden_entries:
        hide_in_floppy(user, hidden_entries)
    return {"types": out, "sources": sources, "audit": judged}


def main():
    req = json.load(sys.stdin)
    handlers = {"check": lambda: check(), "detect": lambda: detect(), "covers": lambda: covers(req)}
    result = handlers[req["op"]]() if req.get("op") in handlers else {"error": f"unknown op {req.get('op')}"}
    print("RESULT " + json.dumps(result))


if __name__ != "discover_refresh_apply":
    main()
