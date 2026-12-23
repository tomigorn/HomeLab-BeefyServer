#!/usr/bin/env python3
"""scripts/pgs-subtitles.py: track selection (text twin, OCR, forced, skips), SRT naming, the automatic SRT check, PGS decoding, Tesseract TSV, SRT output, the remux verification, the Bazarr search for failed tracks.
Usage: python3 tests/test_pgs_subtitles.py"""
import contextlib
import datetime
import importlib.util
import io
import os
import pathlib
import struct
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("pgs", ROOT / "scripts" / "pgs-subtitles.py")
pgs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pgs)

STEM = "/srv/video/media/movies/Film (2020) [tmdbid-1]/Film (2020) [tmdbid-1] - [Bluray-1080p]"
MKV = STEM + ".mkv"


def sub(i, lang, codec="HDMV/PGS", forced=False, name="", hi=False):
    return {"id": i, "type": "subtitles", "codec": codec, "properties": {"language": lang, "forced_track": forced, "track_name": name, "flag_hearing_impaired": hi, "codec_id": {"HDMV/PGS": "S_HDMV/PGS", "SubRip/SRT": "S_TEXT/UTF8", "SubStationAlpha": "S_TEXT/ASS", "VobSub": "S_VOBSUB"}[codec]}}


def info(*subs):
    return {"tracks": [{"id": 0, "type": "video", "codec": "HEVC", "properties": {"uid": 1, "codec_id": "V_MPEGH/ISO/HEVC", "pixel_dimensions": "1920x1080", "language": "und"}},
                       {"id": 1, "type": "audio", "codec": "DTS", "properties": {"uid": 2, "codec_id": "A_DTS", "language": "eng", "audio_channels": 6, "default_track": True}},
                       *subs], "container": {"properties": {"duration": 3_600_000_000_000}}}


def run_plan(mkv_info, externals=(), path=MKV, tmdb="1", nlink=1, playing=False):
    return pgs.plan(path, pgs.parse_tracks(mkv_info), list(externals), tmdb, nlink, playing)


def ops(p):
    return [(t["id"], t["op"], t.get("srt")) for t in p["tracks"]]


class Selection(unittest.TestCase):
    def test_embedded_text_twin_drops_without_ocr(self):
        p = run_plan(info(sub(2, "ger"), sub(3, "ger", "SubRip/SRT")))
        self.assertEqual(ops(p), [(2, "drop", None)])

    def test_twin_matches_both_code_families(self):
        p = run_plan(info(sub(2, "deu"), sub(3, "ger", "SubStationAlpha")))
        self.assertEqual(ops(p), [(2, "drop", None)])

    def test_external_twin_drops_without_ocr(self):
        p = run_plan(info(sub(2, "eng")), [STEM + ".en.srt"])
        self.assertEqual(ops(p), [(2, "drop", None)])

    def test_external_forced_is_no_twin_of_a_full_track(self):
        p = run_plan(info(sub(2, "eng")), [STEM + ".en.forced.srt"])
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".en.srt")])

    def test_external_forced_twin_of_a_forced_track(self):
        p = run_plan(info(sub(2, "eng", forced=True)), [STEM + ".en.forced.srt"])
        self.assertEqual(ops(p), [(2, "drop", None)])

    def test_picture_external_is_no_twin(self):
        p = run_plan(info(sub(2, "eng")), [STEM + ".en.sub", STEM + ".en.idx", STEM + ".en.sup"])
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".en.srt")])

    def test_translated_srt_is_no_twin(self):
        p = run_plan(info(sub(2, "ger"), sub(3, "eng")), [STEM + ".German (translated).de.srt", STEM + ".English (translated).en.srt"])
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".de.srt"), (3, "ocr", STEM + ".en.srt")])

    def test_translated_hi_srt_is_no_twin_of_an_sdh_picture(self):
        p = run_plan(info(sub(2, "ger", hi=True)), [STEM + ".German (translated).de.hi.srt"])
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".de.sdh.srt")])

    def test_human_srt_next_to_a_translated_one_is_a_twin(self):
        p = run_plan(info(sub(2, "ger")), [STEM + ".German (translated).de.srt", STEM + ".de.srt"])
        self.assertEqual(ops(p), [(2, "drop", None)])

    def test_no_twin_is_ocred(self):
        p = run_plan(info(sub(2, "ger"), sub(3, "eng")))
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".de.srt"), (3, "ocr", STEM + ".en.srt")])

    def test_other_language_text_is_no_twin(self):
        p = run_plan(info(sub(2, "ger"), sub(3, "eng", "SubRip/SRT")))
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".de.srt")])

    def test_forced_flag_kept_and_full_text_is_no_twin(self):
        p = run_plan(info(sub(2, "ger", forced=True), sub(3, "ger"), sub(4, "ger", "SubRip/SRT")))
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".de.forced.srt"), (3, "drop", None)])
        self.assertTrue(p["tracks"][0]["forced"])

    def test_forced_text_twin_of_forced_picture(self):
        p = run_plan(info(sub(2, "ger", forced=True), sub(3, "ger", "SubRip/SRT", forced=True)))
        self.assertEqual(ops(p), [(2, "drop", None)])

    def test_vobsub_left_alone(self):
        p = run_plan(info(sub(2, "ger", "VobSub"), sub(3, "eng")))
        self.assertEqual(ops(p), [(3, "ocr", STEM + ".en.srt")])

    def test_no_picture_track_is_a_skip(self):
        self.assertEqual(run_plan(info(sub(2, "ger", "SubRip/SRT")))["action"], "skip")

    def test_test_film_by_tmdb_skipped(self):
        p = run_plan(info(sub(2, "ger")), tmdb="653")
        self.assertEqual((p["action"], p["reason"]), ("skip", "test film Nosferatu"))

    def test_test_film_by_path_skipped(self):
        p = run_plan(info(sub(2, "ger")), path="/srv/video/media/movies/Nosferatu (1922) [tmdbid-653]/Nosferatu.mkv", tmdb=None)
        self.assertEqual(p["reason"], "test film Nosferatu")

    def test_seeding_hard_links_skipped(self):
        p = run_plan(info(sub(2, "ger")), nlink=2)
        self.assertEqual((p["action"], p["reason"]), ("skip", "still seeding (hard links), later"))

    def test_playing_file_skipped(self):
        p = run_plan(info(sub(2, "ger")), playing=True)
        self.assertEqual((p["action"], p["reason"]), ("skip", "playing right now, later"))

    def test_not_mkv_skipped(self):
        self.assertEqual(run_plan(info(sub(2, "ger")), path=STEM + ".mp4")["reason"], "not mkv")


