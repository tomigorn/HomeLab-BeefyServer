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


class Run(unittest.TestCase):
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
        self.assertEqual(out[0], "discover-refresh: users=2 changed=1 baseline=1")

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
        self.assertEqual(stats, {"missing": 2, "filled": 1, "none": 1, "deferred": 0, "hidden": 0, "changed": True})

    def test_lookup_budget_defers_the_rest(self):
        stats = ap.patch_rows(self.rows(), lambda *a: None, NONE, 1)
        self.assertEqual((stats["missing"], stats["deferred"]), (2, 1))

    def test_nothing_missing_means_no_lookup_and_no_change(self):
        rows = [{"key": "k", "items": [{"media_type": "movie", "source": "tmdb", "media_id": "1", "title": "x", "image": "https://image.tmdb.org/a.jpg"}]}]
        def boom(*a):
            raise AssertionError("lookup")
        self.assertEqual(ap.patch_rows(rows, boom, NONE, 5), {"missing": 0, "filled": 0, "none": 0, "deferred": 0, "hidden": 0, "changed": False})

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

    def test_the_cover_is_stored_in_floppys_own_store_not_linked(self):
        stored = []
        def store(body):
            stored.append(body)
            return "/covers/" + "a" * 64 + ".jpg"
        url = ap.amazon_cover("0306406152", lambda u: ("image/jpeg", JPEG), store)
        self.assertTrue(url.startswith("/covers/"))
        self.assertNotIn("amazon", url)
        self.assertEqual(stored, [JPEG])

    def test_a_placeholder_or_failed_fetch_stores_nothing(self):
        def boom(body):
            raise AssertionError("stored")
        self.assertIsNone(ap.amazon_cover("0306406152", lambda u: ("image/gif", GIF_1X1), boom))
        self.assertIsNone(ap.amazon_cover("0306406152", lambda u: None, boom))
        self.assertIsNone(ap.amazon_cover("bad", lambda u: self.fail("fetched"), boom))

    def test_a_store_error_is_none_not_a_crash(self):
        def bad(body):
            raise ValueError("not an image")
        self.assertIsNone(ap.amazon_cover("0306406152", lambda u: ("image/jpeg", JPEG), bad))


class Download(unittest.TestCase):
    def test_an_open_library_isbn_cover_that_floppys_cache_cannot_serve_is_stored_too(self):
        url = "https://covers.openlibrary.org/b/isbn/9789953072081-L.jpg?default=false"
        self.assertEqual(ap.download_cover(url, lambda u: ("image/jpeg", JPEG), lambda body: "/covers/" + "b" * 64 + ".jpg"), "/covers/" + "b" * 64 + ".jpg")

    def test_the_one_pixel_gif_is_refused_for_any_source(self):
        self.assertIsNone(ap.download_cover("https://covers.openlibrary.org/x.jpg", lambda u: ("image/gif", GIF_1X1), lambda body: self.fail("stored")))


class Order(unittest.TestCase):
    def test_open_library_first_amazon_last(self):
        edition = {"covers": [11], "isbn_13": ["9780306406157"], "works": [{"key": "/works/OL1W"}]}
        got = ap.cover_candidates(edition, lambda key: {"covers": [22]})
        self.assertEqual([s for s, _ in got], ["openlibrary", "openlibrary", "openlibrary", "amazon"])
        self.assertEqual(got[-1][1], "0306406152")

    def test_979_edition_has_no_amazon_step(self):
        got = ap.cover_candidates({"isbn_13": ["9798897102778"]}, lambda key: {})
        self.assertEqual([s for s, _ in got], ["openlibrary"])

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


if __name__ == "__main__":
    unittest.main()
