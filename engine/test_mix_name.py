"""CRATE_MIX_NAME: the name of a DJ set never outvotes the song it is playing."""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crate_engine as E

SET = {"title": "HARDLOKERA| 1 aniversario", "artist": "Sofius", "offset_in_master": 759.781, "rate": 1.12}
SONG = {"title": "I Kissed a Girl", "artist": "Dj Nen & DJ Naz", "offset_in_master": 96.33, "rate": 1.0}


class MixName(unittest.TestCase):
    def setUp(self):
        self.was = E.MIX_NAME

    def tearDown(self):
        E.MIX_NAME = self.was

    def test_off_changes_nothing(self):
        E.MIX_NAME = False
        self.assertFalse(E._junk_id(SET))
        self.assertFalse(E._junk_id(SONG))

    def test_a_set_is_junk_and_a_song_is_not(self):
        E.MIX_NAME = True
        self.assertTrue(E._junk_id(SET))
        self.assertFalse(E._junk_id(SONG))

    def test_edges(self):
        E.MIX_NAME = True
        self.assertFalse(E._junk_id(dict(SET, offset_in_master=599.9)))
        self.assertTrue(E._junk_id(dict(SET, offset_in_master=600.0)))
        for v in (None, "", "x", -4.5):
            self.assertFalse(E._junk_id(dict(SET, offset_in_master=v)))
        self.assertFalse(E._junk_id({"title": "a"}))

    def test_the_vote_puts_a_set_below_any_song(self):
        """DhYihdtRAGD: the set at two rates against the song at one."""
        sets = [SET, dict(SET, rate=1.2, offset_in_master=759.776)]
        g = {"i kissed girl": [SONG], "hardlokera 1 aniversario": sets}
        key = lambda k: E._vote_key(k, g, [])
        E.MIX_NAME = False
        self.assertGreater(key("hardlokera 1 aniversario"), key("i kissed girl"))
        E.MIX_NAME = True
        self.assertLess(key("hardlokera 1 aniversario"), key("i kissed girl"))
        g["hardlokera 1 aniversario"] = sets + [dict(SET, rate=0.85, offset_in_master=40.0)]
        self.assertGreater(key("hardlokera 1 aniversario"), key("i kissed girl"))    # one real place: a song again

    def test_a_cover_mill_is_still_junk(self):
        E.MIX_NAME = True
        self.assertTrue(E._junk_id({"title": "Stay (Karaoke)", "offset_in_master": 10}))


if __name__ == "__main__":
    unittest.main()
