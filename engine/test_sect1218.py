"""Offline tests for sect-1218 (2026-12-18), SCORED ON THE WRONG 20 s round 2:
CRATE_SECT_LATE (a failed / late section prefetch gets one more read off the wave), CRATE_SECT_SHORT
(a row shorter than the clip's place in the song is read whole; a SoundCloud snippet never is) and
CRATE_SECT_RECALL (lane rows get the section read a wave row gets). No network, no Shazam.
run: cd <engine dir> && /usr/bin/python3 test_sect1218.py [-v]"""
import os
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import Future

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np  # noqa: E402
import crate_engine as E  # noqa: E402

PLAN = {"entries": [{"title": "STRUCT (Slowed)", "tkey": "struct", "m0": 73.6, "s": 1.0, "n": 2}],
        "cut": [], "mashup": False, "slide": None}
CTX = {"fp": np.arange(172, dtype=np.uint32), "s": None}
V_HEAD = {"core": 0.78, "fp": 0.574, "spectral": 0.99, "speed": 1.0, "speed_conf": 0.5}


class _Resp(object):
    def __init__(self, text):
        self.text, self.status_code = text, 200


class Snippet(unittest.TestCase):
    def setUp(self):
        self._old = (E._cffi_get, E._sc_client_id)
        E._sc_client_id = lambda: "cid"
        E._SC_SNIP_MEMO.clear()
        self.calls = 0

    def tearDown(self):
        E._cffi_get, E._sc_client_id = self._old
        E._SC_SNIP_MEMO.clear()

    def _serve(self, j):
        import json

        def get(url, timeout=None):
            self.calls += 1
            return _Resp(json.dumps(j))
        E._cffi_get = get

    def test_snip_policy(self):
        self._serve({"policy": "SNIP", "duration": 30000, "full_duration": 171692})
        self.assertEqual(E._sc_snippet("https://soundcloud.com/a/b"),
                         {"policy": "SNIP", "dur": 30.0, "full": 171.7})

    def test_short_stream_without_policy(self):
        self._serve({"policy": "MONETIZE", "duration": 30000, "full_duration": 90000})
        self.assertTrue(E._sc_snippet("https://soundcloud.com/a/b"))

    def test_full_stream(self):
        self._serve({"policy": "MONETIZE", "duration": 54357, "full_duration": 54361})
        self.assertIsNone(E._sc_snippet("https://soundcloud.com/a/b"))

    def test_memo_and_not_soundcloud(self):
        self._serve({"policy": "ALLOW", "duration": 1000, "full_duration": 1000})
        E._sc_snippet("https://soundcloud.com/a/b")
        E._sc_snippet("https://soundcloud.com/a/b")
        self.assertEqual(self.calls, 1)
        self.assertIsNone(E._sc_snippet("https://www.youtube.com/watch?v=x"))
        self.assertEqual(self.calls, 1)

    def test_resolve_failure_reads_on(self):
        def boom(url, timeout=None):
            raise RuntimeError("down")
        E._cffi_get = boom
        self.assertIsNone(E._sc_snippet("https://soundcloud.com/a/b"))


class UrlOk(unittest.TestCase):
    def test_routes(self):
        self.assertTrue(E._late_url_ok({"url": "https://soundcloud.com/a/b"}))
        self.assertFalse(E._late_url_ok({"url": "https://www.youtube.com/watch?v=x"}))
        self.assertFalse(E._late_url_ok({"url": "https://youtu.be/x", "source": "youtube"}))
        self.assertFalse(E._late_url_ok({"url": ""}))


class _Run(E._SeekRun):
    """A seek run whose late reads are recorded, not run."""

    def __init__(self, plan=PLAN):
        E._SeekRun.__init__(self, plan)
        self.subs = []

    def _late_submit(self, c, v, e, kind, st, span, pre, clip_audio, clip_ctx, tmp, idx, bud,
                     head_ok, sync=False, fast=False):
        self.subs.append((kind, st, span, pre is not None, sync) + (("fast",) if fast else ()))
        return {"pending": Future(), "entry": e["tkey"], "slide": kind == "short"}


