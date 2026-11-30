import datetime
import pathlib
import sys
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import popular  # noqa: E402
import trending_model as tm  # noqa: E402

NOW = "⬇ Download movie now"
NIGHT = "🌙 Download movie tonight · lower power cost"


def info(kind, tmdb, title, year, overview="An overview.", **kw):
    d = {"k": kind, "id": tmdb, "t": {"en": title, "de": title + " DE"}, "o": {"en": overview, "de": "Eine Übersicht."}, "y": year,
         "g": {"en": ["Drama", "Thriller"], "de": ["Drama", "Thriller"]}, "rt": 120, "ns": None, "cert": "16", "p": {"en": "/p.jpg", "de": "/p.jpg"},
         "b": "/b.jpg", "imdb": "tt0000001", "sc": {"imdb": 7.5, "rtc": 93, "rta": 84, "tmdb": 7.4},
         "cast": [{"n": "Jane Doe", "c": "Hero", "p": "/jane.jpg"}, {"n": "John Roe", "c": "", "p": None}],
         "v": [{"key": "aaaaaaaaaaa", "name": "Trailer", "type": "Trailer", "size": 1080, "lang": "en"}, {"key": "bbbbbbbbbbb", "name": "Teaser", "type": "Teaser", "size": 720, "lang": "de"}],
         "ref": f"{kind}/{tmdb}"}
    d.update(kw)
    return d


def item(kind, tmdb, rank, title, year=2026, o=False, f=None, x=None, season=None, d=None):
    return {"k": kind, "id": tmdb, "s": season, "r": rank, "y": year, "t": {"en": title, "de": title}, "p": {"en": "/p.jpg", "de": "/p.jpg"},
            "o": o, "f": f, "n": not o and not f, "c": "2026-10-29", **({"d": d} if d else {}), **({"x": x} if x else {})}


def unmatched(kind, rank, title):
    return {"k": kind, "id": None, "s": None, "r": rank, "y": None, "t": {"en": title, "de": title}, "p": {"en": None, "de": None},
            "o": False, "f": None, "n": True, "c": None, "u": True}


def row(rid, kind, name, items, logo=None, typ="service"):
    return {"id": rid, "kind": kind, "type": typ, "name": {"en": name, "de": name}, "logo": logo, "items": items}


def lists(movies=(), shows=(), rows=()):
    return {"updated": "2026-10-29T04:39:00", "week": "2026-10-20", "lists": "2026-10-27T04:39:00", "home": {"movies": list(movies), "shows": list(shows)}, "rows": list(rows)}


def coming(*entries):
    return {"updated": "2026-10-29T04:39:00", "items": [{"ref": f"{k}/{t}", "kind": k, "tmdb": t, "d": d, "date": date, "pop": 10.0} for k, t, d, date in entries]}


GENRE_KEYS = ["horror", "documentary", "animation", "family", "thriller", "crime", "mystery", "scifi", "action", "romance", "comedy", "drama"]


class CollectionSpecs(unittest.TestCase):
    def test_collection_specs_names_and_order(self):
        rows = [dict(row(f"top-{tab}-{kind}", kind, name, []), type="top", ranked=True) for kind in ("movie", "tv")
                for tab, name in (("classics", "Top Classics & gems"), ("intriguing", "Top Intriguing"))]
        rows += [row(f"service-{p}-{kind}", kind, name, [], logo=f"/logo{p}.png") for kind in ("movie", "tv") for p, name in popular.SERVICES]
        rows += [dict(row(f"genre-{g}-{kind}", kind, g.title(), [], typ="genre"), ranked=False) for kind in ("movie", "tv") for g in GENRE_KEYS]
        specs = tm.collection_specs(lists(rows=rows))
        self.assertEqual(len(specs), 3 + 4 + 16 + 24)
        self.assertEqual([s["name"] for s in specs][:5], ["Top Switzerland · Movies", "Top Switzerland · Shows", "Coming soon", "Top Classics & gems · Movies", "Top Intriguing · Movies"])
        self.assertEqual(specs[0]["sort"], "01 Top Switzerland · Movies")
        self.assertEqual([s["key"] for s in specs][:8], ["home-movies", "home-shows", "coming", "top-classics-movie", "top-intriguing-movie", "top-classics-tv", "top-intriguing-tv", "service-8-movie"])
        self.assertEqual(specs[7]["logo"], "/logo8.png")
        self.assertIsNone(specs[0]["logo"])
        self.assertEqual((specs[-1]["name"], specs[-1]["sort"]), ("Drama · Shows", "46 Drama · Shows"))
        self.assertEqual((specs[2]["sort"], specs[3]["sort"], specs[1]["sort"]), ("90 Coming soon", "03 Top Classics & gems · Movies", "02 Top Switzerland · Shows"))
        self.assertEqual(sorted(specs, key=lambda s: s["sort"])[-1]["name"], "Coming soon")
        # list order (owned titles at their rank) for the Top lists and Coming soon, by name for the rest
        self.assertEqual([s["key"] for s in specs if s.get("ordered")], ["home-movies", "home-shows", "coming", "top-classics-movie", "top-intriguing-movie", "top-classics-tv", "top-intriguing-tv"])


