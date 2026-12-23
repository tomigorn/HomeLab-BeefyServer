#!/usr/bin/env python3
"""Picture subtitles (PGS) to text (docs/specs/pgs-subtitles.md): every PGS track of a film or episode mkv becomes a checked SRT next to the video (<name>.<lang>[.forced].srt, Bazarr's naming), then the mkv is remuxed without those PGS tracks (mkvmerge, mtime kept) and Jellyfin re-probes the item.
A PGS track with a text twin (same language and forced flag, embedded or external) is only dropped, no OCR. Without one it is decoded here and read by Tesseract (image pgs-ocr:local, throw-away container: nobody, no network, read-only). The SRT is kept only if the automatic check passes (OCR confidence, lines vs. picture events, timing coverage, garbage characters); otherwise the PGS track stays and the rejected SRT goes to the backup folder for a look.
A failed track whose language is outside the title's Bazarr profile gets one Bazarr search for that language (enabled in Bazarr first if needed and listed in BAZARR_LANGS for language-policy.sh), recorded in state.json so it is never repeated for the same file and track.
Every removed PGS track is kept as .sup under BACKUP (with the original mkvmerge -J in tracks.json) before the remux; the remux is verified before it replaces the file.
Skips: not mkv, still seeding (hard links), playing right now, the test film Nosferatu. VobSub tracks are left alone.
Usage: scripts/pgs-subtitles.py [--dry-run] FILE...            one or more files (root: docker, file owners; host paths under /srv/video/media), under the media lock:
         flock -w 1800 /run/lock/beefy-media.lock sudo scripts/pgs-subtitles.py FILE
       scripts/pgs-subtitles.py library [--dry-run] [--until HH:MM] [--limit N]
                                                               every film/episode with PGS, one at a time (takes the media lock per file); --dry-run lists file, tracks to OCR/drop, est. minutes and backup size, then totals
       scripts/pgs-subtitles.py restore FILE...                puts the backed-up PGS tracks back (mtime kept) and removes the SRTs written for them
Image: sudo docker build --network host -t pgs-ocr:local Docker/Movie-Downloads/scripts/pgs-ocr"""
import datetime
import fcntl
import itertools
import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

DATA_HOST = os.environ.get("PS_DATA_HOST", "/srv/video")
BACKUP = pathlib.Path(os.environ.get("PS_BACKUP", "/srv/appdata/pgs-subtitles/backup"))
WORK = pathlib.Path(os.environ.get("PS_WORK", "/srv/appdata/pgs-subtitles/work"))
JELLYFIN = os.environ.get("PS_JELLYFIN", "http://127.0.0.1:8096")
JELLYFIN_KEY = pathlib.Path(os.environ.get("PS_JELLYFIN_KEY", pathlib.Path(__file__).resolve().parent.parent.parent / "Jellyfin" / "secrets" / "api-key"))
BAZARR = os.environ.get("PS_BAZARR", "http://127.0.0.1:6767")
BAZARR_KEY = pathlib.Path(os.environ.get("PS_BAZARR_KEY", pathlib.Path(__file__).resolve().parent.parent / "secrets" / "hook" / "bazarr.apikey"))
BAZARR_LANGS = pathlib.Path(os.environ.get("PS_BAZARR_LANGS", "/srv/appdata/pgs-subtitles/bazarr-languages.txt"))
BAZARR_DATA = "/data"   # DATA_HOST inside the Bazarr container
OCR_IMAGE = os.environ.get("PS_OCR_IMAGE", "pgs-ocr:local")
OCR_USER = "65534:65534"
BEST_TESSDATA = "/usr/share/tessdata_best"
FAST_TESSDATA = "/usr/share/tesseract-ocr/5/tessdata"   # Debian's fast English, the second pass
TEST_FILM_TMDB = "653"
TZ = ZoneInfo("Europe/Zurich")

PAD = 10            # white border around each subtitle picture
MIN_CONF = 75       # mean Tesseract word confidence, weighted by characters
MIN_LINES = 0.95    # picture events that gave text
MIN_COVER = 0.95    # display time of the events that gave text
MAX_GARBAGE = 0.005 # characters no subtitle uses
MAX_SUSPECT = 0.01  # word-final l/I that are a known word plus one letter (an unread !), per picture event
MAX_SLASH = 0.01    # lone / or / at a word start (an italic capital I), per picture event
LAST_EVENT = 5.0    # display time of a last event that is never cleared
OCR_SEC_PER_EVENT = 0.025          # per picture and model pass, tessdata_best (test runs 2026-12-04)
IO_BYTES_PER_SEC = 250_000_000     # extract (read) + remux (read + write) = 3 passes over the file
TRACK_BYTES = 11_500_000           # test run average per PGS track, for tracks without statistics
TRACK_EVENTS = 700
STATE = pathlib.Path(os.environ.get("PS_STATE", "/srv/appdata/pgs-subtitles/state.json"))
MEDIA_LOCK = "/run/lock/beefy-media.lock"
SSD_BRANCHES = ("/srv/.disks/ssd-hot/", "/srv/.disks/ssd-hot2/")

NORM = {"ger": "deu", "fre": "fra", "dut": "nld", "cze": "ces", "slo": "slk", "rum": "ron", "gre": "ell", "chi": "zho", "per": "fas", "mac": "mkd",
        "alb": "sqi", "ice": "isl", "baq": "eus", "geo": "kat", "arm": "hye", "may": "msa", "wel": "cym", "bur": "mya", "tib": "bod"}
TWO = {"eng": "en", "deu": "de", "fra": "fr", "spa": "es", "por": "pt", "ita": "it", "nld": "nl", "dan": "da", "swe": "sv", "nor": "no", "nob": "nb",
       "nno": "nn", "fin": "fi", "pol": "pl", "ces": "cs", "slk": "sk", "hun": "hu", "ron": "ro", "bul": "bg", "ell": "el", "tur": "tr", "ukr": "uk",
       "rus": "ru", "hrv": "hr", "srp": "sr", "slv": "sl", "est": "et", "lav": "lv", "lit": "lt", "isl": "is", "cat": "ca", "glg": "gl", "eus": "eu",
       "ara": "ar", "heb": "he", "hin": "hi", "ind": "id", "msa": "ms", "vie": "vi", "tha": "th", "kor": "ko", "jpn": "ja", "zho": "zh", "fas": "fa",
       "mkd": "mk", "sqi": "sq", "bos": "bs", "kat": "ka", "hye": "hy", "gle": "ga", "cym": "cy", "lat": "la", "afr": "af", "swa": "sw", "tam": "ta",
       "tel": "te", "mal": "ml", "kan": "kn", "mar": "mr", "pan": "pa", "urd": "ur", "ben": "bn", "nep": "ne", "mon": "mn", "tgl": "tl"}
