"""Offline tests for the places where onesong-1221, othersong-1221 and mashup-1221 meet. No network.
python3 test_three1221.py"""
import inspect
import random
import unittest

import crate_engine as E
import server as S

SC = "https://soundcloud.com/u/t%d"


def row(t, i, **kw):
    return dict({"title": t, "uploader": "x", "url": SC % i, "source": "soundcloud", "query": "q",
                 "duration": 150.0, "plays": 0}, **kw)


class Trim(unittest.TestCase):
    """CRATE_SONG_SLOTS and CRATE_PAIR_PICKS both change the head"""
    def setUp(self):
        self.f, E.PAIR_PICKS_ON = E.PAIR_PICKS_ON, True
        self.run_ = E._SeekRun({"pair": ["My House", "Night Drive"]})

    def tearDown(self):
        E.PAIR_PICKS_ON = self.f

    def test_a_slot_row_is_the_last_to_go(self):
        head = [row("My House a", 1), row("Night Drive b", 2), row("random", 3), row("my house", 4, _slot=True),
                row("kryd presents", 5, _slot_own=True)]
        t = lambda n: [c["url"][-1] for c in E.pair_trim(head, self.run_, n)]
        self.assertEqual([t(n) for n in range(6)], [list("12345"), list("1245"), list("145"), list("45"), ["5"], []])

    def test_a_song_everybody_uploads(self):
        """30 uploads titled just the song's name, all of them slot rows, and 2, 5 or 9 rows naming both songs: the second
        wave downloads nothing on top of the picks (af6d752f's case: a cap on every slot row downloaded 2, 5 and 9 more)"""
        for both in (0, 2, 5, 9):
            cands = [row("My House (slowed)", i, _slot=True) for i in range(30)]
            pairs = [row("My House x Night Drive", 100 + i) for i in range(both)]
            wave1 = cands[:14]
            picks = E.pair_picks(cands + pairs, self.run_, wave1)
            self.assertEqual(len(picks), both)
            wave1 = picks + E.pair_trim(wave1, self.run_, len(picks))
            for c in wave1:
                c["_done"] = True
            head = cands[:14]
            app = [c for c in picks if id(c) not in {id(x) for x in head}]
            head = E.pair_trim(head, self.run_, E.pair_trim_n(head, len(app)))
            self.assertEqual(sum(1 for c in head if not c.get("_done")), 0, both)

    def test_only_open_slots_are_kept(self):
        n = lambda rows, k=9: E.pair_trim_n(rows, k)
        S_, D = dict(_slot=True), dict(_slot=True, _done=True)
        a = [row("My House", 1, **S_)]
        self.assertEqual(n(a), 0)                                          # the only row left holds a slot: it stays
        self.assertEqual(n(a + [row("My House", 2, **D)]), 0)              # one slot filled, one open
        self.assertEqual(n(a + [row("My House", i, **D) for i in (2, 3)]), 1)           # both filled already
        own = [row("My House", 1, _slot_own=True, **S_)]
        self.assertEqual(n(own + [row("My House", i, **D) for i in (2, 3)]), 0)         # the producer's own upload stays
        self.assertEqual(n(own + a + [row("My House", i, **D) for i in (2, 3)]), 1)
        self.assertEqual(n([row("x", i) for i in range(5)], 3), 3)         # no slot rows: the number asked for
        self.assertEqual(n([row("x", i) for i in range(5)]), 5)
        self.assertEqual(n([]), 0)

    def test_without_slots_it_is_the_old_trim(self):
        rnd = random.Random(3)
        for _ in range(500):
            head = [row(rnd.choice(["My House", "Night Drive", "x", "My House x Night Drive"]), i, _done=rnd.random() < .3)
                    for i in range(rnd.randint(0, 14))]
            n = rnd.randint(0, 9)
            todo = [c for c in reversed(head) if not c["_done"]]
            drop = {id(c) for c in sorted(todo, key=lambda c: bool(self.run_._pair_hits(c["title"])))[:n]}
            self.assertEqual(E.pair_trim(head, self.run_, n), [c for c in head if id(c) not in drop])

    def test_both_fit_in_the_fourteen(self):
        """2,000 random heads: wave 1 as the hunt builds it holds every pick and every slot row, 14 rows at most"""
        self.assertTrue(E.PAIR_PICKS + E.SONG_SLOTS_N <= 14)
        rnd = random.Random(4)
        for _ in range(2000):
            cands = [row(rnd.choice(["My House", "Night Drive", "x", "y", "My House x Night Drive", "Flo - My House"]), i)
                     for i in range(rnd.randint(0, 50))]
            wave1 = cands[:14]
            for c in rnd.sample(wave1, min(2, len(wave1))):
                c["_slot"] = True
            picks = E.pair_picks(cands, self.run_, wave1)
            ids = {id(c) for c in picks}
            keep = [c for c in wave1 if id(c) not in ids]
            out = picks + E.pair_trim(keep, self.run_, max(0, len(picks) + len(keep) - 14))
            self.assertEqual(len(out), max(len(wave1), min(14, len(ids | {id(c) for c in wave1}))))
            have = {id(c) for c in out}
            self.assertTrue(ids <= have and all(id(c) in have for c in wave1 if c.get("_slot")))


class OneRead(unittest.TestCase):
    """CRATE_SLIDE_WEAK leaves a row alone when CRATE_PAIR_READ is fetching the whole upload already"""
    def setUp(self):
        self.f = {k: getattr(E, k) for k in ("PAIR_READ", "SLIDE_WEAK", "SEEK_SLIDE")}
        E.PAIR_READ = E.SLIDE_WEAK = E.SEEK_SLIDE = True
        self.rd, E._SeekRun._slide_read = E._SeekRun._slide_read, lambda self, *a, **k: {"meas": "absent"}
        self.pf, E._SeekRun._pair_fetch = E._SeekRun._pair_fetch, lambda self, *a, **k: (None, 0.0, {})

    def tearDown(self):
        E._SeekRun._slide_read, E._SeekRun._pair_fetch = self.rd, self.pf
        for k, v in self.f.items():
            setattr(E, k, v)

    def test_no_second_read(self):
        plan = {"entries": [], "slide": {"title": "My House", "tkey": E._title_key("My House"), "s": 1.0},
                "pair": ["My House", "Night Drive"]}
        for fetch in (False, True):
            run, c = E._SeekRun(dict(plan)), row("My House", 1)
            if fetch:
                self.assertIsNotNone(run.pair_fetch(c, "/tmp", 1, None))
            got = run.slide_rescore(c, {"fp": .53, "core": .2}, "clip.wav", {"fp": [1]}, "/tmp", 1)
            self.assertEqual(bool(got and got.get("pending")), not fetch)
            run.close()


class Crown(unittest.TestCase):
    def test_closer_speed_stands_down_on_two_songs(self):
        src = inspect.getsource(S)
        self.assertIn("if CLOSER_SPEED and top is not None and not mash:", src)

    def test_every_switch_is_off_by_default(self):
        import os
        names = {"SONG_SLOTS": E, "PAIR_READ": E, "PAIR_PICKS": E, "SLIDE_WEAK": E, "SEEK_OWN_MIX": E, "CLOSER_SPEED": S,
                 "KEPT_SECTION": S, "SAME_SOUND": S, "FLOOR_SECT": S, "CLOSEST_PROVEN": S}
        for n, mod in names.items():
            if "CRATE_" + n not in os.environ:
                self.assertFalse(getattr(mod, "PAIR_PICKS_ON" if n == "PAIR_PICKS" else n), n)


if __name__ == "__main__":
    unittest.main()
