#!/usr/bin/env python3
"""Tests for scripts/burnin-check.py: the frame detector on synthetic frames, the download path against a fake Radarr/Sonarr, the library run against fakes.
Real samples (root, docker; files in BC_REAL_HITS / BC_REAL_CLEAN, ':'-separated): sudo BC_REAL=1 BC_REAL_HITS=… BC_REAL_CLEAN=… python3 tests/test_burnin_check.py Real"""
import importlib.util
import json
import os
import pathlib
import random
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("burnin_check", ROOT / "scripts" / "burnin-check.py")
bc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bc)
W, H = bc.W, bc.H


def content(seed):
    """A moving picture: random grey blocks, different in every frame."""
    rnd = random.Random(seed)
    f = bytearray(W * H)
    for _ in range(60):
        x0, y0 = rnd.randrange(W), rnd.randrange(H)
        w, h, v = rnd.randrange(20, 160), rnd.randrange(10, 90), rnd.randrange(20, 140)
        for y in range(y0, min(H, y0 + h)):
            f[y * W + x0:y * W + min(W, x0 + w)] = bytes([v]) * (min(W, x0 + w) - x0)
    return f


def text(f, y0, x0, x1, fg=235, bg=10, rows=7):
    """Outlined bright strokes (a subtitle line): 2-pixel strokes with a dark gap, rows y0..y0+rows."""
    for y in range(y0, y0 + rows):
        for x in range(x0, x1):
            f[y * W + x] = fg if (x - x0) % 5 < 2 else bg


def logo(f, x0=420, y0=12):
    for y in range(y0, y0 + 14):
        for x in range(x0, x0 + 40):
            if (x - x0) % 6 < 3 and (y - y0) % 4 < 2:
                f[y * W + x] = 200


def bars(f, top=20):
    for y in list(range(top)) + list(range(H - top, H)):
        f[y * W:(y + 1) * W] = bytes(W)


def film(n=40, **kw):
    out = []
    for i in range(n):
        f = content(i)
        if kw.get("bars"):
            bars(f)
        if kw.get("pillar"):
            for y in range(H):
                f[y * W:y * W + 60] = bytes(60)
                f[y * W + W - 60:(y + 1) * W] = bytes(60)
        if kw.get("logo"):
            logo(f)
        if kw.get("subs") and i % 3 == 0:
            text(f, int(H * 0.88), 150, 330)
        if kw.get("sign") and i % 3 == 0:
            text(f, int(H * 0.88), 10, 120)
        if kw.get("cards") and i % 3 == 0:
            f[:] = bytes([200]) * (W * H)
            for y0 in range(40, H - 20, 20):
                text(f, y0, 100, 380, fg=200, bg=30, rows=8)
        out.append(bytes(f))
    return out


class Detector(unittest.TestCase):
    def test_clean_film(self):
        r = bc.analyse(film())
        self.assertEqual(r["verdict"], "clean", r)

    def test_static_corner_logo_is_a_hit(self):
        r = bc.analyse(film(logo=True))
        self.assertEqual(r["verdict"], "hit")
        self.assertEqual(r["logo"]["corner"], "top right")
        self.assertIsNone(r["subtitles"])

    def test_letterbox_and_pillarbox_lines_are_no_logo(self):
        for kw in ({"bars": True}, {"pillar": True}, {"bars": True, "pillar": True}):
            with self.subTest(**kw):
                self.assertEqual(bc.analyse(film(**kw))["verdict"], "clean")

    def test_subtitle_line_at_one_height_is_a_hit(self):
        r = bc.analyse(film(subs=True, bars=True))
        self.assertEqual(r["verdict"], "hit")
        self.assertIsNone(r["logo"])
        self.assertGreaterEqual(r["subtitles"]["frames"], bc.SUB_FRAMES)
        self.assertAlmostEqual(r["subtitles"]["row"], 0.88, delta=0.05)

    def test_off_centre_text_is_no_subtitle(self):
        self.assertEqual(bc.analyse(film(sign=True))["verdict"], "clean")

    def test_intertitle_cards_are_no_subtitles(self):
        self.assertEqual(bc.analyse(film(cards=True))["verdict"], "clean")

    def test_few_subtitle_frames_are_no_hit(self):
        fs = film()
        for i in range(bc.SUB_FRAMES - 1):
            f = bytearray(fs[i])
            text(f, int(H * 0.88), 150, 330)
            fs[i] = bytes(f)
        self.assertEqual(bc.analyse(fs)["verdict"], "clean")

    def test_black_or_missing_frames_are_an_error(self):
        r = bc.analyse([bytes(W * H)] * 30 + [None] * 10)
        self.assertEqual(r["verdict"], "error")

    def test_describe(self):
        self.assertEqual(bc.describe({"logo": {"corner": "top right"}, "subtitles": {"frames": 9}, "frames": 40}), "logo top right, burnt-in subtitles (9 of 40 frames)")


