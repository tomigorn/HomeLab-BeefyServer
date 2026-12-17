#!/usr/bin/env python3
"""scripts/chapters.py: break selection (Intro Skipper segments + black frames), skip rules, blackdetect parsing, the chapter XML.
Usage: python3 tests/test_chapters.py"""
import datetime
import importlib.util
import os
import pathlib
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("ch", ROOT / "scripts" / "chapters.py")
ch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ch)


def seg(kind, start, end):
    return {"type": kind, "start": start, "end": end}


class Breaks(unittest.TestCase):
    def test_segments_and_black_frames(self):
        segs = [seg("Recap", 0, 45), seg("Intro", 45, 100), seg("Outro", 1250, 1320)]
        blacks = [(400, 401), (700, 701.5), (1000, 1001)]
        self.assertEqual(ch.select_breaks(1320, segs, blacks), [0, 45, 100, 400.5, 700.75, 1000.5, 1250])

    def test_black_too_close_to_a_chapter_is_dropped(self):
        segs = [seg("Intro", 0, 60), seg("Outro", 1200, 1300)]
        blacks = [(200, 201), (500, 501), (600, 601), (1100, 1101)]
        # 200.5 is 140 s after the intro end, 600.5 100 s after 500.5, 1100.5 99.5 s before the credits
        self.assertEqual(ch.select_breaks(1300, segs, blacks), [0, 60, 500.5, 1200])

    def test_longer_black_wins_among_close_ones(self):
        self.assertEqual(ch.select_breaks(1800, [], [(500, 500.5), (560, 563), (900, 900.4)]), [0, 561.5, 900.2])

    def test_no_segments_black_frames_only(self):
        self.assertEqual(ch.select_breaks(1500, [], [(300, 301), (900, 901)]), [0, 300.5, 900.5])

    def test_no_black_frames_segments_only(self):
        self.assertEqual(ch.select_breaks(1400, [seg("Intro", 30, 90), seg("Outro", 1330, 1400)], []), [0, 30, 90, 1330])

    def test_nothing_found_gives_no_chapters(self):
        self.assertEqual(ch.select_breaks(1400, [], []), [])

    def test_very_short_file(self):
        self.assertEqual(ch.select_breaks(200, [], [(100, 101)]), [])

    def test_black_near_the_end_is_dropped(self):
        self.assertEqual(ch.select_breaks(1500, [], [(400, 401), (1450, 1452)]), [0, 400.5])

    def test_points_within_seconds_merge_and_end_points_drop(self):
        segs = [seg("Recap", 0, 40), seg("Intro", 42, 100), seg("Outro", 1498, 1500)]
        self.assertEqual(ch.select_breaks(1500, segs, []), [0, 40, 100])

    def test_preview_segment_starts_a_chapter(self):
        segs = [seg("Intro", 0, 60), seg("Outro", 1200, 1260), seg("Preview", 1260, 1320)]
        self.assertEqual(ch.select_breaks(1320, segs, []), [0, 60, 1200, 1260])


def cut(t, score=20.0):
    return (t, score)


class GapFill(unittest.TestCase):
    OUTRO = [seg("Outro", 1400, 1500)]

    def test_long_gap_gets_the_strongest_cut_with_silence(self):
        # gap 0..1400, window 350..1050; 760 is stronger but has no silence
        cuts = [cut(700, 30), cut(760, 50), cut(800, 40)]
        silences = [(699.5, 700.6), (799.0, 801.0)]
        self.assertEqual(ch.select_breaks(1500, self.OUTRO, [], cuts, silences), [0, 800, 1400])

    def test_without_silence_the_strongest_cut_wins(self):
        self.assertEqual(ch.select_breaks(1500, self.OUTRO, [], [cut(650, 15), cut(820, 45)], []), [0, 820, 1400])

    def test_cut_too_close_to_a_chapter_is_ignored(self):
        self.assertEqual(ch.select_breaks(1500, self.OUTRO, [], [cut(200, 90), cut(900, 12)], []), [0, 900, 1400])

    def test_repeated_until_no_gap_over_ten_minutes(self):
        starts = ch.select_breaks(3600, [], [], [cut(t) for t in range(30, 3600, 30)], [])
        gaps = [b - a for a, b in zip(starts, starts[1:] + [3600])]
        self.assertLessEqual(max(gaps), 600)
        self.assertGreaterEqual(min(gaps), 240)

    def test_equal_cuts_pick_the_one_nearest_the_middle(self):
        self.assertEqual(ch.select_breaks(1300, [seg("Outro", 1150, 1300)], [], [cut(300), cut(570), cut(850)], []), [0, 570, 1150])

    def test_no_cut_in_the_window_keeps_the_gap(self):
        self.assertEqual(ch.select_breaks(1500, self.OUTRO, [], [cut(100, 80)], []), [0, 1400])

    def test_gap_of_ten_minutes_is_kept(self):
        self.assertEqual(ch.select_breaks(1300, [seg("Outro", 600, 1300)], [], [cut(300, 80)], []), [0, 600])

    def test_tail_after_the_last_chapter_is_filled(self):
        self.assertEqual(ch.select_breaks(1500, [seg("Intro", 0, 60)], [], [cut(780, 30)], []), [0, 60, 780])


