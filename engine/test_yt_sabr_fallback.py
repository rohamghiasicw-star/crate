"""YT SABR FALLBACK + YT DEAD SKIP's wall rule (reliability 2026-12-09). Offline: no network."""
import os, sys, subprocess, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crate_engine as E

U = "https://www.youtube.com/watch?v=-Cnyc4e48b4"


class T(unittest.TestCase):
    def setUp(self):
        self.saved = (E._dl_direct, E._run_ytdlp, dict(E._YT_ROUTE), E.YT_SABR_FALLBACK)
        self.tmp = tempfile.mkdtemp()
        self.calls = []
        self.direct_err = "ERROR: [youtube] -Cnyc4e48b4: Requested format is not available."

        def direct(*a, **k):
            raise RuntimeError(self.direct_err)

        def run(args, **kw):
            self.calls.append(list(args))
            android = "--extractor-args" in args
            if android or self.default_fails:
                raise subprocess.CalledProcessError(1, args)
            dst = args[args.index("-o") + 1].replace(".%(ext)s", ".wav")
            open(dst, "wb").write(b"RIFF")
        E._dl_direct, E._run_ytdlp = direct, run
        E._YT_ROUTE.update(fails=0, wall=0)
        self.default_fails = False

    def tearDown(self):
        E._dl_direct, E._run_ytdlp = self.saved[0], self.saved[1]
        E._YT_ROUTE.clear(); E._YT_ROUTE.update(self.saved[2])
        E.YT_SABR_FALLBACK = self.saved[3]

    def dl(self, i=0):
        return E.dl_clip(U, os.path.join(self.tmp, "c%d.wav" % i))

    def test_android_first_then_default_clients(self):
        got = self.dl()
        self.assertTrue(got and os.path.exists(got))
        self.assertEqual(len(self.calls), 2)
        self.assertIn("youtube:player_client=android", self.calls[0])
        self.assertNotIn("--extractor-args", self.calls[1])
        self.assertEqual(self.calls[0][:self.calls[0].index("--extractor-args")], self.calls[1])
        self.assertEqual(E._YT_ROUTE["fails"], 0)

    def test_android_success_is_untouched(self):
        def run(args, **kw):
            self.calls.append(list(args))
            open(args[args.index("-o") + 1].replace(".%(ext)s", ".wav"), "wb").write(b"RIFF")
        E._run_ytdlp = run
        self.assertTrue(self.dl())
        self.assertEqual(len(self.calls), 1)

    def test_no_retry_on_the_bot_wall(self):
        self.direct_err = "ERROR: [youtube] x: Sign in to confirm you're not a bot."
        self.assertIsNone(self.dl())
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(E._YT_ROUTE["wall"], 1)

    def test_flag_off(self):
        E.YT_SABR_FALLBACK = False
        self.assertIsNone(self.dl())
        self.assertEqual(len(self.calls), 1)

    def test_three_sabr_failures_never_switch_youtube_off(self):
        self.default_fails = True
        for i in range(4):
            self.assertIsNone(self.dl(i))
        self.assertTrue(E._yt_route_dead())
        self.assertEqual(E._YT_ROUTE["wall"], 0)
        self.assertFalse(E._yt_dead_skip(U))

    def test_soundcloud_never_retried(self):
        E._dl_direct = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))
        E.dl_clip("https://soundcloud.com/a/b", os.path.join(self.tmp, "s.wav"))
        self.assertEqual(len(self.calls), 1)


class Conc(unittest.TestCase):
    def test_cookie_downloads_wait_their_turn(self):
        import threading, time
        saved = (E._YTCKF_SEM, E._dl_yt_ckf_go, E._ytckf_holds)
        live, peak = [0], [0]
        lock = threading.Lock()

        def go(*a):
            with lock:
                live[0] += 1; peak[0] = max(peak[0], live[0])
            time.sleep(0.2)
            with lock:
                live[0] -= 1
            return "ok"
        try:
            E._YTCKF_SEM = threading.BoundedSemaphore(2)
            E._dl_yt_ckf_go = go
            E._ytckf_holds = lambda scan, url: True
            out = []
            ts = [threading.Thread(target=lambda: out.append(E._dl_yt_ckf(U, "x.wav", 20, None, object())))
                  for _ in range(6)]
            [t.start() for t in ts]; [t.join() for t in ts]
            self.assertEqual(out, ["ok"] * 6)
            self.assertEqual(peak[0], 2)
        finally:
            E._YTCKF_SEM, E._dl_yt_ckf_go, E._ytckf_holds = saved

    def test_on_by_default_three_at_once(self):
        # 2026-12-13: 3 at once by default (82-100% ok at <= 3, 1-9% at 8+), wait 10 s
        self.assertEqual(E.YT_CKF_CONC, 3)
        self.assertIsNotNone(E._YTCKF_SEM)
        self.assertEqual(E.YT_CKF_CONC_WAIT, 10.0)

    def test_fourth_row_waits_and_gives_up_without_a_slot(self):
        import threading, time
        saved = (E._YTCKF_SEM, E._dl_yt_ckf_go, E._ytckf_holds, E.YT_CKF_CONC_WAIT, E.tlog)
        rows, spent = [], []
        try:
            E._YTCKF_SEM = threading.BoundedSemaphore(3)
            for _ in range(3):
                E._YTCKF_SEM.acquire()             # three downloads already running
            E._dl_yt_ckf_go = lambda *a: spent.append(1) or "ok"
            E._ytckf_holds = lambda scan, url: True
            E.YT_CKF_CONC_WAIT = 0.4
            E.tlog = lambda stage, secs, **kw: rows.append(dict(kw, stage=stage, secs=secs))
            t0 = time.time()
            out = E._dl_yt_ckf(U, "x.wav", 20, None, object())
            self.assertIsNone(out)
            self.assertEqual(spent, [])            # never reached _ytckf_take: no slot, no hour count
            self.assertLess(time.time() - t0, 1.5)
            w = [r for r in rows if r["stage"] == "yt_ck_wait"]
            self.assertEqual(len(w), 1)
            self.assertIs(w[0]["got"], False)
        finally:
            (E._YTCKF_SEM, E._dl_yt_ckf_go, E._ytckf_holds, E.YT_CKF_CONC_WAIT, E.tlog) = saved


if __name__ == "__main__":
    unittest.main()
