"""Offline tests for CRATE_OWN_READ (house-1224): the upload that IS the record Shazam named gets a whole-upload read
of its own, at the speed Shazam heard, under its own bar. No network.   python3 test_own_read.py"""
import os
import random
import shutil
import tempfile
import threading
import time
import unittest
from concurrent.futures import Future

import numpy as np

import crate_engine as E

SC = "https://soundcloud.com/%s/t%d"
YT = "https://www.youtube.com/watch?v=abcdefghi%02d"
SR = E._verify.SR


def row(title, who="somebody", i=1, up=None, yt=False):
    return {"title": title, "url": YT % i if yt else SC % (who, i), "uploader": up or who, "duration": 200}


class Record(unittest.TestCase):
    """_own_record: is this upload the record itself?"""

    def yes(self, name, artist, *rows):
        for r in rows:
            self.assertTrue(E._own_record(r, name, artist), r["title"])

    def no(self, name, artist, *rows):
        for r in rows:
            self.assertFalse(E._own_record(r, name, artist), r["title"])

    def test_a_plain_name(self):
        n = ("Night Bus", "KOVAL")
        self.yes(*n, row("NIGHT BUS", "koval"), row("KOVAL - Night Bus (Extended Mix)"), row("Night Bus - KOVAL [Free DL]"),
                 row("KOVAL - Night Bus (UNRELEASED)"), row("[RIP] KOVAL - NIGHT BUS.m4a"),
                 row("Night Bus (Original Mix)", "kovalmusic", up="Koval Music"))
        self.no(*n, row("Night Bus"), row("KOVAL - Night Bus (Tomas Remix)"), row("KOVAL x Ana - Night Bus vs Rain"),
                row("KOVAL - Night Bus (slowed + reverb)", "koval"), row("KOVAL - Bus"), row("Night Bus bootleg", "koval"),
                row("KOVAL - Night Bus sped up"), row("KOVAL - Night Bus (Techno Edit)"))

    def test_a_named_remix_needs_the_remix(self):
        n = ("Ease Up (Odd Bird Remix)", "Lake & Arden")
        self.yes(*n, row("Lake & Arden - Ease Up (Odd Bird Extended Remix)"), row("Ease Up (Odd Bird Remix)", "arden"))
        self.no(*n, row("Lake & Arden - Ease Up"), row("Lake & Arden - Ease Up (Joe Remix)"),
                row("Lake & Arden - Ease Up (Odd Bird Remix) [Ana Edit]"))

    def test_guests_and_empty_names(self):
        self.yes("Hold On (feat. Mia Ray)", "Koval", row("Koval - Hold On ft. Mia Ray"), row("Koval - Hold On"))
        self.no("", "Koval", row("Koval"))
        self.no("Hold On", "", row("Hold On"))
        self.no("(Original Mix)", "Koval", row("Koval - Original Mix"))


class Seats(unittest.TestCase):
    """own_rows: the named record gets into the first wave, on top of the rows that are there"""

    def test_left_out_by_the_head(self):
        sl = {"title": "Night Bus", "own": {"artist": "KOVAL", "v": []}}
        c = [dict(row(t, w, i), plays=p) for i, (t, w, p) in enumerate((
            ("KOVAL - Night Bus (Ana Remix)", "ana", 9), ("NIGHT BUS", "koval", 6000), ("KOVAL - Night Bus", "x", 50),
            ("KOVAL - Night Bus (Extended Mix)", "y", 700), ("Rain", "koval", 10 ** 6)))]
        ids = lambda *n: {id(c[i]) for i in n}
        self.assertEqual(E.own_rows(c, ids(0), sl), [c[1], c[3]])
        self.assertEqual(E.own_rows(c, ids(0, 1), sl), [c[3]])
        self.assertEqual(E.own_rows(c, ids(1, 2), sl), [])
        self.assertEqual(E.own_rows([dict(c[1], _done=True), dict(c[3], fast_carry=True)], set(), sl), [])
        for off in (None, {}, {"title": "Night Bus"}):
            self.assertEqual(E.own_rows(c, set(), off), [])


