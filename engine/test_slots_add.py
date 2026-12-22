"""CRATE_SONG_SLOTS never pushes a download out (onesong-1221, Tuesday 22 December 2026). The whole hunt, find_edit, on
random search results with the network, the downloads and verify() stubbed, run twice: switch off, then on. Every row the
hunt downloads with the switch off it downloads with it on, wave by wave, and the rest are slot rows at most.
No network.   python3 test_slots_add.py [number of pools]"""
import asyncio
import os
import random
import socket
import sys
import tempfile
import time
import unittest
import wave
import zlib

os.environ.setdefault("CRATE_YTDLP_WORKER", "0")
os.environ.setdefault("CRATE_DATA_DIR", tempfile.mkdtemp(prefix="slots_add_"))
os.environ.setdefault("CRATE_KILL_PGROUP", "1")        # live: a scan's tally follows its threads
import crate_engine as E
import ytdl_pool as P

N = int(sys.argv.pop(1)) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 12
SONG, ART = "Wouldn't Believe", "Luhh Dyl"
OTHER = ["%s - Fake Love (slowed)", "%s - Believe Me", "%s Wouldnt Trust (sped up)", "%s type beat", "%s - Wouldn't Believe (slowed)",
         "%s - Wouldn't Believe", "%s wouldnt believe jersey club"]
SLOT = ["wouldnt believe", "Wouldnt Believe (slowed + reverb)", "wouldnt believe flipp (prod.kryd)", "WOULDNT BELIEVE sped up"]
REST = ["I still believe in your eyes (slowed)", "Can't believe we made it", "believe", "random phonk mix", "Make Believe x I'm Not Alone"]


def pool(rnd, lo=6, hi=70):
    out = []
    for i in range(rnd.randint(lo, hi)):
        k = rnd.random()
        t = rnd.choice(OTHER) % ART if k < .55 else rnd.choice(SLOT) if k < .72 else rnd.choice(REST)
        yt = rnd.random() < .25
        out.append({"title": t, "uploader": rnd.choice(["x", "kryd", ART, "y"]), "source": "youtube" if yt else "soundcloud",
                    "url": ("https://www.youtube.com/watch?v=id%09d" if yt else "https://soundcloud.com/u/t%d") % i,
                    "duration": rnd.choice([30.0, 95.0, 150.0, 210.0]), "plays": rnd.randint(0, 10 ** 6), "likes": 0})
    return out


