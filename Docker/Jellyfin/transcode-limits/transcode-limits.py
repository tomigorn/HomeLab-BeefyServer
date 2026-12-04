#!/usr/bin/env python3
"""How many transcodes of each kind beefy takes at once (README.md in this folder). Runs as root (docker, Jellyfin's logs).
  transcode-limits.py measure [--parts 4k,hdr,subtitles,audio] [--seconds 180] [--wait-minutes 150] [--max-minutes 240]
      waits until nobody watches and no other job runs, then per part 1, 2, 3 … copies of Jellyfin's own ffmpeg command at once (throw-away containers
      of the Jellyfin image, output to null); stops a step at once when someone starts watching and repeats it when free again;
      writes /var/lib/transcode-limits/limits.prom (pulled by fastpi for the Activity page and the digest) and steps.json (every step)
  transcode-limits.py capture PART    starts one real test play of that part (canary-test), copies Jellyfin's ffmpeg command into commands.json
  transcode-limits.py show            the last result as a table; during a run: running + parts done so far; no result: no run yet"""
import datetime
import grp
import json
import os
import pathlib
import re
import subprocess
import sys
import threading
import time

import jfplay
import limits as L

HERE = pathlib.Path(__file__).resolve().parent
COMMANDS = HERE / "commands.json"
STATE = pathlib.Path(os.environ.get("TL_STATE_DIR", "/var/lib/transcode-limits"))
LOG_DIR = pathlib.Path("/srv/appdata/jellyfin/log")
RESOURCES = pathlib.Path("/run/beefy-activity/resources.json")
FFMPEG = "/usr/lib/jellyfin-ffmpeg/ffmpeg"
JELLYFIN_UID = "65108:65108"
STEPS = {"4k": list(range(1, 9)), "hdr": list(range(1, 9)), "subtitles": list(range(1, 13)), "audio": [1, 2, 4, 6, 8, 12, 16, 20, 24]}
POLL = 10
BUSY_POLL = 120


def log(msg):
    print(f"{datetime.datetime.now():%H:%M:%S} {msg}", flush=True)


def image():
    return subprocess.run(["docker", "inspect", "jellyfin", "--format", "{{.Config.Image}}"], capture_output=True, text=True, check=True).stdout.strip()


def render_gid():
    try:
        return grp.getgrnam("render").gr_gid
    except KeyError:
        return 0


def ours(cmd):
    return "-progress pipe:1" in cmd and cmd.rstrip().endswith("null -")


