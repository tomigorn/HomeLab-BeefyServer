#!/usr/bin/env python3
"""Tests for scripts/retention-guard.py against a fake Radarr/Sonarr/Seerr: a `retention-deleted` title that is monitored or has a file again is reported once and unmonitored (never a file deleted); a Seerr request of the last 24 h removes the tag instead; untagged titles are never touched."""
import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("retention_guard", ROOT / "scripts" / "retention-guard.py")
rg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rg)

NOW = 1_800_000_000
TAG = {"id": 7, "label": "retention-deleted"}


def iso(age_hours):
    return rg.lb.ts(NOW - age_hours * 3600)


class Fake:
    def __init__(self, app, items, history=None):
        self.app, self.items, self.hist, self.calls = app, items, history or {}, []

    def __call__(self, method, path, query=None, body=None):
        self.calls.append((method, path, query, body))
        if path == "/tag":
            return [TAG, {"id": 8, "label": "lang-ru"}]
        if path in ("/movie", "/series"):
            return self.items
        if path in ("/history/movie", "/history/series"):
            return self.hist.get((query or {}).get("movieId") or (query or {}).get("seriesId"), [])
        if method == "PUT":
            return body
        return None

    def writes(self):
        return [c for c in self.calls if c[0] in ("PUT", "POST", "DELETE")]


def movie(i, tags=(7, 8), monitored=False, has_file=False):
    return {"id": i, "title": f"M{i}", "year": 1925, "tmdbId": 1000 + i, "tags": list(tags), "monitored": monitored, "hasFile": has_file}


def req(tmdb, age_hours, who="anna", kind="movie"):
    return {"createdAt": iso(age_hours).replace("Z", ".000Z"), "requestedBy": {"displayName": who}, "media": {"mediaType": kind, "tmdbId": tmdb, "tvdbId": None}}


def seerr(requests):
    return lambda path: {"pageInfo": {"results": len(requests)}, "results": requests}


class Run(unittest.TestCase):
    def go(self, items, requests=(), history=None, state=None, dry=False):
        radarr = Fake("radarr", items, history)
        sonarr = Fake("sonarr", [])
        sent = []
        st = state if state is not None else {"seen": {}}
        lines = rg.run({"radarr": radarr, "sonarr": sonarr}, seerr(list(requests)), st, NOW, lambda t: sent.append(t) or True, dry=dry)
        return radarr, sent, st, lines

    def test_tagged_monitored_without_request_is_reported_unmonitored_and_reported_once(self):
        hist = {1: [{"date": iso(2), "eventType": "grabbed", "sourceTitle": "M1.1925.1080p", "data": {"releaseSource": "UserInvokedSearch", "downloadClient": "qBit"}}]}
        radarr, sent, st, _ = self.go([movie(1, monitored=True)], history=hist)
        self.assertEqual(len(sent), 1)
        for needle in ("M1", "monitored", "grabbed", "UserInvokedSearch", "qBit", "no request"):
            self.assertIn(needle, sent[0])
        w = radarr.writes()
        self.assertEqual([(c[0], c[1]) for c in w], [("PUT", "/movie/1")])
        self.assertFalse(w[0][3]["monitored"])
        self.assertEqual(w[0][3]["tags"], [7, 8])
        again, sent2, _, _ = self.go([movie(1, monitored=False)], state=st)
        self.assertEqual((sent2, again.writes()), ([], []))

    def test_request_in_last_24h_removes_the_tag_and_changes_nothing_else(self):
        radarr, sent, _, _ = self.go([movie(2, monitored=True, has_file=True)], requests=[req(1002, 3, "anna")])
        self.assertEqual(len(sent), 1)
        self.assertIn("anna", sent[0])
        w = radarr.writes()
        self.assertEqual(len(w), 1)
        self.assertEqual(w[0][3]["tags"], [8])
        self.assertTrue(w[0][3]["monitored"])

    def test_old_request_does_not_count_and_is_listed(self):
        radarr, sent, _, _ = self.go([movie(3, monitored=True)], requests=[req(1003, 30 * 24, "bob")])
        self.assertEqual(len(sent), 1)
        self.assertIn("bob", sent[0])
        self.assertFalse(radarr.writes()[0][3]["monitored"])
        self.assertEqual(radarr.writes()[0][3]["tags"], [7, 8])

    def test_tagged_with_file_unmonitored_is_reported_and_nothing_deleted(self):
        radarr, sent, _, _ = self.go([movie(4, monitored=False, has_file=True)])
        self.assertEqual(len(sent), 1)
        self.assertIn("file", sent[0])
        self.assertEqual(radarr.writes(), [])

    def test_untagged_monitored_is_untouched(self):
        radarr, sent, _, _ = self.go([movie(5, tags=(8,), monitored=True, has_file=True)])
        self.assertEqual((sent, radarr.writes()), ([], []))

    def test_tagged_unmonitored_without_file_is_quiet_and_no_history_asked(self):
        radarr, sent, _, _ = self.go([movie(6)])
        self.assertEqual((sent, radarr.writes()), ([], []))
        self.assertFalse([c for c in radarr.calls if c[1].startswith("/history")])

    def test_state_clears_when_clean_so_a_return_is_reported_again(self):
        _, sent, st, _ = self.go([movie(7, monitored=True)])
        self.assertEqual(len(sent), 1)
        self.go([movie(7)], state=st)
        self.assertEqual(st["seen"], {})
        _, sent3, _, _ = self.go([movie(7, monitored=True)], state=st)
        self.assertEqual(len(sent3), 1)

    def test_failed_send_is_retried_next_run(self):
        radarr = Fake("radarr", [movie(8, monitored=True)])
        st = {"seen": {}}
        rg.run({"radarr": radarr, "sonarr": Fake("sonarr", [])}, seerr([]), st, NOW, lambda t: False)
        self.assertEqual(st["seen"], {})

    def test_dry_run_writes_and_sends_nothing(self):
        radarr, sent, st, lines = self.go([movie(9, monitored=True)], dry=True)
        self.assertEqual((sent, radarr.writes(), st["seen"]), ([], [], {}))
        self.assertTrue(lines)

    def test_series_matched_by_tvdb_id(self):
        sonarr = Fake("sonarr", [{"id": 3, "title": "S3", "year": 1999, "tvdbId": 555, "tmdbId": 0, "tags": [7], "monitored": True, "statistics": {"episodeFileCount": 0}}])
        sent = []
        rg.run({"radarr": Fake("radarr", []), "sonarr": sonarr}, seerr([req(9, 1, "carl", "tv") | {"media": {"mediaType": "tv", "tmdbId": 9, "tvdbId": 555}}]), {"seen": {}}, NOW, lambda t: sent.append(t) or True)
        self.assertEqual(sonarr.writes()[0][3]["tags"], [])
        self.assertTrue(sonarr.writes()[0][3]["monitored"])
        self.assertIn("carl", sent[0])


if __name__ == "__main__":
    unittest.main()
