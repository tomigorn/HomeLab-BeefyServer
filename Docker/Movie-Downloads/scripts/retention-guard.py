#!/usr/bin/env python3
"""Retention guard (README "Retention guard"): a title tagged `retention-deleted` that is monitored or has a file again was brought back by something other than a household request (Battleship Potemkin, 2026-12-16).
Every Radarr movie and Sonarr series with the tag that is monitored or has a file:
- a Seerr request created in the last 24 h: the tag is removed (the title is wanted again), one Telegram line says who requested it, nothing else changes;
- otherwise: one Telegram message (what changed, the Radarr/Sonarr history of the last 24 h with eventType, releaseSource and downloadClient, every Seerr request for it) and the title is set to unmonitored. A file is never deleted.
Reported once per title and state (state ~/.local/state/movie-downloads/retention-guard.json, cleared when the title is clean again). Untagged titles are never touched. Seerr unreadable: nothing is changed (a real request could not be told apart).
Usage: scripts/retention-guard.py [--dry-run]   (systemd/retention-guard.timer every 10 min while beefy is awake)
       scripts/retention-guard.py -h | --help"""
import html
import json
import importlib.util
import os
import pathlib
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("language_block", HERE / "language-block.py")
lb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lb)

STATE = pathlib.Path(os.environ.get("RG_STATE", lb.STATE_DIR / "retention-guard.json"))
ALERT = os.environ.get("RG_ALERT", str(HERE.parent.parent / "_global" / "scripts" / "oob-alert.sh"))
TAG = "retention-deleted"
WINDOW = 24 * 3600
HISTORY = {"radarr": ("/history/movie", "movieId"), "sonarr": ("/history/series", "seriesId")}


def epoch(s):
    return lb.epoch((s or "").split(".")[0].rstrip("Z") + "Z")


def seerr_requests(seerr):
    out, skip = [], 0
    while True:
        page = seerr(f"/request?take=100&skip={skip}&sort=added&filter=all") or {}
        rows = page.get("results") or []
        out += rows
        skip += len(rows)
        if not rows or skip >= (page.get("pageInfo") or {}).get("results", 0):
            return out


def requests_for(app, title, requests):
    kind = "movie" if app == "radarr" else "tv"
    out = []
    for r in requests:
        m = r.get("media") or {}
        if m.get("mediaType") != kind:
            continue
        if (app == "radarr" and m.get("tmdbId") == title.get("tmdbId")) or (app == "sonarr" and (m.get("tvdbId") and m.get("tvdbId") == title.get("tvdbId") or m.get("tmdbId") and m.get("tmdbId") == title.get("tmdbId"))):
            out.append(r)
    return out


def who(r):
    u = r.get("requestedBy") or {}
    return u.get("displayName") or u.get("jellyfinUsername") or u.get("username") or u.get("email") or "unknown"


def has_file(app, t):
    return bool(t.get("hasFile")) if app == "radarr" else ((t.get("statistics") or {}).get("episodeFileCount") or 0) > 0


def history(app, api, t, now):
    path, key = HISTORY[app]
    rows = api("GET", path, {key: t["id"]}) or []
    if isinstance(rows, dict):
        rows = rows.get("records") or []
    return [h for h in rows if (epoch(h.get("date")) or 0) >= now - WINDOW]


def tg(s):
    return html.escape(str(s), quote=False)


def report(app, t, mon, file, hist, reqs, now):
    what = " + ".join(x for x, on in (("monitored", mon), ("has a file", file)) if on)
    lines = [f"🛡 <b>{tg(t.get('title'))} ({tg(t.get('year'))}) is back</b>", "", f"• {app}: tagged {TAG} but {what}", "• no request in the last 24 h" + (": unmonitored, nothing deleted" if mon else ": nothing changed, nothing deleted")]
    if hist:
        lines.append("• history, last 24 h:")
        for h in hist[:8]:
            d = h.get("data") or {}
            lines.append(f"   {tg(h.get('date'))} {tg(h.get('eventType'))} source={tg(d.get('releaseSource') or '-')} client={tg(d.get('downloadClient') or '-')}")
    else:
        lines.append("• history, last 24 h: none")
    if reqs:
        lines.append("• Seerr requests ever: " + "; ".join(f"{tg(who(r))} {tg((r.get('createdAt') or '')[:16])}" for r in reqs[:6]))
    else:
        lines.append("• Seerr requests ever: none")
    return "\n".join(lines)


