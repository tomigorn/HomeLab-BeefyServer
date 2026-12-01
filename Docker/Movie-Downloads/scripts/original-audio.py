#!/usr/bin/env python3
"""Original audio as the default track (README "Languages"): for every Radarr movie / Sonarr episode file (.mkv) the audio track in the title's original language gets flag-default and the name "<Language> (Original)", every other audio track loses flag-default.
Jellyfin plays the preferred language, else the default-flagged track; German DL releases flag the German dub, this fixes the file. Files with more than one hard link (still seeding) are skipped until the seed is gone; a link in the ClamAV queue is no seed: once the worker checked the file (quality-results.jsonl) it is edited, before that it waits.
Usage: scripts/original-audio.py [--dry-run] [--queue]
--queue: only the files Radarr/Sonarr queued on import/upgrade (scripts/original-audio-hook.sh writes <id><TAB><container path> to <appdata>/<app>/original-audio.queue); files still seeding are dropped, the nightly full run gets them. Files whose ClamAV scan is still running go to <appdata>/<app>/original-audio.wait and are retried on every new quality result (systemd/original-audio-import.path)."""
import datetime
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DATA_HOST = os.environ.get("OA_DATA_HOST", "/srv/video")
CLAMAV_QUEUE = os.environ.get("OA_CLAMAV_QUEUE", str(pathlib.Path(DATA_HOST) / ".clamav-queue"))
RESULTS = os.environ.get("OA_RESULTS", "/var/lib/clamav-scan/textfile/quality-results.jsonl")
WAIT_DAYS = 3
JELLYFIN = os.environ.get("OA_JELLYFIN", "http://127.0.0.1:8096")
JELLYFIN_KEY = pathlib.Path(os.environ.get("OA_JELLYFIN_KEY", pathlib.Path(__file__).resolve().parent.parent.parent / "Jellyfin" / "secrets" / "api-key"))

LANGUAGES = {
    "english": "eng", "german": "ger deu", "french": "fre fra", "spanish": "spa", "italian": "ita", "portuguese": "por",
    "dutch": "dut nld", "flemish": "dut nld", "swedish": "swe", "danish": "dan", "norwegian": "nor nob nno", "finnish": "fin",
    "icelandic": "ice isl", "russian": "rus", "polish": "pol", "czech": "cze ces", "slovak": "slo slk", "hungarian": "hun",
    "romanian": "rum ron", "bulgarian": "bul", "greek": "gre ell", "turkish": "tur", "ukrainian": "ukr", "serbian": "srp",
    "croatian": "hrv", "slovenian": "slv", "bosnian": "bos", "macedonian": "mac mkd", "albanian": "alb sqi", "lithuanian": "lit",
    "latvian": "lav", "estonian": "est", "arabic": "ara", "hebrew": "heb", "persian": "per fas", "hindi": "hin", "bengali": "ben",
    "tamil": "tam", "telugu": "tel", "malayalam": "mal", "kannada": "kan", "marathi": "mar", "punjabi": "pan", "urdu": "urd",
    "japanese": "jpn", "korean": "kor", "chinese": "chi zho", "mandarin": "chi zho", "cantonese": "chi zho", "thai": "tha",
    "vietnamese": "vie", "indonesian": "ind", "malay": "may msa", "tagalog": "tgl fil", "filipino": "fil tgl", "latin": "lat",
    "irish": "gle", "welsh": "wel cym", "catalan": "cat", "basque": "baq eus", "galician": "glg", "georgian": "geo kat",
    "armenian": "arm hye", "mongolian": "mon", "nepali": "nep", "swahili": "swa", "afrikaans": "afr",
}


class ToolError(Exception):
    pass


def language_codes(name):
    codes = LANGUAGES.get((name or "").strip().lower())
    return set(codes.split()) if codes else None


def parse_tracks(info):
    out = []
    for tr in info.get("tracks", []):
        if tr.get("type") != "audio":
            continue
        p = tr.get("properties", {})
        out.append({"n": len(out) + 1, "lang": p.get("language") or "und", "name": p.get("track_name") or "",
                    "default": bool(p.get("default_track")), "commentary": bool(p.get("flag_commentary"))})
    return out


def is_commentary(tr):
    return re.search(r"commentary|kommentar|commentaire", tr["name"], re.I) is not None