class UnrankedLists(unittest.TestCase):
    def test_rows_without_rank_numbers_give_no_list_marks(self):
        rows = [row("service-8-tv", "tv", "Netflix", [item("tv", 202, 1, "Shared", f="2160p", x="g202", season=4)]),
                dict(row("genre-horror-tv", "tv", "Horror", [item("tv", 202, 1, "Shared", f="2160p", x="s202", season=4), item("tv", 203, 2, "Owned", o=True)], typ="genre"), ranked=False)]
        l = lists(rows=rows)
        p = tm.plan(l, coming(), {}, {"tv/203": "jf203"}, {})
        members = dict((s["key"], m) for s, m in p.collections)
        self.assertEqual(members["genre-horror-tv"], [("ph", "Shared (2026)"), ("real", "jf203")])
        self.assertEqual(p.placeholders["Shared (2026)"].marks, [("service-8-tv", 1)])
        self.assertNotIn("jf203", p.real_marks)


def user_row(rid, name, items, owner="jane", query="producer:Pat Example"):
    return {"id": rid, "kind": "mixed", "type": "user", "name": {"en": name, "de": name}, "logo": None, "owner": owner, "query": query, "items": items}


class UserLists(unittest.TestCase):
    """Own lists of the Seerr Collections page (lists.json "user")."""

    def test_after_every_automatic_list_and_hidden_gems_sorted_by_name(self):
        l = lists(rows=[row("service-8-movie", "movie", "Netflix", [])])
        l["user"] = [user_row("user-zed", "Zed films", []), user_row("user-pat", "Pat produced", [], owner="joe")]
        specs = tm.collection_specs(l)
        self.assertEqual([s["key"] for s in specs][-2:], ["user-zed", "user-pat"])
        pat = specs[-1]
        self.assertEqual((pat["name"], pat["sort"], pat["user"], pat["art"]), ("Pat produced", "92 Pat produced", True, "Pat produced · by joe"))
        self.assertEqual(pat["overview"], "List by joe: producer:Pat Example")
        self.assertEqual(specs[3]["sort"], "03 Netflix · Movies")
        self.assertFalse(specs[3].get("user"))
        self.assertGreater("92 Pat produced", f"{tm.COMING_SORT + 1} Hidden Gems")

    def test_members_in_list_order_owned_titles_real_missing_ones_placeholders_without_marks(self):
        l = lists(movies=[item("movie", 101, 1, "Shared", f="1080p", x="t101")])
        l["user"] = [user_row("user-pat", "Pat produced", [item("movie", 121, 1, "Owned", o=True), item("movie", 101, 2, "Shared", f="1080p", x="t101"),
                                                           item("tv", 202, 3, "Only Here", season=1), item("movie", 103, 4, "No Release")])]
        p = tm.plan(l, coming(), {}, {"movie/121": "jf121"}, {})
        members = dict((s["key"], m) for s, m in p.collections)
        self.assertEqual(members["user-pat"], [("real", "jf121"), ("ph", "Shared (2026)"), ("ph", "Only Here (2026)"), ("ph", "No Release (2026)")])
        self.assertEqual(p.placeholders["Only Here (2026)"].kind, "tv")
        self.assertEqual(p.placeholders["Only Here (2026)"].marks, [])
        self.assertEqual(p.placeholders["Shared (2026)"].marks, [("home-movies", 1)])
        self.assertEqual((p.placeholders["Shared (2026)"].state, p.placeholders["No Release (2026)"].state), ("found", "none"))
        self.assertNotIn("jf121", p.real_marks)
        self.assertEqual(len(p.art["user-pat"]), 4)


class RetentionLists(unittest.TestCase):
    """Storage retention (Movie-Downloads README "Storage retention"): "Leaving soon" holds the real items, a title whose files went comes back as a requestable placeholder in "Left the server"."""

    def test_leaving_titles_real_gone_titles_placeholders_with_download_versions(self):
        l = lists()
        l["user"] = [user_row("user-retention-leaving", "Leaving soon", [item("movie", 131, 1, "Still Here", o=True)], owner="the server"),
                     user_row("user-retention-gone", "Left the server", [item("movie", 132, 1, "Deleted Film", f="2160p", x="t132"), item("tv", 233, 2, "Deleted Show", season=1)], owner="the server")]
        p = tm.plan(l, coming(), {}, {"movie/131": "jf131"}, {})
        members = dict((s["key"], m) for s, m in p.collections)
        self.assertEqual(members["user-retention-leaving"], [("real", "jf131")])
        self.assertEqual(members["user-retention-gone"], [("ph", "Deleted Film (2026)"), ("ph", "Deleted Show (2026)")])
        film = p.placeholders["Deleted Film (2026)"]
        self.assertEqual((film.state, film.x, film.marks), ("found", "t132", []))
        self.assertEqual(p.placeholders["Deleted Show (2026)"].kind, "tv")


