"""Real Jellyfin transcodes through the API, as the canary-test user: a device profile that cannot play one part of the file makes Jellyfin transcode exactly that part.
Used by canary-transcodes.py (the verifier's test plays) and transcode-limits.py capture (Jellyfin's own ffmpeg command per part)."""
import json
import pathlib
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "scripts"))
import jellyfin_api  # noqa: E402
import jellyfin_quickconnect  # noqa: E402

# Jellyfin's bridge address, as playback-watch: the idle watcher does not count it as a visitor
BASE = "http://172.28.11.4:8096"
CANARY = "canary-test"
CLIENT, VERSION = "activity-test", "1"
SSD_BRANCHES = ["/srv/.disks/ssd-hot", "/srv/.disks/ssd-hot2"]
MEDIA_ROOT = "/srv/video/media"

ALL_AUDIO = "aac,ac3,eac3,dts,truehd,flac,opus,mp3"
TEXT_SUBS = [{"Format": f, "Method": "External"} for f in ("srt", "subrip", "ass", "ssa", "vtt")]
SDR_ONLY = {"Condition": "EqualsAny", "Property": "VideoRangeType", "Value": "SDR", "IsRequired": False}
MAX_1080 = [{"Condition": "LessThanEqual", "Property": "Width", "Value": "1920", "IsRequired": False}, {"Condition": "LessThanEqual", "Property": "Height", "Value": "1080", "IsRequired": False}]

# kind: what the file must be (pick()); profile: what the "device" can play; the rest is transcoded
KINDS = {
    "hdr-subs": {"file": "4k-hdr-pgs", "subs": True, "video": "hevc,h264", "audio": ALL_AUDIO, "conditions": [SDR_ONLY], "what": "4K HDR with picture subtitles: tone-mapping and burn-in"},
    "hdr": {"file": "4k-hdr", "subs": False, "video": "hevc,h264", "audio": ALL_AUDIO, "conditions": [SDR_ONLY] + MAX_1080, "what": "4K HDR to 1080p SDR (tone-mapping)"},
    "4k": {"file": "4k-sdr", "subs": False, "video": "hevc,h264", "audio": ALL_AUDIO, "conditions": MAX_1080, "what": "4K HEVC SDR scaled to 1080p"},
    "subtitles": {"file": "1080-h264-pgs", "subs": True, "video": "h264", "audio": ALL_AUDIO, "conditions": [], "what": "1080p H.264 with picture subtitles burned in"},
    "audio": {"file": "1080-h264-eac3", "subs": False, "video": "h264,hevc", "audio": "aac", "conditions": [], "what": "audio only: video copied, EAC3 to AAC"},
}


def profile(kind):
    k = KINDS[kind]
    return {
        "Name": "activity-test", "MaxStreamingBitrate": 200_000_000, "MaxStaticBitrate": 200_000_000,
        "DirectPlayProfiles": [{"Container": "mkv,mp4", "Type": "Video", "VideoCodec": k["video"], "AudioCodec": k["audio"]}],
        "TranscodingProfiles": [{"Container": "mp4", "Type": "Video", "VideoCodec": k["video"], "AudioCodec": "aac" if k["audio"] == "aac" else "aac,ac3,eac3", "Protocol": "hls",
                                 "Context": "Streaming", "MaxAudioChannels": "8", "MinSegments": 1, "BreakOnNonKeyFrames": True}],
        "CodecProfiles": [{"Type": "Video", "Codec": c, "Conditions": k["conditions"]} for c in k["video"].split(",")] if k["conditions"] else [],
        "ContainerProfiles": [], "SubtitleProfiles": TEXT_SUBS,
    }


def _streams(item):
    ms = item.get("MediaStreams") or []
    video = next((m for m in ms if m.get("Type") == "Video"), None)
    audio = [m for m in ms if m.get("Type") == "Audio"]
    pgs = [m for m in ms if m.get("Type") == "Subtitle" and not m.get("IsExternal") and (m.get("Codec") or "").lower() in ("pgssub", "hdmv_pgs_subtitle")]
    return video, audio, pgs


