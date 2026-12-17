import importlib.util
import json
import pathlib
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dr = load("discover_refresh", "discover-refresh.py")
ap = load("discover_refresh_apply", "discover-refresh-apply.py")

NONE = "data:image/svg+xml;base64,AAAA"


def fp(n=1, done=0, scored=0, end="", scored_at=""):
    return [n, done, scored, end, scored_at]


def detect(**users):
    return {"users": {uid: {"username": name, "types": types} for uid, (name, types) in users.items()}}


class Plan(unittest.TestCase):
    def test_first_sight_of_a_user_is_baseline_only(self):
        jobs, state = dr.plan(detect(**{"2": ("jane", {"book": fp()})}), {}, set(), 10)
        self.assertEqual(jobs, [])
        self.assertEqual(state, {"2": {"book": fp()}})

    def test_unchanged_user_is_untouched(self):
        old = {"2": {"book": fp(), "movie": fp(3)}}
        jobs, state = dr.plan(detect(**{"2": ("jane", {"book": fp(), "movie": fp(3)})}), old, set(), 10)
        self.assertEqual(jobs, [])
        self.assertEqual(state, old)

    def test_finished_item_refreshes_that_user_and_type_only(self):
        old = {"2": {"book": fp(), "movie": fp(3)}, "4": {"book": fp()}}
        new = detect(**{"2": ("jane", {"book": fp(1, 1, 0, "2026-12-17"), "movie": fp(3)}), "4": ("joe", {"book": fp()})})
        jobs, _ = dr.plan(new, old, set(), 10)
        self.assertEqual(jobs, [dr.Job("2", "jane", "book", fp(1, 1, 0, "2026-12-17"))])

    def test_rating_and_new_entry_and_removed_entry_count(self):
        old = {"2": {"book": fp(1), "movie": fp(2), "game": fp(1)}}
        new = detect(**{"2": ("jane", {"book": fp(1, 0, 1, "", "2026-12-17"), "movie": fp(3)})})
        types = sorted(j.media_type for j in dr.plan(new, old, set(), 10)[0])
        self.assertEqual(types, ["book", "game", "movie"])

    def test_new_type_for_known_user_counts(self):
        old = {"2": {"book": fp()}}
        jobs, _ = dr.plan(detect(**{"2": ("jane", {"book": fp(), "comic": fp()})}), old, set(), 10)
        self.assertEqual([j.media_type for j in jobs], ["comic"])

    def test_skip_users_never_planned_or_stored(self):
        jobs, state = dr.plan(detect(**{"9": ("floppy-sync", {"book": fp()})}), {}, {"floppy-sync"}, 10)
        self.assertEqual((jobs, state), ([], {}))

    def test_cap_leaves_the_rest_for_the_next_run(self):
        old = {"2": {"book": fp(), "movie": fp(), "tv": fp()}}
        new = detect(**{"2": ("jane", {"book": fp(2), "movie": fp(2), "tv": fp(2)})})
        jobs, state = dr.plan(new, old, set(), 2)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(state["2"]["tv"], fp())

    def test_plan_keeps_old_fingerprint_until_the_refresh_worked(self):
        old = {"2": {"book": fp()}}
        jobs, state = dr.plan(detect(**{"2": ("jane", {"book": fp(2)})}), old, set(), 10)
        self.assertEqual(state["2"]["book"], fp())
        self.assertEqual(jobs[0].fingerprint, fp(2))


class RunBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state_dir = self.tmp.name
        self.calls = []

    def runner(self, check=None, det=None, covers=None, cmd_code=0):
        def run(kind, arg=None):
            self.calls.append((kind, arg))
            if kind == "snippet":
                op = arg["op"]
                if op == "check":
                    return 0, "RESULT " + json.dumps(check or {"ok": True, "upstream_books": False})
                if op == "detect":
                    return 0, "RESULT " + json.dumps(det)
                if op == "covers":
                    return 0, "RESULT " + json.dumps(covers or {"types": {}})
            if kind == "command":
                return cmd_code, "Rebuild complete (rows=5, profiles=1)."
            raise AssertionError(kind)
        return run

    def write_state(self, state):
        pathlib.Path(self.state_dir, "state.json").write_text(json.dumps(state))


class Run(RunBase):
    def test_internals_changed_does_nothing_and_exits_zero(self):
        out = []
        code = dr.run(self.runner(check={"ok": False, "missing": ["app.discover.tab_cache.refresh_tab_cache"]}), self.state_dir, out.append)
        self.assertEqual(code, 0)
        self.assertEqual([c[0] for c in self.calls], ["snippet"])
        self.assertIn("skipped", out[0])

    def test_first_run_stores_baseline_and_sweeps_covers_without_rebuild(self):
        det = detect(**{"2": ("jane", {"book": fp()})})
        out = []
        code = dr.run(self.runner(det=det, covers={"types": {"book": {"missing": 0, "filled": 0}}}), self.state_dir, out.append)
        self.assertEqual(code, 0)
        self.assertNotIn("command", [c[0] for c in self.calls])
        self.assertEqual(json.loads(pathlib.Path(self.state_dir, "state.json").read_text()), {"2": {"book": fp()}})

    def test_change_runs_the_floppy_command_then_covers_and_logs_a_line(self):
        self.write_state({"2": {"book": fp()}})
        det = detect(**{"2": ("jane", {"book": fp(1, 1, 0, "2026-12-17")})})
        out = []
        code = dr.run(self.runner(det=det, covers={"types": {"book": {"missing": 3, "filled": 2, "none": 1}}}), self.state_dir, out.append)
        self.assertEqual(code, 0)
        kinds = [c[0] for c in self.calls]
        self.assertEqual(kinds, ["snippet", "snippet", "command", "snippet", "snippet"])
        self.assertEqual(self.calls[2][1], ("2", "book"))
        self.assertEqual(self.calls[3][1]["rebuild"], True)
        self.assertEqual(self.calls[3][1]["media_types"], ["book"])
        self.assertTrue(any(l.startswith("refresh user=jane types=book") for l in out), out)
        self.assertEqual(json.loads(pathlib.Path(self.state_dir, "state.json").read_text())["2"]["book"], fp(1, 1, 0, "2026-12-17"))

    def test_every_run_logs_one_summary_line(self):
        self.write_state({"2": {"book": fp()}})
        det = detect(**{"2": ("jane", {"book": fp(2)}), "4": ("joe", {})})
        out = []
        dr.run(self.runner(det=det), self.state_dir, out.append)
        self.assertEqual(out[0], "discover-refresh: users=2 changed=1 baseline=1 google=off")

    def test_failed_command_keeps_old_state_and_exits_nonzero(self):
        self.write_state({"2": {"book": fp()}})
        det = detect(**{"2": ("jane", {"book": fp(2)})})
        out = []
        code = dr.run(self.runner(det=det, cmd_code=1), self.state_dir, out.append)
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(pathlib.Path(self.state_dir, "state.json").read_text())["2"]["book"], fp())

    def test_sweep_covers_every_user_without_rebuild(self):
        self.write_state({"2": {"book": fp()}, "4": {"book": fp()}})
        det = detect(**{"2": ("jane", {"book": fp()}), "4": ("joe", {"book": fp()})})
        dr.run(self.runner(det=det), self.state_dir, lambda _l: None)
        sweeps = [c[1] for c in self.calls if c[0] == "snippet" and c[1]["op"] == "covers"]
        self.assertEqual(sorted(s["user_id"] for s in sweeps), [2, 4])
        self.assertTrue(all(not s["rebuild"] for s in sweeps))

    def test_books_upstream_flag_is_passed_to_covers(self):
        self.write_state({"2": {"book": fp()}})
        det = detect(**{"2": ("jane", {"book": fp()})})
        dr.run(self.runner(check={"ok": True, "upstream_books": True}, det=det), self.state_dir, lambda _l: None)
        sweep = [c[1] for c in self.calls if c[0] == "snippet" and c[1]["op"] == "covers"][0]
        self.assertTrue(sweep["skip_open_library"])

    def test_corrupt_state_is_treated_as_empty(self):
        pathlib.Path(self.state_dir, "state.json").write_text("{nope")
        det = detect(**{"2": ("jane", {"book": fp()})})
        self.assertEqual(dr.run(self.runner(det=det), self.state_dir, lambda _l: None), 0)
        self.assertNotIn("command", [c[0] for c in self.calls])


