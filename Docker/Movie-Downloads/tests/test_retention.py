#!/usr/bin/env python3
"""scripts/retention.py: storage retention classifier (README "Storage retention") against fake Radarr, Sonarr, Seerr, Jellyfin and a fake pool; deletion only with fakes, off by default, and every guard that must hold before it may run.
Usage: python3 tests/test_retention.py"""
import contextlib
import datetime
import fcntl
import importlib.util
import json
import os
import pathlib
import tempfile
import unittest
from zoneinfo import ZoneInfo

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("retention", HERE.parent / "scripts" / "retention.py")
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)

TZ = ZoneInfo("Europe/Zurich")
NOW = datetime.datetime(2026, 12, 20, 12, 0, tzinfo=TZ)
TODAY = NOW.date()
GIB = 2**30


def movie(i, tmdb, title, year, added, size=10 * GIB, imdb=(6.5, 9000), tmdb_votes=500, tags=(), profile=1):
    return {"id": i, "tmdbId": tmdb, "title": title, "year": year, "hasFile": True, "path": f"/data/media/movies/{title} ({year})",
            "ratings": {"imdb": {"value": imdb[0], "votes": imdb[1]}, "tmdb": {"value": 7.0, "votes": tmdb_votes}}, "tags": list(tags), "qualityProfileId": profile,
            "monitored": True, "movieFile": {"id": 100 + i, "dateAdded": added, "size": size, "relativePath": f"{title} ({year}).mkv"}}


def series(i, tmdb, title, year, rating=(7.5, 20000), tags=(), profile=1, files=1):
    return {"id": i, "tmdbId": tmdb, "tvdbId": 9000 + i, "title": title, "year": year, "path": f"/data/media/tv/{title} ({year})", "ratings": {"value": rating[0], "votes": rating[1]},
            "tags": list(tags), "qualityProfileId": profile, "monitored": True, "statistics": {"episodeFileCount": files, "sizeOnDisk": 5 * GIB}}


def epfile(i, season, added, title, year, ep=1):
    return {"id": i, "seasonNumber": season, "dateAdded": added, "size": GIB, "relativePath": f"Season {season:02d}/{title} S{season:02d}E{ep:02d}.mkv",
            "path": f"/data/media/tv/{title} ({year})/Season {season:02d}/{title} S{season:02d}E{ep:02d}.mkv"}


PROFILES = [{"id": 1, "name": "4K HDR - UHD Bluray + WEB (1080p fallback)"}, {"id": 2, "name": "4K preferred · older versions allowed"}]
TAGS = [{"id": 1, "label": "keep-test"}, {"id": 2, "label": "audio-swiss-german"}, {"id": 3, "label": "download-now"}]
MOVIES = [
    movie(1, 1001, "New Film", 2025, "2026-11-01T10:00:00Z"),
    movie(2, 1002, "Old Film", 1990, "2026-11-02T10:00:00Z"),
    movie(3, 1003, "Great Film", 2024, "2026-11-03T10:00:00Z", imdb=(8.5, 300000)),
    movie(4, 653, "Nosferatu", 1922, "2026-10-01T10:00:00Z"),
    movie(5, 1005, "Niche Film", 2022, "2026-10-05T10:00:00Z", tmdb_votes=40),
    movie(6, 1006, "Swiss Film", 2025, "2026-10-06T10:00:00Z", tags=[2]),
    {"id": 7, "tmdbId": 1007, "title": "Wanted", "year": 2025, "hasFile": False, "path": "/data/media/movies/Wanted (2025)", "tags": [], "qualityProfileId": 1, "ratings": {}},
]
# 14: Sonarr has another TMDB id than Seerr (live: Company Retreat 319013 vs 312697); 15: no Seerr row at all
SERIES = [series(11, 2001, "New Show", 2025), series(12, 0, "No Tmdb", 2025), series(13, 2003, "Empty Show", 2025, files=0),
          series(14, 4000, "Mismatch Show", 2025), series(15, 2005, "Unmapped Show", 2025)]
EPFILES = {11: [epfile(1, 1, "2026-10-01T10:00:00Z", "New Show", 2025), epfile(2, 2, "2026-11-10T10:00:00Z", "New Show", 2025), epfile(3, 3, "2026-11-11T10:00:00Z", "New Show", 2025)],
           12: [epfile(4, 1, "2026-11-01T10:00:00Z", "No Tmdb", 2025)],
           14: [epfile(5, 1, "2026-11-12T10:00:00Z", "Mismatch Show", 2025)],
           15: [epfile(6, 1, "2026-11-01T10:00:00Z", "Unmapped Show", 2025)]}
SEERR = [{"mediaType": "tv", "tmdbId": 2001, "tvdbId": 9011, "externalServiceId": 11}, {"mediaType": "tv", "tmdbId": 3999, "tvdbId": 9014, "externalServiceId": 77},
         {"mediaType": "movie", "tmdbId": 1001, "tvdbId": None, "externalServiceId": 1}]


def radarr(path, method="GET", body=None):
    return {"/movie": MOVIES, "/qualityprofile": PROFILES, "/tag": TAGS}[path]


def sonarr(path, method="GET", body=None):
    if path.startswith("/episodefile?seriesId="):
        return EPFILES.get(int(path.split("=")[1]), [])
    return {"/series": SERIES, "/qualityprofile": PROFILES, "/tag": TAGS}[path]


def jellyfin(resume=(), played=(), nextup=(), paths=None, versions=None):
    """versions: {primary path: [(other version id, its path, its UserData)]}: Jellyfin hides the other versions (a phone version) from item lists, only a GET by id shows them."""
    versions = versions or {}
    ids = {f"p{i}": p for i, p in enumerate(versions)}
    alts = {a[0]: a for vs in versions.values() for a in vs}

    def call(path):
        if path == "/Users":
            return [{"Id": "u1", "Name": "jane"}]
        if path.startswith("/Users/u1/Items?Recursive=true&IncludeItemTypes=Movie,Episode&Fields=Path,MediaSourceCount"):
            return {"Items": [{"Id": i, "Path": p, "MediaSourceCount": 1 + len(versions[p])} for i, p in ids.items()] + [{"Id": "solo", "Path": "/media/movies/Old Film (1990)/Old Film (1990).mkv", "MediaSourceCount": 1}]}
        if path.startswith("/Users/u1/Items/") and "?" not in path:
            i = path.rsplit("/", 1)[1]
            if i in ids:
                return {"Id": i, "Path": ids[i], "MediaSources": [{"Id": i}] + [{"Id": a[0]} for a in versions[ids[i]]]}
            if i in alts:
                return {"Id": i, "Path": alts[i][1], "UserData": alts[i][2]}
            raise AssertionError(path)
        if path.startswith("/Users/u1/Items/Resume"):
            return {"Items": [{"Path": p} for p in resume]}
        if path.startswith("/Shows/NextUp?userId=u1"):
            return {"Items": [{"Path": p} for p in nextup]}
        if path.startswith("/Items?userId=u1&Recursive=true&IncludeItemTypes=Movie,Episode&Fields=Path"):
            return {"Items": [{"Path": p} for p in (paths or [])]}
        if path.startswith("/Users/u1/Items?"):
            return {"Items": [{"Path": p, "UserData": {"LastPlayedDate": t}} for p, t in played]}
        raise AssertionError(path)
    return call


def library(seerr=SEERR):
    return rt.collect(rt.Apis(radarr, sonarr, None), seerr)


def stored(lib, today=None):
    """The kept store as on the server: every title the rules kept until 2026-12-15 (since then they only suggest)."""
    today = today or TODAY
    return {t.key: {"since": "2026-12-03", "reasons": rt.today_reasons(t, today)} for t in lib.titles if rt.today_reasons(t, today) and not t.unmapped}


def keys(lib):
    return {t.key: t for t in lib.titles}


