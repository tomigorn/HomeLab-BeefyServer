#!/usr/bin/env python3
"""Embedded tracks: only the languages we use (docs/specs/embedded-track-cleanup.md). Every film/episode keeps the subtitle tracks in English, German, the original language and its subs-xx tags (forced and SDH of those too) and the audio tracks in English, German, the original language and its audio-xx tags (commentaries of those too); every other embedded track is removed with mkvmerge (MP4 written as MKV, picture, chapters and attachments kept). Track names come from the language ("English", "German (forced)", "<Language> (Original)"), the original audio is the default track, no subtitle is.
Language check: every kept text subtitle, embedded and external, is read by a language detector (lingua, image track-lang:local, offline, throw-away container); another language than its tag: re-tagged if wanted, else removed. Sync check: every kept full text subtitle against the original audio with ffsubsync (the one Bazarr bundles, run throw-away from Bazarr's image): off by more than 0.5 s re-synced, more than 5 s or no clear result reported.
Never the last audio track: a file without any wanted audio language is left alone and reported. Removed tracks (removed.mkv), replaced external subtitles and the original track list (tracks.json) go to BACKUP/<path>/<run>/ before the change, kept 30 days; restore puts them back.
Skips: not mkv/mp4, still seeding (hard links), playing right now, the test film Nosferatu, original language unknown.
Usage: scripts/track-cleanup.py [--dry-run] FILE...         one or more files (root), host paths under /srv/video/media; takes the media lock per file
       scripts/track-cleanup.py library [--dry-run] [--until HH:MM] [--limit N]
                                                           films/episodes with tracks to drop (from Radarr/Sonarr media info), SSD only, one at a time; --dry-run: files, tracks, disk space freed, minutes, totals
       scripts/track-cleanup.py --queue                     the files Radarr/Sonarr just imported (track-cleanup.queue), each after its ClamAV scan; then handed on to the import chain (scripts/import-chain.py)
       scripts/track-cleanup.py restore FILE...             puts the newest run's backup back (tracks, names, flags, sync, external subtitles); a converted MP4 stays MKV
Image: sudo docker build --network host -t track-lang:local Docker/Movie-Downloads/scripts/track-lang"""
import datetime
import importlib.util
import itertools
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

HERE = pathlib.Path(__file__).resolve().parent


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pgs = _load("pgs_subtitles", "pgs-subtitles.py")
oa = _load("original_audio", "original-audio.py")

DATA_HOST = os.environ.get("TC_DATA_HOST", "/srv/video")
APPDATA = pathlib.Path(os.environ.get("TC_APPDATA", "/srv/appdata/track-cleanup"))
BACKUP = APPDATA / "backup"
WORK = APPDATA / "work"
STATE = APPDATA / "state.json"
REPORTS = APPDATA / "reports.jsonl"
CHAIN_QUEUE = pathlib.Path(os.environ.get("TC_CHAIN_QUEUE", "/srv/appdata/import-chain/queue"))  # scripts/import-chain.py: Intro Skipper, chapters, refresh
LANGUAGES_TSV = HERE / "languages.tsv"
LANG_IMAGE = os.environ.get("TC_LANG_IMAGE", "track-lang:local")
SYNC_IMAGE = os.environ.get("TC_SYNC_IMAGE", "")  # empty: the image of the running Bazarr container
BAZARR_CONTAINER = "movie-bazarr"
APP_CONFIG = "/srv/appdata/{app}/config.xml"
TZ = ZoneInfo("Europe/Zurich")
TEST_FILM = "[tmdbid-653]"

BASE = {"eng", "deu", "gsw"}            # household languages, every title
UNKNOWN = {"und", "mul", "zxx", "mis", ""}
RESYNC = 0.5          # seconds off: re-synced above
REPORT_SYNC = 5.0     # seconds off: reported above, never shifted
MIN_SCORE = 0.0       # ffsubsync alignment score: negative = anti-correlated, no result
MIN_CUES = 20         # fewer cues: no sync check (forced, signs)
PARTIAL = 0.5         # less than this share of the longest subtitle in its language: no sync check (signs & songs)
MIN_CHARS = 200       # less text: no language check
MIN_CONF = 0.8        # lingua confidence of the top language to act on it
KEEP_DAYS = 30
IO_BYTES_PER_SEC = 250_000_000   # backup read + remux read + write = 3 passes (pgs-subtitles test runs)
CHECK_SEC = 30                   # language + sync check per file
FREE_MARGIN = 10_000_000_000
CLOSE = [{"nor", "nob", "nno", "dan", "swe"}, {"srp", "hrv", "bos"}, {"msa", "ind"}, {"ces", "slk"}]
VARIANT_LABEL = {"europe": "European", "latam": "Latin American", "brazil": "Brazilian", "france": "France", "canada": "Canadian",
                 "simplified": "Simplified", "traditional": "Traditional", "cantonese": "Cantonese", "mandarin": "Mandarin", "flemish": "Flemish"}
FORCED = re.compile(r"(?<!non[ -])(?<!not[ -])\bforced\b", re.I)
COMMENTARY = re.compile(r"commentary|kommentar|commentaire", re.I)
TEXT_CODECS = ("SubRip/SRT", "SubStationAlpha", "WebVTT", "Timed Text")
EXT = {"S_TEXT/UTF8": ".srt", "S_TEXT/ASCII": ".srt", "S_TEXT/ASS": ".ass", "S_TEXT/SSA": ".ssa", "S_TEXT/WEBVTT": ".vtt"}
RUN_DIR = re.compile(r"^(\d{8}-\d{4})(\.restored)?$")

NAMES = {"gsw": "Swiss German", "und": "Unknown"}
for _name, _codes in oa.LANGUAGES.items():
    for _c in _codes.split():
        NAMES.setdefault(pgs.norm_lang(_c), _name.title())


ToolError = pgs.ToolError     # one error family with the PGS job's helpers
RemuxError = pgs.RemuxError
ReplacedError = pgs.ReplacedError


def norm(code):
    return pgs.norm_lang(code or "und")


def load_languages(path=LANGUAGES_TSV):
    """Tag label language (lowercase, hyphens: swiss-german) -> 3-letter code, from languages.tsv."""
    out = {}
    for line in pathlib.Path(path).read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        code, name = line.split("\t")[:2]
        three = "gsw" if code == "gsw" else pgs.FROM_TWO.get(code)
        if three:
            out[name.strip().lower().replace(" ", "-")] = norm(three)
    return out


def wanted(original, tags, table):
    """Languages to keep: subs, audio, original (3-letter codes); None when the original language is unknown."""
    codes = oa.language_codes(original)
    if not codes:
        return None
    orig = {norm(c) for c in codes}
    subs, audio = BASE | orig, BASE | orig
    for t in tags:
        kind, _, label = t.partition("-")
        if label in table and kind == "subs":
            subs.add(table[label])
        elif label in table and kind == "audio":
            audio.add(table[label])
    return {"subs": subs, "audio": audio, "original": orig}


def is_text(codec_id, codec):
    return codec_id.startswith("S_TEXT") or codec in TEXT_CODECS or codec_id in ("tx3g", "wvtt")


def variant(name, ietf):
    key = pgs.variant_of(name)[0]
    if not key and ietf and "-" in ietf:
        key = pgs.REGIONS.get(ietf.split("-", 1)[1].lower())
    return VARIANT_LABEL.get(key)


