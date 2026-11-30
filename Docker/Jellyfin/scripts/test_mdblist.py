import importlib.util
import pathlib
import unittest

_spec = importlib.util.spec_from_file_location("mdblist", pathlib.Path(__file__).with_name("mdblist.py"))
mdb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mdb)


class Account(unittest.TestCase):
    def test_reads_user(self):
        self.assertEqual(mdb.account(lambda method, path, body=None: {"api_requests_count": 12, "api_requests": 1000} if (method, path) == ("GET", "/user") else None), (12, 1000))


if __name__ == "__main__":
    unittest.main()
