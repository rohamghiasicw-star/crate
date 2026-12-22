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


class Lanes(unittest.TestCase):
    """CRATE_PAIR_PICKS' and CRATE_SONG_SLOTS' rows ride a lane each: no row is on two of the three lists"""
    def setUp(self):
        self.f, E.PAIR_PICKS_ON = (E.PAIR_PICKS_ON, E.SONG_SLOTS), True
        self.run_ = E._SeekRun({"pair": ["My House", "Night Drive"]})

    def tearDown(self):
        E.PAIR_PICKS_ON, E.SONG_SLOTS = self.f

    def test_no_row_twice_and_the_slots_first(self):
        """2,000 random pools: the slot rows are the ones they are without the picks"""
        rnd, n = random.Random(4), 0
        for _ in range(2000):
            cands = [row(rnd.choice(["My House", "Night Drive", "x", "y", "My House x Night Drive", "Flo - My House"]), i)
                     for i in range(rnd.randint(0, 50))]
            E.song_slot_mark(cands, ["my", "house"], lambda c: "flo" in c["title"].lower())
            E.SONG_SLOTS = True
            wave1 = E._head_quota(cands, 14)[:14]
            slot = E.song_slot_rows(cands, wave1)
            picks = E.pair_picks(cands, self.run_, wave1, slot)
            self.assertEqual([id(c) for c in slot], [id(c) for c in E.song_slot_rows(cands, wave1)])
            self.assertLessEqual(len(picks), E.PAIR_PICKS)
            ids = [id(c) for c in wave1 + slot + picks]
            self.assertEqual(len(ids), len(set(ids)))
            n += bool(slot and picks)
        self.assertGreater(n, 100)


class EveryRead(unittest.TestCase):
    """CRATE_PAIR_READ is on top of CRATE_SLIDE_WEAK's read of the same row, never in its place"""
    def setUp(self):
        self.f = {k: getattr(E, k) for k in ("PAIR_READ", "SLIDE_WEAK", "SEEK_SLIDE")}
        E.PAIR_READ = E.SLIDE_WEAK = E.SEEK_SLIDE = True
        self.rd, E._SeekRun._slide_read = E._SeekRun._slide_read, lambda self, *a, **k: {"meas": "absent"}
        self.pf, E._SeekRun._pair_fetch = E._SeekRun._pair_fetch, lambda self, *a, **k: (None, 0.0, {})

    def tearDown(self):
        E._SeekRun._slide_read, E._SeekRun._pair_fetch = self.rd, self.pf
        for k, v in self.f.items():
            setattr(E, k, v)

    def test_the_weak_read_is_still_made(self):
        plan = {"entries": [], "slide": {"title": "My House", "tkey": E._title_key("My House"), "s": 1.0},
                "pair": ["My House", "Night Drive"]}
        for fetch in (False, True):
            run, c = E._SeekRun(dict(plan)), row("My House", 1)
            if fetch:
                self.assertIsNotNone(run.pair_fetch(c, "/tmp", 1, None))
            got = run.slide_rescore(c, {"fp": .53, "core": .2}, "clip.wav", {"fp": [1]}, "/tmp", 1)
            self.assertTrue(got and got.get("pending"))
            run.close()

    def test_a_pick_never_takes_a_floor_read(self):
        f, S.FLOOR_SECT = S.FLOOR_SECT, True
        try:
            self.assertTrue(S._floor_sect_takes({"core": 1.0}, None))
            self.assertFalse(S._floor_sect_takes({"core": 1.0, "pair_pick": True}, None))
        finally:
            S.FLOOR_SECT = f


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
