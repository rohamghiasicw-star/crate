"""ONE REEL, ONE BEST ANSWER (2026-12-10). Offline tests: no HTTP server, no scan, no Shazam,
no network. Fake payloads go straight into server.py's stores.

The case: ig:Dgt_4yINZ5f (UdieNnx - AKAI super slowed) crowned SoundCloud arala1320 at figure
100 at 23:18 UTC 12-09 and YouTube Y9PFExaF1xY at figure 90 at 00:06 UTC 12-10. Both live scans
logged vid_skip why=phone_named, so the first answer was never stored anywhere.

Proves: a proven crown (phone-named too) survives a deploy; never downgrade; a stronger answer
replaces; a correction wins; an X clears; ?nocache=1 bypasses the hold; a user's check mark
locks the answer that user saw (and an X clears that lock).
run: /usr/bin/python3 test_reel_consistency.py"""
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="reelcons.")
import atexit                # noqa: E402
import shutil                # noqa: E402
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "CRATE_DATA_DIR": TMP,
                   "CRATE_PERSIST_CACHE": "1", "CRATE_PERSIST_DIR": os.path.join(TMP, "store"),
                   "PORT": "8991", "ADDIFY_X_ALERT": "0",
                   "CRATE_TIMING": os.path.join(TMP, "tlog.jsonl")})
sys.path.insert(0, HERE)
import corrections as CX   # noqa: E402
import server as S          # noqa: E402

S.CORR.poll_s = 0
REEL = "https://www.instagram.com/reel/Dgt_4yINZ5f/"
REEL_TRACKED = "https://www.instagram.com/reel/Dgt_4yINZ5f/?igsh=MWx4c3RyYWNr&utm_source=ig_web"
VK = "ig:Dgt_4yINZ5f"
SC = "https://soundcloud.com/arala1320/udiennx-akai-super-slowed"
YT = "https://www.youtube.com/watch?v=Y9PFExaF1xY"
TITLE = "UdieNnx - AKAI (Super Slowed + Reverb)"


def answer(url=SC, fig=100, phone=False, secs=41.2, **kw):
    r = {"result": "found", "url": REEL, "vkey": VK, "base_song": "AKAI",
         "base_artist": "UdieNnx", "speed": "slowed ~0.80x", "edits_pending": False,
         "exact": {"url": url, "title": TITLE, "core": 1.0, "fp": 0.88, "fig": fig},
         "candidates": [{"url": url, "title": TITLE, "fig": fig}], "hunted": True,
         "secs": secs, "art": "https://is1-ssl.mzstatic.com/image/thumb/akai.jpg",
         "shazam": "https://www.shazam.com/track/123/akai"}
    if phone:
        r["_phone_named"] = True
    r.update(kw)
    return r


def tlog(stage):
    out = []
    try:
        with open(os.environ["CRATE_TIMING"]) as f:
            for ln in f:
                d = json.loads(ln)
                if d.get("stage") == stage:
                    out.append(d)
    except OSError:
        pass
    return out


def stored():
    return ((S.VID_CACHE.get(VK) or {}).get("res") or {})


def crown_of(r):
    return ((r or {}).get("exact") or {}).get("url")


def fb(verdict, crown, url=REEL_TRACKED, kind="result", song="AKAI"):
    return S.record_feedback({"kind": kind, "url": url, "verdict": verdict,
                              "guess_song": song, "guess_artist": "UdieNnx",
                              "crown_title": TITLE, "crown_url": crown})


class Base(unittest.TestCase):
    def setUp(self):
        for d in (S.CACHE, S._FAIL_AT, S.SOUND_CACHE, S.VID_CACHE, S.SHORT_MAP, S._REPLAY,
                  S._RECENT, S.SESSIONS):
            d.clear()
        if os.path.exists(CX.PATH):
            os.remove(CX.PATH)
        S.CORR.poll(force=True)
        self._ff, self._dead = S.E._fast_full, S._source_is_dead
        S.E._fast_full = self._no_net
        S._source_is_dead = lambda u: False

    def tearDown(self):
        S.E._fast_full, S._source_is_dead = self._ff, self._dead

    @staticmethod
    def _no_net(u):
        raise AssertionError("network used for %s" % u)

    def deploy(self):
        """A deploy: new code md5 (url rows go), RAM emptied, the store reloaded from disk."""
        real = S._disk_epoch
        try:
            S._disk_epoch = lambda: "a-new-build-%f" % time.time()
            with S._DISK_LOCK:
                if S._DISK["db"] is not None:
                    S._DISK["db"].close()
                S._DISK["db"] = None
            for d in (S.CACHE, S.VID_CACHE, S.SHORT_MAP, S._RECENT):
                d.clear()
            S._disk_load()
        finally:
            S._disk_epoch = real
            with S._DISK_LOCK:
                S._DISK["db"].close()
                S._DISK["db"] = None


