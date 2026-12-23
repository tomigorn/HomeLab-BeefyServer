#!/usr/bin/env python3
"""scripts/track-cleanup.py: wanted languages (original, subs-/audio- tags), keep/drop per track (forced, SDH, commentary, never the last audio), names and default flags, MP4 to MKV, language check, sync check, backup, restore, expiry, library filter.
Usage: python3 tests/test_track_cleanup.py"""
import contextlib
import datetime
import importlib.util
import io
import json
import os
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("tc", ROOT / "scripts" / "track-cleanup.py")
tc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tc)

TABLE = tc.load_languages(ROOT / "scripts" / "languages.tsv")
STEM = "/srv/video/media/tv/Show (2022) [tvdbid-1]/Season 01/Show (2022) - S01E01 - Pilot [WEBDL-1080p]"
MKV = STEM + ".mkv"
MP4 = STEM + ".mp4"


def audio(i, lang, name="", default=False, commentary=False, ietf=None):
    return {"id": i, "type": "audio", "codec": "E-AC-3", "properties": {"uid": 100 + i, "codec_id": "A_EAC3", "language": lang, "language_ietf": ietf, "track_name": name, "default_track": default, "flag_commentary": commentary, "audio_channels": 6, "tag_number_of_bytes": 100_000_000}}


def sub(i, lang, name="", forced=False, hi=False, default=False, codec="S_TEXT/UTF8"):
    return {"id": i, "type": "subtitles", "codec": {"S_TEXT/UTF8": "SubRip/SRT", "S_HDMV/PGS": "HDMV PGS"}.get(codec, codec), "properties": {"uid": 100 + i, "codec_id": codec, "language": lang, "track_name": name, "forced_track": forced, "flag_hearing_impaired": hi, "default_track": default, "tag_number_of_bytes": 20_000}}


def info(*tracks):
    return {"container": {"type": "Matroska", "properties": {"duration": 1_600_000_000_000}},
            "tracks": [{"id": 0, "type": "video", "codec": "AVC", "properties": {"uid": 100, "codec_id": "V_MPEG4/ISO/AVC", "language": "und", "pixel_dimensions": "1920x1080", "tag_number_of_bytes": 800_000_000}}, *tracks]}


def values(args, opt):
    return [args[i + 1] for i, x in enumerate(args) if x == opt]


def want(original="English", tags=()):
    return tc.wanted(original, list(tags), TABLE)


def run_plan(mkv_info, w=None, path=MKV, nlink=1):
    return tc.plan(path, tc.parse_tracks(mkv_info), w or want(), nlink)


class Wanted(unittest.TestCase):
    def test_base_is_english_german(self):
        w = want("English")
        self.assertEqual(w["subs"], {"eng", "deu", "gsw"})
        self.assertEqual(w["audio"], {"eng", "deu", "gsw"})
        self.assertEqual(w["original"], {"eng"})

    def test_original_language_added(self):
        w = want("Japanese")
        self.assertIn("jpn", w["subs"])
        self.assertIn("jpn", w["audio"])
        self.assertEqual(w["original"], {"jpn"})

    def test_subs_tag_adds_only_subtitles(self):
        w = want("English", ["subs-french"])
        self.assertIn("fra", w["subs"])
        self.assertNotIn("fra", w["audio"])

    def test_audio_tag_adds_only_audio(self):
        w = want("English", ["audio-italian"])
        self.assertIn("ita", w["audio"])
        self.assertNotIn("ita", w["subs"])

    def test_other_tags_ignored(self):
        w = want("English", ["lang-fr", "old-rare", "bz-fr", "subs-klingon"])
        self.assertEqual(w["subs"], {"eng", "deu", "gsw"})

    def test_unknown_original_is_none(self):
        self.assertIsNone(want("Unknown"))
        self.assertIsNone(want(None))

    def test_chinese_original_normalised(self):
        self.assertEqual(want("Chinese")["original"], {"zho"})