def file_kind(item):
    """Which test file kinds an item is (a set)."""
    video, audio, pgs = _streams(item)
    if not video:
        return set()
    h, w, codec, rng = video.get("Height") or 0, video.get("Width") or 0, (video.get("Codec") or "").lower(), (video.get("VideoRangeType") or "").upper()
    uhd, fhd = h >= 2000 or w >= 3800, 1000 <= h < 1100 and w <= 1920
    out = set()
    if uhd and codec == "hevc" and rng.startswith("HDR10"):
        out.add("4k-hdr")
        if pgs:
            out.add("4k-hdr-pgs")
    if uhd and codec == "hevc" and rng == "SDR":
        out.add("4k-sdr")
    first_audio = (audio[0].get("Codec") or "").lower() if audio else ""
    if fhd and codec == "h264" and pgs:
        out.add("1080-h264-pgs")
    if fhd and codec == "h264" and first_audio == "eac3":
        out.add("1080-h264-eac3")
    return out


def on_ssd(path):
    rel = path.removeprefix("/media/")
    return any(pathlib.Path(b, "media", rel).exists() for b in SSD_BRANCHES)


class Jellyfin:
    def __init__(self, key=None):
        self.key = key or jellyfin_api.KEY_FILE.read_text().strip()

    def call(self, method, path, body=None, auth=None, raw=False, timeout=30):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(BASE + path, data=data, method=method, headers={"Authorization": auth or f'MediaBrowser Token="{self.key}"'})
        if data is not None:
            req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            out = resp.read()
        if raw:
            return out
        return json.loads(out) if out else None

    def admin(self, method, path, body=None):
        return self.call(method, path, body)

    def sessions(self):
        return self.call("GET", "/Sessions?ActiveWithinSeconds=60") or []

    def version(self):
        return (self.call("GET", "/System/Info/Public") or {}).get("Version", "?")

    def canary(self):
        return next(u for u in self.call("GET", "/Users") if u.get("Name") == CANARY)

    def set_canary_disabled(self, disabled):
        u = self.canary()
        policy = dict(u["Policy"], IsDisabled=disabled)
        self.call("POST", f"/Users/{u['Id']}/Policy", policy)
        if self.canary()["Policy"].get("IsDisabled") != disabled:
            raise RuntimeError("canary policy did not change")
        return u["Id"]

    def item(self, item_id):
        items = (self.call("GET", f"/Items?Ids={item_id}&Fields=MediaStreams,Path") or {}).get("Items") or []
        return items[0] if items else None

    def pick(self, kind):
        """The first file (by path) of that kind on an SSD branch, so no HDD spins up."""
        want = KINDS[kind]["file"]
        items = (self.call("GET", "/Items?Recursive=true&IncludeItemTypes=Movie,Episode&Fields=MediaStreams,Path&Limit=20000", timeout=120) or {}).get("Items") or []
        for it in sorted((i for i in items if i.get("Path")), key=lambda i: i["Path"]):
            if want in file_kind(it) and on_ssd(it["Path"]):
                return it
        raise RuntimeError(f"no {want} file on the SSDs")


def header(device_id, token=None):
    return jellyfin_quickconnect.header(CLIENT, CLIENT, device_id, VERSION, token)


