#!/usr/bin/env python3
"""Rebuilds Floppy's Discover per user when their library changed, then fills missing covers (README "Discover refresh").

discover-refresh.py run        as root (timer): changed users -> Floppy's manage_discover_cache + tab rebuild, then a cover sweep over every user
discover-refresh.py selftest   sudo; checks that the Floppy internals the job uses are still there (post-update check)
discover-refresh.py key-state  prints google=on when a usable Google Books key file exists, else google=off (post-update check)
"""
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass

HERE = pathlib.Path(__file__).resolve().parent
APPLY_SNIPPET = HERE / "discover-refresh-apply.py"
STATE_DIR = "/var/lib/floppy-discover-refresh"
# First path: bind-mounted into the service (ProtectHome hides /home); second: the repo file, for a run by hand.
KEY_PATHS = ["/run/floppy-google-books-key", "/home/buntu/Projects/Docker/Floppy/secrets/google_books_api_key"]
KEY_FORMAT = re.compile(r"[A-Za-z0-9_-]{20,80}")
SKIP_USERS = {"abr", "audiobook-importer", "floppy-sync", "root"}
MEDIA_TYPES = {"movie", "tv", "anime", "music", "podcast", "book", "comic", "manga", "game", "boardgame"}
MAX_JOBS_PER_RUN = 6
# REDIS_URL exists only in the compose entrypoint; the rebuild and the cache writes need the broker, so it is rebuilt from the secret inside the container.
REDIS_ENV = 'export REDIS_URL="redis://:$(cat /run/secrets/floppy_redis_password)@floppy-redis:6379/0"; '
DOCKER = ["/usr/bin/docker", "exec", "-i", "-u", "abc", "-w", "/floppy", "floppy", "sh", "-c"]


@dataclass(frozen=True)
class Job:
    user_id: str
    username: str
    media_type: str
    fingerprint: list


ZERO = [0, 0, 0, "", ""]


def plan(detect, state, skip, cap):
    """Changed (user, media type) pairs. A first-seen user is only a baseline; a pair's stored fingerprint advances only after its refresh worked."""
    jobs, new_state = [], {}
    for uid, info in sorted(detect.get("users", {}).items(), key=lambda kv: int(kv[0])):
        if info["username"] in skip:
            continue
        types = info["types"]
        if uid not in state:
            new_state[uid] = {t: list(fp) for t, fp in types.items()}
            continue
        old = state[uid]
        new_state[uid] = dict(old)
        for media_type in sorted(set(types) | set(old)):
            cur, prev = types.get(media_type, ZERO), old.get(media_type, ZERO)
            if cur != prev and len(jobs) < cap:
                jobs.append(Job(uid, info["username"], media_type, cur))
    return jobs, new_state


def manage_argv(user_id, media_type):
    if not re.fullmatch(r"\d{1,9}", str(user_id)) or media_type not in MEDIA_TYPES:
        raise ValueError("refused: odd user id or media type")
    code = REDIS_ENV + 'exec python manage.py manage_discover_cache --user-id "$0" --media-type "$1"'
    return [*DOCKER, code, str(user_id), media_type]


