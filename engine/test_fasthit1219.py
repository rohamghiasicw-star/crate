"""fasthit-1219 offline tests: CRATE_SEARCH_FIRST_HIT (fix A) and CRATE_EARLY_ORIG_SPEEDCHECK (fix B).
No Shazam, no network, no scan: the fingerprint runs for real on a synthetic clip with the Shazam
probe stubbed (answers keyed by window offset and rate), the prefetch runs on a stubbed search, and
/base runs with phase 1 stubbed (test_earlyorig_server's harness shape).
run: /usr/bin/python3 test_fasthit1219.py"""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import Future

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="fasthit.")
import atexit                # noqa: E402
import shutil                # noqa: E402
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "CRATE_PERSIST_CACHE": "1", "CRATE_PERSIST_DIR": os.path.join(TMP, "store"),
                   "PORT": "8994", "ADDIFY_X_ALERT": "0",
                   "CRATE_TIMING": os.path.join(TMP, "tlog.jsonl")})
for k in ("CRATE_EARLY_ORIGINAL", "CRATE_EARLY_ORIG_WAIT_S", "CRATE_SEARCH_FIRST_HIT",
          "CRATE_EARLY_ORIG_SPEEDCHECK", "CRATE_EARLY_ORIG_REF_FP", "CRATE_EARLY_ORIG_REF_CORE",
          "CRATE_EARLY_ORIG_SPEED_TOL", "CRATE_SHAZAM_PACE"):
    os.environ.pop(k, None)
sys.path.insert(0, HERE)
import server as S          # noqa: E402
import crate_engine as E    # noqa: E402
import earlyorig as EO      # noqa: E402

S.CORR.poll_s = 0
CLIP = os.path.join(TMP, "clip.wav")
subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=30", "-ac", "1",
                "-ar", "44100", "-y", CLIP], check=True)


def tlog_rows(stage):
    out = []
    try:
        with open(os.environ["CRATE_TIMING"]) as f:
            for ln in f:
                r = json.loads(ln)
                if r.get("stage") == stage:
                    out.append(r)
    except OSError:
        pass
    return out


def song(title, artist="A"):
    return {"title": title, "artist": artist, "key": title[:6], "url": "https://shazam/" + title,
            "freqskew": 0.0, "timeskew": 0.0, "offset_in_master": 30.0}


class FakeShazam(object):
    """_shazam_probe stub: answer(off, rate) -> hit dict or None. Counts calls in flight."""

    def __init__(self, answer):
        self.answer = answer
        self.calls = []
        self.inflight = 0
        self.max_inflight = 0

    async def __call__(self, wav, timeout, meta=None):
        off, rate = meta
        self.inflight += 1
        self.max_inflight = max(self.max_inflight, self.inflight)
        try:
            await asyncio.sleep(0.01)
            self.calls.append((off, rate))
            h = self.answer(off, rate)
            return dict(h) if h else None
        finally:
            self.inflight -= 1


def run_fp(answer, first_hit=True, named=True, raise_in_cb=False):
    fake = FakeShazam(answer)
    got, nm = [], []

    def fh(h):
        got.append((time.time(), dict(h)))
        if raise_in_cb:
            raise RuntimeError("boom")

    orig = E._shazam_probe
    E._shazam_probe = fake
    try:
        fp = E.FingerprintJob(CLIP, named_fn=(nm.append if named else None),
                              first_hit_fn=(fh if first_hit else None)).result()
    finally:
        E._shazam_probe = orig
    return fp, got, nm, fake


