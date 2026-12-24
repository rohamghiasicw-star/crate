"""Offline tests for CRATE_YT_WHOLE (ytwhole-1221): one cookie download brings the whole YouTube track, the head is cut
from it, and a later section is read from the same file. A stand-in downloader, a made-up track, no network.
run: /usr/bin/python3 test_yt_whole.py"""
import atexit
import concurrent.futures as cf
import glob
import os
import shutil
import subprocess
import tempfile
import time
import unittest
import wave

import numpy as np

import crate_engine as E
import verify as V
import ytdl_pool

T = tempfile.mkdtemp(prefix="ytwhole.")
atexit.register(shutil.rmtree, T, True)
SR, U = 22050, "https://www.youtube.com/watch?v=aaaaaaaaaa%d"


def write(path, x):
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32000).astype("<i2").tobytes())


def tune(seconds, seed):
    """a new three-note chord every 0.4 s: music enough for chromaprint, different everywhere"""
    r, out, n = np.random.RandomState(seed), [], int(SR * .4)
    t = np.arange(n) / SR
    for _ in range(int(seconds / .4)):
        f = 220.0 * 2 ** (r.choice(24, 3, replace=False) / 12.0)
        out.append(sum(np.sin(2 * np.pi * k * t) for k in f) / 4 * np.exp(-2 * t) + r.randn(n) * .01)
    return np.concatenate(out)


# YouTube serves m4a (fragmented) and webm (opus); a timeout leaves either one cut off mid-file
SONG = tune(130, 1)
write(T + "/song.wav", SONG)
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", T + "/song.wav", "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+frag_keyframe+empty_moov", T + "/song.m4a"], check=True)
write(T + "/clip.wav", SONG[SR * 70:SR * 92])              # the clip plays the song from 1:10
CTX = V.prepare_clip(T + "/clip.wav", 20)
PLAN = {"entries": [{"title": "Night Drive", "m0": 70.0, "s": 1.0}]}


class Base(unittest.TestCase):
    MODE = "on"

    def setUp(self):
        self.d = tempfile.mkdtemp(dir=T)
        self.calls, self.log = [], []
        self.keep = {k: getattr(E, k) for k in ("YT_WHOLE", "YTDLP_WORKER", "_ytw_run", "_ytckf_take", "tlog", "dl_section",
                                                "SLIDE_WEAK", "YT_CKF_CLIENTS")}
        with open(self.d + "/ck", "w") as f:
            f.write("# none\n")
        E.YT_WHOLE, E.YTDLP_WORKER, E.YT_CKF_CLIENTS = self.MODE, True, ""
        E._ytckf_take = lambda scan, url: (self.d + "/ck", ("s",))
        E.tlog = lambda stage, secs, **kw: self.log.append((stage, kw))
        E.dl_section = lambda *a, **k: self.calls.append("dl_section")
        E._ytw_run = self.fetch
        self.part = None                # bytes that land before the clock stops the fetch

    def tearDown(self):
        for k, v in self.keep.items():
            setattr(E, k, v)

    def fetch(self, args, timeout, abort, kind, url):
        """the stand-in: writes what yt-dlp would have written for this argv"""
        self.calls.append((list(args), timeout))
        out = args[args.index("-o") + 1]
        if "--download-sections" in args:
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", T + "/song.m4a", "-t", "20", out.replace("%(ext)s", "wav")])
            return ytdl_pool.Result(rc=0)
        dst = out.replace("%(ext)s", "m4a")
        if self.part is None:
            shutil.copy(T + "/song.m4a", dst)
            return ytdl_pool.Result(rc=0)
        with open(T + "/song.m4a", "rb") as a, open(dst + ".part", "wb") as b:
            b.write(a.read(self.part))
        return ytdl_pool.Result(rc=1, timed_out=True)

    def row(self, i=1, title="Night Drive", dur=130.0, **kw):
        return dict({"title": title, "url": U % i, "source": "youtube", "duration": dur}, **kw)

    def scan(self, rows, plan=PLAN):
        run, ck = E._SeekRun(plan), E._YtCkfScan(6)
        ck.reserve(rows)
        for c in rows:
            run.whole_want(c, CTX, ck)
        return run, ck

    def head(self, c, ck):
        p = E._dl_yt_ckf_go(c["url"], self.d + "/c1.wav", 20, None, ck)
        return p, (V.verify(T + "/clip.wav", p, 20, clip_ctx=CTX) if p else None)

    def stages(self, s):
        return [kw for st, kw in self.log if st == s]


