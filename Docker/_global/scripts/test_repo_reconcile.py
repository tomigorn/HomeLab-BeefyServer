#!/usr/bin/env python3
"""Tests for repo_reconcile.py: fake installers, update-project.sh, post-update-check.sh and notify.sh in a temp dir. Run: python3 test_repo_reconcile.py"""
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import repo_reconcile as rr  # noqa: E402


def script(path, body):
    Path(path).write_text("#!/usr/bin/env bash\n" + body)
    Path(path).chmod(Path(path).stat().st_mode | stat.S_IXUSR)


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.d = Path(self.td.name)
        self.log = self.d / "calls.log"
        self.msgs = self.d / "msgs.log"
        sc = self.d / "scripts"
        sc.mkdir()
        script(sc / "notify.sh", f'echo "$2" >> {self.msgs}\n')
        script(sc / "update-project.sh", f'echo "update-project $1 $2" >> {self.log}\nexit ${{UP_RC:-0}}\n')
        script(sc / "post-update-check.sh", f'echo "check $1" >> {self.log}\nif [ -f {self.d}/check-fails ] || {{ [ -f {self.d}/check-fails-new ] && grep -q new {self.d}/live; }}; then echo "  FAIL x"; echo "FAILED: x.id"; exit 1; fi\n')
        self.live = self.d / "live"
        self.src = self.d / "src"
        self.live.write_text("old\n")
        self.src.write_text("new\n")
        script(self.d / "install.sh", f'echo ran >> {self.log}\ncp {self.src} {self.live}\n')
        self.ctx = rr.Ctx("testhost", repo=self.d, state_path=self.d / "state.json")
        self.ctx.sudo = []
        self.ctx.scripts = sc
        self.ctx.log = lambda m: self.out.append(m)
        self.out = []
        self.items = []
        self.ctx.discover = lambda: self.items

    def tearDown(self):
        self.td.cleanup()

    def files_item(self, project="Proj"):
        return rr.Item("files", "files:install.sh", rr.sha("new"), "install.sh", installer=self.d / "install.sh", paths=[self.live], pairs=[(self.live, [self.src])], project=project)

    def compose_item(self, name, sig="s1", **kw):
        it = rr.Item("compose", f"compose:{name}", sig, name, dir=self.d / name, details=["config-hash: x"], command=f"update-project.sh {self.d / name} recreate", project=name)
        (self.d / name).mkdir(exist_ok=True)
        for k, v in kw.items():
            setattr(it, k, v)
        return it

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def messages(self):
        return [l for l in self.msgs.read_text().splitlines() if "<b>repo-reconcile" in l] if self.msgs.exists() else []


