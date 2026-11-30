import base64
import datetime
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import re
import tempfile
import unittest
import urllib.error
import urllib.parse

from PIL import Image

_spec = importlib.util.spec_from_file_location("trending", pathlib.Path(__file__).with_name("trending.py"))
tr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tr)

import trending_model as tm  # noqa: E402

NOW = datetime.datetime(2026, 10, 29, 12, 0, tzinfo=datetime.timezone.utc)
LIB = "lib0"
SHOWS = "shows0"
ADMIN = "ad000000000000000000000000000000"
USER = "a1000000000000000000000000000000"
INJ = "inj0"


def jpeg(color=(10, 20, 30)):
    out = io.BytesIO()
    Image.new("RGB", (40, 60), color).save(out, "JPEG")
    return out.getvalue()


def entry(tid, rank, title, found=True, x=True, d=None):
    return {"k": "movie", "id": tid, "r": rank, "d": d or f"d{tid}", "f": "1080p" if found else None, "x": f"x{tid}" if x and found else None,
            "o": False, "u": False, "s": None, "t": {"en": title, "de": title}, "y": 2026, "p": {"en": f"/p{tid}.jpg"}}


def show(tid, rank, title, found=True):
    return {**entry(tid, rank, title, found), "k": "tv", "s": 1}


def feeds(updated=None):
    stamp = (updated or NOW).astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
    lists = {"updated": stamp, "home": {"movies": [entry(1, 1, "Alpha"), entry(2, 2, "Beta", found=False), entry(9, 3, "Owned")], "shows": [show(7, 1, "Delta"), show(8, 2, "Epsilon", found=False)]},
             "rows": [{"id": "service-8-movie", "kind": "movie", "name": {"en": "Netflix"}, "logo": "/logo8.png", "items": [entry(2, 1, "Beta", found=False), entry(1, 2, "Alpha")]}]}
    coming = {"updated": stamp, "items": [{"d": "c5", "date": "2026-11-04", "kind": "movie", "pop": 1.0, "ref": "movie/5", "tmdb": 5}]}
    details = {"updated": stamp, "entries": {f"d{i}": {"t": {"en": t}, "p": {"en": f"/p{i}.jpg"}, "b": f"/b{i}.jpg", "ref": f"movie/{i}", "y": 2026, "o": {"en": f"Plot {t}"}}
                                            for i, t in ((1, "Alpha"), (2, "Beta"), (7, "Delta"), (8, "Epsilon"))}}
    comingd = {"updated": stamp, "entries": {"c5": {"t": {"en": "Gamma"}, "p": {"en": "/p5.jpg"}, "ref": "movie/5", "y": 2026}}}
    return lists, coming, details, comingd


def sid(*parts):
    return hashlib.md5("|".join(parts).encode()).hexdigest()


class PlainFs:
    def mkdir(self, path):
        path.mkdir()

    def write(self, path, data):
        path.write_bytes(data)

    def remove(self, path):
        path.unlink()


