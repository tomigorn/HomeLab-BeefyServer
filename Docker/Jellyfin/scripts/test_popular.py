import contextlib
import datetime
import importlib.util
import io
import json
import pathlib
import stat
import tempfile
import unittest
import urllib.error

_spec = importlib.util.spec_from_file_location("popular", pathlib.Path(__file__).with_name("popular.py"))
pop = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pop)
pop.RETENTION_FILE = pathlib.Path("/nonexistent/retention-lists.json")

HEAD = "country_name\tcountry_iso2\tweek\tcategory\tweekly_rank\tshow_title\tseason_title\tcumulative_weeks_in_top_10"


def tsv(*rows):
    return [HEAD] + ["\t".join(str(c) for c in r) for r in rows]


def hit(kind, tid, title, popularity, original=None):
    key, okey = ("title", "originalTitle") if kind == "movie" else ("name", "originalName")
    return {"mediaType": kind, "id": tid, key: title, okey: original or title, "popularity": popularity}


def seasons(*names, aired="2020-01-01"):
    return [{"seasonNumber": 0, "name": "Specials", "airDate": aired}] + [{"seasonNumber": i, "name": n, "airDate": aired} for i, n in enumerate(names, 1)]


def rel(title, size_gb=5.0, seeders=None, protocol="usenet"):
    return {"title": title, "size": int(size_gb * 1e9), "seeders": seeders, "protocol": protocol}


class Netflix(unittest.TestCase):
    def test_newest_week_of_the_country_only(self):
        lines = tsv(
            ("Switzerland", "CH", "2026-10-11", "Films", 1, "Old", "N/A", 3),
            ("Switzerland", "CH", "2026-10-18", "TV", 2, "The Diplomat", "The Diplomat: Season 4", 1),
            ("Switzerland", "CH", "2026-10-18", "Films", 1, "Animals", "N/A", 2),
            ("Switzerland", "CH", "2026-10-18", "TV", 1, "Below", "Below: Limited Series", 2),
            ("Germany", "DE", "2026-10-25", "Films", 1, "Elsewhere", "N/A", 1),
        )
        week = pop.parse_week(lines, "CH")
        self.assertEqual(week["week"], "2026-10-18")
        self.assertEqual([e["title"] for e in week["movie"]], ["Animals"])
        self.assertEqual([(e["rank"], e["title"], e["season"]) for e in week["tv"]], [(1, "Below", "Below: Limited Series"), (2, "The Diplomat", "The Diplomat: Season 4")])
        self.assertIsNone(week["movie"][0]["season"])

    def test_one_entry_per_title_at_its_best_rank_and_ranks_close_up(self):
        lines = tsv(
            ("Switzerland", "CH", "2026-11-01", "TV", 1, "Lupin", "Lupin: Part 4", 2),
            ("Switzerland", "CH", "2026-11-01", "TV", 2, "Below", "Below: Limited Series", 2),
            ("Switzerland", "CH", "2026-11-01", "TV", 3, "lupin", "Lupin: Part 1", 2),
            ("Switzerland", "CH", "2026-11-01", "TV", 4, "Lupin Rouge", "Lupin Rouge: Season 1", 2),
            ("Switzerland", "CH", "2026-11-01", "TV", 5, "Lupin", "Lupin: Part 3", 2),
            ("Switzerland", "CH", "2026-11-01", "Films", 1, "Animals", "N/A", 2),
            ("Switzerland", "CH", "2026-11-01", "Films", 2, "Animals", "N/A", 2),
            ("Switzerland", "CH", "2026-11-01", "Films", 3, "Armored", "N/A", 2),
        )
        week = pop.parse_week(lines, "CH")
        self.assertEqual([(e["rank"], e["title"], e["season"]) for e in week["tv"]], [(1, "Lupin", "Lupin: Part 4"), (2, "Below", "Below: Limited Series"), (3, "Lupin Rouge", "Lupin Rouge: Season 1")])
        self.assertEqual([(e["rank"], e["title"]) for e in week["movie"]], [(1, "Animals"), (2, "Armored")])

    def test_cached_week_with_repeated_shows_is_merged(self):
        top = {"week": "w", "movie": [], "tv": [{"rank": 1, "title": "Lupin", "season": "Lupin: Part 4"}, {"rank": 2, "title": "Below", "season": None}, {"rank": 3, "title": "Lupin", "season": "Lupin: Part 1"}]}
        self.assertEqual([(e["rank"], e["title"]) for e in pop.merge_week(top)["tv"]], [(1, "Lupin"), (2, "Below")])

    def test_no_rows_for_the_country(self):
        self.assertIsNone(pop.parse_week(tsv(("Germany", "DE", "2026-10-18", "Films", 1, "X", "N/A", 1)), "CH"))

    def test_due_week_is_out_on_tuesday(self):
        self.assertEqual(pop.due_week(datetime.datetime(2026, 10, 27, 22, 20)), "2026-10-25")
        self.assertEqual(pop.due_week(datetime.datetime(2026, 10, 26, 22, 20)), "2026-10-18")


class Match(unittest.TestCase):
    def test_exact_title_most_popular_of_the_kind(self):
        hits = [hit("tv", 1, "The Diplomat", 84.8), hit("tv", 2, "The Diplomat", 6.6), hit("movie", 3, "The Diplomat", 99)]
        self.assertEqual(pop.pick("The Diplomat", hits, "tv")["id"], 1)
        self.assertEqual(pop.pick("The Diplomat", hits, "movie")["id"], 3)

    def test_case_accents_punctuation_and_original_title(self):
        self.assertEqual(pop.pick("UNABOMBER", [hit("movie", 7, "Unabomber", 3)], "movie")["id"], 7)
        self.assertEqual(pop.pick("Amelie and Co", [hit("movie", 8, "Amélie & Co.", 2)], "movie")["id"], 8)
        self.assertEqual(pop.pick("La casa de papel", [hit("tv", 9, "Money Heist", 50, "La casa de papel")], "tv")["id"], 9)

    def test_no_loose_match(self):
        self.assertIsNone(pop.pick("Ice Age", [hit("movie", 1, "Ice Age: Collision Course", 40)], "movie"))

    def test_overrides(self):
        text = "# kind\tnetflix title\ttmdb id\ntv\tInstadocs: AI Gone Wild\t123\nmovie\tUNABOMBER\t456\n\n"
        self.assertEqual(pop.load_overrides(text), {("tv", "instadocs ai gone wild"): 123, ("movie", "unabomber"): 456})


class Season(unittest.TestCase):
    TODAY = "2026-10-29"

    def test_named(self):
        self.assertEqual(pop.season_number("The Diplomat", "The Diplomat: Season 4", seasons("1", "2", "3", "4"), self.TODAY), 4)
        self.assertEqual(pop.season_number("Peaky", "Peaky: Series 2", seasons("1", "2"), self.TODAY), 2)
        self.assertIsNone(pop.season_number("X", "X: Season 5", seasons("1"), self.TODAY))

    def test_limited_series_and_tmdb_season_names(self):
        self.assertEqual(pop.season_number("Below", "Below: Limited Series", seasons("Below"), self.TODAY), 1)
        s = seasons("Monster: The Jeffrey Dahmer Story", "The Lyle and Erik Menendez Story", "The Ed Gein Story")
        self.assertEqual(pop.season_number("Monster", "Monster: The Ed Gein Story", s, self.TODAY), 3)

    def test_unnamed_is_the_latest_aired(self):
        s = seasons("A", "B", "C")
        s[3]["airDate"] = "2027-03-01"
        self.assertEqual(pop.season_number("Show", None, s, self.TODAY), 2)
        self.assertEqual(pop.season_number("Show", "Show: Part 2", s, self.TODAY), 2)
        self.assertIsNone(pop.season_number("Show", None, [{"seasonNumber": 0}], self.TODAY))


