"""CRATE_MASH_POP (mashpop-1224, Thursday 24 December 2026): the partner song most uploaders share gets reads of its own,
beside the mashup lane's three. The grouping, the picks, when a read counts, and the whole hunt with the switch off and on:
nothing the hunt downloads or reads without it goes missing. No network.   python3 test_mash_pop.py [number of pools]"""
import collections
import os
import random
import sys
import tempfile
import unittest
import zlib

_N = sys.argv.pop(1) if len(sys.argv) > 1 and sys.argv[1].isdigit() else "10"
import crate_engine as E  # noqa: E402
import test_pairs_add as P  # noqa: E402
import test_slots_add as T  # noqa: E402

SONG, ART = {"just", "dream"}, ["nelly"]


def row(title, plays=1000, dur=100.0, who=None, n=[0]):
    n[0] += 1
    return {"title": title, "plays": plays, "duration": dur, "uploader": who or "u%d" % n[0], "source": "soundcloud",
            "url": "https://soundcloud.com/a/t%d" % n[0]}


class Pick(unittest.TestCase):
    def test_partner_words(self):
        for t, w in (("Overboard x Just a dream", {"overboard"}), ("Just A Dream (Taz Remix) x Overboard - Justin Bieber",
                                                                  {"overboard", "justin", "bieber"}),
                     ("Nelly - Just a dream \u00d7 Faded (slowed + reverb)", {"faded"}), ("just a dream x tiktok version", set()),
                     ("Just a dream (prod. smoke x fire)", set())):
            self.assertEqual(set(E._mash_partner(t, SONG, ART)), w, t)

    def test_groups_count_uploaders_not_uploads(self):
        rows = [row("Overboard x Just a dream", 100) for _ in range(5)] + [row("Faded x Just a dream", 100, who="one") for _ in range(9)]
        rows.append(row("Just a dream x Overboard justin bieber", 100))
        g = E.mash_pop_groups(rows, SONG, ART)
        self.assertEqual([set(g[0][0]), len(g[0][2])], [{"overboard"}, 6])
        self.assertEqual(set(g[1][0]), {"faded"})

    def test_a_long_loop_is_a_pair_and_a_set_is_not(self):
        g = E.mash_pop_groups([row("Overboard x Just a dream", 9, 604.0), row("Faded x Just a dream mix", 10 ** 6, 604.0),
                               row("Stay x Just a dream", 10 ** 6, 1200.0)], SONG, ART)
        self.assertEqual([set(x[0]) for x in g], [{"overboard"}])

    def test_picks_skip_the_same_file_and_todays_three(self):
        a, b, c, d = row("Overboard x Just a dream", 900, 214.0), row("overboard x just a dream", 800, 214.3), \
            row("Overboard x just a dream", 700, 140.0), row("Faded x Just a dream", 10, 90.0)
        g = E.mash_pop_groups([a, b, c, d], SONG, ART)
        self.assertEqual([x[0]["url"] for x in E.mash_pop_picks(g)], [a["url"], c["url"], d["url"]])
        self.assertEqual([x[0]["url"] for x in E.mash_pop_picks(g, {E._mash_url(a["url"])})], [b["url"], c["url"], d["url"]])
        self.assertEqual(E.mash_pop_picks([], ()), [])
        self.assertEqual([x["url"] for x in E.mash_pop_picks(g, cap=1)[0][2]], [c["url"]])      # what is left of its group

    def test_the_partner_in_the_transcript(self):
        for text, yes in (("I'm over boy", 1), ("and I'm overboard", 1), ("only me, I need your water", 0), ("", 0), (None, 0)):
            self.assertEqual(E.mash_heard({"overboard"}, text), bool(yes), text)
        self.assertFalse(E.mash_heard({"ride", "bye"}, "ride bye"))         # four letters are in too many songs

    def test_plain_rows(self):
        ok, more = row("Nelly - Just A Dream", 10, 240.0), row("Just a dream", 99, 238.0)
        no = [row("Just a dream slowed", 10 ** 6, 240.0), row("Overboard x Just a dream", 10 ** 6, 240.0), row("Just a dream cover", 10 ** 6, 240.0),
              row("Just a dream i had last night", 10 ** 6, 240.0), row("Just a dream", 10 ** 6, 20.0)]
        self.assertEqual([c["url"] for c in E.mash_plain_rows(no + [ok, more], SONG, ART)], [ok["url"], more["url"]])
        # Shazam's own title says slowed: that version is the song of the clip, the original comes after it
        self.assertEqual([c["url"] for c in E.mash_plain_rows(no + [ok, more], SONG, ART, "Just a dream (Slowed)")],
                         [no[0]["url"], ok["url"], more["url"]])


