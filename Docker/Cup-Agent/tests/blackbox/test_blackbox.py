"""Cup must not exit when a registry rate-limits (429): upstream issue sergi0g/cup#179, fix PR #184.
Three fake registries on loopback: 5001 answers 429 on tags/list, 5002 sends the client to a token endpoint that answers 429, 5003 is healthy.
Env: SUT = path of the cup binary."""
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SUT = os.environ["SUT"]
TOO_MANY = b'{"errors":[{"code":"TOOMANYREQUESTS","message":"too many requests"}]}'
HITS = {}


class Registry(BaseHTTPRequestHandler):
    mode = ""

    def log_message(self, *a):
        pass

    def reply(self, code, body=b"{}", headers=()):
        HITS.setdefault(self.mode, []).append(self.path)
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = self.path
        if p == "/v2/":
            if self.mode == "token429":
                return self.reply(401, b"{}", [("WWW-Authenticate", 'Bearer realm="http://127.0.0.1:5002/token",service="fake"')])
            return self.reply(200)
        if p.startswith("/token"):
            return self.reply(429, TOO_MANY, [("Retry-After", "1")])
        if p.endswith("/tags/list"):
            if self.mode == "tags429":
                return self.reply(429, TOO_MANY, [("Retry-After", "1")])
            return self.reply(200, json.dumps({"name": "foo/bar", "tags": ["1.0", "1.1"]}).encode())
        self.reply(404)

    do_HEAD = do_GET


def serve(port, mode):
    handler = type("H" + mode, (Registry,), {"mode": mode})
    srv = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def config(images):
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump({"version": 3, "socket": "none", "images": {"extra": images},
               "registries": {f"127.0.0.1:{p}": {"insecure": True} for p in (5001, 5002, 5003)}}, f)
    f.close()
    return f.name


def by_ref(images):
    return {i["reference"]: i for i in images}


class Blackbox(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.servers = [serve(5001, "tags429"), serve(5002, "token429"), serve(5003, "ok")]

    @classmethod
    def tearDownClass(cls):
        for s in cls.servers:
            s.shutdown()

    def setUp(self):
        HITS.clear()

    def test_check_survives_429_and_reports_error(self):
        refs = ["127.0.0.1:5001/foo/bar:1.0", "127.0.0.1:5002/foo/bar:1.0", "127.0.0.1:5003/foo/bar:1.0"]
        r = subprocess.run([SUT, "-c", config(refs), "check", "-r"], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, f"cup exited {r.returncode}: {r.stderr[-300:]}")
        self.assertTrue(HITS.get("tags429"), "the 429 on tags/list was never served")
        self.assertTrue(HITS.get("token429"), "the 429 on the token endpoint was never served")
        got = by_ref(json.loads(r.stdout)["images"])
        self.assertEqual(set(got), set(refs))
        for ref in refs[:2]:
            self.assertIsNone(got[ref]["result"]["has_update"], ref)
            self.assertIn("429", got[ref]["result"]["error"], ref)
        self.assertTrue(got[refs[2]]["result"]["has_update"])
        self.assertIsNone(got[refs[2]]["result"]["error"])

    def test_server_keeps_serving_after_429_refresh(self):
        refs = ["127.0.0.1:5001/foo/bar:1.0", "127.0.0.1:5003/foo/bar:1.0"]
        p = subprocess.Popen([SUT, "-c", config(refs), "serve", "-p", "18000"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            data = None
            for _ in range(240):
                if p.poll() is not None:
                    self.fail(f"cup serve exited {p.returncode}: {p.stdout.read()[-300:]}")
                try:
                    data = json.load(urllib.request.urlopen("http://127.0.0.1:18000/api/v3/json", timeout=5))
                    if data["images"]:
                        break
                except OSError:
                    pass
                time.sleep(0.5)
            self.assertIsNotNone(data, "no answer from /api/v3/json")
            urllib.request.urlopen("http://127.0.0.1:18000/api/v3/refresh", timeout=120).read()
            self.assertIsNone(p.poll(), "cup serve died on the refresh")
            got = by_ref(json.load(urllib.request.urlopen("http://127.0.0.1:18000/api/v3/json", timeout=5))["images"])
            self.assertIn("429", got[refs[0]]["result"]["error"])
            self.assertTrue(got[refs[1]]["result"]["has_update"])
        finally:
            p.kill()
            p.wait()


if __name__ == "__main__":
    unittest.main()
