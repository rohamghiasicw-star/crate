"""Offline tests for wave 2 (2026-12-13) server.py pieces. Imports server.py as a module (no HTTP
server, no scan, no Shazam, no network). run: cd <engine dir> && /usr/bin/python3 test_wave2_server.py"""
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="wave2srv.")
TLOG = os.path.join(TMP, "tlog.jsonl")
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "CRATE_PERSIST_CACHE": "0", "PORT": "8989", "ADDIFY_X_ALERT": "0",
                   "CRATE_TIMING": TLOG})
sys.path.insert(0, HERE)
import server as S          # noqa: E402
import verify as V          # noqa: E402

E = S.E
SC = "https://soundcloud.com/arala1320/udiennx-akai-super-slowed"


def rows(stage):
    out = []
    try:
        for ln in open(TLOG):
            d = json.loads(ln)
            if d.get("stage") == stage:
                out.append(d)
    except OSError:
        pass
    return out


class CorrRescue(unittest.TestCase):
    def setUp(self):
        self.old = (E.dl_clip, E.dl_section, V.verify, S.CORR_RESCUE)
        self.src = {"audio": os.path.join(TMP, "clip.wav"), "tmp": TMP}
        open(self.src["audio"], "wb").write(b"x")
        self.score = {"core": 1.0, "fp": 0.9}
        self.dl = []

        def dl(u, dst, seconds=20, timeout=15, **k):
            self.dl.append(("head", u))
            open(dst, "wb").write(b"x")
            return dst

        def sec(u, dst, start, seconds=20, timeout=15, **k):
            self.dl.append(("sec", start))
            open(dst, "wb").write(b"x")
            return dst
        E.dl_clip, E.dl_section = dl, sec
        V.verify = lambda a, b, n=20, **k: dict(self.score)

    def tearDown(self):
        E.dl_clip, E.dl_section, V.verify, S.CORR_RESCUE = self.old

    def corr(self, **k):
        c = {"right_url": SC, "song": "AKAI", "artist": "udiennx"}
        c.update(k)
        return c

    def test_verified_correction_names_the_scan(self):
        r = S._corr_rescue(self.corr(), self.src, "k")
        self.assertEqual(r["song"], "AKAI")
        self.assertEqual(self.dl, [("head", SC)])
        self.assertTrue(rows("corr_rescue")[-1]["ok"])

    def test_low_core_stays_busy(self):
        self.score = {"core": 0.5, "fp": 0.9}
        self.assertIsNone(S._corr_rescue(self.corr(), self.src, "k"))
        self.assertEqual(rows("corr_rescue")[-1]["why"], "did not verify")

    def test_low_fp_stays_busy(self):
        self.score = {"core": 1.0, "fp": 0.60}
        self.assertIsNone(S._corr_rescue(self.corr(), self.src, "k"))

    def test_section_correction_reads_its_section(self):
        r = S._corr_rescue(self.corr(at=64.0), self.src, "k")
        self.assertEqual(r["at"], 64.0)
        self.assertEqual(self.dl, [("sec", 64.0)])

    def test_section_correction_slides_when_the_first_read_misses(self):
        seq = iter([{"core": 0.3, "fp": 0.5}, {"core": 1.0, "fp": 0.85}])
        V.verify = lambda a, b, n=20, **k: next(seq)
        r = S._corr_rescue(self.corr(at=64.0), self.src, "k")
        self.assertEqual(r["at"], 61.0)

    def test_youtube_row_is_left_alone(self):
        self.assertIsNone(S._corr_rescue(self.corr(right_url="https://www.youtube.com/watch?v=x"),
                                         self.src, "k"))
        self.assertEqual(self.dl, [])

    def test_no_song_no_rescue(self):
        self.assertIsNone(S._corr_rescue(self.corr(song=None), self.src, "k"))

    def test_flag_off(self):
        S.CORR_RESCUE = False
        self.assertIsNone(S._corr_rescue(self.corr(), self.src, "k"))
        self.assertEqual(self.dl, [])

    def test_failed_download_stays_busy(self):
        E.dl_clip = lambda *a, **k: None
        self.assertIsNone(S._corr_rescue(self.corr(), self.src, "k"))
        self.assertEqual(rows("corr_rescue")[-1]["why"], "no download")


class LyricNoWait(unittest.TestCase):
    def setUp(self):
        self.old = S.LYRIC_NOWAIT

    def tearDown(self):
        S.LYRIC_NOWAIT = self.old

    def test_default_on(self):
        self.assertTrue(self.old)

    def test_unfinished_lane_is_not_waited_on(self):
        from concurrent.futures import Future
        S.LYRIC_NOWAIT = True
        t = time.time()
        self.assertEqual(S._lyric_join(Future()), {"none": "not ready"})
        self.assertLess(time.time() - t, 0.2)

    def test_finished_lane_is_read(self):
        from concurrent.futures import Future
        S.LYRIC_NOWAIT = True
        f = Future()
        f.set_result({"song": "Nonstop"})
        self.assertEqual(S._lyric_join(f), {"song": "Nonstop"})

    def test_flag_off_waits_as_before(self):
        from concurrent.futures import Future
        S.LYRIC_NOWAIT = False
        old = S.LYRIC_JOIN
        S.LYRIC_JOIN = 0.3
        try:
            t = time.time()
            self.assertEqual(S._lyric_join(Future()), {"none": "TimeoutError"})
            self.assertGreaterEqual(time.time() - t, 0.25)
        finally:
            S.LYRIC_JOIN = old


if __name__ == "__main__":
    unittest.main()