def parse_tracks(info):
    out = []
    for tr in info.get("tracks", []):
        if tr.get("type") not in ("audio", "subtitles"):
            continue
        p = tr.get("properties", {})
        name, codec_id = p.get("track_name") or "", p.get("codec_id") or ""
        sub = tr["type"] == "subtitles"
        out.append({"id": tr["id"], "type": tr["type"], "codec_id": codec_id, "lang": norm(p.get("language")), "ietf": p.get("language_ietf"), "name": name,
                    "forced": bool(p.get("forced_track")) or (sub and bool(FORCED.search(name))), "forced_flag": bool(p.get("forced_track")), "default": bool(p.get("default_track")), "uid": p.get("uid"),
                    "hi": sub and (bool(p.get("flag_hearing_impaired")) or bool(pgs.SDH.search(name))),
                    "commentary": not sub and (bool(p.get("flag_commentary")) or bool(COMMENTARY.search(name))),
                    "commentary_flag": bool(p.get("flag_commentary")), "hi_flag": bool(p.get("flag_hearing_impaired")), "signs": sub and pgs.signs_songs(name), "variant": variant(name, p.get("language_ietf")),
                    "text": sub and is_text(codec_id, tr.get("codec") or ""), "bytes": int(p.get("tag_number_of_bytes") or 0)})
    return out


def track_name(t, lang, original=False):
    base = NAMES.get(lang, lang)
    if t["type"] == "audio":
        if original:
            return f"{base} (Original)"
        if t["commentary"]:
            return f"{base} (Commentary)"
        return f"{base} ({t['variant']})" if t["variant"] else base
    parts = ([t["variant"]] if t["variant"] else []) + (["signs & songs"] if t["signs"] else []) + (["SDH"] if t["hi"] else []) + (["forced"] if t["forced"] else [])
    return f"{base} ({', '.join(parts)})" if parts else base


def original_track(kept_audio, original):
    """The original-language audio track (Swiss German for a German title that has one; commentaries never; the default one first)."""
    cands = [t for t in kept_audio if not t["commentary"]]
    if "deu" in original and any(t["lang"] == "gsw" for t in cands):
        hits = [t for t in cands if t["lang"] == "gsw"]
    else:
        hits = [t for t in cands if t["lang"] in original]
    return next((t for t in hits if t["default"]), hits[0] if hits else None)


def skip(reason, report=False):
    return {"action": "skip", "reason": reason, "report": report}


def plan(path, tracks, want, nlink):
    path = str(path)
    suffix = pathlib.Path(path).suffix.lower()
    if TEST_FILM in path:
        return skip("test film Nosferatu")
    if suffix not in (".mkv", ".mp4"):
        return skip("not mkv or mp4")
    if want is None:
        return skip("original language unknown", report=True)
    if nlink > 1:
        return skip("still seeding (hard links), later")
    audio = [t for t in tracks if t["type"] == "audio"]
    kept_audio = [t for t in audio if t["lang"] in want["audio"] or t["lang"] in UNKNOWN]
    if audio and not any(t["lang"] in want["audio"] for t in kept_audio):
        return skip("only unwanted audio languages (" + ", ".join(sorted({t["lang"] for t in audio})) + "): left alone", report=True)
    drop = [t["id"] for t in audio if t not in kept_audio]
    drop += [t["id"] for t in tracks if t["type"] == "subtitles" and t["lang"] not in want["subs"] and t["lang"] not in UNKNOWN]
    orig = original_track(kept_audio, want["original"])
    edits = {}
    for t in tracks:
        if t["id"] in drop:
            continue
        if t["type"] == "audio":
            edits[t["id"]] = {"name": track_name(t, t["lang"], t is orig), "default": (t is orig) if orig else t["default"], "commentary": t["commentary"]}
        else:
            edits[t["id"]] = {"name": track_name(t, t["lang"]), "default": False, "hi": t["hi"], "forced": t["forced"]}
    convert = suffix == ".mp4"
    p = {"action": "ok", "drop": sorted(drop), "edits": edits, "convert": convert, "original": orig["id"] if orig else None, "sync": {},
         "target": path[:-len(suffix)] + ".mkv", "remux": bool(drop) or convert}
    return settle(p, tracks)


def changes(p, tracks):
    """Kept tracks whose name, default flag, commentary flag or language differ from the file: {id: {field: value}}."""
    out = {}
    for t in tracks:
        e = p["edits"].get(t["id"])
        if not e:
            continue
        d = {}
        if e["name"] != t["name"]:
            d["name"] = e["name"]
        if e["default"] != t["default"]:
            d["default"] = e["default"]
        if "hi" in e and e["hi"] != t["hi_flag"]:
            d["hi"] = e["hi"]
        if "forced" in e and e["forced"] != t["forced_flag"]:
            d["forced"] = e["forced"]
        if e.get("commentary") and not t["commentary_flag"]:
            d["commentary"] = True
        if e.get("language") and e["language"] != t["lang"]:
            d["language"] = e["language"]
        if d:
            out[t["id"]] = d
    return out


def settle(p, tracks):
    p["remux"] = bool(p["drop"]) or p["convert"] or bool(p["sync"])
    p["action"] = "do" if p["remux"] or changes(p, tracks) else "ok"
    return p


def language_verdict(tagged, scores, chars, keep):
    """(verdict, language) of one text subtitle: ok, retag, drop, unsure or short (too little text)."""
    if chars < MIN_CHARS:
        return ("short", None)
    if not scores:
        return ("unsure", None)
    lang, conf = norm(scores[0][0]), scores[0][1]
    tagged = norm(tagged)
    if lang == tagged or {lang, tagged} <= {"deu", "gsw"}:
        return ("ok", tagged)
    if conf < MIN_CONF:
        return ("unsure", None)
    if tagged in keep and any({lang, tagged} <= g for g in CLOSE):
        return ("ok", tagged)
    return ("retag", lang) if lang in keep else ("drop", lang)


def apply_language(p, tracks, verdicts, want):
    by_id = {t["id"]: t for t in tracks}
    for tid, (v, lang) in verdicts.items():
        if v == "drop" and tid not in p["drop"]:
            p["drop"] = sorted(p["drop"] + [tid])
            p["edits"].pop(tid, None)
            p["sync"].pop(tid, None)
        elif v == "retag":
            p["edits"][tid] = dict(p["edits"][tid], language=lang, name=track_name(by_id[tid], lang))
    return settle(p, tracks)


def sync_verdict(offset, score):
    if offset is None or score is None or score <= MIN_SCORE:
        return "unclear"
    a = abs(offset)
    return "ok" if a <= RESYNC else "resync" if a <= REPORT_SYNC else "report"


def apply_sync(p, results):
    for tid, (v, off) in results.items():
        if v == "resync":
            p["sync"][tid] = round(off * 1000)
    if p["sync"]:
        settle(p, [])
        p["action"] = "do"
    return p


def parse_ffs(log):
    off = re.search(r"offset seconds:\s*(-?[\d.]+)", log)
    score = re.search(r"score:\s*(-?[\d.]+)", log)
    return (float(off[1]) if off else None, float(score[1]) if score else None)


def sync_candidates(p, tracks):
    return [t for t in tracks if t["type"] == "subtitles" and t["text"] and not t["forced"] and t["id"] not in p["drop"]]


def partial_subs(subs):
    """Of {key: (language, lines)} the ones with less than half the lines of the longest in their language (signs & songs): too little speech to measure against the audio."""
    longest = {}
    for lang, n in subs.values():
        longest[lang] = max(n, longest.get(lang, 0))
    return {k for k, (lang, n) in subs.items() if n < PARTIAL * longest[lang]}