class Variants(unittest.TestCase):
    def test_variant_on_one_side_is_no_twin(self):
        p = run_plan(info(sub(2, "spa", name="Castilian PGS"), sub(3, "spa", name="Castilian SDH PGS"), sub(4, "spa", "SubRip/SRT", name="Latin American")))
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".es.castilian.srt"), (3, "ocr", STEM + ".es.castilian.sdh.srt")])

    def test_same_variant_is_a_twin(self):
        p = run_plan(info(sub(2, "fre", name="Parisian PGS"), sub(3, "fre", "SubRip/SRT", name="Parisian")))
        self.assertEqual(ops(p), [(2, "drop", None)])

    def test_variant_against_untitled_text_is_no_twin(self):
        p = run_plan(info(sub(2, "por", name="Portuguese (Brazilian)"), sub(3, "por", "SubRip/SRT")))
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".pt.brazilian.srt")])

    def test_external_region_code_is_a_variant(self):
        p = run_plan(info(sub(2, "por", name="Portuguese (Brazilian)")), [STEM + ".pt-BR.srt"])
        self.assertEqual(ops(p), [(2, "drop", None)])

    def test_sdh_picture_needs_an_sdh_twin(self):
        p = run_plan(info(sub(2, "eng", name="SDH PGS"), sub(3, "eng", "SubRip/SRT")))
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".en.sdh.srt")])

    def test_sdh_by_title_or_flag_on_both_sides(self):
        p = run_plan(info(sub(2, "eng", name="English SDH (PGS)"), sub(3, "eng", "SubRip/SRT", hi=True)))
        self.assertEqual(ops(p), [(2, "drop", None)])
        p = run_plan(info(sub(2, "eng", hi=True), sub(3, "eng", "SubRip/SRT", name="English [CC]")))
        self.assertEqual(ops(p), [(2, "drop", None)])

    def test_external_sdh_twin(self):
        p = run_plan(info(sub(2, "eng", name="SDH")), [STEM + ".en.sdh.srt"])
        self.assertEqual(ops(p), [(2, "drop", None)])

    def test_plain_picture_is_no_twin_of_sdh_text(self):
        p = run_plan(info(sub(2, "eng"), sub(3, "eng", "SubRip/SRT", name="SDH")))
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".en.srt")])


class SignsSongs(unittest.TestCase):
    def test_signs_songs_titles(self):
        for t in ("Signs", "Songs", "Signs & Songs", "Signs / Songs", "S&S", "English (Signs/Songs)", "signs-songs"):
            self.assertTrue(pgs.signs_songs(t), t)
        for t in ("", "Dialogue", "English", "Full Subtitles", "SDH", "Castilian"):
            self.assertFalse(pgs.signs_songs(t), t)

    def test_dialogue_picture_is_no_twin_of_signs_text(self):
        p = run_plan(info(sub(2, "eng", name="Dialogue"), sub(3, "eng", "SubStationAlpha", name="Signs & Songs")))
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".en.srt")])

    def test_dialogue_picture_is_no_twin_of_an_external_signs_srt(self):
        p = run_plan(info(sub(2, "eng", name="Dialogue")), [STEM + ".en.signs-songs.srt"])
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".en.srt")])

    def test_signs_picture_is_no_twin_of_dialogue_text(self):
        p = run_plan(info(sub(2, "eng", name="Signs / Songs"), sub(3, "eng", "SubRip/SRT")), [STEM + ".en.srt"])
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".en.signs-songs.srt")])

    def test_signs_srt_is_always_named_signs_songs(self):
        p = run_plan(info(sub(4, "eng", name="Full Subtitles [USBD]"), sub(5, "eng", "SubStationAlpha", name="Full Subtitles"),
                          sub(6, "eng", name="Signs & Songs [USBD]"), sub(7, "eng", "SubStationAlpha", forced=True, name="Signs & Songs")))
        self.assertEqual(ops(p), [(4, "drop", None), (6, "ocr", STEM + ".en.signs-songs.srt")])
        self.assertEqual(pgs.srt_name(MKV, "eng", True, set(), "S&S"), STEM + ".en.signs-songs.forced.srt")

    def test_signs_picture_has_a_signs_twin(self):
        self.assertEqual(ops(run_plan(info(sub(2, "eng", name="Signs / Songs"), sub(3, "eng", "SubRip/SRT", name="S&S")))), [(2, "drop", None)])
        self.assertEqual(ops(run_plan(info(sub(2, "eng", name="Signs / Songs")), [STEM + ".en.signs-songs.srt"])), [(2, "drop", None)])


