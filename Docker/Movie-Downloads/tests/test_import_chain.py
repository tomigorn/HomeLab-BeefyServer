#!/usr/bin/env python3
"""scripts/import-chain.py: per imported file Intro Skipper (the file's season) -> chapters (that file) -> Jellyfin refresh; queue claim; one scan per season in a batch.
Usage: python3 tests/test_import_chain.py"""
import importlib.util
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("ic", ROOT / "scripts" / "import-chain.py")
ic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ic)

MEDIA = "/srv/video/media"


def ep(i, season="se1", series="sr1"):
    return {"Id": i, "Type": "Episode", "SeriesId": series, "SeasonId": season, "Path": f"/media/tv/Show/Season 01/{i}.mkv", "RunTimeTicks": 1, "ProviderIds": {}}


def movie(i, tmdb="999"):
    return {"Id": i, "Type": "Movie", "Path": f"/media/movies/{i}/{i}.mkv", "RunTimeTicks": 1, "ProviderIds": {"Tmdb": tmdb}}


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class SeasonKey(unittest.TestCase):
    def test_episode_is_series_and_season(self):
        self.assertEqual(ic.season_key(ep("e1")), ("sr1", "se1"))

    def test_movie_is_its_own_id_twice(self):
        self.assertEqual(ic.season_key(movie("m1")), ("m1", "m1"))

    def test_other_types_none(self):
        self.assertIsNone(ic.season_key({"Id": "x", "Type": "Audio"}))
        self.assertIsNone(ic.season_key({"Id": "x", "Type": "Episode"}))


class IntroSkipperCall(unittest.TestCase):
    def test_scan_season_then_poll_status_until_done(self):
        calls, answers = [], iter([{"isRunning": True, "isQueued": True, "failed": False}, {"isRunning": True, "isQueued": True, "failed": False}, {"isRunning": False, "isQueued": False, "failed": False}])

        def api(method, path, body=None):
            calls.append((method, path))
            return next(answers) if method == "GET" else None
        clock = Clock()
        r = ic.scan_season(api, ("sr1", "se1"), clock, clock.sleep)
        self.assertEqual(calls[0], ("POST", "/Intros/ScanSeason/sr1/se1"))
        self.assertEqual(calls[1:], [("GET", "/Intros/ScanStatus/se1")] * 3)
        self.assertEqual(r["result"], "done")
        self.assertEqual(r["seconds"], 2 * ic.SCAN_STEP)

    def test_failed_scan_reported(self):
        api = lambda m, p, b=None: {"isRunning": False, "isQueued": False, "failed": True} if m == "GET" else None
        clock = Clock()
        self.assertEqual(ic.scan_season(api, ("m1", "m1"), clock, clock.sleep)["result"], "failed")

    def test_scan_that_never_ends_times_out(self):
        api = lambda m, p, b=None: {"isRunning": True, "isQueued": True, "failed": False} if m == "GET" else None
        clock = Clock()
        r = ic.scan_season(api, ("sr1", "se1"), clock, clock.sleep)
        self.assertEqual(r["result"], "timeout")
        self.assertLessEqual(clock.t, ic.SCAN_TIMEOUT + ic.SCAN_STEP)


class SegmentsProjected(unittest.TestCase):
    def test_waits_until_jellyfin_has_the_plugins_segments(self):
        jf = iter([{"Items": []}, {"Items": [{"Type": "Intro"}]}, {"Items": [{"Type": "Intro"}, {"Type": "Outro"}]}])

        def api(method, path, body=None):
            if path.startswith("/Episode/"):
                return [{"type": "Introduction"}, {"type": "Credits"}]
            return next(jf)
        clock = Clock()
        self.assertEqual(ic.wait_segments(api, "e1", clock, clock.sleep), ["Intro", "Outro"])

    def test_no_plugin_segments_no_wait(self):
        api = lambda m, p, b=None: [] if p.startswith("/Episode/") else {"Items": []}
        clock = Clock()
        self.assertEqual(ic.wait_segments(api, "e1", clock, clock.sleep), [])
        self.assertEqual(clock.t, 0)

    def test_gives_up_after_the_limit(self):
        api = lambda m, p, b=None: [{"type": "Recap"}] if p.startswith("/Episode/") else {"Items": []}
        clock = Clock()
        self.assertEqual(ic.wait_segments(api, "e1", clock, clock.sleep), [])
        self.assertLessEqual(clock.t, ic.SEGMENT_WAIT + ic.SEGMENT_STEP)