def reference_stream(p, tracks):
    audio = [t for t in tracks if t["type"] == "audio"]
    ref = p.get("original")
    if ref is None:
        ref = next((t["id"] for t in audio if t["default"] and t["id"] not in p["drop"]), next((t["id"] for t in audio if t["id"] not in p["drop"]), None))
    idx = [t["id"] for t in audio].index(ref) if ref is not None else 0
    return f"a:{idx}"


STAMP = re.compile(r"(\d+):(\d\d):(\d\d)[,.](\d{3})")


def shift_srt(text, off):
    def move(m):
        ms = max(0, ((int(m[1]) * 60 + int(m[2])) * 60 + int(m[3])) * 1000 + int(m[4]) + round(off * 1000))
        h, ms = divmod(ms, 3_600_000)
        mi, ms = divmod(ms, 60_000)
        s, ms = divmod(ms, 1000)
        return f"{h:02d}:{mi:02d}:{s:02d},{ms:03d}"
    return "\n".join(STAMP.sub(move, line) if "-->" in line else line for line in text.split("\n"))


def sub_text(content, ext):
    """The spoken text of a subtitle file: no numbers, timings, styles or tags."""
    out = []
    if ext in (".ass", ".ssa"):
        for line in content.splitlines():
            if line.startswith("Dialogue:"):
                out.append(line.split(",", 9)[-1].replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " "))
    else:
        for line in content.splitlines():
            s = line.strip()
            if not s or s.isdigit() or "-->" in s or s.startswith(("WEBVTT", "NOTE", "STYLE")):
                continue
            out.append(s)
    text = "\n".join(out)
    return re.sub(r"<[^>]*>|\{[^}]*\}", "", text)


def external_lang(sub_path, stem):
    found = pgs.external_subs(stem + ".mkv", [sub_path])
    return norm(found[0][0]) if found else None


def external_target(sub_path, stem, lang):
    tokens = sub_path[len(stem) + 1:].split(".")
    for i, tok in enumerate(tokens[:-1]):
        if pgs.lang_token(tok):
            tokens[i] = pgs.TWO.get(lang, lang)
            break
    return stem + "." + ".".join(tokens)


def external_files(path):
    stem = str(path)[:-len(pathlib.Path(path).suffix)]
    folder = pathlib.Path(path).parent
    out = []
    for n in sorted(os.listdir(folder)):
        full = str(folder / n)
        if full.startswith(stem + ".") and pathlib.Path(n).suffix.lower() in pgs.TEXT_EXT and external_lang(full, stem):
            out.append(full)
    return stem, out


def remux_args(src, out, p, tracks, order=None):
    a = ["mkvmerge", "-q", "-o", str(out)]
    kept = [t for t in tracks if t["id"] not in p["drop"]]
    for kind, opt, none in (("audio", "--audio-tracks", "--no-audio"), ("subtitles", "--subtitle-tracks", "--no-subtitles")):
        every = [t["id"] for t in tracks if t["type"] == kind]
        keep = [t["id"] for t in kept if t["type"] == kind]
        if keep != every:
            a += [opt, ",".join(map(str, keep))] if keep else [none]
    for t in kept:
        e = p["edits"][t["id"]]
        if e.get("language"):
            a += ["--language", f"{t['id']}:{e['language']}"]
        a += ["--track-name", f"{t['id']}:{e['name']}", "--default-track-flag", f"{t['id']}:{'yes' if e['default'] else 'no'}"]
        if "hi" in e:
            a += ["--hearing-impaired-flag", f"{t['id']}:{'yes' if e['hi'] else 'no'}"]
        if "forced" in e:
            a += ["--forced-display-flag", f"{t['id']}:{'yes' if e['forced'] else 'no'}"]
        if e.get("commentary"):
            a += ["--commentary-flag", f"{t['id']}:yes"]
        if t["id"] in p["sync"]:
            a += ["--sync", f"{t['id']}:{p['sync'][t['id']]}"]
    if order:
        # mkvmerge sorts by type without it (video first); verify and restore_args count on the source order
        a += ["--track-order", ",".join(f"0:{i}" for i in order if i not in p["drop"])]
    return a + [str(src)]


def backup_args(src, out, drop, tracks):
    a = ["mkvmerge", "-q", "-o", str(out), "--no-video"]
    for kind, opt, none in (("audio", "--audio-tracks", "--no-audio"), ("subtitles", "--subtitle-tracks", "--no-subtitles")):
        ids = [t["id"] for t in tracks if t["type"] == kind and t["id"] in drop]
        a += [opt, ",".join(map(str, ids))] if ids else [none]
    return a + ["--no-chapters", "--no-attachments", "--no-global-tags", str(src)]


def propedit_args(path, p, tracks):
    a = ["mkvpropedit", str(path)]
    uid = {t["id"]: t["uid"] for t in tracks}
    for tid, d in changes(p, tracks).items():
        a += ["--edit", f"track:={uid[tid]}"]
        if "name" in d:
            a += ["--set", f"name={d['name']}"]
        if "default" in d:
            a += ["--set", f"flag-default={int(d['default'])}"]
        if "hi" in d:
            a += ["--set", f"flag-hearing-impaired={int(d['hi'])}"]
        if "forced" in d:
            a += ["--set", f"flag-forced={int(d['forced'])}"]
        if "commentary" in d:
            a += ["--set", "flag-commentary=1"]
        if "language" in d:
            a += ["--set", f"language={d['language']}"]
    return a


def _p(tr):
    return tr.get("properties", {})


def verify(before, after, p):
    """Problems of a written file: exactly the kept tracks, with the planned language, name and default flag; same picture, sound and duration."""
    kept = [t for t in before["tracks"] if t["id"] not in p["drop"]]
    got = after.get("tracks", [])
    problems = [] if len(got) == len(kept) else [f"{len(got)} tracks, expected {len(kept)}"]
    for a, b in zip(kept, got):
        pa, pb = _p(a), _p(b)
        if a["type"] != b["type"]:
            problems.append(f"track {a['id']}: {b['type']}, expected {a['type']}")
            continue
        # an MP4 header can state fewer channels than its E-AC-3 stream carries (7.1 shown as 6): only the MKV side is reliable
        for k in ("pixel_dimensions", "forced_track") if p["convert"] else ("pixel_dimensions", "audio_channels", "audio_sampling_frequency", "forced_track"):
            if bool(pa.get(k)) and pa.get(k) != pb.get(k):
                problems.append(f"track {a['id']} {k} changed")
        if pa.get("tag_number_of_frames") and pb.get("tag_number_of_frames") and pa["tag_number_of_frames"] != pb["tag_number_of_frames"]:
            problems.append(f"track {a['id']}: {pb['tag_number_of_frames']} frames, expected {pa['tag_number_of_frames']}")
        e = p["edits"].get(a["id"])
        if e:
            if (pb.get("track_name") or "") != e["name"]:
                problems.append(f"track {a['id']} name {pb.get('track_name')!r}, expected {e['name']!r}")
            if bool(pb.get("default_track")) != e["default"]:
                problems.append(f"track {a['id']} default flag")
            if "hi" in e and bool(pb.get("flag_hearing_impaired")) != e["hi"]:
                problems.append(f"track {a['id']} hearing-impaired flag")
            if "forced" in e and bool(pb.get("forced_track")) != e["forced"]:
                problems.append(f"track {a['id']} forced flag")
            if norm(pb.get("language")) != (e.get("language") or norm(pa.get("language"))):
                problems.append(f"track {a['id']} language {pb.get('language')}")
    # an MP4 source reports no duration
    length = pgs.length_problem(before, after, kept) if before.get("container", {}).get("properties", {}).get("duration") else None
    return problems + ([length] if length else [])


