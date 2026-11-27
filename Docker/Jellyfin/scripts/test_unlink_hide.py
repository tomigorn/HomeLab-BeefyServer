import importlib.util
import pathlib
import unittest

_spec = importlib.util.spec_from_file_location("unlink_hide", pathlib.Path(__file__).with_name("unlink-hide.py"))
uh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(uh)


class UnlinkHideTest(unittest.TestCase):
    def test_rule_hides_the_admin_and_the_profile_unlink_button(self):
        self.assertIn("#oidc-admin-panel button.button-delete", uh.LINE)
        self.assertIn(":has(> * > p > [data-oidc-status-text]) > * > button.button-delete", uh.LINE)
        self.assertIn("display: none !important", uh.LINE)

    def test_adds_the_rule_and_keeps_other_branding_and_css(self):
        self.assertEqual(uh.updated({"LoginDisclaimer": "x", "CustomCss": ".a { color: red; }"}),
                         {"LoginDisclaimer": "x", "CustomCss": ".a { color: red; }\n" + uh.LINE})

    def test_empty_css(self):
        self.assertEqual(uh.updated({"CustomCss": None}), {"CustomCss": uh.LINE})

    def test_nothing_to_do_when_already_set(self):
        self.assertIsNone(uh.updated({"CustomCss": ".a {}\n" + uh.LINE}))

    def test_replaces_an_older_version_of_the_rule(self):
        self.assertEqual(uh.updated({"CustomCss": ".a {}\n" + uh.MARK + " .old { display: none; }"}),
                         {"CustomCss": ".a {}\n" + uh.LINE})


if __name__ == "__main__":
    unittest.main()
