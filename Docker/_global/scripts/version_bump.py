#!/usr/bin/env python3
"""Weekly version bump: newer version tags and moved digest pins in the compose files, newer base-image tags of our own builds, lockfile updates.

What it looks at:
  compose   image: name:tag[@digest] in Docker/*/docker-compose.yaml, the tag written literally, as a ${VAR:-default} default, or in .env (+ .env.example)
  base      FROM name:tag[@digest] in the Dockerfiles of the projects in rebuild-local.conf
  lockfile  Cargo.lock (cargo update), package-lock.json (npm update --package-lock-only), uv.lock (uv lock --upgrade) in those build contexts
A newer tag has the same shape (digits replaced, e.g. vN.N.N or N.N-alpine) and is BUMP_MIN_AGE_DAYS old (image created date; a digest pin: first seen by this tool).
Lockfiles take only packages BUMP_LOCK_MIN_AGE_DAYS old, by the tools' own gates: cargo min-publish-age (cargo 1.100+), npm min-release-age (npm 11.10+), uv exclude-newer; an older tool fails the update, nothing changes.

What it does:
  auto tier (auto-update.conf), same major      edit, update-project.sh pull (backups, checks, post-update check, rollback); success -> commit (never pushed), failure -> files back
  own builds (base tag, lockfile), same major   edit, rebuild_local.py <project> (build, tests, recreate, checks, rollback); success -> commit, failure -> files back
  edge (Traefik, Authentik, CrowdSec, AdGuard, cloudflared, WireGuard), notify, unlisted, other repos: prepare (reported with the edit, never applied)
  a major version: reported only
A bump that rolled back is held back until a newer version appears. A file with uncommitted changes is left alone.

Docker Hub login: Docker/_global/secrets/dockerhub.env (DOCKERHUB_USER, DOCKERHUB_TOKEN: a read-only access token) -> skopeo login + docker login before each run (also auto_update.py); without it a stored docker login, else anonymous.

Usage: auto_update.py --bump [--dry-run] [project ...]   (or version_bump.py; --dry-run lists what it would bump with ages and changes nothing)
Env: BUMP_MIN_AGE_DAYS (3), BUMP_LOCK_MIN_AGE_DAYS (7), BUMP_REGISTRY_SECRETS (path), BUMP_DEADLINE (HH:MM: no apply starts in the two hours from then), BUMP_STATE / BUMP_TEXTFILE (paths), BUMP_HOST (label), BUMP_BUILD_LOCK (lockfile builds wait for it), BUMP_BUILD_NETWORK (host: lockfile builds on the host network)
"""
import calendar
import fcntl
import io
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DOCKER = REPO / "Docker"
SCRIPTS = DOCKER / "_global" / "scripts"
STATE = Path(os.environ.get("BUMP_STATE", "/var/lib/version-bump"))
TEXTFILE = Path(os.environ.get("BUMP_TEXTFILE", "/var/lib/node-exporter/textfile"))
HOST = os.environ.get("BUMP_HOST") or socket.gethostname().split(".")[0]
ARCH = {"aarch64": "arm64", "x86_64": "amd64"}.get(platform.machine(), platform.machine())
MIN_AGE = float(os.environ.get("BUMP_MIN_AGE_DAYS", "3"))
# packages: a hijacked release is usually found and pulled within days
LOCK_MIN_AGE = float(os.environ.get("BUMP_LOCK_MIN_AGE_DAYS", "7"))
REGISTRY_SECRETS = Path(os.environ.get("BUMP_REGISTRY_SECRETS", str(DOCKER / "_global" / "secrets" / "dockerhub.env")))
DEADLINE = os.environ.get("BUMP_DEADLINE", "")
PACE_S = float(os.environ.get("BUMP_PACE_S", "2"))
# lockfile builds wait for this lock (fastpi: the rust-build lock its builds share)
BUILD_LOCK = os.environ.get("BUMP_BUILD_LOCK", "")
# beefy: bridge builds have no DNS (DOCKER-USER), its builds use the host network like its compose builds
BUILD_NETWORK = os.environ.get("BUMP_BUILD_NETWORK", "")
EDGE = {"traefik", "authentik", "crowdsec", "adguard", "cloudflared", "wireguardvpn"}
LOCKS = {"Cargo.lock": "Cargo.toml", "package-lock.json": "package.json", "uv.lock": "pyproject.toml"}
DAY = 86400.0
PRE = re.compile(r"(rc|alpha|beta|dev|pre|nightly|snapshot|test)", re.I)
VAR = re.compile(r"\$\{(\w+)(?:(:?[-?])([^}]*))?\}")


# ---------------------------------------------------------------- tags

def parse_tag(tag: str):
    """-> (shape, numbers) for a version tag (v1.2.3, 1.31.7-alpine, 3.1.0.5799-ls170), None for latest, stable, local, pre-releases."""
    if not tag or not re.match(r"v?\d", tag) or PRE.search(tag):
        return None
    return re.sub(r"\d+", "N", tag), tuple(int(x) for x in re.findall(r"\d+", tag))


def newer(current: str, tags: list[str]) -> list[str]:
    """Tags of the same shape that are newer than current, oldest first."""
    cur = parse_tag(current)
    if not cur:
        return []
    out = [(p[1], t) for t in tags if (p := parse_tag(t)) and p[0] == cur[0] and p[1] > cur[1]]
    return [t for _, t in sorted(out)]