class Mode(unittest.TestCase):
    def test_only_the_two_words_turn_it_on(self):
        for v, want in ((None, "off"), ("", "off"), ("0", "off"), ("1", "off"), ("true", "off"), ("On", "on"), (" measure ", "measure")):
            self.assertEqual(E._yt_whole_mode(v), want)


class Off(Base):
    MODE = "off"

    def test_nothing_changes(self):
        c = self.row()
        run, ck = self.scan([c])
        self.assertEqual((run.whole, ck.whole), ({}, {}))
        p, v = self.head(c, ck)
        args, limit = self.calls[0]
        self.assertIn("--download-sections", args)
        self.assertEqual(limit, E.YT_CKF_TIMEOUT)
        self.assertFalse(self.stages("yt_whole"))
        self.assertNotIn("whole", self.stages("yt_ck")[0])
        self.assertEqual(run.rescore(c, v, p, T + "/clip.wav", CTX, self.d, 1)["meas"], "unmeasured")
        self.assertEqual(self.calls[-1], "dl_section")


class Want(Base):
    def why(self, c, plan=PLAN):
        run, _ck = self.scan([c], plan)
        return (run.whole.get(c["url"]) or {}).get("why"), [x["refused"] for x in self.stages("yt_whole")]

    def test_a_placed_row(self):
        self.assertEqual(self.why(self.row()), ("placed", [None]))

    def test_the_caps(self):
        self.assertEqual(self.why(self.row(dur=600.0))[0], "placed")
        self.log.clear()
        self.assertEqual(self.why(self.row(dur=601.0)), (None, ["too long"]))
        self.log.clear()
        self.assertEqual(self.why(self.row(dur=3700.0)), (None, ["too long"]))
        self.log.clear()
        self.assertEqual(self.why(self.row(dur=None)), (None, ["length unknown"]))

    def test_rows_that_never_ask(self):
        for c in (self.row(title="Another Song"), self.row(source="soundcloud", url="https://soundcloud.com/a/b"),
                  self.row(dl_seconds=40), self.row(dur=75.0)):
            self.assertEqual(self.why(c)[0], None, c)
        self.assertEqual(self.why(self.row(), {"entries": [{"title": "Night Drive", "m0": 0.2, "s": 1.0}]})[0], None)
        run, ck = E._SeekRun(PLAN), E._YtCkfScan(6)                 # no cookie slot
        self.assertFalse(run.whole_want(self.row(), CTX, ck))

    def test_a_named_song_with_no_place_takes_three(self):
        rows = [self.row(i) for i in range(5)]
        run, ck = self.scan(rows, {"entries": [], "slide": {"title": "Night Drive", "tkey": "night drive", "s": 1.0}})
        self.assertEqual(sorted(run.whole), [U % i for i in range(E.YT_WHOLE_NAMED)])

    def test_the_command(self):
        a = E._yt_whole_args("u", "/x/c1", "/ck")
        f = a[a.index("-f") + 1].split("/")                    # audio first, then the combined file, both capped
        self.assertEqual((f[0], f[1].split("[")[0], len(f)), ("bestaudio[filesize<?15M]", "best", 2))
        self.assertIn("[filesize<?15M]", f[1])
        self.assertEqual(a[a.index("--max-filesize") + 1], "15M")
        self.assertNotIn("--download-sections", a)


