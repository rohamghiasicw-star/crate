"""Offline tests for CRATE_CAPTION_TRACK (house-1224): "Artist - Title" out of a caption, only when Shazam and every
other claim are silent. No network.   python3 test_caption_track.py"""
import inspect
import os
import tempfile
import unittest

os.environ.setdefault("CRATE_DATA_DIR", tempfile.mkdtemp(prefix="caption_track_"))
import server as S


class Caption(unittest.TestCase):
    def test_the_shapes_house_pages_use(self):
        for cap, want in (("ana ray, joe low- way out (unreleased) @ the docks #housemusic #techhouse", "ana ray, joe low - way out"),
                          ("KOVAL - Night Bus (Unreleased) #house #dj", "KOVAL - Night Bus"),
                          ("Track ID // Night Bus - Koval (Unreleased) #rave", "Night Bus - Koval"),
                          ("ID drop: Koval - Night Bus #housemusic", "Koval - Night Bus"),
                          ("The crowd loves it Track ID: @Koval - Night Bus (Techno Mix)", "Koval - Night Bus (Techno Mix)"),
                          ("\U0001F525 Koval - Night Bus #newmusic #unreleasedmusic @Koval", "Koval - Night Bus"),
                          ("What a night!\nKoval \u2013 Night Bus [FREE DL]\n#ukg", "Koval \u2013 Night Bus".replace("\u2013", "-")),
                          ("Koval & Ana Ray - Night Bus (Tomas Remix) out now on Docks", "Koval & Ana Ray - Night Bus (Tomas Remix)")):
            self.assertEqual(S._caption_track(cap), want, cap)

    def test_what_names_no_track(self):
        for cap in ("", None, "ur LYING #cooking #recipe", "They do this everytime", "New tune out now! #ukg #housemusic",
                    "Koval - Night Bus",                                     # no music word: could be anything
                    "Media - Formula One / Edit - some.one #edit #remix", "Edit - some.one #techno", "3 - 2 what a game #rave",
                    "well-known DJ set #techhouse", "Best night ever \U0001F64C - #rave",
                    "Doors open at nine and the first act is on at ten so do not be late - see you all there #rave"):
            self.assertIsNone(S._caption_track(cap), cap)

    def test_off_by_default_and_only_on_a_silent_scan(self):
        self.assertFalse(S.CAPTION_TRACK)
        src = inspect.getsource(S)
        at = src.rindex("_ct = _caption_track(")
        cond = src[src.rindex("if CAPTION_TRACK", 0, at):at]
        for part in ("not fp", "not base_title", "_claim_from"):
            self.assertIn(part, cond)
        self.assertEqual(src.count("_caption_track("), 3)            # the function, this call and _lone_answer's
        self.assertEqual(S._parse_named_song(S._caption_track("KOVAL - Night Bus (Unreleased) #house")), ("KOVAL", "Night Bus"))


class SaidName(unittest.TestCase):
    """Two songs at 1.0x: the one the reel names, not the one the first window caught."""

    def setUp(self):
        self.a = {"title": "Slow Fade", "artist": "Ana Ray", "at": 0, "offset": 0, "rate": 1.0, "edit_label": "as posted", "key": "1"}
        self.b = {"title": "Night Bus (Extended)", "artist": "KOVAL", "at": 6, "offset": 6, "rate": 1.0, "edit_label": "as posted", "key": "2"}
        self.fp = dict(self.a, probes=9, songs=[self.a, self.b], multi=True)
        self.hits = [{"title": h["title"], "off": o, "rate": 1.0} for h, o in ((self.a, 0), (self.a, 18), (self.b, 6), (self.b, 12))]

    def pick(self, desc=None, hits=None, texts=(), **src):
        return S._said_pick(self.fp, self.hits if hits is None else hits, dict(src, desc=desc), list(texts))

    def test_the_caption_a_comment_or_the_credit_names_the_second(self):
        for kw in ({"desc": "KOVAL drops Night Bus #rave"}, {"desc": "#nightbus"}, {"texts": ["Koval - Night Bus"]},
                   {"credit_title": "Night Bus", "credit_author": "KOVAL", "is_original": False}):
            got = self.pick(**kw)
            self.assertEqual((got["title"], got["artist"], got["offset"], got["probes"]), ("Night Bus (Extended)", "KOVAL", 6, 9), kw)
            self.assertEqual([h["title"] for h in got["songs"]], ["Night Bus (Extended)", "Slow Fade"])
        self.assertEqual(self.fp["title"], "Slow Fade")

    def test_the_first_one_stays(self):
        one = [h for h in self.hits if not (h["title"] == self.b["title"] and h["off"] == 12)]
        for kw in ({}, {"desc": "what a night #rave"}, {"desc": "Slow Fade into Night Bus"}, {"desc": "Night Bus", "hits": one},
                   {"desc": "Night Bus", "hits": []}, {"credit_title": "Night Bus", "credit_author": "x", "is_original": True}):
            self.assertIsNone(self.pick(**kw), kw)
        self.fp["songs"] = [self.a]
        self.assertIsNone(self.pick(desc="Night Bus"))


