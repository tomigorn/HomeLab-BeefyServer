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


class Deferred(unittest.TestCase):
    """A lock-busy file is a deferral (retried later, never an error); a run stops taking files after its time budget."""

    def test_lock_busy_is_deferred_not_error(self):
        f = Fake({"e1": ep("e1"), "e2": ep("e2")})

        def busy(path, item):
            if item["Id"] == "e1":
                raise ic.ch.LockBusy("media lock busy, later")
            return {"skip": "has 4 chapters"}
        f.chapters = busy
        out = ic.run([f"{MEDIA}/tv/e1.mkv", f"{MEDIA}/tv/e2.mkv"], f.deps())
        self.assertEqual(out[0]["deferred"], "media lock busy, later")
        self.assertNotIn("error", out[0])
        self.assertNotIn("refreshed", out[0])
        self.assertTrue(out[1]["refreshed"])

    def test_files_after_the_budget_are_deferred_untouched(self):
        f = Fake({"e1": ep("e1"), "e2": ep("e2"), "e3": ep("e3")})
        base = f.chapters

        def slow(path, item):
            f.clock.t += 3600
            return base(path, item)
        f.chapters = slow
        out = ic.run([f"{MEDIA}/tv/e1.mkv", f"{MEDIA}/tv/e2.mkv", f"{MEDIA}/tv/e3.mkv"], f.deps(), deadline=2 * 3600)
        self.assertEqual([("chapters", "e1"), ("chapters", "e2")], [c for c in f.calls if c[0] == "chapters"])
        self.assertTrue(out[2]["budget"])
        self.assertIn("deferred", out[2])
        self.assertNotIn("error", out[2])

    def test_budget_is_well_below_the_unit_timeout(self):
        unit = (ROOT / "systemd" / "import-chain.service").read_text()
        self.assertEqual(ic.RUN_BUDGET, 3 * 3600)
        self.assertIn("TimeoutStartSec=4h\n", unit)
        self.assertNotIn("about 3 h at the very worst", unit)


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
    """The claimed queue (queue.work) stays on disk until each file is done: a killed run loses nothing."""

    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.q = pathlib.Path(self.d.name) / "queue"
        self.work = pathlib.Path(str(self.q) + ".work")

    def tearDown(self):
        self.d.cleanup()

    def test_claim_unique_paths_in_order_and_keeps_the_work_file(self):
        self.q.write_text(f"{MEDIA}/a.mkv\n{MEDIA}/b.mkv\n\n{MEDIA}/a.mkv\n")
        self.work.write_text(f"{MEDIA}/c.mkv\n")
        self.assertEqual(ic.claim(self.q, now=100), {f"{MEDIA}/c.mkv": 100, f"{MEDIA}/a.mkv": 100, f"{MEDIA}/b.mkv": 100})
        self.assertFalse(self.q.exists())
        self.assertEqual(list(ic.claim(self.q, now=200)), [f"{MEDIA}/c.mkv", f"{MEDIA}/a.mkv", f"{MEDIA}/b.mkv"])

    def test_first_seen_survives_runs(self):
        self.q.write_text(f"{MEDIA}/a.mkv\n")
        ic.claim(self.q, now=100)
        self.q.write_text(f"{MEDIA}/b.mkv\n")
        self.assertEqual(ic.claim(self.q, now=200), {f"{MEDIA}/a.mkv": 100, f"{MEDIA}/b.mkv": 200})

    def test_done_removes_only_those_and_the_empty_work_file(self):
        self.q.write_text(f"{MEDIA}/a.mkv\n{MEDIA}/b.mkv\n")
        ic.claim(self.q, now=100)
        ic.done(self.q, [f"{MEDIA}/a.mkv"])
        self.q.write_text(f"{MEDIA}/c.mkv\n")
        self.assertEqual(list(ic.claim(self.q, now=200)), [f"{MEDIA}/b.mkv", f"{MEDIA}/c.mkv"])
        ic.done(self.q, [f"{MEDIA}/b.mkv", f"{MEDIA}/c.mkv"])
        self.assertFalse(self.work.exists())
        self.assertEqual(ic.claim(self.q, now=300), {})

    def test_paths_outside_the_media_tree_dropped(self):
        self.q.write_text(f"/etc/passwd\n{MEDIA}/../../etc/shadow\n{MEDIA}/tv/ok.mkv\n")
        self.assertEqual(list(ic.claim(self.q, now=1)), [f"{MEDIA}/tv/ok.mkv"])


