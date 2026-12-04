#!/usr/bin/env python3
"""Files waiting per night job, for fastpi's wakes (chapters 01:50, PGS subtitles 22:10): fastpi skips a job's wake when its count is 0 (fastpi repo Docker/Beefy-Waker README "Night jobs wake").
Counts only what a run would work on: chapters = SSD titles of chapters.py's library list without the files known to give no breaks (its state.json; HDD titles wait for a spinning HDD anyway); pgs-subtitles = SSD files with PGS that pgs-subtitles.py has not handled since they last changed (its state.json) and does not refuse (refused(): partly converted, not mkv, Nosferatu). Jellyfin's view plus a stat on the SSD branches: no file is opened, the HDD is never touched.
A job whose count fails is left out of the file and logged, so fastpi wakes for it (fail open).
Writes ~/.local/state/movie-downloads/waiting-files.json {"updated": time with zone, "chapters": n, "pgs-subtitles": n}; fastpi's beefy-night-jobs poll copies it while beefy is awake. Run by systemd/waiting-files.timer every 15 min.
Usage: scripts/waiting-files.py"""
import datetime
import importlib.util
import json
import os
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
OUT = pathlib.Path(os.environ.get("WF_OUT", pathlib.Path.home() / ".local" / "state" / "movie-downloads" / "waiting-files.json"))


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def ssd_copy(path, host, branches):
    """The file on an SSD branch, or None; only the SSD branches are looked at."""
    rel = pathlib.Path(path).relative_to(host)
    return next((pathlib.Path(b) / rel for b in branches if (pathlib.Path(b) / rel).exists()), None)


def chapters_waiting(cands, on_ssd, state, known):
    n = 0
    for c in cands:
        copy = on_ssd(c["path"])
        if copy is not None and not (c["path"] in state and known(state[c["path"]], os.stat(copy))):
            n += 1
    return n


def pgs_waiting(paths, state, on_ssd, done_before, refused):
    n = 0
    for p in paths:
        copy = on_ssd(p)
        if copy is not None and not done_before(state.get(p), os.stat(copy)) and not refused(p):
            n += 1
    return n


def snapshot(jobs, now):
    out = {"updated": now.isoformat(timespec="seconds")}
    for name, count in jobs.items():
        try:
            out[name] = count()
        except Exception as e:  # noqa: BLE001
            print(f"{name}: count failed, left out (fastpi wakes for it): {e}", file=sys.stderr)
    return out


def write(path, data):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data) + "\n")
    os.replace(tmp, path)


def count_chapters():
    ch = load("chapters", "chapters.py")
    return chapters_waiting(ch.library_candidates(ch.library_items()), lambda p: ssd_copy(p, ch.DATA_HOST, ch.SSD_BRANCHES), ch.read_state(), ch.known_no_breaks)


def count_pgs():
    pg = load("pgs_subtitles", "pgs-subtitles.py")
    state = json.loads(pg.STATE.read_text()) if pg.STATE.exists() else {}
    branches = [b.rstrip("/") for b in pg.SSD_BRANCHES]
    return pgs_waiting(pg.library_files(), state, lambda p: ssd_copy(p, pg.DATA_HOST, branches), pg.done_before, pg.refused)


def main(argv):
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0
    d = snapshot({"chapters": count_chapters, "pgs-subtitles": count_pgs}, datetime.datetime.now().astimezone())
    write(OUT, d)
    print("files waiting: " + ", ".join(f"{k} {v}" for k, v in d.items() if k != "updated"))
    return 0 if len(d) == 3 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
