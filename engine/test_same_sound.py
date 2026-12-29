"""Offline tests for CRATE_SAME_SOUND (onesong-1221): an upload refused for its title alone, whose own
audio is the clip's at the clip's speed, is offered again when nothing else passed. No network.
    python3 test_same_sound.py"""
import copy
import json
import os
import random
import socket
import tempfile
import time
import unittest

os.environ.setdefault("CRATE_DATA_DIR", tempfile.mkdtemp(prefix="same_sound_"))
import crate_engine as E  # noqa: E402
import server as S  # noqa: E402

SPEEDCLAIM = "nothing measured a speed shift on this clip, candidate titles itself a speed edit"
OFFICIAL = "candidate is the official release, not an edit of it"


def row(title, fp=0.93, core=1.0, v=1.0, i=0, **kw):
    r = {"title": title, "uploader": "someone", "url": "https://soundcloud.com/p/t%d" % i,
         "source": "soundcloud", "core": core, "fp": fp, "arr": 0.6, "vspeed": v, "vspeed_locked": None,
         "speed_conf": 0.8, "bass_delta": 0.4, "cand_tilt": 0.0, "slope_delta": 0.1, "editmatch": True,
         "final": 0.9, "score": 0.5, "plays": 100, "not_other": True}
    r.update(kw)
    return r


class Base(unittest.TestCase):
    def setUp(self):
        self._f, S.SAME_SOUND = S.SAME_SOUND, True

    def tearDown(self):
        S.SAME_SOUND = self._f


class Bar(Base):
    def test_a_proven_row_refused_for_its_title(self):
        self.assertTrue(S._same_sound(row("x (slowed + reverb)"), SPEEDCLAIM))
        self.assertTrue(S._same_sound(row("x (Official Video)"), OFFICIAL))

    def test_off_means_off(self):
        S.SAME_SOUND = False
        self.assertFalse(S._same_sound(row("x (slowed + reverb)"), SPEEDCLAIM))

    def test_only_the_two_title_refusals(self):
        for why in ("clip plays 6% faster than this upload, so it is a different edit of the same recording",
                    "candidate tilt is 23.1 dB off the clip's own EQ",
                    "its fingerprint match (fp 0.545) is at the level unrelated songs reach",
                    "the time-reversed copy of this upload scores as high as the upload itself",
                    "this upload is the original recording"):
            self.assertFalse(S._same_sound(row("x (slowed)"), why), why)

    def test_the_audio_bar(self):
        self.assertFalse(S._same_sound(row("x (slowed)", fp=0.79), SPEEDCLAIM))
        self.assertFalse(S._same_sound(row("x (slowed)", core=0.99), SPEEDCLAIM))
        self.assertFalse(S._same_sound(row("x (slowed)", v=1.02), SPEEDCLAIM))       # 2% off the clip
        self.assertFalse(S._same_sound(row("x (slowed)", v=0.981), SPEEDCLAIM))      # DfN9zIRyEh3
        self.assertFalse(S._same_sound(row("x (slowed)", vspeed_locked=1.03), SPEEDCLAIM))
        self.assertTrue(S._same_sound(row("x (slowed)", v=1.002), SPEEDCLAIM))       # ZSGmDNaxq

    def test_a_speed_nobody_measured_is_not_the_clips_speed(self):
        self.assertFalse(S._same_sound(row("x (slowed)", speed_conf=0.04), SPEEDCLAIM))
        self.assertFalse(S._same_sound(row("x (slowed)", speed_conf=None), SPEEDCLAIM))
        self.assertTrue(S._same_sound(row("x (slowed)", speed_conf=None, vspeed_locked=1.0), SPEEDCLAIM))

    def test_broken_numbers_never_pass(self):
        for kw in ({"fp": None}, {"core": None}, {"v": None}, {"v": 0}, {"fp": "x"}):
            self.assertFalse(S._same_sound(row("x (slowed)", **kw), SPEEDCLAIM), kw)

    def test_the_other_rules_still_read_the_row(self):
        t = row("Song (slowed + reverb)", bass_delta=23.0)
        self.assertIn("tilt", S._crown_contradicts(t, "as posted", None, title_rules=False) or "")
        self.assertIsNone(S._crown_contradicts(row("Song (slowed)"), "as posted", None, title_rules=False))
        self.assertIn("speed edit", S._crown_contradicts(row("Song (slowed)"), "as posted", None))