class KeepDrop(unittest.TestCase):
    def test_drops_other_languages(self):
        p = run_plan(info(audio(1, "eng", default=True), audio(2, "spa"), sub(3, "eng"), sub(4, "ger"), sub(5, "fre"), sub(6, "ara")))
        self.assertEqual(p["action"], "do")
        self.assertEqual(p["drop"], [2, 5, 6])

    def test_original_language_kept(self):
        p = run_plan(info(audio(1, "jpn", default=True), audio(2, "eng"), audio(3, "spa"), sub(4, "jpn"), sub(5, "kor")), want("Japanese"))
        self.assertEqual(p["drop"], [3, 5])

    def test_subs_tag_keeps_subtitle_not_audio(self):
        p = run_plan(info(audio(1, "eng", default=True), audio(2, "fre"), sub(3, "fre")), want("English", ["subs-french"]))
        self.assertEqual(p["drop"], [2])

    def test_audio_tag_keeps_audio_not_subtitle(self):
        p = run_plan(info(audio(1, "eng", default=True), audio(2, "ita"), sub(3, "ita")), want("English", ["audio-italian"]))
        self.assertEqual(p["drop"], [3])

    def test_forced_of_kept_language_kept(self):
        p = run_plan(info(audio(1, "eng", default=True), sub(2, "eng", forced=True), sub(3, "ger", forced=True), sub(4, "fre", forced=True)))
        self.assertEqual(p["drop"], [4])

    def test_sdh_of_kept_language_kept(self):
        p = run_plan(info(audio(1, "eng", default=True), sub(2, "eng", "SDH"), sub(3, "ger", hi=True), sub(4, "spa", "SDH")))
        self.assertEqual(p["drop"], [4])

    def test_commentary_of_kept_language_kept_other_dropped(self):
        p = run_plan(info(audio(1, "eng", default=True), audio(2, "eng", "Commentary"), audio(3, "fre", "Commentaire", commentary=True)))
        self.assertEqual(p["drop"], [3])

    def test_german_code_families(self):
        p = run_plan(info(audio(1, "eng", default=True), audio(2, "deu"), audio(3, "ger"), audio(4, "gsw"), sub(5, "deu")))
        self.assertEqual(p["drop"], [])

    def test_undetermined_audio_kept(self):
        p = run_plan(info(audio(1, "eng", default=True), audio(2, "und"), audio(3, "fre")))
        self.assertEqual(p["drop"], [3])

    def test_picture_subtitle_of_other_language_dropped_kept_language_stays_for_pgs_job(self):
        p = run_plan(info(audio(1, "eng", default=True), sub(2, "eng", codec="S_HDMV/PGS"), sub(3, "fre", codec="S_HDMV/PGS")))
        self.assertEqual(p["drop"], [3])

    def test_never_the_last_audio_only_unwanted_audio_left_alone_and_reported(self):
        p = run_plan(info(audio(1, "fre", default=True), audio(2, "ita"), sub(3, "fre"), sub(4, "eng")))
        self.assertEqual(p["action"], "skip")
        self.assertTrue(p["report"])
        self.assertIn("only unwanted audio", p["reason"])

    def test_nothing_to_drop_with_right_names_is_ok(self):
        p = run_plan(info(audio(1, "eng", "English (Original)", default=True), sub(2, "eng", "English"), sub(3, "ger", "German")))
        self.assertEqual(p["action"], "ok")

    def test_no_remux_when_only_names_or_flags_change(self):
        p = run_plan(info(audio(1, "eng", "英语", default=True), sub(2, "eng", "英语字幕", default=True)))
        self.assertEqual(p["action"], "do")
        self.assertEqual(p["drop"], [])
        self.assertFalse(p["remux"])

    def test_remux_when_dropping(self):
        self.assertTrue(run_plan(info(audio(1, "eng", default=True), sub(2, "fre")))["remux"])


class Skips(unittest.TestCase):
    def test_test_film(self):
        p = run_plan(info(audio(1, "ger", default=True), sub(2, "fre")), want("German"), path="/srv/video/media/movies/Nosferatu (1922) [tmdbid-653]/Nosferatu.mkv")
        self.assertEqual(p["action"], "skip")

    def test_hard_links(self):
        p = run_plan(info(audio(1, "eng", default=True), sub(2, "fre")), nlink=2)
        self.assertEqual(p["action"], "skip")

    def test_other_container(self):
        p = run_plan(info(audio(1, "eng", default=True), sub(2, "fre")), path=STEM + ".avi")
        self.assertEqual(p["action"], "skip")

    def test_unknown_original_skipped(self):
        p = tc.plan(MKV, tc.parse_tracks(info(audio(1, "eng"), sub(2, "fre"))), None, 1)
        self.assertEqual(p["action"], "skip")
        self.assertIn("original language", p["reason"])


class ImportChain(unittest.TestCase):
    def test_handled_files_go_on_to_the_chain(self):
        self.assertTrue(tc.goes_on({"path": MKV, "result": "changed"}))
        self.assertTrue(tc.goes_on({"path": MKV, "result": "unchanged"}))
        self.assertTrue(tc.goes_on({"path": MKV, "skip": "playing right now, later"}))

    def test_errors_and_the_test_film_do_not(self):
        self.assertFalse(tc.goes_on({"path": MKV, "error": "remux failed"}))
        self.assertFalse(tc.goes_on({"path": "/srv/video/media/movies/Nosferatu (1922) [tmdbid-653]/n.mkv", "skip": "test film"}))
        self.assertFalse(tc.goes_on({"skip": "no path"}))

    def test_hand_on_appends_the_file(self):
        with tempfile.TemporaryDirectory() as d:
            q = pathlib.Path(d) / "chain" / "queue"
            tc.hand_on(MKV, q)
            tc.hand_on(MP4, q)
            self.assertEqual(q.read_text(), MKV + "\n" + MP4 + "\n")


class NamesAndFlags(unittest.TestCase):
    def edits(self, mkv_info, w=None):
        return run_plan(mkv_info, w)["edits"]

    def test_names_from_language_foreign_script_replaced(self):
        e = self.edits(info(audio(1, "eng", "英语", default=True), sub(2, "eng", "英语"), sub(3, "ger", "德语")))
        self.assertEqual(e[1]["name"], "English (Original)")
        self.assertEqual(e[2]["name"], "English")
        self.assertEqual(e[3]["name"], "German")

    def test_forced_sdh_commentary_names(self):
        e = self.edits(info(audio(1, "eng", default=True), audio(2, "eng", "Director's Commentary"), sub(3, "ger", forced=True), sub(4, "eng", "SDH"), sub(5, "eng", hi=True, forced=True)))
        self.assertEqual(e[2]["name"], "English (Commentary)")
        self.assertEqual(e[3]["name"], "German (forced)")
        self.assertEqual(e[4]["name"], "English (SDH)")
        self.assertEqual(e[5]["name"], "English (SDH, forced)")

    def test_signs_and_variant_kept_in_name(self):
        e = self.edits(info(audio(1, "spa", default=True), sub(2, "eng", "Signs & Songs"), sub(3, "spa", "Latin American"), sub(4, "spa", "European")), want("Spanish"))
        self.assertEqual(e[2]["name"], "English (signs & songs)")
        self.assertEqual(e[3]["name"], "Spanish (Latin American)")
        self.assertEqual(e[4]["name"], "Spanish (European)")

    def test_original_audio_default_others_not(self):
        e = self.edits(info(audio(1, "ger", default=True), audio(2, "jpn"), audio(3, "eng")), want("Japanese"))
        self.assertEqual((e[1]["default"], e[2]["default"], e[3]["default"]), (False, True, False))
        self.assertEqual(e[2]["name"], "Japanese (Original)")
        self.assertEqual(e[1]["name"], "German")

    def test_swiss_german_is_the_original_of_a_german_title(self):
        e = self.edits(info(audio(1, "ger", default=True), audio(2, "gsw")), want("German"))
        self.assertEqual(e[2]["name"], "Swiss German (Original)")
        self.assertTrue(e[2]["default"])
        self.assertFalse(e[1]["default"])

    def test_commentary_never_the_original(self):
        e = self.edits(info(audio(1, "eng", "Commentary", default=True), audio(2, "eng")))
        self.assertTrue(e[2]["default"])
        self.assertFalse(e[1]["default"])

    def test_no_default_subtitle(self):
        e = self.edits(info(audio(1, "eng", default=True), sub(2, "eng", default=True), sub(3, "ger", forced=True, default=True)))
        self.assertFalse(e[2]["default"])
        self.assertFalse(e[3]["default"])

    def test_no_original_audio_keeps_default(self):
        e = self.edits(info(audio(1, "eng", default=True), audio(2, "ger")), want("Japanese"))
        self.assertTrue(e[1]["default"])
        self.assertEqual(e[1]["name"], "English")


