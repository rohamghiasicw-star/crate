"""CRATE_READ_DIR_HOLD: a folder is not deleted while a whole-upload read still works in it (slidefast-1223, Wednesday
23 December 2026). The whole hunt, find_edit, on made-up search results with a fast lane that ends without an answer
while its reads are still running. No network.   python3 test_read_dir_hold.py [number of hunts]"""
import collections
import concurrent.futures as cf
import os
import random
import shutil
import sys
import tempfile
import threading
import time
import unittest

N = int(sys.argv.pop(1)) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 12
import crate_engine as E  # noqa: E402
import server as S  # noqa: E402
import test_pairs_add as TP  # noqa: E402


class Switch(unittest.TestCase):
    on = True

    def setUp(self):
        self.was, E.READ_DIR_HOLD = getattr(E, "READ_DIR_HOLD", False), self.on

    def tearDown(self):
        E.READ_DIR_HOLD = self.was


class Hunt(TP.Hunt):
    test_every_download_is_still_made = test_a_hunt_at_the_download_ceiling_keeps_all_of_its_own = None

    def hunt(self, rows, on, pair, picks=False, secs=.35):
        """one hunt with a fast lane that ends while its reads run -> (downloads, reads, log, result, folders made)"""
        seen, dirs, made, was = [], [], tempfile.mkdtemp, getattr(E, "READ_DIR_HOLD", False)

        def read(run, c, v, clip, ctx, tmp, idx, *a, **k):
            """a read as it is: the fetch first, then its files into the folder it was given"""
            time.sleep(secs)
            r = {"entry": E._title_key(TP.T.SONG), "meas": "unmeasured", "adopt": False, "mix": False, "head_ok": False, "alt": None,
                 "slide": True}
            w = os.path.join(tmp, "sl%d_w.wav" % idx)
            try:
                with open(w, "w") as f:
                    f.write("window of " + c["url"])
            except OSError:
                seen.append((c["url"], idx, False))
                return r
            seen.append((c["url"], idx, True))
            if not E.FAST_FILE_BASE <= idx < 700000:        # the clip is in none of the waves' uploads
                return dict(r, meas="absent")
            vv = dict(v, fp=.8, core=1.0, score=1.0, same=True)
            return dict(r, meas="section", adopt=True, v=vv, path=w, fp=.8, core=1.0,
                        row={"seek_at": 40.0, "seek_clip_at": None, "core_head": v["core"], "fp_head": v["fp"]})

        def mk(*a, **k):
            dirs.append(made(*a, **k))
            return dirs[-1]
        E.READ_DIR_HOLD, tempfile.mkdtemp = on, mk
        try:
            got, _w, _r, log, r = self.pair_hunt(rows, picks, False, pair, 0.0, 0.0, True, True, keep=True, read=read)
            for c in r.get("kept_proven") or []:            # what the server may still measure
                with open(c["path"]) as f:
                    c["_text"] = f.read()
            S._cleanup(r.get("tmp"))
            end = time.time() + 5
            while time.time() < end and any(os.path.isdir(d) for d in dirs):
                time.sleep(.05)
            return got, seen, log, r, [d for d in dirs if os.path.isdir(d)]
        finally:
            E.READ_DIR_HOLD, tempfile.mkdtemp = was, made

    def test_no_read_loses_its_folder(self):
        rnd, n = random.Random(int(os.environ.get("SEED", 7))), collections.Counter()
        for k in range(N):
            rows, pair, picks = TP.pool(rnd), rnd.choice(TP.PAIRS), rnd.random() < .4
            got, seen, log, r, stay = self.hunt(rows, True, pair, picks)
            fast = [x for x in seen if x[1] >= E.FAST_FILE_BASE and x[1] < 700000]
            self.assertFalse([x for x in seen if not x[2]], k)          # fails on the code of 22 December
            self.assertFalse(stay, k)                                   # and no folder outlives its reads
            self.assertFalse([kw for st, kw in log if st == "kept_proven" and kw.get("error")], k)
            mine = [c for c in r.get("kept_proven") or [] if c["_kept_from"] == "fast"]
            for c in mine:
                self.assertEqual(c["_text"], "window of " + c["url"])
            n["hunts"] += 1
            n["with a fast read"] += bool(fast)
            n["held"] += any(st == "read_dir_hold" for st, _kw in log)
            n["a row from one of them"] += bool(mine)
        print(dict(n))
        self.assertGreater(n["held"], N // 4)
        self.assertGreater(n["a row from one of them"], N // 6)

    def test_the_hunt_itself_is_the_same(self):
        """same downloads in the same waves, same ranking: only rows beside the shelf are new"""
        rnd = random.Random(int(os.environ.get("SEED", 9)))

        def rk(x):
            return [{q: c.get(q) for q in ("url", "core", "fp", "final", "editmatch", "vspeed", "seek_at")} for c in x["ranked"]]
        for k in range(N):
            rows, pair = TP.pool(rnd), rnd.choice(TP.PAIRS)
            a, _s, la, A, _d = self.hunt(rows, False, pair)
            b, _s, _lb, B, _d = self.hunt(rows, True, pair)
            self.assertEqual(sorted(a), sorted(b), k)
            self.assertEqual(rk(A), rk(B), k)
            self.assertFalse([1 for st, _kw in la if st == "read_dir_hold"], k)
            old = {c["url"] for c in A.get("kept_proven") or []}
            self.assertFalse(old - {c["url"] for c in B.get("kept_proven") or []} if len(old) < E.KEEP_PROVEN_MAX else set(), k)


class Folder(Switch):
    def folder(self, *futs):
        d = tempfile.mkdtemp(prefix="hold_")
        for f in futs:
            E._dir_read(d, f)
        return d

    def test_the_last_read_deletes_it(self):
        for clean in (E._cleanup_dir, S._cleanup):              # the hunt's own and the server's
            a, b, c = cf.Future(), cf.Future(), cf.Future()
            c.set_result(1)
            d = self.folder(a, b, c)
            clean(d), clean(d)                                  # asked twice: the fast lane's end and the hunt's
            a.set_result(1)
            self.assertTrue(os.path.isdir(d))
            b.cancel()                                          # close() cancels a read not begun
            self.assertFalse(os.path.isdir(d))
            self.assertNotIn(d, E._DIR_READS)

    def test_with_no_read_it_goes_at_once(self):
        a = cf.Future()
        a.set_result(None)
        for d in (self.folder(), self.folder(a)):
            E._cleanup_dir(d)
            self.assertFalse(os.path.isdir(d))
            self.assertNotIn(d, E._DIR_READS)

    def test_a_read_that_joins_late(self):
        a, b = cf.Future(), cf.Future()
        d = self.folder(a)
        E._cleanup_dir(d)
        E._dir_read(d, b)
        a.set_result(1)
        self.assertTrue(os.path.isdir(d))
        b.set_result(1)
        self.assertFalse(os.path.isdir(d))

    def test_many_threads(self):
        """200 folders, eight reads each, asked for by two threads while the reads end"""
        with cf.ThreadPoolExecutor(16) as ex:
            ds = []
            for _ in range(200):
                d = tempfile.mkdtemp(prefix="hold_")
                for _i in range(8):
                    E._dir_read(d, ex.submit(time.sleep, random.random() / 500))
                ts = [threading.Thread(target=E._cleanup_dir, args=(d,)) for _i in range(2)]
                [t.start() for t in ts], [t.join() for t in ts]
                ds.append(d)
        self.assertFalse([d for d in ds if os.path.isdir(d) or d in E._DIR_READS])

    def test_a_two_song_read_not_begun_is_dropped(self):
        """its row went with the lane: with the folder still there it must not take a turn from the wave's reads"""
        run = E._SeekRun({"entries": [], "slide": None, "pair": []})
        d, calls, was = self.folder(cf.Future()), [], E._pair_get
        E._pair_get = lambda *a, **k: calls.append(1)
        try:
            run._pair_fetch("https://soundcloud.com/a/b", 200.0, d, 1, None)
            self.assertEqual(len(calls), 1)
            run.left.add(d)
            self.assertIsNone(run._pair_fetch("https://soundcloud.com/a/b", 200.0, d, 1, None)[0])
            self.assertEqual(len(calls), 1)
        finally:
            E._pair_get = was


class Shutdown(Switch):
    def test_nothing_is_left_when_the_server_stops(self):
        """a stopping server ends right after its sweep: no read comes back to delete the folder it was in"""
        mine, was = tempfile.mkdtemp(prefix="hold_all_"), (tempfile.tempdir, S.TMP_SWEEP, dict(S.SESSIONS))
        tempfile.tempdir, S.TMP_SWEEP = mine, True
        S.SESSIONS.clear()
        try:
            parked, held, asked, plain = [tempfile.mkdtemp() for _ in range(4)]
            for d in (parked, held, asked):
                E._dir_read(d, cf.Future())                 # a read that never ends
            for d in (parked, held, asked, plain):
                with open(os.path.join(d, "clip.wav"), "w") as f:
                    f.write("x")
            S._cleanup(asked)                               # already on its way out, held by its read
            self.assertTrue(os.path.isdir(asked))
            S.SESSIONS["a parked scan"] = {"src": {"tmp": parked}}
            S._sweep_tmp()
            self.assertEqual(os.listdir(mine), [])          # fails while the hold stays on
        finally:
            tempfile.tempdir, S.TMP_SWEEP = was[:2]
            S.SESSIONS.clear(), S.SESSIONS.update(was[2])
            E._DIR_READS.clear()
            shutil.rmtree(mine, ignore_errors=True)


class Off(Switch):
    on = False

    def test_today_s_delete(self):
        for clean in (E._cleanup_dir, S._cleanup):
            d = tempfile.mkdtemp(prefix="hold_")
            E._dir_read(d, cf.Future())
            clean(d)
            self.assertFalse(os.path.isdir(d))
            self.assertNotIn(d, E._DIR_READS)


if __name__ == "__main__":
    unittest.main()
