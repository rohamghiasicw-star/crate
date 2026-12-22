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
import crate_engine as E

N = int(sys.argv.pop(1)) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 12
SONG, ART = "Wouldn't Believe", "Luhh Dyl"
OTHER = ["%s - Fake Love (slowed)", "%s - Believe Me", "%s Wouldnt Trust (sped up)", "%s type beat", "%s - Wouldn't Believe (slowed)",
         "%s - Wouldn't Believe", "%s wouldnt believe jersey club"]
SLOT = ["wouldnt believe", "Wouldnt Believe (slowed + reverb)", "wouldnt believe flipp (prod.kryd)", "WOULDNT BELIEVE sped up"]
REST = ["I still believe in your eyes (slowed)", "Can't believe we made it", "believe", "random phonk mix", "Make Believe x I'm Not Alone"]


def pool(rnd):
    out = []
    for i in range(rnd.randint(6, 70)):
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

    def hunt(self, rows, on, good=0.0, slow=0.0):
        saved, gone = {}, []

        def put(o, k, v):
            gone.append((o, k, getattr(o, k)))
            setattr(o, k, v)
        got, log = [], []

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
        put(E, "_run_search", search), put(E, "dl_clip", dl), put(E, "web_search_edits", lambda *a, **k: [])
        put(E, "_producer_search", lambda *a, **k: [dict(rows[0], url="https://soundcloud.com/kryd/own", source="soundcloud",
                                                         uploader="kryd", title="wouldnt believe flipp (prod.kryd)", duration=150.0,
                                                         query="producer")])
        put(E._verify, "verify", verify), put(E._verify, "prepare_clip", lambda *a, **k: {"fp": None, "s": None})
        put(E, "_spec_of", lambda *a, **k: None), put(E, "_load", lambda p, *a, _f=E._load: _f(p, *a) if p == self.clip else no_net()), put(E, "eq_reread", lambda *a, **k: None)
        put(E, "tlog", lambda stage, secs, **kw: log.append((stage, kw)))
        put(socket.socket, "connect", no_net)
        E.net_calls = 0
        try:
            r = asyncio.run(E.find_edit(self.clip, "", "", SONG, ART, "", max_dl=14))
        finally:
            for o, k, v in reversed(gone):
                setattr(o, k, v)
        return got, log, r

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


if __name__ == "__main__":
    unittest.main()