class ShortPath(unittest.TestCase):
    def setUp(self):
        self._old = (E.SECT_SHORT, E.SECT_LATE, E.tlog)
        E.tlog = lambda *a, **k: None
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        E.SECT_SHORT, E.SECT_LATE, E.tlog = self._old

    def test_short_row_is_read_whole(self):
        run = _Run()
        c = {"url": "https://soundcloud.com/u/udiennx-struct-tiktok-version",
             "title": "STRUCT (Tiktok Version)", "duration": 54.4}
        out = run.rescore(c, V_HEAD, "/nonexistent", "/clip.wav", CTX, self.tmp, 3)
        self.assertIn("pending", out)
        self.assertEqual(run.subs, [("short", 0.0, 54.4, False, False)])
        run.rescore(c, V_HEAD, "/nonexistent", "/clip.wav", CTX, self.tmp, 503, fast=True)
        self.assertEqual(run.subs[-1], ("short", 0.0, 54.4, False, False, "fast"))

    def test_flag_off_is_the_old_skip(self):
        E.SECT_SHORT = False
        run = _Run()
        c = {"url": "https://soundcloud.com/u/x", "title": "STRUCT tiktok", "duration": 54.4}
        out = run.rescore(c, V_HEAD, "/nonexistent", "/clip.wav", CTX, self.tmp, 3)
        self.assertEqual(out["meas"], "short")
        self.assertEqual(run.subs, [])

    def test_matched_head_mashup_and_youtube_are_not_read(self):
        run = _Run()
        ok = dict(V_HEAD, core=1.0, fp=0.80)
        for c, v in (({"url": "https://soundcloud.com/u/x", "title": "STRUCT edit", "duration": 50}, ok),
                     ({"url": "https://soundcloud.com/u/y", "title": "STRUCT x Luna", "duration": 50}, V_HEAD),
                     ({"url": "https://www.youtube.com/watch?v=z", "title": "STRUCT", "duration": 50,
                       "source": "youtube"}, V_HEAD)):
            out = run.rescore(c, v, "/nonexistent", "/clip.wav", CTX, self.tmp, 4)
            self.assertEqual(out["meas"], "short", c["url"])
        self.assertEqual(run.subs, [])


class RetryPath(unittest.TestCase):
    def setUp(self):
        self._old = (E.SECT_LATE, E.tlog, E.dl_section)
        E.tlog = lambda *a, **k: None
        E.dl_section = lambda *a, **k: None          # the wave's own fetch fails
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        E.SECT_LATE, E.tlog, E.dl_section = self._old

    def _c(self):
        return {"url": "https://soundcloud.com/purestsnow/im-never-looking-back-prod-me",
                "title": "STRUCT (prod. me)", "duration": 158.9}

    def test_failed_fetch_gets_a_late_read(self):
        run = _Run()
        out = run.rescore(self._c(), V_HEAD, "/nonexistent", "/clip.wav", CTX, self.tmp, 5)
        self.assertIn("pending", out)
        self.assertEqual(run.subs[0][0], "retry")
        self.assertFalse(run.subs[0][3])

    def test_flag_off_is_unmeasured(self):
        E.SECT_LATE = False
        run = _Run()
        out = run.rescore(self._c(), V_HEAD, "/nonexistent", "/clip.wav", CTX, self.tmp, 5)
        self.assertEqual(out["meas"], "unmeasured")
        self.assertEqual(run.subs, [])

    def test_slow_prefetch_is_handed_over(self):
        run = _Run()
        f = Future()                                    # never lands inside the wait
        sec = os.path.join(self.tmp, "sk6.wav")
        sp = run.section_plan(self._c(), run.entries[0], CTX)
        pre = dict(sp, entry=run.entries[0], sec=sec, t0=time.time(), used=False, dropped=False,
                   fut=f)
        old = (E.SEEK_WAIT_MAX,)
        E.SEEK_WAIT_MAX = 0.1
        try:
            out = run.rescore(self._c(), V_HEAD, "/nonexistent", "/clip.wav", CTX, self.tmp, 6,
                              pre=pre)
        finally:
            E.SEEK_WAIT_MAX = old[0]
        self.assertIn("pending", out)
        self.assertEqual(run.subs[0][0], "retry")
        self.assertTrue(run.subs[0][3])


