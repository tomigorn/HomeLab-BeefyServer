#!/usr/bin/env python3
"""Tests for rebuild_local.py's pure functions. Run: python3 test_rebuild_local.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from rebuild_local import (  # noqa: E402
    failure_lines,
    DOCKER,
    alert_message,
    build_with_retry,
    bump_pins,
    commit_message,
    due,
    dockerfiles,
    fingerprint,
    from_refs,
    guard_reason,
    image_env,
    old_fingerprint,
    pinned_tags,
    predates,
    parse_conf,
    project_dir,
    project_name,
    parse_env,
    render_prom,
    rollback_tag,
    update_result,
)


def test_parse_conf_reads_entries_with_defaults():
    rows = parse_conf('[[image]]\nproject = "Tower-Waker"\nday = "Mon"\n\n'
                      '[[image]]\nproject = "/srv/Stonks"\nday = "sat"\nservices = ["stonks"]\n'
                      'build = "docker build -t stonks:latest /x"\ncontext = "/x"\nunittest = "python -m unittest"\ncheck = "curl -sf http://x/"\n')
    assert rows[0] == {"project": "Tower-Waker", "day": "Mon", "services": [], "build": "", "context": "",
                       "test": "", "unittest": "", "check": "", "backups": [], "guard": ""}
    assert rows[1]["day"] == "Sat" and rows[1]["services"] == ["stonks"] and rows[1]["context"] == "/x"


def test_parse_conf_refuses_bad_day_and_unknown_keys():
    for bad in ('[[image]]\nproject = "A"\nday = "Monday"\n', '[[image]]\nproject = "A"\nday = "Mon"\ntypo = 1\n',
                '[[image]]\nday = "Mon"\n'):
        try:
            parse_conf(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_guard_reason_empty_when_ok_else_last_output_line():
    assert guard_reason("", Path("/")) == ""
    assert guard_reason("true", Path("/")) == ""
    assert guard_reason("echo checking; echo 1 playing now; exit 1", Path("/")) == "1 playing now"
    assert guard_reason("exit 3", Path("/")) == "guard failed (rc=3)"


def test_due_by_weekday_or_named():
    row = {"project": "Tower-Waker", "day": "Mon"}
    assert due(row, "Mon", set())
    assert not due(row, "Tue", set())
    assert due(row, "Tue", {"Tower-Waker"})
    assert not due(row, "Mon", {"Other"})


def test_project_dir_and_name():
    assert project_dir("Tower-Waker") == DOCKER / "Tower-Waker"
    assert project_dir("/home/pi/x/WG-Chores") == Path("/home/pi/x/WG-Chores")
    assert project_name("LanguageTool/Raspi") == "LanguageTool"
    assert project_name("/home/pi/x/WG-Chores") == "WG-Chores"


DOCKERFILE = """# syntax comment
ARG X=1
FROM python:3.13-alpine@sha256:aaaa AS thumbs
RUN true
FROM --platform=linux/arm64 python:3.13-alpine@sha256:aaaa
from alpine:3.24
FROM thumbs
FROM scratch
"""


def test_from_refs_skips_stages_and_scratch():
    assert from_refs(DOCKERFILE) == ["python:3.13-alpine@sha256:aaaa", "alpine:3.24"]


def test_pinned_tags_skips_digest_only_refs():
    text = DOCKERFILE + "FROM ghcr.io/linuxserver/mods@sha256:cccc AS opencl\nFROM registry:5000/x/y:1.2@sha256:dddd\n"
    assert pinned_tags(text) == {"python:3.13-alpine", "registry:5000/x/y:1.2"}


def test_bump_pins_rewrites_only_moved_digests():
    out, bumped = bump_pins(DOCKERFILE, {"python:3.13-alpine": "sha256:bbbb"})
    assert bumped == ["python:3.13-alpine"]
    assert out.count("python:3.13-alpine@sha256:bbbb") == 2 and "sha256:aaaa" not in out
    assert "from alpine:3.24" in out
    same, none = bump_pins(DOCKERFILE, {"python:3.13-alpine": "sha256:aaaa"})
    assert same == DOCKERFILE and none == []
    empty, none = bump_pins(DOCKERFILE, {"python:3.13-alpine": ""})
    assert empty == DOCKERFILE and none == []


def test_fingerprint_is_stable_and_sensitive():
    env = ["PATH=/usr/bin", "PYTHON_VERSION=3.13.8"]
    a = fingerprint(env, "P:musl\nV:1.2\n", "100644 abc 0\tapp.py\n")
    assert a == fingerprint(list(reversed(env)), "P:musl\nV:1.2\n", "100644 abc 0\tapp.py\n")
    assert a != fingerprint(["PATH=/usr/bin", "PYTHON_VERSION=3.13.9"], "P:musl\nV:1.2\n", "100644 abc 0\tapp.py\n")
    assert a != fingerprint(env, "P:musl\nV:1.3\n", "100644 abc 0\tapp.py\n")
    assert a != fingerprint(env, "P:musl\nV:1.2\n", "100644 abd 0\tapp.py\n")
    assert fingerprint(env, "", "x") == ""


def test_image_env_names_every_service_and_a_default():
    assert image_env({"clamav": "sha256:1", "port_updater": "sha256:2"}, "clamav") == {
        "IMAGE": "sha256:1", "IMAGE_CLAMAV": "sha256:1", "IMAGE_PORT_UPDATER": "sha256:2"}


def test_update_result_maps_exit_codes():
    assert [update_result(c) for c in (0, 1, 2, 3, 9)] == ["updated", "rolled_back", "error", "rollback_failed", "rollback_failed"]


def test_commit_message_is_one_short_line():
    m = commit_message("Tower-Waker", ["python:3.13-alpine"])
    assert m == "Tower-Waker: bump python:3.13-alpine base digest (weekly rebuild)"
    assert "\n" not in m and len(m.split()) <= 15


def test_alert_message_is_telegram_html_and_escaped():
    m = alert_message("fastpi", "Tower-Waker", "test_failed", "unittest <3 failures>")
    assert m.startswith("🔴 <b>Rebuild: Tower-Waker on fastpi</b>\n\n• ")
    assert "&lt;3 failures&gt;" in m and "test_failed" in m
    assert alert_message("fastpi", "X", "rolled_back", "").startswith("↩️ ")


def test_render_prom_lists_every_project_with_its_last_result():
    state = {"Tower-Waker": {"result": "updated", "time": 100, "ok_time": 100},
             "Stonks": {"result": "test_failed", "reason": 'a "b"', "time": 200, "ok_time": 50}}
    text = render_prom(state, 300, "fastpi")
    assert 'rebuild_local_result{host="fastpi",project="Stonks",result="test_failed",reason="a \\"b\\""} 1' in text
    assert 'rebuild_local_result{host="fastpi",project="Tower-Waker",result="updated",reason=""} 1' in text
    assert 'rebuild_local_last_ok_timestamp_seconds{host="fastpi",project="Stonks"} 50' in text
    assert 'rebuild_local_last_run_timestamp_seconds{host="fastpi"} 300' in text
    assert "# HELP" not in text


def test_rollback_tag_matches_update_project():
    assert rollback_tag("clamav-local:latest", "antivirus", "2026-11-02") == "rollback.invalid/clamav-local:2026-11-02-antivirus"
    assert rollback_tag("registry:5000/x/y:1.2@sha256:dd", "p", "2026-11-02") == "rollback.invalid/registry-5000/x/y:2026-11-02-p"
    assert rollback_tag("lscr.io/linuxserver/jellyfin", "jellyfin", "2026-11-07") == "rollback.invalid/lscr.io/linuxserver/jellyfin:2026-11-07-jellyfin"


def test_parse_env_tolerates_missing_image_output():
    assert parse_env('["PATH=/usr/bin"]\n') == ["PATH=/usr/bin"]
    assert parse_env("\n") is None
    assert parse_env("") is None
    assert parse_env("null") is None



def test_old_fingerprint_is_remembered_so_a_context_change_shows_next_week():
    prints, calls = {}, []
    compute = lambda img: calls.append(img) or "fp-then"
    assert old_fingerprint(prints, "sha256:old", compute) == "fp-then"
    assert prints == {"sha256:old": "fp-then"}
    compute2 = lambda img: calls.append(img) or "fp-now"
    assert old_fingerprint(prints, "sha256:old", compute2) == "fp-then"
    assert calls == ["sha256:old"]
    assert old_fingerprint({}, "sha256:x", lambda img: "") == "" 


def test_build_is_retried_once_after_a_failure():
    from types import SimpleNamespace as R
    rcs, waits = [1, 0], []
    assert build_with_retry(lambda: R(returncode=rcs.pop(0)), waits.append).returncode == 0
    assert waits == [60]
    rcs, waits = [1, 1, 0], []
    assert build_with_retry(lambda: R(returncode=rcs.pop(0)), waits.append).returncode == 1
    assert rcs == [0]
    rcs, waits = [0], []
    assert build_with_retry(lambda: R(returncode=rcs.pop(0)), waits.append).returncode == 0 and waits == []


def test_predates_compares_image_build_time_with_the_last_context_commit():
    assert predates("2026-10-31T08:43:15.123456789Z", 1793578889)
    assert not predates("2026-11-02T04:52:37.1Z", 1793578889)
    assert not predates("", 1793578889)
    assert not predates("2026-10-31T08:43:15Z", 0)


def _run_cli(script, args, env_paths):
    """Runs the script with stub docker/ssh/git/sudo on PATH that only record a call. -> (rc, output, calls, created paths)."""
    import os
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        (tmp / "bin").mkdir()
        for tool in ("docker", "ssh", "git", "sudo", "curl", "trivy", "gitleaks"):
            stub = tmp / "bin" / tool
            stub.write_text(f"#!/bin/sh\necho {tool} \"$@\" >> {tmp}/calls\nexit 1\n")
            stub.chmod(0o755)
        env = dict(os.environ, PATH=f"{tmp}/bin:/usr/bin:/bin", **{k: str(tmp / k) for k in env_paths})
        r = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, env=env, timeout=60)
        calls = (tmp / "calls").read_text() if (tmp / "calls").exists() else ""
        made = [k for k in env_paths if (tmp / k).exists()]
        return r.returncode, r.stdout + r.stderr, calls, made


def test_help_and_unknown_options_print_usage_and_do_nothing():
    script = Path(__file__).parent / "rebuild_local.py"
    for args, want in ((["--help"], 0), (["-h"], 0), (["--bogus"], 2), (["--dry-run", "--bogus"], 2), (["No-Such-Project"], 2)):
        rc, out, calls, made = _run_cli(script, args, ["REBUILD_STATE", "REBUILD_TEXTFILE"])
        assert rc == want, (args, rc, out)
        assert "Usage: rebuild_local.py" in out, args
        assert calls == "" and made == [], (args, calls, made)


# Dockerfiles of the weekly rebuilds whose last stage is not scratch must pull the distro's own fixes: a base image lags the apk/apt repos by days, and --pull only moves to the base's newest tag.
NO_UPGRADE_NEEDED = {}


def _final_stage(text):
    """Lines of the last stage, followed through `FROM <earlier stage>` chains; -> (base of the chain, its lines)."""
    import re
    stages = {}
    cur = None
    order = []
    for line in text.splitlines():
        m = re.match(r"\s*FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?", line, re.I)
        if m:
            cur = {"base": m.group(1), "lines": []}
            order.append(cur)
            if m.group(2):
                stages[m.group(2).lower()] = cur
        elif cur is not None:
            cur["lines"].append(line)
    stage, lines = order[-1], []
    while True:
        lines = stage["lines"] + lines
        parent = stages.get(stage["base"].lower())
        if parent is None or parent is stage:
            return stage["base"], lines
        stage = parent


def test_rebuilt_images_with_an_os_in_the_last_stage_upgrade_its_packages():
    import re
    docker = Path(__file__).parent.parent.parent
    rows = [r["project"] for r in parse_conf((docker / "_global" / "rebuild-local.conf").read_text()) if not r["project"].startswith("/")]
    upgrade = re.compile(r"apk\s+(?:-\S+\s+)*upgrade|apt-get\s+(?:-\S+\s+)*(?:dist-)?upgrade")
    bad = []
    for project in rows:
        base_dir = docker / project
        for df in sorted(base_dir.rglob("Dockerfile*")):
            rel = df.relative_to(docker)
            if {"legacy", "tests", "node_modules"} & set(rel.parts) or df.name.endswith(".legacy") or df.name.endswith(".python"):
                continue
            base, lines = _final_stage(df.read_text())
            if base.lower() == "scratch" or str(rel) in NO_UPGRADE_NEEDED:
                continue
            if not upgrade.search("\n".join(lines)):
                bad.append(str(rel))
    assert not bad, f"last stage has an OS but no apk/apt upgrade: {bad}"


def test_docker_in_shell_commands_goes_through_the_same_sudo_wrapper():
    import rebuild_local as rl
    seen = []
    real = rl.subprocess.run
    rl.subprocess.run = lambda cmd, **kw: seen.append(cmd) or rl.subprocess.CompletedProcess(cmd, 0, "", "")
    saved = list(rl._docker)
    try:
        rl._docker[:] = ["sudo", "-n", "docker"]
        rl.sh(["docker", "ps"])
        rl.sh(["bash", "-c", "docker build -q ."])
        rl._docker[:] = ["docker"]
        rl.sh(["bash", "-c", "docker build -q ."])
    finally:
        rl.subprocess.run = real
        rl._docker[:] = saved
    assert seen[0] == ["sudo", "-n", "docker", "ps"]
    assert seen[1][:2] == ["bash", "-c"] and "docker() { sudo -n docker" in seen[1][2] and seen[1][2].endswith("docker build -q .")
    assert seen[2] == ["bash", "-c", "docker build -q ."]


def test_no_subprocess_call_uses_bare_docker():
    import re
    src = (Path(__file__).parent / "rebuild_local.py").read_text()
    bare = [m.group(0) for m in re.finditer(r"subprocess\.\w+\(\s*\[\s*[\"']docker[\"']", src)]
    assert len(bare) == 1, bare  # only the docker info probe inside sh()



def test_failure_lines_name_the_failed_tests_and_keep_the_tail():
    out = "\n".join(["ok 1", "ERROR: test_retry (x.Up.test_retry)", "FAIL: test_order (x.Q.test_order)"] + [f"noise {i}" for i in range(40)] + ["FAILED (errors=1, failures=1)"])
    lines = failure_lines(out)
    assert "ERROR: test_retry (x.Up.test_retry)" in lines and "FAIL: test_order (x.Q.test_order)" in lines and lines[-1] == "FAILED (errors=1, failures=1)"
    assert failure_lines("") == []

def test_git_url_build_context_has_no_local_dockerfile():
    cfg = {"services": {"a": {"build": {"context": "https://github.com/x/y.git#0123abc", "dockerfile": "Dockerfile"}},
                        "b": {"build": {"context": "app", "dockerfile": "Dockerfile"}}}}
    row = {"context": ""}
    assert dockerfiles(row, cfg, ["a"]) == []
    assert dockerfiles(row, cfg, ["a", "b"]) == [Path("app/Dockerfile")]


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:  # noqa: BLE001
                fails += 1
                print("FAIL", name, repr(e))
    sys.exit(1 if fails else 0)