class DenseRuns(unittest.TestCase):
    CREDITS = [(t, t + 0.5) for t in range(4600, 5000, 6)]
    BLACKS = [(1000, 1001), (2000, 2001), (3000, 3001), (4100, 4101), *CREDITS]

    def test_credits_run_gives_no_chapters(self):
        self.assertEqual(ch.select_breaks(5010, [], self.BLACKS), [0, 1000.5, 2000.5, 3000.5, 4100.5])

    def test_content_ends_where_the_credits_start(self):
        # without the credits as the end, the tail 4100.5..5010 would take the cut at 4555
        self.assertEqual(ch.select_breaks(5010, [], self.BLACKS, [cut(4555, 90)], []), [0, 1000.5, 2000.5, 3000.5, 4100.5])

    def test_cut_inside_a_dense_run_is_ignored(self):
        run = [(t, t + 0.5) for t in range(600, 680, 8)]
        self.assertEqual(ch.select_breaks(1500, GapFill.OUTRO, run, [cut(640, 90), cut(800, 15)], []), [0, 800, 1400])

    def test_short_cluster_still_counts(self):
        self.assertEqual(ch.select_breaks(1500, [], [(900, 900.5), (905, 905.5), (912, 914)]), [0, 913])

    def test_dense_run(self):
        self.assertEqual(ch.dense_runs([(m, m) for m in (10, 20, 30, 40, 50, 60, 200, 210)]), [(10, 60)])

    def test_credit_cards_up_to_20_s_apart_stay_one_run(self):
        # The Dictator: credit cards 5-6 s apart with steps of 15.9 s and 15.2 s inside the run
        mids = [4611.0, 4616.3, 4632.2, 4647.4, 4651.6, 4657.2, 4662.4, 4667.7]
        self.assertEqual(ch.dense_runs([(m, m) for m in mids]), [(4611.0, 4667.7)])

    def test_steps_over_20_s_split_runs(self):
        mids = [100, 105, 110, 115, 120, 125, 146, 150]
        self.assertEqual(ch.dense_runs([(m, m) for m in mids]), [(100, 125)])

    def test_five_close_blacks_are_no_run(self):
        self.assertEqual(ch.dense_runs([(m, m) for m in (10, 20, 30, 40, 50)]), [])


class Detect(unittest.TestCase):
    def test_parse_scdet(self):
        err = ("[Parsed_scdet_5 @ 0x7b47] lavfi.scd.score: 60.105, lavfi.scd.time: 0.04\n"
               "[Parsed_blackdetect_3 @ 0x1] black_start:1 black_end:2 black_duration:1\n"
               "[Parsed_scdet_5 @ 0x7b47] lavfi.scd.score: 40.407, lavfi.scd.time: 1321.32\n")
        self.assertEqual(ch.parse_scdet(err), [(0.04, 60.105), (1321.32, 40.407)])

    def test_parse_silence(self):
        err = ("[Parsed_silencedetect_0 @ 0x7f] silence_start: 3.081792\n"
               "[Parsed_silencedetect_0 @ 0x7f] silence_end: 5.183813 | silence_duration: 2.102021\n"
               "[Parsed_silencedetect_0 @ 0x7f] silence_start: -0.01\n"
               "[Parsed_silencedetect_0 @ 0x7f] silence_end: 0.5 | silence_duration: 0.51\n"
               "[Parsed_silencedetect_0 @ 0x7f] silence_start: 1400.5\n")
        self.assertEqual(ch.parse_silence(err), [(3.081792, 5.183813), (-0.01, 0.5)])

    def test_one_pass_runs_all_three_detectors(self):
        for qsv in (True, False):
            args = " ".join(ch.ffmpeg_args("a.mkv", qsv))
            for part in ("blackdetect", "scdet", "silencedetect", "0:a:0?"):
                self.assertIn(part, args)