FROM_TWO = {v: k for k, v in TWO.items()}
KNOWN3 = set(TWO) | {"fil", "und"}
TESS = {c: c for c in ("eng deu fra spa por ita nld dan swe nor fin pol ces slk hun ron bul ell tur ukr rus hrv srp slv est lav lit isl cat glg eus "
                       "ara heb hin ind msa vie tha kor jpn").split()}
TESS.update({"nob": "nor", "nno": "nor", "zho": "chi_sim+chi_tra", "und": "eng"})
TEXT_EXT = (".srt", ".ass", ".ssa", ".vtt")
# Subtitle-Translate's machine translations (its MARK): never a text twin.
TRANSLATED = re.compile(r"\.(German|English) \(translated\)\.(de|en)(\.hi)?\.srt$")
SECONDARY = re.compile(r"sdh|\bcc\b|hearing|signs|songs|commentary", re.I)
SDH = re.compile(r"sdh|\bcc\b|hearing|hörgeschädigt", re.I)
SIGNS = re.compile(r"\bsigns?\b|\bsongs?\b|\bs\s*&\s*s\b", re.I)
VARIANTS = [(re.compile(r"castilian|castellano|españa|spain|iberian|european|portugal", re.I), "europe"),
            (re.compile(r"latin[ -]?american?|latino|latam|mexic\w*", re.I), "latam"), (re.compile(r"brazil\w*|brasil\w*", re.I), "brazil"),
            (re.compile(r"parisian", re.I), "france"), (re.compile(r"canad\w*|qu[eé]bec\w*", re.I), "canada"), (re.compile(r"simplified", re.I), "simplified"),
            (re.compile(r"traditional", re.I), "traditional"), (re.compile(r"cantonese", re.I), "cantonese"), (re.compile(r"mandarin", re.I), "mandarin"),
            (re.compile(r"flemish", re.I), "flemish")]
REGIONS = {"es": "europe", "419": "latam", "mx": "latam", "la": "latam", "br": "brazil", "pt": "europe", "ca": "canada", "fr": "france",
           "hans": "simplified", "cn": "simplified", "sg": "simplified", "hant": "traditional", "tw": "traditional", "hk": "traditional"}
LATIN = set("eng deu fra spa por ita nld dan swe nor nob nno fin pol ces slk hun ron hrv slv est lav lit isl cat glg eus ind msa vie tur".split())
MAX_REFUSED = 3       # refusals in a row that end a library run: more likely the script or the disk than the films
ALLOWED = set(".,!?;:'\"-–—…()[]♪♫#&%/*+=«»„“”‘’‚¡¿$€£°`´")


class ToolError(Exception):
    pass


class RemuxError(ToolError):
    """A new file that failed or was not proven good; the original is still there."""


class ReplacedError(RemuxError):
    """A file found bad after it took the original's place."""


def norm_lang(code):
    c = (code or "und").lower()
    return NORM.get(c, c)


def lang_token(token):
    t = token.lower().split("-")[0]
    if len(t) == 2:
        return FROM_TWO.get(t)
    t = NORM.get(t, t)
    return t if t in KNOWN3 else None


def variant_of(title):
    """(variant key, slug of the matched words) named in a track title, or (None, None)."""
    for rx, key in VARIANTS:
        m = rx.search(title or "")
        if m:
            return key, slug(m.group(0))
    return None, None


def signs_songs(title):
    """A title that marks a signs/songs-only track (no dialogue)."""
    return bool(SIGNS.search(title or ""))


def parse_tracks(info):
    out = []
    for tr in info.get("tracks", []):
        if tr.get("type") != "subtitles":
            continue
        p = tr.get("properties", {})
        codec = p.get("codec_id") or ""
        name = p.get("track_name") or ""
        out.append({"id": tr["id"], "codec_id": codec, "lang": norm_lang(p.get("language")), "forced": bool(p.get("forced_track")), "name": name,
                    "sdh": bool(p.get("flag_hearing_impaired")) or bool(SDH.search(name)), "variant": variant_of(name)[0], "signs": signs_songs(name),
                    "pgs": codec == "S_HDMV/PGS", "text": codec.startswith("S_TEXT")})
    return out


def external_subs(path, names):
    """(language, forced, sdh, variant, signs/songs) of every external text subtitle of the video among names (full paths), machine translations left out."""
    stem = str(path)[:-len(pathlib.Path(path).suffix)] + "."
    out = []
    for n in names:
        n = str(n)
        ext = pathlib.Path(n).suffix.lower()
        if not n.startswith(stem) or ext not in TEXT_EXT or TRANSLATED.search(n):
            continue
        tokens = n[len(stem):-len(ext)].split(".")
        low = [t.lower() for t in tokens]
        lang = next((x for x in map(lang_token, tokens) if x), None)
        region = next((t.split("-", 1)[1] for t in low if "-" in t and lang_token(t)), None)
        if lang:
            out.append((lang, "forced" in low, any(t in ("sdh", "hi", "cc") for t in low), REGIONS.get(region), signs_songs(n[len(stem):-len(ext)])))
    return out


def slug(title):
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"\bpgs\b", "", title, flags=re.I).lower()).strip("-")


def srt_name(path, lang, forced, taken, title="", tid=None, sdh=None):
    """<stem>.<lang>[.<variant>][.signs-songs][.sdh][.forced].srt; a second track with the same name gets its title or track<id> before the flag."""
    stem = str(path)[:-len(pathlib.Path(path).suffix)]
    lang = norm_lang(lang)
    code, flag = TWO.get(lang, lang), ".forced" if forced else ""
    variant = variant_of(title)[1]
    sdh = bool(SDH.search(title or "")) if sdh is None else sdh
    cand = f"{stem}.{code}{'.' + variant if variant else ''}{'.signs-songs' if signs_songs(title) else ''}{'.sdh' if sdh else ''}{flag}.srt"
    if cand not in taken:
        return cand
    s = "sdh" if SDH.search(title or "") else slug(title or "")
    if s:
        cand = f"{stem}.{code}.{s}{flag}.srt"
        if cand not in taken:
            return cand
    return f"{stem}.{code}.track{tid}{flag}.srt"