class Mp4(unittest.TestCase):
    def test_mp4_converted_to_mkv(self):
        p = run_plan(info(audio(1, "eng", default=True), sub(2, "eng", codec="S_TEXT/UTF8")), path=MP4)
        self.assertEqual(p["action"], "do")
        self.assertTrue(p["convert"])
        self.assertTrue(p["remux"])
        self.assertEqual(p["target"], MKV)

    def test_mp4_with_nothing_to_drop_still_converted(self):
        p = run_plan(info(audio(1, "eng", "English (Original)", default=True)), path=MP4)
        self.assertEqual(p["action"], "do")
        self.assertTrue(p["convert"])

    def test_mkv_target_is_itself(self):
        self.assertEqual(run_plan(info(audio(1, "eng", default=True), sub(2, "fre")))["target"], MKV)


class SdhFlag(unittest.TestCase):
    def plan_for(self, *subs):
        mi = info(audio(1, "eng", default=True), *subs)
        tracks = tc.parse_tracks(mi)
        return tracks, tc.plan(MKV, tracks, want(), 1)

    def test_named_sdh_gets_the_flag(self):
        tracks, p = self.plan_for(sub(2, "eng", "English (SDH)"))
        self.assertTrue(p["edits"][2]["hi"])

    def test_flagged_is_named_sdh(self):
        tracks, p = self.plan_for(sub(2, "eng", "English", hi=True))
        self.assertEqual(p["edits"][2]["name"], "English (SDH)")
        self.assertTrue(p["edits"][2]["hi"])

    def test_plain_track_not_flagged(self):
        tracks, p = self.plan_for(sub(2, "eng", "English"))
        self.assertFalse(p["edits"][2]["hi"])

    def test_right_name_but_missing_flag_is_a_change(self):
        tracks, p = self.plan_for(sub(2, "eng", "English (SDH)"))
        self.assertEqual(p["action"], "do")
        self.assertEqual(tc.changes(p, tracks)[2], {"hi": True})
        self.assertIn("flag-hearing-impaired=1", tc.propedit_args(MKV, p, tracks))

    def test_flagged_and_named_right_is_ok(self):
        tracks = tc.parse_tracks(info(audio(1, "eng", "English (Original)", default=True), sub(2, "eng", "English (SDH)", hi=True)))
        self.assertEqual(tc.plan(MKV, tracks, want(), 1)["action"], "ok")

    def test_remux_sets_the_flag(self):
        tracks, p = self.plan_for(sub(2, "eng", "English (SDH)"), sub(3, "fre"))
        a = tc.remux_args(MKV, "/tmp/o.mkv", p, tracks)
        self.assertIn("2:yes", values(a, "--hearing-impaired-flag"))

    def test_verify_checks_the_flag(self):
        mi = info(audio(1, "eng", default=True), sub(2, "eng", "English (SDH)"))
        tracks = tc.parse_tracks(mi)
        p = tc.plan(MKV, tracks, want(), 1)
        self.assertTrue(any("hearing" in x for x in tc.verify(mi, mi, p)))

    def test_restore_brings_back_the_flag(self):
        mi = info(audio(1, "eng", default=True), sub(2, "eng", "English (SDH)", hi=True))
        a = tc.restore_args("/c.mkv", "/r.mkv", "/o.mkv", {"mkvmerge": mi, "removed": []})
        self.assertIn("2:yes", values(a, "--hearing-impaired-flag"))