class Skip(unittest.TestCase):
    def test_existing_chapters_skipped(self):
        self.assertEqual(ch.decide("/m/a.mkv", chapters=2, tmdb=None, nlink=1)["action"], "skip")

    def test_one_chapter_is_no_chapters(self):
        self.assertEqual(ch.decide("/m/a.mkv", chapters=1, tmdb=None, nlink=1)["action"], "do")

    def test_nosferatu_never(self):
        d = ch.decide("/m/Nosferatu (1922)/n.mkv", chapters=0, tmdb="653", nlink=1)
        self.assertEqual((d["action"], d["reason"]), ("skip", "test film Nosferatu"))

    def test_nosferatu_by_path_without_tmdb(self):
        d = ch.decide("/m/movies/Nosferatu (1922) [tmdbid-653]/Nosferatu (1922) [tmdbid-653].mkv", chapters=0, tmdb=None, nlink=1)
        self.assertEqual((d["action"], d["reason"]), ("skip", "test film Nosferatu"))

    def test_not_mkv(self):
        self.assertEqual(ch.decide("/m/a.mp4", chapters=0, tmdb=None, nlink=1)["action"], "skip")

    def test_still_seeding(self):
        self.assertEqual(ch.decide("/m/a.mkv", chapters=0, tmdb=None, nlink=2)["action"], "skip")


class Blackdetect(unittest.TestCase):
    def test_parse(self):
        err = ("frame= 100 fps=0.0\n[blackdetect @ 0x5566] black_start:400.4 black_end:401.2 black_duration:0.8\n"
               "[Parsed_blackdetect_1 @ 0x1] black_start:0 black_end:1.5 black_duration:1.5\nother line\n")
        self.assertEqual(ch.parse_blackdetect(err), [(400.4, 401.2), (0.0, 1.5)])


class Xml(unittest.TestCase):
    def test_chapter_xml(self):
        root = ET.fromstring(ch.chapter_xml([0, 61.5, 3723.25]))
        atoms = root.findall("./EditionEntry/ChapterAtom")
        self.assertEqual([a.findtext("ChapterTimeStart") for a in atoms], ["00:00:00.000000000", "00:01:01.500000000", "01:02:03.250000000"])
        self.assertEqual([a.findtext("ChapterDisplay/ChapterString") for a in atoms], ["Chapter 1", "Chapter 2", "Chapter 3"])
        self.assertTrue(all(a.findtext("ChapterUID") for a in atoms))

    def test_segments_from_jellyfin(self):
        api = {"Items": [{"Type": "Intro", "StartTicks": 450000000, "EndTicks": 1000000000}, {"Type": "Outro", "StartTicks": 12500000000, "EndTicks": 13200000000}]}
        self.assertEqual(ch.parse_segments(api), [seg("Intro", 45.0, 100.0), seg("Outro", 1250.0, 1320.0)])


def jf_item(path, chapters=0, tmdb=None, minutes=30, width=1920, ident="i1"):
    return {"Id": ident, "Path": path, "Chapters": [{}] * chapters, "ProviderIds": {"Tmdb": tmdb} if tmdb else {},
            "RunTimeTicks": minutes * 60 * 10**7, "MediaStreams": [{"Type": "Audio"}, {"Type": "Video", "Width": width}]}


