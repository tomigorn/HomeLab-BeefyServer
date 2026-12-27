#!/usr/bin/env python3
"""Tests for version_bump.py. Run: python3 test_version_bump.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import version_bump as vb  # noqa: E402

DAY = 86400.0


def test_parse_tag_reads_version_tags_only():
    assert vb.parse_tag("v3.8.0") == ("vN.N.N", (3, 8, 0))
    assert vb.parse_tag("1.31.7-alpine") == ("N.N.N-alpine", (1, 31, 7))
    assert vb.parse_tag("3.1.0.5799-ls170")[0] == "N.N.N.N-lsN"
    for t in ("latest", "stable", "alpine", "local", "current", "", "pr-reviewed"):
        assert vb.parse_tag(t) is None, t


def test_newer_keeps_the_shape_and_sorts():
    tags = ["v3.7.17", "v3.8.0", "v3.8.1", "v3.9.0-rc1", "v4.0.0", "3.8.2", "v3.8.1-alpine", "latest"]
    assert vb.newer("v3.8.0", tags) == ["v3.8.1", "v4.0.0"]
    assert vb.newer("1.31.7-alpine", ["1.31.8-alpine", "1.31.10-alpine", "1.31.9", "1.32.0-alpine3.24"]) == ["1.31.8-alpine", "1.31.10-alpine"]


def test_newer_skips_prereleases_with_the_same_shape():
    assert vb.newer("1.2.3", ["1.2.4", "1.3.0-rc.1", "1.3.0", "1.4.0-beta"]) == ["1.2.4", "1.3.0"]


def test_is_major():
    assert vb.is_major("v3.8.0", "v4.0.0")
    assert not vb.is_major("v3.8.0", "v3.9.1")
    assert vb.is_major("22-alpine", "24-alpine")


def test_python_minor_counts_as_major():
    assert vb.is_major("3.12-alpine", "3.15-alpine", "python")
    assert vb.is_major("3.13.1", "3.14.0", "docker.io/library/python")
    assert not vb.is_major("3.13.1-alpine", "3.13.4-alpine", "python")
    assert not vb.is_major("1.91-alpine", "1.100-alpine", "rust")
    c = vb.choose("3.13-alpine", ["3.13-alpine", "3.15-alpine"], lambda t: 30, 3, name="python")
    assert c["to"] is None and c["major"] == "3.15-alpine"


def test_choose_takes_the_newest_minor_old_enough_and_reports_the_major():
    ages = {"1.2.4": 10, "1.3.0": 1, "2.0.0": 30}
    c = vb.choose("1.2.3", ["1.2.3", "1.2.4", "1.3.0", "2.0.0"], ages.get, 3)
    assert c["to"] == "1.2.4" and c["age"] == 10
    assert c["waiting"] == ("1.3.0", 1)
    assert c["major"] == "2.0.0"


def test_choose_unknown_age_waits():
    c = vb.choose("1.2.3", ["1.2.4"], lambda t: None, 3)
    assert c["to"] is None and c["waiting"] == ("1.2.4", None)


def test_choose_probes_at_most_three_candidates():
    asked = []
    vb.choose("1.0.0", [f"1.0.{i}" for i in range(1, 10)], lambda t: asked.append(t) or 0, 3)
    assert len(asked) == 3 and asked[0] == "1.0.9"


def test_choose_nothing_newer():
    c = vb.choose("1.2.3", ["1.2.3", "1.2.2"], lambda t: 99, 3)
    assert c == {"to": None, "age": None, "waiting": None, "major": None}


def test_unreadable_tag_list_is_an_error_not_current():
    old = vb.list_tags
    vb.list_tags = lambda name: None
    try:
        assert vb.check_ref("alpine", "3.24", "", {}, "k", 0)["status"] == "error"
    finally:
        vb.list_tags = old


def test_compose_files_follow_compose_file_in_env():
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        for n in ("docker-compose.yaml", "docker-compose.v5.yaml"):
            (d / n).write_text("")
        assert vb.compose_files(d, "") == [d / "docker-compose.yaml"]
        assert vb.compose_files(d, "COMPOSE_FILE=docker-compose.v5.yaml\n") == [d / "docker-compose.v5.yaml"]
        assert vb.compose_files(d, "COMPOSE_FILE=docker-compose.yaml:docker-compose.v5.yaml\n") == [d / "docker-compose.yaml", d / "docker-compose.v5.yaml"]


def test_split_ref():
    assert vb.split_ref("ghcr.io/a/b:1.2@sha256:ab") == ("ghcr.io/a/b", "1.2", "sha256:ab")
    assert vb.split_ref("localhost:5000/x:1.0") == ("localhost:5000/x", "1.0", "")
    assert vb.split_ref("caddy") == ("caddy", "latest", "")


COMPOSE = """services:
  # TRAEFIK
  traefik:
    image: "traefik:v3.8.0"
  db:
    image: postgres:18.7-alpine@sha256:aa11
  cup:
    image: ghcr.io/sergi0g/cup:${CUP_IMAGE_TAG:-v3.6.0}
  ak:
    image: ${AUTHENTIK_IMAGE:-ghcr.io/goauthentik/server}:${AUTHENTIK_TAG:?set it}
  floppy:
    image: ghcr.io/dannyvfilms/floppy:${FLOPPY_TAG}
  app:
    image: app:local
    build: .
