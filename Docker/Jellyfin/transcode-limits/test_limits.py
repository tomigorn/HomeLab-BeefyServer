import unittest

import limits as L


class Search(unittest.TestCase):
    def run_search(self, steps, ok_up_to):
        s = L.Search(steps)
        tried = []
        while (n := s.next()) is not None:
            tried.append(n)
            s.record(n, n <= ok_up_to)
        return tried, s.result()

    def test_one_more_copy_per_step_until_one_is_too_slow(self):
        self.assertEqual(self.run_search([1, 2, 3, 4, 5, 6, 7, 8], 3), ([1, 2, 3, 4], (3, False)))

    def test_coarse_steps_are_narrowed_down_after_the_first_slow_step(self):
        tried, res = self.run_search([1, 2, 4, 6, 8, 12, 16, 20, 24], 13)
        self.assertEqual(tried, [1, 2, 4, 6, 8, 12, 16, 14, 13])
        self.assertEqual(res, (13, False))

    def test_every_step_fast_enough_is_capped_at_the_top(self):
        self.assertEqual(self.run_search([1, 2, 3], 99), ([1, 2, 3], (3, True)))

    def test_even_one_copy_too_slow_is_limit_zero(self):
        self.assertEqual(self.run_search([1, 2, 3], 0), ([1], (0, False)))

    def test_no_result_before_a_step_ran(self):
        self.assertIsNone(L.Search([1, 2]).result())


class Speed(unittest.TestCase):
    def test_speed_after_the_warm_up_from_the_output_time(self):
        samples = [(0.0, 0), (10.0, 5_000_000), (30.0, 40_000_000), (90.0, 130_000_000), (180.0, 265_000_000)]
        self.assertAlmostEqual(L.speed_from(samples, warmup=30), 1.5)

    def test_a_copy_without_progress_after_the_warm_up_has_no_speed(self):
        self.assertIsNone(L.speed_from([(0.0, 0), (20.0, 1_000_000)], warmup=30))
        self.assertIsNone(L.speed_from([], warmup=30))

    def test_every_copy_must_reach_1_2x(self):
        self.assertTrue(L.step_ok([1.25, 1.2, 3.0], 3))
        self.assertFalse(L.step_ok([1.25, 1.19, 3.0], 3))
        self.assertFalse(L.step_ok([1.5, None], 2), "a copy that stopped reporting")
        self.assertFalse(L.step_ok([1.5], 2), "a copy that died")

    def test_progress_lines(self):
        self.assertEqual(L.out_time_us("out_time_us=1234\n"), 1234)
        self.assertIsNone(L.out_time_us("out_time_us=N/A\n"))
        self.assertIsNone(L.out_time_us("speed=1.5x\n"))


class Busy(unittest.TestCase):
    def test_a_playing_session_makes_beefy_busy(self):
        self.assertEqual(L.busy_reason([{"NowPlayingItem": {"Type": "Movie"}}], [], []), "a Jellyfin stream")
        self.assertIsNone(L.busy_reason([{"UserName": "x"}], [], []), "a signed-in client without a playing item is no stream")

    def test_chapters_and_pgs_jobs_and_other_ffmpeg_make_it_busy(self):
        for cmd, why in [
            ("/usr/bin/python3 /home/buntu/Projects/Docker/Movie-Downloads/scripts/chapters.py --library", "chapters.py"),
            ("tesseract /tmp/x.png out", "tesseract"),
            ("mkvextract tracks a.mkv", "mkvextract"),
            ("mkvmerge -J a.mkv", "mkvmerge"),
            ("python3 scripts/pgs-ocr.py run", "pgs"),
            ("/usr/lib/jellyfin-ffmpeg/ffmpeg -i x -f null -", "ffmpeg"),
        ]:
            self.assertEqual(L.busy_reason([], [cmd], []), f"another job ({why})", cmd)
        self.assertIsNone(L.busy_reason([], ["/usr/bin/jellyfin --ffmpeg=/usr/lib/jellyfin-ffmpeg/ffmpeg", "sshd: buntu"], []), "Jellyfin itself names ffmpeg in its arguments")

    def test_a_night_unit_that_is_starting_or_running_counts(self):
        states = {"chapters.service": "activating", "pgs-subtitles.service": "inactive", "upscale.service": "active", "subtitle-translate.service": "failed"}
        self.assertEqual(L.busy_units(states), ["chapters.service", "upscale.service"], "a running oneshot job is 'activating', not 'active'")
        self.assertIn("pgs-subtitles.service", L.BUSY_UNITS)
        self.assertIn("chapters.service", L.BUSY_UNITS)

    def test_night_jobs_that_use_the_gpu_or_cpu_make_it_busy(self):
        self.assertEqual(L.busy_reason([], [], ["subtitle-translate.service"]), "subtitle-translate.service running")


