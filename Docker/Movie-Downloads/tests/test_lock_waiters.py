#!/usr/bin/env python3
"""Units that wait on the shared media lock retry later instead of failing when the wait runs out (2026-12-17: original-audio failed after 30 min behind the SSD->HDD mover)."""
import pathlib
import re
import unittest

UNITS = pathlib.Path(__file__).resolve().parent.parent / "systemd"
WAITERS = ["original-audio", "original-audio-import", "language-block-import", "quality-block", "phone-fetch"]


def lines(name):
    return (UNITS / f"{name}.service").read_text().splitlines()


class LockWaiters(unittest.TestCase):
    def test_lock_timeout_is_its_own_exit_code(self):
        for name in WAITERS:
            with self.subTest(unit=name):
                exec_start = next(l for l in lines(name) if l.startswith("ExecStart="))
                self.assertRegex(exec_start, r"/usr/bin/flock -w 1800 -E 75 /run/lock/beefy-media\.lock ")

    def test_timeout_is_retried_script_failures_are_not(self):
        for name in WAITERS:
            with self.subTest(unit=name):
                text = "\n".join(lines(name))
                self.assertRegex(text, r"(?m)^Restart=on-failure$")
                self.assertRegex(text, r"(?m)^RestartSec=\d+$")
                self.assertRegex(text, r"(?m)^RestartPreventExitStatus=1 2$")
                self.assertRegex(text, r"(?m)^StartLimitIntervalSec=0$")

    def test_retry_wait_is_shorter_than_the_lock_wait(self):
        for name in WAITERS:
            sec = int(re.search(r"(?m)^RestartSec=(\d+)$", "\n".join(lines(name))).group(1))
            self.assertLessEqual(sec, 600)


if __name__ == "__main__":
    unittest.main()