class ForcedName(unittest.TestCase):
    """A subtitle only named forced counts as forced: name and flag."""

    def plan_for(self, *subs):
        mi = info(audio(1, "eng", default=True), *subs)
        tracks = tc.parse_tracks(mi)
        return mi, tracks, tc.plan(MKV, tracks, want(), 1)

    def test_named_forced_keeps_the_name_and_gets_the_flag(self):
        for name in ("Forced VOBSUB", "german forced", "FORCED", "Forced Only", "English (forced)"):
            _mi, _tracks, p = self.plan_for(sub(2, "ger", name))
            self.assertEqual((p["edits"][2]["name"], p["edits"][2]["forced"]), ("German (forced)", True), name)

    def test_full_and_non_forced_names_are_not_forced(self):
        for name in ("Full VOBSUB", "Non-Forced", "non forced", "Not forced", "Not-Forced", "Unforced"):
            _mi, _tracks, p = self.plan_for(sub(2, "ger", name))
            self.assertEqual((p["edits"][2]["name"], p["edits"][2]["forced"]), ("German", False), name)

    def test_audio_named_forced_is_not_touched(self):
        tracks = tc.parse_tracks(info(audio(1, "eng", "Forced", default=True)))
        self.assertFalse(tracks[0]["forced"])

    def test_missing_flag_is_a_change_and_is_written_in_place(self):
        _mi, tracks, p = self.plan_for(sub(2, "ger", "German (forced)"))
        self.assertEqual(tc.changes(p, tracks)[2], {"forced": True})
        self.assertIn("flag-forced=1", tc.propedit_args(MKV, p, tracks))

    def test_flagged_and_named_right_is_ok(self):
        tracks = tc.parse_tracks(info(audio(1, "eng", "English (Original)", default=True), sub(2, "ger", "German (forced)", forced=True)))
        self.assertEqual(tc.plan(MKV, tracks, want(), 1)["action"], "ok")

    def test_remux_sets_the_flag(self):
        _mi, tracks, p = self.plan_for(sub(2, "ger", "Forced"), sub(3, "ger", "Full"), sub(4, "fre"))
        self.assertEqual(values(tc.remux_args(MKV, "/tmp/o.mkv", p, tracks), "--forced-display-flag"), ["2:yes", "3:no"])

    def test_verify_checks_the_flag(self):
        mi, _tracks, p = self.plan_for(sub(2, "ger", "Forced"))
        after = info(audio(1, "eng", "English (Original)", default=True), sub(2, "ger", "German (forced)"))
        self.assertTrue(any("forced flag" in x for x in tc.verify(mi, after, p)))
        after["tracks"][2]["properties"]["forced_track"] = True
        self.assertEqual(tc.verify(mi, after, p), [])

    def test_restore_brings_back_the_flag(self):
        mi = info(audio(1, "eng", default=True), sub(2, "ger", "Forced"), sub(3, "ger", forced=True))
        a = tc.restore_args("/c.mkv", "/r.mkv", "/o.mkv", {"mkvmerge": mi, "removed": []})
        self.assertEqual(values(a, "--forced-display-flag"), ["2:no", "3:yes"])


class RemuxArgs(unittest.TestCase):
    def test_args(self):
        mi = info(audio(1, "eng", "英语", default=True), audio(2, "spa"), sub(3, "eng"), sub(4, "fre"))
        tracks = tc.parse_tracks(mi)
        p = tc.plan(MP4, tracks, want(), 1)
        p["sync"] = {3: 1200}
        a = tc.remux_args(MP4, "/tmp/out.mkv", p, tracks)
        self.assertEqual(a[:4], ["mkvmerge", "-q", "-o", "/tmp/out.mkv"])
        self.assertIn("--audio-tracks", a)
        self.assertEqual(a[a.index("--audio-tracks") + 1], "1")
        self.assertEqual(a[a.index("--subtitle-tracks") + 1], "3")
        self.assertIn("1:English (Original)", a)
        self.assertIn("1:yes", values(a, "--default-track-flag"))
        self.assertIn("3:1200", a)
        self.assertEqual(a[-1], MP4)

    def test_source_track_order_is_kept(self):
        # Children of Heaven 2026-12-18: audio, subtitles, then video; mkvmerge sorts by type without --track-order, verify (and restore) expect the source order
        mi = info(audio(1, "per", default=True), sub(2, "eng"), sub(3, "vie"))
        mi["tracks"] = mi["tracks"][1:] + mi["tracks"][:1]
        tracks = tc.parse_tracks(mi)
        p = tc.plan(MKV, tracks, want("Persian"), 1)
        a = tc.remux_args(MKV, "/tmp/o.mkv", p, tracks, [x["id"] for x in mi["tracks"]])
        self.assertEqual(p["drop"], [3])
        self.assertEqual(values(a, "--track-order"), ["0:1,0:2,0:0"])

    def test_no_subtitles_left(self):
        mi = info(audio(1, "eng", default=True), sub(2, "fre"))
        tracks = tc.parse_tracks(mi)
        a = tc.remux_args(MKV, "/tmp/o.mkv", tc.plan(MKV, tracks, want(), 1), tracks)
        self.assertIn("--no-subtitles", a)

    def test_backup_args_hold_only_removed_tracks(self):
        mi = info(audio(1, "eng", default=True), audio(2, "spa"), sub(3, "fre"))
        tracks = tc.parse_tracks(mi)
        a = tc.backup_args(MKV, "/b/removed.mkv", [2, 3], tracks)
        self.assertIn("--no-video", a)
        self.assertEqual(a[a.index("--audio-tracks") + 1], "2")
        self.assertEqual(a[a.index("--subtitle-tracks") + 1], "3")
        self.assertIn("--no-chapters", a)
        self.assertIn("--no-attachments", a)

    def test_backup_args_without_audio(self):
        tracks = tc.parse_tracks(info(audio(1, "eng", default=True), sub(3, "fre")))
        a = tc.backup_args(MKV, "/b/removed.mkv", [3], tracks)
        self.assertIn("--no-audio", a)

    def test_propedit_args(self):
        mi = info(audio(1, "eng", "英语", default=True), sub(2, "eng", "英语", default=True))
        tracks = tc.parse_tracks(mi)
        a = tc.propedit_args(MKV, tc.plan(MKV, tracks, want(), 1), tracks)
        self.assertEqual(a[:2], ["mkvpropedit", MKV])
        self.assertIn("track:=101", a)
        self.assertIn("name=English (Original)", a)
        self.assertIn("track:=102", a)
        self.assertIn("flag-default=0", a)