class Library(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        self.ssd = [root / "ssd-hot2", root / "ssd-hot"]
        (self.ssd[1] / "media/tv/A/Season 01").mkdir(parents=True)
        (self.ssd[1] / "media/tv/A/Season 01/A - S01E01.mkv").write_text("")
        self.old = ch.DATA_HOST, ch.SSD_BRANCHES
        ch.DATA_HOST, ch.SSD_BRANCHES = "/srv/video", [str(p) for p in self.ssd]

    def tearDown(self):
        ch.DATA_HOST, ch.SSD_BRANCHES = self.old
        self.tmp.cleanup()

    def test_candidates_only_mkv_with_at_most_one_chapter(self):
        items = [jf_item("/media/tv/A/Season 01/A - S01E01.mkv", 0), jf_item("/media/tv/A/Season 01/A - S01E02.mkv", 1),
                 jf_item("/media/tv/A/Season 01/A - S01E03.mkv", 2), jf_item("/media/movies/B/B.mp4", 0), jf_item("/config/trending/C.strm", 0)]
        self.assertEqual([c["path"] for c in ch.library_candidates(items)],
                         ["/srv/video/media/tv/A/Season 01/A - S01E01.mkv", "/srv/video/media/tv/A/Season 01/A - S01E02.mkv"])

    def test_candidates_never_nosferatu(self):
        items = [jf_item("/media/movies/Nosferatu (1922) [tmdbid-653]/N.mkv"), jf_item("/media/movies/N/N.mkv", tmdb="653")]
        self.assertEqual(ch.library_candidates(items), [])

    def test_tier_looks_only_at_the_ssd_branches(self):
        self.assertEqual(ch.tier("/srv/video/media/tv/A/Season 01/A - S01E01.mkv"), "SSD")
        self.assertEqual(ch.tier("/srv/video/media/tv/A/Season 01/A - S01E02.mkv"), "HDD")

    def test_ssd_titles_first(self):
        items = [jf_item("/media/tv/A/Season 01/A - S01E02.mkv", ident="hdd"), jf_item("/media/tv/A/Season 01/A - S01E01.mkv", ident="ssd")]
        files = ch.ordered(ch.library_candidates(items))
        self.assertEqual([(f["tier"], f["id"]) for f in files], [("SSD", "ssd"), ("HDD", "hdd")])

    def test_estimate_from_runtime_and_width(self):
        # measured with QSV: Curb 27 min 1080p 94 s, Leviticus 88 min 2160p 813 s
        self.assertAlmostEqual(ch.estimate_seconds(27 * 60, 1920), 96, delta=5)
        self.assertAlmostEqual(ch.estimate_seconds(88 * 60, 3840), 851, delta=5)


def lib_file(path, tier="SSD", est=60):
    return {"path": path, "tier": tier, "est": est, "id": path}


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


class LibraryRun(unittest.TestCase):
    def run_lib(self, files, deadline=3600, hdd_up=lambda: True, spend=None, busy=lambda: None):
        clock, done, hdd_checks = Clock(), [], []

        def handle(f):
            done.append(f["path"])
            clock.t += f["est"] if spend is None else spend
            return {"path": f["path"], "starts": [0, 100]}

        def hdd():
            hdd_checks.append(clock.t)
            return hdd_up()

        def sleep(sec):
            clock.t += sec
        results, stop = ch.run_library(files, handle, clock, deadline, busy, hdd, sleep)
        return done, stop, hdd_checks, results

    def test_no_file_cap_only_the_time_window(self):
        done, stop, _, _ = self.run_lib([lib_file(f"/f{i}", est=10) for i in range(100)])
        self.assertEqual((len(done), stop), (100, "list done"))

    def test_no_file_starts_that_would_end_after_the_stop_time(self):
        files = [lib_file("/a", est=1000), lib_file("/b", est=1000), lib_file("/c", est=1000), lib_file("/d", est=1000)]
        done, stop, _, _ = self.run_lib(files, deadline=3500)
        # /d would start at 3000 and end at 4000
        self.assertEqual(done, ["/a", "/b", "/c"])
        self.assertEqual(stop, "stop time: next file would end after it")

    def test_slow_file_moves_the_stop_earlier(self):
        done, _, _, _ = self.run_lib([lib_file("/a", est=100), lib_file("/b", est=100)], deadline=1000, spend=950)
        self.assertEqual(done, ["/a"])

    def test_waits_while_busy_then_goes_on(self):
        state = iter(["upscale running", "upscale running", None, None])
        done, _, _, _ = self.run_lib([lib_file("/a", est=100), lib_file("/b", est=100)], busy=lambda: next(state))
        self.assertEqual(done, ["/a", "/b"])

    def test_busy_until_the_stop_time_starts_nothing(self):
        done, stop, _, _ = self.run_lib([lib_file("/a", est=100)], deadline=1000, busy=lambda: "upscale running")
        self.assertEqual((done, stop), ([], "stop time: next file would end after it"))

    def test_hdd_titles_only_while_the_hdd_spins(self):
        files = [lib_file("/s1"), lib_file("/h1", "HDD"), lib_file("/h2", "HDD")]
        done, stop, checks, _ = self.run_lib(files, hdd_up=lambda: False)
        self.assertEqual(done, ["/s1"])
        self.assertEqual(stop, "HDD spun down, its titles wait")
        self.assertEqual(len(checks), 1)

    def test_ssd_only_list_never_asks_the_hdd(self):
        _, _, checks, _ = self.run_lib([lib_file("/s1"), lib_file("/s2")])
        self.assertEqual(checks, [])

    def test_hdd_checked_before_every_hdd_title(self):
        state = iter([True, False])
        done, _, checks, _ = self.run_lib([lib_file("/h1", "HDD"), lib_file("/h2", "HDD")], hdd_up=lambda: next(state))
        self.assertEqual((done, len(checks)), (["/h1"], 2))

    def test_one_log_line_per_file(self):
        self.assertEqual(ch.log_line({"path": "/srv/video/media/tv/A/a.mkv", "starts": [0, 353.2, 719.9], "timing": {"wall": 94.1}}),
                         "done /srv/video/media/tv/A/a.mkv: 3 chapters 0:00 5:53 11:59 (94 s)")
        self.assertEqual(ch.log_line({"path": "/x.mkv", "skip": "playing right now, later"}), "skip /x.mkv: playing right now, later")
        self.assertEqual(ch.log_line({"path": "/x.mkv", "error": "mkvpropedit failed"}), "error /x.mkv: mkvpropedit failed")


class Deferral(unittest.TestCase):
    def test_lock_busy_is_a_deferral_other_errors_fail(self):
        self.assertEqual(ch.failure("/a.mkv", ch.LockBusy("media lock busy, later")), {"path": "/a.mkv", "deferred": "media lock busy, later"})
        self.assertEqual(ch.failure("/a.mkv", ch.ToolError("mkvpropedit failed")), {"path": "/a.mkv", "error": "mkvpropedit failed"})

    def test_deferral_is_logged_as_deferred(self):
        self.assertEqual(ch.log_line({"path": "/x.mkv", "deferred": "media lock busy, later"}), "deferred /x.mkv: media lock busy, later")

    def test_run_with_only_deferrals_exits_zero_and_counts_them(self):
        results = [{"path": "/a", "starts": [0, 9]}, {"path": "/b", "deferred": "media lock busy, later"}, {"path": "/c", "skip": "playing right now, later"}]
        line, rc = ch.run_summary(results, "list done", 0)
        self.assertEqual(rc, 0)
        self.assertEqual(line, "stopped: list done; 1 written, 1 skipped, 1 deferred, 0 failed, 0 left")

    def test_a_real_failure_still_fails_the_run(self):
        results = [{"path": "/b", "deferred": "media lock busy, later"}, {"path": "/c", "error": "mkvpropedit failed"}]
        line, rc = ch.run_summary(results, "list done", 2)
        self.assertEqual(rc, 1)
        self.assertEqual(line, "stopped: list done; 0 written, 0 skipped, 1 deferred, 1 failed, 2 left")


FRI = datetime.date(2026, 12, 4)
SUN = datetime.date(2026, 12, 6)


def at(day, hhmm):
    h, m = map(int, hhmm.split(":"))
    return datetime.datetime.combine(day, datetime.time(h, m), tzinfo=ch.TZ)


SPRING = datetime.date(2027, 3, 28)   # 02:00 -> 03:00
AUTUMN = datetime.date(2027, 10, 31)  # 03:00 -> 02:00


class Dst(unittest.TestCase):
    def night(self, day):
        now = at(day, "01:55")
        clock = Clock(now.timestamp())
        deadline = ch.window_deadline(now)

        def handle(f):
            clock.t += f["est"]
            return {"path": f["path"], "starts": [0, 1]}
        results, _ = ch.run_library([lib_file(f"/f{i}", est=1800) for i in range(10)], handle, clock, deadline, lambda: None, lambda: True, lambda s: None)
        return now, deadline, clock.t, len(results)

    def test_spring_night_is_one_real_hour(self):
        now, deadline, end, n = self.night(SPRING)
        self.assertEqual(deadline - now.timestamp(), 3600)
        self.assertEqual(n, 2)
        self.assertLessEqual(datetime.datetime.fromtimestamp(end, ch.TZ).strftime("%H:%M"), "03:55")

    def test_autumn_night_is_three_real_hours(self):
        now, deadline, end, n = self.night(AUTUMN)
        self.assertEqual(deadline - now.timestamp(), 3 * 3600)
        self.assertEqual(n, 6)
        self.assertEqual(datetime.datetime.fromtimestamp(end, ch.TZ).strftime("%H:%M"), "03:55")

    def test_naive_time_is_taken_as_zurich(self):
        self.assertEqual(ch.window_deadline(datetime.datetime(2027, 3, 28, 1, 55)) - at(SPRING, "01:55").timestamp(), 3600)

    def test_outside_the_windows_no_deadline(self):
        self.assertIsNone(ch.window_deadline(at(AUTUMN, "04:00")))


class JellyfinReady(unittest.TestCase):
    def wait(self, answers, deadline=10**6):
        clock, calls = Clock(), []

        def ping():
            calls.append(clock.t)
            a = next(answers)
            if a is not True:
                raise a

        def sleep(sec):
            clock.t += sec
        return ch.wait_for_jellyfin(ping, clock, sleep, deadline), calls

    def test_answers_at_once(self):
        ok, calls = self.wait(iter([True]))
        self.assertEqual((ok, len(calls)), (True, 1))

    def test_waits_after_the_wake_until_it_answers(self):
        ok, calls = self.wait(iter([ch.ToolError("refused"), OSError("reset"), True]))
        self.assertEqual((ok, len(calls)), (True, 3))

    def test_gives_up_after_five_minutes(self):
        ok, calls = self.wait(iter([ch.ToolError("refused")] * 1000))
        self.assertFalse(ok)
        self.assertLessEqual(calls[-1], 300)

    def test_never_past_the_deadline(self):
        ok, calls = self.wait(iter([ch.ToolError("refused")] * 1000), deadline=60)
        self.assertFalse(ok)
        self.assertLessEqual(calls[-1], 60)


class Windows(unittest.TestCase):
    def test_night_part_before_the_maintenance_window(self):
        self.assertEqual(ch.window_end(at(FRI, "01:55")), at(FRI, "03:55"))
        self.assertEqual(ch.window_end(at(FRI, "03:10")), at(FRI, "03:55"))

    def test_after_the_maintenance_window_until_0550(self):
        self.assertEqual(ch.window_end(at(FRI, "04:47")), at(FRI, "05:50"))

    def test_sunday_goes_on_until_2200(self):
        self.assertEqual(ch.window_end(at(SUN, "04:47")), at(SUN, "22:00"))
        self.assertEqual(ch.window_end(at(SUN, "13:00")), at(SUN, "22:00"))
        self.assertEqual(ch.window_end(at(SUN, "01:55")), at(SUN, "03:55"))

    def test_outside_the_windows_nothing_runs(self):
        for t in (at(FRI, "04:00"), at(FRI, "04:46"), at(FRI, "05:50"), at(FRI, "12:00"), at(FRI, "23:00"), at(SUN, "22:00"), at(FRI, "01:54")):
            self.assertIsNone(ch.window_end(t), t)

    def test_busy_upscale_any_day(self):
        self.assertEqual(ch.busy_reason(at(FRI, "02:00"), upscale=True, watching=False), "upscale running")
        self.assertIsNone(ch.busy_reason(at(FRI, "02:00"), upscale=False, watching=True))

    def test_busy_sunday_while_someone_watches(self):
        self.assertEqual(ch.busy_reason(at(SUN, "14:00"), upscale=False, watching=True), "Sunday: someone is watching")
        self.assertIsNone(ch.busy_reason(at(SUN, "14:00"), upscale=False, watching=False))

    def test_units_lowest_priority_and_both_start_times(self):
        unit = (ROOT / "systemd" / "chapters.service").read_text().splitlines()
        timer = (ROOT / "systemd" / "chapters.timer").read_text().splitlines()
        for line in ("Nice=19", "IOSchedulingClass=idle"):
            self.assertIn(line, unit)
        for line in ("OnCalendar=*-*-* 01:55:00 Europe/Zurich", "OnCalendar=*-*-* 04:47:00 Europe/Zurich", "Persistent=false"):
            self.assertIn(line, timer)

    def test_detection_container_has_the_lowest_cpu_weight(self):
        cmd = ch.docker_cmd("/srv/video/media/a/a.mkv", True, "img")
        self.assertIn("--cpu-shares", cmd)
        self.assertEqual(cmd[cmd.index("--cpu-shares") + 1], "2")


class DetectionContainer(unittest.TestCase):
    """host.mem-limits fails on any running container without a memory limit: named, memory, swap and cpus."""

    def cmd(self, qsv=True):
        return ch.docker_cmd("/srv/video/media/a/a.mkv", qsv, "img")

    def opt(self, cmd, name):
        return cmd[cmd.index(name) + 1]

    def test_named_limited_and_removed(self):
        cmd = self.cmd()
        self.assertTrue(self.opt(cmd, "--name").startswith(f"chapters-{os.getpid()}-"))
        self.assertEqual(self.opt(cmd, "--memory"), "1536m")
        self.assertEqual(self.opt(cmd, "--memory-swap"), "3g")
        self.assertEqual(self.opt(cmd, "--cpus"), "4")
        self.assertEqual(self.opt(cmd, "--network"), "none")
        self.assertIn("--rm", cmd)

    def test_names_differ_between_calls(self):
        self.assertNotEqual(self.opt(self.cmd(), "--name"), self.opt(self.cmd(False), "--name"))


class InUse(unittest.TestCase):
    def test_just_imported_waits(self):
        d = ch.decide("/m/a.mkv", chapters=0, tmdb=None, nlink=1, age=600)
        self.assertEqual((d["action"], d["reason"]), ("skip", "imported under an hour ago, later"))

    def test_older_file_is_done(self):
        self.assertEqual(ch.decide("/m/a.mkv", chapters=0, tmdb=None, nlink=1, age=7200)["action"], "do")

    def test_import_chain_does_the_fresh_file(self):
        st = os.stat_result((0o100644, 1, 0, 1, 0, 0, 10, 0, 1000, 1000))
        self.assertEqual(ch.import_age(st, False, 1600), 600)
        self.assertIsNone(ch.import_age(st, True, 1600))
        self.assertEqual(ch.decide("/m/a.mkv", chapters=0, tmdb=None, nlink=1, age=ch.import_age(st, True, 1600))["action"], "do")

    def test_hdd_state_from_smartctl(self):
        self.assertFalse(ch.hdd_spinning_from("Device is in STANDBY mode, exit(2)\n"))
        self.assertFalse(ch.hdd_spinning_from("Device is in SLEEP mode, exit(2)\n"))
        self.assertTrue(ch.hdd_spinning_from("Device Model: ST30000NM004K\nPower mode was:   IDLE_A\n"))
        self.assertTrue(ch.hdd_spinning_from("Power mode is:    ACTIVE or IDLE\n"))
        self.assertFalse(ch.hdd_spinning_from("Smartctl open device failed\n"))


class DryRun(unittest.TestCase):
    def test_list_and_totals(self):
        files = [lib_file("/srv/video/media/tv/A/a.mkv", est=120), lib_file("/srv/video/media/tv/A/b.mkv", est=120), lib_file("/srv/video/media/movies/C/c.mkv", "HDD", est=600)]
        lines = ch.dry_run_report(files, at(FRI, "00:30"))
        self.assertEqual(lines[:3], ["SSD   2.0 min  /srv/video/media/tv/A/a.mkv", "SSD   2.0 min  /srv/video/media/tv/A/b.mkv", "HDD  10.0 min  /srv/video/media/movies/C/c.mkv"])
        totals = "\n".join(lines[3:])
        self.assertIn("files: 3 (SSD 2, HDD 1)", totals)
        self.assertIn("est. time: 0.2 h (SSD 0.1 h, HDD 0.2 h)", totals)
        self.assertIn("nights: 1, last 2026-12-04", totals)

    def test_windows_fill_in_order(self):
        # Fri: 01:55-03:55 takes 2 one-hour files, 04:47-05:50 one, the fourth goes to Saturday
        files = [lib_file(f"/f{i}", est=60 * 60) for i in range(4)]
        self.assertEqual(ch.finish(files, at(FRI, "00:30")), (2, FRI + datetime.timedelta(days=1)))

    def test_sunday_takes_the_whole_day(self):
        files = [lib_file(f"/f{i}", est=60 * 60) for i in range(10)]
        # Sun: 2 h before the maintenance window, then 04:47-22:00 (17 h)
        self.assertEqual(ch.finish(files, at(SUN, "00:30")), (1, SUN))

    def test_a_started_window_is_skipped(self):
        self.assertEqual(ch.finish([lib_file("/a", est=60)], at(FRI, "02:00")), (1, FRI))
        self.assertEqual(ch.finish([lib_file("/a", est=60)], at(FRI, "05:00")), (1, FRI + datetime.timedelta(days=1)))

    def test_nothing_to_do(self):
        self.assertEqual(ch.finish([], at(FRI, "00:30")), (0, None))


class Count(unittest.TestCase):
    def test_real_files_without_chapters(self):
        items = [jf_item("/media/movies/A/A.mkv", 0), dict(jf_item("/media/tv/B/b1.mkv", 0), Type="Episode"),
                 dict(jf_item("/media/tv/B/b2.mkv", 5), Type="Episode"), jf_item("/config/trending/x.strm", 0)]
        items[0]["Type"] = "Movie"
        self.assertEqual(ch.count(items), {"real": 3, "without": 2, "films": 1, "films_without": 1, "episodes": 2, "episodes_without": 1})


class Restore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = ch.BACKUP, ch.DATA_HOST
        ch.BACKUP, ch.DATA_HOST = pathlib.Path(self.tmp.name), "/srv/video"
        self.file = "/srv/video/media/tv/A/Season 01/a.mkv"
        ch.backup_path(self.file).parent.mkdir(parents=True)

    def tearDown(self):
        ch.BACKUP, ch.DATA_HOST = self.old
        self.tmp.cleanup()

    def test_none_backup_removes_the_chapters(self):
        ch.backup_path(self.file).write_text("none\n")
        self.assertEqual(ch.restore_args(self.file, "/tmp/x.xml"), [self.file, "--chapters", ""])

    def test_old_chapters_go_back(self):
        ch.backup_path(self.file).write_text(ch.chapter_xml([0, 60]))
        self.assertEqual(ch.restore_args(self.file, "/tmp/x.xml"), [self.file, "--chapters", "/tmp/x.xml"])

    def test_without_backup_nothing_happens(self):
        with self.assertRaises(ch.ToolError):
            ch.restore_args("/srv/video/media/tv/A/Season 01/b.mkv", "/tmp/x.xml")


class NoBreaksMemory(unittest.TestCase):
    """A file whose run found no breaks is skipped until it changes (state.json, keyed like PGS's)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = ch.STATE
        ch.STATE = pathlib.Path(self.tmp.name) / "state.json"
        self.f = pathlib.Path(self.tmp.name) / "a.mkv"
        self.f.write_bytes(b"x")

    def tearDown(self):
        ch.STATE = self.old
        self.tmp.cleanup()

    def test_no_breaks_is_remembered_with_size_and_mtime(self):
        state = {}
        self.assertTrue(ch.remember(state, {"path": str(self.f), "skip": "no breaks found"}, os.stat(self.f)))
        st = os.stat(self.f)
        self.assertEqual(state[str(self.f)], {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "result": "no breaks found"})

    def test_other_skips_and_written_files_are_not_remembered(self):
        state = {}
        for r in ({"path": str(self.f), "skip": "still seeding (hard links), later"}, {"path": str(self.f), "starts": [0, 300]}, {"path": str(self.f), "error": "x"}):
            self.assertFalse(ch.remember(state, r, os.stat(self.f)))
        self.assertEqual(state, {})

    def test_unchanged_no_breaks_file_is_dropped_from_the_list(self):
        state = {}
        ch.remember(state, {"path": str(self.f), "skip": "no breaks found"}, os.stat(self.f))
        files = [{"path": str(self.f)}, {"path": "/other.mkv"}]
        self.assertEqual(ch.drop_known(files, state, os.stat), [{"path": "/other.mkv"}])

    def test_a_changed_file_is_read_again(self):
        state = {}
        ch.remember(state, {"path": str(self.f), "skip": "no breaks found"}, os.stat(self.f))
        self.f.write_bytes(b"longer now")
        self.assertEqual(len(ch.drop_known([{"path": str(self.f)}], state, os.stat)), 1)

    def test_files_without_an_entry_are_never_stat_ed(self):
        seen = []
        ch.drop_known([{"path": "/srv/video/media/tv/b.mkv"}], {}, lambda p: seen.append(p))
        self.assertEqual(seen, [])

    def test_no_stat_keeps_the_file(self):
        state = {}
        ch.remember(state, {"path": str(self.f), "skip": "no breaks found"}, os.stat(self.f))
        self.assertEqual(len(ch.drop_known([{"path": str(self.f)}], state, lambda p: None)), 1)

    def test_state_round_trip_and_missing_file(self):
        self.assertEqual(ch.read_state(), {})
        ch.write_state({"/a.mkv": {"size": 1, "mtime_ns": 2, "result": "no breaks found"}})
        self.assertEqual(ch.read_state()["/a.mkv"]["size"], 1)
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["a.mkv", "state.json"])


class QsvFallback(unittest.TestCase):
    """QSV cannot decode every file (H.264 High 10): the software pass takes over, so one file does not fail every night."""

    def run_detect(self, codes):
        calls = []

        def fake(cmd, **kw):
            calls.append(cmd)
            rc = codes[len(calls) - 1]
            return ch.subprocess.CompletedProcess(cmd, rc, "", "bench: utime=1.0s stime=0.5s rtime=2.0s\n" if rc == 0 else "Decoding error: Invalid argument\n")
        orig, ch.subprocess.run = ch.subprocess.run, fake
        try:
            return ch.detect("/srv/video/media/a/a.mkv", True, "img"), calls
        finally:
            ch.subprocess.run = orig

    def test_qsv_failure_retries_in_software(self):
        (found, timing), calls = self.run_detect([69, 0])
        self.assertEqual(len(calls), 2)
        self.assertIn("vpp_qsv", " ".join(calls[0]))
        self.assertNotIn("qsv", " ".join(calls[1]))
        self.assertFalse(timing["qsv"])

    def test_qsv_success_runs_once(self):
        (found, timing), calls = self.run_detect([0])
        self.assertEqual(len(calls), 1)
        self.assertTrue(timing["qsv"])

    def test_both_failing_is_an_error(self):
        with self.assertRaises(ch.ToolError):
            self.run_detect([69, 1])


if __name__ == "__main__":
    unittest.main()