class Retries(unittest.TestCase):
    """Deferred files stay queued without a try; errors are retried MAX_ATTEMPTS times in all, then dropped with a log line and a count."""
    F = f"{MEDIA}/tv/Show/Season 01/e1.mkv"
    G = f"{MEDIA}/tv/Show/Season 01/e2.mkv"

    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.q = pathlib.Path(self.d.name) / "queue"
        self.gave_up = pathlib.Path(str(self.q) + ".gave-up")
        self.out = []

    def tearDown(self):
        self.d.cleanup()

    def step(self, results, now=1000):
        return ic.step(self.q, lambda paths: [dict(r, path=p) for p, r in zip(paths, results)], now, set(), False, report=self.out.extend)

    def queued(self):
        return list(ic.claim(self.q, now=5000))

    def test_deferred_stays_queued_no_try_counted(self):
        self.q.write_text(f"{self.F}\n")
        for _ in range(ic.MAX_ATTEMPTS + 2):
            kind, rc, pause = self.step([{"deferred": "media lock busy, later"}])
            self.assertEqual((kind, rc, pause), ("done", 0, True))
        self.assertEqual(self.queued(), [self.F])
        self.assertFalse(self.gave_up.exists())

    def test_error_retried_then_dropped_with_log_and_count(self):
        self.q.write_text(f"{self.F}\n")
        for n in range(1, ic.MAX_ATTEMPTS):
            self.assertEqual(self.step([{"error": "mkvpropedit failed"}]), ("done", 0, True))
            self.assertEqual(self.queued(), [self.F])
        kind, rc, pause = self.step([{"error": "mkvpropedit failed"}])
        self.assertEqual((kind, rc), ("done", 1))
        self.assertEqual(self.queued(), [])
        self.assertFalse(pathlib.Path(str(self.q) + ".work").exists())
        lines = self.gave_up.read_text().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].split("\t")[1:], [self.F, "mkvpropedit failed"])
        logged = [r for r in self.out if r.get("gave_up")]
        self.assertEqual(logged[0]["path"], self.F)
        self.assertIn(f"{ic.MAX_ATTEMPTS} attempts", logged[0]["gave_up"])

    def test_success_removes_the_file_and_no_pause(self):
        self.q.write_text(f"{self.F}\n{self.G}\n")
        self.assertEqual(self.step([{"item": "i"}, {"error": "x"}]), ("done", 0, True))
        self.assertEqual(self.queued(), [self.G])
        self.assertEqual(self.step([{"item": "i"}]), ("done", 0, False))

    def test_budget_deferral_does_not_pause(self):
        self.q.write_text(f"{self.F}\n")
        self.assertEqual(self.step([{"deferred": "run time budget used", "budget": True}]), ("done", 0, False))
        self.assertEqual(self.queued(), [self.F])

    def test_tries_survive_a_new_claim_and_first_seen_stays(self):
        self.q.write_text(f"{self.F}\n")
        self.step([{"error": "x"}], now=1000)
        self.q.write_text(f"{self.G}\n")
        self.assertEqual(ic.claim(self.q, now=2000), {self.F: 1000, self.G: 2000})
        self.assertEqual(ic.tries(self.q), {self.F: 1})


