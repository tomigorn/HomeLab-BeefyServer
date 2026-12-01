#!/usr/bin/env python3
"""scripts/original-audio.py: language name mapping, the decision per file, mkvmerge JSON parsing, the mkvpropedit arguments.
Usage: python3 tests/test_original_audio.py"""
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import time
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("oa", ROOT / "scripts" / "original-audio.py")
oa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oa)

MKV_JSON = {
    "tracks": [
        {"id": 0, "type": "video", "properties": {"language": "und"}},
        {"id": 1, "type": "audio", "properties": {"language": "ger", "track_name": "German 5.1", "default_track": True}},
        {"id": 2, "type": "audio", "properties": {"language": "spa", "track_name": "Spanish 5.1", "default_track": False}},
        {"id": 3, "type": "subtitles", "properties": {"language": "eng", "default_track": False}},
        {"id": 4, "type": "audio", "properties": {"language": "spa", "default_track": False, "flag_commentary": True}},
    ]
}


def t(lang, name="", default=False, n=1):
    return {"n": n, "lang": lang, "name": name, "default": default}


class Mapping(unittest.TestCase):
    def test_both_code_families(self):
        self.assertEqual(oa.language_codes("German"), {"ger", "deu"})
        self.assertEqual(oa.language_codes("chinese"), {"chi", "zho"})
        self.assertIn("nob", oa.language_codes("Norwegian"))
        self.assertIn("isl", oa.language_codes("Icelandic"))

    def test_unknown(self):
        self.assertIsNone(oa.language_codes("Klingon"))
        self.assertIsNone(oa.language_codes(None))


class Parse(unittest.TestCase):
    def test_audio_only_with_audio_index(self):
        tracks = oa.parse_tracks(MKV_JSON)
        self.assertEqual([x["n"] for x in tracks], [1, 2, 3])
        self.assertEqual(tracks[0], {"n": 1, "lang": "ger", "name": "German 5.1", "default": True, "commentary": False})
        self.assertEqual(tracks[1]["lang"], "spa")
        self.assertTrue(tracks[2]["commentary"])
        self.assertEqual(tracks[2]["name"], "")

    def test_missing_language_is_und(self):
        self.assertEqual(oa.parse_tracks({"tracks": [{"type": "audio", "properties": {}}]})[0]["lang"], "und")


