"""Request backend for "Currently popular" (Jellyfin README "Currently popular"): any signed-in Jellyfin user may request a listed title.
POST /hss-popular/request {"id": <opaque list entry id>, "mode": "night" | "now", "check": bool}, POST /hss-popular/tv-code {} (one-time Seerr facade sign-in code for the caller), GET /hss-popular/state, GET /hss-popular/details?id=<opaque details id>, GET /hss-popular/tabs?kind=movie|tv&tab=popular|classics|intriguing (one tab of a Popular page), GET /hss-popular/health, any /hss-popular/download-blocked (always 403, one fixed pop-up to the caller's session on that DeviceId; Jellyfin README "Moonfin converted downloads off"). GET /Items/<id>/Download (Traefik, Original downloads: a phone app on a 4K title gets the phone version; Jellyfin README "Phone versions").
Details: only ids of the sidecars details.json (popular.py) and coming.json (upcoming-popularity.py), never a TMDB id, so it is no open TMDB proxy; those ids are never requestable.
The caller is checked with Jellyfin (/Users/Me with their own token, disabled = refused); only entries of the current allow-list (scripts/popular.py) with a found release can be requested, nothing free-form.
The request goes to Seerr with its API key as the caller's linked Seerr user, else as the service user "jellyfin-popular". Every decision of a signed-in caller is written to the audit log (rotated);
unauthenticated and wrong-origin hits are only counted. Limits are counted in a small SQLite file next to the log.
TV requests: a second listener on :8098 (internal network only, not published) takes Jellyfin Webhooks plugin events at POST /hook/<secret>. A Stop of a trending placeholder (trending-index.json of scripts/trending.py) played to its end (runtime - 2 s .. runtime + 30 s, from the Stop position or the tracked Play/Progress position plus unpaused time) requests the allow-list entry as the event's user in the mode of the played version, with the same limits, audit log and Seerr code; the placeholder (film and played version, or episode with its season and series) is unmarked for that user after every Stop and after a MarkPlayed (Jellyfin UserDataSaved), again after 5 s and 30 s. The flag file /state/hook-dry-run turns TV requests into checks."""
import collections
import concurrent.futures
import contextlib
import datetime
import hashlib
import http.server
import json
import os
import pathlib
import re
import secrets
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zoneinfo

SERVICE_EMAIL = "jellyfin-popular"
SERVICE_NAME = "Jellyfin popular"
SERVICE_PERMISSIONS = 32 | 128  # REQUEST + AUTO_APPROVE
ADMIN = 2
MAY_REQUEST = {"movie": 32 | 262144, "tv": 32 | 524288}  # REQUEST | REQUEST_MOVIE / REQUEST_TV
AUTO_APPROVED = {"movie": 128 | 256, "tv": 128 | 512}  # AUTO_APPROVE | AUTO_APPROVE_MOVIE / AUTO_APPROVE_TV
OIDC_PROVIDER = "holy-grail"
SOURCES = {"moonfin": "moonfin", "tv": "tv"}
TOKEN_RE = re.compile(r"^[A-Za-z0-9]{16,128}$")
DETAILS_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
TAB_KINDS = ("movie", "tv")
TAB_NAMES = ("popular", "classics", "intriguing")
AUTH_RE = re.compile(r'Token="([^"]*)"')
ALLOWED_KEYS = {"id", "mode", "check", "season", "chunk"}
CHUNK_OVER = 30  # a season with more episodes is offered only in chunks (owner 2026-11-30)
CHUNK_SIZE = 25
CHUNK_NAME_RE = re.compile(r"^[0-9]{10,}-[0-9a-f]{12}\.json$")
MAX_BODY = 2048
MAX_HOOK_BODY = 1 << 20
WATCHED_NAME_MAX = 64
WATCHED_SCAN = 1000
WATCHED_MAX = 200
TICKS = 10_000_000
TRACK_FOR = datetime.timedelta(minutes=10)
HOOK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
STATE_FRESH = datetime.timedelta(minutes=10)
AUDIT_MAX_BYTES = 1 << 20
AUDIT_KEEP = 3
KEEP_DAYS = 30
# Phone versions (Movie-Downloads README "Phone versions"): only these apps get the smaller second version on a smaller-quality download
PHONE_CLIENTS = {"Moonfin for Android", "Moonfin for iOS", "Jellyfin Android", "Jellyfin iOS", "Swiftfin iOS", "Findroid"}
# TV apps (Jellyfin README "TV downloads off"): names as /Devices lists them (2026-11-22) and as the app sources set them (Jellyfin for WebOS)
TV_CLIENTS = {"Moonfin for Android TV", "Moonfin for tvOS", "Moonfin for Tizen", "Jellyfin Android TV", "Swiftfin tvOS", "Jellyfin for Tizen", "Jellyfin for WebOS"}
# the web client on a TV names itself "Jellyfin Web" and puts the TV in the device name (jellyfin-web appHost deviceName)
WEB_CLIENT = "Jellyfin Web"
TV_WEB_DEVICES = {"Samsung Smart TV", "LG Smart TV", "Xbox One", "Sony PS4"}
# Desktop apps (Jellyfin README "Desktop downloads"): Moonfin-Core injection.dart _clientName, Jellyfin Media Player 1.x / Jellyfin Desktop 2.x nativeshell.js appName
DESKTOP_CLIENTS = {"Moonfin for Windows", "Moonfin for macOS", "Moonfin for Linux", "Jellyfin Media Player", "Jellyfin Desktop"}
# jellyfin-web apphost.js BrowserName on a computer; a phone or tablet browser adds " iPhone" / " iPad" / " Android"
DESKTOP_WEB_DEVICES = {"Chrome", "Edge Chromium", "Edge", "Firefox", "Opera", "Safari", "Web Browser"}
# clients whose smaller-quality download gets the phone version
DOWNLOAD_KINDS = ("phone", "desktop")
ITEM_ID_RE = re.compile(r"^[0-9a-f]{32}$")
CLIENT_RE = re.compile(r'Client="([^"]*)"')
DEVICE_NAME_RE = re.compile(r'\bDevice="([^"]*)"')
DEVICE_ID_HEADER_RE = re.compile(r'\bDeviceId="([^"]*)"')


def client_kind(app_name, device_name=None):
    """"tv", "phone", "desktop" or None for a Jellyfin client: the one place that classifies clients for downloads."""
    if app_name in TV_CLIENTS or (app_name == WEB_CLIENT and device_name in TV_WEB_DEVICES):
        return "tv"
    if app_name in PHONE_CLIENTS:
        return "phone"
    if app_name in DESKTOP_CLIENTS or (app_name == WEB_CLIENT and device_name in DESKTOP_WEB_DEVICES):
        return "desktop"
    return None


def header_client(auth):
    """(client, device name, device id) from a MediaBrowser auth header; jellyfin-apiclient URL-encodes the client and device names, Jellyfin decodes them."""
    def get(rx):
        m = rx.search(auth or "")
        return m.group(1) if m else None
    client, device = get(CLIENT_RE), get(DEVICE_NAME_RE)
    return (urllib.parse.unquote(client) if client is not None else None, urllib.parse.unquote(device) if device is not None else None, get(DEVICE_ID_HEADER_RE))
PHONE_ACTIVE = datetime.timedelta(minutes=15)
CHOICE_MAX = 50
CHOICE_PER_MIN = 30


def preparing_text(st):
    """What a phone version being prepared is doing, for the pop-ups and the desktop choice."""
    return {"downloading": f"{st.get('percent') or 0} % downloaded", "converting": f"{st.get('percent') or 0} % converted", "queued": "conversion starts soon",
            "checking": "virus and quality check", "searching": "searching"}.get(st.get("state"), "almost done")


def video_label(streams):
    """"4K HDR", "1080p", ... from a media source's first video stream."""
    v = next((m for m in streams or [] if isinstance(m, dict) and m.get("Type") == "Video"), None)
    if not v:
        return ""
    w, h = v.get("Width") or 0, v.get("Height") or 0
    res = "4K" if w >= 3200 or h >= 2000 else "1080p" if w >= 1800 or h >= 1000 else "720p" if w >= 1200 or h >= 700 else "SD"
    return res + (" HDR" if v.get("VideoRange") == "HDR" else "")


def is_4k_streams(streams):
    # 4K scope films are 3840 x 1600 or less: the width decides
    return any((m.get("Width") or 0) >= 3200 or (m.get("Height") or 0) >= 2000 for m in streams or [] if isinstance(m, dict) and m.get("Type") == "Video")


