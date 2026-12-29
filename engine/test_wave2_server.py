"""Offline tests for wave 2 (2026-12-13) server.py pieces. Imports server.py as a module (no HTTP
server, no scan, no Shazam, no network). run: cd <engine dir> && /usr/bin/python3 test_wave2_server.py"""
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="wave2srv.")
TLOG = os.path.join(TMP, "tlog.jsonl")
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "CRATE_PERSIST_CACHE": "0", "PORT": "8989", "ADDIFY_X_ALERT": "0",
                   "CRATE_TIMING": TLOG})
sys.path.insert(0, HERE)
for _k in ("CRATE_BEST_SO_FAR", "CRATE_AUDIO_GATE", "CRATE_RECENT_BUDGET"):
    os.environ.pop(_k, None)     # CACHEBUSY 1218: this file pins the default (30 min, RAM) soft hold
import server as S          # noqa: E402
import verify as V          # noqa: E402

E = S.E
SC = "https://soundcloud.com/arala1320/udiennx-akai-super-slowed"


def rows(stage):
    out = []
    try:
        for ln in open(TLOG):
            d = json.loads(ln)
            if d.get("stage") == stage:
                out.append(d)
    except OSError:
        pass
    return out


class CorrRescue(unittest.TestCase):
    def setUp(self):
        self.old = (E.dl_clip, E.dl_section, V.verify, S.CORR_RESCUE)
        self.src = {"audio": os.path.join(TMP, "clip.wav"), "tmp": TMP}
        open(self.src["audio"], "wb").write(b"x")
        self.score = {"core": 1.0, "fp": 0.9}
        self.dl = []

        def dl(u, dst, seconds=20, timeout=15, **k):
            self.dl.append(("head", u))
            open(dst, "wb").write(b"x")
            return dst

        def sec(u, dst, start, seconds=20, timeout=15, **k):
            self.dl.append(("sec", start))
            open(dst, "wb").write(b"x")
            return dst
        E.dl_clip, E.dl_section = dl, sec
        V.verify = lambda a, b, n=20, **k: dict(self.score)

    def tearDown(self):
        E.dl_clip, E.dl_section, V.verify, S.CORR_RESCUE = self.old

    def corr(self, **k):
        c = {"right_url": SC, "song": "AKAI", "artist": "udiennx"}
        c.update(k)
        return c

    def test_verified_correction_names_the_scan(self):
        r = S._corr_rescue(self.corr(), self.src, "k")
        self.assertEqual(r["song"], "AKAI")
        self.assertEqual(self.dl, [("head", SC)])
        self.assertTrue(rows("corr_rescue")[-1]["ok"])

    def test_low_core_stays_busy(self):
        self.score = {"core": 0.5, "fp": 0.9}
        self.assertIsNone(S._corr_rescue(self.corr(), self.src, "k"))
        self.assertEqual(rows("corr_rescue")[-1]["why"], "did not verify")

    def test_low_fp_stays_busy(self):
        self.score = {"core": 1.0, "fp": 0.60}
        self.assertIsNone(S._corr_rescue(self.corr(), self.src, "k"))

    def test_section_correction_reads_its_section(self):
        r = S._corr_rescue(self.corr(at=64.0), self.src, "k")
        self.assertEqual(r["at"], 64.0)
        self.assertEqual(self.dl, [("sec", 64.0)])

    def test_section_correction_slides_when_the_first_read_misses(self):
        seq = iter([{"core": 0.3, "fp": 0.5}, {"core": 1.0, "fp": 0.85}])
        V.verify = lambda a, b, n=20, **k: next(seq)
        r = S._corr_rescue(self.corr(at=64.0), self.src, "k")
        self.assertEqual(r["at"], 61.0)

    def test_youtube_row_is_left_alone(self):
        self.assertIsNone(S._corr_rescue(self.corr(right_url="https://www.youtube.com/watch?v=x"),
                                         self.src, "k"))
        self.assertEqual(self.dl, [])

    def test_no_song_no_title_no_rescue(self):
        self.assertIsNone(S._corr_rescue(self.corr(song=None), self.src, "k"))
        self.assertEqual(rows("corr_rescue")[-1]["why"], "no song")

    def test_entry_without_song_shows_its_title_without_speed_tags(self):
        # 29 of 39 live entries carry no song (all 4 rate_limited reels of 12-07..12-13)
        r = S._corr_rescue(self.corr(song=None, artist=None,
                                     right_title="UdieNnx - AKAI (Super Slowed + Reverb)"),
                           self.src, "k")
        self.assertEqual((r["song"], r["artist"]), ("UdieNnx - AKAI", ""))

    def test_corr_song_shapes(self):
        self.assertEqual(S._corr_song({"right_title": "pupsies misery sped up"}), ("pupsies misery", ""))
        self.assertEqual(S._corr_song({"right_title": "Ransom (feat. Juice WRLD) - Lil Tecca"}),
                         ("Ransom (feat. Juice WRLD) - Lil Tecca", ""))
        self.assertEqual(S._corr_song({"song": "AKAI", "artist": "UdieNnx", "right_title": "x"}),
                         ("AKAI", "UdieNnx"))

    def test_flag_off(self):
        S.CORR_RESCUE = False
        self.assertIsNone(S._corr_rescue(self.corr(), self.src, "k"))
        self.assertEqual(self.dl, [])

    def test_failed_download_stays_busy(self):
        E.dl_clip = lambda *a, **k: None
        self.assertIsNone(S._corr_rescue(self.corr(), self.src, "k"))
        self.assertEqual(rows("corr_rescue")[-1]["why"], "no download")