def plan(path, tracks, externals, tmdb, nlink, playing):
    if not str(path).lower().endswith(".mkv"):
        return {"action": "skip", "reason": "not mkv"}
    if str(tmdb or "") == TEST_FILM_TMDB or f"[tmdbid-{TEST_FILM_TMDB}]" in str(path):
        return {"action": "skip", "reason": "test film Nosferatu"}
    if nlink > 1:
        return {"action": "skip", "reason": "still seeding (hard links), later"}
    if playing:
        return {"action": "skip", "reason": "playing right now, later"}
    pics = [t for t in tracks if t["pgs"]]
    if not pics:
        return {"action": "skip", "reason": "no PGS tracks"}
    have = {(t["lang"], t["forced"], t["sdh"], t["variant"], t["signs"]) for t in tracks if t["text"]} | set(external_subs(path, externals))
    taken = {str(x) for x in externals}
    planned = {}
    for t in sorted(pics, key=lambda t: bool(SECONDARY.search(t["name"]))):
        if (t["lang"], t["forced"], t["sdh"], t["variant"], t["signs"]) in have:
            planned[t["id"]] = dict(t, op="drop")
        else:
            name = srt_name(path, t["lang"], t["forced"], taken, t["name"], t["id"], t["sdh"])
            taken.add(name)
            planned[t["id"]] = dict(t, op="ocr", srt=name)
    return {"action": "do", "tracks": [planned[t["id"]] for t in pics]}


def garbage_ratio(text):
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    return sum(1 for c in chars if not (c.isalnum() or c in ALLOWED)) / len(chars)


def fix_ocr(text):
    """Tesseract reads a sans-serif capital I as a pipe; subtitles never contain one."""
    return text.replace("|", "I")


def second_pass(lang):
    """The fast English model reads ! where the best models (English included) sometimes read l or I; only for Latin-script languages."""
    return "eng" if norm_lang(lang) in LATIN else None


def bang_fix(primary, english):
    """A word that ends in l/I in the primary reading and in ! in the English reading of the same picture (same line, same word position, same length) gets the !."""
    pl, el = primary.split("\n"), english.split("\n")
    if len(pl) != len(el):
        return primary
    out = []
    for x, y in zip(pl, el):
        xs, ys = x.split(" "), y.split(" ")
        if len(xs) == len(ys):
            xs = [u[:-1] + "!" if len(u) == len(v) > 1 and u[-1] in "lI" and v[-1] == "!" else u for u, v in zip(xs, ys)]
        out.append(" ".join(xs))
    return "\n".join(out)


def suspects(text, words):
    """Words ending in l/I that are not in the word list while the word without that letter is: most likely an unread !."""
    return [w for w in re.findall(r"[^\W\d_]+", text) if len(w) > 1 and w[-1] in "lI" and w.lower() not in words and w[:-1].lower() in words]


def slash_garbage(text):
    """Words with a lone / or a / at their start (after no letter or digit): Tesseract reads an italic capital I as /."""
    return [w for w in text.split() if re.search(r"(?<![^\W_])/", w)]


def check(events, cues, words=None):
    """The automatic SRT check: cues are the OCR results per picture event (empty text where nothing was read); words: the language's word list."""
    if not events:
        return {"ok": False, "reasons": ["no picture events"], "metrics": {}}
    texted = [c for c in cues if c["text"].strip()]
    weight = lambda c: len("".join(c["text"].split()))
    chars = sum(weight(c) for c in texted)
    conf = sum(c["conf"] * weight(c) for c in texted) / chars if chars else 0.0
    lines = len(texted) / len(events)
    total = sum(max(0.0, e["end"] - e["start"]) for e in events)
    cover = sum(max(0.0, c["end"] - c["start"]) for c in texted) / total if total else 0.0
    garbage = garbage_ratio("".join(c["text"] for c in texted))
    sus = [w for c in texted for w in suspects(c["text"], words)] if words else []
    slashes = [w for c in texted for w in slash_garbage(c["text"])]
    reasons = []
    if conf < MIN_CONF:
        reasons.append(f"OCR confidence {conf:.0f} < {MIN_CONF}")
    if lines < MIN_LINES:
        reasons.append(f"lines {len(texted)} of {len(events)} picture events")
    if cover < MIN_COVER:
        reasons.append(f"timing coverage {cover:.0%}")
    if garbage > MAX_GARBAGE:
        reasons.append(f"garbage characters {garbage:.1%}")
    if len(sus) / len(events) > MAX_SUSPECT:
        reasons.append(f"word-final l/I for ! in {len(sus)} words ({', '.join(sus[:5])})")
    if len(slashes) / len(events) > MAX_SLASH:
        reasons.append(f"garbage / for an italic I in {len(slashes)} words ({', '.join(slashes[:5])})")
    return {"ok": not reasons, "reasons": reasons,
            "metrics": {"events": len(events), "lines": len(texted), "conf": round(conf, 1), "cover": round(cover, 3), "garbage": round(garbage, 4), "suspects": len(sus), "slashes": len(slashes)}}


def rle_decode(data, w, h):
    out, i, n = bytearray(), 0, len(data)
    while i < n:
        b = data[i]
        i += 1
        if b:
            out.append(b)
            continue
        if i >= n:
            break
        b2 = data[i]
        i += 1
        if b2 == 0:
            if len(out) % w:
                out.extend(bytes(w - len(out) % w))
            continue
        flag, run = b2 >> 6, b2 & 0x3F
        if flag & 1:
            run = (run << 8) | data[i]
            i += 1
        color = 0
        if flag & 2:
            color = data[i]
            i += 1
        out.extend(bytes([color]) * run)
    out = out[:w * h]
    return bytes(out) + bytes(w * h - len(out))


