"""Offline tests for CRATE_SLIDE_WEAK (onesong-1221): whole-upload reads left over in a scan go to rows whose
title names the song but whose first 20 s score like another song. No network.   python3 test_slide_weak.py"""
import os
import random
import time
import unittest
from concurrent.futures import Future

import crate_engine as E

SC, YT = "https://soundcloud.com/a/t%d", "https://www.youtube.com/watch?v=abcdefghi%02d"


class Run(unittest.TestCase):
    def setUp(self):
        self.saved = {k: getattr(E, k) for k in ("SLIDE_WEAK", "SEEK_SLIDE", "SLIDE_WEAK_MAX", "SLIDE_MAX", "SLIDE_RESERVE")}
        E.SEEK_SLIDE, E.SLIDE_WEAK_MAX, E.SLIDE_MAX, E.SLIDE_RESERVE = True, 3, 6, 2
        self.outs = outs = []
        self.rd = E._SeekRun._slide_read
        E._SeekRun._slide_read = lambda self, *a, **k: outs.append(dict(a[-1])) or {"meas": "absent"}

    def tearDown(self):
        E._SeekRun._slide_read = self.rd
        for k, v in self.saved.items():
            setattr(E, k, v)

    def scan(self, rows, on):
        """rows: (title, url, head fp, head core) in download order -> the indexes that got a read"""
        E.SLIDE_WEAK = on
        run = E._SeekRun({"entries": [], "slide": {"title": "Shurter", "tkey": E._title_key("Shurter"), "s": 1.0}})
        out = []
        for i, (t, u, fp, core) in enumerate(rows):
            r = run.slide_rescore({"title": t, "url": u, "duration": 144}, {"fp": fp, "core": core}, "clip.wav",
                                  {"fp": [1]}, "/tmp", i)
            if r and r.get("pending"):
                out.append(i)
        n = run.slides
        run.close()
        return out, n

    def test_the_reel(self):                                     # DgDMsuFhcDn: 0 of 6 reads used
        rows = [("OKSII_-_Shurter_", SC % 1, 0.530, 0.32), ("OKSII - Shurter speed up", SC % 2, 0.482, 0.29),
                ("OKSII - Shurter", SC % 3, 0.532, 0.32), ("OKSII_-_Shurter_", SC % 4, 0.530, 0.32)]
        self.assertEqual(self.scan(rows, False), ([], 0))
        self.assertEqual(self.scan(rows, True), ([0, 1, 2], 3))

    def test_only_a_weak_read_carries_the_higher_bar(self):
        rows = [("OKSII - Shurter", SC % 1, 0.53, 0.32), ("OKSII - Shurter", SC % 2, 0.60, 0.1),
                ("OKSII - Shurter", SC % 3, 0.53, E.SLIDE_CORE_LO)]
        self.assertEqual(self.scan(rows, True)[0], [0, 1, 2])
        self.assertEqual(sorted(bool(o.get("weak")) for o in self.outs), [False, False, True])
        self.assertTrue(E.SLIDE_WEAK_FP > 0.69 > E.SEEK_FP_OK)      # wrong-song pairs top out at 0.690

    def test_who_never_gets_one(self):
        rows = [("Some other song", SC % 1, 0.53, 0.2), ("OKSII - Shurter", YT % 2, 0.53, 0.2),
                ("Shurter x Perfect mashup", SC % 3, 0.53, 0.2)]
        self.assertEqual(self.scan(rows, True), ([], 0))

    def test_today_s_reads_are_the_same_and_the_cap_holds(self):
        """2,000 random scans. Off = today. On = every read today's rows got is still there, plus at most
        SLIDE_WEAK_MAX weak ones, none of them started with SLIDE_MAX - SLIDE_RESERVE reads already out."""
        rnd = random.Random(8)
        more = 0
        for _ in range(2000):
            rows = [(rnd.choice(["OKSII - Shurter", "Shurter sped up", "Other"]),
                     (rnd.choice([SC, SC, YT])) % i, round(rnd.uniform(0.45, 0.64), 3), round(rnd.uniform(0, 0.6), 2))
                    for i in range(rnd.randint(1, 14))]
            a, na = self.scan(rows, False)
            b, nb = self.scan(rows, True)
            near = [i for i, r in enumerate(rows) if E.SLIDE_CORE_LO <= r[3] < E.CORE_KEEP]
            weak = [i for i in b if i not in near and rows[i][2] < E.SLIDE_TITLE_FP]
            self.assertFalse([i for i in a if i not in near and rows[i][2] < E.SLIDE_TITLE_FP])
            self.assertEqual([i for i in b if i not in weak], a)
            self.assertTrue(len(weak) <= 3 and nb == na + len(weak))
            self.assertFalse([i for n, i in enumerate(b) if i in weak and n >= 4])
            more += nb > na
        self.assertGreater(more, 300)


