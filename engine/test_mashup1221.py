"""Offline tests for mashup-1221 (2026-12-21), TWO-SONG CLIPS:
CRATE_PAIR_READ (a row whose first 20 s did not match is read whole and aligned piece by piece) and
CRATE_PAIR_PICKS (wave 1 downloads rows that name the songs Shazam heard). No network, no Shazam.
run: cd <engine dir> && /usr/bin/python3 test_mashup1221.py [-v]
     (also with CRATE_PAIR_READ=1 CRATE_PAIR_PICKS=1 in the environment: every test sets its own)"""
import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np  # noqa: E402
import crate_engine as E  # noqa: E402

SR = E._verify.SR
FP = {"title": "Red cum", "artist": "ZWE1HVNDXR", "mashup": {"pair": ["Red cum", "Blow"]},
      "songs": [{"title": "Red cum"}, {"title": "Blow"}], "sections": []}


def tune(seed, secs, sr=SR):
    """A made-up melody: a new chord every 0.4 s, so any 10 s of it is unlike any other 10 s."""
    rng = np.random.RandomState(seed)
    t = np.arange(int(0.4 * sr)) / float(sr)
    env = np.minimum(1.0, np.minimum(t / 0.01, (t[-1] - t) / 0.05 + 1e-3))
    out = []
    for _ in range(int(secs / 0.4)):
        fs = 110.0 * 2 ** (rng.choice(36, 4, replace=False) / 12.0)
        out.append(sum(np.sin(2 * np.pi * f * t) + 0.4 * np.sin(4 * np.pi * f * t) for f in fs) * env)
    x = np.concatenate(out)
    return (0.5 * x / np.abs(x).max()).astype(np.float32)


class Flags(unittest.TestCase):
    def setUp(self):
        self._old = {k: getattr(E, k) for k in ("PAIR_READ", "PAIR_PICKS_ON", "SEEK_MOFF", "tlog",
                                                "_pair_get", "_seek_plan")}
        self.log = []
        E.tlog = lambda stage, secs=0.0, **k: self.log.append((stage, k))
        E.PAIR_READ = E.PAIR_PICKS_ON = E.SEEK_MOFF = True
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        for k, v in self._old.items():
            setattr(E, k, v)
        shutil.rmtree(self.tmp, ignore_errors=True)


class Plan(Flags):
    def test_off_is_the_old_plan(self):
        plan = {"entries": [], "cut": [], "mashup": True, "slide": None}
        E._seek_plan = lambda fp, *a, **k: dict(plan)
        E.PAIR_READ = E.PAIR_PICKS_ON = False
        self.assertEqual(E.seek_plan(FP, []), plan)
        run = E._SeekRun(dict(plan, pair=["Red cum", "Blow"]))
        self.assertIsNone(run.pair)
        self.assertIsNone(run.pair_head_s({"url": "https://youtu.be/x", "source": "youtube"}))
        self.assertIsNone(run.pair_offer({"url": "https://soundcloud.com/a/b"}, {"core": 0, "fp": 0},
                                         "/x", "/clip", {"fp": np.arange(9)}, self.tmp, 1, None))
        self.assertEqual(E.pair_picks([{"title": "Red cum"}], run), [])

    def test_one_song_clip_gets_no_pair(self):
        E._seek_plan = lambda fp, *a, **k: {"entries": [], "cut": [], "mashup": False, "slide": None}
        p = E.seek_plan({"title": "Red cum", "songs": [{"title": "Red cum"}]}, [])
        self.assertFalse((p or {}).get("pair"))
        self.assertIsNone(E._SeekRun(p).pair)

    def test_two_song_clip_gets_both(self):
        E._seek_plan = lambda fp, *a, **k: None
        run = E._SeekRun(E.seek_plan(FP, []))
        self.assertEqual(sorted(sorted(w) for w in run.pair), [["blow"], ["cum", "red"]])