class FakeArr:
    def __init__(self, app, queue=(), imports=(), files=(), grabs=(), tmdb=1234, history=()):
        self.app, self.calls = app, []
        self.queue, self.imports, self.files, self.grabs, self.tmdb, self.history = list(queue), list(imports), list(files), list(grabs), tmdb, list(history)

    def __call__(self, method, path, query=None, body=None):
        self.calls.append((method, path, query, body))
        if method == "GET" and path == "/queue":
            return {"records": self.queue}
        if method == "GET" and path == "/history":
            if query.get("eventType") == 3:
                return {"records": self.imports}
            return {"records": [g for g in self.grabs if g["downloadId"] == query.get("downloadId")]}
        if method == "GET" and path.startswith(("/movie/", "/series/")):
            return {"id": int(path.rsplit("/", 1)[1]), "title": "Westworld" if self.app == "sonarr" else "Annie Hall", "year": 1977, "tmdbId": self.tmdb}
        if method == "GET" and path in ("/moviefile", "/episodefile"):
            return self.files
        if method == "GET" and path == "/qualitydefinition":
            return [{"quality": {"id": 0, "name": "Unknown"}}, {"quality": {"id": 19, "name": "Bluray-2160p"}}]
        if method == "GET" and path in ("/history/movie", "/history/series"):
            return self.history
        return None

    def did(self, method, prefix):
        return [c for c in self.calls if c[0] == method and c[1].startswith(prefix)]


HIT = {"verdict": "hit", "frames": 40, "logo": {"corner": "top right", "pixels": 300}, "subtitles": None}
CLEAN = {"verdict": "clean", "frames": 40, "logo": None, "subtitles": None}
LINE = {"at": "2026-11-30T01:00:00Z", "path": "/data/usenet/complete/movies/Annie.Hall/a.mkv", "verdict": "ok", "reasons": [], "notes": []}
NOW = 1796000000.0
NOON = 1796036400.0  # 2026-12-01 12:00 Europe/Zurich


def imported(app="radarr", dl="SABnzbd_1"):
    rec = {"downloadId": dl, "sourceTitle": "Annie.Hall.1977.2160p", "data": {"droppedPath": LINE["path"], "importedPath": "/data/media/movies/Annie Hall (1977)/a.mkv"}}
    rec.update({"movieId": 7} if app == "radarr" else {"seriesId": 3, "episodeId": 31})
    return rec