def decide(language, tracks, nlink=1, suffix=".mkv"):
    if suffix.lower() != ".mkv":
        return {"action": "skip", "reason": "not mkv, skipped"}
    if nlink > 1:
        return {"action": "skip", "reason": "still seeding (hard links), later"}
    codes = language_codes(language)
    if not codes:
        return {"action": "skip", "reason": f"unknown language {language!r}"}
    label = language
    # Swiss films are listed as German; a Swiss German track is then the original, the German one a dub.
    swiss = [x for x in tracks if x["lang"] == "gsw" and not (x.get("commentary") or is_commentary(x))] if "ger" in codes else []
    if swiss:
        label, codes = "Swiss German", {"gsw"}
    hits = [x for x in tracks if x["lang"] in codes]
    if not hits:
        return {"action": "skip", "reason": f"no {language} audio track (dub only or und)"}
    cands = [x for x in hits if not (x.get("commentary") or is_commentary(x))]
    if not cands:
        return {"action": "skip", "reason": f"only {language} commentary tracks"}
    keep = next((x for x in cands if x["default"]), cands[0])
    edits = []
    for x in tracks:
        args = []
        if x is keep:
            if not x["default"]:
                args.append("flag-default=1")
            name = x["name"]
            if label.lower() in name.lower():
                if "original" not in name.lower():
                    args.append(f"name={name} (Original)")
            elif name != f"{label} (Original)":
                args.append(f"name={label} (Original)")
        else:
            if x["default"]:
                args.append("flag-default=0")
            if x["name"].endswith(" (Original)"):
                args.append(f"name={x['name'][:-len(' (Original)')]}")
        if is_commentary(x) and not x.get("commentary"):
            args.append("flag-commentary=1")
        if args:
            edits.append((f"a{x['n']}", args))
    if not edits:
        return {"action": "ok"}
    return {"action": "set", "track": keep["n"], "candidates": len(cands), "edits": edits}


def describe(plan, language):
    if plan["action"] == "ok":
        return "ok"
    if plan["action"] == "set":
        more = f" (of {plan['candidates']} candidates)" if plan.get("candidates", 1) > 1 else ""
        return f"set {language} track {plan['track']} default{more}"
    return "skip: " + plan["reason"]


def propedit_args(path, plan):
    args = [path]
    for sel, sets in plan["edits"]:
        args += ["--edit", f"track:{sel}"]
        for s in sets:
            args += ["--set", s]
    return args


def client(config):
    xml = pathlib.Path(config).read_text()
    get = lambda k: (re.search(f"<{k}>([^<]*)</{k}>", xml) or [None, ""])[1]
    base = f"http://localhost:{get('Port')}{get('UrlBase')}/api/v3"

    def call(path, query=None):
        url = base + path + ("?" + urllib.parse.urlencode(query) if query else "")
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"X-Api-Key": get("ApiKey")}), timeout=120) as r:
                return json.load(r)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            raise ToolError(f"GET {path}: {e}") from None
    return call


def parse_queue_line(line):
    """(id, container path) of one queue line, None for blank or malformed ones."""
    ident, _, path = line.strip("\r\n").partition("\t")
    return (ident.strip(), path.strip()) if ident.strip() and path.strip() else None


def claim_queue(path):
    """Takes the queue file (renamed first, so the app can keep appending) and returns its unique (id, path) items in order."""
    work = pathlib.Path(str(path) + ".work")
    if pathlib.Path(path).exists():
        with open(work, "a") as w:
            w.write(pathlib.Path(path).read_text())
        pathlib.Path(path).unlink()
    if not work.exists():
        return []
    items = []
    for line in work.read_text().splitlines():
        item = parse_queue_line(line)
        if item and item not in items:
            items.append(item)
    work.unlink()
    return items


def host_path(app_path):
    """Host path of an app path under /data; ValueError when it (after .. and symlinks) leaves DATA_HOST."""
    if not app_path.startswith("/"):
        raise ValueError(f"not absolute: {app_path}")
    root = pathlib.Path(DATA_HOST).resolve()
    host = (root / pathlib.PurePosixPath(os.path.normpath(app_path)).relative_to("/data")).resolve()
    if not host.is_relative_to(root):
        raise ValueError(f"outside {DATA_HOST}: {app_path}")
    return str(host)


def checked(app, label, lang, app_path):
    try:
        return label, lang, host_path(app_path)
    except ValueError as e:
        print(f"{app}: {label}: skipped: {e}", file=sys.stderr)
        return None


def media_files(app, api):
    """(label, language name, host path) per file."""
    if app == "radarr":
        for m in api("/movie"):
            if m.get("movieFile"):
                item = checked(app, m["title"], (m.get("originalLanguage") or {}).get("name"), m["movieFile"]["path"])
                if item:
                    yield item
    else:
        for s in api("/series"):
            lang = (s.get("originalLanguage") or {}).get("name")
            for f in api("/episodefile", {"seriesId": s["id"]}):
                item = checked(app, s["title"], lang, f["path"])
                if item:
                    yield item