class Command(unittest.TestCase):
    def test_floppy_command_line_is_the_own_manage_command(self):
        argv = dr.manage_argv("2", "book")
        self.assertEqual(argv[:2], ["/usr/bin/docker", "exec"])
        self.assertIn("manage_discover_cache", " ".join(argv))
        self.assertEqual(argv[-2:], ["2", "book"])

    def test_refuses_odd_ids_and_types(self):
        with self.assertRaises(ValueError):
            dr.manage_argv("2; rm", "book")
        with self.assertRaises(ValueError):
            dr.manage_argv("2", "nonsense")


class Selftest(unittest.TestCase):
    def test_ok_only_when_internals_present(self):
        good = lambda kind, arg=None: (0, "RESULT " + json.dumps({"ok": True, "upstream_books": False}))
        bad = lambda kind, arg=None: (0, "RESULT " + json.dumps({"ok": False, "missing": ["x"]}))
        self.assertTrue(dr.selftest(good, lambda _l: None))
        self.assertFalse(dr.selftest(bad, lambda _l: None))


# ---- container snippet helpers (pure parts) ----

class Patch(unittest.TestCase):
    def rows(self):
        return [
            {"key": "coming_soon", "items": [
                {"media_type": "book", "source": "openlibrary", "media_id": "OL1M", "title": "A", "image": NONE},
                {"media_type": "book", "source": "openlibrary", "media_id": "OL2M", "title": "B", "image": "https://covers.openlibrary.org/b/id/1-L.jpg"},
            ], "reserve_items": [
                {"media_type": "book", "source": "openlibrary", "media_id": "OL1M", "title": "A", "image": None},
                {"media_type": "book", "source": "openlibrary", "media_id": "OL3M", "title": "C", "image": ""},
            ]},
            {"key": "top_picks_for_you", "items": []},
        ]

    def test_fills_every_missing_image_in_every_row_with_one_lookup_per_item(self):
        calls = []
        def resolve(mt, src, mid, title):
            calls.append(mid)
            return {"OL1M": "https://covers.openlibrary.org/b/id/9-L.jpg", "OL3M": None}[mid]
        rows = self.rows()
        stats = ap.patch_rows(rows, resolve, NONE, 50)
        self.assertEqual(sorted(calls), ["OL1M", "OL3M"])
        self.assertEqual(rows[0]["items"][0]["image"], "https://covers.openlibrary.org/b/id/9-L.jpg")
        self.assertEqual(rows[0]["reserve_items"][0]["image"], "https://covers.openlibrary.org/b/id/9-L.jpg")
        self.assertEqual(rows[0]["reserve_items"][1]["image"], "")
        self.assertEqual(rows[0]["items"][1]["image"], "https://covers.openlibrary.org/b/id/1-L.jpg")
        self.assertEqual(stats, {"missing": 2, "filled": 1, "none": 1, "deferred": 0, "hidden": 0, "hidden_entries": {}, "changed": True})

    def test_lookup_budget_defers_the_rest(self):
        stats = ap.patch_rows(self.rows(), lambda *a: None, NONE, 1)
        self.assertEqual((stats["missing"], stats["deferred"]), (2, 1))

    def test_nothing_missing_means_no_lookup_and_no_change(self):
        rows = [{"key": "k", "items": [{"media_type": "movie", "source": "tmdb", "media_id": "1", "title": "x", "image": "https://image.tmdb.org/a.jpg"}]}]
        def boom(*a):
            raise AssertionError("lookup")
        self.assertEqual(ap.patch_rows(rows, boom, NONE, 5), {"missing": 0, "filled": 0, "none": 0, "deferred": 0, "hidden": 0, "hidden_entries": {}, "changed": False})

    def test_a_resolver_error_counts_as_none_not_a_crash(self):
        def bad(*a):
            raise RuntimeError("provider down")
        stats = ap.patch_rows(self.rows(), bad, NONE, 50)
        self.assertEqual((stats["filled"], stats["none"]), (0, 2))