def procs():
    out = []
    for p in pathlib.Path("/proc").iterdir():
        if p.name.isdigit():
            try:
                cmd = (p / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
            except OSError:
                continue
            if cmd and not ours(cmd) and p.name != str(os.getpid()):
                out.append(cmd)
    return out


def active_units():
    states = {u: subprocess.run(["systemctl", "show", u, "-p", "ActiveState", "--value"], capture_output=True, text=True).stdout.strip() for u in L.BUSY_UNITS}
    return L.busy_units(states)


def busy(jf):
    try:
        sessions = jf.sessions()
    except OSError as e:
        return f"Jellyfin not answering ({e})"
    return L.busy_reason(sessions, procs(), active_units())


def wait_free(jf, until):
    """None once free, else the last reason when `until` (monotonic) passed."""
    while True:
        why = busy(jf)
        if not why:
            return None
        if time.monotonic() >= until:
            return why
        log(f"busy: {why}; next look in {BUSY_POLL // 60} min")
        time.sleep(BUSY_POLL)


def resources():
    try:
        r = json.loads(RESOURCES.read_text())
        return {"cpu_pct": r.get("cpu_pct"), "gpu_pct": r.get("gpu_pct"), "mem_used_gib": round((r.get("mem_used_bytes") or 0) / 2**30, 1), "at": r.get("updated")}
    except (OSError, ValueError):
        return {"cpu_pct": None, "gpu_pct": None, "mem_used_gib": None, "at": None}


class Copy:
    def __init__(self, name, cmd):
        self.name = name
        self.samples = []
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.t = threading.Thread(target=self._read, daemon=True)
        self.t.start()

    def _read(self):
        for line in self.proc.stdout:
            us = L.out_time_us(line)
            if us is not None:
                self.samples.append((time.monotonic(), us))

    def kill(self):
        subprocess.run(["docker", "kill", self.name], capture_output=True)
        try:
            self.proc.wait(30)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def run_step(jf, part, n, path, tpl, seconds, img):
    """(speeds, resources) or ('stopped', reason) when someone started watching or another job started."""
    media = str(pathlib.Path(jfplay.MEDIA_ROOT))
    copies = []
    try:
        for i in range(n):
            name = f"transcode-limits-{part}-{i + 1}"
            cmd = ["docker", "run", "--rm", "--name", name, "--network", "none", "--user", JELLYFIN_UID, "--group-add", str(render_gid()), "--device", "/dev/dri",
                   "--security-opt", "no-new-privileges", "--cap-drop", "ALL", "-v", f"{media}:/media:ro", "--entrypoint", FFMPEG, img, *L.args(tpl, path, seconds * 12)]
            copies.append(Copy(name, cmd))
        start = time.monotonic()
        res = None
        while time.monotonic() - start < seconds:
            time.sleep(POLL)
            why = busy(jf)
            if why:
                return "stopped", why
            # the idle watcher writes a one-minute average every 60 s: from 125 s on it covers a full minute of this step
            if time.monotonic() - start >= 125:
                res = resources()
        return [L.speed_from(c.samples) for c in copies], res or resources()
    finally:
        for c in copies:
            c.kill()


def driver(img):
    r = subprocess.run(["docker", "run", "--rm", "--network", "none", "--group-add", str(render_gid()), "--device", "/dev/dri", "--entrypoint", "/usr/lib/jellyfin-ffmpeg/vainfo",
                        img, "--display", "drm", "--device", "/dev/dri/renderD128"], capture_output=True, text=True)
    m = re.search(r"Driver version: (.*)", r.stdout + r.stderr)
    return m.group(1).strip() if m else "?"


def write(parts, run):
    STATE.mkdir(parents=True, exist_ok=True)
    f = STATE / "limits.prom"
    old = L.parse(f.read_text()) if f.exists() else {}
    tmp = f.with_suffix(".tmp")
    tmp.write_text(L.render(L.merge(old, parts), run))
    tmp.chmod(0o644)
    tmp.rename(f)


def measure(parts, seconds, wait_minutes, max_minutes):
    jf = jfplay.Jellyfin()
    commands = json.loads(COMMANDS.read_text())
    started = time.monotonic()
    deadline = started + max_minutes * 60
    img = image()
    run = {"at": int(time.time()), "result": "ok", "reason": "", "jellyfin": jf.version(), "driver": driver(img)}
    measured, steps = {}, []
    why = wait_free(jf, started + wait_minutes * 60)
    if why:
        log(f"not measured: still busy ({why})")
        write({}, dict(run, result="busy", reason=why))
        return 0
    abort = False
    for part in parts:
        c = commands.get(part)
        item = c and jf.item(c["item"])
        if not item:
            log(f"{part}: test file gone, run capture {part} again")
            run.update(result="partial", reason=f"{part}: test file gone")
            continue
        search, at_fail = L.Search(STEPS[part]), {}
        while not abort and (n := search.next()) is not None:
            if time.monotonic() + seconds > deadline:
                run.update(result="partial", reason="time limit")
                abort = True
                break
            why = wait_free(jf, deadline - seconds)
            if why:
                run.update(result="partial", reason=why)
                abort = True
                break
            log(f"{part}: {n} at once")
            out = run_step(jf, part, n, item["Path"], c["args"], seconds, img)
            if out[0] == "stopped":
                log(f"{part}: step {n} stopped ({out[1]}); waiting until free")
                steps.append({"part": part, "n": n, "stopped": out[1]})
                why = wait_free(jf, deadline - seconds)
                if why:
                    run.update(result="partial", reason=why)
                    abort = True
                continue
            speeds, res = out
            ok = L.step_ok(speeds, n)
            search.record(n, ok)
            at_fail = at_fail if ok else res
            steps.append({"part": part, "n": n, "ok": ok, "speeds": [None if x is None else round(x, 2) for x in speeds], **res})
            slowest = min((x for x in speeds if x is not None), default=0)
            log(f"{part}: {n} at once {'ok' if ok else 'too slow'} (slowest {slowest:.2f}x, CPU {res['cpu_pct']} %, GPU {res['gpu_pct']} %)")
        r = search.result()
        if r is not None and search.next() is None:
            measured[part] = {"n": r[0], "capped": r[1], "at": int(time.time()), "bottleneck": L.bottleneck(at_fail.get("gpu_pct"), at_fail.get("cpu_pct")) if at_fail else "none"}
            log(f"{part}: limit {r[0]}{'+' if r[1] else ''}")
            write({part: measured[part]}, dict(run, result="running", reason=f"{part} done"))
        elif run["result"] == "ok":
            run.update(result="partial", reason=f"{part}: not finished")
        if abort:
            break
    write(measured, run)
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / "steps.json").write_text(json.dumps({"run": run, "steps": steps, "measured": measured}, indent=1))
    log(f"done: {run['result']} {run['reason']}".strip())
    return 0


