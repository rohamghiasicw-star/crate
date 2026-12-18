"""CRATE_HEARD_LINE (heard-1218): the heard line, its queries, its rows and the lone pair. Offline, no
network: whisper segments are the base.en tokens the Mac read off Roham's reels on 2026-12-18.
  /usr/bin/python3 test_heard1218.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crate_engine as E


def segs(toks):
    return [{"text": "".join(t for t, _p in toks), "tokens": [{"text": t, "p": p} for t, p in toks]}]


TIGER = segs([(" You", 0.67), (" cannot", 0.76), (" reason", 0.43), (" with", 0.96), (" a", 0.95), (" tiger", 0.88),
              (" when", 0.64), (" your", 0.92), (" head", 0.97), (" is", 0.99), (" in", 0.97), (" its", 0.69),
              (" mouth", 0.53), ("!", 0.47)])
SKI = segs([(" You", 0.36), ("'re", 0.94), (" like", 0.98), (" me", 0.98), (".", 0.25), (" You", 0.97), (" also", 0.95),
            (" see", 0.74), ("...", 0.33), (" beyond", 0.46), (" the", 0.99), (" limit", 0.97), (".", 0.86)])
WINGS = segs([(" That", 0.65), (" case", 0.78), (".", 0.22), (" I", 0.94), (" want", 0.96), (" wings", 0.94), (".", 0.89)])
CHANEL = segs([(" Trevor", 0.04), (".", 0.14), (" Yes", 0.9), (" Mad", 0.34), ("am", 0.99), ("?", 0.6), (" This", 0.01),
               (" is", 0.41), (" Chan", 0.44), ("el", 0.98), (".", 0.77), (" Chan", 0.7), ("el", 1.0), ("?", 0.85)])
MUSIC = segs([(" ♪", 0.5), ("♪", 0.6)])


class Line(unittest.TestCase):
    def test_flag_default_off(self):
        self.assertFalse(E._speed_flag("CRATE_HEARD_LINE_UNSET_FOR_TEST", False))
        if os.environ.get("CRATE_HEARD_LINE") is None:
            self.assertFalse(E.HEARD_LINE)

    def test_tiger(self):
        p = E.heard_plan(TIGER, "WE ON GO")
        self.assertEqual(p["line"], "you cannot reason with a tiger when your head")
        self.assertEqual(p["gram"], "cannot reason with a tiger")
        self.assertEqual(p["opening"], "you cannot reason with a tiger when your head is in its mouth")
        self.assertEqual(E.heard_queries(p, "WE ON GO"), [
            ("you cannot reason with a tiger when your head we on go", "line_song"),
            ("you cannot reason with a tiger when your head", "line"),
            ("cannot reason with a tiger we on go", "gram_song")])

    def test_ski_keeps_the_whole_short_line(self):
        p = E.heard_plan(SKI, "ski slopes")
        self.assertEqual(p["line"], "you're like me you also see beyond the limit")
        self.assertEqual(p["words"], ["see", "beyond", "limit"])
        self.assertEqual(p["gram"], "see beyond the limit")

    def test_wings(self):
        p = E.heard_plan(WINGS, "addiction")
        self.assertEqual(p["line"], "that case i want wings")
        self.assertEqual(p["gram"], "case i want wings")

    def test_unsure_words_break_the_line(self):
        self.assertIsNone(E.heard_plan(CHANEL, "Hans Kazan (Remix)"))      # "Trevor" 0.04, "This" 0.01

    def test_no_words(self):
        self.assertIsNone(E.heard_plan(MUSIC, "Edge of Everything"))
        self.assertIsNone(E.heard_plan([], "x"))
        self.assertEqual(E.heard_queries(None, "x"), [])

    def test_title_words_are_not_content(self):
        s = segs([(" Golden", 0.9), (" brown", 0.9), (" oh", 0.9), (" golden", 0.9), (" brown", 0.9), (" baby", 0.9),
                  (".", 0.9)])
        self.assertIsNone(E.heard_plan(s, "Golden Brown"))                # the title and stopwords only

    def test_base_song_lyrics_are_not_a_line(self):
        s = segs([(" Lays", 0.9), (" me", 0.9), (" down", 0.9), (" with", 0.9), (" my", 0.9), (" mind", 0.9),
                  (" she", 0.9), (" runs", 0.9), (".", 0.9)])
        self.assertIsNotNone(E.heard_plan(s, "Golden Brown"))
        lyr = "Golden brown, texture like sun\nLays me down, with my mind she runs\nThroughout the night"
        self.assertIsNone(E.heard_plan(s, "Golden Brown", lyrics=lyr))

    def test_numbers_and_brackets(self):
        s = segs([(" We", 0.9), ("'re", 0.9), (" going", 0.9), (" to", 0.9), (" eat", 0.9), (" 8", 0.9), (",", 0.9),
                  ("000", 0.9), (" calories", 0.9), (" a", 0.9), (" day", 0.9), (".", 0.9), (" [", 0.9),
                  ("MUSIC", 0.9), ("]", 0.9)])
        p = E.heard_plan(s, "Killer")
        self.assertEqual(p["line"], "we're going to eat 8000 calories a day")
        self.assertNotIn("8000", p["words"])
        self.assertNotIn("music", " ".join(p["words"]))


class Fold(unittest.TestCase):
    def test_fold(self):
        self.assertEqual(E._heard_toks("You Can Not Reason"), ["you", "cannot", "reason"])
        self.assertEqual(E._heard_toks("You can’t reason"), ["you", "cannot", "reason"])
        self.assertEqual(E._heard_toks("Ur like me. U also see"), ["your", "like", "me", "you", "also", "see"])
        self.assertEqual(E._heard_toks("You're like me"), ["your", "like", "me"])
        self.assertEqual(E._heard_toks("eat 8,000 calories, three times"), ["eat", "8000", "calories", "3", "times"])

    def test_has_and_run(self):
        self.assertTrue(E._heard_has("see", {"seen"}))
        self.assertTrue(E._heard_has("limit", {"limits"}))
        self.assertFalse(E._heard_has("see", {"seventeen"}))
        self.assertEqual(E._heard_run(E._heard_toks("you're like me you also see"), E._heard_toks("You are like me")), 2)

    def test_youtube_identity(self):
        self.assertEqual(E._heard_url("https://www.youtube.com/watch?v=YBFb-CePm14"), "youtube:YBFb-CePm14")
        self.assertEqual(E._heard_url("https://youtu.be/YBFb-CePm14"), "youtube:YBFb-CePm14")
        self.assertNotEqual(E._heard_url("https://www.youtube.com/watch?v=aaaaaaaa"),
                            E._heard_url("https://www.youtube.com/watch?v=bbbbbbbb"))
        self.assertEqual(E._heard_url("https://m.soundcloud.com/a/b?in=x"), "https://soundcloud.com/a/b")


def row(title, url, src="soundcloud", d=20.0, up=""):
    return {"title": title, "url": url, "source": src, "duration": d, "uploader": up}


class Rows(unittest.TestCase):
    PLAN = {"line": "you cannot reason with a tiger when your head", "words": ["cannot", "reason", "tiger", "head"]}

    def test_no_song_name_needed_and_order(self):
        found = [
            (row("WE ON GO slowed", "https://soundcloud.com/a/we-on-go-slowed"), "line_song", 0, 1),
            (row("you cannot reason with a tiger when your head is in its mouth", "https://soundcloud.com/b/tiger"),
             "line", 0, 1),
            (row("\"You Can Not Reason With a Tiger When Your Head Is In It's Mouth\" x WE ON GO - BIA",
                 "https://www.youtube.com/watch?v=YBFb-CePm14", "youtube", 174.0), "line_song", 2, 3),
            (row("Kol Nidre sermon", "https://soundcloud.com/c/sermon"), "line", 1, 2),
            (row("BIA - WE ON GO (Official Video)", "https://www.youtube.com/watch?v=zzzzzzzz", "youtube", 180.0),
             "line_song", 2, 1),
        ]
        rows, why = E.heard_rows(found, [], set(), 9.2, self.PLAN, "WE ON GO")
        urls = [r["url"] for r in rows]
        self.assertEqual(urls[0], "https://www.youtube.com/watch?v=YBFb-CePm14")     # heard words AND song
        self.assertEqual(urls[1], "https://soundcloud.com/b/tiger")                    # heard words only
        self.assertNotIn("https://soundcloud.com/c/sermon", urls)                      # no evidence at all
        self.assertTrue(all(r["recall_why"].startswith("heard:") and r["heard_lane"] for r in rows))
        self.assertTrue(all(r.get("mashup_new") for r in rows))
        self.assertIn("heard:4", why)

    def test_one_word_plus_song_ranks_below_the_line(self):
        plan = {"line": "that case i want wings", "words": ["case", "wings"]}
        found = [(row("Turkish Wings: Your New Grilling Addiction", "https://www.youtube.com/watch?v=RG68hYNrgQk",
                      "youtube", 120.0), "line_song", 2, 1),
                 (row("In that case, I want wings", "https://soundcloud.com/c20l/in-that-case-i-want-wings"),
                  "line_song", 0, 4)]
        rows, _ = E.heard_rows(found, [], set(), 15.0, plan, "addiction")
        self.assertEqual(rows[0]["url"], "https://soundcloud.com/c20l/in-that-case-i-want-wings")

    def test_caps_youtube_and_skip(self):
        found = [(row("tiger head %d" % i, "https://www.youtube.com/watch?v=vid%05d" % i, "youtube", 30.0), "line", 2, i)
                 for i in range(6)]
        found += [(row("reason with a tiger %d" % i, "https://soundcloud.com/x/t%d" % i), "line", 0, i) for i in range(6)]
        rows, _ = E.heard_rows(found, [], set(), 10.0, self.PLAN, "WE ON GO")
        self.assertEqual(len(rows), E.HEARD_DL)
        self.assertLessEqual(sum(1 for r in rows if r["source"] == "youtube"), E.HEARD_DL_YT)
        pool_row = dict(row("tiger head 0", "https://www.youtube.com/watch?v=vid00000", "youtube", 30.0), _done=True)
        rows2, _ = E.heard_rows(found, [pool_row], set(), 10.0, self.PLAN, "WE ON GO")
        self.assertNotIn("https://www.youtube.com/watch?v=vid00000", [r["url"] for r in rows2])
        rows3, _ = E.heard_rows(found, [], set(), 10.0, self.PLAN, "WE ON GO", cap_h=1)
        self.assertEqual(len(rows3), 1)

    def test_existing_pool_row_is_reused(self):
        p = row("you cannot reason with a tiger", "https://soundcloud.com/b/tiger")
        rows, _ = E.heard_rows([(dict(p), "line", 0, 1)], [p], set(), 9.0, self.PLAN, "WE ON GO")
        self.assertIs(rows[0], p)
        rows, _ = E.heard_rows([(dict(p), "line", 0, 1)], [p], {id(p)}, 9.0, self.PLAN, "WE ON GO")
        self.assertEqual(rows, [])

    def test_compilation_and_length(self):
        found = [(row("tiger mix 1 hour", "https://soundcloud.com/x/mix", d=3600.0), "line", 0, 1),
                 (row("tiger", "https://soundcloud.com/x/short", d=4.0), "line", 0, 2)]
        self.assertEqual(E.heard_rows(found, [], set(), 9.0, self.PLAN, "WE ON GO")[0], [])

    def test_pair_rows_skip_the_title_filter(self):
        found = [(row("random upload", "https://soundcloud.com/x/r1"), "pair", 0, 1),
                 (row("edge of everything x golden brown", "https://soundcloud.com/x/r2"), "pair", 1, 5)]
        rows, why = E.heard_rows(found, [], set(), 12.0, None, "Edge of Everything", pair_title="Golden Brown")
        self.assertEqual([r["url"] for r in rows], ["https://soundcloud.com/x/r2", "https://soundcloud.com/x/r1"])
        self.assertTrue(all(r["recall_why"] == "heard:pair" for r in rows))


class LonePair(unittest.TestCase):
    def h(self, title, artist, rate, fskew, n=1):
        return {"title": title, "artist": artist, "rate": rate, "fskew": fskew, "n": n}

    def test_golden_brown(self):
        heard = [self.h("lightning bolt", "Luke Chandler", 1.0, 0.0003),
                 self.h("Golden Brown", "The Stranglers", 1.2, -0.0292),
                 self.h("Edge of Everything", "Duy Tu", 1.12, 0.0081, 4),
                 self.h("FANTAZY WAR", "SLOWEDS", 0.85, -0.0076, 3),
                 self.h("The Stranglers Best Part (Looped Slowed + Ultra Reverb)", "Disturbed Mind", 0.9, -0.0489),
                 self.h("DREAMING", "443RAVES", 0.77, -0.0492)]
        t, why = E.lone_pair_pick(heard, "Edge of Everything", {"title": "lightning bolt"}, None, "Duy Tu")
        self.assertEqual(t, "Golden Brown")
        self.assertIn("fam:2", why)

    def test_n2_and_rival_are_not_lone(self):
        heard = [self.h("Base Song", "A", 1.0, 0.0, 3), self.h("Other", "B", 1.0, 0.0, 2), self.h("Rival", "C", 1.0, 0.0)]
        self.assertIsNone(E.lone_pair_pick(heard, "Base Song", {"title": "Rival"}, None, "A")[0])

    def test_tempo_and_noise(self):
        base = [self.h("Base Song", "A", 1.12, 0.008, 3)]
        self.assertEqual(E.lone_pair_pick(base + [self.h("Voice Line Sound", "B", 1.12, 0.01)], "Base Song")[0],
                         "Voice Line Sound")
        self.assertIsNone(E.lone_pair_pick(base + [self.h("Far Away Song", "B", 0.8, 0.0)], "Base Song")[0])
        noisy = base + [self.h("Song %s" % c, "X%s" % c, 1.12, 0.008) for c in "abcde"]
        self.assertIsNone(E.lone_pair_pick(noisy, "Base Song")[0])

    def test_same_song_other_spelling_or_artist_upload(self):
        self.assertIsNone(E.lone_pair_pick([self.h("STRUCT (Slowed)", "X", 1.12, 0.0, 2),
                                            self.h("STRICT", "Y", 1.12, 0.0)], "STRUCT (Slowed)")[0])
        self.assertIsNone(E.lone_pair_pick([self.h("Jealous", "Nick Jonas", 0.9, 0.0, 6),
                                            self.h("Nick Jonas on my Wrist", "Z", 0.9, 0.0)], "Jealous")[0])


class Speaker(unittest.TestCase):
    PLAN = {"line": "you cannot reason with a tiger when your head", "words": ["cannot", "reason", "tiger", "head"],
            "opening": "you cannot reason with a tiger when your head is in its mouth", "p": 0.82}

    def r(self, t, up):
        return {"title": t, "uploader": up, "url": "https://x/" + up}

    def test_darkest_hour(self):
        rows = [self.r("\u201cYou Cannot Make a Deal With a Tiger!\u201d (Famous Scene) | Darkest Hour", "Popcorn Picks"),
                self.r("Darkest Hour | Clip | Reason With a Tiger", "Universal Pictures"),
                self.r("Darkest Hour Movie Clip - Reason with a Tiger (2017)", "Rotten Tomatoes"),
                self.r("BIA - WE ON GO (Churchill / Darkest Hour Intro) [Lyrics]", "pinkmusic"),
                self.r("\"You Can Not Reason With a Tiger When Your Head Is In It's Mouth\" x WE ON GO - BIA", "Bezimeni"),
                self.r("you cannot reason a tiger | Smudge AU", "Smudge_WC"),
                self.r("DARKEST HOUR - 'You Cannot Reason with a Tiger' Clip", "Focus Features"),
                self.r("You can not reason with a tiger when your head is in his mouth #Junglebook", "Itsall")]
        name, why = E.heard_speaker(rows, self.PLAN, "WE ON GO", "BIA")
        self.assertEqual(name, "Darkest Hour")

    def test_a_sung_line_names_nobody(self):
        plan = {"line": "maybe i'm bad at you tonight", "words": ["maybe", "bad", "tonight"], "names": [],
                "opening": "maybe i'm bad at you tonight"}
        rows = [self.r("Animals - Maroon 5 (slowed + reverb)", "a"), self.r("Maroon 5 - Animals (Lyrics)", "b"),
                self.r("Animals Maroon 5 sped up", "c"), self.r("Tonight Show Maybe", "d")]
        name, why = E.heard_speaker(rows, plan, "Animals", "Martin Garrix")
        self.assertIsNone(name)
        self.assertIn("the song's", why)

    def test_names_whisper_capitalised_can_be_the_speaker(self):
        s = segs([(" Designed", 0.97), (" by", 0.97), (" Gordon", 0.97), (" Murray", 0.97), (",", 0.9), (" the", 0.97),
                  (" McLaren", 0.97), (" F1", 0.97), (" held", 0.97), (" the", 0.97), (" record", 0.97), (".", 0.9)])
        plan = E.heard_plan(s, "Alma Oscura")
        self.assertEqual(plan["names"], ["gordon", "mclaren", "murray"])
        rows = [self.r("Gordon Murray on the McLaren F1 record", "a"), self.r("Why the McLaren F1 is still the king", "b"),
                self.r("McLaren F1 top speed record run", "c"), self.r("Gordon Murray T.50 vs McLaren F1", "d")]
        self.assertEqual(E.heard_speaker(rows, plan, "Alma Oscura", "X")[0], "McLaren")

    def test_sung_runs_wait_for_lrclib(self):
        s = segs([(" \u266a", 0.5), (" Please", 0.9), (" stop", 0.9), (" holding", 0.9), (" your", 0.9), (" breath", 0.9),
                  (" \u266a", 0.5)])
        self.assertIsNone(E.heard_plan(s, "Struggle"))                 # sung, no lyrics to tell it apart
        p = E.heard_plan(s, "Struggle", lyrics="")                     # LRCLIB: instrumental
        self.assertEqual(p["line"], "please stop holding your breath")
        self.assertFalse(p["spoken"])

    def test_one_uploader_or_far_from_the_quote_is_not_a_name(self):
        rows = [self.r("ILUKA - Wings", "ILUKA"), self.r("ILUKA - Wings (Official Audio)", "ILUKA"),
                self.r("I tried Hugh Jackman's Wolverine Diet", "A"), self.r("Hugh Jackman's SECRET Workout", "B")]
        plan = {"line": "that case i want wings", "words": ["case", "wings"], "opening": "that case i want wings"}
        self.assertIsNone(E.heard_speaker(rows, plan, "addiction", "LONOWN")[0])

    def test_single_word_needs_three_uploaders(self):
        plan = {"line": "you're like me you also see beyond the limit", "words": ["see", "beyond", "limit"],
                "opening": "you're like me you also see beyond the limit"}
        rows = [self.r("Son Goku - Beyond Every Limit", "a"), self.r("Goku x Frieza edit", "b")]
        self.assertIsNone(E.heard_speaker(rows, plan, "ski slopes", "Lex Amarni")[0])
        rows.append(self.r("Ultra Instinct Goku quotes", "c"))
        self.assertEqual(E.heard_speaker(rows, plan, "ski slopes", "Lex Amarni")[0], "Goku")

    def test_speaker_rows_skip_the_filter(self):
        found = [(row("random", "https://soundcloud.com/x/s1"), "speaker", 0, 1),
                 (row("Darkest Hour x WE ON GO", "https://soundcloud.com/x/s2"), "speaker", 1, 3),
                 (row("darkest hour we on go edit", "https://www.youtube.com/watch?v=sss11111", "youtube"), "speaker", 2, 1),
                 (row("darkest hour we on go 2", "https://www.youtube.com/watch?v=sss22222", "youtube"), "speaker", 2, 2)]
        rows, why = E.heard_rows(found, [], set(), 9.0, self.PLAN, "WE ON GO", speaker="Darkest Hour")
        urls = [r["url"] for r in rows]
        self.assertEqual(len(rows), E.HEARD_SPK_DL)
        self.assertIn("https://soundcloud.com/x/s2", urls)
        self.assertLessEqual(sum(1 for u in urls if "youtube" in u), E.HEARD_GROUP_YT["speaker"])
        self.assertTrue(all(r["recall_why"] == "heard:speaker" for r in rows))


class HeardNote(unittest.TestCase):
    def test_skew_only_with_the_flag(self):
        lst = []
        tok = E._HEARD.set(lst)
        try:
            was = E.HEARD_LINE
            E.HEARD_LINE = False
            E._heard_note({"title": "T", "artist": "A", "freqskew": 0.01}, (0.0, 1.12))
            E.HEARD_LINE = True
            E._heard_note({"title": "T", "artist": "A", "freqskew": 0.01}, (0.0, 1.12))
        finally:
            E.HEARD_LINE = was
            E._HEARD.reset(tok)
        self.assertNotIn("fskew", lst[0])
        self.assertEqual(lst[1]["fskew"], 0.01)


if __name__ == "__main__":
    unittest.main(verbosity=1)