class Lane(unittest.TestCase):
    """the lane with its reads stubbed: {url: (fp, core, speed, whole read?)}"""

    def lane(self, reads, picks, plain=0.0, own=(), heard=False):
        tmp = tempfile.mkdtemp(prefix="mp_")
        lane = E._MashPopLane("clip.wav", {"fp": [1]}, tmp, None)
        lane.workers = 1
        asked = []

        def one(snap, i):
            asked.append(snap["url"])
            if reads[snap["url"]] is None:
                return None
            fp, core, sp, whole = reads[snap["url"]]
            p = os.path.join(tmp, "mp%d.wav" % i)
            open(p, "w").close()
            r = {"path": p, "fp": 0.5 if whole else fp, "core": 0.1 if whole else core, "vspeed": sp}
            if whole:
                f = E.concurrent.futures.Future()
                w = os.path.join(tmp, "w%d.wav" % i)
                open(w, "w").close()
                f.set_result({"adopt": True, "v": {"fp": fp, "core": core, "speed": sp}, "path": w, "row": {}, "fp": fp, "core": core})
                r["_pair_fut"] = (f, {}, True)
            return r
        lane.one, lane._plain_fp, lane.heard, lane._plain_start = one, lambda: plain, lambda g: heard, lambda: None
        lane.begin(picks)
        E.concurrent.futures.wait(lane.futs, timeout=10)
        got, best = lane.take(list(own), None, lambda t: " x " in t)
        left = sorted(os.listdir(tmp))
        kept = sorted(os.path.basename(x) for _c, r, w in got for x in [r["path"]] + ([w["path"]] if w else []))
        self.assertEqual(left, kept)                        # RETENTION: only what the ranking pass took is still there
        return [c["url"] for c, _r, _w in got], asked, lane

    def test_a_match_counts(self):
        a = row("Overboard x Just a dream")
        for whole in (False, True):
            self.assertEqual(self.lane({a["url"]: (.75, .87, .9905, whole)}, [(a, 0, [])])[0], [a["url"]])

    def test_a_weaker_match_counts_only_when_the_partner_is_heard(self):
        a = row("Overboard x Just a dream")
        self.assertEqual(self.lane({a["url"]: (.698, .87, .9905, False)}, [(a, 0, [])])[0], [])
        self.assertEqual(self.lane({a["url"]: (.698, .87, .9905, False)}, [(a, 0, [])], heard=True)[0], [a["url"]])

    def test_too_weak_or_no_better_than_the_plain_song(self):
        a = row("Gucci x Just a dream")
        self.assertEqual(self.lane({a["url"]: (.66, 1.0, 1.0, False)}, [(a, 0, [])])[0], [])
        self.assertEqual(self.lane({a["url"]: (.76, 1.0, 1.0, False)}, [(a, 0, [])], plain=.86)[0], [])
        self.assertEqual(self.lane({a["url"]: (.935, 1.0, 1.0, False)}, [(a, 0, [])], plain=.86)[0], [a["url"]])

    def test_the_hunts_own_answer_stands_unless_it_is_led_by_far(self):
        a = row("Overboard x Just a dream")
        own = {"path": "x", "fp": .75, "core": 1.0, "vspeed": 1.0, "title": "Gucci x Just a dream"}
        self.assertEqual(self.lane({a["url"]: (.80, 1.0, 1.0, False)}, [(a, 0, [])], own=[own])[0], [])
        self.assertEqual(self.lane({a["url"]: (.84, 1.0, 1.0, False)}, [(a, 0, [])], own=[own])[0], [a["url"]])
        own["title"] = "Just a dream (slowed)"              # a settled answer that is no mashup needs a wider lead
        self.assertEqual(self.lane({a["url"]: (.86, 1.0, 1.0, False)}, [(a, 0, [])], own=[own])[0], [])
        self.assertEqual(self.lane({a["url"]: (.88, 1.0, 1.0, False)}, [(a, 0, [])], own=[own])[0], [a["url"]])

    def test_the_right_pair_at_another_speed_reads_more_of_its_group(self):
        a, b, c, x = (row("Overboard x Just a dream") for _ in range(4))
        reads = {a["url"]: (.77, 1.0, .85, False), x["url"]: (.5, .1, 1.0, False), b["url"]: (.8, 1.0, .9, False),
                 c["url"]: (.95, 1.0, 1.0, True)}
        got, asked, _l = self.lane(reads, [(a, 0, [b, c]), (x, 1, [])])
        self.assertEqual((got, asked), ([c["url"]], [a["url"], b["url"], c["url"]]))      # and at .80 it stops: x is not read

    def test_the_ones_titled_the_clips_way_are_read_first(self):
        a, b, c = row("Overboard x Just a dream"), row("Overboard x Just a dream (Remix)", 900), row("Overboard x Just a dream (Slowed)", 10)
        reads = {a["url"]: (.77, 1.0, .85, False), b["url"]: (.5, .1, 1.0, False), c["url"]: (.95, 1.0, 1.0, False)}
        self.assertEqual(self.lane(reads, [(a, 0, [b, c])])[1], [a["url"], c["url"]])

    def test_the_wait_at_the_end(self):
        """nothing in hand: 2 s; an answer that may stand: none; the partner proven: 4 s, but not over a settled clip"""
        may = {"path": "x", "fp": .66, "core": .7, "vspeed": 1.0, "title": "Gucci x Just a dream"}
        for own, proven, want in (([], False, 2.0), ([may], False, 0.0), ([may], True, 4.0), ([dict(may, core=1.0)], True, 0.0)):
            lane = E._MashPopLane("clip.wav", {"fp": [1]}, tempfile.mkdtemp(prefix="mp_"), None)
            lane.proven = proven
            self.assertEqual(lane.against(own, lambda t: " x " in t)[1], want, (own, proven))
        lane.got, lane.futs = [(row("Overboard x Just a dream"), {}, None, .9, 1.0)], [E.concurrent.futures.Future()]
        got, _own = lane.take([])                           # one counts already: no wait for the rest
        self.assertTrue(len(got) == 1 and lane.waited < 0.5)

    def test_another_scan_on_the_box_stops_it(self):
        """a pick that counted before the other scan came still counts; nothing more is read"""
        a, b, others = row("Overboard x Just a dream"), row("Overboard x Just a dream"), []
        hb = type("B", (), {"dead": False, "near": staticmethod(lambda: len(others))})()
        lane, asked = E._MashPopLane("clip.wav", {"fp": [1]}, tempfile.mkdtemp(prefix="mp_"), hb), []
        lane.workers, lane._plain_fp, lane._plain_start = 1, lambda: 0.0, lambda: None

        def one(snap, i):
            asked.append(snap["url"])
            return {"path": None, "fp": .75, "core": 1.0, "vspeed": 1.0}
        lane.one = one
        real = lane._pick
        lane._pick = lambda c, g, i: (real(c, g, i), others.append(1))
        lane.begin([(a, 0, []), (b, 0, [])])
        E.concurrent.futures.wait(lane.futs, timeout=10)
        self.assertEqual((asked, len(lane.got), lane.dead), ([a["url"]], 1, True))
        self.assertEqual([c["url"] for c, _r, _w in lane.take([])[0]], [a["url"]])

    def test_nothing_counts_when_the_hunt_ended_before_the_plain_song_was_read(self):
        a, hb = row("Overboard x Just a dream"), type("B", (), {"dead": False})()
        lane = E._MashPopLane("clip.wav", {"fp": [1]}, tempfile.mkdtemp(prefix="mp_"), hb)
        lane.one = lambda snap, i: {"path": None, "fp": .9, "core": 1.0, "vspeed": 1.0}
        lane._plain_fp = lambda: setattr(hb, "dead", True) or 0.0
        lane.begin([(a, 0, [])])
        E.concurrent.futures.wait(lane.futs, timeout=10)
        self.assertEqual((lane.take([])[0], lane.reads[0][2]), ([], "late"))

    def test_one_pick_that_fails_does_not_stop_the_rest(self):
        a, b = row("Overboard x Just a dream"), row("Faded x Just a dream")
        self.assertEqual(self.lane({b["url"]: (.9, 1.0, 1.0, False)}, [(a, 0, []), (b, 1, [])])[0], [b["url"]])

    def test_a_locked_upload_gives_its_place_to_the_next_of_its_group(self):
        a, b, c = (row("Overboard x Just a dream") for _ in range(3))
        got, asked, _l = self.lane({a["url"]: None, b["url"]: None, c["url"]: (.9, 1.0, 1.0, False)}, [(a, 0, [b, c])])
        self.assertEqual((got, asked), ([c["url"]], [a["url"], b["url"], c["url"]]))


