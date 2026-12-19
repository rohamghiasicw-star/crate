"""Offline tests for heardrank-1219: CRATE_HEARD_RANK (a heard-line row with a raw fp lead goes first across
the title tiers) and CRATE_HEARD_STT (the heard line's whisper run starts with the audio, at its own
priority, greedy, with a longer wait). Rows carry the numbers of the tiger reel ig:DhEgmSoIcBx on the test
box (rc-1219 gate, tg1 / tq1, 19 Dec 2026) and of live's two right-voted crowns with a 0.08 fp row below
them (tlog 12-16 IMPULSIVE, 12-19 ZSGVYvjJV). Imports crate_engine as a module: no server, no scan, no network.
run: /usr/bin/python3 test_heardrank1219.py"""
import ast
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.pop("CRATE_TIMING", None)
sys.path.insert(0, HERE)
import crate_engine as E    # noqa: E402


def row(title, fp, core, artist_own=1, speed=0, band=None, creator=1, rend=0, comp=0, why=None,
        plays=0, editmatch=True, fq=-1.0):
    if band is None:
        band = 0 if core >= E.CORE_SAME else (1 if core >= E.CORE_MERIT else 2)
    k = (0 if editmatch else 1, creator, 0, rend, artist_own, 0, band, speed, 0, comp, 1, fq, -plays)
    c = {"title": title, "fp": fp, "core": core, "editmatch": editmatch, "_k": k, "plays": plays}
    if why:
        c["recall_why"] = why
        c["heard_lane"] = True
    return c


def tiger_tg1():
    """tg1 (cap on, heard row in the pool): rank_key order, STVSH first on _artist_own."""
    return [
        row("BIA - WE ON GO (STVSH REMIX)", 0.6798, 0.9898, artist_own=0, plays=1200),
        row("BIA - We on Go (Slowed + Reverb) - Best Part looped", 0.6238, 1.0, artist_own=0, speed=5,
            plays=818491),
        row("bia - we on go (slowed + reverb)", 0.6061, 0.9192, artist_own=0, speed=8, plays=9000),
        row("you cannot reason with a tiger when your head is in it's mouth", 0.8426, 1.0,
            why="heard:line_song", plays=900),
        row("YOU CAN'T NOT REASON WITH A TIGER WHEN YOU'RE HEAD IS AT IT'", 0.6309, 0.6625,
            why="heard:line_song", plays=50),
        row("we go into a darkest hour", 0.5896, 0.3547, why="heard:speaker"),
    ]


def pick(rows, **kw):
    return E.heard_rank_pick(rows, lambda c: c["_k"], **kw)


