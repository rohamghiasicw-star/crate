"""Offline tests for the four gate fixes of 2026-12-10 (branch gates-2026-12-10):
  1. CRATE_SEEK_SLIDE  whole-upload read when Shazam gave no track offset (seek_plan, _SeekRun,
                       seek_settle's head-matched rule)
  2. speedclaim        Shazam's own entry carries the speed word (_named_speed_ok)
  3. IG withheld       logged-out embed with no music info hunts (ig._embed_music, _edit_worthy)
  4. recall landed     the join gives a landed lane row's verify a short grace (_RecallLane.join)
No network. run: /usr/bin/python3 test_gates_1210.py"""
import shutil
import tempfile
import threading
import time
import unittest

import crate_engine as E
import ig
import server as S
import verify as V


class IgWithheld(unittest.TestCase):
    def test_null_music_info_is_withheld(self):
        m = ig._embed_music({"clips_music_attribution_info": None, "owner": {"username": "laliga"}})
        self.assertEqual(m["title"], "Original audio")
        self.assertTrue(m["withheld"])
        self.assertFalse(m["is_original"])

    def test_present_music_info_is_unchanged(self):
        m = ig._embed_music({"clips_music_attribution_info": {
            "artist_name": "editzbyjy", "song_name": "Original audio", "uses_original_audio": True}})
        self.assertFalse(m["withheld"])
        self.assertTrue(m["is_original"])
        m = ig._embed_music({"clips_music_attribution_info": {
            "artist_name": "Travis Scott", "song_name": "HIGHEST IN THE ROOM"}})
        self.assertFalse(m["withheld"])
        self.assertFalse(m["is_original"])

    def test_withheld_credit_is_edit_worthy(self):
        src = {"platform": "instagram", "is_original": False, "credit_withheld": True,
               "credit_title": "Original audio", "credit_author": "laliga"}
        self.assertTrue(S._edit_worthy(src, {"rate": 1.0}))
        src["credit_withheld"] = False
        self.assertFalse(S._edit_worthy(src, {"rate": 1.0}))


class SpeedClaim(unittest.TestCase):
    def _why(self, title, named):
        return S._crown_contradicts({"title": title, "uploader": "", "bass_delta": 0.0},
                                    "as posted", None, measured=None, named=named)

    def test_same_direction_as_the_named_entry_is_consistent(self):
        self.assertIsNone(self._why("FOCUS 2 (Slowed)", "FOCUS II (Slowed)"))
        self.assertIsNone(self._why("pupsies misery sped up", "Misery. (sped up)"))
        self.assertIsNone(self._why("FOCUS (VERY Slowed & Reverb)", "FOCUS II (Slowed)"))

    def test_off_speed_upload_still_refuses(self):
        r = S._crown_contradicts({"title": "quietshadow - FOCUS (slowed)", "uploader": "",
                                  "vspeed": 0.9625}, "as posted", None, named="FOCUS II (Slowed)")
        self.assertTrue(r.endswith("candidate titles itself a speed edit"))
        self.assertIsNone(S._crown_contradicts({"title": "FOCUS 2 (Slowed)", "uploader": "",
                                                "vspeed": 1.0193}, "as posted", None,
                                               named="FOCUS II (Slowed)"))

    def test_plain_named_entry_still_refuses(self):
        self.assertTrue(self._why("Struct (slowed + reverb)", "Struct").endswith(
            "candidate titles itself a speed edit"))
        self.assertTrue(self._why("FOCUS 2 (Slowed)", None))

    def test_opposite_or_mixed_direction_still_refuses(self):
        self.assertTrue(self._why("Misery (Slowed)", "Misery. (sped up)"))
        self.assertTrue(self._why("Misery sped up x slowed mix", "Misery. (sped up)"))
        self.assertTrue(self._why("FOCUS 2 nightcore", "FOCUS II (Slowed)"))

    def test_other_rules_unchanged(self):
        r = S._crown_contradicts({"title": "FOCUS 2 (Slowed) official audio", "uploader": ""},
                                 "as posted", None, named="FOCUS II (Slowed)")
        self.assertTrue(r.startswith("candidate is the official release"))