class Speeds(unittest.TestCase):
    def hit(self, title, rate, ts, junk=False):
        return {"title": title, "rate": rate, "ts": ts, "junk": junk, "off": 0.0, "moff": None}

    def test_the_speeds_shazam_heard(self):
        h = [self.hit("Night Bus", 1.0, 0.031), self.hit("Night Bus", 1.0, 0.034), self.hit("Night Bus", 1.12, 0.0464),
             self.hit("Other", 1.0, 0.0), self.hit("Night Bus", 1.0, None), self.hit("Night Bus", 1.2, 0.0, True)]
        self.assertEqual(E._own_speeds({"title": "Night Bus"}, h), [1.031, 0.9343])
        self.assertEqual(E._own_speeds({"title": "Night Bus"}, None), [])

    def test_a_deck_with_the_key_locked(self):
        kept = [dict(self.hit("Night Bus", 1.0, 0.0166), fs=-0.0001), dict(self.hit("Night Bus", 1.0, 0.0153), fs=0.0008)]
        self.assertEqual(E._own_speeds({"title": "Night Bus"}, kept, True), [1.0166])
        for h in (dict(self.hit("Night Bus", 1.0, 0.031), fs=0.032), dict(self.hit("Night Bus", 1.0, 0.002), fs=0.0),
                  dict(self.hit("Night Bus", 1.12, 0.03), fs=0.0), self.hit("Night Bus", 1.0, 0.0166)):
            self.assertEqual(E._own_speeds({"title": "Night Bus"}, [h], True), [])

    def test_the_server_hands_over_every_answer(self):
        """caught on the test box: the list seek_plan got first holds only answers that have a place in the song"""
        src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "server.py")).read()
        self.assertIn('E.seek_plan(_sfp, _fpstats.get("seek_hits"), _fpstats.get("ohits"))', src)
        self.assertIn('if E.OWN_READ and base_title and base_artist else fp)', src)
        self.assertEqual(src.count('_lone_answer(fp, _fpstats.get("ohits")'), 2)
        row_ = E.probe_hit_row({"title": "Night Bus", "timeskew": 0.0166, "freqskew": -0.0001, "rate": 1.0, "offset": 0.0})
        self.assertEqual(E._own_speeds({"title": "Night Bus"}, [row_], True), [1.0166])
        self.assertEqual(E._own_speeds({"title": "Night Bus"}, [dict(row_, kept=True)]), [])

    def test_a_match_at_another_speed(self):
        sl = {"own": {"v": [1.031]}, "s": 1.0}
        self.assertTrue(E._own_speed_ok(1.035, sl))
        for v in (1.0, 2.0, None, 0):
            self.assertFalse(E._own_speed_ok(v, sl))
        self.assertTrue(E._own_speed_ok(1.0, {"own": {"v": []}, "s": 1.0}))

    def test_the_plan(self):
        fp, was = {"title": "Night Bus", "artist": "KOVAL", "rate": 1.0}, E.OWN_READ
        h = [self.hit("Night Bus", 1.0, 0.031)]
        try:
            E.OWN_READ = False
            off = E.seek_plan(fp, None, h)
            E.OWN_READ = True
            on = E.seek_plan(fp, None, h)               # no answer came with a place: the usual case for these reads
        finally:
            E.OWN_READ = was
        self.assertNotIn("own", off["slide"])
        self.assertEqual(on["slide"].pop("own"), {"artist": "KOVAL", "v": [1.031], "key": []})
        self.assertEqual(on, off)