class LyricNoWait(unittest.TestCase):
    def setUp(self):
        self.old = S.LYRIC_NOWAIT

    def tearDown(self):
        S.LYRIC_NOWAIT = self.old

    def test_default_on(self):
        self.assertTrue(self.old)

    def test_unfinished_lane_is_not_waited_on(self):
        from concurrent.futures import Future
        S.LYRIC_NOWAIT = True
        t = time.time()
        self.assertEqual(S._lyric_join(Future()), {"none": "not ready"})
        self.assertLess(time.time() - t, 0.2)

    def test_finished_lane_is_read(self):
        from concurrent.futures import Future
        S.LYRIC_NOWAIT = True
        f = Future()
        f.set_result({"song": "Nonstop"})
        self.assertEqual(S._lyric_join(f), {"song": "Nonstop"})

    def test_flag_off_waits_as_before(self):
        from concurrent.futures import Future
        S.LYRIC_NOWAIT = False
        old = S.LYRIC_JOIN
        S.LYRIC_JOIN = 0.3
        try:
            t = time.time()
            self.assertEqual(S._lyric_join(Future()), {"none": "TimeoutError"})
            self.assertGreaterEqual(time.time() - t, 0.25)
        finally:
            S.LYRIC_JOIN = old


VK = "ig:Dgt_4yINZ5f"
REEL = "https://www.instagram.com/reel/Dgt_4yINZ5f/"
CROWN = "https://www.youtube.com/watch?v=Y9PFExaF1xY"


def answer(**kw):
    r = {"result": "found", "url": REEL, "vkey": VK, "base_song": "AKAI",
         "base_artist": "UdieNnx", "speed": "slowed ~0.80x", "edits_pending": False,
         "exact": {"url": CROWN, "title": "UdieNnx - AKAI (super slowed)", "core": 1.0,
                   "fp": 0.71, "fig": 90, "uploader": "UdieNnx"},
         "candidates": [{"url": CROWN}], "hunted": True,
         "shazam": "https://evil.example/x", "art": "https://evil.example/a.jpg"}
    r.update(kw)
    return r


class _Store(unittest.TestCase):
    def setUp(self):
        S.VID_CACHE.clear()
        S.CACHE.clear()
        self._disk = S._vid_disk
        self.disk = []
        S._vid_disk = lambda vk, e: self.disk.append(vk)
        self._dead = S._source_is_dead
        S._source_is_dead = lambda u: False
        self.flags = (S.PHONE_FIG90, S.SOFT_CACHE, S.VC.SOFT_TTL_S)

    def tearDown(self):
        S._vid_disk = self._disk
        S._source_is_dead = self._dead
        S.PHONE_FIG90, S.SOFT_CACHE, S.VC.SOFT_TTL_S = self.flags
        S.VID_CACHE.clear()