class Decide(unittest.TestCase):
    def test_single_match_sets_default_and_name(self):
        p = oa.decide("Spanish", [t("ger", "German 5.1", True, 1), t("spa", "Spanish 5.1", False, 2)])
        self.assertEqual(p["action"], "set")
        self.assertEqual(p["track"], 2)
        self.assertEqual(p["edits"], [("a1", ["flag-default=0"]), ("a2", ["flag-default=1", "name=Spanish 5.1 (Original)"])])

    def test_empty_name(self):
        p = oa.decide("Spanish", [t("spa", "", False, 1)])
        self.assertEqual(p["edits"], [("a1", ["flag-default=1", "name=Spanish (Original)"])])

    def test_already_correct_is_noop(self):
        p = oa.decide("Spanish", [t("ger", "German", False, 1), t("spa", "Spanish (Original)", True, 2)])
        self.assertEqual(p["action"], "ok")

    def test_original_in_name_kept(self):
        p = oa.decide("Spanish", [t("spa", "Spanish Original", False, 1)])
        self.assertEqual(p["edits"], [("a1", ["flag-default=1"])])

    def test_unrelated_name_replaced(self):
        p = oa.decide("English", [t("eng", "United States (Original)", True, 1)])
        self.assertEqual(p["edits"], [("a1", ["name=English (Original)"])])
        p = oa.decide("Japanese", [t("jpn", "Mono Mix", True, 1)])
        self.assertEqual(p["edits"], [("a1", ["name=Japanese (Original)"])])

    def test_only_flag_fix_when_name_ok(self):
        p = oa.decide("Spanish", [t("ger", "", True, 1), t("spa", "Spanish (Original)", True, 2)])
        self.assertEqual(p["edits"], [("a1", ["flag-default=0"])])

    def test_dub_only_skipped(self):
        p = oa.decide("Spanish", [t("ger", "", True)])
        self.assertEqual(p["action"], "skip")
        self.assertIn("no Spanish audio track", p["reason"])

    def test_und_not_counted(self):
        p = oa.decide("Spanish", [t("und", "", True, 1), t("ger", "", False, 2)])
        self.assertEqual(p["action"], "skip")

    def test_alternate_code_matches(self):
        p = oa.decide("German", [t("deu", "", False, 1)])
        self.assertEqual(p["action"], "set")

    def test_commentary_by_name_loses_and_gets_flag(self):
        p = oa.decide("English", [t("eng", "Director Commentary", True, 1), t("eng", "English", False, 2)])
        self.assertEqual(p["track"], 2)
        self.assertEqual(p["edits"][0], ("a1", ["flag-default=0", "flag-commentary=1"]))

    def test_commentary_words(self):
        for w in ("Kommentar", "Commentaire", "commentary"):
            self.assertEqual(oa.decide("English", [t("eng", w, False, 1), t("eng", "", False, 2)])["track"], 2)

    def test_commentary_flag_loses_without_extra_edit(self):
        a = t("eng", "", False, 1)
        a["commentary"] = True
        p = oa.decide("English", [a, t("eng", "", True, 2)])
        self.assertEqual(p["track"], 2)
        self.assertEqual([e[0] for e in p["edits"]], ["a2"])

    def test_commentary_flag_not_repeated(self):
        a = t("eng", "Commentary", False, 1)
        a["commentary"] = True
        p = oa.decide("English", [a, t("eng", "English (Original)", True, 2)])
        self.assertEqual(p["action"], "ok")

    def test_only_commentary_skipped(self):
        p = oa.decide("English", [t("eng", "Commentary", True, 1)])
        self.assertEqual(p["action"], "skip")

    def test_several_prefers_default(self):
        p = oa.decide("English", [t("eng", "English", False, 1), t("eng", "English 2.0", True, 2)])
        self.assertEqual(p["track"], 2)
        self.assertEqual(p["candidates"], 2)

    def test_swiss_german_track_is_the_original_of_a_german_title(self):
        p = oa.decide("German", [t("gsw", "Swiss German 5.1", False, 1), t("deu", "German (Original)", True, 2), t("deu", "German 2.0", False, 3)])
        self.assertEqual(p["track"], 1)
        self.assertIn(("a1", ["flag-default=1", "name=Swiss German 5.1 (Original)"]), p["edits"])
        self.assertIn(("a2", ["flag-default=0", "name=German"]), p["edits"])

    def test_swiss_german_already_original_is_noop(self):
        p = oa.decide("German", [t("gsw", "Swiss German (Original)", True, 1), t("deu", "German", False, 2)])
        self.assertEqual(p["action"], "ok")

    def test_several_none_default_takes_first(self):
        p = oa.decide("English", [t("eng", "English", False, 1), t("eng", "English 2.0", False, 2)])
        self.assertEqual(p["track"], 1)
        self.assertNotIn(("a2", ["flag-default=0"]), p["edits"])

    def test_non_mkv(self):
        p = oa.decide("Spanish", [], suffix=".mp4")
        self.assertEqual(p, {"action": "skip", "reason": "not mkv, skipped"})

    def test_linked_file(self):
        p = oa.decide("Spanish", [t("spa")], nlink=2)
        self.assertEqual(p["action"], "skip")
        self.assertIn("seeding", p["reason"])

    def test_unknown_language(self):
        p = oa.decide("Klingon", [t("spa")])
        self.assertEqual(p["action"], "skip")
        self.assertIn("unknown language", p["reason"])