class OpenLibrary(unittest.TestCase):
    def test_candidates_edition_cover_then_work_cover_then_isbn(self):
        edition = {"covers": [11], "isbn_13": ["9781668206836"], "works": [{"key": "/works/OL1W"}]}
        urls = ap.ol_cover_urls(edition, lambda key: {"covers": [22, -1]})
        self.assertEqual(urls, [
            "https://covers.openlibrary.org/b/id/11-L.jpg?default=false",
            "https://covers.openlibrary.org/b/id/22-L.jpg?default=false",
            "https://covers.openlibrary.org/b/isbn/9781668206836-L.jpg?default=false",
        ])

    def test_unsafe_values_are_dropped(self):
        edition = {"covers": ["../x"], "isbn_13": ["97; drop"], "isbn_10": ["0356523950"], "works": [{"key": "/books/evil"}]}
        urls = ap.ol_cover_urls(edition, lambda key: self.fail("work fetched"))
        self.assertEqual(urls, ["https://covers.openlibrary.org/b/isbn/0356523950-L.jpg?default=false"])

    def test_only_edition_ids_are_looked_up(self):
        self.assertTrue(ap.is_edition_id("OL62709769M"))
        self.assertFalse(ap.is_edition_id("OL1W"))
        self.assertFalse(ap.is_edition_id("../x"))


class Fingerprint(unittest.TestCase):
    def test_merge_sums_counts_and_keeps_the_newest_dates(self):
        a = [2, 1, 1, "2026-12-01", "2026-11-01T10:00"]
        b = [3, 2, 0, "2026-12-09", ""]
        self.assertEqual(ap.merge_fingerprints(a, b), [5, 3, 1, "2026-12-09", "2026-11-01T10:00"])

    def test_merge_with_nothing(self):
        self.assertEqual(ap.merge_fingerprints(None, [1, 0, 0, "", ""]), [1, 0, 0, "", ""])


class Upstream(unittest.TestCase):
    def test_off_switch_follows_the_floppy_check(self):
        self.assertTrue(ap.books_handled_upstream(lambda c: c.media_type == "book"))
        self.assertFalse(ap.books_handled_upstream(lambda c: False))


# ---- coming-soon covers: Amazon, junk, spacing ----

GIF_1X1 = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 6000


class Isbn(unittest.TestCase):
    def test_isbn13_to_10_with_check_digit(self):
        self.assertEqual(ap.isbn13_to_10("9780306406157"), "0306406152")
        self.assertEqual(ap.isbn13_to_10("978-0-306-40615-7"), "0306406152")

    def test_check_digit_x(self):
        self.assertEqual(ap.isbn13_to_10("9780804429573"), "080442957X")

    def test_979_has_no_isbn10(self):
        self.assertIsNone(ap.isbn13_to_10("9798897102778"))
        self.assertIsNone(ap.isbn13_to_10("9791032300000"))

    def test_odd_input_is_none(self):
        for bad in ("", "97803064061", "97803064061579", "978030640615x", "97; drop table"):
            self.assertIsNone(ap.isbn13_to_10(bad), bad)

    def test_edition_isbn10_wins_then_converted_isbn13_then_none(self):
        self.assertEqual(ap.isbn10_of({"isbn_10": ["0356523950"], "isbn_13": ["9780306406157"]}), "0356523950")
        self.assertEqual(ap.isbn10_of({"isbn_13": ["9780306406157"]}), "0306406152")
        self.assertIsNone(ap.isbn10_of({"isbn_13": ["9798897102778"]}))
        self.assertIsNone(ap.isbn10_of({}))


class Amazon(unittest.TestCase):
    def test_url_is_the_image_path_by_isbn10(self):
        self.assertEqual(ap.amazon_cover_url("0306406152"), "https://images-na.ssl-images-amazon.com/images/P/0306406152.01.LZZZZZZZ.jpg")
        self.assertEqual(ap.amazon_cover_url("080442957X"), "https://images-na.ssl-images-amazon.com/images/P/080442957X.01.LZZZZZZZ.jpg")

    def test_url_refuses_anything_but_an_isbn10(self):
        for bad in ("../x", "03064061521", "", None, "030640615;"):
            self.assertIsNone(ap.amazon_cover_url(bad), bad)

    def test_the_one_pixel_placeholder_gif_is_none(self):
        self.assertEqual(len(GIF_1X1), 43)
        self.assertFalse(ap.valid_cover_image("image/gif", GIF_1X1))

    def test_a_real_jpeg_is_accepted(self):
        self.assertTrue(ap.valid_cover_image("image/jpeg", JPEG))
        self.assertTrue(ap.valid_cover_image("image/jpeg; charset=x", JPEG))

    def test_wrong_type_tiny_or_huge_is_refused(self):
        self.assertFalse(ap.valid_cover_image("text/html", JPEG))
        self.assertFalse(ap.valid_cover_image("image/jpeg", b"<html>not an image</html>" * 100))
        self.assertFalse(ap.valid_cover_image("image/jpeg", JPEG[:500]))
        self.assertFalse(ap.valid_cover_image("image/jpeg", JPEG + b"\x00" * ap.MAX_COVER_BYTES))


class Download(unittest.TestCase):
    def test_an_open_library_isbn_cover_that_floppys_cache_cannot_serve_is_stored_too(self):
        url = "https://covers.openlibrary.org/b/isbn/9789953072081-L.jpg?default=false"
        self.assertEqual(ap.download_cover(url, lambda u: ("image/jpeg", JPEG), lambda body: "/covers/" + "b" * 64 + ".jpg"), "/covers/" + "b" * 64 + ".jpg")

    def test_the_one_pixel_gif_is_refused_for_any_source(self):
        self.assertIsNone(ap.download_cover("https://covers.openlibrary.org/x.jpg", lambda u: ("image/gif", GIF_1X1), lambda body: self.fail("stored")))


class Order(unittest.TestCase):
    def test_candidates_are_open_library_only_amazon_needs_google_confirmation(self):
        edition = {"covers": [11], "isbn_13": ["9780306406157"], "works": [{"key": "/works/OL1W"}]}
        got = ap.cover_candidates(edition, lambda key: {"covers": [22]})
        self.assertEqual([s for s, _ in got], ["openlibrary", "openlibrary", "openlibrary"])

    def test_no_isbn_means_nothing_to_ask(self):
        self.assertEqual(ap.cover_candidates({"covers": None}, lambda key: {}), [])


class Junk(unittest.TestCase):
    def test_no_isbn_anywhere_is_junk(self):
        self.assertTrue(ap.is_junk_edition({"title": "x", "publishers": ["standsapp"], "publish_date": "2027"}))
        self.assertTrue(ap.is_junk_edition({"title": "x", "isbn_10": ["97; drop"], "isbn_13": []}))

    def test_a_january_first_placeholder_date_is_junk(self):
        for date in ("January 1, 2027", "2027-01-01", "01/01/2027", "1 January 2027"):
            self.assertTrue(ap.is_junk_edition({"title": "x", "isbn_13": ["9783540010463"], "publish_date": date}), date)

    def test_real_dates_and_year_only_are_not_junk(self):
        for date in ("2027-01-05", "April 6, 2027", "2027", "27 April 2027", None):
            self.assertFalse(ap.is_junk_edition({"title": "x", "isbn_13": ["9781668206836"], "publish_date": date}), date)

    def test_an_edition_that_could_not_be_read_is_never_junk(self):
        self.assertFalse(ap.is_junk_edition({}))
        self.assertFalse(ap.is_junk_edition(None))