class Naming(unittest.TestCase):
    def test_two_letter_code_like_bazarr(self):
        self.assertEqual(pgs.srt_name(MKV, "ger", False, set()), STEM + ".de.srt")
        self.assertEqual(pgs.srt_name(MKV, "fre", True, set()), STEM + ".fr.forced.srt")

    def test_three_letter_code_without_a_two_letter_one(self):
        self.assertEqual(pgs.srt_name(MKV, "fil", False, set()), STEM + ".fil.srt")

    def test_second_track_of_a_language_gets_its_title(self):
        taken = {STEM + ".en.srt"}
        self.assertEqual(pgs.srt_name(MKV, "eng", False, taken, "Signs / Songs"), STEM + ".en.signs-songs.srt")
        self.assertEqual(pgs.srt_name(MKV, "eng", True, {STEM + ".en.forced.srt"}, "", 2), STEM + ".en.track2.forced.srt")

    def test_existing_file_never_reused(self):
        taken = {STEM + ".en.srt", STEM + ".en.sdh.srt"}
        self.assertEqual(pgs.srt_name(MKV, "eng", False, taken, "SDH", 7), STEM + ".en.track7.srt")

    def test_plan_names_dont_collide(self):
        p = run_plan(info(sub(2, "eng", name="Dialogue"), sub(3, "eng", name="Signs / Songs")))
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".en.srt"), (3, "ocr", STEM + ".en.signs-songs.srt")])

    def test_sdh_track_named_after_a_plain_one(self):
        p = run_plan(info(sub(2, "eng", name="English SDH"), sub(3, "eng", name="English")))
        self.assertEqual(ops(p), [(2, "ocr", STEM + ".en.sdh.srt"), (3, "ocr", STEM + ".en.srt")])


def ev(start, end):
    return {"start": start, "end": end}


def cue(start, end, text, conf=92.0):
    return {"start": start, "end": end, "text": text, "conf": conf}


EVENTS = [ev(i * 5.0, i * 5.0 + 3.0) for i in range(40)]
GOOD = [cue(e["start"], e["end"], f"Line number {i}, all fine.") for i, e in enumerate(EVENTS)]


class Check(unittest.TestCase):
    def test_good_ocr_passes(self):
        r = pgs.check(EVENTS, GOOD)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["reasons"], [])

    def test_low_confidence_fails(self):
        r = pgs.check(EVENTS, [dict(c, conf=55.0) for c in GOOD])
        self.assertFalse(r["ok"])
        self.assertIn("confidence", r["reasons"][0])

    def test_missing_lines_fail(self):
        r = pgs.check(EVENTS, GOOD[:30])
        self.assertFalse(r["ok"])
        self.assertTrue(any("lines" in x for x in r["reasons"]), r)

    def test_short_timing_coverage_fails(self):
        r = pgs.check(EVENTS, [dict(c, end=c["start"] + 1.0) for c in GOOD])
        self.assertFalse(r["ok"])
        self.assertTrue(any("timing" in x for x in r["reasons"]), r)

    def test_garbage_characters_fail(self):
        bad = [dict(c, text="Th|s ~~ {is} @@ \\\\ ¤") if i % 3 == 0 else c for i, c in enumerate(GOOD)]
        r = pgs.check(EVENTS, bad)
        self.assertFalse(r["ok"])
        self.assertTrue(any("garbage" in x for x in r["reasons"]), r)

    def test_accents_quotes_and_notes_are_no_garbage(self):
        text = "Größe, déjà-vu… „Ja“ – «non» ¿Qué? ♪ la la ♪ 100% <i>"
        self.assertEqual(pgs.garbage_ratio(text.replace("<i>", "")), 0.0)

    def test_empty_track_fails(self):
        self.assertFalse(pgs.check([], [])["ok"])


def seg(kind, pts, payload):
    return b"PG" + struct.pack(">IIBH", pts, 0, kind, len(payload)) + payload


def rle(rows):
    out = bytearray()
    for row in rows:
        for color in row:
            out += bytes([color]) if color else b"\x00\x01"
        out += b"\x00\x00"
    return bytes(out)


def display_set(pts, comp, objects, palette=None, ods=None):
    pcs = struct.pack(">HHBHBBBB", 1920, 1080, 0x10, comp, 0x80 if palette else 0, 0, 0, len(objects))
    for oid, x, y in objects:
        pcs += struct.pack(">HBBHH", oid, 0, 0, x, y)
    out = seg(0x16, pts, pcs)
    if palette:
        out += seg(0x14, pts, b"\x00\x00" + b"".join(struct.pack(">BBBBB", i, y, cr, cb, a) for i, (y, cr, cb, a) in palette.items()))
    for oid, rows in (ods or {}).items():
        data = rle(rows)
        body = struct.pack(">HBB", oid, 0, 0xC0) + struct.pack(">I", len(data) + 4)[1:] + struct.pack(">HH", len(rows[0]), len(rows)) + data
        out += seg(0x15, pts, body)
    return out + seg(0x80, pts, b"")


SUP = (display_set(90000 * 2, 1, [(0, 100, 900)], {1: (235, 128, 128, 255), 2: (16, 128, 128, 255)}, {0: [[1, 2, 0], [0, 1, 1]]})
       + display_set(90000 * 4, 2, [])
       + display_set(90000 * 10, 3, [(0, 100, 900), (1, 100, 950)], None, {0: [[1, 1]], 1: [[2]]})
       + display_set(int(90000 * 12.5), 4, []))


