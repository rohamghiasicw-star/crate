"""Offline tests for CRATE_DEDUP_FP (onesong-1221): the shelf's duplicate removal never drops a real match
behind a row at noise level. No network.   python3 test_dedup_fp.py"""
import random
import unittest

import numpy as np

import crate_engine as E


def c(t, fp, core=1.0, v=1.0, tilt=0.0, **kw):
    return dict({"title": t, "fp": fp, "core": core, "vspeed": v, "cand_tilt": tilt}, **kw)


def _loop(src):
    """the shelf's duplicate loop, cut out of _find_edit_body's own source"""
    i = src.index("    def _edit_sig(c):\n")
    end = "    ranked = deduped\n"
    ns = {}
    exec(compile("def f(ranked):\n" + src[i:src.index(end, i) + len(end)] + "    return ranked\n",
                 "<dedup>", "exec"), vars(E), ns)
    return ns["f"]


with open(E.__file__.replace(".pyc", ".py"), encoding="utf-8") as _f:
    SHELF = _loop(_f.read())


def d7032c1(ranked):
    """the loop as it stood at d7032c1"""
    def _edit_sig(c):
        v = max(0.25, min(4.0, c.get("vspeed", 1.0) or 1.0))
        return (round(float(np.log2(v)) * 50), round((c.get("cand_tilt") or 0.0) / 2.0))
    seen_sig, deduped = set(), []
    for c in ranked:
        if c.get("core", 0) >= E.CORE_SAME:
            sig = _edit_sig(c)
            if sig in seen_sig and not c.get("correction"):
                continue
            seen_sig.add(sig)
        deduped.append(c)
    return deduped


class Dedup(unittest.TestCase):
    def setUp(self):
        self._f, E.DEDUP_FP = E.DEDUP_FP, True

    def tearDown(self):
        E.DEDUP_FP = self._f

    def pool(self, rnd):
        return [c(str(i), rnd.choice([None, 0.0, round(rnd.uniform(0.45, 0.98), 3)]),
                  core=rnd.choice([1.0, 0.97, 0.6]), v=rnd.choice([1.0, 1.004, 0.9]),
                  tilt=rnd.choice([0.0, 0.4, 9.0]), **({"correction": True} if rnd.random() < 0.05 else {}))
                for i in range(rnd.randint(0, 12))]

    def test_the_two_reels(self):
        p = [c("Cool for the summer // (slowed + reverbed)", 0.545), c("Behemoth", 0.506), c("BEHEMOTH [slowed]", 0.935)]
        E.DEDUP_FP = False
        self.assertEqual([x["fp"] for x in SHELF(p)], [0.545])
        E.DEDUP_FP = True
        self.assertEqual([x["fp"] for x in SHELF(p)], [0.545, 0.935])
        q = [c("Unforgettable (feat. Swae Lee)", 0.467), c("Unforgettable (edit audio)", 0.698)]
        self.assertEqual(len(SHELF(q)), 2)

    def test_real_duplicates_still_collapse(self):
        self.assertEqual(len(SHELF([c("a", 0.93), c("b", 0.95), c("c", 0.91), c("n", 0.50)])), 2)
        self.assertEqual(len(SHELF([c("n1", 0.50), c("n2", 0.55)])), 1)

    def test_no_reading_is_treated_as_before(self):
        for fp in (None, 0.0):
            self.assertEqual(len(SHELF([c("a", fp), c("b", 0.95)])), 1)

    def test_off_is_the_old_loop(self):
        E.DEDUP_FP = False
        rnd = random.Random(5)
        for _ in range(3000):
            p = self.pool(rnd)
            self.assertEqual([id(x) for x in SHELF(p)], [id(x) for x in d7032c1(p)])

    def test_on_only_ever_adds_a_row_above_the_floor(self):
        rnd = random.Random(6)
        added = 0
        for _ in range(3000):
            p = self.pool(rnd)
            old, new = d7032c1(p), SHELF(p)
            ids = {id(x) for x in new}
            self.assertTrue(all(id(x) in ids for x in old if not E.dedup_noise(x)
                                or not any(not E.dedup_noise(y) for y in p)))
            for x in new:
                if not any(x is y for y in old):
                    added += 1
        self.assertGreater(added, 50)


if __name__ == "__main__":
    unittest.main()