class Hide(unittest.TestCase):
    def item(self, mid, image=NONE):
        return {"media_type": "book", "source": "openlibrary", "media_id": mid, "title": mid, "image": image}

    def row(self, key="coming_soon", items=(), reserve=()):
        return {"key": key, "items": list(items), "reserve_items": list(reserve)}

    def test_junk_without_cover_leaves_a_coming_soon_row_and_reserve_fills_up(self):
        row = self.row(items=[self.item("J1"), self.item("OK1", "/covers/a.jpg")], reserve=[self.item("OK2", "/covers/b.jpg"), self.item("J2"), self.item("OK3", "/covers/c.jpg")])
        stats = ap.patch_rows([row], lambda *a: None, NONE, 50, is_junk=lambda ident: ident[2].startswith("J"))
        self.assertEqual([i["media_id"] for i in row["items"]], ["OK1", "OK2"])
        self.assertEqual([i["media_id"] for i in row["reserve_items"]], ["OK3"])
        self.assertEqual((stats["hidden"], stats["changed"]), (2, True))

    def test_junk_in_a_plain_row_without_reserve_just_goes(self):
        row = self.row(items=[self.item("J1"), self.item("OK1")])
        ap.patch_rows([row], lambda *a: None, NONE, 50, is_junk=lambda ident: ident[2] == "J1")
        self.assertEqual([i["media_id"] for i in row["items"]], ["OK1"])

    def test_a_real_book_without_cover_stays(self):
        row = self.row(items=[self.item("OK1")])
        stats = ap.patch_rows([row], lambda *a: None, NONE, 50, is_junk=lambda ident: False)
        self.assertEqual(len(row["items"]), 1)
        self.assertEqual(stats["hidden"], 0)

    def test_junk_with_a_cover_found_stays_with_it(self):
        row = self.row(items=[self.item("J1")])
        ap.patch_rows([row], lambda *a: "/covers/x.jpg", NONE, 50, is_junk=lambda ident: True)
        self.assertEqual(row["items"][0]["image"], "/covers/x.jpg")

    def test_other_rows_are_never_hidden_from(self):
        row = self.row(key="trending_right_now", items=[self.item("J1")])
        stats = ap.patch_rows([row], lambda *a: None, NONE, 50, is_junk=lambda ident: True)
        self.assertEqual(len(row["items"]), 1)
        self.assertEqual(stats["hidden"], 0)

    def test_only_books_are_hidden(self):
        tv = {"media_type": "tv", "source": "tmdb", "media_id": "1", "title": "x", "image": NONE}
        row = self.row(items=[tv])
        ap.patch_rows([row], lambda *a: None, NONE, 50, is_junk=lambda ident: True)
        self.assertEqual(len(row["items"]), 1)

    def test_no_junk_check_means_nothing_is_hidden(self):
        row = self.row(items=[self.item("J1")])
        ap.patch_rows([row], lambda *a: None, NONE, 50)
        self.assertEqual(len(row["items"]), 1)


class JunkFeedback(unittest.TestCase):
    def item(self, mid, image=NONE):
        return {"media_type": "book", "source": "openlibrary", "media_id": mid, "title": f"T{mid}", "image": image}

    def test_patch_rows_names_the_hidden_entries_with_their_title(self):
        row = {"key": "coming_soon", "items": [self.item("J1"), self.item("OK1")], "reserve_items": []}
        stats = ap.patch_rows([row], lambda *a: None, NONE, 50, is_junk=lambda ident: ident[2] == "J1")
        self.assertEqual(stats["hidden_entries"], {("book", "openlibrary", "J1"): "TJ1"})

    def test_nothing_hidden_names_nothing(self):
        row = {"key": "coming_soon", "items": [self.item("OK1")], "reserve_items": []}
        stats = ap.patch_rows([row], lambda *a: None, NONE, 50, is_junk=lambda ident: False)
        self.assertEqual(stats["hidden_entries"], {})

    def test_hidden_entry_present_only_in_a_non_coming_soon_row_is_not_named(self):
        row = {"key": "trending_right_now", "items": [self.item("J1")], "reserve_items": []}
        stats = ap.patch_rows([row], lambda *a: None, NONE, 50, is_junk=lambda ident: True)
        self.assertEqual(stats["hidden_entries"], {})

    def test_released_when_a_cover_turns_up(self):
        held = {("book", "openlibrary", "J1"): "t"}
        out = ap.junk_to_release(held, lambda *a: "/covers/x.jpg", lambda ident: False)
        self.assertEqual(out, [("book", "openlibrary", "J1")])

    def test_released_when_the_edition_is_no_longer_junk(self):
        held = {("book", "openlibrary", "J1"): "t"}
        self.assertEqual(ap.junk_to_release(held, lambda *a: None, lambda ident: True), [("book", "openlibrary", "J1")])

    def test_kept_while_still_junk_without_a_cover(self):
        held = {("book", "openlibrary", "J1"): "t"}
        self.assertEqual(ap.junk_to_release(held, lambda *a: None, lambda ident: False), [])

    def test_an_edition_that_cannot_be_read_keeps_the_entry_hidden(self):
        held = {("book", "openlibrary", "J1"): "t"}
        self.assertEqual(ap.junk_to_release(held, lambda *a: None, lambda ident: None), [])

    def test_a_failing_lookup_keeps_the_entry_hidden(self):
        def boom(*a):
            raise RuntimeError("down")
        self.assertEqual(ap.junk_to_release({("book", "openlibrary", "J1"): "t"}, boom, lambda ident: True), [])

    def test_floppys_own_hide_mechanism_is_in_the_post_update_check(self):
        self.assertIn("DiscoverFeedback", ap.REQUIRED["app.models"])
        self.assertIn("Item", ap.REQUIRED["app.models"])
        self.assertIn("get_feedback_keys_by_media_type", ap.REQUIRED["app.discover.filters"])
        self.assertIn("_prepare_row_from_candidates", ap.REQUIRED["app.discover.service"])

    def test_log_line_shows_released(self):
        stats = {"types": {"book": {"missing": 0, "filled": 0, "hidden": 0, "released": 1}}}
        self.assertEqual(dr.cover_line(stats), "book:0/0 released=1")