def capture(part):
    jf = jfplay.Jellyfin()
    kind = part
    uid = jf.set_canary_disabled(False)
    play = None
    try:
        item = jf.pick(kind)
        since = time.time()
        play = jfplay.Play(jf, kind, uid, item)
        play.start()
        line = None
        for _ in range(60):
            time.sleep(2)
            logs = [p for p in LOG_DIR.glob(f"FFmpeg.*-*_{item['Id']}_*.log") if p.stat().st_mtime >= since]
            for p in logs:
                line = next((x for x in p.read_text(errors="replace").splitlines() if x.startswith(FFMPEG + " ")), None)
            if line:
                break
        if not line:
            sys.exit(f"{part}: no transcode log appeared")
        reasons = next(((s.get("TranscodingInfo") or {}).get("TranscodeReasons") for s in jf.sessions() if s.get("DeviceId") == play.device), None)
    finally:
        if play:
            play.stop()
        jf.set_canary_disabled(True)
    commands = json.loads(COMMANDS.read_text()) if COMMANDS.exists() else {}
    commands[part] = {"item": item["Id"], "what": jfplay.KINDS[kind]["what"], "reasons": reasons, "captured": f"{datetime.date.today()}", "jellyfin": jf.version(),
                      "args": L.template(line, item["Path"])}
    COMMANDS.write_text(json.dumps(commands, indent=1) + "\n")
    owner = HERE.stat()
    os.chown(COMMANDS, owner.st_uid, owner.st_gid)
    print(f"{part}: captured (reasons {reasons})")


def run_active():
    return subprocess.run(["systemctl", "is-active", "--quiet", "transcode-limits.service"]).returncode == 0


def show():
    f = STATE / "steps.json"
    if not f.exists():
        if not run_active():
            print("no run yet")
            return
        print("running")
        prom = STATE / "limits.prom"
        for p, v in (L.parse(prom.read_text()) if prom.exists() else {}).items():
            print(f"{p}: limit {v['n']}{'+' if v['capped'] else ''}")
        return
    data = json.loads(f.read_text())
    run = data["run"]
    print(f"run {datetime.datetime.fromtimestamp(run['at']):%Y-%m-%d %H:%M} · {run['result']} {run['reason']} · Jellyfin {run['jellyfin']} · {run['driver']}")
    print("| part | at once | step | slowest copy | CPU % | GPU % | RAM GiB |")
    print("|---|---|---|---|---|---|---|")
    for s in data["steps"]:
        if "stopped" in s:
            print(f"| {s['part']} | | {s['n']} | stopped: {s['stopped']} | | | |")
            continue
        slow = min((x for x in s["speeds"] if x is not None), default=None)
        print(f"| {s['part']} | {'ok' if s['ok'] else 'too slow'} | {s['n']} | {slow}x | {s['cpu_pct']} | {s['gpu_pct']} | {s['mem_used_gib']} |")
    for p, v in data["measured"].items():
        print(f"{p}: limit {v['n']}{'+' if v['capped'] else ''} (bottleneck {v['bottleneck']})")


def opt(argv, name, default, cast):
    if name in argv:
        i = argv.index(name)
        return cast(argv[i + 1]), argv[:i] + argv[i + 2:]
    return default, argv


def main(argv):
    if not argv:
        sys.exit(__doc__)
    cmd, argv = argv[0], argv[1:]
    if cmd == "measure":
        parts, argv = opt(argv, "--parts", L.PARTS, lambda v: v.split(","))
        seconds, argv = opt(argv, "--seconds", 180, int)
        wait, argv = opt(argv, "--wait-minutes", 150, int)
        mx, argv = opt(argv, "--max-minutes", 240, int)
        if argv or not set(parts) <= set(L.PARTS) or not 60 <= seconds <= 600:
            sys.exit(__doc__)
        sys.exit(measure(parts, seconds, wait, mx))
    if cmd == "capture" and len(argv) == 1 and argv[0] in L.PARTS:
        return capture(argv[0])
    if cmd == "show":
        return show()
    sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
