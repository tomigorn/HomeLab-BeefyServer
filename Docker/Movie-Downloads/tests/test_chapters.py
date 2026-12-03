#!/usr/bin/env python3
"""scripts/chapters.py: break selection (Intro Skipper segments + black frames), skip rules, blackdetect parsing, the chapter XML.
Usage: python3 tests/test_chapters.py"""
import importlib.util
import pathlib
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


if __name__ == "__main__":
    unittest.main()