class On(Base):
    def test_the_section_is_read_from_the_same_download(self):
        c = self.row()
        run, ck = self.scan([c])
        p, v = self.head(c, ck)
        self.assertEqual(self.calls[0][1], E.YT_WHOLE_TIMEOUT)
        self.assertLess(v["fp"], 0.70)                               # the first 20 s are another part of the song
        sk = run.rescore(c, v, p, T + "/clip.wav", CTX, self.d, 1)
        self.assertTrue(sk["adopt"])
        self.assertGreater(sk["fp"], 0.85)
        self.assertAlmostEqual(sk["row"]["seek_at"], 70, delta=2.5)
        self.assertEqual(len(self.calls), 1)                         # one fetch, no section download
        self.assertEqual(run.fetches, 0)                             # and none of the section cap
        run.whole_drop(c)
        self.assertFalse(glob.glob(self.d + "/*whole*"))

    def test_the_head_is_the_head(self):
        """the head cut from the track scores what the 20 s download scores"""
        c = self.row()
        run, ck = self.scan([c])
        _p, v = self.head(c, ck)
        ck.whole.clear()
        _p, w = self.head(c, ck)
        for k in ("fp", "core", "arr", "speed", "bass_delta"):
            self.assertAlmostEqual(v[k], w[k], places=2, msg=k)

    def test_out_of_time(self):
        """with 20 s landed the head counts as before; with less the row is lost, as before"""
        n = os.path.getsize(T + "/song.m4a")
        c = self.row()
        run, ck = self.scan([c])
        self.part = int(n * .30)
        p, v = self.head(c, ck)
        self.assertTrue(p)
        self.assertEqual((self.stages("yt_ck")[-1]["kind"], self.stages("yt_ck")[-1]["ok"]), ("partial", True))
        self.assertFalse(run.rescore(c, v, p, T + "/clip.wav", CTX, self.d, 1)["adopt"])     # 1:10 had not landed
        run, ck = self.scan([c])
        self.part = int(n * .08)
        self.assertIsNone(self.head(c, ck)[0])
        self.assertEqual(self.stages("yt_ck")[-1]["kind"], "timeout")
        self.assertFalse(glob.glob(self.d + "/c1.*"))

    def test_a_webm_cut_off_partway_still_gives_the_head(self):
        w = T + "/song.webm"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", T + "/song.wav", "-c:a", "libopus", "-b:a", "128k", w], check=True)
        n = os.path.getsize(w)
        with open(w, "rb") as f:
            b = f.read()
        for share, want in ((.60, True), (.20, True), (.05, False)):        # 78 s, 26 s and 6 s landed
            stem = self.d + "/w"
            with open(stem + ".whole.webm.part", "wb") as f:
                f.write(b[:int(n * share)])
            q = {"why": "placed", "dur": 130.0, "raw": None, "partial": False}
            self.assertEqual(E._yt_whole_land(q, stem, stem + ".wav", 20, False), want, share)
            self.assertEqual((bool(q["raw"]), q["partial"]), (want, True))
            for f in glob.glob(stem + ".*"):
                os.remove(f)

    def test_the_combined_file_works_too(self):
        """picture and sound in one mp4, cut off partway: the head still comes out"""
        w, stem = T + "/song.mp4", self.d + "/v"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x180:r=10", "-i", T + "/song.wav",
                        "-shortest", "-c:v", "mpeg4", "-b:v", "60k", "-c:a", "aac", "-movflags", "+faststart", w], check=True)
        with open(w, "rb") as f, open(stem + ".whole.mp4.part", "wb") as g:
            g.write(f.read(int(os.path.getsize(w) * .6)))
        q = {"why": "placed", "dur": 130.0, "raw": None, "partial": False}
        self.assertTrue(E._yt_whole_land(q, stem, stem + ".wav", 20, False))
        self.assertEqual((q["ext"], q["partial"]), ("mp4", True))
        got = E._yt_whole_cut(q["raw"], stem + ".sec.wav", 50.0, 20.0)
        self.assertGreater(got[1], 19)

    def test_a_track_over_the_size_cap_is_not_kept(self):
        keep, E.YT_WHOLE_MAX_MB = E.YT_WHOLE_MAX_MB, 1
        try:
            c = self.row()
            _run, ck = self.scan([c])
            self.assertIsNone(self.head(c, ck)[0])
            self.assertFalse(glob.glob(self.d + "/*whole*"))
        finally:
            E.YT_WHOLE_MAX_MB = keep

    def test_a_named_song_is_read_whole(self):
        E.SLIDE_WEAK = True
        c = self.row()
        run, ck = self.scan([c], {"entries": [], "slide": {"title": "Night Drive", "tkey": "night drive", "s": 1.0}})
        p, v = self.head(c, ck)
        v = dict(v, core=0.1, fp=0.5)                                # a weak head
        r = run.rescore(c, v, p, T + "/clip.wav", CTX, self.d, 1)["pending"].result(timeout=60)
        run.close()
        self.assertTrue(r["adopt"] and r["weak"])
        self.assertFalse(glob.glob(self.d + "/*whole*"))


