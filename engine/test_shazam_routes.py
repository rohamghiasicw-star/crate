#!/usr/bin/env python3
"""SHAZAM ROUTE HEALTH + AUDD FALLBACK (2026-12-13): find_song's per-route pacer.

Offline: Shazam is a fake whose answer depends on which route (index into _SHZ_ROUTES) the
pacer picked for the call, read from find_song._ROUTE_CV exactly as the real _OneShot does.

    /usr/bin/python3 engine/test_shazam_routes.py
"""
import asyncio
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="shzroute.")
TLOG = os.path.join(TMP, "tlog.jsonl")
os.environ.update({"CRATE_SHAZAM_BACKEND": "shazamio", "CRATE_SHAZAM_PACE": "1",
                   "CRATE_SHAZAM_PACE_N": "40", "CRATE_SHAZAM_PACE_WINDOW_S": "3",
                   "CRATE_SHAZAM_PACE_MAX_WAIT_S": "4", "CRATE_SHAZAM_PACE_SCAN_WAIT_S": "5",
                   "CRATE_SHAZAM_429_BACKOFF_S": "0.2", "CRATE_SHAZAM_MEMO_S": "0",
                   "CRATE_SHAZAM_PROBE_S": "0.3",
                   "CRATE_SHAZAM_PROXIES": "http://r1:8888,http://r2:8888,http://r3:8888",
                   "CRATE_SHAZAM_ROUTE_WINDOW_S": "3", "CRATE_SHAZAM_ROUTE_N": "2",
                   "CRATE_SHAZAM_ROUTE_COOL_S": "1.5", "CRATE_SHAZAM_ROUTE_NET_COOL_S": "2.5"})
for k in ("CRATE_SHAZAM_ROUTE_HEALTH", "CRATE_AUDD", "CRATE_AUDD_TOKEN"):
    os.environ.pop(k, None)
sys.path.insert(0, HERE)
import find_song as F       # noqa: E402

ROWS = []
F.TLOG = lambda stage, secs, **kw: ROWS.append(dict(kw, stage=stage, secs=secs))


class Sig(object):
    class _S(object):
        def __init__(self, uri):
            self.uri, self.samples = uri, 192000

    def __init__(self, uri):
        self.signature = Sig._S(uri)


class FakeRec(object):
    async def recognize_path(self, path):
        return Sig("sig:" + os.path.basename(path))


UP = {"bad": {}, "log": []}     # bad: route -> 429 / "net" / "slow"


class FakeShazam(object):
    core_recognizer = FakeRec()

    async def send_recognize_request_v2(self, sig=None):
        ri = F._ROUTE_CV.get()
        UP["log"].append(ri)
        b = UP["bad"].get(ri)
        if b == 429:
            raise F._Refused(429)
        if b == "net":
            raise F._Refused("net ClientProxyConnectionError")
        if b == "slow":
            await asyncio.sleep(5)
        return {"track": {"title": "T", "subtitle": "A", "url": "u", "key": "k", "images": {}},
                "matches": [{"frequencyskew": 0.0, "timeskew": 0.0}]}


F._oneshot_shazam = lambda: FakeShazam()


def run_scan(paths, patient=False, deadline_s=None, timeout=1.0):
    out = {"ans": []}

    async def go():
        d = F.scan_begin()
        d["patient"] = patient
        if deadline_s:
            d["deadline"] = time.time() + deadline_s
        for i, p in enumerate(paths):
            try:
                out["ans"].append(await F.shazam_call(p, timeout, meta=(float(i), 1.0)))
            except Exception as e:
                out["ans"].append(e)
        out["scan"] = d
    loop = asyncio.new_event_loop()
    loop.run_until_complete(go())
    loop.close()
    return out["ans"], out["scan"]


def reset():
    with F._PACER.lock:
        F._PACER.sent.clear()
        F._PACER.hold_until = 0.0
        F._PACER.bad_run = 0
        F._PACER.canary = False
        F._PACER.stall_t0 = None
        F._PACER.routes = F._Routes()
    with F._AUDD_LOCK:
        F._AUDD_SENT.clear()
    UP["bad"], UP["log"] = {}, []
    del ROWS[:]
    F.ROUTE_HEALTH = True
    F.AUDD, F.AUDD_TOKEN = False, ""