def run(apis, seerr, state, now, send, dry=False):
    """Returns the printed lines; state['seen'] holds what was reported per title."""
    lines = []
    seen = state.setdefault("seen", {})
    requests, offenders = None, set()
    for app, api in apis.items():
        tags = {t["label"]: t["id"] for t in api("GET", "/tag") or []}
        tag = tags.get(TAG)
        if tag is None:
            continue
        for t in api("GET", "/movie" if app == "radarr" else "/series") or []:
            mon, file = bool(t.get("monitored")), has_file(app, t)
            if tag not in (t.get("tags") or []) or not (mon or file):
                continue
            key = f"{app}:{t['id']}"
            offenders.add(key)
            sig = ("monitored," if mon else "") + ("file" if file else "")
            name = f"{t.get('title')} ({t.get('year')})"
            if requests is None:
                requests = seerr_requests(seerr)
            reqs = requests_for(app, t, requests)
            fresh = [r for r in reqs if (epoch(r.get("createdAt")) or 0) >= now - WINDOW]
            if fresh:
                lines.append(f"{app}: {name}: requested by {who(fresh[0])} in the last 24 h: tag {TAG} removed")
                if not dry:
                    api("PUT", f"/{'movie' if app == 'radarr' else 'series'}/{t['id']}", body=dict(t, tags=[x for x in t["tags"] if x != tag]))
                    send(f"✅ {tg(name)} was requested by {tg(who(fresh[0]))}: tag {TAG} removed, wanted again")
                    seen.pop(key, None)
                continue
            if seen.get(key) == sig:
                continue
            lines.append(f"{app}: {name}: tagged {TAG} but {sig}: " + ("unmonitored" if mon else "reported") + (" (dry run)" if dry else ""))
            if dry:
                continue
            if mon:
                api("PUT", f"/{'movie' if app == 'radarr' else 'series'}/{t['id']}", body=dict(t, monitored=False))
            if send(report(app, t, mon, file, history(app, api, t, now), reqs, now)):
                seen[key] = "file" if file else ""
    if not dry:
        for key in [k for k, v in seen.items() if k not in offenders or not v]:
            seen.pop(key)
    return lines


def sender(script):
    def send(text):
        r = subprocess.run([str(script), text], capture_output=True, text=True, timeout=60)
        if r.returncode:
            print(f"retention-guard: Telegram not sent: {r.stderr.strip()}", file=sys.stderr)
        return r.returncode == 0
    return send


def main(argv):
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv not in ([], ["--dry-run"]):
        print("usage: scripts/retention-guard.py [--dry-run] | -h", file=sys.stderr)
        return 2
    try:
        apis = {app: lb.client(os.environ.get(f"LB_{app.upper()}_CONFIG", f"/srv/appdata/{app}/config.xml")) for app in ("radarr", "sonarr")}
        seerr = lb.seerr_client()
        old = json.loads(STATE.read_text()) if STATE.exists() else {}
        state = {"seen": dict(old.get("seen") or {})}
        for line in run(apis, seerr, state, time.time(), sender(ALERT), dry=argv == ["--dry-run"]):
            print(line, flush=True)
        if argv != ["--dry-run"]:
            lb.save_state(STATE, state)
    except (lb.ApiError, OSError, ValueError, KeyError) as e:
        print(f"retention-guard: {type(e).__name__}: {e}; nothing changed after this point; next: scripts/retention-guard.py --dry-run", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