class Fetch(unittest.TestCase):
    """_mash_get: one ffmpeg on the lane's own process group; a locked upload and a preview are refused without one"""

    def fetch(self, trans, dur=214.0, ran=True):
        e, args = E._ScNoProgressive({"duration": dur * 1000, "media": {"transcodings": trans}}, "id"), []

        class Lane:
            dead = False

            def run(self, a, timeout):
                args.append(a)
                with open(a[-1], "wb") as f:
                    f.write(b"0" * 30000 if ran else b"")
                return ran
        saved = E._sc_media_url, E._cffi_get, E._pair_get

        def media(**kw):
            raise e
        try:
            E._sc_media_url, E._pair_get = media, lambda *a: "the old way"
            E._cffi_get = lambda u, **kw: type("R", (), {"text": '{"url": "https://cdn/x.m3u8"}'})()
            info, dst = {}, os.path.join(tempfile.mkdtemp(prefix="mg_"), "a")
            return E._mash_get("https://soundcloud.com/a/b", dst, 240.0, 15, Lane(), info) == dst, args, info
        finally:
            E._sc_media_url, E._cffi_get, E._pair_get = saved

    def test_fetch(self):
        hls = {"preset": "aac_160k", "url": "https://api/x", "format": {"protocol": "hls"}}
        ok, args, info = self.fetch([hls])
        self.assertEqual((ok, len(args), args[0][0], info["len"]), (True, 1, "ffmpeg", 213.5))
        self.assertEqual(self.fetch([dict(hls, format={"protocol": "ctr-encrypted-hls"})])[:2], (False, []))
        self.assertEqual(self.fetch([dict(hls, snipped=True)])[:2], (False, []))
        self.assertEqual(self.fetch([hls], ran=False)[0], False)


