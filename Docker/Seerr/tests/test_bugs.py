#!/usr/bin/env python3
"""download-now/bugs.py: general bug reports on report.holy-grail.ch (README "Bug reports"): who sees what, limits, edit/delete while open, admin status, the command.
Usage: python3 tests/test_bugs.py"""
import datetime
import importlib.util
import io
import json
import pathlib
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "download-now"))
_MOD = "download_now_" + pathlib.Path(__file__).stem  # own name per file: sys.modules[__name__] must stay this file's module
spec = importlib.util.spec_from_file_location(_MOD, ROOT / "download-now" / "download_now.py")
dn = importlib.util.module_from_spec(spec)
sys.modules[_MOD] = dn
spec.loader.exec_module(dn)
import bugs  # noqa: E402
import report  # noqa: E402

ORIGIN = "https://report.example.com"
SECRET = "s3cret-for-tests"
T = datetime.datetime(2026, 12, 18, 14, 0).timestamp()
DAY = 86400
ADMIN = dict(user="boss", groups="streaming-users|streaming-admins")


def ts(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def hdr(user="jane", groups="streaming-users", secret=SECRET, **extra):
    h = {"X-Report-Secret": secret, "X-authentik-username": user, "X-authentik-groups": groups}
    h.update(extra)
    return {k: v for k, v in h.items() if v is not None}


class World:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.manual = pathlib.Path(self.tmp.name, "manual.json")
        self.file = pathlib.Path(self.tmp.name, "bugs.json")

    def deps(self):
        return dn.Deps(seerr=None, arr=None, qbit=None, sab=None, manual_file=str(self.manual), report_secret=SECRET, report_origin=ORIGIN)

    def stored(self):
        return json.loads(self.file.read_text())["bugs"] if self.file.exists() else {}


def call(w, method, path, headers=None, body=None, raw=None):
    data = raw if raw is not None else json.dumps(body).encode() if body is not None else b""
    h = dict(headers if headers is not None else hdr())
    if method == "POST":
        h.setdefault("Origin", ORIGIN)
        h.setdefault("Content-Type", "application/json")
    status, ctype, out = report.handle(dn, method, path, h, data, w.deps())
    return status, (json.loads(out) if ctype.startswith("application/json") else out)


def new(w, text="Skipping doesn't work on our TV", device="Samsung TV, Moonfin", headers=None):
    return call(w, "POST", "/api/bugs", headers, {"text": text, "device": device})


class Base(unittest.TestCase):
    def setUp(self):
        bugs.NOW = lambda: T
        self.w = World()


class Create(Base):
    def test_saved_in_own_file_not_manual(self):
        status, out = new(self.w)
        self.assertEqual(status, 200)
        rec = self.w.stored()[out["id"]]
        self.assertEqual((rec["user"], rec["text"], rec["device"], rec["status"], rec["reply"]), ("jane", "Skipping doesn't work on our TV", "Samsung TV, Moonfin", "open", ""))
        self.assertFalse(self.w.manual.exists())

    def test_text_required_and_limits(self):
        for body in ({"text": "   "}, {"text": "x" * 2001}, {"text": "ok", "device": "d" * 101}, {"text": 5}, {"text": "ok", "device": 3}, {}):
            self.assertEqual(call(self.w, "POST", "/api/bugs", None, body)[0], 400, body)
        self.assertEqual(call(self.w, "POST", "/api/bugs", None, raw=b"[1]")[0], 400)
        self.assertEqual(new(self.w, text="x" * 2000, device="")[0], 200)

    def test_device_optional_and_trimmed(self):
        out = call(self.w, "POST", "/api/bugs", None, {"text": "  Login loops  "})[1]
        rec = self.w.stored()[out["id"]]
        self.assertEqual((rec["text"], rec["device"]), ("Login loops", ""))

    def test_needs_secret_origin_and_json(self):
        self.assertEqual(new(self.w, headers=hdr(secret="wrong"))[0], 403)
        self.assertEqual(new(self.w, headers=hdr(Origin="https://evil.example.com"))[0], 403)
        self.assertEqual(new(self.w, headers=hdr(**{"Content-Type": "text/plain"}))[0], 415)
        self.assertEqual(new(self.w, headers=hdr(groups="cloud-users"))[0], 403)
        self.assertEqual(self.w.stored(), {})


class Limits(Base):
    def test_five_per_day_own_counter(self):
        for _ in range(5):
            self.assertEqual(new(self.w)[0], 200)
        self.assertEqual(new(self.w)[1], {"error": "limit"})
        self.assertEqual(new(self.w)[0], 429)
        me = call(self.w, "GET", "/api/me")[1]
        self.assertEqual((me["left"], me["bugsLeft"], me["bugsDaily"]), (5, 0, 5))
        self.assertEqual(new(self.w, headers=hdr(user="ben"))[0], 200)
        bugs.NOW = lambda: T + DAY
        self.assertEqual(new(self.w)[0], 200)

    def test_deleting_does_not_give_one_back(self):
        ids = [new(self.w)[1]["id"] for _ in range(5)]
        self.assertEqual(call(self.w, "POST", "/api/bugs/delete", None, {"id": ids[0]})[0], 200)
        self.assertEqual(new(self.w)[0], 429)

    def test_admin_unlimited(self):
        for _ in range(7):
            self.assertEqual(new(self.w, headers=hdr(**ADMIN))[0], 200)
        self.assertIsNone(call(self.w, "GET", "/api/me", hdr(**ADMIN))[1]["bugsLeft"])


class View(Base):
    def test_own_only_newest_first_admin_all(self):
        a = new(self.w, text="first")[1]["id"]
        bugs.NOW = lambda: T + 60
        b = new(self.w, text="second")[1]["id"]
        new(self.w, text="ben's", headers=hdr(user="ben"))
        out = call(self.w, "GET", "/api/bugs")[1]
        self.assertEqual([x["id"] for x in out["bugs"]], [b, a])
        self.assertEqual(set(out["bugs"][0]), {"id", "user", "text", "device", "status", "reply", "at", "updated", "editable"})
        self.assertTrue(out["bugs"][0]["editable"])
        self.assertEqual(len(call(self.w, "GET", "/api/bugs", hdr(**ADMIN))[1]["bugs"]), 3)
        self.assertEqual({x["user"] for x in call(self.w, "GET", "/api/bugs", hdr(**ADMIN))[1]["bugs"]}, {"jane", "ben"})

    def test_admin_sees_others_not_editable(self):
        new(self.w)
        self.assertFalse(call(self.w, "GET", "/api/bugs", hdr(**ADMIN))[1]["bugs"][0]["editable"])

    def test_unreadable_store_is_never_overwritten(self):
        self.w.file.write_text("{broken")
        self.assertEqual(new(self.w)[0], 502)
        self.assertEqual(self.w.file.read_text(), "{broken")


class EditDelete(Base):
    def test_edit_own_while_open(self):
        i = new(self.w)[1]["id"]
        bugs.NOW = lambda: T + 30
        self.assertEqual(call(self.w, "POST", "/api/bugs/edit", None, {"id": i, "text": "Seeking jumps back", "device": "LG TV"})[0], 200)
        rec = self.w.stored()[i]
        self.assertEqual((rec["text"], rec["device"], rec["updated"]), ("Seeking jumps back", "LG TV", ts(T + 30)))
        self.assertEqual(call(self.w, "POST", "/api/bugs/edit", None, {"id": i, "text": " "})[0], 400)

    def test_others_report_is_not_found(self):
        i = new(self.w)[1]["id"]
        self.assertEqual(call(self.w, "POST", "/api/bugs/edit", hdr(user="ben"), {"id": i, "text": "mine now"})[0], 404)
        self.assertEqual(call(self.w, "POST", "/api/bugs/delete", hdr(user="ben"), {"id": i})[0], 404)
        self.assertEqual(call(self.w, "POST", "/api/bugs/delete", None, {"id": "nothex"})[0], 400)
        self.assertEqual(self.w.stored()[i]["text"], "Skipping doesn't work on our TV")

    def test_locked_once_worked_on(self):
        for st in ("progress", "fixed", "wontfix"):
            i = new(self.w, headers=hdr(user=st))[1]["id"]
            self.assertEqual(call(self.w, "POST", "/api/bugs/status", hdr(**ADMIN), {"id": i, "status": st, "reply": "ok"})[0], 200)
            self.assertEqual(call(self.w, "POST", "/api/bugs/edit", hdr(user=st), {"id": i, "text": "changed"}), (409, {"error": "locked"}))
            self.assertEqual(call(self.w, "POST", "/api/bugs/delete", hdr(user=st), {"id": i})[0], 409)
            self.assertFalse(call(self.w, "GET", "/api/bugs", hdr(user=st))[1]["bugs"][0]["editable"])

    def test_delete_own_open(self):
        i = new(self.w)[1]["id"]
        self.assertEqual(call(self.w, "POST", "/api/bugs/delete", None, {"id": i})[0], 200)
        self.assertEqual(self.w.stored(), {})


class Status(Base):
    def test_admin_sets_status_and_reply(self):
        i = new(self.w)[1]["id"]
        bugs.NOW = lambda: T + 90
        self.assertEqual(call(self.w, "POST", "/api/bugs/status", hdr(**ADMIN), {"id": i, "status": "fixed", "reply": "Update Moonfin to 1.2."})[0], 200)
        mine = call(self.w, "GET", "/api/bugs")[1]["bugs"][0]
        self.assertEqual((mine["status"], mine["reply"], mine["updated"]), ("fixed", "Update Moonfin to 1.2.", ts(T + 90)))
        self.assertEqual(self.w.stored()[i]["history"][-1], {"at": ts(T + 90), "by": "boss", "status": "fixed", "reply": "Update Moonfin to 1.2."})

    def test_back_to_open_unlocks(self):
        i = new(self.w)[1]["id"]
        call(self.w, "POST", "/api/bugs/status", hdr(**ADMIN), {"id": i, "status": "progress"})
        call(self.w, "POST", "/api/bugs/status", hdr(**ADMIN), {"id": i, "status": "open"})
        self.assertEqual(call(self.w, "POST", "/api/bugs/edit", None, {"id": i, "text": "more detail"})[0], 200)

    def test_not_for_users_and_checked(self):
        i = new(self.w)[1]["id"]
        self.assertEqual(call(self.w, "POST", "/api/bugs/status", None, {"id": i, "status": "fixed"})[0], 403)
        for body in ({"id": i, "status": "done"}, {"id": i, "status": "fixed", "reply": "r" * 501}, {"id": i, "status": "fixed", "reply": 1}):
            self.assertEqual(call(self.w, "POST", "/api/bugs/status", hdr(**ADMIN), body)[0], 400, body)
        self.assertEqual(call(self.w, "POST", "/api/bugs/status", hdr(**ADMIN), {"id": "0" * 12, "status": "fixed"})[0], 404)
        self.assertEqual(self.w.stored()[i]["status"], "open")


class Command(Base):
    def run_cli(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = bugs.main(list(args), {"DN_MANUAL_STATE": str(self.w.manual)})
        return code, buf.getvalue()

    def test_list_show_set(self):
        i = new(self.w)[1]["id"]
        j = new(self.w, text="Login loops\non the iPad", device="", headers=hdr(user="ben"))[1]["id"]
        call(self.w, "POST", "/api/bugs/status", hdr(**ADMIN), {"id": i, "status": "progress"})
        code, out = self.run_cli("list")
        self.assertEqual(code, 0)
        self.assertIn(i, out)
        self.assertIn(j, out)
        self.assertIn("Login loops", out)
        self.assertNotIn("on the iPad", out)
        k = new(self.w, text="done one")[1]["id"]
        call(self.w, "POST", "/api/bugs/status", hdr(**ADMIN), {"id": k, "status": "fixed"})
        code, out = self.run_cli("list", "--open")
        self.assertIn(i, out)
        self.assertIn(j, out)
        self.assertNotIn(k, out)
        code, out = self.run_cli("show", j)
        self.assertIn("on the iPad", out)
        self.assertEqual(self.run_cli("set", j, "fixed", "Fixed in the login flow.")[0], 0)
        rec = self.w.stored()[j]
        self.assertEqual((rec["status"], rec["reply"], rec["history"][-1]["by"]), ("fixed", "Fixed in the login flow.", "admin (command)"))

    def test_bad_input(self):
        i = new(self.w)[1]["id"]
        self.assertEqual(self.run_cli("set", i, "done")[0], 2)
        self.assertEqual(self.run_cli("show", "0" * 12)[0], 1)
        self.assertEqual(self.run_cli()[0], 2)
        self.assertEqual(self.w.stored()[i]["status"], "open")


if __name__ == "__main__":
    unittest.main()