class SlidePlan(unittest.TestCase):
    def test_no_offsets_gives_a_slide_only_plan(self):
        p = E.seek_plan({"title": "Struct", "rate": 0.8}, [])
        self.assertEqual(p["entries"], [])
        self.assertEqual(p["slide"]["tkey"], E._title_key("Struct"))
        self.assertAlmostEqual(p["slide"]["s"], 1.25, places=3)
        run = E._SeekRun(p)
        self.assertIsNotNone(run.slide)
        self.assertIsNone(run.entry_for("UdieNnx - STRUCT (super slowed + reverb)"))
        self.assertTrue(run._names_slide("UdieNnx - STRUCT (super slowed + reverb)"))
        self.assertFalse(run._names_slide("gelly (Live)"))

    def test_an_entry_for_the_named_song_means_no_slide(self):
        hits = [{"title": "Struct", "sid": 1, "off": 0.0, "rate": 0.8, "ts": 0.0, "moff": 40.0},
                {"title": "Struct", "sid": 1, "off": 6.0, "rate": 0.8, "ts": 0.0, "moff": 47.5}]
        p = E.seek_plan({"title": "Struct", "rate": 0.8}, hits)
        self.assertTrue(p["entries"])
        self.assertIsNone(p["slide"])

    def test_flag_off(self):
        old = E.SEEK_SLIDE
        E.SEEK_SLIDE = False
        try:
            self.assertIsNone(E.seek_plan({"title": "Struct", "rate": 0.8}, []))
        finally:
            E.SEEK_SLIDE = old

    def test_slide_rescore_skips_unrelated_heads_and_respects_the_cap(self):
        run = E._SeekRun(E.seek_plan({"title": "Struct", "rate": 0.8}, []))
        ctx = {"fp": [1, 2, 3], "s": None}
        far = {"core": 0.2, "fp": 0.55}
        # neither a near miss nor a title hit: never read
        self.assertIsNone(run.slide_rescore({"title": "gelly", "url": "u"}, far, "c", ctx, "/t", 0))
        # a matched head is kept as the group's reference, no fetch
        out = run.slide_rescore({"title": "Struct sped up", "url": "u"}, {"core": 0.9, "fp": 0.7},
                                "c", ctx, "/t", 0)
        self.assertEqual((out["meas"], out["head_ok"]), ("head", True))
        self.assertEqual(run.slides, 0)
        # cap: title-only rows stop at SLIDE_MAX - SLIDE_RESERVE, near misses use the reserve
        run.slides = E.SLIDE_MAX - E.SLIDE_RESERVE
        self.assertIsNone(run.slide_rescore({"title": "Struct x", "url": "u"}, far, "c", ctx,
                                            "/t", 0))
        run.slides = E.SLIDE_MAX
        self.assertIsNone(run.slide_rescore({"title": "zzz", "url": "u"},
                                            {"core": 0.45, "fp": 0.6}, "c", ctx, "/t", 0))
        # once a head settled the clip nothing is read
        run.slides, run.settled = 0, True
        self.assertIsNone(run.slide_rescore({"title": "Struct", "url": "u"}, far, "c", ctx,
                                            "/t", 0))


class SlideJoin(unittest.TestCase):
    def test_join_hands_finished_reads_to_rows_and_skips_running_ones(self):
        import concurrent.futures as cf
        run = E._SeekRun(E.seek_plan({"title": "Struct", "rate": 0.8}, []))
        done, running = cf.Future(), cf.Future()
        done.set_result({"entry": "struct", "meas": "section", "head_ok": False, "adopt": True,
                         "fp": 0.81, "v": {}, "path": "/x", "row": {}})
        a = {"url": "a", "_slide_fut": done, "_slide_head": {"v": {}, "path": "/h"}}
        b = {"url": "b", "_slide_fut": running, "_slide_head": {"v": {}, "path": "/h"}}
        old = E.SLIDE_JOIN_WAIT
        E.SLIDE_JOIN_WAIT = 0.2
        try:
            t0 = time.time()
            self.assertEqual(run.slide_join([a, b]), 1)
            self.assertLess(time.time() - t0, 1.0)
        finally:
            E.SLIDE_JOIN_WAIT = old
        self.assertEqual(a["_seek"]["state"], "head")
        self.assertTrue(a["_seek"]["sec"]["adopt"])
        self.assertNotIn("_seek", b)
        self.assertNotIn("_slide_fut", b)
        self.assertEqual(run.slide_late, 1)


