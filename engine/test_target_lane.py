"""Offline tests for CRATE_TARGET_LANE (lanes-2026-12-09): target_plan, lyric_keywords, lyric_plan,
target_rows and _TargetSearch's partial read. Titles, lengths and Shazam answers are the real ones
from reels DgtpyacpOlR (LV Sandals x Softcore), DgtiueRxjzt (Break The Rules hardstyle) and
DgeYUDgxsKk (STRUCT, McLaren voice-over). No network.
run: /usr/bin/python3 test_target_lane.py"""
import time
import unittest

import crate_engine as E


def row(title, dur, url=None, rank=1):
    return {"title": title, "duration": dur, "plays": 0, "source": "soundcloud", "uploader": "u",
            "url": url or "https://soundcloud.com/x/%d" % abs(hash(title)), "mashup_rank": rank}


LV_HEARD = [{"title": "LV Sandals", "artist": "EsDeeKid, fakemink & Rico Ace", "rate": 1.0, "n": 2},
            {"title": "Softcore (sped up)", "artist": "SpeedGod", "rate": 1.2},
            {"title": "Softcore (Remix)", "artist": "Levis Remix", "rate": 1.12}]
BTR_HEARD = [{"title": "Break the Rules (Hardstyle Remix)", "artist": "Teddy Specter", "rate": 1.12},
             {"title": "Break the Rules", "artist": "NICE KEED", "rate": 1.2}]


class Plan(unittest.TestCase):
    def test_two_songs_heard_search_both_orders_without_artists(self):
        p = E.target_plan("Softcore (Remix)", LV_HEARD, None, None, "slowed ~0.87x")
        self.assertEqual([q for q, _k, _n in p],
                         ["Softcore x LV Sandals", "LV Sandals x Softcore", "LV Sandals Softcore"])
        self.assertTrue(all(k == "pair" and n == ("sandals",) for _q, k, n in p))

    def test_posted_rival_alone_names_the_second_song(self):
        p = E.target_plan("Softcore (Remix)", [], {"title": "LV Sandals", "artist": "EsDeeKid"})
        self.assertEqual(p[0][0], "Softcore x LV Sandals")

    def test_style_word_from_a_heard_title_of_the_same_song(self):
        p = E.target_plan("Break the Rules", BTR_HEARD, None, None, "slowed ~0.81x")
        self.assertEqual([q for q, _k, _n in p],
                         ["Break the Rules hardstyle", "Break the Rules hardstyle slowed"])

    def test_a_lone_answer_is_not_a_second_song(self):
        h = [{"title": "Feel it", "artist": "x", "n": 1}]
        self.assertEqual(E.target_plan("Three (Slowed)", h), [])

    def test_shared_title_word_is_one_song_family(self):
        h = [{"title": "Teach Me How to Dougie", "artist": "Cali Swag District", "n": 3}]
        self.assertEqual(E.target_plan("Dougie Freestyle (feat. noli)", h), [])

    def test_one_song_heard_no_searches(self):
        h = [{"title": "Hot 'n' Cold", "artist": "Katy Perry"},
             {"title": "Hot N Cold (Sped Up) [Remix]", "artist": "Music Factory"}]
        self.assertEqual(E.target_plan("Hot 'n' Cold", h, None, None, "normal speed"), [])

    def test_dj_set_and_title_fragment_are_not_a_second_song(self):
        h = [{"title": "Sety 30_4 Presents", "artist": "DJ xXx19xXx", "n": 2}]
        self.assertEqual(E.target_plan("Hot 'n' Cold", h), [])
        h = [{"title": "Room", "artist": "John Slow", "n": 2}]
        self.assertEqual(E.target_plan("HIGHEST IN THE ROOM", h), [])
        h = [{"title": "HIGHEST IN THE ROOM", "artist": "Travis Scott", "n": 2}]
        self.assertEqual(E.target_plan("Room", h), [])

    def test_no_title_no_plan(self):
        self.assertEqual(E.target_plan("", LV_HEARD), [])