class Downloads(unittest.TestCase):
    def setUp(self):
        self.state = {"entries": [], "seen": {}, "pending": {}}
        self.checked = []

    def check(self, res):
        def c(path):
            self.checked.append(path)
            return res
        return c

    def test_clean_file_does_nothing(self):
        api = FakeArr("radarr", imports=[imported()])
        self.assertEqual(bc.handle({"radarr": api}, LINE, self.state, self.check(CLEAN), NOW), ("done", None))
        self.assertFalse(api.did("PUT", "/") or api.did("POST", "/") or api.did("DELETE", "/"))

    def test_hit_in_the_queue_is_removed_with_blocklist(self):
        api = FakeArr("radarr", queue=[{"id": 55, "movieId": 7, "downloadId": "SABnzbd_1", "title": "Annie.Hall", "outputPath": "/data/usenet/complete/movies/Annie.Hall"}])
        status, e = bc.handle({"radarr": api}, LINE, self.state, self.check(HIT), NOW, exists=lambda p: True)
        self.assertEqual(status, "done")
        self.assertEqual(self.checked, ["/srv/dlpool/usenet/complete/movies/Annie.Hall/a.mkv"])
        self.assertEqual(api.did("DELETE", "/queue/55")[0][2], {"removeFromClient": "true", "blocklist": "true", "skipRedownload": "false"})
        self.assertEqual((e["file"], e["blocked"], e["state"]), ("never imported", True, "searching"))

    def test_imported_hit_keeps_the_file_sets_unknown_blocklists_and_searches(self):
        api = FakeArr("radarr", imports=[imported()], files=[{"id": 900, "path": "/data/media/movies/Annie Hall (1977)/a.mkv"}],
                      grabs=[{"id": 4242, "eventType": "grabbed", "downloadId": "SABnzbd_1"}])
        status, e = bc.handle({"radarr": api}, LINE, self.state, self.check(HIT), NOW)
        self.assertEqual(self.checked, ["/srv/dlpool/media/movies/Annie Hall (1977)/a.mkv"])
        put = api.did("PUT", "/moviefile/editor")[0][3]
        self.assertEqual((put["movieFileIds"], put["quality"]["quality"]["name"]), ([900], "Unknown"))
        self.assertTrue(api.did("POST", "/history/failed/4242"))
        self.assertEqual(api.did("POST", "/command")[0][3], {"name": "MoviesSearch", "movieIds": [7]})
        self.assertFalse(api.did("DELETE", "/"))
        self.assertEqual((e["file"], e["blocked"], e["searched"], e["state"]), ("kept, quality Unknown", True, True, "searching"))

    def test_sonarr_imported_hit_searches_its_episodes(self):
        api = FakeArr("sonarr", imports=[imported("sonarr")], files=[{"id": 77, "path": "/data/media/movies/Annie Hall (1977)/a.mkv"}],
                      grabs=[{"id": 1, "eventType": "grabbed", "downloadId": "SABnzbd_1"}])
        _, e = bc.handle({"radarr": FakeArr("radarr"), "sonarr": api}, LINE, self.state, self.check(HIT), NOW)
        self.assertEqual(api.did("PUT", "/episodefile/editor")[0][3]["episodeFileIds"], [77])
        self.assertEqual(api.did("POST", "/command")[0][3], {"name": "EpisodeSearch", "episodeIds": [31]})
        self.assertEqual(e["episodes"], [31])

    def test_dry_run_and_log_change_nothing(self):
        for kw in ({"dry": True}, {"action": "log"}):
            with self.subTest(**kw):
                api = FakeArr("radarr", imports=[imported()], files=[{"id": 900, "path": "/data/media/movies/Annie Hall (1977)/a.mkv"}],
                              grabs=[{"id": 4242, "eventType": "grabbed", "downloadId": "SABnzbd_1"}])
                _, e = bc.handle({"radarr": api}, LINE, self.state, self.check(HIT), NOW, **kw)
                self.assertFalse(api.did("PUT", "/") or api.did("POST", "/") or api.did("DELETE", "/"))
                self.assertFalse(e["acted"])

    def test_test_film_and_hand_imports_are_kept(self):
        api = FakeArr("radarr", imports=[imported()], tmdb=bc.lb.TEST_FILM)
        _, e = bc.handle({"radarr": api}, LINE, self.state, self.check(HIT), NOW)
        self.assertEqual(e["note"], "test film: kept")
        api = FakeArr("radarr", imports=[imported(dl=None)])
        _, e = bc.handle({"radarr": api}, LINE, self.state, self.check(HIT), NOW)
        self.assertIn("by hand", e["note"])
        self.assertFalse(api.did("PUT", "/") or api.did("POST", "/"))

    def test_after_three_hits_the_file_is_kept(self):
        key = "movie/1234"
        self.state["entries"] = [{"key": key, "acted": True, "at": bc.lb.ts(NOW - 3600)}] * bc.MAX_TRIES
        api = FakeArr("radarr", imports=[imported()], files=[{"id": 900, "path": "/data/media/movies/Annie Hall (1977)/a.mkv"}])
        _, e = bc.handle({"radarr": api}, LINE, self.state, self.check(HIT), NOW)
        self.assertEqual(e["state"], "kept")
        self.assertFalse(api.did("PUT", "/") or api.did("POST", "/"))

    def test_unknown_download_waits_then_gives_up(self):
        api = FakeArr("radarr")
        self.assertEqual(bc.handle({"radarr": api}, LINE, self.state, self.check(HIT), NOW)[0], "pending")
        self.assertEqual(bc.handle({"radarr": api}, LINE, self.state, self.check(HIT), NOW + 25 * 3600)[0], "done")
        self.assertEqual(self.checked, [])

    def test_phone_downloads_broken_files_and_upscales_are_skipped(self):
        api = FakeArr("radarr", imports=[imported()])
        for x in (dict(LINE, path=bc.qb.PHONE_DIR + "x/a.mkv"), dict(LINE, verdict="broken"), dict(LINE, path="/data/media/m/A - 2160p upscale.mkv")):
            self.assertEqual(bc.handle({"radarr": api}, x, self.state, self.check(HIT), NOW), ("done", None))
        self.assertEqual(self.checked, [])


    def test_sample_files_are_skipped(self):
        # Psycho-Pass 2026-12-17: the 1-minute sample of ANiHLS S01E02 was a hit (6 of 36 frames), the release blocklisted although its episode file was clean
        api = FakeArr("radarr", imports=[imported()])
        for name in ("anihls-psy.s01e02.1080p.bluray-sample.mkv", "Sample/a.mkv", "a.sample.mkv"):
            self.assertEqual(bc.handle({"radarr": api}, dict(LINE, path="/data/usenet/complete/tv/X/" + name), self.state, self.check(HIT), NOW), ("done", None))
        self.assertEqual(self.checked, [])

    def test_sample_only_by_the_usual_clip_names(self):
        base = "/data/usenet/complete/movies/X/"
        for name in ("a-sample.mkv", "a.Sample.mkv", "a sample.mkv", "sample.mkv", "Sample/a.mkv", "Samples/a.mkv"):
            self.assertTrue(bc.is_sample(base + name), name)
        for name in ("The Sample Man (2020).mkv", "The Sample Man (2020)/The Sample Man (2020).mkv", "Sample Man/a.mkv", "Sample/Extras/a.mkv", "sampler.mkv", "a-samples.mkv"):
            self.assertFalse(bc.is_sample(base + name), name)

    def test_a_title_with_sample_in_its_name_is_checked(self):
        path = "/data/usenet/complete/movies/The Sample Man (2020)/The Sample Man (2020).mkv"
        rec = imported()
        rec["data"] = dict(rec["data"], droppedPath=path)
        bc.handle({"radarr": FakeArr("radarr", imports=[rec])}, dict(LINE, path=path), self.state, self.check(HIT), NOW)
        self.assertEqual(len(self.checked), 1)