def jf_time(value):
    """Jellyfin's UTC time (7 decimals, Z) as an aware datetime, None if unreadable."""
    m = re.match(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?Z?$", str(value or ""))
    if not m:
        return None
    frac = (m.group(2) or ".0")[1:7].ljust(6, "0")
    return datetime.datetime.fromisoformat(m.group(1)).replace(microsecond=int(frac), tzinfo=datetime.timezone.utc)
# the original path, untouched by Traefik, so its failover can hand the same request to Jellyfin when this service is down
# /File: Moonfin falls back to it when /Download is refused (2026-11-20)
ITEM_DOWNLOAD_RE = re.compile(r"(?i)^(?:/emby|/mediabrowser)?/items/([^/]+)/(download|file)$")
PHONE_REQUEST_EVERY = 300
PHONE_SENT_KEEP_DAYS = 14  # phone-lists.py reads the same window
PHONE_PREPARING = {"downloading", "checking", "placing", "searching", "queued", "converting"}
PHONE_HEADER = "\U0001f4f1 Phone version"
PHONE_TEXT_NEW = "A smaller phone version is being prepared, usually 5 to 30 minutes. You get a \u2705 message when it is ready; then tap Download again and pick a smaller quality."
PHONE_TEXT_WAIT = "The phone version is being prepared ({what}). You get a \u2705 message when it is ready; then tap Download again and pick a smaller quality."
# fastpi's jellyfin-converted-download-block rewrites /Videos/<id>/stream?Static=false (Moonfin's smaller qualities) to this path, query unchanged
CONVERTED_RE = re.compile(r"^/hss-popular/converted/([^/]+)$")
# the client's own audio choice and session stay; its video limits (videoBitRate, maxWidth, ...) go, so Jellyfin copies the picture into the MP4 Moonfin expects
REMUX_KEEP = ("apikey", "api_key", "audiocodec", "audiobitrate", "audiochannels", "container", "playsessionid", "deviceid")
REMUX_DEFAULTS = (("container", "mp4"), ("audioCodec", "aac"))
REMUX_VIDEO_CODECS = "hevc,h264"
FLUSH_EVERY = datetime.timedelta(minutes=1)
AUTH_TTL = datetime.timedelta(seconds=30)
UPSTREAM_TIMEOUT = 8
SERVICE_TTL = datetime.timedelta(minutes=5)
NAMES_RETRY = datetime.timedelta(seconds=30)
RESET_DELAYS = (5, 30)
RESET_CAP = 500
DOWNLOAD_HEADER = "\U0001f4f1 Download"
DOWNLOAD_TEXT = "Converted downloads are switched off. Please choose 'Original'. A smaller phone version will come automatically later."
DOWNLOAD_TIMEOUT_MS = 15000
TV_HEADER = "\U0001f4fa Download"
TV_TEXT = {"en": "Downloads are not available on TV. Please download on your phone or computer.",
           "de": "Downloads sind auf dem Fernseher nicht m\u00f6glich. Bitte lade auf dem Handy oder Computer herunter."}
DOWNLOAD_NOTICE_EVERY = datetime.timedelta(minutes=2)
DOWNLOAD_NOTICE_CAP = 256
DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


class NoServiceUser(Exception):
    """The Seerr service user does not exist and may not be created here."""


class Unauthorized(Exception):
    pass


class Config:
    def __init__(self, allow_file, audit_file, request_state, origins, limit=10, days=7, daily_max=30, rate_per_min=10, list_max_age_days=9, tz="Europe/Zurich", state_db=None, audit_max_bytes=AUDIT_MAX_BYTES,
                 details_files=None, details_per_min=60, index_file=None, hook_secret=None, signal_file=None, dry_flag=None, export_file=None, identity_file=None,
                 phone_box=None, watched_secret=None, chunk_dir=None, chunk_state=None):
        self.allow_file, self.audit_file, self.request_state = pathlib.Path(allow_file), pathlib.Path(audit_file), pathlib.Path(request_state)
        self.details_files = [pathlib.Path(f) for f in details_files] if details_files else [self.allow_file.with_name("details.json"), self.allow_file.with_name("coming.json")]
        self.details_per_min = details_per_min
        self.state_db = pathlib.Path(state_db) if state_db else self.audit_file.with_name("state.db")
        self.origins, self.limit, self.days, self.daily_max, self.rate_per_min, self.list_max_age = origins, limit, days, daily_max, rate_per_min, datetime.timedelta(days=list_max_age_days)
        self.tz, self.audit_max_bytes = zoneinfo.ZoneInfo(tz), audit_max_bytes
        self.index_file = pathlib.Path(index_file) if index_file else self.allow_file.with_name("trending-index.json")
        self.hook_secret = hook_secret or None
        self.signal_file = pathlib.Path(signal_file) if signal_file else None
        self.dry_flag = pathlib.Path(dry_flag) if dry_flag else self.audit_file.with_name("hook-dry-run")
        self.export_file = pathlib.Path(export_file) if export_file else None
        self.identity_file = pathlib.Path(identity_file) if identity_file else None
        self.phone_box = phone_box or None
        self.watched_secret = watched_secret or None
        self.chunk_dir = pathlib.Path(chunk_dir) if chunk_dir else None
        self.chunk_state = pathlib.Path(chunk_state) if chunk_state else self.allow_file.with_name("chunks.json")


def chunk_count(episodes):
    """Chunks of a season (0 = requested whole): over CHUNK_OVER episodes, CHUNK_SIZE each, the last one shorter."""
    return -(-episodes // CHUNK_SIZE) if episodes > CHUNK_OVER else 0


def big_season_status(season, media):
    """A chunked season: available only when Seerr has all of it, requested only by an open Seerr request; partly there (chunks) leaves the other chunks open."""
    if not media:
        return None
    if {s.get("seasonNumber"): s.get("status") for s in media.get("seasons") or []}.get(season) == 5 or media.get("status") == 5:
        return "available"
    reqs = [r for r in media.get("requests") or [] if any(s.get("seasonNumber") == season for s in r.get("seasons") or [])]
    return "requested" if any(r.get("status") in (1, 2) for r in reqs) else None


def seerr_status(kind, season, media):
    """None, available, requested, declined, removed (requested once, gone again); a series without season = the whole series."""
    if not media:
        return None
    status = media.get("status")
    reqs = media.get("requests") or []
    if kind == "tv" and season is not None:
        status = {s.get("seasonNumber"): s.get("status") for s in media.get("seasons") or []}.get(season)
        reqs = [r for r in reqs if any(s.get("seasonNumber") == season for s in r.get("seasons") or [])]
    if status == 5:
        return "available"
    if status in (2, 3, 4) or any(r.get("status") in (1, 2) for r in reqs):
        return "requested"
    if any(r.get("status") == 3 for r in reqs):
        return "declined"
    if status in (6, 7) or any(r.get("status") == 5 for r in reqs):
        return "removed"
    return None


def badge(kind, tmdb, rs, now):
    """night / searching / unreleased / downloading for a requested title (request-state.json of the night run, ignored when older than 10 min)."""
    try:
        upd = datetime.datetime.fromisoformat(rs.get("updated"))
        upd = upd if upd.tzinfo else upd.astimezone()
        rs = rs if now - upd <= STATE_FRESH else {}
    except (TypeError, ValueError):
        rs = {}
    key = f"{kind}/{tmdb}"
    if key in (rs.get("unreleased") or {}):
        return "unreleased"
    if ((rs.get("queue") or {}).get(key) or {}).get("state") in ("downloading", "importing"):
        return "downloading"
    if key in (rs.get("searching") or {}) or key in (rs.get("noRelease") or {}):
        return "searching"
    if key in (rs.get("canWait") or []):
        return "night"
    return "searching" if rs else None


def sent_at(line):
    try:
        return str(json.loads(line).get("at") or "")
    except (ValueError, AttributeError):
        return ""


class Core:
    NoServiceUser = NoServiceUser

    def __init__(self, cfg, seerr, jellyfin, clock=None, jellyfin_admin=None):
        self.cfg, self.seerr, self.jellyfin, self.jellyfin_admin = cfg, seerr, jellyfin, jellyfin_admin
        self.resets = Resetter(self.reset)
        self.tracked = {}
        self.clock = clock or (lambda: datetime.datetime.now(datetime.timezone.utc))
        # Short critical sections only; Seerr and Jellyfin calls run outside, under the caller's own lock.
        self.lock = threading.Lock()
        self.svc_lock = threading.Lock()
        self.sent_lock = threading.Lock()
        self.export_lock = threading.Lock()
        self.user_locks = {}
        self.auth_cache, self.hits, self.cache = {}, {}, {}
        self.noise, self.flushed = collections.Counter(), None
        self.tv_codes = None
        self.notified = {}
        self.phone_asked = {}
        self.admin_id = None
        self.spawn = lambda fn: threading.Thread(target=fn, daemon=True).start()
        self.db_init()

    # --- inputs -------------------------------------------------------
    def token(self, headers):
        tok = headers.get("x-emby-token") or ""
        if not tok:
            m = AUTH_RE.search(headers.get("authorization") or "")
            tok = m.group(1) if m else ""
        return tok if TOKEN_RE.match(tok) else None

    def user(self, headers):
        tok = self.token(headers)
        if not tok:
            raise Unauthorized()
        key = hashlib.sha256(tok.encode()).hexdigest()
        now = self.clock()
        with self.lock:
            hit = self.auth_cache.get(key)
        if hit and now - hit[0] < AUTH_TTL:
            return hit[1]
        u = self.jellyfin(tok)
        policy = u.get("Policy") or {}
        user = {"id": str(u["Id"]).replace("-", "").lower(), "name": u.get("Name") or "", "disabled": bool(policy.get("IsDisabled")), "admin": policy.get("IsAdministrator") is True}
        with self.lock:
            for k in [k for k, (at, _) in self.auth_cache.items() if now - at >= AUTH_TTL]:
                del self.auth_cache[k]
            self.auth_cache[key] = (now, user)
        return user

    def allow_raw(self):
        """Every current allow-list entry, also those without a found release."""
        try:
            data = json.loads(self.cfg.allow_file.read_text())
            upd = datetime.datetime.fromisoformat(data["updated"])
            upd = upd if upd.tzinfo else upd.astimezone()
        except (OSError, ValueError, KeyError):
            return {}
        if self.clock() - upd > self.cfg.list_max_age:
            return {}
        return data.get("entries") or {}

    def allow(self):
        return {k: v for k, v in self.allow_raw().items() if v.get("res")}

    def more(self):
        """Series in the library with seasons to offer ("More seasons"): the web season choice only, never the TV / Moonfin paths (allow, allow_index)."""
        return {k: v for k, v in self.allow_raw().items() if v.get("owned") is True and v.get("kind") == "tv" and isinstance(v.get("seasons"), list)}

    def allow_index(self):
        """(kind, tmdb) -> requestable entry; rows listing the same title collapse to the first one."""
        out = {}
        for e in self.allow().values():
            out.setdefault((e.get("kind"), e.get("tmdb")), e)
        return out

    def no_release(self, kind, tmdb):
        """Listed (details sidecars or the allow-list) but without a found release, so not requestable yet."""
        if (kind, tmdb) in self.allow_index():
            return False
        if any(e.get("kind") == kind and e.get("tmdb") == tmdb and not e.get("owned") for e in self.allow_raw().values()):
            return True
        return any(isinstance(e, dict) and e.get("k") == kind and e.get("id") == tmdb for f in self.cfg.details_files for e in self.sidecar(f).values())

    def sidecar(self, path):
        """Entries of one details sidecar (parsed once per change of the file), {} when missing, broken or older than the allow-list may be."""
        try:
            st = path.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            return {}
        with self.lock:
            hit = self.cache.get(("sidecar", str(path)))
        if hit and hit[0] == sig:
            data = hit[1]
        else:
            try:
                data = json.loads(path.read_text())
                data["at"] = datetime.datetime.fromisoformat(data["updated"])
                data["at"] = data["at"] if data["at"].tzinfo else data["at"].astimezone()
                if not isinstance(data.get("entries"), dict):
                    raise ValueError
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                data = {"at": None, "entries": {}}
            with self.lock:
                self.cache[("sidecar", str(path))] = (sig, data)
        if data["at"] is None or self.clock() - data["at"] > self.cfg.list_max_age:
            return {}
        return data["entries"]

    # --- state db: requests (limits) and counters of refused anonymous hits ----------------
    @contextlib.contextmanager
    def db(self):
        con = sqlite3.connect(self.cfg.state_db, timeout=5, isolation_level=None)
        try:
            yield con
        finally:
            con.close()

    def db_init(self):
        self.cfg.state_db.parent.mkdir(parents=True, exist_ok=True)
        new = not self.cfg.state_db.exists()
        with self.db() as con:
            con.execute("CREATE TABLE IF NOT EXISTS requests (id INTEGER PRIMARY KEY, user_id TEXT NOT NULL, ref TEXT, at TEXT NOT NULL, day TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0)")
            con.execute("CREATE INDEX IF NOT EXISTS requests_at ON requests (at)")
            con.execute("CREATE TABLE IF NOT EXISTS rejects (day TEXT NOT NULL, reason TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (day, reason))")
            if new:
                self.db_import(con)
            if not con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'user_requests'").fetchone():
                con.execute("CREATE TABLE IF NOT EXISTS user_requests (user_id TEXT NOT NULL, seerr_id INTEGER NOT NULL, at TEXT, PRIMARY KEY (user_id, seerr_id))")
                self.user_requests_import(con)
            cols = {c for (_, c, *_) in con.execute("PRAGMA table_info(user_requests)")}
            for col, typ in (("source", "TEXT"), ("name", "TEXT"), ("seerr_user", "INTEGER"), ("person", "INTEGER"), ("service", "INTEGER")):
                if col not in cols:
                    con.execute(f"ALTER TABLE user_requests ADD COLUMN {col} {typ}")
            if "service" not in cols:
                self.origins_import(con)
        self.export_origins()

    def audit_lines(self):
        """Lines of the audit log and its rotations, oldest first."""
        f = self.cfg.audit_file
        for path in [f.with_name(f"{f.name}.{i}") for i in range(AUDIT_KEEP, 0, -1)] + [f]:
            try:
                yield from path.read_text().splitlines()
            except OSError:
                continue

    def user_requests_import(self, con):
        """Seerr request ids of the audit log written before the user_requests table existed."""
        for line in self.audit_lines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if not isinstance(r, dict) or r.get("decision") != "requested":
                continue
            uid, rid = r.get("userId"), r.get("requestId")
            if not isinstance(uid, str) or not uid or not isinstance(rid, int) or isinstance(rid, bool):
                continue
            try:
                at = self.iso(datetime.datetime.fromisoformat(r["at"]))
            except (KeyError, TypeError, ValueError):
                at = None
            con.execute("INSERT OR IGNORE INTO user_requests (user_id, seerr_id, at) VALUES (?, ?, ?)", (uid, rid, at))

    @staticmethod
    def origin_of(r):
        """(source, name, seerr user, person, service) of a "requested" audit record."""
        via, reason = r.get("via"), r.get("seerrVia") if r.get("via") in SOURCES else r.get("via")
        reason = reason if isinstance(reason, str) else ""
        sid = r.get("seerrUser") if isinstance(r.get("seerrUser"), int) and not isinstance(r.get("seerrUser"), bool) else None
        service = reason.startswith("service user")
        person = r.get("person") if "person" in r else (None if service else sid)
        return SOURCES.get(via, "jellyfin"), r.get("user") if isinstance(r.get("user"), str) else None, sid, person if isinstance(person, int) else None, int(service)

    def origins_import(self, con):
        """Source and person of the requests remembered before those columns existed, from the audit log."""
        for line in self.audit_lines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if not isinstance(r, dict) or r.get("decision") != "requested" or not isinstance(r.get("requestId"), int) or not isinstance(r.get("userId"), str):
                continue
            con.execute("UPDATE user_requests SET source = ?, name = ?, seerr_user = ?, person = ?, service = ? WHERE user_id = ? AND seerr_id = ? AND source IS NULL",
                        (*self.origin_of(r), r["userId"], r["requestId"]))

    def current_names(self):
        """(Jellyfin user id -> name, Seerr user id -> display name) as they are now, cached 5 min; a side that cannot be read is empty and not cached."""
        now = self.clock()
        with self.lock:
            hit = self.cache.get("current_names")
        if hit and now - hit[0] < (SERVICE_TTL if hit[2] else NAMES_RETRY):
            return hit[1]
        ok, jf, se = True, {}, {}
        if self.jellyfin_admin:
            try:
                jf = {str(u["Id"]).replace("-", "").lower(): u.get("Name") for u in self.jellyfin_admin("GET", "/Users") if isinstance(u, dict) and u.get("Id")}
            except (OSError, ValueError, KeyError, TypeError) as e:
                ok = False
                print(f"jellyfin names unreadable {type(e).__name__}", flush=True)
        try:
            se = {u["id"]: u.get("displayName") for u in self.seerr("GET", "/api/v1/user?take=1000")["results"] if isinstance(u, dict) and "id" in u}
        except (OSError, ValueError, KeyError, TypeError) as e:
            ok = False
            print(f"seerr names unreadable {type(e).__name__}", flush=True)
        with self.lock:
            self.cache["current_names"] = (now, (jf, se), ok)
        return jf, se

    @staticmethod
    def shown_name(*names):
        return next((n for n in names if isinstance(n, str) and n.strip() and "@" not in n), None)

    def refresh_origins(self):
        self.export_origins(only_changed=True)

    def export_origins(self, only_changed=False):
        """origins.json for the Seerr pages (Seerr README "Request origin"): source and the requester's current name by Seerr request id, never a Jellyfin id or a mail address."""
        f = self.cfg.export_file
        if not f:
            return
        jf, se = self.current_names()
        with self.export_lock:
            try:
                with self.db() as con:
                    rows = con.execute("SELECT seerr_id, source, name, seerr_user, person, service, user_id FROM user_requests WHERE source IS NOT NULL ORDER BY seerr_id").fetchall()
                reqs = {str(rid): {"source": src, "name": self.shown_name(jf.get(uid), se.get(person), name), "seerrUser": sid, "person": person, "service": bool(service)}
                        for rid, src, name, sid, person, service, uid in rows}
                if only_changed and reqs == self.cache.get("exported"):
                    return
                out = {"updated": self.iso(self.clock()), "requests": reqs}
                f.parent.mkdir(parents=True, exist_ok=True)
                tmp = f.with_name(f".{f.name}.tmp")
                tmp.write_text(json.dumps(out, ensure_ascii=False, sort_keys=True))
                tmp.chmod(0o644)
                os.replace(tmp, f)
                self.cache["exported"] = reqs
            except (OSError, sqlite3.Error) as e:
                print(f"origins export failed {type(e).__name__}", flush=True)

    def remember(self, user_id, seerr_id, origin=(None, None, None, None, 0)):
        with self.lock, self.db() as con:
            con.execute("INSERT OR IGNORE INTO user_requests (user_id, seerr_id, at, source, name, seerr_user, person, service) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (user_id, seerr_id, self.iso(self.clock()), *origin))
        self.export_origins()

    def requested_ids(self, user_id):
        """Seerr request ids the user made through this backend, newest first; never pruned."""
        with self.db() as con:
            return [r for (r,) in con.execute("SELECT seerr_id FROM user_requests WHERE user_id = ? ORDER BY at DESC, seerr_id DESC", (user_id,))]

    def db_import(self, con):
        """Requests of the audit log written before the state db existed."""
        try:
            lines = self.cfg.audit_file.read_text().splitlines()
        except OSError:
            return
        for line in lines:
            try:
                r = json.loads(line)
                at = datetime.datetime.fromisoformat(r["at"])
            except (ValueError, KeyError, TypeError):
                continue
            if r.get("decision") == "requested" and r.get("userId"):
                con.execute("INSERT INTO requests (user_id, ref, at, day, done) VALUES (?, ?, ?, ?, 1)", (r["userId"], r.get("ref"), self.iso(at), self.day(at)))

    def iso(self, t):
        return t.astimezone(datetime.timezone.utc).isoformat(timespec="seconds")

    def day(self, t):
        return t.astimezone(self.cfg.tz).date().isoformat()

    def counts(self, con, user_id, now, exempt=False):
        """(requests left for the user, None when exempt (Jellyfin administrators), requests of everyone today)."""
        since = self.iso(now - datetime.timedelta(days=self.cfg.days))
        mine = con.execute("SELECT COUNT(*) FROM requests WHERE user_id = ? AND at > ?", (user_id, since)).fetchone()[0]
        today = con.execute("SELECT COUNT(*) FROM requests WHERE day = ?", (self.day(now),)).fetchone()[0]
        return None if exempt else max(0, self.cfg.limit - mine), today

    def used(self, user_id):
        """(requests of the user within the limit period, requests of everyone today)."""
        now = self.clock()
        with self.db() as con:
            since = self.iso(now - datetime.timedelta(days=self.cfg.days))
            mine = con.execute("SELECT COUNT(*) FROM requests WHERE user_id = ? AND at > ?", (user_id, since)).fetchone()[0]
            return mine, self.counts(con, user_id, now, True)[1]

    def reserve(self, user_id, ref, exempt=False):
        """(left before this request, refusal or None, row id): the check and the reservation are one step, so parallel requests cannot pass the caps together."""
        now = self.clock()
        with self.lock, self.db() as con:
            con.execute("BEGIN IMMEDIATE")
            try:
                left, today = self.counts(con, user_id, now, exempt)
                if left is not None and left <= 0:
                    return left, "user limit", None
                if today >= self.cfg.daily_max:
                    return left, "daily cap", None
                rid = con.execute("INSERT INTO requests (user_id, ref, at, day) VALUES (?, ?, ?, ?)", (user_id, ref, self.iso(now), self.day(now))).lastrowid
                con.execute("DELETE FROM requests WHERE at < ?", (self.iso(now - datetime.timedelta(days=max(KEEP_DAYS, self.cfg.days + 1))),))
                return left, None, rid
            finally:
                con.execute("COMMIT")

    def settle(self, rid, ok):
        with self.lock, self.db() as con:
            con.execute("UPDATE requests SET done = 1 WHERE id = ?" if ok else "DELETE FROM requests WHERE id = ?", (rid,))

    def overview(self, user_id, exempt=False):
        now = self.clock()
        with self.db() as con:
            left, today = self.counts(con, user_id, now, exempt)
            recent = {r for (r,) in con.execute("SELECT ref FROM requests WHERE at > ?", (self.iso(now - STATE_FRESH),))}
        return left, today, recent

    def reject(self, reason):
        """Unauthenticated / wrong-origin hits: a counter, flushed to the db (and one stdout line) at most once a minute, never one log line per hit."""
        now = self.clock()
        with self.lock:
            self.noise[reason] += 1
            if self.flushed and now - self.flushed < FLUSH_EVERY:
                return
            noise, self.noise, self.flushed = self.noise, collections.Counter(), now
        with self.db() as con:
            for r, n in noise.items():
                con.execute("INSERT INTO rejects (day, reason, n) VALUES (?, ?, ?) ON CONFLICT (day, reason) DO UPDATE SET n = n + excluded.n", (self.day(now), r, n))
            con.execute("DELETE FROM rejects WHERE day < ?", (self.day(now - datetime.timedelta(days=KEEP_DAYS)),))
        print("refused " + ", ".join(f"{r} {n}" for r, n in sorted(noise.items())), flush=True)

    def db_rejects(self):
        with self.db() as con:
            return {r: n for r, n in con.execute("SELECT reason, SUM(n) FROM rejects GROUP BY reason")}

    def rejected(self):
        out = collections.Counter(self.db_rejects())
        with self.lock:
            out.update(self.noise)
        return dict(out)

    # --- audit log ----------------------------------------------------
    def audit(self, **rec):
        rec["at"] = self.clock().isoformat(timespec="seconds")
        line = json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n"
        f = self.cfg.audit_file
        with self.lock:
            f.parent.mkdir(parents=True, exist_ok=True)
            try:
                full = f.stat().st_size + len(line.encode()) > self.cfg.audit_max_bytes
            except OSError:
                full = False
            if full:
                for i in range(AUDIT_KEEP - 1, 0, -1):
                    old = f.with_name(f"{f.name}.{i}")
                    if old.exists():
                        os.replace(old, f.with_name(f"{f.name}.{i + 1}"))
                os.replace(f, f.with_name(f.name + ".1"))
            with f.open("a") as out:
                out.write(line)

    @contextlib.contextmanager
    def user_lock(self, user_id):
        with self.lock:
            lock = self.user_locks.setdefault(user_id, threading.Lock())
        with lock:
            yield

    # --- Seerr ----------------------------------------------------------
    def seerr_user(self, jf_id, create=True, name=None, kind=None):
        """(Seerr user id, why, person, match): the caller's own Seerr account when it may request the kind and is auto-approved for it, else the service user; person = the matched Seerr account (None = none or ambiguous), match = how it was found ("jellyfin", "subject", "name" or None).
        Owner's choice: any Jellyfin user may request from this page, also without a Seerr account or request right; the audit log says which applied."""
        person, why, match = self.find_person(jf_id, name)
        if person:
            p = person.get("permissions") or 0
            may = MAY_REQUEST.get(kind, 32 | 262144 | 524288)
            auto = AUTO_APPROVED.get(kind, 128 | 256 | 512)
            if p & ADMIN or (p & may and p & auto):
                return person["id"], "linked Seerr user", person["id"], match
            why = "service user: linked Seerr user not auto-approved" if p & may else "service user: linked Seerr user may not request"
        return self.service_user(create)["id"], why, person["id"] if person else None, match

    def find_person(self, jf_id, name):
        """(Seerr user, why, match): Seerr's Jellyfin link first, else the account with the same Holy Grail sign-in subject (stable across renames), else, only for accounts whose subject is unknown, the one Holy Grail sign-in with the Jellyfin user name."""
        users = [u for u in self.seerr("GET", "/api/v1/user?take=1000")["results"] if (u.get("email") or "").lower() != SERVICE_EMAIL]
        linked = next((u for u in users if str(u.get("jellyfinUserId") or "").replace("-", "").lower() == jf_id), None)
        if linked:
            return linked, None, "jellyfin"
        free = [u for u in users if not u.get("jellyfinUserId")]
        ids = self.identities()
        if ids:
            jf_subs, seerr_subs = ids
            sub = jf_subs.get(jf_id)
            hits = [u for u in free if sub and seerr_subs.get(u.get("id")) == sub]
            if len(hits) > 1:
                return None, "service user: ambiguous Seerr account", None
            if hits:
                return hits[0], None, "subject"
            free = [u for u in free if u.get("id") not in seerr_subs]
        want = (name or "").casefold()
        if not want or not free:
            return None, "service user: no Seerr account", None
        names = self.sign_in_names(users)
        if names is None:
            return None, "service user: sign-in accounts unreadable", None
        hits = [u for u in free if want in names.get(u.get("id"), ())]
        if len(hits) > 1:
            return None, "service user: ambiguous Seerr account", None
        if not hits:
            return None, "service user: no Seerr account", None
        print(f"attribution by name fallback: Seerr user {hits[0].get('id')}", flush=True)
        return hits[0], None, "name"

    def identities(self):
        """(Jellyfin user id -> subject, Seerr user id -> subject) of the Holy Grail sign-ins (scripts/identity-map.py), re-read when the file changes; the last good map while it is missing or broken, None before the first good one."""
        f = self.cfg.identity_file
        if not f:
            return None
        with self.lock:
            hit = self.cache.get("identities")
        try:
            st = f.stat()
            key = (st.st_mtime_ns, st.st_size, st.st_ino)
            if hit and hit[0] == key:
                return hit[1]
            d = json.loads(f.read_text())
            jf = {str(k).replace("-", "").lower(): v for k, v in d["jellyfin"].items() if isinstance(v, str) and v}
            se = {int(k): v for k, v in d["seerr"].items() if isinstance(v, str) and v}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            if hit:
                print(f"identity map unreadable {type(e).__name__}, keeping the last good one", flush=True)
            return hit[1] if hit else None
        with self.lock:
            self.cache["identities"] = (key, (jf, se))
        return jf, se

    def sign_in_names(self, users):
        """Seerr user id -> casefolded Holy Grail sign-in user names, cached 5 min; None (not cached) when one account's list is unreadable, so a missed duplicate cannot pick the wrong person."""
        now = self.clock()
        with self.lock:
            hit = self.cache.get("sign_in_names")
        if hit and now - hit[0] < SERVICE_TTL:
            return hit[1]
        out = {}
        for u in users:
            try:
                accts = self.seerr("GET", f"/api/v1/user/{int(u['id'])}/settings/linked-accounts")
            except (OSError, ValueError, KeyError, TypeError):
                return None
            accts = accts if isinstance(accts, list) else []
            out[u["id"]] = {str(a.get("username") or "").casefold() for a in accts
                            if isinstance(a, dict) and isinstance(a.get("provider"), dict) and a["provider"].get("slug") == OIDC_PROVIDER}
        with self.lock:
            self.cache["sign_in_names"] = (now, out)
        return out

    def service_user(self, create=True):
        """The Seerr service user "jellyfin-popular", cached 5 min; create=False never writes to Seerr and raises NoServiceUser when it is missing."""
        now = self.clock()
        with self.lock:
            hit = self.cache.get("service_user")
        if hit and now - hit[0] < SERVICE_TTL:
            return hit[1]
        svc = self.find_service_user()
        if svc is None:
            if not create:
                raise NoServiceUser()
            with self.svc_lock:
                svc = self.find_service_user()
                if svc is None:
                    svc = self.seerr("POST", "/api/v1/user", {"email": SERVICE_EMAIL, "username": SERVICE_NAME, "password": secrets.token_urlsafe(32)})
        if svc.get("permissions") != SERVICE_PERMISSIONS:
            if not create:
                raise NoServiceUser()
            self.seerr("POST", f"/api/v1/user/{svc['id']}/settings/permissions", {"permissions": SERVICE_PERMISSIONS})
            svc = {**svc, "permissions": SERVICE_PERMISSIONS}
        with self.lock:
            self.cache["service_user"] = (now, svc)
        return svc

    def find_service_user(self):
        users = self.seerr("GET", "/api/v1/user?take=1000")["results"]
        return next((u for u in users if (u.get("email") or "").lower() == SERVICE_EMAIL and u.get("userType") == 2), None)

    def now_tag(self, kind):
        svc = "radarr" if kind == "movie" else "sonarr"
        servers = self.seerr("GET", f"/api/v1/service/{svc}")
        default = next((s for s in servers if s.get("isDefault") and not s.get("is4k")), None)
        if not default:
            return None
        tags = self.seerr("GET", f"/api/v1/service/{svc}/{default['id']}").get("tags") or []
        return next((t["id"] for t in tags if t.get("label") == "download-now"), None)

    def media_list(self):
        now = self.clock()
        hit = self.cache.get("media")
        if hit and now - hit[0] < datetime.timedelta(seconds=60):
            return hit[1]
        out = {}
        for m in self.seerr("GET", "/api/v1/media?take=1000&filter=all").get("results") or []:
            out[f"{m.get('mediaType')}/{m.get('tmdbId')}"] = m
        self.cache["media"] = (now, out)
        return out

    def request_state(self):
        try:
            return json.loads(self.cfg.request_state.read_text())
        except (OSError, ValueError):
            return {}

    # --- endpoints ------------------------------------------------------
    def handle(self, method, path, headers, body):
        headers = {str(k).lower(): v for k, v in headers.items()}
        path, _, query = path.partition("?")
        if path == "/hss-popular/health" and method == "GET":
            return 200, {"ok": True}
        if path == "/hss-popular/state" and method == "GET":
            return self.state(headers)
        if path == "/hss-popular/details" and method == "GET":
            return self.details(headers, query)
        if path == "/hss-popular/tabs" and method == "GET":
            return self.tabs(headers, query)
        if path == "/hss-popular/request" and method == "POST":
            return self.request(headers, body)
        if path == "/hss-popular/tv-code" and method == "POST":
            return self.tv_code(headers, body)
        if path == "/hss-popular/download-choice" and method == "POST":
            return self.download_choice(headers, body)
        m = ITEM_DOWNLOAD_RE.match(path)
        if m and method == "GET":
            return self.phone_download(m.group(1).lower(), headers, query, "File" if m.group(2).lower() == "file" else "Download")
        m = CONVERTED_RE.match(path)
        if m:
            return self.converted_download(m.group(1).lower(), headers, query)
        if path == "/hss-popular/download-blocked":
            return self.download_blocked(query)
        return 404, {"error": "not found"}

    def watched(self, headers, query):
        """Internal (WatchedHandler, 8100): the Jellyfin items a user played or started (any play, even seconds: a LastPlayedDate), newest play first, as {"movie": [TMDB ids], "tv": [TVDB ids]} for the report site's "recently watched" sort (Seerr README "Problem reports").
        The user is the Jellyfin user whose name equals ?user= (case-insensitive, exactly one); only the shared secret in X-Watched-Secret lets a caller ask."""
        h = {str(k).lower(): v for k, v in headers.items()}
        want, got = self.cfg.watched_secret, h.get("x-watched-secret")
        if not want or not isinstance(got, str) or not secrets.compare_digest(got.encode(), want.encode()):
            return 403, {"error": "forbidden"}
        names = urllib.parse.parse_qs(query or "", max_num_fields=8).get("user") or []
        name = names[0].strip() if names else ""
        if not name or len(name) > WATCHED_NAME_MAX:
            return 400, {"error": "bad request"}
        if not self.jellyfin_admin:
            return 503, {"error": "unavailable"}
        try:
            hits = [u for u in self.jellyfin_admin("GET", "/Users") or [] if isinstance(u, dict) and str(u.get("Name") or "").casefold() == name.casefold()]
            uid = str(hits[0].get("Id") or "").replace("-", "").lower() if len(hits) == 1 else None
            if not uid or not ITEM_ID_RE.match(uid):
                return 404, {"error": "no such user"}
            played = (self.jellyfin_admin("GET", f"/Items?userId={uid}&Recursive=true&IncludeItemTypes=Movie%2CEpisode&SortBy=DatePlayed&SortOrder=Descending"
                                                 f"&Fields=ProviderIds%2CUserData&EnableTotalRecordCount=false&Limit={WATCHED_SCAN}") or {}).get("Items") or []
            movies, series = [], []
            for it in played:
                if not isinstance(it, dict) or not isinstance(it.get("UserData"), dict) or not it["UserData"].get("LastPlayedDate"):
                    continue
                if it.get("Type") == "Movie":
                    self.add_id(movies, (it.get("ProviderIds") or {}).get("Tmdb"))
                elif it.get("Type") == "Episode":
                    sid = self.hook_id(it.get("SeriesId"))
                    if sid and sid not in series:
                        series.append(sid)
            tv = []
            for i in range(0, len(series), 50):
                chunk = series[i:i + 50]
                got = {self.hook_id(x.get("Id")): x for x in (self.jellyfin_admin("GET", f"/Items?userId={uid}&ids={','.join(chunk)}&Fields=ProviderIds") or {}).get("Items") or [] if isinstance(x, dict)}
                for sid in chunk:
                    self.add_id(tv, ((got.get(sid) or {}).get("ProviderIds") or {}).get("Tvdb"))
        except Exception as e:  # noqa: BLE001
            print(f"watched failed {type(e).__name__}", flush=True)
            return 502, {"error": "upstream"}
        return 200, {"movie": movies[:WATCHED_MAX], "tv": tv[:WATCHED_MAX]}

    @staticmethod
    def add_id(out, value):
        v = str(value or "")
        if re.fullmatch(r"[1-9][0-9]{0,9}", v) and int(v) not in out:
            out.append(int(v))

    def download_blocked(self, query):
        """Traefik sends Moonfin's converted downloads here: always 403; the caller's own session on that DeviceId gets one fixed pop-up per DOWNLOAD_NOTICE_EVERY."""
        q = {k.lower(): v[0] for k, v in urllib.parse.parse_qs(query, max_num_fields=64).items()}
        device, token = q.get("deviceid") or "", q.get("apikey") or q.get("api_key") or ""
        if self.jellyfin_admin and DEVICE_ID_RE.match(device) and TOKEN_RE.match(token) and self.mark_notice(device):
            self.spawn(lambda: self.notify_device(device, token))
        return 403, {"error": "Converted downloads are switched off, choose Original"}

    def phone_download(self, item, headers, query, endpoint="Download"):
        """Traefik sends Original downloads (/Items/<id>/Download and /File, path unchanged) here: a TV client is refused (tv_refused), everything else gets the original file,
        a 302 back to Jellyfin with hssPhone=1, which Traefik passes straight through; so does any error. Smaller qualities get the phone version: converted_download."""
        if not ITEM_ID_RE.match(item):
            return 404, {"error": "not found"}
        auth = headers.get("x-emby-authorization") or headers.get("authorization") or ""
        named, device_name = CLIENT_RE.search(auth), DEVICE_NAME_RE.search(auth)
        pairs = [(k, v) for k, v in urllib.parse.parse_qsl(query, keep_blank_values=True, max_num_fields=64) if k.lower() != "hssphone"]
        original = 302, {"location": f"/Items/{item}/{endpoint}?" + urllib.parse.urlencode(pairs + [("hssPhone", "1")])}
        q = {k.lower(): v for k, v in pairs}
        token = q.get("apikey") or q.get("api_key") or self.token(headers) or ""
        if named and client_kind(named.group(1), device_name.group(1) if device_name else None) == "tv":
            return self.tv_refused(token, (DEVICE_ID_HEADER_RE.search(auth) or [None, ""])[1])
        if named or not self.jellyfin_admin or not TOKEN_RE.match(token):
            return original
        try:
            tv = self.recent_device(self.jellyfin(token))
            if tv and client_kind(tv.get("AppName"), tv.get("Name")) == "tv" and tv.get("Id"):
                return self.tv_refused(token, tv["Id"])
        except Exception as e:  # noqa: BLE001
            print(f"original download: {type(e).__name__}, original sent", flush=True)
        return original

    def converted_download(self, item, headers, query):
        """Moonfin's smaller-quality downloads (High/Medium/Low/Mobile: /Videos/<id>/stream?Static=false, rewritten by fastpi's jellyfin-converted-download-block, query unchanged).
        Owner 2026-11-22: every smaller quality on a phone app gets the same 1080p phone version. Ready: 302 to Jellyfin's MP4 remux of it (video copied, the client's audio choice);
        being prepared or new: pop-up and 503 (Traefik makes it 403; Moonfin never falls back on a converted download); a title that is not 4K or has no smaller version: its own
        file remuxed the same way. A TV is refused as on an Original download; every other client keeps the old refusal ("choose Original")."""
        pairs = [(k, v) for k, v in urllib.parse.parse_qsl(query, keep_blank_values=True, max_num_fields=64) if k.lower() != "hssphone"]
        q = {k.lower(): v for k, v in pairs}
        token = q.get("apikey") or q.get("api_key") or self.token(headers) or ""
        auth = headers.get("x-emby-authorization") or headers.get("authorization") or ""
        named, device_name = CLIENT_RE.search(auth), DEVICE_NAME_RE.search(auth)
        if named and client_kind(named.group(1), device_name.group(1) if device_name else None) == "tv":
            return self.tv_refused(token, (DEVICE_ID_HEADER_RE.search(auth) or [None, ""])[1])
        if not ITEM_ID_RE.match(item) or not self.jellyfin_admin or not TOKEN_RE.match(token):
            return self.download_blocked(query)
        try:
            user = self.jellyfin(token)
            if (user.get("Policy") or {}).get("IsDisabled"):
                return self.download_blocked(query)
            if not named:
                tv = self.recent_device(user)
                if tv and client_kind(tv.get("AppName"), tv.get("Name")) == "tv" and tv.get("Id"):
                    return self.tv_refused(token, tv["Id"])
            session = self.phone_session(user, headers)
        except Exception as e:  # noqa: BLE001
            print(f"converted download: {type(e).__name__}, refused", flush=True)
            return self.download_blocked(query)
        if not session:
            return self.download_blocked(query)
        try:
            if not self.cfg.phone_box:
                return self.remux(item, item, pairs)
            st = self.phone_state(item)
            if st.get("state") == "ready" and st.get("phoneItem") and ITEM_ID_RE.match(str(st["phoneItem"])):
                print("converted download: phone version sent", flush=True)
                self.record_sent(item, st["phoneItem"], user, session)
                return self.remux(item, str(st["phoneItem"]), pairs)
            if st.get("state") in PHONE_PREPARING:
                what = preparing_text(st)
                if self.mark_notice("phone:" + str(session.get("DeviceId"))):
                    self.phone_message(session, PHONE_TEXT_WAIT.format(what=what))
                return 503, {"error": "phone version being prepared"}
            if st.get("state") or not self.is_4k(item):
                return self.remux(item, item, pairs)
            if self.ask_phone(item, user, session):
                self.phone_message(session, PHONE_TEXT_NEW)
            return 503, {"error": "phone version being prepared"}
        except Exception as e:  # noqa: BLE001
            print(f"converted download: {type(e).__name__}, own file sent", flush=True)
            return self.remux(item, item, pairs)

    def remux(self, item, target, pairs):
        """302 to Jellyfin's progressive MP4 of target without the client's video limits: Jellyfin copies an HEVC or H.264 picture (tested 2026-11-22: "-codec:v:0 copy", ~100x speed)."""
        kept = [(k, v) for k, v in pairs if k.lower() in REMUX_KEEP]
        have = {k.lower() for k, _ in kept}
        q = {k.lower(): v for k, v in pairs}
        audio = self.audio_index(item, target, q.get("audiostreamindex"))
        out = ([("MediaSourceId", target)] + kept + [(k, v) for k, v in REMUX_DEFAULTS if k.lower() not in have]
               + [("Static", "false"), ("videoCodec", REMUX_VIDEO_CODECS)] + ([("AudioStreamIndex", str(audio))] if audio is not None else []) + [("hssPhone", "1")])
        return 302, {"location": f"/Videos/{target}/stream?" + urllib.parse.urlencode(out)}

    def audio_index(self, item, target, index):
        """The client's audio stream index on target: the same index on the item itself, else the first track of the same language on the phone version, else None (Jellyfin's default)."""
        if not re.fullmatch(r"[0-9]{1,3}", str(index or "")):
            return None
        if target == item:
            return int(index)
        try:
            if not self.admin_id:
                self.admin_id = next(u["Id"] for u in self.jellyfin_admin("GET", "/Users") or [] if (u.get("Policy") or {}).get("IsAdministrator"))
            found = ((self.jellyfin_admin("GET", f"/Items?ids={item}&userId={self.admin_id}&Fields=MediaSources") or {}).get("Items") or [{}])[0]
            audio = {str(s.get("Id") or "").replace("-", "").lower(): [m for m in s.get("MediaStreams") or [] if m.get("Type") == "Audio"] for s in found.get("MediaSources") or []}
            lang = next((m.get("Language") for m in audio.get(item, []) if m.get("Index") == int(index)), None)
            return next((m["Index"] for m in audio.get(target, []) if lang and m.get("Language") == lang and isinstance(m.get("Index"), int)), None)
        except Exception as e:  # noqa: BLE001
            print(f"converted download: audio streams unreadable ({type(e).__name__})", flush=True)
            return None

    def download_choice(self, headers, body):
        """Desktop web client and Jellyfin Media Player (Jellyfin README "Desktop downloads"): {"items": [ids]} -> {"choice": false} or the full file and phone version
        of each title the caller can see; {"items", "pick": "phone"} -> the file to download per title (ready phone version, else its own file when it can have none),
        phone versions being prepared, and the ones ordered now (same request file as a phone). Only a desktop client (client_kind) gets a choice."""
        if (headers.get("origin") or "") not in self.cfg.origins:
            self.reject("bad origin")
            return 403, {"error": "origin"}
        if (headers.get("content-type") or "").split(";")[0].strip().lower() != "application/json":
            self.reject("not JSON")
            return 415, {"error": "JSON only"}
        if len(body) > MAX_BODY:
            self.reject("too large")
            return 413, {"error": "too large"}
        try:
            user = self.user(headers)
        except Unauthorized:
            self.reject("unauthenticated")
            return 401, {"error": "sign in to Jellyfin"}
        if user["disabled"]:
            return 403, {"error": "account disabled"}
        if not self.rate_ok(user["id"], "choice", CHOICE_PER_MIN):
            return 429, {"error": "slow down"}
        try:
            req = json.loads(body)
        except ValueError:
            return 400, {"error": "bad JSON"}
        items = req.get("items") if isinstance(req, dict) else None
        if (not isinstance(req, dict) or set(req) - {"items", "pick"} or req.get("pick", "phone") != "phone" or not isinstance(items, list) or not 0 < len(items) <= CHOICE_MAX
                or not all(isinstance(i, str) and ITEM_ID_RE.match(i) for i in items)):
            return 400, {"error": "only {items: [ids], pick: phone}"}
        client, device_name, device_id = header_client(headers.get("x-emby-authorization") or headers.get("authorization") or "")
        if client_kind(client, device_name) != "desktop":
            return 200, {"choice": False}
        ids = list(dict.fromkeys(items))
        try:
            found = (self.jellyfin_admin("GET", f"/Items?ids={','.join(ids)}&userId={user['id']}&Fields=MediaSources%2CMediaStreams") or {}).get("Items") or []
        except Exception as e:  # noqa: BLE001
            print(f"download choice: {type(e).__name__}", flush=True)
            return 502, {"error": "upstream"}
        offers = {}
        for it in found:
            iid = str((it or {}).get("Id") or "").replace("-", "").lower()
            if iid in ids and it.get("Type") in ("Movie", "Episode"):
                offers[iid] = self.offer(iid, it)
        if "pick" not in req:
            if not any(o["phone"] for o in offers.values()):
                return 200, {"choice": False}
            return 200, {"choice": True, "items": {i: {k: v for k, v in o.items() if k != "phoneItem"} for i, o in offers.items()}}
        session = {"DeviceId": device_id if device_id and DEVICE_ID_RE.match(device_id) else None}
        out = {"downloads": [], "preparing": [], "ordered": []}
        for iid in ids:
            o = offers.get(iid)
            phone = (o or {}).get("phone") or {}
            if not o:
                continue
            if phone.get("state") == "ready":
                out["downloads"].append({"item": iid, "file": o["phoneItem"]})
                self.record_sent(iid, o["phoneItem"], {"Id": user["id"]}, session)
            elif phone.get("state") == "preparing":
                out["preparing"].append({"item": iid, "what": phone["what"]})
            elif phone.get("state") == "order":
                self.ask_phone(iid, {"Id": user["id"]}, session)
                out["ordered"].append(iid)
            else:
                out["downloads"].append({"item": iid, "file": iid})
        print(f"download choice: phone version {len(out['downloads'])} files, {len(out['preparing'])} preparing, {len(out['ordered'])} ordered", flush=True)
        return 200, out

    def offer(self, iid, item):
        """{"name", "full", "phone" (None when this title can have no phone version), "phoneItem"} for one title."""
        sources = {str(s.get("Id") or "").replace("-", "").lower(): s for s in item.get("MediaSources") or [] if isinstance(s, dict)}
        own = sources.get(iid) or {}
        st = self.phone_state(iid)
        phone, phone_item = None, None
        if st.get("state") == "ready":
            phone_item = str(st.get("phoneItem") or "")
            src = sources.get(phone_item) if ITEM_ID_RE.match(phone_item) else None
            phone = {"state": "ready", "size": src.get("Size"), "label": video_label(src.get("MediaStreams"))} if src else None
        elif st.get("state") in PHONE_PREPARING:
            phone = {"state": "preparing", "what": preparing_text(st)}
        elif not st.get("state") and is_4k_streams(item.get("MediaStreams")):
            phone = {"state": "order"}
        return {"name": item.get("Name") or "", "full": {"size": own.get("Size"), "label": video_label(own.get("MediaStreams") or item.get("MediaStreams"))}, "phone": phone, "phoneItem": phone_item}

    def tv_refused(self, token, device):
        """A TV client asked for an Original download: refused, one pop-up in its own session. 503, not 403: Moonfin falls back to the plain stream (the file itself) on a 4xx and stops on a 5xx."""
        if self.jellyfin_admin and DEVICE_ID_RE.match(device) and TOKEN_RE.match(token) and self.mark_notice("tv:" + device):
            self.spawn(lambda: self.send_notice(device, token, lambda user: (TV_HEADER, TV_TEXT[self.language(user)])))
        print("tv download: refused", flush=True)
        return 503, {"error": "downloads are not available on TV"}

    def language(self, user):
        """"de" when the user's Jellyfin display language is German, else "en"."""
        try:
            prefs = self.jellyfin_admin("GET", f"/DisplayPreferences/usersettings?userId={urllib.parse.quote(str(user.get('Id') or ''), safe='')}&client=emby") or {}
            return "de" if str((prefs.get("CustomPrefs") or {}).get("language") or "").lower().startswith("de") else "en"
        except Exception:  # noqa: BLE001
            return "en"

    def recent_device(self, user):
        """The user's most recently active Jellyfin device within PHONE_ACTIVE, else None."""
        uid = urllib.parse.quote(str(user.get("Id") or ""), safe="")
        devices = (self.jellyfin_admin("GET", f"/Devices?userId={uid}") or {}).get("Items") or []
        now = self.clock()
        recent = [(t, d) for d in devices if d.get("LastUserId") == user.get("Id") for t in [jf_time(d.get("DateLastActivity"))] if t and now - t <= PHONE_ACTIVE]
        return max(recent, key=lambda x: x[0])[1] if recent else None

    def phone_session(self, user, headers):
        """{"DeviceId", "Id" (its live session or None)} when this download comes from a phone or desktop app (DOWNLOAD_KINDS), else None.
        Phone apps keep no Jellyfin session while idle (Moonfin for Android, 2026-11-20), so the user's devices decide: the most recently active one
        within PHONE_ACTIVE (the app asks for the item's details right before it downloads) must be a phone or desktop app."""
        # the request's own client name decides when it sends one (Moonfin's downloader sends none and a browser-like User-Agent, so that is no signal)
        named, device_name, _ = header_client(headers.get("x-emby-authorization") or headers.get("authorization") or "")
        if named is not None and client_kind(named, device_name) not in DOWNLOAD_KINDS:
            print("phone download: original (client is no phone or desktop app)", flush=True)
            return None
        device = self.recent_device(user)
        if not device:
            print("phone download: original (no device active lately)", flush=True)
            return None
        if client_kind(device.get("AppName"), device.get("Name")) not in DOWNLOAD_KINDS or not device.get("Id"):
            print(f"phone download: original (latest device is {str(device.get('AppName'))[:40]})", flush=True)
            return None
        sessions = self.jellyfin_admin("GET", "/Sessions?deviceId=" + urllib.parse.quote(str(device["Id"]), safe="")) or []
        live = next((x for x in sessions if x.get("DeviceId") == device["Id"] and x.get("UserId") == user.get("Id") and x.get("Id")), None)
        return {"DeviceId": device["Id"], "Id": live.get("Id") if live else None}

    def phone_state(self, item):
        try:
            data = json.loads(pathlib.Path(self.cfg.phone_box, "state.json").read_text())
        except (OSError, ValueError):
            return {}
        x = (data.get("items") or {}).get(item) if isinstance(data, dict) else None
        return x if isinstance(x, dict) else {}

    def is_4k(self, item):
        if not self.admin_id:
            self.admin_id = next(u["Id"] for u in self.jellyfin_admin("GET", "/Users") or [] if (u.get("Policy") or {}).get("IsAdministrator"))
        got = self.jellyfin_admin("GET", f"/Items?ids={item}&userId={self.admin_id}&Fields=MediaStreams") or {}
        found = (got.get("Items") or [{}])[0]
        return found.get("Type") in ("Movie", "Episode") and is_4k_streams(found.get("MediaStreams"))

    def ask_phone(self, item, user, session):
        now = self.clock()
        with self.lock:
            last = self.phone_asked.get(item)
            if last and now - last < datetime.timedelta(seconds=PHONE_REQUEST_EVERY):
                return False
            self.phone_asked[item] = now
        d = pathlib.Path(self.cfg.phone_box, "requests")
        tmp = d / f".{item}.tmp"
        tmp.write_text(json.dumps({"item": item, "user": user.get("Id"), "device": session.get("DeviceId")}))
        os.replace(tmp, d / f"{item}-{int(now.timestamp())}.json")
        print("phone download: requested", flush=True)
        return True

    def record_sent(self, item, phone_item, user, session):
        """One line per phone version handed to a phone, for the "On your phone" home row (Jellyfin/scripts/phone-lists.py)."""
        at = self.clock().astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        line = json.dumps({"at": at, "user": user.get("Id"), "device": session.get("DeviceId"), "item": item, "phoneItem": phone_item})
        path = pathlib.Path(self.cfg.phone_box, "sent.jsonl")
        keep_from = (self.clock() - datetime.timedelta(days=PHONE_SENT_KEEP_DAYS)).astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            with self.sent_lock:
                try:
                    old = path.read_text(errors="replace").splitlines()
                except FileNotFoundError:
                    old = []
                kept = [l for l in old if sent_at(l) >= keep_from]
                tmp = path.with_name(".sent.jsonl.tmp")
                tmp.write_text("".join(l + "\n" for l in kept) + line + "\n")
                os.replace(tmp, path)
        except OSError as e:
            print(f"phone download: not recorded ({type(e).__name__})", flush=True)

    def phone_message(self, session, text):
        if not session.get("Id"):
            return
        sid = urllib.parse.quote(str(session["Id"]), safe="")
        self.spawn(lambda: self.jellyfin_admin("POST", f"/Sessions/{sid}/Message", {"Header": PHONE_HEADER, "Text": text, "TimeoutMs": DOWNLOAD_TIMEOUT_MS}))

    def mark_notice(self, device):
        now = self.clock()
        with self.lock:
            for d in [d for d, t in self.notified.items() if now - t >= DOWNLOAD_NOTICE_EVERY]:
                del self.notified[d]
            if device in self.notified or len(self.notified) >= DOWNLOAD_NOTICE_CAP:
                return False
            self.notified[device] = now
            return True

    def notify_device(self, device, token):
        self.send_notice(device, token, lambda user: (DOWNLOAD_HEADER, DOWNLOAD_TEXT))

    def send_notice(self, device, token, texts):
        """A pop-up (header, text from texts(user)) in the token user's own session on that device."""
        try:
            user = self.jellyfin(token)
            if (user.get("Policy") or {}).get("IsDisabled"):
                return
            sessions = self.jellyfin_admin("GET", "/Sessions?deviceId=" + urllib.parse.quote(device, safe="")) or []
            for s in sessions:
                if s.get("DeviceId") == device and s.get("UserId") == user.get("Id") and s.get("Id"):
                    self.jellyfin_admin("POST", f"/Sessions/{urllib.parse.quote(str(s['Id']), safe='')}/Message", dict(zip(("Header", "Text"), texts(user)), TimeoutMs=DOWNLOAD_TIMEOUT_MS))
                    print("download notice sent", flush=True)
                    return
            print("download notice: no session", flush=True)
        except Unauthorized:
            print("download notice: bad token", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"download notice failed {type(e).__name__}", flush=True)

    def state(self, headers):
        try:
            user = self.user(headers)
        except Unauthorized:
            self.reject("unauthenticated")
            return 401, {"error": "sign in to Jellyfin"}
        if user["disabled"]:
            return 403, {"error": "account disabled"}
        left, today, recent = self.overview(user["id"], user.get("admin"))
        media = self.media_list()
        rs = self.request_state()
        now = self.clock()
        entries = {}
        chunks = None
        for x, e in {**self.allow(), **self.more()}.items():
            m = media.get(f"{e['kind']}/{e['tmdb']}")
            if e["kind"] == "tv" and isinstance(e.get("seasons"), list):
                if chunks is None:
                    chunks = self.chunk_states()
                entries[x] = self.series_state(e, m, recent, chunks, badge(e["kind"], e["tmdb"], rs, now))
                continue
            st = seerr_status(e["kind"], e["season"], m)
            st = "owned" if st == "available" else "requested" if st == "requested" or e["ref"] in recent else "declined" if st == "declined" else "requestable"
            entries[x] = {"state": st, "badge": badge(e["kind"], e["tmdb"], rs, now) if st == "requested" else None}
        return 200, {"limit": self.cfg.limit, "days": self.cfg.days, "left": left, "dailyFull": today >= self.cfg.daily_max, "entries": entries}

    def series_state(self, e, media, recent, chunks, series_badge):
        """A series card: requestable while any offered season or chunk is; seasons / chunks list only what is not requestable ("n" / "n:i"); requested = how many are on their way."""
        seasons, parts, states = {}, {}, []
        for n, eps in self.seasons_of(e).items():
            k = chunk_count(eps)
            if not k:
                st = seerr_status("tv", n, media)
                st = "owned" if st == "available" else "requested" if st == "requested" or self.ref_of(e, n) in recent else "declined" if st == "declined" else "requestable"
                states.append(st)
                if st != "requestable":
                    seasons[str(n)] = {"state": st, "badge": series_badge if st == "requested" else None}
                continue
            whole = big_season_status(n, media)
            for i in range(k):
                ref = self.ref_of(e, n, i)
                st = "owned" if whole == "available" else whole or chunks.get(ref) or ("queued" if ref in recent else "requestable")
                states.append("requestable" if st == "failed" else st)
                if st != "requestable":
                    parts[f"{n}:{i}"] = {"state": st}
        busy = sum(1 for s in states if s in ("requested", "queued"))
        st = "requestable" if "requestable" in states else "owned" if states and all(s == "owned" for s in states) else "declined" if states and all(s == "declined" for s in states) else "requested"
        return {"state": st, "badge": series_badge if st == "requested" else None, "requested": busy, "seasons": seasons, "chunks": parts}

    def rate_ok(self, user_id, bucket="request", per_min=None):
        now = self.clock()
        minute = datetime.timedelta(minutes=1)
        key = (bucket, user_id)
        with self.lock:
            for k in [k for k, v in self.hits.items() if not v or now - v[-1] >= minute]:
                del self.hits[k]
            recent = [t for t in self.hits.get(key, []) if now - t < minute]
            if len(recent) >= (per_min or self.cfg.rate_per_min):
                return False
            self.hits[key] = recent + [now]
            return True

    def details(self, headers, query):
        try:
            user = self.user(headers)
        except Unauthorized:
            self.reject("unauthenticated")
            return 401, {"error": "sign in to Jellyfin"}
        if user["disabled"]:
            return 403, {"error": "account disabled"}
        if not self.rate_ok(user["id"], "details", self.cfg.details_per_min):
            return 429, {"error": "slow down"}
        try:
            q = urllib.parse.parse_qs(query, keep_blank_values=True, strict_parsing=bool(query), max_num_fields=2)
        except ValueError:
            return 400, {"error": "only ?id="}
        ids = q.get("id") or []
        if set(q) != {"id"} or len(ids) != 1 or not DETAILS_ID_RE.match(ids[0]):
            return 400, {"error": "only ?id="}
        for f in self.cfg.details_files:
            entry = self.sidecar(f).get(ids[0])
            if isinstance(entry, dict):
                return 200, {"details": {k: v for k, v in entry.items() if k != "ref"}}
        return 404, {"error": "unknown"}

    def tab_page(self, kind, tab):
        """tabs-<kind>-<tab>.json next to the allow-list (parsed once per change of the file); None when missing, broken or older than the allow-list may be."""
        path = self.cfg.allow_file.with_name(f"tabs-{kind}-{tab}.json")
        try:
            st = path.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            return None
        with self.lock:
            hit = self.cache.get(("tabs", kind, tab))
        if hit and hit[0] == sig:
            page = hit[1]
        else:
            try:
                page = json.loads(path.read_text())
                at = datetime.datetime.fromisoformat(page["updated"])
                page = {"at": at if at.tzinfo else at.astimezone(), "body": {"updated": page["updated"], "rows": list(page["rows"]), "items": dict(page["items"])}}
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                page = None
            with self.lock:
                self.cache[("tabs", kind, tab)] = (sig, page)
        if page is None or self.clock() - page["at"] > self.cfg.list_max_age:
            return None
        return page["body"]

    def tabs(self, headers, query):
        try:
            user = self.user(headers)
        except Unauthorized:
            self.reject("unauthenticated")
            return 401, {"error": "sign in to Jellyfin"}
        if user["disabled"]:
            return 403, {"error": "account disabled"}
        if not self.rate_ok(user["id"], "tabs", self.cfg.details_per_min):
            return 429, {"error": "slow down"}
        try:
            q = urllib.parse.parse_qs(query, keep_blank_values=True, strict_parsing=bool(query), max_num_fields=3)
        except ValueError:
            return 400, {"error": "only ?kind=&tab="}
        if set(q) != {"kind", "tab"} or len(q["kind"]) != 1 or len(q["tab"]) != 1 or q["kind"][0] not in TAB_KINDS or q["tab"][0] not in TAB_NAMES:
            return 400, {"error": "only ?kind=&tab="}
        page = self.tab_page(q["kind"][0], q["tab"][0])
        return (200, page) if page is not None else (404, {"error": "not built yet"})

    def request(self, headers, body):
        if (headers.get("origin") or "") not in self.cfg.origins:
            self.reject("bad origin")
            return 403, {"error": "origin"}
        if (headers.get("content-type") or "").split(";")[0].strip().lower() != "application/json":
            self.reject("not JSON")
            return 415, {"error": "JSON only"}
        if len(body) > MAX_BODY:
            self.reject("too large")
            return 413, {"error": "too large"}
        try:
            user = self.user(headers)
        except Unauthorized:
            self.reject("unauthenticated")
            return 401, {"error": "sign in to Jellyfin"}
        if user["disabled"]:
            self.audit(user=user["name"], userId=user["id"], entry=None, decision="disabled user")
            return 403, {"error": "account disabled"}
        if not self.rate_ok(user["id"]):
            return 429, {"error": "slow down"}
        try:
            req = json.loads(body)
        except ValueError:
            return 400, {"error": "bad JSON"}
        whole = lambda v: v is None or (isinstance(v, int) and not isinstance(v, bool))
        if (not isinstance(req, dict) or set(req) - ALLOWED_KEYS or not isinstance(req.get("id"), str) or req.get("mode", "night") not in ("night", "now") or not isinstance(req.get("check", False), bool)
                or not whole(req.get("season")) or not whole(req.get("chunk")) or (req.get("chunk") is not None and req.get("season") is None)):
            self.audit(user=user["name"], userId=user["id"], entry=str(req.get("id"))[:64] if isinstance(req, dict) else None, decision="bad request")
            return 400, {"error": "only {id, mode, check, season, chunk}"}
        x, mode = req["id"], req.get("mode", "night")
        log = {"user": user["name"], "userId": user["id"], "entry": x[:64], "mode": mode}
        entry = self.allow().get(x) or self.more().get(x)
        if not entry:
            self.audit(**log, decision="unknown entry")
            return 403, {"error": "not in the current list"}
        log.update(title=entry["title"], ref=entry["ref"])
        season, chunk = req.get("season"), req.get("chunk")
        if entry.get("owned") and season is None:
            self.audit(**log, decision="refused: no season")
            return 403, {"error": "not offered"}
        if season is not None:
            if not self.offered(entry, season, chunk):
                self.audit(**log, decision="refused: not offered", season=season, chunk=chunk)
                return 403, {"error": "not offered"}
            log["ref"] = self.ref_of(entry, season, chunk)
        with self.user_lock(user["id"]):
            code, out = self.send(user, entry, mode, req.get("check"), log, season=season, chunk=chunk)
        out.pop("request", None)
        return code, out

    def tv_code(self, headers, body):
        """A one-time code for the caller only (identity from their own token, never from the body) to sign in to the Seerr facade on a TV."""
        if (headers.get("origin") or "") not in self.cfg.origins:
            self.reject("bad origin")
            return 403, {"error": "origin"}
        if (headers.get("content-type") or "").split(";")[0].strip().lower() != "application/json":
            self.reject("not JSON")
            return 415, {"error": "JSON only"}
        if len(body) > MAX_BODY:
            self.reject("too large")
            return 413, {"error": "too large"}
        try:
            user = self.user(headers)
        except Unauthorized:
            self.reject("unauthenticated")
            return 401, {"error": "sign in to Jellyfin"}
        if user["disabled"]:
            return 403, {"error": "account disabled"}
        if not self.rate_ok(user["id"]):
            return 429, {"error": "slow down"}
        try:
            req = json.loads(body)
        except (ValueError, RecursionError):
            req = None
        if req != {}:
            return 400, {"error": "only {}"}
        if self.tv_codes is None:
            return 503, {"error": "TV sign-in is off"}
        got = self.tv_codes.issue(user["id"], user["name"])
        if got is None:
            self.reject("tv code issue limit")
            return 429, {"error": "limit"}
        code, expires = got
        self.audit(user=user["name"], userId=user["id"], via="moonfin-tv", decision="tv code: issued")
        return 200, {"code": code, "expires": expires.isoformat(timespec="seconds"), "minutes": round((expires - self.clock()).total_seconds() / 60), "user": user["name"]}

    @staticmethod
    def seasons_of(entry):
        """{season: episodes} a series entry offers (an entry without the list: only its listed season)."""
        if entry.get("kind") != "tv":
            return {}
        listed = entry.get("seasons")
        if not isinstance(listed, list):
            return {entry["season"]: 0}
        return {n: e for n, e in listed if isinstance(n, int) and isinstance(e, int)}

    def offered(self, entry, season, chunk):
        eps = self.seasons_of(entry).get(season)
        if eps is None or season < 1:
            return False
        n = chunk_count(eps)
        return chunk is None if not n else chunk is not None and 0 <= chunk < n

    @staticmethod
    def ref_of(entry, season=None, chunk=None):
        if entry["kind"] != "tv" or season is None:
            return entry["ref"]
        return f"tv/{entry['tmdb']}/s{season}" + ("" if chunk is None else f"/c{chunk}")

    def chunk_states(self):
        """{ref: state} of the chunks: the beefy job's chunks.json (requested, owned, failed), then what still waits in the queue (queued)."""
        try:
            data = json.loads(self.cfg.chunk_state.read_text())
            out = {k: v["state"] for k, v in (data.get("chunks") or {}).items() if isinstance(v, dict) and v.get("state") in ("requested", "owned", "failed")}
        except (OSError, ValueError, AttributeError, TypeError):
            out = {}
        if self.cfg.chunk_dir:
            try:
                names = [f for f in self.cfg.chunk_dir.iterdir() if CHUNK_NAME_RE.match(f.name)]
            except OSError:
                names = []
            for f in names:
                try:
                    ref = json.loads(f.read_text()).get("ref")
                except (OSError, ValueError, AttributeError):
                    continue
                if isinstance(ref, str) and out.get(ref) in (None, "failed"):
                    out[ref] = "queued"
        return out

    def charged(self, user_id, ref):
        """The user paid for this ref within the limit period (a failed chunk asked again is not charged twice)."""
        since = self.iso(self.clock() - datetime.timedelta(days=self.cfg.days))
        with self.db() as con:
            return con.execute("SELECT 1 FROM requests WHERE user_id = ? AND ref = ? AND at > ?", (user_id, ref, since)).fetchone() is not None

    def send_chunk(self, user, entry, mode, check, log, season, chunk):
        """A chunk of a big season: written to the queue of the beefy-side Sonarr job (this container holds no Sonarr key)."""
        if not self.cfg.chunk_dir:
            self.audit(**log, decision="refused: chunks off")
            return 503, {"error": "chunks off"}
        ref = self.ref_of(entry, season, chunk)
        details = self.seerr("GET", f"/api/v1/tv/{entry['tmdb']}?language=en")
        st = big_season_status(season, details.get("mediaInfo"))
        cs = self.chunk_states().get(ref)
        state = "owned" if st == "available" else st or (cs if cs in ("queued", "requested", "owned") else None)
        if state:
            self.audit(**log, decision=f"refused: {state}")
            return 409, {"error": state, "state": state, "left": self.overview(user["id"], user.get("admin"))[0]}
        if check:
            return 200, {"ok": True, "state": "requestable", "left": self.overview(user["id"], user.get("admin"))[0]}
        retry = cs == "failed" and self.charged(user["id"], ref)
        rid = None
        if retry:
            left = self.overview(user["id"], user.get("admin"))[0]
        else:
            left, refused, rid = self.reserve(user["id"], ref, user.get("admin"))
            if refused == "user limit":
                self.audit(**log, decision="refused: user limit")
                return 429, {"error": "limit", "left": 0, "limit": self.cfg.limit, "days": self.cfg.days}
            if refused:
                self.audit(**log, decision="refused: daily cap")
                return 429, {"error": "daily cap", "left": left}
        rec = {"entry": log["entry"], "season": season, "chunk": chunk, "mode": mode, "ref": ref, "user": user["name"], "userId": user["id"], "at": self.iso(self.clock())}
        name = f"{int(self.clock().timestamp() * 1000)}-{secrets.token_hex(6)}.json"
        tmp = self.cfg.chunk_dir / f".{name}.tmp"
        try:
            tmp.write_text(json.dumps(rec))
            os.replace(tmp, self.cfg.chunk_dir / name)
        except OSError as e:
            with contextlib.suppress(OSError):
                tmp.unlink()
            if rid is not None:
                self.settle(rid, False)
            self.audit(**log, decision=f"queue error: {type(e).__name__}")
            return 503, {"error": "queue unavailable"}
        if rid is not None:
            self.settle(rid, True)
        self.audit(**log, decision="queued: retry, not charged" if retry else "queued")
        return 200, {"ok": True, "state": "queued", "left": None if left is None else left - (0 if retry else 1)}

    def send(self, user, entry, mode, check, log, create_service=True, season=None, chunk=None):
        if chunk is not None:
            return self.send_chunk(user, entry, mode, check, log, season, chunk)
        season = entry["season"] if season is None else season
        details = self.seerr("GET", f"/api/v1/{entry['kind']}/{entry['tmdb']}?language=en")
        st = seerr_status(entry["kind"], season, details.get("mediaInfo"))
        if st in ("available", "requested", "declined"):
            state = "owned" if st == "available" else st
            self.audit(**log, decision=f"refused: {state}")
            return 409, {"error": state, "state": state, "left": self.overview(user["id"], user.get("admin"))[0]}
        if check:
            return 200, {"ok": True, "state": "requestable", "left": self.overview(user["id"], user.get("admin"))[0]}
        left, refused, rid = self.reserve(user["id"], self.ref_of(entry, season), user.get("admin"))
        if refused == "user limit":
            self.audit(**log, decision="refused: user limit")
            return 429, {"error": "limit", "left": 0, "limit": self.cfg.limit, "days": self.cfg.days}
        if refused:
            self.audit(**log, decision="refused: daily cap")
            return 429, {"error": "daily cap", "left": left}
        ok = False
        try:
            payload = {"mediaType": entry["kind"], "mediaId": entry["tmdb"]}
            if entry["kind"] == "tv":
                payload["seasons"] = [season]
            if mode == "now":
                tag = self.now_tag(entry["kind"])
                if tag is None:
                    self.audit(**log, decision="refused: no download-now tag")
                    return 503, {"error": "download now unavailable"}
                payload["tags"] = [tag]
            try:
                sid, via, person, match = self.seerr_user(user["id"], create=create_service, name=user.get("name"), kind=entry["kind"])
            except NoServiceUser:
                self.audit(**log, decision="refused: no service user")
                return 503, {"error": "service user missing"}
            try:
                created = self.seerr("POST", "/api/v1/request", payload, user=sid)
            except urllib.error.HTTPError as e:
                e.close()
                self.audit(**log, decision=f"seerr refused: HTTP {e.code}", **self.who(log, sid, via, person, match))
                return 502, {"error": "Seerr refused the request"}
            except (OSError, ValueError) as e:
                self.audit(**log, decision=f"seerr error: {type(e).__name__}", **self.who(log, sid, via, person, match))
                return 502, {"error": "Seerr did not answer"}
            ok = True
        finally:
            self.settle(rid, ok)
        request_id = created.get("id") if isinstance(created, dict) else None
        rec = dict(log, requestId=request_id, **self.who(log, sid, via, person, match))
        self.audit(**rec, decision="requested")
        if isinstance(request_id, int) and not isinstance(request_id, bool):
            self.remember(user["id"], request_id, self.origin_of(rec))
        return 200, {"ok": True, "state": "requested", "left": None if left is None else left - 1, "request": created}

    @staticmethod
    def who(log, sid, via, person, match=None):
        return {"seerrUser": sid, "seerrVia" if "via" in log else "via": via, "person": person, "match": match, "source": SOURCES.get(log.get("via"), "jellyfin")}

    # --- TV playback hook -------------------------------------------------
    def trending_index(self):
        path = self.cfg.index_file
        try:
            st = path.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            return {}
        with self.lock:
            hit = self.cache.get("index")
        if hit and hit[0] == sig:
            return hit[1]
        try:
            data = json.loads(path.read_text())
            items = data["items"] if isinstance(data.get("items"), dict) else {}
            parents = data.get("parents") if isinstance(data.get("parents"), list) else []
            data = {"runtime": int(data.get("runtimeTicks") or 0), "items": items, "parents": {self.hook_id(v) for v in parents if isinstance(v, str)} - {None}}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            data = {"runtime": 0, "items": {}, "parents": set()}
        with self.lock:
            self.cache["index"] = (sig, data)
        return data

    @staticmethod
    def hook_id(value):
        v = str(value or "").replace("-", "").lower()
        return v if HOOK_ID_RE.match(v) else None

    @staticmethod
    def ticks(value):
        return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None

    def estimate(self, rec, now):
        if rec is None:
            return None
        return rec["pos"] if rec["paused"] else rec["pos"] + int((now - rec["at"]).total_seconds() * TICKS)

    def hook(self, path, headers, body):
        m = re.fullmatch(r"/hook/([^/?#]*)", path.partition("?")[0])
        if not m:
            return 404, {"error": "not found"}
        if not self.cfg.hook_secret or not secrets.compare_digest(m.group(1).encode(), self.cfg.hook_secret.encode()):
            self.reject("bad hook secret")
            return 403, {"error": "forbidden"}
        if len(body) > MAX_HOOK_BODY:
            return 413, {"error": "too large"}
        try:
            p = json.loads(body)
        except ValueError:
            return 400, {"error": "bad JSON"}
        if not isinstance(p, dict):
            return 400, {"error": "bad JSON"}
        item = p.get("Item") if isinstance(p.get("Item"), dict) else {}
        iid = self.hook_id(item.get("Id"))
        idx = self.trending_index()
        rec = idx["items"].get(iid) if iid else None
        if not isinstance(rec, dict):
            return 204, {}
        sess = p.get("Session") if isinstance(p.get("Session"), dict) else {}
        user = p.get("User") if isinstance(p.get("User"), dict) else {}
        ps = sess.get("PlayState") if isinstance(sess.get("PlayState"), dict) else {}
        uid = self.hook_id(user.get("Id"))
        event = p.get("Event")
        if uid and event == "MarkPlayed":
            ud = item.get("UserData") if isinstance(item.get("UserData"), dict) else {}
            if ud.get("Played") is True:
                ids = self.reset_ids(iid, item, None, idx)
                self.reset_all(ids, uid)
                print(f"reset markplayed {len(ids)}", flush=True)
            return 204, {}
        if not uid or event not in ("Play", "Progress", "Pause", "Resume", "Stop"):
            return 204, {}
        now = self.clock()
        key = (str(sess.get("Id") or ""), iid)
        ms, pos = self.hook_id(ps.get("MediaSourceId")), self.ticks(ps.get("PositionTicks"))
        with self.lock:
            for k in [k for k, v in self.tracked.items() if now - v["at"] > TRACK_FOR]:
                del self.tracked[k]
            old = self.tracked.get(key)
            if event != "Stop":
                paused = event == "Pause" or (event != "Resume" and bool(ps.get("IsPaused")))
                if event == "Play":
                    est = pos or 0
                else:
                    est = pos if pos is not None else (self.estimate(old, now) or 0)
                self.tracked[key] = {"ms": ms or (old or {}).get("ms"), "pos": est, "at": now, "paused": paused}
                return 204, {}
            self.tracked.pop(key, None)
        ms = ms or (old or {}).get("ms")
        try:
            self.tv_stop(rec, idx, item, user, uid, sess, ms, pos if pos is not None else self.estimate(old, now))
        finally:
            self.reset_all(self.reset_ids(iid, item, ms, idx), uid)
        return 204, {}

    def reset_ids(self, iid, item, ms, idx):
        """The placeholder, the played version and, for an episode, its season and series: index ids only."""
        ids = [iid]
        if ms and ms != iid and ms in idx["items"]:
            ids.append(ms)
        if item.get("Type") == "Episode":
            for key in ("SeasonId", "SeriesId"):
                v = self.hook_id(item.get(key)) if isinstance(item.get(key), str) else None
                if v and v not in ids and v in idx["parents"]:
                    ids.append(v)
        return ids

    def reset_all(self, ids, uid):
        for iid in ids:
            self.reset(iid, uid)
        self.resets.add(uid, ids)

    def tv_stop(self, rec, idx, item, user, uid, sess, ms, est):
        x = rec.get("x")
        if not x:
            return
        mode = (rec.get("modes") or {}).get(ms) if ms else None
        name = str(user.get("Name") or "")
        log = {"user": name, "userId": uid, "entry": str(x)[:64], "mode": mode, "via": "tv", "client": str(sess.get("Client") or "")[:40]}
        policy = user.get("Policy") if isinstance(user.get("Policy"), dict) else {}
        if bool(policy.get("IsDisabled")):
            self.audit(**log, decision="disabled user")
            return
        if mode not in ("now", "night"):
            self.audit(**log, decision="tv: unknown version")
            return
        runtime = self.ticks(item.get("RunTimeTicks")) or self.ticks(rec.get("rt")) or idx["runtime"]
        if est is None or not runtime or est < runtime - 2 * TICKS:
            self.audit(**log, decision="tv: stopped early")
            return
        if est > runtime + 30 * TICKS:
            self.audit(**log, decision="tv: stale stop")
            return
        entry = self.allow().get(x)
        if not entry:
            self.audit(**log, decision="unknown entry")
            return
        log.update(title=entry["title"], ref=entry["ref"])
        dry = self.cfg.dry_flag.exists()
        with self.user_lock(uid):
            code, _ = self.send({"id": uid, "name": name, "admin": policy.get("IsAdministrator") is True}, entry, mode, dry, log)
        if dry and code == 200:
            self.audit(**log, **self.dry_who(uid, name, entry["kind"], log), decision="dry-run: requestable")
        elif code == 200 and self.cfg.signal_file:
            try:
                self.cfg.signal_file.touch()
            except OSError as e:
                print(f"signal failed {type(e).__name__}", flush=True)

    def dry_who(self, uid, name, kind, log):
        """As whom the real request would go to Seerr (dry run only, never writes to Seerr)."""
        out = {"source": SOURCES.get(log.get("via"), "jellyfin")}
        try:
            sid, via, person, match = self.seerr_user(uid, create=False, name=name, kind=kind)
        except NoServiceUser:
            return dict(out, dryVia="service user missing")
        except (OSError, ValueError, KeyError, TypeError) as e:
            return dict(out, dryVia=f"seerr error: {type(e).__name__}")
        return dict(out, dryAs=sid, dryVia=via, person=person, match=match)

    def reset(self, iid, uid):
        if not self.jellyfin_admin:
            return
        try:
            self.jellyfin_admin("DELETE", f"/UserPlayedItems/{iid}?userId={uid}")
        except Exception as e:  # noqa: BLE001
            print(f"reset failed {type(e).__name__}", flush=True)


class Resetter:
    """One worker thread runs the delayed resets: {(user, item): due times}, adding again refreshes them, at most cap entries (oldest dropped)."""

    def __init__(self, fn, delays=RESET_DELAYS, cap=RESET_CAP, clock=time.monotonic, autostart=True):
        self.fn, self.delays, self.cap, self.clock, self.autostart = fn, delays, cap, clock, autostart
        self.due = collections.OrderedDict()
        self.cond = threading.Condition()
        self.thread, self.closed = None, False

    def add(self, uid, ids):
        now, dropped = self.clock(), 0
        with self.cond:
            for iid in ids:
                self.due.pop((uid, iid), None)
                self.due[(uid, iid)] = [now + d for d in self.delays]
            while len(self.due) > self.cap:
                self.due.popitem(last=False)
                dropped += 1
            self.cond.notify()
            if self.autostart and self.thread is None:
                self.thread = threading.Thread(target=self.loop, name="placeholder-reset", daemon=True)
                self.thread.start()
        if dropped:
            print(f"reset queue full, dropped {dropped}", flush=True)

    def pending(self):
        with self.cond:
            return collections.OrderedDict((k, list(v)) for k, v in self.due.items())

    def run_due(self):
        now, todo = self.clock(), []
        with self.cond:
            for key, times in list(self.due.items()):
                if times[0] <= now:
                    todo.append(key)
                    rest = [t for t in times if t > now]
                    if rest:
                        self.due[key] = rest
                    else:
                        del self.due[key]
        for uid, iid in todo:
            try:
                self.fn(iid, uid)
            except Exception as e:  # noqa: BLE001
                print(f"reset failed {type(e).__name__}", flush=True)

    def loop(self):
        while True:
            with self.cond:
                while not self.closed and not self.due:
                    self.cond.wait()
                if self.closed:
                    return
                wait = min(t[0] for t in self.due.values()) - self.clock()
                if wait > 0:
                    self.cond.wait(wait)
                    continue
            self.run_due()

    def close(self):
        with self.cond:
            self.closed = True
            self.cond.notify()


# --- production wiring ------------------------------------------------------


def http_json(url, headers, method="GET", body=None, timeout=UPSTREAM_TIMEOUT):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method, headers=dict(headers, **({"Content-Type": "application/json"} if data else {})))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else None


def make_core():
    env = os.environ
    jf = env.get("POP_JELLYFIN", "http://jellyfin:8096")
    seerr_url = env.get("POP_SEERR", "http://seerr:5055")
    key = pathlib.Path(env.get("POP_SEERR_KEY_FILE", "/run/secrets/popular/seerr.apikey")).read_text().strip()

    def jellyfin(token):
        try:
            return http_json(jf + "/Users/Me", {"Authorization": f'MediaBrowser Client="hss-popular", Device="hss-popular", DeviceId="hss-popular", Version="1", Token="{token}"'})
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403):
                raise Unauthorized()
            raise

    def seerr(method, path, body=None, user=None):
        h = {"X-Api-Key": key}
        if user:
            h["X-Api-User"] = str(user)
        return http_json(seerr_url + path, h, method, body)

    jf_key = secret_file(env.get("POP_JELLYFIN_KEY_FILE", "/run/secrets/popular/jellyfin.apikey"))

    def jellyfin_admin(method, path, body=None):
        return http_json(jf + path, {"Authorization": f'MediaBrowser Client="hss-popular", Device="hss-popular", DeviceId="hss-popular", Version="1", Token="{jf_key}"'}, method, body)

    cfg = Config(allow_file=env.get("POP_ALLOW", "/data/allow.json"), audit_file=env.get("POP_AUDIT", "/state/audit.jsonl"),
                 request_state=env.get("POP_REQUEST_STATE", "/indexer-bar/request-state.json"), origins=[o for o in env.get("POP_ORIGINS", "").split(",") if o],
                 limit=int(env.get("POP_LIMIT", "10")), days=int(env.get("POP_DAYS", "7")), daily_max=int(env.get("POP_DAILY_MAX", "30")), tz=env.get("TZ") or "Europe/Zurich",
                 hook_secret=secret_file(env.get("POP_HOOK_SECRET_FILE", "/run/secrets/popular/hook.secret")), signal_file=env.get("POP_SIGNAL", "/signal/requested"),
                 export_file=env.get("POP_EXPORT_FILE") or None, identity_file=env.get("POP_IDENTITY_FILE", "/data/identity.json"),
                 phone_box=env.get("POP_PHONE_BOX") or None, chunk_dir=env.get("POP_CHUNK_DIR") or None, watched_secret=secret_file(env.get("POP_WATCHED_SECRET_FILE", "/run/secrets/popular/watched.secret")))
    return Core(cfg, seerr, jellyfin, jellyfin_admin=jellyfin_admin if jf_key else None)


def secret_file(path):
    try:
        return pathlib.Path(path).read_text().strip() or None
    except OSError:
        return None


def body_length(value, cap=MAX_BODY):
    """Content-Length as an int (0 when absent), cap + 1 for anything larger, None when invalid."""
    if value is None or value == "":
        return 0
    if not re.fullmatch(r"[0-9]{1,12}", value.strip()):
        return None
    return min(int(value), cap + 1)


class Handler(http.server.BaseHTTPRequestHandler):
    core = None
    server_version = "hss-popular"
    sys_version = ""
    # Per socket operation: a client that sends nothing (or too slowly) is dropped after 10 s.
    timeout = 10

    def _go(self, method):
        n = body_length(self.headers.get("Content-Length"))
        if n is None:
            code, data = 400, {"error": "bad length"}
        else:
            try:
                body = self.rfile.read(n) if n else b""
                code, data = self.core.handle(method, self.path, self.headers, body)
            except TimeoutError:
                self.close_connection = True
                return
            except Exception as e:  # noqa: BLE001
                self.log_message("error %s", type(e).__name__)
                code, data = 500, {"error": "internal"}
        location = data.pop("location", None) if code == 302 and isinstance(data, dict) else None
        raw = json.dumps(data).encode()
        self.send_response(code)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._go("GET")

    def do_POST(self):
        self._go("POST")

    def log_request(self, code="-", size="-"):
        # Without the query: download-blocked URLs carry the caller's ApiKey.
        line = getattr(self, "requestline", "")
        method, _, rest = line.partition(" ")
        target, _, proto = rest.partition(" ")
        self.log_message('"%s" %s %s', " ".join(x for x in (method, target.partition("?")[0], proto) if x), str(code), str(size))

    def log_message(self, fmt, *args):
        # The path only, never headers: tokens travel in headers.
        print("%s %s" % (getattr(self, "command", None) or "-", fmt % args), flush=True)


class HookHandler(Handler):
    """POST /hook/<secret> only. The path holds the secret, so it is never logged; 204 answers are not logged at all."""
    server_version = "hss-popular-hook"

    def _go(self, method):
        n = body_length(self.headers.get("Content-Length"), MAX_HOOK_BODY)
        if n is None:
            code, data = 400, {"error": "bad length"}
        elif n > MAX_HOOK_BODY:
            self.close_connection = True
            code, data = 413, {"error": "too large"}
        else:
            try:
                body = self.rfile.read(n) if n else b""
                code, data = self.core.hook(self.path, self.headers, body)
            except TimeoutError:
                self.close_connection = True
                return
            except Exception as e:  # noqa: BLE001
                print(f"hook error {type(e).__name__}", flush=True)
                code, data = 500, {"error": "internal"}
        raw = b"" if code == 204 else json.dumps(data).encode()
        self.send_response(code)
        if raw:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self.send_error(405)

    def log_request(self, code="-", size="-"):
        if str(getattr(code, "value", code)) != "204":
            print(f"hook {getattr(code, 'value', code)}", flush=True)

    def log_error(self, fmt, *args):
        print("hook error", flush=True)

    def log_message(self, fmt, *args):
        print("hook", flush=True)


class WatchedHandler(Handler):
    """GET /watched?user=<name> only, internal network. The user name is never logged."""
    server_version = "hss-popular-watched"

    def _go(self, method):
        if method != "GET":
            self.send_error(405)
            return
        path, _, query = self.path.partition("?")
        if path != "/watched":
            self.send_error(404)
            return
        try:
            code, data = self.core.watched(self.headers, query)
        except Exception as e:  # noqa: BLE001
            print(f"watched error {type(e).__name__}", flush=True)
            code, data = 500, {"error": "internal"}
        raw = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_request(self, code="-", size="-"):
        print(f"watched {getattr(code, 'value', code)}", flush=True)

    def log_error(self, fmt, *args):
        print("watched error", flush=True)

    def log_message(self, fmt, *args):
        print("watched", flush=True)


class Server(http.server.HTTPServer):
    """A fixed pool of workers (pids_limit 64) and a bounded queue: connections beyond it are closed at once instead of starting threads."""
    request_queue_size = 64

    def __init__(self, addr, handler, workers=16, backlog=32):
        super().__init__(addr, handler)
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=workers, thread_name_prefix="hss")
        self.slots = threading.BoundedSemaphore(workers + backlog)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        self.pool.submit(self.work, request, client_address)

    def work(self, request, client_address):
        try:
            self.finish_request(request, client_address)
        except Exception:  # noqa: BLE001
            self.handle_error(request, client_address)
        finally:
            self.shutdown_request(request)
            self.slots.release()

    def server_close(self):
        super().server_close()
        self.pool.shutdown(wait=False, cancel_futures=True)


