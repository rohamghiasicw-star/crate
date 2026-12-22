"""Offline tests for mashup-1221 (2026-12-21), TWO-SONG CLIPS:
CRATE_PAIR_READ (a row whose first 20 s did not match is read whole and aligned piece by piece) and
CRATE_PAIR_PICKS (rows that name the songs Shazam heard are downloaded beside wave 1). No network, no Shazam.
The whole hunt with both on is test_pairs_add.py.
run: cd <engine dir> && /usr/bin/python3 test_mashup1221.py [-v]
     (also with CRATE_PAIR_READ=1 CRATE_PAIR_PICKS=1 in the environment: every test sets its own)"""
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np  # noqa: E402
import crate_engine as E  # noqa: E402

SR = E._verify.SR
FP = {"title": "Red cum", "artist": "ZWE1HVNDXR", "mashup": {"pair": ["Red cum", "Blow"]},
      "songs": [{"title": "Red cum"}, {"title": "Blow"}], "sections": []}


def hits(*rows):
    """seek_hit_row's rows: (title, window start, timeskew[, rate])"""
    return [{"title": r[0], "sid": "1", "off": r[1], "ts": r[2], "rate": r[3] if len(r) > 3 else 1.0,
             "moff": 10.0, "junk": False} for r in rows]


HITS = hits(("Blow", 18.0, -0.0022), ("Red cum", 0.0, 0.0), ("Blow", 36.0, -0.003))     # Dfqr4OvAWUT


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
        self.assertEqual(E.seek_plan(FP, HITS), plan)
        run = E._SeekRun(dict(plan, pair=["Red cum", "Blow"]))
        self.assertIsNone(run.pair)
        self.assertIsNone(run.pair_offer({"url": "https://soundcloud.com/a/b"}, {"core": 0, "fp": 0},
                                         "/x", "/clip", {"fp": np.arange(9)}, self.tmp, 1, None))
        self.assertEqual(E.pair_picks([{"title": "Red cum"}], run), [])

    def test_one_song_clip_gets_no_pair(self):
        E._seek_plan = lambda fp, *a, **k: {"entries": [], "cut": [], "mashup": False, "slide": None}
        p = E.seek_plan({"title": "Red cum", "songs": [{"title": "Red cum"}]}, HITS)
        self.assertFalse((p or {}).get("pair"))
        self.assertIsNone(E._SeekRun(p).pair)

    def test_two_song_clip_gets_both(self):
        E._seek_plan = lambda fp, *a, **k: None
        run = E._SeekRun(E.seek_plan(FP, HITS))
        self.assertEqual([sorted(w) for w in run.pair], [["blow"], ["cum", "red"]])

    def test_which_clips(self):
        """Shazam's answers on live two-song scans of Thu 17 to Mon 21 Dec 2026"""
        E._seek_plan = lambda fp, *a, **k: None
        pair = lambda h, fp=FP: (E.seek_plan(fp, h) or {}).get("pair")
        self.assertEqual(pair(hits(("RING AROUND", 0.0, 0.0001), ("RING AROUND", 12.0, 0.0001),        # DgGqT9WI2CT
                                   ("Vastatio", 42.0, 0.0002), ("Vastatio", 54.0, 0.0004))), ["RING AROUND", "Vastatio"])
        self.assertEqual(pair(hits(("Wildest Dreams", 0.0, 0.0214), ("Wildest Dreams", 6.0, 0.0214),   # ZSGVYM3NY
                                   ("This Could Be Us", 30.0, 0.0))), ["Wildest Dreams", "This Could Be Us"])
        # one song under two spellings, and one that only the slowed probe gave (ZT542Bu92)
        two = hits(("Chunk Up The Duece (feat. Paul Wall & UGK)", 6.0, 0.03), ("Dj Rolling Coster", 0.0, 0.0004),
                   ("Chunk up the Deuce", 24.0, 0.0283), ("Diamonds in My Mouth", 0.0, 0.0, 1.2))
        self.assertEqual(pair(two), ["Chunk Up The Duece (feat. Paul Wall & UGK)", "Dj Rolling Coster"])
        self.assertIsNone(pair([dict(h, ts=0.004) if h["title"] == "Dj Rolling Coster" else h for h in two]))
        # refused: a second name from one window off the catalogue's speed, no song heard twice, the mark missing
        self.assertIsNone(pair(hits(("Selfie Pulla", 0.0, 0.0001), ("Selfie Pulla", 12.0, 0.0001), ("Greece Leadbas", 6.0, 0.01))))
        self.assertIsNone(pair(hits(("Lost in Space", 0.0, 0.0101), ("Feels Like 2016", 6.0, 0.0001))))
        self.assertIsNone(pair(HITS, {"title": "Blow"}))
        self.assertIsNone(pair([dict(h, junk=True) if h["title"] == "Red cum" else h for h in HITS]))
        for bad in ([], None, [{"title": None}], [{"title": "Blow", "rate": "x"}], [{"title": "Blow"}]):
            self.assertIsNone(pair(bad))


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
                     ("red cum (1 hour)", "b"), ("red cum", "c")])]
        rows[6]["duration"] = 3600
        rows[7].update(url="https://www.youtube.com/watch?v=abcdefghijk", source="youtube")
        picks = lambda wave=(), skip=(): [c["title"] for c in E.pair_picks(rows, self.run_, wave, skip)]
        old, E.PAIR_PICKS = E.PAIR_PICKS, 4
        try:
            self.assertEqual(picks(), ["red cum x blow", "red cum", "blow", "red cum sped up"])
            # the song wave 1 holds the fewest rows of goes first, and no row wave 1 or another lane has is picked
            self.assertEqual(picks([rows[3], rows[0]]), ["red cum x blow", "blow", "red cum sped up", "blow kesha remix long name here"])
            self.assertEqual(picks([rows[3], rows[0]], [rows[5]]), ["blow", "red cum sped up", "blow kesha remix long name here"])
            # wave 1 is full of rows of one song: the other one's, and the row naming two
            self.assertEqual(picks([dict(rows[1], url="u%d" % i) for i in range(4)]), ["red cum x blow", "red cum", "red cum sped up"])
            for n in range(5):
                E.PAIR_PICKS = n
                self.assertEqual(picks(), ["red cum x blow", "red cum", "blow", "red cum sped up"][:n])
        finally:
            E.PAIR_PICKS = old
        rows[3]["_done"] = True
        self.assertNotIn("red cum", picks())
        self.assertEqual(E.pair_picks(rows, None), [])

    def test_the_hunts_own_answer_stands(self):
        """pair_need: how many songs a row must name to join, from what the hunt's own rows read"""
        row = lambda core, fp, v=1.0, **k: dict({"core": core, "fp": fp, "vspeed": v, "path": "/x"}, **k)
        self.assertEqual(E.pair_need([]), 1)
        self.assertEqual(E.pair_need([row(0.4, 0.55), row(0.45, 0.7), row(1.0, 0.60, title="x (sped up)")]), 1)     # none could be crowned
        self.assertEqual(E.pair_need([row(1.0, 0.60, title="x")]), 2)       # the plain upload a clip was re-pitched from has no fp floor
        self.assertEqual(E.pair_need([row(0.9, 0.8, 1.2)]), 2)              # off speed: the ranking may still correct it
        self.assertEqual(E.pair_need([row(0.4, 0.55), row(0.628, 0.657)]), 2)                      # ZSGVYM3NY
        self.assertEqual(E.pair_need([row(1.0, 0.85)]), 99)
        weak = {"weak": True, "head": {"v": {"core": .1, "fp": .5}}, "sec": {"v": {"core": .9, "fp": .7, "speed": 1.0}}}
        self.assertEqual(E.pair_need([row(0.1, 0.5, _seek=weak)]), 2)

    def test_picks_have_a_count_of_their_own(self):
        """a pick's download never uses up one of the 64 a scan may make (CRATE_BUDGET_DOWNLOAD)"""
        old = {k: getattr(E, k) for k in ("DM_ON", "_is_dm", "_dl_dm")}
        cap, E.BUDGET_CAPS["download"] = E.BUDGET_CAPS["download"], 2
        tok = E.SCAN_TALLY.set(E.ScanTally())
        try:
            E.DM_ON, E._is_dm, E._dl_dm = True, lambda u: True, lambda u, dst, *a: dst
            get = lambda: E.dl_clip("https://soundcloud.com/u/x", "/tmp/none.wav")
            E._LANE_TL.dl_kind = "pick_download"
            self.assertEqual([get() for _ in range(3)], ["/tmp/none.wav"] * 3)
            E._LANE_TL.dl_kind = None
            self.assertEqual([get() for _ in range(3)], ["/tmp/none.wav"] * 2 + [None])
            self.assertEqual(E.SCAN_TALLY.get().snapshot()["calls"], {"pick_download": 3, "download": 2})
        finally:
            E._LANE_TL.dl_kind = None
            E.SCAN_TALLY.reset(tok)
            E.BUDGET_CAPS["download"] = cap
            for k, v in old.items():
                setattr(E, k, v)

    def test_fetch_falls_back_and_skips_previews(self):
        old = {k: getattr(E, k) for k in ("_sc_media_url", "_sc_hls_section", "_slide_fetch")}
        calls = []

        def media(track_url=None):
            raise E._ScNoProgressive({"duration": 100000}, "x")
        try:
            E._sc_media_url = media
            E._slide_fetch = lambda u, d, st, span, t, b, i: calls.append(("slide", st, span)) or d
            E._sc_hls_section = lambda e, d, st, s, bud, t0, info: calls.append((st, s)) or d
            real = E._pair_get
            info = {}
            self.assertEqual(real("https://soundcloud.com/u/x", "d.wav", 240.0, 15.0, None, info), "d.wav")
            self.assertEqual((calls, info), ([(0.0, 99.5)], {"via": "hls_raw"}))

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

    def go(self, name, need=1, title="red cum"):
        run = E._SeekRun({"pair": ["Red cum", "Blow"]})
        u = "https://soundcloud.com/u/" + name
        x = self.up[name]
        h = os.path.join(self.tmp, "head_%s.wav" % name)
        E._verify._write_wav(x[:20 * SR], h)
        v = E._verify.verify(self.clip, h, 20, clip_ctx=self.ctx)
        c = {"url": u, "title": title, "duration": len(x) / float(SR), "source": "soundcloud"}
        fut = run.pair_offer(c, v, h, self.clip, self.ctx, self.tmp, 7, None)
        self.assertIsNotNone(fut)
        c["_pair_fut"] = (fut, {"v": v, "path": h}, True)
        for k, kk in (("core", "core"), ("fp", "fp"), ("vspeed", "speed")):
            c[k] = v[kk]
        c["path"] = h
        fut.result(timeout=60)
        n = run.pair_join([c], None, need)
        run.close()
        return run, c, n, v

    def test_right_upload_from_the_middle_with_a_cut(self):
        run, c, n, v = self.go("right")
        self.assertLess(v["fp"], E.SEEK_FP_OK)              # the head alone does not match
        self.assertEqual(n, 1)
        self.assertNotIn("_pair_fut", c)
        self.assertEqual(c["_seek"]["entry"], "pair|" + c["url"])
        self.assertEqual(c["pair_read"], "adopted")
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

    def test_dropped_where_the_hunt_has_an_answer(self):
        run, c, n, v = self.go("right", need=99)
        self.assertEqual((n, run.pair_moot, "_pair_fut" in c, "_seek" in c), (0, 1, False, False))
        self.assertEqual(self.go("right", need=2)[2], 0)
        self.assertEqual(self.go("right", need=2, title="red cum x blow")[2], 1)        # an upload of both still counts

    def test_wrong_upload_is_refused_and_leaves_nothing(self):
        run, c, n, v = self.go("wrong")
        self.assertEqual(n, 0)
        self.assertNotIn("_seek", c)
        self.assertNotIn("pair_read", c)                    # so CRATE_FLOOR_SECT and _floor_align still read it
        self.assertEqual([x for x in os.listdir(self.tmp) if x.startswith("pr7")], [])

    def test_reversed_upload_is_refused(self):
        self.up["back"] = np.ascontiguousarray(self.up["right"][::-1])
        self.assertEqual(self.go("back")[2], 0)

    def test_matched_head_is_not_read(self):
        run = E._SeekRun({"pair": ["Red cum", "Blow"]})
        self.assertIsNone(run.pair_offer({"url": "https://soundcloud.com/u/right", "duration": 80},
                                         {"core": 1.0, "fp": 0.80}, "/x", self.clip, self.ctx,
                                         self.tmp, 1, None))

    def test_youtube_is_not_read_and_close(self):
        run = E._SeekRun({"pair": ["Red cum", "Blow"]})
        v = {"core": 0.1, "fp": 0.5, "speed": 1.0, "speed_conf": 0.0}
        row = {"url": "https://soundcloud.com/u/wrong", "title": "red cum", "duration": 60}
        go = lambda c: run.pair_offer(c, v, "/x", self.clip, self.ctx, self.tmp, 1, None)
        self.assertIsNone(go(dict(row, url="https://www.youtube.com/watch?v=abcdefghijk", source="youtube")))
        go(row).result(timeout=60)
        self.assertEqual((run.pair_n, run.pair_fetches), (1, 1))
        run.close()
        self.assertIsNone(go(row))

    def test_which_rows_are_fetched(self):
        run = E._SeekRun({"pair": ["Red cum", "Blow"]})
        row = lambda t, u="https://soundcloud.com/u/right": {"url": u, "title": t, "duration": 80}
        self.assertIsNone(run.pair_fetch(row("Naza - Tout Donner"), self.tmp, 1, None))
        self.assertIsNone(run.pair_fetch(row("red cum", "https://youtu.be/x"), self.tmp, 1, None))
        fs = [run.pair_fetch(row("red cum"), self.tmp, 20 + i, None) for i in range(E.PAIR_FETCH_MAX + 2)]
        self.assertEqual(sum(1 for f in fs if f is not None), E.PAIR_FETCH_MAX)
        self.assertTrue(os.path.exists(run.pair_whole(row("red cum"), self.tmp, 49, None)[0]))      # a pick's is on top
        run.close()                                         # the hunt is over: what still lands is deleted
        time.sleep(0.5)
        self.assertTrue(all(f.done() for f in fs[:E.PAIR_FETCH_MAX]))
        self.assertIsNone(run.pair_fetch(row("red cum"), self.tmp, 9, None))

    def test_join_never_waits_long(self):
        run = E._SeekRun({"pair": ["Red cum", "Blow"]})
        from concurrent.futures import Future
        c = {"url": "https://soundcloud.com/u/x", "title": "blow", "_pair_fut": (Future(), {}, True)}
        old, E.PAIR_JOIN_WAIT = E.PAIR_JOIN_WAIT, 0.3
        try:
            t = time.time()
            self.assertEqual(run.pair_join([c], None), 0)
            self.assertLess(time.time() - t, 1.0)
        finally:
            E.PAIR_JOIN_WAIT = old
        self.assertEqual((run.pair_late, "_pair_fut" in c), (1, False))

    def test_join_waits_past_the_hunts_time_but_not_once_it_was_cut(self):
        from concurrent.futures import Future
        for dead, adopted in ((False, 1), (True, 0)):
            run, f = E._SeekRun({"pair": ["Red cum", "Blow"]}), Future()
            c = {"url": "https://soundcloud.com/u/x", "title": "blow", "_pair_fut": (f, {}, True)}
            hb = E._HuntBudget(25, 35, t0=time.time() - 45)          # its 35 s are over
            hb.dead = dead
            self.assertEqual(hb.remaining(), 0.0)
            threading.Timer(0.3, f.set_result, [{"adopt": True}]).start()
            self.assertEqual(run.pair_join([c], hb), adopted, dead)


if __name__ == "__main__":
    unittest.main()