class Gate(unittest.TestCase):
    def test_a_slowed_mashup_on_a_clip_whose_song_plays_as_posted(self):
        import server as S
        top = {"title": "Imitadora X A New Kind of Love (Slowed)", "uploader": "x", "fp": .955, "core": 1.0, "vspeed": 1.0096}
        no = lambda **kw: S._crown_contradicts(dict(top, **kw), "as posted", None, named="Imitadora") is not None
        self.assertTrue(no())                               # any other row: refused as before
        self.assertFalse(no(mash_pop=True))
        self.assertTrue(no(mash_pop=True, fp=.75) and no(mash_pop=True, vspeed=.94) and no(mash_pop=True, core=.9))


class Hunt(P.Hunt):
    test_every_download_is_still_made = test_a_hunt_at_the_download_ceiling_keeps_all_of_its_own = None

    def test_nothing_of_the_hunt_goes_missing(self):
        rnd, n = random.Random(int(os.environ.get("SEED", 5))), collections.Counter()
        others = ["Fake Love", "Overboard", "Blow", "Faded"]
        for k in range(int(_N)):
            rows, good = P.pool(rnd), rnd.choice([0.0, 0.0, .05])
            slots, pair = rnd.random() < .5, rnd.choice([None, None, P.PAIRS[0]])
            mash = [dict(row("%s x %s" % (rnd.choice(others), T.SONG), rnd.randint(1, 10 ** 6), rnd.choice([14., 31., 95., 214., 604.])),
                         url="https://soundcloud.com/m/%d_%d" % (k, i)) for i in range(rnd.randint(0, 40))]
            keep = (E._sc_api_search, E._sc_api_search_short, E.MASH_POP, E._mash_get)

            def find(q, *a, **kw):
                r = random.Random(zlib.crc32(q.encode()))
                return [dict(c, query=q, mashup_rank=i + 1) for i, c in enumerate(mash) if r.random() < .7]
            try:
                E._sc_api_search, E._sc_api_search_short = find, lambda *a, **kw: []
                E._mash_get = lambda *a, **kw: E._pair_get(*a, **kw)     # the harness stands in for that one
                E.MASH_POP = False
                a, wa, _r, la, A = self.pair_hunt([dict(c) for c in rows], True, slots, pair, good, .01, False)
                E.MASH_POP = True
                b, wb, _r, lb, B = self.pair_hunt([dict(c) for c in rows], True, slots, pair, good, .01, False)
            finally:
                E._sc_api_search, E._sc_api_search_short, E.MASH_POP, E._mash_get = keep
            why = (k, slots, pair, good, len(mash))
            self.assertFalse([x for x in a if x[0] == "mp"] + [1 for st, _k in la if st.startswith("mash_pop")], why)
            self.assertFalse([(st, kw) for st, kw in lb if st.startswith("mash_pop") and kw.get("error")], why)
            self.assertEqual(sorted(x for x in a if x[0] != "pk"), sorted(x for x in b if x[0] not in ("mp", "pk")), why)
            lane = lambda log: [kw["rows"] for st, kw in log if st == "mashup_lane"]
            self.assertEqual(lane(la), lane(lb), why)       # today's three are the same rows
            mine = [u for p, u, _s in b if p == "mp"]
            self.assertLessEqual(len(mine), E.MASH_POP_N + E.MASH_POP_MORE + E.MASH_POP_SPARE, why)
            new = {c["url"] for c in B["ranked"] if c.get("mash_pop")}
            if not new and pair is None:
                self.assertEqual([(c["url"], c.get("core"), c.get("fp")) for c in A["ranked"]],
                                 [(c["url"], c.get("core"), c.get("fp")) for c in B["ranked"]], why)
            n["hunts"] += 1
            n["picks"] += len(mine)
            n["hunts with a new row"] += bool(new)
        print(dict(n))
        self.assertGreater(n["picks"], 0)
        self.assertGreater(n["hunts with a new row"], 0)


if __name__ == "__main__":
    unittest.main()
