"""Offline tests for CRATE_CORR_TAG (corrtag-1224): a search row that is one of the hunt's positioned
corrections is read at that position, whichever wave downloads it. No network, no Shazam.
run: cd <engine dir> && /usr/bin/python3 test_corr_tag.py [-v]"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np  # noqa: E402
import crate_engine as E  # noqa: E402

SC = "https://soundcloud.com/hairitage/chunk-up-the-deuce-hairitage-remix"
YT = "https://www.youtube.com/watch?v=PVLFIoef1Hk"
OTHER = "https://soundcloud.com/a/b"
LOW = {"core": 0.247, "fp": 0.523, "speed": 1.0, "arr": 0.18, "score": 0.3, "same": False}
HIGH = {"core": 1.0, "fp": 0.859, "speed": 1.0, "arr": 0.6, "score": 0.9, "same": True}


NOISE = np.random.RandomState(1).randn(22 * 22050).astype("float32") * 0.1


def ver_write(x, path):
    E._verify._write_wav(x, path)


def links(at=37.5, u=SC):
    return E.comment_candidates([{"url": u, "likes": 0, "from_creator": False, "correction": True, "at": at,
                                  "right_title": "x"}, {"url": OTHER, "likes": 3, "from_creator": False}])


def row(u):
    return {"title": "Chunk Up The Deuce (Hairitage Remix)", "url": u, "uploader": "h", "duration": 165,
            "source": "soundcloud", "plays": 1, "likes": 0, "query": "q"}


class Tag(unittest.TestCase):
    def setUp(self):
        self.was, E.CORR_TAG = E.CORR_TAG, True
        E._CORR_POS.clear()

    def tearDown(self):
        E.CORR_TAG = self.was
        E._CORR_POS.clear()

    def test_only_the_same_upload_is_tagged(self):
        E._corr_pos_set("/t/clip.wav", links())
        a, b = row(SC), row(OTHER)
        self.assertTrue(E._corr_pos_tag("/t/clip.wav", a))
        self.assertFalse(E._corr_pos_tag("/t/clip.wav", b))
        self.assertEqual((a["correction"], a["corr_at"]), (True, 37.5))
        self.assertNotIn("correction", b)

    def test_another_clip_is_untouched(self):
        E._corr_pos_set("/t/clip.wav", links())
        a = row(SC)
        self.assertFalse(E._corr_pos_tag("/t/other.wav", a))
        self.assertEqual(a, row(SC))

    def test_no_position_no_entry(self):
        self.assertEqual(E._corr_pos_set("/t/clip.wav", links(at=None)), {})
        self.assertEqual(len(E._CORR_POS), 0)

    def test_youtube_row_gets_the_long_head(self):
        E._corr_pos_set("/t/clip.wav", links(at=24.0, u=YT))
        a = dict(row(YT), source="youtube")
        self.assertTrue(E._corr_pos_tag("/t/clip.wav", a))
        self.assertEqual(a.get("dl_seconds"), E._corr_yt_head_s(a))

    def test_switch_off(self):
        E.CORR_TAG = False
        self.assertEqual(E._corr_pos_set("/t/clip.wav", links()), {})
        a = row(SC)
        self.assertFalse(E._corr_pos_tag("/t/clip.wav", a))
        self.assertEqual(a, row(SC))

    def test_the_map_stays_small(self):
        for i in range(90):
            E._corr_pos_set("/t/%d.wav" % i, links())
        self.assertEqual(len(E._CORR_POS), 64)
        self.assertIn("/t/89.wav", E._CORR_POS)


class Hunt(unittest.TestCase):
    """The row found by a search, downloaded by a normal wave: head 0.247, section 1.000."""

    def run_wave(self, on, low=None):
        saved = {k: getattr(E, k) for k in ("CORR_TAG", "dl_clip", "dl_section")}
        ver = E._verify.verify
        t0 = os.path.join(tempfile.mkdtemp(), "x.wav")
        ver_write(NOISE, t0)
        FULL = ver(t0, t0, 20)
        seen = []
        try:
            E.CORR_TAG = on
            E._CORR_POS.clear()

            def dl(u, dst, seconds=20, **k):
                ver_write(NOISE, dst)
                return dst

            def sect(u, dst, at, seconds=20, timeout=20, **k):
                seen.append(at)
                ver_write(NOISE, dst)
                return dst
            E.dl_clip, E.dl_section = dl, sect
            E._verify.verify = lambda clip, cand, seconds=20, clip_ctx=None: dict(FULL, **(
                HIGH if "_at" in os.path.basename(cand) else dict(LOW, **(low or {}))))
            with tempfile.TemporaryDirectory() as t:
                clip = os.path.join(t, "clip.wav")
                ver_write(NOISE, clip)
                E._corr_pos_set(clip, links())
                rows = [row(SC), row(OTHER)]
                E._download_and_score(rows, clip, t, 0, 2, clip_ctx=E._verify.prepare_clip(clip, 20))
            return rows, seen
        finally:
            for k, v in saved.items():
                setattr(E, k, v)
            E._verify.verify = ver
            E._CORR_POS.clear()

    def test_on_reads_the_section(self):
        rows, seen = self.run_wave(True)
        self.assertEqual(seen, [37.5])
        self.assertEqual(rows[0].get("seek_at"), 37.5)
        self.assertEqual(rows[0].get("core"), 1.0)
        self.assertNotIn("seek_at", rows[1])

    def test_a_head_between_the_two_bars_is_read_at_its_position(self):
        """ZSGjvcKuv: head core 0.553 is over CORE_KEEP and under CORE_EDIT, the bar that judges it."""
        rows, seen = self.run_wave(True, {"core": 0.553})
        self.assertEqual(seen, [37.5])
        self.assertEqual(rows[0].get("core"), 1.0)

    def test_a_head_that_already_passes_is_left_alone(self):
        rows, seen = self.run_wave(True, {"core": 0.63})
        self.assertEqual(seen, [])
        self.assertEqual(rows[0].get("core"), 0.63)

    def test_off_is_todays_miss(self):
        rows, seen = self.run_wave(False)
        self.assertEqual(seen, [])
        self.assertEqual(rows[0].get("core"), 0.247)
        self.assertNotIn("correction", rows[0])


if __name__ == "__main__":
    unittest.main()