def size_problem(before, after, freed):
    """The written file must hold what was kept: at least 97 % of the original minus the removed tracks (MP4 sources report no duration)."""
    floor = 0.97 * (before - freed)
    return None if after >= floor else f"{after} bytes, expected at least {floor:.0f}"


def verify_backup(before, drop, backup, size):
    """Problems of removed.mkv: every removed track, same type, language and bytes, not empty."""
    want = [t for t in before["tracks"] if t["id"] in drop]
    got = backup.get("tracks", [])
    problems = [] if size > 0 else ["backup file empty"]
    if len(got) != len(want):
        problems.append(f"backup holds {len(got)} tracks, expected {len(want)}")
    for a, b in zip(want, got):
        if a["type"] != b["type"] or norm(_p(a).get("language")) != norm(_p(b).get("language")):
            problems.append(f"backup track for {a['id']} differs")
        key = "num_index_entries" if _p(a).get("content_encoding_algorithms") else "tag_number_of_bytes"   # compressed source: its byte tag counts stored bytes, the backup is uncompressed
        ba, bb = _p(a).get(key), _p(b).get(key)
        if ba and bb and int(ba) != int(bb):
            problems.append(f"backup track for {a['id']}: {bb} {key}, expected {ba}")
    return problems


def backup_dir(path):
    rel = pathlib.Path(path).relative_to(pathlib.Path(DATA_HOST) / "media")
    return BACKUP / rel.with_suffix("")


def restore_args(current, removed, out, meta):
    """mkvmerge: the cleaned file with its original names, flags, languages and timing, plus removed.mkv, in the original track order."""
    orig = meta["mkvmerge"]["tracks"]
    gone = list(meta.get("removed", []))
    sync = {int(k): v for k, v in (meta.get("sync") or {}).items()}
    kept = [t for t in orig if t["id"] not in gone]
    a = ["mkvmerge", "-q", "-o", str(out)]
    for n, t in enumerate(kept):
        if t["type"] not in ("audio", "subtitles"):
            continue
        p = _p(t)
        a += ["--language", f"{n}:{p.get('language_ietf') or p.get('language') or 'und'}", "--track-name", f"{n}:{p.get('track_name') or ''}",
              "--default-track-flag", f"{n}:{'yes' if p.get('default_track') else 'no'}"]
        if t["type"] == "audio":
            a += ["--commentary-flag", f"{n}:{'yes' if p.get('flag_commentary') else 'no'}"]
        else:
            a += ["--hearing-impaired-flag", f"{n}:{'yes' if p.get('flag_hearing_impaired') else 'no'}", "--forced-display-flag", f"{n}:{'yes' if p.get('forced_track') else 'no'}"]
        if sync.get(t["id"]):
            a += ["--sync", f"{n}:{-sync[t['id']]}"]
    if gone:
        order, k = [], 0
        for t in orig:
            if t["id"] in gone:
                order.append(f"1:{gone.index(t['id'])}")
            else:
                order.append(f"0:{k}")
                k += 1
        a += ["--track-order", ",".join(order)]
    a.append(str(current))
    if gone:
        a.append(str(removed))
    return a


def changed_since(meta, current):
    return [_p(t).get("uid") for t in current.get("tracks", [])] != meta.get("after_uids")


def verify_restore(original, restored):
    a, b = original.get("tracks", []), restored.get("tracks", [])
    problems = [] if len(a) == len(b) else [f"{len(b)} tracks, expected {len(a)}"]
    for x, y in zip(a, b):
        px, py = _p(x), _p(y)
        diff = [k for k in ("track_name", "forced_track", "default_track", "audio_channels", "pixel_dimensions") if (px.get(k) or None) != (py.get(k) or None)]
        if x["type"] != y["type"]:
            diff.append("type")
        if x["type"] != "video" and norm(px.get("language")) != norm(py.get("language")):
            diff.append("language")
        if diff:
            problems.append(f"track {x['id']} differs: {', '.join(diff)}")
    da = original.get("container", {}).get("properties", {}).get("duration") or 0
    db = restored.get("container", {}).get("properties", {}).get("duration") or 0
    if abs(da - db) > 1_000_000_000:
        problems.append(f"duration {db / 1e9:.1f} s, expected {da / 1e9:.1f} s")
    return problems


def run_date(name):
    m = RUN_DIR.match(name)
    return datetime.datetime.strptime(m[1], "%Y%m%d-%H%M").replace(tzinfo=TZ) if m else None


def expired_runs(root, now, days=KEEP_DAYS):
    out = []
    for dirpath, dirs, _files in os.walk(root):
        for d in list(dirs):
            when = run_date(d)
            if when:
                dirs.remove(d)
                if now - when > datetime.timedelta(days=days):
                    out.append(pathlib.Path(dirpath) / d)
    return out


def expire(now=None):
    """Deletes run backups older than KEEP_DAYS and the folders they leave empty."""
    now = now or datetime.datetime.now(TZ)
    gone = 0
    for d in expired_runs(BACKUP, now):
        shutil.rmtree(d)
        gone += 1
        parent = d.parent
        while parent != BACKUP and parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
            parent = parent.parent
    return gone


def latest_run(bdir):
    runs = sorted(d for d in pathlib.Path(bdir).iterdir() if d.is_dir() and RUN_DIR.match(d.name) and not d.name.endswith(".restored")) if pathlib.Path(bdir).is_dir() else []
    return runs[-1] if runs else None


def needs_work(media_info, want):
    """From Radarr/Sonarr media info (codes joined by /), without opening the file: something to drop, and wanted audio to keep."""
    split = lambda s: [norm(x) for x in (s or "").split("/") if x.strip()]
    audio, subs = split(media_info.get("audioLanguages")), split(media_info.get("subtitles"))
    if audio and not any(a in want["audio"] for a in audio):
        return False
    return any(a not in want["audio"] and a not in UNKNOWN for a in audio) or any(s not in want["subs"] and s not in UNKNOWN for s in subs)


def estimate(info, p, size):
    by_id = {t["id"]: _p(t) for t in info.get("tracks", [])}
    freed = sum(int(by_id.get(i, {}).get("tag_number_of_bytes") or 0) for i in p["drop"])
    sec = (3 * size / IO_BYTES_PER_SEC if p["remux"] else 1) + CHECK_SEC
    return {"freed_bytes": freed, "minutes": sec / 60}


def parse_queue_line(line):
    return oa.parse_queue_line(line)


# ---- tools ----

def mkv_info(path):
    return pgs.mkv_info(path)


_runs = itertools.count(1)


