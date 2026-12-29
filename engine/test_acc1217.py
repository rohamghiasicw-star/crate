"""Offline tests for acc-1217 (2026-12-18):
  1. CRATE_POSTED_REUP  a tempo-titled copy heard only at the rates that undo its own tempo word
                        does not take the name from a 5+ window as-posted read (_posted_reup)
  2. CRATE_HUNT_W1      wave 1 always gets one look: a late start past T, and the cap gives a running
                        wave 1 that has landed nothing HUNT_W1_S more (_HuntBudget)
  3. CRATE_TILT_THIN    an as-posted crown is not refused for tilt when the clip is the thinner side
                        of a plain upload (server._crown_contradicts)
No network. run: cd <engine dir> && /usr/bin/python3 test_acc1217.py [-v]"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import crate_engine as E  # noqa: E402


def hit(title, artist="x", rate=1.0, ts=0.0003, key="111", off=0.0, moff=None):
    return {"title": title, "artist": artist, "rate": rate, "timeskew": ts, "key": key,
            "offset": off, "offset_in_master": moff}


# reel DhBDMZoyB9R, live 2026-12-17 20:17: 6 as-posted windows, no track offset
POSTED = [hit("Moonlight #jerseyclub", "TXKUMOON", off=o, ts=t) for o, t in
          ((0, -0.00078), (12, 0.00024), (24, -0.00029), (30, -0.0003), (42, 0.00012), (54, 0.0003))]
RIVAL = [hit("Moonlight (Speed)", "Ren", rate=r, key="222", ts=s) for r, s in
         ((1.18, -0.029), (1.2, -0.013), (1.25, 0.028))]


class PostedReup(unittest.TestCase):
    def setUp(self):
        self.old = E.POSTED_REUP
        E.POSTED_REUP = True

    def tearDown(self):
        E.POSTED_REUP = self.old

    def test_moonlight_fires(self):
        r = E._posted_reup(POSTED[0], POSTED, RIVAL)
        self.assertIsNotNone(r)
        self.assertEqual((r["n"], r["dir"]), (6, "up"))

    def test_off(self):
        E.POSTED_REUP = False
        self.assertIsNone(E._posted_reup(POSTED[0], POSTED, RIVAL))

    def test_needs_five_windows(self):
        self.assertIsNone(E._posted_reup(POSTED[0], POSTED[:4], RIVAL))

    def test_skewed_windows_do_not_count(self):
        bent = [dict(h, timeskew=0.03) for h in POSTED[:3]] + POSTED[3:]
        self.assertIsNone(E._posted_reup(POSTED[0], bent, RIVAL))

    def test_rival_heard_as_posted_is_not_this_case(self):
        self.assertIsNone(E._posted_reup(POSTED[0], POSTED, RIVAL + [hit("Moonlight (Speed)", "Ren", key="222")]))

    def test_rate_that_does_not_undo_the_word(self):
        # a sped-up copy heard at rates < 1 is a clip faster still: the vote decides
        slow = [dict(h, rate=0.85) for h in RIVAL]
        self.assertIsNone(E._posted_reup(POSTED[0], POSTED, slow))

    def test_slowed_copy_heard_below_one(self):
        posted = [dict(h, title="Softcore") for h in POSTED]
        rival = [hit("Softcore (Slowed)", "y", rate=r, key="333") for r in (0.8, 0.85)]
        self.assertIsNotNone(E._posted_reup(posted[0], posted, rival))
        self.assertIsNone(E._posted_reup(posted[0], posted, [dict(h, rate=1.2) for h in rival]))

    def test_other_song_is_the_vote(self):
        # "LV Sandals" vs "Softcore (Sped Up)": the copy is not of the posted song
        posted = [dict(h, title="LV Sandals") for h in POSTED]
        rival = [hit("Softcore (Sped Up)", "y", rate=1.2, key="333")]
        self.assertIsNone(E._posted_reup(posted[0], posted, rival))

    def test_posted_with_tempo_word(self):
        posted = [dict(h, title="Moonlight (Slowed)") for h in POSTED]
        self.assertIsNone(E._posted_reup(posted[0], posted, RIVAL))

    def test_untitled_rival_direction(self):
        rival = [dict(h, title="Moonlight (Remix)") for h in RIVAL]
        self.assertIsNone(E._posted_reup(POSTED[0], POSTED, rival))


class Clock(object):
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def hb(deadline=None):
    c = Clock()
    return E._HuntBudget(25.0, 35.0, t0=c.t, clock=c, deadline=deadline), c


class HuntW1(unittest.TestCase):
    def setUp(self):
        self.old = E.HUNT_W1
        E.HUNT_W1 = True

    def tearDown(self):
        E.HUNT_W1 = self.old

    def test_late_wave1_starts_once(self):
        b, c = hb()
        c.t += 30.0                         # MEGA: past T, nothing scored, wave 1 never ran
        self.assertTrue(b.may_start("dl_wave1"))
        self.assertEqual(b.w1_ext["why"], "late_start")
        self.assertAlmostEqual(b.C, 30.0 + E.HUNT_W1_S)
        self.assertFalse(b.may_start("dl_main"))         # every other wave keeps rule 1
        self.assertEqual(b.skipped, ["dl_main"])

    def test_late_start_off(self):
        E.HUNT_W1 = False
        b, c = hb()
        c.t += 30.0
        self.assertFalse(b.may_start("dl_wave1"))
        self.assertEqual(b.skipped, ["dl_wave1"])

    def test_deadline_bounds_the_grant(self):
        b, c = hb(deadline=1000.0 + 36.0)
        c.t += 30.0                         # 6 s left: under HUNT_W1_MIN
        self.assertFalse(b.may_start("dl_wave1"))
        b2, c2 = hb(deadline=1000.0 + 41.0)
        c2.t += 30.0
        self.assertTrue(b2.may_start("dl_wave1"))
        self.assertAlmostEqual(b2.C, 41.0)

    def test_cap_spares_a_running_wave1_with_nothing_landed(self):
        b, c = hb()
        c.t += 21.0                         # Clarity: wave 1 started before T
        self.assertTrue(b.may_start("dl_wave1"))
        c.t += 14.5                         # the cap is reached, 0 of 14 landed
        self.assertTrue(b.w1_spare())
        self.assertEqual(b.w1_ext["why"], "cap_in_wave1")
        self.assertGreater(b.remaining(), 10.0)
        self.assertFalse(b.w1_spare())      # once

    def test_cap_cuts_when_wave1_landed_a_row(self):
        b, c = hb()
        c.t += 21.0
        b.may_start("dl_wave1")
        b.count_dl("dl_wave1", True)
        c.t += 14.5
        self.assertFalse(b.w1_spare())

    def test_cap_cuts_other_batches(self):
        b, c = hb()
        c.t += 36.0                         # no wave 1 running (fast lane / dl_main)
        self.assertFalse(b.w1_spare())

    def test_evidence_is_today(self):
        b, c = hb()
        b.note(0.9, 0.7)
        c.t += 60.0
        self.assertTrue(b.may_start("dl_wave1"))
        self.assertIsNone(b.w1_ext)

    def test_summary_carries_the_grant(self):
        b, c = hb()
        c.t += 30.0
        b.may_start("dl_wave1")
        self.assertEqual(b.summary()["w1"]["why"], "late_start")


class TiltThin(unittest.TestCase):
    def setUp(self):
        import server as S
        self.S = S
        self.old = S.TILT_THIN
        S.TILT_THIN = True

    def tearDown(self):
        self.S.TILT_THIN = self.old

    def why(self, **kw):
        top = dict({"title": "Moonlight #jerseyclub", "uploader": "tokumoon", "fp": 0.7775,
                    "core": 1.0, "vspeed": 1.0, "bass_delta": -15.02}, **kw)
        return self.S._crown_contradicts(top, "as posted", None, measured=None, tilt_readable=True)

    def test_thin_clip_plain_upload_is_crowned(self):
        self.assertIsNone(self.why())

    def test_off_is_the_old_refusal(self):
        self.S.TILT_THIN = False
        self.assertIn("tilt", self.why() or "")

    def test_clip_with_more_bass_is_still_refused(self):
        self.assertIn("tilt", self.why(bass_delta=15.0) or "")

    def test_boost_titled_upload_is_still_refused(self):
        self.assertIn("tilt", self.why(title="Moonlight #jerseyclub (Bass Boosted)") or "")

    def test_weak_fp_is_still_refused(self):
        self.assertIn("tilt", self.why(fp=0.66) or "")

    def test_off_speed_upload_is_still_refused(self):
        # DgxgDx4s7pi, test box: phonkspeciallist "STRUCT (Slowed + Reverb)" bass_delta -9.51,
        # fp 0.8118 at vspeed 1.039 must stay refused; the 1.000 upload passes
        t = "UdieNnx - STRUCT (Slowed + Reverb) phonkspeciallist"
        self.assertFalse(self.S._tilt_thin({"bass_delta": -9.51, "fp": 0.8118, "vspeed": 1.039}, t))
        self.assertTrue(self.S._tilt_thin({"bass_delta": -17.13, "fp": 0.7222, "vspeed": 1.0},
                                          "STRUCT (Tiktok Version) user-491180053"))
        self.assertFalse(self.S._tilt_thin({"bass_delta": -17.13, "fp": 0.7222, "vspeed": 1.0,
                                            "vspeed_locked": 1.05}, "STRUCT (Tiktok Version)"))

    def test_small_gap_untouched(self):
        self.assertIsNone(self.why(bass_delta=-5.0))


if __name__ == "__main__":
    unittest.main()
