"""Offline tests for CRATE_NAMED_UPLOAD (credit-1224): an upload whose title carries every word the reel's own credit or
caption names goes first in wave 1. Posters, channels and links are made up; the shapes are the three reels in
findings/daily-2026-12-24.md. No network.   python3 test_named_upload.py"""
import concurrent.futures
import random
import tempfile
import unittest

import crate_engine as E
import test_slots_add as H          # its stubbed hunt; its own tests run from its own file


def row(title, i, src="soundcloud", up="x", plays=0, dur=150.0, **kw):
    u = ("https://soundcloud.com/u/t%d" if src == "soundcloud" else "https://www.youtube.com/watch?v=id%09d") % i
    return dict({"title": title, "uploader": up, "url": u, "source": src, "duration": dur, "plays": plays, "likes": 0}, **kw)


# credit, credit author, caption, song, artist, handle, the upload, rows that outrank it today
CREDIT = ("Farid Quick-Bahane", "faridquick", "New jackets in the shop", "Bahaneh", "Someone", "shop.of.jackets",
          row("Farid Quick-Bahane \u0641\u0631\u06cc\u062f", 900, up="tapes77", plays=292),
          ["Dus Bahane (slowed + reverb) %d", "Quick (Bass Boosted + Speed Up) %d", "Bahane Lofi (Slowed) %d"])
PAIR = ("original sound - some.page", "page", "Cuenta X Habiba @one @two #dance", "Cuenta (feat. Two)", "Ronisia", "clips44k",
        row("Cuenta x Habiba", 900, "youtube", up="mixer", plays=23000),
        ["Ronisia - Cuenta (Remix %d)", "Ronisia ft Two - Cuenta (Slowed) %d"])
OWN = ("Original audio", "sleepyduck.og", "Time (Moving Slow) - made in early 2024\n#fyp #animation", "Time Moves Slow", "BADBADNOTGOOD",
       "sleepyduck.og", row("Time (Moving Slow) - \u00a5$", 900, "youtube", up="SleepyDuck", plays=9000),
       ["BADBADNOTGOOD - Time Moves Slow (slowed) %d", "time moves slow sped up %d"])


class Flag(unittest.TestCase):
    def setUp(self):
        self._f, self._r = E.NAMED_UPLOAD, E._run_search
        E.NAMED_UPLOAD, self.asked = True, []
        E._run_search = lambda sp: self.asked.append(sp) or []

    def tearDown(self):
        E.NAMED_UPLOAD, E._run_search = self._f, self._r

    def nu(self, credit="Original audio", author="page", caption="", song="Time Moves Slow", artist="BADBADNOTGOOD", handle="page"):
        n = E.named_upload(credit, author, caption, song, artist, handle)
        if n is not None and n.fut is not None:
            concurrent.futures.wait([n.fut])
        return n


class Text(Flag):
    """what names an upload"""

    def test_off_is_nothing(self):
        E.NAMED_UPLOAD = False
        for c in (CREDIT, PAIR, OWN):
            self.assertIsNone(self.nu(*c[:6]))
        self.assertEqual(self.asked, [])

    def test_the_three_reels(self):
        n = self.nu(*CREDIT[:6])
        self.assertEqual((n.want, n.q), ([("credit", ["farid", "quick", "bahane"], True, False)], None))
        n = self.nu(*PAIR[:6])
        self.assertEqual((n.want, n.q), ([("caption", ["cuenta", "habiba"], True, False)], "Cuenta X Habiba clips44k"))
        n = self.nu(*OWN[:6])
        self.assertEqual((n.want, n.q), ([("caption", ["time", "moving", "slow"], False, False)], "Time Moving Slow sleepyduck"))
        self.assertEqual(self.asked, [("ytsearch8:", "youtube", "Cuenta X Habiba clips44k"),
                                      ("ytsearch8:", "youtube", "Time Moving Slow sleepyduck")])

    def test_generic_credits(self):
        for c, a in (("original sound - page", "page"), ("Original audio", "page"), ("sonido original", "x"), ("", ""), (None, None),
                     ("Supernova", "x"), ("Home", "x"), ("sad song", "x"),                  # one word
                     ("some page", "some.page"), ("somepage edits", "some.page"),             # the poster's name alone
                     ("Halo, Bounce, Thunder", "x"), ("Halo x Bounce x Thunder x Cake", "x"), ("Halo / Bounce / Thunder", "x"),
                     ("this is what my whole summer in the city sounded like honestly", "x"),
                     ("Time Moves Slow", "BADBADNOTGOOD"), ("Time Moves Slow (slowed + reverb)", "x"),
                     ("BADBADNOTGOOD - Time Moves Slow", "x")):                              # what Shazam said already
            self.assertIsNone(self.nu(c, a, handle=a), c)
        self.assertEqual(self.asked, [])

    def test_generic_captions(self):
        for t in ("", None, "#time #slow", "@one @two", "Real", "best day of my life", "time", "Time Moves Slow", "time moves slow \U0001f5a4",
                  "BADBADNOTGOOD - Time Moves Slow (slowed)", "time x slow x moves x thunder", "https://x.y/time-machine-slow",
                  "they say time heals but honestly nothing ever really moves"):
            self.assertIsNone(self.nu(caption=t), t)
        self.assertIsNone(self.nu(caption="Cuenta X Habiba", song=None, artist=None))      # nothing to check a caption against
        self.assertEqual(self.asked, [])

    def test_where_a_caption_is_cut(self):
        for t, w in (("Lil Peep - Nuts x Cough Syrup #edit", ["lil", "peep", "nuts", "cough", "syrup"]),
                     ("\n\nSONG: Nuts x Cough Syrup\nmore text", ["nuts", "cough", "syrup"]), ("#a @b Nuts vs Cough", ["nuts", "cough"]),
                     ("Nuts \u00d7 Cough (slowed) | my page", ["nuts", "cough"]), ("Song\u266a\u266aNuts\U0001f3b5vs Cough", ["nuts", "cough"])):
            n = self.nu(caption=t, song="Nuts", artist="Lil Peep")
            self.assertEqual(n and n.want, [("caption", w, True, False)], t)