class PhoneFig90(_Store):
    def test_fig90_phone_crown_is_kept_and_scrubbed(self):
        r = answer(_phone_named=True)
        self.assertTrue(S._vid_put(REEL, r))
        e = S.VID_CACHE[VK]
        self.assertTrue(e["res"]["phone_proven"])
        self.assertIsNone(e["res"]["shazam"])
        self.assertIsNone(e["res"]["art"])
        self.assertNotIn("_phone_named", e["res"])
        self.assertEqual(rows("vid_store")[-1]["why"], "phone_fig90")

    def test_fig90_is_not_locked(self):
        self.assertFalse(S._locked(answer()))
        self.assertTrue(S._may_replace(answer(), answer(exact=dict(answer()["exact"], fig=100))))

    def test_phone_fetched_fig90_stays_out(self):
        r = answer(_phone_named=True, _phone_fetched=True)
        self.assertFalse(S._vid_put(REEL, r))
        self.assertNotIn(VK, S.VID_CACHE)

    def test_fig80_phone_crown_stays_out(self):
        r = answer(_phone_named=True, exact=dict(answer()["exact"], fig=80))
        self.assertFalse(S._vid_put(REEL, r))
        self.assertNotIn(VK, S.VID_CACHE)

    def test_crown_must_name_the_song(self):
        r = answer(_phone_named=True, exact=dict(answer()["exact"], title="Some Other Track"))
        self.assertFalse(S._vid_put(REEL, r))
        self.assertEqual(rows("vid_skip")[-1]["why"], "phone_named")

    def test_flag_off(self):
        S.PHONE_FIG90 = False
        self.assertFalse(S._vid_put(REEL, answer(_phone_named=True)))
        self.assertNotIn(VK, S.VID_CACHE)

    def test_x_drops_it(self):
        S._vid_put(REEL, answer(_phone_named=True))
        S._x_drop({"kind": "result", "verdict": "wrong", "url": REEL, "crown_url": CROWN})
        self.assertNotIn(VK, S.VID_CACHE)


class SoftCache(_Store):
    def unsure(self, **kw):
        return answer(exact=None, unsure=True, weak_exact=0.58, **kw)

    def test_no_crown_answer_is_held_in_ram(self):
        self.assertFalse(S._vid_put(REEL, self.unsure()))      # not a stored answer
        e = S.VID_CACHE[VK]
        self.assertTrue(e["soft"] and e["res"]["soft_cache"])
        self.assertEqual(self.disk, [])                         # never on disk
        self.assertIsNotNone(S._vid_get(VK, check_dead=False))
        self.assertTrue(S._answer_peek(REEL, REEL))

    def test_expires_after_the_soft_ttl(self):
        S._vid_put(REEL, self.unsure())
        S.VID_CACHE[VK]["t"] -= S.VC.SOFT_TTL_S + 1
        self.assertIsNone(S._vid_get(VK, check_dead=False))
        self.assertNotIn(VK, S.VID_CACHE)

    def test_any_x_drops_it(self):
        S._vid_put(REEL, self.unsure())
        S._x_drop({"kind": "result", "verdict": "wrong", "url": REEL,
                   "crown_url": "https://soundcloud.com/a/b"})
        self.assertNotIn(VK, S.VID_CACHE)

    def test_a_real_answer_replaces_it(self):
        S._vid_put(REEL, self.unsure())
        weaker = answer(exact=dict(answer()["exact"], fig=70))
        self.assertTrue(S._vid_put(REEL, weaker))
        self.assertFalse(S.VID_CACHE[VK].get("soft"))
        self.assertEqual(self.disk, [VK])

    def test_never_over_a_stored_answer(self):
        self.assertTrue(S._vid_put(REEL, answer()))
        S._vid_put(REEL, self.unsure())
        self.assertFalse(S.VID_CACHE[VK].get("soft"))

    def test_phone_named_and_cut_short_stay_out(self):
        for r in (self.unsure(_phone_named=True), self.unsure(hunt_budget={"T": 25})):
            S.VID_CACHE.clear()
            S._vid_put(REEL, r)
            self.assertNotIn(VK, S.VID_CACHE)

    def test_hold_best_never_serves_soft_over_a_new_hunt(self):
        S._vid_put(REEL, self.unsure())
        self.assertIsNone(S._hold_best({"key": REEL}, answer(exact=None, unsure=True)))

    def test_flag_off(self):
        S.SOFT_CACHE = False
        S._vid_put(REEL, self.unsure())
        self.assertNotIn(VK, S.VID_CACHE)


if __name__ == "__main__":
    unittest.main()