class FakeIo:
    def __init__(self, paths):
        self.paths = paths
        self.calls = []
        self.media = []
        self.library = []
        self.owned = [{"Id": "real9", "Type": "Movie", "ProviderIds": {"Tmdb": "9"}, "Path": "/media/movies/Owned (2026)/Owned.mkv", "ParentId": "movies"}]
        self.sets = {"hp": {"Id": "hp", "Name": "Harry Potter Collection", "Tags": [], "DisplayOrder": "PremiereDate", "LockData": False, "children": ["real9"]}}
        self.injector = {"CustomJavaScripts": [{"Name": "Other", "Script": "x", "Enabled": True, "RequiresAuthentication": True}]}
        self.images = {}
        self.n = 0
        self.fail = set()
        self.on_seerr = None
        self.seerr_calls = 0
        self.shows_id = SHOWS
        self.tv = []
        self.primary = {"real9": jpeg((200, 100, 50))}
        self.tags = {"real9": "tag0"}
        self.uploads = 0

    def scan(self):
        self.scan_movies()
        self.scan_shows()

    def scan_shows(self):
        items = []
        for d in sorted(self.paths.shows.iterdir()):
            if d.is_symlink() or not d.is_dir():
                continue
            nfo = (d / "tvshow.nfo").read_text() if (d / "tvshow.nfo").exists() else ""
            m = re.search(r"<sorttitle>(.*?)</sorttitle>", nfo)
            words = [w for w in (m.group(1) if m else d.name).casefold().replace("-", "").split() if w not in ("the", "a", "an")]
            path = f"{tr.JF_SHOWS}/{d.name}"
            series = {"Id": sid(path), "Type": "Series", "Name": d.name, "Path": path, "ParentId": SHOWS, "ProviderIds": {},
                      "SortName": re.sub(r"\d+", lambda n: n.group().zfill(10), " ".join(words))}
            items.append(series)
            for f in sorted(d.rglob("*.mp4")):
                ep = f"{path}/{f.relative_to(d).as_posix()}"
                items.append({"Id": sid(ep), "Type": "Episode", "Name": f.stem, "Path": ep, "SeriesId": series["Id"], "SeasonId": sid(path, "season"), "ParentId": sid(path, "season"), "RunTimeTicks": 120000000, "ProviderIds": {}})
        self.tv = items

    def scan_movies(self):
        items = []
        for d in sorted(self.paths.library.iterdir()):
            if d.is_symlink() or not d.is_dir():
                continue
            files = sorted(f.name for f in d.iterdir() if f.suffix == ".mp4")
            if not files:
                continue
            nfo = (d / "movie.nfo").read_text() if (d / "movie.nfo").exists() else ""
            m = re.search(r"<sorttitle>(.*?)</sorttitle>", nfo)
            words = [w for w in (m.group(1) if m else d.name).casefold().replace("-", "").split() if w not in ("the", "a", "an")]
            sort = re.sub(r"\d+", lambda n: n.group().zfill(10), " ".join(words))
            base = f"{tr.JF_PATH}/{d.name}/"
            items.append({"Id": sid(base + files[0]), "Type": "Movie", "Name": d.name, "Path": base + files[0], "ParentId": LIB, "SortName": sort,
                          "RunTimeTicks": 100000000, "ProviderIds": {}, "MediaSources": [{"Id": sid(base + f), "Path": base + f, "Name": f} for f in files]})
        self.library = items

    def jf(self, method, path, body=None):
        self.calls.append((method, path))
        for pattern in self.fail:
            if re.fullmatch(pattern, f"{method} {path}"):
                raise urllib.error.HTTPError(path, 500, "boom", {}, None)
        u = urllib.parse.urlsplit(path)
        q = dict(urllib.parse.parse_qsl(u.query))
        p = u.path
        if p == "/Items" and "Ids" in q:
            return {"Items": [{"Id": i, "Name": i, "ImageTags": {"Primary": self.tags[i]} if i in self.primary else {}} for i in q["Ids"].split(",") if i in self.tags]}
        m = re.fullmatch(r"/Items/(\w+)/Images/Primary", p)
        if m and method == "DELETE":
            self.primary.pop(m.group(1), None)
            self.tags[m.group(1)] = None
            return None
        if p == "/Library/VirtualFolders":
            return [{"Name": "Movies", "ItemId": "movies"}, {"Name": tm.LIBRARY, "ItemId": LIB}, {"Name": tm.SHOWS_LIBRARY, **({"ItemId": self.shows_id} if self.shows_id else {})}]
        if p == "/Users":
            return [{"Id": USER, "Policy": {"IsAdministrator": False}}, {"Id": ADMIN, "Policy": {"IsAdministrator": True}}]
        if p == "/Plugins":
            return [{"Name": "JavaScript Injector", "Id": INJ}]
        if p == f"/Plugins/{INJ}/Configuration":
            if method == "GET":
                return json.loads(json.dumps(self.injector))
            self.injector = body
            return None
        if p == f"/Items/{LIB}/Refresh":
            self.scan_movies()
            return None
        if p == f"/Items/{SHOWS}/Refresh":
            self.scan_shows()
            return None
        if re.fullmatch(r"/Items/\w+/Refresh", p):
            return None
        if p == "/Items" and q.get("Recursive") == "true" and q.get("IncludeItemTypes") != "BoxSet":
            assert q.get("CollapseBoxSetItems") == "false", path
        if p == "/Items" and q.get("IncludeItemTypes") == "BoxSet":
            return {"Items": [{k: v for k, v in s.items() if k != "children"} for s in self.sets.values()]}
        if p == "/Items" and q.get("ParentId") == LIB:
            return {"Items": json.loads(json.dumps(self.library))}
        if p == "/Items" and q.get("ParentId") == SHOWS:
            assert q.get("IncludeItemTypes") == "Series,Episode", path
            return {"Items": json.loads(json.dumps(self.tv))}
        if p == "/Items" and q.get("ParentId") in self.sets:
            return {"Items": [{"Id": i} for i in self.sets[q["ParentId"]]["children"]]}
        if p == "/Items" and q.get("IncludeItemTypes") == "Movie,Series":
            return {"Items": self.owned + json.loads(json.dumps(self.library + [i for i in self.tv if i["Type"] == "Series"]))}
        if p == "/Collections" and method == "POST":
            self.n += 1
            new = f"5e7{self.n:029x}"
            self.sets[new] = {"Id": new, "Name": q["name"], "Tags": [], "DisplayOrder": "PremiereDate", "LockData": False, "children": [i for i in q.get("ids", "").split(",") if i]}
            return {"Id": new}
        m = re.fullmatch(r"/Collections/(\w+)/Items", p)
        if m:
            ids = q["ids"].split(",")
            ch = self.sets[m.group(1)]["children"]
            if method == "POST":
                ch.extend(i for i in ids if i not in ch)
            else:
                ch[:] = [i for i in ch if i not in ids]
            return None
        m = re.fullmatch(r"/Items/(\w+)", p)
        if m and m.group(1) in self.sets:
            s = self.sets[m.group(1)]
            if method == "GET":
                return {k: v for k, v in s.items() if k != "children"} | {"Overview": s.get("Overview")}
            if method == "DELETE":
                del self.sets[m.group(1)]
                return None
            s.update({k: v for k, v in body.items() if k in ("Name", "Tags", "ForcedSortName", "DisplayOrder", "LockData", "Overview")})
            return None
        if m and method == "GET":
            raise urllib.error.HTTPError(path, 404, "not found", {}, None)
        raise AssertionError(f"unexpected {method} {path}")

    def jf_raw(self, method, path, data, content_type):
        self.calls.append((method, path))
        m = re.fullmatch(r"/Items/(\w+)/Images/Primary", path)
        if m and m.group(1) in self.tags:
            i = m.group(1)
            if method == "GET":
                if i not in self.primary:
                    raise urllib.error.HTTPError(path, 404, "not found", {}, None)
                return self.primary[i]
            self.primary[i] = base64.b64decode(data)
            self.uploads += 1
            self.tags[i] = f"up{self.uploads}"
            return b""
        m = re.fullmatch(r"/Items/(\w+)/Images/(Primary|Thumb)", path)
        if m and method == "GET":
            name = "poster.jpg" if m.group(2) == "Primary" else "landscape.jpg"
            for i in self.library + [x for x in self.tv if x["Type"] == "Series"]:
                if i["Id"] == m.group(1):
                    root, rel = (self.paths.shows, i["Path"][len(tr.JF_SHOWS) + 1:]) if i["Type"] == "Series" else (self.paths.library, i["Path"][len(tr.JF_PATH) + 1:].split("/")[0])
                    f = root / rel / name
                    if not f.is_file():
                        raise urllib.error.HTTPError(path, 404, "not found", {}, None)
                    return f.read_bytes()
        self.images[path] = data
        return b""

    def seerr_media(self):
        self.seerr_calls += 1
        if self.on_seerr:
            self.on_seerr(self.seerr_calls)
        return self.media

    def fetch(self, url):
        h = hashlib.md5(url.encode()).digest()
        return jpeg((h[0], h[1], h[2]))

    def injector_lock(self):
        import contextlib
        return contextlib.nullcontext()

    def order_fs(self):
        return PlainFs()

    def sleep(self, s):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        self.paths = tr.Paths(feeds=root / "feeds", root=root / "trending", state=root / "state" / "trending.json", lock=root / "state" / "trending.lock",
                              request_state=root / "request-state.json", signal=root / "signal" / "requested",
                              moonfin=root / "Moonfin" / "collections", order_state=root / "state" / "order.json")
        (root / "Moonfin").mkdir()
        for d in ("library", "shows", "clips", "cache", "originals"):
            (self.paths.root / d).mkdir(parents=True)
        self.paths.feeds.mkdir()
        for c in tm.CLIPS:
            (self.paths.clips / f"{c}.mp4").write_bytes(c.encode() * 10)
        self.write_feeds(*feeds())
        self.paths.request_state.write_text(json.dumps({"updated": NOW.isoformat(), "canWait": []}))
        self.io = FakeIo(self.paths)

    def tearDown(self):
        self.tmp.cleanup()

    def write_feeds(self, lists, coming, details, comingd):
        for name, data in (("lists.json", lists), ("coming-list.json", coming), ("details.json", details), ("coming.json", comingd)):
            (self.paths.feeds / name).write_text(json.dumps(data))

    def run_sync(self, *argv):
        self.io.calls = []
        out = io.StringIO()
        rc = tr.main(list(argv), io=self.io, paths=self.paths, now=NOW, out=out)
        self.out = out.getvalue()
        return rc

    def folder(self, title):
        return self.paths.library / f"{title} (2026)"

    def writes(self):
        return [c for c in self.io.calls if c[0] != "GET"]

    def item(self, title):
        return next(i for i in self.io.library if i["Name"] == f"{title} (2026)")

    def show_dir(self, title):
        return self.paths.shows / f"{title} (2026)"

    def series(self, title):
        return next(i for i in self.io.tv if i["Type"] == "Series" and i["Name"] == f"{title} (2026)")

    def episodes(self, title):
        s = self.series(title)
        return {i["Path"].rsplit("/", 1)[1]: i["Id"] for i in self.io.tv if i.get("SeriesId") == s["Id"]}