class Proven(Base):
    def test_reel_key_ignores_tracking(self):
        self.assertEqual(S.VC.vkey_of(REEL_TRACKED), VK)
        self.assertEqual(S.VC.vkey_of("https://instagram.com/reels/Dgt_4yINZ5f"), VK)

    def test_proven_means_figure_100(self):
        self.assertTrue(S._proven(answer()))
        self.assertFalse(S._proven(answer(YT, fig=90)))
        self.assertFalse(S._proven(answer(crown_is_source=True)))
        self.assertFalse(S._proven(answer(unsure=True)))

    def test_phone_named_proven_crown_is_now_stored(self):
        r = answer(phone=True)
        self.assertTrue(S._vid_put(REEL, r, {"art": "https://evil.example/x.png",
                                             "shazam": "https://evil.example/"}))
        self.assertEqual(tlog("vid_store")[-1]["why"], "phone_proven")
        self.assertTrue(stored()["phone_proven"])
        self.assertEqual(crown_of(stored()), SC)
        self.assertIsNone(S.VID_CACHE[VK]["base"]["art"])        # scrubbed
        self.assertIsNone(S.VID_CACHE[VK]["base"]["shazam"])

    def test_phone_named_weaker_answer_still_not_stored(self):
        self.assertFalse(S._vid_put(REEL, answer(YT, fig=90, phone=True)))
        self.assertEqual(tlog("vid_skip")[-1]["why"], "phone_named")
        self.assertNotIn(VK, S.VID_CACHE)

    def test_phone_named_crown_must_name_the_song(self):
        r = answer(phone=True, base_song="Some Other Song")
        self.assertFalse(S._vid_put(REEL, r))
        self.assertEqual(tlog("vid_skip")[-1]["phone_why"], "crown_not_song")
        r = answer(phone=True, base_artist="Somebody Else")
        self.assertFalse(S._vid_put(REEL, r))
        self.assertEqual(tlog("vid_skip")[-1]["phone_why"], "crown_not_artist")

    def test_phone_scrubs_links_off_trusted_hosts(self):
        r = answer(phone=True, art="https://evil.example/a.png", shazam="javascript:alert(1)")
        self.assertTrue(S._vid_put(REEL, r))
        self.assertIsNone(stored()["art"])
        self.assertIsNone(stored()["shazam"])
        self.assertNotIn("_phone_named", stored())

    def test_survives_a_deploy(self):
        S._vid_put(REEL, answer(phone=True))
        S._cache_put(REEL, answer())          # (url rows: these go on a deploy)
        self.deploy()
        self.assertNotIn(REEL, S.CACHE)
        self.assertIn(VK, S.VID_CACHE)
        for link in (REEL, REEL_TRACKED):
            got = S._answer_get(link.split("?")[0], link, "find")
            self.assertEqual(crown_of(got), SC)
            self.assertEqual(got["exact"]["fig"], 100)