class Plan(unittest.TestCase):
    def test_owned_title_is_real_member(self):
        l = lists(movies=[item("movie", 121, 1, "Owned Film", o=True)])
        p = tm.plan(l, coming(), {}, {"movie/121": "jf121"}, {})
        self.assertEqual(p.placeholders, {})
        members = dict((s["key"], m) for s, m in p.collections)
        self.assertEqual(members["home-movies"], [("real", "jf121")])

    def test_owned_since_the_list_ran_is_real_member(self):
        l = lists(movies=[item("movie", 121, 1, "New Film", f="1080p", x="tok121")])
        p = tm.plan(l, coming(), {}, {"movie/121": "jf121"}, {})
        self.assertEqual(p.placeholders, {})
        self.assertEqual(dict((s["key"], m) for s, m in p.collections)["home-movies"], [("real", "jf121")])

    def test_art_refs_first_members_posters_and_backdrops(self):
        l = lists(movies=[item("movie", 1, 1, "One", d="d1"), item("movie", 2, 2, "Two", o=True), item("movie", 3, 3, "Three"), item("movie", 4, 4, "Four"), item("movie", 5, 5, "Five")])
        details = {"d1": info("movie", 1, "One", 2026, b="/b1.jpg")}
        p = tm.plan(l, coming(), details, {"movie/3": "jf3"}, {})
        self.assertEqual(p.art["home-movies"], [{"p": "/p.jpg", "b": "/b1.jpg"}, {"p": "/p.jpg", "b": None}, {"p": "/p.jpg", "b": None}, {"p": "/p.jpg", "b": None}])
        self.assertEqual(p.art["home-shows"], [])

    def test_title_in_two_lists_one_placeholder_sorted_by_first_list(self):
        l = lists(movies=[item("movie", 5, 3, "Shared Film", f="2160p", x="tok5")],
                  rows=[row("service-8-movie", "movie", "Netflix", [item("movie", 9, 1, "Other"), item("movie", 5, 7, "Shared Film", f="2160p", x="tok5")])])
        p = tm.plan(l, coming(), {}, {}, {})
        shared = [ph for ph in p.placeholders.values() if ph.key == "movie/5"]
        self.assertEqual(len(shared), 1)
        ph = shared[0]
        self.assertEqual(ph.sort_title, "01-03 Shared Film")
        members = dict((s["key"], m) for s, m in p.collections)
        self.assertEqual(members["home-movies"], [("ph", ph.folder)])
        self.assertEqual(members["service-8-movie"], [("ph", p.placeholders["Other (2026)"].folder), ("ph", ph.folder)])
        self.assertEqual(p.placeholders["Other (2026)"].sort_title, "04-01 Other")

    def test_never_checked_title_is_a_pending_placeholder_without_the_red_banner(self):
        e = dict(item("movie", 7, 1, "Unchecked"), c=None)
        l = lists(movies=[e, item("movie", 8, 2, "Checked")])
        by = {ph.key: ph for ph in tm.plan(l, coming(), {}, {}, {}).placeholders.values()}
        ph = by["movie/7"]
        self.assertEqual((ph.state, ph.badge, ph.x), ("pending", None, None))
        self.assertEqual(ph.files, {f"{ph.folder}.mp4": "unavailable"})
        self.assertIn("Release check pending", tm.nfo(ph))
        self.assertEqual((by["movie/8"].state, by["movie/8"].badge), ("none", "none"))

    def test_states_and_files(self):
        l = lists(movies=[item("movie", 1, 1, "Found", f="2160p", x="tok1", d="d1"), item("movie", 2, 2, "Nothing"), item("movie", 3, 3, "Req Night", f="1080p", x="tok3"),
                          item("movie", 4, 4, "Downloading", f="1080p", x="tok4"), item("movie", 5, 5, "Declined", f="1080p", x="tok5")],
                  shows=[item("tv", 10, 1, "Show", f="1080p", x="tok10", season=2), item("tv", 11, 2, "Asked", f="1080p", x="tok11")])
        c = coming(("movie", 20, "d20", "2026-11-04"))
        details = {"d1": info("movie", 1, "Found", 2026), "d20": info("movie", 20, "Upcoming", 2026)}
        states = {"tv/11": ("requested", "night"), "movie/3": ("requested", "night"), "movie/4": ("downloading", "now"), "movie/5": ("declined", None), "movie/1": (None, None)}
        p = tm.plan(l, c, details, {}, states)
        by = {ph.key: ph for ph in p.placeholders.values()}

        ph = by["movie/1"]
        self.assertEqual((ph.state, ph.badge, ph.mode, ph.x), ("found", "found", None, "tok1"))
        self.assertEqual(ph.files, {f"{ph.folder} - {NOW}.mp4": "now", f"{ph.folder} - {NIGHT}.mp4": "night"})
        self.assertEqual(ph.info, details["d1"])

        ph = by["tv/10"]
        self.assertEqual((ph.state, ph.badge, ph.season), ("found", "found", 2))
        self.assertEqual(ph.files, {"Season 00/S00E01 - ⬇ Download series now.mp4": "now", "Season 00/S00E02 - 🌙 Download series tonight · lower power cost.mp4": "night"})

        ph = by["tv/11"]
        self.assertEqual((ph.state, ph.mode), ("requested", "night"))
        self.assertEqual(ph.files, {"Season 00/S00E01.mp4": "requested"})

        ph = by["movie/2"]
        self.assertEqual((ph.state, ph.badge, ph.x), ("none", "none", None))
        self.assertEqual(ph.files, {f"{ph.folder}.mp4": "unavailable"})

        ph = by["movie/3"]
        self.assertEqual((ph.state, ph.badge, ph.mode), ("requested", "requested", "night"))
        self.assertEqual(ph.files, {f"{ph.folder}.mp4": "requested"})

        ph = by["movie/4"]
        self.assertEqual((ph.state, ph.badge, ph.mode), ("downloading", "downloading", "now"))
        self.assertEqual(ph.files, {f"{ph.folder}.mp4": "requested"})

        ph = by["movie/5"]
        self.assertEqual((ph.state, ph.badge), ("none", "none"))
        self.assertEqual(ph.files, {f"{ph.folder}.mp4": "unavailable"})

        ph = by["movie/20"]
        self.assertEqual((ph.state, ph.badge, ph.title, ph.coming_date), ("coming", None, "Upcoming", "2026-11-04"))
        self.assertEqual(ph.files, {f"{ph.folder}.mp4": "coming"})
        self.assertEqual(ph.sort_title, "03-01 Upcoming")

    def test_popular_entry_wins_over_coming(self):
        l = lists(rows=[row("service-8-movie", "movie", "Netflix", [item("movie", 20, 2, "Upcoming", f="1080p", x="tok20")])])
        p = tm.plan(l, coming(("movie", 20, "d20", "2026-11-04")), {"d20": info("movie", 20, "Upcoming", 2026)}, {}, {})
        (ph,) = p.placeholders.values()
        self.assertEqual((ph.state, ph.x, ph.sort_title, ph.coming_date), ("found", "tok20", "03-01 Upcoming", "2026-11-04"))
        members = dict((s["key"], m) for s, m in p.collections)
        self.assertEqual(members["coming"], [("ph", ph.folder)])
        self.assertEqual(members["service-8-movie"], [("ph", ph.folder)])

    def test_rank_only_for_titles_whose_first_list_is_a_top_10(self):
        l = lists(movies=[item("movie", 5, 3, "Shared Film")], shows=[item("tv", 6, 10, "Show"), unmatched("tv", 7, "Mystery")],
                  rows=[row("service-8-movie", "movie", "Netflix", [item("movie", 9, 1, "Other"), item("movie", 5, 7, "Shared Film")])])
        p = tm.plan(l, coming(("movie", 20, "d20", "2026-11-04")), {"d20": info("movie", 20, "Upcoming", 2026)}, {}, {})
        ranks = {ph.title: ph.rank for ph in p.placeholders.values()}
        self.assertEqual(ranks, {"Shared Film": 3, "Show": 10, "Mystery": 7, "Other": None, "Upcoming": None})

    def test_marks_one_per_list_top_10_first_then_best_rank(self):
        l = lists(movies=[item("movie", 5, 8, "Shared Film"), item("movie", 3, 2, "Owned")], shows=[unmatched("tv", 4, "Mystery")],
                  rows=[row("service-8-movie", "movie", "Netflix", [item("movie", 9, 1, "Other"), item("movie", 5, 5, "Shared Film"), item("movie", 3, 6, "Owned")]),
                        row("genre-horror-movie", "movie", "Horror", [item("movie", 5, 1, "Shared Film"), item("movie", 3, 1, "Owned")], typ="genre"),
                        row("genre-comedy-movie", "movie", "Comedy", [item("movie", 5, 5, "Shared Film")], typ="genre")])
        p = tm.plan(l, coming(("movie", 20, "d20", "2026-11-04")), {"d20": info("movie", 20, "Upcoming", 2026)}, {"movie/3": "jf3"}, {})
        marks = {ph.title: ph.marks for ph in p.placeholders.values()}
        self.assertEqual(marks, {"Shared Film": [("home-movies", 8), ("genre-horror-movie", 1), ("service-8-movie", 5), ("genre-comedy-movie", 5)],
                                 "Mystery": [("home-shows", 4)], "Other": [("service-8-movie", 1)], "Upcoming": []})
        self.assertEqual(p.real_marks, {"jf3": [("home-movies", 2), ("genre-horror-movie", 1), ("service-8-movie", 6)]})

    def test_coming_soon_members_carry_their_date_and_next_episode(self):
        c = coming(("tv", 30, "d30", "2026-11-04"), ("tv", 31, "d31", "2026-11-11"), ("movie", 20, "d20", "2026-11-05"))
        c["items"][1].update(s=1, e=5)
        details = {"d30": info("tv", 30, "Running Show", 2020), "d31": info("tv", 31, "New Show", 2026), "d20": info("movie", 20, "Upcoming", 2026)}
        p = tm.plan(lists(), c, details, {"tv/30": "jf30"}, {})
        phs = {ph.title: ph for ph in p.placeholders.values()}
        self.assertEqual((phs["New Show"].coming_date, phs["New Show"].coming_ep), ("2026-11-11", (1, 5)))
        self.assertEqual((phs["Upcoming"].coming_date, phs["Upcoming"].coming_ep), ("2026-11-05", None))
        self.assertEqual(p.real_dates, {"jf30": ("2026-11-04", None)})

    def test_owned_movie_has_no_date_an_owned_series_keeps_its_next_episode(self):
        c = coming(("tv", 30, "d30", "2026-11-04"), ("movie", 20, "d20", "2026-12-29"))
        details = {"d30": info("tv", 30, "Running Show", 2020), "d20": info("movie", 20, "In Library", 2026)}
        p = tm.plan(lists(), c, details, {"tv/30": "jf30", "movie/20": "jf20"}, {})
        self.assertEqual(p.real_dates, {"jf30": ("2026-11-04", None)})

    def test_date_label_like_the_web_cards_until_the_day_passed(self):
        today = datetime.date(2026, 10, 30)
        self.assertEqual(tm.date_label("2026-11-04", (1, 5), today), "Wed 4 Nov · S01E05")
        self.assertEqual(tm.date_label("2026-11-05", None, today), "Thu 5 Nov")
        self.assertEqual(tm.date_label("2026-11-04", (2, None), today), "Wed 4 Nov · S02")
        self.assertEqual(tm.date_label("2027-01-04", None, today), "Mon 4 Jan 2027")
        self.assertEqual(tm.date_label("2026-10-30", None, today), "Fri 30 Oct")
        self.assertIsNone(tm.date_label("2026-10-29", (1, 1), today))
        self.assertIsNone(tm.date_label(None, None, today))
        self.assertIsNone(tm.date_label("soon", None, today))

    def test_owned_title_only_in_coming_soon_has_no_marks(self):
        p = tm.plan(lists(), coming(("tv", 30, "d30", "2026-11-04")), {"d30": info("tv", 30, "Running Show", 2020)}, {"tv/30": "jf30"}, {})
        self.assertEqual(p.real_marks, {})

    def test_coming_owned_is_real_and_without_details_skipped(self):
        c = coming(("tv", 30, "d30", "2026-11-04"), ("movie", 31, "missing", "2026-11-05"))
        p = tm.plan(lists(), c, {"d30": info("tv", 30, "Running Show", 2020)}, {"tv/30": "jf30"}, {})
        self.assertEqual(p.placeholders, {})
        self.assertEqual(dict((s["key"], m) for s, m in p.collections)["coming"], [("real", "jf30")])

    def test_unmatched_entry_gets_title_only_placeholder_at_its_rank(self):
        l = lists(shows=[item("tv", 1, 1, "Known"), unmatched("tv", 2, "Instadocs: AI Gone Wild"), item("tv", 3, 3, "Later")])
        p = tm.plan(l, coming(), {}, {}, {})
        ph = p.placeholders["Instadocs AI Gone Wild"]
        self.assertEqual((ph.key, ph.kind, ph.tmdb, ph.state, ph.x, ph.badge, ph.info), ("u/instadocs: ai gone wild", "tv", None, "none", None, "none", None))
        self.assertEqual(ph.files, {"Season 00/S00E01.mp4": "unavailable"})
        self.assertEqual(ph.sort_title, "02-02 Instadocs: AI Gone Wild")
        members = dict((s["key"], m) for s, m in p.collections)["home-shows"]
        self.assertEqual(members, [("ph", "Known (2026)"), ("ph", "Instadocs AI Gone Wild"), ("ph", "Later (2026)")])
        root = ET.fromstring(tm.nfo(ph).encode())
        self.assertEqual(root.tag, "tvshow")
        self.assertEqual([c.tag for c in root], ["title", "sorttitle", "plot", "dateadded"])
        self.assertEqual(root.findtext("title"), "Instadocs: AI Gone Wild")
        self.assertEqual(root.findtext("plot"), tm.PREFIX["none"])
        ep = ET.fromstring(tm.episode_nfos(ph)["Season 00/S00E01.nfo"].encode())
        self.assertEqual((ep.findtext("title"), ep.findtext("season"), ep.findtext("episode")), (tm.PREFIX["none"], "0", "1"))

    def test_unmatched_entry_kind_follows_its_first_list(self):
        l = lists(movies=[unmatched("movie", 4, "Film Mystery")], rows=[row("genre-drama-tv", "tv", "Drama", [unmatched("movie", 2, "Show Mystery")], typ="genre")])
        p = tm.plan(l, coming(), {}, {}, {})
        self.assertEqual({ph.title: (ph.kind, list(ph.files.values())) for ph in p.placeholders.values()},
                         {"Film Mystery": ("movie", ["unavailable"]), "Show Mystery": ("tv", ["unavailable"])})

    def test_unmatched_title_in_two_lists_is_one_placeholder(self):
        l = lists(shows=[unmatched("tv", 1, "Mystery")], rows=[row("service-8-tv", "tv", "Netflix", [unmatched("tv", 4, "Mystery")])])
        p = tm.plan(l, coming(), {}, {}, {})
        self.assertEqual(list(p.placeholders), ["Mystery"])
        members = dict((s["key"], m) for s, m in p.collections)
        self.assertEqual((members["home-shows"], members["service-8-tv"]), ([("ph", "Mystery")], [("ph", "Mystery")]))

    def test_unmatched_entry_once_matched_becomes_the_normal_placeholder(self):
        before = tm.plan(lists(shows=[unmatched("tv", 1, "Mystery")]), coming(), {}, {}, {})
        after = tm.plan(lists(shows=[item("tv", 77, 1, "Mystery")]), coming(), {}, {}, {})
        self.assertEqual([ph.key for ph in before.placeholders.values()], ["u/mystery"])
        self.assertEqual([ph.key for ph in after.placeholders.values()], ["tv/77"])

    def test_unmatched_without_title_or_with_id_flag_is_skipped(self):
        odd = {**item("tv", 5, 2, "Flagged"), "u": True}
        l = lists(shows=[unmatched("tv", 1, " : "), odd])
        p = tm.plan(l, coming(), {}, {}, {})
        self.assertEqual(p.placeholders, {})

    def test_unmatched_key_keeps_accents_and_punctuation(self):
        self.assertEqual(tm.entry_key(unmatched("tv", 1, "Instadocs: AI  Gone Wild")), "u/instadocs: ai gone wild")
        self.assertEqual(tm.entry_key(unmatched("movie", 1, "Am\u0065\u0301lie")), tm.entry_key(unmatched("movie", 2, "AM\u00c9LIE")))
        self.assertIsNone(tm.entry_key(unmatched("movie", 1, "?!")))

    def test_unmatched_titles_differing_in_accents_or_punctuation_stay_apart(self):
        l = lists(movies=[unmatched("movie", 1, "Am\u00e9lie"), unmatched("movie", 2, "Amelie"), unmatched("movie", 3, "Spider-Man"), unmatched("movie", 4, "Spider Man")])
        p = tm.plan(l, coming(), {}, {}, {})
        self.assertEqual(sorted(ph.title for ph in p.placeholders.values()), ["Amelie", "Am\u00e9lie", "Spider Man", "Spider-Man"])
        self.assertEqual(len(dict((s["key"], m) for s, m in p.collections)["home-movies"]), 4)

    def test_collections_cover_every_spec_in_order(self):
        l = lists(rows=[row("genre-drama-movie", "movie", "Drama", [], typ="genre")])
        p = tm.plan(l, coming(), {}, {}, {})
        self.assertEqual([s["key"] for s, _ in p.collections], ["home-movies", "home-shows", "coming", "genre-drama-movie"])