class LateCap(unittest.TestCase):
    def test_cap_and_close(self):
        run = E._SeekRun(PLAN)
        e = run.entries[0]
        seen = []
        old = run._slide_read
        run._slide_read = lambda *a, **k: (seen.append(1), {"meas": "fetch"})[1]
        try:
            got = [run._late_submit({"url": "https://soundcloud.com/a/%d" % i}, V_HEAD, e, "retry",
                                    10.0, 40.0, None, "/c.wav", CTX, "/tmp", i, None, False)
                   for i in range(E.SECT_LATE_MAX + 2)]
        finally:
            run._slide_read = old
        self.assertEqual(sum(1 for g in got if g is not None), E.SECT_LATE_MAX)
        self.assertEqual(run.late_kinds, {"retry": E.SECT_LATE_MAX})
        run.close()
        run2 = E._SeekRun(PLAN)
        run2.close()
        self.assertIsNone(run2._late_submit({"url": "https://soundcloud.com/a/b"}, V_HEAD, e,
                                            "short", 0.0, 50.0, None, "/c.wav", CTX, "/tmp", 1,
                                            None, False))

    def test_weak_heads_leave_the_reserve(self):
        run = E._SeekRun(PLAN)
        e = run.entries[0]
        run._slide_read = lambda *a, **k: {"meas": "fetch"}
        weak = dict(V_HEAD, core=0.08, fp=0.54)
        got = [run._late_submit({"url": "https://soundcloud.com/w/%d" % i}, weak, e, "retry", 0.0,
                                30.0, None, "/c.wav", CTX, "/tmp", i, None, False)
               for i in range(E.SECT_LATE_MAX)]
        self.assertEqual(sum(1 for g in got if g is not None),
                         E.SECT_LATE_MAX - E.SECT_LATE_RESERVE)
        strong = [run._late_submit({"url": "https://soundcloud.com/s/%d" % i},
                                   dict(V_HEAD, core=1.0, fp=0.537), e, "retry", 0.0, 30.0, None,
                                   "/c.wav", CTX, "/tmp", 10 + i, None, False)
                  for i in range(E.SECT_LATE_MAX)]
        self.assertEqual(sum(1 for g in strong if g is not None), E.SECT_LATE_RESERVE)
        run.close()

    def test_fast_path_has_its_own_cap(self):
        run = E._SeekRun(PLAN)
        e = run.entries[0]
        run._slide_read = lambda *a, **k: {"meas": "fetch"}
        fast = [run._late_submit({"url": "https://soundcloud.com/f/%d" % i}, V_HEAD, e, "short",
                                 0.0, 50.0, None, "/c.wav", CTX, "/tmp", 500 + i, None, False,
                                 fast=True) for i in range(E.SECT_LATE_FAST_MAX + 2)]
        self.assertEqual(sum(1 for g in fast if g is not None), E.SECT_LATE_FAST_MAX)
        hunt = run._late_submit({"url": "https://soundcloud.com/h/1"}, V_HEAD, e, "short", 0.0,
                                50.0, None, "/c.wav", CTX, "/tmp", 1, None, False)
        self.assertIsNotNone(hunt)                  # the hunt's cap is untouched
        self.assertEqual(run.late_kinds, {"fast_short": E.SECT_LATE_FAST_MAX, "short": 1})
        run.close()

    def test_sync_runs_inline(self):
        run = E._SeekRun(PLAN)
        e = run.entries[0]
        run._slide_read = lambda *a, **k: {"meas": "section", "adopt": False, "inline": True}
        out = run._late_submit({"url": "https://soundcloud.com/a/b"}, V_HEAD, e, "short", 0.0,
                               50.0, None, "/c.wav", CTX, "/tmp", 1, None, False, sync=True)
        self.assertTrue(out.get("inline"))


