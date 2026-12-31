#!/usr/bin/env python3
"""Repo-vs-live reconcile: installed copies follow the repo (every 15 min and after a commit/pull, repo-reconcile.timer/.path).
A unit, script or /etc file that differs from its repo source is fixed by the installer that names it (install-root-scripts.sh --check, install*.sh), then the project's post-update check runs; a failure restores the previous installed copies and sends ONE message (remembered in the state file).
A compose project whose container differs from the repo compose is recreated through update-project.sh <dir> recreate, except edge projects and download stacks with jobs in the queue: those are reported once with the exact command. Waits while the repo files it would install have uncommitted edits. Never deletes anything ("no repo source" is repo_drift.py's report).
Same file on fastpi and beefy: keep identical. Doc: README.md "Repo drift".
A --check is run only when the installer's header comment says it prints a number (install-root-scripts.sh); it counts as drift only when it exits 0 and prints a number > 0 on its last line (other --check meanings are ignored).
Usage: repo_reconcile.py [--dry-run] [--state FILE]    Tests: python3 test_repo_reconcile.py"""
import argparse
import fcntl
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import repo_drift as rd  # noqa: E402

REPO = rd.REPO
EDGE = {"traefik", "authentik", "crowdsec", "adguard", "cloudflared", "wireguardvpn"}
DOWNLOADS = {"mouse", "movie-downloads"}
FIXABLE = re.compile(r"^(image:|env key missing|mount missing|label (missing|changed)|config-hash)")
STATEFUL_TIERS = {"notify", "edge"}
RISKY = re.compile(r"docker\s+(compose\s+)?(restart|stop|down|rm)\b|compose\s+(up|down|restart|stop)\b|systemctl\s+(restart|stop)\s+\S*(traefik|authentik|crowdsec|adguard|docker)")
BUSY_QBIT = ("downloading", "stalledDL", "metaDL", "forcedMetaDL", "queuedDL", "forcedDL", "checkingDL", "checkingResumeData", "allocating", "moving")
CHECK_HEADER = re.compile(r"^#.*--check\b.*\b(prints?|number|count)\b", re.M | re.I)
INSTALL_TIMEOUT = 1800
CHECK_TIMEOUT = 600


def sha(*parts):
    h = hashlib.sha256()
    for p in parts:
        h.update(p if isinstance(p, bytes) else str(p).encode())
    return h.hexdigest()[:16]


def run(argv, env=None, timeout=INSTALL_TIMEOUT, cwd=None):
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=timeout, env=env, cwd=cwd)
        return p.returncode, (p.stdout + p.stderr)
    except (OSError, subprocess.SubprocessError) as e:
        return 99, f"{argv[0]}: {e}"


# ---------- items ----------

class Item:
    """kind files: live paths fixed by one installer. kind compose: a project dir to recreate. kind report: nothing to run, say it once."""

    def __init__(self, kind, key, sig, title, **kw):
        self.kind, self.key, self.sig, self.title = kind, key, sig, title
        self.installer = kw.get("installer")
        self.paths = kw.get("paths", [])
        self.pairs = kw.get("pairs", [])
        self.dir = kw.get("dir")
        self.details = kw.get("details", [])
        self.command = kw.get("command", "")
        self.project = kw.get("project")
        self.has_check = kw.get("has_check", False)
        self.watch = kw.get("watch", [])


def project_of(path, repo=REPO):
    """Docker/<Project>/... -> Project when post-update.d/<Project>.sh exists."""
    try:
        rel = Path(path).resolve().relative_to(repo / "Docker")
    except ValueError:
        return None
    p = rel.parts[0] if rel.parts else None
    return p if p and (repo / "Docker/_global/post-update.d" / f"{p}.sh").is_file() else None