class Desired(unittest.TestCase):
    class NoImages:
        def get(self, size, path):
            return None

    def test_coming_soon_poster_carries_its_date_until_the_day_passed(self):
        coming = {"items": [{"d": "c5", "date": "2026-11-04", "kind": "tv", "ref": "tv/5", "tmdb": 5, "s": 1, "e": 5}]}
        p = tm.plan({"home": {"movies": [], "shows": []}, "rows": []}, coming, {"c5": {"t": {"en": "Gamma"}, "ref": "tv/5"}}, {}, {})
        ph = next(iter(p.placeholders.values()))
        self.assertEqual(tr.desired(ph, self.NoImages(), {}, datetime.date(2026, 10, 30))["poster.jpg"], tr.art.poster(None, ph.badge, "Gamma", [], "Wed 4 Nov · S01E05", placeholder=True))
        self.assertEqual(tr.desired(ph, self.NoImages(), {}, datetime.date(2026, 11, 5))["poster.jpg"], tr.art.poster(None, ph.badge, "Gamma", [], placeholder=True))

    def test_poster_carries_the_rank_and_unranked_posters_are_unchanged(self):
        lists = {"home": {"movies": [entry(1, 4, "Ranked")], "shows": []},
                 "rows": [{"id": "service-8-movie", "kind": "movie", "type": "service", "name": {"en": "Netflix", "de": "Netflix"}, "logo": None, "items": [entry(2, 1, "Plain")]}]}
        p = tm.plan(lists, {"items": []}, {}, {}, {})
        by = {ph.title: ph for ph in p.placeholders.values()}
        ranked, plain = by["Ranked"], by["Plain"]
        logos = {"home-movies": None, "service-8-movie": None}
        self.assertEqual(tr.desired(ranked, self.NoImages(), logos)["poster.jpg"], tr.art.poster(None, ranked.badge, "Ranked", [("home-movies", 4, None)], placeholder=True))
        self.assertNotEqual(tr.desired(ranked, self.NoImages(), logos)["poster.jpg"], tr.art.poster(None, ranked.badge, "Ranked", placeholder=True))
        self.assertEqual(tr.desired(plain, self.NoImages(), logos)["poster.jpg"], tr.art.poster(None, plain.badge, "Plain", [("service-8-movie", 1, None)], placeholder=True))
        self.assertIs(tr.desired(plain, self.NoImages(), {"service-8-movie": tr.Images.FAILED})["poster.jpg"], tr.KEEP)

    def test_every_placeholder_poster_and_thumb_carry_the_band(self):
        lists = {"home": {"movies": [entry(1, 4, "Found"), entry(2, 5, "None", found=False)], "shows": [show(3, 1, "Show")]}, "rows": []}
        coming = {"items": [{"d": "c5", "date": "2026-11-04", "kind": "movie", "ref": "movie/5", "tmdb": 5}]}
        p = tm.plan(lists, coming, {"c5": {"t": {"en": "Coming"}, "ref": "movie/5"}}, {}, {})
        self.assertEqual(len(p.placeholders), 4)
        for ph in p.placeholders.values():
            out = tr.desired(ph, self.NoImages(), {"home-movies": None, "home-shows": None}, datetime.date(2026, 10, 30))
            self.assertTrue(tr.art.has_band(out["poster.jpg"]), ph.title)
            self.assertTrue(tr.art.has_band(out["landscape.jpg"]), ph.title)

    def test_placeholder_poster_is_drawn_from_tmdb_primary_of_the_english_answer(self):
        class Seen:
            def __init__(self):
                self.asked = []

            def get(self, size, path):
                self.asked.append((size, path))
                return None
        p = tm.plan({"home": {"movies": [entry(1, 1, "Alpha")], "shows": []}, "rows": []}, {"items": []}, {"d1": {"t": {"en": "Alpha"}, "p": {"en": "/primary.jpg", "de": "/german.jpg"}, "ref": "movie/1"}}, {}, {})
        seen = Seen()
        tr.desired(next(iter(p.placeholders.values())), seen, {"home-movies": None})
        self.assertIn(("w780", "/primary.jpg"), seen.asked)
        self.assertNotIn(("w780", "/german.jpg"), seen.asked)

    def test_thumb_from_the_cached_backdrop_and_kept_when_its_download_failed(self):
        class Back:
            def __init__(self, data):
                self.data = data

            def get(self, size, path):
                return self.data if size == "w1280" else None
        p = tm.plan({"home": {"movies": [entry(1, 1, "Alpha")], "shows": []}, "rows": []}, {"items": []}, {"d1": {"t": {"en": "Alpha"}, "b": "/b1.jpg", "ref": "movie/1"}}, {}, {})
        ph = next(iter(p.placeholders.values()))
        back = jpeg((1, 200, 1))
        out = tr.desired(ph, Back(back), {"home-movies": None})
        self.assertEqual(out["landscape.jpg"], tr.art.thumb(back, ph.title))
        self.assertEqual(out["fanart.jpg"], tr.art.fanart(back))
        self.assertFalse(tr.art.has_band(out["fanart.jpg"]))
        self.assertIs(tr.desired(ph, Back(tr.Images.FAILED), {"home-movies": None})["landscape.jpg"], tr.KEEP)


