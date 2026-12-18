"""Offline tests of EARLY ORIGINAL's wiring in server.py (CRATE_EARLY_ORIGINAL). Imports server.py
as a module: no HTTP server, no scan, no Shazam, no network, no audio (phase 1 is stubbed; the
"clip" is a 1-byte placeholder in a temp dir removed at exit).
run: /usr/bin/python3 test_earlyorig_server.py"""
import json
import os
import sys
import tempfile
import time
import unittest
from concurrent.futures import Future

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="eosrv.")
import atexit                # noqa: E402
import shutil                # noqa: E402
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "CRATE_PERSIST_CACHE": "1", "CRATE_PERSIST_DIR": os.path.join(TMP, "store"),
                   "PORT": "8993", "ADDIFY_X_ALERT": "0",
                   "CRATE_TIMING": os.path.join(TMP, "tlog.jsonl")})
os.environ.pop("CRATE_EARLY_ORIGINAL", None)
os.environ.pop("CRATE_EARLY_ORIG_WAIT_S", None)
sys.path.insert(0, HERE)
import server as S          # noqa: E402

S.CORR.poll_s = 0
KEY = "https://vt.tiktok.com/ZSGh7p29m/"
VK = "tt:7700000000000000001"
PREVIEW = "https://audio-ssl.itunes.apple.com/itunes-assets/AudioPreview/x/pocketful.m4a"


def tlog_rows(stage):
    out = []
    try:
        with open(os.environ["CRATE_TIMING"]) as f:
            for ln in f:
                r = json.loads(ln)
                if r.get("stage") == stage:
                    out.append(r)
    except OSError:
        pass
    return out


def hit(off, moff, title="Pocketful of Sunshine"):
    return {"title": title, "sid": "1", "off": off, "rate": 1.0, "span": 12, "fs": 0.0001,
            "ts": 0.0002, "moff": moff, "kept": False, "junk": False}


def done(v):
    f = Future()
    f.set_result(v)
    return f


def later(v, after):
    f = Future()
    import threading
    threading.Timer(after, lambda: f.set_result(v)).start()
    return f


class _Ex(object):
    def shutdown(self, wait=False):
        pass


PLAIN_REF = {"src": "itunes", "confirm": True, "speed": 0.9999, "confident": True, "aligned": True,
             "fp": 0.73, "slope_delta": 1.6, "bass_delta": 0.5,
             "meter": {"eq_low": 0.6, "tail": 1.1, "mod": 1.9}}     # live-typical tail / mod
BASS_REF = dict(PLAIN_REF, bass_delta=-5.35, meter={"eq_low": -2.89, "tail": 2.6, "mod": 2.6})


def res1():
    return {"result": "found", "url": KEY, "vkey": VK, "base_song": "Pocketful of Sunshine",
            "base_artist": "Natasha Bedingfield", "speed": "as posted", "edits_pending": True,
            "exact": None, "candidates": [], "clip_secs": 24.0, "preview_url": PREVIEW,
            "links": [{"kind": "apple", "exact": True, "url": "https://music.apple.com/x"}]}


def ctx1(**kw):
    tmp = tempfile.mkdtemp(dir=TMP)
    a = os.path.join(tmp, "a.wav")
    with open(a, "wb") as f:
        f.write(b"x")
    r = res1()
    c = {"key": KEY, "url": KEY, "t0": time.time() - 9.0, "worth": True,
         "src": {"platform": "tiktok", "desc": "", "audio": a, "tmp": tmp},
         "fp": {"key": "1", "rate": 1.0, "later_window": {"same": True}},
         "res": r, "shazam_reliable": True, "base_title": "Pocketful of Sunshine",
         "base_artist": "Natasha Bedingfield", "hint_texts": [],
         "probe_hits": [hit(0.0, 111.1), hit(6.0, 117.1), hit(12.0, 123.1), hit(18.0, 129.1)],
         "base_view": {k: v for k, v in r.items()}}
    c.update(kw)
    return c