class FollowUp(unittest.TestCase):
    def entry(self, **kw):
        e = {"at": bc.lb.ts(NOON - 3600), "app": "radarr", "arrId": 7, "title": "Annie Hall", "found": "logo top right", "downloadId": "SABnzbd_1", "episodes": [],
             "state": "searching", "acted": True}
        e.update(kw)
        return e

    def test_new_grab_means_replacing(self):
        api = FakeArr("radarr", history=[{"date": bc.lb.ts(NOON - 60), "downloadId": "SABnzbd_2", "sourceTitle": "Annie.Hall.1977.1080p"}])
        state = {"entries": [self.entry()]}
        sent = []
        bc.follow_up({"radarr": api}, state, NOON, sent.append)
        self.assertEqual(state["entries"][0]["state"], "replacing")
        self.assertEqual(sent, [])

    def test_no_grab_after_a_day_is_kept_and_told_once_outside_quiet_hours(self):
        api = FakeArr("radarr", history=[{"date": bc.lb.ts(NOON - 30 * 3600), "downloadId": "SABnzbd_1"}])
        state = {"entries": [self.entry(at=bc.lb.ts(NOON - 40 * 3600))]}
        sent = []
        send = lambda t: sent.append(t) or True
        bc.follow_up({"radarr": api}, state, NOON - 13 * 3600, send)  # 23:00, quiet
        self.assertEqual((state["entries"][0]["state"], sent), ("kept", []))
        bc.follow_up({"radarr": api}, state, NOON, send)
        bc.follow_up({"radarr": api}, state, NOON + 60, send)
        self.assertEqual(len(sent), 1)
        self.assertIn("Annie Hall", sent[0])
        self.assertLess(len(sent[0]), 200)


