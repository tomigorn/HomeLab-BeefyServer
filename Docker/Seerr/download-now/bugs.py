"""Bug reports (README "Bug reports"): problems on report.holy-grail.ch that are not one title. Stored in bugs.json beside manual.json, never in Manual interaction.
The reporter edits or deletes a report while it is open; an admin (page or this file's command) sets in progress / fixed / won't fix with a short reply, which locks it.
Command: python3 /app/bugs.py list [--open] | show <id> | set <id> <open|progress|fixed|wontfix> ["reply"]"""
import contextlib
import fcntl
import json
import os
import pathlib
import secrets
import shutil
import sys
import threading
import time

NOW = time.time
DAILY = 5
TEXT_MAX = 2000
DEVICE_MAX = 100
REPLY_MAX = 500
LIST_MAX = 200
STATUSES = ("open", "progress", "fixed", "wontfix")
PUBLIC = ("id", "user", "text", "device", "status", "reply", "at", "updated")
LOCK = threading.Lock()


class Refused(Exception):
    def __init__(self, status, error):
        super().__init__(error)
        self.status, self.error = status, error


class Unreadable(Exception):
    pass


def ts(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def day_of(t):
    return time.strftime("%Y-%m-%d", time.localtime(t))


def path_of(manual_file):
    return pathlib.Path(manual_file).with_name("bugs.json")


@contextlib.contextmanager
def store(manual_file):
    """The stored data under a lock shared with the command (another process); a missing file is empty, an unreadable one raises and is never overwritten."""
    path = path_of(manual_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    with LOCK, open(path.with_name("bugs.json.lock"), "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        data = {"bugs": {}, "sent": {}}
        if path.exists():
            try:
                data = json.loads(path.read_text())
                if not isinstance(data.get("bugs"), dict) or not isinstance(data.get("sent"), dict):
                    raise ValueError("layout")
            except (OSError, ValueError, AttributeError) as e:
                raise Unreadable(f"{path.name}: {type(e).__name__}") from None
        before = json.dumps(data, sort_keys=True)
        yield data
        if json.dumps(data, sort_keys=True) != before:
            if path.exists():
                shutil.copyfile(path, path.with_name(path.name + ".bak"))
            tmp = path.with_name(path.name + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)


def text_of(v, limit, required):
    if v is None and not required:
        return ""
    if not isinstance(v, str) or len(v) > limit or required and not v.strip():
        raise Refused(400, "bad request")
    return v.strip()


def bug_id(req):
    i = req.get("id")
    if not isinstance(i, str) or len(i) != 12 or any(c not in "0123456789abcdef" for c in i):
        raise Refused(400, "bad request")
    return i


def sent_today(data, user, now):
    return (data["sent"].get(user) or {}).get(day_of(now), 0)


def left(manual_file, user, admin):
    if admin:
        return None
    with store(manual_file) as data:
        return max(0, DAILY - sent_today(data, user, NOW()))


def public(r, user):
    out = {k: r.get(k) for k in PUBLIC}
    out["editable"] = r.get("user") == user and r.get("status") == "open"
    return out


def view(manual_file, user, admin):
    with store(manual_file) as data:
        rs = [r for r in data["bugs"].values() if admin or r.get("user") == user]
    rs.sort(key=lambda r: (r.get("at") or "", r.get("id")), reverse=True)
    return {"bugs": [public(r, user) for r in rs[:LIST_MAX]], "left": left(manual_file, user, admin), "daily": DAILY}


def create(manual_file, user, admin, req):
    text, device = text_of(req.get("text"), TEXT_MAX, True), text_of(req.get("device"), DEVICE_MAX, False)
    now = NOW()
    with store(manual_file) as data:
        if not admin and sent_today(data, user, now) >= DAILY:
            raise Refused(429, "limit")
        i = secrets.token_hex(6)
        data["bugs"][i] = {"id": i, "user": user, "text": text, "device": device, "status": "open", "reply": "", "at": ts(now), "updated": ts(now),
                           "history": [{"at": ts(now), "by": user, "status": "open", "reply": ""}]}
        data["sent"][user] = {day_of(now): sent_today(data, user, now) + 1}
    print(f"bug report: {user} {i}", flush=True)
    return {"id": i}


def own_open(data, user, i):
    r = data["bugs"].get(i)
    if r is None or r.get("user") != user:
        raise Refused(404, "not found")
    if r.get("status") != "open":
        raise Refused(409, "locked")
    return r


def edit(manual_file, user, req):
    i = bug_id(req)
    text, device = text_of(req.get("text"), TEXT_MAX, True), text_of(req.get("device"), DEVICE_MAX, False)
    with store(manual_file) as data:
        r = own_open(data, user, i)
        r.update(text=text, device=device, updated=ts(NOW()))
    return {"id": i}


def delete(manual_file, user, req):
    i = bug_id(req)
    with store(manual_file) as data:
        own_open(data, user, i)
        del data["bugs"][i]
    print(f"bug report deleted: {user} {i}", flush=True)
    return {"id": i}


def set_status(manual_file, by, req):
    i = bug_id(req)
    status = req.get("status")
    if status not in STATUSES:
        raise Refused(400, "bad request")
    reply = text_of(req.get("reply"), REPLY_MAX, False)
    now = NOW()
    with store(manual_file) as data:
        r = data["bugs"].get(i)
        if r is None:
            raise Refused(404, "not found")
        r.update(status=status, reply=reply, updated=ts(now))
        r.setdefault("history", []).append({"at": ts(now), "by": by, "status": status, "reply": reply})
    print(f"bug report {i}: {status} by {by}", flush=True)
    return {"id": i}


def route(manual_file, user, admin, method, path, req):
    """The /api/bugs paths of report.py; req is the checked JSON body of a POST."""
    if method == "GET" and path == "/api/bugs":
        return view(manual_file, user, admin)
    if method == "POST" and path == "/api/bugs":
        return create(manual_file, user, admin, req)
    if method == "POST" and path == "/api/bugs/edit":
        return edit(manual_file, user, req)
    if method == "POST" and path == "/api/bugs/delete":
        return delete(manual_file, user, req)
    if method == "POST" and path == "/api/bugs/status":
        if not admin:
            raise Refused(403, "forbidden")
        return set_status(manual_file, user, req)
    raise Refused(404, "not found")


def line(r):
    first = (r.get("text") or "").splitlines()[0] if r.get("text") else ""
    return f"{r['id']}  {r.get('status'):<8} {r.get('at')}  {r.get('user')}  [{r.get('device') or '-'}]  {first[:100]}"


USAGE = "usage: bugs.py list [--open] | show <id> | set <id> <open|progress|fixed|wontfix> [\"reply\"]"


def main(argv, env):
    manual_file = env.get("DN_MANUAL_STATE")
    if not manual_file or not argv:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        cmd = argv[0]
        if cmd == "list" and argv[1:] in ([], ["--open"]):
            with store(manual_file) as data:
                rs = sorted(data["bugs"].values(), key=lambda r: r.get("at") or "", reverse=True)
            for r in rs:
                if argv[1:] != ["--open"] or r.get("status") in ("open", "progress"):
                    print(line(r))
            return 0
        if cmd == "show" and len(argv) == 2:
            with store(manual_file) as data:
                r = data["bugs"].get(argv[1])
            if r is None:
                print("not found", file=sys.stderr)
                return 1
            print(json.dumps(r, ensure_ascii=False, indent=2))
            return 0
        if cmd == "set" and len(argv) in (3, 4):
            set_status(manual_file, "admin (command)", {"id": argv[1], "status": argv[2], "reply": argv[3] if len(argv) == 4 else ""})
            print(f"{argv[1]}: {argv[2]}")
            return 0
    except Refused as e:
        print(e.error, file=sys.stderr)
        return 1 if e.status == 404 else 2
    except Unreadable as e:
        print(f"unreadable: {e}", file=sys.stderr)
        return 1
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ))