"""


def test_compose_refs_find_literals_defaults_and_env():
    env = "AUTHENTIK_TAG=2026.10.1\nFLOPPY_TAG=26.11.19\nCUP_IMAGE_TAG=\n"
    refs = vb.compose_refs(COMPOSE, env)
    by = {r["name"]: r for r in refs}
    assert by["traefik"]["tag"] == "v3.8.0" and by["traefik"]["where"] == "compose"
    assert by["postgres"]["digest"] == "sha256:aa11"
    assert by["ghcr.io/sergi0g/cup"]["where"] == "compose" and by["ghcr.io/sergi0g/cup"]["tag"] == "v3.6.0"
    assert by["ghcr.io/goauthentik/server"] == dict(by["ghcr.io/goauthentik/server"], where="env", var="AUTHENTIK_TAG", tag="2026.10.1")
    assert by["ghcr.io/dannyvfilms/floppy"]["var"] == "FLOPPY_TAG"
    assert "app" not in by


def test_built_refs_are_the_images_of_build_services():
    cfg = {"services": {"lt": {"image": "languagetool-local:6.8", "build": {"context": "."}}, "db": {"image": "postgres:18.7-alpine"}}}
    assert vb.built_refs(cfg) == {("languagetool-local", "6.8")}
    assert vb.service_images(cfg) == {"lt": "languagetool-local:6.8", "db": "postgres:18.7-alpine"}


def test_compose_ref_without_value_is_skipped():
    assert vb.compose_refs("services:\n  a:\n    image: x/y:${T}\n", "") == []


def test_unique_refs_merges_the_lines_of_one_ref():
    text = "services:\n  a:\n    image: x/y:1.0\n  b:\n    image: x/y:1.0\n  c:\n    image: ${I:-x/z}:${T}\n  d:\n    image: ${I:-x/z}:${T}\n"
    refs = vb.unique_refs(vb.compose_refs(text, "T=2.0\n"))
    assert len(refs) == 2
    y = next(r for r in refs if r["name"] == "x/y")
    assert y["lines"] == [2, 4]
    out = vb.edit_compose(text, y, "1.1", "")
    assert out.count("x/y:1.1") == 2


def test_replace_ref_in_compose_keeps_quotes_and_only_that_line():
    out = vb.edit_compose(COMPOSE, {"raw": '"traefik:v3.8.0"', "where": "compose", "name": "traefik", "tag": "v3.8.0", "digest": ""}, "v3.8.1", "")
    assert 'image: "traefik:v3.8.1"' in out and out.count("v3.8.1") == 1
    ref = next(r for r in vb.compose_refs(COMPOSE, "") if r["name"] == "postgres")
    out = vb.edit_compose(COMPOSE, ref, "18.8-alpine", "sha256:bb22")
    assert "image: postgres:18.8-alpine@sha256:bb22" in out
    ref = next(r for r in vb.compose_refs(COMPOSE, "") if r["name"] == "ghcr.io/sergi0g/cup")
    assert "${CUP_IMAGE_TAG:-v3.7.0}" in vb.edit_compose(COMPOSE, ref, "v3.7.0", "")


def test_set_env_var_changes_only_that_line():
    text = "# c\nA=1\nFLOPPY_TAG=26.11.19\nB=FLOPPY_TAG=26.11.19\n"
    assert vb.set_env_var(text, "FLOPPY_TAG", "26.12.1") == "# c\nA=1\nFLOPPY_TAG=26.12.1\nB=FLOPPY_TAG=26.11.19\n"
    assert vb.set_env_var("X=1\n", "FLOPPY_TAG", "2") == "X=1\n"


def test_dockerfile_refs_version_tags_only():
    df = ("FROM rust:1.91-alpine@sha256:45c1 AS build\nFROM build AS test\nFROM scratch\n"
          "FROM --platform=$BUILDPLATFORM node:22-alpine AS ui\nFROM caddy:alpine\nFROM rust:1-alpine\n")
    refs = vb.dockerfile_refs(df)
    assert [(r["name"], r["tag"], r["digest"]) for r in refs] == [("rust", "1.91-alpine", "sha256:45c1"), ("node", "22-alpine", ""), ("rust", "1-alpine", "")]


def test_edit_dockerfile():
    df = "FROM rust:1.91-alpine@sha256:45c1 AS build\nRUN x\n"
    ref = vb.dockerfile_refs(df)[0]
    assert vb.edit_dockerfile(df, ref, "1.92-alpine", "sha256:99ff") == "FROM rust:1.92-alpine@sha256:99ff AS build\nRUN x\n"


def test_policy_auto_tier_applies_everything_else_prepares():
    assert vb.policy("Feishin", "auto", False) == "apply"
    assert vb.policy("Feishin", "auto", True) == "major"
    assert vb.policy("grafana", "notify", False) == "prepare"
    assert vb.policy("adguard", "edge-auto", False) == "prepare"
    assert vb.policy("Traefik", "auto", False) == "prepare"
    assert vb.policy("cloudflared", "", False) == "prepare"
    assert vb.policy("Something", "", False) == "prepare"


def test_build_tier_is_auto_except_for_the_edge():
    rows = [{"tier": "edge", "project": "Beefy-Waker", "services": []}, {"tier": "notify", "project": "Activity", "services": []}]
    assert vb.build_tier(rows, "Beefy-Waker") == "edge"
    assert vb.build_tier(rows, "Activity") == "auto"
    assert vb.build_tier(rows, "Traefik") == "edge"
    assert vb.policy("Beefy-Waker", vb.build_tier(rows, "Beefy-Waker"), False) == "prepare"


def test_tier_of_matches_service_rows():
    rows = [{"tier": "auto", "project": "grafana", "services": ["node-exporter"]},
            {"tier": "notify", "project": "grafana", "services": ["prometheus", "grafana"]},
            {"tier": "auto", "project": "Feishin", "services": []}]
    assert vb.tier_of(rows, "grafana", ["node-exporter"]) == "auto"
    assert vb.tier_of(rows, "grafana", ["grafana"]) == "notify"
    assert vb.tier_of(rows, "grafana", ["node-exporter", "grafana"]) == "notify"
    assert vb.tier_of(rows, "Feishin", ["feishin"]) == "auto"
    assert vb.tier_of(rows, "Other", ["x"]) == ""


def test_lock_versions_and_diff():
    cargo = '[[package]]\nname = "serde"\nversion = "1.0.200"\n\n[[package]]\nname = "tokio"\nversion = "1.40.0"\n'
    cargo2 = cargo.replace("1.0.200", "1.0.210")
    assert vb.lock_diff("Cargo.lock", cargo, cargo2) == ["serde 1.0.200 -> 1.0.210"]
    npm = '{"packages": {"": {}, "node_modules/a": {"version": "1.0.0"}, "node_modules/b/node_modules/c": {"version": "2.0.0"}}}'
    npm2 = npm.replace("1.0.0", "1.1.0")
    assert vb.lock_diff("package-lock.json", npm, npm2) == ["a 1.0.0 -> 1.1.0"]
    uv = '[[package]]\nname = "httpx"\nversion = "0.27.0"\nsource = { registry = "x" }\n'
    assert vb.lock_diff("uv.lock", uv, uv.replace("0.27.0", "0.28.1")) == ["httpx 0.27.0 -> 0.28.1"]


def test_lock_dockerfile_uses_the_native_release_age_gates():
    c = vb.lock_dockerfile("Cargo.lock", 3)
    assert 'CARGO_REGISTRY_GLOBAL_MIN_PUBLISH_AGE="3 days"' in c and "CARGO_RESOLVER_INCOMPATIBLE_PUBLISH_AGE=deny" in c and "cargo update" in c
    assert "1.100" in c
    n = vb.lock_dockerfile("package-lock.json", 3)
    assert "npm update --package-lock-only --ignore-scripts --min-release-age=3" in n and "11.10" in n
    u = vb.lock_dockerfile("uv.lock", 3)
    assert 'uv lock --upgrade --exclude-newer "3 days"' in u


def _cargo_lock(**pkgs):
    return "version = 4\n" + "".join(f'\n[[package]]\nname = "{n.replace("_", "-")}"\nversion = "{v}"\n' for n, vs in pkgs.items() for v in vs.split(","))


def test_lock_downgrades_and_upgrades():
    old = _cargo_lock(tokio="1.54.1", cc="1.11.3", mio="1.2.5", socket2="0.4.10,0.6.5", gone="1.0.0")
    new = _cargo_lock(tokio="1.28.2", cc="1.12.0", mio="1.2.5", socket2="0.6.6", winapi="0.3.9")
    assert vb.lock_downgrades("Cargo.lock", old, new) == ["tokio 1.54.1 -> 1.28.2"]
    assert vb.lock_upgrades("Cargo.lock", old, new) == [("cc", "1.11.3", "1.12.0")]
    assert vb.lock_downgrades("Cargo.lock", old, old) == []
    assert vb.version_key("1.10.0") > vb.version_key("1.9.9") and vb.version_key("0.2.19") > vb.version_key("0.2.6")


def test_lock_dockerfile_precise_keeps_the_gate_and_only_named_steps():
    c = vb.lock_dockerfile("Cargo.lock", 7, [("cc", "1.11.3", "1.12.0"), ("pin-project-lite", "0.2.18", "0.2.19")])
    assert 'CARGO_REGISTRY_GLOBAL_MIN_PUBLISH_AGE="7 days"' in c and "CARGO_RESOLVER_INCOMPATIBLE_PUBLISH_AGE=deny" in c
    assert "cargo update -p 'cc@1.11.3' --precise '1.12.0'" in c and "cargo update -p 'pin-project-lite@0.2.18' --precise '0.2.19'" in c
    assert "cargo update &&" not in c and "cargo update\n" not in c
    try:
        vb.lock_dockerfile("Cargo.lock", 7, [("x';rm -rf /;'", "1", "2")])
        raise AssertionError("unsafe name accepted")
    except ValueError:
        pass


def test_settle_lock_takes_only_the_gated_upgrades():
    old = _cargo_lock(tokio="1.54.1", cc="1.11.3")
    gated = _cargo_lock(tokio="1.28.2", cc="1.12.0")
    calls = []

    def rerun(precise):
        calls.append(precise)
        return _cargo_lock(tokio="1.54.1", cc="1.12.0"), ""
    assert vb.settle_lock("Cargo.lock", old, gated, rerun) == (_cargo_lock(tokio="1.54.1", cc="1.12.0"), "")
    assert calls == [[("cc", "1.11.3", "1.12.0")]]
    # no downgrade: the gated result as it is, no second build
    calls.clear()
    assert vb.settle_lock("Cargo.lock", old, _cargo_lock(tokio="1.54.2", cc="1.11.3"), rerun)[1] == "" and not calls
    # only downgrades: nothing to take
    assert vb.settle_lock("Cargo.lock", old, _cargo_lock(tokio="1.28.2", cc="1.11.3"), rerun) == (old, "")
    # other tools have no precise step: refused
    pl = lambda **v: '{"packages": {' + ",".join(f'"node_modules/{k}": {{"version": "{x}"}}' for k, x in v.items()) + "}}"
    new, why = vb.settle_lock("package-lock.json", pl(a="2.0.0", b="1.0.0"), pl(a="1.9.0", b="1.1.0"), rerun)
    assert new == "" and "would downgrade a 2.0.0 -> 1.9.0" in why
    # the precise run still downgrades: refused
    new, why = vb.settle_lock("Cargo.lock", old, gated, lambda precise: (gated, ""))
    assert new == "" and "would downgrade tokio 1.54.1 -> 1.28.2" in why


def test_build_error_names_the_tool_message_not_the_command():
    err = ('#7 [upd 4/4] RUN v=$(cargo --version); echo "cargo $v is older than 1.100: no min-publish-age gate" >&2\n'
           '#7 0.392 cargo 1.99.1 is older than 1.100: no min-publish-age gate\n'
           'ERROR: failed to solve: process "/bin/sh -c v=... echo \\"cargo $v is older than 1.100\\"" did not complete successfully: exit code: 3\n')
    assert vb.build_error(err) == "cargo 1.99.1 is older than 1.100: no min-publish-age gate"
    assert vb.build_error("x\nERROR: failed to solve: something broke\n") == "ERROR: failed to solve: something broke"
    assert vb.build_error("") == "build failed"


def test_lock_build_cmd_network():
    c = vb.lock_build_cmd(Path("/t/d"), Path("/src"), "")
    assert c == ["buildx", "build", "--pull", "--no-cache", "-q", "-f", "/t/d", "--output", "type=tar,dest=-", "/src"]
    assert "--network" not in c
    c = vb.lock_build_cmd(Path("/t/d"), Path("/src"), "host")
    assert c[c.index("--network") + 1] == "host"


def test_file_from_tar():
    import io
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        data = b"lock"
        info = tarfile.TarInfo("Cargo.lock")
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    assert vb.file_from_tar(buf.getvalue(), "Cargo.lock") == "lock"
    assert vb.file_from_tar(b"", "Cargo.lock") is None


def test_find_lockfiles_skips_vendor_dirs():
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        for p in ("rust/Cargo.lock", "rust/Cargo.toml", "rust/target/x/Cargo.lock", "ui/package-lock.json", "ui/package.json", "ui/node_modules/z/package-lock.json",
                  "py/uv.lock", "py/pyproject.toml", "rust/dist/Cargo.lock"):
            (root / p).parent.mkdir(parents=True, exist_ok=True)
            (root / p).write_text("")
        assert sorted(str(p.relative_to(root)) for p in vb.find_lockfiles(root)) == ["py/uv.lock", "rust/Cargo.lock", "ui/package-lock.json"]


def test_created_age_days_picks_this_arch_and_ignores_epoch():
    now = 100 * DAY
    img = {"linux/arm64": {"created": "1970-01-01T00:00:01Z"}, "linux/amd64": {"created": "1970-01-05T00:00:00Z"}}
    assert vb.created_age(img, "amd64", now) == 96
    assert vb.created_age(img, "arm64", now) is None
    assert vb.created_age({"created": "1970-01-10T12:00:00.123456789Z"}, "arm64", now) == 90


def test_digest_wait_uses_first_seen():
    st = {}
    assert vb.digest_wait(st, "k", "sha256:new", 10 * DAY, 3) == 0
    assert vb.digest_wait(st, "k", "sha256:new", 14 * DAY, 3) == 4
    assert vb.digest_wait(st, "k", "sha256:newer", 14 * DAY, 3) == 0


def test_render_prom_has_one_line_per_result_and_no_help():
    out = vb.render_prom([{"project": "Feishin", "kind": "tag", "file": "Docker/Feishin/docker-compose.yaml", "name": "ghcr.io/jeffvli/feishin",
                           "from": "1.17.0", "to": "1.18.0", "age": 5, "result": "applied"}], 1000, "fastpi")
    assert "# HELP" not in out
    assert 'version_bump_result{host="fastpi",project="Feishin",kind="tag",name="ghcr.io/jeffvli/feishin",from="1.17.0",to="1.18.0",age_days="5",result="applied",where=""} 1' in out
    assert 'version_bump_last_run_timestamp_seconds{host="fastpi"} 1000' in out


def test_render_prom_has_no_type_lines_and_names_the_edit():
    # beefy-idle-pull copies beefy's file next to fastpi's: shared families carry no HELP/TYPE
    out = vb.render_prom([{"project": "Traefik", "kind": "tag", "name": "traefik", "from": "v3.6.1", "to": "v4.0.0", "age": 9,
                           "result": "major", "where": "docker-compose.yaml line 12"}], 1000, "fastpi", auth="anonymous")
    assert "# TYPE" not in out and "# HELP" not in out
    assert 'where="docker-compose.yaml line 12"' in out
    assert 'version_bump_registry_auth{host="fastpi",mode="anonymous"} 1' in out


def test_lockfiles_wait_longer_than_images_by_default():
    import os
    import subprocess
    env = {k: v for k, v in os.environ.items() if not k.startswith("BUMP_")}
    code = "import version_bump as v; print(v.MIN_AGE, v.LOCK_MIN_AGE)"
    here = str(Path(__file__).parent)
    out = subprocess.run([sys.executable, "-c", code], cwd=here, env=env, capture_output=True, text=True).stdout.split()
    assert out == ["3.0", "7.0"], out
    env["BUMP_LOCK_MIN_AGE_DAYS"] = "10"
    out = subprocess.run([sys.executable, "-c", code], cwd=here, env=env, capture_output=True, text=True).stdout.split()
    assert out == ["3.0", "10.0"], out


class Runs:
    def __init__(self, rc=0):
        self.rc, self.calls = rc, []

    def __call__(self, cmd, stdin):
        self.calls.append((cmd, stdin))
        return self.rc


def test_registry_login_with_a_token_file_logs_in_skopeo_and_docker_via_stdin():
    with tempfile.TemporaryDirectory() as t:
        home, sec = Path(t) / "home", Path(t) / "dockerhub.env"
        sec.write_text("DOCKERHUB_USER=someone\nDOCKERHUB_TOKEN=TKN-1\n")
        run = Runs(0)
        assert vb.registry_login(sec, home, run, ["sudo", "-n", "docker"]) == "token"
        cmds = [c for c, _ in run.calls]
        assert cmds[0][:2] == ["skopeo", "login"] and "--authfile" in cmds[0] and str(home / ".config/containers/auth.json") in cmds[0]
        assert cmds[1][:4] == ["sudo", "-n", "docker", "login"]
        for cmd, stdin in run.calls:
            assert "--password-stdin" in cmd and "someone" in cmd
            assert not any("TKN-1" in x for x in cmd) and stdin == "TKN-1"


def test_registry_login_failure_and_fallbacks():
    with tempfile.TemporaryDirectory() as t:
        home, sec = Path(t) / "home", Path(t) / "dockerhub.env"
        sec.write_text("DOCKERHUB_USER=someone\nDOCKERHUB_TOKEN=x\n")
        assert vb.registry_login(sec, home, Runs(1), ["docker"]) == "failed"
        sec.write_text("DOCKERHUB_USER=\nDOCKERHUB_TOKEN=\n")
        run = Runs(0)
        assert vb.registry_login(sec, home, run, ["docker"]) == "anonymous" and not run.calls
        sec.unlink()
        assert vb.registry_login(sec, home, run, ["docker"]) == "anonymous" and not run.calls
        (home / ".docker").mkdir(parents=True)
        (home / ".docker/config.json").write_text('{"auths": {"https://index.docker.io/v1/": {"auth": "eA=="}}}')
        assert vb.registry_login(sec, home, run, ["docker"]) == "stored" and not run.calls


def test_where_paths_are_relative_to_docker_or_the_repo():
    assert vb._rel(vb.DOCKER / "Activity" / "Dockerfile") == "Activity/Dockerfile"
    assert vb._rel(vb.REPO / "Server" / "x" / "Cargo.lock") == "Server/x/Cargo.lock"
    assert vb._rel(Path("/elsewhere/Dockerfile")) == "/elsewhere/Dockerfile"


def test_commit_message():
    assert vb.commit_message("LanguageTool/Raspi", ["erikvl87/languagetool 6.8 -> 6.9"]) == "LanguageTool: bump erikvl87/languagetool 6.8 -> 6.9 (weekly bump)"
    msg = vb.commit_message("Activity", ["Cargo.lock: 12 packages"])
    assert msg == "Activity: bump Cargo.lock: 12 packages (weekly bump)"


def test_commit_message_fits_the_commit_msg_hook():
    # beefy 2026-12-27: base + lockfile made a 150-char message, the hook refused it and the bump stayed uncommitted
    changes = ["base lscr.io/linuxserver/jellyfin 12.4ubu2604-ls64 -> 12.4ubu2604-ls65", "home-placeholders/package-lock.json: 1 packages"]
    msg = vb.commit_message("Jellyfin", changes)
    assert len(msg) <= 100 and len(msg.split()) <= 15, msg
    assert msg.startswith("Jellyfin: bump ") and msg.endswith(" (weekly bump)")
    long_one = vb.commit_message("Jellyfin", ["base lscr.io/linuxserver/some-very-long-image-name-for-testing 12.4ubu2604-ls64 -> 12.4ubu2604-ls65"])
    assert len(long_one) <= 100, long_one


def test_rebuild_result_parses_rebuild_local_output():
    assert vb.rebuild_result("x\n2026-12-06 01:00:00   result: updated\n") == "updated"
    assert vb.rebuild_result("2026 another run is active\n") == "busy"
    assert vb.rebuild_result("") == "error"


# ---------------------------------------------------------------- apply flow with fakes

class Fake:
    def __init__(self, rc=0):
        self.rc, self.calls, self.commits = rc, [], []

    def update(self, d, services, row):
        self.calls.append(("update", d.name, tuple(services)))
        return self.rc, "  check : FAIL\n" if self.rc else "ok\n"

    def commit(self, repo, paths, msg):
        self.commits.append((tuple(p.name for p in paths), msg))
        return True


def _project(tmp: Path, compose: str, env: str = ""):
    d = tmp / "Docker" / "Feishin"
    d.mkdir(parents=True)
    (d / "docker-compose.yaml").write_text(compose)
    if env:
        (d / ".env").write_text(env)
        (d / ".env.example").write_text(env)
    return d


def test_apply_compose_commits_on_success(monkeypatch=None):
    with tempfile.TemporaryDirectory() as t:
        d = _project(Path(t), "services:\n  feishin:\n    image: ghcr.io/jeffvli/feishin:1.17.0\n")
        f = Fake(0)
        item = {"project": "Feishin", "dir": d, "file": d / "docker-compose.yaml", "ref": vb.compose_refs((d / "docker-compose.yaml").read_text(), "")[0],
                "to": "1.18.0", "to_digest": "", "services": ["feishin"], "row": {"check": "", "backups": []}}
        res = vb.apply_compose(item, Path(t), update=f.update, commit=f.commit, dirty=lambda p: False)
        assert res == "applied"
        assert "feishin:1.18.0" in (d / "docker-compose.yaml").read_text()
        assert f.commits and f.commits[0][0] == ("docker-compose.yaml",)


def test_apply_compose_reverts_on_rollback():
    with tempfile.TemporaryDirectory() as t:
        d = _project(Path(t), "services:\n  floppy:\n    image: x/floppy:${FLOPPY_TAG}\n", "FLOPPY_TAG=1.0.0\n")
        f = Fake(1)
        ref = vb.compose_refs((d / "docker-compose.yaml").read_text(), "FLOPPY_TAG=1.0.0\n")[0]
        item = {"project": "Feishin", "dir": d, "file": d / "docker-compose.yaml", "ref": ref, "to": "1.0.1", "to_digest": "",
                "services": ["floppy"], "row": {"check": "", "backups": []}}
        res = vb.apply_compose(item, Path(t), update=f.update, commit=f.commit, dirty=lambda p: False)
        assert res == "rolled_back"
        assert (d / ".env").read_text() == "FLOPPY_TAG=1.0.0\n" and (d / ".env.example").read_text() == "FLOPPY_TAG=1.0.0\n"
        assert not f.commits


def test_apply_compose_env_success_commits_only_the_example():
    with tempfile.TemporaryDirectory() as t:
        d = _project(Path(t), "services:\n  floppy:\n    image: x/floppy:${FLOPPY_TAG}\n", "FLOPPY_TAG=1.0.0\n")
        f = Fake(0)
        ref = vb.compose_refs((d / "docker-compose.yaml").read_text(), "FLOPPY_TAG=1.0.0\n")[0]
        item = {"project": "Feishin", "dir": d, "file": d / "docker-compose.yaml", "ref": ref, "to": "1.0.1", "to_digest": "",
                "services": ["floppy"], "row": {"check": "", "backups": []}}
        assert vb.apply_compose(item, Path(t), update=f.update, commit=f.commit, dirty=lambda p: False) == "applied"
        assert (d / ".env").read_text() == "FLOPPY_TAG=1.0.1\n"
        assert f.commits[0][0] == (".env.example",)


def test_apply_compose_skips_a_dirty_file():
    with tempfile.TemporaryDirectory() as t:
        d = _project(Path(t), "services:\n  feishin:\n    image: ghcr.io/jeffvli/feishin:1.17.0\n")
        f = Fake(0)
        item = {"project": "Feishin", "dir": d, "file": d / "docker-compose.yaml", "ref": vb.compose_refs((d / "docker-compose.yaml").read_text(), "")[0],
                "to": "1.18.0", "to_digest": "", "services": ["feishin"], "row": {"check": "", "backups": []}}
        assert vb.apply_compose(item, Path(t), update=f.update, commit=f.commit, dirty=lambda p: True) == "dirty"
        assert not f.calls


def test_apply_build_reverts_files_when_the_rebuild_fails():
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / "Dockerfile"
        p.write_text("FROM rust:1.91-alpine\n")
        lock = Path(t) / "Cargo.lock"
        lock.write_text("old")
        edits = {p: "FROM rust:1.92-alpine\n", lock: "new"}
        f = Fake()
        assert vb.apply_build("Activity", edits, ["rust 1.91 -> 1.92"], Path(t), rebuild=lambda proj: "rolled_back", commit=f.commit, dirty=lambda x: False) == "rolled_back"
        assert p.read_text() == "FROM rust:1.91-alpine\n" and lock.read_text() == "old" and not f.commits
        assert vb.apply_build("Activity", edits, ["x"], Path(t), rebuild=lambda proj: "updated", commit=f.commit, dirty=lambda x: False) == "applied"
        assert p.read_text() == "FROM rust:1.92-alpine\n" and f.commits
        assert vb.apply_build("Activity", edits, ["x"], Path(t), rebuild=lambda proj: "busy", commit=f.commit, dirty=lambda x: False) == "deferred"


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except Exception as e:  # noqa: BLE001
                fails += 1
                print("FAIL", name, type(e).__name__, e)
    print(f"{'FAILED' if fails else 'passed'}: {fails} failing")
    sys.exit(1 if fails else 0)