class Verify(unittest.TestCase):
    def test_verify_ok_and_problems(self):
        mi = info(audio(1, "eng", default=True), audio(2, "spa"), sub(3, "fre"))
        tracks = tc.parse_tracks(mi)
        p = tc.plan(MKV, tracks, want(), 1)
        after = info(audio(1, "eng", "English (Original)", default=True))
        self.assertEqual(tc.verify(mi, after, p), [])
        bad = info(audio(1, "eng", "English (Original)", default=True), sub(2, "fre"))
        self.assertTrue(tc.verify(mi, bad, p))
        short = dict(after, container={"properties": {"duration": 1_000_000_000_000}})
        self.assertTrue(any("duration" in x for x in tc.verify(mi, short, p)))

    def late_dropped(self, stats=True):
        """A dropped subtitle ends 100 s after the picture; the new file is 100 s shorter, its kept tracks unchanged."""
        before = info(audio(1, "eng", default=True), audio(2, "spa"), sub(3, "fre"))
        after = info(audio(1, "eng", "English (Original)", default=True))
        after["container"]["properties"]["duration"] = 1_500_000_000_000
        for mi in (before, after) if stats else ():
            for t in mi["tracks"]:
                t["properties"].update(tag_duration="00:25:00.000000000", tag_number_of_frames="36000")
        return before, after, tc.plan(MKV, tc.parse_tracks(before), want(), 1)

    def test_dropped_track_that_ended_last_is_no_problem(self):
        self.assertEqual(tc.verify(*self.late_dropped()), [])

    def test_shorter_kept_track_is_refused(self):
        before, after, p = self.late_dropped()
        after["tracks"][1]["properties"]["tag_duration"] = "00:24:58.000000000"
        self.assertTrue(any("duration" in x for x in tc.verify(before, after, p)))

    def test_missing_frames_are_refused(self):
        before, after, p = self.late_dropped()
        after["tracks"][0]["properties"]["tag_number_of_frames"] = "35999"
        self.assertTrue(any("frames" in x for x in tc.verify(before, after, p)))

    def test_other_length_without_statistics_is_refused(self):
        self.assertTrue(any("duration" in x for x in tc.verify(*self.late_dropped(stats=False))))

    def test_verify_without_source_duration_mp4(self):
        mi = info(audio(1, "eng", default=True))
        mi["container"] = {"type": "MP4/QuickTime", "properties": {}}
        tracks = tc.parse_tracks(mi)
        p = tc.plan(MP4, tracks, want(), 1)
        after = info(audio(1, "eng", "English (Original)", default=True))
        self.assertEqual(tc.verify(mi, after, p), [])

    def test_mp4_channel_count_from_its_header_not_compared(self):
        mi = info(audio(1, "eng", default=True))
        mi["container"] = {"type": "MP4/QuickTime", "properties": {}}
        p = tc.plan(MP4, tc.parse_tracks(mi), want(), 1)
        after = info(audio(1, "eng", "English (Original)", default=True))
        after["tracks"][1]["properties"]["audio_channels"] = 8
        self.assertEqual(tc.verify(mi, after, p), [])

    def test_mkv_channel_change_is_a_problem(self):
        mi = info(audio(1, "eng", "English (Original)", default=True), sub(2, "fre"))
        p = tc.plan(MKV, tc.parse_tracks(mi), want(), 1)
        after = info(audio(1, "eng", "English (Original)", default=True))
        after["tracks"][1]["properties"]["audio_channels"] = 2
        self.assertTrue(tc.verify(mi, after, p))

    def test_size_check(self):
        self.assertEqual(tc.size_problem(10_000, 9_900, 0), None)
        self.assertEqual(tc.size_problem(10_000, 5_100, 5_000), None)
        self.assertIsNotNone(tc.size_problem(10_000, 6_000, 0))

    def test_verify_backup(self):
        mi = info(audio(1, "eng", default=True), audio(2, "spa"), sub(3, "fre"))
        ok = {"tracks": [audio(0, "spa"), sub(1, "fre")]}
        self.assertEqual(tc.verify_backup(mi, [2, 3], ok, 5000), [])
        self.assertTrue(tc.verify_backup(mi, [2, 3], {"tracks": [audio(0, "spa")]}, 5000))
        self.assertTrue(tc.verify_backup(mi, [2, 3], ok, 0))

    def test_verify_backup_compressed_source_track(self):
        src = sub(3, "dan", codec="S_HDMV/PGS")
        src["properties"].update({"content_encoding_algorithms": "0", "tag_number_of_bytes": 13_148_423, "num_index_entries": 1608})
        out = sub(0, "dan", codec="S_HDMV/PGS")
        out["properties"].update({"tag_number_of_bytes": 23_517_705, "num_index_entries": 1608})
        mi = info(audio(1, "eng", default=True), src)
        self.assertEqual(tc.verify_backup(mi, [3], {"tracks": [out]}, 5000), [])
        out["properties"]["num_index_entries"] = 1000
        self.assertTrue(tc.verify_backup(mi, [3], {"tracks": [out]}, 5000))


