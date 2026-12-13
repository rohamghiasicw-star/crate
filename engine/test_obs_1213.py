#!/usr/bin/env python3
"""Offline tests for the 2026-12-13 measurement rows (no network, no Shazam): a phone answer that
lands after ANSWER_TIMEOUT is logged (phone_late_answer) instead of dropped. Per-route Shazam counts
are b050799's (test_shazam_routes.py). Run: python3 test_obs_1213.py"""
import asyncio, os, sys, threading, time, types, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import phone_probes as P


class FakeE(object):
    def __init__(self):
        self.rows = []

    def tlog(self, stage, secs, **kw):
        self.rows.append(dict(kw, stage=stage, secs=secs))


class Base(unittest.TestCase):
    def setUp(self):
        self.E = FakeE()
        self._mod = sys.modules.get("crate_engine")
        sys.modules["crate_engine"] = self.E

    def tearDown(self):
        if self._mod is None:
            sys.modules.pop("crate_engine", None)
        else:
            sys.modules["crate_engine"] = self._mod


class LateAnswer(Base):
    def test_a_late_phone_answer_is_logged_with_how_late(self):
        saved = (P.ANSWER_TIMEOUT, P._pcm16k)

        async def pcm(path):
            return b"\x00\x00" * 16000

        P.ANSWER_TIMEOUT, P._pcm16k = 0.3, pcm
        sess = P.PhoneSession("kit-test")

        def phone():
            job = sess.next_job(2.0)                 # the phone picks it up at once
            time.sleep(0.6)                          # and answers after the 0.3 s line
            self.assertFalse(sess.post_result(job.id, {"matched": True, "title": "x"}))
        th = threading.Thread(target=phone)
        th.start()

        async def server(path):
            raise AssertionError("a late phone is a stall, never a server call")
        try:
            loop = asyncio.new_event_loop()
            with self.assertRaises(asyncio.TimeoutError):
                loop.run_until_complete(sess.shazam("/nonexistent.wav", server))
            th.join(3)
            loop.close()
        finally:
            P.ANSWER_TIMEOUT, P._pcm16k = saved
        late = [r for r in self.E.rows if r["stage"] == "phone_late_answer"]
        self.assertEqual(len(late), 1)
        self.assertGreater(late[0]["secs"], 0.5)
        self.assertIs(late[0]["matched"], True)
        self.assertEqual(sess.n["late"], 1)

    def test_unknown_job_is_still_ignored_quietly(self):
        sess = P.PhoneSession("kit-test2")
        self.assertFalse(sess.post_result("nope", {"matched": False}))
        self.assertEqual([r for r in self.E.rows if r["stage"] == "phone_late_answer"], [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
