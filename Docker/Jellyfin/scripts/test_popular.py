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


def trow(tab, kind, typ, key, ids, en="Top Switzerland", de=None):
    de = de or ("Top Schweiz" if en == "Top Switzerland" else en)
    stage = {"top": "services", "service": "services", "genre": "genres", "region": "regions"}[typ]
    return {"id": f"tab-{tab}-{kind}-{typ}" + (f"-{key}" if key is not None else ""), "type": typ, "en": en, "de": de, "ranked": typ in ("top", "service"), "ids": list(ids), "stage": stage}


def home(data, key):
    """Items of the Popular tab's Top row of a kind ("movies" / "shows") in window.HssPopular or lists.json rows."""
    rid = "tab-popular-%s-top" % ("movie" if key == "movies" else "tv")
    return next((r["items"] for r in data["rows"] if r["id"] == rid), [])


class FakeIo:
    def __init__(self):
        self.searches, self.scripts, self.tsv_fetches, self.mdb = [], [], 0, []
        self.injector = {"CustomJavaScripts": []}
        self.keywords = [{"id": 18035, "name": "family"}]
        self.releases = {"movie/101": [rel("Animals.2026.1080p.NF.WEB-DL.x264", 4)], "tv/202/s4": [rel("The.Diplomat.US.S04E01.2160p.NF.WEB-DL.x265", 3)]}
        self.stages = []
        self.tabs = {
            "movie": {"popular": [trow("popular", "movie", "top", None, [104, 101, 106]), trow("popular", "movie", "service", 8, [104, 101], "Netflix"),
                                  trow("popular", "movie", "genre", "drama", [101, 104, 106, 107, 108, 109, 110, 111], "Drama", "Drama"),
                                  trow("popular", "movie", "genre", "horror", [], "Horror", "Horror")],
                      "classics": [trow("classics", "movie", "top", None, [106, 107], "Top Classics & gems", "Top Klassiker & Geheimtipps"),
                                   trow("classics", "movie", "service", 8, [107], "Netflix")],
                      "intriguing": [trow("intriguing", "movie", "top", None, [108], "Top Intriguing", "Top Spannend")]},
            "tv": {"popular": [trow("popular", "tv", "top", None, [202]), trow("popular", "tv", "service", 8, [202], "Netflix")],
                   "classics": [trow("classics", "tv", "top", None, [], "Top Classics & gems", "Top Klassiker & Geheimtipps")],
                   "intriguing": [trow("intriguing", "tv", "top", None, [202], "Top Intriguing", "Top Spannend")]}}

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
            names = {"101": ("Animals", "Tiere"), "103": ("Nothing Found", "Nichts"), "104": ("Owned Film", "Eigener Film"), "105": ("Fifth Film", "Fünfter Film")}.get(tid, (f"Film {tid}", f"Film {tid} de"))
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

    def tab_rows(self, stage):
        """popular_tabs stage rows: {kind: {tab: [row]}}; regions none."""
        self.stages.append(stage)
        return {k: {t: [r for r in rows if r["stage"] == stage] for t, rows in tabs.items()} for k, tabs in self.tabs.items()}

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

    def setUp(self):
        # the fixture rows are tiny: every non-empty row counts as shown, the hiding below 8 titles is tested in test_popular_tabs
        import popular_tabs
        old, popular_tabs.MIN_SHOWN = popular_tabs.MIN_SHOWN, 1
        self.addCleanup(setattr, popular_tabs, "MIN_SHOWN", old)

    def run_main(self, fake, sf, argv=(), now=None, sleep=None):
        out = io.StringIO()
        code = pop.main(list(argv), io_=fake, now=now or self.NOW, state_file=sf, overrides_file=pathlib.Path("/nonexistent"), out=out, sleep=sleep or (lambda s: None),
                        allow_file=sf.with_name("allow.json"), prom_file=sf.with_name("p.prom"), user_file=sf.with_name("user-lists.json"), lock_file=sf.with_name("popular.lock"),
                        tabs_build=getattr(fake, "tab_rows", None), tabs_file=sf.with_name("tabs-state.json"))
        return code, out.getvalue()

    def tab(self, sf, kind, tab):
        """A tab of a Popular page as the backend serves it: rows with their items, rank only on ranked rows."""
        t = json.loads(sf.with_name(f"tabs-{kind}-{tab}.json").read_text())
        return [dict(r, items=[dict(t["items"][k], r=n if r["ranked"] else None) for n, k in enumerate(r["keys"], 1)]) for r in t["rows"]]

    def data(self, fake):
        src = next(s["Script"] for s in fake.injector["CustomJavaScripts"] if s["Name"] == pop.NAME)
        return json.loads(src[len("window.HssPopular = "):].rstrip().rstrip(";").replace("<\\/", "</"))

    def test_top_rows_and_tabs_show_every_rank_and_check_releases(self):
        fake = FakeIo()
        fake.tabs["movie"]["popular"] = fake.tabs["movie"]["popular"][:2]
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.assertEqual(self.run_main(fake, sf)[0], 0)
            data = self.data(fake)
            entry = fake.injector["CustomJavaScripts"][0]
            self.assertTrue(entry["RequiresAuthentication"])
            # Top Switzerland: the Netflix Top 10 (matched titles, Netflix season) first, then the cached popularity order without duplicates
            self.assertEqual([(i["r"], i["id"], i["f"], i.get("n"), i.get("c")) for i in home(data, "movies")],
                             [(1, 101, "1080p", False, "2026-10-21"), (2, 103, None, True, "2026-10-21"), (3, 104, None, False, None), (4, 106, None, True, "2026-10-21")])
            self.assertTrue(home(data, "movies")[2]["o"])
            self.assertNotIn("x", home(data, "movies")[1])
            self.assertEqual([(i["r"], i["id"], i["s"], i["f"], i["t"]["de"]) for i in home(data, "shows")], [(1, 202, 4, "2160p", "Diplomatische Beziehungen")])
            # the injected data holds the 6 home rows only; the tabs are served by the backend
            self.assertEqual([(r["id"], r["kind"], r["tab"], r["type"]) for r in data["rows"]],
                             [("tab-popular-movie-top", "movie", "popular", "top"), ("tab-classics-movie-top", "movie", "classics", "top"), ("tab-intriguing-movie-top", "movie", "intriguing", "top"),
                              ("tab-popular-tv-top", "tv", "popular", "top"), ("tab-classics-tv-top", "tv", "classics", "top"), ("tab-intriguing-tv-top", "tv", "intriguing", "top")])
            self.assertEqual([r["name"] for r in data["rows"][:2]], [{"en": "Top Switzerland", "de": "Top Schweiz"}, {"en": "Top Classics & gems", "de": "Top Klassiker & Geheimtipps"}])
            self.assertEqual([i["id"] for i in data["rows"][1]["items"]], [106, 107])
            rows = self.tab(sf, "movie", "popular")
            self.assertEqual([(r["id"], r["type"], r["ranked"]) for r in rows], [("tab-popular-movie-top", "top", True), ("tab-popular-movie-service-8", "service", True)])
            self.assertEqual((rows[1]["name"], rows[1]["logo"]), ({"en": "Netflix", "de": "Netflix"}, "/nf.png"))
            self.assertEqual([(i["r"], i["id"], i["o"], i["f"]) for i in rows[1]["items"]], [(1, 104, True, None), (2, 101, False, "1080p")])
            self.assertEqual([i["id"] for i in rows[0]["items"]], [101, 103, 104, 106])
            self.assertEqual([i["id"] for i in self.tab(sf, "tv", "intriguing")[0]["items"]], [202])
            allow = json.loads(sf.with_name("allow.json").read_text())
            ids = {i["x"] for r in data["rows"] for i in r["items"] if i.get("x")}
            self.assertEqual(ids, set(allow["entries"]))
            self.assertEqual(sorted((e["kind"], e["tmdb"], e["season"], e["res"]) for e in allow["entries"].values()), [("movie", 101, None, "1080p"), ("tv", 202, 4, "2160p")])
            self.assertEqual(home(data, "movies")[0]["x"], rows[1]["items"][1]["x"])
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
            nf = home(self.data(fake), "movies")[1]
            self.assertEqual((nf["f"], nf["n"]), ("1080p", False))
            self.assertIn(nf["x"], json.loads(sf.with_name("allow.json").read_text())["entries"])
            # a week later the found ones are checked again
            n = len(fake.searches)
            self.run_main(fake, sf, now=self.NOW + datetime.timedelta(days=9))
            self.assertTrue([p for p in fake.searches[n:] if "tt101" in p["query"]])

    def test_weekly_rotation_one_stage_per_run(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            for night in range(4):
                self.run_main(fake, sf, now=self.NOW + datetime.timedelta(days=night))
            self.assertEqual(fake.stages, ["services", "genres", "regions"])
            rows = self.tab(sf, "movie", "popular")
            self.run_main(fake, sf, now=self.NOW + datetime.timedelta(days=7, hours=1))
        self.assertEqual(fake.stages, ["services", "genres", "regions", "services"])
        # genre rows: shown from 8 titles, no rank numbers
        self.assertEqual([r["id"] for r in rows], ["tab-popular-movie-top", "tab-popular-movie-service-8", "tab-popular-movie-genre-drama"])
        self.assertEqual([i["r"] for i in rows[2]["items"]], [None] * 8)
        self.assertEqual([i["r"] for i in rows[0]["items"]], [1, 2, 3, 4])

    def test_tabs_not_rebuilt_in_dry_and_own_list_runs(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf, ["--dry-run"])
            self.run_main(fake, sf, ["--user-lists"])
        self.assertEqual(fake.stages, [])

    def test_a_failed_stage_keeps_the_cached_rows(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf)
            fake.tab_rows = lambda stage: (_ for _ in ()).throw(urllib.error.URLError("down"))
            code, out = self.run_main(fake, sf, now=self.NOW + datetime.timedelta(days=1))
            self.assertEqual(code, 0)
            self.assertIn("tabs: skipped this run", out)
            self.assertEqual([i["id"] for i in home(self.data(fake), "movies")], [101, 103, 104, 106])

    def test_release_checks_top_rows_first_then_the_first_five_of_every_row(self):
        fake = FakeIo()
        fake.tabs["movie"]["popular"] = [trow("popular", "movie", "top", None, []),
                                         trow("popular", "movie", "service", 8, [120, 121, 122, 123, 124, 125, 126], "Netflix")]
        fake.tabs["movie"]["classics"] = [trow("classics", "movie", "top", None, [130]), trow("classics", "movie", "service", 8, [131, 132], "Netflix")]
        fake.tabs["tv"] = {}
        fake.tsv = lambda known: (iter(tsv(("Switzerland", "CH", "2026-10-18", "Films", 1, "Animals", "N/A", 2))), "lm")
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            old, pop.SEARCH_MAX = pop.SEARCH_MAX, 40
            try:
                self.run_main(fake, sf)
            finally:
                pop.SEARCH_MAX = old
        order = list(dict.fromkeys(int(p["query"].split("tt")[1].rstrip("}")) for p in fake.searches if "ImdbId" in p["query"]))
        self.assertEqual(order, [101, 130, 108, 120, 131, 121, 132, 122, 123, 124, 125, 126])

    def test_details_budget_fetches_in_check_order_and_waits_with_the_rest(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            old, pop.DETAILS_MAX = pop.DETAILS_MAX, 4
            try:
                self.run_main(fake, sf)
                first = [i["id"] for i in home(self.data(fake), "movies")]
                self.run_main(fake, sf, now=self.NOW + datetime.timedelta(hours=1))
                second = [i["id"] for i in home(self.data(fake), "movies")]
            finally:
                pop.DETAILS_MAX = old
        self.assertEqual(first, [101, 103, 104])
        self.assertEqual(second, [101, 103, 104, 106])

    def test_lists_json_for_the_tv_lists(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf)
            self.run_main(fake, sf, now=self.NOW + datetime.timedelta(days=1))
            got = json.loads(sf.with_name("lists.json").read_text())
        # TV (ids as the earlier lists, so their collections stay): Top Switzerland as the home lists; Top of the other two tabs, the Popular tab's service and genre rows (at most 20, shown ones) as collections; no regions, no empty rows
        self.assertEqual([i["id"] for i in got["home"]["movies"]], [101, 103, 104, 106])
        self.assertEqual([i["id"] for i in got["home"]["shows"]], [202])
        self.assertEqual([(r["id"], r["kind"], r["type"], r["ranked"], r["name"]["en"]) for r in got["rows"]],
                         [("top-classics-movie", "movie", "top", True, "Top Classics & gems"), ("top-intriguing-movie", "movie", "top", True, "Top Intriguing"),
                          ("top-intriguing-tv", "tv", "top", True, "Top Intriguing"),
                          ("service-8-movie", "movie", "service", True, "Netflix"), ("service-8-tv", "tv", "service", True, "Netflix"),
                          ("genre-drama-movie", "movie", "genre", False, "Drama")])
        self.assertEqual([i["r"] for i in got["rows"][-1]["items"]], list(range(1, 9)))
        self.assertEqual(got["rows"][4]["logo"], "/nf.png")
        self.assertEqual(got["user"], [])
        self.assertEqual(got["updated"], (self.NOW + datetime.timedelta(days=1)).isoformat(timespec="seconds"))

    def test_netflix_titles_differing_only_in_accents_are_matched_apart(self):
        class Twins(FakeIo):
            def tsv(self, known):
                self.tsv_fetches += 1
                return iter(tsv(("Switzerland", "CH", "2026-10-18", "Films", 1, "Am\u00e9lie", "N/A", 1), ("Switzerland", "CH", "2026-10-18", "Films", 2, "Amelie", "N/A", 1))), "lm"

            def seerr(self, path):
                if path.startswith("/api/v1/search"):
                    q = path.split("query=")[1].split("&")[0]
                    return {"results": {"Am%C3%A9lie": [hit("movie", 301, "Am\u00e9lie", 5)], "Amelie": [hit("movie", 302, "Amelie", 5)]}.get(q, [])}
                if path.startswith(("/api/v1/movie/301", "/api/v1/movie/302")):
                    tid = path.split("?")[0].split("/")[4]
                    return {"originalLanguage": "fr", "posterPath": None, "externalIds": {"imdbId": f"tt{tid}"}, "title": {"301": "Am\u00e9lie", "302": "Amelie"}[tid],
                            "releaseDate": "2001-04-25", "imdbId": f"tt{tid}"}
                return super().seerr(path)

        fake = Twins()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.assertEqual(self.run_main(fake, sf)[0], 0)
            self.assertEqual([(i["r"], i["id"]) for i in home(self.data(fake), "movies")][:2], [(1, 301), (2, 302)])

    def test_writes_lists_json_and_the_tab_files(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.assertEqual(self.run_main(fake, sf)[0], 0)
            lists = sf.with_name("lists.json")
            got = json.loads(lists.read_text())
            self.assertEqual(got["updated"], self.NOW.isoformat(timespec="seconds"))
            self.assertEqual(got["user"], [])
            for f in [lists] + [sf.with_name(f"tabs-{k}-{t}.json") for k in ("movie", "tv") for t in ("popular", "classics", "intriguing")]:
                self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o644)
                self.assertFalse(f.with_name(f.name + ".tmp").exists())
            self.assertEqual(json.loads(sf.with_name("tabs-movie-classics.json").read_text())["updated"], self.NOW.isoformat(timespec="seconds"))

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
        fake.tabs["movie"]["popular"] = fake.tabs["movie"]["popular"][:2]
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf)
            data = self.data(fake)
            side = json.loads(sf.with_name("details.json").read_text())
            items = home(data, "movies") + home(data, "shows") + [i for r in data["rows"] for i in r["items"]]
            dids = {i["d"] for i in items if i.get("d")}
            self.assertEqual(dids, set(side["entries"]))
            self.assertEqual(sorted(e["ref"] for e in side["entries"].values()), ["movie/101", "movie/103", "movie/106", "movie/107", "movie/108", "tv/202"])
            self.assertEqual([i.get("d") is None for i in items if i["o"] or i.get("u")], [True] * len([i for i in items if i["o"] or i.get("u")]))
            film = home(data, "movies")[0]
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
            self.assertLessEqual(dids, set(json.loads(sf.with_name("details.json").read_text())["entries"]))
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
            film = home(self.data(fake), "movies")[0]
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

    def test_rows_list_every_title_whatever_its_state(self):
        fake = FakeIo()
        fake.releases = {}
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf)
            rows = self.tab(sf, "movie", "popular") + self.tab(sf, "tv", "popular")
        self.assertEqual([(i["r"], i["id"], i["o"], i["n"]) for i in rows[1]["items"]], [(1, 104, True, False), (2, 101, False, True)])
        self.assertEqual([(i["r"], i["id"], i["o"], i["n"]) for i in rows[3]["items"]], [(1, 202, False, True)])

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
        self.assertEqual(m['jf_popular_items{list="tab-popular-movie-service-8"}'], 2)
        self.assertEqual(m['jf_popular_items_available{list="tab-popular-movie-service-8"}'], 2)
        self.assertEqual(m['jf_popular_items{list="tab-popular-tv-service-8"}'], 1)
        self.assertEqual(m['jf_popular_items{list="home-movies"}'], 4)
        self.assertEqual(m['jf_popular_items_available{list="home-movies"}'], 2)
        self.assertEqual(m['jf_popular_items{list="tab-classics-movie-top"}'], 2)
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
        self.assertEqual([(i["r"], i["id"]) for i in home(self.data(fake), "movies")], [(1, 101), (2, 104), (3, 106)])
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

    def test_a_found_title_keeps_its_check_date_when_the_budget_runs_out(self):
        fake = FakeIo()
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(fake, sf)
            old, pop.SEARCH_MAX = pop.SEARCH_MAX, 0
            try:
                self.run_main(fake, sf, now=self.NOW + datetime.timedelta(days=8))
                first = json.loads(sf.read_text())["checks"]["movie/101"]["at"]
                film = home(self.data(fake), "movies")[0]
                self.assertEqual((film["f"], film["c"]), ("1080p", "2026-10-21"))
                self.run_main(fake, sf, now=self.NOW + datetime.timedelta(days=15))
                film = home(self.data(fake), "movies")[0]
            finally:
                pop.SEARCH_MAX = old
        self.assertEqual(first, "2026-10-21T04:39:00")
        self.assertEqual((film["f"], film.get("x"), film["n"]), (None, None, True))

    def test_dry_run_writes_no_prom_file(self):
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.run_main(FakeIo(), sf, ["--dry-run"])
            self.assertFalse(sf.with_name("p.prom").exists())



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
            show = home(self.data(fake), "shows")[0]
            allow = json.loads(sf.with_name("allow.json").read_text())["entries"]
        self.assertEqual(show["ss"], [[1, 10], [2, 61], [3, 10], [4, 10]])
        e = allow[show["x"]]
        self.assertEqual((e["season"], e["seasons"], e["tvdb"], e["anime"]), (4, [[1, 10], [2, 61], [3, 10], [4, 10]], 2020, False))
        film = next(v for v in allow.values() if v["kind"] == "movie")
        self.assertNotIn("seasons", film)

    def test_an_owned_series_gets_a_more_seasons_entry_not_a_request_entry(self):
        fake = FakeIo()
        fake.owned = lambda: {"movie/104": "jf104", "tv/202": "jf202"}
        with tempfile.TemporaryDirectory() as d:
            sf = pathlib.Path(d) / "s.json"
            self.assertEqual(self.run_main(fake, sf)[0], 0)
            show = home(self.data(fake), "shows")[0]
            allow = json.loads(sf.with_name("allow.json").read_text())["entries"]
        self.assertTrue(show["o"])
        self.assertNotIn("x", show)
        self.assertEqual(show["ss"], [[1, 10], [2, 61], [3, 10], [4, 10]])
        e = allow[show["m"]]
        self.assertEqual((e["owned"], e["res"], e["season"], e["seasons"], e["ref"]), (True, None, 4, [[1, 10], [2, 61], [3, 10], [4, 10]], "tv/202/s4"))
        self.assertFalse(any("TvdbId:2020" in s["query"] for s in fake.searches), "an owned series is never searched")
        owned_film = next(i for i in home(self.data(fake), "movies") if i["id"] == 104)
        self.assertNotIn("m", owned_film)
        self.assertNotIn("ss", owned_film)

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
            self.assertEqual(home(self.data(fake), "shows")[0]["ss"][1], [2, 61])