def docker(args, name, mem, swap, stdin=None, timeout=3600):
    """Throw-away container: named and memory-limited (host.mem-limits fails on a running container without a limit)."""
    r = subprocess.run(["docker", "run", "--rm", "--name", f"track-cleanup-{name}-{os.getpid()}-{next(_runs)}", *(["-i"] if stdin is not None else []), "--network", "none", "--user", "65534:65534", "--read-only",
                        "--tmpfs", "/tmp", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--memory", mem, "--memory-swap", swap, "--cpus", "2", "--cpu-shares", "2", *args],
                       input=stdin, capture_output=True, text=True, timeout=timeout)
    return r


def sync_image():
    if SYNC_IMAGE:
        return SYNC_IMAGE
    r = subprocess.run(["docker", "inspect", "-f", "{{.Config.Image}}", BAZARR_CONTAINER], capture_output=True, text=True)
    if r.returncode:
        raise ToolError(f"Bazarr image: {r.stderr.strip()}")
    return r.stdout.strip()


def detect(texts):
    """{key: [[code, confidence], ...]} from lingua in the throw-away track-lang container."""
    if not texts:
        return {}
    r = docker([LANG_IMAGE], "lang", "512m", "1g", stdin=json.dumps(texts), timeout=1800)
    if r.returncode:
        raise ToolError(f"language detection: {r.stderr.strip()[-400:]}")
    return json.loads(r.stdout)


FFS = "import sys; from ffsubsync.ffsubsync import main; sys.argv = ['ffs'] + sys.argv[1:]; sys.exit(main())"


def ffs(image, mounts, args):
    vols = sum((["-v", m] for m in mounts), [])
    r = docker([*vols, "-e", "PYTHONPATH=/app/bazarr/bin/libs", "--entrypoint", "/lsiopy/bin/python3", image, "-c", FFS, *args], "ffsubsync", "1g", "2g")
    return r.returncode, r.stdout + r.stderr


def extract(path, ids_ext, work):
    if not ids_ext:
        return
    r = subprocess.run(["mkvextract", str(path), "tracks"] + [f"{i}:{work / ('s%d%s' % (i, e))}" for i, e in ids_ext], capture_output=True, text=True)
    if r.returncode > 1:
        raise ToolError(f"mkvextract {path}: {r.stdout.strip()[-300:]}")


def read_text(p):
    raw = pathlib.Path(p).read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def checks(path, tracks, p, want, work, dry):
    """Language check, then sync check; changes the plan for embedded tracks, returns the external actions and the findings."""
    found = {"language": {}, "sync": {}}
    stem, externals = external_files(path)
    emb = [t for t in tracks if t["type"] == "subtitles" and t["text"] and t["id"] not in p["drop"]]
    extract(path, [(t["id"], EXT.get(t["codec_id"], ".srt")) for t in emb], work)
    texts, ext_of = {}, {}
    for t in emb:
        f = work / f"s{t['id']}{EXT.get(t['codec_id'], '.srt')}"
        if f.exists():
            texts[f"e{t['id']}"] = sub_text(read_text(f), f.suffix)
    for i, x in enumerate(externals):
        ext_of[f"x{i}"] = x
        texts[f"x{i}"] = sub_text(read_text(x), pathlib.Path(x).suffix.lower())
    scores = detect({k: v[:20000] for k, v in texts.items() if len(v) >= MIN_CHARS})
    verdicts, actions = {}, []
    for t in emb:
        v = language_verdict(t["lang"], scores.get(f"e{t['id']}"), len(texts.get(f"e{t['id']}", "")), want["subs"])
        found["language"][f"track {t['id']} ({t['lang']})"] = "/".join(x for x in v if x)
        if v[0] in ("retag", "drop"):
            verdicts[t["id"]] = v
    apply_language(p, tracks, verdicts, want)
    kept_ext = []
    lines = {f"e{t['id']}": (p["edits"].get(t["id"], {}).get("language") or t["lang"], len(texts.get(f"e{t['id']}", "").splitlines())) for t in emb if t["id"] not in p["drop"]}
    for k, x in ext_of.items():
        tagged = external_lang(x, stem)
        v = language_verdict(tagged, scores.get(k), len(texts[k]), want["subs"])
        found["language"][pathlib.Path(x).name] = "/".join(y for y in v if y)
        if v[0] == "drop":
            actions.append({"op": "drop", "file": x})
            continue
        if v[0] == "retag":
            target = external_target(x, stem, v[1])
            if os.path.exists(target):
                actions.append({"op": "drop", "file": x, "why": f"{pathlib.Path(target).name} exists"})
                continue
            actions.append({"op": "rename", "file": x, "to": target})
        kept_ext.append((k, x))
        lines[k] = (v[1] if v[0] == "retag" else norm(tagged), len(texts[k].splitlines()))
    # sync check against the original audio, the speech extracted once
    cands = [t for t in sync_candidates(p, tracks) if (work / f"s{t['id']}{EXT.get(t['codec_id'], '.srt')}").exists()]
    cands = [t for t in cands if len(texts.get(f"e{t['id']}", "").splitlines()) >= MIN_CUES]
    ext_sync = [(k, x) for k, x in kept_ext if ".forced." not in pathlib.Path(x).name and len(texts[k].splitlines()) >= MIN_CUES]
    partial = partial_subs(lines)
    for key, name in [(f"e{t['id']}", f"track {t['id']}") for t in cands] + [(k, pathlib.Path(x).name) for k, x in ext_sync]:
        if key in partial:
            found["sync"][name] = "not checked: much shorter than the full track"
    cands = [t for t in cands if f"e{t['id']}" not in partial]
    ext_sync = [(k, x) for k, x in ext_sync if k not in partial]
    if not cands and not ext_sync:
        return actions, found
    image = sync_image()
    real = pathlib.Path(path)
    (work / "ref.mkv").symlink_to(f"/v/{real.name}")
    os.chmod(work, 0o777)
    for x in work.iterdir():
        if not x.is_symlink():
            os.chmod(x, 0o666)
    rc, log = ffs(image, [f"{real.parent}:/v:ro", f"{work}:/w"], ["/w/ref.mkv", "--reference-stream", reference_stream(p, tracks), "--serialize-speech"])
    if rc or not (work / "ref.npz").exists():
        found["sync"]["error"] = log.strip()[-300:]
        return actions, found
    results = {}
    for t in cands:
        name = f"s{t['id']}{EXT.get(t['codec_id'], '.srt')}"
        _rc, log = ffs(image, [f"{work}:/w"], ["/w/ref.npz", "-i", f"/w/{name}", "--no-fix-framerate", "-o", f"/w/o{t['id']}.srt"])
        off, score = parse_ffs(log)
        v = sync_verdict(off, score)
        found["sync"][f"track {t['id']}"] = {"verdict": v, "offset": off, "score": score}
        results[t["id"]] = (v, off)
    apply_sync(p, results)
    for k, x in ext_sync:
        name = f"{k}{pathlib.Path(x).suffix.lower()}"
        shutil.copyfile(x, work / name)
        os.chmod(work / name, 0o666)
        _rc, log = ffs(image, [f"{work}:/w"], ["/w/ref.npz", "-i", f"/w/{name}", "--no-fix-framerate", "-o", f"/w/o{k}{pathlib.Path(x).suffix.lower()}"])
        off, score = parse_ffs(log)
        v = sync_verdict(off, score)
        found["sync"][pathlib.Path(x).name] = {"verdict": v, "offset": off, "score": score}
        if v == "resync":
            if pathlib.Path(x).suffix.lower() == ".srt":
                act = next((a for a in actions if a["file"] == ext_of[k]), None)
                if act:
                    act["shift"] = off
                else:
                    actions.append({"op": "shift", "file": x, "shift": off})
            else:
                found["sync"][pathlib.Path(x).name]["verdict"] = "report: not srt, not shifted"
    return actions, found


# ---- arr, jellyfin ----

def arr(app):
    return oa.client(APP_CONFIG.format(app=app))


def arr_post(app, path, body):
    xml = pathlib.Path(APP_CONFIG.format(app=app)).read_text()
    get = lambda k: (re.search(f"<{k}>([^<]*)</{k}>", xml) or [None, ""])[1]
    req = urllib.request.Request(f"http://localhost:{get('Port')}{get('UrlBase')}/api/v3{path}", data=json.dumps(body).encode(), method="POST",
                                 headers={"X-Api-Key": get("ApiKey"), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise ToolError(f"{app} POST {path}: {e}") from None


def tag_labels(api):
    return {t["id"]: t["label"] for t in api("/tag")}


def titles():
    """Host path -> {app, id, original, tags, media_info} of every film and episode file."""
    out = {}
    for app in ("radarr", "sonarr"):
        api = arr(app)
        labels = tag_labels(api)
        items = api("/movie") if app == "radarr" else api("/series")
        for it in items:
            base = {"app": app, "id": it["id"], "original": (it.get("originalLanguage") or {}).get("name"), "tags": [labels.get(i, "") for i in it.get("tags", [])], "title": it["title"]}
            files = ([it["movieFile"]] if it.get("movieFile") else []) if app == "radarr" else api("/episodefile", {"seriesId": it["id"]})
            for f in files:
                try:
                    out[oa.host_path(f["path"])] = dict(base, media_info=f.get("mediaInfo") or {}, size=f.get("size") or 0)
                except ValueError:
                    continue
    return out


def title_of(path):
    t = titles().get(str(path))
    if not t:
        raise ToolError(f"not in Radarr/Sonarr: {path}")
    return t


def ssd_path(path):
    """The file on an SSD branch, looked up there directly, or None (on the HDD: never touched, it would spin up)."""
    rel = str(path)[len(DATA_HOST) + 1:]
    for b in pgs.SSD_BRANCHES:
        if os.path.exists(b + rel):
            return b + rel
    return None


def jellyfin_item(path):
    try:
        return pgs.jellyfin_item(path)
    except (ToolError, ValueError):
        return None


def jellyfin_updated(created, deleted=()):
    key = oa.JELLYFIN_KEY.read_text().strip()
    if deleted:
        oa.jellyfin("POST", "/Library/Media/Updated", key, {"Updates": [{"Path": "/media/" + str(pathlib.Path(d).relative_to(pathlib.Path(DATA_HOST) / "media")), "UpdateType": "Deleted"} for d in deleted]})
    oa.refresh_jellyfin(list(created))


def rescan(title, target):
    """After MP4 -> MKV: the app rescans the title and tracks the new file (checked for up to 2 min)."""
    app = title["app"]
    if app == "radarr":
        arr_post(app, "/command", {"name": "RescanMovie", "movieId": title["id"]})
    else:
        arr_post(app, "/command", {"name": "RescanSeries", "seriesId": title["id"]})
    api = arr(app)
    for _ in range(24):
        time.sleep(5)
        if app == "radarr":
            f = api(f"/movie/{title['id']}").get("movieFile") or {}
            paths = [f.get("path")]
        else:
            paths = [f["path"] for f in api("/episodefile", {"seriesId": title["id"]})]
        if any(p and oa.host_path(p) == str(target) for p in paths):
            return "tracked"
    return "not tracked yet (check the app)"


# ---- run ----

def report(entry):
    try:
        APPDATA.mkdir(parents=True, exist_ok=True)
        with open(REPORTS, "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(entry, at=datetime.datetime.now(TZ).isoformat(timespec="seconds")), ensure_ascii=False) + "\n")
    except OSError:
        pass


def free_bytes(path):
    s = os.statvfs(path)
    return s.f_bavail * s.f_frsize


def write_meta(run, meta):
    tmp = run / "tracks.tmp"
    tmp.write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    os.replace(tmp, run / "tracks.json")


def summary(p, tracks):
    by = {t["id"]: t for t in tracks}
    return {"drop": [f"{by[i]['type'][0]}{i} {by[i]['lang']}{' forced' if by[i]['forced'] else ''}{' ' + by[i]['name'] if by[i]['name'] else ''}" for i in p["drop"]],
            "keep": [f"{by[i]['type'][0]}{i} {e.get('language') or by[i]['lang']} {e['name']!r}{' default' if e['default'] else ''}" for i, e in p["edits"].items()],
            "sync": {str(k): v for k, v in p["sync"].items()}, "convert": p["convert"], "remux": p["remux"]}


def apply_externals(actions, run, record):
    """Each external subtitle is copied to the backup, then changed, and recorded in tracks.json right away (restore finds it even if a later one fails)."""
    if not actions:
        return
    (run / "externals").mkdir(exist_ok=True)
    for a in actions:
        src = a["file"]
        keep = run / "externals" / pathlib.Path(src).name
        shutil.copy2(src, keep)
        if os.path.getsize(keep) != os.path.getsize(src):
            raise ToolError(f"backup of {src} differs in size")
        rec = dict(a, backup=str(keep))
        dest = a.get("to") or src
        if a["op"] == "drop":
            os.unlink(src)
        else:
            text = read_text(src)
            if a.get("shift"):
                text = shift_srt(text, a["shift"])
            st = os.stat(src)
            with open(dest + ".tc-tmp", "w", encoding="utf-8") as f:
                f.write(text)
            os.chown(dest + ".tc-tmp", st.st_uid, st.st_gid)
            os.chmod(dest + ".tc-tmp", st.st_mode & 0o7777)
            os.replace(dest + ".tc-tmp", dest)
            if dest != src:
                os.unlink(src)
        record(rec)


def discard_run(run):
    """A run whose file was never changed: its backup goes again, so restore never picks it."""
    for f in (run / "removed.mkv", run / "tracks.json", run / "tracks.tmp"):
        f.unlink(missing_ok=True)
    run.rmdir()


def change(path, real, st, info, p, tracks):
    """Remux (or edit in place), verified before it replaces the file; returns the file's path afterwards."""
    final = path
    if p["remux"]:
        target_real = real.with_suffix(".mkv")
        if p["convert"] and (os.path.exists(p["target"]) or target_real.exists()):
            raise ToolError(f"{p['target']} exists, MP4 not converted")
        tmp = real.with_name(f".{real.stem}.tc-tmp.mkv")
        r = subprocess.run(remux_args(real, tmp, p, tracks, [t["id"] for t in info.get("tracks", [])]), capture_output=True, text=True)
        if r.returncode > 1:
            tmp.unlink(missing_ok=True)
            raise RemuxError(f"mkvmerge remux {path}: {r.stdout.strip()[-300:]} {r.stderr.strip()}")
        problems = verify(info, mkv_info(tmp), p)
        freed = estimate(info, p, st.st_size)["freed_bytes"]
        if p["convert"] and (freed or not p["drop"]):
            small = size_problem(st.st_size, tmp.stat().st_size, freed)
            problems += [small] if small else []
        if problems:
            tmp.unlink(missing_ok=True)
            raise RemuxError(f"remux of {path} not verified, original kept: {'; '.join(problems)}")
        pgs.replace_file(tmp, target_real, st)
        if p["convert"]:
            os.unlink(real)
            final = p["target"]
    else:
        r = subprocess.run(propedit_args(path, p, tracks), capture_output=True, text=True)
        os.utime(real, ns=(st.st_atime_ns, st.st_mtime_ns))
        if r.returncode != 0:
            raise ToolError(f"mkvpropedit {path}: {r.stdout.strip()[-300:]}")
    return final


def handle(path, dry, title=None):
    """One file: plan, language and sync check, backup, change, verify."""
    path = str(path)
    title = title or title_of(path)
    want = wanted(title["original"], title["tags"], load_languages())
    st = os.stat(path)
    info = mkv_info(path)
    tracks = parse_tracks(info)
    p = plan(path, tracks, want, st.st_nlink)
    out = {"path": path, "title": title.get("title")}
    if p["action"] == "skip":
        if p.get("report") and not dry:
            report({"path": path, "skip": p["reason"]})
        return dict(out, skip=p["reason"])
    item = jellyfin_item(path)
    if item and pgs.playing(item["Id"]):
        return dict(out, skip="playing right now, later")
    WORK.mkdir(parents=True, exist_ok=True)
    work = pathlib.Path(tempfile.mkdtemp(dir=WORK))
    try:
        actions, found = checks(path, tracks, p, want, work, dry)
        out.update(summary(p, tracks), checks=found, externals=[{k: (pathlib.Path(v).name if k in ("file", "to") else v) for k, v in a.items()} for a in actions],
                   size_before=st.st_size, est=estimate(info, p, st.st_size))
        issues = {k: v for k, v in found["sync"].items() if isinstance(v, dict) and v["verdict"] not in ("ok", "resync")}
        if issues and not dry:
            report({"path": path, "sync": issues})
        if dry or (p["action"] == "ok" and not actions):
            out["result"] = "dry run" if dry else "nothing to change"
            return out
        real = pgs.branch_path(path)
        if p["remux"] and free_bytes(real.parent) < st.st_size + FREE_MARGIN:
            raise ToolError(f"not enough free disk space on {real.parent} for a copy of {st.st_size / 1e9:.1f} GB")
        run = backup_dir(path) / datetime.datetime.now(TZ).strftime("%Y%m%d-%H%M")
        run.mkdir(parents=True, exist_ok=False)
        meta = {"file": path, "target": p["target"], "convert": p["convert"], "mkvmerge": info, "removed": p["drop"], "sync": {str(k): v for k, v in p["sync"].items()},
                "edits": {str(k): v for k, v in p["edits"].items()}, "externals": [], "after_uids": None}
        if p["drop"]:
            removed = run / "removed.mkv"
            r = subprocess.run(backup_args(path, removed, p["drop"], tracks), capture_output=True, text=True)
            if r.returncode > 1:
                raise ToolError(f"backup of the removed tracks: {r.stdout.strip()[-300:]}")
            problems = verify_backup(info, p["drop"], mkv_info(removed), removed.stat().st_size)
            if problems:
                raise ToolError("backup not verified, file unchanged: " + "; ".join(problems))
            out["backup_bytes"] = removed.stat().st_size
        write_meta(run, meta)
        out["backup"] = str(run)
        final = path
        try:
            final = change(path, real, st, info, p, tracks)
        except Exception:
            discard_run(run)
            raise
        after = mkv_info(final)
        problems = verify(info, after, p)
        if problems:
            raise ReplacedError(f"written file {final} not verified (restore from {run}): {'; '.join(problems)}")
        meta["after_uids"] = [_p(t).get("uid") for t in after.get("tracks", [])]
        meta["file"] = final
        write_meta(run, meta)
        apply_externals(actions, run, lambda rec: (meta["externals"].append(rec), write_meta(run, meta)))
        out.update(result="changed", file=final, size_after=os.stat(final).st_size)
        try:
            jellyfin_updated([final], [path] if p["convert"] else [])
            if p["convert"]:
                out["arr"] = rescan(title, final)
        except (ToolError, oa.ToolError, OSError, KeyError, StopIteration, ValueError) as e:
            out["refresh_error"] = str(e)
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


def resolve(path):
    """A converted MP4's path leads to its MKV."""
    path = str(path)
    if not os.path.exists(path) and path.lower().endswith(".mp4"):
        return path[:-4] + ".mkv"
    return path


def restore(path):
    path = resolve(path)
    run = latest_run(backup_dir(path))
    if not run:
        raise ToolError(f"no backup for {path}")
    meta = json.loads((run / "tracks.json").read_text())
    current = mkv_info(path)
    if meta.get("after_uids") is None:
        raise ToolError(f"{run}: the run did not finish, file unchanged by it?")
    if changed_since(meta, current):
        raise ToolError(f"{path} changed after the cleanup (another job or a later run): restore that first")
    item = jellyfin_item(path)
    if item and pgs.playing(item["Id"]):
        return {"path": path, "skip": "playing right now, later"}
    removed = run / "removed.mkv"
    if meta["removed"] and not removed.is_file():
        raise ToolError(f"backup missing: {removed}")
    st = os.stat(path)
    real = pgs.branch_path(path)
    tmp = real.with_name(f".{real.stem}.tc-tmp.mkv")
    r = subprocess.run(restore_args(real, removed, tmp, meta), capture_output=True, text=True)
    if r.returncode > 1:
        tmp.unlink(missing_ok=True)
        raise RemuxError(f"mkvmerge restore {path}: {r.stdout.strip()[-300:]}")
    problems = verify_restore(meta["mkvmerge"], mkv_info(tmp))
    if problems:
        tmp.unlink(missing_ok=True)
        raise RemuxError(f"restore of {path} not verified, file kept as it was: {'; '.join(problems)}")
    pgs.replace_file(tmp, real, st)
    back = []
    for x in meta.get("externals", []):
        if x.get("to") and os.path.exists(x["to"]):
            os.unlink(x["to"])
        shutil.copy2(x["backup"], x["file"])
        back.append(pathlib.Path(x["file"]).name)
    run.rename(run.with_name(run.name + ".restored"))
    try:
        jellyfin_updated([path])
    except (ToolError, oa.ToolError, OSError, ValueError) as e:
        return {"path": path, "result": "restored", "tracks": meta["removed"], "externals": back, "refresh_error": str(e)}
    return {"path": path, "result": "restored", "tracks": meta["removed"], "externals": back, "run": run.name}


def locked(fn, *args):
    fd = pgs.media_lock()
    try:
        return fn(*args)
    finally:
        os.close(fd)


def update_state(path, res):
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    try:
        st = os.stat(res.get("file") or path)
        state[str(path)] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "result": res.get("result") or res.get("skip") or "error"}
    except OSError:
        state.pop(str(path), None)
    APPDATA.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    os.replace(tmp, STATE)


def library(dry, until, limit):
    """One file at a time; a refused one (original kept) is remembered and left alone until it changes. Returns the number of refused files."""
    stop = pgs.deadline(datetime.datetime.now(TZ), until) if until else None
    if not dry:
        print(json.dumps({"expired_runs": expire()}), flush=True)
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    table = load_languages()
    totals = {"files": 0, "drop_audio": 0, "drop_subs": 0, "freed_bytes": 0, "minutes": 0.0, "convert": 0, "hdd_files": 0, "hdd_bytes": 0, "left_alone": 0, "skipped": 0, "ssd_freed_bytes": 0}
    done = refused = in_a_row = 0
    for path, t in sorted(titles().items()):
        want = wanted(t["original"], t["tags"], table)
        mp4 = path.lower().endswith(".mp4")
        if want is None or not (needs_work(t["media_info"], want) or mp4) or TEST_FILM in path:
            continue
        try:
            if not ssd_path(path):
                totals["hdd_files"] += 1
                totals["hdd_bytes"] += t["size"]
                if dry:
                    print(json.dumps({"path": path, "hdd": True, "media_info": {k: t["media_info"].get(k) for k in ("audioLanguages", "subtitles")}}, ensure_ascii=False), flush=True)
                continue
            st = os.stat(path)
            if pgs.done_before(state.get(path), st):
                totals["skipped"] += 1
                continue
            info = mkv_info(path)
            tracks = parse_tracks(info)
            p = plan(path, tracks, want, st.st_nlink)
            if p["action"] != "do":
                totals["left_alone" if p.get("report") else "skipped"] += 1
                print(json.dumps({"path": path, p["action"]: p.get("reason", "nothing to drop")}, ensure_ascii=False), flush=True)
                continue
            est = estimate(info, p, st.st_size)
            if dry:
                by = {x["id"]: x for x in tracks}
                totals["files"] += 1
                totals["drop_audio"] += sum(1 for i in p["drop"] if by[i]["type"] == "audio")
                totals["drop_subs"] += sum(1 for i in p["drop"] if by[i]["type"] == "subtitles")
                totals["freed_bytes"] += est["freed_bytes"]
                totals["minutes"] += est["minutes"]
                totals["convert"] += int(p["convert"])
                print(json.dumps({"path": path, "drop": summary(p, tracks)["drop"], "freed_mb": round(est["freed_bytes"] / 1e6, 1), "minutes": round(est["minutes"], 1)}, ensure_ascii=False), flush=True)
                continue
            if stop and time.time() + est["minutes"] * 60 > stop:
                print(json.dumps({"path": path, "skip": f"estimate {est['minutes']:.0f} min ends after {until}"}), flush=True)
                continue
            res = locked(handle, path, False, t)
            print(json.dumps(res, ensure_ascii=False), flush=True)
            update_state(path, res)
            if res.get("result"):
                in_a_row = 0
            if res.get("result") == "changed":
                done += 1
            if limit and done >= limit:
                break
        except ReplacedError:
            raise
        except RemuxError as e:
            print(json.dumps({"path": path, "error": str(e)}, ensure_ascii=False), flush=True)
            report({"path": path, "error": str(e)})
            update_state(path, {"result": "refused"})
            refused += 1
            in_a_row += 1
            if in_a_row == pgs.MAX_REFUSED:
                print(json.dumps({"error": f"{in_a_row} files refused in a row", "stopped": True}), flush=True)
                break
        except (ToolError, oa.ToolError, OSError, subprocess.SubprocessError, ValueError, KeyError) as e:
            print(json.dumps({"path": path, "error": str(e)}, ensure_ascii=False), flush=True)
            if not dry:
                report({"path": path, "error": str(e)})
    if dry:
        totals["ssd_freed_bytes"] = totals["freed_bytes"]
        print(json.dumps({"totals": dict(totals, minutes=round(totals["minutes"]), freed_gb=round(totals["freed_bytes"] / 1e9, 1), hdd_gb=round(totals["hdd_bytes"] / 1e9, 1))}), flush=True)
    return refused


def goes_on(res):
    """A file the import queue handled (changed, unchanged or skipped for now) goes on to the import chain; errors and the test film do not."""
    path = res.get("file") or res.get("path")
    return bool(path) and "error" not in res and TEST_FILM not in path


def hand_on(path, queue=CHAIN_QUEUE):
    queue = pathlib.Path(queue)
    queue.parent.mkdir(parents=True, exist_ok=True)
    with open(queue, "a") as f:
        f.write(f"{path}\n")


def queue():
    """The files Radarr/Sonarr queued on import (track-cleanup.queue), each once its ClamAV scan is over; still scanning: kept in track-cleanup.wait."""
    rc = 0
    table = load_languages()
    for app in ("radarr", "sonarr"):
        cfg = pathlib.Path(APP_CONFIG.format(app=app)).parent
        if not any((cfg / f"track-cleanup.{k}").exists() for k in ("queue", "queue.work", "wait")):
            continue
        now = time.time()
        items = oa.claim_wait(str(cfg / "track-cleanup.wait"), now) + [(i, p, now) for i, p in oa.claim_queue(str(cfg / "track-cleanup.queue"))]
        waiting, seen, labels = [], set(), None
        try:
            api = arr(app)
            labels = tag_labels(api)
        except oa.ToolError as e:
            print(json.dumps({"app": app, "error": str(e)}), flush=True)
            oa.write_wait(str(cfg / "track-cleanup.wait"), items)
            rc = 1
            continue
        for ident, app_path, since in items:
            if (ident, app_path) in seen:
                continue
            seen.add((ident, app_path))
            try:
                it = api(("/movie/" if app == "radarr" else "/series/") + ident)
                path = oa.host_path(app_path)
                st = os.stat(path)
                links = oa.queue_links(path, st)
                if links and not all(oa.scan_checked(x) for x in links):
                    waiting.append((ident, app_path, since))
                    continue
                title = {"app": app, "id": int(ident), "original": (it.get("originalLanguage") or {}).get("name"), "tags": [labels.get(i, "") for i in it.get("tags", [])], "title": it["title"]}
                if links and st.st_nlink - len(links) <= 1:
                    print(json.dumps({"path": path, "wait": "ClamAV link still there"}), flush=True)
                    waiting.append((ident, app_path, since))
                    continue
                res = locked(handle, path, False, title)
                print(json.dumps(res, ensure_ascii=False), flush=True)
                if goes_on(res):
                    hand_on(res.get("file") or res["path"])
            except FileNotFoundError:
                print(json.dumps({"app": app, "path": app_path, "skip": "file gone (replaced or blocked since)"}), flush=True)
            except RemuxError as e:
                print(json.dumps({"path": app_path, "error": str(e), "stopped": True}), flush=True)
                report({"path": app_path, "error": str(e)})
                rc = 1
            except (ToolError, oa.ToolError, OSError, subprocess.SubprocessError, ValueError, KeyError) as e:
                print(json.dumps({"path": app_path, "error": str(e)}, ensure_ascii=False), flush=True)
                report({"path": app_path, "error": str(e)})
                rc = 1
        oa.write_wait(str(cfg / "track-cleanup.wait"), waiting)
    return rc


def main(argv):
    dry = "--dry-run" in argv
    if argv[:1] == ["library"]:
        try:
            refused_now = library(dry, pgs.option(argv, "--until"), int(pgs.option(argv, "--limit") or 0))
        except RemuxError as e:
            print(json.dumps({"error": str(e), "stopped": True}), flush=True)
            report({"error": str(e), "stopped": True})
            return 1
        return 1 if refused_now else 0
    if "--queue" in argv:
        return queue()
    if argv[:1] == ["restore"]:
        rc = 0
        for f in argv[1:]:
            try:
                print(json.dumps(locked(restore, f), ensure_ascii=False), flush=True)
            except (ToolError, oa.ToolError, OSError, subprocess.SubprocessError, KeyError, ValueError) as e:
                print(json.dumps({"path": f, "error": str(e)}, ensure_ascii=False), flush=True)
                rc = 1
        return rc
    files = [a for a in argv if not a.startswith("--")]
    if not files:
        print(__doc__, file=sys.stderr)
        return 2
    rc = 0
    for f in files:
        try:
            print(json.dumps(locked(handle, f, dry) if not dry else handle(f, dry), ensure_ascii=False), flush=True)
        except RemuxError as e:
            print(json.dumps({"path": f, "error": str(e), "stopped": True}), flush=True)
            return 1
        except (ToolError, oa.ToolError, OSError, subprocess.SubprocessError) as e:
            print(json.dumps({"path": f, "error": str(e)}, ensure_ascii=False), flush=True)
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
