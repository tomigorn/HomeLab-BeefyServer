#!/usr/bin/env python3
"""Picture subtitles (PGS) to text (docs/specs/pgs-subtitles.md): every PGS track of a film or episode mkv becomes a checked SRT next to the video (<name>.<lang>[.forced].srt, Bazarr's naming), then the mkv is remuxed without those PGS tracks (mkvmerge, mtime kept) and Jellyfin re-probes the item.
A PGS track with a text twin (same language and forced flag, embedded or external) is only dropped, no OCR. Without one it is decoded here and read by Tesseract (image pgs-ocr:local, throw-away container: nobody, no network, read-only). The SRT is kept only if the automatic check passes (OCR confidence, lines vs. picture events, timing coverage, garbage characters); otherwise the PGS track stays and the rejected SRT goes to the backup folder for a look.
Every removed PGS track is kept as .sup under BACKUP (with the original mkvmerge -J in tracks.json) before the remux; the remux is verified before it replaces the file.
Skips: not mkv, still seeding (hard links), playing right now, the test film Nosferatu. VobSub tracks are left alone.
Usage: scripts/pgs-subtitles.py [--dry-run] FILE...   (root: docker, file owners; host paths under /srv/video/media; run under the media lock:
       sudo flock -w 1800 /run/lock/beefy-media.lock scripts/pgs-subtitles.py FILE)
Image: sudo docker build --network host -t pgs-ocr:local Docker/Movie-Downloads/scripts/pgs-ocr"""
import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

DATA_HOST = os.environ.get("PS_DATA_HOST", "/srv/video")
BACKUP = pathlib.Path(os.environ.get("PS_BACKUP", "/srv/appdata/pgs-subtitles/backup"))
WORK = pathlib.Path(os.environ.get("PS_WORK", "/srv/appdata/pgs-subtitles/work"))
JELLYFIN = os.environ.get("PS_JELLYFIN", "http://127.0.0.1:8096")
JELLYFIN_KEY = pathlib.Path(os.environ.get("PS_JELLYFIN_KEY", pathlib.Path(__file__).resolve().parent.parent.parent / "Jellyfin" / "secrets" / "api-key"))
OCR_IMAGE = os.environ.get("PS_OCR_IMAGE", "pgs-ocr:local")
OCR_USER = "65534:65534"
TEST_FILM_TMDB = "653"

PAD = 10            # white border around each subtitle picture
MIN_CONF = 75       # mean Tesseract word confidence, weighted by characters
MIN_LINES = 0.95    # picture events that gave text
MIN_COVER = 0.95    # display time of the events that gave text
MAX_GARBAGE = 0.005 # characters no subtitle uses
LAST_EVENT = 5.0    # display time of a last event that is never cleared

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
SECONDARY = re.compile(r"sdh|\bcc\b|hearing|signs|songs|commentary", re.I)
SDH = re.compile(r"sdh|\bcc\b|hearing", re.I)
ALLOWED = set(".,!?;:'\"-–—…()[]♪♫#&%/*+=«»„“”‘’‚¡¿$€£°`´")


class ToolError(Exception):
    pass


class RemuxError(ToolError):
    pass


def norm_lang(code):
    c = (code or "und").lower()
    return NORM.get(c, c)


def lang_token(token):
    t = token.lower().split("-")[0]
    if len(t) == 2:
        return FROM_TWO.get(t)
    t = NORM.get(t, t)
    return t if t in KNOWN3 else None


def parse_tracks(info):
    out = []
    for tr in info.get("tracks", []):
        if tr.get("type") != "subtitles":
            continue
        p = tr.get("properties", {})
        codec = p.get("codec_id") or ""
        out.append({"id": tr["id"], "codec_id": codec, "lang": norm_lang(p.get("language")), "forced": bool(p.get("forced_track")),
                    "name": p.get("track_name") or "", "pgs": codec == "S_HDMV/PGS", "text": codec.startswith("S_TEXT")})
    return out


def external_subs(path, names):
    """(language, forced) of every external text subtitle of the video among names (full paths)."""
    stem = str(path)[:-len(pathlib.Path(path).suffix)] + "."
    out = []
    for n in names:
        n = str(n)
        ext = pathlib.Path(n).suffix.lower()
        if not n.startswith(stem) or ext not in TEXT_EXT:
            continue
        tokens = n[len(stem):-len(ext)].split(".")
        lang = next((x for x in map(lang_token, tokens) if x), None)
        if lang:
            out.append((lang, any(t.lower() == "forced" for t in tokens)))
    return out


def slug(title):
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"\bpgs\b", "", title, flags=re.I).lower()).strip("-")


def srt_name(path, lang, forced, taken, title="", tid=None):
    """<stem>.<lang>[.forced].srt; a second track of that language and flag gets its title (sdh for SDH/CC) or track<id> before the flag."""
    stem = str(path)[:-len(pathlib.Path(path).suffix)]
    lang = norm_lang(lang)
    code, flag = TWO.get(lang, lang), ".forced" if forced else ""
    cand = f"{stem}.{code}{flag}.srt"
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
    have = {(t["lang"], t["forced"]) for t in tracks if t["text"]} | set(external_subs(path, externals))
    taken = {str(x) for x in externals}
    planned = {}
    for t in sorted(pics, key=lambda t: bool(SECONDARY.search(t["name"]))):
        if (t["lang"], t["forced"]) in have:
            planned[t["id"]] = dict(t, op="drop")
        else:
            name = srt_name(path, t["lang"], t["forced"], taken, t["name"], t["id"])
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