class Keywords(unittest.TestCase):
    def test_names_beat_common_words(self):
        t = ("Designed by Gordon Murray, the McLaren F1 held the record for the fastest production "
             "car in the world for seven years. The McLaren F1 is still the fastest car.")
        self.assertEqual(E.lyric_keywords(t, E._tgt_words("Struct")), ["mclaren", "f1"])

    def test_title_words_and_stopwords_never_count(self):
        kw = E.lyric_keywords("I'm the highest in the room. Hope I make it out of here.",
                              {"highest", "room"})
        self.assertNotIn("highest", kw)
        self.assertNotIn("room", kw)

    def test_lyric_plan(self):
        self.assertEqual([q for q, _k, _n in E.lyric_plan("Struct", ["mclaren", "f1"])],
                         ["mclaren Struct", "mclaren f1 Struct"])
        self.assertEqual(E.lyric_plan("Struct", []), [])


class Rows(unittest.TestCase):
    def test_pair_row_needs_both_songs_and_length_orders(self):
        found = [(row("LV Sandals X Softcore (full version)", 105.9, rank=1), "pair", ("sandals",), 1),
                 (row("lv sandals x softcore", 23.73, rank=7), "pair", ("sandals",), 7),
                 (row("Softcore x Bad Chick", 23.0, rank=2), "pair", ("sandals",), 2),
                 (row("LV Sandals x House Of Balloons", 187.7, rank=3), "pair", ("sandals",), 3)]
        out, _why = E.target_rows(found, [], set(), 12.0, {"softcore"})
        self.assertEqual([r["title"] for r in out],
                         ["lv sandals x softcore", "LV Sandals X Softcore (full version)"])
        self.assertTrue(all(r["recall_why"] == "target:pair" and r["mashup_new"] for r in out))

    def test_style_row_needs_the_style_word(self):
        found = [(row("Break The Rules (Hardstyle Slowed)", 30.8), "style", ("hardstyle",), 8),
                 (row("Break The Rules (Slowed)", 30.0), "style", ("hardstyle",), 1)]
        out, _why = E.target_rows(found, [], set(), 11.4, {"break", "rules"})
        self.assertEqual([r["title"] for r in out], ["Break The Rules (Hardstyle Slowed)"])

    def test_lyric_row_needs_the_song_too(self):
        found = [(row("Mclaren F1 ( tok Hypernox)", 62.4), "lyric", ("mclaren", "f1"), 1),
                 (row("STRUCT x McLaren edit audio", 15.0), "lyric", ("mclaren", "f1"), 5)]
        out, _why = E.target_rows(found, [], set(), 15.8, {"struct"})
        self.assertEqual([r["title"] for r in out], ["STRUCT x McLaren edit audio"])

    def test_a_row_the_hunt_scored_is_left_alone(self):
        p = row("lv sandals x softcore", 23.73, url="https://soundcloud.com/d/lv")
        p["_done"] = True
        out, _why = E.target_rows([(dict(p), "pair", ("sandals",), 1)], [p], set(), 12.0, {"softcore"})
        self.assertEqual(out, [])

    def test_short_and_compilation_rows_are_dropped(self):
        found = [(row("lv sandals x softcore", 5.0), "pair", ("sandals",), 1),
                 (row("lv sandals x softcore megamix 2025", 30.0), "pair", ("sandals",), 1)]
        out, _why = E.target_rows(found, [], set(), 12.0, {"softcore"})
        self.assertEqual(out, [])


class Search(unittest.TestCase):
    def setUp(self):
        self._a, self._b, self._w = E._sc_api_search, E._sc_api_search_short, E.TARGET_SEARCH_WAIT

    def tearDown(self):
        E._sc_api_search, E._sc_api_search_short, E.TARGET_SEARCH_WAIT = self._a, self._b, self._w

    def test_partial_read_never_waits_past_the_cap(self):
        def slow(q, *a, **k):
            time.sleep(1.5)
            return [row("late", 20.0)]

        def fast(q, *a, **k):
            return [dict(row("lv sandals x softcore", 23.73), mashup_rank=7)]
        E._sc_api_search, E._sc_api_search_short, E.TARGET_SEARCH_WAIT = slow, fast, 0.3
        s = E._TargetSearch([("LV Sandals x Softcore", "pair", ("sandals",))])
        t = time.time()
        found, per, _w = s.found()
        self.assertLess(time.time() - t, 1.2)
        self.assertEqual([f[0]["title"] for f in found], ["lv sandals x softcore"])
        self.assertEqual(found[0][3], 7)            # short-filter rank, tag 0

    def test_no_plan_no_work(self):
        s = E._TargetSearch([])
        self.assertEqual(s.found()[0], [])


if __name__ == "__main__":
    unittest.main()