def mkvmerge_info(path):
    r = subprocess.run(["mkvmerge", "-J", path], capture_output=True, text=True)
    if r.returncode > 1:
        raise ToolError(f"mkvmerge {path}: {r.stderr.strip() or r.stdout.strip()}")
    return json.loads(r.stdout)


def restore_mtime(path, ns):
    """Files of the apps' uids need CAP_FOWNER (unit), which mergerfs drops, so those go to the file's branch path."""
    try:
        os.utime(path, ns=(ns, ns))
    except PermissionError as denied:
        try:
            branch = os.getxattr(path, "user.mergerfs.fullpath").decode()
        except OSError:
            raise denied from None
        os.utime(branch, ns=(ns, ns))


def apply(path, plan):
    st = os.stat(path)
    r = subprocess.run(["mkvpropedit", *propedit_args(path, plan)], capture_output=True, text=True)
    restore_mtime(path, st.st_mtime_ns)
    if r.returncode != 0:
        raise ToolError(f"mkvpropedit {path}: {r.stdout.strip()} {r.stderr.strip()}")


def jellyfin(method, path, key, body=None):
    headers = {"Authorization": f'MediaBrowser Token="{key}"'}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(JELLYFIN + path, data=None if body is None else json.dumps(body).encode(), method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r) if r.length != 0 and method == "GET" else None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise ToolError(f"Jellyfin {method} {path}: {e}") from None


UNSCRAPED_NAME = re.compile(r"\[(tmdbid|tvdbid|imdbid)-", re.I)


def refresh_query(item):
    """Full re-probe; missing images are fetched, existing ones kept. An item still named after its folder or without a poster never got its provider refresh, so it gets all metadata."""
    unscraped = bool(UNSCRAPED_NAME.search(item.get("Name") or "")) or "Primary" not in (item.get("ImageTags") or {})
    return f"MetadataRefreshMode=FullRefresh&ImageRefreshMode=FullRefresh&ReplaceAllMetadata={'true' if unscraped else 'false'}&ReplaceAllImages=false"


def refresh_jellyfin(paths):
    """Re-probe the changed files (a plain library scan skips files whose mtime is unchanged). Files Jellyfin does not know yet are reported by path: a library scan request would cancel the running scan mid-way."""
    key = JELLYFIN_KEY.read_text().strip()
    admin = next(u["Id"] for u in jellyfin("GET", "/Users", key) if u["Policy"]["IsAdministrator"])
    # without userId Jellyfin 12.4 lists only part of the library
    items = jellyfin("GET", f"/Items?userId={admin}&Recursive=true&IncludeItemTypes=Movie,Episode&Fields=Path", key)["Items"]
    known = {i["Path"]: i for i in items if i.get("Path")}
    missing = []
    for p in paths:
        jf = "/media/" + str(pathlib.Path(p).relative_to(pathlib.Path(DATA_HOST) / "media"))
        if jf in known:
            jellyfin("POST", f"/Items/{known[jf]['Id']}/Refresh?{refresh_query(known[jf])}", key)
        else:
            missing.append(jf)
    if missing:
        jellyfin("POST", "/Library/Media/Updated", key, {"Updates": [{"Path": m, "UpdateType": "Created"} for m in missing]})
    return len(paths) - len(missing)


def queue_links(path, st):
    """(job dir, link name) of every hard link of the file inside the ClamAV queue (looked up by inode: mergerfs shows a new link in the link count only about a second later)."""
    found = []
    try:
        jobs = [e for e in os.scandir(CLAMAV_QUEUE) if e.is_dir(follow_symlinks=False) and not e.name.startswith(".")]
    except OSError:
        return found
    for job in jobs:
        try:
            names = os.listdir(job.path)
        except OSError:
            continue
        for n in names:
            try:
                s = os.lstat(os.path.join(job.path, n))
            except OSError:
                continue
            if s.st_ino == st.st_ino and s.st_dev == st.st_dev:
                found.append((job.path, n))
    return found


def epoch(stamp):
    try:
        return datetime.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def scan_checked(link):
    """True once the queue worker's quality check of this queue link is in quality-results.jsonl: the virus scan is over, only the unlink is left."""
    job_dir, name = link
    try:
        job = json.loads(pathlib.Path(job_dir, "job.json").read_text())
        orig = next(e["path"] for e in job["files"] if e.get("link") == name)
    except (OSError, ValueError, KeyError, StopIteration, TypeError):
        return False
    queued = job.get("queued") or 0
    for p in (RESULTS + ".1", RESULTS):
        try:
            text = pathlib.Path(p).read_text()
        except OSError:
            continue
        for raw in text.splitlines():
            try:
                x = json.loads(raw)
            except ValueError:
                continue
            if isinstance(x, dict) and x.get("path") == orig and (epoch(x.get("at")) or 0) >= queued - 1:
                return True
    return False