def make_server(addr=("0.0.0.0", 8097), workers=16, backlog=32):
    return Server(addr, Handler, workers, backlog)


def make_hook_server(addr=("0.0.0.0", 8098), workers=4, backlog=8):
    return Server(addr, HookHandler, workers, backlog)


def make_watched_server(addr=("0.0.0.0", 8100), workers=4, backlog=8):
    return Server(addr, WatchedHandler, workers, backlog)


def start_facade(core):
    try:
        sys.modules.setdefault("app", sys.modules[__name__])
        import facade
        fac = facade.make_facade(core)
        if fac is not None:
            facade.FacadeHandler.core = fac
            srv = facade.make_facade_server(("0.0.0.0", int(os.environ.get("POP_FACADE_PORT", "8099"))))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            core.tv_codes = fac.codes
    except Exception as e:
        print("facade off: " + type(e).__name__, flush=True)


def refresh_origins_forever(core, every=300):
    while True:
        time.sleep(every)
        try:
            core.refresh_origins()
        except Exception as e:  # noqa: BLE001
            print(f"origins refresh failed {type(e).__name__}", flush=True)


def main():
    Handler.core = HookHandler.core = make_core()
    threading.Thread(target=refresh_origins_forever, args=(Handler.core,), daemon=True).start()
    threading.Thread(target=make_hook_server(("0.0.0.0", int(os.environ.get("POP_HOOK_PORT", "8098")))).serve_forever, daemon=True).start()
    if Handler.core.cfg.watched_secret:
        WatchedHandler.core = Handler.core
        threading.Thread(target=make_watched_server(("0.0.0.0", int(os.environ.get("POP_WATCHED_PORT", "8100")))).serve_forever, daemon=True).start()
    start_facade(Handler.core)
    make_server().serve_forever()


if __name__ == "__main__":
    main()