class Play:
    """One playing session: PlaybackInfo with the kind's profile, the HLS playlist, segments fetched in real time, progress reported."""

    def __init__(self, jf, kind, user_id, item):
        self.jf, self.kind, self.user_id, self.item = jf, kind, user_id, item
        self.device = f"activity-test-{kind}"
        self.token = jellyfin_quickconnect.token(CLIENT, CLIENT, self.device, VERSION, user_id, http=self._http, admin=jf.admin)
        self.auth = header(self.device, self.token)
        _, audio, pgs = _streams(item)
        self.audio_index = audio[0]["Index"] if audio else None
        self.sub_index = pgs[0]["Index"] if KINDS[kind]["subs"] and pgs else -1
        self.stop_flag = threading.Event()
        self.thread = None
        self.position = 0
        self.session_id = None

    def _http(self, method, path, body=None, auth=""):
        return self.jf.call(method, path, body, auth=auth)

    def _info(self):
        return {"ItemId": self.item["Id"], "MediaSourceId": self.item["Id"], "PlaySessionId": self.session_id, "AudioStreamIndex": self.audio_index,
                "SubtitleStreamIndex": self.sub_index, "PlayMethod": "Transcode", "CanSeek": True, "IsPaused": False, "PositionTicks": self.position}

    def start(self):
        body = {"UserId": self.user_id, "DeviceProfile": profile(self.kind), "MaxStreamingBitrate": 200_000_000, "MaxAudioChannels": 8, "StartTimeTicks": 0, "AudioStreamIndex": self.audio_index,
                "SubtitleStreamIndex": self.sub_index, "MediaSourceId": self.item["Id"], "EnableDirectPlay": True, "EnableDirectStream": True, "EnableTranscoding": True,
                "AllowVideoStreamCopy": True, "AllowAudioStreamCopy": True, "AutoOpenLiveStream": True}
        info = self.jf.call("POST", f"/Items/{self.item['Id']}/PlaybackInfo?UserId={self.user_id}", body, auth=self.auth)
        self.session_id = info["PlaySessionId"]
        url = (info["MediaSources"][0] or {}).get("TranscodingUrl")
        if not url:
            raise RuntimeError(f"{self.kind}: Jellyfin would not transcode this file with the test profile")
        master = self.jf.call("GET", url, auth=self.auth, raw=True).decode()
        variant = next(line for line in master.splitlines() if line and not line.startswith("#"))
        self.base = url.split("?")[0].rsplit("/", 1)[0] + "/"
        media = self.jf.call("GET", self.base + variant, auth=self.auth, raw=True).decode()
        vdir = (self.base + variant).split("?")[0].rsplit("/", 1)[0] + "/"
        self.segments = [vdir + line for line in media.splitlines() if line and not line.startswith("#")]
        init = next((line.split('URI="')[1].split('"')[0] for line in media.splitlines() if line.startswith("#EXT-X-MAP")), None)
        self.jf.call("POST", "/Sessions/Playing", self._info(), auth=self.auth)
        if init:
            self._get(vdir + init)
        self.jf.call("POST", "/Sessions/Playing/Progress", self._info(), auth=self.auth)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _get(self, url):
        try:
            self.jf.call("GET", url, auth=self.auth, raw=True, timeout=120)
            return True
        except (urllib.error.URLError, TimeoutError, OSError):
            return False

    def _run(self):
        """Like a player: one 3 s segment every 3 s, progress every 10 s."""
        last = 0.0
        for i, seg in enumerate(self.segments):
            if self.stop_flag.is_set():
                return
            t0 = time.monotonic()
            self._get(seg)
            self.position = int((i + 1) * 3 * 1e7)
            if time.monotonic() - last >= 10:
                try:
                    self.jf.call("POST", "/Sessions/Playing/Progress", self._info(), auth=self.auth)
                except (urllib.error.URLError, OSError):
                    pass
                last = time.monotonic()
            self.stop_flag.wait(max(0.0, 3 - (time.monotonic() - t0)))

    def stop(self):
        """Stops the play and its encoding and signs the device out; every step is tried."""
        self.stop_flag.set()
        errors = []
        for method, path, body in [("POST", "/Sessions/Playing/Stopped", self._info()),
                                   ("DELETE", f"/Videos/ActiveEncodings?deviceId={urllib.parse.quote(self.device)}&playSessionId={self.session_id}", None),
                                   ("POST", "/Sessions/Logout", None)]:
            try:
                self.jf.call(method, path, body, auth=self.auth)
            except (urllib.error.URLError, OSError) as e:
                errors.append(f"{path.split('?')[0]}: {e}")
        if self.thread:
            self.thread.join(10)
        return errors
