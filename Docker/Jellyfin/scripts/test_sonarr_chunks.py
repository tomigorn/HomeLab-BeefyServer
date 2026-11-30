import datetime
import importlib.util
import io
import json
import pathlib
import tempfile
import unittest
import urllib.error

_spec = importlib.util.spec_from_file_location("sonarr_chunks", pathlib.Path(__file__).with_name("sonarr-chunks.py"))
sc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sc)

NOW = datetime.datetime(2026, 11, 30, 14, 0, tzinfo=datetime.timezone.utc)
BIG = {"kind": "tv", "tmdb": 37854, "season": 21, "title": "One Piece", "res": "1080p", "ref": "tv/37854/s21", "seasons": [[1, 61], [2, 16], [21, 197]], "tvdb": 81797, "anime": True}
DRAMA = {"kind": "tv", "tmdb": 500, "season": 1, "title": "Long Drama", "res": "1080p", "ref": "tv/500/s1", "seasons": [[1, 40]], "tvdb": 5000, "anime": False}
SETTINGS = [{"isDefault": True, "is4k": False, "activeProfileId": 7, "activeDirectory": "/data/media/tv", "activeAnimeProfileId": 9, "activeAnimeDirectory": "/data/media/anime",
             "enableSeasonFolders": True, "tags": [], "animeTags": [4], "seriesType": "standard", "animeSeriesType": "anime"},
            {"isDefault": False, "is4k": True, "activeProfileId": 99, "activeDirectory": "/x"}]


class FakeSonarr:
    def __init__(self):
        self.series = []
        self.episodes = {}
        self.calls = []
        self.tags = [{"id": 2, "label": "audio-german"}, {"id": 5, "label": "download-now"}]
        self.empty_polls = 0
        self.add_polls = 0
        self.fail = None

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if self.fail and self.fail[0] == method and path.startswith(self.fail[1]):
            raise urllib.error.HTTPError(path, 500, "boom", {}, io.BytesIO(b""))
        if method == "GET" and path.startswith("/series?tvdbId="):
            tvdb = int(path.split("=")[1])
            return [s for s in self.series if s["tvdbId"] == tvdb]
        if method == "GET" and path.startswith("/series/lookup?term=tvdb:"):
            tvdb = int(path.split(":")[1])
            return [{"title": "One Piece" if tvdb == 81797 else "Long Drama", "tvdbId": tvdb, "seasons": [{"seasonNumber": n, "monitored": True} for n in (0, 1, 2, 21)], "images": []}]
        if method == "POST" and path == "/series":
            s = dict(body, id=40 + len(self.series))
            if (body.get("addOptions") or {}).get("monitor") == "none":
                s["monitored"] = False
            self.series.append(s)
            self.episodes.setdefault(s["id"], [])
            return s
        if method == "GET" and path.startswith("/series/") and path[8:].isdigit():
            s = next(x for x in self.series if x["id"] == int(path[8:]))
            if self.add_polls:
                self.add_polls -= 1
            else:
                s.pop("addOptions", None)
            return dict(s)
        if method == "PUT" and path.startswith("/series/"):
            sid = int(path.split("/")[2].split("?")[0])
            s = next(x for x in self.series if x["id"] == sid)
            s.update(body)
            return s
        if method == "GET" and path == "/tag":
            return self.tags
        if method == "GET" and path.startswith("/episode?seriesId="):
            q = dict(p.split("=") for p in path.split("?")[1].split("&"))
            if self.empty_polls:
                self.empty_polls -= 1
                return []
            return [e for e in self.episodes.get(int(q["seriesId"]), []) if e["seasonNumber"] == int(q["seasonNumber"])]
        if method == "PUT" and path == "/episode/monitor":
            for eps in self.episodes.values():
                for e in eps:
                    if e["id"] in body["episodeIds"]:
                        e["monitored"] = body["monitored"]
            return []
        if method == "POST" and path == "/command":
            return {"id": 1, "name": body["name"]}
        raise AssertionError((method, path))

    def add_episodes(self, sid, season, n, have=()):
        self.episodes.setdefault(sid, []).extend({"id": sid * 10000 + season * 1000 + i, "seasonNumber": season, "episodeNumber": i, "hasFile": i in have, "monitored": False}
                                                 for i in range(1, n + 1))