class LanguageCheck(unittest.TestCase):
    keep = {"eng", "deu", "gsw", "jpn"}

    def test_matching_language_ok(self):
        self.assertEqual(tc.language_verdict("eng", [("eng", 0.99)], 5000, self.keep), ("ok", "eng"))

    def test_wrong_tag_wanted_language_retagged(self):
        self.assertEqual(tc.language_verdict("eng", [("deu", 0.97), ("eng", 0.02)], 5000, self.keep), ("retag", "deu"))

    def test_wrong_tag_unwanted_language_dropped(self):
        self.assertEqual(tc.language_verdict("eng", [("zho", 0.95)], 5000, self.keep), ("drop", "zho"))

    def test_unsure_left_alone(self):
        self.assertEqual(tc.language_verdict("eng", [("deu", 0.55), ("eng", 0.45)], 5000, self.keep)[0], "unsure")

    def test_too_little_text_left_alone(self):
        self.assertEqual(tc.language_verdict("eng", [("deu", 0.99)], 40, self.keep)[0], "short")

    def test_undetermined_tag_gets_the_language(self):
        self.assertEqual(tc.language_verdict("und", [("jpn", 0.99)], 5000, self.keep), ("retag", "jpn"))

    def test_german_family_is_german(self):
        self.assertEqual(tc.language_verdict("ger", [("deu", 0.99)], 5000, self.keep)[0], "ok")

    def test_close_relative_of_a_wanted_tag_trusts_the_tag(self):
        self.assertEqual(tc.language_verdict("nob", [("dan", 0.9)], 5000, {"eng", "deu", "nob"}), ("ok", "nob"))
        self.assertEqual(tc.language_verdict("hrv", [("srp", 0.9)], 5000, {"eng", "deu", "hrv"}), ("ok", "hrv"))

    def test_apply_retag_and_drop_to_plan(self):
        mi = info(audio(1, "eng", default=True), sub(2, "eng"), sub(3, "ger"), sub(4, "und"))
        tracks = tc.parse_tracks(mi)
        p = tc.plan(MKV, tracks, want(), 1)
        tc.apply_language(p, tracks, {2: ("drop", "zho"), 3: ("retag", "eng"), 4: ("retag", "deu")}, want())
        self.assertIn(2, p["drop"])
        self.assertEqual(p["edits"][3]["language"], "eng")
        self.assertEqual(p["edits"][3]["name"], "English")
        self.assertEqual(p["edits"][4]["language"], "deu")
        self.assertTrue(p["remux"])

    def test_undetermined_text_subtitle_kept_until_checked(self):
        p = run_plan(info(audio(1, "eng", default=True), sub(2, "und")))
        self.assertNotIn(2, p["drop"])

    def test_sub_text_strips_timing_and_tags(self):
        srt = "1\n00:00:01,000 --> 00:00:02,000\n<i>Hello there</i>\n\n2\n00:00:03,000 --> 00:00:04,000\n{\\an8}General Kenobi\n"
        self.assertEqual(tc.sub_text(srt, ".srt").split(), ["Hello", "there", "General", "Kenobi"])
        ass = "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\nDialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\i1}Guten Tag{\\i0}\\Nwie geht's\n"
        self.assertEqual(tc.sub_text(ass, ".ass").split(), ["Guten", "Tag", "wie", "geht's"])
        vtt = "WEBVTT\n\n00:01.000 --> 00:02.000 align:start\nBonjour\n"
        self.assertEqual(tc.sub_text(vtt, ".vtt").split(), ["Bonjour"])

    def test_external_retag_name(self):
        self.assertEqual(tc.external_target(STEM + ".de.srt", STEM, "eng"), STEM + ".en.srt")
        self.assertEqual(tc.external_target(STEM + ".de.forced.srt", STEM, "eng"), STEM + ".en.forced.srt")
        self.assertEqual(tc.external_target(STEM + ".de.hi.srt", STEM, "eng"), STEM + ".en.hi.srt")

    def test_external_language(self):
        self.assertEqual(tc.external_lang(STEM + ".de.forced.srt", STEM), "deu")
        self.assertEqual(tc.external_lang(STEM + ".German (translated).de.srt", STEM), None)
        self.assertEqual(tc.external_lang(STEM + ".sub", STEM), None)