class Collect(unittest.TestCase):
    def test_titles_with_files_only_keyed_by_seerr_ids(self):
        k = keys(library())
        self.assertIn("movie/1001", k)
        self.assertIn("tv/2001", k)
        self.assertNotIn("movie/1007", k)
        self.assertNotIn("tv/2003", k)
        self.assertEqual(library().skipped, ["No Tmdb"])

    def test_series_mapped_through_seerr_by_service_id_or_tvdb(self):
        k = keys(library())
        self.assertIn("tv/3999", k)
        self.assertNotIn("tv/4000", k)
        self.assertEqual((k["tv/3999"].tvdb, k["tv/3999"].unmapped), (9014, False))

    def test_a_row_whose_sonarr_id_and_tvdb_id_disagree_maps_nothing(self):
        stale = [{"mediaType": "tv", "tmdbId": 5000, "tvdbId": 9015, "externalServiceId": 11}]
        k = keys(library(stale))
        self.assertNotIn("tv/5000", k)
        self.assertTrue(k["tv/2001"].unmapped and k["tv/2005"].unmapped)

    def test_ids_claimed_twice_map_nothing(self):
        twice_tvdb = [{"mediaType": "tv", "tmdbId": 2001, "tvdbId": 9011, "externalServiceId": None}, {"mediaType": "tv", "tmdbId": 7001, "tvdbId": 9011, "externalServiceId": None}]
        self.assertTrue(keys(library(twice_tvdb))["tv/2001"].unmapped)
        twice_sonarr = [{"mediaType": "tv", "tmdbId": 2001, "tvdbId": None, "externalServiceId": 11}, {"mediaType": "tv", "tmdbId": 7001, "tvdbId": None, "externalServiceId": 11}]
        self.assertTrue(keys(library(twice_sonarr))["tv/2001"].unmapped)

    def test_two_series_on_one_key_are_both_unmapped(self):
        same = [{"mediaType": "tv", "tmdbId": 2001, "tvdbId": 9011, "externalServiceId": 11}, {"mediaType": "tv", "tmdbId": 2001, "tvdbId": 9014, "externalServiceId": 14}]
        lib = library(same)
        self.assertEqual(sorted((t.key, t.unmapped) for t in lib.titles if t.kind == "tv"), [("tv/2001", True), ("tv/2005", True), ("tv/4000", True)])

    def test_series_without_seerr_row_is_unmapped(self):
        k = keys(library())
        self.assertTrue(k["tv/2005"].unmapped)
        self.assertTrue(all(t.unmapped for t in library([]).titles if t.kind == "tv"))

    def test_series_clock_is_its_latest_import(self):
        t = keys(library())["tv/2001"]
        self.assertEqual(t.imported, datetime.date(2026, 11, 11))
        self.assertEqual(t.added_at, datetime.datetime(2026, 11, 11, 10, 0, tzinfo=datetime.timezone.utc))
        self.assertEqual(sorted(t.seasons), [1, 2, 3])

    def test_movie_fields(self):
        t = keys(library())["movie/1006"]
        self.assertEqual((t.imported, t.tags, t.rel, t.tmdb), (datetime.date(2026, 10, 6), ["audio-swiss-german"], "media/movies/Swiss Film (2025)", 1006))
        self.assertEqual(t.videos, ["media/movies/Swiss Film (2025)/Swiss Film (2025).mkv"])


class Classify(unittest.TestCase):
    def run_it(self, overrides=None, progress=(), collections=(), hot=(), hdd=(100, 10), pending=0, plays=None):
        lib = library()
        return rt.classify(lib.titles, overrides or {}, set(collections), set(progress), set(hot), hdd, TODAY, pending, plays or {}, kept=stored(lib))

    def test_defaults_by_category(self):
        e = self.run_it()
        self.assertEqual((e["movie/1001"]["default"], e["movie/1001"]["reasons"]), (False, []))
        self.assertEqual(e["movie/1002"]["reasons"], ["old"])
        self.assertEqual(e["movie/1003"]["reasons"], ["goated"])
        self.assertEqual(e["movie/1005"]["reasons"], ["niche"])
        self.assertEqual(e["movie/1006"]["reasons"], ["niche"])

    def test_dates_test_film_and_unmapped_series_protected(self):
        e = self.run_it()
        self.assertEqual((e["movie/1001"]["ssdUntil"], e["movie/1001"]["due"]), ("2026-12-01", "2027-01-30"))
        self.assertTrue(e["movie/653"]["protected"])
        self.assertTrue(e["tv/2005"]["protected"])
        self.assertFalse(e["tv/3999"]["protected"])
        self.assertEqual(e["tv/3999"]["tvdb"], 9014)

    def test_override_found_by_tvdb_too(self):
        e = self.run_it()
        self.assertTrue(rt.override_for({"tvdb/9014": True}, "tv/3999", e["tv/3999"]))
        self.assertIsNone(rt.override_for({}, "tv/3999", e["tv/3999"]))
        self.assertTrue(rt.override_for({"tv/3999": False, "tvdb/9014": True}, "tv/3999", e["tv/3999"]))
        self.assertTrue(rt.override_for({"tv/3999": True, "tvdb/9014": False}, "tv/3999", e["tv/3999"]))
        self.assertFalse(rt.override_for({"tv/3999": False, "tvdb/9014": False}, "tv/3999", e["tv/3999"]))

    def test_tier_and_bytes_on_the_hdd(self):
        hot = {"media/movies/New Film (2025)/New Film (2025).mkv", "media/tv/New Show (2025)/Season 02/New Show S02E01.mkv"}
        e = self.run_it(hot=hot)
        self.assertEqual((e["movie/1001"]["tier"], e["movie/1001"]["hddBytes"]), ("ssd", 0))
        self.assertEqual((e["movie/1002"]["tier"], e["movie/1002"]["hddBytes"]), ("hdd", 10 * GIB))
        self.assertEqual((e["tv/2001"]["tier"], e["tv/2001"]["hddBytes"]), ("split", int(5 * GIB * 2 / 3)))

    def test_keep_forever_still_moves_from_the_ssd_to_the_hdd(self):
        plain, kept = self.run_it(), self.run_it(overrides={"movie/1001": True})
        self.assertEqual((kept["movie/1001"]["tier"], kept["movie/1001"]["hddFrom"]), (plain["movie/1001"]["tier"], plain["movie/1001"]["hddFrom"]))
        self.assertEqual(kept["movie/1002"]["tier"], "hdd")

    def test_plan_lines_name_fan_favourites(self):
        e = self.run_it()
        doc = {"titles": {k: e[k] for k in ("movie/1001", "movie/1002", "movie/653")}, "enabledOn": None}
        lines = "\n".join(rt.plan_lines(doc, {"movie/1001": True}, TODAY))
        self.assertIn("keep (fan: fan favourite)", lines)
        self.assertIn("keep (default: old)", lines)
        self.assertIn("keep (protected: old)", lines)

    def test_own_collection_postpones_watching_only_marks(self):
        e = self.run_it(progress={"movie/1001"}, collections={"movie/1002", "tv/2001"})
        self.assertEqual((e["movie/1001"]["postponed"], e["movie/1001"]["watching"]), (None, True))
        self.assertEqual(e["tv/2001"]["postponed"], "collection")

    def test_the_last_play_by_anyone_resets_the_clock(self):
        e = self.run_it(plays={"movie/1001": datetime.datetime(2026, 12, 10, 9, tzinfo=datetime.timezone.utc)})["movie/1001"]
        self.assertEqual((e["imported"], e["lastPlayed"], e["anchor"], e["anchorBy"]), ("2026-11-01", "2026-12-10", "2026-12-10", "play"))
        self.assertEqual((e["ssdUntil"], e["hddFrom"], e["due"]), ("2027-01-09", "2027-01-09", "2027-03-10"))

    def test_a_play_before_the_import_does_not_move_the_clock(self):
        e = self.run_it(plays={"tv/2001": datetime.datetime(2026, 10, 5, 9, tzinfo=datetime.timezone.utc)})["tv/2001"]
        self.assertEqual((e["anchor"], e["anchorBy"], e["lastPlayed"], e["due"]), ("2026-11-11", "import", "2026-10-05", "2027-02-09"))
        e = self.run_it()["movie/1001"]
        self.assertEqual((e["anchorBy"], e["lastPlayed"]), ("import", None))

    def test_space_rule_takes_the_oldest_clock_first(self):
        e = self.run_it(hdd=(100 * GIB, 86 * GIB), plays={"movie/1001": datetime.datetime(2026, 11, 20, 9, tzinfo=datetime.timezone.utc)})
        self.assertIsNone(e["movie/1001"].get("space"))
        self.assertEqual(e["tv/2001"]["space"], "2026-12-20")

    def test_space_rule_oldest_temporary_hdd_bytes_first_until_80(self):
        e = self.run_it(hdd=(100 * GIB, 86 * GIB))
        self.assertEqual(e["movie/1001"]["space"], "2026-12-20")
        self.assertIsNone(e["tv/2001"].get("space"))
        self.assertIsNone(e["movie/653"].get("space"))

    def test_space_rule_skips_titles_still_on_the_ssd(self):
        e = self.run_it(hdd=(100 * GIB, 86 * GIB), hot={"media/movies/New Film (2025)/New Film (2025).mkv"})
        self.assertIsNone(e["movie/1001"].get("space"))
        self.assertEqual(e["tv/2001"]["space"], "2026-12-20")
        self.assertEqual(e["tv/3999"]["space"], "2026-12-20")

    def test_space_rule_respects_overrides_and_the_recycle_bin(self):
        e = self.run_it(overrides={"movie/1001": True}, hdd=(100 * GIB, 86 * GIB))
        self.assertIsNone(e["movie/1001"].get("space"))
        self.assertEqual(e["tv/2001"]["space"], "2026-12-20")
        e = self.run_it(hdd=(100 * GIB, 86 * GIB), pending=2 * GIB)
        self.assertFalse(any(v.get("space") for v in e.values()))

    def test_no_space_rule_below_85(self):
        e = self.run_it(hdd=(100 * GIB, 85 * GIB))
        self.assertFalse(any(v.get("space") for v in e.values()))