class Names(Flags):
    def setUp(self):
        Flags.setUp(self)
        self.run_ = E._SeekRun({"pair": ["Red cum", "Blow", "Chunk Up The Duece"]})

    def hits(self, t):
        return self.run_._pair_hits(t)

    def test_names(self):
        self.assertEqual(self.hits("RedCum Tiktok Loop"), [0])
        self.assertEqual(self.hits("red cum x blow (slowed)"), [0, 1])
        self.assertEqual(self.hits("Chunk Up The Deuce - Hairitage"), [2])
        self.assertEqual(self.hits("Naza - Tout Donner (slowed)"), [])

    def test_picks_round_robin_and_caps(self):
        rows = [{"title": t, "url": "https://soundcloud.com/u/%d" % i, "query": q, "source": "soundcloud",
                 "duration": 60} for i, (t, q) in enumerate([
                     ("Naza - Tout Donner", "a"), ("blow", "a"), ("blow kesha remix long name here", "a"),
                     ("red cum", "b"), ("red cum sped up", "b"), ("red cum x blow", "b"),
                     ("red cum (1 hour)", "b")])]
        rows[6]["duration"] = 3600
        picks = lambda wave=(): [c["title"] for c in E.pair_picks(rows, self.run_, wave)]
        old, E.PAIR_PICKS = E.PAIR_PICKS, 4
        try:
            self.assertEqual(picks(), ["red cum x blow", "red cum", "blow", "red cum sped up"])
            # wave 1 names two already: two single rows are missing, and none it holds is picked twice
            self.assertEqual(picks([rows[1], rows[3], rows[0]]),
                             ["red cum x blow", "red cum sped up", "blow kesha remix long name here"])
            # wave 1 is full of named rows: only the row naming two songs
            self.assertEqual(picks([rows[1]] * 4), ["red cum x blow"])
        finally:
            E.PAIR_PICKS = old
        rows[3]["_done"] = True
        self.assertNotIn("red cum", picks())

    def test_trim_keeps_done_and_named_rows(self):
        run = E._SeekRun({"pair": ["Red cum", "Blow"]})
        row = lambda t: {"url": "u/" + t, "title": t}
        head = [dict(row("aragon"), _done=True), row("aragon 2"), row("red cum loop"), row("aragon 3"), row("aragon 4")]
        got = [c["title"] for c in E.pair_trim(head, run, 2)]
        self.assertEqual(got, ["aragon", "aragon 2", "red cum loop"])
        # nothing unnamed left to drop: named rows go too, from the end, never a downloaded one
        self.assertEqual([c["title"] for c in E.pair_trim(head, run, 9)], ["aragon"])
        self.assertEqual([c["title"] for c in E.pair_trim(head, run, 3)], ["aragon", "red cum loop"])
        self.assertEqual(E.pair_trim(head, run, 0), head)

    def test_fetch_falls_back_and_skips_previews(self):
        old = {k: getattr(E, k) for k in ("_sc_media_url", "_sc_hls_section", "_slide_fetch")}
        calls = []

        def media(track_url=None):
            raise E._ScNoProgressive({"duration": 100000}, "x")
        try:
            E._sc_media_url = media
            E._slide_fetch = lambda u, d, st, span, t, b, i: calls.append(("slide", st, span)) or d
            E._sc_hls_section = lambda e, d, st, s, bud, t0, mono, rate: calls.append((st, s, mono, rate)) or d
            real = E._pair_get
            info = {}
            self.assertEqual(real("https://soundcloud.com/u/x", "d.wav", 240.0, 15.0, None, info), "d.wav")
            self.assertEqual((calls, info), ([(0.0, 99.5, True, SR)], {"via": "hls_par"}))

            def boom(*a, **k):
                raise RuntimeError("segment 403")
            E._sc_hls_section = boom
            self.assertEqual(real("https://soundcloud.com/u/x", "d.wav", 240.0, 15.0, None, {}), "d.wav")
            self.assertEqual(calls[-1], ("slide", 0.0, 240.0))

            def past(*a, **k):
                raise E._SectionPastEnd("30 s")
            E._sc_hls_section = past
            self.assertIsNone(real("https://soundcloud.com/u/x", "d.wav", 240.0, 15.0, None, {}))
            self.assertEqual(len(calls), 2)
        finally:
            for k, x in old.items():
                setattr(E, k, x)


