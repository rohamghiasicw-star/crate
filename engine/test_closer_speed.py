"""Offline tests for CRATE_CLOSER_SPEED (onesong-1221): an answer 1% to 2% off the clip's speed gives way to an
upload at the clip's own speed that passed every check. No network.   python3 test_closer_speed.py"""
import json
import random
import unittest

import test_same_sound as T

S, row = T.S, T.row


class Rule(unittest.TestCase):
    def setUp(self):
        self._f, S.CLOSER_SPEED = S.CLOSER_SPEED, True

    def tearDown(self):
        S.CLOSER_SPEED = self._f

    def pick(self, top, rows, sv=None):
        return [r[1]["url"][-1] for r in S._closer_speed(top, sv, [(i, c, None) for i, c in enumerate(rows)])]

    def test_the_reels(self):
        for frm, to in (((0.955, 1.0193), (0.966, 1.0)), ((0.91, 1.0096), (0.899, 1.0)),
                        ((0.77, 0.9905), (0.797, 0.998)), ((0.929, 1.0096), (0.967, 1.0))):
            top, c = row("a", fp=frm[0], v=frm[1], i=1), row("b", fp=to[0], v=to[1], i=2)
            self.assertEqual(self.pick(top, [top, c]), ["2"])

    def test_a_rival_well_under_the_crown_stays_out(self):       # Dgdb9D1A5r_, nothing proves the rival
        self.assertEqual(self.pick(row("a", fp=0.878, v=1.0193, i=1), [row("b", fp=0.818, i=2)]), [])

    def test_the_bar(self):
        top = row("a", fp=0.90, v=1.0193, i=1)
        for kw in ({"fp": 0.81}, {"core": 0.98}, {"v": 1.0096}, {"speed_conf": 0.05}, {"speed_conf": None},
                   {"vspeed_locked": 1.02}, {"fp": None}, {"v": None}):
            self.assertEqual(self.pick(top, [row("b", i=2, **dict({"fp": 0.95}, **kw))]), [], kw)
        self.assertEqual(self.pick(row("a", fp=0.75, v=1.0193, i=1), [row("b", fp=0.74, i=2)]), [])

    def test_an_answer_at_the_clips_speed_is_left_alone(self):
        self.assertEqual(self.pick(row("a", fp=0.76, v=1.0, i=1), [row("b", fp=0.99, i=2)]), [])
        self.assertEqual(self.pick(row("a", fp=0.76, v=1.0193, i=1), [row("b", fp=0.99, i=2)], sv=1.02), [])
        self.assertEqual(S._closer_speed(None, None, [(0, row("b"), None)]), [])


class Hunt(T.Hunt):
    def go(self, pool, on, **k):
        S.CLOSER_SPEED = on
        try:
            return self.run_pool(pool, on=False, **k)
        finally:
            S.CLOSER_SPEED = False

    def test_moves_only_when_on(self):                          # DhGMUCptjnj
        pool = [row("FUNK CONTRA (SLOWED + REVERB)", fp=0.955, v=1.0193, i=1),
                row("FUNK CONTRA (SLOWED) TIKTOK VERSION", fp=0.966, i=2)]
        k = dict(label="slowed", mdir="slowed", title="FUNK CONTRA", artist="DJ Samir")
        self.assertEqual(self.go(pool, False, **k)["exact"]["url"], pool[0]["url"])
        self.assertEqual(self.go(pool, True, **k)["exact"]["url"], pool[1]["url"])
        self.null = {pool[1]["url"]}                            # its reversed copy scores as high: stays
        self.assertEqual(self.go(pool, True, **k)["exact"]["url"], pool[0]["url"])

    def test_random_closer(self):
        """1,500 random pools: the flag never adds or drops an answer, and a moved answer is always at the clip's
        speed with every other check passed (it was already in the clean pool)."""
        rnd = random.Random(33)
        moved = same = 0
        for _ in range(1500):
            pool = [row("Give Me Everything (slowed) %d" % i, i=i, fp=round(rnd.uniform(0.55, 0.98), 3),
                        core=rnd.choice([1.0, 1.0, 1.0, 0.8]), v=rnd.choice([1.0, 1.0096, 1.0193, 0.9811, 1.05]),
                        speed_conf=rnd.choice([0.6, 0.6, 0.05]), bass_delta=round(rnd.uniform(-6, 6), 1))
                    for i in range(rnd.randint(1, 5))]
            self.null = {r["url"] for r in pool if rnd.random() < 0.1}
            k = dict(label="slowed", mdir="slowed")
            a, b = self.go(pool, False, **k), self.go(pool, True, **k)
            self.assertEqual(bool(a.get("exact")), bool(b.get("exact")))
            if json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str):
                same += 1
                continue
            x = next(r for r in pool if r["url"] == a["exact"]["url"])
            y = next(r for r in pool if r["url"] == b["exact"]["url"])
            self.assertTrue(x["vspeed"] != 1.0 and y["vspeed"] == 1.0 and y["fp"] >= x["fp"] - 0.02
                            and y["url"] not in self.null and y["speed_conf"] >= 0.3, (x, y))
            moved += 1
        self.assertGreater(moved, 8)
        self.assertGreater(same, 40)


for _n in [n for n in dir(T.Hunt) if n.startswith("test_")]:     # the harness only, not its tests
    if _n not in Hunt.__dict__:
        setattr(Hunt, _n, None)

if __name__ == "__main__":
    unittest.main()