class Routes(unittest.TestCase):
    def setUp(self):
        reset()

    def test_four_routes_configured(self):
        self.assertEqual(len(F._SHZ_ROUTES), 4)
        self.assertTrue(F._routed())

    def test_a_burst_spreads_over_every_route_first(self):
        ans, sc = run_scan(["/tmp/s_%d.wav" % i for i in range(4)])
        self.assertTrue(all(isinstance(a, dict) for a in ans), ans)
        self.assertEqual(sorted(UP["log"]), [0, 1, 2, 3])      # no route twice before all once

    def test_a_refusal_cools_only_that_route_and_the_retry_goes_now(self):
        UP["bad"] = {0: 429}
        t0 = time.time()
        ans, sc = run_scan(["/tmp/r_0.wav"])
        self.assertIsInstance(ans[0], dict)                    # answered on the next route
        self.assertLess(time.time() - t0, 0.5)                 # no global 4 s / 30 s hold
        self.assertEqual(UP["log"][:2], [0, 1])
        self.assertEqual((sc["http429"], sc["throttled"], sc["answered"]), (1, 0, 1))
        with F._PACER.lock:
            self.assertEqual(F._PACER.hold_until, 0.0)
            snap = F._PACER.routes.snapshot(time.time())
        self.assertGreater(snap[0]["cool_s"], 1.0)
        self.assertEqual(snap[1]["cool_s"], 0.0)

    def test_a_cooling_route_is_skipped(self):
        UP["bad"] = {0: 429}
        run_scan(["/tmp/c_0.wav"])
        UP["bad"] = {}
        UP["log"][:] = []
        run_scan(["/tmp/c_%d.wav" % i for i in range(1, 4)])
        self.assertNotIn(0, UP["log"])

    def test_a_first_ask_stops_after_three_routes_refuse(self):
        UP["bad"] = {0: 429, 1: 429, 2: 429, 3: 429}
        ans, sc = run_scan(["/tmp/x_0.wav", "/tmp/x_1.wav"])
        self.assertIsInstance(ans[0], F.Throttled)
        self.assertIn("refused on 3 routes", str(ans[0]))
        self.assertIsInstance(ans[1], F.Throttled)              # scan already throttled: no call
        self.assertEqual(len(UP["log"]), 3)
        self.assertEqual(len(set(UP["log"])), 3)                # three different addresses
        self.assertEqual((sc["http429"], sc["why"]), (3, "http 429"))

    def test_a_dead_relay_is_ejected(self):
        UP["bad"] = {0: "net"}
        ans, sc = run_scan(["/tmp/d_%d.wav" % i for i in range(5)], patient=True,
                           deadline_s=10)
        self.assertTrue(all(isinstance(a, dict) for a in ans), ans)
        self.assertEqual(UP["log"].count(0), 1)                 # tried once, then cooled
        with F._PACER.lock:
            snap = F._PACER.routes.snapshot(time.time())
        self.assertEqual(snap[0]["net"], 1)
        self.assertLess(snap[0]["score"], 0.6)
        self.assertGreater(snap[0]["cool_s"], 1.5)

    def test_per_route_cap_then_a_slot_wait(self):
        # ROUTE_N 2 a 3 s window on 4 routes = 8 calls; the 9th waits for the oldest to age out
        t0 = time.time()
        ans, sc = run_scan(["/tmp/n_%d.wav" % i for i in range(9)], patient=True,
                           deadline_s=10)
        self.assertTrue(all(isinstance(a, dict) for a in ans), ans)
        self.assertEqual(max(UP["log"].count(i) for i in range(4)), 3)
        self.assertGreater(time.time() - t0, 2.0)
        self.assertGreater(sc["waited"], 2.0)

    def test_every_route_refusing_runs_into_the_cap_as_busy(self):
        UP["bad"] = {0: 429, 1: 429, 2: 429, 3: 429}
        ans, sc = run_scan(["/tmp/b_0.wav"], patient=True, deadline_s=8.0)
        self.assertIsInstance(ans[0], F.Throttled)
        self.assertEqual(sc["throttled"], 1)
        self.assertIn(sc["why"], ("slot", "http 429"))

    def test_a_timeout_cools_the_route_and_stays_a_stall(self):
        zb = F.ZERO_BUSY
        F.ZERO_BUSY = False                  # the 4e43e7a rule: one timed-out call is a stall
        try:
            UP["bad"] = {0: "slow"}
            ans, sc = run_scan(["/tmp/t_0.wav"], timeout=0.3)
        finally:
            F.ZERO_BUSY = zb
        self.assertIsInstance(ans[0], asyncio.TimeoutError)
        self.assertEqual(sc["timeouts"], 1)
        with F._PACER.lock:
            snap = F._PACER.routes.snapshot(time.time())
        self.assertEqual(snap[0]["to"], 1)
        self.assertGreater(snap[0]["cool_s"], 0.0)

    def test_zero_busy_a_timeout_is_resent_on_another_route(self):
        # ZERO SHAZAM BUSY: the stalled route cools, the call goes out again on a healthy one
        UP["bad"] = {0: "slow"}
        ans, sc = run_scan(["/tmp/t2_0.wav"], timeout=0.3)
        self.assertIsInstance(ans[0], dict)
        self.assertEqual(sc["timeouts"], 1)              # the raw count still shows the stall
        self.assertEqual(F.open_timeouts(sc), 0)          # ... but the window got its answer
        with F._PACER.lock:
            snap = F._PACER.routes.snapshot(time.time())
        self.assertEqual(snap[0]["to"], 1)
        self.assertEqual(snap[1]["ok"], 1)

    def test_zero_busy_every_route_stalls_is_an_open_stall(self):
        UP["bad"] = {0: "slow", 1: "slow", 2: "slow", 3: "slow"}
        ans, sc = run_scan(["/tmp/t3_0.wav"], timeout=0.3)
        self.assertIsInstance(ans[0], asyncio.TimeoutError)
        self.assertEqual(sc["timeouts"], 1 + F.ROUTE_TIMEOUT_TRIES)
        self.assertEqual(F.open_timeouts(sc), 1)

    def test_zero_busy_global_cap_follows_the_routes(self):
        pn = F.PACE_N
        try:
            F.PACE_N = 3
            self.assertEqual(F._pace_n(), F.ROUTE_N * len(F._SHZ_ROUTES))
            F.ZERO_BUSY = False
            self.assertEqual(F._pace_n(), 3)
        finally:
            F.PACE_N = pn
            F.ZERO_BUSY = True

    def test_tlog_rows_carry_the_route_index_only(self):
        UP["bad"] = {0: 429}
        run_scan(["/tmp/l_0.wav"])
        rr = [r for r in ROWS if r["stage"] == "shazam_route"]
        self.assertEqual([(r["r"], r["st"]) for r in rr], [(0, 429), (1, "ok")])
        self.assertNotIn("r1:8888", json.dumps(rr))

    def test_health_snapshot_has_routes_without_urls(self):
        run_scan(["/tmp/h_0.wav"])
        snap = F.pace_stats()
        self.assertEqual(len(snap["routes"]), 4)
        self.assertEqual(snap["routes_free"], 4)
        self.assertNotIn("8888", json.dumps(snap))

    def test_score_heals_with_time(self):
        st = {"score": 0.4, "score_t": time.time() - F.ROUTE_SCORE_HALF_S}
        self.assertAlmostEqual(F._Routes._score(st, time.time()), 0.7, places=2)

    def test_flag_off_is_the_old_global_hold(self):
        F.ROUTE_HEALTH = False
        self.assertFalse(F._routed())
        UP["bad"] = {None: 429}                                 # blind round-robin: no index
        ans, sc = run_scan(["/tmp/o_0.wav"])
        self.assertIsInstance(ans[0], F.Throttled)
        self.assertIn("refused twice", str(ans[0]))
        self.assertNotIn("routes", F.pace_stats())

    def test_one_route_is_untouched(self):
        saved = list(F._SHZ_ROUTES)
        try:
            F._SHZ_ROUTES[:] = [""]
            self.assertFalse(F._routed())
            F._PACER.refused(429, None)
            self.assertGreater(F._PACER.hold_until, time.time())
        finally:
            F._SHZ_ROUTES[:] = saved