class Hunt(unittest.TestCase):
    """one stubbed hunt: what it downloads, in which wave, and what the ranking pass gets"""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="slots_")
        cls.clip = os.path.join(cls.dir, "clip.wav")
        with wave.open(cls.clip, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
            r = random.Random(1)
            w.writeframes(bytes(r.randrange(256) for _ in range(2 * 8000 * 15)))

    def hunt(self, rows, on, good=0.0, slow=0.0, max_dl=14, tally=None):
        saved, gone = {}, []

        def put(o, k, v):
            gone.append((o, k, getattr(o, k)))
            setattr(o, k, v)
        got, log, tried = [], [], []

        def search(spec, *a, **k):
            q = str(spec[0] if isinstance(spec, (tuple, list)) else spec)
            r = random.Random(zlib.crc32(q.encode()))
            return [dict(c, query=q) for c in rows if r.random() < .5]

        def dl(url, dst, seconds=20, timeout=15, abort=None, **kw):
            got.append((os.path.basename(dst)[:2], url))
            if slow:
                time.sleep(slow * (zlib.crc32(url.encode()) % 7) / 7.0)
            with open(dst, "w") as f:
                f.write(url)
            return dst

        def verify(clip, path, seconds=20, clip_ctx=None, **kw):
            with open(path) as f:
                x = zlib.crc32(f.read().encode()) % 1000 / 1000.0
            hit = x < good
            return {"spectral": .5, "fp": .8 if hit else .4 + x / 5, "arr": .1, "core": 1.0 if hit else x / 2, "score": x, "same": hit,
                    "speed": 1.0, "bass_delta": 0.0, "lag": 0.0, "speed_conf": .5, "clip_tilt": 0.0, "cand_tilt": 0.0}

        def no_net(*a, **k):
            raise OSError("no network in this test")
        put(E, "SONG_SLOTS", on), put(E, "W1_SRC_QUOTA", True)
        if tally is None:
            put(E, "dl_clip", dl)
        else:                                       # the real dl_clip, so the scan's own ceiling is asked
            real = E.dl_clip

            def counted(url, dst, *a, **k):
                r = real(url, dst, *a, **k)
                tried.append((os.path.basename(dst)[:2], url, bool(r)))
                return r
            put(E, "dl_clip", counted), put(E, "_dl_direct", lambda url, dst, *a, **k: dl(url, dst))
        put(E, "_run_search", search), put(E, "web_search_edits", lambda *a, **k: [])
        put(E, "_producer_search", lambda *a, **k: [dict(rows[0], url="https://soundcloud.com/kryd/own", source="soundcloud",
                                                         uploader="kryd", title="wouldnt believe flipp (prod.kryd)", duration=150.0,
                                                         query="producer")])
        put(E._verify, "verify", verify), put(E._verify, "prepare_clip", lambda *a, **k: {"fp": None, "s": None})
        put(E, "_spec_of", lambda *a, **k: None), put(E, "_load", lambda p, *a, _f=E._load: _f(p, *a) if p == self.clip else no_net()), put(E, "eq_reread", lambda *a, **k: None)
        put(E, "tlog", lambda stage, secs, **kw: log.append((stage, kw)))
        put(socket.socket, "connect", no_net)
        E.net_calls = 0
        try:
            tok = E.SCAN_TALLY.set(tally)
            r = asyncio.run(E.find_edit(self.clip, "", "", SONG, ART, "", max_dl=max_dl))
        finally:
            E.SCAN_TALLY.reset(tok)
            for o, k, v in reversed(gone):
                setattr(o, k, v)
        self.tried = tried
        return got, log, r

    def test_a_hunt_at_the_download_ceiling_keeps_all_of_its_own(self):
        """live, 17 to 21 December 2026: 8 of 333 hunts had downloads refused at 64 a scan"""
        rnd, full, near, slots = random.Random(9), 0, 0, 0
        for n in range(max(4, N // 2)):
            rows, made, md = pool(rnd, 150, 260), [], [62, 64, 70][n % 3]
            for on in (False, True):
                t = E.ScanTally()
                self.hunt(rows, on, max_dl=md, tally=t)
                mine = [x for x in self.tried if x[0] != "so"]
                made.append((sorted(u for _p, u, _ok in mine), sum(ok for _p, _u, ok in mine), t.calls.get("download", 0),
                             t.over.get("download", 0), sum(1 for x in self.tried if x[0] == "so")))
            full += made[0][3] > 0
            near += made[0][2] >= 61
            slots += made[1][4]
            self.assertEqual(made[0][1], made[1][1], "%d: the hunt's own downloads that went through" % n)
            self.assertEqual(made[0], made[1][:4] + (0,), n)            # asked for, made, counted, refused: all as without slots
        print("hunts at the ceiling: %d refused some of their own already, %d made 61 or more" % (full, near))
        self.assertGreater(full, 0)
        self.assertGreater(slots, 0)

    def test_every_download_is_still_made(self):
        rnd, acted, own, stopped = random.Random(7), 0, 0, 0
        for n in range(N):
            rows, good = pool(rnd), rnd.choice([0.0, 0.0, .03, .1])
            a, la, ra = self.hunt(rows, False, good)
            b, lb, rb = self.hunt(rows, True, good)
            A, B = {u for _p, u in a}, {u for _p, u in b}
            main = [u for p, u in b if p != "so"]
            self.assertEqual(sorted(u for _p, u in a), sorted(main), n)              # the hunt's own list: nothing gone, nothing new
            self.assertTrue(A <= B and len(B) - len(A) <= E.SONG_SLOTS_N + 1, n)
            so = [kw for st, kw in lb if st == "song_slots"]
            self.assertFalse([kw for kw in so if kw.get("error")], so)
            self.assertFalse([kw for st, kw in lb if st == "song_slots_end" and kw.get("error")])
            self.assertFalse([1 for st, kw in la if st.startswith("song_slots")])
            rows_a = {c["url"]: (c.get("core"), c.get("fp")) for c in ra["ranked"]}
            rows_b = {c["url"]: (c.get("core"), c.get("fp")) for c in rb["ranked"]}
            slot = {u for p, u in b if p == "so"}
            self.assertTrue(all(rows_b.get(u) == v for u, v in rows_a.items() if u not in slot) or slot, n)
            acted += bool(so)
            own += any(kw["where"] == "dl_main" for kw in so)
            stopped += any(st == "song_slots_end" and kw.get("settled") for st, kw in lb)
        print("pools %d | slots acted on %d, the producer's own upload on %d, stopped by a settled clip on %d" % (N, acted, own, stopped))
        self.assertGreater(acted, N // 4)
        self.assertGreater(own, 0)


class Shared(unittest.TestCase):
    """what else a slot row shares with the hunt's own rows"""

    def lane(self, secs, n=2, landed=0.0):
        lane = E._SlotLane("clip", None, tempfile.mkdtemp(prefix="so_"), None)

        def one(snap, i):
            time.sleep(secs)
            return {"core": 1.0}
        lane.one = one
        lane.start([{"url": "u%d" % i} for i in range(n)])
        if landed:
            lane.landed |= {"u0", "u1"}
        return lane

    def test_the_join_never_takes_the_tempo_lanes_seconds(self):
        for most, top in ((0.0, .15), (.2, .4)):
            for landed in (0, 1):
                lane, t = self.lane(1.2, landed=landed), time.time()
                self.assertEqual(lane.join(None, most), [])
                self.assertLess(time.time() - t, top)
                lane.close()
        lane = self.lane(.1)
        self.assertEqual(len(lane.join(None, 1.0)), 2)
        self.assertEqual(len(self.lane(.1).join(None)), 2)          # no bound = the recall lane's own wait

    def test_a_slot_download_has_its_own_count_and_no_warm_worker(self):
        saved = {k: getattr(E, k) for k in ("_dl_direct", "_run_ytdlp", "_ytw_run", "YTDLP_WORKER", "budget_call")}
        kinds, ran = [], []

        def boom(*a, **k):
            raise RuntimeError("no direct path")
        try:
            E._dl_direct, E.YTDLP_WORKER = boom, True
            E.budget_call = lambda k: kinds.append(k) or True
            E._ytw_run = lambda *a, **k: ran.append("worker") or P.Result(fallback=True, why="busy")
            E._run_ytdlp = lambda *a, **k: ran.append("own")
            u, d = "https://soundcloud.com/a/b", os.path.join(tempfile.mkdtemp(prefix="w_"), "x.wav")
            lanes = []
            for prefix in ("so", "rc"):
                lane = E._RecallLane("clip", None, os.path.dirname(d), None, prefix=prefix)
                lane.run = lambda args, timeout: ran.append("own") or False
                lane.one({"url": u, "title": "t"}, 0)
                lanes.append((list(kinds), [x for x in ran if x == "worker"]))
                del kinds[:], ran[:]
            E.dl_clip(u, d)
            lanes.append((list(kinds), [x for x in ran if x == "worker"]))
        finally:
            for k, v in saved.items():
                setattr(E, k, v)
        self.assertEqual(lanes, [(["slot_download"], []), (["download"], ["worker"]), (["download"], ["worker"])])

    def test_the_floor_reads_go_to_the_hunts_own_rows_first(self):
        import server as S
        import test_same_sound as TS
        h = TS.Hunt("run_pool")
        h.setUp()
        saved = {k: getattr(S, k) for k in ("FLOOR_SECT", "FP_FLOOR_ALIGN", "_floor_align")}
        read = []

        def rows(slots):
            return ([TS.row("Give Me Everything", fp=.55, i=i, slot_lane=True) for i in range(90, 90 + slots)]
                    + [TS.row("Give Me Everything", fp=.55, i=i) for i in range(5)])
        try:
            S.FP_FLOOR_ALIGN, S._floor_align = True, lambda a, c, t: read.append(c["url"]) or None
            for sect, most in ((False, 2), (True, 4)):
                S.FLOOR_SECT, out = sect, []
                for slots in (0, 1, 3):
                    del read[:]
                    h.run_pool(rows(slots), on=False)
                    out.append(sorted(read))
                self.assertEqual(len(out[0]), most)
                self.assertEqual(out, [out[0]] * 3)
                del read[:]
                h.run_pool(rows(2)[:3], on=False)           # one row of its own: the slots may use what is free
                self.assertEqual(len(read), 3 if sect else 1)
        finally:
            for k, v in saved.items():
                setattr(S, k, v)
            h.tearDown()

    def test_the_two_late_lanes_ask_the_hunts_own_rows(self):
        with open(E.__file__.replace(".pyc", ".py"), encoding="utf-8") as f:
            src = f.read()
        self.assertEqual(src.count("tempo_lane_plan(_hunt_rows,"), 1)
        self.assertEqual(src.count('_hunt_rows = cands if _so_lane is None else [c for c in cands if not c.get("slot_lane")]'), 1)
        self.assertEqual(src.count('crown_near([c for c in cands if not c.get("slot_lane")])'), 1)


if __name__ == "__main__":
    unittest.main()
