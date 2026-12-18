import importlib.util
import pathlib
import unittest

spec = importlib.util.spec_from_file_location("wait_ready", pathlib.Path(__file__).with_name("wait-ready.py"))
wait_ready = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wait_ready)

P = lambda name, status: {"Name": name, "Status": status}


class Missing(unittest.TestCase):
    def test_empty_plugin_list_is_not_ready(self):
        self.assertEqual(wait_ready.missing([], ["Moonbase"]), ["Moonbase"])

    def test_loading_or_malfunctioned_plugin_is_not_ready(self):
        self.assertEqual(wait_ready.missing([P("A", "Active"), P("B", "Malfunctioned")], ["A", "B"]), ["B"])

    def test_active_and_superseded_count_as_loaded(self):
        self.assertEqual(wait_ready.missing([P("A", "Active"), P("B", "Superseded"), P("B", "Restart")], ["A", "B"]), [])

    def test_unreadable_list_is_not_ready(self):
        self.assertEqual(wait_ready.missing(None, ["A"]), ["A"])


class Wait(unittest.TestCase):
    def test_returns_as_soon_as_everything_is_loaded(self):
        answers = [None, [], [P("A", "Active")]]
        sleeps = []
        ok, msg = wait_ready.wait(["A"], lambda: answers.pop(0), 180, sleeps.append, lambda: 0)
        self.assertTrue(ok)
        self.assertEqual(len(sleeps), 2)

    def test_gives_up_at_the_deadline_and_names_what_is_missing(self):
        t = [0]
        def sleep(s): t[0] += s
        ok, msg = wait_ready.wait(["A", "B"], lambda: [P("A", "Active")], 30, sleep, lambda: t[0])
        self.assertFalse(ok)
        self.assertIn("B", msg)
        self.assertNotIn("A,", msg)


if __name__ == "__main__":
    unittest.main()