class Release(unittest.TestCase):
    def ok(self, r, kind="movie", lang="en", title="Inception", year=2010, season=None, text=False):
        return pop.suitable(r, kind, lang, title, year, season, text)

    def test_resolution(self):
        self.assertEqual(self.ok(rel("Inception.2010.2160p.UHD.BluRay.x265-GRP", 30)), "2160p")
        self.assertEqual(self.ok(rel("Inception.2010.1080p.NF.WEB-DL.DDP5.1.H.264-TURG", 4.4)), "1080p")
        self.assertIsNone(self.ok(rel("inception.2010.720p.web.h264-jff")))
        self.assertIsNone(self.ok(rel("Inception [2010]")))

    def test_rejects_cams_and_tiny_files(self):
        self.assertIsNone(self.ok(rel("Inception.2010.1080p.HDCAM.x264")))
        self.assertIsNone(self.ok(rel("Inception.2010.1080p.TS.x264")))
        self.assertIsNone(self.ok(rel("Inception.2010.1080p.WEB.x264", 0.9)))

    def test_dub_without_original_is_rejected(self):
        self.assertIsNone(self.ok(rel("Inception.2010.German.1080p.BluRay.x264-GRP")))
        self.assertIsNone(self.ok(rel("Inception.(2010).VFF.2160p.DTS.5.1.HEVC-Serpico")))
        self.assertEqual(self.ok(rel("Inception.2010.German.DL.1080p.BluRay.x264-GRP")), "1080p")
        self.assertEqual(self.ok(rel("Inception.2010.BluRay.1080p.x265.10bit.2Audio.MNHD-FRDS", 7)), "1080p")
        self.assertEqual(self.ok(rel("Dark.S01.German.1080p.WEB.x264-GRP", 9), "tv", "de", "Dark", None, 1), "1080p")

    def test_torrents_need_a_seeder(self):
        self.assertIsNone(self.ok(rel("Inception.2010.1080p.WEB.x264", 5, 0, "torrent")))
        self.assertEqual(self.ok(rel("Inception.2010.1080p.WEB.x264", 5, 3, "torrent")), "1080p")

    def test_tv_sizes(self):
        self.assertEqual(self.ok(rel("The.Diplomat.US.S04E03.1080p.HEVC.x265-MeGusta", 0.6), "tv", "en", "The Diplomat", None, 4), "1080p")
        self.assertIsNone(self.ok(rel("The.Diplomat.US.S04E03.1080p.x265", 0.1), "tv", "en", "The Diplomat", None, 4))
        self.assertIsNone(self.ok(rel("The.Diplomat.S04.1080p.x265", 0.5), "tv", "en", "The Diplomat", None, 4))

    def test_text_search_needs_the_name(self):
        self.assertEqual(self.ok(rel("Inception 2010 1080p AMZN WEB-DL DDP5 1 H 265-ViSTA", 4, 10, "torrent"), text=True), "1080p")
        self.assertIsNone(self.ok(rel("Inception Behind the Scenes 2010 1080p WEB", 4, 10, "torrent"), text=True))
        self.assertIsNone(self.ok(rel("Inception 2003 1080p WEB", 4, 10, "torrent"), text=True))
        tv = rel("The.Diplomat.2023.S04.2160p.10bit.NF.WEBRip.DDP5.1.HEVC.x265-Vyndros", 23.5, 172, "torrent")
        self.assertEqual(pop.suitable(tv, "tv", "en", "The Diplomat", 2023, 4, True), "2160p")
        self.assertIsNone(pop.suitable(tv, "tv", "en", "The Diplomat", 2023, 3, True))

    def test_best(self):
        rs = [rel("Inception.2010.720p.x264"), rel("Inception.2010.1080p.WEB.x264"), rel("Inception.2010.2160p.WEB.x265", 20)]
        self.assertEqual(pop.best(rs, "movie", "en", "Inception", 2010, None, False), "2160p")
        self.assertIsNone(pop.best([], "movie", "en", "Inception", 2010, None, False))


class Lists(unittest.TestCase):
    def test_ranked_by_popularity_one_kind_deduped(self):
        found = [{"id": 2, "popularity": 10}, {"id": 1, "popularity": 50}, {"id": 3, "popularity": 30}, {"id": 1, "popularity": 50}]
        self.assertEqual(pop.ranked("tv", found, 2), [("tv", 1), ("tv", 3)])
        self.assertEqual(pop.ranked("movie", found, 5), [("movie", 1), ("movie", 3), ("movie", 2)])

    def test_row_ids_split_by_kind(self):
        genres = [("drama", "Drama", "Drama", "18", "18"), ("horror", "Horror", "Horror", "27", None)]
        self.assertEqual([(r, k) for r, k, _ in pop.row_ids([(8, "Netflix"), (119, "Prime Video")], genres)],
                         [("service-8-movie", "movie"), ("service-8-tv", "tv"), ("service-119-movie", "movie"), ("service-119-tv", "tv"),
                          ("genre-drama-movie", "movie"), ("genre-drama-tv", "tv"), ("genre-horror-movie", "movie")])

    def test_refs(self):
        self.assertEqual(pop.ref("movie", 5, None), "movie/5")
        self.assertEqual(pop.ref("tv", 5, 3), "tv/5/s3")

    def test_due(self):
        now = datetime.datetime(2026, 10, 29, 4, 39)
        self.assertTrue(pop.check_due(None, now))
        # no release: again the next night (also 04:39 after 22:20 the evening before); found: weekly
        self.assertFalse(pop.check_due({"res": None, "at": "2026-10-29T00:39:00"}, now))
        self.assertTrue(pop.check_due({"res": None, "at": "2026-10-28T04:39:00"}, now))
        self.assertTrue(pop.check_due({"res": None, "at": "2026-10-28T22:20:00"}, datetime.datetime(2026, 10, 29, 22, 20)))
        self.assertFalse(pop.check_due({"res": "1080p", "at": "2026-10-25T04:39:00"}, now))
        self.assertTrue(pop.check_due({"res": "1080p", "at": "2026-10-21T04:39:00"}, now))


class Script(unittest.TestCase):
    def test_script_is_json_and_cannot_close_the_tag(self):
        src = pop.script({"rows": [{"t": "</script><b>"}]})
        self.assertTrue(src.startswith("window.HssPopular = "))
        self.assertNotIn("</", src)
        self.assertEqual(json.loads(src[len("window.HssPopular = "):].rstrip().rstrip(";").replace("<\\/", "</")), {"rows": [{"t": "</script><b>"}]})


