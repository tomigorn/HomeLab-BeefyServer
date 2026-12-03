#!/usr/bin/env python3
"""Tests for beefy-promoter's decision logic.

The promotion itself is tier-move's job and is covered by test-tier-move. What is
tested here is everything around it: is this title actually cold, should it be
promoted again, and can a network caller make this service do something stupid.

The path tests matter most. /promote is reachable from the LAN and its argument is
handed to a tool that deletes files, so a traversal that escapes the pool would be
the worst bug in this repo.

Run: ./test_beefy_promoter.py
"""
import importlib.util
import os
import shutil
import sys
import tempfile
import time
import unittest


def load(hot, cold, **env):
    os.environ.update({"HOT": hot, "COLD": cold, "POOL": "/srv/video",
                       "DRY_RUN": "1", "TIER_MOVE": "/bin/true", "HOLD_CMD": "/bin/true"})
    os.environ.update(env)
    spec = importlib.util.spec_from_file_location(
        "bp", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "beefy_promoter.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def touch(branch, rel):
    path = os.path.join(branch, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").close()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.hot = os.path.join(self.tmp, "hot")
        self.cold = os.path.join(self.tmp, "cold")
        touch(self.hot, "media/movies/HotFilm/HotFilm.mkv")
        touch(self.cold, "media/movies/ColdFilm/ColdFilm.mkv")
        self.m = load(self.hot, self.cold)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestPathSafety(Base):
    """A network caller must not be able to point this outside the pool."""

    def test_rejects_traversal(self):
        for bad in ("../../etc/passwd", "media/../../etc", "media/movies/../../..",
                    "/etc/passwd", "media/./movies", "", None, 42,
                    "media/movies/x\x00y"):
            self.assertIsNone(self.m.safe_relpath(bad), f"accepted {bad!r}")

    def test_rejects_outside_media_subdir(self):
        # torrents/ is seeding and usenet/ is mid-import; neither may be promoted.
        self.assertIsNone(self.m.safe_relpath("torrents/movies/X"))
        self.assertIsNone(self.m.safe_relpath("usenet/complete/movies/X"))

    def test_accepts_and_normalises_good_paths(self):
        self.assertEqual(self.m.safe_relpath("media/movies/Dune"), "media/movies/Dune")
        self.assertEqual(self.m.safe_relpath("/srv/video/media/movies/Dune"),
                         "media/movies/Dune")
        self.assertEqual(self.m.safe_relpath("media/movies/Dune/"), "media/movies/Dune")


class TestTierDetection(Base):
    def test_identifies_each_branch(self):
        self.assertEqual(self.m.tier_of("media/movies/HotFilm"), "hot")
        self.assertEqual(self.m.tier_of("media/movies/ColdFilm"), "cold")
        self.assertIsNone(self.m.tier_of("media/movies/Nonexistent"))

    def test_second_hot_branch_counts_as_hot(self):
        hot2 = os.path.join(self.tmp, "hot2")
        touch(hot2, "media/movies/Hot2Film/Hot2Film.mp4")
        m = load(self.hot + " " + hot2, self.cold)
        self.assertEqual(m.tier_of("media/movies/Hot2Film"), "hot")
        self.assertEqual(m.tier_of("media/movies/HotFilm"), "hot")
        self.assertIsNone(m.tier_of("media/movies/Nonexistent"))

    def test_judged_by_the_video_files_not_the_folder(self):
        # the mover leaves sidecars on the SSD after a demote: the season folder exists on both disks
        season = "media/tv/Show/Season 02"
        touch(self.hot, season + "/Show S02E01.en.srt")
        touch(self.hot, season + "/Show S02E01.nfo")
        touch(self.cold, season + "/Show S02E01.mkv")
        self.assertEqual(self.m.tier_of(season), "cold")
        ok, reason = self.m.PROMOTER.submit(season)
        self.assertEqual((ok, reason), (True, "queued"))

    def test_one_video_only_on_the_hdd_makes_a_season_cold(self):
        season = "media/tv/Show/Season 03"
        touch(self.hot, season + "/Show S03E01.mkv")
        touch(self.cold, season + "/Show S03E02.m4v")
        self.assertEqual(self.m.tier_of(season), "cold")

    def test_all_videos_on_an_ssd_is_hot_whatever_the_hdd_holds(self):
        season = "media/tv/Show/Season 04"
        touch(self.hot, season + "/Show S04E01.mkv")
        touch(self.cold, season + "/Show S04E01.nfo")
        self.assertEqual(self.m.tier_of(season), "hot")
        self.assertEqual(self.m.PROMOTER.submit(season), (False, "already hot"))

    def test_phone_versions_on_the_hdd_do_not_make_a_season_cold(self):
        # Movie-Downloads README "Phone versions": kept on the HDD on purpose
        season = "media/tv/Knight/Season 01"
        touch(self.hot, season + "/Knight - S01E01 - The Hedge Knight [WEBDL-2160p].mkv")
        touch(self.cold, season + "/Knight (2026) - S01E01 - Phone 1080p.mkv")
        touch(self.cold, "media/movies/Film (2020)/Film (2020) - Phone 720p.mp4")
        touch(self.hot, "media/movies/Film (2020)/Film (2020).mkv")
        self.assertEqual(self.m.tier_of(season), "hot")
        self.assertEqual(self.m.tier_of("media/movies/Film (2020)"), "hot")
        self.assertEqual(self.m.PROMOTER.submit(season), (False, "already hot"))

    def test_sidecars_only_or_dot_files_are_no_videos(self):
        touch(self.cold, "media/tv/Empty/Season 01/x.nfo")
        touch(self.cold, "media/tv/Empty/Season 01/.part.mkv")
        self.assertIsNone(self.m.tier_of("media/tv/Empty/Season 01"))


class TestSubmitPolicy(Base):
    def test_cold_title_is_queued(self):
        ok, reason = self.m.PROMOTER.submit("media/movies/ColdFilm")
        self.assertTrue(ok)
        self.assertEqual(reason, "queued")

    def test_already_hot_is_refused(self):
        # The whole point is avoiding pointless QVO writes.
        ok, reason = self.m.PROMOTER.submit("media/movies/HotFilm")
        self.assertFalse(ok)
        self.assertEqual(reason, "already hot")

    def test_missing_is_refused(self):
        ok, reason = self.m.PROMOTER.submit("media/movies/Nope")
        self.assertFalse(ok)
        self.assertIn("not found", reason)

    def test_duplicate_submit_is_refused(self):
        self.m.PROMOTER.submit("media/movies/ColdFilm")
        ok, reason = self.m.PROMOTER.submit("media/movies/ColdFilm")
        self.assertFalse(ok)
        self.assertEqual(reason, "already queued")

    def test_recently_promoted_is_deduped(self):
        # A detail page gets opened repeatedly; one user action can fire several
        # webhooks. Promoting twice is wasted write endurance.
        self.m.PROMOTER.done_at["media/movies/ColdFilm"] = time.time()
        ok, reason = self.m.PROMOTER.submit("media/movies/ColdFilm")
        self.assertFalse(ok)
        self.assertIn("promoted", reason)

    def test_dedupe_expires(self):
        self.m.PROMOTER.done_at["media/movies/ColdFilm"] = time.time() - 99999
        ok, _ = self.m.PROMOTER.submit("media/movies/ColdFilm")
        self.assertTrue(ok)

    def test_rate_limit_stops_a_browsing_spree(self):
        now = time.time()
        for i in range(self.m.MAX_PER_HOUR):
            self.m.PROMOTER.recent.append((now, f"media/movies/X{i}", "promoted"))
        ok, reason = self.m.PROMOTER.submit("media/movies/ColdFilm")
        self.assertFalse(ok)
        self.assertIn("rate limited", reason)

    def test_rate_limit_only_counts_the_last_hour(self):
        old = time.time() - 7200
        for i in range(self.m.MAX_PER_HOUR * 2):
            self.m.PROMOTER.recent.append((old, f"media/movies/X{i}", "promoted"))
        ok, _ = self.m.PROMOTER.submit("media/movies/ColdFilm")
        self.assertTrue(ok)

    def test_refusals_do_not_count_toward_the_rate_limit(self):
        now = time.time()
        for i in range(self.m.MAX_PER_HOUR * 2):
            self.m.PROMOTER.recent.append((now, f"media/movies/X{i}", "refused"))
        ok, _ = self.m.PROMOTER.submit("media/movies/ColdFilm")
        self.assertTrue(ok)


class FakeHold:
    def __init__(self):
        self.events = []

    def on(self):
        self.events.append("on")

    def off(self):
        self.events.append("off")


def drained(p, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        with p.lock:
            if not p.q and p.inflight is None and not p.held:
                return True
        time.sleep(0.02)
    return False


class TestKeepAwakeHold(Base):
    """While a copy is queued or running the promoter holds beefy awake (own hold `promoter`, never the shared file)."""

    def test_hold_on_while_copying_released_when_the_queue_is_empty(self):
        hold = FakeHold()
        p = self.m.Promoter(hold)
        self.assertEqual(p.submit("media/movies/ColdFilm"), (True, "queued"))
        self.assertTrue(drained(p))
        self.assertEqual(hold.events, ["on", "off"])

    def test_released_when_a_copy_fails(self):
        hold = FakeHold()
        p = self.m.Promoter(hold)

        def boom(rel):
            raise RuntimeError("tier-move exploded")
        p._promote = boom
        p.submit("media/movies/ColdFilm")
        self.assertTrue(drained(p))
        self.assertEqual(hold.events, ["on", "off"])
        self.assertEqual(p.recent[-1][1:], ("media/movies/ColdFilm", "error"))

    def test_a_refused_request_takes_no_hold(self):
        hold = FakeHold()
        p = self.m.Promoter(hold)
        p.submit("media/movies/HotFilm")
        time.sleep(0.1)
        self.assertEqual(hold.events, [])

    def test_released_on_exit(self):
        hold = FakeHold()
        p = self.m.Promoter(hold)
        p.held = True
        p.release()
        self.assertEqual(hold.events, ["off"])

    def test_hold_command_names_its_own_holder(self):
        log = os.path.join(self.tmp, "calls")
        fake = os.path.join(self.tmp, "keep-awake")
        with open(fake, "w") as f:
            f.write(f'#!/bin/sh\necho "$@" >> "{log}"\n')
        os.chmod(fake, 0o755)
        h = self.m.Hold(fake, "promoter")
        h.on()
        h.off()
        with open(log) as f:
            self.assertEqual(f.read().splitlines(), ["on promoter", "off promoter"])
        with self.assertRaises(ValueError):
            self.m.Hold(fake, "")

    def test_a_failing_hold_command_never_stops_a_copy(self):
        h = self.m.Hold(os.path.join(self.tmp, "missing"), "promoter")
        h.on()
        h.off()


class TestJellyfinPayload(Base):
    """Jellyfin reports CONTAINER paths; the pool is mounted at /media there."""

    def test_explicit_path_wins(self):
        self.assertEqual(self.m.extract_path({"path": "media/movies/Dune"}),
                         "media/movies/Dune")

    def test_container_path_is_rewritten_and_folder_taken(self):
        got = self.m.extract_path({"Path": "/media/movies/Dune/Dune.mkv"})
        self.assertEqual(got, "media/movies/Dune")

    def test_folder_payload_kept_as_is(self):
        self.assertEqual(self.m.extract_path({"Path": "/media/movies/Dune"}),
                         "media/movies/Dune")

    def test_unusable_payload(self):
        self.assertIsNone(self.m.extract_path({"Name": "Dune"}))
        self.assertIsNone(self.m.extract_path("not a dict"))

    def test_end_to_end_rejects_hostile_jellyfin_payload(self):
        raw = self.m.extract_path({"Path": "/media/../../../etc/shadow"})
        self.assertIsNone(self.m.safe_relpath(raw) if raw else None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