class Describe(unittest.TestCase):
    def test_lines(self):
        self.assertEqual(oa.describe({"action": "ok"}, "Spanish"), "ok")
        self.assertEqual(oa.describe({"action": "set", "track": 2}, "Spanish"), "set Spanish track 2 default")
        self.assertEqual(oa.describe({"action": "set", "track": 2, "candidates": 2}, "Spanish"), "set Spanish track 2 default (of 2 candidates)")
        self.assertEqual(oa.describe({"action": "skip", "reason": "x"}, "Spanish"), "skip: x")

    def test_propedit_args(self):
        p = {"edits": [("a1", ["flag-default=0"]), ("a2", ["flag-default=1", "name=S (Original)"])]}
        self.assertEqual(oa.propedit_args("/f.mkv", p), ["/f.mkv", "--edit", "track:a1", "--set", "flag-default=0",
                         "--edit", "track:a2", "--set", "flag-default=1", "--set", "name=S (Original)"])


class Queue(unittest.TestCase):
    def test_parse_line_id_and_path(self):
        self.assertEqual(oa.parse_queue_line("12\t/data/media/movies/A (2020)/A.mkv"), ("12", "/data/media/movies/A (2020)/A.mkv"))

    def test_parse_line_ignores_blank_and_malformed(self):
        for line in ("", "   ", "no-tab-here", "\t/data/x.mkv", "7\t"):
            self.assertIsNone(oa.parse_queue_line(line), line)

    def test_claim_returns_unique_items_in_order_and_removes_the_file(self):
        with tempfile.TemporaryDirectory() as d:
            q = pathlib.Path(d) / "original-audio.queue"
            q.write_text("1\t/data/a.mkv\n\njunk\n2\t/data/b.mkv\n1\t/data/a.mkv\n")
            self.assertEqual(oa.claim_queue(str(q)), [("1", "/data/a.mkv"), ("2", "/data/b.mkv")])
            self.assertFalse(q.exists())
            self.assertEqual(list(pathlib.Path(d).iterdir()), [])

    def test_claim_missing_file_is_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(oa.claim_queue(str(pathlib.Path(d) / "none.queue")), [])

    def test_claim_takes_a_leftover_work_file_too(self):
        with tempfile.TemporaryDirectory() as d:
            q = pathlib.Path(d) / "original-audio.queue"
            (pathlib.Path(d) / "original-audio.queue.work").write_text("3\t/data/c.mkv\n")
            q.write_text("4\t/data/d.mkv\n")
            self.assertEqual(oa.claim_queue(str(q)), [("3", "/data/c.mkv"), ("4", "/data/d.mkv")])


class HostPath(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.real, oa.DATA_HOST = oa.DATA_HOST, self.dir.name
        (pathlib.Path(self.dir.name) / "media").mkdir()

    def tearDown(self):
        oa.DATA_HOST = self.real
        self.dir.cleanup()

    def test_maps_data_to_host(self):
        self.assertEqual(oa.host_path("/data/media/A.mkv"), str(pathlib.Path(self.dir.name).resolve() / "media" / "A.mkv"))

    def test_dotdot_escape_rejected(self):
        for p in ("/data/../etc/passwd", "/data/media/../../etc/x.mkv", "/etc/x.mkv", "data/media/A.mkv"):
            with self.assertRaises(ValueError, msg=p):
                oa.host_path(p)

    def test_symlink_escape_rejected(self):
        with tempfile.TemporaryDirectory() as outside:
            (pathlib.Path(self.dir.name) / "media" / "link").symlink_to(outside)
            with self.assertRaises(ValueError):
                oa.host_path("/data/media/link/x.mkv")

    def test_queue_skips_escaping_path(self):
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / "original-audio.queue").write_text("1\t/data/../etc/x.mkv\n2\t/data/media/B.mkv\n")
            api = lambda path, query=None: {"title": path}
            got = list(oa.queued_files("radarr", api, d))
            self.assertEqual([g[2] for g in got], [str(pathlib.Path(self.dir.name).resolve() / "media" / "B.mkv")])