class Places(unittest.TestCase):
    """Who gets a read. The read itself is stubbed."""

    def setUp(self):
        self.saved = {k: getattr(E, k) for k in ("SLIDE_WEAK", "SEEK_SLIDE", "SLIDE_WEAK_MAX", "SLIDE_MAX", "SLIDE_RESERVE",
                                                 "OWN_READ")}
        E.SLIDE_WEAK, E.SEEK_SLIDE, E.SLIDE_WEAK_MAX, E.SLIDE_MAX, E.SLIDE_RESERVE = True, True, 3, 6, 2
        self.rd = E._SeekRun._slide_read
        self.outs = {}
        E._SeekRun._slide_read = lambda s, c, v, a, x, t, idx, b, bh, out, late=None: self.outs.update({idx: dict(out)}) \
            or {"meas": "absent"}

    def tearDown(self):
        E._SeekRun._slide_read = self.rd
        for k, v in self.saved.items():
            setattr(E, k, v)

    def scan(self, rows, on):
        E.OWN_READ, self.outs = on, {}
        sl = {"title": "Night Bus", "tkey": E._title_key("Night Bus"), "s": 1.0}
        if on:
            sl["own"] = {"artist": "KOVAL", "v": [1.031]}
        run = E._SeekRun({"entries": [], "slide": sl})
        got = [i for i, (c, fp, core) in enumerate(rows)
               if (run.slide_rescore(c, {"fp": fp, "core": core}, "clip.wav", {"fp": [1]}, "/tmp", i) or {}).get("pending")]
        ex = run._sx
        if ex is not None:
            ex.shutdown(wait=True)
        run.close()
        return got

    def test_the_record_lands_after_three_remixes(self):
        rows = [(row("KOVAL - Night Bus (%s Remix)" % w, i=i), 0.52, 0.2) for i, w in enumerate(("Ana", "Joe", "Tom"))]
        rows.append((row("NIGHT BUS", "koval", 9), 0.501, 0.229))
        self.assertEqual(self.scan(rows, False), [0, 1, 2])
        self.assertEqual(self.scan(rows, True), [0, 1, 2, 3])
        self.assertTrue(self.outs[3]["own"] and self.outs[3]["weak"])
        self.assertFalse(any(self.outs[i].get("own") for i in range(3)))

    def test_never_a_youtube_row_and_two_at_most(self):
        rows = [(row("KOVAL - Night Bus", i=i, yt=i == 0), 0.52, 0.2) for i in range(7)]
        got = self.scan(rows, True)
        self.assertNotIn(0, got)
        self.assertEqual(sum(bool(o.get("own")) for o in self.outs.values()), E.OWN_READ_MAX)
        self.assertEqual(len(got), E.OWN_READ_MAX + E.SLIDE_WEAK_MAX)

    def test_every_read_other_rows_get_today_is_still_there(self):
        rnd, names = random.Random(1224), ["NIGHT BUS", "KOVAL - Night Bus (Ana Remix)", "Night Bus slowed", "Rain", "KOVAL - Night Bus"]
        for _ in range(1500):
            rows = [(row(rnd.choice(names), rnd.choice(("koval", "somebody")), i, yt=rnd.random() < 0.2),
                     round(rnd.uniform(0.45, 0.70), 3), round(rnd.uniform(0.0, 0.8), 3)) for i in range(rnd.randint(1, 14))]
            off, on = self.scan(rows, False), self.scan(rows, True)
            self.assertEqual([i for i in off if i not in on], [])
            self.assertLessEqual(sum(bool(o.get("own")) for o in self.outs.values()), E.OWN_READ_MAX)


class Join(unittest.TestCase):
    """The ranking pass gives the named record's read a few seconds past the hunt's cap, and no other read."""

    def setUp(self):
        self.was, E.OWN_READ, self.w, E.OWN_READ_WAIT = E.OWN_READ, True, E.OWN_READ_WAIT, 0.6

    def tearDown(self):
        E.OWN_READ, E.OWN_READ_WAIT = self.was, self.w

    def join(self, own=True, on=True, left=60.0, rows=()):
        E.OWN_READ = on
        hb = type("HB", (), {"dead": True, "deadline": time.time() + left, "remaining": lambda s: 0.0})()
        run = E._SeekRun({"entries": [], "slide": {"title": "Night Bus", "tkey": "nightbus", "s": 1.0}})
        run.slides = run.slides_own = 1
        f = Future()
        f._weak, f._own = True, own
        threading.Timer(0.25, lambda: f.set_result({"entry": "nightbus", "meas": "section", "head_ok": False, "adopt": True, "weak": True,
                                                    "own": own, "fp": 0.70, "v": {"core": 0.9, "fp": 0.70, "speed": 1.0}})).start()
        c = {"url": SC % ("koval", 1), "path": "x", "core": 0.1, "fp": 0.5, "_slide_fut": f, "_slide_head": {"v": {}}}
        t = time.time()
        run.slide_join(list(rows) + [c], hb)
        run.close()
        return bool((c.get("_seek") or {}).get("sec")), time.time() - t

    def test_waited_for_past_the_cap(self):
        got, took = self.join()
        self.assertTrue(got)
        self.assertLess(took, 0.55)

    def test_nobody_else_is(self):
        answer = {"url": SC % ("x", 2), "path": "x", "core": 1.0, "fp": 0.8, "vspeed": 1.0, "title": "Night Bus", "_ah": True}
        for kw in ({"own": False}, {"on": False}, {"left": 5.0}, {"rows": [answer]}):
            got, took = self.join(**kw)
            self.assertFalse(got, kw)
            self.assertLess(took, 0.2, kw)


