"""Offline tests for CRATE_SHZ_MOFF (shz-moff-1217): the server Shazam (shazamio) answer keeps its
match offset, corrected to the probe's start (shazamio_core signs the middle 10 s of a longer
probe), and SEEK reads it when the phone's own offset is absent. Raw offsets are the ones shazamio
returned on the test box for Everyday Bro (vt.tiktok.com/ZSGu8G6fu, 17 Dec 2026); the phone's
ShazamKit placed the same windows at 6.38 / 12.385 / 18.378.
No network, no Shazam: synthetic silent wavs of the probe lengths.
run: /usr/bin/python3 test_shz_moff.py"""
import os
import shutil
import sys
import tempfile
import unittest
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.pop("CRATE_TIMING", None)
sys.path.insert(0, HERE)
import find_song as F           # noqa: E402
import crate_engine as E        # noqa: E402

TMP = tempfile.mkdtemp(prefix="shzmoff.")


def wav(secs, sr=44100):
    p = os.path.join(TMP, "w%.2f.wav" % secs)
    with wave.open(p, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes(b"\x00\x00" * int(round(secs * sr)))
    return p


def out(offset, ts=0.0, title="It's Everyday Bro (feat. Team 10)"):
    return {"track": {"title": title, "subtitle": "Jake Paul", "key": "358220638", "url": "u", "images": {}},
            "matches": [{"id": "358220638", "offset": offset, "timeskew": ts, "frequencyskew": 0.0}]}


# (probe length s, clip offset s, raw shazamio offset, track time of the clip's start)
MEASURED = [(12.0, 0.0, 7.377017578, 6.38), (12.0, 6.0, 13.384140625, 12.385),
            (6.495, 12.0, 18.380066406, 18.378), (18.5, 0.0, 10.627131835, 6.38),
            (16.0, 0.0, 9.381594726, 6.38), (10.0, 3.0, 9.381594726, 9.38)]


class ShzMoff(unittest.TestCase):
    def setUp(self):
        self._f = F.SHZ_MOFF

    def tearDown(self):
        F.SHZ_MOFF = self._f

    def test_measured_offsets_land_on_the_phone_values(self):
        for secs, off, raw, truth in MEASURED:
            a = F._shazamio_answer(out(raw), wav(secs))
            self.assertAlmostEqual(a["srv_moff"], truth, delta=0.02, msg=(secs, off))

    def test_flag_off_and_no_path_keep_the_old_answer(self):
        F.SHZ_MOFF = False
        a = F._shazamio_answer(out(7.377), wav(12.0))
        self.assertNotIn("srv_moff", a)
        F.SHZ_MOFF = True
        self.assertNotIn("srv_moff", F._shazamio_answer(out(7.377)))
        self.assertNotIn("srv_moff", F._shazamio_answer(out(7.377), os.path.join(TMP, "missing.wav")))
        a = F._shazamio_answer({"track": out(1.0)["track"], "matches": []}, wav(12.0))
        self.assertNotIn("srv_moff", a)
        self.assertIsNone(F._shazamio_answer({}, wav(12.0)))

    def test_old_keys_unchanged(self):
        F.SHZ_MOFF = False
        old = F._shazamio_answer(out(7.377, ts=0.0004), wav(12.0))
        F.SHZ_MOFF = True
        new = F._shazamio_answer(out(7.377, ts=0.0004), wav(12.0))
        new.pop("srv_moff")
        self.assertEqual(old, new)
        self.assertNotIn("offset_in_master", new)      # the name vote and POSTED_EXACT never see it

    def test_seek_reads_srv_moff_only_when_the_phone_gave_none(self):
        h = {"title": "t", "key": "k", "offset": 0.0, "rate": 1.0, "timeskew": 0.0, "srv_moff": 6.38}
        self.assertEqual(E.seek_hit_row(h)["moff"], 6.38)
        h["offset_in_master"] = 6.4
        self.assertEqual(E.seek_hit_row(h)["moff"], 6.4)
        self.assertIsNone(E._seek_moff_of({"title": "t"}))

    def test_seek_plan_places_the_clip_from_server_answers(self):
        if not E.SEEK_MOFF:
            self.skipTest("CRATE_SEEK_MOFF off")
        hits = []
        for secs, off, raw, _t in MEASURED[:3]:
            a = F._shazamio_answer(out(raw), wav(secs))
            a.update(offset=off, rate=1.0)
            hits.append(E.seek_hit_row(a))
        plan = E.seek_plan({}, hits)
        self.assertTrue(plan and plan.get("entries"))
        ent = plan["entries"][0]
        self.assertAlmostEqual(ent["m0"], 6.38, delta=0.05)
        self.assertEqual(plan.get("cut"), [])


if __name__ == "__main__":
    try:
        unittest.main(verbosity=2)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