def check(events, cues):
    """The automatic SRT check: cues are the OCR results per picture event (empty text where nothing was read)."""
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
    reasons = []
    if conf < MIN_CONF:
        reasons.append(f"OCR confidence {conf:.0f} < {MIN_CONF}")
    if lines < MIN_LINES:
        reasons.append(f"lines {len(texted)} of {len(events)} picture events")
    if cover < MIN_COVER:
        reasons.append(f"timing coverage {cover:.0%}")
    if garbage > MAX_GARBAGE:
        reasons.append(f"garbage characters {garbage:.1%}")
    return {"ok": not reasons, "reasons": reasons,
            "metrics": {"events": len(events), "lines": len(texted), "conf": round(conf, 1), "cover": round(cover, 3), "garbage": round(garbage, 4)}}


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


def ocr(images, lang, work):
    """Tesseract over all pictures of one track in one throw-away container."""
    names = []
    for i, img in enumerate(images):
        (work / f"{i:05d}.pgm").write_bytes(pgm(img))
        names.append(f"/w/{i:05d}.pgm")
    (work / "list.txt").write_text("\n".join(names) + "\n")
    for p in work.iterdir():
        p.chmod(0o644)
    cmd = ["docker", "run", "--rm", "--network", "none", "--user", OCR_USER, "--read-only", "--tmpfs", "/tmp", "--cap-drop", "ALL",
           "--security-opt", "no-new-privileges", "-e", "OMP_THREAD_LIMIT=1", "-v", f"{work}:/w:ro", OCR_IMAGE, "/w/list.txt", "stdout", "-l", lang, "--psm", "6", "tsv"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
    if r.returncode != 0:
        raise ToolError(f"tesseract: {r.stderr.strip()[-400:]}")
    return parse_tsv(r.stdout, len(images))


def stamp(sec):
    ms = round(sec * 1000)
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def srt_text(cues):
    merged = []
    for c in cues:
        if not c["text"].strip():
            continue
        if merged and merged[-1]["text"] == c["text"] and c["start"] - merged[-1]["end"] <= 0.1:
            merged[-1]["end"] = c["end"]
        else:
            merged.append({"start": c["start"], "end": c["end"], "text": c["text"]})
    return "\n".join(f"{i}\n{stamp(c['start'])} --> {stamp(c['end'])}\n{c['text']}\n" for i, c in enumerate(merged, 1))


def remux_args(src, out, ids):
    return ["mkvmerge", "-q", "-o", out, "--subtitle-tracks", "!" + ",".join(map(str, ids)), src]


KEYS = ("type", "codec_id", "language", "track_name", "forced_track", "default_track", "uid", "pixel_dimensions", "audio_channels", "audio_sampling_frequency")


def props(tr):
    p = dict(tr.get("properties", {}), type=tr.get("type"))
    return {k: p.get(k) for k in KEYS}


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
    da = before.get("container", {}).get("properties", {}).get("duration") or 0
    db = after.get("container", {}).get("properties", {}).get("duration") or 0
    if abs(da - db) > 1_000_000_000:
        problems.append(f"duration {db / 1e9:.1f} s, expected {da / 1e9:.1f} s")
    return problems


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
    pages = ocr([e["image"] for e in events], lang, ocr_dir) if events else []
    for p in ocr_dir.iterdir():
        p.unlink()
    ocr_dir.rmdir()
    cues = [{"start": e["start"], "end": e["end"], "text": fix_ocr(p["text"]), "conf": p["conf"]} for e, p in zip(events, pages)]
    return cues, check(events, cues)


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
    if not meta.exists():
        meta.write_text(json.dumps({"file": str(path), "mkvmerge": info, "removed": [{k: t[k] for k in ("id", "lang", "forced", "name", "op")} | {"sup": sup_name(t), "srt": t.get("srt")} for t in tracks]}, indent=1))
    return dest, sum((dest / sup_name(t)).stat().st_size for t in tracks)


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
    same_owner(tmp, st)
    os.chmod(tmp, st.st_mode & 0o7777)
    os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
    os.replace(tmp, real)
    problems = verify(info, mkv_info(path), remove)
    if problems:
        raise RemuxError(f"replaced file {path} not verified (restore from the backup): {'; '.join(problems)}")
    return os.stat(path).st_size


def refresh(item_id):
    jellyfin("POST", f"/Items/{item_id}/Refresh?MetadataRefreshMode=FullRefresh&ImageRefreshMode=Default&ReplaceAllMetadata=false&ReplaceAllImages=false")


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
            return out
        dest, out["backup_bytes"] = save_backup(path, info, remove, work)
        out["backup"] = str(dest)
        out["size_after"] = remux(path, info, [t["id"] for t in remove], srts)
        refresh(item["Id"])
        out["result"] = "remuxed"
        return out
    finally:
        for f in work.iterdir():
            f.unlink()
        work.rmdir()


def main(argv):
    dry = "--dry-run" in argv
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