class Spacing(unittest.TestCase):
    def test_same_host_waits_the_gap_other_host_does_not(self):
        now, slept = [100.0], []
        def sleep(s):
            slept.append(round(s, 2))
            now[0] += s
        sp = ap.Spacer(1.5, lambda: now[0], sleep)
        sp.wait("a.example")
        now[0] += 0.5
        sp.wait("a.example")
        sp.wait("b.example")
        now[0] += 5
        sp.wait("a.example")
        self.assertEqual(slept, [1.0])


class NoNewHost(unittest.TestCase):
    def test_floppys_compose_and_env_name_no_amazon_host(self):
        for name in ("docker-compose.yaml", ".env.example"):
            path = HERE.parent / name
            if path.exists():
                self.assertNotIn("amazon", path.read_text().lower(), name)

    def test_no_amazon_host_in_the_selftest_requirements_or_row_images(self):
        self.assertNotIn("amazon", json.dumps(ap.REQUIRED).lower())

    def test_selftest_requires_the_store_and_fetch_the_job_now_uses(self):
        self.assertIn("store_bytes", ap.REQUIRED["app.local_covers"])
        self.assertIn("safe_fetch", ap.REQUIRED["integrations.safe_fetch"])


class LogLine(unittest.TestCase):
    def test_cover_line_shows_hidden_and_sources(self):
        stats = {"types": {"book": {"missing": 13, "filled": 4, "hidden": 6}}, "sources": {"amazon": 3, "openlibrary": 1}}
        self.assertEqual(dr.cover_line(stats), "book:4/13 hidden=6 sources amazon=3,openlibrary=1")

    def test_cover_line_with_only_hidden(self):
        self.assertEqual(dr.cover_line({"types": {"book": {"missing": 0, "filled": 0, "hidden": 2}}}), "book:0/0 hidden=2")

    def test_cover_line_unchanged_when_nothing_new(self):
        self.assertEqual(dr.cover_line({"types": {"book": {"missing": 3, "filled": 2}}}), "book:2/3")
        self.assertEqual(dr.cover_line({"types": {}}), "none missing")


def fx(name):
    return (HERE / "fixtures" / name).read_bytes()


ABOUT = {
    "dark_phoenix": ("9781506754949", "The Uncanny X-Men: The Dark Phoenix Saga"),
    "sixth_faction": ("9780063462649", "The Sixth Faction #2"),
    "pocket_shells": ("9781802473070", "The Pocket Shells"),
    "emiya_family_7": ("9781634428460", "Today\u2019s Menu for the Emiya Family 7"),
    "unauthorized_bread": ("9781250620682", "Unauthorized Bread: A Radicalized Graphic Novel"),
}


class Titles(unittest.TestCase):
    def test_case_accents_punctuation_and_articles_do_not_matter(self):
        self.assertTrue(ap.titles_match("The Pocket Shells", "pocket shells"))
        self.assertTrue(ap.titles_match("L\u2019h\u00e9ritage de rubis", "L'heritage de Rubis"))
        self.assertTrue(ap.titles_match("Today\u2019s Menu for the Emiya Family 7", "Today's Menu for the Emiya Family, 7"))

    def test_a_subtitle_on_one_side_still_matches(self):
        self.assertTrue(ap.titles_match("Made Well", "Made Well: How Crafts and Nature Support Your Wellbeing"))
        self.assertTrue(ap.titles_match("The Sixth Faction #2", "The Sixth Faction"))

    def test_another_book_does_not_match(self):
        self.assertFalse(ap.titles_match("The Uncanny X-Men: The Dark Phoenix Saga", "The Art of the Uncanny X-Men"))
        self.assertFalse(ap.titles_match("The Sixth Faction #2", "The Last Testimony"))

    def test_another_volume_does_not_match(self):
        self.assertFalse(ap.titles_match("Kimen - Tome 3", "Kimen - Tome 4"))
        self.assertFalse(ap.titles_match("Yona of the Dawn 47", "Yona of the Dawn 7"))

    def test_a_single_shared_word_is_not_enough(self):
        self.assertFalse(ap.titles_match("Raven", "Raven Shadow and the Long Road Home"))

    def test_empty_never_matches(self):
        self.assertFalse(ap.titles_match("", "x"))
        self.assertFalse(ap.titles_match("x", None))
        self.assertFalse(ap.titles_match("The", "the"))


class Similar(unittest.TestCase):
    def test_the_same_cover_at_another_size_is_the_same(self):
        for name in ("pocket_shells", "emiya_family_7", "unauthorized_bread"):
            self.assertTrue(ap.same_cover(fx(f"amazon_{name}.jpg"), fx(f"google_{name}.jpg")), name)

    def test_amazons_wrong_image_is_not_googles_cover(self):
        self.assertFalse(ap.same_cover(fx("amazon_sixth_faction.jpg"), fx("google_sixth_faction.jpg")))

    def test_two_different_books_never_match(self):
        names = list(ABOUT)
        for a in names:
            for b in names:
                if a != b:
                    self.assertFalse(ap.same_cover(fx(f"amazon_{a}.jpg"), fx(f"google_{b}.jpg")), (a, b))

    def test_the_gap_is_wide_open(self):
        same = max(ap.distance(fx(f"amazon_{n}.jpg"), fx(f"google_{n}.jpg")) for n in ("pocket_shells", "emiya_family_7", "unauthorized_bread"))
        other = min(ap.distance(fx(f"amazon_{a}.jpg"), fx(f"google_{b}.jpg")) for a in ABOUT for b in ABOUT if a != b)
        self.assertLess(same, ap.SAME_COVER_MAX_DISTANCE)
        self.assertGreater(other, ap.SAME_COVER_MAX_DISTANCE)

    def test_dark_phoenix_image_alone_cannot_tell_google_agrees_with_amazon_so_the_title_must(self):
        self.assertTrue(ap.same_cover(fx("amazon_dark_phoenix.jpg"), fx("google_dark_phoenix.jpg")))

    def test_an_unreadable_image_is_never_the_same(self):
        self.assertFalse(ap.same_cover(b"junk", fx("google_pocket_shells.jpg")))
        self.assertFalse(ap.same_cover(fx("google_pocket_shells.jpg"), b""))


def volumes(*items):
    return {"totalItems": len(items), "items": list(items)}


