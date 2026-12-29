"""CRATE_SLIDE_FAST_ALL with several hunts at once (slidefast-1223, Wednesday 23 December 2026): late, near and title reads
take the fast fetch only while theirs is the one hunt running. The real find_edit and the real read; the hunt's body and
the fetch are made up. No network.   python3 test_slide_alone.py"""
import asyncio
import tempfile
import threading
import time
import unittest

import crate_engine as E

U = "https://soundcloud.com/a/"


class Alone(unittest.TestCase):
    def setUp(self):
        self.was, self.calls, self.log = [], [], []
        self.put("SLIDE_FAST", True), self.put("SLIDE_FAST_ALL", True), self.put("tlog", lambda st, *a, **k: self.log.append((st, k)))
        self.put("_slide_fetch", lambda url, *a, **k: self.fetch(url[len(U):], k))
        self.at = {}                                    # read name -> what happens while it fetches
        self.threads = []

    def tearDown(self):
        for t in self.threads:
            t.join(5)
        for k, x in self.was:
            setattr(E, k, x)
        self.assertEqual(E._hunt_count(), 0)            # no test leaves a hunt behind

    def put(self, k, x):
        self.was.append((k, getattr(E, k)))
        setattr(E, k, x)

    def fetch(self, name, kw):
        self.calls.append((name, dict(kw)))
        self.at.get(name, lambda: None)()

    def read(self, name, weak=False):
        """one whole-upload read (near, title and late all fetch here)"""
        rd = E._SeekRun({"entries": [], "slide": {"title": "My House", "tkey": "my house", "s": 1.0}})
        rd._slide_read({"url": U + name, "duration": 200}, {}, "c", {}, tempfile.gettempdir(), 1, None, not weak,
                       dict({"meas": "", "adopt": False}, **({"weak": True} if weak else {})))

    def hunt(self, body):
        """find_edit itself around `body`"""
        async def inside(*a, **k):
            body()
            return {"ranked": [], "tmp": None}
        self.bodies[threading.get_ident()] = inside
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(E.find_edit("clip.wav"))
        finally:
            loop.close()

    def many(self):
        """several hunts in one process: each thread runs its own body"""
        self.bodies = {}

        async def body(*a, **k):
            return await self.bodies[threading.get_ident()](*a, **k)
        self.put("_find_edit_body", body)

    def other(self):
        """a second hunt that runs until end() -> end"""
        on, off = threading.Event(), threading.Event()
        t = threading.Thread(target=self.hunt, args=(lambda: (on.set(), off.wait(5)),))
        self.threads.append(t)
        t.start()
        self.assertTrue(on.wait(5))
        return lambda: (off.set(), t.join(5))

    def test_the_only_hunt_reads_fast(self):
        self.many()
        self.hunt(lambda: self.read("one"))
        self.assertEqual(self.calls, [("one", {"fast": "all"})])
        self.assertEqual([k.get("hunts") for st, k in self.log if st == "seek_slide"], [1])

    def test_beside_another_hunt_it_is_today_s_call(self):
        self.many()
        end = self.other()
        self.hunt(lambda: (self.read("two"), self.read("weak", weak=True)))
        end()
        self.assertEqual(self.calls, [("two", {}), ("weak", {"fast": "weak"})])       # a weak read has it on live already
        self.assertEqual([k.get("hunts") for st, k in self.log if st == "seek_slide"], [2, None])

    def test_a_second_hunt_starts_mid_read(self):
        """the read under way keeps what it began with, the next takes today's, and once alone again it is fast"""
        self.many()
        end = []
        self.at["first"] = lambda: end.append(self.other())

        def body():
            self.read("first")
            self.assertEqual(E._hunt_count(), 2)
            self.read("second")
            end[0]()
            self.read("third")
        self.hunt(body)
        self.assertEqual(self.calls, [("first", {"fast": "all"}), ("second", {}), ("third", {"fast": "all"})])

    def test_two_reads_at_once_when_it_starts(self):
        """a read whose fetch is already going is not cut, stopped or fetched twice"""
        self.many()
        going, go_on = threading.Event(), threading.Event()
        self.at["slow"] = lambda: (going.set(), go_on.wait(5))

        def body():
            t = threading.Thread(target=self.read, args=("slow",))
            t.start()
            going.wait(5)
            end = self.other()
            self.read("beside")
            go_on.set(), t.join(5), end()
        self.hunt(body)
        self.assertEqual(self.calls, [("slow", {"fast": "all"}), ("beside", {})])

    def test_a_hunt_that_fails_is_not_counted_for_ever(self):
        self.many()

        def fails(e):
            raise e
        for e in (RuntimeError("x"), asyncio.CancelledError(), KeyboardInterrupt()):
            with self.assertRaises(type(e)):
                self.hunt(lambda e=e: fails(e))
            self.assertEqual(E._hunt_count(), 0)
        self.hunt(lambda: self.read("after"))
        self.assertEqual(self.calls, [("after", {"fast": "all"})])

    def test_forty_hunts(self):
        self.many()
        ts = [threading.Thread(target=self.hunt, args=(lambda: time.sleep(.01),)) for _ in range(40)]
        [t.start() for t in ts], [t.join(5) for t in ts]
        self.assertEqual(E._hunt_count(), 0)

    def test_off_is_today_s(self):
        self.many()
        self.put("SLIDE_FAST_ALL", False)
        self.hunt(lambda: (self.read("a"), self.read("b", weak=True)))
        self.assertEqual(self.calls, [("a", {}), ("b", {"fast": "weak"})])
        self.assertFalse([k for _st, k in self.log if "hunts" in k])


if __name__ == "__main__":
    unittest.main()