class Jellyfin(unittest.TestCase):
    def test_in_progress_is_resume_next_up_and_plays_of_the_last_14_days(self):
        lib = library()
        jf = jellyfin(resume=["/media/movies/New Film (2025)/New Film (2025).mkv", "/elsewhere/x.mkv"],
                      nextup=["/media/tv/New Show (2025)/Season 02/New Show S02E01.mkv"],
                      played=[("/media/movies/Old Film (1990)/Old Film (1990).mkv", "2026-12-10T09:00:00Z"),
                              ("/media/movies/Great Film (2024)/Great Film (2024).mkv", "2026-11-01T09:00:00Z")])
        self.assertEqual(rt.in_progress(jf, lib.titles, NOW), {"movie/1001", "tv/2001", "movie/1002"})

    def test_coverage_of_library_files_known_to_jellyfin(self):
        lib = library()
        files = [f for t in lib.titles for f in (t.videos or [x for s in t.seasons.values() for x in s])]
        self.assertEqual(rt.coverage(jellyfin(paths=["/" + f for f in files]), lib.titles, NOW), 1.0)
        self.assertLess(rt.coverage(jellyfin(paths=["/" + files[0]]), lib.titles, NOW), 0.9)

    def test_promotion_wants_the_watched_and_next_season_on_the_ssd(self):
        lib = library()
        jf = jellyfin(played=[("/media/tv/New Show (2025)/Season 01/New Show S01E01.mkv", "2026-12-20T09:00:00Z"),
                              ("/media/tv/New Show (2025)/Season 03/New Show S03E01.mkv", "2026-12-01T09:00:00Z")])
        plays = rt.recent_plays(jf, lib.titles, NOW - datetime.timedelta(hours=24))
        self.assertEqual(plays, {"tv/2001": (1, "2026-12-20T09:00:00Z")})
        hot = {"media/tv/New Show (2025)/Season 01/New Show S01E01.mkv"}
        self.assertEqual(rt.promotions(lib.titles, plays, hot), [{"key": "tv/2001", "title": "New Show", "seasons": [2], "played": "2026-12-20T09:00:00Z"}])


class Plays(unittest.TestCase):
    def test_last_play_of_any_user_per_title_series_by_any_episode(self):
        lib = library()
        jf = jellyfin(played=[("/media/movies/New Film (2025)/New Film (2025).mkv", "2026-12-10T09:00:00Z"),
                              ("/media/tv/New Show (2025)/Season 01/New Show S01E01.mkv", "2026-12-01T09:00:00Z"),
                              ("/media/tv/New Show (2025)/Season 03/New Show S03E01.mkv", "2026-12-15T09:00:00Z"),
                              ("/elsewhere/x.mkv", "2026-12-19T09:00:00Z")])
        got = rt.last_plays(jf, lib.titles)
        self.assertEqual(got, {"movie/1001": datetime.datetime(2026, 12, 10, 9, tzinfo=datetime.timezone.utc), "tv/2001": datetime.datetime(2026, 12, 15, 9, tzinfo=datetime.timezone.utc)})


class Versions(unittest.TestCase):
    """A phone version is a second Jellyfin version with its own item id; a play recorded on it counts for the title (owner: a play of any version is a play of the title)."""
    FILM = "/media/movies/New Film (2025)/New Film (2025).mkv"
    EP = "/media/tv/New Show (2025)/Season 01/New Show S01E01.mkv"

    def jf(self, film_ud, ep_ud=None, played=()):
        v = {self.FILM: [("a1", "/media/movies/New Film (2025)/New Film (2025) - Phone 1080p.mkv", film_ud)],
             "/media/movies/Wanted (2025)/Wanted (2025) - ⬇ Download movie now.mp4": [("a9", "/media/movies/Wanted (2025)/x.mp4", {"LastPlayedDate": "2026-12-19T09:00:00Z"})]}
        if ep_ud is not None:
            v[self.EP] = [("a2", "/media/tv/New Show (2025)/Season 01/New Show (2025) - S01E01 - Phone 1080p.mkv", ep_ud)]
        return jellyfin(played=played, versions=v)

    def test_only_other_versions_of_library_titles_are_fetched(self):
        lib = library()
        got = rt.other_versions(self.jf({}), lib.titles)
        self.assertEqual([it["Id"] for it in got["u1"]], ["a1"])

    def test_a_play_of_the_phone_version_is_a_play_of_the_title(self):
        lib = library()
        jf = self.jf({"LastPlayedDate": "2026-12-12T09:00:00Z"}, {"LastPlayedDate": "2026-12-14T09:00:00Z"},
                     played=[(self.FILM, "2026-12-10T09:00:00Z"), (self.EP, "2026-12-16T09:00:00Z")])
        got = rt.last_plays(jf, lib.titles, rt.other_versions(jf, lib.titles))
        self.assertEqual(got["movie/1001"], datetime.datetime(2026, 12, 12, 9, tzinfo=datetime.timezone.utc))
        self.assertEqual(got["tv/2001"], datetime.datetime(2026, 12, 16, 9, tzinfo=datetime.timezone.utc))

    def test_a_phone_version_being_watched_or_played_lately_is_in_progress(self):
        lib = library()
        jf = self.jf({"PlaybackPositionTicks": 600000000}, {"LastPlayedDate": "2026-12-15T09:00:00Z"})
        self.assertEqual(rt.in_progress(jf, lib.titles, NOW, rt.other_versions(jf, lib.titles)), {"movie/1001", "tv/2001"})
        jf = self.jf({"LastPlayedDate": "2026-11-01T09:00:00Z"})
        self.assertEqual(rt.in_progress(jf, lib.titles, NOW, rt.other_versions(jf, lib.titles)), set())


class Pool(unittest.TestCase):
    def test_hot_scan_lists_videos_of_every_hot_branch(self):
        with tempfile.TemporaryDirectory() as d:
            for b, rel in (("a", "media/movies/X (2020)/X (2020).mkv"), ("b", "media/tv/Y (2021)/Season 01/Y S01E01.mkv"), ("a", "media/movies/X (2020)/X.nfo")):
                p = pathlib.Path(d, b, rel)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("x")
            got = rt.hot_videos([pathlib.Path(d, "a"), pathlib.Path(d, "b"), pathlib.Path(d, "missing")], ["media/movies", "media/tv"])
        self.assertEqual(got, {"media/movies/X (2020)/X (2020).mkv", "media/tv/Y (2021)/Season 01/Y S01E01.mkv"})

    def test_hdd_not_mounted_aborts(self):
        st = type("S", (), {"f_blocks": 100, "f_frsize": 1, "f_bavail": 40})()
        self.assertEqual(rt.hdd_usage("/x", lambda p: True, lambda p: st), (100, 60))
        with self.assertRaises(rt.NotMounted):
            rt.hdd_usage("/x", lambda p: False, lambda p: st)

    def test_media_lock_waits_and_gives_up(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d, "beefy-media.lock")
            with rt.media_lock(p, 0) as got:
                self.assertTrue(got)
                with rt.media_lock(p, 0) as again:
                    self.assertFalse(again)