class Nfo(unittest.TestCase):
    def ph(self, state="found", mode=None, d=None, date=None):
        l = lists(movies=[item("movie", 1, 4, "Film", f="1080p", x="tok", d="d1")])
        states = {"movie/1": (state, mode)} if state in ("requested", "downloading") else {}
        if state == "none":
            l["home"]["movies"][0].update(f=None, n=True, x=None)
        p = tm.plan(l, coming(("movie", 1, "d1", date or "2026-11-04")), {"d1": d or info("movie", 1, "Film", 2026, overview="English overview.")}, {}, states)
        return next(iter(p.placeholders.values()))

    def test_nfo_fields(self):
        root = ET.fromstring(tm.nfo(self.ph()).encode("utf-8"))
        self.assertEqual(root.tag, "movie")
        self.assertEqual(root.findtext("title"), "Film")
        self.assertEqual(root.findtext("sorttitle"), "01-04 Film")
        self.assertEqual(root.findtext("year"), "2026")
        self.assertEqual(root.findtext("plot"), tm.PREFIX["found"] + "\n\nEnglish overview.")
        self.assertEqual(tm.PREFIX["found"], "⬇ Not downloaded — choose a version (⋯ / Version) and press Play")
        self.assertEqual([g.text for g in root.findall("genre")], ["Drama", "Thriller"])
        self.assertEqual(root.findtext("rating"), "7.4")
        self.assertEqual(root.findtext("criticrating"), "93")
        self.assertEqual(root.findtext("mpaa"), "16")
        self.assertEqual([t.text for t in root.findall("trailer")], ["plugin://plugin.video.youtube/?action=play_video&videoid=aaaaaaaaaaa",
                                                                   "plugin://plugin.video.youtube/?action=play_video&videoid=bbbbbbbbbbb"])
        actors = root.findall("actor")
        self.assertEqual([(a.findtext("name"), a.findtext("role"), a.findtext("thumb")) for a in actors],
                         [("Jane Doe", "Hero", "https://image.tmdb.org/t/p/w185/jane.jpg"), ("John Roe", None, None)])
        self.assertIsNone(root.find("uniqueid"))

    def test_nfo_date_added_is_old_so_placeholders_never_rank_as_recently_added(self):
        root = ET.fromstring(tm.nfo(self.ph()).encode("utf-8"))
        self.assertEqual(root.findtext("dateadded"), "2000-01-01 00:00:00")

    def test_nfo_prefixes_per_state(self):
        plot = lambda ph: ET.fromstring(tm.nfo(ph).encode()).findtext("plot")
        self.assertTrue(plot(self.ph("requested", "night")).startswith("✓ Requested — downloading tonight\n\n"))
        self.assertTrue(plot(self.ph("requested", "now")).startswith("✓ Requested — downloading now\n\n"))
        self.assertTrue(plot(self.ph("downloading", None)).startswith("✓ Requested — downloading now\n\n"))
        self.assertTrue(plot(self.ph("none")).startswith("Not able to download yet — checked daily\n\n"))
        self.assertEqual(set(tm.PREFIX.values()), {"⬇ Not downloaded — choose a version (⋯ / Version) and press Play", "✓ Requested — downloading tonight",
                                                   "✓ Requested — downloading now", "Not able to download yet — checked daily",
                                               "⏳ Release check pending — the download versions follow once a release is found"})

    def test_coming_plot_prefix(self):
        p = tm.plan(lists(), coming(("movie", 20, "d20", "2026-11-04")), {"d20": info("movie", 20, "Upcoming", 2026, overview="Soon.")}, {}, {})
        ph = next(iter(p.placeholders.values()))
        self.assertEqual(ET.fromstring(tm.nfo(ph).encode()).findtext("plot"), "Coming soon — 4 Nov 2026\n\nSoon.")

    def test_nfo_without_details(self):
        l = lists(movies=[item("movie", 1, 1, "Bare <&> Film", year=None)])
        ph = next(iter(tm.plan(l, coming(), {}, {}, {}).placeholders.values()))
        root = ET.fromstring(tm.nfo(ph).encode())
        self.assertEqual(root.findtext("title"), "Bare <&> Film")
        self.assertEqual(root.findtext("plot"), tm.PREFIX["none"])
        self.assertIsNone(root.find("year"))
        self.assertIsNone(root.find("rating"))
        self.assertTrue(tm.nfo(ph).startswith("<?xml"))