class Decode(unittest.TestCase):
    def test_rle_forms(self):
        data = b"\x05" + b"\x00\x03" + b"\x00\x41\x02" + b"\x00\x82\x07" + b"\x00\xc1\x01\x09" + b"\x00\x00"
        self.assertEqual(pgs.rle_decode(data, 1 + 3 + 258 + 2 + 257, 1), bytes([5]) + bytes(3 + 258) + bytes([7, 7]) + bytes([9]) * 257)

    def test_events_and_timing(self):
        evs = pgs.sup_events(SUP)
        self.assertEqual([(e["start"], e["end"]) for e in evs], [(2.0, 4.0), (10.0, 12.5)])

    def test_bright_text_dark_on_white(self):
        e = pgs.sup_events(SUP)[0]
        w, h, px = e["image"]
        self.assertEqual((w, h), (3 + 2 * pgs.PAD, 2 + 2 * pgs.PAD))
        row = px[pgs.PAD * w: pgs.PAD * w + w]
        # white fill becomes ink, black outline and transparent pixels become paper
        self.assertLess(row[pgs.PAD], 40)
        self.assertGreater(row[pgs.PAD + 1], 200)
        self.assertEqual(row[pgs.PAD + 2], 255)

    def test_objects_composed_at_their_positions(self):
        w, h, _ = pgs.sup_events(SUP)[1]["image"]
        self.assertEqual((w, h), (2 + 2 * pgs.PAD, 51 + 2 * pgs.PAD))

    def test_pgm(self):
        self.assertEqual(pgs.pgm((2, 1, b"\x00\xff")), b"P5\n2 1\n255\n\x00\xff")


TSV = """level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext
1\t1\t0\t0\t0\t0\t0\t0\t100\t40\t-1\t
5\t1\t1\t1\t1\t1\t0\t0\t10\t10\t96.5\tHello
5\t1\t1\t1\t1\t2\t0\t0\t10\t10\t90.0\tthere,
5\t1\t1\t1\t2\t1\t0\t0\t10\t10\t80.0\tfriend.
1\t2\t0\t0\t0\t0\t0\t0\t100\t40\t-1\t
1\t3\t0\t0\t0\t0\t0\t0\t100\t40\t-1\t
5\t3\t1\t1\t1\t1\t0\t0\t10\t10\t70.0\tBye
"""


class Containers(unittest.TestCase):
    """host.mem-limits fails on any running container without a memory limit: named, memory, swap and cpus."""

    def argv(self, *a, **k):
        seen = []

        class R:
            returncode, stdout, stderr = 0, "", ""
        orig = pgs.subprocess.run
        pgs.subprocess.run = lambda cmd, **kw: (seen.append(cmd), R())[1]
        try:
            pgs.container(pathlib.Path("/w"), *a, **k)
        finally:
            pgs.subprocess.run = orig
        return seen[0]

    def opt(self, cmd, name):
        return cmd[cmd.index(name) + 1]

    def test_ocr_container_named_and_limited(self):
        cmd = self.argv("/w/list.txt", "stdout")
        self.assertTrue(self.opt(cmd, "--name").startswith(f"pgs-subtitles-{os.getpid()}-"))
        self.assertEqual(self.opt(cmd, "--memory"), "256m")
        self.assertEqual(self.opt(cmd, "--memory-swap"), "512m")
        self.assertEqual(self.opt(cmd, "--cpus"), "1")
        self.assertEqual(self.opt(cmd, "--network"), "none")
        self.assertIn("--rm", cmd)

    def test_names_differ_between_calls(self):
        self.assertNotEqual(self.opt(self.argv("a"), "--name"), self.opt(self.argv("a"), "--name"))


class Tesseract(unittest.TestCase):
    def test_pages_lines_and_confidence(self):
        pages = pgs.parse_tsv(TSV, 3)
        self.assertEqual([p["text"] for p in pages], ["Hello there,\nfriend.", "", "Bye"])
        self.assertAlmostEqual(pages[0]["conf"], (96.5 * 5 + 90.0 * 6 + 80.0 * 7) / 18, places=3)
        self.assertEqual(pages[1]["conf"], 0.0)

    def test_tesseract_language(self):
        self.assertEqual(pgs.tess_lang("ger"), "deu")
        self.assertEqual(pgs.tess_lang("chi"), "chi_sim+chi_tra")
        self.assertEqual(pgs.tess_lang("und"), "eng")
        self.assertIsNone(pgs.tess_lang("xho"))


WORDS = {"hola", "va", "vine", "zu", "ich", "gebe", "es", "oh", "viel", "zu", "hotel", "spitze", "das", "ist"}


class Exclamation(unittest.TestCase):
    def test_english_pass_supplies_the_exclamation_mark(self):
        self.assertEqual(pgs.bang_fix("Holal\n-Va, vinel", "Hola!\n-Va, vine!"), "Hola!\n-Va, vine!")

    def test_primary_letters_are_kept(self):
        self.assertEqual(pgs.bang_fix("Ich gebe es zul", "lch gebe es zu!"), "Ich gebe es zu!")

    def test_real_words_stay(self):
        self.assertEqual(pgs.bang_fix("Das ist viel. Hotel", "Das ist viel. Hotel"), "Das ist viel. Hotel")

    def test_different_word_split_changes_nothing(self):
        self.assertEqual(pgs.bang_fix("Holal amic", "Hola!"), "Holal amic")

    def test_second_pass_only_for_latin_script_languages(self):
        self.assertEqual(pgs.second_pass("deu"), "eng")
        self.assertEqual(pgs.second_pass("cat"), "eng")
        # English too: the fast model reads ! where the best one sometimes reads l
        self.assertEqual(pgs.second_pass("eng"), "eng")
        self.assertIsNone(pgs.second_pass("jpn"))
        self.assertIsNone(pgs.second_pass("rus"))

    def test_suspects_are_word_final_l_with_a_known_stem(self):
        self.assertEqual(pgs.suspects("Ich gebe es zul. Ohl Das ist viel, Spitzel Hotel", WORDS), ["zul", "Ohl", "Spitzel"])

    def test_check_fails_on_many_suspects(self):
        cues = [dict(c, text="Hola amic, zul") if i % 10 == 0 else c for i, c in enumerate(GOOD)]
        r = pgs.check(EVENTS, cues, WORDS)
        self.assertFalse(r["ok"])
        self.assertTrue(any("l/I" in x for x in r["reasons"]), r)
        self.assertTrue(pgs.check(EVENTS, GOOD, WORDS)["ok"])


