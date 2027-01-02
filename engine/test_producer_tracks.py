"""Offline tests for CRATE_PRODUCER_TRACKS (producer-0102): a scan about to end with nothing proven reads the other tracks of the producer
Shazam named. Names, links and ids here are made up; the readings are the ones measured on the reel the change is for (the right track fp 0.955
against 0.587 reversed, six others of the same producer 0.51 to 0.56).
Imports server.py and crate_engine.py as modules: no HTTP server, no scan, no network. Two tests build their own sound and need ffmpeg and fpcalc.
run: /usr/bin/python3 test_producer_tracks.py"""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="producer.")
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "CRATE_PERSIST_DIR": os.path.join(TMP, "store"), "PORT": "8991",
                   "ADDIFY_X_ALERT": "0", "CRATE_TIMING": os.path.join(TMP, "tlog.jsonl")})
for k in ("CRATE_PRODUCER_TRACKS", "CRATE_PRODUCER_WAIT"):
    os.environ.pop(k, None)
sys.path.insert(0, HERE)
import crate_engine as E    # noqa: E402
import server as S          # noqa: E402

NAMED, WHO = "HOLD ME TEKK (Slowed)", "kvarnmane"


def sc(title, slug, uploader=WHO, secs=124.0, **kw):
    return dict({"title": title, "url": "https://soundcloud.com/%s1/%s" % (uploader.replace(" ", ""), slug), "uploader": uploader,
                 "source": "soundcloud", "duration": secs, "plays": 10}, **kw)


def yt(title, vid, uploader=WHO, secs=125, **kw):
    return dict({"title": title, "url": "https://www.youtube.com/watch?v=%s" % vid, "uploader": uploader, "source": "youtube",
                 "duration": secs, "plays": 10}, **kw)


def rows(*cs):
    return [(c, i) for i, c in enumerate(cs)]


PLAN = E.producer_plan(NAMED, WHO)
CATALOGUE = rows(sc("SHOUTTEKK - Super Slowed", "shouttekk-super-slowed"), sc("SHOUTTEKK - Slowed", "shouttekk-slowed"),
                 sc("LAKE TEKK - (Slowed)", "lake-tekk-slowed"), sc("SHOUTTEKK", "shouttekk"), sc(NAMED, "hold-me-tekk-slowed"),
                 sc("SHOUTTEKK /// kvarnmane", "shouttekk-re", uploader="some label"))


def failed(c):
    """A row as the hunt leaves it when its download failed."""
    return dict(c, _done=True, spectral=-1.0, fp=0.0, arr=0.0, core=0.0, score=0.0, vspeed=1.0)


def proven(title, fp, **kw):
    return dict(sc(title, title.lower().replace(" ", "-")), fp=fp, core=1.0, vspeed=1.0, vspeed_locked=1.0, bass_delta=0.4, slope_delta=0.0,
                path="x.wav", seek_at=72.5, kept_why="site", producer_lane=True, editmatch=True, **kw)


class Plan(unittest.TestCase):
    def test_off_by_default(self):
        self.assertFalse(E.PRODUCER_TRACKS)
        self.assertEqual(E.PRODUCER_WAIT, 8.0)

    def test_an_edit_by_a_producer_gives_both_searches(self):
        self.assertEqual(PLAN["queries"], ["kvarnmane slowed", "kvarnmane"])
        self.assertEqual(E.producer_plan("NIGHT DRIVE PHONK", "Kvarnmane & Oske")["queries"], ["Kvarnmane", "Oske"])
        self.assertEqual(E.producer_plan("Lake (Sped Up)", "kvarnmane")["queries"], ["kvarnmane sped up", "kvarnmane"])

    def test_a_plain_song_no_name_or_two_songs_gives_none(self):
        self.assertIsNone(E.producer_plan("Hold Me", WHO))
        self.assertIsNone(E.producer_plan(NAMED, None))
        self.assertIsNone(E.producer_plan(None, WHO))
        self.assertIsNone(E.producer_plan(NAMED, WHO, pair=["a", "b"]))

    def test_a_row_the_gates_could_still_crown_keeps_it_from_starting(self):
        """find_edit asks crown_near before launch(): the reel's own readings against one proven row."""
        weak = [dict(sc("HOLD ME HARDTEKK", "h"), core=0.775, fp=0.531, vspeed=1.0, path="a.wav"), failed(sc(NAMED, "n"))]
        self.assertIsNone(E.crown_near(weak))
        self.assertIsNotNone(E.crown_near(weak + [proven(NAMED, 0.91)]))

    def test_names_in_other_alphabets_and_styles_compare(self):
        self.assertEqual(E._producer_key("KVARN_MANE - Topic"), "kvarnmane")
        self.assertEqual(E._producer_key("\u041a\u0432\u0430\u0440\u043d"), "\u043a\u0432\u0430\u0440\u043d")
        self.assertNotEqual(E._producer_key("kvarnmane"), E._producer_key("kvarn"))