# images whose minor step may break code (Python removes APIs in minor releases, PEP 387): the first two numbers count as the major
MAJOR_DEPTH = {"python": 2}


def is_major(old: str, new: str, name: str = "") -> bool:
    a, b = parse_tag(old), parse_tag(new)
    n = MAJOR_DEPTH.get(name.rsplit("/", 1)[-1], 1)
    return bool(a and b and a[1][:n] != b[1][:n])


def choose(current: str, tags: list[str], age, min_age: float, max_probe: int = 3, name: str = "") -> dict:
    """The newest same-major tag at least min_age days old (asks age(tag) for at most max_probe tags, newest first), the newest too young one, the newest major."""
    cands = newer(current, tags)
    same = [t for t in cands if not is_major(current, t, name)]
    majors = [t for t in cands if is_major(current, t, name)]
    res = {"to": None, "age": None, "waiting": None, "major": majors[-1] if majors else None}
    for t in list(reversed(same))[:max_probe]:
        a = age(t)
        if a is not None and a >= min_age:
            res["to"], res["age"] = t, a
            break
        if res["waiting"] is None:
            res["waiting"] = (t, a)
    return res


def split_ref(ref: str) -> tuple[str, str, str]:
    """name:tag@digest -> (name, tag, digest); no tag = latest."""
    ref, _, digest = ref.partition("@")
    last = ref.rsplit("/", 1)[-1]
    if ":" in last:
        name, tag = ref.rsplit(":", 1)
    else:
        name, tag = ref, "latest"
    return name, tag, digest