class Base(unittest.TestCase):
    def setUp(self):
        for c in (S.CACHE, S._FAIL_AT, S.SOUND_CACHE, S.VID_CACHE, S.SESSIONS):
            c.clear()
        self._mode, self._wait, self._p1 = S.EARLY_ORIGINAL, S.EARLY_ORIG_WAIT_S, S._p1
        S.EARLY_ORIG_WAIT_S = 0.5

    def tearDown(self):
        S.EARLY_ORIGINAL, S.EARLY_ORIG_WAIT_S, S._p1 = self._mode, self._wait, self._p1
        S.SESSIONS.clear()

    def base(self, ctx, mode):
        S.EARLY_ORIGINAL = mode
        S._p1 = lambda url, key, forced=False: (ctx["res"], ctx)
        t = time.time()
        out = S.identify_base(KEY)
        return out, time.time() - t


class Flag(Base):
    def test_default_is_off(self):
        self.assertEqual(self._mode, "off")
        self.assertEqual(S.EARLY_ORIG_WAIT_S, 0.5)    # set by setUp; the module default is 2.0

    def test_off_returns_the_parked_answer_untouched(self):
        c = ctx1(oref_fut=done(dict(PLAIN_REF)))
        n0 = len(tlog_rows("early_orig"))
        out, _ = self.base(c, "off")
        self.assertIs(out, c["res"])
        self.assertNotIn("early_original", out)
        self.assertIs(S.SESSIONS[KEY], c)
        self.assertEqual(len(tlog_rows("early_orig")), n0)


class On(Base):
    def test_strong_evidence_answers_original_on_a_copy(self):
        c = ctx1(oref_fut=done(dict(PLAIN_REF)))
        out, secs = self.base(c, "on")
        eo = out.get("early_original")
        self.assertTrue(eo, out)
        self.assertEqual(eo["label"], "Original version")
        self.assertTrue(eo["checking"])
        self.assertEqual(eo["card"]["kind"], "original")
        self.assertEqual(eo["card"]["preview"], PREVIEW)
        self.assertEqual(eo["signals"]["hits"], 4)
        self.assertLess(secs, 0.3)                      # nothing pending: no wait
        # the hunt is still parked, and nothing the hunt or a replay reads carries the block
        self.assertIs(S.SESSIONS[KEY], c)
        self.assertNotIn("early_original", c["res"])
        self.assertNotIn("early_original", c["base_view"])
        self.assertTrue(out["edits_pending"])
        # never cached anywhere
        self.assertEqual((len(S.CACHE), len(S.SOUND_CACHE), len(S.VID_CACHE)), (0, 0, 0))
        row = tlog_rows("early_orig")[-1]
        self.assertTrue(row["fire"])
        self.assertEqual(row["mode"], "on")

    def test_an_edit_word_in_the_caption_never_answers_early(self):
        c = ctx1(oref_fut=done(dict(PLAIN_REF)))
        c["src"]["desc"] = "this song slowed + reverb hits different"
        out, _ = self.base(c, "on")
        self.assertIs(out, c["res"])
        self.assertNotIn("early_original", out)
        self.assertIn("caption_names_edit", tlog_rows("early_orig")[-1]["vetoes"])

    def test_a_located_bass_boost_never_answers_early(self):
        out, _ = self.base(ctx1(oref_fut=done(dict(BASS_REF))), "on")
        self.assertNotIn("early_original", out)
        self.assertIn("bass_boost", tlog_rows("early_orig")[-1]["vetoes"])

    def test_waits_for_a_running_studio_check_and_uses_its_bass_reading(self):
        out, secs = self.base(ctx1(oref_fut=later(dict(BASS_REF), 0.2)), "on")
        self.assertNotIn("early_original", out)
        self.assertGreater(secs, 0.15)
        self.assertLess(secs, 0.5)
        r = tlog_rows("early_orig")[-1]
        self.assertIn("bass_boost", r["vetoes"])

    def test_a_check_that_never_lands_costs_at_most_the_wait(self):
        out, secs = self.base(ctx1(oref_fut=Future()), "on")
        self.assertTrue(out.get("early_original"))      # no reading is not a veto
        self.assertLess(secs, S.EARLY_ORIG_WAIT_S + 0.3)
        r = tlog_rows("early_orig")[-1]
        self.assertEqual(r["pending"], ["ref"])

    def test_a_vetoed_clip_never_waits(self):
        c = ctx1(oref_fut=Future())
        c["src"]["desc"] = "#spedup"
        out, secs = self.base(c, "on")
        self.assertNotIn("early_original", out)
        self.assertLess(secs, 0.2)

    def test_a_creator_lookup_still_running_after_the_wait_vetoes(self):
        out, secs = self.base(ctx1(oref_fut=done(dict(PLAIN_REF)),
                                   creator_h=(_Ex(), Future())), "on")
        self.assertNotIn("early_original", out)
        self.assertIn("creator_pending", tlog_rows("early_orig")[-1]["vetoes"])
        self.assertLess(secs, S.EARLY_ORIG_WAIT_S + 0.3)

    def test_the_creators_own_edit_tags_veto(self):
        ev = {"ok": True, "caption": "", "caption_tags": ["bassboosted"], "origin_tags": []}
        out, _ = self.base(ctx1(oref_fut=done(dict(PLAIN_REF)), creator_h=(_Ex(), done(ev))), "on")
        self.assertNotIn("early_original", out)
        self.assertIn("owner_tags_edit", tlog_rows("early_orig")[-1]["vetoes"])

    def test_two_shazam_windows_are_not_enough(self):
        c = ctx1(oref_fut=done(dict(PLAIN_REF)), probe_hits=[hit(0.0, 111.1), hit(6.0, 117.1)])
        out, _ = self.base(c, "on")
        self.assertNotIn("early_original", out)

    def test_no_hunt_no_decision(self):
        c = ctx1(oref_fut=done(dict(PLAIN_REF)), worth=False)
        n0 = len(tlog_rows("early_orig"))
        self.assertIsNone(S._early_original(c, c["res"]))
        self.assertEqual(len(tlog_rows("early_orig")), n0)