class Rows(Flag):
    """which uploads fit it"""

    def test_every_word_and_little_else(self):
        n = self.nu(*CREDIT[:6])
        for t, ok in (("Farid Quick-Bahane", True), ("farid quick - bahane (slowed)", True), ("Farid Quick Bahane 2", True),
                      ("Farid - Bahane", False), ("Dus Bahane", False), ("Quick Bahane", False), ("", False),
                      ("Farid Quick Bahane Piano", False), ("Farid Quick Bahane plus seven other wedding songs", False)):
            self.assertEqual(n.fits(row(t, 1)) is not None, ok, t)
        self.assertIsNone(n.fits(row("Quick Bahane", 1, up="Farid Music")))
        n = self.nu("Farid - Quick Bahane", "page", "", "Bahaneh", "Someone")
        self.assertIsNotNone(n.fits(row("Quick Bahane", 1, up="Farid Music")))      # "Artist - Title", the artist's own channel
        self.assertIsNone(n.fits(row("Bahane", 1, up="Farid Quick")))               # one word of it is anybody's title
        self.assertIsNone(n.fits(row("Farid Quick Bahane", 1, dur=30.0)))           # a snippet
        self.assertIsNone(n.fits(row("Farid Quick Bahane", 1, dur=3000.0)))         # a mix

    def test_a_plain_caption_needs_the_posters_own_channel(self):
        n = self.nu(*OWN[:6])
        self.assertEqual(n.fits(OWN[6]), (False, 0))
        self.assertIsNone(n.fits(dict(OWN[6], uploader="someone else")))
        self.assertIsNotNone(self.nu(*PAIR[:6]).fits(PAIR[6]))                      # a pair does not

    def test_two_rows_the_posters_own_first(self):
        n = self.nu(*CREDIT[:6])
        pool = [row("Dus Bahane", 1)] + [row("Farid Quick Bahane", 10 + i, plays=i) for i in range(5)]
        pool += [row("Farid Quick Bahane", 40, up="faridquick"), row("Farid Quick Bahane", 41, up="faridquick", fast_carry=True)]
        n.mark(pool, lambda x: None, lambda c: (-c["plays"],))
        self.assertEqual([i for i, c in enumerate(pool) if c.get("_named_up")], [5, 6])     # most played, and the poster's

    def test_only_fitting_rows_of_the_search_join_the_pool(self):
        E._run_search = lambda sp: [row("My favourite snack", 1, "youtube", up="SleepyDuck"), dict(OWN[6])]
        n, pool = self.nu(*OWN[:6]), [row("time moves slow", 5)]
        n.mark(pool, lambda x: None, lambda c: (0,))
        self.assertEqual([c["title"] for c in pool], ["time moves slow", OWN[6]["title"]])

    def test_a_search_still_running_is_not_waited_for(self):
        n = self.nu(*OWN[:6])
        n.fut, pool = concurrent.futures.Future(), [row("time moves slow", 5)]
        n.mark(pool, lambda x: None, lambda c: (0,))
        self.assertEqual(len(pool), 1)
        n.fut.set_exception(OSError())
        n.mark(pool, lambda x: None, lambda c: (0,))
        self.assertEqual(len(pool), 1)


