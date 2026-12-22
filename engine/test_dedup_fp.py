"""Offline tests for CRATE_DEDUP_FP (onesong-1221): the shelf's duplicate removal never drops a real match
behind a row at noise level. No network.   python3 test_dedup_fp.py"""
import random
import unittest

import numpy as np

import crate_engine as E
import test_same_sound as TS


def c(t, fp, core=1.0, v=1.0, tilt=0.0, **kw):
    return dict({"title": t, "fp": fp, "core": core, "vspeed": v, "cand_tilt": tilt}, **kw)


def _loop(src):
    """the shelf's duplicate loop, cut out of _find_edit_body's own source -> (today's shelf, the rows brought back)"""
    i = src.index("    def _edit_sig(c):\n")
    end = "    ranked = deduped\n"
    ns = {}
    exec(compile("def f(ranked):\n" + src[i:src.index(end, i) + len(end)] + "    return ranked, _dd_back\n",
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
        for on in (False, True):
            E.DEDUP_FP = on
            old, back = SHELF(p)
            self.assertEqual([x["fp"] for x in old], [0.545])
            self.assertEqual([x["fp"] for x in back], [0.935] if on else [])
        q = [c("Unforgettable (feat. Swae Lee)", 0.467), c("Unforgettable (edit audio)", 0.798)]
        self.assertEqual([x["fp"] for x in SHELF(q)[1]], [0.798])
        q[1]["fp"] = 0.698                                          # inside what a wrong upload can reach (0.690)
        self.assertEqual(SHELF(q)[1], [])

    def test_real_duplicates_still_collapse(self):
        for p in ([c("a", 0.93), c("b", 0.95), c("c", 0.91), c("n", 0.50)], [c("n1", 0.50), c("n2", 0.55)],
                  [c("a", None), c("b", 0.95)], [c("n", 0.5), c("b", None)], [c("a", 0.93), c("n", 0.5), c("b", 0.95)]):
            self.assertEqual((len(SHELF(p)[0]), SHELF(p)[1]), (1, []))
        self.assertEqual(len(SHELF([c("n", 0.5), c("a", 0.93), c("b", 0.95)])[1]), 1)      # one of the two, not both

    def test_today_s_shelf_never_changes(self):
        rnd, back = random.Random(5), 0
        for _ in range(4000):
            p = self.pool(rnd)
            for on in (False, True):
                E.DEDUP_FP = on
                shelf, b = SHELF(p)
                self.assertEqual([id(x) for x in shelf], [id(x) for x in d7032c1(p)])
                self.assertTrue(on or not b)
                for x in b:
                    self.assertGreaterEqual(x["fp"], E.DEDUP_BACK_FP)
                    self.assertFalse(any(x is y for y in shelf))
                back += len(b)
        self.assertGreater(back, 50)


class SlotRows(unittest.TestCase):
    """CRATE_SONG_SLOTS: a slot row never costs one of the hunt's own rows its place"""

    def test_the_row_it_replaced_is_kept_apart(self):
        E.DEDUP_FP = False
        a, b, other = dict(c("slot (slowed)", 0.9), slot_lane=True), c("own", 0.7), c("own dup", 0.8)
        self.assertEqual([[x["title"] for x in l] for l in SHELF([a, b, other])], [["slot (slowed)"], ["own"]])
        self.assertEqual([[x["title"] for x in l] for l in SHELF([b, a, other])], [["own"], []])

    def test_every_row_the_shelf_holds_without_slots_is_offered(self):
        rnd, moved = random.Random(11), 0
        for _ in range(4000):
            p = Dedup.pool(None, rnd)
            for x in p:
                if rnd.random() < .3:
                    x["slot_lane"] = True
            for on in (False, True):
                E.DEDUP_FP = on
                shelf, back = SHELF(p)
                have = {id(x) for x in shelf + back}
                self.assertEqual(len(have), len(shelf) + len(back))
                own = d7032c1([x for x in p if not x.get("slot_lane")])
                self.assertTrue(all(id(x) in have for x in own))
                self.assertEqual([id(x) for x in shelf], [id(x) for x in d7032c1(p)])
                moved += sum(1 for x in own if not any(x is y for y in shelf))
        E.DEDUP_FP = False
        self.assertGreater(moved, 50)


class Server(TS.Hunt):
    """the whole of _phase2 on made-up shelves: with rows brought back against without them"""

    def rows(self, rnd, n, back):
        T = ["Give Me Everything (slowed)", "Give Me Everything", "Give Me Everything (sped up)", "other thing", "Give Me Everything x Timber"]
        out = []
        for i in range(n):
            t = rnd.choice(T)
            out.append(TS.row(t, fp=round(rnd.uniform(.64, .98) if back else rnd.uniform(.5, .98), 3),
                              core=1.0 if back else rnd.choice([1.0, .97, .7, .45]), v=rnd.choice([1.0, 1.0, .985, 1.03, .87]),
                              url="https://soundcloud.com/%s/%d" % ("back" if back else "u", i), **({"dedup_back": True} if back else {})))
        return out

    def test_an_answer_of_today_s_never_changes(self):
        rnd, crowned, won = random.Random(8), 0, 0
        for _ in range(400):
            a, b = self.rows(rnd, rnd.randint(1, 9), False), self.rows(rnd, rnd.randint(1, 3), True)
            x, y = self.run_pool(a, on=False), self.run_pool(a + b, on=False)
            for r in (x, y):
                for k in ("total", "hunt_secs", "secs", "t", "key"):
                    r.pop(k, None)
            if (x.get("exact") or {}).get("url"):
                crowned += 1
                self.assertEqual(x, y)
            elif (y.get("exact") or {}).get("url"):
                won += 1
                self.assertIn("/back/", y["exact"]["url"])
            else:
                self.assertEqual(x.get("candidates"), y.get("candidates"))
        low = dict(TS.row("Give Me Everything", fp=.9, core=.9, i=7), dedup_back=True)
        self.assertIsNone(self.run_pool([TS.row("Give Me Everything", fp=.52), low], on=False).get("exact"))
        print("shelves with an answer today %d, answers only a brought-back row gives %d" % (crowned, won))
        self.assertGreater(crowned, 60)
        self.assertGreater(won, 20)


for _n in [n for n in dir(TS.Hunt) if n.startswith("test_")]:       # its own tests run in test_same_sound.py
    setattr(Server, _n, None)


if __name__ == "__main__":
    unittest.main()