class SyncCheck(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(tc.sync_verdict(0.3, 5000), "ok")
        self.assertEqual(tc.sync_verdict(-0.5, 5000), "ok")
        self.assertEqual(tc.sync_verdict(0.51, 5000), "resync")
        self.assertEqual(tc.sync_verdict(-4.9, 5000), "resync")
        self.assertEqual(tc.sync_verdict(5.0, 5000), "resync")
        self.assertEqual(tc.sync_verdict(5.01, 5000), "report")
        self.assertEqual(tc.sync_verdict(-12, 5000), "report")

    def test_untrusted_alignment_is_unclear(self):
        self.assertEqual(tc.sync_verdict(2.0, -10), "unclear")
        self.assertEqual(tc.sync_verdict(None, None), "unclear")

    def test_parse_ffsubsync_log(self):
        log = "INFO score: 36747.000   ffsubsync.py:243\nINFO offset seconds: -1.260   ffsubsync.py:244\nINFO framerate scale factor: 1.000\n"
        self.assertEqual(tc.parse_ffs(log), (-1.26, 36747.0))
        self.assertEqual(tc.parse_ffs("nothing"), (None, None))

    def test_resync_goes_into_remux_as_delay(self):
        mi = info(audio(1, "eng", "English (Original)", default=True), sub(2, "eng", "English"))
        tracks = tc.parse_tracks(mi)
        p = tc.plan(MKV, tracks, want(), 1)
        self.assertEqual(p["action"], "ok")
        tc.apply_sync(p, {2: ("resync", -1.26)})
        self.assertEqual(p["action"], "do")
        self.assertTrue(p["remux"])
        self.assertEqual(p["sync"], {2: -1260})

    def test_report_and_ok_do_not_change_the_file(self):
        mi = info(audio(1, "eng", "English (Original)", default=True), sub(2, "eng", "English"), sub(3, "ger", "German"))
        tracks = tc.parse_tracks(mi)
        p = tc.plan(MKV, tracks, want(), 1)
        tc.apply_sync(p, {2: ("report", 12.0), 3: ("ok", 0.1)})
        self.assertEqual(p["action"], "ok")
        self.assertEqual(p.get("sync", {}), {})

    def test_sync_candidates_skip_forced_and_dropped(self):
        mi = info(audio(1, "eng", default=True), sub(2, "eng"), sub(3, "eng", forced=True), sub(4, "fre"), sub(5, "eng", codec="S_HDMV/PGS"))
        tracks = tc.parse_tracks(mi)
        p = tc.plan(MKV, tracks, want(), 1)
        self.assertEqual([t["id"] for t in tc.sync_candidates(p, tracks)], [2])

    def test_much_shorter_track_beside_a_full_one_of_its_language_is_partial(self):
        self.assertEqual(tc.partial_subs({"e8": ("eng", 77), "e9": ("eng", 276)}), {"e8"})

    def test_track_without_a_longer_one_of_its_language_is_checked(self):
        self.assertEqual(tc.partial_subs({"e3": ("deu", 77), "e4": ("eng", 900)}), set())

    def test_normal_beside_sdh_is_checked(self):
        self.assertEqual(tc.partial_subs({"e3": ("eng", 800), "e4": ("eng", 1300), "x0": ("eng", 700)}), set())

    def test_partial_track_beside_an_external_full_one(self):
        self.assertEqual(tc.partial_subs({"e3": ("eng", 60), "x0": ("eng", 700)}), {"e3"})

    def test_reference_stream_is_the_original_audio(self):
        tracks = tc.parse_tracks(info(audio(1, "ger", default=True), audio(2, "eng"), audio(3, "spa")))
        p = tc.plan(MKV, tracks, want(), 1)
        self.assertEqual(tc.reference_stream(p, tracks), "a:1")

    def test_shift_srt(self):
        srt = "1\n00:00:01,000 --> 00:00:02,500\nHi\n\n2\n00:00:00,300 --> 00:00:00,900\nYo\n"
        out = tc.shift_srt(srt, -0.5)
        self.assertIn("00:00:00,500 --> 00:00:02,000", out)
        self.assertIn("00:00:00,000 --> 00:00:00,400", out)


class BackupRestore(unittest.TestCase):
    def test_backup_dir_shared_by_mp4_and_mkv(self):
        self.assertEqual(tc.backup_dir(MP4), tc.backup_dir(MKV))
        self.assertTrue(str(tc.backup_dir(MKV)).startswith(str(tc.BACKUP)))

    def test_restore_args_put_tracks_back_in_order(self):
        original = info(audio(1, "eng", "英语", default=False), audio(2, "spa"), sub(3, "eng", "英语", default=True), sub(4, "fre"))
        meta = {"mkvmerge": original, "removed": [2, 4], "sync": {"3": 1000}}
        a = tc.restore_args("/m/cur.mkv", "/b/removed.mkv", "/m/tmp.mkv", meta)
        self.assertEqual(a[:4], ["mkvmerge", "-q", "-o", "/m/tmp.mkv"])
        self.assertEqual(a[a.index("--track-order") + 1], "0:0,0:1,1:0,0:2,1:1")
        self.assertIn("1:英语", a)
        self.assertIn("2:-1000", a)
        self.assertIn("2:yes", values(a, "--default-track-flag"))
        self.assertIn("1:no", values(a, "--default-track-flag"))
        self.assertEqual(a[-1], "/b/removed.mkv")

    def test_restore_refused_when_file_changed_since(self):
        after = info(audio(1, "eng"))
        self.assertTrue(tc.changed_since({"after_uids": [100, 101]}, after) is False)
        self.assertTrue(tc.changed_since({"after_uids": [100, 101, 999]}, after))

    def test_verify_restore(self):
        original = info(audio(1, "eng", "x"), audio(2, "spa"), sub(3, "fre"))
        self.assertEqual(tc.verify_restore(original, original), [])
        self.assertTrue(tc.verify_restore(original, info(audio(1, "eng", "x"), sub(3, "fre"))))

    def test_expired_runs(self):
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            old = root / "tv/Show/S01E01" / "20261101-0300"
            new = root / "tv/Show/S01E01" / "20261210-0300"
            done = root / "movies/F" / "20261101-0300.restored"
            for x in (old, new, done):
                x.mkdir(parents=True)
            now = datetime.datetime(2026, 12, 16, tzinfo=tc.TZ)
            self.assertEqual(sorted(tc.expired_runs(root, now)), sorted([old, done]))

    def test_externals_backed_up_changed_and_recorded_one_by_one(self):
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            run = root / "run"
            run.mkdir()
            stem = str(root / "Film")
            srt = "1\n00:00:01,000 --> 00:00:02,000\nHi\n"
            for n in ("de", "fr", "en"):
                pathlib.Path(f"{stem}.{n}.srt").write_text(srt)
            acts = [{"op": "rename", "file": f"{stem}.de.srt", "to": f"{stem}.it.srt"}, {"op": "drop", "file": f"{stem}.fr.srt"}, {"op": "shift", "file": f"{stem}.en.srt", "shift": 1.0}]
            got = []
            tc.apply_externals(acts, run, got.append)
            self.assertEqual([r["op"] for r in got], ["rename", "drop", "shift"])
            self.assertFalse(os.path.exists(f"{stem}.de.srt") or os.path.exists(f"{stem}.fr.srt"))
            self.assertTrue(os.path.exists(f"{stem}.it.srt"))
            self.assertIn("00:00:02,000 --> 00:00:03,000", pathlib.Path(f"{stem}.en.srt").read_text())
            self.assertEqual(sorted(p.name for p in (run / "externals").iterdir()), ["Film.de.srt", "Film.en.srt", "Film.fr.srt"])
            self.assertEqual((run / "externals" / "Film.en.srt").read_text(), srt)

    def test_latest_run(self):
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            for n in ("20261101-0300", "20261210-0300", "20261212-0300.restored"):
                (root / n).mkdir()
            self.assertEqual(tc.latest_run(root).name, "20261210-0300")


class Library(unittest.TestCase):
    def test_needs_work_from_arr_media_info(self):
        w = want("English")
        self.assertTrue(tc.needs_work({"audioLanguages": "eng/spa", "subtitles": "eng"}, w))
        self.assertTrue(tc.needs_work({"audioLanguages": "eng", "subtitles": "eng/ger/fre"}, w))
        self.assertFalse(tc.needs_work({"audioLanguages": "eng/ger", "subtitles": "eng/ger"}, w))
        self.assertFalse(tc.needs_work({"audioLanguages": "eng", "subtitles": ""}, w))
        self.assertFalse(tc.needs_work({"audioLanguages": "fre/ita", "subtitles": "fre"}, w))

    def test_estimate(self):
        mi = info(audio(1, "eng", default=True), audio(2, "spa"), sub(3, "fre"))
        tracks = tc.parse_tracks(mi)
        e = tc.estimate(mi, tc.plan(MKV, tracks, want(), 1), 1_000_000_000)
        self.assertEqual(e["freed_bytes"], 100_020_000)
        self.assertGreater(e["minutes"], 0)

    def test_queue_line_parsed(self):
        self.assertEqual(tc.parse_queue_line("12\t/data/media/x.mkv\n"), ("12", "/data/media/x.mkv"))


class LibraryRun(unittest.TestCase):
    """The night run over made-up files; what handling a file does is given per file."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = pathlib.Path(d.name)
        mi = info(audio(1, "eng", default=True), sub(2, "fre"))
        fakes = {"APPDATA": self.dir, "BACKUP": self.dir / "backup", "STATE": self.dir / "state.json", "REPORTS": self.dir / "reports.jsonl", "ssd_path": lambda p: True, "mkv_info": lambda p: mi,
                 "titles": lambda: {str(f): {"original": "English", "tags": [], "size": 1, "media_info": {"audioLanguages": "eng", "subtitles": "eng/fre"}} for f in self.dir.glob("*.mkv")},
                 "locked": lambda fn, *a: fn(*a), "handle": self.handle}
        for k, v in fakes.items():
            self.addCleanup(setattr, tc, k, getattr(tc, k))
            setattr(tc, k, v)

    def handle(self, path, dry, title=None):
        name = pathlib.Path(path).stem
        self.handled.append(name)
        if self.outcome.get(name):
            raise self.outcome[name]
        return {"path": path, "result": "changed"}

    def night(self, **outcome):
        self.handled, self.outcome = [], outcome
        for name in outcome:
            f = self.dir / f"{name}.mkv"
            if not f.exists():
                f.write_text("x")
        with contextlib.redirect_stdout(io.StringIO()):
            return tc.main(["library"])

    def test_goes_on_after_a_refused_film_and_ends_failed(self):
        self.assertEqual(self.night(a=tc.RemuxError("not verified"), b=None), 1)
        self.assertEqual(self.handled, ["a", "b"])
        self.assertIn("not verified", tc.REPORTS.read_text())

    def test_refused_film_is_left_alone_the_next_night(self):
        self.night(a=tc.RemuxError("not verified"))
        self.assertEqual(self.night(a=tc.RemuxError("not verified")), 0)
        self.assertEqual(self.handled, [])

    def test_refused_film_is_tried_again_once_changed(self):
        self.night(a=tc.RemuxError("not verified"))
        (self.dir / "a.mkv").write_text("another release")
        self.night(a=None)
        self.assertEqual(self.handled, ["a"])

    def test_three_refusals_in_a_row_stop_the_run_and_the_next_goes_past_them(self):
        bad = tc.RemuxError("not verified")
        self.assertEqual(self.night(a=bad, b=bad, c=bad, d=None), 1)
        self.assertEqual(self.handled, ["a", "b", "c"])
        self.assertEqual(self.night(a=bad, b=bad, c=bad, d=None), 0)
        self.assertEqual(self.handled, ["d"])

    def test_refusals_with_a_success_between_do_not_stop_the_run(self):
        bad = tc.RemuxError("not verified")
        self.night(a=bad, b=bad, c=None, d=bad, e=None)
        self.assertEqual(self.handled, ["a", "b", "c", "d", "e"])

    def test_bad_replaced_file_stops_at_once(self):
        self.assertEqual(self.night(a=tc.ReplacedError("written file not verified"), b=None), 1)
        self.assertEqual(self.handled, ["a"])


class ThrowAwayContainers(unittest.TestCase):
    """host.mem-limits fails on any running container without a memory limit: every throw-away container gets a name, memory, swap and cpus."""

    def argv(self, call, *a, **k):
        seen = []

        class R:
            returncode, stdout, stderr = 0, "{}", ""
        orig = tc.subprocess.run
        tc.subprocess.run = lambda cmd, **kw: (seen.append(cmd), R())[1]
        try:
            call(*a, **k)
        finally:
            tc.subprocess.run = orig
        return seen[0]

    def test_ffsubsync_container_named_and_limited(self):
        cmd = self.argv(tc.ffs, "bazarr:1", [], ["/w/ref.npz"])
        self.assertTrue(values(cmd, "--name")[0].startswith(f"track-cleanup-ffsubsync-{os.getpid()}-"))
        self.assertEqual(values(cmd, "--memory"), ["1g"])
        self.assertEqual(values(cmd, "--memory-swap"), ["2g"])
        self.assertEqual(values(cmd, "--cpus"), ["2"])
        self.assertEqual(values(cmd, "--network"), ["none"])
        self.assertIn("--rm", cmd)

    def test_language_detection_container_named_and_limited(self):
        cmd = self.argv(tc.detect, {"e1": "text"})
        self.assertTrue(values(cmd, "--name")[0].startswith(f"track-cleanup-lang-{os.getpid()}-"))
        self.assertEqual(values(cmd, "--memory"), ["512m"])
        self.assertEqual(values(cmd, "--memory-swap"), ["1g"])
        self.assertEqual(values(cmd, "--cpus"), ["2"])

    def test_names_differ_between_calls(self):
        a = values(self.argv(tc.ffs, "i", [], []), "--name")[0]
        b = values(self.argv(tc.ffs, "i", [], []), "--name")[0]
        self.assertNotEqual(a, b)


if __name__ == "__main__":
    unittest.main()
