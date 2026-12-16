import importlib.util
import io
import json
import pathlib
import unittest

_spec = importlib.util.spec_from_file_location("injected_source", pathlib.Path(__file__).with_name("injected-source.py"))
js = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(js)

SRC_A = 'window.HssTrendingHide = {"user": ["a"]};\nvar u = "Sessions/" + encodeURIComponent(id) + "/Playing";\nif (a && b) x("<b>");'
SRC_B = 'console.log("two");'


def isolated(name, src):
    """As JavaScript Injector 4.2 (Jellyfin 12 build) serves a script: a JSON string (System.Text.Json escaping) run from a script element."""
    body = json.dumps(src)[1:-1].replace('\\"', "\\u0022")
    for c, e in (("+", "\\u002B"), ("&", "\\u0026"), ("<", "\\u003C"), (">", "\\u003E"), ("'", "\\u0027")):
        body = body.replace(c, e)
    return f"/* User Script: {name} */\n(function() {{ try {{\nvar code = \"{body}\";\ntry {{ new Function(code); }} catch (e) {{ }}\nvar s = document.createElement('script');\ns.textContent = code;\ndocument.head.appendChild(s);\n}} catch (e) {{ }} }})();\n"


class Decode(unittest.TestCase):
    def test_isolated_scripts_come_back_as_their_source(self):
        served = isolated("A", SRC_A) + "\n" + isolated("B", SRC_B)
        self.assertNotIn('"user": [', served)
        out = js.source(served)
        self.assertIn('"user": [', out)
        self.assertIn('Sessions/" + encodeURIComponent(id) + "/Playing', out)
        self.assertIn('if (a && b) x("<b>");', out)
        self.assertIn(SRC_B, out)

    def test_plain_served_scripts_pass_through(self):
        plain = "/* User Script: A */\n(function() { try {\n" + SRC_A + "\n} catch (e) {} })();\n"
        self.assertEqual(js.source(plain), plain)

    def test_cli_reads_stdin(self):
        out = io.StringIO()
        js.main(io.StringIO(isolated("A", SRC_A)), out)
        self.assertIn('"user": [', out.getvalue())


if __name__ == "__main__":
    unittest.main()
