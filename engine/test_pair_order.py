"""CRATE_PAIR_READ's whole uploads start after their own head missed, and the picks' processes, never their threads, run at SCHED_IDLE
(mashup-1222, Tuesday 22 December 2026). No network.   python3 test_pair_order.py"""
import collections
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock

os.environ.setdefault("CRATE_YTDLP_WORKER", "0")
import crate_engine as E  # noqa: E402

SONGS = ["Red Cum", "Blow"]


def row(n, title="red cum slowed"):
    return {"url": "https://soundcloud.com/a/%d" % n, "title": title, "duration": 120.0, "source": "soundcloud"}


class Fetch(unittest.TestCase):
    def setUp(self):
        self.was = {k: getattr(E, k) for k in ("PAIR_READ", "PAIR_FETCH_MAX", "PAIR_FETCH_WORKERS")}
        E.PAIR_READ, E.PAIR_FETCH_WORKERS = True, 1
        self.run_ = E._SeekRun({"entries": [], "mashup": True, "pair": SONGS})
        self.assertTrue(self.run_.pair)
        self.got, self.go = [], threading.Event()
        self.run_._pair_fetch = lambda u, *a: (self.go.wait(3), self.got.append(u), (u, 0.0, {}))[2]

    def tearDown(self):
        self.go.set()
        self.run_.close()
        for k, v in self.was.items():
            setattr(E, k, v)

    def fetch(self, c):
        return self.run_.pair_fetch(c, "/nowhere", 0, None)

    def test_the_title_naming_both_songs_goes_first(self):
        f = [self.fetch(row(1))]
        time.sleep(.05)                         # it runs
        f += [self.fetch(row(2)), self.fetch(row(3, "red cum x blow")), self.fetch(row(4))]
        self.go.set()
        [x.result(3) for x in f]
        self.assertEqual(self.got, [row(n)["url"] for n in (1, 3, 2, 4)])

    def test_the_cap(self):
        E.PAIR_FETCH_MAX = 2
        self.assertEqual([self.fetch(row(n)) is None for n in (1, 2, 3)], [False, False, True])

    def test_a_matched_head_never_fetches(self):
        ctx = {"fp": [1]}
        self.assertIsNone(self.run_.pair_offer(row(1), {"core": .99, "fp": .8}, "h.wav", "c.wav", ctx, "/nowhere", 1, None))
        self.assertEqual(self.run_.pair_fetches, 0)
        self.assertIsNotNone(self.run_.pair_offer(row(2), {"core": .1, "fp": .5}, "h.wav", "c.wav", ctx, "/nowhere", 2, None))
        self.assertEqual(self.run_.pair_fetches, 1)

    def test_no_reader_waits_on_a_fetch(self):
        E.PAIR_FETCH_WORKERS, turns = 1, []
        self.run_._pair_next = lambda: turns.append([j["pre"].done() for j in self.run_._pq])
        for n in range(3):
            self.run_.pair_offer(row(n), {"core": .1, "fp": .5}, "h.wav", "c.wav", {"fp": [1]}, "/nowhere", n, None)
        time.sleep(.05)
        self.assertEqual(turns, [])
        self.go.set()
        for _ in range(100):
            if len(turns) == 3:
                break
            time.sleep(.02)
        self.assertEqual([sum(t) >= n for n, t in enumerate(turns, 1)], [True] * 3)

    def lane(self, core, whole=True):
        """One pick through its lane -> (downloads made, its row, the files left)"""
        made, tmp, was = [], tempfile.mkdtemp(), {}

        def put(o, k, v):
            was[(o, k)] = getattr(o, k)
            setattr(o, k, v)

        def write(kind, dst):
            made.append(kind)
            open(dst, "w").close()
            return dst
        self.run_._pair_fetch = lambda u, dur, t, idx, bud: (write("whole", "%s/pr%d.wav" % (t, idx)) if whole else None, 1.0, {})
        put(E, "cut", lambda src, dst, *a, **k: write("head", dst)), put(E, "dl_clip", lambda u, dst, **k: write("dl", dst))
        put(E, "eq_reread", lambda *a, **k: None), put(E, "_load", lambda *a, **k: 1 / 0), put(E, "tlog", lambda *a, **k: None)
        put(E._verify, "verify", lambda *a, **k: collections.defaultdict(float, core=core, fp=.8 if core > .9 else .5))
        reads = []
        self.run_._pair_next = lambda: reads.append(self.run_._pq[-1]["pre"].result())
        E._SEEK_TLS.run = self.run_
        try:
            l = E._SlotLane("c.wav", {"fp": [1]}, tmp, None, prefix="pk", workers=3)
            r = l.one(row(1), 0)
            time.sleep(.1)
            left = sorted(x[:2] for x in os.listdir(tmp))
            l.close()
        finally:
            for (o, k), v in was.items():
                setattr(o, k, v)
            shutil.rmtree(tmp, ignore_errors=True)
        return made, r, left, reads

    def test_a_pick_is_fetched_once(self):
        made, r, left, reads = self.lane(.1)
        self.assertEqual(made, ["whole", "head"])
        self.assertEqual((len(reads), bool(r["_pair_fut"]), self.run_.pair_fetches), (1, True, 0))
        self.assertEqual(left, ["pk", "pr"], "the read deletes the whole upload")

    def test_a_pick_whose_head_matched_leaves_no_whole_upload(self):
        made, r, left, reads = self.lane(.99)
        self.assertEqual((made, left, reads, "_pair_fut" in r), (["whole", "head"], ["pk"], [], False))

    def test_a_pick_with_no_whole_upload_is_downloaded_as_before(self):
        made, r, left, reads = self.lane(.1, whole=False)
        self.assertEqual((made, left, reads, "_pair_fut" in r), (["dl"], ["pk"], [], False))

    def test_the_picks_start_once_and_not_under_the_lock(self):
        got = []
        self.run_.pair_go = lambda: got.append(self.run_.lock.acquire(timeout=1) and not self.run_.lock.release())
        self.run_.pair_start()
        self.run_.pair_start()
        self.assertEqual(got, [True])

    def test_close_lets_go_of_them(self):
        a, b = self.fetch(row(1)), self.fetch(row(2))
        self.run_.pair_go = lambda: self.fail("the hunt is over")
        self.run_.close()
        self.run_.pair_start()
        self.assertTrue(b.cancelled())
        self.assertIsNone(self.fetch(row(3)))
        self.go.set()


