"""MDBList client of the Popular tabs (popular_tabs.py: IMDb rating, votes and genres by TMDB id, batch lookups of up to BATCH ids, cached per title for RATING_TTL).
MDBList free plan: 1,000 requests per day, reset 00:00 UTC. Own cap DAILY_MAX (POP_MDBLIST_DAILY_MAX, 800) counted in popular.py's state; at the cap only cached ratings count and titles without one wait for the next run. The key is read from KEY_FILE and sent only in the request URL, never printed."""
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