class SyncTest(Base):
    def test_writes_folder_files_and_hardlinks(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        a = self.folder("Alpha")
        for f in ("movie.nfo", "poster.jpg", "fanart.jpg", "landscape.jpg"):
            self.assertTrue((a / f).is_file(), f)
        self.assertIn("<sorttitle>01-01 Alpha</sorttitle>", (a / "movie.nfo").read_text())
        now, night = a / "Alpha (2026) - ⬇ Download movie now.mp4", a / "Alpha (2026) - 🌙 Download movie tonight · lower power cost.mp4"
        self.assertEqual(os.stat(now).st_ino, os.stat(self.paths.clips / "now.mp4").st_ino)
        self.assertEqual(os.stat(night).st_ino, os.stat(self.paths.clips / "night.mp4").st_ino)
        b = self.folder("Beta")
        self.assertEqual([p.name for p in b.glob("*.mp4")], ["Beta (2026).mp4"])
        self.assertEqual(os.stat(b / "Beta (2026).mp4").st_ino, os.stat(self.paths.clips / "unavailable.mp4").st_ino)
        self.assertEqual(os.stat(self.folder("Gamma") / "Gamma (2026).mp4").st_ino, os.stat(self.paths.clips / "coming.mp4").st_ino)
        self.assertFalse((self.paths.library / "Owned (2026)").exists())
        self.assertEqual(oct(os.stat(a / "movie.nfo").st_mode & 0o777), "0o644")
        self.assertNotIn("sort title not applied", self.out)

    def test_placeholder_art_is_drawn_from_the_untouched_cache(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        cache = {f: f.read_bytes() for f in self.paths.cache.iterdir()}
        self.assertTrue(cache)
        self.assertFalse(any(tr.art.has_band(b) for b in cache.values()))
        self.assertTrue(tr.art.has_band((self.folder("Alpha") / "poster.jpg").read_bytes()))
        poster = (self.folder("Alpha") / "poster.jpg").read_bytes()
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual({f: f.read_bytes() for f in self.paths.cache.iterdir()}, cache)
        self.assertEqual((self.folder("Alpha") / "poster.jpg").read_bytes(), poster)

    def test_title_leaving_the_library_becomes_a_banded_placeholder_again(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertFalse((self.paths.library / "Owned (2026)").exists())
        self.io.owned = []
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertTrue(tr.art.has_band((self.paths.library / "Owned (2026)" / "poster.jpg").read_bytes()))
        self.io.owned = [{"Id": "real9", "Type": "Movie", "ProviderIds": {"Tmdb": "9"}, "Path": "/media/movies/Owned (2026)/Owned.mkv", "ParentId": "movies"}]
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertFalse((self.paths.library / "Owned (2026)").exists())
        self.assertFalse(tr.art.has_band(self.io.primary["real9"]))

    def test_second_run_changes_nothing(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        before = {p: p.stat().st_mtime_ns for p in self.paths.library.rglob("*")}
        index = self.paths.index.stat().st_mtime_ns
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.paths.library.rglob("*")}, before)
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.paths.index.stat().st_mtime_ns, index)
        self.assertIn("nothing changed", self.out)

    def test_state_change_relinks_and_refreshes_library(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        self.io.media = [{"mediaType": "movie", "tmdbId": 1, "status": 3, "requests": []}]
        self.assertEqual(self.run_sync(), 0, self.out)
        a = self.folder("Alpha")
        self.assertEqual([p.name for p in a.glob("*.mp4")], ["Alpha (2026).mp4"])
        self.assertEqual(os.stat(a / "Alpha (2026).mp4").st_ino, os.stat(self.paths.clips / "requested.mp4").st_ino)
        self.assertIn(tm.PREFIX["now"], (a / "movie.nfo").read_text())
        refresh = [c for c in self.io.calls if c[0] == "POST" and c[1].startswith(f"/Items/{LIB}/Refresh?Recursive=true")]
        self.assertEqual(len(refresh), 1)

    def test_requested_tonight_and_downloading(self):
        self.paths.request_state.write_text(json.dumps({"updated": NOW.isoformat(), "canWait": ["movie/1"], "queue": {"movie/2": {"state": "downloading"}}}))
        self.io.media = [{"mediaType": "movie", "tmdbId": 1, "status": 3, "requests": []}, {"mediaType": "movie", "tmdbId": 2, "status": 3, "requests": []}]
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertIn(tm.PREFIX["night"], (self.folder("Alpha") / "movie.nfo").read_text())
        self.assertIn(tm.PREFIX["now"], (self.folder("Beta") / "movie.nfo").read_text())

    def test_nfo_only_change_refreshes_item_not_library(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        lists, coming, details, comingd = feeds()
        details["entries"]["d1"]["o"]["en"] = "A new plot"
        self.write_feeds(lists, coming, details, comingd)
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertIn("A new plot", (self.folder("Alpha") / "movie.nfo").read_text())
        posts = [c[1] for c in self.io.calls if c[0] == "POST" and "/Refresh" in c[1]]
        self.assertEqual(posts, [f"/Items/{self.item('Alpha')['Id']}/Refresh?MetadataRefreshMode=FullRefresh&ImageRefreshMode=FullRefresh&ReplaceAllMetadata=true&ReplaceAllImages=true"])

    def test_new_clip_inode_relinks(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        clip = self.paths.clips / "unavailable.mp4"
        new = self.paths.clips / ".new"
        new.write_bytes(b"rebuilt")
        os.replace(new, clip)
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(os.stat(self.folder("Beta") / "Beta (2026).mp4").st_ino, os.stat(clip).st_ino)
        self.assertFalse(any(c[1].startswith(f"/Items/{LIB}/Refresh") for c in self.io.calls))
        self.assertTrue(any(c[1].startswith(f"/Items/{self.item('Beta')['Id']}/Refresh") for c in self.io.calls))

    def test_removes_only_own_folders(self):
        outside = pathlib.Path(self.tmp.name) / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep")
        (self.paths.library / "link").symlink_to(outside, target_is_directory=True)
        old = self.paths.library / "Old (2000)"
        old.mkdir()
        (old / "movie.nfo").write_text("<movie/>")
        (old / "Old (2000).mp4").hardlink_to(self.paths.clips / "coming.mp4")
        clips = {p.name: (p.stat().st_ino, p.read_bytes()) for p in self.paths.clips.iterdir()}
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertFalse(old.exists())
        self.assertTrue((self.paths.library / "link").is_symlink())
        self.assertEqual((outside / "keep.txt").read_text(), "keep")
        self.assertEqual({p.name: (p.stat().st_ino, p.read_bytes()) for p in self.paths.clips.iterdir()}, clips)

    def test_collections_created_tagged_sorted_and_membership_diffed(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        creates = [c[1] for c in self.io.calls if c[0] == "POST" and c[1].startswith("/Collections?")]
        self.assertEqual(len(creates), 4)
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(creates[0]).query))
        self.assertEqual(q["name"], "Top Switzerland · Movies")
        self.assertEqual(q["isLocked"], "true")
        self.assertEqual(q["ids"].split(","), [self.item("Alpha")["Id"], self.item("Beta")["Id"], "real9"])
        specs = tm.collection_specs(json.loads((self.paths.feeds / "lists.json").read_text()))
        tagged = {s["Name"]: s for s in self.io.sets.values() if tm.TAG in s["Tags"]}
        self.assertEqual(sorted(tagged), sorted(s["name"] for s in specs))
        for spec in specs:
            s = tagged[spec["name"]]
            ranked = bool(spec.get("ordered"))
            self.assertEqual((s["ForcedSortName"], s["DisplayOrder"], s["LockData"]), (spec["sort"], "Default" if ranked else "SortName", True))
            self.assertIn(f"/Items/{s['Id']}/Images/Primary", self.io.images)
            self.assertIn(f"/Items/{s['Id']}/Images/Backdrop/0", self.io.images)
        hp = self.io.sets["hp"]
        self.assertEqual((hp["Tags"], hp["children"], hp["DisplayOrder"]), ([], ["real9"], "PremiereDate"))
        self.assertFalse(any("/hp" in c[1] or "=hp" in c[1] for c in self.io.calls))

        lists, coming, details, comingd = feeds()
        lists["home"]["movies"] = [entry(1, 1, "Alpha"), entry(9, 2, "Owned"), entry(5, 3, "Gamma")]
        self.write_feeds(lists, coming, details, comingd)
        self.assertEqual(self.run_sync(), 0, self.out)
        home = tagged["Top Switzerland · Movies"]["Id"]
        self.assertFalse(any(c[1].startswith("/Collections?") for c in self.io.calls))
        changes = [c for c in self.io.calls if c[1].startswith(f"/Collections/{home}/Items")]
        self.assertEqual({c[0] for c in changes}, {"POST", "DELETE"})
        self.assertIn(("POST", f"/Collections/{home}/Items?ids={self.item('Gamma')['Id']}"), changes)
        self.assertEqual(self.io.sets[home]["children"], [self.item("Alpha")["Id"], "real9", self.item("Gamma")["Id"]])
        uploads = sorted(c[1] for c in self.io.calls if c[1].startswith("/Items/") and "/Images/" in c[1])
        self.assertEqual(uploads, sorted([f"/Items/{home}/Images/Backdrop/0", f"/Items/{home}/Images/Primary", "/Items/real9/Images/Primary"]))

        self.paths.state.unlink()
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertFalse(any(c[1].startswith("/Collections?") for c in self.io.calls))
        self.assertEqual(len([s for s in self.io.sets.values() if tm.TAG in s["Tags"]]), 4)

    def test_ranked_list_keeps_its_members_when_nothing_is_wanted(self):
        calls = []
        io = type("Io", (), {"jf": lambda self, m, path, body=None: calls.append((m, path)) or {"Items": [{"Id": "a"}, {"Id": "b"}]}})()
        col = tr.Collections(io, {}, ADMIN, None, False, lambda *_: None, lambda: None)
        col.members("s1", [], ordered=True)
        self.assertEqual([c[0] for c in calls], ["GET"])
        self.assertEqual(col.changed, 0)

    def test_hide_entry_lists_library_sets_and_placeholders(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        entry_ = next(s for s in self.io.injector["CustomJavaScripts"] if s["Name"] == "Trending hidden")
        self.assertTrue(entry_["Script"].startswith("window.HssTrendingHide = "))
        hide = json.loads(entry_["Script"][len("window.HssTrendingHide = "):].rstrip().rstrip(";"))
        self.assertEqual(hide["lib"], [LIB, SHOWS])
        self.assertEqual(sorted(hide["sets"]), sorted(s["Id"] for s in self.io.sets.values() if tm.TAG in s["Tags"]))
        self.assertEqual(hide["user"], [])
        self.assertIn(self.item("Alpha")["Id"], hide["items"])
        self.assertNotIn("real9", hide["items"])
        self.assertTrue(any(s["Name"] == "Other" for s in self.io.injector["CustomJavaScripts"]))

    def test_index_maps_primary_and_version_ids_to_mode(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        idx = json.loads(self.paths.index.read_text())
        self.assertEqual(oct(self.paths.index.stat().st_mode & 0o777), "0o644")
        self.assertNotIn("library", idx)
        self.assertNotIn("runtimeTicks", idx)
        a = self.item("Alpha")
        rec = idx["items"][a["Id"]]
        by_name = {ms["Path"].rsplit("/", 1)[1]: ms["Id"] for ms in a["MediaSources"]}
        self.assertEqual(rec["x"], "x1")
        self.assertEqual(rec["t"], "Alpha")
        self.assertEqual(rec["rt"], 100000000)
        self.assertEqual(rec["modes"], {by_name["Alpha (2026) - ⬇ Download movie now.mp4"]: "now", by_name["Alpha (2026) - 🌙 Download movie tonight · lower power cost.mp4"]: "night"})
        for ms in a["MediaSources"]:
            self.assertEqual(idx["items"][ms["Id"]], rec)
        self.assertEqual(idx["items"][self.item("Beta")["Id"]], {"x": None, "t": "Beta", "modes": {}, "rt": 100000000})

    def test_stale_inputs_keep_published_state(self):
        self.write_feeds(*feeds(updated=NOW - datetime.timedelta(days=10)))
        self.assertEqual(self.run_sync(), 1)
        self.assertEqual(list(self.paths.library.iterdir()), [])
        self.assertFalse(self.paths.index.exists())
        self.assertEqual(self.writes(), [])

    def test_dry_run_writes_nothing(self):
        self.assertEqual(self.run_sync("--dry-run"), 0, self.out)
        self.assertEqual(list(self.paths.library.iterdir()), [])
        self.assertEqual(list(self.paths.shows.iterdir()), [])
        self.assertEqual(list(self.paths.cache.iterdir()), [])
        self.assertFalse(self.paths.index.exists())
        self.assertFalse(self.paths.state.exists())
        self.assertEqual(self.writes(), [])
        self.assertIn("would", self.out)

    def test_alternate_version_items_do_not_shadow_the_primary(self):
        base = f"{tr.JF_PATH}/A (2026)/"
        primary = {"Id": "p", "Path": base + "A (2026) - x.mp4", "MediaSources": [{"Id": "p", "Path": base + "A (2026) - x.mp4"}, {"Id": "v", "Path": base + "A (2026) - y.mp4"}]}
        alt = {"Id": "v", "Path": base + "A (2026) - y.mp4", "MediaSources": [{"Id": "v", "Path": base + "A (2026) - y.mp4"}]}
        self.assertEqual(tr.by_folder([primary, alt])["A (2026)"]["Id"], "p")
        self.assertEqual(tr.by_folder([alt, primary])["A (2026)"]["Id"], "p")

    def test_sort_key_matches_jellyfin_sort_names(self):
        self.assertEqual(tr.sort_key("05-04 The Crown"), tr.sort_key("0000000504 crown"))
        self.assertEqual(tr.sort_key("01-01 Animals"), tr.sort_key("0000000101 animals"))
        self.assertEqual(tr.sort_key("12-03 Opération Commando"), tr.sort_key("0000001203 operation commando"))
        self.assertNotEqual(tr.sort_key("01-02 Animals"), tr.sort_key("0000000101 animals"))

    def test_failed_tag_update_keeps_the_new_collection(self):
        self.io.fail = {r"POST /Items/5e70{28}1"}
        self.assertEqual(self.run_sync(), 1, self.out)
        self.assertEqual(json.loads(self.paths.state.read_text())["sets"], {"home-movies": "5e7" + "0" * 28 + "1"})
        self.io.fail = set()
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(len([c for c in self.io.calls if c[1].startswith("/Collections?")]), 3)
        self.assertEqual(len([s for s in self.io.sets.values() if tm.TAG in s["Tags"]]), 4)
        self.assertEqual(len(self.io.sets), 5)
        hide = next(s for s in self.io.injector["CustomJavaScripts"] if s["Name"] == "Trending hidden")["Script"]
        self.assertIn('"5e7' + "0" * 28 + '1"', hide)

    def test_pending_item_refresh_survives_a_failed_run(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        lists, coming, details, comingd = feeds()
        details["entries"]["d1"]["o"]["en"] = "A new plot"
        self.write_feeds(lists, coming, details, comingd)
        self.io.fail = {r"POST /Items/\w+/Refresh\?Metadata.*"}
        self.assertEqual(self.run_sync(), 1, self.out)
        self.io.fail = set()
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertIn(("POST", f"/Items/{self.item('Alpha')['Id']}/Refresh?{tr.ITEM_REFRESH}"), self.io.calls)
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.writes(), [])

    def test_pending_library_refresh_survives_a_failed_run(self):
        self.io.fail = {rf"POST /Items/{LIB}/Refresh\?.*"}
        self.assertEqual(self.run_sync(), 1, self.out)
        self.assertEqual(json.loads(self.paths.state.read_text())["pending"]["libs"], ["movie", "tv"])
        self.io.fail = set()
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(len([c for c in self.io.calls if c[1].startswith(f"/Items/{LIB}/Refresh")]), 1)
        self.assertNotIn("pending", json.loads(self.paths.state.read_text()))

    def test_pending_from_the_old_state_format_refreshes_the_film_library(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        state = json.loads(self.paths.state.read_text())
        state["pending"] = {"library": True, "items": []}
        self.paths.state.write_text(json.dumps(state))
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual([c[1] for c in self.io.calls if "/Refresh" in c[1]], [f"/Items/{LIB}/Refresh?{tr.LIB_REFRESH}"])
        self.assertNotIn("pending", json.loads(self.paths.state.read_text()))

    def test_no_placeholders_refuses_and_keeps_folders(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        lists, coming, details, comingd = feeds()
        lists["home"] = {"movies": [], "shows": []}
        lists["rows"][0]["items"] = []
        coming["items"] = []
        self.write_feeds(lists, coming, details, comingd)
        self.assertEqual(self.run_sync(), 1, self.out)
        self.assertTrue(self.folder("Alpha").is_dir())
        self.assertEqual(self.writes(), [])

    def test_signal_during_run_runs_once_more(self):
        self.paths.signal.parent.mkdir()
        self.paths.signal.write_text("")

        def touch(n):
            t = __import__("time").time() + 5
            os.utime(self.paths.signal, (t, t))

        self.io.on_seerr = touch
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.io.seerr_calls, 2)

    def test_old_signal_runs_once(self):
        self.paths.signal.parent.mkdir()
        self.paths.signal.write_text("")
        os.utime(self.paths.signal, (1, 1))
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.io.seerr_calls, 1)

    def test_series_placeholder_is_a_show_with_specials(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        d = self.show_dir("Delta")
        self.assertFalse((self.paths.library / "Delta (2026)").exists())
        for f in ("tvshow.nfo", "poster.jpg", "fanart.jpg", "landscape.jpg"):
            self.assertTrue((d / f).is_file(), f)
        self.assertFalse((d / "movie.nfo").exists())
        nfo = (d / "tvshow.nfo").read_text()
        self.assertIn("<sorttitle>02-01 Delta</sorttitle>", nfo)
        self.assertIn(f"<dateadded>{tm.DATE_ADDED}</dateadded>", nfo)
        season = d / "Season 00"
        self.assertEqual(sorted(p.name for p in season.iterdir()), ["S00E01 - ⬇ Download series now.mp4", "S00E01 - ⬇ Download series now.nfo",
                                                                    "S00E02 - 🌙 Download series tonight · lower power cost.mp4", "S00E02 - 🌙 Download series tonight · lower power cost.nfo"])
        self.assertEqual(os.stat(season / "S00E01 - ⬇ Download series now.mp4").st_ino, os.stat(self.paths.clips / "now.mp4").st_ino)
        self.assertEqual(os.stat(season / "S00E02 - 🌙 Download series tonight · lower power cost.mp4").st_ino, os.stat(self.paths.clips / "night.mp4").st_ino)
        self.assertIn("<title>⬇ Download series now</title>", (season / "S00E01 - ⬇ Download series now.nfo").read_text())
        e = self.show_dir("Epsilon") / "Season 00"
        self.assertEqual(sorted(p.name for p in e.iterdir()), ["S00E01.mp4", "S00E01.nfo"])
        self.assertEqual(os.stat(e / "S00E01.mp4").st_ino, os.stat(self.paths.clips / "unavailable.mp4").st_ino)
        self.assertEqual(len([c for c in self.io.calls if c[1].startswith(f"/Items/{SHOWS}/Refresh?Recursive=true")]), 1)

    def test_series_index_maps_episodes_to_modes(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        idx = json.loads(self.paths.index.read_text())
        eps = self.episodes("Delta")
        now, night = eps["S00E01 - ⬇ Download series now.mp4"], eps["S00E02 - 🌙 Download series tonight · lower power cost.mp4"]
        rec = {"x": "x7", "t": "Delta", "modes": {now: "now", night: "night"}, "rt": 120000000}
        self.assertEqual((idx["items"][now], idx["items"][night]), (rec, rec))
        self.assertNotIn(self.series("Delta")["Id"], idx["items"])
        season = next(i for i in self.io.tv if i["Id"] == now)["SeasonId"]
        self.assertIn(self.series("Delta")["Id"], idx["parents"])
        self.assertIn(season, idx["parents"])
        self.assertTrue(set(idx["parents"]).isdisjoint(idx["items"]))
        self.assertEqual(idx["parents"], sorted(idx["parents"]))
        (single,) = self.episodes("Epsilon").values()
        self.assertEqual(idx["items"][single], {"x": None, "t": "Epsilon", "modes": {}, "rt": 120000000})

    def test_series_collections_hide_and_owned(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        home = next(s for s in self.io.sets.values() if s["Name"] == "Top Switzerland · Shows")
        self.assertEqual(home["children"], [self.series("Delta")["Id"], self.series("Epsilon")["Id"]])
        hide = next(s for s in self.io.injector["CustomJavaScripts"] if s["Name"] == "Trending hidden")["Script"]
        for i in [self.series("Delta")["Id"], *self.episodes("Delta").values()]:
            self.assertIn(f'"{i}"', hide)
        self.io.tv[0]["ProviderIds"] = {"Tmdb": "7"}
        self.assertNotIn("tv/7", tr.owned(self.io, LIB))

    def test_second_run_with_series_changes_nothing(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        before = {p: p.stat().st_mtime_ns for p in self.paths.shows.rglob("*")}
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.paths.shows.rglob("*")}, before)
        self.assertEqual(self.writes(), [])

    def test_series_requested_restructures_and_refreshes_the_series(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        self.io.media = [{"mediaType": "tv", "tmdbId": 7, "status": 3, "seasons": [{"seasonNumber": 1, "status": 3}], "requests": []}]
        self.assertEqual(self.run_sync(), 0, self.out)
        season = self.show_dir("Delta") / "Season 00"
        self.assertEqual(sorted(p.name for p in season.iterdir()), ["S00E01.mp4", "S00E01.nfo"])
        self.assertEqual(os.stat(season / "S00E01.mp4").st_ino, os.stat(self.paths.clips / "requested.mp4").st_ino)
        self.assertIn(tm.PREFIX["now"], (self.show_dir("Delta") / "tvshow.nfo").read_text())
        self.assertIn(("POST", f"/Items/{SHOWS}/Refresh?{tr.LIB_REFRESH}"), self.io.calls)
        self.assertIn(("POST", f"/Items/{self.series('Delta')['Id']}/Refresh?{tr.ITEM_REFRESH}"), self.io.calls)
        self.assertFalse(any(c[1].startswith(f"/Items/{LIB}/Refresh") for c in self.io.calls))
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.writes(), [])

    def test_migrates_movie_type_series_placeholders(self):
        old = self.paths.library / "Delta (2026)"
        old.mkdir()
        (old / "movie.nfo").write_text("<movie><sorttitle>02-01 Delta</sorttitle></movie>")
        (old / "Delta (2026) - ⬇ Download series now.mp4").hardlink_to(self.paths.clips / "now.mp4")
        self.io.scan()
        old_id = self.item("Delta")["Id"]
        self.io.sets["oldset"] = {"Id": "oldset", "Name": "Top Switzerland · Shows", "Tags": [tm.TAG], "ForcedSortName": "02 Top Switzerland · Shows",
                                  "DisplayOrder": "SortName", "LockData": True, "children": [old_id]}
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertFalse(old.exists())
        self.assertEqual(self.io.sets["oldset"]["children"], [self.series("Delta")["Id"], self.series("Epsilon")["Id"]])
        self.assertNotIn(old_id, [i["Id"] for i in self.io.library])
        calls = self.io.calls
        add = calls.index(("POST", f"/Collections/oldset/Items?ids={self.series('Delta')['Id']},{self.series('Epsilon')['Id']}"))
        lib_refreshes = [i for i, c in enumerate(calls) if c[1].startswith(f"/Items/{LIB}/Refresh")]
        shows_refresh = next(i for i, c in enumerate(calls) if c[1].startswith(f"/Items/{SHOWS}/Refresh"))
        self.assertLess(shows_refresh, add)
        self.assertGreater(lib_refreshes[-1], add)
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.writes(), [])

    def with_unmatched(self, entry=None):
        lists, coming, details, comingd = feeds()
        lists["home"]["shows"].append(entry or {"k": "tv", "id": None, "r": 3, "u": True, "s": None, "f": None, "o": False, "n": True, "y": None,
                                                 "t": {"en": "Instadocs: AI Gone Wild", "de": "Instadocs: AI Gone Wild"}, "p": {"en": None, "de": None}})
        self.write_feeds(lists, coming, details, comingd)

    def unmatched_item(self):
        return next(i for i in self.io.tv if i["Type"] == "Series" and i["Name"] == "Instadocs AI Gone Wild")

    def home_shows(self):
        return next(s for s in self.io.sets.values() if s["Name"] == "Top Switzerland · Shows")["children"]

    def test_unmatched_show_is_a_title_only_series_placeholder_at_its_rank(self):
        self.with_unmatched()
        self.assertEqual(self.run_sync(), 0, self.out)
        d = self.paths.shows / "Instadocs AI Gone Wild"
        self.assertFalse((self.paths.library / "Instadocs AI Gone Wild").exists())
        self.assertEqual(sorted(p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file()), ["Season 00/S00E01.mp4", "Season 00/S00E01.nfo", "landscape.jpg", "poster.jpg", "tvshow.nfo"])
        self.assertEqual(os.stat(d / "Season 00" / "S00E01.mp4").st_ino, os.stat(self.paths.clips / "unavailable.mp4").st_ino)
        self.assertEqual((d / "poster.jpg").read_bytes(), tr.art.poster(None, "none", "Instadocs: AI Gone Wild", [("home-shows", 3, None)], placeholder=True))
        nfo = (d / "tvshow.nfo").read_text()
        self.assertIn("<title>Instadocs: AI Gone Wild</title>", nfo)
        self.assertIn(f"<plot>{tm.PREFIX['none']}</plot>", nfo)
        self.assertNotIn("<uniqueid", nfo)
        self.assertIn(f"<title>{tm.PREFIX['none']}</title>", (d / "Season 00" / "S00E01.nfo").read_text())
        u = self.unmatched_item()
        self.assertEqual(self.home_shows(), [self.series("Delta")["Id"], self.series("Epsilon")["Id"], u["Id"]])
        ep = self.episodes_of(u)
        idx = json.loads(self.paths.index.read_text())
        self.assertEqual(idx["items"][ep], {"x": None, "t": "Instadocs: AI Gone Wild", "modes": {}, "rt": 120000000})
        self.assertNotIn(u["Id"], idx["items"])
        hide = next(s for s in self.io.injector["CustomJavaScripts"] if s["Name"] == "Trending hidden")["Script"]
        self.assertIn(f'"{u["Id"]}"', hide)
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.writes(), [])

    def episodes_of(self, series):
        return next(i["Id"] for i in self.io.tv if i.get("SeriesId") == series["Id"])

    def test_old_film_placeholder_of_an_unmatched_show_moves_to_a_series(self):
        self.with_unmatched()
        old = self.paths.library / "Instadocs AI Gone Wild"
        old.mkdir()
        (old / "Instadocs AI Gone Wild.mp4").hardlink_to(self.paths.clips / "unavailable.mp4")
        (old / "movie.nfo").write_text("<movie><title>Instadocs: AI Gone Wild</title></movie>")
        self.io.scan()
        old_id = next(i["Id"] for i in self.io.library if i["Name"] == "Instadocs AI Gone Wild")
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertFalse(old.exists())
        self.assertNotIn(old_id, [i["Id"] for i in self.io.library])
        self.assertEqual(self.home_shows(), [self.series("Delta")["Id"], self.series("Epsilon")["Id"], self.unmatched_item()["Id"]])
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.writes(), [])

    def test_unmatched_entry_matched_later_replaces_its_placeholder(self):
        self.with_unmatched()
        self.assertEqual(self.run_sync(), 0, self.out)
        old = self.unmatched_item()["Id"]
        self.with_unmatched({**show(70, 3, "Instadocs: AI Gone Wild", found=False), "d": "none"})
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertFalse((self.paths.shows / "Instadocs AI Gone Wild").exists())
        self.assertTrue(self.show_dir("Instadocs AI Gone Wild").is_dir())
        self.assertNotIn(old, [i["Id"] for i in self.io.tv])
        self.assertEqual(self.home_shows(), [self.series("Delta")["Id"], self.series("Epsilon")["Id"], self.series("Instadocs AI Gone Wild")["Id"]])
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.writes(), [])

    def test_unmatched_entry_gone_removes_its_placeholder(self):
        self.with_unmatched()
        self.assertEqual(self.run_sync(), 0, self.out)
        self.write_feeds(*feeds())
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertFalse((self.paths.shows / "Instadocs AI Gone Wild").exists())
        self.assertEqual(self.home_shows(), [self.series("Delta")["Id"], self.series("Epsilon")["Id"]])

    def test_unresolved_shows_library_raises_before_writing_any_folder(self):
        self.io.shows_id = None
        old = self.paths.library / "Delta (2026)"
        old.mkdir()
        (old / "Delta (2026).mp4").hardlink_to(self.paths.clips / "unavailable.mp4")
        self.assertEqual(self.run_sync(), 1, self.out)
        self.assertIn("Trending shows", self.out)
        self.assertFalse(self.folder("Alpha").exists())
        self.assertFalse(self.show_dir("Delta").exists())
        self.assertTrue(old.is_dir())
        self.assertFalse(self.paths.state.exists())
        self.assertEqual(self.writes(), [])

    def test_usage(self):
        self.assertEqual(self.run_sync("--bogus"), 2)


class RankedCollections(Base):
    def home(self):
        return next(s for s in self.io.sets.values() if s["Name"] == "Top Switzerland · Movies")

    def test_owned_title_moves_to_its_rank(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        netflix = next(s for s in self.io.sets.values() if s["Name"] == "Netflix · Movies")
        before = list(netflix["children"])
        lists, coming, details, comingd = feeds()
        lists["home"]["movies"] = [entry(9, 1, "Owned"), entry(1, 2, "Alpha"), entry(2, 3, "Beta", found=False)]
        self.write_feeds(lists, coming, details, comingd)
        self.assertEqual(self.run_sync("--dry-run"), 0, self.out)
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.home()["children"], ["real9", self.item("Alpha")["Id"], self.item("Beta")["Id"]])
        self.assertEqual(netflix["children"], before)
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertFalse(any(c[1].startswith("/Collections/") for c in self.writes()))

    def test_sort_name_ordered_top_10_switches_to_rank_order(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        home = self.home()
        home["DisplayOrder"] = "SortName"
        home["children"] = ["real9", self.item("Beta")["Id"], self.item("Alpha")["Id"]]
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual((home["DisplayOrder"], home["children"]), ("Default", [self.item("Alpha")["Id"], self.item("Beta")["Id"], "real9"]))


class RealArt(Base):
    ORIGINAL = jpeg((200, 100, 50))

    def badged(self):
        return tr.art.poster(self.ORIGINAL, None, "", [("home-movies", 3, None)])

    def drop_owned(self):
        lists, coming, details, comingd = feeds()
        lists["home"]["movies"] = lists["home"]["movies"][:2]
        self.write_feeds(lists, coming, details, comingd)

    def test_owned_title_gets_its_marks_and_the_original_is_kept_first(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual((self.paths.originals / "real9.jpg").read_bytes(), self.ORIGINAL)
        self.assertEqual(self.io.primary["real9"], self.badged())
        self.assertFalse(tr.art.has_band(self.io.primary["real9"]))
        self.assertEqual(oct(os.stat(self.paths.originals / "real9.jpg").st_mode & 0o777), "0o644")
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertFalse(any("/Images/" in c[1] for c in self.writes()))
        self.assertEqual((self.paths.originals / "real9.jpg").read_bytes(), self.ORIGINAL)

    def test_reverted_poster_is_reapplied_from_the_kept_original(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        self.io.primary["real9"], self.io.tags["real9"] = jpeg((1, 2, 3)), "refreshed"
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.io.primary["real9"], self.badged())
        self.assertEqual((self.paths.originals / "real9.jpg").read_bytes(), self.ORIGINAL)

    def coming_owned(self, date, listed=True):
        lists, coming, details, comingd = feeds()
        if not listed:
            lists["home"]["movies"] = lists["home"]["movies"][:2]
        coming["items"].append({"d": "c9", "date": date, "kind": "movie", "pop": 1.0, "ref": "movie/9", "tmdb": 9})
        comingd["entries"]["c9"] = {"t": {"en": "Owned"}, "p": {"en": "/p9.jpg"}, "ref": "movie/9", "y": 2026}
        self.write_feeds(lists, coming, details, comingd)

    def test_owned_coming_soon_movie_plays_so_it_gets_no_date_pill(self):
        self.coming_owned("2026-11-05")
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.io.primary["real9"], tr.art.poster(self.ORIGINAL, None, "", [("home-movies", 3, None)]))
        self.coming_owned("2026-11-05", listed=False)
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.io.primary["real9"], self.ORIGINAL)
        self.assertFalse((self.paths.originals / "real9.jpg").exists())

    def test_changed_marks_rebuild_the_poster(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        lists, coming, details, comingd = feeds()
        lists["rows"][0]["items"].append(entry(9, 3, "Owned"))
        self.write_feeds(lists, coming, details, comingd)
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.io.primary["real9"], tr.art.poster(self.ORIGINAL, None, "", [("home-movies", 3, None), ("service-8-movie", 3, self.io.fetch(tr.TMDB + "w500/logo8.png"))]))

    def test_dropping_out_of_every_list_restores_the_original(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        self.drop_owned()
        self.assertEqual(self.run_sync("--dry-run"), 0, self.out)
        self.assertEqual(self.io.primary["real9"], self.badged())
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.io.primary["real9"], self.ORIGINAL)
        self.assertFalse((self.paths.originals / "real9.jpg").exists())
        self.assertNotIn("real9", tr.read_json(self.paths.state).get("real", {}))
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertFalse(any("/Images/" in c[1] for c in self.writes()))

    def test_lost_original_refreshes_the_primary_image_only(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        (self.paths.originals / "real9.jpg").unlink()
        self.drop_owned()
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertIn(("DELETE", "/Items/real9/Images/Primary"), self.io.calls)
        self.assertIn(("POST", "/Items/real9/Refresh?" + tr.IMAGE_REFRESH), self.io.calls)
        self.assertNotIn("real9", tr.read_json(self.paths.state).get("real", {}))

    def test_a_badged_poster_is_never_kept_as_the_original(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        (self.paths.originals / "real9.jpg").unlink()
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertFalse((self.paths.originals / "real9.jpg").exists())
        self.assertIn(("DELETE", "/Items/real9/Images/Primary"), self.io.calls)
        self.assertNotIn("real9", tr.read_json(self.paths.state).get("real", {}))

    def test_item_gone_from_the_library_drops_its_record_but_keeps_the_original(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        tags, primary = self.io.tags.pop("real9"), self.io.primary.pop("real9")
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertNotIn("real9", tr.read_json(self.paths.state).get("real", {}))
        self.assertEqual((self.paths.originals / "real9.jpg").read_bytes(), self.ORIGINAL)
        self.io.tags["real9"], self.io.primary["real9"] = tags, primary
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual((self.paths.originals / "real9.jpg").read_bytes(), self.ORIGINAL)
        self.assertEqual(self.io.primary["real9"], self.badged())

    def test_lost_state_never_keeps_the_badged_poster_as_the_original(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        self.paths.state.unlink()
        (self.paths.originals / "real9.jpg").unlink()
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertFalse((self.paths.originals / "real9.jpg").exists())
        self.assertIn(("DELETE", "/Items/real9/Images/Primary"), self.io.calls)

    def test_lost_state_still_restores_the_original_after_dropping_out(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        self.paths.state.unlink()
        self.drop_owned()
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.io.primary["real9"], self.ORIGINAL)
        self.assertEqual(list(self.paths.originals.iterdir()), [])

    def test_a_failing_item_is_logged_and_the_sync_goes_on(self):
        self.io.fail = {r"POST /Items/real9/Refresh.*"}
        self.assertEqual(self.run_sync(), 0, self.out)
        self.paths.state.unlink()
        (self.paths.originals / "real9.jpg").unlink()
        self.paths.index.unlink()
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertIn("library poster real9 failed: HTTPError", self.out)
        self.assertTrue(self.paths.index.is_file())

    def test_dry_run_keeps_no_original_and_uploads_nothing(self):
        self.assertEqual(self.run_sync("--dry-run"), 0, self.out)
        self.assertFalse((self.paths.originals / "real9.jpg").exists())
        self.assertEqual(self.io.primary["real9"], self.ORIGINAL)
        self.assertIn("would mark 1 library posters", self.out)

    def test_no_originals_folder_skips_library_posters(self):
        (self.paths.originals).rmdir()
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.io.primary["real9"], self.ORIGINAL)
        self.assertIn("originals folder missing", self.out)


class BandCheck(Base):
    def check(self):
        self.io.calls = []
        out = io.StringIO()
        rc = tr.main(["--check-band"], io=self.io, paths=self.paths, now=NOW, out=out)
        self.out = out.getvalue()
        self.assertEqual([c for c in self.io.calls if c[0] != "GET"], [])
        return rc

    def test_placeholders_banded_and_real_items_clean(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertEqual(self.check(), 0, self.out)
        self.assertRegex(self.out.strip().splitlines()[-1], r"^band ok: placeholders 5/5, thumbs 5/5, no Download pill 5/5, real items clean 1/1$")

    def test_a_placeholder_without_the_band_fails(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        (self.folder("Alpha") / "poster.jpg").write_bytes(jpeg())
        self.assertEqual(self.check(), 1, self.out)
        self.assertIn("band bad: placeholders 4/5", self.out)
        self.assertIn("Alpha (2026)", self.out)

    def test_a_placeholder_with_the_old_download_pill_fails(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        poster = self.folder("Alpha") / "poster.jpg"
        im = tr.art.Image.open(io.BytesIO(poster.read_bytes())).convert("RGB")
        poster.write_bytes(tr.art.to_jpeg(tr.art.badge_pill(im, "Download", "arrow", (255, 255, 255), (16, 16, 20))))
        self.assertEqual(self.check(), 1, self.out)
        self.assertIn("no Download pill 4/5", self.out)
        self.assertIn("Download pill: Alpha (2026)", self.out)

    def test_a_missing_thumb_fails(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        (self.folder("Alpha") / "landscape.jpg").unlink()
        self.assertEqual(self.check(), 1, self.out)
        self.assertIn("thumbs 4/5", self.out)

    def test_a_real_item_with_the_band_fails(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        self.io.primary["real9"] = tr.art.poster(jpeg(), None, "", placeholder=True)
        self.assertEqual(self.check(), 1, self.out)
        self.assertIn("real items clean 0/1", self.out)

    def test_sample_is_capped(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        self.io.calls = []
        out = io.StringIO()
        self.assertEqual(tr.main(["--check-band", "--sample", "2"], io=self.io, paths=self.paths, now=NOW, out=out), 0, out.getvalue())
        self.assertIn("placeholders 4/4", out.getvalue())


class UserCollections(Base):
    """Own lists of the Seerr Collections page: tagged twice, members in list order, deleted with their list."""

    def with_user(self, *rows):
        lists, coming, details, comingd = feeds()
        lists["user"] = list(rows)
        details["entries"]["d3"] = {"t": {"en": "Zeta"}, "p": {"en": "/p3.jpg"}, "b": "/b3.jpg", "ref": "movie/3", "y": 2026}
        self.write_feeds(lists, coming, details, comingd)

    def user_set(self, name):
        return next((s for s in self.io.sets.values() if s["Name"] == name), None)

    def hide(self):
        entry_ = next(s for s in self.io.injector["CustomJavaScripts"] if s["Name"] == "Trending hidden")
        return json.loads(entry_["Script"][len("window.HssTrendingHide = "):].rstrip().rstrip(";"))

    def test_hide_entry_names_the_own_list_sets_the_web_shows(self):
        self.with_user({"id": "user-pat", "kind": "mixed", "type": "user", "name": {"en": "Pat produced"}, "owner": "jane", "query": "q", "items": [entry(1, 1, "Alpha")]})
        self.assertEqual(self.run_sync(), 0, self.out)
        own = self.user_set("Pat produced")["Id"]
        hide = self.hide()
        self.assertEqual(hide["user"], [own])
        self.assertIn(own, hide["sets"])
        self.assertEqual(len(hide["sets"]), len([s for s in self.io.sets.values() if tm.TAG in s["Tags"]]))

    def test_user_list_collection_in_list_order_with_overview_and_both_tags(self):
        self.with_user({"id": "user-pat", "kind": "mixed", "type": "user", "name": {"en": "Pat produced"}, "owner": "jane", "query": "producer:Pat Example",
                        "items": [entry(3, 1, "Zeta", d="d3"), entry(9, 2, "Owned"), entry(1, 3, "Alpha")]})
        self.assertEqual(self.run_sync(), 0, self.out)
        s = self.user_set("Pat produced")
        self.assertEqual((s["Tags"], s["ForcedSortName"], s["DisplayOrder"], s["Overview"]), ([tm.TAG, tr.USER_TAG], "92 Pat produced", "Default", "List by jane: producer:Pat Example"))
        self.assertEqual(s["children"], [self.item("Zeta")["Id"], "real9", self.item("Alpha")["Id"]])
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertIn("nothing changed", self.out)

    def test_deleted_list_takes_its_collection_and_only_its_own_placeholders(self):
        self.with_user({"id": "user-pat", "kind": "mixed", "type": "user", "name": {"en": "Pat produced"}, "owner": "jane", "query": "q",
                        "items": [entry(3, 1, "Zeta", d="d3"), entry(1, 2, "Alpha")]})
        self.assertEqual(self.run_sync(), 0, self.out)
        sid = self.user_set("Pat produced")["Id"]
        self.with_user()
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertNotIn(sid, self.io.sets)
        self.assertIn(("DELETE", f"/Items/{sid}"), self.io.calls)
        self.assertFalse(self.folder("Zeta").exists())
        self.assertTrue(self.folder("Alpha").exists())
        self.assertIn("hp", self.io.sets)
        self.assertNotIn(sid, json.loads(self.paths.state.read_text())["sets"].values())
        hide = next(x for x in self.io.injector["CustomJavaScripts"] if x["Name"] == tr.NAME)["Script"]
        self.assertNotIn(sid, hide)

    def test_lists_json_without_the_user_key_deletes_nothing(self):
        self.with_user({"id": "user-pat", "kind": "mixed", "type": "user", "name": {"en": "Pat produced"}, "owner": "jane", "query": "q", "items": [entry(1, 1, "Alpha")]})
        self.assertEqual(self.run_sync(), 0, self.out)
        sid = self.user_set("Pat produced")["Id"]
        self.write_feeds(*feeds())
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertIn(sid, self.io.sets)

    def test_an_untagged_or_automatic_collection_is_never_deleted(self):
        self.with_user({"id": "user-pat", "kind": "mixed", "type": "user", "name": {"en": "Pat produced"}, "owner": "jane", "query": "q", "items": [entry(1, 1, "Alpha")]})
        self.assertEqual(self.run_sync(), 0, self.out)
        s = self.user_set("Pat produced")
        s["Tags"] = [tm.TAG]
        self.with_user()
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertIn(s["Id"], self.io.sets)
        self.assertFalse(any(c[0] == "DELETE" and c[1].startswith("/Items/") and "/Images" not in c[1] for c in self.io.calls))


    def test_a_gone_automatic_list_takes_its_collection(self):
        lists, coming, details, comingd = feeds()
        lists["rows"].append({"id": "genre-horror-movie", "kind": "movie", "type": "genre", "ranked": False, "name": {"en": "Horror"}, "logo": None, "items": [entry(1, 1, "Alpha")]})
        self.write_feeds(lists, coming, details, comingd)
        self.assertEqual(self.run_sync(), 0, self.out)
        sid = next(s for s in self.io.sets.values() if s["Name"] == "Horror · Movies")["Id"]
        self.write_feeds(*feeds())
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertNotIn(sid, self.io.sets)
        self.assertIn(("DELETE", f"/Items/{sid}"), self.io.calls)
        self.assertIn("hp", self.io.sets)
        self.assertNotIn("genre-horror-movie", json.loads(self.paths.state.read_text())["sets"])

class MoonfinOrder(Base):
    def order(self, uid, name):
        sid = next(s["Id"] for s in self.io.sets.values() if s["Name"] == name)
        return json.loads((self.paths.moonfin / uid / f"{sid}.json").read_text())

    def test_every_user_gets_every_list_in_rank_order_owned_titles_included(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        for uid in (USER, ADMIN):
            self.assertEqual(self.order(uid, "Top Switzerland · Movies"), [self.item("Alpha")["Id"], self.item("Beta")["Id"], "real9"])
            self.assertEqual(self.order(uid, "Netflix · Movies"), [self.item("Beta")["Id"], self.item("Alpha")["Id"]])
            self.assertEqual(self.order(uid, "Coming soon"), [self.item("Gamma")["Id"]])
        series = {i["Id"] for i in self.io.tv if i["Type"] == "Series"}
        self.assertEqual(len(list((self.paths.moonfin / USER).iterdir())), len([s for s in self.io.sets.values() if tm.TAG in s["Tags"] and not set(s["children"]) & series]))
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertIn("nothing changed", self.out)

    def test_lists_with_a_series_get_no_order(self):
        self.assertEqual(self.run_sync(), 0, self.out)
        shows = next(s for s in self.io.sets.values() if s["Name"] == "Top Switzerland · Shows")
        self.assertTrue(any(i["Id"] in shows["children"] for i in self.io.tv if i["Type"] == "Series"))
        self.assertFalse((self.paths.moonfin / USER / f"{shows['Id']}.json").exists())
        self.assertTrue(self.order(USER, "Top Switzerland · Movies"))

    def test_order_failure_is_logged_and_the_sync_succeeds(self):
        class Broken(PlainFs):
            def write(self, path, data):
                raise tr.subprocess.CalledProcessError(1, ["sudo"])

        self.io.order_fs = Broken
        self.assertEqual(self.run_sync(), 0, self.out)
        self.assertIn("collection order failed: CalledProcessError", self.out)
        self.assertTrue(self.paths.index.is_file())

    def test_dry_run_writes_no_order(self):
        self.assertEqual(self.run_sync("--dry-run"), 0, self.out)
        self.assertFalse(self.paths.moonfin.exists())
        self.assertFalse(self.paths.order_state.exists())


if __name__ == "__main__":
    unittest.main()