def handle_file(app, label, lang, path, dry, changed, waiting=None):
    """One file: decide, apply, print. Returns 1 on error, else 0. A file whose ClamAV scan is running is added to waiting (when given) and left alone."""
    name = pathlib.Path(path).name
    try:
        st = os.stat(path)
        nlink = st.st_nlink
        links = queue_links(path, st)
        if links and nlink - len(links) <= 1:
            if not all(scan_checked(x) for x in links):
                print(f"{app}: {label}: {name}: waits for its ClamAV scan")
                if waiting is not None:
                    waiting.append(path)
                return 0
            nlink = 1
        tracks = parse_tracks(mkvmerge_info(path)) if path.lower().endswith(".mkv") and nlink == 1 and language_codes(lang) else []
        plan = decide(lang, tracks, nlink, pathlib.Path(path).suffix)
        if plan["action"] == "set" and not dry:
            apply(path, plan)
            changed.append(path)
        print(f"{app}: {label}: {name}: {describe(plan, lang)}{' (dry run)' if dry and plan['action'] == 'set' else ''}")
        return 0
    except FileNotFoundError as e:
        if e.filename != path:
            print(f"{app}: {label}: {name}: error: {e}", file=sys.stderr)
            return 1
        print(f"{app}: {label}: {name}: skipped: file gone (replaced since listing)")
        return 0
    except (ToolError, OSError, ValueError, subprocess.CalledProcessError) as e:
        print(f"{app}: {label}: {name}: error: {e}", file=sys.stderr)
        return 1


def claim_wait(path, now=None):
    """Takes the wait file (files whose ClamAV scan was still running) and returns its (id, path, since epoch) items; older than WAIT_DAYS are dropped."""
    now = time.time() if now is None else now
    p = pathlib.Path(path)
    if not p.exists():
        return []
    items = []
    for line in p.read_text().splitlines():
        ident, _, rest = line.partition("\t")
        app_path, _, since = rest.partition("\t")
        try:
            since = float(since)
        except ValueError:
            since = now
        if ident.strip() and app_path.strip() and now - since < WAIT_DAYS * 86400:
            items.append((ident.strip(), app_path.strip(), since))
    p.unlink()
    return items


def write_wait(path, items):
    """Appends (id, path, since) lines to the wait file."""
    if items:
        with open(path, "a") as f:
            for ident, app_path, since in items:
                f.write(f"{ident}\t{app_path}\t{since:.0f}\n")


def queued_files(app, api, config_dir, origin=None):
    """(label, language name, host path) per queued import and per file still waiting for its ClamAV scan; titles the app no longer knows are dropped. origin, when given, maps the host path to (id, app path, since)."""
    now = time.time()
    items = [(i, p, now) for i, p in claim_queue(str(pathlib.Path(config_dir) / "original-audio.queue"))]
    items = claim_wait(str(pathlib.Path(config_dir) / "original-audio.wait"), now) + items
    seen, titles = set(), {}
    for ident, app_path, since in items:
        if (ident, app_path) in seen:
            continue
        seen.add((ident, app_path))
        try:
            if ident not in titles:
                titles[ident] = api(("/movie/" if app == "radarr" else "/series/") + ident)
            title = titles[ident]
        except ToolError as e:
            print(f"{app}: queued {app_path}: {e}", file=sys.stderr)
            continue
        item = checked(app, title["title"], (title.get("originalLanguage") or {}).get("name"), app_path)
        if item:
            if origin is not None:
                origin[item[2]] = (ident, app_path, since)
            yield item


def main(argv):
    dry = "--dry-run" in argv
    queue = "--queue" in argv
    rc, changed = 0, []
    for app in ("radarr", "sonarr"):
        config = os.environ.get(f"OA_{app.upper()}_CONFIG", f"/srv/appdata/{app}/config.xml")
        origin, waiting = {}, []
        try:
            if queue and not any(pathlib.Path(config).parent.joinpath(f"original-audio.{k}").exists() for k in ("queue", "queue.work", "wait")):
                continue
            api = client(config)
            files = list(queued_files(app, api, pathlib.Path(config).parent, origin) if queue else media_files(app, api))
        except (ToolError, OSError) as e:
            print(f"{app}: API error: {e}", file=sys.stderr)
            rc = 1
            continue
        for label, lang, path in files:
            rc |= handle_file(app, label, lang, path, dry, changed, waiting if queue and not dry else None)
        if waiting:
            write_wait(pathlib.Path(config).parent / "original-audio.wait", [origin[w] for w in waiting if w in origin])
    if changed:
        try:
            n = refresh_jellyfin(changed)
            print(f"jellyfin: {n} of {len(changed)} changed items refreshed")
        except (ToolError, OSError) as e:
            print(e, file=sys.stderr)
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
