"""Pure model of the trending libraries: the published lists (lists.json, coming-list.json) and their details become placeholder folders and the list collections.
plan() decides each title's placeholder (folder, state, clips, badge, Top rank, list marks, sort title) or its real library item and its list marks; nfo() writes its movie.nfo or tvshow.nfo, episode_nfos() a series' Season 00 episodes. No I/O: trending.py applies the plan."""
import dataclasses
import datetime
import copy
import re
import unicodedata
import xml.etree.ElementTree as ET

LIBRARY = "Trending items"
SHOWS_LIBRARY = "Trending shows"
LIBRARIES = {"movie": LIBRARY, "tv": SHOWS_LIBRARY}
SEASON = "Season 00"
TAG = "hss-trending"
COLLECTIONS_NAME = "Collections & Trending"
PREFIX = {
    "found": "⬇ Not downloaded — choose a version (⋯ / Version) and press Play",
    "night": "✓ Requested — downloading tonight",
    "now": "✓ Requested — downloading now",
    "none": "Not able to download yet — checked daily",
    "pending": "⏳ Release check pending — the download versions follow once a release is found",
}
TV_FOUND = "⬇ Not downloaded — open Specials, choose ⬇ now or 🌙 tonight and press Play"
EPISODES = {
    "now": ("S00E01 - ⬇ Download series now", "⬇ Download series now", "Plays 10 s: at the end the series is requested and downloads now. Back cancels."),
    "night": ("S00E02 - 🌙 Download series tonight · lower power cost", "🌙 Download series tonight · lower power cost",
              "Plays 10 s: at the end the series is requested and downloads tonight, when power costs less. Back cancels."),
}
CLIPS = ("now", "night", "unavailable", "requested", "coming")
HOME = (("home-movies", "movies", "Top Switzerland · Movies"), ("home-shows", "shows", "Top Switzerland · Shows"))
HOME_KIND = {"home-movies": "movie", "home-shows": "tv"}
COMING = ("coming", "Coming soon")
# Grid position after every list; Hidden Gems (hidden-gems.py) follows with 91, the own lists (Seerr Collections page) with 92, the real collections after.
COMING_SORT = 90
USER_SORT = 92
UNMATCHED = "u"
KIND_NAME = {"movie": "Movies", "tv": "Shows"}
ART_MEMBERS = 4
# The longest clip name adds 54 bytes to the folder name; ext4 allows 255.
FOLDER_MAX_BYTES = 150
UNSAFE = re.compile(r'[/\\:*?"<>|\x00-\x1f\x7f]')
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
THUMB = "https://image.tmdb.org/t/p/w185"
TRAILER = "plugin://plugin.video.youtube/?action=play_video&videoid="
# Old on purpose: Jellyfin takes DateCreated from <dateadded>, so placeholders never top "Recently added".
DATE_ADDED = "2000-01-01 00:00:00"


@dataclasses.dataclass
class Ph:
    key: str
    kind: str
    tmdb: int | None
    season: int | None
    folder: str
    title: str
    year: int | None
    state: str
    mode: str | None
    x: str | None
    sort_title: str
    info: dict | None
    files: dict
    badge: str | None
    coming_date: str | None
    rank: int | None = None
    marks: list = dataclasses.field(default_factory=list)
    coming_ep: tuple | None = None


@dataclasses.dataclass
class Plan:
    placeholders: dict
    collections: list
    art: dict = dataclasses.field(default_factory=dict)
    real_marks: dict = dataclasses.field(default_factory=dict)
    real_dates: dict = dataclasses.field(default_factory=dict)


def collection_specs(lists):
    """[{key, name, sort "NN <name>", logo, ordered, plain}]: the two Top Switzerland home lists, Coming soon, then every row of lists.json in its order; Coming soon sorts last in the grid.
    ordered: members in list order (Top lists, Coming soon, own lists), else by sort title; plain: a row without rank numbers (lists.json "ranked": false) gives no list marks.
    The own lists (lists.json "user") follow with "92 <name>", "user": True, the creator in the art line and the overview."""
    out = [{"key": key, "name": name, "logo": None, "ordered": True} for key, _, name in HOME]
    out.append({"key": COMING[0], "name": COMING[1], "logo": None, "ordered": True})
    for r in lists.get("rows") or []:
        out.append({"key": r["id"], "name": f"{r['name']['en']} · {KIND_NAME[r['kind']]}", "logo": r.get("logo"), "ordered": r.get("type") == "top", "plain": r.get("ranked") is False})
    listed = [s for s in out if s["key"] != COMING[0]]
    for i, s in enumerate(listed, 1):
        s["sort"] = f"{i:02d} {s['name']}"
    out[len(HOME)]["sort"] = f"{COMING_SORT} {COMING[1]}"
    for r in lists.get("user") or []:
        name, owner = r["name"]["en"], r.get("owner") or "someone"
        out.append({"key": r["id"], "name": name, "logo": None, "sort": f"{USER_SORT} {name}", "user": True, "ordered": True, "art": f"{name} · by {owner}",
                    "overview": f"List by {owner}: {r.get('query') or ''}".strip()})
    return out