class SnippetNeverRead(unittest.TestCase):
    def setUp(self):
        self._old = (E._sc_snippet, E._slide_fetch, E.tlog)
        E.tlog = lambda *a, **k: None
        self.fetched = []
        E._slide_fetch = lambda *a, **k: self.fetched.append(a) or None

    def tearDown(self):
        E._sc_snippet, E._slide_fetch, E.tlog = self._old

    def test_snippet(self):
        E._sc_snippet = lambda url, timeout=8: {"policy": "SNIP", "dur": 30.0, "full": 171.7}
        run = E._SeekRun(PLAN)
        out = {"entry": "struct", "meas": "unmeasured", "adopt": False, "mix": False,
               "head_ok": False, "alt": None, "slide": True, "late": "short"}
        got = run._slide_read({"url": "https://soundcloud.com/a/b", "duration": 30.0}, V_HEAD,
                              "/c.wav", CTX, tempfile.mkdtemp(), 1, None, False, out,
                              {"kind": "short", "st": 0.0, "span": 30.0, "s": 1.0, "pre": None})
        self.assertEqual(got["meas"], "snippet")
        self.assertFalse(got["adopt"])
        self.assertEqual(self.fetched, [])
        self.assertEqual(run.late_snip, 1)

    def test_full_stream_is_fetched(self):
        E._sc_snippet = lambda url, timeout=8: None
        run = E._SeekRun(PLAN)
        out = {"entry": "struct", "meas": "unmeasured", "adopt": False, "mix": False,
               "head_ok": False, "alt": None, "slide": True, "late": "short"}
        got = run._slide_read({"url": "https://soundcloud.com/a/b", "duration": 54.4}, V_HEAD,
                              "/c.wav", CTX, tempfile.mkdtemp(), 1, None, False, out,
                              {"kind": "short", "st": 0.0, "span": 54.4, "s": 1.0, "pre": None})
        self.assertEqual(len(self.fetched), 1)
        self.assertEqual(self.fetched[0][2:4], (0.0, 54.4))
        self.assertEqual(got["meas"], "unmeasured")


class Join(unittest.TestCase):
    def test_unfinished_late_read_stays_unmeasured(self):
        old = E.SLIDE_JOIN_WAIT
        E.SLIDE_JOIN_WAIT = 0.05
        try:
            run = E._SeekRun(PLAN)
            f = Future()
            f._sect_meta = {"entry": "struct", "head_ok": True, "slide": False}
            head = {"v": V_HEAD, "path": "/h.wav"}
            c = {"_slide_fut": f, "_slide_head": head}
            run.slide_join([c])
            self.assertEqual(c["_seek"]["meas"], "unmeasured")
            self.assertTrue(c["_seek"]["head_ok"])
            self.assertEqual(run.slide_late, 1)
        finally:
            E.SLIDE_JOIN_WAIT = old

    def test_unfinished_slide_read_unchanged(self):
        old = E.SLIDE_JOIN_WAIT
        E.SLIDE_JOIN_WAIT = 0.05
        try:
            run = E._SeekRun(PLAN)
            c = {"_slide_fut": Future(), "_slide_head": {"v": V_HEAD, "path": "/h.wav"}}
            run.slide_join([c])
            self.assertNotIn("_seek", c)
        finally:
            E.SLIDE_JOIN_WAIT = old

    def test_finished_retry_is_not_a_slide(self):
        run = E._SeekRun(PLAN)
        f = Future()
        f._sect_meta = {"entry": "struct", "head_ok": False, "slide": False}
        f.set_result({"entry": "struct", "meas": "section", "head_ok": False, "adopt": True,
                      "slide": False, "fp": 0.845, "v": {}, "path": "/w.wav", "row": {}})
        c = {"_slide_fut": f, "_slide_head": {"v": V_HEAD, "path": "/h.wav"}}
        self.assertEqual(run.slide_join([c]), 1)
        self.assertFalse(c["_seek"]["slide"])
        self.assertEqual(c["_seek"]["sec"]["fp"], 0.845)


