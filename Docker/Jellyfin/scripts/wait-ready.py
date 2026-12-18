#!/usr/bin/env python3
"""Wait until Jellyfin has loaded the named plugins (Active), bounded; exit 0 when ready, 1 on timeout. Used by Docker/_global/post-update.d/Jellyfin.sh: right after a restart the plugin list is empty for a minute."""
import sys
import time

sys.path.insert(0, __import__("os").path.dirname(__file__))

LOADED = ("Active", "Superseded")


def missing(plugins, expected):
    got = {p.get("Name") for p in plugins or [] if p.get("Status") in LOADED}
    return [n for n in expected if n not in got]


def wait(expected, fetch, timeout=180, sleep=time.sleep, now=time.monotonic, step=5):
    start = now()
    while True:
        try:
            left = missing(fetch(), expected)
        except Exception:  # noqa: BLE001
            left = list(expected)
        if not left:
            return True, "plugins loaded"
        if now() - start >= timeout:
            return False, f"not loaded after {timeout} s: {', '.join(left)}"
        sleep(step)


def main():
    from jellyfin_api import api
    ok, msg = wait(sys.argv[1:], lambda: api("GET", "/Plugins"))
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