class Fake:
    """Records the chain's steps in order."""
    def __init__(self, items, scan="done", written=()):
        self.items, self.scan_result, self.written, self.calls = items, scan, set(written), []
        self.clock = Clock()

    def find(self, path):
        self.calls.append(("find", pathlib.Path(path).stem))
        return self.items.get(pathlib.Path(path).stem)

    def scan(self, key):
        self.calls.append(("scan", key))
        return {"result": self.scan_result, "seconds": 5}

    def segments(self, item_id):
        self.calls.append(("segments", item_id))
        return ["Intro"]

    def chapters(self, path, item):
        self.calls.append(("chapters", item["Id"]))
        return {"starts": [0, 60]} if item["Id"] in self.written else {"skip": "has 4 chapters"}

    def refresh(self, item_id):
        self.calls.append(("refresh", item_id))

    def deps(self):
        return ic.Deps(find=self.find, scan=self.scan, segments=self.segments, chapters=self.chapters, refresh=self.refresh, clock=self.clock)


class Chain(unittest.TestCase):
    def test_order_one_scan_per_season(self):
        f = Fake({"e1": ep("e1"), "e2": ep("e2"), "m1": movie("m1")})
        out = ic.run([f"{MEDIA}/tv/e1.mkv", f"{MEDIA}/tv/e2.mkv", f"{MEDIA}/movies/m1.mkv"], f.deps())
        self.assertEqual(f.calls, [
            ("find", "e1"), ("find", "e2"), ("find", "m1"),
            ("scan", ("sr1", "se1")), ("segments", "e1"), ("chapters", "e1"), ("refresh", "e1"), ("segments", "e2"), ("chapters", "e2"), ("refresh", "e2"),
            ("scan", ("m1", "m1")), ("segments", "m1"), ("chapters", "m1"), ("refresh", "m1")])
        self.assertEqual([r["item"] for r in out], ["e1", "e2", "m1"])
        self.assertEqual(out[0]["segments"], ["Intro"])

    def test_chapters_written_refresh_only_once(self):
        f = Fake({"e1": ep("e1")}, written={"e1"})
        out = ic.run([f"{MEDIA}/tv/e1.mkv"], f.deps())
        self.assertNotIn(("refresh", "e1"), f.calls)
        self.assertEqual(out[0]["chapters"], [0, 60])
        self.assertTrue(out[0]["refreshed"])

    def test_failed_scan_still_gets_chapters_and_refresh(self):
        f = Fake({"e1": ep("e1")}, scan="failed")
        out = ic.run([f"{MEDIA}/tv/e1.mkv"], f.deps())
        self.assertEqual([c[0] for c in f.calls], ["find", "scan", "segments", "chapters", "refresh"])
        self.assertEqual(out[0]["scan"]["result"], "failed")

    def test_test_film_left_alone(self):
        f = Fake({})
        out = ic.run([f"{MEDIA}/movies/Nosferatu (1922) [tmdbid-653]/Nosferatu.mkv"], f.deps())
        self.assertEqual(f.calls, [])
        self.assertEqual(out[0]["skip"], "test film Nosferatu")

    def test_not_in_jellyfin_reported_others_go_on(self):
        f = Fake({"e2": ep("e2")})
        out = ic.run([f"{MEDIA}/tv/e1.mkv", f"{MEDIA}/tv/e2.mkv"], f.deps())
        self.assertIn("not in Jellyfin", out[0]["error"])
        self.assertIn(("chapters", "e2"), f.calls)

    def test_step_error_reported_next_file_goes_on(self):
        f = Fake({"e1": ep("e1"), "e2": ep("e2")})

        def boom(path, item):
            if item["Id"] == "e1":
                raise ic.ToolError("mkvpropedit failed")
            return {"skip": "has 4 chapters"}
        f.chapters = boom
        out = ic.run([f"{MEDIA}/tv/e1.mkv", f"{MEDIA}/tv/e2.mkv"], f.deps())
        self.assertIn("mkvpropedit", out[0]["error"])
        self.assertNotIn("error", out[1])

    def test_duplicate_paths_once(self):
        f = Fake({"e1": ep("e1")})
        ic.run([f"{MEDIA}/tv/e1.mkv", f"{MEDIA}/tv/e1.mkv"], f.deps())
        self.assertEqual(f.calls.count(("chapters", "e1")), 1)

    def test_every_result_has_the_total_seconds(self):
        f = Fake({"e1": ep("e1")})
        out = ic.run([f"{MEDIA}/tv/e1.mkv"], f.deps())
        self.assertIn("seconds", out[0])