# ------------------------------------------------------------------ fix A: the fingerprint hook
class FirstHitHook(unittest.TestCase):
    def test_unanimous_scan_names_early_and_never_fires_first_hit(self):
        fp, got, nm, _ = run_fp(lambda off, rate: song("Song A"))
        self.assertEqual(fp["title"], "Song A")
        self.assertEqual(len(nm), 1)
        self.assertEqual(got, [])

    def test_rival_scan_fires_first_hit_once_with_the_1x_hit(self):
        # window 0 at 1.0x says A, every corroboration rate says B: no early name
        def ans(off, rate):
            return song("Song A") if rate == 1.0 else song("Song B", "B")
        fp, got, nm, _ = run_fp(ans)
        self.assertEqual(nm, [])
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][1]["title"], "Song A")
        self.assertEqual(got[0][1]["rate"], 1.0)

    def test_no_1x_hit_fires_on_the_first_sweep_hit(self):
        def ans(off, rate):
            return song("Slowed Song", "S") if abs(rate - 1.20) < 1e-6 else None
        fp, got, nm, _ = run_fp(ans)
        self.assertEqual(len(got), 1, got)
        self.assertEqual(got[0][1]["title"], "Slowed Song")
        self.assertNotEqual(got[0][1]["rate"], 1.0)

    def test_junk_first_hit_is_skipped_for_the_next_real_one(self):
        def ans(off, rate):
            if rate == 1.0 and off == 0.0:
                return song("Some Song (Cover)", "Karaoke Covers")
            return song("Real Song", "R") if rate == 1.0 else None
        fp, got, nm, _ = run_fp(ans)
        self.assertTrue(got)
        self.assertEqual(got[0][1]["title"], "Real Song")
        self.assertEqual(len(got), 1)

    def test_same_answer_with_and_without_the_hook(self):
        def ans(off, rate):
            return song("Song A") if rate == 1.0 else song("Song B", "B")
        on = run_fp(ans, first_hit=True)
        off = run_fp(ans, first_hit=False)
        self.assertEqual(on[0]["title"], off[0]["title"])
        self.assertEqual(sorted(on[3].calls), sorted(off[3].calls))   # the same probes, no extra
        self.assertEqual(off[1], [])

    def test_a_failing_callback_never_breaks_the_fingerprint(self):
        def ans(off, rate):
            return song("Song A") if rate == 1.0 else song("Song B", "B")
        fp, got, nm, _ = run_fp(ans, raise_in_cb=True)
        self.assertEqual(len(got), 1)
        self.assertTrue(fp and fp.get("title"))

    def test_probes_in_flight_never_exceed_the_probe_concurrency(self):
        def ans(off, rate):
            return song("Song A") if rate == 1.0 else song("Song B", "B")
        _, _, _, fake = run_fp(ans)
        self.assertLessEqual(fake.max_inflight, max(1, E._probe_conc()))


# ------------------------------------------------------------------ fix A: the prefetch cache
class Prefetch(unittest.TestCase):
    def setUp(self):
        self._raw, self._ex = E._run_search_raw, E._PREFETCH_EX
        self.gate = threading.Event()
        self.ran = []

        def raw(spec):
            self.ran.append(spec)
            self.gate.wait(5)
            return [{"title": "row for " + spec[2], "url": "u:" + spec[2] + spec[1]}]
        E._run_search_raw = raw
        E._PREFETCH.clear()
        E._PREFETCH_EX = E.ThreadPoolExecutor(max_workers=1)   # one runs, the rest queue

    def tearDown(self):
        self.gate.set()
        E._PREFETCH_EX.shutdown(wait=False)
        E._run_search_raw, E._PREFETCH_EX = self._raw, self._ex
        E._PREFETCH.clear()

    def test_out_records_only_what_this_call_inserted(self):
        out1, out2 = [], []
        self.assertEqual(E.prefetch_search(["q one", "q two"], 8, out=out1), 4)
        self.assertEqual(E.prefetch_search(["q one", "q three"], 8, out=out2), 2)
        self.assertEqual(len(out1), 4)
        self.assertEqual({sp[2] for sp, _f in out2}, {"q three"})

    def test_drop_cancels_queued_ignores_running_keeps_kept(self):
        out = []
        E.prefetch_search(["a", "b", "c"], 8, out=out)
        time.sleep(0.1)                                    # spec 0 is running, 1..5 queued
        keep = {out[5][0]}
        c, i, k = E.prefetch_drop(out, keep)
        self.assertEqual((c, i, k), (4, 1, 1))
        self.assertEqual(set(E._PREFETCH), keep)
        self.gate.set()
        time.sleep(0.2)
        self.assertEqual(len(self.ran), 2)                  # the cancelled four never ran

    def test_drop_never_touches_a_spec_another_prefetch_replaced(self):
        out = []
        E.prefetch_search(["a"], 8, out=out)
        sp = out[1][0]
        other = Future()
        E._PREFETCH[sp] = (time.time(), other)              # someone else's prefetch now
        E.prefetch_drop(out, ())
        self.assertIs(E._PREFETCH[sp][1], other)

    def test_rows_read_only_landed_specs_and_never_pop(self):
        out = []
        E.prefetch_search(["a"], 8, out=out)
        self.gate.set()
        out[0][1].result(2)
        time.sleep(0.05)
        rows, n = E.prefetch_rows([sp for sp, _f in out])
        self.assertGreaterEqual(n, 1)
        self.assertTrue(any(r["title"] == "row for a" for r in rows))
        self.assertEqual(len(E._PREFETCH), 2)               # the hunt still gets them

    def test_a_dropped_spec_runs_fresh_in_the_hunt(self):
        out = []
        E.prefetch_search(["a"], 8, out=out)
        E.prefetch_drop(out, ())
        self.gate.set()
        n0 = len(self.ran)
        E._run_search(out[1][0])
        self.assertEqual(len(self.ran), n0 + 1)