class Measure(Base):
    MODE = "measure"

    def test_the_answer_is_todays_and_the_log_has_the_section(self):
        c = self.row()
        run, ck = self.scan([c])
        p, v = self.head(c, ck)
        self.assertEqual(self.calls[0][1], E.YT_CKF_TIMEOUT)         # never waits longer than today
        was = dict(c)
        sk = run.rescore(c, v, p, T + "/clip.wav", CTX, self.d, 1)
        self.assertEqual((sk["meas"], sk["adopt"]), ("unmeasured", False))      # today's read, which fails
        self.assertEqual(self.calls[-1], "dl_section")
        state = {k: x for k, x in vars(run).items() if isinstance(x, (int, float, bool))}
        run.whole_measure(c, v, p, T + "/clip.wav", CTX, self.d, 1)
        for _ in range(200):
            if self.stages("yt_whole_read"):
                break
            time.sleep(.1)
        r = self.stages("yt_whole_read")[0]
        self.assertTrue(r["would"])
        self.assertGreater(r["fp"], 0.85)
        self.assertEqual(c, was)
        self.assertEqual(state, {k: x for k, x in vars(run).items() if isinstance(x, (int, float, bool))})
        self.assertEqual(len(self.stages("seek_moff")), 1)           # the measured read logs under its own name
        run.close()
        time.sleep(.3)
        self.assertFalse(glob.glob(self.d + "/*whole*"))
        self.assertTrue(os.path.exists(p))

    def measured(self, run, c, v, p):
        run.whole_measure(c, v, p, T + "/clip.wav", CTX, self.d, 1)
        for _ in range(200):
            if self.stages("yt_whole_read"):
                return self.stages("yt_whole_read")[0]
            time.sleep(.1)

    def test_the_scans_own_two_song_reads_go_on(self):
        """the measured read ends by closing its own copy of the run: never the scan's CRATE_PAIR_READ reads or fetches"""
        c = self.row()
        run, ck = self.scan([c])
        p, v = self.head(c, ck)
        read, fetch = cf.Future(), cf.Future()
        run._px, run._pfx = cf.ThreadPoolExecutor(1), cf.ThreadPoolExecutor(1)
        run._pq, run._pfq = [{"fut": read}], [(-2, 0.0, fetch, ())]
        run.pair_go = go = lambda: None
        self.assertTrue(self.measured(run, c, v, p)["would"])
        time.sleep(.3)
        self.assertFalse(read.cancelled() or fetch.cancelled())
        self.assertEqual((len(run._pq), len(run._pfq), run.pair_go), (1, 1, go))
        self.assertEqual([x.submit(int, 3).result(5) for x in (run._px, run._pfx)], [3, 3])
        run.close()
        self.assertTrue(read.cancelled() and fetch.cancelled())     # the scan's own end still stops them

    def test_the_folder_waits_for_the_read(self):
        """CRATE_READ_DIR_HOLD: a folder deleted while the measured read is queued goes after it, not under it"""
        keep, E.READ_DIR_HOLD = E.READ_DIR_HOLD, True
        try:
            c = self.row()
            run, ck = self.scan([c])
            p, v = self.head(c, ck)
            run._wx = cf.ThreadPoolExecutor(1)
            run._wx.submit(time.sleep, .5)
            run.whole_measure(c, v, p, T + "/clip.wav", CTX, self.d, 1)
            E._cleanup_dir(self.d)
            self.assertTrue(os.path.isdir(self.d))
            for _ in range(200):
                if not os.path.isdir(self.d):
                    break
                time.sleep(.1)
            self.assertFalse(os.path.isdir(self.d))
            self.assertTrue(self.stages("yt_whole_read")[0]["would"])
            run.close()
        finally:
            E.READ_DIR_HOLD = keep

    def test_only_tracks_up_to_four_minutes(self):
        for d, want in ((240.0, True), (241.0, False), (None, False)):
            c = self.row(dur=d)
            self.assertEqual(c["url"] in self.scan([c])[0].whole, want, d)

    def test_a_closed_scan_reads_nothing(self):
        c = self.row()
        run, ck = self.scan([c])
        p, v = self.head(c, ck)
        run.close()
        run.whole_measure(c, v, p, T + "/clip.wav", CTX, self.d, 1)
        self.assertFalse(self.stages("yt_whole_read"))


if __name__ == "__main__":
    unittest.main()