class OwnedQuery(unittest.TestCase):
    def test_owned_does_not_collapse_collections(self):
        import jellyfin_api
        seen = []
        real = jellyfin_api.api
        jellyfin_api.api = lambda method, path, body=None: seen.append(path) or {"Items": [{"Type": "Movie", "Id": "a", "ProviderIds": {"Tmdb": "1"}}]}
        try:
            self.assertEqual(pop.Io().owned(), {"movie/1": "a"})
        finally:
            jellyfin_api.api = real
        self.assertIn("CollapseBoxSetItems=false", seen[0])


    def test_trending_placeholders_never_count_as_owned(self):
        import jellyfin_api
        seen = []
        items = [{"Type": "Series", "Id": "ph", "ProviderIds": {"Tmdb": "5"}, "Path": "/config/trending/shows/X (2026)"},
                 {"Type": "Movie", "Id": "pm", "ProviderIds": {"Tmdb": "6"}, "Path": "/config/trending/library/Y (2026)/Y (2026).mp4"},
                 {"Type": "Series", "Id": "s", "ProviderIds": {"Tmdb": "7"}, "Path": "/media/tv/Z"}]
        real = jellyfin_api.api
        jellyfin_api.api = lambda method, path, body=None: seen.append(path) or {"Items": items}
        try:
            self.assertEqual(pop.Io().owned(), {"tv/7": "s"})
        finally:
            jellyfin_api.api = real
        self.assertIn("Path", seen[0])