class Shows(unittest.TestCase):
    def ph(self, state="found", mode=None):
        l = lists(shows=[item("tv", 7, 2, "Show", f="1080p", x="tok", d="d7")])
        states = {"tv/7": (state, mode)} if state in ("requested", "downloading") else {}
        if state == "none":
            l["home"]["shows"][0].update(f=None, n=True, x=None)
        p = tm.plan(l, coming(), {"d7": info("tv", 7, "Show", 2024, overview="Series overview.")}, {}, states)
        return next(iter(p.placeholders.values()))

    def test_libraries_per_kind(self):
        self.assertEqual(tm.LIBRARIES, {"movie": "Trending items", "tv": "Trending shows"})
        folders = [{"Name": "Trending items", "ItemId": "m"}, {"Name": "Trending shows", "ItemId": "s"}]
        self.assertEqual((tm.library_id(folders), tm.library_id(folders, tm.SHOWS_LIBRARY)), ("m", "s"))

    def test_tvshow_nfo(self):
        root = ET.fromstring(tm.nfo(self.ph()).encode())
        self.assertEqual(root.tag, "tvshow")
        self.assertEqual((root.findtext("title"), root.findtext("sorttitle"), root.findtext("year")), ("Show", "02-02 Show", "2026"))
        self.assertEqual(root.findtext("plot"), "⬇ Not downloaded — open Specials, choose ⬇ now or 🌙 tonight and press Play\n\nSeries overview.")
        self.assertEqual(root.findtext("dateadded"), tm.DATE_ADDED)
        self.assertEqual([g.text for g in root.findall("genre")], ["Drama", "Thriller"])
        self.assertEqual(len(root.findall("trailer")), 2)
        self.assertEqual(len(root.findall("actor")), 2)
        self.assertIsNone(root.find("uniqueid"))

    def test_episode_nfos_found(self):
        eps = tm.episode_nfos(self.ph())
        self.assertEqual(list(eps), ["Season 00/S00E01 - ⬇ Download series now.nfo", "Season 00/S00E02 - 🌙 Download series tonight · lower power cost.nfo"])
        roots = [ET.fromstring(x.encode()) for x in eps.values()]
        self.assertEqual([r.tag for r in roots], ["episodedetails", "episodedetails"])
        self.assertEqual([r.findtext("title") for r in roots], ["⬇ Download series now", "🌙 Download series tonight · lower power cost"])
        self.assertEqual([(r.findtext("season"), r.findtext("episode")) for r in roots], [("0", "1"), ("0", "2")])
        self.assertEqual([r.findtext("showtitle") for r in roots], ["Show", "Show"])
        self.assertTrue(all(r.findtext("dateadded") == tm.DATE_ADDED for r in roots))
        self.assertIn("now", roots[0].findtext("plot"))
        self.assertIn("tonight", roots[1].findtext("plot"))
        self.assertIsNone(roots[0].find("uniqueid"))

    def test_episode_nfo_single_clip_titles(self):
        def one(state, mode=None):
            (name, xml), = tm.episode_nfos(self.ph(state, mode)).items()
            self.assertEqual(name, "Season 00/S00E01.nfo")
            return ET.fromstring(xml.encode())
        self.assertEqual(one("none").findtext("title"), "Not able to download yet — checked daily")
        self.assertEqual(one("requested", "night").findtext("title"), "✓ Requested — downloading tonight")
        self.assertEqual(one("downloading").findtext("title"), "✓ Requested — downloading now")
        self.assertEqual(one("none").findtext("plot"), "Series overview.")

    def test_movie_has_no_episode_nfos(self):
        l = lists(movies=[item("movie", 1, 1, "Film", f="1080p", x="tok")])
        self.assertEqual(tm.episode_nfos(next(iter(tm.plan(l, coming(), {}, {}, {}).placeholders.values()))), {})

    def test_coming_series_single_episode(self):
        p = tm.plan(lists(), coming(("tv", 40, "d40", "2026-11-04")), {"d40": info("tv", 40, "New Show", 2026)}, {}, {})
        ph = next(iter(p.placeholders.values()))
        self.assertEqual(ph.files, {"Season 00/S00E01.mp4": "coming"})
        (xml,) = tm.episode_nfos(ph).values()
        self.assertEqual(ET.fromstring(xml.encode()).findtext("title"), "Coming soon — 4 Nov 2026")