class Tracks(unittest.TestCase):
    def titles(self, got):
        return [g["title"] for g in got]

    def test_only_his_own_uploads_the_clips_speed_first(self):
        got, why = E.producer_tracks(CATALOGUE, PLAN)
        self.assertIsNone(why)
        self.assertEqual(self.titles(got), [NAMED, "SHOUTTEKK - Slowed", "LAKE TEKK - (Slowed)", "SHOUTTEKK - Super Slowed", "SHOUTTEKK"])

    def test_what_the_hunt_read_or_could_not_get_is_not_asked_again(self):
        pool = [failed(sc(NAMED, "hold-me-tekk-slowed")),                               # locked
                dict(sc("SHOUTTEKK", "shouttekk"), _done=True, path="x", core=1.0, fp=0.9)]
        self.assertEqual(self.titles(E.producer_tracks(CATALOGUE, PLAN, pool)[0]),
                         ["SHOUTTEKK - Slowed", "LAKE TEKK - (Slowed)", "SHOUTTEKK - Super Slowed"])

    def test_a_youtube_row_the_hunt_had_no_login_for_is_asked(self):
        y = yt("SHOUTTEKK - Slowed", "aaaaaaaaaa1")
        got, _ = E.producer_tracks(CATALOGUE + rows(y), PLAN, [failed(y)])
        g = next(g for g in got if g["title"] == "SHOUTTEKK - Slowed")
        self.assertEqual((g["sc"]["source"], g["yt"]["url"]), ("soundcloud", y["url"]))         # one track, two copies

    def test_another_song_shazam_heard_goes_first(self):
        got, _ = E.producer_tracks(CATALOGUE + rows(sc("CANDLE TEKK - (Slowed)", "candle")), PLAN, [failed(sc(NAMED, "hold-me-tekk-slowed"))],
                                   ["Candle Shop (feat. Someone)", NAMED])
        self.assertEqual(got[0]["title"], "CANDLE TEKK - (Slowed)")

    def test_of_an_artist_who_is_no_edit_maker_only_the_named_song_is_read(self):
        plain = rows(*[sc("Song number %d" % i, "s%d" % i, uploader="Big Name") for i in range(12)],
                     sc("Song (Sped Up)", "a", uploader="Big Name"), sc("Song (Slowed)", "b", uploader="Big Name"),
                     sc("Song two (Slowed)", "c", uploader="Big Name"))
        got, why = E.producer_tracks(plain, E.producer_plan("Song (Sped Up)", "Big Name"))
        self.assertEqual((self.titles(got), why), (["Song (Sped Up)", "Song (Slowed)"], None))
        self.assertEqual(E.producer_tracks(plain, E.producer_plan("Another (Sped Up)", "Big Name")), ([], "no edit maker: 3 edits of 15"))


class Pick(unittest.TestCase):
    def test_the_right_track_is_picked(self):
        self.assertEqual(E.producer_pick([proven("SHOUTTEKK - Slowed", 0.955)], NAMED)[0]["fp"], 0.955)

    def test_another_song_needs_the_higher_bar_the_named_one_does_not(self):
        self.assertEqual(E.producer_pick([proven("SHOUTTEKK - Slowed", 0.86)], NAMED), (None, "another song, under 0.90"))
        self.assertEqual(E.producer_pick([proven("HOLD ME TEKK (Slowed)", 0.86)], NAMED)[0]["fp"], 0.86)

    def test_two_songs_on_one_beat_crown_neither(self):
        self.assertEqual(E.producer_pick([proven("SHOUTTEKK - Slowed", 0.955), proven("LAKE TEKK - Slowed", 0.91)], NAMED),
                         (None, "two of his songs read as close"))

    def test_nothing_proven_is_nothing(self):
        self.assertEqual(E.producer_pick([], NAMED), (None, "nothing proven"))