class Prom(unittest.TestCase):
    def test_measured_parts_replace_their_lines_and_the_others_stay(self):
        old = L.render({"hdr": {"n": 2, "capped": False, "at": 100, "bottleneck": "GPU"}, "audio": {"n": 16, "capped": True, "at": 100, "bottleneck": "none"}},
                       {"at": 100, "result": "ok", "reason": "", "jellyfin": "12.4.0", "driver": "iHD 25.1"})
        new = L.render(L.merge(L.parse(old), {"hdr": {"n": 3, "capped": False, "at": 200, "bottleneck": "GPU"}}),
                       {"at": 200, "result": "partial", "reason": "a Jellyfin stream", "jellyfin": "12.4.0", "driver": "iHD 25.1"})
        self.assertIn('beefy_transcode_limit_streams{part="hdr"} 3\n', new)
        self.assertIn('beefy_transcode_limit_measured_timestamp_seconds{part="hdr"} 200\n', new)
        self.assertIn('beefy_transcode_limit_streams{part="audio"} 16\n', new)
        self.assertIn('beefy_transcode_limit_capped{part="audio"} 1\n', new)
        self.assertIn('beefy_transcode_limit_measured_timestamp_seconds{part="audio"} 100\n', new)
        self.assertIn('beefy_transcode_limit_bottleneck_info{part="hdr",bottleneck="GPU"} 1\n', new)
        self.assertIn('beefy_transcode_limit_run_timestamp_seconds 200\n', new)
        self.assertIn('beefy_transcode_limit_run_result{result="partial",reason="a Jellyfin stream"} 1\n', new)
        self.assertIn('beefy_transcode_limit_run_info{jellyfin="12.4.0",driver="iHD 25.1"} 1\n', new)
        self.assertNotIn('part="4k"', new, "a part never measured has no lines")
        self.assertLess(new.index('part="hdr"'), new.index('part="audio"'), "fixed part order")

    def test_label_values_are_made_safe(self):
        out = L.render({}, {"at": 1, "result": "failed", "reason": 'docker said "no"\nbye', "jellyfin": "?", "driver": ""})
        self.assertIn('reason="docker said \'no\' bye"', out)


class Template(unittest.TestCase):
    LOG = ('/usr/lib/jellyfin-ffmpeg/ffmpeg -analyzeduration 200M -f matroska -init_hw_device vaapi=va:,vendor_id=0x8086,driver=iHD -i file:"/media/tv/A B/x.mkv" '
           '-map 0:0 -codec:v:0 hevc_qsv -filter_complex "[0:5]scale[sub];[0:0]tonemap_vaapi=format=nv12[main];[main][sub]overlay_qsv" -codec:a:0 libfdk_aac '
           '-copyts -max_muxing_queue_size 2048 -f hls -max_delay 5000000 -hls_time 3 -hls_segment_filename "/config/cache/transcodes/a%d.mp4" -y "/config/cache/transcodes/a.m3u8"')

    def test_the_real_command_writes_to_null_from_any_input(self):
        t = L.template(self.LOG, "/media/tv/A B/x.mkv")
        self.assertEqual(t[0], "-analyzeduration")
        self.assertIn("file:{input}", t)
        self.assertEqual(t[-3:], ["-f", "null", "-"])
        self.assertNotIn("-hls_time", t)
        self.assertIn("[0:5]scale[sub];[0:0]tonemap_vaapi=format=nv12[main];[main][sub]overlay_qsv", t, "filters stay as Jellyfin built them")
        args = L.args(t, "/media/tv/A B/x.mkv", 180)
        self.assertEqual(args[:4], ["-nostats", "-progress", "pipe:1", "-analyzeduration"])
        i = args.index("file:/media/tv/A B/x.mkv")
        self.assertEqual(args[i - 3:i], ["-stream_loop", "-1", "-i"], "a short file loops: a copy never ends before the step")
        self.assertEqual(args[-5:], ["-t", "180", "-f", "null", "-"])

    def test_a_log_line_of_another_file_is_refused(self):
        with self.assertRaises(ValueError):
            L.template(self.LOG, "/media/other.mkv")


if __name__ == "__main__":
    unittest.main()


class Show(unittest.TestCase):
    def show(self, state, active, prom=None):
        import contextlib, importlib.util, io, pathlib, tempfile
        d = pathlib.Path(tempfile.mkdtemp())
        if prom:
            (d / "limits.prom").write_text(prom)
        spec = importlib.util.spec_from_file_location("tl", pathlib.Path(__file__).with_name("transcode-limits.py"))
        tl = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tl)
        tl.STATE = d
        tl.run_active = lambda: active
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            tl.show()
        return out.getvalue()

    def test_no_file_and_no_run_says_no_run_yet(self):
        self.assertEqual(self.show(None, False).strip(), "no run yet")

    def test_no_file_while_running_says_running(self):
        self.assertEqual(self.show(None, True).strip(), "running")

    def test_running_lists_the_parts_measured_so_far(self):
        prom = 'beefy_transcode_limit_streams{part="4k"} 5\nbeefy_transcode_limit_capped{part="4k"} 0\nbeefy_transcode_limit_measured_timestamp_seconds{part="4k"} 1796344647\n'
        self.assertEqual(self.show(None, True, prom).strip().splitlines(), ["running", "4k: limit 5"])