def volume(vid, title, subtitle=None, cover=True):
    info = {"title": title}
    if subtitle:
        info["subtitle"] = subtitle
    if cover:
        info["imageLinks"] = {"thumbnail": f"http://books.google.com/books/content?id={vid}&printsec=frontcover&img=1&zoom=1&edge=curl&source=gbs_api"}
    return {"id": vid, "volumeInfo": info}


class GoogleVolume(unittest.TestCase):
    def test_the_matching_volume_with_a_cover_is_picked(self):
        got = ap.google_volume(volumes(volume("AAAAAAAAAAAA", "Other"), volume("BBBBBBBBBBBB", "The Pocket Shells")), ["The Pocket Shells"])
        self.assertEqual(got, {"id": "BBBBBBBBBBBB", "title": "The Pocket Shells"})

    def test_subtitle_counts_as_part_of_the_title(self):
        got = ap.google_volume(volumes(volume("AAAAAAAAAAAA", "Made Well", "How Crafts and Nature Support Your Wellbeing")), ["Made Well: How Crafts and Nature Support Your Wellbeing"])
        self.assertEqual(got["id"], "AAAAAAAAAAAA")

    def test_no_title_match_no_volume(self):
        self.assertIsNone(ap.google_volume(volumes(volume("AAAAAAAAAAAA", "The Art of the Uncanny X-Men")), ["The Uncanny X-Men: The Dark Phoenix Saga"]))

    def test_a_volume_without_a_cover_is_no_volume(self):
        self.assertIsNone(ap.google_volume(volumes(volume("AAAAAAAAAAAA", "The Pocket Shells", cover=False)), ["The Pocket Shells"]))

    def test_any_of_the_wanted_titles_may_match(self):
        self.assertIsNotNone(ap.google_volume(volumes(volume("AAAAAAAAAAAA", "Yona of the Dawn 47")), ["\u6681\u306e\u30e8\u30ca 47", "Yona of the Dawn 47"]))

    def test_odd_payloads_are_none(self):
        for bad in (None, {}, {"items": None}, {"items": ["x"]}, {"items": [{"id": "../x", "volumeInfo": {"title": "A B"}}]}, []):
            self.assertIsNone(ap.google_volume(bad, ["A B"]), bad)

    def test_urls_are_built_by_us_from_the_volume_id_only(self):
        self.assertEqual(ap.google_image_url("BBBBBBBBBBBB", 2), "https://books.google.com/books/content?id=BBBBBBBBBBBB&printsec=frontcover&img=1&zoom=2")
        self.assertIsNone(ap.google_image_url("x&y=1", 1))
        url = ap.google_query_url("9781802473070", "KEY123")
        self.assertTrue(url.startswith("https://www.googleapis.com/books/v1/volumes?q=isbn:9781802473070&"))
        self.assertIn("key=KEY123", url)
        self.assertIsNone(ap.google_query_url("97818;02473070", "K"))


class Pick(unittest.TestCase):
    """Amazon's image is used only when Google confirms the book (title) and its own cover agrees (look); Google's own image otherwise."""
    KEY = "AIzaSyTESTTESTTESTTESTTESTTESTTESTTEST1"

    def setUp(self):
        self.fetched = []

    def world(self, name, *, vol=None, amazon=True, large=None):
        isbn, title = ABOUT[name]
        edition = {"title": title, "isbn_13": [isbn]}
        gid = "GGGGGGGGGGGG"
        vol = vol if vol is not None else volume(gid, title)
        images = {ap.google_image_url(gid, 1): ("image/jpeg", fx(f"google_{name}.jpg"))}
        if amazon:
            images[ap.amazon_cover_url(ap.isbn10_of(edition))] = ("image/jpeg", fx(f"amazon_{name}.jpg"))
        if large is not None:
            images[ap.google_image_url(gid, 2)] = large

        def fetch_json(url):
            self.fetched.append(url)
            return volumes(vol) if "googleapis.com" in url else {}

        def fetch_image(url):
            self.fetched.append(url)
            return images.get(url)
        return edition, title, fetch_json, fetch_image, gid

    def pick(self, name, **kw):
        edition, title, fj, fi, gid = self.world(name, **kw)
        return ap.pick_cover(edition, [title], self.KEY, fj, fi), gid

    def test_no_key_means_no_amazon_and_no_request(self):
        edition, title, fj, fi, _ = self.world("pocket_shells")
        self.assertIsNone(ap.pick_cover(edition, [title], None, fj, fi))
        self.assertIsNone(ap.pick_cover(edition, [title], "", fj, fi))
        self.assertEqual(self.fetched, [])

    def test_confirmed_amazon_cover_is_used(self):
        got, _ = self.pick("pocket_shells")
        self.assertEqual(got[1], "amazon")
        self.assertEqual(got[0], fx("amazon_pocket_shells.jpg"))

    def test_wrong_amazon_image_is_not_used_googles_cover_is(self):
        got, _ = self.pick("sixth_faction")
        self.assertEqual(got[1], "google")
        self.assertEqual(got[0], fx("google_sixth_faction.jpg"))

    def test_a_larger_google_image_is_preferred_when_it_shows_the_same_cover(self):
        edition, title, fj, fi, gid = self.world("pocket_shells", amazon=False, large=("image/jpeg", fx("amazon_pocket_shells.jpg")))
        self.assertEqual(ap.pick_cover(edition, [title], self.KEY, fj, fi), (fx("amazon_pocket_shells.jpg"), "google"))

    def test_a_large_image_that_is_not_the_thumbnail_cover_is_ignored(self):
        placeholder = ("image/jpeg", fx("amazon_dark_phoenix.jpg"))
        got, _ = self.pick("pocket_shells", amazon=False, large=placeholder)
        self.assertEqual(got, (fx("google_pocket_shells.jpg"), "google"))

    def test_dark_phoenix_title_mismatch_blocks_amazon_even_though_the_images_agree(self):
        isbn, title = ABOUT["dark_phoenix"]
        got, _ = self.pick("dark_phoenix", vol=volume("GGGGGGGGGGGG", "The Art of the Uncanny X-Men"))
        self.assertIsNone(got)
        self.assertFalse(any("images-na.ssl-images-amazon" in u for u in self.fetched), self.fetched)

    def test_no_google_volume_no_cover(self):
        edition, title, fj, fi, _ = self.world("pocket_shells")
        self.assertIsNone(ap.pick_cover(edition, [title], self.KEY, lambda url: {}, fi))

    def test_a_volume_without_thumbnail_cannot_confirm_amazon(self):
        got, _ = self.pick("pocket_shells", vol=volume("GGGGGGGGGGGG", "The Pocket Shells", cover=False))
        self.assertIsNone(got)

    def test_an_unreadable_google_thumbnail_cannot_confirm_amazon(self):
        edition, title, fj, fi, gid = self.world("pocket_shells")
        got = ap.pick_cover(edition, [title], self.KEY, fj, lambda url: None if "books.google.com" in url else fi(url))
        self.assertIsNone(got)

    def test_edition_without_isbn10_gets_googles_cover(self):
        isbn, title = "9798897102778", "Murder in the Crocodile's Lair"
        edition = {"title": title, "isbn_13": [isbn]}
        thumb = ("image/jpeg", fx("google_pocket_shells.jpg"))
        got = ap.pick_cover(edition, [title], self.KEY, lambda url: volumes(volume("GGGGGGGGGGGG", title)), lambda url: thumb if url == ap.google_image_url("GGGGGGGGGGGG", 1) else None)
        self.assertEqual(got, (fx("google_pocket_shells.jpg"), "google"))

    def test_the_isbn13_is_asked_first_then_the_isbn10(self):
        edition, title, fj, fi, _ = self.world("pocket_shells")
        edition["isbn_10"] = [ap.isbn10_of(edition)]
        queries = []
        ap.pick_cover(edition, [title], self.KEY, lambda url: queries.append(url) or {}, fi)
        self.assertEqual([q.split("q=isbn:")[1].split("&")[0] for q in queries], [edition["isbn_13"][0], edition["isbn_10"][0]])

    def test_the_key_never_leaves_in_the_result(self):
        got, _ = self.pick("pocket_shells")
        self.assertNotIn(self.KEY.encode(), got[0])


