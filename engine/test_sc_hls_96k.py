"""Offline tests for CRATE_SC_HLS_96K (wave 3, 2026-12-13): the SoundCloud head helper reads
aac_160k, else aac_96k, never an encrypted or progressive transcoding. Measured on 6 aac_96k-only
uploads (Mac, 2026-12-13): the wav is sample-for-sample identical to the yt-dlp fallback's.
run: /usr/bin/python3 test_sc_hls_96k.py"""
import unittest

import crate_engine as E


def t(preset, proto="hls", url="u"):
    return {"preset": preset, "format": {"protocol": proto}, "url": (url + preset + proto) if url else ""}


class Pick(unittest.TestCase):
    def setUp(self):
        self._f = E.SC_HLS_96K

    def tearDown(self):
        E.SC_HLS_96K = self._f

    def test_160k_first(self):
        got = E._sc_head_pick([t("aac_96k"), t("aac_160k"), t("abr_sq")])
        self.assertEqual(got["preset"], "aac_160k")

    def test_96k_when_160k_absent(self):
        self.assertEqual(E._sc_head_pick([t("abr_sq"), t("aac_96k")])["preset"], "aac_96k")

    def test_flag_off_is_160k_only(self):
        E.SC_HLS_96K = False
        self.assertIsNone(E._sc_head_pick([t("aac_96k"), t("abr_sq")]))

    def test_never_encrypted_or_progressive(self):
        self.assertIsNone(E._sc_head_pick([t("aac_160k", "ctr-encrypted-hls"),
                                           t("aac_96k", "cbc-encrypted-hls"), t("mp3_0_1", "progressive")]))
        self.assertIsNone(E._sc_head_pick([t("aac_96k", url="")]))


if __name__ == "__main__":
    unittest.main()