class Output(unittest.TestCase):
    def test_document_carries_titles_promotions_switch_state_and_problems(self):
        entries = {"movie/1": {"t": "X"}}
        doc = rt.document(entries, [{"key": "tv/2"}], NOW, rt.Switch(False, None), (100, 50), ["No Tmdb"], problems=["keep.json unreadable"])
        self.assertEqual((doc["deleteEnabled"], doc["enabledOn"], doc["hdd"]["usedPct"], doc["titles"], doc["skipped"], doc["problems"]), (False, None, 50.0, entries, 1, ["keep.json unreadable"]))

    def test_summary_for_the_morning_metrics(self):
        lib = library()
        e = rt.classify(lib.titles, {}, set(), set(), set(), (100, 10), datetime.date(2027, 1, 25), kept=stored(lib, datetime.date(2027, 1, 25)))
        s = rt.summary(e, {"movie/1001": True}, datetime.date(2027, 1, 25), None)
        self.assertEqual({k: s[k] for k in ("keep", "temporary", "leaving7d", "next")}, {"keep": 7, "temporary": 2, "leaving7d": 0, "next": "2027-02-09"})
        self.assertEqual(rt.summary(e, {}, datetime.date(2027, 1, 25), None)["leaving7d"], 1)

    def test_summary_sums_bytes_per_state(self):
        e = {"movie/1": {"default": True, "size": 10}, "movie/2": {"default": False, "size": 7, "due": "2027-01-28"},
             "movie/3": {"default": False, "size": 5, "due": "2027-03-01"}, "movie/4": {"default": False, "size": 3, "due": "2027-03-01"}}
        s = rt.summary(e, {"movie/3": True}, datetime.date(2027, 1, 25), None)
        self.assertEqual((s["keepBytes"], s["temporaryBytes"], s["leaving7dBytes"]), (15, 10, 7))

    def test_switch_needs_both_flag_and_date(self):
        self.assertEqual(rt.Switch.from_env({}), rt.Switch(False, None))
        self.assertEqual(rt.Switch.from_env({"RETENTION_DELETE": "1"}), rt.Switch(False, None))
        self.assertEqual(rt.Switch.from_env({"RETENTION_DELETE": "0", "RETENTION_ENABLED_ON": "2026-12-01"}), rt.Switch(False, None))
        self.assertEqual(rt.Switch.from_env({"RETENTION_DELETE": "1", "RETENTION_ENABLED_ON": "2026-12-01"}), rt.Switch(True, datetime.date(2026, 12, 1)))
        self.assertEqual(rt.Switch.from_env({"RETENTION_DELETE": "1", "RETENTION_ENABLED_ON": "soon"}), rt.Switch(False, None))

    def test_collections_titles_and_unreadable_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d, "lists.json")
            p.write_text(json.dumps({"lists": [{"id": "user-a", "items": [{"k": "movie", "id": 5}, {"k": "tv", "id": 7}, {"k": "x", "id": 1}]}]}))
            self.assertEqual(rt.read_collections(p), ({"movie/5", "tv/7"}, True))
            p.write_text(json.dumps({"lists": {"user-a": {}}}))
            self.assertEqual(rt.read_collections(p), (set(), False))
            p.write_text(json.dumps({"lists": [{"id": "user-a", "items": [{"k": "movie", "id": 5}, {"k": "tv", "id": 7}]}]}))
            self.assertEqual(rt.read_collections(p), ({"movie/5", "tv/7"}, True))
            p.write_text("{")
            self.assertEqual(rt.read_collections(p), (set(), False))
            self.assertEqual(rt.read_collections(pathlib.Path(d, "none.json")), (set(), False))


class KeepStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = pathlib.Path(self.tmp.name, "keep.json")
        self.bak = pathlib.Path(self.tmp.name, "keep.json.bak")

    def tearDown(self):
        self.tmp.cleanup()

    def test_both_ids_of_a_series(self):
        self.p.write_text(json.dumps({"titles": {"movie/1": {"keep": True}, "tv/2": {"keep": False, "tvdb": 92}, "bad": {"keep": True}, "movie/3": {"keep": "yes"}}}))
        self.assertEqual(rt.read_overrides(self.p), ({"movie/1": True, "tv/2": False, "tvdb/92": False}, None))

    def test_conflicting_records_for_one_series_keep_wins(self):
        self.p.write_text(json.dumps({"titles": {"tv/2": {"keep": False, "tvdb": 92}, "tv/5": {"keep": True, "tvdb": 92}}}))
        self.assertEqual(rt.read_overrides(self.p)[0]["tvdb/92"], True)

    def test_permission_denied_is_a_problem_not_a_missing_store(self):
        locked = pathlib.Path(self.tmp.name, "locked")
        locked.mkdir()
        (locked / "keep.json").write_text(json.dumps({"titles": {"movie/1": {"keep": True}}}))
        locked.chmod(0)
        try:
            out, problem = rt.read_overrides(locked / "keep.json")
        finally:
            locked.chmod(0o755)
        self.assertEqual(out, {})
        self.assertIn("unreadable", problem)

    def test_lost_choices_block_deletion(self):
        self.assertIn("3", rt.lost_choices(0, 3))
        self.assertIsNotNone(rt.lost_choices(2, 3))
        for now, last in ((3, 3), (4, 3), (0, 0), (5, None)):
            self.assertIsNone(rt.lost_choices(now, last), (now, last))
        self.assertEqual(rt.keep_records({"movie/1": True, "tv/2": False, "tvdb/92": False}), 2)

    def test_no_store_yet_is_fine(self):
        self.assertEqual(rt.read_overrides(self.p), ({}, None))

    def test_missing_while_a_backup_exists_is_a_problem(self):
        self.bak.write_text(json.dumps({"titles": {}}))
        self.assertEqual(rt.read_overrides(self.p)[0], {})
        self.assertIn("missing", rt.read_overrides(self.p)[1])

    def test_unreadable_or_malformed_is_a_problem(self):
        for bad in ("{", json.dumps([1]), json.dumps({"titles": [1]})):
            self.p.write_text(bad)
            self.assertIsNotNone(rt.read_overrides(self.p)[1], bad)