class Measure(Base):
    def test_measure_logs_and_never_changes_the_reply_or_waits(self):
        n0 = len(tlog_rows("early_orig"))
        c = ctx1(oref_fut=later(dict(PLAIN_REF), 0.3))
        out, secs = self.base(c, "measure")
        self.assertIs(out, c["res"])
        self.assertNotIn("early_original", out)
        self.assertLess(secs, 0.1)                     # the decision runs on its own thread
        t = time.time()
        while len(tlog_rows("early_orig")) == n0 and time.time() - t < 3:
            time.sleep(0.05)
        r = tlog_rows("early_orig")[-1]
        self.assertEqual(r["mode"], "measure")
        self.assertTrue(r["fire"])
        self.assertTrue(c["early_orig"]["fire"])


class HuntCheck(Base):
    def setUp(self):
        Base.setUp(self)
        self._p2 = S._phase2

    def tearDown(self):
        S._phase2 = self._p2
        Base.tearDown(self)

    def run_hunt(self, full):
        S.EARLY_ORIGINAL = "on"
        c = ctx1(early_orig={"fire": True, "at": 9.4, "mode": "on"})
        S._phase2 = lambda ctx, on_cand=None: full
        return S._p2(c)

    def test_a_hunt_that_crowns_an_edit_is_logged_as_a_disagreement(self):
        full = dict(res1(), edits_pending=False, hunted=True,
                    exact={"url": "https://soundcloud.com/x/cradles-bass-boosted",
                           "title": "Cradles (10D AUDIO NOT 9D) [BASS BOOSTED]", "vspeed": 1.0,
                           "core": 1.0, "fp": 0.76})
        self.assertIs(self.run_hunt(full), full)       # the hunt's answer is what the page gets
        r = tlog_rows("early_orig_check")[-1]
        self.assertFalse(r["agree"])
        self.assertIn("crown is an edit", r["why"])
        self.assertEqual(r["at"], 9.4)

    def test_a_hunt_that_finds_no_upload_agrees(self):
        full = dict(res1(), edits_pending=False, hunted=True)
        self.run_hunt(full)
        r = tlog_rows("early_orig_check")[-1]
        self.assertTrue(r["agree"], r)

    def test_off_logs_nothing(self):
        S.EARLY_ORIGINAL = "off"
        n0 = len(tlog_rows("early_orig_check"))
        c = ctx1(early_orig={"fire": True, "at": 9.4, "mode": "on"})
        S._phase2 = lambda ctx, on_cand=None: dict(res1(), edits_pending=False)
        S._p2(c)
        self.assertEqual(len(tlog_rows("early_orig_check")), n0)


if __name__ == "__main__":
    unittest.main(verbosity=1)