def run_floppy(kind, arg=None):
    try:
        if kind == "snippet":
            r = subprocess.run([*DOCKER, REDIS_ENV + 'exec python manage.py shell -c "$0"', APPLY_SNIPPET.read_text()], input=json.dumps(arg), capture_output=True, text=True, timeout=900)
        else:
            r = subprocess.run(manage_argv(*arg), capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return 1, "timeout"
    return r.returncode, r.stdout + r.stderr


def result_of(out):
    lines = [line[7:] for line in out.splitlines() if line.startswith("RESULT ")]
    return json.loads(lines[-1]) if lines else None


def load_state(state_dir):
    try:
        data = json.loads(pathlib.Path(state_dir, "state.json").read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_state(state_dir, state):
    os.makedirs(state_dir, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=state_dir, prefix=".state.")
    with os.fdopen(fd, "w") as f:
        json.dump(state, f)
    os.replace(tmp, pathlib.Path(state_dir, "state.json"))


def cover_line(stats):
    types = " ".join(f"{t}:{s.get('filled', 0)}/{s.get('missing', 0)}" + (f" hidden={s['hidden']}" if s.get("hidden") else "") + (f" released={s['released']}" if s.get("released") else "") for t, s in sorted(stats.get("types", {}).items()) if s.get("missing") or s.get("hidden") or s.get("released")) or "none missing"
    sources = ",".join(f"{k}={v}" for k, v in sorted(stats.get("sources", {}).items()))
    return f"{types} sources {sources}" if sources else types


def read_google_key(paths=KEY_PATHS, log=print):
    """The Google Books API key, or None (Amazon covers then stay off). Only a 0600 file with a plausible key is used; the key is never logged."""
    for path in paths:
        try:
            st = os.stat(path)
        except OSError:
            continue
        if st.st_size == 0:
            continue
        if st.st_mode & 0o077:
            log(f"discover-refresh: Google key file {path} must be mode 0600, Google Books off")
            return None
        try:
            key = pathlib.Path(path).read_text().strip()
        except OSError:
            return None
        if not key:
            return None
        if not KEY_FORMAT.fullmatch(key):
            log(f"discover-refresh: Google key file {path} does not hold a key, Google Books off")
            return None
        return key
    return None


def key_state(key):
    return "google=on" if key else "google=off"


def audit_line(name, audit):
    kept, removed = (audit or {}).get("kept") or [], (audit or {}).get("removed") or []
    if not kept and not removed:
        return None
    return f"amazon-audit user={name} kept={len(kept)} removed={len(removed)} | kept: {'; '.join(kept) or '-'} | removed: {'; '.join(removed) or '-'}"


def snippet(runner, op, **kw):
    code, out = runner("snippet", {"op": op, **kw})
    return code, result_of(out)


def run(runner, state_dir, log, key=None):
    code, check = snippet(runner, "check")
    if code != 0 or not check:
        log(f"discover-refresh: Floppy check failed (exit {code}), nothing done")
        return 1
    if not check.get("ok"):
        log(f"discover-refresh: skipped, Floppy internals changed: {', '.join(check.get('missing', []))}")
        return 0
    code, detect = snippet(runner, "detect")
    if code != 0 or not detect:
        log(f"discover-refresh: change detection failed (exit {code}), nothing done")
        return 1
    state = load_state(state_dir)
    jobs, new_state = plan(detect, state, SKIP_USERS, MAX_JOBS_PER_RUN)
    skip_ol = bool(check.get("upstream_books"))
    baselines = sum(1 for uid, info in detect["users"].items() if uid not in state and info["username"] not in SKIP_USERS)
    log(f"discover-refresh: users={len(detect['users'])} changed={len(jobs)} baseline={baselines} {key_state(key)}")
    ok = True
    by_user = {}
    for job in jobs:
        by_user.setdefault((job.user_id, job.username), []).append(job)
    for (uid, name), user_jobs in by_user.items():
        done = []
        for job in user_jobs:
            code, out = runner("command", (uid, job.media_type))
            if code != 0:
                ok = False
                log(f"refresh user={name} types={job.media_type} failed (exit {code}): {out.strip().splitlines()[-1:] or ['no output']}")
                continue
            done.append(job)
        if not done:
            continue
        types = [j.media_type for j in done]
        code, stats = snippet(runner, "covers", user_id=int(uid), media_types=types, rebuild=True, skip_open_library=skip_ol, google_key=key)
        if code != 0 or stats is None:
            ok = False
            log(f"refresh user={name} types={','.join(types)} rebuilt, cover step failed (exit {code})")
        else:
            log(f"refresh user={name} types={','.join(types)} rebuilt, covers {cover_line(stats)}")
            if audit_line(name, stats.get("audit")):
                log(audit_line(name, stats.get("audit")))
        for job in done:
            new_state.setdefault(uid, {})[job.media_type] = job.fingerprint
    for uid, info in sorted(detect.get("users", {}).items(), key=lambda kv: int(kv[0])):
        if info["username"] in SKIP_USERS:
            continue
        code, stats = snippet(runner, "covers", user_id=int(uid), media_types=None, rebuild=False, skip_open_library=skip_ol, google_key=key)
        if code != 0 or stats is None:
            ok = False
            log(f"sweep user={info['username']} cover step failed (exit {code})")
        elif any(s.get("filled") or s.get("deferred") or s.get("hidden") or s.get("released") for s in stats.get("types", {}).values()):
            log(f"sweep user={info['username']} covers {cover_line(stats)}")
        if audit_line(info["username"], (stats or {}).get("audit")):
            log(audit_line(info["username"], (stats or {}).get("audit")))
    save_state(state_dir, new_state)
    return 0 if ok else 1


def selftest(runner=run_floppy, log=print):
    code, check = snippet(runner, "check")
    if code == 0 and check and check.get("ok"):
        log("ok internals")
        return True
    log(f"selftest failed: {', '.join((check or {}).get('missing', [])) or f'exit {code}'}")
    return False


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    state_dir = os.path.realpath(os.environ.get("STATE_DIRECTORY", STATE_DIR))
    if cmd == "run":
        return run(run_floppy, state_dir, print, read_google_key())
    if cmd == "key-state":
        print(key_state(read_google_key()))
        return 0
    if cmd == "selftest":
        return 0 if selftest() else 1
    print(__doc__.split("\n\n")[1])
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
