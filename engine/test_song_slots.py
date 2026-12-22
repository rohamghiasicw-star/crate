"""Offline tests for CRATE_SONG_SLOTS (onesong-1221): two of the download head's SoundCloud slots go to rows whose
title is the song's name without the artist. No network.   python3 test_song_slots.py"""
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


class Slots(unittest.TestCase):
    def setUp(self):
        self.f = (E.SONG_SLOTS, E.W1_SRC_QUOTA)
        E.SONG_SLOTS, E.W1_SRC_QUOTA = True, True

    def tearDown(self):
        E.SONG_SLOTS, E.W1_SRC_QUOTA = self.f

    def head(self, pool, name, artist, on=True):
        E.song_slot_mark(pool, name, hit(*artist))
        E.SONG_SLOTS = on
        return [c["title"] for c in E._head_quota(pool, 14, "t")]

    def test_the_artists_other_songs_go_first(self):             # ZSGWjC7wX
        pool = [row("MONTAGEM LOST MEDIA %d - DJ ZENITE (Slowed)" % i, i) for i in range(9)]
        pool[3]["title"], pool[8]["title"] = "MONTAGEM TEM QUE TIRAR O CHAPEU - DJ ZENITE", "MONTAGEM LUNAR TALENTO - DJ ZENITE"
        pool += [row("DJ ZENITE - Montagem Lost Media", 20 + i) for i in range(8)]
        pool += [row("MONTAGEM OUTRA (slowed)", 40), row("MONTAGEM LOST MEDIA (slowed)", 41, plays=660778)]
        a, b = (self.head(pool, ["montagem", "lost", "media"], ["zenite"], on) for on in (False, True))
        self.assertNotIn("MONTAGEM LOST MEDIA (slowed)", a)
        self.assertIn("MONTAGEM LOST MEDIA (slowed)", b)
        self.assertEqual(set(a) - set(b), {"MONTAGEM LUNAR TALENTO - DJ ZENITE"})
        self.assertEqual(len(a), len(b))

    def test_the_last_rows_when_all_name_the_song(self):         # Dg1zGcxxV6H
        pool = [row("Flo Rida - My House (Remix %d)" % i, i) for i in range(20)]
        pool += [row("thugs in my house", 30), row("MY HOUSE", 31, plays=9), row("My house (Uptempo Remix)", 32)]
        b = self.head(pool, ["my", "house"], ["flo", "rida"])
        self.assertEqual(b[:12], [c["title"] for c in pool[:12]])
        self.assertEqual(b[12:], ["MY HOUSE", "My house (Uptempo Remix)"])

    def test_the_named_producers_own_upload_is_first(self):      # kelthraxx
        pool = [row("Luhh Dyl - Wouldn't Believe %d" % i, i) for i in range(11)]
        pool += [row("Make Believe x I'm Not Alone", 20), row("I still Believe in your eyes (slowed)", 21), row("Can't believe we made it", 22)]
        pool += [row("Wouldnt believe", 30 + i) for i in range(6)]
        pool += [row("wouldnt believe flipp (prod.kelthraxx)", 40, up="kelthraxx", _slot_own=True)]
        a, b = (self.head(pool, ["wouldnt", "believe"], ["luhh", "dyl"], on) for on in (False, True))
        self.assertNotIn(pool[-1]["title"], a)
        self.assertIn(pool[-1]["title"], b)
        self.assertEqual(set(a) - set(b), {"I still Believe in your eyes (slowed)", "Can't believe we made it"})

    def test_two_already_there_changes_nothing(self):
        pool = [row("My House", 1), row("My House (slowed)", 2)] + [row("Flo Rida - Low %d" % i, 10 + i) for i in range(12)]
        pool += [row("my house (remix)", 40)]
        self.assertEqual(self.head(pool, ["my", "house"], ["flo", "rida"]), [c["title"] for c in pool[:14]])

    def test_random_heads(self):
        """3,000 random pools: same length, same YouTube rows, at most two rows swapped, the rows that come in name the
        song, a row that may hold a slot never leaves, and with the switch off the head is the old one."""
        rnd, moved = random.Random(5), 0
        T = ["My House", "Flo Rida - My House", "My House (slowed)", "Flo Rida - Low", "Flo Rida Whistle", "In My House",
             "thugs in my house tonight", "My House x Low", "Housework"]
        for _ in range(3000):
            pool = [row(rnd.choice(T), i, src=rnd.choice(["soundcloud", "soundcloud", "youtube"]), dur=rnd.choice([30.0, 150.0]))
                    for i in range(rnd.randint(0, 45))]
            if pool and rnd.random() < .3:
                rnd.choice(pool)["_slot_own"] = True
            E.song_slot_mark(pool, ["my", "house"], hit("flo", "rida"))
            E.SONG_SLOTS = False
            a = E._head_quota(pool, 14)
            self.assertEqual([id(c) for c in a], [id(c) for c in E._src_quota(pool, 14)])
            E.SONG_SLOTS = True
            b = E._head_quota(pool, 14)
            A, B = {id(c) for c in a}, {id(c) for c in b}
            new, out = [c for c in b if id(c) not in A], [c for c in a if id(c) not in B]
            self.assertTrue(len(a) == len(b) == len(B) and len(new) == len(out) <= 2)
            self.assertEqual([id(c) for c in a if c["source"] == "youtube"], [id(c) for c in b if c["source"] == "youtube"])
            self.assertTrue(all(c["_slot"] for c in new) and not any(c["_slot"] for c in out))
            moved += bool(new)
        self.assertGreater(moved, 500)

    def test_the_log_names_the_rows(self):
        """who holds a slot, who got one and who lost it, titles and urls only; nothing with the switch off"""
        pool = [row("My House", 0)] + [row("Flo Rida - Low %d" % i, i) for i in range(1, 20)] + [row("My house (Uptempo Remix)", 30)]
        got, keep = [], E.tlog
        E.tlog = lambda stage, secs, **kw: got.append((stage, kw))
        try:
            self.head(pool, ["my", "house"], ["flo", "rida"], False)
            self.assertFalse([g for g in got if g[0] == "song_slots"])
            self.head(pool, ["my", "house"], ["flo", "rida"])
        finally:
            E.tlog = keep
        r = [kw for st, kw in got if st == "song_slots"]
        u = "https://soundcloud.com/u/t%d"
        self.assertEqual(r, [dict(where="t", held=[["My House", u % 0]], added=[["My house (Uptempo Remix)", u % 30]],
                                  cut=[["Flo Rida - Low 13", u % 13]])])

    def test_an_error_leaves_the_head_alone(self):
        pool = [row("Flo Rida - Low %d" % i, i) for i in range(20)] + [{"title": None, "source": "soundcloud", "_slot": True}]
        self.assertEqual(len(E._head_quota(pool, 14)), 14)


if __name__ == "__main__":
    unittest.main()