# ------------------------------------------------------------------ fix A: the server recorder
class FirstHitServer(unittest.TestCase):
    SRC = {"credit_title": "", "credit_author": "", "handle": "maker"}

    def setUp(self):
        self._raw, self._ex = E._run_search_raw, E._PREFETCH_EX
        E._run_search_raw = lambda spec: (time.sleep(0.02), [{"title": spec[2]}])[1]
        E._PREFETCH.clear()
        E._PREFETCH_EX = E.ThreadPoolExecutor(max_workers=4)

    def tearDown(self):
        E._PREFETCH_EX.shutdown(wait=False)
        E._run_search_raw, E._PREFETCH_EX = self._raw, self._ex
        E._PREFETCH.clear()

    def _wait_inserted(self, rec):
        for _ in range(100):
            if rec.started is not None:
                return
            time.sleep(0.02)
        self.fail("prefetch thread never inserted")

    def test_keep_set_is_exactly_what_the_prefetch_inserts(self):
        hit = {"title": "Song A", "artist": "Artist A"}
        rec = S._FirstHit("k1", hit, time.time())
        S._prefetch_hunt(self.SRC, hit, ["a hint text"], rec=rec)
        self._wait_inserted(rec)
        self.assertEqual({sp for sp, _f in rec.started},
                         S._prefetch_keep(self.SRC, hit, ["a hint text"]))

    def test_same_song_keeps_every_spec(self):
        hit = {"title": "Song A", "artist": "Artist A"}
        rec = S._FirstHit("k2", hit, time.time())
        S._prefetch_hunt(self.SRC, hit, [], rec=rec)
        self._wait_inserted(rec)
        n = len(E._PREFETCH)
        rec.settle(S._prefetch_keep(self.SRC, hit, []), "phase1_done")
        self.assertEqual(len(E._PREFETCH), n)
        row = [r for r in tlog_rows("first_hit_settle") if r["url"] == "k2"][-1]
        self.assertTrue(row["same"])
        self.assertEqual(row["kept"], row["started"])

    def test_other_song_lets_go_of_all_but_the_shared_specs(self):
        hit = {"title": "Song A", "artist": "Artist A"}
        rec = S._FirstHit("k3", hit, time.time())
        S._prefetch_hunt(self.SRC, hit, ["shared hint"], rec=rec)
        self._wait_inserted(rec)
        final = {"title": "Song B", "artist": "Artist B"}
        keep = S._prefetch_keep(self.SRC, final, ["shared hint"])
        rec.settle(keep, "phase1_done")
        left = set(E._PREFETCH)
        self.assertTrue(left <= keep)
        self.assertTrue(any(sp[2] == "shared hint" for sp in left))     # the hint search stays
        self.assertFalse(any("Song A" in sp[2] for sp in left))
        row = [r for r in tlog_rows("first_hit_settle") if r["url"] == "k3"][-1]
        self.assertFalse(row["same"])
        self.assertEqual(row["started"], row["kept"] + row["cancelled"] + row["ignored"])

    def test_settle_before_the_thread_inserted_still_drops(self):
        hit = {"title": "Song A", "artist": "Artist A"}
        rec = S._FirstHit("k4", hit, time.time())
        rec.settle((), "phase1_done")                       # settled first
        rec.inserted([((("scsearch50:", "soundcloud", "x")), Future())])
        rows = [r for r in tlog_rows("first_hit_settle") if r["url"] == "k4"]
        self.assertTrue(rows[0].get("pending"))
        self.assertEqual(rows[-1]["started"], 1)

    def test_second_settle_is_a_no_op(self):
        rec = S._FirstHit("k5", {"title": "x"}, time.time())
        rec.inserted([])
        rec.settle((), "phase1_done")
        rec.settle((), "phase1_exit")
        self.assertEqual(len([r for r in tlog_rows("first_hit_settle") if r["url"] == "k5"]), 1)

    def test_flag_default_off(self):
        self.assertFalse(E.SEARCH_FIRST_HIT)