class Run(unittest.TestCase):
    def test_first_run_marks_earlier_results_as_seen(self):
        with tempfile.TemporaryDirectory() as d:
            results = pathlib.Path(d, "quality-results.jsonl")
            results.write_text(json.dumps(LINE) + "\n")
            calls = []
            check = lambda p: calls.append(p) or HIT
            api = FakeArr("radarr", imports=[imported()])
            bc.run({"radarr": api}, check, results, pathlib.Path(d, "s.json"), NOW, lambda t: True)
            self.assertEqual(calls, [])
            results.write_text(json.dumps(LINE) + "\n" + json.dumps(dict(LINE, at="2026-11-30T02:00:00Z")) + "\n")
            bc.run({"radarr": api}, check, results, pathlib.Path(d, "s.json"), NOW + 60, lambda t: True)
            self.assertEqual(len(calls), 1)

    def test_results_are_read_once_and_state_saved(self):
        with tempfile.TemporaryDirectory() as d:
            results = pathlib.Path(d, "quality-results.jsonl")
            results.write_text(json.dumps(LINE) + "\n")
            pathlib.Path(d, "s.json").write_text("{}")
            api = FakeArr("radarr", imports=[imported()], files=[{"id": 900, "path": "/data/media/movies/Annie Hall (1977)/a.mkv"}],
                          grabs=[{"id": 4242, "eventType": "grabbed", "downloadId": "SABnzbd_1"}])
            calls = []
            check = lambda p: calls.append(p) or HIT
            bc.run({"radarr": api}, check, results, pathlib.Path(d, "s.json"), NOW, lambda t: True)
            bc.run({"radarr": api}, check, results, pathlib.Path(d, "s.json"), NOW + 60, lambda t: True)
            self.assertEqual(len(calls), 1)
            saved = json.loads(pathlib.Path(d, "s.json").read_text())
            self.assertEqual(saved["entries"][0]["state"], "searching")

    def test_dry_run_saves_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            results = pathlib.Path(d, "quality-results.jsonl")
            results.write_text(json.dumps(LINE) + "\n")
            pathlib.Path(d, "s.json").write_text("{}")
            api = FakeArr("radarr", imports=[imported()])
            bc.run({"radarr": api}, lambda p: HIT, results, pathlib.Path(d, "s.json"), NOW, lambda t: True, dry=True)
            self.assertEqual(pathlib.Path(d, "s.json").read_text(), "{}")


class Library(unittest.TestCase):
    def test_report_only_resumable_hdd_last(self):
        with tempfile.TemporaryDirectory() as d:
            for b, name in (("ssd-hot", "movies/B (2001)/b.mkv"), ("hdd-cold", "movies/A (2000)/a.mkv"), ("ssd-hot", "movies/C (2002)/C - 2160p upscale.mkv")):
                p = pathlib.Path(d, b, "media", name)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"x")
            seen = []
            check = lambda path: seen.append(path) or (HIT if path.endswith("b.mkv") else CLEAN)
            deps = bc.lc.Deps([os.path.join(d, "ssd-hot"), os.path.join(d, "hdd-cold")], pathlib.Path(d, "lib.json"), check, lambda: [], lambda: NOON, lambda s: None, {})
            state = bc.library_run(deps, events=pathlib.Path(d, "events"))
            self.assertEqual(seen, ["/data/media/movies/B (2001)/b.mkv", "/data/media/movies/A (2000)/a.mkv"])
            self.assertEqual(state["run"]["state"], "done")
            self.assertEqual(state["files"]["/data/media/movies/B (2001)/b.mkv"]["verdict"], "hit")
            bc.library_run(deps, events=pathlib.Path(d, "events"))
            self.assertEqual(len(seen), 2)
            state["files"]["/data/media/movies/A (2000)/a.mkv"]["verdict"] = "error"
            bc.lc.save(deps.state, state)
            deps = deps._replace(check=lambda path: seen.append(path) or CLEAN)
            self.assertEqual(bc.library_run(deps, events=pathlib.Path(d, "events"))["files"]["/data/media/movies/A (2000)/a.mkv"]["verdict"], "clean")
            self.assertEqual(len(seen), 3)