class ItalicSlash(unittest.TestCase):
    def test_lone_slash_and_slash_at_word_start_are_garbage(self):
        lines = "/ ain't Nishitani, jerk!\n/f, for example, I was surrounded\n! have to overcome those /imits.\n/'m not sure\n.../S more effective!"
        self.assertEqual(pgs.slash_garbage(lines), ["/", "/f,", "/imits.", "/'m", ".../S"])

    def test_real_slashes_are_no_garbage(self):
        self.assertEqual(pgs.slash_garbage("and/or 1/2 km/h 24/7"), [])

    def test_check_fails_on_italic_slashes(self):
        cues = [dict(c, text="/ had to take a break") if i % 10 == 0 else c for i, c in enumerate(GOOD)]
        r = pgs.check(EVENTS, cues)
        self.assertFalse(r["ok"])
        self.assertTrue(any("garbage" in x and "/" in x for x in r["reasons"]), r)
        self.assertEqual(r["metrics"]["slashes"], 4)

    def test_real_slashes_pass_the_check(self):
        self.assertTrue(pgs.check(EVENTS, [dict(c, text="Ten km/h, and/or 1/2 of it.") for c in GOOD])["ok"])


class Fixups(unittest.TestCase):
    def test_pipe_is_a_capital_i(self):
        self.assertEqual(pgs.fix_ocr("And then | ran.\n|'m here, |t's fine"), "And then I ran.\nI'm here, It's fine")

    def test_fixed_text_passes_the_garbage_check(self):
        cues = [dict(c, text="| think | want to be free.") for c in GOOD]
        self.assertFalse(pgs.check(EVENTS, cues)["ok"])
        self.assertTrue(pgs.check(EVENTS, [dict(c, text=pgs.fix_ocr(c["text"])) for c in cues])["ok"])


class Srt(unittest.TestCase):
    def test_one_cue_per_picture_event(self):
        cues = [cue(1.0, 2.5, "Hi"), cue(2.5, 3.5, "Hi"), cue(3661.25, 3662.0, "Two\nlines"), cue(4000, 4001, "")]
        self.assertEqual(pgs.srt_text(cues), "1\n00:00:01,000 --> 00:00:02,500\nHi\n\n2\n00:00:02,500 --> 00:00:03,500\nHi\n\n3\n01:01:01,250 --> 01:01:02,000\nTwo\nlines\n")


class Remux(unittest.TestCase):
    def test_mkvmerge_drops_only_the_given_tracks(self):
        self.assertEqual(pgs.remux_args("/a/in.mkv", "/a/out.mkv", [3, 5]), ["mkvmerge", "-q", "-o", "/a/out.mkv", "--subtitle-tracks", "!3,5", "/a/in.mkv"])

    def test_verify_passes(self):
        before = info(sub(2, "ger"), sub(3, "eng", "SubRip/SRT"))
        after = info(dict(sub(2, "eng", "SubRip/SRT"), id=2))
        self.assertEqual(pgs.verify(before, after, [2]), [])

    def test_verify_finds_a_picture_track_left(self):
        before = info(sub(2, "ger"), sub(3, "eng"))
        after = info(dict(sub(3, "eng"), id=2))
        self.assertTrue(any("picture" in x for x in pgs.verify(before, after, [2, 3])))

    def test_verify_finds_changed_audio(self):
        before = info(sub(2, "ger"))
        after = info()
        after["tracks"][1]["properties"]["audio_channels"] = 2
        self.assertTrue(pgs.verify(before, after, [2]))

    def test_verify_finds_lost_duration(self):
        before = info(sub(2, "ger"))
        after = info()
        after["container"]["properties"]["duration"] = 1_000_000_000_000
        self.assertTrue(pgs.verify(before, after, [2]))

    def late_dropped(self, stats=True):
        """The dropped picture subtitles end 100 s after the picture; the new file is 100 s shorter, its kept tracks unchanged."""
        before, after = info(sub(2, "ger")), info()
        after["container"]["properties"]["duration"] = 3_500_000_000_000
        for mi in (before, after) if stats else ():
            for t in mi["tracks"]:
                t["properties"].update(tag_duration="00:58:20.000000000", tag_number_of_frames="84000")
        return before, after

    def test_dropped_track_that_ended_last_is_no_problem(self):
        self.assertEqual(pgs.verify(*self.late_dropped(), [2]), [])

    def test_shorter_kept_track_is_refused(self):
        before, after = self.late_dropped()
        after["tracks"][1]["properties"]["tag_duration"] = "00:58:18.000000000"
        self.assertTrue(any("duration" in x for x in pgs.verify(before, after, [2])))

    def test_missing_frames_are_refused(self):
        before, after = self.late_dropped()
        after["tracks"][0]["properties"]["tag_number_of_frames"] = "83999"
        self.assertTrue(any("duration" in x for x in pgs.verify(before, after, [2])))

    def test_other_length_without_statistics_is_refused(self):
        self.assertTrue(any("duration" in x for x in pgs.verify(*self.late_dropped(stats=False), [2])))