class HeardRank(unittest.TestCase):
    def test_tiger_tg1_heard_row_goes_first(self):
        p, info = pick(tiger_tg1())
        self.assertIsNotNone(p)
        self.assertTrue(p["title"].startswith("you cannot reason with a tiger"))
        self.assertEqual(info["why"], "moved")
        self.assertAlmostEqual(info["lead"], 0.1628, places=4)
        self.assertEqual(info["tier"], 4)              # _artist_own split them
        self.assertEqual(info["heard_why"], "heard:line_song")

    def test_tiger_tq1_top_at_other_speed(self):
        # tq1 (cap off): ruzeyfx's 1.11x upload ranked first on _artist_own, the tempo gate refused it
        rows = tiger_tg1()[1:]
        p, info = pick(rows)
        self.assertTrue(p["title"].startswith("you cannot reason with a tiger"))
        self.assertAlmostEqual(info["lead"], 0.2188, places=4)

    def test_lead_under_threshold_stays(self):
        rows = tiger_tg1()
        rows[3]["fp"] = 0.7590                           # 0.0792 over the crown
        p, info = pick(rows)
        self.assertIsNone(p)
        self.assertEqual(info["why"], "lead")
        rows[3]["fp"] = 0.7598                           # 0.0800: a lead
        self.assertIsNotNone(pick(rows)[0])

    def test_worse_speed_never_moves(self):
        rows = tiger_tg1()
        rows[3]["_k"] = rows[3]["_k"][:7] + (1,) + rows[3]["_k"][8:]
        p, info = pick(rows)
        self.assertIsNone(p)
        self.assertEqual(info["why"], "speed")

    def test_pair_and_speaker_rows_never_move(self):
        for why in ("heard:pair", "heard:speaker"):
            rows = tiger_tg1()
            rows[3]["recall_why"] = why
            rows[4]["recall_why"] = why
            p, info = pick(rows)
            self.assertIsNone(p, why)
            self.assertEqual(info, {})

    def test_every_heard_line_tier_counts(self):
        for why in ("heard:line_song", "heard:line", "heard:gram_song", "heard:quote"):
            rows = tiger_tg1()
            rows[3]["recall_why"] = why
            self.assertIsNotNone(pick(rows)[0], why)

    def test_heard_lane_mark_required(self):
        rows = tiger_tg1()
        rows[3].pop("heard_lane")
        rows[4].pop("heard_lane")
        self.assertEqual(pick(rows), (None, {}))

    def test_correction_on_top_stays(self):
        rows = tiger_tg1()
        rows[0]["correction"] = True
        p, info = pick(rows)
        self.assertIsNone(p)
        self.assertEqual(info["why"], "correction on top")

    def test_creator_own_upload_on_top_stays(self):
        rows = tiger_tg1()
        rows[0]["_k"] = (0, 0) + rows[0]["_k"][2:]
        p, info = pick(rows)
        self.assertIsNone(p)
        self.assertEqual(info["why"], "creator's own upload on top")

    def test_better_non_heard_row_blocks(self):
        rows = tiger_tg1()
        rows[1]["fp"] = 0.90                             # a saturated row beats the heard row by 0.057
        p, info = pick(rows)
        self.assertIsNone(p)
        self.assertEqual(info["why"], "not the best fp")
        rows[1]["fp"] = 0.85                             # a copy within FP_COPY_EPS: still moves
        self.assertIsNotNone(pick(rows)[0])

    def test_unsaturated_or_not_editmatch_heard_row_stays(self):
        rows = tiger_tg1()
        rows[3]["core"] = 0.94
        p, info = pick(rows)
        self.assertIsNone(p)
        self.assertEqual(info["why"], "no saturated heard row")
        rows = tiger_tg1()
        rows[3]["editmatch"] = False
        self.assertIsNone(pick(rows)[0])

    def test_unmeasured_top_stays(self):
        rows = tiger_tg1()
        rows[0]["fp"] = None
        p, info = pick(rows)
        self.assertIsNone(p)
        self.assertEqual(info["why"], "top fp unmeasured")

    def test_compilation_or_rendition_stays(self):
        for i in (9, 3):
            rows = tiger_tg1()
            k = list(rows[3]["_k"])
            k[i] = 1
            rows[3]["_k"] = tuple(k)
            p, info = pick(rows)
            self.assertIsNone(p)
            self.assertEqual(info["why"], "compilation or rendition")

    def test_heard_row_already_on_top(self):
        rows = tiger_tg1()
        rows.insert(0, rows.pop(3))
        p, info = pick(rows)
        self.assertIsNone(p)
        self.assertEqual(info["why"], "heard row on top")

    def test_no_heard_rows_no_log(self):
        rows = [c for c in tiger_tg1() if not c.get("heard_lane")]
        self.assertEqual(pick(rows), (None, {}))
        self.assertEqual(pick([]), (None, {}))

    def test_live_right_voted_crowns_hold(self):
        """Live tlog: the two right-voted crowns with a 0.08 fp row below them. If those rows had been
        heard rows, the speed guard keeps the crown (the voter said it was right)."""
        def sb(v):
            import math
            d = abs(math.log2(v))
            return 0 if d <= 0.03 else 1 + int((d - 0.03) / 0.03)
        cases = [
            ("IMPULSIVE' By Thekidszn (Edit Audio)", 0.812, 1.0, 1.0, "IMPULSIVE - Thekidszn (slowed)", 0.923, 0.9533),
            ("IMPULSIVE' By Thekidszn (Edit Audio)", 0.812, 1.0, 1.0, "Does she know? Joe Goldberg Edit", 0.933, 0.8832),
            ("All i Need (Calms Casino + Absolutely Pe", 0.658, 1.0, 1.0, "clams casino - all i need (sped up bass",
             0.915, 0.8027),
        ]
        for ct, cfp, ccore, cv, ht, hfp, hv in cases:
            rows = [row(ct, cfp, ccore, artist_own=0, speed=sb(cv)),
                    row(ht, hfp, 1.0, artist_own=0, speed=sb(hv), why="heard:line_song")]
            p, info = pick(rows)
            self.assertIsNone(p, ht)
            self.assertEqual(info["why"], "speed", ht)

    def test_rank_key_indices(self):
        """HEARD_RK must name the right elements of rank_key's returned tuple."""
        with open(os.path.join(HERE, "crate_engine.py")) as f:
            tree = ast.parse(f.read())
        fe = next(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and n.name == "_find_edit_body")
        rk = next(n for n in ast.walk(fe) if isinstance(n, ast.FunctionDef) and n.name == "rank_key")
        ret = [n for n in ast.walk(rk) if isinstance(n, ast.Return) and isinstance(n.value, ast.Tuple)][-1]
        src = {i: ast.unparse(e) for i, e in enumerate(ret.value.elts)}
        self.assertIn("_creator_source", src[E.HEARD_RK["creator"]])
        self.assertIn("_rendition_loses", src[E.HEARD_RK["rendition"]])
        self.assertEqual(src[E.HEARD_RK["speed"]], "speed_exact")
        self.assertIn("_is_compilation", src[E.HEARD_RK["comp"]])

    def test_call_site_after_fp_bass_before_dedup(self):
        with open(os.path.join(HERE, "crate_engine.py")) as f:
            s = f.read()
        i_bass = s.index("_fbp, _fbi = fp_bass_pick(ranked, rank_key")
        i_hr = s.index("_hrp, _hri = heard_rank_pick(ranked, rank_key)")
        i_dd = s.index("# DEDUP THE SHELF.")
        self.assertLess(i_bass, i_hr)
        self.assertLess(i_hr, i_dd)
        self.assertIn("if HEARD_RANK and len(ranked) > 1:", s[i_bass:i_hr])

    @unittest.skipIf(os.environ.get("CRATE_HEARD_RANK") or os.environ.get("CRATE_HEARD_STT"),
                     "flags set in the environment")
    def test_flags_default_off(self):
        self.assertFalse(E.HEARD_RANK)
        self.assertFalse(E.HEARD_STT)
        self.assertAlmostEqual(E.HEARD_RANK_LEAD, 0.08)