# ------------------------------------------------------------------ fix B: the pure guard
# The live studio checks of the six fired cards (tlog orig_score / early_orig, 18-19 Dec 2026).
LIVE = {
    # reel: (ref at the hunt's orig_score, ref as /base read it, the hunt's own candidate titles)
    "DhF-C9LuLYM": ({"src": "itunes", "confirm": True, "speed": 0.9993, "confident": True,
                     "aligned": True, "fp": 0.9288, "core": 1.0, "vspeed": 1.0},
                    "landed", "The Wild Theme (From \"O.M: Operation Mole\")",
                    ["The wild Theme - Slowed+Reverb || Dhanush |sai Abhyankar || OM",
                     "The Wild Theme - Slowed + Reverb | Dhanush | Sai Abhyankkar"]),
    "Dg27bE-uD5L": ({"src": "deezer", "title": "Fancy", "confirm": False, "speed": 1.0016,
                     "confident": True, "aligned": True, "fp": 0.7298, "core": 1.0, "vspeed": 1.0},
                    "pending", "Fancy",
                    ["Iggy Azalea - Fancy (Bass Boosted + Distorted)(Slowed & Reverb)"]),
    "DhGx0k9CPPM": ({"src": "itunes", "confirm": True, "speed": 1.0046, "confident": True,
                     "aligned": True, "fp": 0.7029, "core": 0.8991, "vspeed": 1.0},
                    "pending", "Lemoyne State of Mind",
                    ["Nas - N.Y. State Of Mind (slowed + Reverb)"]),
    "ZSGbaN2qP": ({"src": "deezer", "confirm": True, "speed": 1.0002, "confident": True,
                   "aligned": True, "fp": 0.7268, "core": 1.0, "vspeed": 1.0},
                  "landed", "ICED COFFEE O MANGO SHAKE",
                  ["Iced Coffee o Mango Shake? - Hev Abi", "Hev Abi - Iced Coffee o Mango Shake"]),
}