def entry_key(e):
    """"kind/tmdb" of a matched list entry, "u/<title, case and spacing folded>" of one TMDB did not match (accents and punctuation kept, so near-identical titles stay apart), None when neither."""
    if e.get("id") and not e.get("u"):
        return f"{e['k']}/{e['id']}"
    if e.get("u") and not e.get("id"):
        t = " ".join(unicodedata.normalize("NFC", str((e.get("t") or {}).get("en") or (e.get("t") or {}).get("de") or "")).casefold().split())
        return f"{UNMATCHED}/{t}" if any(c.isalnum() for c in t) else None
    return None


def folder_name(title, year, taken, kind="movie"):
    """"<Title> (<year>)" without characters unsafe on any filesystem, unique against taken (compared case-insensitively; the result is added to taken).
    A series colliding with a film gets " (Series)", any further collision " (2)", " (3)", …"""
    clean = " ".join(UNSAFE.sub(" ", str(title or "")).split()).strip(" .")
    suffix = f" ({year})" if year else ""
    budget = FOLDER_MAX_BYTES - len(suffix.encode()) - len(" (Series) (99)")
    if len(clean.encode()) > budget:
        clean = clean.encode()[:budget].decode("utf-8", "ignore").rstrip(" .")
    base = (clean or "Untitled") + suffix
    candidates = [base] + ([base + " (Series)"] if kind == "tv" else [])
    name = next((c for c in candidates if c.casefold() not in taken), None)
    n = 2
    while name is None:
        c = f"{candidates[-1]} ({n})"
        name = c if c.casefold() not in taken else None
        n += 1
    taken.add(name.casefold())
    return name


WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def date_label(iso, ep, today):
    """Poster date of a Coming soon title like the web card (en-GB): "Wed 4 Nov · S01E05", the year only when it is not this year; None once the day has passed."""
    try:
        d = datetime.date.fromisoformat(iso)
    except (TypeError, ValueError):
        return None
    if d < today:
        return None
    text = f"{WEEKDAYS[d.weekday()]} {d.day} {MONTHS[d.month - 1]}" + (f" {d.year}" if d.year != today.year else "")
    if ep and isinstance(ep[0], int):
        text += f" · S{ep[0]:02d}" + (f"E{ep[1]:02d}" if isinstance(ep[1], int) else "")
    return text


def _date_text(iso):
    d = datetime.date.fromisoformat(iso)
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def _files(folder, kind, state):
    """{path relative to the placeholder folder: clip}; a series keeps its clips as Season 00 episodes."""
    if kind == "tv":
        if state == "found":
            return {f"{SEASON}/{EPISODES[m][0]}.mp4": m for m in ("now", "night")}
        return {f"{SEASON}/S00E01.mp4": _clip(state)}
    if state == "found":
        return {f"{folder} - ⬇ Download movie now.mp4": "now", f"{folder} - 🌙 Download movie tonight · lower power cost.mp4": "night"}
    return {f"{folder}.mp4": _clip(state)}


def _clip(state):
    return {"none": "unavailable", "pending": "unavailable", "requested": "requested", "downloading": "requested", "coming": "coming"}[state]


def _state(entry, request):
    """(state, mode) of a title; entry is its lists.json item, None for a Coming soon title only."""
    if entry is None:
        return "coming", None
    status, mode = request or (None, None)
    if status in ("requested", "downloading"):
        return status, mode
    if status == "declined":
        return "none", None
    if entry.get("f") and entry.get("x"):
        return "found", None
    if entry.get("id") and not entry.get("o") and not entry.get("u") and entry.get("c") is None:
        return "pending", None
    return "none", None


def ordered_marks(found, order):
    """[(list key, rank)]: Top Switzerland first, then by best rank, ties in list order."""
    return sorted(found, key=lambda m: (not m[0].startswith("home-"), m[1], order[m[0]]))