class LibraryRun(unittest.TestCase):
    """The night run over made-up files; what handling a file does is given per file."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = pathlib.Path(d.name)
        fakes = {"BACKUP": self.dir / "backup", "STATE": self.dir / "state.json", "backup_dir": lambda p: self.dir / "backup" / pathlib.Path(p).stem, "on_ssd": lambda p: True, "mkv_info": lambda p: info(sub(2, "ger")),
                 "library_files": lambda: sorted(map(str, self.dir.glob("*.mkv"))), "media_lock": lambda: os.open(os.devnull, os.O_RDONLY), "handle": self.handle}
        for k, v in fakes.items():
            self.addCleanup(setattr, pgs, k, getattr(pgs, k))
            setattr(pgs, k, v)

    def handle(self, path, dry):
        name = pathlib.Path(path).stem
        self.handled.append(name)
        if self.outcome.get(name):
            raise self.outcome[name]
        return {"path": path, "result": "converted"}

    def night(self, **outcome):
        self.handled, self.outcome = [], outcome
        for name in outcome:
            f = self.dir / f"{name}.mkv"
            if not f.exists():
                f.write_text("x")
        with contextlib.redirect_stdout(io.StringIO()):
            return pgs.main(["library"])

    def test_goes_on_after_a_refused_film_and_ends_failed(self):
        self.assertEqual(self.night(a=pgs.RemuxError("not verified"), b=None), 1)
        self.assertEqual(self.handled, ["a", "b"])

    def test_refused_film_is_left_alone_until_changed(self):
        self.night(a=pgs.RemuxError("not verified"))
        self.assertEqual(self.night(a=pgs.RemuxError("not verified")), 0)
        self.assertEqual(self.handled, [])
        (self.dir / "a.mkv").write_text("another release")
        self.night(a=None)
        self.assertEqual(self.handled, ["a"])

    def test_three_refusals_in_a_row_stop_the_run_and_the_next_goes_past_them(self):
        bad = pgs.RemuxError("not verified")
        self.assertEqual(self.night(a=bad, b=bad, c=bad, d=None), 1)
        self.assertEqual(self.handled, ["a", "b", "c"])
        self.assertEqual(self.night(a=bad, b=bad, c=bad, d=None), 0)
        self.assertEqual(self.handled, ["d"])

    def test_refusals_with_a_success_between_do_not_stop_the_run(self):
        bad = pgs.RemuxError("not verified")
        self.night(a=bad, b=bad, c=None, d=bad, e=None)
        self.assertEqual(self.handled, ["a", "b", "c", "d", "e"])

    def test_bad_replaced_file_stops_at_once(self):
        self.assertEqual(self.night(a=pgs.ReplacedError("replaced file not verified"), b=None), 1)
        self.assertEqual(self.handled, ["a"])


class BackupMeta(unittest.TestCase):
    def test_new_meta(self):
        m = pgs.backup_meta(None, ORIG, REMOVED, MKV)
        self.assertEqual((m["mkvmerge"], m["removed"]), (ORIG, REMOVED))

    def test_converting_a_restored_file_again_refreshes_the_srt_names(self):
        old = {"file": MKV, "mkvmerge": ORIG, "removed": [dict(REMOVED[0], srt=None), REMOVED[1]]}
        self.assertEqual(pgs.backup_meta(old, ORIG, REMOVED, MKV)["removed"], REMOVED)

    def test_partly_converted_file_is_refused(self):
        old = {"file": MKV, "mkvmerge": ORIG, "removed": REMOVED[:1]}
        with self.assertRaises(pgs.ToolError):
            pgs.backup_meta(old, CONVERTED, REMOVED[1:], MKV)


class Backup(unittest.TestCase):
    def test_backup_place_mirrors_the_library(self):
        self.assertEqual(pgs.backup_dir(MKV), pgs.BACKUP / "movies/Film (2020) [tmdbid-1]/Film (2020) [tmdbid-1] - [Bluray-1080p].mkv")
        self.assertEqual(pgs.sup_name({"id": 4, "lang": "deu", "forced": True}), "track4.deu.forced.sup")


def uid(tr, n):
    tr["properties"]["uid"] = n
    return tr


ORIG = info(uid(sub(2, "ger", name="Full"), 10), uid(sub(3, "eng", "SubRip/SRT"), 11), uid(sub(4, "eng", forced=True), 12))
REMOVED = [{"id": 2, "lang": "deu", "forced": False, "name": "Full", "sup": "track2.deu.sup", "srt": STEM + ".de.srt"},
           {"id": 4, "lang": "eng", "forced": True, "name": "", "sup": "track4.eng.forced.sup", "srt": None}]
CONVERTED = info(dict(uid(sub(3, "eng", "SubRip/SRT"), 11), id=2))


class Restore(unittest.TestCase):
    def test_mkvmerge_puts_the_tracks_back_in_their_place(self):
        args = pgs.restore_args("/m/cur.mkv", "/m/out.mkv", ORIG, REMOVED, pathlib.Path("/b"))
        self.assertEqual(args, ["mkvmerge", "-q", "-o", "/m/out.mkv", "/m/cur.mkv",
                                "--language", "0:ger", "--track-name", "0:Full", "--forced-display-flag", "0:no", "--default-track-flag", "0:no", "/b/track2.deu.sup",
                                "--language", "0:eng", "--forced-display-flag", "0:yes", "--default-track-flag", "0:no", "/b/track4.eng.forced.sup",
                                "--track-order", "0:0,0:1,1:0,0:2,2:0"])

    def test_restored_file_matches_the_original(self):
        restored = info(uid(sub(2, "ger", name="Full"), 99), uid(sub(3, "eng", "SubRip/SRT"), 11), uid(sub(4, "eng", forced=True), 98))
        self.assertEqual(pgs.verify_restore(ORIG, restored), [])

    def test_restore_finds_a_missing_or_moved_track(self):
        moved = info(uid(sub(3, "eng", "SubRip/SRT"), 11), uid(sub(2, "ger", name="Full"), 99), uid(sub(4, "eng", forced=True), 98))
        self.assertTrue(pgs.verify_restore(ORIG, moved))
        self.assertTrue(pgs.verify_restore(ORIG, CONVERTED))

    def test_restore_finds_changed_audio(self):
        restored = info(uid(sub(2, "ger", name="Full"), 99), uid(sub(3, "eng", "SubRip/SRT"), 11), uid(sub(4, "eng", forced=True), 98))
        restored["tracks"][1]["properties"]["uid"] = 7
        self.assertTrue(pgs.verify_restore(ORIG, restored))

    def test_already_restored(self):
        self.assertTrue(pgs.is_restored(ORIG, ORIG))
        self.assertFalse(pgs.is_restored(ORIG, CONVERTED))


def frames(tr, n, size):
    tr["properties"].update(tag_number_of_frames=str(n), tag_number_of_bytes=str(size))
    return tr


class Library(unittest.TestCase):
    def test_estimate_from_the_track_statistics(self):
        mk = info(frames(sub(2, "ger"), 1000, 20_000_000), frames(sub(3, "eng"), 800, 15_000_000), sub(4, "fre", "SubRip/SRT"), frames(sub(5, "fre"), 600, 9_000_000))
        p = pgs.plan(MKV, pgs.parse_tracks(mk), [], "1", 1, False)
        e = pgs.estimate(mk, p["tracks"], 10_000_000_000)
        self.assertEqual(e["ocr"], 2)
        self.assertEqual(e["drop"], 1)
        self.assertEqual(e["backup_bytes"], 44_000_000)
        # both get the second pass with the fast English model
        expected = (500 + 400) * 2 * pgs.OCR_SEC_PER_EVENT + 3 * 10_000_000_000 / pgs.IO_BYTES_PER_SEC
        self.assertAlmostEqual(e["minutes"], expected / 60, places=3)

    def test_estimate_without_statistics_uses_the_test_run_average(self):
        mk = info(sub(2, "ger"))
        p = pgs.plan(MKV, pgs.parse_tracks(mk), [], "1", 1, False)
        e = pgs.estimate(mk, p["tracks"], 1_000_000_000)
        self.assertEqual((e["backup_bytes"], e["events"]), (pgs.TRACK_BYTES, pgs.TRACK_EVENTS))

    def test_deadline_after_midnight(self):
        zh = lambda *a: datetime.datetime(*a, tzinfo=pgs.TZ).timestamp()
        self.assertEqual(pgs.deadline(datetime.datetime(2026, 12, 4, 22, 15), "01:45"), zh(2026, 12, 5, 1, 45))
        self.assertEqual(pgs.deadline(datetime.datetime(2026, 12, 5, 0, 30), "01:45"), zh(2026, 12, 5, 1, 45))

    def test_deadline_is_zurich_wall_clock_from_any_zone(self):
        start = datetime.datetime(2026, 12, 4, 21, 15, tzinfo=datetime.timezone.utc)
        self.assertEqual(pgs.deadline(start, "01:45") - start.timestamp(), 3.5 * 3600)

    def test_deadline_counts_real_time_across_a_clock_change(self):
        spring = datetime.datetime(2027, 3, 28, 1, 0, tzinfo=pgs.TZ)
        autumn = datetime.datetime(2026, 10, 25, 1, 0, tzinfo=pgs.TZ)
        self.assertEqual(pgs.deadline(spring, "03:30") - spring.timestamp(), 1.5 * 3600)
        self.assertEqual(pgs.deadline(autumn, "03:30") - autumn.timestamp(), 3.5 * 3600)

    def test_unchanged_file_with_a_failed_check_is_not_read_again(self):
        st = type("St", (), {"st_size": 5, "st_mtime_ns": 9})()
        self.assertTrue(pgs.done_before({"size": 5, "mtime_ns": 9, "result": "nothing removed"}, st))
        self.assertFalse(pgs.done_before({"size": 5, "mtime_ns": 8, "result": "nothing removed"}, st))
        self.assertFalse(pgs.done_before(None, st))


class Refused(unittest.TestCase):
    """refused(): files the library run never converts (used by the files-waiting count)."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.old = pgs.BACKUP, pgs.mkv_info
        pgs.BACKUP = pathlib.Path(self.tmp.name)

    def tearDown(self):
        pgs.BACKUP, pgs.mkv_info = self.old
        self.tmp.cleanup()

    def meta(self, removed):
        d = pgs.backup_dir(MKV)
        d.mkdir(parents=True)
        (d / "tracks.json").write_text(__import__("json").dumps({"file": MKV, "mkvmerge": ORIG, "removed": removed}))

    def test_partly_converted_file_is_refused(self):
        self.meta(REMOVED[:1])
        pgs.mkv_info = lambda p: CONVERTED
        self.assertIn("partly converted", pgs.refused(MKV))

    def test_restored_file_is_not_refused(self):
        self.meta(REMOVED)
        pgs.mkv_info = lambda p: ORIG
        self.assertIsNone(pgs.refused(MKV))

    def test_never_converted_file_is_not_opened(self):
        def boom(p):
            raise AssertionError("opened")
        pgs.mkv_info = boom
        self.assertIsNone(pgs.refused(MKV))

    def test_not_mkv_and_the_test_film_are_refused(self):
        self.assertTrue(pgs.refused(STEM + ".mp4"))
        self.assertTrue(pgs.refused("/srv/video/media/movies/Nosferatu (1922) [tmdbid-653]/Nosferatu (1922) [tmdbid-653].mkv"))


