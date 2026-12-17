#!/usr/bin/env python3
"""Own custom format `Bad: AI upscale` (recyclarr/custom-formats/*/ai-upscale.json, README "Release scoring"): AI-upscaled / frame-interpolated releases are rejected like every other unwanted format.
The pattern is tested on real release names (hits) and on titles that only contain the word "AI" or "A.I." (misses); the format must sit next to `Bad Group: CSWEB` with the same score in every profile, both apps.
Usage: python3 tests/test_ai_upscale.py   (needs python3-yaml)"""
import json
import pathlib
import re
import unittest

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
NAME = "Bad: AI upscale"
HITS = [
    'American Beauty 1999 Open Matte 2160p AI WEB-DL 60FPS H265 SDR DD+ 5.1_Marjenbo',
    'Movie.1999.2160p.AI.60FPS.H265',
    'Movie.1999.Open.Matte.AI',
    'The.Black.Stallion.1979.2160p.Ai-Upscaled.10Bit.HEVC.DTS-HD.MA.2.0-RIFE.4.18-60fps-DirtyHippie',
    'Ip.Man.2008.2160p.AI.Upscaled.BluRay.x265.DTS.5.1.60fps.DirtyHippie',
    'Dune  Part Two (2023) 2160p 4k UHD Rife 60fps AI-Enhanced Dolby True-HD Atmos',
    'The.Avengers.2012.1080P.60Fps.Ai-Remaster.Rife4.18.Dv.Hdr10.Atmos-CAPTCHA',
    'Avatar.Fire.and.Ash.2025.2160p.WEB-DL.AI.RIFE.4.18V2.60fps.DV.P.8.1.HDR10.HEVC.DDP.Atmos.5.RoDubbed.1-HDShare',
    'Armageddon.1998.2160p.Ai-Upscaled.DTS-HD.MA.5.1.MULTI-DirtyHippie.RIFE.4.14.v2-60FPS',
    'Movie.1999.2160p.RIFE.4.18.x265',
    'Mystic.Knights.of.Tir.Na.Nog.S01E50.Banished.1080p.AI.UPSCALE.x265-NEOeclipse',
    'Buffy.the.Vampire.Slayer.S01.1080p.DVDRip.AI.Upscaled.10bit.x265-Buffyverse.REMUXREPACK',
    'Neninthe.2008.1080p.Ai.Upscale.DVDRip.10bit.x265.DD5.1.Esub-Naps',
]
MISSES = [
    'A.I.Artificial.Intelligence.2001.2160p.UHD.BluRay.x265-GRP',
    'A.I. Artificial Intelligence (2001) 1080p BluRay',
    'AI.Artificial.Intelligence.2001.1080p.BluRay.x264',
    'Ai.Weiwei.Never.Sorry.2012.1080p.WEB-DL',
    'Rain.Man.1988.2160p.UHD.BluRay.x265',
    'I.Am.Mother.2019.2160p.WEB-DL',
    'Ex.Machina.2014.2160p.UHD.BluRay.x265-TERMINAL',
    'The.Creator.2023.2160p.UHD.BluRay.x265',
    'Terminator.2.Judgment.Day.1991.2160p.UHD.BluRay.x265.DTS-HD.MA',
    'Rife.1998.1080p.BluRay.x264',
    'Wall-E.2008.2160p.WEB-DL.DDP5.1.Atmos',
    'Maid.in.Manhattan.2002.1080p.BluRay',
]


def pattern(app):
    cf = json.loads((ROOT / "recyclarr" / "custom-formats" / app / "ai-upscale.json").read_text())
    assert cf["name"] == NAME
    return cf["trash_id"], re.compile(cf["specifications"][0]["fields"]["value"], re.I)


class Pattern(unittest.TestCase):
    def test_real_release_names_match(self):
        for app in ("radarr", "sonarr"):
            rx = pattern(app)[1]
            for name in HITS:
                self.assertTrue(rx.search(name), (app, name))

    def test_titles_with_the_word_ai_do_not_match(self):
        for app in ("radarr", "sonarr"):
            rx = pattern(app)[1]
            for name in MISSES:
                self.assertFalse(rx.search(name), (app, name))

    def test_both_apps_use_the_same_pattern_and_own_ids(self):
        (ir, pr), (is_, ps) = pattern("radarr"), pattern("sonarr")
        self.assertEqual(pr.pattern, ps.pattern)
        self.assertNotEqual(ir, is_)


class Scores(unittest.TestCase):
    def test_rejected_wherever_cs_web_is_rejected(self):
        class Loader(yaml.SafeLoader):
            pass
        Loader.add_constructor("!secret", lambda loader, node: "secret")
        cfg = yaml.load((ROOT / "recyclarr" / "recyclarr.yml").read_text(), Loader=Loader)
        for app, inst in (("radarr", "movies"), ("sonarr", "series")):
            ai = pattern(app)[0]
            ref = {}
            for entry in cfg[app][inst]["custom_formats"]:
                comments = entry["trash_ids"]
                for profile in entry["assign_scores_to"]:
                    ref.setdefault(profile["name"], {})
                    if ai in comments:
                        ref[profile["name"]]["ai"] = profile["score"]
                    if any(isinstance(t, str) and t == _csweb(app) for t in comments):
                        ref[profile["name"]]["csweb"] = profile["score"]
            self.assertTrue(any("ai" in v for v in ref.values()), app)
            for name, v in ref.items():
                if "csweb" in v:
                    self.assertEqual(v.get("ai"), v["csweb"], (app, name))
                    self.assertLess(v["ai"], 0)


def _csweb(app):
    return {"radarr": "7816cc84ad649f600d422909b418bb3f", "sonarr": "2173756cc4fd41c03dd13ade2de7dde7"}[app]


if __name__ == "__main__":
    unittest.main()