class AudD(unittest.TestCase):
    def setUp(self):
        reset()
        self.calls = []

        async def fake_call(path):
            self.calls.append(path)
            return {"title": "Song", "artist": "Art", "url": "https://lis.tn/x", "key": None,
                    "art": None, "freqskew": None, "timeskew": None, "backend": "audd"}, True
        self._orig = F._audd_call
        F._audd_call = fake_call
        UP["bad"] = {0: 429, 1: 429, 2: 429, 3: 429}

    def tearDown(self):
        F._audd_call = self._orig
        F.AUDD, F.AUDD_TOKEN = False, ""

    def test_off_by_default(self):
        self.assertFalse(F.AUDD)
        self.assertEqual(F.AUDD_TOKEN, "")
        ans, sc = run_scan(["/tmp/a_0.wav"])
        self.assertIsInstance(ans[0], F.Throttled)
        self.assertEqual(self.calls, [])

    def test_on_without_a_token_does_nothing(self):
        F.AUDD = True
        ans, sc = run_scan(["/tmp/a_1.wav"])
        self.assertIsInstance(ans[0], F.Throttled)
        self.assertEqual(self.calls, [])

    def test_on_answers_a_throttled_probe_capped_per_scan(self):
        F.AUDD, F.AUDD_TOKEN = True, "k"
        ans, sc = run_scan(["/tmp/a_%d.wav" % i for i in range(2, 6)])
        self.assertEqual([a.get("backend") for a in ans[:2]], ["audd", "audd"])
        self.assertIsInstance(ans[2], F.Throttled)              # per-scan cap 2
        self.assertEqual(len(self.calls), 2)
        self.assertEqual((sc["audd"], sc["audd_answered"]), (2, 2))
        self.assertTrue(any(r["stage"] == "audd_probe" for r in ROWS))

    def test_an_audd_error_is_still_busy(self):
        async def bad(path):
            return None, False
        F._audd_call = bad
        F.AUDD, F.AUDD_TOKEN = True, "k"
        ans, sc = run_scan(["/tmp/a_9.wav"])
        self.assertIsInstance(ans[0], F.Throttled)
        self.assertEqual(sc["throttled"], 1)

    def test_answer_parsing(self):
        hit, ok = F._audd_answer({"status": "success", "result": {
            "title": "X", "artist": "Y", "song_link": "https://lis.tn/X"}})
        self.assertTrue(ok)
        self.assertEqual((hit["title"], hit["url"], hit["timeskew"]), ("X", "https://lis.tn/X", None))
        self.assertEqual(F._audd_answer({"status": "success", "result": None}), (None, True))
        self.assertEqual(F._audd_answer({"status": "error", "error": {"error_code": 901}}),
                         (None, False))