class SlideSettle(unittest.TestCase):
    def _row(self, title, head_fp, sec_fp=None, head_ok=False):
        hv = {"fp": head_fp, "core": 0.9 if head_ok else 0.45, "spectral": 0.5, "arr": 0.3,
              "score": 0.5, "same": False, "speed": 1.0, "bass_delta": 0.0, "lag": 0.0,
              "clip_tilt": 0.0, "cand_tilt": 0.0}
        c = {"title": title, "url": title, "fp": head_fp, "core": hv["core"]}
        sec = None
        if sec_fp is not None:
            sv = dict(hv, fp=sec_fp, core=1.0)
            sec = {"v": sv, "path": "/nonexistent", "fp": sec_fp, "core": 1.0,
                   "row": {"seek_at": 90.0, "seek_clip_at": None, "core_head": hv["core"],
                           "fp_head": head_fp, "seek_slide": True}}
            c.update(fp=sec_fp, core=1.0, seek_at=90.0)
        c["_seek"] = {"entry": "struct", "meas": "head" if head_ok else "section",
                      "head_ok": head_ok, "mix": False, "head": {"v": hv, "path": "/nonexistent"},
                      "sec": sec, "state": "section" if sec else "head", "slide": True}
        return c

    def setUp(self):
        E._SEEK_TLS.run = E._SeekRun(E.seek_plan({"title": "Struct", "rate": 0.8}, []))

    def tearDown(self):
        E._SEEK_TLS.run = None

    def test_a_slid_row_must_beat_head_matched_rows(self):
        slid = self._row("Struct super slowed", 0.63, sec_fp=0.70)
        ref = self._row("Struct", 0.69, head_ok=True)
        E.seek_settle([slid, ref], "test")
        self.assertEqual(slid["_seek"]["state"], "head")        # 0.70 <= 0.69 + 0.03
        self.assertNotIn("seek_at", slid)
        slid2 = self._row("Struct super slowed", 0.63, sec_fp=0.82)
        E.seek_settle([slid2, ref], "test")
        self.assertEqual(slid2["_seek"]["state"], "section")
        self.assertEqual(slid2["fp"], 0.82)

    def test_without_head_matched_rows_the_slid_row_stands(self):
        slid = self._row("Struct super slowed", 0.63, sec_fp=0.81)
        E.seek_settle([slid], "test")
        self.assertEqual(slid["_seek"]["state"], "section")


class LandedGrace(unittest.TestCase):
    """_RecallLane.join gives a lane row whose download landed a short wait for its verify,
    mashup rows included; a row still downloading is not waited for."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._dl, self._vf = E.dl_clip, E._verify.verify
        self.release = threading.Event()

        def fake_dl(url, dst, seconds=20, timeout=15, abort=None, ytck=None):
            if "stuck" in url:
                self.release.wait(5)
            V._write_wav(__import__("numpy").zeros(V.SR * 2, dtype="float32"), dst)
            return dst

        def fake_verify(clip, path, seconds=20, clip_ctx=None):
            if "landed" in path or "rc1" in path:
                time.sleep(0.6)                      # the verify of the landed row
            return {"spectral": 0.5, "fp": 0.81, "arr": 0.6, "core": 1.0, "score": 1.0,
                    "same": True, "speed": 1.0, "bass_delta": 0.1, "lag": 0.0,
                    "speed_conf": 0.9, "slope_delta": 0.0, "clip_slope": 0.0,
                    "cand_slope": 0.0, "clip_tilt": 10.0, "cand_tilt": 9.9}
        E.dl_clip, E._verify.verify = fake_dl, fake_verify
        self._eq = E.eq_reread
        E.eq_reread = lambda row, clip: False

    def tearDown(self):
        self.release.set()
        E.dl_clip, E._verify.verify = self._dl, self._vf
        E.eq_reread = self._eq
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_landed_mashup_row_is_taken_stuck_one_is_not(self):
        a = {"title": "ransom mashup", "url": "u-a", "recall_why": "length"}
        b = {"title": "Ransom (edit)", "url": "u-landed", "recall_why": "mashup:layer"}
        c = {"title": "Marvel x Ransom", "url": "u-stuck", "recall_why": "mashup:pair"}
        lane = E._RecallLane("clip.wav", None, self.tmp)
        lane.start([a, b, c])
        time.sleep(0.2)                              # b has landed and is verifying
        t0 = time.time()
        got = lane.join(None)
        took = time.time() - t0
        lane.close()
        urls = sorted(x["url"] for x, _r in got)
        self.assertEqual(urls, ["u-a", "u-landed"])
        self.assertLess(took, E.RECALL_LANDED_WAIT + 0.5)
        self.assertIsNotNone(lane.landed_waited)

    def test_finished_never_waits(self):
        a = {"title": "Highest in the room - outro edit", "url": "u-a", "recall_why": "sc_first:2"}
        c = {"title": "stuck", "url": "u-stuck", "recall_why": "length"}
        lane = E._RecallLane("clip.wav", None, self.tmp)
        lane.start([a, c])
        time.sleep(0.3)
        t0 = time.time()
        got = lane.finished()
        self.assertLess(time.time() - t0, 0.2)
        lane.close()
        self.assertEqual([x["url"] for x, _r in got], ["u-a"])

    def test_grace_off(self):
        old = E.RECALL_LANDED_WAIT
        E.RECALL_LANDED_WAIT = 0.0
        try:
            x = {"title": "Marvel x Ransom", "url": "u-stuck", "recall_why": "mashup:pair"}
            b = {"title": "Ransom (edit)", "url": "u-landed", "recall_why": "mashup:layer"}
            lane = E._RecallLane("clip.wav", None, self.tmp)
            lane.start([x, b])                   # b is rc1: its verify takes 0.6 s
            time.sleep(0.2)
            got = lane.join(None)
            lane.close()
            self.assertEqual(got, [])
        finally:
            E.RECALL_LANDED_WAIT = old


if __name__ == "__main__":
    unittest.main()