class KeptStore(unittest.TestCase):
    """Keep forever by default, once reached, is stored (owner 2026-12-03): a title stays kept when its reasons vanish later (e.g. its IMDb rating drops)."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = pathlib.Path(self.tmp.name, "retention-kept.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_stored_key_stays_keep_when_its_reasons_vanish(self):
        lib = library()
        kept = {"movie/1001": {"since": "2026-11-20", "reasons": ["goated"]}}
        e = rt.classify(lib.titles, {}, set(), set(), set(), (100, 10), TODAY, kept=kept)
        self.assertEqual((e["movie/1001"]["default"], e["movie/1001"]["reasons"]), (True, ["goated"]))
        self.assertTrue(rt.rr.effective(e["movie/1001"], None, TODAY)["keep"])
        self.assertEqual(e["tv/2001"]["default"], False)

    def test_the_rules_only_suggest(self):
        lib = library()
        e = rt.classify(lib.titles, {}, set(), set(), set(), (100, 10), TODAY, kept={})
        self.assertEqual((e["movie/1003"]["default"], e["movie/1003"]["suggested"], e["movie/1003"]["reasons"]), (False, True, ["goated"]), "rules met, not stored: a suggestion")
        self.assertFalse(rt.rr.effective(e["movie/1003"], None, TODAY)["keep"], "an unticked suggestion is temporary")
        self.assertTrue(rt.rr.effective(e["movie/1003"], True, TODAY)["keep"], "ticked (a mark): kept")
        self.assertEqual(e["tv/2001"]["suggested"], False)

    def test_a_stored_title_is_no_suggestion(self):
        lib = library()
        e = rt.classify(lib.titles, {}, set(), set(), set(), (100, 10), TODAY, kept={"movie/1003": {"since": "2026-12-03", "reasons": ["goated"]}})
        self.assertEqual((e["movie/1003"]["default"], e["movie/1003"]["suggested"]), (True, False))

    def test_missing_is_empty_unreadable_is_a_problem(self):
        self.assertEqual(rt.read_kept(self.p), ({}, None))
        for bad in ("{", json.dumps([1]), json.dumps({"titles": [1]})):
            self.p.write_text(bad)
            out, problem = rt.read_kept(self.p)
            self.assertEqual(out, {})
            self.assertIn("retention-kept.json", problem, bad)
        self.p.write_text(json.dumps({"titles": {"movie/1": {"since": "2026-12-01", "reasons": ["old"]}, "bad": {}, "movie/2": {"reasons": "old"}}}))
        self.assertEqual(rt.read_kept(self.p), ({"movie/1": {"since": "2026-12-01", "reasons": ["old"]}}, None))

    def run_main(self, *args):
        """main() against fakes: the state dir is self.tmp, the HDD mounted, the APIs fake."""
        env = {"RT_STATE": self.tmp.name, "RT_OUT": str(pathlib.Path(self.tmp.name, "out.json")), "RT_KEEP": str(pathlib.Path(self.tmp.name, "keep.json")),
               "RT_COLLECTIONS": str(pathlib.Path(self.tmp.name, "lists.json")), "HOT": self.tmp.name}
        pathlib.Path(env["RT_COLLECTIONS"]).write_text(json.dumps({"lists": []}))
        return main_with_fakes(env, list(args))

    def test_a_real_run_stores_no_new_keys(self):
        self.p.write_text(json.dumps({"titles": {"movie/1002": {"since": "2026-11-20", "reasons": ["old"]}}}))
        self.run_main()
        self.assertEqual(set(rt.read_kept(self.p)[0]), {"movie/1002"}, "since 2026-12-15 the rules only suggest: the store only shrinks by hand")

    def test_an_unreadable_store_is_a_problem_and_never_overwritten(self):
        self.p.write_text("{")
        self.run_main()
        self.assertEqual(self.p.read_text(), "{")
        self.assertTrue(any("retention-kept.json" in p for p in json.loads(pathlib.Path(self.tmp.name, "out.json").read_text())["problems"]))


class LeavingMetric(unittest.TestCase):
    """The evening digest lists the temporary titles leaving within 7 days (owner 2026-12-03): one line per title, sorted by date."""
    TODAY = datetime.date(2027, 1, 25)

    def entries(self):
        lib = library()
        e = rt.classify(lib.titles, {}, set(), set(), set(), (100, 10), self.TODAY, kept=stored(lib, self.TODAY))
        e["movie/1005"].update(default=False, reasons=[], due="2027-01-28", t='Niche "Film"')
        return e

    def test_one_line_per_leaving_title_sorted_by_date_then_title(self):
        e = self.entries()
        e["movie/1006"].update(default=False, reasons=[], due="2027-01-28", t="Another Film")
        soon = {k: {"since": "2027-01-20"} for k in ("movie/1001", "movie/1005", "movie/1006")}
        text = rt.leaving_prom(e, {}, soon, self.TODAY, datetime.date(2026, 11, 16), datetime.date(2026, 11, 16), NOW)
        lines = [l for l in text.splitlines() if l.startswith("beefy_retention_leaving_info")]
        self.assertEqual(lines, ['beefy_retention_leaving_info{key="movie/1006",title="Another Film (2025)",delete_on="2027-01-28"} 1',
                                 'beefy_retention_leaving_info{key="movie/1005",title="Niche \\"Film\\" (2022)",delete_on="2027-01-28"} 1',
                                 'beefy_retention_leaving_info{key="movie/1001",title="New Film (2025)",delete_on="2027-01-30"} 1'])
        self.assertIn("beefy_retention_leaving_titles 3", text)
        self.assertIn(f"beefy_retention_leaving_updated_timestamp_seconds {int(NOW.timestamp())}", text)

    def test_the_date_is_never_before_seven_days_of_leaving_soon(self):
        soon = {"movie/1001": {"since": "2027-01-24"}}
        text = rt.leaving_prom(self.entries(), {}, soon, self.TODAY, datetime.date(2026, 11, 16), datetime.date(2026, 11, 16), NOW)
        self.assertIn('key="movie/1001",title="New Film (2025)",delete_on="2027-01-31"', text)

    def test_kept_titles_and_observe_mode_list_nothing(self):
        text = rt.leaving_prom(self.entries(), {"movie/1001": True, "movie/1005": True}, {}, self.TODAY, datetime.date(2026, 11, 16), datetime.date(2026, 11, 16), NOW)
        self.assertNotIn("leaving_info{", text)
        self.assertIn("beefy_retention_leaving_titles 0", text)
        text = rt.leaving_prom(self.entries(), {}, {}, self.TODAY, None, None, NOW)
        self.assertIn("beefy_retention_leaving_titles 0", text)

    def test_written_next_to_the_other_state_on_real_runs_only(self):
        with tempfile.TemporaryDirectory() as d:
            env = {"RT_STATE": d, "RT_OUT": str(pathlib.Path(d, "out.json")), "RT_KEEP": str(pathlib.Path(d, "keep.json")), "RT_COLLECTIONS": str(pathlib.Path(d, "lists.json")), "HOT": d,
                   "RETENTION_DELETE": "1", "RETENTION_ENABLED_ON": "2026-11-16"}
            pathlib.Path(env["RT_COLLECTIONS"]).write_text(json.dumps({"lists": []}))
            main_with_fakes(env, ["--dry-run"])
            self.assertFalse(pathlib.Path(d, "retention-leaving.prom").exists())
            main_with_fakes(env, [])
            self.assertIn("beefy_retention_leaving_titles ", pathlib.Path(d, "retention-leaving.prom").read_text())


class Promote(unittest.TestCase):
    """Series promotion (owner 2026-12-03): the --apply run POSTs each season of promotions() to the loopback promoter after the deletions, only with RETENTION_PROMOTE=1, none after 04:40, then waits for the promoter's queue (cap 04:44)."""
    WANT = [{"key": "tv/2001", "title": "New Show", "seasons": [2, 3], "played": "2027-02-10T03:00:00Z"}]
    S2, S3 = "media/tv/New Show (2025)/Season 02", "media/tv/New Show (2025)/Season 03"

    def setUp(self):
        self.titles, self.logs, self.posts = library().titles, [], []

    def post(self, answers):
        def call(path):
            self.posts.append(path)
            return answers[path]
        return call

    def run_it(self, answers, statuses, times):
        statuses, times = iter(statuses), iter(times)
        return rt.promote_seasons(self.WANT, self.titles, self.post(answers), lambda: next(statuses), lambda: next(times), self.logs.append, sleep=lambda s: None)

    def test_switch_on_and_apply_both_needed(self):
        self.assertTrue(rt.promote_on({"RETENTION_PROMOTE": "1"}, True))
        self.assertFalse(rt.promote_on({"RETENTION_PROMOTE": "1"}, False))
        self.assertFalse(rt.promote_on({"RETENTION_PROMOTE": "0"}, True))
        self.assertFalse(rt.promote_on({}, True))

    def test_each_season_folder_once_refusals_logged_then_waits_for_the_queue(self):
        done = {"inflight": None, "queued": [], "recent": [{"path": self.S2, "outcome": "promoted"}]}
        got = self.run_it({self.S2: {"accepted": True, "reason": "queued"}, self.S3: {"accepted": False, "reason": "already hot"}},
                          [{"inflight": self.S2, "queued": []}, done], [NIGHT] * 10)
        self.assertEqual(self.posts, [self.S2, self.S3])
        self.assertEqual(got, {self.S2: "promoted", self.S3: "already hot"})
        text = "\n".join(self.logs)
        self.assertIn("Season 03: not promoted (already hot)", text)
        self.assertIn("Season 02: promoted", text)
        self.assertNotIn("would promote", text)

    def test_no_promotion_starts_after_0440(self):
        got = self.run_it({self.S2: {"accepted": True}}, [], [NIGHT.replace(minute=40)] * 5)
        self.assertEqual((self.posts, got), ([], {}))
        self.assertTrue(any("04:40" in l for l in self.logs))
        self.posts.clear()
        self.run_it({self.S2: {"accepted": True}, self.S3: {"accepted": True}}, [{"inflight": None, "queued": [], "recent": []}],
                    [NIGHT, NIGHT.replace(minute=40)] + [NIGHT.replace(minute=41)] * 5)
        self.assertEqual(self.posts, [self.S2])

    def test_waiting_for_the_copies_ends_at_0444(self):
        busy = {"inflight": self.S2, "queued": [self.S3]}
        self.run_it({self.S2: {"accepted": True}, self.S3: {"accepted": True}}, [busy] * 10, [NIGHT, NIGHT, NIGHT, NIGHT.replace(minute=44)] + [NIGHT.replace(minute=44)] * 5)
        self.assertTrue(any("04:44" in l and "still copying" in l for l in self.logs))

    def test_an_unreachable_promoter_is_logged_and_nothing_else_is_tried(self):
        def down(path):
            self.posts.append(path)
            raise OSError("refused")
        rt.promote_seasons(self.WANT, self.titles, down, lambda: {}, lambda: NIGHT, self.logs.append, sleep=lambda s: None)
        self.assertEqual(self.posts, [self.S2])
        self.assertTrue(any("promoter unreachable" in l for l in self.logs))

    def test_season_folder_is_the_folder_of_its_files(self):
        t = keys(rt.Library(self.titles, []))["tv/2001"]
        self.assertEqual(rt.season_dir(t, 2), self.S2)
        t.seasons[2].append("media/tv/New Show (2025)/Extras/x.mkv")
        self.assertIsNone(rt.season_dir(t, 2))

    def main_run(self, env, argv):
        calls, logs = [], []
        with tempfile.TemporaryDirectory() as d:
            base = {"RT_STATE": d, "RT_OUT": str(pathlib.Path(d, "out.json")), "RT_KEEP": str(pathlib.Path(d, "keep.json")), "RT_COLLECTIONS": str(pathlib.Path(d, "lists.json")), "HOT": d}
            pathlib.Path(base["RT_COLLECTIONS"]).write_text(json.dumps({"lists": []}))

            def promoter(url):
                return (lambda path: calls.append(path) or {"accepted": True}), (lambda: {"inflight": None, "queued": [], "recent": [{"path": p, "outcome": "promoted"} for p in calls]})

            @contextlib.contextmanager
            def lock():
                yield True
            main_with_fakes({**base, **env}, argv, logs, promoter=promoter, promotions=lambda titles, plays, hot: self.WANT, queue_keys=lambda apis, titles: set(),
                            media_lock=lock, now_local=lambda: NIGHT)
        return calls, logs

    def test_main_promotes_only_in_the_apply_run_with_the_switch_on(self):
        self.assertEqual(self.main_run({"RETENTION_PROMOTE": "1"}, ["--apply"])[0], [self.S2, self.S3])
        self.assertEqual(self.main_run({}, ["--apply"])[0], [])
        calls, logs = self.main_run({"RETENTION_PROMOTE": "1"}, ["--dry-run"])
        self.assertEqual(calls, [])
        self.assertTrue(any("would promote tv/2001" in l and "04:31" in l for l in logs))
        self.assertEqual(self.main_run({"RETENTION_PROMOTE": "1"}, [])[0], [])


