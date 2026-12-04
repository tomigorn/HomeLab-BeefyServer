#!/usr/bin/env python3
"""Real test transcodes as the canary-test Jellyfin user, for checking the Activity page (README.md in this folder).
  canary-transcodes.py start [KIND...] [--minutes N]   default: hdr-subs audio, 15 min; runs as the user unit jf-test-transcodes, returns once Jellyfin transcodes
  canary-transcodes.py stop                            ends the plays, signs the devices out, disables the canary again, checks all of it
  canary-transcodes.py status                          the canary's playing sessions (kind, play method, reasons)
  KIND: hdr-subs (4K HDR + picture subtitles), audio (audio only), hdr, 4k, subtitles
The canary is enabled only while the plays run; it is disabled again on stop, on the time limit and on any failure."""
import pathlib
import signal
import subprocess
import sys
import threading
import time

import jfplay

UNIT = "jf-test-transcodes"
HERE = pathlib.Path(__file__).resolve().parent


def canary_sessions(jf, uid):
    return [s for s in jf.sessions() if s.get("UserId") == uid and s.get("NowPlayingItem")]


def describe(s):
    t = s.get("TranscodingInfo") or {}
    return f"{s.get('DeviceId')}: {(s.get('PlayState') or {}).get('PlayMethod')} video {'copy' if t.get('IsVideoDirect') else 'converted'} · reasons {', '.join(t.get('TranscodeReasons') or []) or '-'}"


def keep(kinds, minutes):
    jf = jfplay.Jellyfin()
    done = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: done.set())
    signal.signal(signal.SIGINT, lambda *_: done.set())
    plays, errors = [], []
    uid = jf.set_canary_disabled(False)
    try:
        for kind in kinds:
            p = jfplay.Play(jf, kind, uid, jf.pick(kind))
            plays.append(p)
            p.start()
            print(f"{kind}: started ({jfplay.KINDS[kind]['what']})", flush=True)
        done.wait(minutes * 60)
    finally:
        for p in plays:
            errors += p.stop()
        jf.set_canary_disabled(True)
        print("stopped; canary disabled" + (f"; {errors}" if errors else ""), flush=True)


def start(kinds, minutes):
    if subprocess.run(["systemctl", "--user", "is-active", "-q", UNIT]).returncode == 0:
        sys.exit(f"{UNIT} already runs: canary-transcodes.py stop first")
    subprocess.run(["systemd-run", "--user", f"--unit={UNIT}", "--collect", "-p", "TimeoutStopSec=60", f"--working-directory={HERE}",
                    sys.executable, str(HERE / "canary-transcodes.py"), "keep", *kinds, "--minutes", str(minutes)], check=True)
    jf = jfplay.Jellyfin()
    uid = jf.canary()["Id"]
    for _ in range(45):
        time.sleep(2)
        ss = [s for s in canary_sessions(jf, uid) if s.get("TranscodingInfo") and (s.get("PlayState") or {}).get("PlayMethod") == "Transcode"]
        if len(ss) >= len(kinds):
            for s in ss:
                print(describe(s))
            print(f"transcoding; ends by itself after {minutes} min. Stop: canary-transcodes.py stop")
            return
        if subprocess.run(["systemctl", "--user", "is-active", "-q", UNIT]).returncode != 0:
            break
    subprocess.run(["journalctl", "--user", "-u", UNIT, "-n", "20", "--no-pager"])
    stop()
    sys.exit("the test plays did not start transcoding (log above); stopped again")


def stop():
    subprocess.run(["systemctl", "--user", "stop", UNIT], stderr=subprocess.DEVNULL)
    jf = jfplay.Jellyfin()
    u = jf.canary()
    if not u["Policy"].get("IsDisabled"):
        jf.set_canary_disabled(True)
    time.sleep(2)
    left = canary_sessions(jf, u["Id"])
    print("canary disabled: yes; playing sessions left: " + (str(len(left)) if left else "none"))
    if left:
        sys.exit(1)


def status():
    jf = jfplay.Jellyfin()
    ss = canary_sessions(jf, jf.canary()["Id"])
    for s in ss:
        print(describe(s))
    print(f"{len(ss)} test plays")


def main(argv):
    if not argv or argv[0] not in ("start", "keep", "stop", "status"):
        sys.exit(__doc__)
    minutes = 15
    if "--minutes" in argv:
        i = argv.index("--minutes")
        minutes = float(argv[i + 1])
        argv = argv[:i] + argv[i + 2:]
    kinds = argv[1:] or ["hdr-subs", "audio"]
    if argv[0] in ("start", "keep") and (bad := [k for k in kinds if k not in jfplay.KINDS]):
        sys.exit(f"unknown kind {bad}; kinds: {', '.join(jfplay.KINDS)}")
    if not 0 < minutes <= 120:
        sys.exit("--minutes 1..120")
    {"start": lambda: start(kinds, minutes), "keep": lambda: keep(kinds, minutes), "stop": stop, "status": status}[argv[0]]()


if __name__ == "__main__":
    main(sys.argv[1:])