def find_installer(live, cands, installers, repo=REPO):
    """The installer script that names the live file's source: its basename, or `stem.{a,b}` brace lists. Closest to the source wins."""
    name = live.name
    stem, _, ext = name.rpartition(".")
    pat = re.compile(r"\b" + re.escape(stem) + r"\.\{[^}]*\b" + re.escape(ext) + r"\b") if stem else None
    hits = [i for i, text in installers if name in text or (pat and pat.search(text))]
    if not hits:
        return None

    def near(i):
        return max((len(os.path.commonpath([str(i.parent), str(c.parent)])) for c in cands), default=0) if cands else 0

    return sorted(hits, key=lambda i: (-near(i), str(i)))[0]


def list_installers(repo=REPO, runner=rd.sh):
    out = []
    for n in runner(["git", "-C", str(repo), "ls-files"]).stdout.split("\n"):
        if n.endswith(".sh") and not rd.SKIP_REPO.search(n) and re.search(r"(^|/)(install|setup)[^/]*\.sh$", n) and (repo / n).is_file():
            out.append(repo / n)
    return out


def is_risky(text):
    for line in text.splitlines():
        s = line.strip()
        if s and not s.startswith(("#", "echo", "printf")) and RISKY.search(s):
            return True
    return False


def collect_file_items(repo=REPO):
    index = rd.RepoIndex(repo)
    live = [*[p for r in rd.UNIT_DIRS if r.is_dir() for p in rd.list_regular(r)], *[p for r in rd.SCRIPT_DIRS if r.is_dir() for p in rd.list_regular(r)],
            *[p for r in rd.ETC_DIRS if r.is_dir() for p in rd.list_regular(r)]]
    owned = rd.dpkg_owned(live)
    installers = [(i, i.read_text(errors="replace")) for i in list_installers(repo)]
    by_inst = {}
    orphans = []
    for p in live:
        if str(p) in owned:
            continue
        cands = index.candidates(p)
        if rd.check_file(p, cands) != "differs from repo":
            continue
        inst = find_installer(p, cands, installers, repo)
        if inst is None:
            orphans.append((p, cands))
        else:
            by_inst.setdefault(inst, []).append((p, cands))
    items = []
    texts = dict(installers)
    for inst, pairs in by_inst.items():
        rel = str(inst.relative_to(repo))
        srcs = sorted({c for _, cs in pairs for c in cs})
        sig = sha(*[c.read_bytes() for c in srcs if c.is_file()])
        if is_risky(texts[inst]):
            items.append(Item("report", f"risky:{rel}", sig, f"{rel} restarts services (yes-first), not run by itself", command=f"bash {inst}", paths=[p for p, _ in pairs]))
            continue
        items.append(Item("files", f"files:{rel}", sig, rel, installer=inst, paths=[p for p, _ in pairs], pairs=pairs, project=project_of(inst, repo), watch=[inst, *srcs]))
    for p, cands in orphans:
        sig = sha(*[c.read_bytes() for c in cands if c.is_file()])
        items.append(Item("report", f"noinstaller:{p}", sig, f"{p} differs from the repo and no installer names it", command="add it to its install.sh, then run that"))
    for inst, text in installers:
        if not CHECK_HEADER.search("\n".join(text.splitlines()[:15])) or any(i.installer == inst for i in items):
            continue
        rc, out = run(["bash", str(inst), "--check"], timeout=CHECK_TIMEOUT)
        last = (out.strip().splitlines() or ["?"])[-1]
        if rc != 0 or not last.isdigit() or last == "0":
            continue
        rel = str(inst.relative_to(repo))
        items.append(Item("files", f"files:{rel}", sha(rel, last), rel, installer=inst, project=project_of(inst, repo), has_check=True, details=[f"--check: {last}"]))
    return items


def tiers(repo=REPO):
    out = {}
    try:
        for line in (repo / "Docker/_global/auto-update.conf").read_text().splitlines():
            f = line.split()
            if len(f) >= 2 and f[0] in ("auto", "notify", "edge", "edge-auto"):
                out.setdefault(f[1], set()).add(f[0])
    except OSError:
        pass
    return out