class Audit(unittest.TestCase):
    """A stored cover that is Amazon's picture stays only when Google confirms it; everything else is left alone."""
    KEY = Pick.KEY

    def case(self, name, local, key=KEY, vol=None, edition_isbns=None):
        isbn, title = ABOUT[name]
        edition = {"title": title, "isbn_13": edition_isbns or [isbn]}
        gid = "GGGGGGGGGGGG"
        images = {ap.google_image_url(gid, 1): ("image/jpeg", fx(f"google_{name}.jpg"))}
        a = ap.amazon_cover_url(ap.isbn10_of(edition))
        if a:
            images[a] = ("image/jpeg", fx(f"amazon_{name}.jpg"))
        fj = lambda url: volumes(vol or volume(gid, title))
        return ap.audit_cover(edition, [title], local, key, fj, images.get)

    def test_a_confirmed_amazon_cover_is_kept(self):
        self.assertEqual(self.case("pocket_shells", fx("amazon_pocket_shells.jpg")), "amazon-ok")

    def test_the_wrong_amazon_cover_is_removed(self):
        self.assertEqual(self.case("sixth_faction", fx("amazon_sixth_faction.jpg")), "remove")

    def test_dark_phoenix_is_removed_by_the_title(self):
        self.assertEqual(self.case("dark_phoenix", fx("amazon_dark_phoenix.jpg"), vol=volume("GGGGGGGGGGGG", "The Art of the Uncanny X-Men")), "remove")

    def test_without_a_key_every_amazon_cover_is_removed(self):
        self.assertEqual(self.case("pocket_shells", fx("amazon_pocket_shells.jpg"), key=None), "remove")

    def test_a_cover_that_is_not_amazons_is_left_alone_with_or_without_key(self):
        self.assertEqual(self.case("pocket_shells", fx("google_emiya_family_7.jpg")), "keep")
        self.assertEqual(self.case("pocket_shells", fx("google_emiya_family_7.jpg"), key=None), "keep")

    def test_no_isbn10_cannot_be_amazon(self):
        self.assertEqual(self.case("pocket_shells", fx("amazon_pocket_shells.jpg"), edition_isbns=["9798897102778"]), "keep")

    def test_amazon_not_answering_keeps_the_cover(self):
        edition = {"title": "x y", "isbn_13": ["9781802473070"]}
        self.assertEqual(ap.audit_cover(edition, ["x y"], fx("amazon_pocket_shells.jpg"), self.KEY, lambda u: {}, lambda u: None), "keep")


class AuditInRows(unittest.TestCase):
    def rows(self):
        item = lambda mid, img: {"media_type": "book", "source": "openlibrary", "media_id": mid, "title": mid, "image": img}
        return [{"key": "coming_soon", "items": [item("OL1M", "/covers/" + "a" * 64 + ".jpg"), item("OL2M", "/covers/" + "b" * 64 + ".jpg"), item("OL3M", "https://covers.openlibrary.org/b/id/1-L.jpg")], "reserve_items": [item("OL1M", "/covers/" + "a" * 64 + ".jpg")]}]

    def test_removed_covers_are_reset_then_resolved_again_kept_ones_stay(self):
        audited, resolved = [], []
        def audit(ident, image):
            audited.append(ident[2])
            return "remove" if ident[2] == "OL1M" else "amazon-ok"
        def resolve(mt, src, mid, title):
            resolved.append(mid)
            return "/covers/" + "c" * 64 + ".jpg"
        rows = self.rows()
        stats = ap.patch_rows(rows, resolve, NONE, 50, audit=audit)
        self.assertEqual(sorted(audited), ["OL1M", "OL2M"])
        self.assertEqual(resolved, ["OL1M"])
        self.assertEqual(rows[0]["items"][0]["image"], "/covers/" + "c" * 64 + ".jpg")
        self.assertEqual(rows[0]["reserve_items"][0]["image"], "/covers/" + "c" * 64 + ".jpg")
        self.assertEqual(rows[0]["items"][1]["image"], "/covers/" + "b" * 64 + ".jpg")
        self.assertEqual(stats["audit"], {"kept": ["OL2M"], "removed": ["OL1M"]})
        self.assertTrue(stats["changed"])

    def test_a_removed_cover_with_nothing_found_is_a_placeholder_again(self):
        rows = self.rows()
        ap.patch_rows(rows, lambda *a: None, NONE, 50, audit=lambda ident, image: "remove")
        self.assertEqual(rows[0]["items"][0]["image"], NONE)
        self.assertEqual(rows[0]["items"][1]["image"], NONE)

    def test_plain_keep_is_not_reported_and_non_local_images_are_not_audited(self):
        seen = []
        stats = ap.patch_rows(self.rows(), lambda *a: None, NONE, 50, audit=lambda ident, image: seen.append(ident[2]) or "keep")
        self.assertNotIn("OL3M", seen)
        self.assertEqual(stats["audit"], {"kept": [], "removed": []})

    def test_a_deferred_audit_changes_nothing(self):
        rows = self.rows()
        stats = ap.patch_rows(rows, lambda *a: None, NONE, 50, audit=lambda ident, image: None)
        self.assertFalse(stats["changed"])
        self.assertEqual(rows[0]["items"][0]["image"], "/covers/" + "a" * 64 + ".jpg")

    def test_audit_only_touches_books(self):
        rows = [{"key": "k", "items": [{"media_type": "movie", "source": "tmdb", "media_id": "1", "title": "x", "image": "/covers/" + "a" * 64 + ".jpg"}]}]
        stats = ap.patch_rows(rows, lambda *a: None, NONE, 5, audit=lambda ident, image: self.fail("audited"))
        self.assertFalse(stats["changed"])