def plan(lists, coming, details, owned, states):
    """Plan of placeholders {folder: Ph}, collections [(spec, [("ph", folder) | ("real", item id)])] in rank order and art {spec key: [{"p": poster, "b": backdrop}] of the first members}.
    details: {details token: tmdb_details projection} (details.json and coming.json entries); owned: {"kind/tmdb": Jellyfin item id}; states: {"kind/tmdb": (request status, mode)}.
    One placeholder per title (kind/tmdb, or u/<folded title> for an entry TMDB did not match: a title-only placeholder, unavailable, a series when its first list is a shows list): its sort title "LL-RR <title>" comes from the first collection it appears in; a popular entry wins over a Coming soon one."""
    specs = collection_specs(lists)
    by_ref = {v.get("ref"): v for v in details.values() if isinstance(v, dict) and v.get("ref")}
    entries = {s["key"]: [] for s in specs}
    for key, home_key, _ in HOME:
        entries[key] = [e for e in (lists.get("home") or {}).get(home_key) or [] if entry_key(e)]
    for r in (lists.get("rows") or []) + (lists.get("user") or []):
        entries[r["id"]] = [e for e in r.get("items") or [] if entry_key(e)]

    titles, found = {}, {}
    list_kind = {**HOME_KIND, **{r["id"]: r.get("kind") for r in lists.get("rows") or []}}
    for i, spec in enumerate(specs, 1):
        if spec["key"] == COMING[0]:
            for rank, c in enumerate((coming or {}).get("items") or [], 1):
                inf = details.get(c.get("d")) or by_ref.get(c.get("ref"))
                if inf is None:
                    continue
                key = f"{c['kind']}/{c['tmdb']}"
                t = titles.setdefault(key, {"kind": c["kind"], "tmdb": int(c["tmdb"]), "first": (i, rank), "entry": None, "info": None, "date": None})
                t["date"] = t["date"] or c.get("date")
                if "ep" not in t:
                    t["ep"] = (c["s"], c.get("e")) if isinstance(c.get("s"), int) else None
                t["info"] = t["info"] or inf
                t.setdefault("coming_rank", rank)
            continue
        for e in entries[spec["key"]]:
            key = entry_key(e)
            u = key.startswith(UNMATCHED + "/")
            t = titles.setdefault(key, {"kind": list_kind.get(spec["key"], "movie") if u else e["k"], "tmdb": None if u else int(e["id"]), "first": (i, e["r"]), "entry": None, "info": None, "date": None})
            if t["entry"] is None or (e.get("x") and not t["entry"].get("x")):
                t["entry"] = e
            t["info"] = t["info"] or details.get(e.get("d")) or by_ref.get(key)
            if e.get("r") and not spec.get("user") and not spec.get("plain") and not any(k == spec["key"] for k, _ in found.get(key, ())):
                found.setdefault(key, []).append((spec["key"], int(e["r"])))

    real = {key: owned[key] for key, t in titles.items() if key in owned}
    order = {s["key"]: i for i, s in enumerate(specs)}
    marks = {key: ordered_marks(m, order) for key, m in found.items()}
    skip = {key for key, t in titles.items() if key not in owned and t["entry"] is not None and t["entry"].get("o")}
    taken, folders, placeholders = set(), {}, {}
    for key in sorted(k for k in titles if k not in real and k not in skip):
        t = titles[key]
        e, inf = t["entry"], t["info"]
        title = (inf or {}).get("t", {}).get("en") or (e or {}).get("t", {}).get("en") or ""
        year = (e or {}).get("y") or (inf or {}).get("y") or (int(t["date"][:4]) if t["date"] else None)
        folder = folder_name(title, year, taken, t["kind"])
        state, mode = _state(e, states.get(key))
        li, rank = t["first"]
        placeholders[folder] = Ph(
            key=key, kind=t["kind"], tmdb=t["tmdb"], season=(e or {}).get("s"), folder=folder, title=title, year=year, state=state, mode=mode,
            x=e.get("x") if state == "found" else None, sort_title=f"{li:02d}-{rank:02d} {title}", info=inf, files=_files(folder, t["kind"], state),
            badge=None if state in ("coming", "pending") else state, coming_date=t["date"], rank=rank if li <= len(HOME) else None,
            marks=marks.get(key, []), coming_ep=t.get("ep"))
        folders[key] = folder

    def member(key):
        if key in real:
            return ("real", real[key])
        if key in folders:
            return ("ph", folders[key])
        return None

    def art_ref(key):
        t = titles[key]
        p = (t["entry"] or {}).get("p") or (t["info"] or {}).get("p")
        if isinstance(p, dict):
            p = p.get("en") or p.get("de")
        return {"p": p, "b": (t["info"] or {}).get("b")}

    collections, art = [], {}
    for spec in specs:
        if spec["key"] == COMING[0]:
            keys = [k for k, t in sorted(titles.items(), key=lambda kv: kv[1].get("coming_rank", 0)) if "coming_rank" in t]
        else:
            keys = [entry_key(e) for e in entries[spec["key"]]]
        collections.append((spec, [m for m in map(member, keys) if m]))
        art[spec["key"]] = [art_ref(k) for k in keys if member(k)][:ART_MEMBERS]
    dates = {real[k]: (t["date"], t.get("ep")) for k, t in titles.items() if k in real and t["kind"] == "tv" and "coming_rank" in t and t["date"]}
    return Plan(placeholders, collections, art, {real[k]: marks[k] for k in real if marks.get(k)}, dates)