class _FakeWhisper(object):
    """Stands in for ffmpeg and whisper-cli inside whisper_segs: records every argv, writes stt.json."""

    def __init__(self, delay=0.0):
        self.calls = []
        self.delay = delay
        self.lock = threading.Lock()

    def run(self, argv, **kw):
        with self.lock:
            self.calls.append(list(argv))
        if "-of" in argv:
            time.sleep(self.delay)
            out = argv[argv.index("-of") + 1] + ".json"
            with open(out, "w") as f:
                json.dump({"transcription": [{"text": "you cannot reason with a tiger",
                                              "tokens": [{"text": " you", "p": 0.9}]}]}, f)
        else:
            open(argv[-1], "wb").close()
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    def whisper_calls(self):
        return [c for c in self.calls if "-of" in c]


class HeardStt(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.bin = os.path.join(self.tmp, "whisper-cli")
        self.model = os.path.join(self.tmp, "ggml-base.en.bin")
        self.audio = os.path.join(self.tmp, "clip.wav")
        for p in (self.bin, self.model):
            open(p, "wb").close()
        with open(self.audio, "wb") as f:
            f.write(os.urandom(64))
        self.saved = {k: getattr(E, k) for k in ("_TGT_WHISPER_BIN", "_tgt_whisper_model", "HEARD_LINE",
                                                 "HEARD_STT", "HEARD_STT_NICE", "HEARD_STT_GREEDY", "sys",
                                                 "subprocess")}
        E._TGT_WHISPER_BIN = self.bin
        E._tgt_whisper_model = lambda: self.model
        E.sys = types.SimpleNamespace(platform="linux")
        self.fake = _FakeWhisper()
        E.subprocess = types.SimpleNamespace(run=self.fake.run, PIPE=-1)
        E._STT_MEMO.clear()

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(E, k, v)
        E._STT_MEMO.clear()

    def test_flag_off_command_unchanged(self):
        E.HEARD_LINE, E.HEARD_STT = True, False
        E.whisper_segs(self.audio, 30, timeout=12)
        cmd = self.fake.whisper_calls()[0]
        self.assertEqual(cmd[:4], ["nice", "-n", "10", self.bin])
        self.assertNotIn("-bs", cmd)

    def test_flag_on_greedy_and_nice(self):
        E.HEARD_LINE, E.HEARD_STT, E.HEARD_STT_GREEDY = True, True, True
        E.whisper_segs(self.audio, 30, timeout=12, nice=0)
        cmd = self.fake.whisper_calls()[0]
        self.assertEqual(cmd[0], self.bin)               # nice 0: no prefix
        i = cmd.index("-bs")
        self.assertEqual(cmd[i:i + 4], ["-bs", "1", "-bo", "1"])
        E._STT_MEMO.clear()
        E.whisper_segs(self.audio, 30, timeout=12, nice=5)
        self.assertEqual(self.fake.whisper_calls()[1][:3], ["nice", "-n", "5"])

    def test_greedy_needs_heard_line(self):
        E.HEARD_LINE, E.HEARD_STT, E.HEARD_STT_GREEDY = False, True, True
        E.whisper_segs(self.audio, 30, timeout=12)
        self.assertNotIn("-bs", self.fake.whisper_calls()[0])

    def test_early_start_feeds_every_later_caller(self):
        E.HEARD_LINE, E.HEARD_STT = True, True
        self.fake.delay = 0.4
        self.assertTrue(E.heard_stt_start(self.audio))
        time.sleep(0.1)
        self.assertEqual(E.whisper_memo_state(self.audio, 30), "running")
        segs = E.whisper_segs(self.audio, 30, timeout=5)       # the heard lane / target lane / lyric lane
        self.assertTrue(segs and "tiger" in segs[0]["text"])
        self.assertEqual(len(self.fake.whisper_calls()), 1)    # one run per clip
        self.assertEqual(E.whisper_memo_state(self.audio, 30), "done")

    def test_early_start_needs_both_flags(self):
        for line, stt in ((False, True), (True, False)):
            E.HEARD_LINE, E.HEARD_STT = line, stt
            self.assertFalse(E.heard_stt_start(self.audio))
        E.HEARD_LINE, E.HEARD_STT = True, True
        self.assertFalse(E.heard_stt_start(os.path.join(self.tmp, "missing.wav")))
        self.assertFalse(E.heard_stt_start(None))

    def test_heard_lane_long_wait_cut_to_budget(self):
        E.HEARD_LINE, E.HEARD_STT = True, True
        seen = []
        saved = (E.whisper_segs, E._heard_lyrics)
        try:
            E.whisper_segs = lambda a, s=30, timeout=None, nice=None: (seen.append((timeout, nice)) or [])
            E._heard_lyrics = lambda *a, **k: None

            class HB(object):
                def __init__(self, r):
                    self.r = r

                def remaining(self):
                    return self.r
            for hb, want in ((None, E.HEARD_WHISPER_LONG), (HB(None), E.HEARD_WHISPER_LONG), (HB(7.5), 7.5),
                             (HB(0.0), 1.0)):
                del seen[:]
                hs = E._HeardSearch(self.audio, "WE ON GO", "BIA", hb=hb)
                hs.done.wait(5)
                hs.spk_done.wait(5)
                self.assertEqual(seen, [(want, E.HEARD_STT_NICE)])
                self.assertEqual(hs.info().get("stt_src"), "own")
            E.HEARD_STT = False
            del seen[:]
            hs = E._HeardSearch(self.audio, "WE ON GO", "BIA", hb=HB(7.5))
            hs.spk_done.wait(5)
            self.assertEqual(seen, [(E.HEARD_WHISPER_S, None)])
            self.assertNotIn("stt_src", hs.info())
        finally:
            E.whisper_segs, E._heard_lyrics = saved

    def test_server_starts_it_after_get_source(self):
        """CRATE_HEARD_STT_AT=audio: right after get_source in _phase1."""
        with open(os.path.join(HERE, "server.py")) as f:
            s = f.read()
        i_ph = s.index("def _phase1(")
        i_gs = s.index('E.tlog("get_source", time.time() - _p0)', i_ph)
        i_st = s.index("E.heard_stt_start(src.get(\"audio\"))", i_ph)
        self.assertLess(i_gs, i_st)
        self.assertIn('getattr(E, "HEARD_STT", False) and getattr(E, "HEARD_LINE", False)', s[i_gs:i_st])
        self.assertIn('getattr(E, "HEARD_STT_AT", "") == "audio"', s[i_gs:i_st])
        self.assertLess(i_st - i_gs, 700)

    def test_server_starts_it_before_the_lyric_threads(self):
        """CRATE_HEARD_STT_AT=hunt: before the lyric lane and the lyric-early thread can own the run."""
        with open(os.path.join(HERE, "server.py")) as f:
            s = f.read()
        i_st = s.index('E.heard_stt_start(src["audio"])')
        i_ly = s.index("_lyric_fut = _lyric_ex.submit(_lyric_vocals", i_st)
        i_le = s.index("_lyric_stt = _lyric_stt_ex.submit(_lyric_stt_early", i_st)
        i_fe = s.index("edit = loop.run_until_complete(E.find_edit(", i_st)
        self.assertLess(i_st, i_ly)
        self.assertLess(i_ly, i_le)
        self.assertLess(i_le, i_fe)
        self.assertIn('getattr(E, "HEARD_STT_AT", "") == "hunt"', s[i_st - 400:i_st])

    def test_start_point_default(self):
        self.assertIn(E.HEARD_STT_AT, ("audio", "hunt"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
