#!/usr/bin/env python3
"""Tests for scripts/air-day.py (docs/specs/air-day-check.md). Usage: python3 tests/test_air_day.py"""
import datetime
import importlib.util
import json
import pathlib
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("air_day", HERE.parent / "scripts" / "air-day.py")
ad = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ad)

UTC = datetime.timezone.utc
NOW = datetime.datetime(2027, 1, 4, 8, 0, tzinfo=UTC)  # 09:00 in Zurich, Monday
TODAY = "2027-01-04"


def ep(eid, sid=19, tvdb=433637, season=1, num=3, air="2027-01-04T01:00:00Z", has_file=False, monitored=True, series_monitored=True, title="Harry Potter", tmdb=224377, seasons=None):
    s = {"id": sid, "title": title, "tvdbId": tvdb, "tmdbId": tmdb, "monitored": series_monitored, "tags": []}
    if seasons is not None:
        s["seasons"] = seasons
    return {"id": eid, "seriesId": sid, "seasonNumber": season, "episodeNumber": num, "airDateUtc": air, "hasFile": has_file, "monitored": monitored, "series": s}


def rel(guid, weight, rejections=(), full=False, publish="2027-01-03T08:00:00Z", episodes=(1203,)):
    return {"guid": guid, "indexerId": 3, "title": guid, "releaseWeight": weight, "rejections": list(rejections), "approved": not rejections,
            "downloadAllowed": True, "fullSeason": full, "publishDate": publish, "mappedEpisodeInfo": [{"id": e} for e in episodes]}


class FakeSonarr:
    """grabs: episode ids Sonarr's own search puts in the queue when it runs (None = it grabs nothing)."""

    def __init__(self, calendar=(), queue=(), releases=None, tags=({"id": 61, "label": "download-now"},), grabs=(), fail=()):
        self.calendar, self.queue, self.releases, self.tags = list(calendar), list(queue), releases or {}, list(tags)
        self.grab_ids, self.fail = set(grabs), set(fail)
        self.calls, self.commands, self.series_tags = [], [], {}

    def __call__(self, method, path, body=None, timeout=60):
        self.calls.append((method, path))
        if any(path.startswith(f) for f in self.fail):
            raise ad.ns.ApiError(f"{path}: down")
        if path.startswith("/calendar"):
            return list(self.calendar)
        if path.startswith("/queue"):
            return {"records": list(self.queue)}
        if path == "/tag":
            return list(self.tags)
        if path.startswith("/release") and method == "GET":
            return list(self.releases.get(path.split("?", 1)[1], []))
        if path == "/command" and method == "POST":
            self.commands.append(body)
            ids = body.get("episodeIds") or [e["id"] for e in self.calendar if e["seriesId"] == body.get("seriesId") and e["seasonNumber"] == body.get("seasonNumber")]
            self.queue += [{"episodeId": i, "downloadClient": "SABnzbd", "seriesId": 19, "title": f"grab-{i}"} for i in ids if i in self.grab_ids]
            return {"id": 5}
        if path.startswith("/command/"):
            return {"id": 5, "status": "completed"}
        if path.startswith("/series/") and method == "GET":
            sid = int(path.split("/")[2])
            return {"id": sid, "title": "x", "tags": list(self.series_tags.get(sid, []))}
        if path.startswith("/series/") and method == "PUT":
            self.series_tags[body["id"]] = list(body["tags"])
            return body
        raise AssertionError((method, path))

    def did(self, method, prefix):
        return [p for m, p in self.calls if m == method and p.startswith(prefix)]


class Seerr:
    def __init__(self, tvdb=(433637,), fail=False):
        self.tvdb, self.presses, self.fail = set(tvdb), [], fail

    def requested(self):
        return set(self.tvdb)

    def press(self, tmdb_id):
        if self.fail:
            raise ad.ns.ApiError("seerr down")
        self.presses.append(tmdb_id)
        return {"state": "ok", "moved": 1}


USAGE = {"ok": True, "generated": "2027-01-04T07:59:00Z", "indexers": [{"name": "Treasure Maps", "searches": {"limit": 100, "used": 10}}]}
CFG = dict(max_tries=9, cap=20, pct=70, fallback=3, season_min=3, cost_episode=1, cost_season=3, wait_max=60, poll=10)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        self.logs = []

    def tearDown(self):
        self.tmp.cleanup()

    def search(self, sonarr, seerr=None, state=None, now=NOW, usage=USAGE, dry_run=False):
        self.state = state if state is not None else {}
        return ad.search(now, sonarr, seerr or Seerr(), usage, self.state, CFG, log=self.logs.append, journal=self.dir / "log.jsonl", dry_run=dry_run, sleep=lambda s: None)

    def st(self, eid="1203", day=TODAY):
        return self.state["days"][day][eid]