class Lane(unittest.TestCase):
    """_ProducerLane with its search and its one reader replaced: what starts, in which order, and when it stops."""

    def setUp(self):
        self.keep = (E.producer_search, E._ytckf_arm, E.YT_WHOLE)
        E.producer_search = lambda q, wait=0: (self.found, [len(self.found)])
        E._ytckf_arm, E.YT_WHOLE = (lambda: object()), "on"
        self.found, self.asked, self.sound, self.secs = CATALOGUE, [], {}, 0.0

    def tearDown(self):
        E.producer_search, E._ytckf_arm, E.YT_WHOLE = self.keep

    def lane(self, pool=()):
        l = E._ProducerLane("clip.wav", {}, TMP, PLAN, pool)

        def one(snap, i):
            self.asked.append(snap["url"])
            t = time.time()
            while time.time() - t < self.secs and not l.dead:
                time.sleep(0.01)
            fp = self.sound.get(snap["url"])
            l.info[snap["url"]] = {"hls_err": "locked"} if fp is None else {"line": fp, "fp": fp, "rev": 0.587}
            return dict(fp=fp, core=1.0, vspeed=1.0, bass_delta=0.0, path="x.wav") if fp and fp >= E.PROOF_FP else None
        l.one = one
        return l

    def test_the_right_track_comes_out(self):
        self.sound = {c["url"]: 0.55 for c, _i in CATALOGUE}
        self.sound["https://soundcloud.com/kvarnmane1/shouttekk-slowed"] = 0.955
        l = self.lane()
        got = l.take(3.0)
        l.done()
        self.assertEqual((got["title"], got["fp"], got["producer_lane"]), ("SHOUTTEKK - Slowed", 0.955, True))
        self.assertEqual(len(self.asked), E.PRODUCER_READS)         # three read, no more

    def test_an_unrelated_track_or_one_on_the_same_beat_gives_nothing(self):
        self.sound = {c["url"]: 0.558 for c, _i in CATALOGUE}       # HOLD ME TEKK itself reads 0.558 on the reel
        l = self.lane()
        self.assertIsNone(l.take(3.0))
        l.done()
        self.assertEqual(l.why, "nothing proven")

    def test_a_locked_copy_is_left_alone_and_the_youtube_one_read_on_the_lanes_own_logins(self):
        ys = [yt("SHOUTTEKK - Slowed", "aaaaaaaaaa1"), yt("LAKE TEKK - (Slowed)", "aaaaaaaaaa2"), yt("SHOUTTEKK", "aaaaaaaaaa3"),
              yt("SHOUTTEKK - Super Slowed", "aaaaaaaaaa4")]
        self.found = CATALOGUE + rows(*ys)
        self.sound = {ys[0]["url"]: 0.955, ys[1]["url"]: 0.51, ys[2]["url"]: 0.52, ys[3]["url"]: 0.53}
        l = self.lane()
        got = l.take(3.0)
        l.done()
        self.assertEqual(got["url"], ys[0]["url"])
        self.assertLessEqual(sum("youtube" in u for u in self.asked), E.PRODUCER_YT)

    def test_the_time_limit_holds_and_what_runs_is_stopped(self):
        self.sound, self.secs = {c["url"]: 0.955 for c, _i in CATALOGUE}, 30.0
        l, t = self.lane(), time.time()
        self.assertIsNone(l.take(0.6))
        l.done()
        self.assertLess(time.time() - t, 1.0)
        time.sleep(0.2)
        self.assertTrue(all(f.done() for f in l.futs))

    def test_a_search_that_hangs_costs_no_more_than_the_limit(self):
        E.producer_search = lambda q, wait=0: (time.sleep(2.0), ([], []))[1]
        l, t = self.lane(), time.time()
        self.assertIsNone(l.take(0.5))
        l.done()
        self.assertLess(time.time() - t, 0.9)

    def test_the_hunts_wrapper_does_not_end_a_lane_handed_to_the_server(self):
        l = self.lane()
        l.handed = True
        l.close()
        self.assertFalse(l.closed)
        l.done()
        self.assertTrue(l.closed)
        l.launch()
        self.assertIsNone(l.launched)           # nothing starts once it is through