class Edition(unittest.TestCase):
    def test_wanted_titles_are_the_entry_title_the_edition_title_and_title_with_subtitle(self):
        got = ap.wanted_titles({"title": "Made Well", "subtitle": "How Crafts"}, "made well!")
        self.assertEqual(got, ["made well!", "Made Well", "Made Well: How Crafts"])
        self.assertEqual(ap.wanted_titles({}, None), [])


class GoogleKey(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = pathlib.Path(self.tmp.name, "google_books_api_key")
        self.log = []

    def put(self, text, mode):
        self.path.write_text(text)
        self.path.chmod(mode)

    def test_no_file_means_off_without_noise(self):
        self.assertIsNone(dr.read_google_key([str(self.path)], self.log.append))
        self.assertEqual(self.log, [])

    def test_a_0600_file_gives_the_trimmed_key(self):
        self.put("AIzaSyTESTTESTTESTTESTTESTTESTTESTTEST1\n", 0o600)
        self.assertEqual(dr.read_google_key([str(self.path)], self.log.append), "AIzaSyTESTTESTTESTTESTTESTTESTTESTTEST1")

    def test_a_file_others_can_read_is_not_used_and_the_log_never_shows_the_key(self):
        self.put("AIzaSyTESTTESTTESTTESTTESTTESTTESTTEST1", 0o644)
        self.assertIsNone(dr.read_google_key([str(self.path)], self.log.append))
        self.assertTrue(self.log and "0600" in self.log[0])
        self.assertNotIn("AIza", " ".join(self.log))

    def test_a_group_readable_file_is_refused_too(self):
        self.put("AIzaSyTESTTESTTESTTESTTESTTESTTESTTEST1", 0o640)
        self.assertIsNone(dr.read_google_key([str(self.path)], self.log.append))

    def test_an_odd_value_is_refused_and_not_logged(self):
        self.put("not a key; rm -rf /\n", 0o600)
        self.assertIsNone(dr.read_google_key([str(self.path)], self.log.append))
        self.assertTrue(self.log)
        self.assertNotIn("rm -rf", " ".join(self.log))

    def test_an_empty_file_is_off(self):
        self.put("\n", 0o600)
        self.assertIsNone(dr.read_google_key([str(self.path)], self.log.append))

    def test_an_empty_world_readable_file_is_the_unit_mount_point_and_is_ignored_silently(self):
        mount_point = pathlib.Path(self.tmp.name, "mount")
        mount_point.write_text("")
        mount_point.chmod(0o644)
        self.put("AIzaSyTESTTESTTESTTESTTESTTESTTESTTEST1", 0o600)
        self.assertEqual(dr.read_google_key([str(mount_point), str(self.path)], self.log.append), "AIzaSyTESTTESTTESTTESTTESTTESTTESTTEST1")
        self.assertEqual(self.log, [])
        self.assertIsNone(dr.read_google_key([str(mount_point)], self.log.append))
        self.assertEqual(self.log, [])

    def test_first_existing_path_wins(self):
        self.put("AIzaSyTESTTESTTESTTESTTESTTESTTESTTEST1", 0o600)
        self.assertEqual(dr.read_google_key(["/nonexistent/x", str(self.path)], self.log.append), "AIzaSyTESTTESTTESTTESTTESTTESTTESTTEST1")

    def test_key_state_line(self):
        self.assertEqual(dr.key_state(None), "google=off")
        self.assertEqual(dr.key_state("k"), "google=on")


class RunWithKey(RunBase):
    KEY = "AIzaSyTESTTESTTESTTESTTESTTESTTESTTEST1"

    def test_key_goes_to_every_cover_request_and_the_summary_says_on_never_the_key(self):
        self.write_state({"2": {"book": fp()}})
        det = detect(**{"2": ("jane", {"book": fp(2)})})
        out = []
        dr.run(self.runner(det=det, covers={"types": {"book": {"missing": 1, "filled": 1}}}), self.state_dir, out.append, key=self.KEY)
        reqs = [c[1] for c in self.calls if c[0] == "snippet" and c[1]["op"] == "covers"]
        self.assertEqual(len(reqs), 2)
        self.assertTrue(all(r["google_key"] == self.KEY for r in reqs))
        self.assertEqual(out[0], "discover-refresh: users=1 changed=1 baseline=0 google=on")
        self.assertNotIn("AIza", "\n".join(out))

    def test_without_a_key_none_is_sent(self):
        self.write_state({"2": {"book": fp()}})
        dr.run(self.runner(det=detect(**{"2": ("jane", {"book": fp()})})), self.state_dir, lambda _l: None)
        reqs = [c[1] for c in self.calls if c[0] == "snippet" and c[1]["op"] == "covers"]
        self.assertTrue(all(r.get("google_key") is None for r in reqs))

    def test_the_audit_is_logged_with_titles(self):
        self.write_state({"2": {"book": fp()}})
        out = []
        covers = {"types": {"book": {"missing": 0, "filled": 0}}, "audit": {"kept": ["Pocket"], "removed": ["Dark Phoenix", "Sixth"]}}
        dr.run(self.runner(det=detect(**{"2": ("jane", {"book": fp()})}), covers=covers), self.state_dir, out.append)
        self.assertIn("amazon-audit user=jane kept=1 removed=2 | kept: Pocket | removed: Dark Phoenix; Sixth", out)

    def test_no_audit_no_line(self):
        self.write_state({"2": {"book": fp()}})
        out = []
        dr.run(self.runner(det=detect(**{"2": ("jane", {"book": fp()})}), covers={"types": {}, "audit": {"kept": [], "removed": []}}), self.state_dir, out.append)
        self.assertFalse(any("amazon-audit" in l for l in out))


if __name__ == "__main__":
    unittest.main()