class SpeedGuard(unittest.TestCase):
    OK = {"aligned": True, "confident": True, "confirm": True, "speed": 1.0, "vspeed": 1.0,
          "fp": 0.9, "core": 1.0}

    def test_a_clean_release_match_passes(self):
        self.assertEqual(EO.speed_vetoes(dict(self.OK)), [])

    def test_every_missing_or_off_reading_is_a_veto(self):
        cases = [({"why": "pending"}, "speed_unproven"), ({"why": "no_preview"}, "speed_unproven"),
                 (dict(self.OK, aligned=False), "speed_unproven"),
                 (dict(self.OK, confident=False), "speed_unproven"),
                 (dict(self.OK, speed=1.015), "speed_off"), (dict(self.OK, vspeed=0.985), "speed_off"),
                 (dict(self.OK, speed=None), "speed_off"), (dict(self.OK, fp=0.65), "ref_weak"),
                 (dict(self.OK, core=0.90), "ref_weak"), (dict(self.OK, core=None), "ref_weak"),
                 (dict(self.OK, confirm=False), "ref_unconfirmed")]
        for ref, want in cases:
            self.assertIn(want, EO.speed_vetoes(ref), ref)

    def test_edit_rows_must_name_the_song(self):
        rows = [{"title": "Nas - N.Y. State Of Mind (slowed + Reverb)"}]
        self.assertEqual(EO.edit_uploads(rows, "Lemoyne State of Mind"), 0)
        self.assertEqual(EO.edit_uploads([{"title": "Fancy - Iggy Azalea (Official Audio)"}], "Fancy"), 0)
        self.assertEqual(EO.edit_uploads([{"title": "iggy azalea - fancy (slowed//reverb)"}], "Fancy"), 1)

    def test_live_failures_dg27_and_dhgx_are_blocked_at_base_time(self):
        for reel in ("Dg27bE-uD5L", "DhGx0k9CPPM"):
            ref, at_base, title, _rows = LIVE[reel]
            self.assertEqual(at_base, "pending")
            self.assertIn("speed_unproven", EO.speed_vetoes({"why": "pending"}), reel)
            # and still blocked if the wait had seen the studio check land
            self.assertTrue(EO.speed_vetoes(ref), reel)

    def test_dhf_is_proven_at_the_release_speed_and_only_its_edit_uploads_block_it(self):
        ref, _b, title, rows = LIVE["DhF-C9LuLYM"]
        self.assertEqual(EO.speed_vetoes(ref), [])            # the clip IS at the release's speed
        self.assertEqual(EO.speed_vetoes(ref, [{"title": t} for t in rows], title), ["edit_upload"])

    def test_iced_coffee_passes_the_speed_proof_at_the_default_fp_bar(self):
        ref, _b, title, rows = LIVE["ZSGbaN2qP"]
        self.assertEqual(EO.speed_vetoes(ref, [{"title": t} for t in rows], title), [])
        self.assertAlmostEqual(EO.REF_FP_MIN, 0.70)

    def test_judge_logged_speedcheck_adds_vetoes_and_keeps_base_ones(self):
        row = {"vetoes": [], "ref": {"why": "pending"},
               "bh": [[0.0, 12, 10.0, 0.0001, 0.0001], [6.0, 12, 16.0, 0.0, 0.0001],
                      [12.0, 12, 22.0, 0.0001, 0.0]]}
        self.assertTrue(EO.judge_logged(row)["fire"])
        d = EO.judge_logged(row, speedcheck=True)
        self.assertFalse(d["fire"])
        self.assertEqual(d["vetoes"], ["speed_unproven"])
        self.assertEqual(d["signals"]["speedcheck"]["vetoes"], ["speed_unproven"])


# ------------------------------------------------------------------ fix B: /base wiring
KEY = "https://vt.tiktok.com/ZSGh7p29m/"
VK = "tt:7700000000000000001"


def hit(off, moff, title="Pocketful of Sunshine"):
    return {"title": title, "sid": "1", "off": off, "rate": 1.0, "span": 12, "fs": 0.0001,
            "ts": 0.0002, "moff": moff, "kept": False, "junk": False}


def done(v):
    f = Future()
    f.set_result(v)
    return f


def later(v, after):
    f = Future()
    threading.Timer(after, lambda: f.set_result(v)).start()
    return f


GOOD_REF = {"src": "itunes", "confirm": True, "speed": 0.9999, "vspeed": 1.0, "confident": True,
            "aligned": True, "fp": 0.92, "core": 1.0, "slope_delta": 0.1, "bass_delta": 0.5,
            "meter": {"eq_low": 0.6, "tail": 1.1, "mod": 1.9}}


def res1():
    return {"result": "found", "url": KEY, "vkey": VK, "base_song": "Pocketful of Sunshine",
            "base_artist": "Natasha Bedingfield", "speed": "as posted", "edits_pending": True,
            "exact": None, "candidates": [], "clip_secs": 24.0,
            "preview_url": "https://audio-ssl.itunes.apple.com/x/pocketful.m4a",
            "links": [{"kind": "apple", "exact": True, "url": "https://music.apple.com/x"}]}


def ctx1(**kw):
    tmp = tempfile.mkdtemp(dir=TMP)
    a = os.path.join(tmp, "a.wav")
    with open(a, "wb") as f:
        f.write(b"x")
    r = res1()
    c = {"key": KEY, "url": KEY, "t0": time.time() - 9.0, "worth": True,
         "src": {"platform": "tiktok", "desc": "", "audio": a, "tmp": tmp},
         "fp": {"key": "1", "rate": 1.0, "later_window": {"same": True}},
         "res": r, "shazam_reliable": True, "base_title": "Pocketful of Sunshine",
         "base_artist": "Natasha Bedingfield", "hint_texts": [],
         "probe_hits": [hit(0.0, 111.1), hit(6.0, 117.1), hit(12.0, 123.1), hit(18.0, 129.1)],
         "base_view": {k: v for k, v in r.items()}}
    c.update(kw)
    return c