class FakeBazarr:
    def __init__(self, enabled=("en", "de", "es"), disabled=("gl", "fr")):
        self.langs = [{"code2": c, "enabled": True} for c in enabled] + [{"code2": c, "enabled": False} for c in disabled]
        self.calls = []

    def languages(self):
        return self.langs

    def enable(self, codes):
        self.calls.append(("enable", sorted(codes)))
        for lang in self.langs:
            lang["enabled"] = lang["code2"] in codes

    def search(self, title, lang, forced, hi):
        self.calls.append(("search", title["ids"], lang, forced, hi))


class BazarrSearch(unittest.TestCase):
    """A track that failed the check: one Bazarr search when its language is outside the title's profile (spec "Bazarr search for failed tracks")."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.langs = pathlib.Path(self.tmp.name) / "bazarr-languages.txt"
        self.st = type("St", (), {"st_size": 5, "st_mtime_ns": 9})()
        self.title = {"ids": {"radarrid": 25}, "profile": {"en", "de", "es"}}
        self.state = {}

    def tearDown(self):
        self.tmp.cleanup()

    def track(self, lang="glg", forced=False, sdh=False, i=15):
        return {"id": i, "lang": lang, "forced": forced, "sdh": sdh, "name": ""}

    def run_search(self, api, track, today="2026-12-04"):
        return pgs.bazarr_search(MKV, self.st, track, self.title, self.state, api, self.langs, today)

    def test_failed_track_outside_the_profile_is_searched_once_with_its_flags(self):
        api = FakeBazarr(enabled=("en", "de", "es", "gl"), disabled=())
        self.run_search(api, self.track(forced=True, sdh=True))
        self.assertEqual(api.calls, [("search", {"radarrid": 25}, "gl", True, True)])

    def test_failed_track_inside_the_profile_is_not_searched(self):
        api = FakeBazarr()
        res = self.run_search(api, self.track(lang="spa"))
        self.assertEqual(api.calls, [])
        self.assertIn("profile", res["search"])
        self.assertEqual(self.state, {})

    def test_search_is_recorded_and_never_repeated(self):
        api = FakeBazarr(enabled=("en", "de", "es", "gl"), disabled=())
        self.run_search(api, self.track())
        self.assertEqual(self.state["bazarr-searches"], [{"path": MKV, "size": 5, "mtime_ns": 9, "track": 15, "lang": "gl", "date": "2026-12-04"}])
        api.calls.clear()
        res = self.run_search(api, self.track(), today="2026-12-05")
        self.assertEqual(api.calls, [])
        self.assertIn("searched before", res["search"])
        self.assertEqual(len(self.state["bazarr-searches"]), 1)

    def test_changed_file_or_other_track_is_searched_again(self):
        api = FakeBazarr(enabled=("en", "de", "es", "gl"), disabled=())
        self.run_search(api, self.track())
        self.st = type("St", (), {"st_size": 6, "st_mtime_ns": 9})()
        self.run_search(api, self.track())
        self.run_search(api, self.track(i=16))
        self.assertEqual(len([c for c in api.calls if c[0] == "search"]), 3)

    def test_disabled_language_is_enabled_with_the_others_kept_and_listed(self):
        api = FakeBazarr(enabled=("en", "de", "es"), disabled=("gl", "fr"))
        res = self.run_search(api, self.track())
        self.assertEqual(api.calls, [("enable", ["de", "en", "es", "gl"]), ("search", {"radarrid": 25}, "gl", False, False)])
        self.assertEqual(self.langs.read_text().split(), ["gl"])
        self.assertTrue(res["enabled"])

    def test_enabled_language_is_listed_once_without_enabling(self):
        self.langs.write_text("gl\n")
        api = FakeBazarr(enabled=("en", "de", "es", "gl", "ca"), disabled=())
        self.run_search(api, self.track(lang="cat"))
        self.run_search(api, self.track(i=16))
        self.assertEqual([c[0] for c in api.calls], ["search", "search"])
        self.assertEqual(self.langs.read_text().split(), ["gl", "ca"])

    def test_language_unknown_to_bazarr_is_not_searched(self):
        api = FakeBazarr()
        res = self.run_search(api, self.track(lang="und"))
        self.assertEqual(api.calls, [])
        self.assertIn("no Bazarr language", res["search"])


class State(unittest.TestCase):
    def test_update_keeps_what_another_writer_added(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            old = pgs.STATE
            pgs.STATE = pathlib.Path(d) / "state.json"
            try:
                pgs.update_state(lambda s: s.setdefault("bazarr-searches", []).append({"track": 15}))
                pgs.update_state(lambda s: s.__setitem__(MKV, {"size": 5, "mtime_ns": 9, "result": "nothing removed"}))
                got = json.loads(pgs.STATE.read_text())
            finally:
                pgs.STATE = old
        self.assertEqual(got, {"bazarr-searches": [{"track": 15}], MKV: {"size": 5, "mtime_ns": 9, "result": "nothing removed"}})


if __name__ == "__main__":
    unittest.main()