def collect_compose_items(repo=REPO, collect=rd.collect_compose):
    by_dir = {}
    for it in collect():
        if not FIXABLE.match(it["detail"]):
            continue
        proj = it["path"].rsplit("/", 1)[0]
        d = Path(proj) if proj.startswith("/") else repo / "Docker" / proj
        by_dir.setdefault(d, []).append(it["detail"])
    tier = tiers(repo)
    items = []
    for d, details in sorted(by_dir.items()):
        name = d.name
        rel = str(d.relative_to(repo)) if str(d).startswith(str(repo)) else str(d)
        tree = rd.sh(["git", "-C", str(repo), "rev-parse", f"HEAD:{rel}"]).stdout.strip()
        sig = sha(tree, *sorted(details))
        cmd = f"{HERE}/update-project.sh {d} recreate"
        items.append(Item("compose", f"compose:{name}", sig, name, dir=d, details=sorted(set(details)), command=cmd, project=name, watch=[d]))
        items[-1].stateful_image = any(x.startswith("image:") for x in details) and bool(tier.get(name, set()) & STATEFUL_TIERS)
    return items


# ---------- busy download stacks ----------

def _json_get(url, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read())


def busy_mouse(ctx):
    ini = Path("/mnt/seagate-red/sabnzbd/config/sabnzbd.ini")
    key = next((l.split("=", 1)[1].strip() for l in ini.read_text().splitlines() if l.startswith("api_key")), "")
    rc, out = ctx.run(["docker", "exec", "traefik", "wget", "-qO-", "-T", "10", f"http://10.24.25.2:8081/api?output=json&mode=queue&apikey={key}"], timeout=30)
    sab = json.loads(out)["queue"]["noofslots"] if rc == 0 else None
    rc, out = ctx.run(["docker", "exec", "traefik", "wget", "-qO-", "-T", "10", "http://10.24.25.2:8080/api/v2/torrents/info"], timeout=30)
    qb = [t for t in json.loads(out) if str(t.get("state", "")).startswith(BUSY_QBIT)] if rc == 0 else None
    return busy_verdict(sab, qb)


def busy_movie(ctx):
    d = ctx.repo / "Docker/Movie-Downloads"
    key = (d / "secrets/hook/sabnzbd.apikey").read_text().strip()
    sab = _json_get(f"http://127.0.0.1:8081/api?output=json&mode=queue&apikey={urllib.parse.quote(key)}")["queue"]["noofslots"]  # leak-check: ok
    import http.cookiejar
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    pw = (d / "secrets/qbit-webui.password").read_text().strip()
    op.open(urllib.request.Request("http://127.0.0.1:8080/api/v2/auth/login", urllib.parse.urlencode({"username": "admin", "password": pw}).encode()), timeout=10).read()  # leak-check: ok
    qb = [t for t in json.loads(op.open("http://127.0.0.1:8080/api/v2/torrents/info", timeout=10).read()) if str(t.get("state", "")).startswith(BUSY_QBIT)]
    return busy_verdict(sab, qb)


def busy_verdict(sab, qb):
    """(busy, why): unknown counts as busy."""
    if sab is None or qb is None:
        return True, "queue not readable"
    if sab or qb:
        return True, f"queue: {sab} SABnzbd job(s), {len(qb)} qBittorrent download(s)"
    return False, ""


BUSY = {"mouse": busy_mouse, "movie-downloads": busy_movie}


# ---------- context ----------

