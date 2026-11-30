import datetime
import importlib.util
import pathlib
import unittest
import urllib.error

_spec = importlib.util.spec_from_file_location("suggest_lists", pathlib.Path(__file__).with_name("suggest_lists.py"))
sl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sl)

NOW = datetime.datetime(2026, 11, 30, 4, 39)
SPEC = {"id": "s", "tmdb": {9648}, "genres": {"horror", "thriller"}, "rating": 6.0, "votes": 2000}


def show(tid, date, genres=(18,)):
    return {"id": tid, "firstAirDate": date, "genreIds": list(genres)}


class Mdb:
    """MDBList fake: ratings by TMDB id, counts the requests."""

    def __init__(self, data, fail=None):
        self.data, self.fail, self.calls = data, fail, []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, list(body["ids"]) if body else None))
        if self.fail:
            raise self.fail
        if path == "/user":
            return {"api_requests_count": 12, "api_requests": 1000}
        return [{"ids": {"tmdb": i}, "ratings": [{"source": "imdb", "value": self.data[i][0], "votes": self.data[i][1]}],
                 "genres": [{"title": g} for g in self.data[i][2]]} for i in body["ids"] if i in self.data]


class Seerr:
    def __init__(self, per_region, providers=None):
        self.per_region, self.providers, self.paths = per_region, providers, []

    def __call__(self, path):
        self.paths.append(path)
        region = path.split("watchRegion=")[1].split("&")[0]
        if path.startswith("/api/v1/watchproviders"):
            return (self.providers or {}).get(region, [{"id": 8}, {"id": 337}])
        page = int(path.split("page=")[1].split("&")[0])
        rows = self.per_region.get(region, [])
        return {"results": rows[(page - 1) * 2:page * 2], "totalPages": (len(rows) + 1) // 2}


class Qualifies(unittest.TestCase):
    def test_cutoff_and_genres(self):
        t = {"g": [18]}
        self.assertTrue(sl.qualifies(SPEC, t, {"r": 6.0, "v": 2000, "g": ["horror"]}))
        self.assertTrue(sl.qualifies(SPEC, {"g": [9648]}, {"r": 7, "v": 9000, "g": []}))
        self.assertFalse(sl.qualifies(SPEC, t, {"r": 5.9, "v": 90000, "g": ["horror"]}))
        self.assertFalse(sl.qualifies(SPEC, t, {"r": 8, "v": 1999, "g": ["horror"]}))
        self.assertFalse(sl.qualifies(SPEC, t, {"r": 8, "v": 5000, "g": ["drama"]}))
        self.assertFalse(sl.qualifies(SPEC, t, {"r": None, "v": None, "g": ["horror"]}))
        self.assertFalse(sl.qualifies(SPEC, t, None))


class RatingsCache(unittest.TestCase):
    def test_batches_of_200_counted_and_cached(self):
        mdb = Mdb({i: (7, 3000, ["Horror"]) for i in range(1, 451)})
        state = {}
        r = sl.Ratings(mdb, state, NOW, cap=10)
        r.lookup(list(range(1, 451)))
        self.assertEqual([len(c[2]) for c in mdb.calls], [200, 200, 50])
        self.assertEqual(state["mdblist"]["n"], 3)
        self.assertEqual(state["mdblist"]["day"], sl.utc_day(NOW))
        self.assertEqual(r.get(5), {"r": 7, "v": 3000, "g": ["horror"]} | {"at": NOW.isoformat(timespec="seconds")})
        r.lookup(list(range(1, 451)))
        self.assertEqual(len(mdb.calls), 3)

    def test_unknown_title_is_cached_without_rating(self):
        r = sl.Ratings(Mdb({}), {}, NOW)
        r.lookup([77])
        self.assertIsNone(r.get(77)["r"])

    def test_weekly_refresh_and_new_utc_day_resets_the_count(self):
        mdb = Mdb({1: (7, 3000, [])})
        state = {}
        sl.Ratings(mdb, state, NOW).lookup([1])
        later = NOW + datetime.timedelta(days=8)
        r = sl.Ratings(mdb, state, later)
        self.assertEqual(state["mdblist"]["n"], 0)
        r.lookup([1])
        self.assertEqual(len(mdb.calls), 2)
        self.assertEqual(state["mdblist"]["n"], 1)

    def test_cap_stops_lookups(self):
        mdb = Mdb({i: (7, 3000, []) for i in range(1, 1001)})
        state = {"mdblist": {"day": sl.utc_day(NOW), "n": 19}}
        r = sl.Ratings(mdb, state, NOW, cap=20)
        with self.assertRaises(sl.Capped):
            r.lookup(list(range(1, 1001)))
        self.assertEqual(len(mdb.calls), 1)
        self.assertEqual(state["mdblist"]["n"], 20)
        self.assertTrue(r.capped)
        self.assertTrue(r.fresh(200) and not r.fresh(201))

    def test_429_counts_as_capped(self):
        r = sl.Ratings(Mdb({}, fail=urllib.error.HTTPError("u", 429, "x", None, None)), {}, NOW)
        with self.assertRaises(sl.Capped):
            r.lookup([1])

    def test_account_reads_user(self):
        self.assertEqual(sl.account(Mdb({})), (12, 1000))


class Build(unittest.TestCase):
    def test_newest_first_only_qualifying_on_subscription(self):
        seerr = Seerr({"CH": [show(1, "2026-11-20"), show(2, "2026-11-10"), show(3, "2026-10-01"), show(4, "2025-01-01")],
                       "US": [show(5, "2026-11-15"), show(2, "2026-11-10"), show(6, "2024-05-05")]})
        mdb = Mdb({1: (6.5, 2500, ["Horror"]), 2: (8, 90000, ["Thriller"]), 3: (9, 100000, ["Comedy"]), 4: (7, 9000, ["Horror"]),
                   5: (7, 9000, ["Horror"]), 6: (7, 9000, ["Horror"])})
        subs = {1: True, 2: True, 4: True, 5: False, 6: True}
        picked, info = sl.build(seerr, sl.Ratings(mdb, {}, NOW), subs.get, "2026-11-30", lists=[SPEC], size=3, regions=("CH", "US"), step=1)
        self.assertEqual(picked["s"], [1, 2, 4])
        self.assertTrue(all("sortBy=first_air_date.desc" in p and "firstAirDateLte=2026-11-30" in p and "language" not in p for p in seerr.paths if "discover" in p))
        self.assertIn("watchProviders=8%7C337", next(p for p in seerr.paths if "discover" in p))

    def test_a_list_waits_for_regions_still_reading_newer_dates(self):
        # CH is read up to 2026-01 after its first page; US still holds a newer title on its second page.
        seerr = Seerr({"CH": [show(1, "2026-11-20"), show(2, "2026-01-01"), show(3, "2025-01-01")],
                       "US": [show(4, "2026-11-25"), show(5, "2026-11-24"), show(6, "2026-06-01")]})
        mdb = Mdb({i: (7, 9000, ["Horror"]) for i in range(1, 7)})
        picked, _ = sl.build(seerr, sl.Ratings(mdb, {}, NOW), lambda i: True, "2026-11-30", lists=[SPEC], size=4, regions=("CH", "US"), step=1)
        self.assertEqual(picked["s"], [4, 5, 1, 6])

    def test_cap_keeps_cached_ratings_only(self):
        seerr = Seerr({"CH": [show(i, f"2026-11-{30 - i:02d}") for i in range(1, 9)]})
        mdb = Mdb({i: (7, 9000, ["Horror"]) for i in range(1, 9)})
        state = {"mdblist": {"day": sl.utc_day(NOW), "n": 20}}
        r = sl.Ratings(mdb, state, NOW, cap=20)
        r.cache["3"] = {"r": 7, "v": 9000, "g": ["horror"], "at": NOW.isoformat()}
        picked, info = sl.build(seerr, r, lambda i: True, "2026-11-30", lists=[SPEC], size=5, regions=("CH",), step=1)
        self.assertEqual(mdb.calls, [])
        self.assertEqual(picked["s"], [3])
        self.assertIn("cap 20", info["note"])

    def test_fewer_titles_than_wanted_when_everything_is_read(self):
        seerr = Seerr({"CH": [show(1, "2026-11-20")]})
        picked, info = sl.build(seerr, sl.Ratings(Mdb({1: (7, 9000, ["Horror"])}), {}, NOW), lambda i: True, "2026-11-30", lists=[SPEC], size=50, regions=("CH",))
        self.assertEqual(picked["s"], [1])
        self.assertEqual(info["note"], "every region read to its end")

    def test_unknown_subscription_is_left_out(self):
        seerr = Seerr({"CH": [show(1, "2026-11-20"), show(2, "2026-11-19")]})
        mdb = Mdb({1: (7, 9000, ["Horror"]), 2: (7, 9000, ["Horror"])})
        picked, _ = sl.build(seerr, sl.Ratings(mdb, {}, NOW), {1: None, 2: True}.get, "2026-11-30", lists=[SPEC], size=5, regions=("CH",))
        self.assertEqual(picked["s"], [2])


if __name__ == "__main__":
    unittest.main()