def lut(palette):
    """Palette index -> grey: bright fill becomes dark ink, outline, shadow and transparency become white paper."""
    table = bytearray(b"\xff" * 256)
    for idx, (y, _cr, _cb, a) in palette.items():
        ink = max(0, min(255, (y - 16) * 255 // 219)) * a // 255
        table[idx] = 255 - ink
    return bytes(table)


def render(placed, objects, palette):
    items = [(x, y, objects[oid]) for oid, x, y in placed if oid in objects]
    if not items:
        return None
    minx, miny = min(x for x, _, _ in items), min(y for _, y, _ in items)
    maxx, maxy = max(x + o[0] for x, _, o in items), max(y + o[1] for _, y, o in items)
    W, H = maxx - minx + 2 * PAD, maxy - miny + 2 * PAD
    canvas = bytearray(b"\xff" * (W * H))
    table = lut(palette)
    for x, y, (w, h, idx) in items:
        px = idx.translate(table)
        for r in range(h):
            at = (PAD + y - miny + r) * W + PAD + x - minx
            canvas[at:at + w] = px[r * w:(r + 1) * w]
    if min(canvas) > 128:
        return None
    return (W, H, bytes(canvas))


def sup_events(data):
    """Picture events of a .sup stream: start/end in seconds and the grey picture (w, h, bytes)."""
    pos, events, current, pcs = 0, [], None, None
    objects, palettes, partial = {}, {}, {}
    while pos + 13 <= len(data):
        if data[pos:pos + 2] != b"PG":
            raise ToolError(f"bad PGS segment at byte {pos}")
        pts, _dts, kind, size = struct.unpack(">IIBH", data[pos + 2:pos + 13])
        body = data[pos + 13:pos + 13 + size]
        pos += 13 + size
        t = pts / 90000
        if kind == 0x16:
            state, pal_id, count = body[7], body[9], body[10]
            if state & 0x80:
                objects.clear()
                palettes.clear()
            placed, at = [], 11
            for _ in range(count):
                oid, _win, crop, x, y = struct.unpack(">HBBHH", body[at:at + 8])
                at += 16 if crop & 0x40 else 8
                placed.append((oid, x, y))
            pcs = {"pal": pal_id, "placed": placed}
        elif kind == 0x14:
            pal = palettes.setdefault(body[0], {})
            for at in range(2, len(body) - 4, 5):
                pal[body[at]] = tuple(body[at + 1:at + 5])
        elif kind == 0x15:
            oid, _ver, seq = struct.unpack(">HBB", body[:4])
            if seq & 0x80:
                w, h = struct.unpack(">HH", body[7:11])
                partial[oid] = [w, h, bytearray(body[11:])]
            elif oid in partial:
                partial[oid][2] += body[4:]
            if seq & 0x40 and oid in partial:
                w, h, raw = partial.pop(oid)
                objects[oid] = (w, h, rle_decode(bytes(raw), w, h))
        elif kind == 0x80 and pcs is not None:
            img = render(pcs["placed"], objects, palettes.get(pcs["pal"], {})) if pcs["placed"] else None
            pcs = None
            if current and img == current["image"]:
                continue
            if current:
                current["end"] = t
                events.append(current)
                current = None
            if img:
                current = {"start": t, "end": None, "image": img}
    if current:
        current["end"] = current["start"] + LAST_EVENT
        events.append(current)
    return events


def pgm(image):
    w, h, px = image
    return f"P5\n{w} {h}\n255\n".encode() + px


def tess_lang(lang):
    return TESS.get(norm_lang(lang))


def parse_tsv(text, pages):
    """Text (lines joined by newline) and character-weighted confidence per page of Tesseract's TSV."""
    words = [[] for _ in range(pages)]
    for raw in text.splitlines()[1:]:
        col = raw.split("\t")
        if len(col) < 12 or col[0] != "5" or not col[11].strip():
            continue
        page = int(col[1]) - 1
        if 0 <= page < pages:
            words[page].append(((col[2], col[3], col[4]), col[11].strip(), float(col[10])))
    out = []
    for ws in words:
        lines = {}
        for key, word, _ in ws:
            lines.setdefault(key, []).append(word)
        chars = sum(len(w) for _, w, _ in ws)
        out.append({"text": "\n".join(" ".join(x) for x in lines.values()),
                    "conf": sum(len(w) * c for _, w, c in ws) / chars if chars else 0.0})
    return out


_runs = itertools.count(1)
# measured 2026-12-17 (1100-cue track): peak 85 MiB, one core (OMP_THREAD_LIMIT=1). Limit about 3x
MEM, SWAP, CPUS = "256m", "512m", "1"


def container(work, *args, entrypoint=None):
    """Throw-away Tesseract container: named and memory-limited (host.mem-limits)."""
    cmd = ["docker", "run", "--rm", "--name", f"pgs-subtitles-{os.getpid()}-{next(_runs)}", "--network", "none", "--memory", MEM, "--memory-swap", SWAP, "--cpus", CPUS, "--user", OCR_USER, "--read-only", "--tmpfs", "/tmp", "--cap-drop", "ALL",
           "--security-opt", "no-new-privileges", "--cpu-shares", "2", "-e", "OMP_THREAD_LIMIT=1", "-v", f"{work}:/w:ro"]
    cmd += (["--entrypoint", entrypoint] if entrypoint else []) + [OCR_IMAGE, *args]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
    if r.returncode != 0:
        raise ToolError(f"{entrypoint or 'tesseract'}: {r.stderr.strip()[-400:]}")
    return r.stdout


def ocr(images, langs, work):
    """Tesseract over all pictures of one track, one throw-away container per (model, tessdata folder); a list of pages per model."""
    names = []
    for i, img in enumerate(images):
        (work / f"{i:05d}.pgm").write_bytes(pgm(img))
        names.append(f"/w/{i:05d}.pgm")
    (work / "list.txt").write_text("\n".join(names) + "\n")
    for p in work.iterdir():
        p.chmod(0o644)
    return [parse_tsv(container(work, "/w/list.txt", "stdout", "--tessdata-dir", folder, "-l", lang, "--psm", "6", "-c", "tessedit_create_tsv=1"), len(images)) for lang, folder in langs]


_WORDS = {}


def word_list(lang, work):
    """The word list of the Tesseract model (extracted at image build), lower case."""
    first = lang.split("+")[0]
    if first not in _WORDS:
        try:
            _WORDS[first] = set(container(work, f"/usr/share/tessdata_best/words/{first}.words", entrypoint="cat").lower().split())
        except ToolError:
            _WORDS[first] = set()
    return _WORDS[first]


def stamp(sec):
    ms = round(sec * 1000)
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def srt_text(cues):
    """One cue per picture event with text, at the picture's own timing."""
    kept = [c for c in cues if c["text"].strip()]
    return "\n".join(f"{i}\n{stamp(c['start'])} --> {stamp(c['end'])}\n{c['text']}\n" for i, c in enumerate(kept, 1))


def remux_args(src, out, ids):
    return ["mkvmerge", "-q", "-o", out, "--subtitle-tracks", "!" + ",".join(map(str, ids)), src]


KEYS = ("type", "codec_id", "language", "track_name", "forced_track", "default_track", "uid", "pixel_dimensions", "audio_channels", "audio_sampling_frequency")


def props(tr):
    p = dict(tr.get("properties", {}), type=tr.get("type"))
    return {k: p.get(k) for k in KEYS}


def track_length(tr):
    """(seconds, frames) of a track from its statistics tags, or None."""
    p = tr.get("properties", {})
    try:
        h, m, sec = p["tag_duration"].split(":")
        return int(h) * 3600 + int(m) * 60 + float(sec), int(p["tag_number_of_frames"])
    except (KeyError, ValueError, AttributeError):
        return None


def length_problem(before, after, kept):
    """The container is as long as its last-ending track, which can be a removed one: another container length is fine only when every kept track has its old length and frame count."""
    da = before.get("container", {}).get("properties", {}).get("duration") or 0
    db = after.get("container", {}).get("properties", {}).get("duration") or 0
    if abs(da - db) <= 1_000_000_000:
        return None
    problem = f"duration {db / 1e9:.1f} s, expected {da / 1e9:.1f} s"
    for a, b in itertools.zip_longest(kept, after.get("tracks", []), fillvalue={}):
        la, lb = track_length(a), track_length(b)
        if not la or not lb:
            return f"{problem}, track {a.get('id')} has no statistics to compare"
        if abs(la[0] - lb[0]) > 1 or la[1] != lb[1]:
            return f"{problem}, track {a['id']}: {lb[0]:.1f} s and {lb[1]} frames, expected {la[0]:.1f} s and {la[1]} frames"
    return None


def verify(before, after, removed):
    """Problems of a remux that should only have dropped the removed subtitle tracks."""
    kept = [t for t in before["tracks"] if t["id"] not in removed]
    got = after.get("tracks", [])
    problems = []
    pgs_after = sum(1 for t in got if t.get("properties", {}).get("codec_id") == "S_HDMV/PGS")
    pgs_kept = sum(1 for t in kept if t.get("properties", {}).get("codec_id") == "S_HDMV/PGS")
    if pgs_after > pgs_kept:
        problems.append(f"picture tracks left: {pgs_after}, expected {pgs_kept}")
    if len(got) != len(kept):
        problems.append(f"{len(got)} tracks, expected {len(kept)}")
    for a, b in zip(kept, got):
        pa, pb = props(a), props(b)
        diff = [k for k in KEYS if pa[k] != pb[k]]
        if diff:
            problems.append(f"track {a['id']} changed: {', '.join(diff)}")
    length = length_problem(before, after, kept)
    return problems + ([length] if length else [])


def backup_dir(path):
    return BACKUP / pathlib.Path(path).relative_to(pathlib.Path(DATA_HOST) / "media")


def sup_name(t):
    return f"track{t['id']}.{t['lang']}{'.forced' if t['forced'] else ''}.sup"


def jellyfin(method, path, body=None):
    key = JELLYFIN_KEY.read_text().strip()
    headers = {"Authorization": f'MediaBrowser Token="{key}"'}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(JELLYFIN + path, data=None if body is None else json.dumps(body).encode(), method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r) if method == "GET" else None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise ToolError(f"Jellyfin {method} {path}: {e}") from None


def jellyfin_item(host_path):
    jf = "/media/" + str(pathlib.Path(host_path).relative_to(pathlib.Path(DATA_HOST) / "media"))
    admin = next(u["Id"] for u in jellyfin("GET", "/Users") if u["Policy"]["IsAdministrator"])
    q = urllib.parse.urlencode({"userId": admin, "Recursive": "true", "IncludeItemTypes": "Movie,Episode", "Fields": "Path,ProviderIds"})
    for it in jellyfin("GET", f"/Items?{q}")["Items"]:
        if it.get("Path") == jf:
            return it
    raise ToolError(f"not in Jellyfin: {jf}")


def playing(item_id):
    return any((s.get("NowPlayingItem") or {}).get("Id") == item_id for s in jellyfin("GET", "/Sessions?ActiveWithinSeconds=600"))


def tmdb_of(item):
    """Only a film's TMDB id: an episode's own TMDB id is another number space."""
    return (item.get("ProviderIds") or {}).get("Tmdb") if item.get("Type") == "Movie" else None


def mkv_info(path):
    r = subprocess.run(["mkvmerge", "-J", str(path)], capture_output=True, text=True)
    if r.returncode > 1:
        raise ToolError(f"mkvmerge {path}: {r.stderr.strip() or r.stdout.strip()}")
    return json.loads(r.stdout)


def branch_path(path):
    """The file on its mergerfs branch, so the temp file lands on the same disk and the rename is atomic."""
    try:
        return pathlib.Path(os.getxattr(path, "user.mergerfs.fullpath").decode())
    except OSError:
        return pathlib.Path(path)


def extract(path, tracks, work):
    args = ["mkvextract", str(path), "tracks"] + [f"{t['id']}:{work / sup_name(t)}" for t in tracks]
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode > 1:
        raise ToolError(f"mkvextract {path}: {r.stdout.strip()[-300:]} {r.stderr.strip()}")


def read_track(t, work):
    """OCR one track and run the check; returns (cues, check result)."""
    events = sup_events((work / sup_name(t)).read_bytes())
    lang = tess_lang(t["lang"])
    if lang is None:
        return [], {"ok": False, "reasons": [f"no OCR model for {t['lang']}"], "metrics": {"events": len(events)}}
    ocr_dir = work / f"ocr{t['id']}"
    ocr_dir.mkdir(mode=0o755)
    ocr_dir.chmod(0o755)
    second = second_pass(t["lang"])
    models = [(lang, BEST_TESSDATA)] + ([(second, FAST_TESSDATA)] if second else [])
    passes = ocr([e["image"] for e in events], models, ocr_dir) if events else [[]]
    words = word_list(lang, ocr_dir)
    for p in ocr_dir.iterdir():
        p.unlink()
    ocr_dir.rmdir()
    pages, english = passes[0], (passes[1] if len(passes) > 1 else None)
    cues = []
    for i, (e, p) in enumerate(zip(events, pages)):
        text = fix_ocr(p["text"])
        if english:
            text = bang_fix(text, fix_ocr(english[i]["text"]))
        cues.append({"start": e["start"], "end": e["end"], "text": text, "conf": p["conf"]})
    return cues, check(events, cues, words)


def same_owner(path, st):
    os.chown(path, st.st_uid, st.st_gid)


def save_backup(path, info, tracks, work):
    dest = backup_dir(path)
    dest.mkdir(parents=True, exist_ok=True)
    for t in tracks:
        src, out = work / sup_name(t), dest / sup_name(t)
        if not out.exists():
            shutil.copyfile(src, out)
        if out.stat().st_size != src.stat().st_size or out.stat().st_size == 0:
            raise ToolError(f"backup {out}: size differs from the extracted track")
    meta = dest / "tracks.json"
    removed = [{k: t[k] for k in ("id", "lang", "forced", "name", "op")} | {"sup": sup_name(t), "srt": t.get("srt")} for t in tracks]
    new = backup_meta(json.loads(meta.read_text()) if meta.exists() else None, info, removed, path)
    tmp = meta.with_suffix(".tmp")
    tmp.write_text(json.dumps(new, indent=1))
    os.replace(tmp, meta)
    return dest, sum((dest / sup_name(t)).stat().st_size for t in tracks)


def backup_meta(existing, info, removed, path):
    """tracks.json content: new, or refreshed when a restored file is converted again; a file already partly converted is refused (restore it first)."""
    if existing and len(existing["mkvmerge"].get("tracks", [])) != len(info.get("tracks", [])):
        raise ToolError(f"{path} was partly converted before: restore it first, then convert it again")
    return {"file": str(path), "mkvmerge": info, "removed": removed}


def remux(path, info, remove, srts):
    """Remux without the removed tracks, verify, write the SRTs, then replace the file (owner, mode and mtime of the original)."""
    st = os.stat(path)
    real = branch_path(path)
    tmp = real.with_name(f".{real.name}.pgs-tmp")
    r = subprocess.run(remux_args(str(real), str(tmp), remove), capture_output=True, text=True)
    if r.returncode > 1:
        tmp.unlink(missing_ok=True)
        raise RemuxError(f"mkvmerge remux {path}: {r.stdout.strip()[-300:]} {r.stderr.strip()}")
    problems = verify(info, mkv_info(tmp), remove)
    if problems:
        tmp.unlink(missing_ok=True)
        raise RemuxError(f"remux of {path} not verified, original kept: {'; '.join(problems)}")
    written = []
    try:
        for name, text in srts:
            if os.path.exists(name):
                raise ToolError(f"{name} exists")
            with open(name, "x", encoding="utf-8") as f:
                f.write(text)
            written.append(name)
            same_owner(name, st)
            os.chmod(name, st.st_mode & 0o666)
    except (OSError, ToolError):
        for name in written:
            os.unlink(name)
        tmp.unlink(missing_ok=True)
        raise
    replace_file(tmp, real, st)
    problems = verify(info, mkv_info(path), remove)
    if problems:
        raise ReplacedError(f"replaced file {path} not verified (restore from the backup): {'; '.join(problems)}")
    return os.stat(path).st_size


def replace_file(tmp, real, st):
    """tmp takes the place of real with the original's owner, mode and mtime."""
    same_owner(tmp, st)
    os.chmod(tmp, st.st_mode & 0o7777)
    os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
    os.replace(tmp, real)


def restore_args(current, out, original, removed, bdir):
    """mkvmerge: the converted file plus the backed-up .sup tracks, in the original track order with their language, name and flags."""
    by_id = {t["id"]: t for t in original["tracks"]}
    gone = {r["id"]: n for n, r in enumerate(removed, 1)}
    args = ["mkvmerge", "-q", "-o", str(out), str(current)]
    for r in removed:
        p = by_id[r["id"]]["properties"]
        args += ["--language", f"0:{p.get('language') or 'und'}"]
        if p.get("track_name"):
            args += ["--track-name", f"0:{p['track_name']}"]
        args += ["--forced-display-flag", f"0:{'yes' if p.get('forced_track') else 'no'}", "--default-track-flag", f"0:{'yes' if p.get('default_track') else 'no'}",
                 str(pathlib.Path(bdir) / r["sup"])]
    order, kept = [], 0
    for t in original["tracks"]:
        if t["id"] in gone:
            order.append(f"{gone[t['id']]}:0")
        else:
            order.append(f"0:{kept}")
            kept += 1
    return args + ["--track-order", ",".join(order)]


def verify_restore(original, restored):
    """Problems of a restored file: every track back in its place; subtitle uids are new, audio and video keep theirs."""
    a, b = original.get("tracks", []), restored.get("tracks", [])
    problems = [] if len(a) == len(b) else [f"{len(b)} tracks, expected {len(a)}"]
    for x, y in zip(a, b):
        keys = [k for k in KEYS if not (k == "uid" and x.get("type") == "subtitles")]
        px, py = props(x), props(y)
        diff = [k for k in keys if px[k] != py[k]]
        if diff:
            problems.append(f"track {x['id']} differs: {', '.join(diff)}")
    da = original.get("container", {}).get("properties", {}).get("duration") or 0
    db = restored.get("container", {}).get("properties", {}).get("duration") or 0
    if abs(da - db) > 1_000_000_000:
        problems.append(f"duration {db / 1e9:.1f} s, expected {da / 1e9:.1f} s")
    return problems


def is_restored(original, current):
    pgs_count = lambda i: sum(1 for t in i.get("tracks", []) if t.get("properties", {}).get("codec_id") == "S_HDMV/PGS")
    return len(original.get("tracks", [])) == len(current.get("tracks", [])) and pgs_count(original) == pgs_count(current)


def restore(path):
    """Puts the backed-up PGS tracks back into the file (owner, mode, mtime kept) and removes the SRTs this script wrote for them."""
    path = str(path)
    bdir = backup_dir(path)
    meta = json.loads((bdir / "tracks.json").read_text())
    original, current = meta["mkvmerge"], mkv_info(path)
    if is_restored(original, current):
        return {"path": path, "result": "already restored"}
    for r in meta["removed"]:
        if not (bdir / r["sup"]).is_file():
            raise ToolError(f"backup missing: {bdir / r['sup']}")
    item = jellyfin_item(path)
    if playing(item["Id"]):
        return {"path": path, "skip": "playing right now, later"}
    st = os.stat(path)
    real = branch_path(path)
    tmp = real.with_name(f".{real.name}.pgs-tmp")
    r = subprocess.run(restore_args(real, tmp, original, meta["removed"], bdir), capture_output=True, text=True)
    if r.returncode > 1:
        tmp.unlink(missing_ok=True)
        raise RemuxError(f"mkvmerge restore {path}: {r.stdout.strip()[-300:]} {r.stderr.strip()}")
    problems = verify_restore(original, mkv_info(tmp))
    if problems:
        tmp.unlink(missing_ok=True)
        raise RemuxError(f"restore of {path} not verified, file kept as it was: {'; '.join(problems)}")
    replace_file(tmp, real, st)
    removed_srts = []
    for x in meta["removed"]:
        if x.get("srt") and os.path.exists(x["srt"]):
            os.unlink(x["srt"])
            removed_srts.append(pathlib.Path(x["srt"]).name)
    refresh(item["Id"])
    return {"path": path, "result": "restored", "tracks": [x["sup"] for x in meta["removed"]], "srt_removed": removed_srts}


def estimate(info, tracks, size):
    """Minutes and backup bytes of one file from mkvmerge's track statistics (events = frames / 2: show and clear); without them the test run average."""
    by_id = {t["id"]: t.get("properties", {}) for t in info.get("tracks", [])}
    events, pages, backup = 0, 0, 0
    for t in tracks:
        p = by_id.get(t["id"], {})
        backup += int(p.get("tag_number_of_bytes") or TRACK_BYTES)
        if t["op"] == "ocr":
            n = int(p["tag_number_of_frames"]) // 2 if p.get("tag_number_of_frames") else TRACK_EVENTS
            events += n
            pages += n * (2 if second_pass(t["lang"]) else 1)
    sec = pages * OCR_SEC_PER_EVENT + 3 * size / IO_BYTES_PER_SEC
    return {"ocr": sum(1 for t in tracks if t["op"] == "ocr"), "drop": sum(1 for t in tracks if t["op"] == "drop"), "events": events, "backup_bytes": backup, "minutes": sec / 60}


def deadline(start, until):
    """Epoch seconds of the next until (Europe/Zurich wall clock) after start, so the stop holds in real time across a clock change; a naive start is Zurich time."""
    start = start.replace(tzinfo=TZ) if start.tzinfo is None else start.astimezone(TZ)
    h, m = map(int, until.split(":"))
    day = start.date()
    d = datetime.datetime.combine(day, datetime.time(h, m), tzinfo=TZ)
    if d.timestamp() <= start.timestamp():
        d = datetime.datetime.combine(day + datetime.timedelta(days=1), datetime.time(h, m), tzinfo=TZ)
    return d.timestamp()


def refused(path):
    """Why the library run never converts this file (not mkv, the test film, partly converted before), or None; opens only files with a backup."""
    path = str(path)
    if not path.lower().endswith(".mkv"):
        return "not mkv"
    if f"[tmdbid-{TEST_FILM_TMDB}]" in path:
        return "test film Nosferatu"
    meta = backup_dir(path) / "tracks.json"
    if not meta.exists():
        return None
    try:
        backup_meta(json.loads(meta.read_text()), mkv_info(path), [], path)
    except ToolError:
        return "partly converted before: restore it first"
    return None


def done_before(entry, st):
    return bool(entry) and entry.get("size") == st.st_size and entry.get("mtime_ns") == st.st_mtime_ns


def refresh(item_id):
    jellyfin("POST", f"/Items/{item_id}/Refresh?MetadataRefreshMode=FullRefresh&ImageRefreshMode=Default&ReplaceAllMetadata=false&ReplaceAllImages=false")


def update_state(change):
    """Read state.json, apply change(state), write it back, so the library run and the Bazarr searches keep each other's entries."""
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    change(state)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    os.replace(tmp, STATE)


class Bazarr:
    """Bazarr's API (key as the hooks use it)."""

    def call(self, method, path, form=None):
        data = urllib.parse.urlencode(form, doseq=True).encode() if form is not None else None
        headers = {"X-API-KEY": BAZARR_KEY.read_text().strip()}
        if data is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        req = urllib.request.Request(BAZARR + "/api" + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                body = r.read()
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ToolError(f"Bazarr {method} {path}: {e}") from None
        return json.loads(body) if body.strip() else None

    def title(self, host_path, movie):
        """Ids and profile languages of the film or episode at host_path."""
        path = BAZARR_DATA + str(host_path)[len(DATA_HOST):]
        if movie:
            hit = next((m for m in self.call("GET", "/movies?start=0&length=-1")["data"] if m["path"] == path), None)
            ids = hit and {"radarrid": hit["radarrId"]}
            profile = hit and hit["profileId"]
        else:
            series = next((s for s in self.call("GET", "/series?start=0&length=-1")["data"] if path.startswith(s["path"].rstrip("/") + "/")), None)
            ep = series and next((e for e in self.call("GET", f"/episodes?seriesid%5B%5D={series['sonarrSeriesId']}")["data"] if e["path"] == path), None)
            ids = ep and {"seriesid": ep["sonarrSeriesId"], "episodeid": ep["sonarrEpisodeId"]}
            profile = series and series["profileId"]
        if not ids:
            raise ToolError(f"not in Bazarr: {path}")
        profiles = {p["profileId"]: {i["language"] for i in p["items"]} for p in self.call("GET", "/system/languages/profiles")}
        return {"ids": ids, "profile": profiles.get(profile, {"en", "de"})}

    def languages(self):
        return self.call("GET", "/system/languages")

    def enable(self, codes):
        self.call("POST", "/system/settings", {"languages-enabled": list(codes)})

    def search(self, title, lang, forced, hi):
        kind = "movies" if "radarrid" in title["ids"] else "episodes"
        self.call("PATCH", f"/{kind}/subtitles", dict(title["ids"], language=lang, forced=str(forced), hi=str(hi)))


def bazarr_search(path, st, track, title, state, api, langs_file, today):
    """One Bazarr search for a track that failed the check when its language is outside the title's profile; never twice for the same file and track."""
    code = TWO.get(norm_lang(track["lang"]))
    out = {"track": track["id"], "lang": code or track["lang"]}
    known = {lang["code2"]: lang["enabled"] for lang in api.languages()} if code else {}
    if code not in known:
        return dict(out, search=f"skipped: no Bazarr language for {track['lang']}")
    if code in title["profile"]:
        return dict(out, search="skipped: in the title's profile, Bazarr searches it itself")
    entry = {"path": str(path), "size": st.st_size, "mtime_ns": st.st_mtime_ns, "track": track["id"]}
    if any({k: e.get(k) for k in entry} == entry for e in state.get("bazarr-searches", [])):
        return dict(out, search="skipped: searched before")
    out["enabled"] = not known[code]
    if out["enabled"]:
        api.enable(sorted({c for c, on in known.items() if on} | {code}))
    listed = langs_file.read_text().split() if langs_file.exists() else []
    if code not in listed:
        with open(langs_file, "a", encoding="utf-8") as f:
            f.write(code + "\n")
        os.chmod(langs_file, 0o644)
    api.search(title, code, track["forced"], track["sdh"])
    state.setdefault("bazarr-searches", []).append(dict(entry, lang=code, date=today))
    return dict(out, search="searched")


def search_failed(path, item, failed):
    """bazarr_search for every track that failed the check, against the file as it is now; errors are reported, the conversion stands."""
    try:
        api = Bazarr()
        title = api.title(path, item.get("Type") == "Movie")
        st = os.stat(path)
        today = datetime.datetime.now(TZ).date().isoformat()
        out = []
        update_state(lambda state: out.extend(bazarr_search(path, st, t, title, state, api, BAZARR_LANGS, today) for t in failed))
        return out
    except (ToolError, OSError, KeyError, TypeError, ValueError) as e:
        return [{"error": f"Bazarr search: {e}"}]


def summary(t):
    return {k: t[k] for k in ("id", "lang", "forced", "name", "op") if k in t} | ({"srt": pathlib.Path(t["srt"]).name} if t.get("srt") else {}) | ({"check": t["check"]} if "check" in t else {})


def handle(path, dry):
    path = str(path)
    item = jellyfin_item(path)
    info = mkv_info(path)
    folder = pathlib.Path(path).parent
    p = plan(path, parse_tracks(info), [str(folder / n) for n in os.listdir(folder)], tmdb_of(item), os.stat(path).st_nlink, playing(item["Id"]))
    if p["action"] == "skip":
        return {"path": path, "skip": p["reason"]}
    tracks = p["tracks"]
    out = {"path": path, "item": item["Id"], "size_before": os.stat(path).st_size}
    if dry:
        out["tracks"] = [summary(t) for t in tracks]
        return out
    WORK.mkdir(parents=True, exist_ok=True)
    work = pathlib.Path(tempfile.mkdtemp(dir=WORK))
    work.chmod(0o755)
    try:
        extract(path, tracks, work)
        srts = []
        for t in tracks:
            if t["op"] != "ocr":
                continue
            cues, t["check"] = read_track(t, work)
            if t["check"]["ok"]:
                srts.append((t["srt"], srt_text(cues)))
            else:
                t["op"] = "keep"
                rejected = backup_dir(path) / (sup_name(t)[:-4] + ".rejected.srt")
                rejected.parent.mkdir(parents=True, exist_ok=True)
                rejected.write_text(srt_text(cues), encoding="utf-8")
                t["rejected"] = str(rejected)
        remove = [t for t in tracks if t["op"] in ("drop", "ocr")]
        out["tracks"] = [summary(t) for t in tracks]
        if not remove:
            out["result"] = "nothing removed"
        else:
            dest, out["backup_bytes"] = save_backup(path, info, remove, work)
            out["backup"] = str(dest)
            out["size_after"] = remux(path, info, [t["id"] for t in remove], srts)
            refresh(item["Id"])
            out["result"] = "remuxed"
        failed = [t for t in tracks if t["op"] == "keep"]
        if failed:
            out["bazarr"] = search_failed(path, item, failed)
        return out
    finally:
        for f in work.iterdir():
            f.unlink()
        work.rmdir()


def library_files():
    """Host paths of every film and episode Jellyfin lists with a PGS track."""
    admin = next(u["Id"] for u in jellyfin("GET", "/Users") if u["Policy"]["IsAdministrator"])
    q = urllib.parse.urlencode({"userId": admin, "Recursive": "true", "IncludeItemTypes": "Movie,Episode", "Fields": "Path,MediaStreams"})
    out = []
    for it in jellyfin("GET", f"/Items?{q}")["Items"]:
        if it.get("Path", "").startswith("/media/") and any((s.get("Codec") or "").lower() == "pgssub" for s in it.get("MediaStreams", [])):
            out.append(DATA_HOST + it["Path"])
    return sorted(out)


def on_ssd(path):
    return str(branch_path(path)).startswith(SSD_BRANCHES)


def media_lock():
    try:
        fd = os.open(MEDIA_LOCK, os.O_RDONLY)
    except FileNotFoundError:
        fd = os.open(MEDIA_LOCK, os.O_RDONLY | os.O_CREAT, 0o644)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def library(dry, until, limit):
    """One file at a time, SSD files only (HDD files would spin the disks), none whose estimate ends after until; files whose check failed or whose new file was refused are read again only once changed. Returns the number of refused files."""
    stop = deadline(datetime.datetime.now(TZ), until) if until else None
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    totals = {"files": 0, "ocr": 0, "drop": 0, "minutes": 0.0, "backup_bytes": 0, "hdd": 0, "skipped": 0}
    done = refused_now = in_a_row = 0
    for path in library_files():
        try:
            st = os.stat(path)
            if done_before(state.get(path), st):
                totals["skipped"] += 1
                continue
            if not on_ssd(path):
                totals["hdd"] += 1
                print(json.dumps({"path": path, "skip": "on the HDD, not in this run"}, ensure_ascii=False), flush=True)
                continue
            info = mkv_info(path)
            folder = pathlib.Path(path).parent
            p = plan(path, parse_tracks(info), [str(folder / n) for n in os.listdir(folder)], None, st.st_nlink, False)
            if p["action"] == "skip":
                totals["skipped"] += 1
                print(json.dumps({"path": path, "skip": p["reason"]}, ensure_ascii=False), flush=True)
                continue
            est = estimate(info, p["tracks"], st.st_size)
            if dry:
                for k in ("ocr", "drop", "minutes", "backup_bytes"):
                    totals[k] += est[k]
                totals["files"] += 1
                print(json.dumps({"path": path, "ocr": [f"{t['lang']}{' forced' if t['forced'] else ''}" for t in p["tracks"] if t["op"] == "ocr"],
                                  "drop": [f"{t['lang']}{' forced' if t['forced'] else ''}" for t in p["tracks"] if t["op"] == "drop"],
                                  "minutes": round(est["minutes"], 1), "backup_mb": round(est["backup_bytes"] / 1e6, 1)}, ensure_ascii=False), flush=True)
                continue
            if stop and time.time() + est["minutes"] * 60 > stop:
                print(json.dumps({"path": path, "skip": f"estimate {est['minutes']:.0f} min ends after {until}"}, ensure_ascii=False), flush=True)
                continue
            fd = media_lock()
            try:
                res = handle(path, False)
            finally:
                os.close(fd)
            print(json.dumps(res, ensure_ascii=False), flush=True)
            if res.get("result"):
                st = os.stat(path)
                update_state(lambda s: s.__setitem__(path, {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "result": res["result"]}))
                done += 1
                in_a_row = 0
            if limit and done >= limit:
                break
        except ReplacedError:
            raise
        except RemuxError as e:
            print(json.dumps({"path": path, "error": str(e)}, ensure_ascii=False), flush=True)
            update_state(lambda s: s.__setitem__(path, {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "result": "refused"}))
            refused_now += 1
            in_a_row += 1
            if in_a_row == MAX_REFUSED:
                print(json.dumps({"error": f"{MAX_REFUSED} files refused in a row", "stopped": True}), flush=True)
                break
        except (ToolError, OSError, subprocess.SubprocessError) as e:
            print(json.dumps({"path": path, "error": str(e)}, ensure_ascii=False), flush=True)
    if dry:
        print(json.dumps({"totals": dict(totals, minutes=round(totals["minutes"]), backup_gb=round(totals["backup_bytes"] / 1e9, 2))}), flush=True)
    return refused_now


def option(argv, name):
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else None


def main(argv):
    dry = "--dry-run" in argv
    if argv[:1] == ["library"]:
        try:
            refused_now = library(dry, option(argv, "--until"), int(option(argv, "--limit") or 0))
        except RemuxError as e:
            print(json.dumps({"error": str(e), "stopped": True}), flush=True)
            return 1
        return 1 if refused_now else 0
    if argv[:1] == ["restore"]:
        rc = 0
        for f in argv[1:]:
            try:
                print(json.dumps(restore(f), ensure_ascii=False), flush=True)
            except (ToolError, OSError, subprocess.SubprocessError, KeyError, ValueError) as e:
                print(json.dumps({"path": f, "error": str(e)}), flush=True)
                rc = 1
        return rc
    files = [a for a in argv if not a.startswith("--")]
    if not files:
        print(__doc__, file=sys.stderr)
        return 2
    rc = 0
    for f in files:
        try:
            print(json.dumps(handle(f, dry), ensure_ascii=False), flush=True)
        except RemuxError as e:
            print(json.dumps({"path": f, "error": str(e), "stopped": True}), flush=True)
            return 1
        except (ToolError, OSError, subprocess.SubprocessError) as e:
            print(json.dumps({"path": f, "error": str(e)}), flush=True)
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