def created_age(image: dict, arch: str, now: float):
    """Days since the image (this arch's entry of a multi-arch index) was created; None when unknown or a reproducible-build epoch date."""
    if "created" not in image:
        image = image.get(f"linux/{arch}") or next(iter(image.values()), {})
    c = (image or {}).get("created") or ""
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", c)
    if not m:
        return None
    ts = calendar.timegm(time.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S"))
    if ts < DAY:
        return None
    return int((now - ts) // DAY)


def digest_wait(state: dict, key: str, digest: str, now: float, min_age: float) -> int:
    """Days since this tool first saw the tag on this digest (a digest pin has no release date of its own)."""
    seen = state.setdefault("digests", {})
    if seen.get(key, {}).get("digest") != digest:
        seen[key] = {"digest": digest, "first_seen": now}
    return int((now - seen[key]["first_seen"]) // DAY)


# ---------------------------------------------------------------- files

def parse_env(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        m = re.match(r"\s*(?:export\s+)?(\w+)=(.*)$", line)
        if m and not line.lstrip().startswith("#"):
            out[m.group(1)] = m.group(2).strip().strip("'\"")
    return out


def _resolve(s: str, env: dict) -> str:
    def sub(m):
        val = env.get(m.group(1), "")
        if not val and m.group(2) and m.group(2).endswith("-"):
            return m.group(3) or ""
        return val
    return VAR.sub(sub, s)


def compose_refs(text: str, env_text: str) -> list[dict]:
    """image: lines with a version tag or a digest pin: name, tag, digest, where (compose = in this file, env = in .env), var, raw, line."""
    env = parse_env(env_text)
    out = []
    for i, line in enumerate(text.splitlines()):
        m = re.match(r"\s*image:\s*([\"']?)((?:\$\{[^}]*\}|[^\"'\s#$])+)\1", line)
        if not m:
            continue
        raw = m.group(2)
        last = list(VAR.finditer(raw))
        ref = {"raw": raw, "line": i, "where": "compose", "var": ""}
        if last and last[-1].end() == len(raw) and raw[last[-1].start() - 1:last[-1].start()] == ":":
            v = last[-1]
            name = _resolve(raw[:v.start() - 1], env)
            if env.get(v.group(1)):
                value, ref["where"] = env[v.group(1)], "env"
            elif v.group(2) and v.group(2).endswith("-") and v.group(3):
                value = v.group(3)
            else:
                continue
            ref["var"] = v.group(1)
            _, tag, digest = split_ref("x:" + value)
        elif "$" in raw:
            continue
        else:
            name, tag, digest = split_ref(raw)
        if "$" in name or not (parse_tag(tag) or digest):
            continue
        out.append(dict(ref, name=name, tag=tag, digest=digest))
    return out


def unique_refs(refs: list[dict]) -> list[dict]:
    """One entry per ref and place (.env variable or literal), with every compose line that names it in lines."""
    out: dict[tuple, dict] = {}
    for r in refs:
        key = (r["name"], r["tag"], r["digest"], r["where"], r["var"])
        if key in out:
            out[key]["lines"].append(r["line"])
        else:
            out[key] = dict(r, lines=[r["line"]])
    return list(out.values())


def _rel(p: Path) -> str:
    """A path as the digest names it: below Docker/, else below the repo, else absolute."""
    for root in (DOCKER, REPO):
        if p.resolve().is_relative_to(root):
            return str(p.resolve().relative_to(root))
    return str(p)


def _token(tag: str, digest: str) -> str:
    return tag + (f"@{digest}" if digest else "")


def edit_compose(text: str, ref: dict, tag: str, digest: str) -> str:
    """The compose file with this ref's tag (and digest pin) replaced, on its own line only."""
    lines = text.splitlines(keepends=True)
    idx = ref.get("lines") or ([ref["line"]] if ref.get("line") is not None else
                               [next(n for n, ln in enumerate(lines) if "image:" in ln and ref["raw"] in ln)])
    old, new = _token(ref["tag"], ref["digest"]), _token(tag, digest)
    for i in idx:
        if ref.get("var"):
            lines[i] = re.sub(r"(\$\{" + ref["var"] + r":?-)" + re.escape(old) + r"\}", lambda m: m.group(1) + new + "}", lines[i])
        else:
            lines[i] = lines[i].replace(f"{ref['name']}:{old}", f"{ref['name']}:{new}", 1)
    return "".join(lines)


def set_env_var(text: str, var: str, value: str) -> str:
    return re.sub(rf"(?m)^({re.escape(var)}=).*$", lambda m: m.group(1) + value, text, count=1)


def dockerfile_refs(text: str) -> list[dict]:
    """FROM refs with a version tag or digest pin, without stage names and duplicates."""
    out, stages, seen = [], set(), set()
    for line in text.splitlines():
        w = line.split()
        if not w or w[0].upper() != "FROM":
            continue
        w = [x for x in w[1:] if not x.startswith("--")]
        if not w:
            continue
        if len(w) >= 3 and w[1].upper() == "AS":
            stages.add(w[2].lower())
        raw = w[0]
        if raw.lower() in stages or raw == "scratch" or "$" in raw or raw in seen:
            continue
        seen.add(raw)
        name, tag, digest = split_ref(raw)
        if parse_tag(tag) or digest:
            out.append({"raw": raw, "name": name, "tag": tag, "digest": digest})
    return out


def edit_dockerfile(text: str, ref: dict, tag: str, digest: str) -> str:
    new = f"{ref['name']}:{_token(tag, digest)}"
    return re.sub(r"(?m)^(\s*FROM\s+(?:--\S+\s+)*)" + re.escape(ref["raw"]) + r"(?=\s|$)", lambda m: m.group(1) + new, text)


def service_images(config: dict) -> dict[str, str]:
    return {k: v.get("image", "") for k, v in (config.get("services") or {}).items()}


def built_refs(config: dict) -> set[tuple[str, str]]:
    """(name, tag) of the images the project builds itself: no registry to ask, rebuild-local's."""
    return {split_ref(v["image"])[:2] for v in (config.get("services") or {}).values() if v.get("build") and v.get("image")}


def find_lockfiles(root: Path) -> list[Path]:
    """Lockfiles next to their manifest, outside node_modules, target and .git (a copied lockfile in dist/ has no manifest)."""
    out = []
    for name, manifest in LOCKS.items():
        for p in root.rglob(name):
            if (p.parent / manifest).exists() and not ({"node_modules", "target", ".git"} & set(p.relative_to(root).parts)):
                out.append(p)
    return sorted(out)


def _lock_versions(kind: str, text: str) -> dict[str, tuple]:
    got: dict[str, set] = {}
    if kind == "package-lock.json":
        for k, v in (json.loads(text or "{}").get("packages") or {}).items():
            if k and isinstance(v, dict) and v.get("version"):
                got.setdefault(k.rsplit("node_modules/", 1)[-1], set()).add(v["version"])
    else:
        for p in tomllib.loads(text or "").get("package", []):
            got.setdefault(p["name"], set()).add(p.get("version", ""))
    return {k: tuple(sorted(v)) for k, v in got.items()}


def lock_diff(kind: str, old: str, new: str) -> list[str]:
    a, b = _lock_versions(kind, old), _lock_versions(kind, new)
    return [f"{n} {','.join(a.get(n, ('-',)))} -> {','.join(b.get(n, ('-',)))}" for n in sorted(set(a) | set(b)) if a.get(n) != b.get(n)]


def version_key(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v.split("+", 1)[0]))


def _max_version(vs: tuple) -> tuple:
    return max(version_key(v) for v in vs)


def lock_downgrades(kind: str, old: str, new: str) -> list[str]:
    """Packages whose newest locked version went down (a dropped package is no downgrade)."""
    a, b = _lock_versions(kind, old), _lock_versions(kind, new)
    return [f"{n} {','.join(a[n])} -> {','.join(b[n])}" for n in sorted(set(a) & set(b)) if _max_version(b[n]) < _max_version(a[n])]


def lock_upgrades(kind: str, old: str, new: str) -> list[tuple[str, str, str]]:
    """(name, old, new) for packages locked at one version that went up."""
    a, b = _lock_versions(kind, old), _lock_versions(kind, new)
    out = []
    for n in sorted(set(a) & set(b)):
        if len(a[n]) == 1 and _max_version(b[n]) > version_key(a[n][0]):
            out.append((n, a[n][0], max(b[n], key=version_key)))
    return out


def settle_lock(kind: str, old: str, new: str, rerun) -> tuple[str, str]:
    """(lockfile text, '') or ('', why). cargo's age gate re-resolves everything "as of N days ago" and downgrades newer locked crates:
    then only its upgrades are applied again one by one (rerun(precise)); a result that still downgrades, or another tool's, is refused."""
    down = lock_downgrades(kind, old, new)
    if not down:
        return new, ""
    if kind == "Cargo.lock":
        ups = lock_upgrades(kind, old, new)
        if not ups:
            return old, ""
        new, why = rerun(ups)
        if why:
            return "", why
        down = lock_downgrades(kind, old, new)
        if not down:
            return new, ""
    return "", "would downgrade " + "; ".join(down[:3]) + (" …" if len(down) > 3 else "")


SAFE_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")


def lock_dockerfile(kind: str, days: float, precise: list[tuple[str, str, str]] | None = None) -> str:
    """A throwaway build that updates the lockfile in the lockfile's directory (the build context) and exports it to /.
    precise (Cargo.lock): only these (name, old, new) steps, each with the age gate still on."""
    d = int(days)
    if kind == "Cargo.lock":
        base, copy = "rust:1-alpine", "COPY . ."
        gate = f'CARGO_REGISTRY_GLOBAL_MIN_PUBLISH_AGE="{d} days" CARGO_RESOLVER_INCOMPATIBLE_PUBLISH_AGE=deny'
        run = 'v=$(cargo --version | cut -d" " -f2); case "$v" in 1.[0-9].*|1.[0-9][0-9].*) echo "cargo $v is older than 1.100: no min-publish-age gate" >&2; exit 3;; esac; '
        if precise:
            if not all(SAFE_NAME.match(x) for step in precise for x in step):
                raise ValueError(f"unsafe package name or version in {precise}")
            run += f"export {gate}; " + "; ".join(f"cargo update -p '{n}@{o}' --precise '{v}' || true" for n, o, v in precise)
        else:
            run += f"{gate} cargo update"
    elif kind == "package-lock.json":
        base, copy = "node:26-alpine", "COPY package.json package-lock.json ./"
        run = ('v=$(npm --version); [ "$(printf "%s\\n" 11.10.0 "$v" | sort -t. -k1,1n -k2,2n -k3,3n | head -1)" = 11.10.0 ] '
               '|| { echo "npm $v is older than 11.10: no min-release-age gate" >&2; exit 3; }; '
               f"npm update --package-lock-only --ignore-scripts --min-release-age={d}")
    else:
        base, copy = "ghcr.io/astral-sh/uv:alpine", "COPY . ."
        run = f'uv lock --upgrade --exclude-newer "{d} days"'
    return (f"FROM {base} AS upd\nWORKDIR /src\n{copy}\nRUN {run} && mkdir /out && cp {kind} /out/\n"
            "FROM scratch\nCOPY --from=upd /out/ /\n")


# ---------------------------------------------------------------- policy, report

def tier_of(rows: list[dict], project: str, services: list[str]) -> str:
    """The auto-update.conf tier covering all these services; the stricter one when rows differ, '' when one is not covered."""
    tiers = []
    for s in services or [""]:
        row = next((r for r in rows if r["project"] == project and (not r["services"] or s in r["services"])), None)
        if row is None:
            return ""
        tiers.append(row["tier"])
    return next((t for t in tiers if t != "auto"), "auto")


def build_tier(rows: list[dict], project: str) -> str:
    """Own builds have no pull to tier (auto-update.conf lists them as notify): auto, except the edge (the wakers, Traefik, ...)."""
    if project.split("/", 1)[0].lower() in EDGE or any(r["project"] == project and r["tier"] in ("edge", "edge-auto") for r in rows):
        return "edge"
    return "auto"


def policy(project: str, tier: str, major: bool) -> str:
    """apply | prepare (reported with the edit) | major (reported)."""
    if project.split("/", 1)[0].lower() in EDGE or tier in ("edge", "edge-auto"):
        return "prepare"
    if major:
        return "major"
    return "apply" if tier == "auto" else "prepare"


def _esc(v) -> str:
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def render_prom(results: list[dict], now: float, host: str = HOST, auth: str = "") -> str:
    """version_bump_result (one per bump found, result = applied|would_apply|prepare|major|waiting|held_back|rolled_back|rollback_failed|dirty|deferred|error|...; where = the edit a prepared bump needs), version_bump_registry_auth{mode}, version_bump_last_run_timestamp_seconds. No HELP/TYPE lines (fastpi republishes beefy's file next to its own)."""
    lines = []
    for r in results:
        labels = {"host": host, "project": r["project"], "kind": r["kind"], "name": r["name"], "from": r["from"], "to": r.get("to") or "",
                  "age_days": "" if r.get("age") is None else r["age"], "result": r["result"], "where": r.get("where", "")}
        lines.append("version_bump_result{" + ",".join(f'{k}="{_esc(v)}"' for k, v in labels.items()) + "} 1")
    if auth:
        lines.append(f'version_bump_registry_auth{{host="{_esc(host)}",mode="{_esc(auth)}"}} 1')
    lines.append(f'version_bump_last_run_timestamp_seconds{{host="{_esc(host)}"}} {int(now)}')
    return "\n".join(lines) + "\n"


COMMIT_MAX_CHARS, COMMIT_MAX_WORDS = 100, 15  # the commit-msg hook's limits


def commit_message(project: str, changes: list[str]) -> str:
    name = project.split('/', 1)[0]
    n = len(changes)
    tries = [", ".join(changes[:2]) + (f" and {n - 2} more" if n > 2 else "")]
    if n > 1:
        tries.append(f"{changes[0]} and {n - 1} more")
    tries.append(f"{n} versions" if n > 1 else "1 version")
    for what in tries:
        msg = f"{name}: bump {what} (weekly bump)"
        if len(msg) <= COMMIT_MAX_CHARS and len(msg.split()) <= COMMIT_MAX_WORDS:
            return msg
    return msg


def rebuild_result(out: str) -> str:
    if "another run is active" in out:
        return "busy"
    m = re.findall(r"result: (\w+)", out)
    return m[-1] if m else "error"


UPDATE_RESULT = {0: "applied", 1: "rolled_back", 2: "error"}


def apply_compose(item: dict, repo: Path, update, commit, dirty, snapshot=None) -> str:
    """Edit the compose file (or .env + .env.example), update-project.sh pull; commit on success, files back on failure."""
    ref, d, f = item["ref"], item["dir"], item["file"]
    if ref["where"] == "env":
        env, example = d / ".env", d / ".env.example"
        edits = {env: set_env_var(env.read_text(), ref["var"], _token(item["to"], item["to_digest"]))}
        if example.exists() and parse_env(example.read_text()).get(ref["var"]) == _token(ref["tag"], ref["digest"]):
            edits[example] = set_env_var(example.read_text(), ref["var"], _token(item["to"], item["to_digest"]))
        tracked = [p for p in edits if p.name != ".env"]
    else:
        edits = {f: edit_compose(f.read_text(), ref, item["to"], item["to_digest"])}
        tracked = [f]
    if any(dirty(p) for p in tracked):
        return "dirty"
    old = {p: p.read_text() for p in edits}
    if snapshot:
        snapshot(d)
    for p, t in edits.items():
        p.write_text(t)
    rc, out = update(d, item["services"], item["row"])
    if rc != 0:
        for p, t in old.items():
            p.write_text(t)
        return UPDATE_RESULT.get(rc, "rollback_failed")
    if tracked and not commit(repo, tracked, commit_message(item["project"], [f"{ref['name']} {ref['tag']} -> {item['to']}"])):
        return "applied_uncommitted"
    return "applied"


def apply_build(project: str, edits: dict, changes: list[str], repo: Path, rebuild, commit, dirty) -> str:
    """Write the Dockerfile / lockfile edits, rebuild_local.py <project>; commit on success, files back otherwise."""
    if any(dirty(p) for p in edits):
        return "dirty"
    old = {p: p.read_text() for p in edits}
    for p, t in edits.items():
        p.write_text(t)
    res = rebuild(project)
    if res in ("updated", "unchanged"):
        return "applied" if commit(repo, list(edits), commit_message(project, changes)) else "applied_uncommitted"
    for p, t in old.items():
        p.write_text(t)
    return "deferred" if res in ("busy", "deferred") else res


# ---------------------------------------------------------------- I/O

def log(msg: str) -> None:
    print(time.strftime("%F %T"), msg, flush=True)


def sh(cmd: list[str], timeout: int = 600, **kw) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", f"timeout after {timeout}s")


_docker: list[str] = []


def docker(*args, timeout: int = 600, **kw) -> subprocess.CompletedProcess:
    if not _docker:
        _docker.extend(["docker"] if sh(["docker", "info"]).returncode == 0 else ["sudo", "-n", "docker"])
    return sh(_docker + list(args), timeout=timeout, **kw)


_tags: dict[str, list[str] | None] = {}


def list_tags(name: str) -> list[str] | None:
    """The repository's tags; None when the registry did not answer (rate limit, auth)."""
    if name not in _tags:
        time.sleep(PACE_S)
        r = sh(["skopeo", "list-tags", f"docker://{name}"], timeout=120)
        if r.returncode != 0 and "unauthorized" in r.stderr:
            r = sh(["skopeo", "list-tags", "--no-creds", f"docker://{name}"], timeout=120)
        if r.returncode != 0:
            log(f"  {name}: tags: {r.stderr.strip()[-160:]}")
            _tags[name] = None
        else:
            _tags[name] = json.loads(r.stdout).get("Tags") or []
    return _tags[name]


_info: dict[str, tuple] = {}


def image_info(ref: str) -> tuple:
    """(age in days, index digest) of a registry ref; (None, '') when unreadable."""
    if ref not in _info:
        time.sleep(PACE_S)
        r = docker("buildx", "imagetools", "inspect", ref, "--format", "{{json .}}", timeout=120)
        if r.returncode != 0:
            log(f"  {ref}: registry: {r.stderr.strip()[-160:]}")
            _info[ref] = (None, "")
        else:
            d = json.loads(r.stdout)
            _info[ref] = (created_age(d.get("image") or {}, ARCH, time.time()), (d.get("manifest") or {}).get("digest", ""))
    return _info[ref]


def git_dirty(p: Path) -> bool:
    return bool(sh(["git", "-C", str(p.parent), "status", "--porcelain", "--", p.name]).stdout.strip())


def git_commit(repo: Path, paths: list[Path], msg: str) -> bool:
    r = sh(["git", "-C", str(repo), "commit", "-q", "-m", msg, "--", *[str(p) for p in paths]])
    log(f"  commit: {'ok' if r.returncode == 0 else 'FAILED ' + r.stderr.strip()[-200:]}")
    return r.returncode == 0


def registry_login(secrets: Path, home: Path, run, docker_cmd: list[str]) -> str:
    """Docker Hub login from the token file for skopeo (its own auth file) and docker (pulls, imagetools): token | failed | stored (an earlier docker login) | anonymous."""
    env = parse_env(_read(secrets))
    user, token = env.get("DOCKERHUB_USER", ""), env.get("DOCKERHUB_TOKEN", "")
    if user and token:
        cmds = [["skopeo", "login", "--authfile", str(home / ".config/containers/auth.json"), "--username", user, "--password-stdin", "docker.io"],
                [*docker_cmd, "login", "--username", user, "--password-stdin"]]
        return "token" if all(run(c, token) == 0 for c in cmds) else "failed"
    try:
        auths = json.loads((home / ".docker/config.json").read_text()).get("auths") or {}
    except (OSError, ValueError):
        auths = {}
    return "stored" if any("docker.io" in k for k in auths) else "anonymous"


def login() -> str:
    """registry_login for this host; logs the mode, never the token."""
    def run(cmd, stdin):
        try:
            r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as e:
            log(f"  {cmd[0]} login: {type(e).__name__}")
            return 1
        if r.returncode:
            log(f"  {' '.join(cmd[:2])} login failed: {r.stderr.strip()[-160:]}")
        return r.returncode
    docker("version")  # picks docker or sudo -n docker
    mode = registry_login(REGISTRY_SECRETS, Path.home(), run, list(_docker))
    log(f"Docker Hub: {mode}" + (f" (no {REGISTRY_SECRETS}: anonymous pull limit)" if mode == "anonymous" else ""))
    return mode


def run_update(d: Path, services: list[str], row: dict) -> tuple[int, str]:
    env = dict(os.environ, SERVICES=" ".join(services), CHECK=row.get("check", ""))
    r = sh([str(SCRIPTS / "update-project.sh"), str(d), "pull", *row.get("backups", [])], env=env, timeout=2700)
    for line in r.stdout.splitlines():
        log("  | " + line)
    return (3 if r.returncode == 124 else r.returncode), r.stdout


def snapshot(d: Path) -> None:
    sh([str(SCRIPTS / "update-project.sh"), str(d), "snapshot"])


def run_rebuild(project: str) -> str:
    r = sh([sys.executable, str(SCRIPTS / "rebuild_local.py"), project], timeout=10800)
    for line in (r.stdout + r.stderr).splitlines():
        log("  | " + line)
    return rebuild_result(r.stdout)


def compose_config(d: Path) -> dict:
    r = docker("compose", "--project-directory", str(d), "config", "--format", "json", cwd=d)
    return json.loads(r.stdout) if r.returncode == 0 else {}


def lock_build_cmd(df: Path, ctx: Path, network: str) -> list[str]:
    """The throwaway lockfile build; the result comes back as a tar on stdout (no root-owned files when docker runs through sudo)."""
    net = ["--network", network] if network else []
    return ["buildx", "build", "--pull", "--no-cache", "-q", *net, "-f", str(df), "--output", "type=tar,dest=-", str(ctx)]


def build_error(err: str) -> str:
    """The tool's own "older than" line (not the echoed command), else the last line."""
    why = [re.sub(r"^#\d+ [\d.]+ ", "", ln) for ln in err.splitlines() if "older than" in ln and "$v" not in ln]
    return (why[-1] if why else (err.strip().splitlines() or ["build failed"])[-1])[-200:]


def file_from_tar(data: bytes, name: str):
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            f = t.extractfile(name)
            return f.read().decode() if f else None
    except (tarfile.TarError, KeyError):
        return None


def lock_update(lock: Path, precise: list[tuple[str, str, str]] | None = None) -> tuple[str, str]:
    """(new lockfile text, '') or ('', why): the update runs in a throwaway build, the repo is not touched."""
    with tempfile.TemporaryDirectory() as t:
        df = Path(t) / "bump.Dockerfile"
        df.write_text(lock_dockerfile(lock.name, LOCK_MIN_AGE, precise))
        Path(str(df) + ".dockerignore").write_text("target\nnode_modules\n.git\n")
        docker("version")  # picks docker or sudo -n docker
        try:
            r = subprocess.run(_docker + lock_build_cmd(df, lock.parent, BUILD_NETWORK), capture_output=True, timeout=1800)
        except subprocess.TimeoutExpired:
            return "", "lockfile build timed out"
    err = r.stderr.decode(errors="replace")
    if r.returncode != 0:
        return "", build_error(err)
    new = file_from_tar(r.stdout, lock.name)
    return (new, "") if new is not None else ("", "lockfile missing in the build output")


def past_deadline(hhmm: str, now: time.struct_time) -> bool:
    if not hhmm:
        return False
    h, m = (int(x) for x in hhmm.split(":"))
    return 0 <= (now.tm_hour * 60 + now.tm_min - h * 60 - m) % 1440 < 120


# ---------------------------------------------------------------- run

def compose_files(d: Path, env_text: str) -> list[Path]:
    """The files compose uses in this dir: COMPOSE_FILE from .env, else docker-compose.yaml / .yml."""
    cf = parse_env(env_text).get("COMPOSE_FILE", "")
    if cf:
        return [d / x for x in re.split(r"[:,]", cf) if x]
    return [f for f in (d / "docker-compose.yaml", d / "docker-compose.yml") if f.exists()][:1]


def find_projects() -> list[Path]:
    dirs = set()
    for pat in ("*/docker-compose.y*ml", "*/*/docker-compose.y*ml"):
        dirs |= {f.parent for f in DOCKER.glob(pat) if "_global" not in f.parts}
    return sorted(dirs)


def _read(p: Path) -> str:
    try:
        return p.read_text()
    except OSError:
        return ""


def check_ref(name: str, tag: str, digest: str, state: dict, key: str, now: float) -> dict:
    """-> {to, to_digest, age, kind, status}: status bump | major | waiting | current."""
    out = {"to": None, "to_digest": "", "age": None, "kind": "tag", "status": "current", "major": None}
    if parse_tag(tag):
        tags = list_tags(name)
        if tags is None:
            out["status"] = "error"
            return out
        c = choose(tag, tags, lambda t: image_info(f"{name}:{t}")[0], MIN_AGE, name=name)
        out["major"] = c["major"]
        if c["to"]:
            out.update(to=c["to"], age=c["age"], status="bump")
            if digest:
                out["to_digest"] = image_info(f"{name}:{c['to']}")[1]
                if not out["to_digest"]:
                    out["status"] = "error"
            return out
        if c["waiting"]:
            out.update(to=c["waiting"][0], age=c["waiting"][1], status="waiting")
        elif c["major"]:
            out.update(to=c["major"], status="major")
    if digest and out["status"] == "current":
        cur = image_info(f"{name}:{tag}")[1]
        if cur and cur != digest:
            wait = digest_wait(state, key, cur, now, MIN_AGE)
            out.update(kind="digest", to=tag, to_digest=cur, age=wait, status="bump" if wait >= MIN_AGE else "waiting")
    return out


def main(argv: list[str]) -> int:
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0
    dry = "--dry-run" in argv
    bad = [a for a in argv if a.startswith("-") and a != "--dry-run"]
    if bad:
        print(f"version_bump: unknown option {' '.join(bad)}\n" + "Usage: " + __doc__.split("Usage: ", 1)[1].split("\n", 1)[0], file=sys.stderr)
        return 2
    only = {a for a in argv if not a.startswith("-")}
    sys.path.insert(0, str(SCRIPTS))
    import auto_update
    import rebuild_local
    rows = auto_update.parse_conf((DOCKER / "_global" / "auto-update.conf").read_text())
    builds = rebuild_local.parse_conf((DOCKER / "_global" / "rebuild-local.conf").read_text())
    if not dry:
        STATE.mkdir(parents=True, exist_ok=True)
        lock = open(STATE / "lock", "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log("another run is active")
            return 0
        waited = 0
        while sh(["systemctl", "is-active", "--quiet", "rebuild-local.service"]).returncode == 0 and waited < 3600:
            log("rebuild-local runs: waiting") if waited == 0 else None
            time.sleep(60)
            waited += 60
    auth = login()
    state_path = STATE / "state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    held = state.setdefault("bad", [])
    now, results, worst = time.time(), [], 0

    def record(project, kind, name, frm, to, age, result, note="", where=""):
        results.append({"project": project, "kind": kind, "name": name, "from": frm, "to": to, "age": age, "result": result, "where": where})
        old = f"each package >= {LOCK_MIN_AGE:g} d (tool gate)" if kind == "lockfile" else f"{'?' if age is None else age} d old"
        log(f"  {kind} {name} {frm or '-'} -> {to or '-'} ({old}): {result}{' ' + note if note else ''}")

    def late() -> bool:
        return past_deadline(DEADLINE, time.localtime())

    # compose files; images some project builds itself (also when another project runs them) have no registry
    projects = [(d, str(d.relative_to(DOCKER))) for d in find_projects()]
    configs = {d: compose_config(d) for d, _ in projects}
    built = set().union(*(built_refs(c) for c in configs.values())) if configs else set()
    for d, project in projects:
        if only and project not in only:
            continue
        env_text = _read(d / ".env")
        svcs = service_images(configs.get(d, {}))
        for f in compose_files(d, env_text):
            refs = unique_refs(compose_refs(_read(f), env_text))
            if refs:
                log(f"== {project} ({f.name})")
            for ref in refs:
                if (ref["name"], ref["tag"]) in built:
                    continue
                if not any(split_ref(img)[:2] == (ref["name"], ref["tag"]) for img in svcs.values()):
                    continue  # not what compose runs here (an old file, another profile)
                key = f"{f.relative_to(REPO)}|{ref['name']}:{ref['tag']}"
                c = check_ref(ref["name"], ref["tag"], ref["digest"], state, key, now)
                frm = _token(ref["tag"], ref["digest"][:19] if ref["digest"] else "")
                to = _token(c["to"], c["to_digest"][:19]) if c["to"] else None
                if c["status"] == "current":
                    continue
                if c["status"] in ("waiting", "error"):
                    record(project, c["kind"], ref["name"], frm, to, c["age"], c["status"])
                    continue
                services = sorted(s for s, img in svcs.items() if split_ref(img)[:2] == (ref["name"], ref["tag"]))
                tier = tier_of(rows, project, services)
                act = policy(project, tier, c["status"] == "major")
                where = f"{ref['var']} in .env" if ref["where"] == "env" else f"{f.name} line {ref['line'] + 1}"
                note = f"[{tier or 'not in auto-update.conf'}; {', '.join(services) or '?'}; edit {where}]"
                if act != "apply":
                    place = f"{project}/.env {ref['var']}" if ref["where"] == "env" else f"{f.relative_to(DOCKER)} line {ref['line'] + 1}"
                    record(project, c["kind"], ref["name"], frm, to, c["age"], act, note, place)
                    continue
                bkey = f"{key}->{c['to']}@{c['to_digest']}"
                if bkey in held:
                    record(project, c["kind"], ref["name"], frm, to, c["age"], "held_back", note)
                    continue
                if dry or late() or not services:
                    record(project, c["kind"], ref["name"], frm, to, c["age"], "would_apply" if dry else ("deferred" if services else "error"), note)
                    continue
                row = next(r for r in rows if r["project"] == project and (not r["services"] or services[0] in r["services"]))
                item = {"project": project, "dir": d, "file": f, "ref": ref, "to": c["to"], "to_digest": c["to_digest"], "services": services, "row": row}
                res = apply_compose(item, REPO, run_update, git_commit, git_dirty, snapshot)
                if res in ("rolled_back", "rollback_failed"):
                    held.append(bkey)
                    worst = max(worst, 2 if res == "rollback_failed" else 1)
                record(project, c["kind"], ref["name"], frm, to, c["age"], res, note)

    # own builds: base tags and lockfiles
    for b in builds:
        project = b["project"]
        if only and project not in only:
            continue
        d = rebuild_local.project_dir(project)
        log(f"== {project} (own build)")
        r = docker("compose", "config", "--format", "json", cwd=d)
        config = json.loads(r.stdout) if r.returncode == 0 else {}
        services = b["services"] or [s for s, v in (config.get("services") or {}).items() if v.get("build")]
        files = [Path(x) if Path(x).is_absolute() else d / x for x in rebuild_local.dockerfiles(b, config, services)]
        edits, changes, reported = {}, [], []
        for df in files:
            text = _read(df)
            new = text
            for ref in dockerfile_refs(text):
                if not parse_tag(ref["tag"]):
                    continue  # a digest-only pin follows its tag in rebuild_local itself
                key = f"{df}|{ref['name']}:{ref['tag']}"
                c = check_ref(ref["name"], ref["tag"], "", state, key, now)
                if c["status"] == "current":
                    continue
                frm = ref["tag"]
                if c["status"] in ("waiting", "error"):
                    record(project, "base", ref["name"], frm, c["to"], c["age"], c["status"])
                    continue
                inside = df.resolve().is_relative_to(REPO)
                act = policy(project, build_tier(rows, project) if inside else "", c["status"] == "major")
                if act != "apply":
                    record(project, "base", ref["name"], frm, c["to"], c["age"], act, "" if inside else "[other repo]", _rel(df))
                    continue
                dig = image_info(f"{ref['name']}:{c['to']}")[1] if ref["digest"] else ""
                if ref["digest"] and not dig:
                    record(project, "base", ref["name"], frm, c["to"], c["age"], "error")
                    continue
                new = edit_dockerfile(new, ref, c["to"], dig)
                changes.append(f"{ref['name']} {frm} -> {c['to']}")
                reported.append(("base", ref["name"], frm, c["to"], c["age"]))
            if new != text:
                edits[df] = new
        contexts = sorted({df.parent for df in files})
        for ctx in contexts:
            if not ctx.resolve().is_relative_to(REPO):
                log(f"  {ctx}: other repo, lockfiles not bumped here")
                continue
            for lk in find_lockfiles(ctx):
                with open(BUILD_LOCK or os.devnull, "a") as bl:
                    fcntl.flock(bl, fcntl.LOCK_EX)
                    new, why = lock_update(lk)
                    if not why:
                        new, why = settle_lock(lk.name, _read(lk), new, lambda ups: lock_update(lk, ups))
                if why:
                    record(project, "lockfile", str(lk.relative_to(d) if lk.is_relative_to(d) else lk), "", None, None, "error", why)
                    continue
                diff = lock_diff(lk.name, _read(lk), new)
                if not diff:
                    continue
                label = str(lk.relative_to(d)) if lk.is_relative_to(d) else lk.name
                log(f"  {label}: {len(diff)} packages: {'; '.join(diff[:8])}{' …' if len(diff) > 8 else ''}")
                if policy(project, build_tier(rows, project), False) != "apply":
                    record(project, "lockfile", label, "", f"{len(diff)} packages", None, "prepare", "[edge]", _rel(lk))
                    continue
                edits[lk] = new
                changes.append(f"{lk.name}: {len(diff)} packages")
                reported.append(("lockfile", label, "", f"{len(diff)} packages", None))
        if not edits:
            continue
        bkey = f"{project}|" + "|".join(changes)
        if bkey in held:
            res = "held_back"
        elif dry:
            res = "would_apply"
        elif late():
            res = "deferred"
        else:
            res = apply_build(project, edits, changes, REPO, run_rebuild, git_commit, git_dirty)
            if res not in ("applied", "applied_uncommitted", "deferred", "dirty"):
                held.append(bkey)
                worst = max(worst, 2 if res == "rollback_failed" else 1)
        for kind, name, frm, to, age in reported:
            record(project, kind, name, frm, to, age, res)

    if dry:
        n = sum(r["result"] == "would_apply" for r in results)
        log(f"dry run: {n} would be applied, {len(results) - n} reported; nothing changed")
        return 0
    del held[:-200]
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True))
    os.replace(tmp, state_path)
    TEXTFILE.mkdir(parents=True, exist_ok=True)
    t = TEXTFILE / ".version_bump.prom.tmp"
    t.write_text(render_prom(results, time.time(), auth=auth))
    os.chmod(t, 0o644)
    os.replace(t, TEXTFILE / "version_bump.prom")
    if worst:
        alert = SCRIPTS / "oob-alert.sh"
        bad_items = [f"{r['project']} {r['name']} -> {r['to']}: {r['result']}" for r in results if r["result"] in ("rolled_back", "rollback_failed", "build_failed", "test_failed", "error")]
        if alert.exists():
            sh([str(alert), "↩️ <b>Version bump on " + HOST + "</b>\n\n" + "\n".join("• " + x for x in bad_items[:10])], timeout=60)
    return worst


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