class Read(Flags):
    """The read end to end on made-up audio, with the fetch served from a local file."""

    def setUp(self):
        Flags.setUp(self)
        song, other = tune(1, 80), tune(2, 60)
        self.clip = os.path.join(self.tmp, "clip.wav")
        a, b = song[int(30 * SR):int(48 * SR)], song[int(50 * SR):int(68 * SR)]     # a 2 s cut
        E._verify._write_wav(np.concatenate([a, b]), self.clip)
        self.up = {"right": song, "wrong": other}
        self.ctx = E._verify.prepare_clip(self.clip)

        def fetch(url, dst, span, timeout, bud, info):
            E._verify._write_wav(self.up[url.rsplit("/", 1)[1]], dst)
            return dst
        E._pair_get = fetch

    def go(self, name, head=None):
        run = E._SeekRun({"pair": ["Red cum", "Blow"]})
        u = "https://soundcloud.com/u/" + name
        x = self.up[name]
        h = os.path.join(self.tmp, "head_%s.wav" % name)
        E._verify._write_wav(x[:20 * SR], h)
        v = E._verify.verify(self.clip, h, 20, clip_ctx=self.ctx)
        c = {"url": u, "title": "red cum", "duration": len(x) / float(SR), "source": "soundcloud"}
        fut = run.pair_offer(c, v, h, self.clip, self.ctx, self.tmp, 7, None)
        self.assertIsNotNone(fut)
        c["_pair_fut"] = (fut, {"v": v, "path": h}, True)
        for k, kk in (("core", "core"), ("fp", "fp"), ("vspeed", "speed")):
            c[k] = v[kk]
        c["path"] = h
        fut.result(timeout=60)
        n = run.pair_join([c], None)
        run.close()
        return run, c, n, v

    def test_right_upload_from_the_middle_with_a_cut(self):
        run, c, n, v = self.go("right")
        self.assertLess(v["fp"], E.SEEK_FP_OK)              # the head alone does not match
        self.assertEqual(n, 1)
        self.assertNotIn("_pair_fut", c)
        self.assertEqual(c["_seek"]["entry"], "pair|" + c["url"])
        self.assertEqual(c["pair_read"], "adopted")         # CRATE_FLOOR_SECT skips a marked row
        self.assertAlmostEqual(c["_seek"]["sec"]["row"]["seek_at"], 30.0, delta=3.0)
        E._SEEK_TLS.run = run
        try:
            E.seek_settle([c], "rank")
        finally:
            E._SEEK_TLS.run = None
        self.assertGreaterEqual(c["core"], E.CORE_EDIT)
        self.assertGreaterEqual(c["fp"], E.SEEK_FP_OK)
        self.assertEqual([x for x in os.listdir(self.tmp) if x.startswith("pr7") and
                          not x.endswith("_w.wav")], [])     # RETENTION: only the adopted window stays

    def test_wrong_upload_is_refused_and_leaves_nothing(self):
        run, c, n, v = self.go("wrong")
        self.assertEqual(n, 0)
        self.assertNotIn("_seek", c)
        self.assertEqual([x for x in os.listdir(self.tmp) if x.startswith("pr7")], [])

    def test_reversed_upload_is_refused(self):
        self.up["back"] = np.ascontiguousarray(self.up["right"][::-1])
        self.assertEqual(self.go("back")[2], 0)

    def test_matched_head_is_not_read(self):
        run = E._SeekRun({"pair": ["Red cum", "Blow"]})
        self.assertIsNone(run.pair_offer({"url": "https://soundcloud.com/u/right", "duration": 80},
                                         {"core": 1.0, "fp": 0.80}, "/x", self.clip, self.ctx,
                                         self.tmp, 1, None))

    def test_cap_and_close(self):
        old, E.PAIR_READ_MAX = E.PAIR_READ_MAX, 1
        try:
            run = E._SeekRun({"pair": ["Red cum", "Blow"]})
            v = {"core": 0.1, "fp": 0.5, "speed": 1.0, "speed_conf": 0.0}
            fs = [run.pair_offer({"url": "https://soundcloud.com/u/wrong", "title": "red cum",
                                  "duration": 60}, v, "/x", self.clip, self.ctx, self.tmp, i, None)
                  for i in range(3)]
            for f in fs:
                f.result(timeout=60)
            self.assertEqual(run.pair_n, 1)
            run.close()
            self.assertIsNone(run.pair_offer({"url": "https://soundcloud.com/u/wrong", "duration": 60}, v,
                                             "/x", self.clip, self.ctx, self.tmp, 9, None))
        finally:
            E.PAIR_READ_MAX = old

    def test_fetch_beside_the_head(self):
        run = E._SeekRun({"pair": ["Red cum", "Blow"]})
        row = lambda t, u="https://soundcloud.com/u/right": {"url": u, "title": t, "duration": 80}
        self.assertIsNone(run.pair_fetch(row("Naza - Tout Donner"), self.tmp, 1, None))
        self.assertIsNone(run.pair_fetch(row("red cum", "https://youtu.be/x"), self.tmp, 1, None))
        self.assertIsNone(run.pair_fetch(row("red cum"), self.tmp, 1, None, fast=True))     # held, see below
        fs = [run.pair_fetch(row("red cum"), self.tmp, 20 + i, None) for i in range(E.PAIR_FETCH_MAX + 2)]
        self.assertEqual(sum(1 for f in fs if f is not None), E.PAIR_FETCH_MAX)
        path = fs[0].result(timeout=30)[0]
        self.assertTrue(os.path.exists(path))
        for f in fs:
            run.pair_drop(f)                                # the head matched: nothing is left behind
        for f in fs[:E.PAIR_FETCH_MAX]:
            if not f.cancelled():
                f.result(timeout=30)
        time.sleep(0.2)
        self.assertEqual([x for x in os.listdir(self.tmp) if x.startswith("pr2")], [])
        run.close()
        self.assertIsNone(run.pair_fetch(row("red cum"), self.tmp, 9, None))

    def test_join_never_waits_long(self):
        run = E._SeekRun({"pair": ["Red cum", "Blow"]})
        from concurrent.futures import Future
        c = {"url": "https://soundcloud.com/u/x", "_pair_fut": (Future(), {}, True)}
        old, E.PAIR_JOIN_WAIT = E.PAIR_JOIN_WAIT, 0.3
        try:
            t = time.time()
            self.assertEqual(run.pair_join([c], None), 0)
            self.assertLess(time.time() - t, 1.0)
        finally:
            E.PAIR_JOIN_WAIT = old
        self.assertEqual((run.pair_late, "_pair_fut" in c), (1, False))
        self.assertNotIn("pair_read", c)                    # not read: another check may read it

    def test_fast_lane_rows_wait_for_the_main_search(self):
        run = E._SeekRun({"pair": ["Red cum", "Blow"]})
        v = {"core": 0.1, "fp": 0.5, "speed": 1.0, "speed_conf": 0.0}
        rows = [{"url": "https://soundcloud.com/u/right", "title": t, "duration": 80}
                for t in ("other song", "red cum", "red cum x blow", "blow", "red cum", "blow", "red cum")]
        for i, c in enumerate(rows):
            self.assertIsNone(run.pair_offer(c, v, "/x", self.clip, self.ctx, self.tmp, 40 + i, None, fast=True))
        self.assertEqual((run.pair_fetches, run.pair_n, len(run.pair_held)), (0, 0, 6))
        run.pair_release()
        got = [c for c in rows if c.get("_pair_fut")]
        self.assertEqual((len(got), run.pair_held), (E.PAIR_FETCH_FAST, []))
        self.assertIn(rows[2], got)                         # the title naming both songs first
        for c in got:
            c["_pair_fut"][0].result(timeout=60)
        self.assertEqual(run.pair_join(rows, None), E.PAIR_FETCH_FAST)
        run.close()

    def test_mark_on_a_refused_row(self):
        run = E._SeekRun({"pair": ["Red cum", "Blow"]})
        from concurrent.futures import Future
        rows = [("https://soundcloud.com/u/x", {"adopt": False}, "refused"),
                ("https://soundcloud.com/u/y", None, None),
                ("https://www.youtube.com/watch?v=z", {"adopt": False}, None)]    # only a 90 s head
        for u, got, want in rows:
            f = Future()
            f.set_result(got)
            c = {"url": u, "_pair_fut": (f, {}, True)}
            self.assertEqual(run.pair_join([c], None), 0)
            self.assertEqual(c.get("pair_read"), want)
            self.assertNotIn("_seek", c)


if __name__ == "__main__":
    unittest.main()