class Ctx:
    def __init__(self, host, repo=REPO, state_path=None, dry_run=False):
        self.host, self.repo, self.dry_run = host, repo, dry_run
        self.state_path = Path(state_path or Path.home() / ".local/state/repo-reconcile/state.json")
        self.sudo = ["sudo", "-n"]
        self.collect_failed = set()
        self.scripts = HERE
        self.log = lambda m: print(m, flush=True)

    def run(self, argv, env=None, timeout=INSTALL_TIMEOUT, cwd=None):
        return run(argv, env, timeout, cwd)

    def discover(self):
        items = []
        for name, fn in (("files", collect_file_items), ("compose", collect_compose_items)):
            try:
                items += fn(self.repo)
            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
                self.log(f"ERROR {name} drift not collected: {e}")
                self.collect_failed.add(name)
        return items

    def dirty(self, item):
        """True when a repo file the item depends on has uncommitted edits (someone is mid-change): wait for the commit."""
        if not item.watch:
            return False
        rc, out = self.run(["git", "-C", str(self.repo), "status", "--porcelain", "--untracked-files=no", "--", *map(str, item.watch)], timeout=60)
        return rc == 0 and bool(out.strip())

    def busy(self, item):
        fn = BUSY.get(item.project.lower()) if item.project else None
        if not fn:
            return False, ""
        try:
            return fn(self)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
            return True, f"queue not readable ({type(e).__name__})"

    def notify(self, message):
        n = self.scripts / "notify.sh"
        argv = [str(n), "action", message] if n.is_file() else [str(self.scripts / "oob-alert.sh"), message]
        return self.run(argv, timeout=60)[0]

    def verify(self, item):
        """True when the installer's work holds: its --check says 0, or every live path equals a repo source."""
        if item.has_check:
            rc, out = self.run(["bash", str(item.installer), "--check"], timeout=CHECK_TIMEOUT)
            return rc == 0 and (out.strip().splitlines() or ["?"])[-1] == "0"
        return all(rd.check_file(p, c) is None for p, c in item.pairs)

    def project_check(self, project):
        """Failed check ids of post-update-check.sh <Project> (None: no check for it)."""
        if not project:
            return None
        rc, out = self.run([str(self.scripts / "post-update-check.sh"), project], timeout=CHECK_TIMEOUT)
        last = (out.strip().splitlines() or [""])[-1]
        return set(last[len("FAILED:"):].split()) if rc != 0 or last.startswith("FAILED:") else set()

    def snapshot(self, item, tmp):
        saved = {}
        for p in item.paths:
            if Path(p).is_file():
                dst = Path(tmp) / sha(p)
                rc, _ = self.run([*self.sudo, "cp", "-p", str(p), str(dst)]) if self.sudo else self.run(["cp", "-p", str(p), str(dst)])
                if rc == 0:
                    saved[str(p)] = dst
        return saved

    def restore(self, saved):
        for p, src in saved.items():
            self.run([*self.sudo, "cp", "-p", str(src), p])
        if any(str(p).startswith("/etc/systemd") for p in saved):
            self.run([*self.sudo, "systemctl", "daemon-reload"])


# ---------- state ----------

