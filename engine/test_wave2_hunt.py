"""Offline tests for wave 2 fix 4 (2026-12-13): CRATE_HUNT_EXTEND moves the hunt budget's T and C
later when half of wave 1's downloads failed, never past the scan deadline. No network.
run: cd <engine dir> && /usr/bin/python3 test_wave2_hunt.py [-v]"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import crate_engine as E  # noqa: E402


class Clock(object):
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def hb(deadline=None):
    c = Clock()
    return E._HuntBudget(25.0, 35.0, t0=c.t, clock=c, deadline=deadline), c


class Extend(unittest.TestCase):
    def setUp(self):
        self.old = E.HUNT_EXTEND

    def tearDown(self):
        E.HUNT_EXTEND = self.old

    def fill(self, b, ok, bad):
        for _ in range(ok):
            b.count_dl("dl_wave1", True)
        for _ in range(bad):
            b.count_dl("dl_wave1", False)

    def test_half_failed_extends(self):
        b, c = hb()
        self.fill(b, 5, 9)
        self.assertEqual(b.wave_done("dl_wave1"), E.HUNT_EXTEND_S)
        self.assertEqual((b.T, b.C), (25.0 + E.HUNT_EXTEND_S, 35.0 + E.HUNT_EXTEND_S))
        c.t += 30.0                       # past the old T: dl_main still starts
        self.assertTrue(b.may_start("dl_main"))
        self.assertEqual(b.skipped, [])

    def test_without_extend_dl_main_is_skipped(self):
        b, c = hb()
        self.fill(b, 12, 2)
        self.assertIsNone(b.wave_done("dl_wave1"))
        c.t += 30.0
        self.assertFalse(b.may_start("dl_main"))
        self.assertEqual(b.skipped, ["dl_main"])

    def test_exactly_half_extends(self):
        b, _ = hb()
        self.fill(b, 4, 4)
        self.assertIsNotNone(b.wave_done("dl_wave1"))

    def test_too_few_downloads(self):
        b, _ = hb()
        self.fill(b, 0, 3)
        self.assertIsNone(b.wave_done("dl_wave1"))

    def test_evidence_means_no_extend(self):
        b, _ = hb()
        self.fill(b, 2, 9)
        b.note(0.9, 0.8)
        self.assertIsNone(b.wave_done("dl_wave1"))

    def test_once_only(self):
        b, _ = hb()
        self.fill(b, 2, 9)
        b.wave_done("dl_wave1")
        self.assertIsNone(b.wave_done("dl_wave1"))
        self.assertEqual(b.C, 35.0 + E.HUNT_EXTEND_S)

    def test_deadline_clamps(self):
        b, _ = hb(deadline=1000.0 + 41.0)   # 6 s of room past C
        self.fill(b, 2, 9)
        self.assertEqual(b.wave_done("dl_wave1"), 6.0)
        self.assertEqual(b.C, 41.0)

    def test_no_room_no_extend(self):
        b, _ = hb(deadline=1000.0 + 30.0)
        self.fill(b, 2, 9)
        self.assertIsNone(b.wave_done("dl_wave1"))
        self.assertEqual(b.C, 35.0)

    def test_flag_off(self):
        E.HUNT_EXTEND = False
        b, _ = hb()
        self.fill(b, 2, 9)
        self.assertIsNone(b.wave_done("dl_wave1"))

    def test_other_wave_counts_do_not_extend(self):
        b, _ = hb()
        for _ in range(9):
            b.count_dl("dl_main", False)
        self.assertIsNone(b.wave_done("dl_wave1"))

    def test_arm_carries_deadline(self):
        old = E.HUNT_BUDGET
        E.HUNT_BUDGET = 25.0
        try:
            E.hunt_budget_arm(5.0, deadline=77.0)
            self.assertEqual(E._HB_TLS.deadline, 77.0)
        finally:
            E.HUNT_BUDGET = old
            E._HB_TLS.t0 = E._HB_TLS.armed_at = E._HB_TLS.deadline = None

    def test_summary_reports(self):
        b, _ = hb()
        self.fill(b, 2, 9)
        b.wave_done("dl_wave1")
        s = b.summary()
        self.assertEqual(s["extended"], E.HUNT_EXTEND_S)
        self.assertEqual(s["dl"], {"dl_wave1": [11, 9]})


if __name__ == "__main__":
    unittest.main()