class SeasonHold(unittest.TestCase):
    """A season pack arrives file by file (each after its ClamAV scan): its season is scanned once, after the last file."""
    S1 = f"{MEDIA}/tv/Show (2015) [tvdbid-1]/Season 01"

    def test_pending_dirs_from_track_cleanups_queue_wait_and_work(self):
        with tempfile.TemporaryDirectory() as d:
            son, rad = pathlib.Path(d) / "sonarr", pathlib.Path(d) / "radarr"
            son.mkdir()
            rad.mkdir()
            (son / "track-cleanup.wait").write_text("7\t/data/media/tv/Show (2015) [tvdbid-1]/Season 01/e05.mkv\t1700000000\n")
            (son / "track-cleanup.queue").write_text("7\t/data/media/tv/Other [tvdbid-2]/Season 02/e01.mkv\n\nbad line\n")
            (rad / "track-cleanup.queue.work").write_text("3\t/data/media/movies/Film (1925) [tmdbid-643]/f.mkv\n")
            self.assertEqual(ic.pending_dirs([son, rad]), {self.S1, f"{MEDIA}/tv/Other [tvdbid-2]/Season 02", f"{MEDIA}/movies/Film (1925) [tmdbid-643]"})

    def test_file_held_while_its_season_has_files_waiting(self):
        a, b = f"{self.S1}/e03.mkv", f"{MEDIA}/tv/Other/Season 01/e01.mkv"
        ready, held = ic.split_ready([a, b], {a: 0, b: 0}, 30, {self.S1}, False)
        self.assertEqual((ready, held), ([b], [a]))

    def test_held_no_longer_than_the_limit(self):
        a = f"{self.S1}/e03.mkv"
        self.assertEqual(ic.split_ready([a], {a: 0}, ic.HOLD_MAX, {self.S1}, False), ([a], []))

    def test_everything_waits_while_track_cleanup_runs(self):
        a = f"{MEDIA}/tv/Other/Season 01/e01.mkv"
        self.assertEqual(ic.split_ready([a], {a: 0}, 30, set(), True), ([], [a]))

    def test_one_held_file_holds_its_whole_season(self):
        a, b = f"{self.S1}/e03.mkv", f"{self.S1}/e04.mkv"
        first = {a: 0, b: ic.HOLD_MAX}
        self.assertEqual(ic.split_ready([a, b], first, ic.HOLD_MAX + 1, {self.S1}, False), ([a, b], []))
        self.assertEqual(ic.split_ready([a, b], {a: 10, b: 10}, 20, {self.S1}, False), ([], [a, b]))


class Queue(unittest.TestCase):
    def test_claim_unique_paths_in_order_and_takes_the_file(self):
        with tempfile.TemporaryDirectory() as d:
            q = pathlib.Path(d) / "queue"
            q.write_text(f"{MEDIA}/a.mkv\n{MEDIA}/b.mkv\n\n{MEDIA}/a.mkv\n")
            pathlib.Path(str(q) + ".work").write_text(f"{MEDIA}/c.mkv\n")
            self.assertEqual(ic.claim(q), [f"{MEDIA}/c.mkv", f"{MEDIA}/a.mkv", f"{MEDIA}/b.mkv"])
            self.assertFalse(q.exists())
            self.assertFalse(pathlib.Path(str(q) + ".work").exists())
            self.assertEqual(ic.claim(q), [])

    def test_paths_outside_the_media_tree_dropped(self):
        with tempfile.TemporaryDirectory() as d:
            q = pathlib.Path(d) / "queue"
            q.write_text(f"/etc/passwd\n{MEDIA}/../../etc/shadow\n{MEDIA}/tv/ok.mkv\n")
            self.assertEqual(ic.claim(q), [f"{MEDIA}/tv/ok.mkv"])


if __name__ == "__main__":
    unittest.main()