class Moot(unittest.TestCase):
    """A weak read counts only when no row read by today's rules could be the answer."""

    def setUp(self):
        self.f, E.SLIDE_WEAK = E.SLIDE_WEAK, True
        self.wait, E.SLIDE_JOIN_WAIT = E.SLIDE_JOIN_WAIT, 0.05

    def tearDown(self):
        E.SLIDE_WEAK, E.SLIDE_JOIN_WAIT = self.f, self.wait

    def join(self, plain, weak_fp=0.75, done=True):
        """plain: (core, fp, speed) heads of today's rows; one weak row beside them -> the weak row after"""
        run = E._SeekRun({"entries": [], "slide": {"title": "Shurter", "tkey": "shurter", "s": 1.0}})
        run.slides = run.slides_weak = 1
        f = Future()
        f._weak = True
        if done:
            f.set_result({"entry": "shurter", "meas": "section", "head_ok": False, "adopt": True, "slide": True,
                          "weak": True, "v": {"core": 1.0, "fp": weak_fp, "speed": 1.0}})
        w = {"url": SC % 9, "path": "x", "core": 0.32, "fp": 0.53, "vspeed": 1.1, "_slide_fut": f,
             "_slide_head": {"core": 0.32}}
        rows = [{"url": SC % i, "path": "x", "core": r[0], "fp": r[1], "vspeed": r[2], "title": r[3] if len(r) > 3 else "x (slowed)",
                 "_ah": False} for i, r in enumerate(plain)]
        t = time.time()
        run.slide_join(rows + [w])
        self.took = time.time() - t
        run.close()
        return w

    def test_nothing_else_could_be_the_answer(self):
        for plain in ([], [(1.0, 0.60, 1.0)], [(0.3, 0.7, 1.0)], [(0.538, 0.519, 1.052)], [(0.509, 0.51, 0.564, "VS Shay Legacy")]):
            self.assertTrue(self.join(plain)["_seek"]["sec"], plain)

    def test_an_answer_of_today_s_is_left_alone(self):
        for plain in ([(1.0, 0.636, 1.0)], [(0.705, 0.654, 1.0)], [(1.0, 0.633, 0.977)],      # ZSGu8G6fu and two more
                      [(0.8055, 1.0, 0.9625)], [(0.9, 0.7, 0.87)], [(0.7, 0.55, 0.87, "the plain song")], [(1.0, None, 1.0)]):
            w = self.join(plain)
            self.assertNotIn("_seek", w)
            self.assertNotIn("_slide_fut", w)

    def test_it_is_not_waited_for_either(self):
        E.SLIDE_JOIN_WAIT = 2.0
        self.join([(1.0, 0.636, 1.0)], done=False)
        self.assertLess(self.took, 0.5)

    def test_a_section_of_today_s_counts_too(self):
        rows = [{"path": "x", "core": 0.3, "fp": 0.55, "vspeed": 1.0,
                 "_seek": {"sec": {"v": {"core": 1.0, "fp": 0.8, "speed": 1.0}}}}]
        self.assertTrue(E._weak_moot(rows))
        rows[0]["_seek"]["weak"] = True
        self.assertFalse(E._weak_moot(rows))
        rows[0]["_seek"]["head"] = {"v": {"core": 0.9, "fp": 0.7}}          # the weak row's own head may be the answer
        self.assertTrue(E._weak_moot(rows))
        self.assertFalse(E._weak_moot([{"path": "x", "core": None, "fp": None, "vspeed": None}, {}]))


class MayCrown(unittest.TestCase):
    """no row the server's gates let through is one _may_crown calls impossible"""

    def test_every_row_the_gates_pass(self):
        import tempfile
        os.environ.setdefault("CRATE_DATA_DIR", tempfile.mkdtemp(prefix="may_crown_"))
        import server as S
        rnd, passed = random.Random(4), 0
        T = ["Give Me Everything", "Give Me Everything (slowed)", "Give Me Everything (edit audio)", "Pitbull - Give Me Everything remix",
             "GME (sped up)", "gme speed up", "Give Me Everything (FAST)", "Give Me Everything 𝙎𝙡𝙤𝙬𝙚𝙙"]
        for _ in range(20000):
            v = rnd.choice([1.0, .98, .955, 1.045, .87, .8, 1.2, round(rnd.uniform(.6, 1.6), 3)])
            c = {"title": rnd.choice(T), "uploader": rnd.choice(["x", "Pitbull", "slowed songs"]), "core": rnd.choice([1.0, .8, .63, .55, .45]),
                 "fp": rnd.choice([None, 0.0, round(rnd.uniform(.45, .98), 3)]), "vspeed": v,
                 "vspeed_locked": rnd.choice([None, None, 1.0, .87, .8, v])}
            artist = "pitbull" in (c["title"] + c["uploader"]).lower()
            c["_ah"] = artist
            if c["core"] < E.CORE_KEEP or not E._editmatch_calc(c["core"], True, artist)[1]:
                continue
            measured = rnd.choice([None, {"speed": rnd.choice([v, .87, .8, c["vspeed_locked"] or v]), "confident": True, "label": "slowed"}])
            base = rnd.choice(["Give Me Everything", "Give Me Everything (Remix)", "Give Me Everything (slowed)", "Give Me Everything (Edit)"])
            why, sv = S._crown_tempo_mismatch(c, measured, base, res=rnd.choice([{}, {"pitch_kept": True, "speed": "slowed ~0.87x"}]))
            if why or S._crown_fp_floor(c, sv):
                continue
            passed += 1
            self.assertTrue(E._may_crown(c, c), (c, measured, base, sv))
        self.assertGreater(passed, 2000)


