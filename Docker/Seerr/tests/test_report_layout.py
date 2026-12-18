#!/usr/bin/env python3
"""report.holy-grail.ch in a real browser against the real report.handle (fake Radarr/Sonarr from test_report): desktop 1280 px shows the title report and the bug column side by side,
a phone (390 px) starts with the choice; a Jellyfin link skips it; send, edit, delete, admin status + reply; nothing wider than the screen. Needs Playwright (skipped without it):
  sudo docker run --rm --network none -v $PWD:/w:ro -w /w seerr-bar-test:local python3 tests/test_report_layout.py
Screenshots: add -e SHOT_DIR=/shots -v <dir>:/shots"""
import json
import os
import pathlib
import sys
import unittest

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_report as tr  # noqa: E402
import bugs  # noqa: E402

BASE = "https://report.example.com"
WHO = {"user": "jane", "groups": "streaming-users"}


def serve(world):
    def handle(route):
        req = route.request
        path = req.url.split(BASE, 1)[1]
        h = tr.hdr(user=WHO["user"], groups=WHO["groups"])
        if req.method == "POST":
            h.update({"Origin": tr.ORIGIN, "Content-Type": "application/json"})
        status, ctype, data = tr.report.handle(tr.dn, req.method, path, h, (req.post_data or "").encode(), world.deps())
        route.fulfill(status=status, body=data, content_type=ctype)
    return handle


@unittest.skipIf(sync_playwright is None, "playwright not installed")
class Layout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        tr.reset()
        tr.report.KICK = lambda dn_, deps, pid: None
        WHO.update(user="jane", groups="streaming-users")
        self.w = tr.World()

    def page(self, width, mobile, url="/"):
        p = self.browser.new_page(viewport={"width": width, "height": 900}, is_mobile=mobile, has_touch=mobile, device_scale_factor=2 if os.environ.get("SHOT_DIR") else 1)
        p.route(BASE + "/**", serve(self.w))
        p.on("dialog", lambda d: d.accept())
        p.goto(BASE + url)
        return p

    def shot(self, p, name):
        d = os.environ.get("SHOT_DIR")
        if d:
            p.screenshot(path=str(pathlib.Path(d, name + ".png")), full_page=True)

    def no_scroll(self, p):
        self.assertTrue(p.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def send_bug(self, p, text, device=""):
        p.fill("[data-bug-text]", text)
        if device:
            p.fill("[data-bug-device]", device)
        p.click("[data-bug-form] button[type=submit]")
        p.wait_for_selector("[data-bug-sent]")

    def test_desktop_side_by_side(self):
        p = self.page(1280, False)
        p.wait_for_selector("[data-bug-list]")
        main, side = p.locator(".col-main").bounding_box(), p.locator(".col-side").bounding_box()
        self.assertLess(main["x"] + main["width"], side["x"] + 1)
        self.assertGreater(main["width"], side["width"])
        self.assertEqual(p.locator("[data-bug-text]").count(), 0)
        p.click("[data-bug-open]")
        self.send_bug(p, "Skipping forward doesn't work on our Samsung TV.\nIt jumps back to the start.", "Samsung TV, Moonfin")
        self.assertIn("4", p.inner_text("[data-bug-left]"))
        item = p.locator("[data-bug]").first
        self.assertEqual(item.locator("[data-bug-status]").get_attribute("data-bug-status"), "open")
        self.assertIn("Samsung TV, Moonfin", item.inner_text())
        p.fill("[data-find] input", "Some")
        self.assertEqual(p.locator("[data-browse]").count(), 1)
        self.no_scroll(p)
        self.shot(p, "1-desktop")

    def test_phone_choice_bug_page_edit_delete(self):
        p = self.page(390, True)
        p.wait_for_selector("[data-choice]")
        self.assertEqual(p.locator("[data-choice]").count(), 2)
        self.assertEqual(p.locator("[data-find]").count(), 0)
        self.no_scroll(p)
        self.shot(p, "2-phone-choice")
        p.click("[data-choice=bug]")
        p.wait_for_selector("[data-bug-list]")
        self.send_bug(p, "Login loops on the old iPad")
        self.send_bug(p, "Subtitles are tiny on the phone", "Phone, Jellyfin app")
        WHO.update(user="boss", groups="streaming-users|streaming-admins")
        recs = self.w.store.with_name("bugs.json")
        ids = {r["text"]: r["id"] for r in json.loads(recs.read_text())["bugs"].values()}
        bugs.set_status(str(self.w.store), "boss", {"id": ids["Subtitles are tiny on the phone"], "status": "fixed", "reply": "Subtitle size is now in Settings → Playback."})
        WHO.update(user="jane", groups="streaming-users")
        p.reload()
        p.wait_for_selector("[data-bug-reply]")
        fixed = p.locator("[data-bug=\"%s\"]" % ids["Subtitles are tiny on the phone"])
        self.assertEqual(fixed.locator("[data-bug-edit]").count(), 0)
        self.assertIn("Settings → Playback", fixed.inner_text())
        mine = p.locator("[data-bug=\"%s\"]" % ids["Login loops on the old iPad"])
        mine.locator("[data-bug-edit]").click()
        p.fill("[data-bug=\"%s\"] [data-bug-text]" % ids["Login loops on the old iPad"], "Login loops on the old iPad after the update")
        p.click("[data-bug=\"%s\"] button[type=submit]" % ids["Login loops on the old iPad"])
        p.wait_for_function("document.body.innerText.includes('after the update')")
        self.no_scroll(p)
        self.shot(p, "3-phone-bug-page")
        p.locator("[data-bug=\"%s\"] [data-bug-delete]" % ids["Login loops on the old iPad"]).click()
        p.wait_for_function("!document.body.innerText.includes('after the update')")
        self.assertEqual(p.locator("[data-bug]").count(), 1)
        p.click("[data-back]")
        p.wait_for_selector("[data-choice]")

    def test_phone_admin_sets_status(self):
        p = self.page(390, True, "/#bug")
        self.send_bug(p, "Skipping doesn't work on our TV", "Samsung TV")
        WHO.update(user="boss", groups="streaming-users|streaming-admins")
        p.reload()
        p.wait_for_selector("[data-bug-set]")
        p.select_option("[data-bug-set]", "progress")
        p.fill("[data-bug-reply-input]", "Looking at Moonfin's seek setting.")
        p.click("form.admin-row button")
        p.wait_for_selector("[data-bug-status=progress]")
        self.assertIn("by jane", p.inner_text("[data-bug-list]"))
        self.no_scroll(p)
        self.shot(p, "4-phone-admin")
        WHO.update(user="jane", groups="streaming-users")
        p.reload()
        p.wait_for_selector("[data-bug-reply]")
        self.assertEqual(p.locator("[data-bug-edit]").count(), 0)

    def test_view_query_opens_bug_page(self):
        p = self.page(390, True, "/?view=bug")
        p.wait_for_selector("[data-bug-list]")
        self.assertEqual(p.evaluate("location.search + location.hash"), "#bug")
        self.assertEqual(p.locator("[data-choice]").count(), 0)

    def test_jellyfin_link_skips_choice(self):
        p = self.page(390, True, "/?type=movie&tmdb=4242")
        p.wait_for_selector("[data-reasons]")
        self.assertEqual(p.evaluate("location.hash"), "#title")
        self.assertIn("Some Film", p.inner_text("[data-find]"))
        self.assertEqual(p.locator("[data-choice]").count(), 0)
        self.no_scroll(p)
        self.shot(p, "5-phone-jellyfin-link")


if __name__ == "__main__":
    unittest.main()
