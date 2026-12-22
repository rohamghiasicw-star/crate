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
    """CRATE_PAIR_PICKS changes the head, CRATE_SONG_SLOTS doesn't (its rows ride their own lane)"""
    def setUp(self):
        self.f, E.PAIR_PICKS_ON = (E.PAIR_PICKS_ON, E.SONG_SLOTS), True
        self.run_ = E._SeekRun({"pair": ["My House", "Night Drive"]})

    def tearDown(self):
        E.PAIR_PICKS_ON, E.SONG_SLOTS = self.f

    def test_the_trim_never_looks_at_slot_marks(self):
        rnd = random.Random(3)
        for _ in range(500):
            head = [row(rnd.choice(["My House", "Night Drive", "x", "My House x Night Drive"]), i, _done=rnd.random() < .3,
                        _slot=rnd.random() < .3, _slot_own=rnd.random() < .1) for i in range(rnd.randint(0, 14))]
            n = rnd.randint(0, 9)
            todo = [c for c in reversed(head) if not c["_done"]]
            drop = {id(c) for c in sorted(todo, key=lambda c: bool(self.run_._pair_hits(c["title"])))[:n]}
            self.assertEqual(E.pair_trim(head, self.run_, n), [c for c in head if id(c) not in drop])

    def test_the_slot_lane_takes_what_the_head_and_the_picks_left(self):
        """2,000 random pools: wave 1 is the same with the slots on, and no slot row is one wave 1 downloads"""
        rnd = random.Random(4)
        for _ in range(2000):
            cands = [row(rnd.choice(["My House", "Night Drive", "x", "y", "My House x Night Drive", "Flo - My House"]), i)
                     for i in range(rnd.randint(0, 50))]
            E.song_slot_mark(cands, ["my", "house"], lambda c: "flo" in c["title"].lower())
            out = []
            for on in (False, True):
                E.SONG_SLOTS = on
                wave1 = E._head_quota(cands, 14)[:14]
                picks = E.pair_picks(cands, self.run_, wave1)
                ids = {id(c) for c in picks}
                keep = [c for c in wave1 if id(c) not in ids]
                out.append(picks + E.pair_trim(keep, self.run_, max(0, len(picks) + len(keep) - 14)))
            self.assertEqual([id(c) for c in out[0]], [id(c) for c in out[1]])
            slot = E.song_slot_rows(cands, out[1])
            self.assertTrue(len(slot) <= E.SONG_SLOTS_N and not {id(c) for c in slot} & {id(c) for c in out[1]})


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