class BaseWiring(unittest.TestCase):
    def setUp(self):
        for c in (S.CACHE, S._FAIL_AT, S.SOUND_CACHE, S.VID_CACHE, S.SESSIONS):
            c.clear()
        E._PREFETCH.clear()
        self._s = (S.EARLY_ORIGINAL, S.EARLY_ORIG_WAIT_S, S._p1, S.EARLY_ORIG_SPEEDCHECK)
        S.EARLY_ORIG_WAIT_S = 0.5

    def tearDown(self):
        S.EARLY_ORIGINAL, S.EARLY_ORIG_WAIT_S, S._p1, S.EARLY_ORIG_SPEEDCHECK = self._s
        S.SESSIONS.clear()
        E._PREFETCH.clear()

    def base(self, ctx, speedcheck):
        S.EARLY_ORIGINAL = "on"
        S.EARLY_ORIG_SPEEDCHECK = speedcheck
        S._p1 = lambda url, key, forced=False: (ctx["res"], ctx)
        t = time.time()
        out = S.identify_base(KEY)
        return out, time.time() - t, tlog_rows("early_orig")[-1]

    def test_flag_default_off(self):
        self.assertFalse(self._s[3])

    def test_proven_release_speed_fires(self):
        out, _, row = self.base(ctx1(oref_fut=done(dict(GOOD_REF))), True)
        self.assertTrue(out.get("early_original"), row)
        self.assertEqual(row["signals"]["speedcheck"]["vetoes"], [])

    def test_off_flag_fires_on_a_weak_studio_match_as_before(self):
        weak = dict(GOOD_REF, fp=0.72, core=None)
        out, _, row = self.base(ctx1(oref_fut=done(weak)), False)
        self.assertTrue(out.get("early_original"))
        self.assertNotIn("speedcheck", row["signals"])

    def test_weak_studio_match_is_vetoed(self):
        out, _, row = self.base(ctx1(oref_fut=done(dict(GOOD_REF, core=0.90))), True)
        self.assertNotIn("early_original", out)
        self.assertIn("ref_weak", row["vetoes"])

    def test_studio_check_still_running_after_the_wait_is_a_veto(self):
        out, secs, row = self.base(ctx1(oref_fut=later(dict(GOOD_REF), 2.0)), True)
        self.assertNotIn("early_original", out)
        self.assertIn("speed_unproven", row["vetoes"])
        self.assertLess(secs, 0.9)                          # the wait stays EARLY_ORIG_WAIT_S

    def test_waits_for_a_landing_studio_check_and_fires(self):
        out, secs, row = self.base(ctx1(oref_fut=later(dict(GOOD_REF), 0.2)), True)
        self.assertTrue(out.get("early_original"), row)
        self.assertGreater(secs, 0.15)

    def test_no_studio_check_at_all_is_a_veto(self):
        out, _, row = self.base(ctx1(), True)
        self.assertNotIn("early_original", out)
        self.assertIn("speed_unproven", row["vetoes"])

    def test_a_landed_edit_upload_of_this_song_is_a_veto(self):
        c = ctx1(oref_fut=done(dict(GOOD_REF)))
        keep = S._prefetch_keep(c["src"], {"title": c["base_title"], "artist": c["base_artist"]},
                                c["hint_texts"])
        sp = sorted(keep)[0]
        E._PREFETCH[sp] = (time.time(), done([{"title": "Pocketful Of Sunshine (Slowed + Reverb)"}]))
        out, _, row = self.base(c, True)
        self.assertNotIn("early_original", out)
        self.assertIn("edit_upload", row["vetoes"])
        self.assertEqual(row["signals"]["speedcheck"]["landed"], 1)
        self.assertIn(sp, E._PREFETCH)                      # read, never consumed

    def test_a_still_running_search_is_not_read(self):
        c = ctx1(oref_fut=done(dict(GOOD_REF)))
        keep = S._prefetch_keep(c["src"], {"title": c["base_title"], "artist": c["base_artist"]},
                                c["hint_texts"])
        E._PREFETCH[sorted(keep)[0]] = (time.time(), Future())
        t = time.time()
        out, _, row = self.base(c, True)
        self.assertTrue(out.get("early_original"))
        self.assertLess(time.time() - t, 0.4)
        self.assertEqual(row["signals"]["speedcheck"]["landed"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=1)
