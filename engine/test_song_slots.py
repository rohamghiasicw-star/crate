"""Offline tests for CRATE_SONG_SLOTS (onesong-1221): up to two SoundCloud rows whose title is the song's name without the
artist are downloaded beside wave 1, on their own lane. The whole hunt is in test_slots_add.py. No network.
python3 test_song_slots.py"""
import random
import unittest

import crate_engine as E


def row(title, i, src="soundcloud", up="x", plays=0, dur=150.0, **kw):
    u = ("https://soundcloud.com/u/t%d" if src == "soundcloud" else "https://www.youtube.com/watch?v=id%09d") % i
    return dict({"title": title, "uploader": up, "url": u, "source": src, "duration": dur, "plays": plays}, **kw)


def hit(*toks):
    return lambda c: any(t in ("%s %s" % (c["title"], c["uploader"])).lower() for t in toks)


class Name(unittest.TestCase):
    def test_the_song(self):
        self.assertEqual(E.song_slot_name("MONTAGEM LOST MEDIA -  - DJ ZENITE", ["zenite"]), ["montagem", "lost", "media"])
        self.assertEqual(E.song_slot_name("My House ", ["flo", "rida"]), ["my", "house"])
        self.assertEqual(E.song_slot_name("Wouldn\u2019t Believe ", ["luhh", "dyl"]), ["wouldnt", "believe"])
        self.assertEqual(E.song_slot_name("Pitbull", ["pitbull"]), ["pitbull"])          # never emptied

    def test_the_title(self):
        n = ["my", "house"]
        for t, x in (("My house (Uptempo Remix)", 0), ("MY HOUSE slowed + reverb", 0), ("In My House", 1), ("Housework", None),
                     ("shake it off x thugs in my house", 6), ("My big house", None), ("", None), (None, None)):
            self.assertEqual(E.song_slot_extra(t, n), x, t)
        self.assertEqual(E.song_slot_extra("wouldnt believe flipp (prod.kelthraxx)", ["wouldnt", "believe"]), 1)
        self.assertIsNone(E.song_slot_extra("FAF", ["faf"]))         # a one-word name gets no slots (Dgs8jQ8ohMU)
        self.assertIsNone(E.song_slot_extra("anything", []))

    def test_who_may_take_a_slot(self):
        n, h = ["my", "house"], hit("flo", "rida")
        ok = [row("My house (Uptempo Remix)", 1), row("In My House", 2)]
        no = [row("Flo Rida - My House", 3), row("My House", 4, up="Flo Rida"), row("My House", 5, src="youtube"),
              row("My House", 6, dur=30.0), row("My House piano cover", 7), row("My House x Low", 8),
              row("My House mashup megamix 2024", 9), row("Thugs in my house party", 10)]
        E.song_slot_mark(ok + no, n, h)
        self.assertEqual([c["_slot"] for c in ok + no], [True] * 2 + [False] * len(no))
        own = row("Kryd presents my house", 11, _slot_own=True)
        E.song_slot_mark([own], n, h)
        self.assertTrue(own["_slot"])


