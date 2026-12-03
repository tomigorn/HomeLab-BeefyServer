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