class Candidates(Base):
    def test_only_todays_episodes_in_zurich_requested_monitored_without_file(self):
        cal = [ep(1203), ep(1204, air="2027-01-03T22:30:00Z"), ep(1205, air="2027-01-04T23:30:00Z"),
               ep(1206, has_file=True), ep(1207, monitored=False), ep(1208, series_monitored=False),
               ep(1209, sid=20, tvdb=999, title="Not requested"), ep(1210, seasons=[{"seasonNumber": 1, "monitored": False}])]
        self.assertEqual([e["id"] for e in ad.candidates(cal, {433637}, TODAY)], [1203])

    def test_zurich_day_follows_summer_time(self):
        self.assertEqual(ad.zurich_day("2027-07-01T22:30:00Z"), "2027-07-02")
        self.assertEqual(ad.zurich_day("2027-01-01T22:30:00Z"), "2027-01-01")

    def test_day_bounds_on_the_autumn_clock_change_are_25_hours(self):
        start, end = ad.day_bounds("2027-10-31")
        self.assertEqual((end - start).total_seconds(), 25 * 3600)


class Decide(unittest.TestCase):
    def test_allowed_release_with_lowest_weight(self):
        what, r = ad.decide([rel("b", 2), rel("a", 1), rel("x", 0, rejections=[{"reason": "Not wanted"}])], episode_ids={1203})
        self.assertEqual((what, r["guid"]), ("allowed", "a"))

    def test_only_rejected_releases_with_reasons(self):
        what, reasons = ad.decide([rel("x", 0, rejections=["Language not wanted"]), rel("y", 1, rejections=["Language not wanted", "Size"])], episode_ids={1203})
        self.assertEqual((what, reasons), ("rejected", ["Language not wanted", "Size"]))

    def test_releases_not_mapped_to_the_episode_do_not_count(self):
        junk = [rel("futurama", 0, rejections=["Unknown Series"], episodes=()), rel("other", 1, rejections=["Wrong episode"], episodes=(999,)), rel("unmapped-ok", 0, episodes=())]
        self.assertEqual(ad.decide(junk, episode_ids={1203}), ("none", None))

    def test_queue_or_delay_rejection_is_temporary(self):
        what, _ = ad.decide([rel("x", 0, rejections=["Release in queue already meets cutoff"]), rel("y", 1, rejections=["Language not wanted"])], episode_ids={1203})
        self.assertEqual(what, "temporary")

    def test_no_release_is_none(self):
        self.assertEqual(ad.decide([], episode_ids={1203}), ("none", None))

    def test_season_mode_takes_only_a_full_season_pack(self):
        self.assertEqual(ad.decide([rel("ep", 0)], season=True, episode_ids={1203}), ("none", None))
        what, r = ad.decide([rel("ep", 0), rel("pack", 1, full=True)], season=True, episode_ids={1203})
        self.assertEqual((what, r["guid"]), ("allowed", "pack"))