class Main(unittest.TestCase):
    """--queue ends with ERROR_PAUSE while retries are left (the path unit restarts a finished run at once), exit 1 only for a dropped file."""
    F = f"{MEDIA}/tv/Show/Season 01/e1.mkv"

    def run_main(self, result):
        sleeps = []
        with tempfile.TemporaryDirectory() as d:
            q = pathlib.Path(d) / "queue"
            q.write_text(f"{self.F}\n")
            keep = (ic.QUEUE, ic.run, ic.live_deps, ic.pending_dirs, ic.track_cleanup_running, ic.time.sleep, ic.log)
            ic.QUEUE, ic.run, ic.live_deps = q, lambda paths, deps, deadline=None: [dict(result, path=p) for p in paths], lambda: None
            ic.pending_dirs, ic.track_cleanup_running, ic.time.sleep, ic.log = lambda: set(), lambda: False, sleeps.append, lambda r: 0
            try:
                rc = ic.main(["--queue"])
            finally:
                ic.QUEUE, ic.run, ic.live_deps, ic.pending_dirs, ic.track_cleanup_running, ic.time.sleep, ic.log = keep
        return rc, sleeps

    def test_lock_busy_pauses_and_exits_0(self):
        self.assertEqual(self.run_main({"deferred": "media lock busy, later"}), (0, [ic.ERROR_PAUSE]))

    def test_error_with_tries_left_pauses_and_exits_0(self):
        self.assertEqual(self.run_main({"error": "boom"}), (0, [ic.ERROR_PAUSE]))

    def test_clean_run_no_pause(self):
        self.assertEqual(self.run_main({"item": "i"}), (0, []))


class Step(unittest.TestCase):
    """One service run = one bounded step: one folder (a season, a film), at most MAX_FILES files; the path unit starts the next run while queue.work exists."""
    S1, S2 = f"{MEDIA}/tv/Show/Season 01", f"{MEDIA}/tv/Show/Season 02"

    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.q = pathlib.Path(self.d.name) / "queue"
        self.ran = []

    def tearDown(self):
        self.d.cleanup()

    def run_chain(self, paths):
        self.ran.append(list(paths))
        return [{"path": p} for p in paths]

    def step(self, now=1000, pending=(), cleaning=False):
        return ic.step(self.q, self.run_chain, now, set(pending), cleaning, report=lambda r: 0)

    def test_one_folder_per_run_the_rest_stays_queued(self):
        self.q.write_text(f"{self.S1}/e1.mkv\n{self.S2}/e1.mkv\n{self.S1}/e2.mkv\n")
        self.assertEqual(self.step()[0], "done")
        self.assertEqual(self.ran, [[f"{self.S1}/e1.mkv", f"{self.S1}/e2.mkv"]])
        self.assertEqual(list(ic.claim(self.q, now=2000)), [f"{self.S2}/e1.mkv"])
        self.assertEqual(self.step()[0], "done")
        self.assertEqual(self.step()[0], "empty")
        self.assertEqual(len(self.ran), 2)

    def test_at_most_max_files_per_run(self):
        self.q.write_text("".join(f"{self.S1}/e{i:02}.mkv\n" for i in range(ic.MAX_FILES + 3)))
        self.step()
        self.assertEqual(len(self.ran[0]), ic.MAX_FILES)
        self.assertEqual(len(ic.claim(self.q, now=2000)), 3)

    def test_held_folder_waits_ready_one_goes_first(self):
        self.q.write_text(f"{self.S1}/e1.mkv\n{self.S2}/e1.mkv\n")
        self.assertEqual(self.step(pending={self.S1})[0], "done")
        self.assertEqual(self.ran, [[f"{self.S2}/e1.mkv"]])
        self.assertEqual(self.step(now=1030, pending={self.S1}), ("held", [f"{self.S1}/e1.mkv"]))

    def test_a_crash_in_the_chain_leaves_the_files_queued(self):
        self.q.write_text(f"{self.S1}/e1.mkv\n")

        def boom(paths):
            raise RuntimeError("Jellyfin down")
        with self.assertRaises(RuntimeError):
            ic.step(self.q, boom, 1000, set(), False, report=lambda r: 0)
        self.assertEqual(list(ic.claim(self.q, now=2000)), [f"{self.S1}/e1.mkv"])

    def test_path_unit_restarts_while_work_is_left(self):
        unit = (ROOT / "systemd" / "import-chain.path").read_text()
        self.assertIn("PathExists=/srv/appdata/import-chain/queue\n", unit)
        self.assertIn("PathExists=/srv/appdata/import-chain/queue.work\n", unit)
        self.assertNotIn("PathChanged=", unit)

if __name__ == "__main__":
    unittest.main()