def song(seed, secs):
    """A made-up four on the floor record: 30 s of drums, then a plucked line whose notes die away (so that the
    record played backwards is another sound)."""
    r = np.random.RandomState(seed)
    t = np.arange(int(secs * SR)) / float(SR)
    x = 0.9 * np.sin(2 * np.pi * 55 * t) * np.exp(-9 * ((t * 126 / 60.0) % 1.0))
    x += 0.05 * r.randn(len(t)) * (((t * 252 / 60.0) % 1.0) < 0.15)
    step, n = 60 / 126.0, int(1.4 * SR)
    for i in range(int(30 / step), int(secs / step) - 4):
        a, f = int(i * step * SR), r.choice([220, 247, 262, 294, 330, 349, 392, 440, 494, 523, 587, 659, 784, 880])
        u = np.arange(n) / float(SR)
        x[a:a + n] += (0.5 * np.sin(2 * np.pi * f * u) + 0.3 * np.sin(4.02 * np.pi * f * u))[:len(x) - a] * np.exp(-3.0 * u)[:len(x) - a]
    return (x / np.abs(x).max() * 0.8).astype(np.float32)


@unittest.skipUnless(shutil.which("fpcalc") and shutil.which("ffmpeg"), "needs fpcalc and ffmpeg")
class Read(unittest.TestCase):
    """The real read on made-up audio: a clip 100 s into the record, 3.1% fast, under crowd noise."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.was = E.OWN_READ, E.SLIDE_WEAK, E._slide_fetch
        E.OWN_READ = E.SLIDE_WEAK = True
        self.rec = song(1, 170)
        self.dub(E._verify._resample_by(self.rec[100 * SR:128 * SR], 1.031))

    def dub(self, cut):
        """the clip: a stretch of the record under crowd noise"""
        noise = np.random.RandomState(5).randn(len(cut)).astype(np.float32)
        noise = np.convolve(noise, np.ones(6) / 6.0, "same").astype(np.float32)
        self.clip = os.path.join(self.tmp, "clip.wav")
        E._verify._write_wav(np.clip(cut + 0.35 * noise, -1, 1), self.clip)

    def tearDown(self):
        E.OWN_READ, E.SLIDE_WEAK, E._slide_fetch = self.was
        shutil.rmtree(self.tmp, ignore_errors=True)

    def read(self, audio, v=(1.031,), key=(), secs=170):
        def fetch(url, dst, st, span, timeout, abort, info, fast=None):
            E._verify._write_wav(audio[int(st * SR):int((st + span) * SR)], dst)
            return dst
        E._slide_fetch = fetch
        run = E._SeekRun({"entries": [], "slide": {"title": "Night Bus", "tkey": E._title_key("Night Bus"), "s": 1.0,
                                                   "own": {"artist": "KOVAL", "v": list(v), "key": list(key)}}})
        ctx = E._verify.prepare_clip(self.clip, 20)
        got = run.slide_rescore(dict(row("NIGHT BUS", "koval"), duration=secs), {"fp": 0.50, "core": 0.2, "speed": 2.0,
                                                                               "speed_conf": 0.3}, self.clip, ctx, self.tmp, 1)
        out = got["pending"].result(timeout=90)
        run.close()
        return out

    def test_the_record_is_found_where_the_clip_sits(self):
        o = self.read(self.rec)
        self.assertTrue(o["adopt"], {k: o.get(k) for k in ("meas", "sec_fp")})
        self.assertAlmostEqual(o["v"]["speed"], 1.031, delta=0.02)
        self.assertAlmostEqual(o["row"]["seek_at"], 100, delta=6)

    def test_the_tempo_moved_and_the_key_kept(self):
        self.dub(E._key_kept(self.rec[100 * SR:129 * SR], 1.05, self.tmp, 7))
        o = self.read(self.rec, (1.05,), (1.05,))
        self.assertTrue(o["adopt"], {k: o.get(k) for k in ("meas", "sec_fp")})
        self.assertAlmostEqual(o["v"]["speed"], 1.0, delta=0.02)
        self.assertAlmostEqual(o["row"]["seek_at"], 100, delta=6)
        self.assertGreater(o["fp"], self.read(self.rec, (1.05,)).get("sec_fp", 0.0) + 0.02)     # what it adds
        self.assertEqual([f for f in os.listdir(self.tmp) if "_k" in f], [])

    def test_deep_into_an_extended_mix(self):
        """197 s in, past the 208 s other rows are read to"""
        rec = song(3, 300)
        self.dub(E._verify._resample_by(rec[197 * SR:225 * SR], 1.031))
        o = self.read(rec, secs=300)
        self.assertTrue(o["adopt"], {k: o.get(k) for k in ("meas", "sec_fp")})
        self.assertAlmostEqual(o["row"]["seek_at"], 197, delta=6)

    def test_another_record_at_the_same_tempo_is_not(self):
        for seed in (2, 3, 4):
            self.assertFalse(self.read(song(seed, 170))["adopt"])


if __name__ == "__main__":
    t0 = time.time()
    unittest.main(verbosity=1)