def main_with_fakes(env, argv, logs=None, **patches):
    """Runs rt.main with fake APIs, an always-mounted HDD and a synced clock; patches: module attributes to swap for the run; logs: collects the printed lines."""
    lib = library()
    fakes = {"hdd_usage": lambda path: (100, 10), "arr_key": lambda path: "k", "api": lambda base, headers: jellyfin(), "timedatectl": lambda: "yes",
             "seerr_media": lambda call: SEERR, "collect": lambda apis, rows: lib, "print": lambda *a, **k: (logs if logs is not None else []).append(" ".join(map(str, a))),
             **patches}
    saved = {k: getattr(rt, k) for k in fakes if hasattr(rt, k)}
    keyfile = pathlib.Path(env["RT_STATE"], "key")
    keyfile.write_text("k")
    kept = pathlib.Path(env["RT_STATE"], "retention-kept.json")
    if not kept.exists():
        kept.write_text(json.dumps({"titles": stored(lib)}))
    old_env = os.environ.copy()
    os.environ.clear()
    os.environ.update({"RT_JF_KEY": str(keyfile), "RT_SEERR_KEY": str(keyfile), **env})
    for k, v in fakes.items():
        setattr(rt, k, v)
    try:
        return rt.main(argv)
    finally:
        os.environ.clear()
        os.environ.update(old_env)
        for k in fakes:
            if k in saved:
                setattr(rt, k, saved[k])
            else:
                delattr(rt, k)


class Soon(unittest.TestCase):
    def test_first_leaving_soon_day_kept_reset_by_postponement_change_or_keep(self):
        e = {"movie/1": {"due": "2026-12-24", "default": False, "postponed": None}, "movie/2": {"due": "2027-03-01", "default": False, "postponed": None},
             "movie/3": {"due": "2026-12-22", "default": False, "postponed": "in-progress"}}
        s = rt.update_soon(e, {}, TODAY, None, {})
        self.assertEqual(s, {"movie/1": {"since": "2026-12-20", "p": False, "a": None}})
        s = rt.update_soon(e, {}, TODAY + datetime.timedelta(days=1), None, s)
        self.assertEqual(s["movie/1"]["since"], "2026-12-20")
        self.assertEqual(rt.update_soon(e, {"movie/1": True}, TODAY, None, s), {})
        e["movie/3"]["postponed"] = None
        s2 = rt.update_soon(e, {}, TODAY, None, {"movie/3": {"since": "2026-12-01", "p": True}})
        self.assertEqual(s2["movie/3"], {"since": "2026-12-20", "p": False, "a": None})

    def test_a_new_clock_restarts_the_leaving_soon_week(self):
        e = {"movie/1": {"due": "2026-12-24", "default": False, "postponed": None, "anchor": "2026-09-25"}}
        s = rt.update_soon(e, {}, TODAY, None, {"movie/1": {"since": "2026-12-18", "p": False, "a": "2026-09-25"}})
        self.assertEqual(s["movie/1"]["since"], "2026-12-18")
        s = rt.update_soon(e, {}, TODAY, None, {"movie/1": {"since": "2026-12-18", "p": False, "a": "2026-09-20"}})
        self.assertEqual(s["movie/1"]["since"], "2026-12-20")


class Bookkeeping(unittest.TestCase):
    def test_switch_on_state_cleared_whenever_the_switch_is_off(self):
        day = datetime.date(2027, 2, 1)
        self.assertEqual(rt.bookkeeping({"firstOn": "2026-12-01", "date": "2027-01-01", "hddUsed": 5, "spaceDeleted": 1}, rt.Switch(False, None), day), {})
        self.assertEqual(rt.bookkeeping({}, rt.Switch(True, day), day), {"firstOn": "2027-02-01"})
        self.assertEqual(rt.bookkeeping({"firstOn": "2027-01-30"}, rt.Switch(True, day), day), {"firstOn": "2027-01-30"})

    def test_clock_state_is_a_problem_unless_synced(self):
        self.assertEqual(rt.clock_problems("yes"), [])
        self.assertEqual(rt.clock_problems("no"), ["the clock is not NTP-synced"])
        self.assertEqual(rt.clock_problems(None), ["NTP state unreadable"])
        self.assertEqual(rt.clock_state(lambda: "yes\n"), "yes")
        self.assertIsNone(rt.clock_state(lambda: (_ for _ in ()).throw(OSError())))
        self.assertIsNone(rt.clock_state(lambda: ""))


class Fake:
    def __init__(self, fail=None, wrong=None):
        self.calls, self.fail, self.wrong = [], fail, wrong

    def __call__(self, app):
        def call(path, method="GET", body=None):
            self.calls.append((app, method, path, body))
            if self.fail and (method, path) == self.fail:
                raise OSError("boom")
            if path.startswith("/movie/") and method == "GET":
                m = json.loads(json.dumps(next(x for x in MOVIES if x["id"] == int(path.split("/")[2]))))
                if self.wrong == path:
                    m["tmdbId"] = 1
                return m
            if path.startswith("/series/") and method == "GET":
                s = json.loads(json.dumps(next(x for x in SERIES if x["id"] == int(path.split("/")[2]))))
                if self.wrong == path:
                    s["tvdbId"] = 1
                return s
            if path.startswith("/episodefile?seriesId="):
                return EPFILES.get(int(path.split("=")[1]), [])
            if path == "/tag" and method == "GET":
                return TAGS
            if path == "/tag" and method == "POST":
                return {"id": 9, "label": body["label"]}
            return {}
        return call