class NeverDowngrade(Base):
    def test_weaker_put_does_not_replace(self):
        S._vid_put(REEL, answer(phone=True))
        r = answer(YT, fig=90, secs=50.0)
        self.assertFalse(S._vid_put(REEL, r))
        self.assertEqual(tlog("vid_skip")[-1]["why"], "weaker_than_stored")
        self.assertFalse(r["vid_ok"])
        self.assertEqual(crown_of(stored()), SC)

    def test_equal_proven_keeps_the_first(self):
        S._vid_put(REEL, answer())
        other = "https://soundcloud.com/someone-else/akai-super-slowed"
        self.assertFalse(S._vid_put(REEL, answer(other, secs=33.0)))
        self.assertEqual(crown_of(stored()), SC)

    def test_weaker_hunt_is_answered_with_the_stored_one(self):
        S._vid_put(REEL, answer(phone=True))
        fresh = answer(YT, fig=90, secs=50.0)
        held = S._hold_best({"key": REEL, "correction": None, "forced": False}, fresh)
        self.assertIsNotNone(held)
        self.assertEqual(crown_of(held), SC)
        self.assertTrue(held["held"] and held["vid_hit"])
        self.assertEqual(tlog("proven_hold")[-1]["new"], YT)
        # the held answer is a replay: saving it again changes nothing
        self.assertFalse(S._vid_put(REEL, held))

    def test_weaker_url_row_yields_to_the_store(self):
        S._vid_put(REEL, answer(phone=True))
        S.CACHE[REEL] = answer(YT, fig=90)         # e.g. a tester's nocache rescan
        got = S._answer_get(REEL, REEL, "find")
        self.assertEqual(crown_of(got), SC)
        self.assertEqual(tlog("cache_skip")[-1]["why"], "weaker_than_vid")

    def test_unstore_of_a_weaker_hunt_keeps_the_stored_row(self):
        S._vid_put(REEL, answer())
        S._unstore(REEL, answer(YT, fig=90, secs=50.0))
        self.assertEqual(crown_of(stored()), SC)
        S._unstore(REEL, S._hold_best({"key": REEL}, answer(YT, fig=90)))
        self.assertEqual(crown_of(stored()), SC)

    def test_stronger_replaces(self):
        r90 = answer(YT, fig=90, secs=50.0)
        self.assertTrue(S._vid_put(REEL, r90))
        self.assertEqual(crown_of(stored()), YT)
        self.assertIsNone(S._hold_best({"key": REEL}, answer()))   # stronger: not held
        self.assertTrue(S._vid_put(REEL, answer()))
        self.assertEqual(crown_of(stored()), SC)

    def test_flag_off_restores_old_behaviour(self):
        S._vid_put(REEL, answer())
        S.PROVEN_ON = False
        try:
            self.assertIsNone(S._hold_best({"key": REEL}, answer(YT, fig=90)))
            self.assertTrue(S._vid_put(REEL, answer(YT, fig=90, secs=50.0)))
            self.assertFalse(S._vid_put(REEL, answer(phone=True, secs=2.0)))
        finally:
            S.PROVEN_ON = True
        self.assertEqual(crown_of(stored()), YT)


class Corrections(Base):
    def test_correction_result_replaces_a_proven_row(self):
        S._vid_put(REEL, answer())
        c = answer(YT, fig=90, from_correction=True, correction={"url": YT, "ok": True})
        self.assertIsNone(S._hold_best({"key": REEL, "correction": {"right_url": YT}}, c))
        self.assertTrue(S._vid_put(REEL, c))
        self.assertEqual(crown_of(stored()), YT)
        # and a later uncorrected proven scan cannot take it back
        self.assertFalse(S._vid_put(REEL, answer(secs=9.0)))
        self.assertEqual(crown_of(stored()), YT)

    def test_new_correction_drops_the_stored_proven_row(self):
        S._vid_put(REEL, answer())
        CX._write_entries([{"url": REEL, "right_url": YT, "added_at": time.time()}], CX.PATH)
        S.CORR.poll(force=True)
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertIsNone(S._answer_get(REEL, REEL, "find"))


class XMark(Base):
    def test_x_on_the_stored_crown_clears_it(self):
        S._vid_put(REEL, answer(phone=True))
        S._cache_put(REEL, answer())
        fb("wrong", SC)
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertNotIn(REEL, S.CACHE)
        self.assertEqual(tlog("x_drop")[-1]["vid"], 1)
        self.assertIsNone(S._answer_get(REEL, REEL, "find"))

    def test_x_on_another_answer_keeps_the_stored_crown(self):
        S._vid_put(REEL, answer())
        fb("wrong", YT)
        self.assertEqual(crown_of(stored()), SC)

    def test_x_cleared_row_can_be_replaced(self):
        S._vid_put(REEL, answer())
        fb("wrong", SC)
        self.assertTrue(S._vid_put(REEL, answer(YT, fig=90, secs=50.0)))
        self.assertEqual(crown_of(stored()), YT)