class FakeIo:
    def __init__(self):
        self.searches, self.scripts, self.tsv_fetches, self.mdb = [], [], 0, []
        self.injector = {"CustomJavaScripts": []}
        self.keywords = [{"id": 18035, "name": "family"}]
        self.releases = {"movie/101": [rel("Animals.2026.1080p.NF.WEB-DL.x264", 4)], "tv/202/s4": [rel("The.Diplomat.US.S04E01.2160p.NF.WEB-DL.x265", 3)]}

    def tsv(self, known):
        self.tsv_fetches += 1
        return iter(tsv(
            ("Switzerland", "CH", "2026-10-18", "Films", 1, "Animals", "N/A", 2),
            ("Switzerland", "CH", "2026-10-18", "Films", 2, "Ghost", "N/A", 1),
            ("Switzerland", "CH", "2026-10-18", "Films", 3, "Nothing Found", "N/A", 1),
            ("Switzerland", "CH", "2026-10-18", "TV", 1, "The Diplomat", "The Diplomat: Season 4", 1),
        )), "lm"

    def seerr(self, path):
        if path.startswith("/api/v1/watchproviders"):
            return [{"id": 8, "name": "Netflix", "logoPath": "/nf.png"}]
        if path.startswith("/api/v1/search"):
            q = path.split("query=")[1].split("&")[0]
            return {"results": {"Animals": [hit("movie", 101, "Animals", 9)], "The%20Diplomat": [hit("tv", 202, "The Diplomat", 80)],
                                "Nothing%20Found": [hit("movie", 103, "Nothing Found", 1)], "Ghost": []}.get(q, [])}
        if path.startswith("/api/v1/discover/movies"):
            return {"results": [{"id": 104, "popularity": 90}, {"id": 101, "popularity": 50}] if "page=1" in path else []}
        if path.startswith("/api/v1/discover/tv") and "first_air_date.desc" in path:
            return {"results": [{"id": 202, "firstAirDate": "2023-04-20", "genreIds": [18]}] if "page=1&" in path else [], "totalPages": 1}
        if path.startswith("/api/v1/discover/tv"):
            return {"results": [{"id": 202, "popularity": 70}] if "page=1" in path else []}
        kind, tid = path.split("?")[0].split("/")[3:5]
        de = "language=de" in path
        base = {"originalLanguage": "en", "posterPath": f"/{tid}{'de' if de else ''}.jpg", "externalIds": {"imdbId": f"tt{tid}", "tvdbId": int(tid) * 10}}
        if kind == "movie":
            names = {"101": ("Animals", "Tiere"), "103": ("Nothing Found", "Nichts"), "104": ("Owned Film", "Eigener Film"), "105": ("Fifth Film", "Fünfter Film")}[tid]
            return dict(base, title=names[1] if de else names[0], releaseDate="2026-10-01", imdbId=f"tt{tid}")
        ss = seasons("1", "2", "3", "4")
        for x in ss:
            x["episodeCount"] = 61 if x["seasonNumber"] == 2 else 10
        return dict(base, name="Diplomatische Beziehungen" if de else "The Diplomat", firstAirDate="2023-04-20", seasons=ss, keywords=self.keywords,
                    watchProviders=[{"iso_3166_1": "CH", "flatrate": [{"id": 8}], "buy": []}, {"iso_3166_1": "FR", "flatrate": [], "buy": [{"id": 2}]}])

    def mdblist(self, method, path, body=None):
        self.mdb.append((method, path, body))
        if path == "/user":
            return {"api_requests_count": sum(1 for c in self.mdb if c[1] != "/user") + 5, "api_requests": 1000}
        return [{"ids": {"tmdb": i}, "ratings": [{"source": "imdb", "value": 8.0, "votes": 230000}], "genres": [{"title": "Drama"}, {"title": "Thriller"}]} for i in body["ids"]]

    def indexers(self):
        return {"NzbPlanet": 2, "NZBgeek": 1, "Knaben": 7}

    def search(self, params):
        self.searches.append(params)
        q = params["query"]
        key = "movie/" + q.split("tt")[1].rstrip("}") if "ImdbId" in q else ("tv/%d/s%s" % (int(q.split(":")[1].split("}")[0]) // 10, q.split("Season:")[1].rstrip("}")) if "TvdbId" in q else None)
        return self.releases.get(key, []) if params["indexerIds"] == 2 else []

    def owned(self):
        return {"movie/104": "jf104"}

    def injector_get(self):
        return self.injector

    def injector_put(self, config):
        self.scripts.append(config)
        self.injector = config

    def injector_lock(self):
        return contextlib.nullcontext()


class Main(unittest.TestCase):
    NOW = datetime.datetime(2026, 10, 21, 4, 39)

    def run_main(self, fake, sf, argv=(), now=None, sleep=None, suggestions=()):
        out = io.StringIO()
        code = pop.main(list(argv), io_=fake, now=now or self.NOW, state_file=sf, overrides_file=pathlib.Path("/nonexistent"), out=out, sleep=sleep or (lambda s: None),
                        services=[(8, "Netflix")], genres=[("drama", "Drama", "Drama", "18", "18")], allow_file=sf.with_name("allow.json"), prom_file=sf.with_name("p.prom"),
                        user_file=sf.with_name("user-lists.json"), lock_file=sf.with_name("popular.lock"), suggestions=list(suggestions))
        return code, out.getvalue()

    def data(self, fake):
        src = next(s["Script"] for s in fake.injector["CustomJavaScripts"] if s["Name"] == pop.NAME)
        return json.loads(src[len("window.HssPopular = "):].rstrip().rstrip(";").replace("<\\/", "</"))

    def test_rows_show_only_owned_or_found(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.assertEqual(self.run_main(fake, sf)[0], 0)
            data = self.data(fake)
            entry = fake.injector["CustomJavaScripts"][0]
            self.assertTrue(entry["RequiresAuthentication"])
            # every Netflix rank is listed: no release yet (n, checked date c) and not identified (u) included
            self.assertEqual([(i["r"], i["id"], i["f"], i.get("n"), i.get("c"), i.get("u")) for i in data["home"]["movies"]],
                             [(1, 101, "1080p", False, "2026-10-21", None), (2, None, None, True, None, True), (3, 103, None, True, "2026-10-21", None)])
            self.assertEqual(data["home"]["movies"][1]["t"], {"en": "Ghost", "de": "Ghost"})
            self.assertNotIn("x", data["home"]["movies"][2])
            self.assertEqual([(i["r"], i["id"], i["s"], i["f"], i["t"]["de"]) for i in data["home"]["shows"]], [(1, 202, 4, "2160p", "Diplomatische Beziehungen")])
            self.assertEqual([(r["id"], r["kind"], r["type"]) for r in data["rows"]],
                             [("service-8-movie", "movie", "service"), ("service-8-tv", "tv", "service"), ("genre-drama-movie", "movie", "genre"), ("genre-drama-tv", "tv", "genre")])
            row, shows = data["rows"][0], data["rows"][1]
            self.assertEqual((row["name"]["en"], row["logo"], shows["name"]["en"], shows["logo"]), ("Netflix", "/nf.png", "Netflix", "/nf.png"))
            self.assertEqual([(i["r"], i["k"], i["id"], i["o"], i["f"]) for i in row["items"]], [(1, "movie", 104, True, None), (2, "movie", 101, False, "1080p")])
            self.assertEqual([(i["r"], i["k"], i["id"], i["o"], i["f"]) for i in shows["items"]], [(1, "tv", 202, False, "2160p")])
            self.assertEqual(data["rows"][2]["name"], {"en": "Drama", "de": "Drama"})
            allow = json.loads(sf.with_name("allow.json").read_text())
            ids = {i["x"] for r in data["rows"] for i in r["items"] if i.get("x")}
            self.assertEqual(ids, set(allow["entries"]))
            self.assertNotIn("x", row["items"][0])
            self.assertEqual(sorted((e["kind"], e["tmdb"], e["season"], e["res"]) for e in allow["entries"].values()), [("movie", 101, None, "1080p"), ("tv", 202, 4, "2160p")])
            self.assertEqual(data["home"]["movies"][0]["x"], row["items"][1]["x"])
            self.assertGreaterEqual(len(next(iter(ids))), 16)
            n = len(fake.searches)
            self.assertNotIn("movie/104", json.dumps(fake.searches))
            # second run: everything cached, nothing searched, script unchanged
            self.run_main(fake, sf)
            self.assertEqual(len(fake.searches), n)
            self.assertEqual(len(fake.scripts), 1)
            self.assertEqual(set(json.loads(sf.with_name("allow.json").read_text())["entries"]), ids)
            # the next night the titles without a release are searched again, found ones are not
            self.run_main(fake, sf, now=self.NOW + datetime.timedelta(days=1))
            again = fake.searches[n:]
            self.assertTrue([p for p in again if "tt103" in p["query"]])
            self.assertFalse([p for p in again if "tt101" in p["query"] or "TvdbId:2020" in p["query"]])
            # a release shows up: the title flips to requestable
            fake.releases["movie/103"] = [rel("Nothing.Found.2026.1080p.WEB.x264", 4)]
            self.run_main(fake, sf, now=self.NOW + datetime.timedelta(days=2))
            nf = self.data(fake)["home"]["movies"][2]
            self.assertEqual((nf["f"], nf["n"]), ("1080p", False))
            self.assertIn(nf["x"], json.loads(sf.with_name("allow.json").read_text())["entries"])
            # a week later the found ones are checked again
            n = len(fake.searches)
            self.run_main(fake, sf, now=self.NOW + datetime.timedelta(days=9))
            self.assertTrue([p for p in fake.searches[n:] if "tt101" in p["query"]])

    def test_netflix_titles_differing_only_in_accents_are_matched_apart(self):
        class Twins(FakeIo):
            def tsv(self, known):
                self.tsv_fetches += 1
                return iter(tsv(("Switzerland", "CH", "2026-10-18", "Films", 1, "Am\u00e9lie", "N/A", 1), ("Switzerland", "CH", "2026-10-18", "Films", 2, "Amelie", "N/A", 1))), "lm"

            def seerr(self, path):
                if path.startswith("/api/v1/search"):
                    q = path.split("query=")[1].split("&")[0]
                    return {"results": {"Am%C3%A9lie": [hit("movie", 301, "Am\u00e9lie", 5)], "Amelie": [hit("movie", 302, "Amelie", 5)]}.get(q, [])}
                if path.startswith("/api/v1/movie/"):
                    tid = path.split("?")[0].split("/")[4]
                    return {"originalLanguage": "fr", "posterPath": None, "externalIds": {"imdbId": f"tt{tid}"}, "title": {"301": "Am\u00e9lie", "302": "Amelie"}[tid],
                            "releaseDate": "2001-04-25", "imdbId": f"tt{tid}"}
                return super().seerr(path)

        fake = Twins()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.assertEqual(self.run_main(fake, sf)[0], 0)
            self.assertEqual([(i["r"], i["id"]) for i in self.data(fake)["home"]["movies"]], [(1, 301), (2, 302)])

    def test_writes_lists_json(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.assertEqual(self.run_main(fake, sf)[0], 0)
            lists = sf.with_name("lists.json")
            got = json.loads(lists.read_text())
            data = self.data(fake)
            self.assertEqual(got["updated"], self.NOW.isoformat(timespec="seconds"))
            self.assertEqual((got["rows"], got["home"]), (data["rows"], data["home"]))
            self.assertEqual({k: v for k, v in got.items() if k not in ("updated", "user")}, data)
            self.assertEqual(got["user"], [])
            self.assertEqual(stat.S_IMODE(lists.stat().st_mode), 0o644)
            self.assertFalse(lists.with_name("lists.json.tmp").exists())

    def test_lists_json_not_written_on_dry_run_or_failed_share(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf, ["--dry-run"])
            self.assertFalse(sf.with_name("lists.json").exists())
            self.run_main(fake, sf)
            before = sf.with_name("lists.json").read_text()
            seerr = fake.seerr
            fake.seerr = lambda path: (_ for _ in ()).throw(urllib.error.URLError("down")) if path.startswith(("/api/v1/movie/", "/api/v1/tv/", "/api/v1/search")) else seerr(path)
            state = json.loads(sf.read_text())
            state["details"], state["matches"] = {}, {}
            sf.write_text(json.dumps(state))
            code, _ = self.run_main(fake, sf, now=self.NOW + datetime.timedelta(hours=1))
            self.assertEqual(code, 1)
            self.assertEqual(sf.with_name("lists.json").read_text(), before)

    def test_details_sidecar_for_every_listed_title_not_owned(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf)
            data = self.data(fake)
            side = json.loads(sf.with_name("details.json").read_text())
            items = data["home"]["movies"] + data["home"]["shows"] + [i for r in data["rows"] for i in r["items"]]
            dids = {i["d"] for i in items if i.get("d")}
            self.assertEqual(dids, set(side["entries"]))
            self.assertEqual(sorted(e["ref"] for e in side["entries"].values()), ["movie/101", "movie/103", "tv/202"])
            self.assertEqual([i.get("d") is None for i in items if i["o"] or i.get("u")], [True] * len([i for i in items if i["o"] or i.get("u")]))
            film = data["home"]["movies"][0]
            self.assertNotEqual(film["d"], film["x"], "a details id is never a request id")
            self.assertNotIn(film["d"], json.loads(sf.with_name("allow.json").read_text())["entries"])
            info = side["entries"][film["d"]]
            self.assertEqual((info["k"], info["id"], info["t"]["en"], info["t"]["de"]), ("movie", 101, "Animals", "Tiere"))
            self.assertEqual(side["updated"], "2026-10-21T04:39:00")
            self.assertEqual(sf.with_name("details.json").stat().st_mode & 0o777, 0o644)
            # the next run keeps the ids; cached details are not fetched again
            asked = []
            seerr = fake.seerr
            fake.seerr = lambda path: asked.append(path) or seerr(path)
            self.run_main(fake, sf, now=self.NOW + datetime.timedelta(hours=1))
            self.assertEqual(set(json.loads(sf.with_name("details.json").read_text())["entries"]), dids)
            self.assertEqual([a for a in asked if a.startswith(("/api/v1/movie/", "/api/v1/tv/"))], [])

    def test_poster_of_cached_details_follows_tmdb_primary_daily(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf)
            asked = []
            seerr = fake.seerr
            fake.seerr = lambda path: asked.append(path) or (dict(seerr(path), posterPath="/new101.jpg") if path == "/api/v1/movie/101?language=en" else seerr(path))
            self.run_main(fake, sf, now=self.NOW + datetime.timedelta(days=2))
            side = json.loads(sf.with_name("details.json").read_text())
            film = self.data(fake)["home"]["movies"][0]
        self.assertEqual(film["p"]["en"], "/new101.jpg")
        self.assertEqual(next(e for e in side["entries"].values() if e["ref"] == "movie/101")["p"]["en"], "/new101.jpg")
        self.assertIn("/api/v1/movie/101?language=en", asked)
        self.assertNotIn("/api/v1/movie/101?language=de", asked)
        self.assertNotIn("/api/v1/movie/101/ratingscombined", asked)

    def test_details_cached_before_the_overlay_existed_are_fetched_again(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf)
            state = json.loads(sf.read_text())
            for v in state["details"].values():
                del v["info"]
            sf.write_text(json.dumps(state))
            asked = []
            seerr = fake.seerr
            fake.seerr = lambda path: asked.append(path) or seerr(path)
            self.run_main(fake, sf, now=self.NOW + datetime.timedelta(hours=1))
        self.assertIn("/api/v1/movie/101?language=en", asked)
        self.assertIn("/api/v1/movie/101/ratingscombined", asked)
        self.assertIn("/api/v1/tv/202/ratings", asked)

    def test_rows_list_the_first_ten_whatever_their_state(self):
        fake = FakeIo()
        fake.releases = {}
        with tempfile.TemporaryDirectory() as d:
            self.run_main(fake, pathlib.Path(d) / "s.json")
            rows = self.data(fake)["rows"]
        self.assertEqual([(i["r"], i["id"], i["o"], i["n"]) for i in rows[0]["items"]], [(1, 104, True, False), (2, 101, False, True)])
        self.assertEqual([(i["r"], i["id"], i["o"], i["n"]) for i in rows[1]["items"]], [(1, 202, False, True)])

    def test_lists_cached_with_the_old_mixed_ids_are_rebuilt(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            sf.write_text(json.dumps({"lists": {"at": self.NOW.isoformat(), "logos": {}, "rows": {"service-8": [["tv", 202]], "genre-drama": [["movie", 101]]}}}))
            self.run_main(fake, sf)
            rows = json.loads(sf.read_text())["lists"]["rows"]
        self.assertEqual(sorted(rows), ["genre-drama-movie", "genre-drama-tv", "service-8-movie", "service-8-tv"])
        self.assertEqual(rows["service-8-movie"], [["movie", 104], ["movie", 101]])

    def test_a_title_in_several_rows_is_searched_once(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            self.run_main(fake, pathlib.Path(d) / "s.json")
        # movie/101: Netflix Top 10, Netflix movie row and Drama movie row; found on the first indexer
        self.assertEqual([p["query"] for p in fake.searches].count("{ImdbId:tt101}"), 1)

    def test_search_budget(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            pop.SEARCH_MAX, old = 1, pop.SEARCH_MAX
            try:
                self.run_main(fake, sf)
            finally:
                pop.SEARCH_MAX = old
        self.assertEqual(len(fake.searches), 1)

    def test_tsv_from_a_file(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d) / "c.tsv"
            f.write_text("\n".join(tsv(("Switzerland", "CH", "2026-10-11", "Films", 1, "Animals", "N/A", 1))))
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf, ["--tsv", str(f)])
            self.assertEqual(fake.tsv_fetches, 0)
            self.assertEqual(json.loads(sf.read_text())["top"]["week"], "2026-10-11")
        self.assertEqual(self.run_main(FakeIo(), pathlib.Path("/nonexistent/x"), ["--tsv"])[0], 2)

    def test_dry_run_writes_nothing_and_searches_nothing(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            code, text = self.run_main(fake, sf, ["--dry-run"])
            self.assertFalse(sf.exists())
            self.assertFalse(sf.with_name("allow.json").exists())
            self.assertFalse(sf.with_name("details.json").exists())
        self.assertEqual((code, fake.searches, fake.scripts), (0, [], []))
        self.assertIn("Ghost", text)

    def prom(self, sf):
        out = {}
        for line in sf.with_name("p.prom").read_text().splitlines():
            if line and not line.startswith("#"):
                k, v = line.rsplit(" ", 1)
                out[k] = float(v)
        return out

    def test_prom_file_after_a_run(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf)
            m = self.prom(sf)
            self.assertFalse(sf.with_name("p.prom.tmp").exists())
        self.assertEqual(m["jf_popular_last_run_timestamp_seconds"], self.NOW.timestamp())
        self.assertEqual(m["jf_popular_last_run_success"], 1)
        self.assertEqual(m['jf_popular_items{list="service-8-movie"}'], 2)
        self.assertEqual(m['jf_popular_items_available{list="service-8-movie"}'], 2)
        self.assertEqual(m['jf_popular_items{list="service-8-tv"}'], 1)
        self.assertEqual(m['jf_popular_items_available{list="home-movies"}'], 1)
        self.assertIn('jf_popular_items{list="genre-drama-movie"}', m)
        self.assertIn('jf_popular_items{list="genre-drama-tv"}', m)
        self.assertNotIn('jf_popular_items{list="service-8"}', m)
        self.assertIn('jf_popular_items{list="home-shows"}', m)
        self.assertEqual(m["jf_popular_searches_total"], len(fake.searches))

    def test_prom_file_on_failure(self):
        fake = FakeIo()
        fake.owned = lambda: 1 / 0
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            with self.assertRaises(ZeroDivisionError):
                self.run_main(fake, sf)
            m = self.prom(sf)
        self.assertEqual(m["jf_popular_last_run_success"], 0)
        self.assertIn("jf_popular_last_run_timestamp_seconds", m)

    def test_one_failing_title_does_not_stop_the_run(self):
        fake = FakeIo()
        seerr = fake.seerr

        def flaky(path):
            if path.startswith("/api/v1/movie/103") or "query=Ghost" in path:
                raise urllib.error.HTTPError(path, 500, "boom", None, None)
            return seerr(path)
        fake.seerr = flaky
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            code, text = self.run_main(fake, sf)
            m = self.prom(sf)
            allow = json.loads(sf.with_name("allow.json").read_text())
        self.assertEqual(code, 0)
        self.assertEqual((m["jf_popular_last_run_success"], m["jf_popular_errors"]), (1, 2))
        self.assertEqual(sorted(e["ref"] for e in allow["entries"].values()), ["movie/101", "tv/202/s4"])
        self.assertEqual([(i["r"], i["id"], i.get("u")) for i in self.data(fake)["home"]["movies"]], [(1, 101, None), (2, None, True), (3, None, True)])
        self.assertIn("HTTPError", text)

    def test_a_title_whose_details_fail_keeps_its_cached_details_and_its_entry(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf)
            before = json.loads(sf.with_name("allow.json").read_text())["entries"]
            seerr = fake.seerr
            fake.seerr = lambda path: (_ for _ in ()).throw(urllib.error.URLError("down")) if path.startswith("/api/v1/movie/101") else seerr(path)
            code, _ = self.run_main(fake, sf, now=self.NOW + datetime.timedelta(days=8))
            after = json.loads(sf.with_name("allow.json").read_text())["entries"]
            m = self.prom(sf)
        self.assertEqual(code, 0)
        self.assertEqual(m["jf_popular_errors"], 1)
        tok = next(k for k, v in before.items() if v["ref"] == "movie/101")
        self.assertEqual(after[tok]["ref"], "movie/101")

    def test_many_failures_fail_the_run_and_keep_the_previous_lists(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf)
            allow_before = sf.with_name("allow.json").read_text()
            scripts = len(fake.scripts)
            seerr = fake.seerr
            fake.seerr = lambda path: (_ for _ in ()).throw(urllib.error.URLError("down")) if path.startswith(("/api/v1/movie/", "/api/v1/tv/", "/api/v1/search")) else seerr(path)
            state = json.loads(sf.read_text())
            state["details"], state["matches"] = {}, {}
            sf.write_text(json.dumps(state))
            code, _ = self.run_main(fake, sf, now=self.NOW + datetime.timedelta(hours=1))
            m = self.prom(sf)
            self.assertEqual(sf.with_name("allow.json").read_text(), allow_before)
        self.assertEqual((code, m["jf_popular_last_run_success"]), (1, 0))
        self.assertEqual(len(fake.scripts), scripts)

    def test_rows_build_only_the_titles_they_show(self):
        fake = FakeIo()
        asked = []
        seerr = fake.seerr

        def spy(path):
            asked.append(path.split("?")[0])
            if path.startswith("/api/v1/discover/movies") and "page=1" in path:
                return {"results": [{"id": 104, "popularity": 90}, {"id": 101, "popularity": 50}, {"id": 103, "popularity": 40}]}
            return seerr(path)
        fake.seerr = spy
        old, pop.ROW_SIZE = pop.ROW_SIZE, 1
        try:
            with tempfile.TemporaryDirectory() as d:
                fake.tsv = lambda known: (iter(tsv(("Switzerland", "CH", "2026-10-18", "Films", 1, "Ghost", "N/A", 1))), "lm")
                self.run_main(fake, pathlib.Path(d) / "s.json")
        finally:
            pop.ROW_SIZE = old
        self.assertIn("/api/v1/movie/104", asked)
        self.assertNotIn("/api/v1/movie/101", asked)
        self.assertNotIn("/api/v1/movie/103", asked)

    def test_a_found_title_keeps_its_check_date_when_the_budget_runs_out(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf)
            old, pop.SEARCH_MAX = pop.SEARCH_MAX, 0
            try:
                self.run_main(fake, sf, now=self.NOW + datetime.timedelta(days=8))
                first = json.loads(sf.read_text())["checks"]["movie/101"]["at"]
                film = self.data(fake)["home"]["movies"][0]
                self.assertEqual((film["f"], film["c"]), ("1080p", "2026-10-21"))
                self.run_main(fake, sf, now=self.NOW + datetime.timedelta(days=15))
                film = self.data(fake)["home"]["movies"][0]
            finally:
                pop.SEARCH_MAX = old
        self.assertEqual(first, "2026-10-21T04:39:00")
        self.assertEqual((film["f"], film.get("x"), film["n"]), (None, None, True))

    def test_dry_run_writes_no_prom_file(self):
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(FakeIo(), sf, ["--dry-run"])
            self.assertFalse(sf.with_name("p.prom").exists())



SUGGEST = {"id": "suggest-x-tv", "en": "Intriguing shows", "de": "Spannende Serien", "tmdb": {80}, "genres": {"thriller"}, "rating": 6.4, "votes": 5000}


class Suggestions(unittest.TestCase):
    NOW, run_main, data, prom = Main.NOW, Main.run_main, Main.data, Main.prom

    def test_row_after_the_genres_latest_aired_season_entry_and_metrics(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            code, out = self.run_main(fake, sf, suggestions=[SUGGEST])
            self.assertEqual(code, 0, out)
            data = self.data(fake)
            row = data["rows"][-1]
            self.assertEqual((row["id"], row["kind"], row["type"], row["name"]), ("suggest-x-tv", "tv", "suggest", {"en": "Intriguing shows", "de": "Spannende Serien"}))
            self.assertEqual([(i["r"], i["id"], i["s"], i["f"], i.get("a")) for i in row["items"]], [(1, 202, 4, "2160p", None)])
            genre = next(r for r in data["rows"] if r["id"] == "genre-drama-tv")
            self.assertEqual(genre["items"][0]["x"], row["items"][0]["x"])
            allow = json.loads(sf.with_name("allow.json").read_text())["entries"]
            self.assertEqual(allow[row["items"][0]["x"]]["ref"], "tv/202/s4")
            self.assertNotIn("all", allow[row["items"][0]["x"]])
            self.assertEqual([c[:2] for c in fake.mdb], [("GET", "/user"), ("POST", "/tmdb/show"), ("GET", "/user")])
            self.assertEqual(fake.mdb[1][2], {"ids": [202]})
            m = self.prom(sf)
            self.assertEqual((m["jf_popular_mdblist_requests"], m["jf_popular_mdblist_limit"]), (6, 1000))
            self.assertEqual(m['jf_popular_items{list="suggest-x-tv"}'], 1)
            state = json.loads(sf.read_text())
            self.assertEqual((state["mdblist"]["n"], state["details"]["tv/202"]["subs"]), (6, ["CH"]))
            self.assertIn("suggestions: suggest-x-tv 1", out)
            # the next run within 20 h reuses the lists and the cached ratings
            self.run_main(fake, sf, suggestions=[SUGGEST], now=self.NOW + datetime.timedelta(hours=10))
            self.assertEqual([c[1] for c in fake.mdb].count("/tmdb/show"), 1)

    def test_cap_reached_uses_cached_ratings_only(self):
        fake = FakeIo()
        old = pop.suggest_lists.DAILY_MAX
        pop.suggest_lists.DAILY_MAX = 0
        try:
            with tempfile.TemporaryDirectory() as d:
                sf = pathlib.Path(d) / "s.json"
                code, out = self.run_main(fake, sf, suggestions=[SUGGEST])
                rows = self.data(fake)["rows"]
        finally:
            pop.suggest_lists.DAILY_MAX = old
        self.assertEqual(code, 0)
        self.assertNotIn("/tmdb/show", [c[1] for c in fake.mdb])
        self.assertEqual(rows[-1]["items"], [])
        self.assertIn("MDBList cap 0 reached", out)

    def test_title_without_subscription_in_the_regions_is_left_out(self):
        fake = FakeIo()
        detail = fake.seerr

        def seerr(path):
            r = detail(path)
            return dict(r, watchProviders=[{"iso_3166_1": "FR", "flatrate": [{"id": 8}]}]) if path.startswith("/api/v1/tv/") else r
        fake.seerr = seerr
        with tempfile.TemporaryDirectory() as d:
            self.run_main(fake, pathlib.Path(d) / "s.json", suggestions=[SUGGEST])
        self.assertEqual(self.data(fake)["rows"][-1]["items"], [])

    def test_dry_run_spends_no_mdblist_request(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            code, _ = self.run_main(fake, pathlib.Path(d) / "s.json", argv=["--dry-run"], suggestions=[SUGGEST])
        self.assertEqual((code, fake.mdb), (0, []))

    def test_mdblist_down_keeps_the_run(self):
        fake = FakeIo()

        def down(method, path, body=None):
            raise urllib.error.URLError("down")
        fake.mdblist = down
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            code, out = self.run_main(fake, sf, suggestions=[SUGGEST])
            m = self.prom(sf)
        self.assertEqual(code, 0, out)
        self.assertIn("suggestions: skipped this run", out)
        self.assertEqual((m["jf_popular_mdblist_requests"], m["jf_popular_mdblist_limit"]), (1, 1000))


def user_lists(*lists):
    return {"updated": "2026-10-21T04:05:00Z", "lists": [{"id": lid, "name": name, "owner": 7, "ownerName": "jane", "query": query, "items": [{"k": k, "id": i, "t": "x"} for k, i in items]}
                                                         for lid, name, query, items in lists]}


class UserLists(unittest.TestCase):
    """Own lists of the Seerr Collections page (Seerr README "Collections"): rows in lists.json for the trending sync, never on the web Popular page."""

    NOW, run_main, data = Main.NOW, Main.run_main, Main.data

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sf = pathlib.Path(self.tmp.name) / "s.json"
        self.uf = self.sf.with_name("user-lists.json")
        self.budget = pop.USER_SEARCH_MAX

    def tearDown(self):
        pop.USER_SEARCH_MAX = self.budget
        self.tmp.cleanup()

    def write(self, *lists):
        self.uf.write_text(json.dumps(user_lists(*lists)))

    def published(self):
        return json.loads(self.sf.with_name("lists.json").read_text())

    def test_user_list_rows_in_lists_json_with_ranks_states_and_owner(self):
        self.write(("user-pat", "Pat produced", "producer:Pat Example", [("movie", 104), ("movie", 101), ("movie", 103), ("tv", 202)]))
        fake = FakeIo()
        self.assertEqual(self.run_main(fake, self.sf)[0], 0)
        rows = self.published()["user"]
        self.assertEqual([(r["id"], r["name"], r["kind"], r["type"], r["owner"], r["query"]) for r in rows],
                         [("user-pat", {"en": "Pat produced", "de": "Pat produced"}, "mixed", "user", "jane", "producer:Pat Example")])
        self.assertEqual([(i["r"], i["k"], i["id"], i["o"], i["f"], bool(i.get("x"))) for i in rows[0]["items"]],
                         [(1, "movie", 104, True, None, False), (2, "movie", 101, False, "1080p", True), (3, "movie", 103, False, None, False), (4, "tv", 202, False, "2160p", True)])
        allow = json.loads(self.sf.with_name("allow.json").read_text())["entries"]
        self.assertEqual(allow[rows[0]["items"][1]["x"]]["ref"], "movie/101")
        self.assertNotIn("user", self.data(fake))

    def test_no_user_file_and_nothing_published_means_no_user_rows(self):
        fake = FakeIo()
        self.assertEqual(self.run_main(fake, self.sf)[0], 0)
        self.assertEqual(self.published()["user"], [])
        self.uf.write_text("{broken")
        self.assertEqual(self.run_main(fake, self.sf)[0], 0)
        self.assertEqual(self.published()["user"], [])

    def test_unreadable_user_file_keeps_the_published_rows_only_a_valid_file_counts(self):
        self.write(("user-pat", "Pat produced", "q", [("movie", 101)]))
        fake = FakeIo()
        self.assertEqual(self.run_main(fake, self.sf)[0], 0)
        before = self.published()["user"]
        self.assertEqual([r["id"] for r in before], ["user-pat"])
        for broken in ("{broken", json.dumps({"no": "lists"}), None):
            if broken is None:
                self.uf.unlink()
            else:
                self.uf.write_text(broken)
            code, out = self.run_main(fake, self.sf)
            self.assertEqual(code, 0)
            self.assertEqual([r["id"] for r in self.published()["user"]], ["user-pat"])
            self.assertIn("own lists unreadable", out)
        self.uf.write_text(json.dumps({"lists": []}))
        self.assertEqual(self.run_main(fake, self.sf)[0], 0)
        self.assertEqual(self.published()["user"], [])

    def test_storage_retention_lists_join_the_own_lists(self):
        self.write(("user-pat", "Pat produced", "q", [("movie", 101)]))
        rf = self.sf.with_name("retention-lists.json")
        rf.write_text(json.dumps({"lists": [{"id": "user-retention-gone", "name": "Left the server", "ownerName": "the server", "query": "files deleted", "items": [{"k": "movie", "id": 103}]},
                                            {"id": "user-pat", "name": "Clash", "ownerName": "x", "items": []}, {"id": "user-other", "name": "Not ours", "items": [{"k": "movie", "id": 104}]}]}))
        pop.RETENTION_FILE = rf
        try:
            self.assertEqual(self.run_main(FakeIo(), self.sf)[0], 0)
        finally:
            pop.RETENTION_FILE = pathlib.Path("/nonexistent/retention-lists.json")
        rows = self.published()["user"]
        self.assertEqual([(r["id"], r["owner"]) for r in rows], [("user-pat", "jane"), ("user-retention-gone", "the server")])
        self.assertEqual([i["id"] for i in rows[1]["items"]], [103])

    def test_own_list_searches_have_a_daily_budget_for_everyone(self):
        self.write(("user-pat", "Pat produced", "q", [("movie", 105), ("movie", 103)]))
        pop.USER_DAILY_MAX, old = 3, pop.USER_DAILY_MAX
        try:
            fake = FakeIo()
            self.assertEqual(self.run_main(fake, self.sf, ["--user-checks"])[0], 0)
            self.assertEqual(len(fake.searches), 3)
            items = {i["id"]: i for i in self.published()["user"][0]["items"]}
            self.assertEqual((items[105]["c"], items[103]["c"]), ("2026-10-21", None))
            later = self.NOW + datetime.timedelta(hours=2)
            self.assertEqual(self.run_main(fake, self.sf, ["--user-checks"], now=later)[0], 0)
            self.assertEqual(len(fake.searches), 3)
            self.assertEqual(self.run_main(fake, self.sf, ["--user-checks"], now=self.NOW + datetime.timedelta(days=1))[0], 0)
            self.assertGreater(len(fake.searches), 3)
        finally:
            pop.USER_DAILY_MAX = old

    def test_own_list_runs_keep_ten_minutes_apart_so_changes_coalesce(self):
        self.write(("user-pat", "Pat produced", "q", [("movie", 101)]))
        fake, slept = FakeIo(), []
        self.assertEqual(self.run_main(fake, self.sf, ["--user-checks"], sleep=slept.append)[0], 0)
        self.assertFalse([s for s in slept if s > 60])
        self.assertEqual(self.run_main(fake, self.sf, ["--user-checks"], now=self.NOW + datetime.timedelta(minutes=2), sleep=slept.append)[0], 0)
        self.assertEqual([s for s in slept if s > 60], [480])
        slept.clear()
        self.assertEqual(self.run_main(fake, self.sf, ["--user-lists"], now=self.NOW + datetime.timedelta(minutes=3), sleep=slept.append)[0], 0)
        self.assertFalse([s for s in slept if s > 60])
        slept.clear()
        self.assertEqual(self.run_main(fake, self.sf, now=self.NOW + datetime.timedelta(minutes=3), sleep=slept.append)[0], 0)
        self.assertFalse([s for s in slept if s > 60])

    def test_user_lists_mode_publishes_at_once_without_searching(self):
        self.write(("user-pat", "Pat produced", "q", [("movie", 104), ("movie", 105)]))
        fake = FakeIo()
        fake.releases["movie/105"] = [rel("Fifth.Film.2026.1080p.WEB-DL.x264", 4)]
        self.assertEqual(self.run_main(fake, self.sf, ["--user-lists"])[0], 0)
        self.assertEqual(fake.searches, [])
        items = self.published()["user"][0]["items"]
        self.assertEqual([(i["id"], i["o"], i["f"], i["c"]) for i in items], [(104, True, None, None), (105, False, None, None)])
        self.assertEqual(self.run_main(fake, self.sf, ["--user-checks"])[0], 0)
        self.assertEqual([(i["id"], i["f"]) for i in self.published()["user"][0]["items"]], [(104, None), (105, "1080p")])

    def test_odd_lists_and_items_are_skipped(self):
        data = user_lists(("user-ok", "Fine", "q", [("movie", 105), ("book", 1), ("movie", "7; rm")]), ("../evil", "Bad id", "q", [("movie", 101)]), ("user-noname", "", "q", [("movie", 101)]))
        data["lists"].append("not a list")
        data["lists"][0]["ownerName"] = "<b>x</b>"
        self.uf.write_text(json.dumps(data))
        self.assertEqual(self.run_main(FakeIo(), self.sf)[0], 0)
        rows = self.published()["user"]
        self.assertEqual([r["id"] for r in rows], ["user-ok"])
        self.assertEqual([(i["k"], i["id"]) for i in rows[0]["items"]], [("movie", 105)])
        self.assertEqual(rows[0]["owner"], "")

    def test_user_titles_have_their_own_search_budget(self):
        self.write(("user-pat", "Pat produced", "q", [("movie", 105)]))
        pop.USER_SEARCH_MAX = 0
        fake = FakeIo()
        self.assertEqual(self.run_main(fake, self.sf)[0], 0)
        self.assertFalse(any("tt105" in s["query"] for s in fake.searches))
        self.assertEqual(self.published()["home"]["movies"][0]["f"], "1080p")
        item = self.published()["user"][0]["items"][0]
        self.assertEqual((item["f"], item["n"], item["c"]), (None, True, None))

    def test_user_mode_searches_only_user_titles_and_keeps_the_netflix_list(self):
        fake = FakeIo()
        self.assertEqual(self.run_main(fake, self.sf)[0], 0)
        self.write(("user-pat", "Pat produced", "q", [("movie", 105), ("movie", 103)]))
        fake.releases["movie/105"] = [rel("Fifth.Film.2026.1080p.WEB-DL.x264", 4)]
        searched, fetched = len(fake.searches), fake.tsv_fetches
        later = self.NOW + datetime.timedelta(days=1)
        self.assertEqual(self.run_main(fake, self.sf, ["--user-checks"], now=later)[0], 0)
        self.assertEqual(fake.tsv_fetches, fetched)
        new = [s["query"] for s in fake.searches[searched:]]
        self.assertTrue(new and all("tt105" in q or "Fifth" in q or "tt103" in q or "Nothing" in q for q in new), new)
        self.assertEqual([(i["id"], i["f"]) for i in self.published()["user"][0]["items"]], [(105, "1080p"), (103, None)])
        self.assertEqual(self.published()["home"]["movies"][0]["f"], "1080p")

    def test_user_mode_runs_again_when_the_lists_changed_during_the_run(self):
        self.write(("user-a", "A", "q", [("movie", 101)]))
        fake = FakeIo()
        owned, calls = fake.owned, []

        def changing():
            calls.append(1)
            if len(calls) == 1:
                self.write(("user-a", "A", "q", [("movie", 101)]), ("user-b", "B", "q", [("movie", 105)]))
            return owned()
        fake.owned = changing
        self.assertEqual(self.run_main(fake, self.sf, ["--user-lists"])[0], 0)
        self.assertEqual(len(calls), 2)
        self.assertEqual([r["id"] for r in self.published()["user"]], ["user-a", "user-b"])

    def test_runs_wait_for_each_other(self):
        import fcntl
        lock = self.sf.with_name("popular.lock")
        with open(lock, "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            pop.LOCK_WAIT, old = 0.2, pop.LOCK_WAIT
            try:
                code, out = self.run_main(FakeIo(), self.sf)
            finally:
                pop.LOCK_WAIT = old
        self.assertEqual(code, 1)
        self.assertIn("another run", out)


if __name__ == "__main__":
    unittest.main()


class Seasons(unittest.TestCase):
    NOW, run_main, data = Main.NOW, Main.run_main, Main.data
    TODAY = "2026-10-29"

    def test_offered_seasons_are_the_aired_regular_ones_with_episodes(self):
        s = [{"seasonNumber": 0, "airDate": "2020-01-01", "episodeCount": 3}, {"seasonNumber": 1, "airDate": "2020-01-01", "episodeCount": 10},
             {"seasonNumber": 2, "airDate": None, "episodeCount": 61}, {"seasonNumber": 3, "airDate": "2022-01-01", "episodeCount": 0},
             {"seasonNumber": 4, "airDate": "2023-01-01", "episodeCount": 8}, {"seasonNumber": 5, "airDate": None, "episodeCount": 5},
             {"seasonNumber": 6, "airDate": "2027-01-01", "episodeCount": 8}]
        # no air date before the latest aired season = aired (TMDB leaves many out); after it = not yet
        self.assertEqual(pop.offered_seasons(s, self.TODAY), [[1, 10], [2, 61], [4, 8]])
        self.assertEqual(pop.offered_seasons(s, self.TODAY, listed=5), [[1, 10], [2, 61], [4, 8], [5, 5]])
        self.assertEqual(pop.offered_seasons([], self.TODAY), [])

    def test_series_entry_and_card_carry_the_offered_seasons(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.assertEqual(self.run_main(fake, sf)[0], 0)
            show = self.data(fake)["home"]["shows"][0]
            allow = json.loads(sf.with_name("allow.json").read_text())["entries"]
        self.assertEqual(show["ss"], [[1, 10], [2, 61], [3, 10], [4, 10]])
        e = allow[show["x"]]
        self.assertEqual((e["season"], e["seasons"], e["tvdb"], e["anime"]), (4, [[1, 10], [2, 61], [3, 10], [4, 10]], 2020, False))
        film = next(v for v in allow.values() if v["kind"] == "movie")
        self.assertNotIn("seasons", film)

    def test_anime_by_tmdb_keyword_like_seerr(self):
        fake = FakeIo()
        fake.keywords = [{"id": 210024, "name": "anime"}]
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf)
            allow = json.loads(sf.with_name("allow.json").read_text())["entries"]
        self.assertTrue(next(v for v in allow.values() if v["kind"] == "tv")["anime"])

    def test_cached_details_without_episode_counts_are_fetched_again(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf)
            state = json.loads(sf.read_text())
            for x in state["details"]["tv/202"]["seasons"]:
                x.pop("episodeCount")
            state["details"]["tv/202"].pop("anime")
            sf.write_text(json.dumps(state))
            self.run_main(fake, sf, now=self.NOW + datetime.timedelta(hours=1))
            self.assertEqual(self.data(fake)["home"]["shows"][0]["ss"][1], [2, 61])