class Files(Base):
    def test_drift_installs_then_checks(self):
        self.items = [self.files_item()]
        rr.reconcile(self.ctx)
        self.assertEqual(self.live.read_text(), "new\n")
        self.assertEqual([c for c in self.calls() if c != "check Proj"], ["ran"])
        self.assertIn("check Proj", self.calls())
        self.assertEqual(self.messages(), [])

    def test_failing_check_rolls_back_and_sends_one_message(self):
        (self.d / "check-fails-new").write_text("")
        self.items = [self.files_item()]
        rr.reconcile(self.ctx)
        self.assertEqual(self.live.read_text(), "old\n")
        self.assertEqual(len(self.messages()), 1)
        self.assertIn("rolled back", self.messages()[0])
        rr.reconcile(self.ctx)
        rr.reconcile(self.ctx)
        self.assertEqual(len(self.messages()), 1)
        self.assertEqual(self.calls().count("ran"), 1)

    def test_new_repo_change_after_failure_tries_again(self):
        (self.d / "check-fails-new").write_text("")
        self.items = [self.files_item()]
        rr.reconcile(self.ctx)
        it = self.files_item()
        it.sig = "changed"
        self.items = [it]
        rr.reconcile(self.ctx)
        self.assertEqual(self.calls().count("ran"), 2)
        self.assertEqual(len(self.messages()), 2)

    def test_check_failing_before_is_not_blamed_on_the_install(self):
        (self.d / "check-fails").write_text("")
        self.items = [self.files_item()]
        rr.reconcile(self.ctx)
        self.assertEqual(self.live.read_text(), "new\n")
        self.assertEqual(self.messages(), [])

    def test_installer_failure_rolls_back(self):
        script(self.d / "install.sh", f'echo partial > {self.live}\nexit 3\n')
        self.items = [self.files_item()]
        rr.reconcile(self.ctx)
        self.assertEqual(self.live.read_text(), "old\n")
        self.assertEqual(len(self.messages()), 1)

    def test_installer_that_does_not_fix_is_a_failure(self):
        script(self.d / "install.sh", "true\n")
        self.items = [self.files_item()]
        rr.reconcile(self.ctx)
        self.assertEqual(len(self.messages()), 1)

    def test_no_project_check_for_a_global_installer(self):
        self.items = [self.files_item(project=None)]
        rr.reconcile(self.ctx)
        self.assertEqual(self.calls(), ["ran"])

    def test_no_drift_does_nothing(self):
        rr.reconcile(self.ctx)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.messages(), [])
        self.assertIn("no drift", self.out)

    def test_dry_run_changes_nothing(self):
        self.ctx.dry_run = True
        self.items = [self.files_item(), self.compose_item("Web")]
        rr.reconcile(self.ctx)
        self.assertEqual(self.live.read_text(), "old\n")
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.messages(), [])
        self.assertFalse((self.d / "state.json").exists())
        self.assertTrue(any(o.startswith("INSTALL") for o in self.out) and any(o.startswith("RECREATE") for o in self.out))

    def test_failure_state_clears_when_the_drift_is_gone(self):
        (self.d / "check-fails-new").write_text("")
        self.items = [self.files_item()]
        rr.reconcile(self.ctx)
        self.items = []
        rr.reconcile(self.ctx)
        self.assertEqual(rr.load_state(self.ctx.state_path)["failed"], {})


class Discover(Base):
    def test_one_failing_source_does_not_stop_the_other(self):
        c = rr.Ctx("t", repo=self.d, state_path=self.d / "s.json")
        c.log = lambda m: self.out.append(m)
        orig = (rr.collect_file_items, rr.collect_compose_items)
        rr.collect_compose_items = lambda repo: (_ for _ in ()).throw(OSError("docker ps returned no containers"))
        rr.collect_file_items = lambda repo: [self.files_item()]
        try:
            items = c.discover()
        finally:
            rr.collect_file_items, rr.collect_compose_items = orig
        self.assertEqual([i.key for i in items], ["files:install.sh"])
        self.assertEqual(c.collect_failed, {"compose"})

    def test_state_of_an_uncollected_kind_is_kept(self):
        rr.save_state(self.ctx.state_path, {"failed": {}, "reported": {"compose:mouse": "s"}})
        self.ctx.collect_failed = {"compose"}
        rr.reconcile(self.ctx)
        self.assertEqual(rr.load_state(self.ctx.state_path)["reported"], {"compose:mouse": "s"})


class Dirty(Base):
    def test_uncommitted_repo_edits_wait_for_the_commit(self):
        self.ctx.dirty = lambda item: True
        self.items = [self.files_item(), self.compose_item("Web")]
        rr.reconcile(self.ctx)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.live.read_text(), "old\n")
        self.assertEqual(self.messages(), [])

    def test_dirty_asks_git_about_the_watched_paths(self):
        import subprocess
        subprocess.run(["git", "init", "-q", str(self.d)], check=True)
        (self.d / "f").write_text("a")
        subprocess.run(["git", "-C", str(self.d), "add", "f"], check=True)
        subprocess.run(["git", "-C", str(self.d), "-c", "user.name=t", "-c", "user.email=t@e.x", "-c", "commit.gpgsign=false", "commit", "-qm", "x"], check=True)
        c = rr.Ctx("t", repo=self.d)
        it = rr.Item("files", "k", "s", "t", watch=[self.d / "f"])
        self.assertFalse(c.dirty(it))
        (self.d / "f").write_text("b")
        self.assertTrue(c.dirty(it))


