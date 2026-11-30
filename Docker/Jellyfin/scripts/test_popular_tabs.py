import datetime
import importlib.util
import json
import pathlib
import tempfile
import unittest
import urllib.parse

_spec = importlib.util.spec_from_file_location("popular_tabs", pathlib.Path(__file__).with_name("popular_tabs.py"))
pt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pt)

NOW = datetime.datetime(2026, 11, 30, 4, 20)
TODAY = NOW.date().isoformat()


def params(path):
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(path).query))


def movie(tid, pop=1.0, genres=(18,), lang="en", date="2010-01-01", votes=500):
    return {"id": tid, "popularity": pop, "genreIds": list(genres), "originalLanguage": lang, "releaseDate": date, "voteCount": votes}


def show(tid, pop=1.0, genres=(18,), lang="en", date="2010-01-01", origin=("US",), votes=50):
    return {"id": tid, "popularity": pop, "genreIds": list(genres), "originalLanguage": lang, "firstAirDate": date, "originCountry": list(origin), "voteCount": votes}


class Seerr:
    """Seerr fake: discover filters titles by provider, language, genre and dates; details give the CH flatrate providers."""

    def __init__(self, titles, on=None, flat=None, per_page=2):
        self.titles, self.on, self.flat, self.per_page, self.paths = titles, on or {}, flat, per_page, []

    def __call__(self, path):
        self.paths.append(path)
        if "/discover/" not in path:
            tid = int(path.split("?")[0].rsplit("/", 1)[1])
            provs = self.flat.get(tid, []) if self.flat is not None else [p for p, ids in self.on.items() if tid in ids]
            return {"watchProviders": [{"iso_3166_1": "CH", "flatrate": [{"id": p} for p in provs], "buy": [{"id": 150}]}]}
        q = params(path)
        rows = list(self.titles)
        if "watchProviders" in q:
            want = {int(p) for p in q["watchProviders"].split("|")}
            rows = [t for t in rows if any(t["id"] in self.on.get(p, ()) for p in want)]
        if "language" in q:
            rows = [t for t in rows if t["originalLanguage"] in q["language"].split("|")]
        if "genre" in q:
            rows = [t for t in rows if set(int(g) for g in q["genre"].split("|")) & set(t["genreIds"])]
        if "voteCountGte" in q:
            rows = [t for t in rows if t["voteCount"] >= int(q["voteCountGte"])]
        for key, op in (("Gte", lambda a, b: a >= b), ("Lte", lambda a, b: a <= b)):
            for name in ("primaryReleaseDate", "firstAirDate"):
                if name + key in q:
                    rows = [t for t in rows if op(t.get("releaseDate") or t.get("firstAirDate"), q[name + key])]
        rows.sort(key=lambda t: -t["popularity"])
        page = int(q.get("page", 1))
        n = self.per_page
        return {"results": rows[(page - 1) * n:page * n], "totalPages": (len(rows) + n - 1) // n, "totalResults": len(rows)}


class Mdb:
    def __init__(self, data):
        self.data, self.calls = data, []

    def __call__(self, method, path, body=None):
        self.calls.append((path, list(body["ids"]) if body else None))
        if path == "/user":
            return {"api_requests_count": 30, "api_requests": 1000}
        return [{"ids": {"tmdb": i}, "ratings": [{"source": "imdb", "value": self.data[i][0], "votes": self.data[i][1]}],
                 "genres": [{"title": g} for g in self.data[i][2]], "language": self.data[i][3] if len(self.data[i]) > 3 else "en", "country": "us"}
                for i in body["ids"] if i in self.data]


def ratings(data, counter=None, cap=800):
    return pt.Ratings(Mdb(data), {} if counter is None else counter, {}, NOW, cap=cap)


class Weighted(unittest.TestCase):
    def test_formula(self):
        self.assertAlmostEqual(pt.weighted(8.0, 10000, 10000, 7.0), 7.5)
        self.assertAlmostEqual(pt.weighted(9.0, 990000, 10000, 7.0), 0.99 * 9 + 0.01 * 7)


class Qualifies(unittest.TestCase):
    def test_classics_needs_rating_votes_and_age(self):
        r = {"r": 7.5, "v": 10000}
        self.assertTrue(pt.qualifies("classics", "movie", r, "2023-11-30", TODAY))
        self.assertFalse(pt.qualifies("classics", "movie", r, "2023-12-01", TODAY))
        self.assertFalse(pt.qualifies("classics", "movie", {"r": 7.4, "v": 99999}, "2000-01-01", TODAY))
        self.assertFalse(pt.qualifies("classics", "tv", {"r": 8, "v": 9999}, "2000-01-01", TODAY))
        self.assertFalse(pt.qualifies("classics", "movie", r, "", TODAY))

    def test_intriguing_vote_minimum_per_kind(self):
        self.assertTrue(pt.qualifies("intriguing", "tv", {"r": 6.4, "v": 5000}, "2026-11-01", TODAY))
        self.assertFalse(pt.qualifies("intriguing", "movie", {"r": 6.4, "v": 5000}, "2026-11-01", TODAY))
        self.assertTrue(pt.qualifies("intriguing", "movie", {"r": 6.4, "v": 10000}, "2026-11-01", TODAY))
        self.assertFalse(pt.qualifies("intriguing", "tv", {"r": None, "v": None}, "2020-01-01", TODAY))
        self.assertFalse(pt.qualifies("intriguing", "tv", None, "2020-01-01", TODAY))


class Genres(unittest.TestCase):
    def test_horror_series_from_mdblist(self):
        self.assertEqual(pt.genre_keys("tv", {"g": [9648, 18]}, {"g": ["horror", "drama"]})[0], "horror")

    def test_first_match_order_and_tmdb_fallback(self):
        self.assertEqual(pt.genre_keys("movie", {"g": [18, 53, 27]}, None)[0], "horror")
        self.assertEqual(pt.genre_keys("movie", {"g": [18, 80, 53]}, None)[0], "thriller")
        self.assertEqual(pt.genre_keys("tv", {"g": [10765, 18]}, {"g": []})[0], "scifi")
        self.assertEqual(pt.genre_keys("tv", {"g": [10762]}, None)[0], "family")
        self.assertEqual(pt.genre_keys("movie", {"g": [18]}, {"g": ["drama"]}), ["drama"])
        self.assertEqual(pt.genre_keys("movie", {"g": [37]}, {"g": ["western"]}), [])

    def test_assign_unique_first_match_capped(self):
        keys = {1: ["horror", "drama"], 2: ["drama"], 3: ["horror"], 4: ["thriller", "drama"], 5: []}
        out = pt.assign([1, 2, 3, 4, 5], keys.get, ["horror", "thriller", "drama"], 1)
        self.assertEqual(out, {"horror": [1], "thriller": [4], "drama": [2]})


class Regions(unittest.TestCase):
    def test_languages_and_anime(self):
        self.assertEqual(pt.region_keys("tv", {"lang": "da", "origin": ["DK"], "g": [80]}, None), ["nordic"])
        self.assertEqual(pt.region_keys("tv", {"lang": "ja", "origin": ["JP"], "g": [16]}, None), ["anime"])
        self.assertEqual(pt.region_keys("movie", {"lang": "ja", "g": [18]}, {"g": ["drama"], "c": "JP"}), ["japanese"])
        self.assertEqual(pt.region_keys("movie", {"lang": "ja", "g": [18]}, {"g": ["anime"], "c": "JP"}), ["anime"])
        self.assertEqual(pt.region_keys("movie", {"lang": "es", "g": [18]}, None), ["spanish"])
        self.assertEqual(pt.region_keys("movie", {"lang": "en", "g": [18]}, None), [])

    def test_swiss_made_goes_to_swiss_first(self):
        self.assertEqual(pt.region_keys("tv", {"lang": "fr", "origin": ["CH"], "g": [18]}, None)[0], "swiss")
        self.assertEqual(pt.region_keys("movie", {"lang": "fr", "g": [18]}, {"g": [], "c": "FR"}), ["french"])
        self.assertEqual(pt.region_keys("movie", {"lang": "de", "g": [18]}, None), ["swiss"])


class Shuffle(unittest.TestCase):
    def test_stable_within_the_week_new_next_week(self):
        ids = list(range(40))
        a = pt.shuffled(ids, "r", datetime.date(2026, 11, 30))
        self.assertEqual(a, pt.shuffled(ids, "r", datetime.date(2026, 12, 6)))
        self.assertNotEqual(a, pt.shuffled(ids, "r", datetime.date(2026, 12, 7)))
        self.assertNotEqual(a, pt.shuffled(ids, "s", datetime.date(2026, 11, 30)))
        self.assertEqual(sorted(a), ids)
        self.assertNotEqual(a, ids)


class RatingsLookup(unittest.TestCase):
    def test_kind_endpoint_batches_and_cache(self):
        data = {i: (7.0, 20000, ["Horror"]) for i in range(1, 451)}
        r = ratings(data)
        r.lookup("movie", list(range(1, 451)))
        self.assertEqual([p for p, _ in r.call.calls], ["/tmdb/movie"] * 3)
        self.assertEqual(len(r.call.calls[0][1]), 200)
        self.assertEqual(r.get("movie", 5), dict(r.get("movie", 5), r=7.0, v=20000, g=["horror"]))
        self.assertIsNone(r.get("tv", 5))
        r.lookup("movie", [1, 2])
        self.assertEqual(len(r.call.calls), 3)
        r.lookup("tv", [1])
        self.assertEqual(r.call.calls[-1], ("/tmdb/show", [1]))
        self.assertEqual(r.counter["n"], 4)
        self.assertEqual(r.spent, 4)

    def test_cap_shared_with_the_daily_counter(self):
        counter = {"day": "2026-11-30", "n": 799}
        r = ratings({i: (7.0, 1, []) for i in range(400)}, counter, cap=800)
        with self.assertRaises(pt.Capped):
            r.lookup("tv", list(range(400)))
        self.assertEqual(counter["n"], 800)
        old = {"day": "2026-11-29", "n": 799}
        ratings({}, old)
        self.assertEqual(old, {"day": "2026-11-30", "n": 0})

    def test_account_raises_the_count(self):
        r = ratings({})
        r.counter["n"] = 3
        pt.sync_account(r)
        self.assertEqual(r.counter["n"], 30)


class Discover(unittest.TestCase):
    def test_splits_dates_beyond_the_page_limit(self):
        titles = [movie(i, pop=i, date=f"{1950 + i}-06-01") for i in range(1, 41)]
        s = Seerr(titles)
        pages = [0]
        out = pt.discover_all(s, "movie", {"voteCountGte": "1"}, pages, start="1900-01-01", end=TODAY, limit=5)
        self.assertEqual(sorted(out), list(range(1, 41)))
        self.assertTrue(any("primaryReleaseDateLte" in p for p in s.paths))
        self.assertEqual(pages[0], len(s.paths))


TOPS = {"movie": [11, 12], "tv": []}


def popular_world():
    titles = [movie(i, pop=100 - i, genres=(27,) if i % 3 == 0 else (35,)) for i in range(1, 41)]
    titles += [movie(50 + i, pop=10 - i * 0.1, lang="da") for i in range(10)]
    on = {8: set(range(1, 30)) | set(range(50, 60)), 119: set(range(25, 41)), 150: set(range(1, 41)), 691: {3, 4}}
    flat = {i: [8] for i in range(1, 30)}
    flat.update({i: [119] for i in range(30, 41)})
    flat.update({i: [8] for i in range(50, 60)})
    return Seerr(titles, on=on, flat=flat, per_page=5)


class PopularTab(unittest.TestCase):
    def build(self, stages=pt.STAGES):
        s = popular_world()
        rows, stats = pt.build(s, ratings({}), pt.Providers(s, {}, NOW), TOPS, NOW, kinds=("movie",), tabs=("popular",), stages=stages,
                               services=[(8, "Netflix"), (119, "Prime Video"), (150, "blue TV"), (691, "Play Suisse")])
        return {r["id"]: r for r in rows["movie"]["popular"]}, s

    def test_top_is_netflix_then_popularity_without_duplicates(self):
        rows, _ = self.build()
        top = rows["tab-popular-movie-top"]
        self.assertEqual(top["ids"][:3], [11, 12, 1])
        self.assertEqual(len(top["ids"]), 20)
        self.assertEqual(len(set(top["ids"])), 20)
        self.assertTrue(top["ranked"])
        self.assertEqual(top["type"], "top")

    def test_service_rows_need_flatrate(self):
        rows, _ = self.build()
        self.assertEqual(rows["tab-popular-movie-service-8"]["ids"][:3], [1, 2, 3])
        self.assertEqual(rows["tab-popular-movie-service-119"]["ids"], list(range(30, 41)))
        self.assertEqual(rows["tab-popular-movie-service-150"]["ids"], [])
        self.assertEqual(rows["tab-popular-movie-service-8"]["en"], "Netflix")

    def test_free_service_trusts_discover(self):
        rows, _ = self.build()
        self.assertEqual(rows["tab-popular-movie-service-691"]["ids"], [3, 4])

    def test_genre_and_region_rows_unique_shuffled(self):
        rows, _ = self.build()
        horror = rows["tab-popular-movie-genre-horror"]
        self.assertEqual(sorted(horror["ids"]), [i for i in range(3, 41, 3)])
        self.assertFalse(horror["ranked"])
        self.assertEqual((horror["en"], horror["de"]), ("Horror", "Horror"))
        self.assertEqual(rows["tab-popular-movie-genre-comedy"]["de"], "Komödie")
        self.assertFalse(set(horror["ids"]) & set(rows["tab-popular-movie-genre-comedy"]["ids"]))
        nordic = rows["tab-popular-movie-region-nordic"]
        self.assertEqual(sorted(nordic["ids"]), list(range(50, 60)))
        self.assertEqual(nordic["type"], "region")

    def test_stage_limits_the_rows(self):
        rows, _ = self.build(stages=("genres",))
        self.assertTrue(all(r["type"] == "genre" for r in rows.values()))


def rated_world():
    titles = [movie(i, pop=i, date="2000-01-01", genres=(27,) if i < 5 else (18,), votes=200) for i in range(1, 13)]
    titles.append(movie(99, date="2000-01-01", votes=5))
    data = {i: (round(6.0 + i * 0.2, 1), 20000 + i, ["Horror"] if i < 5 else ["Drama"]) for i in range(1, 13)}
    data[99] = (9.9, 900000, ["Drama"])
    on = {8: {2, 4, 10, 12}, 119: set(range(1, 13)), 691: {3, 11}}
    flat = {2: [8], 4: [8], 10: [8], 12: [8]}
    return Seerr(titles, on=on, flat=flat, per_page=3), data


class RatedTabs(unittest.TestCase):
    def test_top_by_weighted_rating_and_services_by_flatrate(self):
        s, data = rated_world()
        rows, stats = pt.build(s, ratings(data), pt.Providers(s, {}, NOW), TOPS, NOW, kinds=("movie",), tabs=("classics", "intriguing"),
                               services=[(8, "Netflix"), (119, "Prime Video"), (691, "Play Suisse")], prefilter={"movie": 100, "tv": 10})
        intr = {r["id"]: r for r in rows["movie"]["intriguing"]}
        self.assertEqual(intr["tab-intriguing-movie-top"]["ids"], [12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2])
        self.assertEqual(intr["tab-intriguing-movie-service-8"]["ids"], [12, 10, 4, 2])
        self.assertEqual(intr["tab-intriguing-movie-service-119"]["ids"], [])
        self.assertEqual(intr["tab-intriguing-movie-service-691"]["ids"], [11, 3])
        cls = {r["id"]: r for r in rows["movie"]["classics"]}
        self.assertEqual(cls["tab-classics-movie-top"]["ids"], [12, 11, 10, 9, 8])
        self.assertEqual(cls["tab-classics-movie-top"]["en"], "Top Classics & gems")
        self.assertEqual(sorted(intr["tab-intriguing-movie-genre-horror"]["ids"]), [2, 3, 4])
        self.assertEqual(stats["movie"]["candidates"], 12)


class Rotation(unittest.TestCase):
    def test_one_stage_per_run_cached_a_week(self):
        state, built = {}, []

        def build(stage):
            built.append(stage)
            return {"movie": {t: [{"id": f"tab-{t}-movie-{stage}", "type": "genre" if stage == "genres" else "region" if stage == "regions" else "top",
                                   "en": "", "de": "", "ranked": False, "ids": list(range(9 if stage != "regions" else 3))}] for t in pt.TABS}}
        for day in range(4):
            pt.refresh(state, build, NOW + datetime.timedelta(days=day))
        self.assertEqual(built, ["services", "genres", "regions"])
        pt.refresh(state, build, NOW + datetime.timedelta(days=7))
        self.assertEqual(built[-1], "services")
        shown = pt.lists(state)
        self.assertEqual([r["id"] for r in shown["movie"]["popular"]], ["tab-popular-movie-services", "tab-popular-movie-genres"])

    def test_cap_keeps_the_cached_stage(self):
        state = {"tabs": {"services": {"at": NOW.isoformat(), "rows": {"movie": {}}}}}

        def build(stage):
            raise pt.Capped
        note = pt.refresh(state, build, NOW)
        self.assertIn("cap", note)
        self.assertEqual(state["tabs"]["services"]["rows"], {"movie": {}})


class Overlap(unittest.TestCase):
    def test_pairs_shared_and_top5(self):
        rows = [{"id": "a", "ids": [1, 2, 3, 4, 5, 6]}, {"id": "b", "ids": [6, 5, 9, 10, 11, 1]}]
        self.assertEqual(pt.overlap(rows), [("a", "b", 3, 1, 2, 2)])


class DryRun(unittest.TestCase):
    def test_changes_no_state(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            state_file = d / "state.json"
            state_file.write_text(json.dumps({"top": {"week": "2026-11-23", "movie": [], "tv": []}, "matches": {}, "mdblist": {"day": "2026-11-30", "n": 5}}))
            before = state_file.read_text()
            s, data = rated_world()

            class Io:
                seerr = s
                mdblist = Mdb(data)

                def owned(self):
                    return {"movie/12": "x"}
            with open(d / "log", "w") as log:
                code = pt.main(["--dry-run", "--out", str(d / "out.md")], io_=Io(), now=NOW, state_file=state_file, scratch=d / "scratch",
                               services=[(8, "Netflix")], prefilter={"movie": 100, "tv": 10}, out=log)
            self.assertEqual(code, 0)
            self.assertEqual(state_file.read_text(), before)
            text = (d / "out.md").read_text()
            self.assertIn("tab-intriguing-movie-top", text)
            self.assertIn("Overlap", text)
            self.assertTrue((d / "scratch" / "ratings.json").exists())