class Job(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = pathlib.Path(self.tmp.name)
        self.queue = d / "queue"
        self.queue.mkdir()
        self.allow = d / "allow.json"
        self.allow.write_text(json.dumps({"updated": NOW.isoformat(), "entries": {"tok-big": BIG, "tok-drama": DRAMA}}))
        self.state = d / "chunks.json"
        self.sonarr = FakeSonarr()
        self.out = io.StringIO()
        self.n = 0

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, rec, name=None):
        self.n += 1
        full = dict({"entry": "tok-big", "season": 1, "chunk": 0, "mode": "night", "ref": "tv/37854/s1/c0", "user": "jane", "userId": "u1", "at": NOW.isoformat()}, **rec) if isinstance(rec, dict) else rec
        (self.queue / (name or f"17000000000{self.n:02d}-{self.n:012x}.json")).write_text(json.dumps(full) if isinstance(rec, dict) else rec)

    def run_job(self, argv=(), sonarr_ready=None):
        def sonarr(method, path, body=None):
            got = self.sonarr(method, path, body)
            if method == "POST" and path == "/series" and sonarr_ready:
                sonarr_ready(got)
            return got
        return sc.main(list(argv), sonarr=sonarr, settings=lambda: SETTINGS, queue=self.queue, allow_file=self.allow, state_file=self.state,
                       out=self.out, sleep=lambda s: None, now=lambda: NOW)

    def chunks(self):
        return json.loads(self.state.read_text())["chunks"]

    def writes(self):
        return [c for c in self.sonarr.calls if c[0] != "GET"]

    def test_new_anime_series_added_like_seerr_nothing_else_monitored_then_the_chunk_searched(self):
        self.put({"season": 1, "chunk": 1, "ref": "tv/37854/s1/c1"})
        self.assertEqual(self.run_job(sonarr_ready=lambda s: self.sonarr.add_episodes(s["id"], 1, 61, have={30})), 0)
        add = self.writes()[0]
        self.assertEqual(add[:2], ("POST", "/series"))
        body = add[2]
        self.assertEqual({k: body[k] for k in ("tvdbId", "qualityProfileId", "rootFolderPath", "seriesType", "seasonFolder", "monitored", "monitorNewItems", "tags")},
                         {"tvdbId": 81797, "qualityProfileId": 9, "rootFolderPath": "/data/media/anime", "seriesType": "anime", "seasonFolder": True, "monitored": True, "monitorNewItems": "none", "tags": [4]})
        self.assertEqual(body["addOptions"], {"monitor": "none", "searchForMissingEpisodes": False, "searchForCutoffUnmetEpisodes": False, "ignoreEpisodesWithFiles": True})
        self.assertTrue(all(not s["monitored"] for s in body["seasons"]))
        ids = list(range(40 * 10000 + 1000 + 26, 40 * 10000 + 1000 + 51))
        # Sonarr unmonitors a series added with monitor none: monitored again once the add is done, seasons stay unmonitored
        put = self.writes()[1]
        self.assertEqual((put[:2], put[2]["monitored"], put[2]["monitorNewItems"], [x["monitored"] for x in put[2]["seasons"]]), (("PUT", "/series/40"), True, "none", [False] * 4))
        self.assertEqual(self.writes()[2:], [("PUT", "/episode/monitor", {"episodeIds": ids, "monitored": True}),
                                             ("POST", "/command", {"name": "EpisodeSearch", "episodeIds": [i for i in ids if i != 401030]})])
        c = self.chunks()["tv/37854/s1/c1"]
        self.assertEqual((c["state"], c["series"], c["episodes"], c["files"], c["from"], c["to"]), ("requested", 40, 25, 1, 26, 50))
        self.assertEqual(list(self.queue.iterdir()), [])
        self.assertIn("tv/37854/s1/c1 One Piece S01E26-E50: requested, 24 searched", self.out.getvalue())

    def test_standard_series_uses_the_standard_profile_and_download_now_adds_the_tag(self):
        self.put({"entry": "tok-drama", "season": 1, "chunk": 1, "ref": "tv/500/s1/c1", "mode": "now"})
        self.run_job(sonarr_ready=lambda s: self.sonarr.add_episodes(s["id"], 1, 40))
        body = self.writes()[0][2]
        self.assertEqual((body["qualityProfileId"], body["rootFolderPath"], body["seriesType"], body["tags"]), (7, "/data/media/tv", "standard", [5]))
        # the last chunk is shorter: 26-40
        self.assertEqual(len(self.writes()[2][2]["episodeIds"]), 15)

    def test_existing_series_keeps_its_settings_only_the_chunk_is_monitored(self):
        self.sonarr.series.append({"id": 7, "tvdbId": 81797, "title": "One Piece", "monitored": True, "tags": [2], "qualityProfileId": 1})
        self.sonarr.add_episodes(7, 1, 61)
        self.put({"mode": "now"})
        self.run_job()
        self.assertEqual([c[:2] for c in self.writes()], [("PUT", "/series/7"), ("PUT", "/episode/monitor"), ("POST", "/command")])
        self.assertEqual((self.writes()[0][2]["tags"], self.writes()[0][2]["qualityProfileId"]), ([2, 5], 1))
        self.sonarr.calls.clear()
        self.put({"chunk": 2, "ref": "tv/37854/s1/c2"})
        self.run_job()
        self.assertEqual([c[:2] for c in self.writes()], [("PUT", "/episode/monitor"), ("POST", "/command")])

    def test_a_series_seerr_added_or_left_unmonitored_is_never_changed_only_the_part_monitored(self):
        seerr = {"id": 7, "tvdbId": 81797, "title": "One Piece", "monitored": True, "monitorNewItems": "all", "tags": [2], "qualityProfileId": 1,
                 "seasons": [{"seasonNumber": 1, "monitored": True}, {"seasonNumber": 2, "monitored": False}]}
        self.sonarr.series.append(seerr)
        self.sonarr.add_episodes(7, 1, 61)
        for e in self.sonarr.episodes[7][:30]:
            e["monitored"] = True
        self.put({"chunk": 2, "ref": "tv/37854/s1/c2"})
        self.run_job()
        self.assertEqual([c[:2] for c in self.writes()], [("PUT", "/episode/monitor"), ("POST", "/command")])
        self.assertEqual(self.writes()[0][2]["monitored"], True)
        self.assertEqual(sum(e["monitored"] for e in self.sonarr.episodes[7]), 30 + 11)
        unmon = {"id": 8, "tvdbId": 5000, "title": "Long Drama", "monitored": False, "tags": []}
        self.sonarr.series.append(unmon)
        self.sonarr.add_episodes(8, 1, 40)
        self.sonarr.calls.clear()
        self.put({"entry": "tok-drama", "season": 1, "chunk": 0, "ref": "tv/500/s1/c0"})
        self.run_job()
        self.assertEqual([c[:2] for c in self.writes()], [("PUT", "/episode/monitor"), ("POST", "/command")])
        self.assertFalse(unmon["monitored"])

    def test_the_part_is_monitored_only_after_sonarr_finished_the_add(self):
        # Sonarr applies addOptions.monitor (none = every episode unmonitored) after its first refresh; monitoring before that would be undone
        self.sonarr.add_polls = 2
        self.put({})
        self.run_job(sonarr_ready=lambda s: self.sonarr.add_episodes(s["id"], 1, 61))
        calls = [c[:2] for c in self.sonarr.calls]
        self.assertEqual(calls.count(("GET", "/series/40")), 3)
        self.assertLess(len(calls) - calls[::-1].index(("GET", "/series/40")), calls.index(("PUT", "/episode/monitor")))
        self.assertEqual(self.chunks()["tv/37854/s1/c0"]["state"], "requested")

    def test_an_add_sonarr_never_finishes_fails_the_part(self):
        self.sonarr.add_polls = 1000
        self.put({})
        self.run_job(sonarr_ready=lambda s: self.sonarr.add_episodes(s["id"], 1, 61))
        self.assertEqual(self.chunks()["tv/37854/s1/c0"]["error"], "Sonarr did not finish adding the series")
        self.assertNotIn("/episode/monitor", [c[1] for c in self.writes()])

    def test_episodes_appear_after_the_add_refresh(self):
        self.sonarr.empty_polls = 3
        self.put({})
        self.run_job(sonarr_ready=lambda s: self.sonarr.add_episodes(s["id"], 1, 61))
        self.assertEqual(self.chunks()["tv/37854/s1/c0"]["state"], "requested")

    def test_a_chunk_sonarr_does_not_have_fails_and_says_why(self):
        self.put({"season": 21, "chunk": 7, "ref": "tv/37854/s21/c7"})
        self.run_job(sonarr_ready=lambda s: self.sonarr.add_episodes(s["id"], 21, 100))
        c = self.chunks()["tv/37854/s21/c7"]
        self.assertEqual((c["state"], c["error"]), ("failed", "Sonarr has no episodes 176-197 of season 21"))
        self.assertEqual(list(self.queue.iterdir()), [])

    def test_a_sonarr_error_fails_the_chunk_and_the_queue_is_emptied(self):
        self.sonarr.fail = ("POST", "/series")
        self.put({})
        self.assertEqual(self.run_job(), 1)
        c = self.chunks()["tv/37854/s1/c0"]
        self.assertEqual((c["state"], c["error"]), ("failed", "Sonarr HTTP 500"))
        self.assertEqual(list(self.queue.iterdir()), [])

    def test_owned_chunk_is_not_searched(self):
        self.sonarr.series.append({"id": 7, "tvdbId": 81797, "tags": []})
        self.sonarr.add_episodes(7, 1, 61, have=set(range(1, 26)))
        self.put({})
        self.run_job()
        self.assertEqual(self.chunks()["tv/37854/s1/c0"]["state"], "owned")
        self.assertNotIn("/command", [c[1] for c in self.writes()])

    def test_the_same_chunk_twice_is_done_once(self):
        self.sonarr.series.append({"id": 7, "tvdbId": 81797, "tags": []})
        self.sonarr.add_episodes(7, 1, 61)
        self.put({})
        self.put({"user": "joe"})
        self.run_job()
        self.assertEqual([c[1] for c in self.writes()].count("/command"), 1)
        self.put({})
        self.run_job()
        self.assertEqual([c[1] for c in self.writes()].count("/command"), 1)
        self.assertIn("already requested", self.out.getvalue())

    def test_a_failed_chunk_asked_again_is_tried_again(self):
        self.state.write_text(json.dumps({"chunks": {"tv/37854/s1/c0": {"state": "failed", "error": "x"}}}))
        self.sonarr.series.append({"id": 7, "tvdbId": 81797, "tags": []})
        self.sonarr.add_episodes(7, 1, 61)
        self.put({})
        self.run_job()
        self.assertEqual(self.chunks()["tv/37854/s1/c0"]["state"], "requested")

    def test_only_what_the_published_allow_list_offers(self):
        bad = [{"entry": "nope"}, {"season": 2, "ref": "tv/37854/s2/c0"}, {"chunk": 3, "ref": "tv/37854/s1/c3"}, {"chunk": -1, "ref": "tv/37854/s1/c-1"},
               {"ref": "tv/1/s1/c0"}, {"mode": "later"}, {"chunk": True}, {"season": "1"}]
        for rec in bad:
            self.put(rec)
        self.put("{not json")
        self.put({}, name=".x.json.tmp")
        self.assertEqual(self.run_job(), 0)
        self.assertEqual(self.sonarr.calls, [])
        self.assertFalse(self.state.exists())
        self.assertEqual([f.name for f in self.queue.iterdir()], [".x.json.tmp"])
        self.assertEqual(self.out.getvalue().count("refused"), 9)

    def test_an_old_allow_list_refuses_everything(self):
        self.allow.write_text(json.dumps({"updated": (NOW - datetime.timedelta(days=10)).isoformat(), "entries": {"tok-big": BIG}}))
        self.put({})
        self.run_job()
        self.assertEqual(self.sonarr.calls, [])

    def test_dry_run_keeps_the_queue_and_writes_nothing(self):
        self.put({})
        self.run_job(["--dry-run"])
        self.assertEqual(self.sonarr.calls, [])
        self.assertEqual(len(list(self.queue.iterdir())), 1)
        self.assertFalse(self.state.exists())
        self.assertIn("would", self.out.getvalue())

    def test_refresh_marks_a_downloaded_chunk_owned(self):
        self.sonarr.series.append({"id": 7, "tvdbId": 81797, "tags": []})
        self.sonarr.add_episodes(7, 1, 61)
        self.put({})
        self.run_job()
        for e in self.sonarr.episodes[7][:25]:
            e["hasFile"] = True
        self.run_job(["--refresh"])
        c = self.chunks()["tv/37854/s1/c0"]
        self.assertEqual((c["state"], c["files"]), ("owned", 25))

    def test_no_download_now_tag_fails_a_now_chunk(self):
        self.sonarr.tags = []
        self.put({"mode": "now"})
        self.run_job(sonarr_ready=lambda s: self.sonarr.add_episodes(s["id"], 1, 61))
        self.assertEqual(self.chunks()["tv/37854/s1/c0"]["error"], "Sonarr has no download-now tag")
        self.assertNotIn("/series", [c[1] for c in self.writes()])


if __name__ == "__main__":
    unittest.main()