def load_state(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {"failed": {}, "reported": {}}


def save_state(path, st):
    rd.atomic_write(path, json.dumps(st, indent=1, sort_keys=True) + "\n")


# ---------- the loop ----------

def msg(host, title, lines):
    return f"⚠️ <b>repo-reconcile on {html.escape(host)}: {html.escape(title)}</b>\n\n" + "\n".join("• " + html.escape(l) for l in lines)


def tail(out, n=3):
    return " / ".join((out.strip().splitlines() or ["no output"])[-n:])[:300]


def report_once(ctx, st, item, why, command):
    if st["reported"].get(item.key) == item.sig:
        return
    ctx.log(f"REPORT {item.key}: {why}; run: {command}")
    if ctx.dry_run:
        return
    ctx.notify(msg(ctx.host, item.title, [why, f"run: {command}"]))
    st["reported"][item.key] = item.sig


def fail(ctx, st, item, why):
    ctx.log(f"FAILED {item.key}: {why}")
    if st["failed"].get(item.key) != item.sig:
        ctx.notify(msg(ctx.host, f"{item.title} rolled back" if item.kind == "files" else f"{item.title} not recreated", [why]))
    st["failed"][item.key] = item.sig


def do_files(ctx, st, item):
    import tempfile
    cmd = f"bash {item.installer}"
    ctx.log(f"INSTALL {item.key}: {cmd}" + (f"; then post-update-check.sh {item.project}" if item.project else ""))
    if ctx.dry_run:
        return
    before = ctx.project_check(item.project)
    with tempfile.TemporaryDirectory(prefix="repo-reconcile-") as tmp:
        saved = ctx.snapshot(item, tmp)
        rc, out = ctx.run(["bash", str(item.installer)], cwd=str(Path(item.installer).parent))
        why = None
        if rc != 0:
            why = f"installer exit {rc}: {tail(out)}"
        elif not ctx.verify(item):
            why = "installer ran but the installed copy still differs from the repo"
        else:
            after = ctx.project_check(item.project)
            if after is not None and after - (before or set()):
                why = f"post-update-check.sh {item.project} fails: {' '.join(sorted(after - (before or set())))}"
        if why:
            ctx.restore(saved)
            fail(ctx, st, item, why + " (previous copies restored)")
            return
    st["failed"].pop(item.key, None)
    ctx.log(f"OK {item.key}")


def do_compose(ctx, st, item):
    low = item.project.lower()
    if low in EDGE:
        return report_once(ctx, st, item, "edge project: drift is not recreated by itself (yes-first)", item.command)
    if getattr(item, "stateful_image", False):
        return report_once(ctx, st, item, "image ref differs on a stateful project (tier notify/edge): the owner recreates it", item.command)
    if low in DOWNLOADS:
        busy, why = ctx.busy(item)
        if busy:
            return report_once(ctx, st, item, f"download stack with jobs ({why}); recreate when the queue is empty", item.command)
    ctx.log(f"RECREATE {item.key}: {item.command} ({'; '.join(item.details)[:200]})")
    if ctx.dry_run:
        return
    rc, out = ctx.run([str(ctx.scripts / "update-project.sh"), str(item.dir), "recreate"], cwd=str(item.dir))
    if rc != 0:
        return fail(ctx, st, item, f"update-project.sh recreate exit {rc} (1 rolled back, 3 rollback failed): {tail(out)}")
    st["failed"].pop(item.key, None)
    st["reported"].pop(item.key, None)
    ctx.log(f"OK {item.key}")


def reconcile(ctx, items=None):
    st = load_state(ctx.state_path)
    items = ctx.discover() if items is None else items
    live = {i.key for i in items}
    skip = {"files": "files:", "compose": "compose:"}
    keep = tuple(skip[n] for n in ctx.collect_failed)
    for k in ("failed", "reported"):
        st[k] = {a: b for a, b in st[k].items() if a in live or a.startswith(keep)}
    if not items:
        ctx.log("no drift")
    for item in items:
        if st["failed"].get(item.key) == item.sig:
            ctx.log(f"SKIP {item.key}: failed before with the same repo state, waiting for a new change")
            continue
        if item.kind in ("files", "compose") and ctx.dirty(item):
            ctx.log(f"WAIT {item.key}: uncommitted edits in the repo, waiting for the commit")
            continue
        if item.kind == "report":
            report_once(ctx, st, item, item.title, item.command)
        elif item.kind == "files":
            do_files(ctx, st, item)
        else:
            do_compose(ctx, st, item)
    if not ctx.dry_run:
        save_state(ctx.state_path, st)
    return st


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="print what would run, change nothing, send nothing")
    ap.add_argument("--state", help="state file (default ~/.local/state/repo-reconcile/state.json)")
    ap.add_argument("--host", default=os.uname().nodename)
    a = ap.parse_args(argv)
    ctx = Ctx(a.host, state_path=a.state, dry_run=a.dry_run)
    if not a.dry_run and ctx.run(["systemctl", "is-active", "--quiet", "auto-update.service"], timeout=30)[0] == 0:
        print("auto-update.service is running, nothing done")
        return 0
    if not a.dry_run and ctx.run(["pgrep", "-f", "update-project\\.sh"], timeout=30)[0] == 0:
        print("an update-project.sh run is active, nothing done")
        return 0
    ctx.state_path.parent.mkdir(parents=True, exist_ok=True)
    lock = open(ctx.state_path.parent / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another repo-reconcile run is active, nothing done")
        return 0
    try:
        reconcile(ctx)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