class Compose(Base):
    def test_plain_project_is_recreated_through_update_project(self):
        self.items = [self.compose_item("Web")]
        rr.reconcile(self.ctx)
        self.assertEqual(self.calls(), [f"update-project {self.d / 'Web'} recreate"])
        self.assertEqual(self.messages(), [])

    def test_edge_projects_are_reported_once_never_recreated(self):
        for name in ("Traefik", "Authentik", "CrowdSec", "adguard"):
            self.items = [self.compose_item(name)]
            rr.reconcile(self.ctx)
            rr.reconcile(self.ctx)
        self.assertEqual(self.calls(), [])
        self.assertEqual(len(self.messages()), 4)
        self.assertIn("recreate", self.msgs.read_text())

    def test_download_stack_with_a_queue_is_reported_once(self):
        self.ctx.busy = lambda item: (True, "queue: 2 SABnzbd job(s), 0 qBittorrent download(s)")
        self.items = [self.compose_item("mouse"), self.compose_item("Movie-Downloads")]
        rr.reconcile(self.ctx)
        rr.reconcile(self.ctx)
        self.assertEqual(self.calls(), [])
        self.assertEqual(len(self.messages()), 2)

    def test_download_stack_with_an_empty_queue_is_recreated(self):
        self.ctx.busy = lambda item: (False, "")
        self.items = [self.compose_item("mouse")]
        rr.reconcile(self.ctx)
        self.assertEqual(self.calls(), [f"update-project {self.d / 'mouse'} recreate"])

    def test_report_is_sent_again_after_the_busy_stack_was_reported_and_later_drifts_anew(self):
        self.ctx.busy = lambda item: (True, "q")
        self.items = [self.compose_item("mouse", sig="a")]
        rr.reconcile(self.ctx)
        self.items = [self.compose_item("mouse", sig="b")]
        rr.reconcile(self.ctx)
        self.assertEqual(len(self.messages()), 2)

    def test_stateful_image_drift_is_reported(self):
        self.items = [self.compose_item("audiobookshelf", stateful_image=True)]
        rr.reconcile(self.ctx)
        self.assertEqual(self.calls(), [])
        self.assertEqual(len(self.messages()), 1)

    def test_failed_recreate_sends_one_message(self):
        os.environ["UP_RC"] = "1"
        try:
            self.items = [self.compose_item("Web")]
            rr.reconcile(self.ctx)
            rr.reconcile(self.ctx)
        finally:
            del os.environ["UP_RC"]
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(len(self.messages()), 1)


class Helpers(unittest.TestCase):
    def test_find_installer_by_name_brace_list_and_closeness(self):
        d = Path("/r")
        a, b, c = d / "A/install.sh", d / "B/install.sh", d / "_global/install-x.sh"
        inst = [(a, "install x.service"), (b, "install repo-drift.{service,timer} /etc"), (c, "install x.service y.timer")]
        self.assertEqual(rr.find_installer(Path("/etc/repo-drift.timer"), [d / "B/repo-drift.timer"], inst), b)
        self.assertEqual(rr.find_installer(Path("/etc/x.service"), [d / "A/x.service"], inst), a)
        self.assertIsNone(rr.find_installer(Path("/etc/none.service"), [], inst))

    def test_risky_installers(self):
        self.assertTrue(rr.is_risky("sudo systemctl restart traefik\n"))
        self.assertTrue(rr.is_risky("docker compose up -d x\n"))
        self.assertFalse(rr.is_risky("# docker compose up\necho 'Run: docker compose up -d'\nsudo install a b\n"))

    def test_check_header_contract(self):
        self.assertTrue(rr.CHECK_HEADER.search("# Usage: install.sh          install\n#        install.sh --check  print the number of copies that differ (0 = fine)"))
        self.assertFalse(rr.CHECK_HEADER.search("#        apt/install.sh --check     dry run of unattended-upgrades with the installed config"))

    def test_busy_verdict(self):
        self.assertEqual(rr.busy_verdict(0, []), (False, ""))
        self.assertTrue(rr.busy_verdict(1, [])[0])
        self.assertTrue(rr.busy_verdict(0, [{}])[0])
        self.assertTrue(rr.busy_verdict(None, [])[0])


if __name__ == "__main__":
    unittest.main()