class ClamavQueue(unittest.TestCase):
    """A pack imported while the clamav-queue worker still scans it: the queue links are no seed, a file is edited once its own scan is checked."""
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.dir.name)
        self.saved = (oa.CLAMAV_QUEUE, oa.RESULTS, oa.mkvmerge_info, oa.apply, oa.DATA_HOST)
        oa.CLAMAV_QUEUE, oa.RESULTS, oa.DATA_HOST = str(root / ".clamav-queue"), str(root / "quality-results.jsonl"), str(root)
        oa.mkvmerge_info = lambda path: MKV_JSON
        self.applied = []
        oa.apply = lambda path, plan: self.applied.append(pathlib.Path(path).name)
        (root / "media").mkdir()
        job = root / ".clamav-queue" / "20261130T003351-1"
        job.mkdir(parents=True)
        self.queued = int(time.time()) - 600
        self.files, entries = [], []
        for n in range(1, 4):
            f = root / "media" / f"E0{n}.mkv"
            f.write_bytes(b"x" * n)
            os.link(f, job / f"000{n}")
            entries.append({"link": f"000{n}", "path": f"/data/usenet/complete/pack/E0{n}.mkv"})
            self.files.append(f)
        (job / "job.json").write_text(json.dumps({"title": "pack", "queued": self.queued, "files": entries}))
        self.job = job
        pathlib.Path(oa.RESULTS).write_text("")

    def tearDown(self):
        oa.CLAMAV_QUEUE, oa.RESULTS, oa.mkvmerge_info, oa.apply, oa.DATA_HOST = self.saved
        self.dir.cleanup()

    def checked(self, n, at=None):
        at = at or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with open(oa.RESULTS, "a") as f:
            f.write(json.dumps({"at": at, "path": f"/data/usenet/complete/pack/E0{n}.mkv", "verdict": "ok"}) + "\n")

    def run_file(self, n):
        waiting, changed = [], []
        with contextlib.redirect_stdout(io.StringIO()):
            rc = oa.handle_file("sonarr", "Show", "Spanish", str(self.files[n - 1]), False, changed, waiting)
        return rc, [pathlib.Path(w).name for w in waiting], [pathlib.Path(c).name for c in changed]

    def test_scan_still_running_waits_and_is_not_edited(self):
        self.assertEqual(self.run_file(1), (0, ["E01.mkv"], []))
        self.assertEqual(self.applied, [])

    def test_first_checked_file_is_processed_while_the_others_are_queued(self):
        self.checked(1)
        self.assertEqual(self.run_file(1), (0, [], ["E01.mkv"]))
        self.assertEqual(self.run_file(2), (0, ["E02.mkv"], []))
        self.assertEqual(self.run_file(3), (0, ["E03.mkv"], []))
        self.assertEqual(self.applied, ["E01.mkv"])

    def test_every_checked_file_gets_its_turn(self):
        for n in (1, 2, 3):
            self.checked(n)
        self.assertEqual([self.run_file(n)[2] for n in (1, 2, 3)], [["E01.mkv"], ["E02.mkv"], ["E03.mkv"]])

    def test_old_result_of_an_earlier_download_does_not_count(self):
        self.checked(1, at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.queued - 3600)))
        self.assertEqual(self.run_file(1)[1], ["E01.mkv"])

    def test_queue_link_gone_is_a_plain_file(self):
        (self.job / "0001").unlink()
        self.assertEqual(self.run_file(1), (0, [], ["E01.mkv"]))

    def test_a_real_seed_link_still_skips(self):
        self.checked(1)
        os.link(self.files[0], pathlib.Path(self.dir.name) / "seed.mkv")
        self.assertEqual(self.run_file(1), (0, [], []))
        self.assertEqual(self.applied, [])

    def test_link_count_not_yet_updated_still_waits(self):
        real = os.stat
        def stale(p, *a, **k):
            r = real(p, *a, **k)
            return os.stat_result((r.st_mode, r.st_ino, r.st_dev, 1) + tuple(r)[4:]) if str(p) == str(self.files[0]) else r
        oa.os.stat = stale
        try:
            self.assertEqual(self.run_file(1), (0, ["E01.mkv"], []))
        finally:
            oa.os.stat = real

    def test_without_waiting_list_nothing_is_collected(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(oa.handle_file("sonarr", "Show", "Spanish", str(self.files[0]), False, []), 0)
        self.assertEqual(self.applied, [])

    def test_wait_file_roundtrip_and_expiry(self):
        w = pathlib.Path(self.dir.name) / "original-audio.wait"
        now = time.time()
        oa.write_wait(w, [("1", "/data/media/a.mkv", now - 100), ("2", "/data/media/b.mkv", now - 4 * 86400)])
        got = oa.claim_wait(str(w), now)
        self.assertEqual([(i, p) for i, p, _ in got], [("1", "/data/media/a.mkv")])
        self.assertFalse(w.exists())

    def test_queued_files_retries_the_waiting_ones(self):
        cfg = pathlib.Path(self.dir.name) / "cfg"
        cfg.mkdir()
        (cfg / "original-audio.queue").write_text("1\t/data/media/new.mkv\n")
        oa.write_wait(cfg / "original-audio.wait", [("1", "/data/media/old.mkv", time.time()), ("1", "/data/media/new.mkv", time.time() - 5)])
        origin = {}
        got = list(oa.queued_files("sonarr", lambda path, query=None: {"title": "T"}, cfg, origin))
        self.assertEqual([pathlib.Path(g[2]).name for g in got], ["old.mkv", "new.mkv"])
        self.assertEqual(origin[got[0][2]][:2], ("1", "/data/media/old.mkv"))


class VanishedFile(unittest.TestCase):
    """Sonarr/Radarr may replace a file between the listing and its turn: that file is skipped, any other error still fails the run."""
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.saved = oa.mkvmerge_info
        self.path = str(pathlib.Path(self.dir.name) / "gone.mkv")

    def tearDown(self):
        oa.mkvmerge_info = self.saved
        self.dir.cleanup()

    def handle(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = oa.handle_file("sonarr", "Show", "Spanish", self.path, False, [])
        return rc, out.getvalue(), err.getvalue()

    def test_listed_file_missing_on_disk_is_skipped(self):
        rc, out, err = self.handle()
        self.assertEqual(rc, 0)
        self.assertIn("skipped: file gone (replaced since listing)", out)
        self.assertNotIn("error", err)

    def test_other_error_still_fails(self):
        pathlib.Path(self.path).write_bytes(b"x")
        def boom(path):
            raise oa.ToolError("mkvmerge broke")
        oa.mkvmerge_info = boom
        rc, out, err = self.handle()
        self.assertEqual(rc, 1)
        self.assertIn("error: mkvmerge broke", err)

    def test_other_missing_path_still_fails(self):
        pathlib.Path(self.path).write_bytes(b"x")
        def boom(path):
            raise FileNotFoundError(2, "No such file or directory", "/some/other/file")
        oa.mkvmerge_info = boom
        self.assertEqual(self.handle()[0], 1)


class RestoreMtime(unittest.TestCase):
    def setUp(self):
        self.calls, self.real_utime, self.real_getxattr, self.real_run = [], oa.os.utime, oa.os.getxattr, oa.subprocess.run
        oa.subprocess.run = lambda *a, **k: self.fail("no subprocess (sudo) for the mtime")

    def tearDown(self):
        oa.os.utime, oa.os.getxattr, oa.subprocess.run = self.real_utime, self.real_getxattr, self.real_run

    def test_own_file_set_directly(self):
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d) / "a.mkv"
            f.write_text("x")
            oa.restore_mtime(str(f), 1_700_000_000_123_456_789)
            self.assertEqual(f.stat().st_mtime_ns, 1_700_000_000_123_456_789)

    def utime(self, path, ns):
        self.calls.append((path, ns))
        if path.startswith("/srv/video/"):
            raise PermissionError(1, "Operation not permitted", path)

    def test_mergerfs_file_of_another_uid_set_on_its_branch(self):
        oa.os.utime = self.utime
        oa.os.getxattr = lambda p, n: b"/srv/.disks/ssd-hot/media/a.mkv" if n == "user.mergerfs.fullpath" else self.fail(n)
        oa.restore_mtime("/srv/video/media/a.mkv", 5)
        self.assertEqual(self.calls[-1], ("/srv/.disks/ssd-hot/media/a.mkv", (5, 5)))

    def test_no_branch_path_keeps_the_permission_error(self):
        oa.os.utime = self.utime

        def no_xattr(p, n):
            raise OSError(61, "No data available")
        oa.os.getxattr = no_xattr
        with self.assertRaises(PermissionError):
            oa.restore_mtime("/srv/video/media/a.mkv", 5)


class RefreshJellyfin(unittest.TestCase):
    """Re-probe after an edit: never a refresh that leaves a new item without art, never a library scan that cancels a running one."""

    def setUp(self):
        self.calls, self.real_jf, self.real_key, self.real_host = [], oa.jellyfin, oa.JELLYFIN_KEY, oa.DATA_HOST
        self.dir = tempfile.TemporaryDirectory()
        key = pathlib.Path(self.dir.name) / "key"
        key.write_text("k\n")
        oa.JELLYFIN_KEY, oa.DATA_HOST = key, "/srv/video"
        self.items = [
            {"Id": "a", "Name": "Tenzing", "Path": "/media/movies/T/T.mkv", "ImageTags": {"Primary": "x"}},
            {"Id": "b", "Name": "Stalker (1979) [tmdbid-1398]", "Path": "/media/movies/S/S.mkv", "ImageTags": {}},
            {"Id": "c", "Name": "Pilot", "Path": "/media/tv/R/Season 01/R - S01E01.mkv", "ImageTags": {"Primary": "y"}},
            {"Id": "d", "Name": "Odd Thomas", "Path": "/media/movies/O/O.mkv", "ImageTags": {}},
        ]
        oa.jellyfin = self.fake

    def tearDown(self):
        oa.jellyfin, oa.JELLYFIN_KEY, oa.DATA_HOST = self.real_jf, self.real_key, self.real_host
        self.dir.cleanup()

    def fake(self, method, path, key, body=None):
        self.calls.append((method, path, body))
        if path == "/Users":
            return [{"Id": "u-viewer", "Policy": {"IsAdministrator": False}}, {"Id": "u-admin", "Policy": {"IsAdministrator": True}}]
        return {"Items": self.items} if method == "GET" else None

    def test_items_listed_as_an_administrator(self):
        oa.refresh_jellyfin(["/srv/video/media/movies/T/T.mkv"])
        gets = [p for m, p, _ in self.calls if m == "GET" and p.startswith("/Items")]
        self.assertEqual(len(gets), 1)
        self.assertIn("userId=u-admin", gets[0])

    def refreshes(self):
        return {p.split("/")[2]: p.split("?")[1] for m, p, _ in self.calls if m == "POST" and p.startswith("/Items/")}

    def test_known_item_fetches_missing_images_and_keeps_existing(self):
        oa.refresh_jellyfin(["/srv/video/media/movies/T/T.mkv"])
        q = self.refreshes()["a"]
        for want in ("MetadataRefreshMode=FullRefresh", "ImageRefreshMode=FullRefresh", "ReplaceAllImages=false", "ReplaceAllMetadata=false"):
            self.assertIn(want, q)

    def test_item_without_a_provider_refresh_gets_all_metadata(self):
        oa.refresh_jellyfin(["/srv/video/media/movies/S/S.mkv", "/srv/video/media/movies/O/O.mkv"])
        for i in ("b", "d"):
            self.assertIn("ReplaceAllMetadata=true", self.refreshes()[i], i)
            self.assertIn("ReplaceAllImages=false", self.refreshes()[i], i)

    def test_missing_file_is_reported_by_path_not_a_library_scan(self):
        n = oa.refresh_jellyfin(["/srv/video/media/movies/T/T.mkv", "/srv/video/media/movies/N (2025) [tmdbid-1]/N.mkv"])
        self.assertEqual(n, 1)
        self.assertNotIn("/Library/Refresh", [p for _, p, _ in self.calls])
        upd = [b for m, p, b in self.calls if p == "/Library/Media/Updated"]
        self.assertEqual(upd, [{"Updates": [{"Path": "/media/movies/N (2025) [tmdbid-1]/N.mkv", "UpdateType": "Created"}]}])

    def test_nothing_missing_no_scan_request(self):
        oa.refresh_jellyfin(["/srv/video/media/tv/R/Season 01/R - S01E01.mkv"])
        self.assertEqual([p for m, p, _ in self.calls if p.startswith("/Library")], [])


if __name__ == "__main__":
    unittest.main()