class Idle(unittest.TestCase):
    """The thread keeps its priority; ffmpeg, ffprobe and fpcalc of a pick's job don't."""
    def test_the_thread_is_left_alone(self):
        out = {}

        def job():
            inf = {}
            with unittest.mock.patch.object(sys, "platform", "linux"):
                E._RecallLane._yield_cpu(inf, idle=True)
            out.update(inf, idle=E._LANE_TL.idle)
            if hasattr(os, "sched_getscheduler"):
                out["policy"] = os.sched_getscheduler(0) == os.SCHED_OTHER
        t = threading.Thread(target=job)
        t.start()
        t.join()
        self.assertEqual(out["nice"], "child idle")
        self.assertTrue(out["idle"] and out.get("policy", True))
        self.assertFalse(getattr(E._LANE_TL, "idle", False), "this thread's own")

    def test_which_processes(self):
        code = """
import sys, os, subprocess
sys.platform = "linux"
got = []
class P:
    def __init__(self, args, *a, **k): got.append(args)
import crate_engine as E
subprocess.Popen = P
import shutil
shutil.which = lambda x: "/usr/bin/" + x
E._lane_nice_install(False); assert subprocess.Popen is P
E._lane_nice_install(True); assert subprocess.Popen is not P
subprocess.Popen(["ffmpeg", "a"])
E._LANE_TL.idle, E._LANE_TL.nice = True, 15
subprocess.Popen(["ffmpeg", "b"]); subprocess.Popen(["/usr/bin/fpcalc", "c"]); subprocess.Popen(["python3", "worker"])
E._LANE_TL.idle, E._LANE_TL.nice = False, 0
subprocess.Popen(["ffmpeg", "d"])
i = ["/usr/bin/chrt", "-i", "0"]
assert got == [["ffmpeg", "a"], i + ["ffmpeg", "b"], i + ["/usr/bin/fpcalc", "c"], ["python3", "worker"], ["ffmpeg", "d"]], got
print("fine")
"""
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=os.path.dirname(os.path.abspath(__file__)))
        self.assertEqual(r.stdout.strip().splitlines()[-1:], ["fine"], r.stderr[-800:])


if __name__ == "__main__":
    unittest.main()