class FolderNames(unittest.TestCase):
    def test_folder_names_unique_and_safe(self):
        name = tm.folder_name("AC/DC: Live", 2024, set())
        self.assertFalse(set('/:*?"<>|') & set(name), name)
        self.assertTrue(name.endswith(" (2024)"))

        def names():
            l = lists(movies=[item("movie", 7, 1, "X", year=2024)], shows=[item("tv", 3, 1, "X", year=2024)])
            p = tm.plan(l, coming(), {}, {}, {})
            return {ph.key: ph.folder for ph in p.placeholders.values()}
        first = names()
        self.assertEqual(first, {"movie/7": "X (2024)", "tv/3": "X (2024) (Series)"})
        self.assertEqual(names(), first)

    def test_folder_name_collisions_and_edges(self):
        taken = set()
        self.assertEqual(tm.folder_name("X", 2024, taken), "X (2024)")
        self.assertEqual(tm.folder_name("x", 2024, taken), "x (2024) (2)")
        self.assertEqual(tm.folder_name("X", 2024, taken, kind="tv"), "X (2024) (Series)")
        self.assertEqual(tm.folder_name("X", 2024, taken, kind="tv"), "X (2024) (Series) (2)")
        self.assertEqual(tm.folder_name("...", None, set()), "Untitled")
        self.assertEqual(tm.folder_name("A\\B\tC.", None, set()), "A B C")
        long = tm.folder_name("é" * 300, 2024, set())
        self.assertLessEqual(len(long.encode()), tm.FOLDER_MAX_BYTES)
        self.assertTrue(long.endswith(" (2024)"))


if __name__ == "__main__":
    unittest.main()
