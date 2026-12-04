"""Transcode limits: the search over the number of copies, the speed of a copy, the busy check and the limits file (README.md in this folder)."""
import re
import shlex

PARTS = ["4k", "hdr", "subtitles", "audio"]
NEED = 1.2
BUSY_PROCS = [("chapters.py", re.compile(r"chapters\.py")), ("pgs", re.compile(r"pgs", re.I)), ("tesseract", re.compile(r"(^|/)tesseract\b")),
              ("mkvmerge", re.compile(r"(^|/)mkvmerge\b")), ("mkvextract", re.compile(r"(^|/)mkvextract\b")), ("ffmpeg", re.compile(r"^\S*ffmpeg\s"))]


# night jobs that load the GPU or CPU (their ffmpeg may run in a container, out of sight of the process check)
BUSY_UNITS = ["chapters.service", "pgs-subtitles.service", "upscale.service", "subtitle-translate.service"]


def busy_units(states):
    """The units of {unit: ActiveState} that run now; a running oneshot job is 'activating'."""
    return [u for u, st in states.items() if st in ("active", "activating", "reloading")]


class Search:
    """Steps up while every copy is fast enough; after the first slow step it narrows down between the last good and the slow count."""

    def __init__(self, steps):
        self.steps = list(steps)
        self.good = 0
        self.bad = None
        self.tried = set()
        self.ran = False

    def next(self):
        if self.bad is None:
            return next((n for n in self.steps if n > self.good and n not in self.tried), None)
        mid = (self.good + self.bad) // 2
        return mid if self.bad - self.good > 1 and mid not in self.tried else None

    def record(self, n, ok):
        self.ran = True
        self.tried.add(n)
        if ok:
            self.good = max(self.good, n)
        else:
            self.bad = n if self.bad is None else min(self.bad, n)

    def result(self):
        """(streams at once, capped) or None before any step."""
        if not self.ran:
            return None
        return self.good, self.bad is None and self.good == max(self.steps)


def out_time_us(line):
    m = re.match(r"out_time_us=(\d+)\s*$", line)
    return int(m.group(1)) if m else None


def speed_from(samples, warmup=30):
    """Output time per wall time between the first sample after the warm-up and the last one; samples are (wall seconds, out_time_us)."""
    if not samples:
        return None
    start = samples[0][0]
    late = [s for s in samples if s[0] - start >= warmup]
    if len(late) < 2 or late[-1][0] <= late[0][0]:
        return None
    return (late[-1][1] - late[0][1]) / 1e6 / (late[-1][0] - late[0][0])


def step_ok(speeds, n, need=NEED):
    return len(speeds) == n and all(s is not None and s >= need for s in speeds)


def busy_reason(sessions, procs, units):
    """Why beefy cannot be measured now, or None: a playing Jellyfin stream, a chapters/PGS job or any other ffmpeg, a busy night unit."""
    if any(s.get("NowPlayingItem") for s in sessions):
        return "a Jellyfin stream"
    for cmd in procs:
        for name, rx in BUSY_PROCS:
            if rx.search(cmd):
                return f"another job ({name})"
    if units:
        return f"{units[0]} running"
    return None


def bottleneck(gpu_pct, cpu_pct):
    if gpu_pct is not None and gpu_pct >= 85:
        return "GPU"
    if cpu_pct is not None and cpu_pct >= 85:
        return "CPU"
    return "none"


def _label(v):
    return re.sub(r"\s+", " ", str(v).replace('"', "'").replace("\\", "/")).strip()


def parse(text):
    """The parts of an existing limits file: {part: {n, capped, at, bottleneck}}."""
    out = {}
    for line in text.splitlines():
        m = re.match(r'beefy_transcode_limit_(streams|capped|measured_timestamp_seconds)\{part="([a-z0-9]+)"\} (\d+)$', line)
        if m and m.group(2) in PARTS:
            p = out.setdefault(m.group(2), {"n": 0, "capped": False, "at": 0, "bottleneck": "none"})
            key, v = {"streams": "n", "capped": "capped", "measured_timestamp_seconds": "at"}[m.group(1)], int(m.group(3))
            p[key] = bool(v) if key == "capped" else v
        m = re.match(r'beefy_transcode_limit_bottleneck_info\{part="([a-z0-9]+)",bottleneck="([^"]*)"\} 1$', line)
        if m and m.group(1) in PARTS:
            out.setdefault(m.group(1), {"n": 0, "capped": False, "at": 0, "bottleneck": "none"})["bottleneck"] = m.group(2)
    return {p: v for p, v in out.items() if v["at"]}


def merge(old, new):
    return {**old, **new}


def render(parts, run):
    lines = ["# beefy transcode limits: streams at once per part, Jellyfin's own ffmpeg command, every copy >= 1.2x realtime (Docker/Jellyfin/transcode-limits/README.md)"]
    for p in PARTS:
        if p not in parts:
            continue
        v = parts[p]
        lines += [f'beefy_transcode_limit_streams{{part="{p}"}} {int(v["n"])}', f'beefy_transcode_limit_capped{{part="{p}"}} {int(bool(v["capped"]))}',
                  f'beefy_transcode_limit_measured_timestamp_seconds{{part="{p}"}} {int(v["at"])}',
                  f'beefy_transcode_limit_bottleneck_info{{part="{p}",bottleneck="{_label(v["bottleneck"])}"}} 1']
    lines += [f'beefy_transcode_limit_run_timestamp_seconds {int(run["at"])}',
              f'beefy_transcode_limit_run_result{{result="{_label(run["result"])}",reason="{_label(run["reason"])}"}} 1',
              f'beefy_transcode_limit_run_info{{jellyfin="{_label(run["jellyfin"])}",driver="{_label(run["driver"])}"}} 1']
    return "\n".join(lines) + "\n"


def template(log_line, path):
    """Jellyfin's ffmpeg command from a transcode log as arguments: the input file as {input}, the HLS output replaced by null."""
    a = shlex.split(log_line)
    inp = f"file:{path}"
    if inp not in a:
        raise ValueError("the command reads another file")
    a = ["file:{input}" if x == inp else x for x in a[1:]]
    if "hls" not in a or a[a.index("hls") - 1] != "-f":
        raise ValueError("no HLS output in the command")
    return a[: a.index("hls") - 1] + ["-f", "null", "-"]


def args(tpl, path, max_seconds):
    """The command for one copy: progress on stdout, the input looped (a short file never ends a copy early), at most max_seconds of output."""
    i = tpl.index("file:{input}")
    a = tpl[: i - 1] + ["-stream_loop", "-1", "-i", f"file:{path}"] + tpl[i + 1:]
    return ["-nostats", "-progress", "pipe:1"] + a[:-3] + ["-t", str(max_seconds)] + a[-3:]
