"""Offline tests for CRATE_KEPT_SECTION (onesong-1221): when nothing passed the gates, a verified row whose
proven section seek_settle dropped (another row of the song could not be read) is scored on it again.
No network.   python3 test_kept_section.py"""
import copy
import json
import random
import unittest

import test_same_sound as T
from test_same_sound import E, S, row


def sv(fp=0.916, core=1.0, speed=1.0, conf=0.6, bass=0.5):
    return {"spectral": 0.9, "fp": fp, "arr": 0.6, "core": core, "score": 1.4, "same": True, "speed": speed,
            "bass_delta": bass, "lag": 0.1, "speed_conf": conf, "slope_delta": 0.1, "clip_slope": 0.0,
            "cand_slope": 0.0, "clip_tilt": 0.0, "cand_tilt": 0.0}


def kept(title, i, fp=0.699, core=0.873, sec=None, state="head", meas="section", mix=False, **kw):
    r = row(title, fp=fp, core=core, i=i, **kw)
    r["_seek"] = {"entry": "k", "meas": meas, "head_ok": True, "mix": mix, "state": state,
                  "head": {"v": {}, "path": "/none/h.wav"},
                  "sec": {"v": sec or sv(), "path": "/none/s.wav", "row": {"seek_at": 46.1, "seek_clip_at": None}}}
    return r


class Kept(T.Hunt):
    def setUp(self):
        super().setUp()
        self.k = S.KEPT_SECTION
        self.sp, E._spec_of = E._spec_of, lambda p: None

    def tearDown(self):
        S.KEPT_SECTION, E._spec_of = self.k, self.sp
        super().tearDown()

    def go(self, pool, on, **kw):
        S.KEPT_SECTION = on
        return self.run_pool(pool, on=False, **kw)

    def test_the_reel(self):                                        # DhJ6QZ5AFtF
        kw = {"title": "Who Do You Love? (feat. Drake)", "artist": "YG", "label": "slowed ~0.90x", "mdir": "slowed"}
        pool = [kept("Who Do You Love (Slowed 37Hz)", 1),
                row("YG- Who Do You Love (Bass Boosted)", fp=0.6993, core=0.878, v=0.9002, i=2)]
        self.assertIsNone(self.go(pool, False, **kw).get("exact"))
        on = self.go(pool, True, **kw)
        self.assertEqual(on["exact"]["url"], pool[0]["url"])

    def test_the_bar(self):
        for bad in (dict(sec=sv(fp=0.74)), dict(sec=sv(core=0.99)), dict(sec=sv(speed=0.9811)),
                    dict(sec=sv(speed=1.0193)), dict(sec=sv(conf=0.02)), dict(sec=sv(conf=None)),
                    dict(sec=sv(speed=None)), dict(state="section"), dict(meas="unmeasured"), dict(mix=True)):
            pool = [kept("Give Me Everything x", 1, fp=0.55, core=0.7, **bad)]
            self.assertIsNone(self.go(pool, True).get("exact"), bad)

    def test_every_gate_still_reads_it(self):
        self.assertIsNone(self.go([kept("Give Me Everything (slowed)", 1, fp=0.55)], True).get("exact"))   # title
        self.assertIsNone(self.go([kept("Give Me Everything", 1, fp=0.55, sec=sv(bass=23.0))], True).get("exact"))
        self.assertIsNotNone(self.go([kept("Give Me Everything", 1, fp=0.55)], True).get("exact"))

    def test_the_reversed_copy_refuses_and_the_row_goes_back(self):
        pool = [kept("Give Me Everything", 1, fp=0.55), row("Give Me Everything 2", fp=0.5, core=0.7, i=2)]
        self.null = {pool[0]["url"]}
        a, b = self.go(pool, False), self.go(pool, True)
        self.assertIsNone(b.get("exact"))
        self.assertEqual([(c.get("url"), c.get("fp"), c.get("core")) for c in a.get("candidates") or []],
                         [(c.get("url"), c.get("fp"), c.get("core")) for c in b.get("candidates") or []])

    def test_random_pools(self):
        """1,200 random pools: a scan with an answer is byte for byte the same; a new answer is always a
        kept section over the whole bar."""
        rnd, new, same = random.Random(5), 0, 0
        names = ["Give Me Everything %d", "Give Me Everything (slowed) %d", "Pitbull - Give Me Everything %d", "Other %d"]
        for _ in range(1200):
            pool = [kept(rnd.choice(names) % i, i, fp=round(rnd.uniform(0.45, 0.72), 3),
                         core=round(rnd.uniform(0.4, 1), 3), v=rnd.choice([1.0, round(rnd.uniform(0.75, 1.3), 3)]),
                         state=rnd.choice(["head", "head", "section"]),
                         sec=sv(fp=round(rnd.uniform(0.6, 0.98), 3), core=rnd.choice([1.0, 0.9]),
                                speed=rnd.choice([1.0, 1.0, 1.0096, 0.9811, 0.85]), bass=rnd.uniform(-14, 14)))
                    for i in range(rnd.randint(1, 5))]
            self.null = {r["url"] for r in pool if rnd.random() < 0.15}
            a, b = self.go(copy.deepcopy(pool), False), self.go(copy.deepcopy(pool), True)
            if a.get("exact"):
                self.assertEqual(json.dumps(a, sort_keys=True, default=str), json.dumps(b, sort_keys=True, default=str))
                same += 1
            elif b.get("exact"):
                r = next(x for x in pool if x["url"] == b["exact"]["url"])
                v = r["_seek"]["sec"]["v"]
                self.assertTrue(v["fp"] >= 0.75 and v["core"] >= 0.999 and abs(v["speed"] - 1) < 0.0101
                                and r["_seek"]["state"] == "head" and r["url"] not in self.null)
                new += 1
        self.assertGreater(new, 100)
        self.assertGreater(same, 100)


# the base class's own cases belong to test_same_sound.py
for _n in [n for n in dir(T.Hunt) if n.startswith("test_") and n not in Kept.__dict__]:
    setattr(Kept, _n, None)

if __name__ == "__main__":
    unittest.main()