class Rows(unittest.TestCase):
    """song_slot_rows: which rows the lane takes"""
    def lane(self, pool, name, artist, wave=14, **kw):
        E.song_slot_mark(pool, name, hit(*artist))
        return [c["title"] for c in E.song_slot_rows(pool, pool[:wave], **kw)]

    def test_a_reupload_far_down_the_list(self):                # ZSGWjC7wX
        pool = [row("MONTAGEM LOST MEDIA %d - DJ ZENITE (Slowed)" % i, i) for i in range(17)]
        pool += [row("MONTAGEM OUTRA (slowed)", 40), row("MONTAGEM LOST MEDIA (slowed)", 41, plays=660778)]
        self.assertEqual(self.lane(pool, ["montagem", "lost", "media"], ["zenite"]), ["MONTAGEM LOST MEDIA (slowed)"])

    def test_every_row_of_the_head_names_both(self):            # Dg1zGcxxV6H: "nothing names both yet" would miss it
        pool = [row("Flo Rida - My House (Remix %d)" % i, i) for i in range(20)]
        pool += [row("In My House", 30), row("MY HOUSE", 31, plays=9), row("My house (Uptempo Remix)", 32)]
        self.assertEqual(self.lane(pool, ["my", "house"], ["flo", "rida"]), ["MY HOUSE", "My house (Uptempo Remix)"])

    def test_the_named_producers_own_upload(self):              # kelthraxx
        pool = [row("Luhh Dyl - Wouldn't Believe %d" % i, i) for i in range(14)] + [row("Wouldnt believe", 30 + i) for i in range(6)]
        pool += [row("wouldnt believe flipp (prod.kelthraxx)", 40, up="kelthraxx", _slot_own=True)]
        n, a = ["wouldnt", "believe"], ["luhh", "dyl"]
        self.assertEqual(self.lane(pool, n, a), [pool[-1]["title"], "Wouldnt believe"])
        self.assertEqual(self.lane(pool, n, a, own=True), [pool[-1]["title"]])
        self.assertEqual(self.lane(pool, n, a, own=True, skip={id(pool[-1])}), [])

    def test_wave_one_has_two_already(self):
        pool = [row("My House", 1), row("My House (slowed)", 2)] + [row("Flo Rida - Low %d" % i, 10 + i) for i in range(12)]
        self.assertEqual(self.lane(pool + [row("my house (remix)", 40)], ["my", "house"], ["flo", "rida"]), [])
        self.assertEqual(self.lane(pool[1:] + [row("x", 39), row("my house (remix)", 40)], ["my", "house"], ["flo", "rida"]), ["my house (remix)"])

    def test_random_pools(self):
        """3,000 random pools: the head is base's with the switch on, and the lane's rows name the song, are SoundCloud rows,
        are in no other lane and number SONG_SLOTS_N at most with the ones wave 1 holds"""
        rnd, n, old = random.Random(5), 0, (E.SONG_SLOTS, E.W1_SRC_QUOTA)
        T = ["My House", "Flo Rida - My House", "My House (slowed)", "Flo Rida - Low", "Flo Rida Whistle", "In My House",
             "thugs in my house tonight", "My House x Low", "Housework"]
        try:
            E.W1_SRC_QUOTA = True
            for _ in range(3000):
                pool = [row(rnd.choice(T), i, src=rnd.choice(["soundcloud", "soundcloud", "youtube"]), dur=rnd.choice([30.0, 150.0]))
                        for i in range(rnd.randint(0, 45))]
                for c in pool:
                    c.update(rnd.choice([{}, {}, {}, {"_done": True}, {"recall_why": "length"}, {"fast_carry": True}]))
                if pool and rnd.random() < .3:
                    rnd.choice(pool)["_slot_own"] = True
                E.song_slot_mark(pool, ["my", "house"], hit("flo", "rida"))
                E.SONG_SLOTS = False
                a = E._head_quota(pool, 14)
                E.SONG_SLOTS = True
                b = E._head_quota(pool, 14)
                self.assertEqual([id(c) for c in a], [id(c) for c in b])
                skip = {id(c) for c in rnd.sample(pool, min(3, len(pool)))}
                got = E.song_slot_rows(pool, a, skip)
                held = sum(1 for c in a if c.get("_slot"))
                self.assertTrue(len(got) <= max(E.SONG_SLOTS_N - held, 1) and len({id(c) for c in got}) == len(got))
                for c in got:
                    self.assertTrue(c["_slot"] and c["source"] == "soundcloud" and id(c) not in skip and all(c is not h for h in a)
                                    and not c.get("_done") and not c.get("recall_why") and not c.get("fast_carry"))
                n += bool(got)
        finally:
            E.SONG_SLOTS, E.W1_SRC_QUOTA = old
        self.assertGreater(n, 300)


class Reads(unittest.TestCase):
    """a slot row's section read uses none of the reads the hunt's own rows share"""
    def run_(self):
        r = E._SeekRun({"entries": [{"title": "My House", "m0": 60.0, "s": 1.0}],
                        "slide": {"title": "My House", "tkey": E._title_key("My House"), "s": 1.0}})
        return r

    def test_the_counts_do_not_move(self):
        r = self.run_()
        for _ in range(40):
            r._slot_tl.on = True
            self.assertTrue(r._take_fetch() and r._take_fetch(pre=True) and r._take_fetch(reserve=True))
            r._give_back()
        r._slot_tl.on = False
        self.assertEqual((r.fetches, r.late_n, r.slides, r.slides_weak), (0, 0, 0, 0))
        n = sum(1 for _ in range(40) if r._take_fetch(reserve=True))
        self.assertEqual(n, E.SEEK_MAX_FETCH)
        r._slot_tl.on = True
        self.assertTrue(r._take_fetch())                        # the hunt used them all up: a slot row still reads
        r.close()

    def test_a_slide_read_is_the_lanes_own(self):
        old, seen = (E._SeekRun._slide_read, E.SLIDE_WEAK, E.SEEK_SLIDE), []
        E._SeekRun._slide_read = lambda self, c, v, *a, **k: seen.append(c["url"]) or dict(a[-1], adopt=True, v=v, path="p", row={})
        E.SLIDE_WEAK = E.SEEK_SLIDE = True
        try:
            r = self.run_()
            r.entries = []
            for i in range(10):
                out = r.slot_read(row("My House", i), {"fp": .5, "core": .2}, "h", "clip.wav", {"fp": [1]}, "/tmp", i, None)
                self.assertTrue(out["apart"] and out["weak"] and out["adopt"])
            self.assertEqual((len(seen), r.slides, r.slides_weak, r.slot_weak), (10, 0, 0, 10))
            self.assertFalse(r._slot_on())
            self.assertIsNone(r.slot_read(row("Other", 1), {"fp": .5, "core": .2}, "h", "clip.wav", {"fp": [1]}, "/tmp", 1, None))
            r.close()
        finally:
            E._SeekRun._slide_read, E.SLIDE_WEAK, E.SEEK_SLIDE = old


if __name__ == "__main__":
    unittest.main()