class Hunt(Base):
    """_phase2 end to end on a made-up pool: find_edit and the network are stubbed."""

    def setUp(self):
        super().setUp()
        self.saved = {k: getattr(S, k) for k in ("_url_is_dead", "_time_reversed_null", "_floor_align",
                                                 "_creator_attach", "_official_refs", "_version_ladder")}
        self.null = set()
        S._url_is_dead = lambda u: False
        S._time_reversed_null = lambda a, url, core, seek=None, **k: (
            "the time-reversed copy of this upload scores as high as the upload itself"
            if url in self.null else None)
        S._floor_align = lambda *a, **k: None
        S._creator_attach = lambda *a, **k: None
        S._official_refs = lambda *a, **k: []
        S._version_ladder = lambda *a, **k: None         # it searches for a card picture
        self.fe, self.con, self.cc = E.find_edit, socket.socket.connect, socket.create_connection

        def blocked(*a, **k):
            raise OSError("network blocked")
        socket.socket.connect, socket.create_connection = blocked, blocked
        self.n = 0

    def tearDown(self):
        for k, f in self.saved.items():
            setattr(S, k, f)
        E.find_edit, socket.socket.connect, socket.create_connection = self.fe, self.con, self.cc
        super().tearDown()

    def run_pool(self, pool, on=True, label="as posted", mdir=None, title="Give Me Everything", artist="Pitbull"):
        S.SAME_SOUND = on
        self.n += 1

        async def fe(*a, **k):
            return {"ranked": copy.deepcopy(pool), "decisive": False, "ref_paths": [], "tmp": None}
        E.find_edit = fe
        st = tempfile.mkdtemp(prefix="ss_")
        res = {"result": "found", "speed": label, "base_song": title, "base_artist": artist}
        ctx = {"src": {"audio": os.path.join(st, "none.wav"), "tmp": st, "handle": None},
               "fp": {"songs": [], "k": 1}, "res": res, "key": "k%d" % self.n, "t0": time.time(),
               "url": "https://vt.tiktok.com/x/", "base_title": title, "base_artist": artist,
               "edit_label": label, "mdir": mdir, "hint_texts": [], "shazam_reliable": True}
        S._phase2(ctx)
        r = dict(ctx["res"])
        r.pop("secs", None)
        return r

    def test_speed_title_is_crowned_only_when_on(self):          # DhHGZ0Bhie6
        pool = [row("Pitbull - Give Me Everything (slowed + reverb + lyrics)", fp=0.52, core=0.027, i=1),
                row("Light Triad - Give Me Everything Tonight (slowed + reverb)", fp=0.931, i=2)]
        self.assertIsNone(self.run_pool(pool, on=False).get("exact"))
        self.assertEqual(self.run_pool(pool)["exact"]["url"], pool[1]["url"])

    def test_official_title_is_crowned_only_when_on(self):       # DhIUgfZou6R
        pool = [row("Baby Hamo (Official Video Music)", fp=0.953, i=1)]
        off = self.run_pool(pool, on=False, title="Baby Hamo", artist="3a2rab")
        on = self.run_pool(pool, title="Baby Hamo", artist="3a2rab")
        self.assertIsNone(off.get("exact"))
        self.assertEqual(on["exact"]["url"], pool[0]["url"])
        self.assertFalse(on.get("crown_rejected"))

    def test_the_reversed_copy_still_refuses(self):
        pool = [row("Give Me Everything (slowed)", i=1)]
        self.null = {pool[0]["url"]}
        self.assertIsNone(self.run_pool(pool).get("exact"))

    def test_tilt_still_refuses(self):
        self.assertIsNone(self.run_pool([row("Give Me Everything (slowed)", bass_delta=23.0, i=1)]).get("exact"))

    def test_a_row_that_passed_the_gates_keeps_the_crown(self):
        pool = [row("Give Me Everything", fp=0.70, i=1), row("Give Me Everything (slowed)", fp=0.97, i=2)]
        a, b = self.run_pool(pool, on=False), self.run_pool(pool)
        self.assertEqual(a["exact"]["url"], pool[0]["url"])
        self.assertEqual(json.dumps(a, sort_keys=True, default=str), json.dumps(b, sort_keys=True, default=str))

    def test_random_pools(self):
        """On 1,500 random pools: a scan that had an exact answer is byte for byte the same with the flag
        on; a new one is always a title-refused row over the whole bar."""
        rnd = random.Random(21)
        T = ["Give Me Everything (slowed + reverb)", "Give Me Everything (Official Video)", "Give Me Everything",
             "Give Me Everything sped up", "Pitbull - Give Me Everything lyrics", "Other Song (slowed)"]
        new = same = 0
        for k in range(1500):
            pool = [row(rnd.choice(T) + " %d" % i, i=i, fp=round(rnd.uniform(0.45, 0.98), 3),
                        core=rnd.choice([1.0, 1.0, round(rnd.uniform(0.2, 1), 3)]),
                        v=rnd.choice([1.0, 1.0, 1.004, round(rnd.uniform(0.75, 1.3), 3)]),
                        speed_conf=rnd.choice([0.5, 0.02]), bass_delta=round(rnd.uniform(-14, 14), 1))
                    for i in range(rnd.randint(1, 5))]
            self.null = {r["url"] for r in pool if rnd.random() < 0.1}
            lab = rnd.choice([("as posted", None), ("slowed ~0.84x", "slowed")])
            a, b = self.run_pool(pool, on=False, label=lab[0], mdir=lab[1]), self.run_pool(pool, label=lab[0], mdir=lab[1])
            if a.get("exact"):
                self.assertEqual(json.dumps(a, sort_keys=True, default=str), json.dumps(b, sort_keys=True, default=str))
                same += 1
            elif b.get("exact"):
                r = next(x for x in pool if x["url"] == b["exact"]["url"])
                self.assertTrue(r["fp"] >= 0.80 and r["core"] >= 0.999 and abs(r["vspeed"] - 1) <= 0.0101
                                and r["speed_conf"] >= 0.10 and r["url"] not in self.null, r)
                self.assertTrue(S._OFFICIAL.search(r["title"]) or S._SPEED_CLAIM.search(r["title"]), r)
                new += 1
        self.assertGreater(same, 40)
        self.assertGreater(new, 8)


if __name__ == "__main__":
    unittest.main()
