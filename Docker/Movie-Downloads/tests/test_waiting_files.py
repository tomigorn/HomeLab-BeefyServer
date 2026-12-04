#!/usr/bin/env python3
"""scripts/waiting-files.py: files waiting per night job (chapters, pgs-subtitles) for fastpi's wakes; only SSD files count, a failed count is left out.
Usage: python3 tests/test_waiting_files.py"""
import datetime
import importlib.util
import io
import json
import os
import pathlib
import tempfile
import unittest
from contextlib import redirect_stderr

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


wf = load("wf", "waiting-files.py")
pg = load("pg", "pgs-subtitles.py")
ch = load("ch", "chapters.py")
NEVER = lambda p: None


class Pool(unittest.TestCase):
    """A fake pool: /video is the mergerfs view, ssd and hdd its branches."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = pathlib.Path(self.tmp.name)
        self.host, self.ssd, self.hdd = str(t / "video"), str(t / "ssd"), str(t / "hdd")
        self.branches = [self.ssd]

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, branch, rel, data=b"x"):
        p = pathlib.Path(branch) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return str(pathlib.Path(self.host) / rel)

    def on_ssd(self, path):
        return wf.ssd_copy(path, self.host, self.branches)


class SsdCopy(Pool):
    def test_file_on_an_ssd_branch_is_found_there(self):
        path = self.put(self.ssd, "media/tv/a.mkv")
        self.assertEqual(self.on_ssd(path), pathlib.Path(self.ssd) / "media/tv/a.mkv")

    def test_file_only_on_the_hdd_is_not_looked_at(self):
        path = self.put(self.hdd, "media/tv/b.mkv")
        self.assertIsNone(self.on_ssd(path))


class Chapters(Pool):
    def test_only_ssd_titles_count(self):
        cands = [{"path": self.put(self.ssd, "media/tv/a.mkv")}, {"path": self.put(self.ssd, "media/movies/m.mkv")}, {"path": self.put(self.hdd, "media/tv/b.mkv")}]
        self.assertEqual(wf.chapters_waiting(cands, self.on_ssd, {}, ch.known_no_breaks), 2)

    def test_nothing_left_is_zero(self):
        self.assertEqual(wf.chapters_waiting([], self.on_ssd, {}, ch.known_no_breaks), 0)


class Pgs(Pool):
    def test_ssd_files_not_handled_yet_count(self):
        paths = [self.put(self.ssd, "media/tv/a.mkv"), self.put(self.ssd, "media/tv/b.mkv"), self.put(self.hdd, "media/tv/c.mkv")]
        self.assertEqual(wf.pgs_waiting(paths, {}, self.on_ssd, pg.done_before, NEVER), 2)

    def test_a_file_handled_and_unchanged_since_does_not_count(self):
        a = self.put(self.ssd, "media/tv/a.mkv")
        st = os.stat(self.on_ssd(a))
        state = {a: {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "result": "check failed"}}
        self.assertEqual(wf.pgs_waiting([a], state, self.on_ssd, pg.done_before, NEVER), 0)

    def test_a_handled_file_that_changed_since_counts_again(self):
        a = self.put(self.ssd, "media/tv/a.mkv")
        st = os.stat(self.on_ssd(a))
        self.put(self.ssd, "media/tv/a.mkv", b"longer now")
        state = {a: {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "result": "check failed"}}
        self.assertEqual(wf.pgs_waiting([a], state, self.on_ssd, pg.done_before, NEVER), 1)

    def test_a_file_the_run_refuses_does_not_count(self):
        a, b = self.put(self.ssd, "media/tv/a.mkv"), self.put(self.ssd, "media/tv/b.mkv")
        refused = lambda p: "partly converted" if p == a else None
        self.assertEqual(wf.pgs_waiting([a, b], {}, self.on_ssd, pg.done_before, refused), 1)


class ChaptersKnown(Pool):
    def test_a_no_breaks_file_unchanged_since_does_not_count(self):
        a, b = self.put(self.ssd, "media/tv/a.mkv"), self.put(self.ssd, "media/tv/b.mkv")
        state = {}
        ch.remember(state, {"path": a, "skip": "no breaks found"}, os.stat(self.on_ssd(a)))
        self.assertEqual(wf.chapters_waiting([{"path": a}, {"path": b}], self.on_ssd, state, ch.known_no_breaks), 1)

    def test_it_counts_again_once_changed(self):
        a = self.put(self.ssd, "media/tv/a.mkv")
        state = {}
        ch.remember(state, {"path": a, "skip": "no breaks found"}, os.stat(self.on_ssd(a)))
        self.put(self.ssd, "media/tv/a.mkv", b"changed file")
        self.assertEqual(wf.chapters_waiting([{"path": a}], self.on_ssd, state, ch.known_no_breaks), 1)


class Snapshot(unittest.TestCase):
    NOW = datetime.datetime(2026, 12, 4, 9, 30, tzinfo=datetime.timezone(datetime.timedelta(hours=1)))

    def test_counts_with_the_time_and_its_zone(self):
        d = wf.snapshot({"chapters": lambda: 578, "pgs-subtitles": lambda: 0}, self.NOW)
        self.assertEqual(d, {"updated": "2026-12-04T09:30:00+01:00", "chapters": 578, "pgs-subtitles": 0})

    def test_a_failed_count_is_left_out_and_logged(self):
        def broken():
            raise OSError("Jellyfin down")
        err = io.StringIO()
        with redirect_stderr(err):
            d = wf.snapshot({"chapters": broken, "pgs-subtitles": lambda: 3}, self.NOW)
        self.assertNotIn("chapters", d)
        self.assertEqual(d["pgs-subtitles"], 3)
        self.assertIn("Jellyfin down", err.getvalue())

    def test_written_whole_with_nothing_left_behind(self):
        with tempfile.TemporaryDirectory() as t:
            out = pathlib.Path(t) / "state" / "waiting-files.json"
            wf.write(out, {"updated": "x", "chapters": 1})
            self.assertEqual(json.loads(out.read_text()), {"updated": "x", "chapters": 1})
            self.assertEqual(os.listdir(out.parent), ["waiting-files.json"])


if __name__ == "__main__":
    unittest.main()