def _prefix(ph):
    if ph.state == "coming":
        return f"Coming soon — {_date_text(ph.coming_date)}" if ph.coming_date else "Coming soon"
    if ph.state == "requested":
        return PREFIX["night" if ph.mode == "night" else "now"]
    if ph.state == "downloading":
        return PREFIX["now"]
    if ph.state == "found" and ph.kind == "tv":
        return TV_FOUND
    return PREFIX[ph.state]


def _xml(root):
    ET.indent(root)
    return '<?xml version="1.0" encoding="utf-8" standalone="yes"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def _add(parent, tag, value):
    if value is not None and value != "":
        ET.SubElement(parent, tag).text = str(value)


def nfo(ph):
    """movie.nfo (<movie>) or tvshow.nfo (<tvshow>) of a placeholder, UTF-8 XML: title, sort title, plot behind the state prefix, year, genres, ratings, trailers, cast, an old date added; never a <uniqueid>."""
    inf = ph.info or {}
    root = ET.Element("tvshow" if ph.kind == "tv" else "movie")
    add = _add

    add(root, "title", ph.title)
    add(root, "sorttitle", ph.sort_title)
    overview = (inf.get("o") or {}).get("en")
    add(root, "plot", _prefix(ph) + (f"\n\n{overview}" if overview else ""))
    add(root, "year", ph.year)
    for g in (inf.get("g") or {}).get("en") or []:
        add(root, "genre", g)
    sc = inf.get("sc") or {}
    add(root, "rating", sc.get("tmdb"))
    add(root, "criticrating", sc.get("rtc"))
    add(root, "mpaa", inf.get("cert"))
    for v in inf.get("v") or []:
        add(root, "trailer", TRAILER + v["key"])
    for c in inf.get("cast") or []:
        a = ET.SubElement(root, "actor")
        add(a, "name", c.get("n"))
        add(a, "role", c.get("c"))
        add(a, "thumb", THUMB + c["p"] if c.get("p") else None)
    add(root, "dateadded", DATE_ADDED)
    return _xml(root)


def nfo_name(ph):
    return "tvshow.nfo" if ph.kind == "tv" else "movie.nfo"


def episode_nfos(ph):
    """{Season 00 path: episode NFO} of a series placeholder, one per clip; {} for a film."""
    if ph.kind != "tv":
        return {}
    overview = ((ph.info or {}).get("o") or {}).get("en")
    out = {}
    for n, (path, clip) in enumerate(ph.files.items(), 1):
        if clip in EPISODES:
            _, title, plot = EPISODES[clip]
        else:
            title, plot = _prefix(ph), overview
        root = ET.Element("episodedetails")
        _add(root, "title", title)
        _add(root, "showtitle", ph.title)
        _add(root, "season", 0)
        _add(root, "episode", n)
        _add(root, "plot", plot)
        _add(root, "dateadded", DATE_ADDED)
        out[path[:-len(".mp4")] + ".nfo"] = _xml(root)
    return out


def library_id(folders, name=LIBRARY):
    return next((f.get("ItemId") for f in folders if f["Name"] == name), None)


def find_library(folders, name=LIBRARY):
    return next((f for f in folders if f["Name"] == name), None)


def hidden(config, lib_id):
    """config with lib_id added to MyMediaExcludes and LatestItemsExcludes (Latest without a parentId ignores the first); unchanged when lib_id is unresolved."""
    out = copy.deepcopy(config)
    if not lib_id:
        return out
    for key in ("MyMediaExcludes", "LatestItemsExcludes"):
        excludes = list(out.get(key) or [])
        if lib_id not in excludes:
            excludes.append(lib_id)
        out[key] = excludes
    return out