class LibraryEvents(unittest.TestCase):
    """New hits (never seen as a hit before) go to the digest as event files; the same hit again, clean files and unreadable ones do not."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        for name in ("movies/Film A (2001)/a.mkv", "tv/Series (2010)/Season 1/Series (2010) - S01E02 - Pilot.mkv", "movies/Clean (2002)/c.mkv"):
            p = pathlib.Path(d, "ssd-hot", "media", name)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")
        self.events = pathlib.Path(d, "events")
        self.results = {"a.mkv": {"verdict": "hit", "frames": 40, "logo": None, "subtitles": {"frames": 9}}, "Pilot.mkv": HIT, "c.mkv": CLEAN}

    def tearDown(self):
        self.tmp.cleanup()

    def run_library(self, results=None):
        res = results or self.results
        check = lambda path: next(v for k, v in res.items() if path.endswith(k))
        deps = bc.lc.Deps([os.path.join(self.tmp.name, "ssd-hot")], pathlib.Path(self.tmp.name, "lib.json"), check, lambda: [], lambda: NOON, lambda s: None, {})
        return bc.library_run(deps, events=self.events)

    def written(self):
        return sorted((json.loads(f.read_text()) for f in self.events.glob("*.json")), key=lambda e: e["title"])

    def test_new_hits_write_one_event_each(self):
        self.run_library()
        evs = self.written()
        self.assertEqual([(e["kind"], e["app"], e["title"]) for e in evs],
                         [("burnin_hit", "burnin-check", "Film A subtitles"), ("burnin_hit", "burnin-check", "Series S01E02 logo")])
        self.assertEqual(list(self.events.glob("*.tmp")), [])

    def test_the_same_hit_is_not_new_again(self):
        self.run_library()
        for f in self.events.glob("*.json"):
            f.unlink()
        st = bc.lc.load(pathlib.Path(self.tmp.name, "lib.json"))
        for e in st["files"].values():
            e["mtime"] += 1
        bc.lc.save(pathlib.Path(self.tmp.name, "lib.json"), st)
        self.run_library()
        self.assertEqual(self.written(), [])

    def test_a_clean_file_that_turns_into_a_hit_is_new(self):
        self.run_library({"a.mkv": CLEAN, "Pilot.mkv": CLEAN, "c.mkv": CLEAN})
        self.assertEqual(self.written(), [])
        st = bc.lc.load(pathlib.Path(self.tmp.name, "lib.json"))
        for e in st["files"].values():
            e["mtime"] += 1
        bc.lc.save(pathlib.Path(self.tmp.name, "lib.json"), st)
        self.run_library()
        self.assertEqual(len(self.written()), 2)

    def test_event_dir_belongs_to_the_state_dir_owner(self):
        self.run_library()
        self.assertEqual(self.events.stat().st_uid, self.events.parent.stat().st_uid)


class FakeLib(FakeArr):
    """Library lookups on top of FakeArr: movies or series, episodes, files, import history."""

    def __init__(self, app, titles=(), episodes=(), imports=(), **kw):
        super().__init__(app, **kw)
        self.titles, self.episodes, self.import_history = list(titles), list(episodes), list(imports)

    def __call__(self, method, path, query=None, body=None):
        if method == "GET" and path in ("/movie", "/series"):
            self.calls.append((method, path, query, body))
            return self.titles
        if method == "GET" and path == "/episode":
            self.calls.append((method, path, query, body))
            return [e for e in self.episodes if e["seriesId"] == query["seriesId"]]
        if method == "GET" and path in ("/history/movie", "/history/series") and (query or {}).get("eventType") == "downloadFolderImported":
            self.calls.append((method, path, query, body))
            return self.import_history
        return super().__call__(method, path, query, body)


FILM = "/data/media/movies/Nouvelle Vague (2025)/Nouvelle.Vague.2025.mkv"
EPFILE = "/data/media/tv/The Magicians (2015)/Season 5/The.Magicians.S05E12.mkv"


def movie(i, title, year, path=None, tmdb=900):
    m = {"id": i, "title": title, "year": year, "tmdbId": tmdb + i, "hasFile": bool(path)}
    if path:
        m["movieFile"] = {"id": 100 + i, "path": path, "quality": {"quality": {"name": "Bluray-2160p"}}}
    return m


def radarr(*movies, **kw):
    return FakeLib("radarr", titles=movies, imports=[{"eventType": "downloadFolderImported", "downloadId": "SABnzbd_9", "data": {"importedPath": FILM}}],
                   grabs=[{"id": 4242, "eventType": "grabbed", "downloadId": "SABnzbd_9"}], **kw)


def sonarr(**kw):
    return FakeLib("sonarr", titles=[{"id": 3, "title": "The Magicians", "year": 2015, "tmdbId": 5}, {"id": 4, "title": "Westworld", "year": 2016, "tmdbId": 6}],
                   episodes=[{"id": 31, "seriesId": 3, "seasonNumber": 5, "episodeNumber": 12, "episodeFileId": 77}, {"id": 32, "seriesId": 3, "seasonNumber": 5, "episodeNumber": 13, "episodeFileId": 0}],
                   files=[{"id": 77, "path": EPFILE, "quality": {"quality": {"name": "WEBDL-1080p"}}}],
                   imports=[{"eventType": "downloadFolderImported", "episodeId": 31, "downloadId": "SABnzbd_8", "data": {"importedPath": EPFILE}}],
                   grabs=[{"id": 4343, "eventType": "grabbed", "downloadId": "SABnzbd_8"}], **kw)


class Mark(unittest.TestCase):
    def setUp(self):
        self.state = {"entries": [], "seen": {}, "pending": {}}
        self.film = movie(7, "Nouvelle Vague", 2025, FILM)
        self.apis = {"radarr": radarr(self.film, movie(8, "Dune", 1984, "/data/media/movies/Dune (1984)/d.mkv"), movie(9, "Dune", 2021, "/data/media/movies/Dune (2021)/d.mkv")), "sonarr": sonarr()}

    def changed(self):
        return any(a.did("PUT", "/") or a.did("POST", "/command") or a.did("POST", "/history/failed") for a in self.apis.values())

    def test_film_by_title_is_set_to_unknown_blocklisted_and_searched(self):
        lines = bc.mark(self.apis, "Nouvelle Vague (2025)", self.state, NOW)
        radarr_api = self.apis["radarr"]
        put = radarr_api.did("PUT", "/moviefile/editor")[0][3]
        self.assertEqual((put["movieFileIds"], put["quality"]["quality"]["name"]), ([107], "Unknown"))
        self.assertTrue(radarr_api.did("POST", "/history/failed/4242"))
        self.assertEqual(radarr_api.did("POST", "/command")[0][3], {"name": "MoviesSearch", "movieIds": [7]})
        self.assertFalse(radarr_api.did("DELETE", "/"))
        self.assertIn("Nouvelle.Vague.2025.mkv", lines[0])
        e = self.state["entries"][0]
        self.assertEqual((e["app"], e["title"], e["state"], e["found"], e["downloadId"], e["acted"]), ("radarr", "Nouvelle Vague", "searching", "marked by hand", "SABnzbd_9", True))

    def test_title_without_year_and_in_any_case(self):
        bc.mark(self.apis, "nouvelle vague", self.state, NOW)
        self.assertTrue(self.apis["radarr"].did("PUT", "/moviefile/editor"))

    def test_file_path_in_the_app_the_host_or_by_name(self):
        for q in (FILM, FILM.replace("/data", "/srv/dlpool"), "Nouvelle.Vague.2025.mkv"):
            with self.subTest(q=q):
                self.apis["radarr"].calls.clear()
                bc.mark(self.apis, q, {"entries": [], "seen": {}, "pending": {}}, NOW)
                self.assertEqual(self.apis["radarr"].did("PUT", "/moviefile/editor")[0][3]["movieFileIds"], [107])

    def test_episode_by_show_and_number(self):
        lines = bc.mark(self.apis, "The Magicians S05E12", self.state, NOW)
        sonarr_api = self.apis["sonarr"]
        self.assertEqual(sonarr_api.did("PUT", "/episodefile/editor")[0][3]["episodeFileIds"], [77])
        self.assertEqual(sonarr_api.did("POST", "/command")[0][3], {"name": "EpisodeSearch", "episodeIds": [31]})
        self.assertTrue(sonarr_api.did("POST", "/history/failed/4343"))
        self.assertIn("S05E12", lines[0])
        self.assertEqual(self.state["entries"][0]["episodes"], [31])
        self.assertFalse(self.apis["radarr"].did("PUT", "/"))

    def test_episode_file_path(self):
        bc.mark(self.apis, EPFILE, self.state, NOW)
        self.assertEqual(self.apis["sonarr"].did("PUT", "/episodefile/editor")[0][3]["episodeFileIds"], [77])
        self.assertEqual(self.apis["sonarr"].did("POST", "/command")[0][3]["episodeIds"], [31])

    def test_no_match_is_a_clear_error_and_changes_nothing(self):
        for q in ("Nothing Here", "The Magicians S09E01", "The Magicians S05E13", "Dune (1999)"):
            with self.subTest(q=q), self.assertRaises(bc.MarkError) as c:
                bc.mark(self.apis, q, self.state, NOW)
            self.assertIn("no", str(c.exception).lower())
        self.assertFalse(self.changed())
        self.assertEqual(self.state["entries"], [])

    def test_several_matches_are_listed_and_refused(self):
        with self.assertRaises(bc.MarkError) as c:
            bc.mark(self.apis, "Dune", self.state, NOW)
        self.assertIn("Dune (1984)", str(c.exception))
        self.assertIn("Dune (2021)", str(c.exception))
        self.assertFalse(self.changed())
        bc.mark(self.apis, "Dune (2021)", self.state, NOW)
        self.assertEqual(self.apis["radarr"].did("PUT", "/moviefile/editor")[0][3]["movieFileIds"], [109])

    def test_a_series_name_alone_is_not_a_title(self):
        with self.assertRaises(bc.MarkError) as c:
            bc.mark(self.apis, "The Magicians", self.state, NOW)
        self.assertIn("S01E02", str(c.exception))
        self.assertFalse(self.changed())

    def test_dry_run_names_the_target_and_changes_nothing(self):
        lines = bc.mark(self.apis, "Nouvelle Vague (2025)", self.state, NOW, dry=True)
        self.assertIn("Nouvelle.Vague.2025.mkv", lines[0])
        self.assertIn("dry run", lines[0])
        self.assertFalse(self.changed())
        self.assertEqual(self.state["entries"], [])

    def test_the_test_film_is_never_marked(self):
        self.apis["radarr"].titles.append(dict(movie(5, "Nosferatu", 1922, "/data/media/movies/Nosferatu (1922)/n.mkv"), tmdbId=bc.lb.TEST_FILM))
        with self.assertRaises(bc.MarkError):
            bc.mark(self.apis, "Nosferatu", self.state, NOW)
        self.assertFalse(self.changed())

    def test_no_grab_record_still_marks_and_says_so(self):
        self.apis["radarr"].import_history = []
        lines = bc.mark(self.apis, "Nouvelle Vague (2025)", self.state, NOW)
        self.assertTrue(self.apis["radarr"].did("PUT", "/moviefile/editor"))
        self.assertFalse(self.apis["radarr"].did("POST", "/history/failed"))
        self.assertIn("not blocklisted", lines[0])

    def test_command_saves_the_state_only_for_a_real_run(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d, "s.json")
            self.assertEqual(bc.mark_command(self.apis, ["Nouvelle Vague (2025)", "--dry-run"], p, NOW), 0)
            self.assertFalse(p.exists())
            self.assertEqual(bc.mark_command(self.apis, ["Nouvelle Vague (2025)"], p, NOW), 0)
            self.assertEqual(json.loads(p.read_text())["entries"][0]["title"], "Nouvelle Vague")

    def test_command_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d, "s.json")
            self.assertEqual(bc.mark_command(self.apis, ["Nothing Here"], p, NOW), 1)
            self.assertEqual(bc.mark_command(self.apis, ["Dune"], p, NOW), 1)
            self.assertEqual(bc.mark_command(self.apis, [], p, NOW), 2)
            self.assertEqual(bc.mark_command(self.apis, ["a", "b"], p, NOW), 2)
            self.assertFalse(p.exists())

    def test_help_and_usage_name_mark_and_need_no_root(self):
        self.assertIn("mark <title|file>", bc.__doc__)
        self.assertEqual(bc.main(["mark"]), 2)


@unittest.skipUnless(os.environ.get("BC_REAL"), "real samples: BC_REAL=1 (root, docker)")
class Real(unittest.TestCase):
    def test_real_samples(self):
        s = bc.Sampler("burnin-check-test")
        s.start()
        try:
            for f in filter(None, os.environ.get("BC_REAL_HITS", "").split(":")):
                with self.subTest(hit=f):
                    self.assertEqual(s.check(f)["verdict"], "hit")
            for f in filter(None, os.environ.get("BC_REAL_CLEAN", "").split(":")):
                with self.subTest(clean=f):
                    self.assertEqual(s.check(f)["verdict"], "clean")
        finally:
            s.stop()


if __name__ == "__main__":
    unittest.main()