class WholeUpload(unittest.TestCase):
    def test_the_named_row_may_be_read_past_its_head(self):
        """the credit's spelling is not Shazam's, so the song's own words are not in the title"""
        old = E.SLIDE_WEAK
        E.SLIDE_WEAK = True
        try:
            for mark, want in ((None, None), (True, "weak")):
                run = E._SeekRun({"entries": [], "slide": {"title": "Bahaneh", "tkey": "bahaneh", "s": 1.0}})
                run._slide_read = lambda snap, v, *a: dict(a[-1])
                c = dict(CREDIT[6], _named_up=mark) if mark else dict(CREDIT[6])
                r = run.slide_rescore(c, {"core": 0.1, "fp": 0.55}, "clip", {"fp": [1]}, tempfile.mkdtemp(prefix="nu_"), 0)
                self.assertEqual(r and ("weak" if r["pending"].result(5).get("weak") else "?"), want)
                run.close()
        finally:
            E.SLIDE_WEAK = old


class Hunt(unittest.TestCase):
    """find_edit itself, searches, downloads and verify() stubbed (test_slots_add's hunt)"""

    @classmethod
    def setUpClass(cls):
        H.Hunt.setUpClass()

    def hunt(self, rows, on, credit, author, caption, song, artist, handle, seen=None):
        real, flag, sa, net = E.find_edit, E.NAMED_UPLOAD, (H.SONG, H.ART), (E._sc_api_search, E._cffi_get)

        def off(*a, **k):
            raise OSError("no network in this test")

        def fe(clip, _c, _a, s, a, lab, max_dl=14):
            sr = E._run_search
            E._run_search = lambda sp, *x, **k: (seen.append(sp) if seen is not None else None) or sr(sp, *x, **k)
            return real(clip, credit, author, s, a, lab, max_dl=max_dl, caption=caption, handle=handle)
        E.find_edit, E.NAMED_UPLOAD, H.SONG, H.ART = fe, on, song, artist
        E._sc_api_search = E._cffi_get = off            # curl's own sockets, which the stubbed hunt does not block
        try:
            return H.Hunt("hunt").hunt(rows, False)
        finally:
            E.find_edit, E.NAMED_UPLOAD, (H.SONG, H.ART), (E._sc_api_search, E._cffi_get) = real, flag, sa, net

    def pool(self, reel, rnd, n=60):
        rows = [row(rnd.choice(reel[7]) % i, i, rnd.choice(["soundcloud", "soundcloud", "youtube"]), plays=rnd.randint(1000, 10 ** 6))
                for i in range(n)]
        return rows + [dict(reel[6])]

    def test_the_upload_is_downloaded_and_the_count_stays(self):
        for reel in (CREDIT, PAIR, OWN):
            rnd, hit = random.Random(3), 0
            for _ in range(4):
                rows = self.pool(reel, rnd)
                (a, la, _r), (b, lb, _r) = [self.hunt(rows, on, *reel[:6]) for on in (False, True)]
                A, B = [u for _p, u in a], [u for _p, u in b]
                self.assertNotIn(reel[6]["url"], A)
                self.assertFalse([1 for st, _k in la if st == "named_upload"])
                if reel[6]["url"] in B:             # the stubbed search returns each row half the time
                    hit += 1
                    w = [k for st, k in la if st == "dl_wave1"][0]["n"], [k for st, k in lb if st == "dl_wave1"][0]["n"]
                    self.assertEqual(w[0], w[1])
                    cut = [sum(k["stripped"] for st, k in lg if st == "dl_main") for lg in (la, lb)]
                    self.assertLessEqual(cut[1], cut[0])        # no scored row is thrown away for it
                self.assertLessEqual(len(set(A) - set(B)), E.NAMED_UPLOAD_N)
            self.assertGreaterEqual(hit, 3, reel[0])

    def test_text_that_names_nothing_changes_nothing(self):
        rnd = random.Random(4)
        for credit, author, caption in (("original sound - page", "page", ""), ("Supernova", "x", "good day"), ("some page", "some.page", "#fyp"),
                                        ("Halo, Bounce, Thunder", "x", "time x slow x moves x thunder"), ("Time Moves Slow", "x", "Time Moves Slow")):
            rows, sa, sb = self.pool(OWN, rnd), [], []
            a = self.hunt(rows, False, credit, author, caption, "Time Moves Slow", "BADBADNOTGOOD", author, sa)
            b = self.hunt(rows, True, credit, author, caption, "Time Moves Slow", "BADBADNOTGOOD", author, sb)
            self.assertEqual(sorted(a[0]), sorted(b[0]), credit)
            self.assertEqual(sorted(map(str, sa)), sorted(map(str, sb)), credit)
            self.assertEqual([c["url"] for c in a[2]["ranked"]], [c["url"] for c in b[2]["ranked"]])


if __name__ == "__main__":
    unittest.main()