NIGHT = datetime.datetime(2027, 2, 10, 4, 35, tzinfo=TZ)
ON = rt.Switch(True, datetime.date(2026, 12, 1))


def night(**kw):
    base = dict(problems=[], soon={k: {"since": "2027-01-01", "p": False} for k in ("movie/1001", "tv/2001", "tv/3999", "tv/2005", "movie/653")},
                busy=set(), hdd_used=10, last={}, clock_ok=True, first_on=datetime.date(2026, 12, 1))
    base.update(kw)
    return rt.Night(**base)


class Delete(unittest.TestCase):
    def setUp(self):
        lib = library()
        self.titles = lib.titles
        self.e = rt.classify(lib.titles, {}, set(), set(), set(), (100, 10), NIGHT.date(), kept=stored(lib, NIGHT.date()))
        self.logs = []

    def run_it(self, arr=None, switch=ON, n=None, overrides=None, when=NIGHT, **kw):
        self.arr = arr or Fake()
        return rt.delete_due(self.titles, self.e, overrides or {}, when, switch, self.arr, self.logs.append, n or night(), **kw)

    def deletes(self):
        return [c[2] for c in self.arr.calls if c[1] == "DELETE"]

    def test_off_by_default_nothing_is_called(self):
        self.assertEqual(self.run_it(switch=rt.Switch(False, None)), (0, 0))
        self.assertEqual(self.arr.calls, [])
        self.assertTrue(any("observe mode" in l for l in self.logs))

    def test_on_unmonitors_and_tags_first_then_deletes_files_only(self):
        self.assertEqual(self.run_it(), (3, 0))
        movie = [c for c in self.arr.calls if c[0] == "radarr" and c[1] in ("PUT", "DELETE")]
        self.assertEqual([(c[1], c[2]) for c in movie], [("PUT", "/movie/1"), ("DELETE", "/moviefile/101")])
        self.assertEqual((movie[0][3]["monitored"], movie[0][3]["tags"]), (False, [9]))
        show = [(c[1], c[2], c[3]) for c in self.arr.calls if c[0] == "sonarr" and c[1] in ("PUT", "DELETE")]
        self.assertEqual([s[:2] for s in show], [("PUT", "/series/11"), ("DELETE", "/episodefile/bulk"), ("PUT", "/series/14"), ("DELETE", "/episodefile/bulk")])
        self.assertEqual(show[1][2], {"episodeFileIds": [1, 2, 3]})
        self.assertFalse(any(c[1] == "DELETE" and (c[2].startswith("/movie/") or c[2].startswith("/series/")) for c in self.arr.calls))

    def test_never_keep_forever_test_film_unmapped_or_overrides(self):
        self.run_it(overrides={"movie/1001": True, "tvdb/9014": True})
        self.assertEqual(self.deletes(), ["/episodefile/bulk"])
        self.assertFalse(any(c[2] in ("/series/15", "/movie/4") for c in self.arr.calls))

    def test_a_let_it_leave_record_never_frees_an_automatic_keep_forever_title(self):
        soon = {k: {"since": "2027-01-01", "p": False} for k in ("movie/1001", "movie/1002", "tv/2001", "tv/3999", "tv/2005", "movie/653")}
        self.e["movie/1002"]["due"] = "2027-01-01"
        self.run_it(overrides={"movie/1002": False}, n=night(soon=soon))
        self.assertFalse(any(c[2] in ("/movie/2", "/moviefile/102") for c in self.arr.calls))

    def test_id_mismatch_stops_the_run(self):
        self.assertEqual(self.run_it(arr=Fake(wrong="/movie/1"))[0], 1)
        self.assertEqual([c[1] for c in self.arr.calls if c[1] != "GET"], [])
        self.assertTrue(any("does not match" in l for l in self.logs))

    def test_first_error_stops_the_run_and_counts_against_the_cap(self):
        self.assertEqual(self.run_it(arr=Fake(fail=("PUT", "/movie/1")))[0], 1)
        self.assertEqual(self.deletes(), [])
        self.assertFalse(any(c[0] == "sonarr" for c in self.arr.calls))
        self.assertTrue(any("stopped" in l for l in self.logs))

    def test_the_0440_cutoff_is_checked_before_every_title(self):
        times = iter([NIGHT, NIGHT, NIGHT.replace(minute=41)] + [NIGHT.replace(minute=41)] * 10)
        self.assertEqual(self.run_it(clock=lambda: next(times)), (1, 0))
        self.assertTrue(any("04:40" in l for l in self.logs))
        self.assertEqual(self.run_it(clock=lambda: NIGHT.replace(minute=41)), (0, 0))

    def test_series_without_tvdb_id_is_skipped_before_counting(self):
        keyed = keys(rt.Library(self.titles, []))
        keyed["tv/2001"].tvdb = None
        self.assertEqual(self.run_it(cap=1, overrides={"movie/1001": True}), (1, 0))
        self.assertEqual([c[2] for c in self.arr.calls if c[1] == "PUT"], ["/series/14"])

    def test_leaving_soon_days_count_only_from_switch_on(self):
        soon = {k: {"since": "2027-01-01", "p": False} for k in night().soon}
        self.assertEqual(self.run_it(n=night(soon=soon, first_on=datetime.date(2027, 2, 5)), switch=rt.Switch(True, datetime.date(2027, 2, 5)))[0], 0)

    def test_per_night_cap(self):
        self.assertEqual(self.run_it(cap=1), (1, 0))
        self.assertEqual(self.deletes(), ["/moviefile/101"])

    def test_refused_on_any_data_problem(self):
        self.assertEqual(self.run_it(n=night(problems=["keep.json unreadable"])), (0, 0))
        self.assertEqual(self.arr.calls, [])
        self.assertTrue(any("keep.json unreadable" in l for l in self.logs))

    def test_refused_outside_the_night_window_without_clock_or_with_a_bad_switch_date(self):
        for kw in ({"when": NIGHT.replace(hour=12)}, {"n": night(clock_ok=False)}, {"switch": rt.Switch(True, datetime.date(2027, 2, 12))},
                   {"n": night(first_on=datetime.date(2027, 1, 1))}):
            self.logs.clear()
            self.assertEqual(self.run_it(**kw), (0, 0), kw)
            self.assertEqual(self.arr.calls, [])

    def test_grace_after_switch_on_holds_overdue_titles(self):
        self.assertEqual(self.run_it(switch=rt.Switch(True, datetime.date(2027, 2, 1)), n=night(first_on=datetime.date(2027, 2, 1))), (0, 0))

    def test_only_after_seven_days_of_leaving_soon(self):
        soon = night().soon
        soon["movie/1001"] = {"since": "2027-02-05", "p": False}
        del soon["tv/2001"]
        self.run_it(n=night(soon=soon))
        self.assertFalse(any(c[2] in ("/movie/1", "/series/11") for c in self.arr.calls))

    def test_titles_someone_is_watching_are_skipped(self):
        self.run_it(n=night(watching={"movie/1001"}))
        self.assertNotIn("/moviefile/101", self.deletes())

    def test_queue_items_and_fresh_imports_are_skipped(self):
        self.run_it(n=night(busy={"movie/1001"}))
        self.assertNotIn("/moviefile/101", self.deletes())
        self.titles[0].added_at = NIGHT - datetime.timedelta(hours=2)
        self.run_it()
        self.assertNotIn("/moviefile/101", self.deletes())

    def test_space_deletions_have_their_own_cap_and_need_the_hdd_to_drop(self):
        for k in ("movie/1001", "tv/2001", "tv/3999"):
            self.e[k]["due"] = "2027-05-01"
            self.e[k]["space"] = "2027-02-10"
        self.assertEqual(self.run_it(space_cap=1), (1, 1))
        self.assertEqual(self.run_it(n=night(last={"spaceDeleted": 1, "hddUsed": 50}, hdd_used=60)), (0, 0))
        self.assertTrue(any("did not drop" in l for l in self.logs))
        self.assertEqual(self.run_it(n=night(last={"spaceDeleted": 1, "hddUsed": 50}, hdd_used=40))[1], 3)

    def library_pool(self, d):
        pool = pathlib.Path(d)
        film = pool / "media/movies/New Film (2025)"
        season = pool / "media/tv/New Show (2025)/Season 01"
        kept = pool / "media/movies/Old Film (1990)"
        for f in (film / "New Film (2025).mkv", film / "New Film (2025) - Phone 1080p.mkv", film / "notes.txt", film / ".New Film (2025) - Phone 1080p.mkv.partial",
                  season / "New Show (2025) - S01E01 - Phone 1080p.mkv", season / "New Show S01E01.mkv", kept / "Old Film (1990) - Phone 1080p.mkv"):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x")
        (pool / ".recyclebin").mkdir()
        return pool

    def test_phone_versions_go_to_the_same_recycle_bin_with_the_title(self):
        with tempfile.TemporaryDirectory() as d:
            pool = self.library_pool(d)
            old = pool / ".recyclebin/New Film (2025)/New Film (2025) - Phone 1080p.mkv"
            old.parent.mkdir()
            old.write_bytes(b"earlier")
            self.run_it(pool=pool)
            self.assertFalse((pool / "media/movies/New Film (2025)/New Film (2025) - Phone 1080p.mkv").exists())
            self.assertTrue((pool / ".recyclebin/New Film (2025)/New Film (2025) - Phone 1080p_2.mkv").exists())
            self.assertEqual(old.read_bytes(), b"earlier")
            self.assertTrue((pool / ".recyclebin/New Show (2025)/Season 01/New Show (2025) - S01E01 - Phone 1080p.mkv").exists())
            # the arr's own files are the arr's job; other files and a phone copy still being placed stay; a kept title keeps its phone version
            for f in ("media/movies/New Film (2025)/New Film (2025).mkv", "media/movies/New Film (2025)/notes.txt", "media/movies/New Film (2025)/.New Film (2025) - Phone 1080p.mkv.partial",
                      "media/tv/New Show (2025)/Season 01/New Show S01E01.mkv", "media/movies/Old Film (1990)/Old Film (1990) - Phone 1080p.mkv"):
                self.assertTrue((pool / f).exists(), f)
            self.assertTrue(any("phone version" in l and "recycle bin" in l for l in self.logs))

    def test_an_own_upscale_goes_to_the_recycle_bin_with_the_title(self):
        with tempfile.TemporaryDirectory() as d:
            pool = self.library_pool(d)
            (pool / "media/movies/New Film (2025)/New Film (2025) - 2160p upscale.mkv").write_bytes(b"4k")
            self.run_it(pool=pool)
            self.assertFalse((pool / "media/movies/New Film (2025)/New Film (2025) - 2160p upscale.mkv").exists())
            self.assertTrue((pool / ".recyclebin/New Film (2025)/New Film (2025) - 2160p upscale.mkv").exists())

    def test_a_phone_version_on_another_disk_is_copied_then_removed_like_the_arrs_do(self):
        # the pool answers EXDEV for a rename off the HDD branch (the bin lives on the SSDs)
        with tempfile.TemporaryDirectory() as d:
            pool = self.library_pool(d)
            src = pool / "media/movies/New Film (2025)/New Film (2025) - Phone 1080p.mkv"
            src.write_bytes(b"phone")
            real = os.rename

            def rename(a, b):
                if ".partial" not in str(a):
                    raise OSError(18, "Invalid cross-device link")
                return real(a, b)
            rt.os.rename = rename
            try:
                dest = rt.recycle(src, pool)
            finally:
                rt.os.rename = real
            self.assertEqual(dest, pool / ".recyclebin/New Film (2025)/New Film (2025) - Phone 1080p.mkv")
            self.assertEqual(dest.read_bytes(), b"phone")
            self.assertFalse(src.exists())
            self.assertEqual([f.name for f in dest.parent.iterdir()], [dest.name])

    def test_a_failed_title_is_reported_as_failed_not_deleted(self):
        n = night()
        self.run_it(arr=Fake(fail=("PUT", "/movie/1")), n=n)
        self.assertEqual(n.failed, ["movie/1001"])
        rec = rt.night_record({"firstOn": "2026-12-01"}, NIGHT.date(), 10, 1, 0, n.failed)
        self.assertEqual((rec["deleted"], rec["failed"], rec["firstOn"]), (0, ["movie/1001"], "2026-12-01"))

    def test_a_clean_run_has_no_failures(self):
        n = night()
        self.run_it(n=n)
        self.assertEqual(n.failed, [])
        self.assertEqual(rt.night_record({}, NIGHT.date(), 10, 2, 1, [])["deleted"], 2)

    def test_phone_versions_stay_when_the_arr_delete_fails(self):
        with tempfile.TemporaryDirectory() as d:
            pool = self.library_pool(d)
            self.run_it(arr=Fake(fail=("DELETE", "/moviefile/101")), pool=pool)
            self.assertTrue((pool / "media/movies/New Film (2025)/New Film (2025) - Phone 1080p.mkv").exists())
            self.assertEqual(list((pool / ".recyclebin").iterdir()), [])

    def test_a_phone_version_that_cannot_be_moved_stops_the_run(self):
        with tempfile.TemporaryDirectory() as d:
            pool = self.library_pool(d)
            (pool / ".recyclebin").rmdir()
            (pool / ".recyclebin").write_bytes(b"not a folder")
            self.assertEqual(self.run_it(pool=pool, gone_file=pool / "gone.json")[0], 1)
            self.assertFalse(any(c[0] == "sonarr" for c in self.arr.calls))
            # its arr files are already gone: the title is recorded as gone all the same
            self.assertEqual([g["key"] for g in rt.read_gone(pool / "gone.json")], ["movie/1001"])
            self.assertTrue(any("phone version" in l and "stopped" in l for l in self.logs))

    def test_deletions_are_recorded_with_seerr_keys(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d, "gone.json")
            self.run_it(gone_file=p)
            self.assertEqual(sorted(g["key"] for g in rt.read_gone(p)), ["movie/1001", "tv/2001", "tv/3999"])
            self.assertEqual({g["key"]: g.get("tvdb") for g in rt.read_gone(p)}["tv/3999"], 9014)


