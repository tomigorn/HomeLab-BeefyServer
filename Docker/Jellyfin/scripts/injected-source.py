#!/usr/bin/env python3
"""The source of the scripts JavaScript Injector serves, for the post-update checks: since 4.2 (Jellyfin 12 build, "Isolate inline scripts") each script is served as a JSON string (`var code = "…";`, quotes as \\u0022, + as \\u002B) run from a script element, so a grep on the served file misses any text with quotes or +. Older plain output passes through unchanged.

  curl …/JavaScriptInjector/private.js | injected-source.py
"""
import json
import re
import sys

CODE = re.compile(r'^var code = ("(?:[^"\\]|\\.)*");$', re.M)


def source(served):
    parts = CODE.findall(served)
    if not parts:
        return served
    return "\n".join(json.loads(p) for p in parts) + "\n"


def main(stdin=sys.stdin, stdout=sys.stdout):
    stdout.write(source(stdin.read()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
