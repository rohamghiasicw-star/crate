"""Offline tests for CORR_YT_HEAD (2026-12-12): a YouTube correction row with a section downloads a
head that holds the section, and the section is cut from that head. No network, no Shazam.
run: cd <engine dir> && /usr/bin/python3 test_corr_yt_head.py [-v]"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import crate_engine as E  # noqa: E402

YT = "https://www.youtube.com/watch?v=PVLFIoef1Hk"
SC = "https://soundcloud.com/user-895020204/roses-x-be-kind"


class HeadSeconds(unittest.TestCase):
    def test_youtube_correction_with_section(self):
        self.assertEqual(E._corr_yt_head_s({"url": YT, "correction": True, "corr_at": 24.0}), 51)

    def test_soundcloud_keeps_todays_path(self):
        self.assertIsNone(E._corr_yt_head_s({"url": SC, "correction": True, "corr_at": 64.0}))

    def test_not_a_correction(self):
        self.assertIsNone(E._corr_yt_head_s({"url": YT, "corr_at": 24.0}))

    def test_no_section(self):
        self.assertIsNone(E._corr_yt_head_s({"url": YT, "correction": True}))

    def test_far_section_keeps_todays_path(self):
        self.assertIsNone(E._corr_yt_head_s({"url": YT, "correction": True, "corr_at": 144.0}))

    def test_flag_off(self):
        old = E.CORR_YT_HEAD
        E.CORR_YT_HEAD = False
        try:
            self.assertIsNone(E._corr_yt_head_s({"url": YT, "correction": True, "corr_at": 24.0}))
        finally:
            E.CORR_YT_HEAD = old


class CommentRows(unittest.TestCase):
    def test_link_rows_carry_the_long_head(self):
        rows = E.comment_candidates([{"url": YT, "correction": True, "at": 24.0},
                                 {"url": SC, "correction": True, "at": 64.0}])
        by = {r["url"]: r for r in rows}
        self.assertEqual(by[YT].get("dl_seconds"), 51)
        self.assertEqual(by[YT].get("corr_at"), 24.0)
        self.assertNotIn("dl_seconds", by[SC])
        self.assertEqual(by[SC].get("corr_at"), 64.0)


if __name__ == "__main__":
    unittest.main()