class OwnMix(unittest.TestCase):
    """CRATE_SEEK_OWN_MIX: a song whose own name reads as a mashup (ZSGVY1C3K, "Me vs Me")."""

    def setUp(self):
        self.f, E.SEEK_OWN_MIX = E.SEEK_OWN_MIX, True

    def tearDown(self):
        E.SEEK_OWN_MIX = self.f

    def own(self, title, name):
        return E._seek_is_mix({"title": title}) and not E._seek_own_mix({"title": title}, name)

    def test_the_reel(self):
        t = "SlimeGetEm & Jaeychino - Me vs Me (slowed and reverb)"
        self.assertFalse(self.own(t, "Me vs Me"))
        E.SEEK_OWN_MIX = False
        self.assertTrue(self.own(t, "Me vs Me"))

    def settle(self, other=None, on=True):
        """the reel's row (its proven section kept aside) beside `other`, a (core, fp, speed) head -> its state"""
        E.SEEK_OWN_MIX = on
        v = {k: 0.0 for k in E._SEEK_V_KEYS + ("score",)}
        head, sec = dict(v, core=0.3, fp=0.55, speed=1.1), dict(v, core=1.0, fp=0.925, speed=1.0)
        c = {"title": "Me vs Me (slowed)", "path": "h", "core": 0.3, "fp": 0.55, "vspeed": 1.1,
             "_seek": {"entry": "mevsme", "meas": "section", "head_ok": False, "mix": True, "own_mix": on, "state": "head",
                       "head": {"v": head, "path": "h"}, "sec": {"v": sec, "path": "s", "row": {}, "fp": 0.925, "core": 1.0}}}
        rows = [c] + ([{"title": "o (slowed)", "path": "o", "core": other[0], "fp": other[1], "vspeed": other[2]}] if other else [])
        run = E._SeekRun({"entries": []})
        keep, E._seek_run = E._seek_run, lambda: run
        try:
            E.seek_settle(rows, "t")
            E.seek_settle(rows, "t")                      # running it again changes nothing
        finally:
            E._seek_run = keep
            run.close()
        return c["_seek"]["state"], c["fp"]

    def test_its_section_counts_only_when_nothing_else_answers(self):
        self.assertEqual(self.settle(), ("section", 0.925))
        self.assertEqual(self.settle(on=False), ("head", 0.55))
        self.assertEqual(self.settle((1.0, 0.60, 1.0)), ("section", 0.925))
        self.assertEqual(self.settle((1.0, 0.911, 1.0)), ("head", 0.55))        # DgNgMQGiT4H
        self.assertEqual(self.settle((1.0, 0.919, 0.85)), ("head", 0.55))       # off the clip's speed counts too

    def test_a_real_mashup_stays_one(self):
        for t, name in (("Me vs Me x Perfect", "Me vs Me"), ("Me vs Me mashup", "Me vs Me"),
                        ("Outside x Perfect", "Outside"), ("Outside vs Perfect", "Perfect (vs. Everyone) "[:7]),
                        ("Believe / Three mashup", "Believe"), ("Me vs Me vs You", "Me vs Me")):
            self.assertTrue(self.own(t, name), t)

    def test_other_own_names(self):
        self.assertFalse(self.own("ON THE FLOOR X HARDTEKK (Ultra Slowed)", "ON THE FLOOR X HARDTEKK (Ultra Slowed)"))
        self.assertFalse(self.own("Kadr & Esra - Turkish Mashup", "Turkish Mashup, Vol. 1 (feat. Esra)"))

    def test_plain_names_never_change(self):
        rnd = random.Random(3)
        T = ["Outside", "Perfect", "A x B", "Outside vs Perfect", "medley of hits", "Song (prod. a x b)", "Metro x Future - Song"]
        for _ in range(500):
            t = " ".join(rnd.sample(T, 2))
            self.assertFalse(E._seek_own_mix({"title": t}, rnd.choice(["Outside", "Perfect", "Song (feat. X)", "", None])))


if __name__ == "__main__":
    unittest.main()
