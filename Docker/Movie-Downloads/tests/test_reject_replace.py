#!/usr/bin/env python3
"""Tests for scripts/reject-replace.py against a fake Radarr/Sonarr: new own reject formats replace the files they match (quality Unknown + search), once, capped per run."""
import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("reject_replace", ROOT / "scripts" / "reject-replace.py")
rr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rr)


def q(name):
    return {"quality": {"name": name}}


class Fake:
    def __init__(self, app, formats, files, test_film=False):
        self.app, self.formats, self.files, self.calls = app, formats, files, []
        self.test_film = test_film

    def __call__(self, method, path, query=None, body=None):
        self.calls.append((method, path, query, body))
        if path == "/customformat":
            return [{"name": n} for n in self.formats]
        if path == "/qualitydefinition":
            return [{"quality": {"id": 0, "name": "Unknown"}}]
        if path == "/movie":
            return [{"id": f["movieId"], "title": f"M{f['movieId']}", "year": 2000, "hasFile": True, "tmdbId": rr.lb.TEST_FILM if self.test_film else 100 + f["movieId"]} for f in self.files]
        if path.startswith("/moviefile?"):
            ids = {int(x.split("=")[1]) for x in path.split("?")[1].split("&")}
            return [f for f in self.files if f["movieId"] in ids]
        if path == "/series":
            return [{"id": 1, "title": "Westworld", "year": 2016}]
        if path == "/episodefile":
            return self.files
        if path == "/episode":
            return [{"id": 10 + f["id"], "episodeFileId": f["id"]} for f in self.files]
        return None

    def writes(self):
        return [c for c in self.calls if c[0] in ("PUT", "POST", "DELETE")]


def mf(i, cfs, quality="Bluray-2160p"):
    return {"id": 900 + i, "movieId": i, "path": f"/data/media/movies/M{i}/m.mkv", "quality": q(quality), "customFormats": [{"name": c} for c in cfs]}


class Run(unittest.TestCase):
    def state(self):
        return {"formats": {}, "queue": {}, "done": []}

    def test_first_run_replaces_matches_and_never_deletes(self):
        api = Fake("radarr", ["Bad Group: CSWEB", "HDR", "Hardcoded subs"], [mf(1, ["Bad Group: CSWEB", "HDR"]), mf(2, ["HDR"]), mf(3, ["Hardcoded subs"])])
        s = self.state()
        rr.run({"radarr": api}, s, 0)
        w = api.writes()
        self.assertEqual(w[0][1], "/moviefile/editor")
        self.assertEqual((w[0][3]["movieFileIds"], w[0][3]["quality"]["quality"]["name"]), ([901, 903], "Unknown"))
        self.assertEqual(w[1][3], {"name": "MoviesSearch", "movieIds": [1, 3]})
        self.assertFalse([c for c in w if c[0] == "DELETE" or "/history/failed" in c[1]])
        self.assertEqual(s["formats"]["radarr"], ["Bad Group: CSWEB", "Hardcoded subs"])

    def test_known_formats_do_nothing_and_a_new_one_acts_once(self):
        api = Fake("radarr", ["Bad Group: CSWEB"], [mf(1, ["Bad Group: CSWEB"])])
        s = self.state()
        s["formats"]["radarr"] = ["Bad Group: CSWEB"]
        rr.run({"radarr": api}, s, 0)
        self.assertEqual(api.writes(), [])
        api.formats = ["Bad Group: CSWEB", "Bad Group: NEW"]
        api.files = [mf(1, ["Bad Group: CSWEB"]), mf(2, ["Bad Group: NEW"])]
        rr.run({"radarr": api}, s, 0)
        self.assertEqual(api.writes()[0][3]["movieFileIds"], [902])
        n = len(api.writes())
        rr.run({"radarr": api}, s, 0)
        self.assertEqual(len(api.writes()), n)

    def test_cap_per_run_rest_next_run(self):
        api = Fake("radarr", ["Bad Group: X"], [mf(i, ["Bad Group: X"]) for i in range(1, 6)])
        s = self.state()
        rr.run({"radarr": api}, s, 0, limit=2)
        self.assertEqual(api.writes()[0][3]["movieFileIds"], [901, 902])
        rr.run({"radarr": api}, s, 0, limit=2)
        self.assertEqual(api.writes()[2][3]["movieFileIds"], [903, 904])
        self.assertEqual(s["queue"]["radarr"], [905])

    def test_already_unknown_and_test_film_are_skipped(self):
        api = Fake("radarr", ["Bad Group: X"], [mf(1, ["Bad Group: X"], quality="Unknown")])
        rr.run({"radarr": api}, self.state(), 0)
        self.assertEqual(api.writes(), [])
        api = Fake("radarr", ["Bad Group: X"], [mf(1, ["Bad Group: X"])], test_film=True)
        rr.run({"radarr": api}, self.state(), 0)
        self.assertEqual(api.writes(), [])

    def test_dry_run_changes_nothing(self):
        api = Fake("radarr", ["Bad Group: X"], [mf(1, ["Bad Group: X"])])
        s = self.state()
        lines = rr.run({"radarr": api}, s, 0, dry=True)
        self.assertEqual(api.writes(), [])
        self.assertTrue(any("dry run" in line for line in lines))
        self.assertEqual(s["formats"], {})

    def test_sonarr_searches_the_episodes_of_the_files(self):
        files = [{"id": 5, "path": "/data/media/tv/W/S01E01.mkv", "quality": q("WEBDL-2160p"), "customFormats": [{"name": "Bad Group: CSWEB"}]}]
        api = Fake("sonarr", ["Bad Group: CSWEB"], files)
        rr.run({"sonarr": api}, self.state(), 0)
        w = api.writes()
        self.assertEqual((w[0][1], w[0][3]["episodeFileIds"]), ("/episodefile/editor", [5]))
        self.assertEqual(w[1][3], {"name": "EpisodeSearch", "episodeIds": [15]})

    def test_only_own_reject_names(self):
        for n, hit in (("Bad Group: CSWEB", True), ("Hardcoded subs", True), ("Bad Dual Groups", False), ("LQ", False), ("Bad Group:", False)):
            self.assertEqual(bool(rr.OWN.match(n)), hit, n)


if __name__ == "__main__":
    unittest.main()