class Units(unittest.TestCase):
    def test_delete_run_after_the_night_jobs_inside_the_window_with_the_media_lock(self):
        d = HERE.parent / "systemd"
        self.assertIn("OnCalendar=*-*-* 04:31:00 Europe/Zurich", (d / "retention-delete.timer").read_text())
        self.assertIn(" /run/lock", (d / "retention-delete.service").read_text())
        self.assertIn(" /srv/video/media /srv/video/.recyclebin", (d / "retention-delete.service").read_text())
        self.assertTrue(rt.in_night(datetime.datetime(2027, 1, 1, 4, 31, tzinfo=TZ)))
        self.assertLess(rt.LOCK_WAIT, 9 * 60)


class JellyfinLists(unittest.TestCase):
    def test_leaving_soon_and_gone_as_own_list_rows(self):
        lib = library()
        today = datetime.date(2027, 1, 25)
        e = rt.classify(lib.titles, {}, set(), set(), set(), (100, 10), today, kept=stored(lib, today))
        gone = [{"key": "movie/1005", "t": "Niche Film", "y": 2022, "at": "2027-01-20"}, {"key": "bad"}]
        doc = rt.jellyfin_lists(e, {}, gone, today, datetime.date(2026, 12, 1))
        rows = {l["id"]: l for l in doc["lists"]}
        self.assertEqual(rows["user-retention-leaving"]["items"], [{"k": "movie", "id": 1001}])
        self.assertEqual(rows["user-retention-gone"]["items"], [{"k": "movie", "id": 1005}])

    def test_gone_records_are_kept_capped_and_count_the_recycle_bin(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d, "gone.json")
            for i in range(3):
                rt.record_gone(p, f"movie/{i + 1}", f"T{i}", 2020, datetime.date(2027, 1, 1 + i), cap=2, hdd_bytes=GIB)
            self.assertEqual([g["key"] for g in rt.read_gone(p)], ["movie/3", "movie/2"])
            self.assertEqual(rt.recycle_pending(rt.read_gone(p), datetime.date(2027, 1, 9)), GIB)


if __name__ == "__main__":
    unittest.main()
