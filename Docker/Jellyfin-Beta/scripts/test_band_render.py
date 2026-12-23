import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import band_render as br


class StateSurvivesAnError(unittest.TestCase):
    def test_state_of_finished_images_is_kept_when_a_later_image_fails(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            trending, store = d / "trending", d / "band"
            for n in ("a", "b"):
                p = trending / "library" / n
                p.mkdir(parents=True)
                (p / "poster.jpg").write_bytes(b"orig-" + n.encode())
            calls = []

            def render(src, h):
                calls.append(src)
                if len(calls) == 2:
                    raise RuntimeError("boom")
                return b"banded-" + src

            with mock.patch.object(br, "TRENDING", trending), mock.patch.object(br, "STORE", store), \
                    mock.patch.object(br.bc, "render", render), mock.patch.object(os, "chown"):
                with self.assertRaises(RuntimeError):
                    br.images("complement", False)
            state = json.loads((store / "state.json").read_text())
            self.assertEqual(list(state), ["library/a/poster.jpg"])
            self.assertEqual(state["library/a/poster.jpg"], br.sha(b"banded-orig-a"))
            self.assertFalse(list(store.glob(".state*")))


if __name__ == "__main__":
    unittest.main()