class NoCache(Base):
    def test_nocache_hunt_is_shown_fresh_but_never_downgrades_the_store(self):
        S._vid_put(REEL, answer())
        fresh = answer(YT, fig=90, secs=50.0)
        self.assertIsNone(S._hold_best({"key": REEL, "forced": True}, fresh))
        self.assertFalse(S._vid_put(REEL, fresh))
        self.assertEqual(crown_of(stored()), SC)

    def test_nocache_drop_still_skips_the_url_and_sound_layers(self):
        S._cache_put(REEL, answer())
        S._cache_drop(REEL)
        self.assertNotIn(REEL, S.CACHE)
        self.assertIn(REEL, S._NO_SOUND_CACHE)
        S._NO_SOUND_CACHE.discard(REEL)


class CheckMark(Base):
    def test_check_locks_the_stored_answer(self):
        S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
        fb("right", YT)
        self.assertTrue(stored()["user_locked"])
        self.assertEqual(tlog("check_lock")[-1]["why"], "locked_stored")
        # a proven crown found later does NOT replace an answer a user confirmed
        self.assertFalse(S._vid_put(REEL, answer()))
        self.assertIsNotNone(S._hold_best({"key": REEL}, answer()))
        self.assertEqual(crown_of(stored()), YT)

    def test_check_lock_survives_a_deploy_and_an_unsure_flag(self):
        S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
        fb("right", YT)
        stored()["unsure"] = True                    # would be dropped on read if not locked
        S._vid_disk(VK, S.VID_CACHE[VK])
        self.deploy()
        got = S._answer_get(REEL, REEL, "find")
        self.assertEqual(crown_of(got), YT)
        self.assertTrue(got["user_locked"])

    def test_check_on_an_unstored_phone_answer_stores_it_locked(self):
        r = answer(YT, fig=90, phone=True, art="https://evil.example/a.png")
        self.assertFalse(S._vid_put(REEL, r))           # phone-named, not proven: not stored
        self.assertNotIn(VK, S.VID_CACHE)
        fb("right", YT)
        self.assertEqual(tlog("check_lock")[-1]["why"], "locked_recent")
        self.assertEqual(crown_of(stored()), YT)
        self.assertTrue(stored()["user_locked"] and stored()["phone_proven"])
        self.assertIsNone(stored()["art"])

    def test_check_on_a_phone_answer_whose_crown_does_not_vouch_is_refused(self):
        S._vid_put(REEL, answer(YT, fig=90, phone=True, base_song="Not Akai At All"))
        fb("right", YT, song="Not Akai At All")
        self.assertTrue(tlog("check_lock")[-1]["why"].startswith("phone_"))
        self.assertNotIn(VK, S.VID_CACHE)

    def test_check_without_a_crown_locks_the_song_answer(self):
        r = answer(exact=None, candidates=[], secs=12.0)
        S._vid_put(REEL, r)
        fb("right", "")
        self.assertTrue(stored()["user_locked"])

    def test_check_never_unlocks_a_different_locked_row(self):
        S._vid_put(REEL, answer())                       # proven SC
        S._recent_put(VK, answer(YT, fig=90, secs=50.0))  # someone saw YT (a nocache rescan)
        fb("right", YT)
        self.assertEqual(tlog("check_lock")[-1]["why"], "other_locked_stands")
        self.assertEqual(crown_of(stored()), SC)

    def test_check_names_only_an_answer_this_server_gave(self):
        fb("right", "https://soundcloud.com/attacker/anything")
        self.assertEqual(tlog("check_lock")[-1]["why"], "not_seen")
        self.assertNotIn(VK, S.VID_CACHE)

    def test_x_from_any_user_clears_a_check_lock(self):
        S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
        fb("right", YT)
        fb("wrong", YT)
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertTrue(S._vid_put(REEL, answer()))
        self.assertEqual(crown_of(stored()), SC)


if __name__ == "__main__":
    unittest.main(verbosity=1)