class Search(Base):
    def test_allowed_release_tags_the_series_and_runs_sonarrs_own_search(self):
        s = FakeSonarr([ep(1203)], releases={"episodeId=1203": [rel("good", 0)]}, grabs={1203})
        out = self.search(s)
        self.assertEqual(s.commands, [{"name": "EpisodeSearch", "episodeIds": [1203]}])
        self.assertEqual(s.did("POST", "/release"), [])
        self.assertEqual(s.series_tags[19], [61])
        self.assertEqual(self.st()["status"], "grabbed")
        self.assertEqual(out["pending"], 0)
        line = json.loads((self.dir / "log.jsonl").read_text().splitlines()[-1])
        self.assertEqual((line["result"], line["release"], line["published_h"]), ("grabbed", "grab-1203", -17.0))

    def test_sonarrs_search_grabbing_nothing_removes_the_tag_it_added(self):
        s = FakeSonarr([ep(1203)], releases={"episodeId=1203": [rel("good", 0)]}, grabs=())
        out = self.search(s)
        self.assertEqual(s.series_tags[19], [])
        self.assertEqual(self.st()["status"], "searching")
        self.assertEqual(out["pending"], 1)

    def test_rejected_releases_stop_for_the_day(self):
        s = FakeSonarr([ep(1203)], releases={"episodeId=1203": [rel("en", 0, rejections=["Language not wanted"])]})
        out = self.search(s)
        self.assertEqual((self.st()["status"], out["pending"]), ("rejected", 0))
        self.assertIn("Language not wanted", self.st()["reason"])
        s.calls.clear()
        self.search(s, state=self.state)
        self.assertEqual(s.did("GET", "/release"), [])

    def test_nothing_found_counts_a_try_and_stays_pending(self):
        out = self.search(FakeSonarr([ep(1203)]))
        self.assertEqual((self.st()["tries"], out["pending"]), (1, 1))

    def test_nine_tries_then_the_night_search(self):
        s = FakeSonarr([ep(1203)])
        out = self.search(s, state={"days": {TODAY: {"1203": {"tries": 9, "status": "searching", "seriesId": 19}}}})
        self.assertEqual((s.did("GET", "/release"), out["pending"]), ([], 0))

    def test_episode_not_aired_yet_is_not_searched_and_listed_later(self):
        s = FakeSonarr([ep(1203, air="2027-01-04T21:00:00Z")])
        out = self.search(s)
        self.assertEqual((s.did("GET", "/release"), out["pending"]), ([], 0))
        self.assertEqual(out["later"], [{"episode": "Harry Potter S01E03", "air": "2027-01-04T21:00:00Z"}])
        self.assertEqual(self.st()["tries"], 0)

    def test_queued_in_a_normal_client_is_found(self):
        s = FakeSonarr([ep(1203)], queue=[{"episodeId": 1203, "downloadClient": "SABnzbd", "seriesId": 19}])
        seerr = Seerr()
        out = self.search(s, seerr)
        self.assertEqual((seerr.presses, s.commands, self.st()["status"], out["pending"]), ([], [], "queued", 0))

    def test_night_queue_counts_as_pending_and_is_moved(self):
        s = FakeSonarr([ep(1203)], queue=[{"episodeId": 1203, "downloadClient": "SABnzbd night", "seriesId": 19}])
        self.assertEqual(ad.count(NOW, s, Seerr(), {}, CFG)["pending"], 1)
        seerr = Seerr()
        self.search(s, seerr)
        self.assertEqual((seerr.presses, self.st()["status"]), ([224377], "moved"))

    def test_a_grabbed_episode_that_ends_up_in_the_night_queue_is_moved_again(self):
        state = {"days": {TODAY: {"1203": {"tries": 1, "status": "grabbed", "seriesId": 19}}}}
        s = FakeSonarr([ep(1203)], queue=[{"episodeId": 1203, "downloadClient": "qBittorrent night", "seriesId": 19}])
        seerr = Seerr()
        self.search(s, seerr, state=state)
        self.assertEqual(seerr.presses, [224377])

    def test_night_queue_without_tmdb_id_is_left_and_the_run_goes_on(self):
        s = FakeSonarr([ep(1203, tmdb=None), ep(1300, sid=40, tvdb=399731, num=7, title="Yellowjackets", tmdb=9)],
                       queue=[{"episodeId": 1203, "downloadClient": "SABnzbd night", "seriesId": 19}])
        seerr = Seerr(tvdb=(433637, 399731))
        self.search(s, seerr)
        self.assertEqual(seerr.presses, [])
        self.assertEqual(s.did("GET", "/release"), ["/release?episodeId=1300"])

    def test_found_with_a_file_marks_the_day_found(self):
        state = {"days": {TODAY: {"1203": {"tries": 2, "status": "searching", "seriesId": 19}}}}
        self.search(FakeSonarr([ep(1203, has_file=True)]), state=state)
        self.assertEqual(self.st()["status"], "found")

    def test_three_episodes_of_one_season_are_one_season_search(self):
        cal = [ep(1301 + i, sid=30, tvdb=434151, season=2, num=i + 1, title="Blue Eye Samurai", tmdb=5) for i in range(3)]
        s = FakeSonarr(cal, releases={"seriesId=30&seasonNumber=2": [rel("pack", 0, full=True, episodes=(1301, 1302, 1303))]}, grabs={1301, 1302, 1303})
        self.search(s, Seerr(tvdb=(434151,)))
        self.assertEqual(s.commands, [{"name": "SeasonSearch", "seriesId": 30, "seasonNumber": 2}])
        self.assertEqual({v["status"] for v in self.state["days"][TODAY].values()}, {"grabbed"})

    def test_season_without_a_full_pack_falls_back_to_the_episodes(self):
        cal = [ep(1301 + i, sid=30, tvdb=434151, season=2, num=i + 1, title="Blue Eye Samurai", tmdb=5) for i in range(3)]
        s = FakeSonarr(cal, releases={"episodeId=1301": [rel("e1", 0, episodes=(1301,))]}, grabs={1301})
        self.search(s, Seerr(tvdb=(434151,)))
        self.assertEqual(s.did("GET", "/release"), ["/release?seriesId=30&seasonNumber=2", "/release?episodeId=1301", "/release?episodeId=1302", "/release?episodeId=1303"])
        self.assertEqual(self.st("1301")["status"], "grabbed")

    def test_episode_queued_by_an_earlier_grab_in_the_run_is_not_searched(self):
        cal = [ep(1203), ep(1204, num=4)]
        s = FakeSonarr(cal, releases={"episodeId=1203": [rel("double", 0, episodes=(1203, 1204))]}, grabs={1203, 1204})
        s_commands = s.commands
        orig = s.__call__

        def call(method, path, body=None, timeout=60):
            if path == "/command" and method == "POST":
                body = dict(body, episodeIds=[1203, 1204]) if body.get("episodeIds") == [1203] else body
            return orig(method, path, body, timeout)
        self.search(call)
        self.assertEqual(s.did("GET", "/release"), ["/release?episodeId=1203"])
        self.assertEqual(self.st("1204")["status"], "queued")
        self.assertEqual(len(s_commands), 1)

    def test_budget_used_up_searches_nothing_and_counts_a_try(self):
        usage = {"ok": True, "generated": "2027-01-04T07:59:00Z", "indexers": [{"name": "Treasure Maps", "searches": {"limit": 100, "used": 70}}]}
        s = FakeSonarr([ep(1203)])
        out = self.search(s, usage=usage)
        self.assertEqual(s.did("GET", "/release"), [])
        self.assertEqual((self.st()["tries"], out["pending"]), (1, 1))
        self.assertTrue(any("budget" in line for line in self.logs))

    def test_api_error_on_one_episode_does_not_stop_the_others(self):
        cal = [ep(1203), ep(1300, sid=40, tvdb=399731, num=7, title="Yellowjackets", tmdb=9)]
        s = FakeSonarr(cal, releases={"episodeId=1300": [rel("yj", 0, episodes=(1300,))]}, grabs={1300}, fail={"/release?episodeId=1203"})
        self.search(s, Seerr(tvdb=(433637, 399731)))
        self.assertEqual(self.st("1300")["status"], "grabbed")
        self.assertEqual(self.st("1203")["tries"], 1)
        self.assertTrue(any("error" in line for line in self.logs))

    def test_dry_run_changes_nothing(self):
        s = FakeSonarr([ep(1203)], releases={"episodeId=1203": [rel("good", 0)]}, grabs={1203})
        self.search(s, dry_run=True)
        self.assertEqual((s.commands, s.series_tags), ([], {}))
        self.assertEqual(self.st()["tries"], 0)
        self.assertFalse((self.dir / "log.jsonl").exists())