# ZERO SHAZAM BUSY (2026-12-16): the phone is the primary Shazam, the paced server its backup.
import subprocess as _sp       # noqa: E402
import threading as _th        # noqa: E402
import phone_probes as P       # noqa: E402

WAV = os.path.join(TMP, "clip.wav")
_sp.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=13", "-ac", "1", "-ar", "44100",
         "-y", WAV], check=True)
PHONE_HIT = {"matched": True, "reason": "match", "title": "Phone Song", "artist": "Phone",
             "shazam_id": "1", "frequency_skew": 0.0, "offset_seconds": 1.0,
             "web_url": "https://www.shazam.com/track/1", "t_total": 0.3}


def fake_phone(sess, delay, answer, stop, n=2):
    """A phone with `n` pollers; each answers `delay` s after it picks a probe up (None: never)."""
    def run():
        while not stop.is_set():
            job = sess.next_job(0.2)
            if job is None:
                continue
            if job == "closed":
                return
            if delay is None:
                continue
            time.sleep(delay)
            sess.post_result(job.id, dict(answer))
    ts = [_th.Thread(target=run, daemon=True) for _ in range(n)]
    for t in ts:
        t.start()
    return ts


def phone_scan(sess, deadline_s=30):
    out = {}

    async def go():
        d = F.scan_begin()
        d["deadline"] = time.time() + deadline_s
        tok = F.PHONE.set(sess)
        try:
            out["ans"] = await F.shazam_call(WAV, 3.0, meta=(0.0, 1.0))
        except Exception as e:
            out["ans"] = e
        finally:
            F.PHONE.reset(tok)
        out["scan"] = d
    loop = asyncio.new_event_loop()
    loop.run_until_complete(go())
    loop.close()
    return out["ans"], out["scan"]


