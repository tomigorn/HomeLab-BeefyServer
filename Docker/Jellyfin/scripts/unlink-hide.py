#!/usr/bin/env python3
"""Idempotent: the OIDC plugin's unlink buttons (own profile, admin user page) are hidden by Branding -> Custom CSS. The unlink calls themselves get 403 at fastpi's Traefik; break-glass = shell on host.

Usage: python3 unlink-hide.py [--beta]
"""
import pathlib
import sys

import jellyfin_api as j

MARK = "/* hg: unlink-hide */"
RULE = ("#oidc-admin-panel button.button-delete, :has(> * > p > [data-oidc-status-text]) > * > button.button-delete"
        " { display: none !important; }")
LINE = f"{MARK} {RULE}"


def updated(branding):
    css = branding.get("CustomCss") or ""
    if LINE in css.splitlines():
        return None
    kept = [line for line in css.splitlines() if not line.startswith(MARK)]
    return {**branding, "CustomCss": "\n".join(kept + [LINE])}


def main():
    args = sys.argv[1:]
    if args not in ([], ["--beta"]):
        print(__doc__.strip())
        return
    if args:
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent.parent / "Jellyfin-Beta" / "scripts"))
        import beta_api  # noqa: F401  points jellyfin_api at the beta
    new = updated(j.api("GET", "/System/Configuration/branding") or {})
    if new is None:
        print("unlink hide: ok")
        return
    j.api("POST", "/System/Configuration/branding", new)
    print(f"unlink hide: set on {j.BASE}. Check: /web/#/userprofile shows no Unlink button")


if __name__ == "__main__":
    main()