class Learning(Base):
    def miss(self, tries=9):
        return {"tries": tries, "status": "searching", "seriesId": 19, "series": "Harry Potter"}

    def test_two_searched_air_days_without_a_find_skip_the_series(self):
        state = {"days": {"2026-12-21": {"1201": self.miss()}, "2026-12-28": {"1202": self.miss()}}}
        s = FakeSonarr([ep(1203)])
        out = self.search(s, state=state)
        self.assertEqual((s.did("GET", "/release"), out["pending"], out["skipped"]), ([], 0, ["Harry Potter"]))

    def test_days_never_searched_are_no_miss(self):
        state = {"days": {"2026-12-21": {"1201": self.miss(tries=0)}, "2026-12-28": {"1202": self.miss(tries=0)}}}
        self.assertEqual(self.search(FakeSonarr([ep(1203)]), state=state)["skipped"], [])

    def test_a_find_on_an_air_day_keeps_the_series(self):
        state = {"days": {"2026-12-21": {"1201": self.miss()}, "2026-12-28": {"1202": dict(self.miss(), status="found")}}}
        self.assertEqual(self.search(FakeSonarr([ep(1203)]), state=state)["skipped"], [])

    def test_the_skip_ends_after_28_days(self):
        state = {"days": {"2026-11-30": {"1201": self.miss()}, "2026-12-05": {"1202": self.miss()}}}
        self.assertEqual(self.search(FakeSonarr([ep(1203)]), state=state)["skipped"], [])

    def test_old_days_are_dropped_from_the_state(self):
        state = {"days": {"2026-11-01": {"1": {"tries": 1, "status": "grabbed", "seriesId": 19}}}}
        self.search(FakeSonarr([]), state=state)
        self.assertNotIn("2026-11-01", self.state["days"])


class Count(Base):
    def test_count_json_for_fastpi(self):
        out = ad.count(NOW, FakeSonarr([ep(1203), ep(1204, num=4, air="2027-01-04T20:00:00Z")]), Seerr(), {}, CFG)
        self.assertEqual((out["day"], out["pending"], out["episodes"]), (TODAY, 1, ["Harry Potter S01E03"]))
        self.assertEqual([x["episode"] for x in out["later"]], ["Harry Potter S01E04"])
        self.assertTrue(datetime.datetime.fromisoformat(out["updated"]).tzinfo)


if __name__ == "__main__":
    unittest.main()