class Lane(unittest.TestCase):
    """CRATE_SECT_RECALL: a lane row's section read is attached the way the worker attaches it."""

    def setUp(self):
        self._old = (E.dl_clip, E._verify.verify, E._log_spec, E._load, E.eq_reread, E._seek_run,
                     E.tlog)
        E.tlog = lambda *a, **k: None
        self.tmp = tempfile.mkdtemp()

        def dl(url, dst, seconds=20, abort=None, **k):
            with open(dst, "wb") as f:
                f.write(b"x")
            return dst
        E.dl_clip = dl
        E._verify.verify = lambda clip, path, *a, **k: {
            "spectral": 0.9, "fp": 0.499, "arr": 0.35, "core": 0.70, "score": 0.7, "same": False,
            "speed": 1.0, "bass_delta": 0.0, "lag": 0, "clip_tilt": 0, "cand_tilt": 0}
        E._log_spec = lambda x: None
        E._load = lambda p, s=25: None
        E.eq_reread = lambda row, clip: False

    def tearDown(self):
        (E.dl_clip, E._verify.verify, E._log_spec, E._load, E.eq_reread, E._seek_run,
         E.tlog) = self._old

    def _lane(self, run, prefix="rc"):
        E._seek_run = lambda: run
        return E._RecallLane("/clip.wav", CTX, self.tmp, None, prefix=prefix)

    def test_adopted_section_replaces_the_head(self):
        class R(E._SeekRun):
            calls = []

            def rescore(s, c, v, head, *a, **k):
                R.calls.append((c["title"], k.get("sync"), a[3] if len(a) > 3 else None))
                return {"entry": "nuts", "meas": "section", "head_ok": False, "mix": False,
                        "adopt": True, "slide": False, "fp": 0.88, "core": 1.0,
                        "v": dict(V_HEAD, fp=0.88, core=1.0, spectral=0.9, arr=0.5, score=0.9,
                                  same=True, bass_delta=0.0, lag=0, clip_tilt=0, cand_tilt=0),
                        "path": head + ".w", "row": {"seek_at": 35.76, "core_head": 0.70}}
        run = R({"entries": [{"title": "nuts (feat. rainy bear)", "tkey": "nuts", "m0": 35.5,
                              "s": 1.0, "n": 3}], "cut": [], "mashup": False, "slide": None})
        lane = self._lane(run)
        row = lane._one({"url": "https://soundcloud.com/m/nuts-feat-rainy-bear-lil-peep",
                         "title": "nuts( feat rainy bear) - lil peep", "duration": 84.9},
                        2, {}, time.time())
        self.assertEqual(R.calls[0][1], True)
        self.assertEqual(row["fp"], 0.88)
        self.assertEqual(row["seek_at"], 35.76)
        self.assertEqual(row["_seek"]["state"], "section")
        self.assertEqual(row["_seek"]["head"]["v"]["fp"], 0.499)
        self.assertTrue(row["path"].endswith(".w"))

    def test_other_song_and_tempo_lane_untouched(self):
        class R(E._SeekRun):
            n = 0

            def rescore(s, *a, **k):
                R.n += 1
                return None
        run = R({"entries": [{"title": "nuts (feat. rainy bear)", "tkey": "nuts", "m0": 35.5,
                              "s": 1.0, "n": 3}], "cut": [], "mashup": False, "slide": None})
        row = self._lane(run)._one({"url": "https://soundcloud.com/a/b", "title": "Moonlight",
                                    "duration": 100}, 1, {}, time.time())
        self.assertNotIn("_seek", row)
        self.assertEqual(R.n, 0)
        tp = self._lane(run, prefix="tp")
        self.assertIsNone(tp.seek)
        old = E.SECT_RECALL
        E.SECT_RECALL = False
        try:
            self.assertIsNone(self._lane(run).seek)
        finally:
            E.SECT_RECALL = old


if __name__ == "__main__":
    unittest.main()
