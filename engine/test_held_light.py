"""CRATE_POSTED_HOLD3 beside another scan (probename-1223, Thursday 24 December 2026). The whole hunt, find_edit, on random
search results with the network, the downloads and verify() stubbed (test_pairs_add.py's hunt), with the name held:
  alone            the hunt is the one it was, download for download
  another scan on  the first POSTED_HOLD3_LIGHT_N uploads are checked first. One settles the clip: nothing else is
                   downloaded and that upload is in the answer. None does: every upload the hunt downloads alone, it downloads
  switch off       the other scan changes nothing
No network.   python3 test_held_light.py [number of pools]"""
import collections
import os
import random
import sys
import time
import unittest

N = int(sys.argv.pop(1)) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 40
sys.argv = sys.argv[:1]
import crate_engine as E  # noqa: E402
import test_pairs_add as P  # noqa: E402
import test_slots_add as T  # noqa: E402

HELD = {"title": T.SONG, "artist": T.ART, "held": True}


class Held(P.Hunt):
    test_every_download_is_still_made = None
    test_a_hunt_at_the_download_ceiling_keeps_all_of_its_own = None

    def held(self, rows, good, near, on=True, rival=HELD, slow=0.0):
        real, was = E.find_edit, E.POSTED_HOLD3

        def find(*a, **k):
            E.hunt_budget_arm(time.time(), deadline=time.time() + 80, near=near)
            return real(*a, posted_rival=dict(rival) if rival else None, shazam_reliable=True, **k)
        E.find_edit, E.POSTED_HOLD3 = find, on
        try:
            got, _w, _r, log, res = self.pair_hunt(rows, False, False, P.PAIRS[0], good, slow, False)
        finally:
            E.find_edit, E.POSTED_HOLD3 = real, was
        lit = [k for s, k in log if s == "held_light"]
        return collections.Counter(u for _p, u, _s in got), lit, res, [p for p, _u, _s in got]

    def test_the_hunt(self):
        rnd, n = random.Random(int(os.environ.get("SEED", 7))), collections.Counter()
        for k in range(N):
            rows, good = P.pool(rnd), rnd.choice([0.0, .02, .1, .3])
            a, la, A, _p = self.held(rows, good, lambda: 0)
            b, lb, B, pb = self.held(rows, good, lambda: 2)
            c, lc, _C, _p = self.held(rows, good, lambda: 2, on=False)
            why = (k, good, len(rows))
            self.assertEqual((la, lc), ([], []), why)
            self.assertEqual(a, c, why)                                  # switch off: the other scan changes nothing
            if not b and not a:
                continue
            self.assertEqual(len(lb), 1, why)
            self.assertEqual(max(b.values()), 1, why)                    # nothing is downloaded twice
            if lb[0]["settled"]:
                n["settled"] += 1
                n["downloads saved"] += sum(a.values()) - sum(b.values())
                self.assertTrue(len(b) <= E.POSTED_HOLD3_LIGHT_N, why)
                self.assertTrue(set(b) <= set(a), why)                   # uploads the hunt checks anyway
                self.assertTrue(any(E.recall_settles(r) and r["url"] in b for r in B["ranked"]), why)
            else:
                n["went on"] += 1
                self.assertEqual(set(a) - set(b), set(), why)            # nothing lost
        print(dict(n))
        self.assertTrue(n["settled"] >= 5 and n["went on"] >= 5, n)

    def test_who_asks(self):
        hb = E._HuntBudget(25, 35)
        self.assertFalse(E.held_light(HELD, hb))                         # nobody to ask
        hb.near = lambda: 1
        was, E.POSTED_HOLD3 = E.POSTED_HOLD3, True
        try:
            self.assertTrue(E.held_light(HELD, hb))
            self.assertFalse(E.held_light(None, hb) or E.held_light({"title": T.SONG}, hb) or E.held_light(HELD, None))
            hb.near = lambda: 1 / 0
            self.assertFalse(E.held_light(HELD, hb))                     # the server can't say: as if alone
            hb.near, E.POSTED_HOLD3 = (lambda: 1), False
            self.assertFalse(E.held_light(HELD, hb))
        finally:
            E.POSTED_HOLD3 = was


if __name__ == "__main__":
    unittest.main()
