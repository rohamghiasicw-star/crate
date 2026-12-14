"""Offline tests for CRATE_EARLY_WAVE1 (wave 3, 2026-12-13): _MainSearch returns exactly what
search_edits returns, its partial state is readable, early_w1_pick takes only SoundCloud rows of
the partial head, unify() keeps the scored object in the pool, and the early batch runs on the
scan's own thread state. Searches are stubbed; no network.
run: /usr/bin/python3 test_early_wave1.py"""
import threading
import time
import unittest

import crate_engine as E


def fake_rows(spec):
    _p, src, q = spec
    base = "https://soundcloud.com/u/" if src == "soundcloud" else "https://www.youtube.com/watch?v="
    rows = [{"title": "%s %s %d" % (q, src, i), "url": base + "%s-%d" % (q.replace(" ", "-"), i),
             "source": src, "plays": 10 - i, "query": q} for i in range(3)]
    # one URL shared by two queries, so first occurrence matters
    rows.append({"title": "shared", "url": base + "shared", "source": src, "plays": 0, "query": q})
    return rows


class MainSearch(unittest.TestCase):
    def setUp(self):
        self._rs = E._run_search
        self.delay = {}

        def run(spec):
            time.sleep(self.delay.get(spec, 0.0))
            return fake_rows(spec)
        E._run_search = run

    def tearDown(self):
        E._run_search = self._rs

    def test_same_rows_as_search_edits(self):
        qs = ["alpha", "beta", "gamma"]
        old = E.search_edits(qs, 8)
        new = E._MainSearch(qs, 8).result()
        self.assertEqual([(r["url"], r["query"], r.get("sc_top")) for r in old],
                         [(r["url"], r["query"], r.get("sc_top")) for r in new])

    def test_partial_then_timeout(self):
        qs = ["alpha", "beta"]
        specs = E._edit_specs(qs, 8)
        self.delay = {specs[2]: 0.6}            # beta on SoundCloud answers late
        m = E._MainSearch(qs, 8)
        time.sleep(0.2)
        a, n, alldone = m.sc_answered()
        self.assertEqual((a, n, alldone), (1, 2, False))
        with self.assertRaises(E.concurrent.futures.TimeoutError):
            m.result(timeout=0.05)
        self.assertEqual(len(m.result()), len(E.search_edits(qs, 8)))


class Pick(unittest.TestCase):
    def test_soundcloud_rows_that_name_the_song(self):
        rows = [{"title": "yt hit", "url": "y1", "source": "youtube", "title_hits": 2, "plays": 9e6},
                {"title": "sc hit", "url": "s1", "source": "soundcloud", "title_hits": 1, "plays": 5},
                {"title": "sc miss", "url": "s2", "source": "soundcloud", "title_hits": 0, "plays": 50},
                {"title": "sc done", "url": "s3", "source": "soundcloud", "title_hits": 1, "_done": True},
                {"title": "sc carry", "url": "s4", "source": "soundcloud", "title_hits": 1,
                 "fast_carry": True}]
        key = lambda c: (-(c["title_hits"] >= 1), -c.get("plays", 0))
        got = E.early_w1_pick(rows, key, 6, 14)
        self.assertEqual([c["url"] for c in got], ["s1"])

    def test_cap(self):
        rows = [{"title": "t", "url": "s%d" % i, "source": "soundcloud", "title_hits": 1,
                 "plays": i} for i in range(20)]
        got = E.early_w1_pick(rows, lambda c: -c["plays"], 6, 14)
        self.assertEqual([c["url"] for c in got], ["s19", "s18", "s17", "s16", "s15", "s14"])


class Batch(unittest.TestCase):
    def test_unify_and_thread_state(self):
        seen = {}
        orig = E._download_and_score

        def fake_dl(rows, clip_audio, tmp, start, max_dl, clip_ctx=None, on_scored=None, wave=None):
            seen.update(hb=E._hunt_budget(), start=start, wave=wave, n=len(rows),
                        thread=threading.current_thread().name)
            for c in rows:
                c["_done"] = True
                c["core"] = 0.9
            return len(rows)
        E._download_and_score = fake_dl
        marker = object()
        E._HB_TLS.hb = marker
        try:
            early_row = {"url": "https://soundcloud.com/u/x", "query": "late", "title": "x"}
            b = E._EarlyWave1([early_row], "clip.wav", "/tmp", None)
            self.assertTrue(b.join(5))
        finally:
            E._HB_TLS.hb = None
            E._download_and_score = orig
        self.assertIs(seen["hb"], marker)
        self.assertEqual((seen["start"], seen["wave"], seen["n"]), (E.EARLY_W1_BASE, "dl_wave1", 1))
        self.assertEqual(seen["thread"], "early-w1")
        self.assertEqual(b.n, 1)
        full = [{"url": "a"}, {"url": "https://soundcloud.com/u/x", "query": "first", "sc_top": 2}]
        self.assertEqual(b.unify(full), 1)
        self.assertIs(full[1], early_row)
        self.assertEqual((early_row["query"], early_row["sc_top"], early_row["core"]), ("first", 2, 0.9))


class TlogCalls(unittest.TestCase):
    def test_no_tlog_call_passes_stage_or_secs_by_keyword(self):
        # tlog(stage, secs, **kw): early_w1_join once passed secs= and the TypeError failed the scan
        import ast
        import os
        bad = []
        for fn in ("crate_engine.py", "server.py"):
            tree = ast.parse(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), fn)).read())
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    f = node.func
                    name = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else "")
                    if name == "tlog" and any(k.arg in ("stage", "secs") for k in node.keywords):
                        bad.append("%s:%d" % (fn, node.lineno))
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