class FakeLane(object):
    def __init__(self, row=None, why="nothing proven", secs=0.0):
        self.row, self.why, self.secs, self.asked, self.ended = row, why, secs, None, 0

    def take(self, wait):
        self.asked = wait
        time.sleep(min(self.secs, wait))
        return self.row

    def done(self):
        self.ended += 1


class Take(unittest.TestCase):
    """server._producer_take: the only place its row can reach the card."""
    ok, alive = staticmethod(lambda c: None), staticmethod(lambda u, left: False)

    def test_a_proven_scan_never_asks_and_stops_the_lane(self):
        l = FakeLane(proven("SHOUTTEKK - Slowed", 0.99))
        self.assertEqual(S._producer_take(l, {"url": "https://x/y"}, False, 60, self.ok, self.alive), (None, "answered"))
        self.assertEqual((l.asked, l.ended), (None, 1))

    def test_two_songs_or_no_time_left_never_asks(self):
        for two, left, why in ((True, 60, "two songs"), (False, 0.5, "no time"), (False, -3, "no time")):
            l = FakeLane(proven("SHOUTTEKK - Slowed", 0.99))
            self.assertEqual(S._producer_take(l, None, two, left, self.ok, self.alive), (None, why))
            self.assertEqual((l.asked, l.ended), (None, 1))

    def test_a_proven_row_passes_through_the_gates_and_the_link_check(self):
        r = proven("SHOUTTEKK - Slowed", 0.955)
        self.assertEqual(S._producer_take(FakeLane(r), None, False, 60, self.ok, self.alive), (r, None))
        self.assertEqual(S._producer_take(FakeLane(r), None, False, 60, lambda c: "no", self.alive), (None, "no"))
        self.assertEqual(S._producer_take(FakeLane(r), None, False, 60, self.ok, lambda u, left: True), (None, "the upload is gone"))
        self.assertEqual(S._producer_take(FakeLane(r), None, False, 60, self.ok, lambda u, left: None), (None, "no answer from its link"))

    def test_the_lane_gets_the_limit_less_the_link_check_never_more_than_the_scan_has(self):
        l = FakeLane()
        S._producer_take(l, None, False, 60, self.ok, self.alive)
        self.assertAlmostEqual(l.asked, E.PRODUCER_WAIT - S.PRODUCER_LINK_S, places=1)
        l = FakeLane()
        S._producer_take(l, None, False, 3.0, self.ok, self.alive)
        self.assertAlmostEqual(l.asked, 3.0 - S.PRODUCER_LINK_S, places=1)

    def test_the_lane_ends_when_a_gate_fails_to_run(self):
        l = FakeLane(proven("SHOUTTEKK - Slowed", 0.955))
        with self.assertRaises(KeyError):
            S._producer_take(l, None, False, 60, lambda c: {}["x"], self.alive)
        self.assertEqual(l.ended, 1)

    def test_the_gates_that_read_sound_let_the_right_track_through(self):
        r = proven("SHOUTTEKK - Slowed", 0.955)
        self.assertEqual(S._crown_tempo_mismatch(r, None, NAMED, res={}), (None, None))
        self.assertIsNone(S._crown_contradicts(r, "as posted", None, named=NAMED, title_rules=False))
        self.assertIsNone(S._crown_other_song(r, NAMED, None, {}))
        self.assertIsNone(S._crown_fp_floor(r, None))

    def test_the_card_names_the_track_without_his_name_in_front(self):
        self.assertEqual(S._producer_card(proven("SHOUTTEKK - Slowed", 1.0), [WHO]), ("SHOUTTEKK - Slowed", WHO))
        self.assertEqual(S._producer_card(proven("Kvarnmane - LAKE TEKK (Slowed)", 1.0), [WHO]), ("LAKE TEKK (Slowed)", WHO))