class Lone(unittest.TestCase):
    """A name that rests on one off-speed answer gives way to a caption that names another track."""

    def test_one_answer_off_the_clip_s_speed(self):
        h = lambda t, off, rate, ts: {"title": t, "off": off, "rate": rate, "ts": ts}
        fp = {"title": "Some Dance 1"}
        self.assertTrue(S._lone_answer(fp, [h("Some Dance 1", 38.1, 1.08, 0.024)]))
        self.assertTrue(S._lone_answer(fp, [h("Some Dance 1", 0, 1.0, -0.0257), h("Other", 6, 1.0, 0.0)]))
        for hits in ([h("Some Dance 1", 0, 1.0, 0.0005)], [h("Some Dance 1", 0, 1.0, None)], [], None,
                     [h("Some Dance 1", 0, 1.0, 0.03), h("Some Dance 1", 6, 1.0, 0.03)], [h("Other", 0, 1.0, 0.03)]):
            self.assertFalse(S._lone_answer(fp, hits), hits)
        self.assertFalse(S._lone_answer(None, []))

    def test_skews_that_disagree(self):
        """the five wrong names of the test box, and right ones: a key-locked deck needs a second answer"""
        h = lambda ts, fs, off=0, rate=1.0: {"title": "Song", "off": off, "rate": rate, "ts": ts, "fs": fs}
        fp = {"title": "Song"}
        for ts, fs, lone, off_key in ((-0.0073, 0.0012, True, True), (0.0164, 0.0182, True, False), (0.0160, -0.0009, True, True),
                                      (-0.0257, -0.0001, True, True), (0.0240, 0.0191, True, True), (-0.0037, 0.0052, True, True),
                                      (0.0236, 0.0241, True, False), (-0.0005, 0.0, False, False), (0.0, None, False, False)):
            self.assertEqual((S._lone_answer(fp, [h(ts, fs)]), S._lone_answer(fp, [h(ts, fs)], True)), (lone, off_key), (ts, fs))
        self.assertFalse(S._lone_answer(fp, [h(0.0166, -0.0001), h(0.0153, 0.0008, 6)], True))

    def test_an_upload_that_is_the_recording_keeps_the_name(self):
        r = {"title": "Koval - Night Bus (slowed)", "core": 1.0, "fp": 0.80}
        self.assertTrue(S._lone_backed([r], "Night Bus (Extended Mix)"))
        for bad in (dict(r, fp=0.60), dict(r, core=0.9), dict(r, title="Rain"), {}, dict(r, fp=None)):
            self.assertFalse(S._lone_backed([bad], "Night Bus"))
        self.assertFalse(S._lone_backed([r], "") or S._lone_backed(None, "Night Bus"))

    def test_the_reel_says_the_name(self):
        self.assertTrue(S._said("Water", [None, "big remix of the viral one #somebodywater"]))
        self.assertTrue(S._said("Night Bus (Ana Mix)", ["what a tune", "night bus!!"]))
        for t, texts in (("Night Bus", ["bus at night"]), ("666", ["666"]), ("", ["x"]), ("Night Bus", []), ("Night Bus", None)):
            self.assertFalse(S._said(t, texts), t)

    def test_both_switches_are_off_by_default(self):
        self.assertFalse(S.LONE_NAME or S.CAPTION_TRACK or S.SAID_NAME)
        src = inspect.getsource(S)
        self.assertIn('_lone = bool((LONE_NAME or CAPTION_TRACK) and fp and', src)
        self.assertEqual(src.count('res["lone_answer"]'), 1)

    def test_a_caption_that_agrees_changes_nothing(self):
        self.assertTrue(S._same_words("Koval - Night Bus", "Night Bus (Extended Mix)"))
        self.assertFalse(S._same_words("Koval - Heaven", "Some Dance 1"))


if __name__ == "__main__":
    unittest.main()