class PhoneFirst(unittest.TestCase):
    def setUp(self):
        reset()
        self.saved = (P.HEDGE_S, P.ANSWER_TIMEOUT, P.LATE_MAX_S, P.CLAIM_TIMEOUT)
        self.saved2, P.HEDGE2_S = P.HEDGE2_S, 0.0
        P.HEDGE_S, P.ANSWER_TIMEOUT, P.LATE_MAX_S, P.CLAIM_TIMEOUT = 0.4, 0.4, 3.0, 0.5
        self.stop = _th.Event()

    def tearDown(self):
        self.stop.set()
        P.HEDGE_S, P.ANSWER_TIMEOUT, P.LATE_MAX_S, P.CLAIM_TIMEOUT = self.saved
        P.HEDGE2_S = self.saved2

    def test_server_refuses_slow_phone_answers_scan_not_throttled(self):
        UP["bad"] = {0: 429, 1: 429, 2: 429, 3: 429}
        sess = P.PhoneSession("k" + "a" * 20)
        fake_phone(sess, 1.0, PHONE_HIT, self.stop)
        ans, sc = phone_scan(sess)
        self.assertIsInstance(ans, dict)
        self.assertEqual(ans.get("title"), "Phone Song")
        self.assertEqual(sc["throttled"], 0)
        self.assertEqual(F.open_timeouts(sc), 0)
        self.assertEqual(sess.n["hedged"], 1)

    def test_server_refuses_phone_silent_is_throttled_once(self):
        UP["bad"] = {0: 429, 1: 429, 2: 429, 3: 429}
        sess = P.PhoneSession("k" + "b" * 20)
        fake_phone(sess, None, PHONE_HIT, self.stop)
        t0 = time.time()
        ans, sc = phone_scan(sess)
        self.assertIsInstance(ans, F.Throttled)
        self.assertEqual(sc["throttled"], 1)
        self.assertEqual(sc["why"], "http 429")
        self.assertLess(time.time() - t0, P.LATE_MAX_S + 1.5)

    def test_slow_phone_healthy_routes_server_answers_at_hedge(self):
        sess = P.PhoneSession("k" + "c" * 20)
        fake_phone(sess, 2.0, PHONE_HIT, self.stop)
        t0 = time.time()
        ans, sc = phone_scan(sess)
        self.assertEqual((ans or {}).get("title"), "T")      # the server's answer
        self.assertLess(time.time() - t0, 1.5)
        self.assertEqual(sc["throttled"], 0)
        self.assertEqual(sess.n["hedged"], 1)
        self.assertEqual(sess.n["late"], 0)
        self.assertIsNone(sess.degraded)

    def _two(self, first, second, h2):
        """Two scans' probes on one phone, `first` then `second` seconds to answer. -> (secs of the 2nd, session)"""
        P.HEDGE2_S = h2
        sess = P.PhoneSession("k" + "e" * 20)
        fake_phone(sess, first, PHONE_HIT, self.stop)
        phone_scan(sess)
        self.stop.set(); time.sleep(0.05); self.stop = _th.Event()
        time.sleep(max(0.0, first - 0.3))              # the first late answer is out of the way
        fake_phone(sess, second, PHONE_HIT, self.stop)
        t0 = time.time()
        phone_scan(sess)
        return time.time() - t0, sess

    def test_hedge2_a_proven_slow_phone_waits_less(self):
        off, s0 = self._two(1.0, 1.0, 0.0)
        self.stop.set(); self.stop = _th.Event()
        on, s1 = self._two(1.0, 1.0, 0.1)
        self.assertGreaterEqual(off, 0.4)               # the full HEDGE_S again
        self.assertLess(on, off - 0.2)
        self.assertEqual((s0.n["hedged"], s1.n["hedged"]), (2, 2))
        self.assertTrue(s1.slow)

    def test_hedge2_a_first_probe_still_gets_the_full_wait(self):
        P.HEDGE2_S = 0.05
        sess = P.PhoneSession("k" + "f" * 20)
        fake_phone(sess, 0.2, PHONE_HIT, self.stop)     # slower than HEDGE2_S, inside HEDGE_S
        ans, _ = phone_scan(sess)
        self.assertEqual((ans or {}).get("title"), "Phone Song")
        self.assertEqual(sess.n["hedged"], 0)

    def test_hedge2_a_quick_answer_ends_it(self):
        P.HEDGE2_S = 0.3
        sess = P.PhoneSession("k" + "g" * 20); sess.slow = True
        fake_phone(sess, 0.02, PHONE_HIT, self.stop)
        ans, _ = phone_scan(sess)
        self.assertEqual((ans or {}).get("title"), "Phone Song")
        self.assertFalse(sess.slow)

    def test_hedge2_never_longer_than_hedge(self):
        P.HEDGE2_S = 9.0
        self.assertEqual(P._hedge_s(True), P.HEDGE_S)
        P.HEDGE2_S = 0.0
        self.assertEqual(P._hedge_s(True), P._hedge_s())

    def test_hedge_off_is_the_old_stall(self):
        P.HEDGE_S = 0.0
        sess = P.PhoneSession("k" + "d" * 20)
        fake_phone(sess, 2.0, PHONE_HIT, self.stop)
        ans, sc = phone_scan(sess)
        self.assertIsInstance(ans, asyncio.TimeoutError)
        self.assertEqual(sess.n["late"], 1)
        self.assertEqual(F.open_timeouts(sc), 1)


if __name__ == "__main__":
    unittest.main(verbosity=1)