class Hooked(unittest.TestCase):
    """Where it sits in the code: nothing without the switch, last of the rules that crown, ended on every path."""

    def test_order_and_guards(self):
        src = open(os.path.join(HERE, "server.py"), encoding="utf-8").read()
        eng = open(os.path.join(HERE, "crate_engine.py"), encoding="utf-8").read()
        at = src.index('_pt = edit.get("producer_lane")')
        for before in ("_crown_by_figure(", 'E.tlog("floor_sect"', 'E.tlog("kept_crown"', 'E.tlog("proof_lead"'):
            self.assertLess(src.index(before, src.index("def _phase2")), at)
        self.assertLess(at, src.index('E.tlog("source_at_speed"'))
        self.assertEqual(src.count('edit["producer_lane"].done()'), 1)
        self.assertEqual(eng.count("_ProducerLane(clip_audio"), 1)
        self.assertRegex(eng, r"    _pt_lane = None\n    if PRODUCER_TRACKS:\n")
        self.assertIn("if crown_near([pair_own(c) for c in cands]) is None:\n                    _pt_lane.launch()", eng)


def have(x):
    return shutil.which(x) is not None


@unittest.skipUnless(have("ffmpeg") and have("fpcalc"), "needs ffmpeg and fpcalc")
class RealReader(unittest.TestCase):
    """The reader itself on sound made here: two tracks of one producer share a drum loop, and the clip is cut 41 s into one of them."""

    @classmethod
    def setUpClass(cls):
        import numpy as np
        import wave
        sr, secs = 22050, 90
        t = np.arange(sr * secs) / float(sr)
        beat = np.zeros_like(t)
        for k in range(int(secs / 0.4)):                # the shared loop: a low hit every 0.4 s
            i = int(k * 0.4 * sr)
            n = min(len(t) - i, int(0.12 * sr))
            beat[i:i + n] += np.sin(2 * np.pi * 70 * t[:n]) * np.exp(-t[:n] * 30)

        def tune(seed):
            r, x = np.random.RandomState(seed), np.zeros_like(t)
            for k in range(int(secs / 0.25)):
                i, n = int(k * 0.25 * sr), int(0.25 * sr)
                f = 220.0 * 2 ** (r.randint(0, 30) / 12.0)
                x[i:i + n] += sum(np.sin(2 * np.pi * f * h * t[:n]) / h for h in (1, 2, 3)) * np.hanning(n)
            return x

        def save(name, x):
            p = os.path.join(TMP, name)
            w = wave.open(p, "wb")
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(sr)
            w.writeframes((np.clip(x * 0.25, -1, 1) * 32000).astype("<i2").tobytes())
            w.close()
            return p
        a, b = 0.8 * beat + tune(1), 0.8 * beat + tune(2)
        cls.files = {"a": save("a.wav", a), "b": save("b.wav", b)}
        cls.clip = save("clip.wav", a[int(41 * sr):int(61 * sr)])

    def read(self, name, **kw):
        real = E._mash_get

        def get(url, dst, span, timeout, abort, info):
            shutil.copyfile(self.files[name], dst)
            info["len"] = 90.0
            return dst
        E._mash_get = get
        d = tempfile.mkdtemp(dir=TMP)
        try:
            l = E._ProducerLane(self.clip, E._verify.prepare_clip(self.clip), d, PLAN)
            g = {"title": "X TEKK - Slowed", "song": "x tekk", "sc": sc("X TEKK - Slowed", name, secs=90.0), "yt": None}
            l._track(g)
            return l
        finally:
            E._mash_get = real
            l.done()

    def test_the_track_the_clip_was_cut_from_proves_41_seconds_in(self):
        l = self.read("a")
        self.assertEqual(len(l.got), 1, l.reads)
        self.assertGreaterEqual(l.got[0]["fp"], E.PRODUCER_FP)
        self.assertAlmostEqual(l.got[0]["seek_at"], 41.0, delta=0.5)

    def test_his_other_track_on_the_same_beat_does_not(self):
        l = self.read("b")
        self.assertEqual(l.got, [], l.reads)
        self.assertTrue(l.reads)


if __name__ == "__main__":
    unittest.main(verbosity=0)
