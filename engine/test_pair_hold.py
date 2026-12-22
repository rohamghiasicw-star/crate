"""CRATE_PAIR_READ's whole uploads wait for their batch's heads, and the picks' processes, never their threads, run at SCHED_IDLE
(mashup-1222, Tuesday 22 December 2026). No network.   python3 test_pair_hold.py"""
import os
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


class Hold(unittest.TestCase):
    def setUp(self):
        self.was = {k: getattr(E, k) for k in ("PAIR_READ", "PAIR_FETCH_MAX", "PAIR_FETCH_WORKERS")}
        E.PAIR_READ = True
        self.run_ = E._SeekRun({"entries": [], "mashup": True, "pair": SONGS})
        self.assertTrue(self.run_.pair)
        self.got = []
        self.run_._pair_fetch = lambda u, *a: (self.got.append(u), (u, 0.0, {}))[1]

    def tearDown(self):
        self.run_.close()
        for k, v in self.was.items():
            setattr(E, k, v)

    def hold(self, rows, key):
        return [self.run_.pair_fetch(c, "/nowhere", i, None, hold=key) for i, c in enumerate(rows)]

    def test_nothing_starts_before_the_heads_are_in(self):
        a, b = object(), object()
        fa, fb = self.hold([row(1), row(2)], a), self.hold([row(3)], b)
        time.sleep(.05)
        self.assertEqual(self.got, [])
        self.run_.pair_release(a)
        self.assertEqual([f.result(2)[0] for f in fa], [row(1)["url"], row(2)["url"]])
        self.assertFalse(fb[0].done(), "the other batch still waits")

    def test_a_matched_head_never_fetches(self):
        k = object()
        f = self.hold([row(1), row(2)], k)
        self.run_.pair_drop(f[0])
        self.run_.pair_release(k)
        f[1].result(2)
        self.assertEqual(self.got, [row(2)["url"]])
        self.assertEqual(self.run_.pair_fetches, 1, "it doesn't use up one of the scan's fetches")

    def test_the_cap_goes_to_the_titles_naming_both_songs(self):
        E.PAIR_FETCH_MAX, E.PAIR_FETCH_WORKERS = 2, 1
        k = object()
        f = self.hold([row(1), row(2), row(3, "red cum x blow"), row(4)], k)
        turns = []
        self.run_._pair_turn = lambda _f=None: turns.append(self.run_.lock.acquire(timeout=1) and not self.run_.lock.release())
        for x in f:
            x.add_done_callback(self.run_._pair_turn)
        t = threading.Thread(target=self.run_.pair_release, args=(k,), daemon=True)
        t.start()
        t.join(3)
        self.assertFalse(t.is_alive(), "a refused fetch tells its reader outside the lock")
        self.assertEqual([x.result(2)[0] for x in f if not x.cancelled()], [row(1)["url"], row(3)["url"]])
        self.assertEqual(self.got[0], row(3)["url"])
        self.assertTrue(all(turns) and len(turns) == 4, turns)

    def test_a_pick_goes_first(self):
        E.PAIR_FETCH_WORKERS = 1
        go, k = threading.Event(), object()
        self.run_._pair_fetch = lambda u, *a: (go.wait(3), self.got.append(u), (u, 0.0, {}))[2]
        f = self.hold([row(1), row(2), row(3)], k)
        self.run_.pair_release(k)
        time.sleep(.05)                         # the first one runs
        f.append(self.run_.pair_fetch(row(9), "/nowhere", 9, None, extra=True))
        go.set()
        [x.result(2) for x in f]
        self.assertEqual(self.got, [row(n)["url"] for n in (1, 9, 2, 3)])
        self.assertEqual(self.run_.pair_fetches, 3, "a pick's is not counted")

    def test_the_picks_start_with_the_first_batch(self):
        got = []
        self.run_.pair_go = lambda: got.append(self.run_.lock.acquire(timeout=1) and not self.run_.lock.release())
        self.run_.pair_release(object())
        self.run_.pair_release(object())
        self.assertEqual(got, [True], "once, and not under the lock")

    def test_a_refused_fetch_reads_as_no_audio(self):
        k = object()
        f = self.hold([row(1)], k)[0]
        f.cancel()
        with tempfile.TemporaryDirectory() as d:
            out = self.run_._pair_read({"row": row(1), "v": {"core": 0, "fp": 0}, "tmp": d, "idx": 0, "bud": None, "clip": "",
                                        "ctx": None, "rank": 1, "pre": f})
        self.assertIsNone(out)

    def test_close_lets_go_of_them(self):
        f = self.hold([row(1)], object())[0]
        self.run_.close()
        self.assertTrue(f.cancelled())
        self.run_.pair_release(object())
        self.assertEqual(self.got, [])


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
