"""Offline tests for settle-1219: CRATE_SETTLE_SHADOW (settle.py), the shadow that records when a hunt's
answer settles. No scan, no network, no Shazam.

  1. Flag off is byte-identical: the real _download_and_score and _RecallLane, stubbed downloads and
     verify, run on base 50b16da's crate_engine.py and on this one, give the same rows and the same tlog
     rows (time fields dropped); off, settle.py is never imported and no server function is wrapped; every
     line this branch adds to crate_engine.py / server.py names the shadow (diff tripwire).
  2. Flag on changes nothing: the same runs with the flag on give the same rows and tlog rows as off; the
     evaluation never mutates a hunt row; the server wrappers return what they wrap.
  3. Rows are well-formed: settle_probe / settle_summary keys and types from a full evaluation through the
     real server module.
  4. The CPU caps work: CRATE_SETTLE_CPU_CAP_S stops the decisions (final replay still runs), the in-hunt
     snapshot cap stops new probe points, MAX_PROBES holds.
  5. Rules and settle time on hand-made probe sequences; the ranking-pass extraction refuses a block that
     reads a local of _find_edit_body; the hot path never waits on the probe lock.
run: /usr/bin/python3 test_settle1219.py"""
import collections
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BASE_SHA = "50b16da"
PY = sys.executable
TMP = tempfile.mkdtemp(prefix="settle1219.")

# ------------------------------------------------------------------ the stubbed hunt pieces, run in a child
CHILD = r'''
import json, os, sys, tempfile, time, threading
src_dir, here, tlog, flag = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
sys.path.insert(0, here); sys.path.insert(0, src_dir)
os.environ["CRATE_TIMING"] = tlog
if flag == "1":
    os.environ["CRATE_SETTLE_SHADOW"] = "1"
else:
    os.environ.pop("CRATE_SETTLE_SHADOW", None)
import crate_engine as E
assert os.path.dirname(os.path.abspath(E.__file__)) == os.path.abspath(src_dir), E.__file__
V = {}
for i in range(8):
    V[i] = dict(spectral=0.8 - 0.05 * i, fp=round(0.9 - 0.04 * i, 4), arr=0.5, core=round(1.0 - 0.09 * i, 4),
                score=0.7, same=i < 4, speed=1.0 + 0.01 * i, bass_delta=0.1 * i, lag=0.0, speed_conf=0.8,
                slope_delta=0.02, clip_slope=1.0, cand_slope=1.0, clip_tilt=10.0, cand_tilt=10.0 + i)
def dl_clip(url, dst, seconds=20, **kw):
    i = int(url.rsplit("t", 1)[1])
    if i == 5:
        return None                     # one failed download
    open(dst, "wb").write(b"x")
    return dst
def verify(clip, got, *a, **k):
    i = int(os.path.basename(got).split(".")[0].lstrip("crc")) % 100
    return dict(V[i])
E.dl_clip = dl_clip
E._verify.verify = verify
E._spec_of = lambda p: None
E._load = lambda *a, **k: None
E._log_spec = lambda *a, **k: None
E.eq_aligned = lambda *a, **k: None
tmp = tempfile.mkdtemp()
cands = [{"title": "Song %d (slowed)" % i, "url": "https://soundcloud.com/u/t%d" % i, "source": "soundcloud",
          "uploader": "u"} for i in range(6)]
st = None
if flag == "1":
    st = E._SETTLE.Shadow(time.time())
    E._SETTLE.set_current(st)
n = E._download_and_score(cands, "/tmp/clip.wav", tmp, 0, 10, wave="dl_wave1")
lane_rows = [{"title": "Lane %d" % i, "url": "https://soundcloud.com/u/t%d" % (6 + i), "source": "soundcloud",
              "recall_why": "target"} for i in range(2)]
lane = E._RecallLane("/tmp/clip.wav", None, tmp, None, prefix="rc")
lane.start(lane_rows)
for _c, f in list(lane.jobs):
    f.result(timeout=30)
fin = sorted([[c["url"], {k: v for k, v in r.items() if k != "path"}] for c, r in lane.finished()],
             key=lambda x: x[0])
E._SETTLE.set_current(None) if flag == "1" else None
def strip(c):
    return {k: (os.path.basename(v) if k == "path" and v else v) for k, v in c.items()}
out = {"n": n, "rows": [strip(c) for c in cands], "lane": fin}
if st is not None:
    out["shadow"] = {"events": len(st.events), "q": st.qd, "f": sorted(st.fd), "lanes": len(st.lanes),
                     "lane_q": st.lane_q, "probes": len(st.probes)}
print("OUT " + json.dumps(out, sort_keys=True, default=str))
'''


def run_child(src_dir, flag):
    tl = os.path.join(TMP, "tlog_%s_%s.jsonl" % (os.path.basename(src_dir), flag))
    if os.path.exists(tl):
        os.remove(tl)
    script = os.path.join(TMP, "child.py")
    with open(script, "w") as f:
        f.write(CHILD)
    p = subprocess.run([PY, script, src_dir, HERE, tl, flag], capture_output=True, text=True, timeout=180)
    line = [l for l in p.stdout.splitlines() if l.startswith("OUT ")]
    assert line, "child failed:\n" + p.stdout[-2000:] + p.stderr[-3000:]
    rows = []
    if os.path.exists(tl):
        with open(tl) as f:
            for l in f:
                r = json.loads(l)
                r.pop("t", None)
                r.pop("secs", None)
                r.pop("verify", None)       # a wall-clock field of cand_dl
                rows.append(json.dumps(r, sort_keys=True))
    return json.loads(line[0][4:]), sorted(rows)


def base_dir():
    d = os.path.join(TMP, "base")
    if not os.path.isdir(d):
        os.makedirs(d)
        src = subprocess.run(["git", "-C", REPO, "show", "%s:engine/crate_engine.py" % BASE_SHA],
                             capture_output=True, text=True, check=True).stdout
        with open(os.path.join(d, "crate_engine.py"), "w") as f:
            f.write(src)
    return d


class FlagOffIdentical(unittest.TestCase):
    def test_base_vs_new_off_same_rows_and_tlog(self):
        b_out, b_tl = run_child(base_dir(), "0")
        n_out, n_tl = run_child(HERE, "0")
        self.assertEqual(b_out, n_out)
        self.assertEqual(b_tl, n_tl)
        self.assertTrue(any('"stage": "cand_dl"' in r for r in n_tl))
        self.assertNotIn("shadow", n_out)

    def test_off_imports_nothing_and_wraps_nothing(self):
        code = ("import os,sys,tempfile;sys.path.insert(0,%r);T=tempfile.mkdtemp();"
                "os.environ.pop('CRATE_SETTLE_SHADOW',None);"
                "os.environ.update(ADDIFY_CORRECTIONS=T+'/c.json',ADDIFY_FIXQUEUE=T+'/f.jsonl',"
                "CRATE_PERSIST_DIR=T+'/s',PORT='8995',ADDIFY_X_ALERT='0');"
                "import server as S;E=S.E;"
                "print(E.SETTLE_SHADOW,'settle' in sys.modules,hasattr(E,'_SETTLE'),"
                "hasattr(S._time_reversed_null,'__wrapped__'),hasattr(S._url_is_dead,'__wrapped__'),"
                "hasattr(S._floor_align,'__wrapped__'),E.settle_take(),E.settle_arm(1.0))" % HERE)
        p = subprocess.run([PY, "-c", code], capture_output=True, text=True, timeout=120)
        self.assertEqual(p.stdout.strip().splitlines()[-1], "False False False False False False None None",
                         p.stderr[-2000:])

    def test_every_added_line_names_the_shadow(self):
        """Tripwire: what the branch adds to the two live files is the shadow's guarded plumbing."""
        allowed = ("SETTLE", "_stl", "_stw", "_wrk", "_row", "settle", "_sf", "_sx")
        for f in ("engine/crate_engine.py", "engine/server.py"):
            d = subprocess.run(["git", "-C", REPO, "diff", "-U0", BASE_SHA, "--", f],
                               capture_output=True, text=True, check=True).stdout
            for line in d.splitlines():
                if not line.startswith("+") or line.startswith("+++"):
                    continue
                body = line[1:].strip()
                if not body or body.startswith("#") or body.startswith('"""') or body in ("try:", "pass",
                                                                                          "except Exception:"):
                    continue
                if any(a in body for a in allowed):
                    continue
                # docstring / argument continuation lines of the two server-facing functions
                if body.startswith(("`t0`", "{\"hunt_budget\"", "\"shadow_hunt\"", "reup=", "corr_rows=",
                                    "edit_label=", "return _row")):
                    continue
                self.fail("%s adds a line that does not name the shadow: %r" % (f, body))


class FlagOnChangesNothing(unittest.TestCase):
    def test_on_vs_off_same_rows_and_tlog(self):
        off_out, off_tl = run_child(HERE, "0")
        on_out, on_tl = run_child(HERE, "1")
        sh = on_out.pop("shadow")
        self.assertEqual(off_out, on_out)
        self.assertEqual(off_tl, on_tl)       # the shadow logs nothing during the hunt
        self.assertEqual(sh["events"], 6)     # 5 scored + 1 failed download
        self.assertEqual(sh["q"], [["dl_wave1", 6]])
        self.assertEqual(sh["f"], ["dl_wave1"] * 6)
        self.assertEqual(sh["lanes"], 2)
        self.assertEqual(sh["lane_q"], [2])
        self.assertGreaterEqual(sh["probes"], 1)


# ------------------------------------------------------------------ in-process pieces (flag on)
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "CRATE_PERSIST_DIR": os.path.join(TMP, "store"), "PORT": "8996",
                   "ADDIFY_X_ALERT": "0", "CRATE_SETTLE_SHADOW": "1", "CRATE_SETTLE_EVAL_DELAY_S": "0"})
os.environ.pop("CRATE_TIMING", None)
sys.path.insert(0, HERE)
import server as S          # noqa: E402
E = S.E
import settle as ST         # noqa: E402


def row(i, title, core, fp, vspeed=1.0, tilt=10.0, plays=100, path=True):
    return {"title": title, "url": "https://soundcloud.com/u%d/t%d" % (i, i), "uploader": "u%d" % i,
            "source": "soundcloud", "plays": plays, "title_hits": 2, "song_cov": 1.0,
            "core": core, "fp": fp, "arr": 0.5, "spectral": 0.8, "same": core >= 0.62,
            "vspeed": vspeed, "cand_tilt": tilt, "clip_tilt": 10.0, "bass_delta": 0.0,
            "slope_delta": 0.05, "path": ("/tmp/c%d.wav" % i) if path else None, "lag": 0.0,
            "speed_conf": 0.9, "_done": True}


def rank_ctx():
    return {"clip_tilt": 10.0, "locks": {"/tmp/c1.wav": 1.0, "/tmp/c2.wav": 1.0, "/tmp/c3.wav": 1.25,
                                         "/tmp/c5.wav": 0.99},
            "base_artist": "Artist", "edit_label": "slowed", "cred_toks": [], "artist_hit": lambda c: False}


def gate_ctx():
    return dict(res={"speed": "slowed ~0.80x", "base_artist": "Artist", "base_song": "Song"},
                measured=None, gate_label="slowed ~0.80x", mdir="slowed", reup=None, base_title="Song",
                audio="/tmp/clip.wav", corr=None, corr_rows=[])


def build_hunt(n_rows=5, probe_every=True):
    """A shadow with scored rows, a final pool, and the real decision as the 'real' crown (the
    fidelity replay's own definition), so evaluation runs end to end through the server module."""
    t0 = time.time() - 30
    st = ST.Shadow(t0, "https://www.tiktok.com/@x/video/1")
    rows = [row(1, "Song (slowed)", 0.70, 0.60), row(2, "Song slowed reverb", 1.0, 0.85),
            row(3, "Song (sped up)", 1.0, 0.80, vspeed=1.25), row(4, "Other thing", 0.3, 0.5),
            row(5, "Song slowed + reverb (tiktok version)", 1.0, 0.95, vspeed=0.99)][:n_rows]
    st.queued("dl_wave1", len(rows))
    for r in rows:
        if probe_every:
            st._last = None
        st.scored(r, True)
        st.finished("dl_wave1")
        time.sleep(0.002)
    cands = rows + [{"title": "never downloaded", "url": "https://soundcloud.com/z/z"}]
    st.pool_final(cands)
    ctx = rank_ctx()
    miss = collections.Counter()
    ranked = ST.rank(E, [dict(c) for c in cands if ST._scoredish(c)], ctx, miss)
    st.ctx, st.real_ranked = ctx, [c["url"] for c in ranked]
    g = gate_ctx()
    st.gate_ctx(**g)
    top, _sv, _p, _i = ST.server_crown(S, E, [dict(c) for c in ranked], g, {"eq": {}, "dead_pre": {}}, miss)
    st.crown_final(top, ranked, {})
    return st, rows, top


class Evaluation(unittest.TestCase):
    def test_rows_well_formed(self):
        st, rows, top = build_hunt()
        out = []
        st._evaluate(S, E, lambda stage, secs, **kw: out.append(dict(kw, stage=stage, secs=secs)), {"x": 1})
        probes = [o for o in out if o["stage"] == "settle_probe"]
        summ = [o for o in out if o["stage"] == "settle_summary"]
        self.assertEqual(len(summ), 1)
        self.assertEqual(len(probes), len(st.probes) + 1)
        for p in probes:
            for k in ("sid", "url", "t", "final", "crown", "title", "fig", "n", "pend", "w1q", "w1p",
                      "same", "reuse", "unhooked", "cpu_ms"):
                self.assertIn(k, p)
            self.assertIsInstance(p["t"], float)
            self.assertIsInstance(p["cpu_ms"], float)
            self.assertTrue(p["crown"] is None or p["crown"].startswith("https://"))
            json.dumps(p)
        self.assertTrue(probes[-1]["final"])
        self.assertEqual([p["t"] for p in probes], sorted(p["t"] for p in probes))
        s = summ[0]
        for k in ("crown", "fid", "settle_t", "rank_t", "probes", "evaluated", "capped", "snap_cpu_ms",
                  "eval_cpu_ms", "rules", "n", "x"):
            self.assertIn(k, s)
        self.assertEqual(s["fid"], {"crown": True, "rank": True})
        self.assertIsNotNone(top)
        self.assertEqual(s["crown"], top["url"])
        self.assertEqual(probes[-1]["crown"], top["url"])
        self.assertIsNotNone(s["settle_t"])
        self.assertEqual(set(s["rules"]), set(ST.RULES))
        self.assertEqual(s["n"], 5)
        json.dumps(s)

    def test_evaluation_never_mutates_hunt_rows(self):
        st, rows, _top = build_hunt()
        before = json.dumps(rows, sort_keys=True, default=str)
        final_before = json.dumps([c for _i, c in st.final], sort_keys=True, default=str)
        st._evaluate(S, E, lambda *a, **k: None, {})
        self.assertEqual(json.dumps(rows, sort_keys=True, default=str), before)
        self.assertEqual(json.dumps([c for _i, c in st.final], sort_keys=True, default=str), final_before)

    def test_evaluation_writes_no_tlog_of_its_own_replays(self):
        """The muted thread: a probe's replay of _crown_contradicts etc. never reaches the tlog file."""
        tl = os.path.join(TMP, "mute.jsonl")
        old = E._TLOG_PATH
        E._TLOG_PATH = tl
        try:
            st, _rows, _top = build_hunt()
            th = st.finish_async(S, ST.raw_tlog(E), {})
            th.join(30)
        finally:
            E._TLOG_PATH = old
        with open(tl) as f:
            stages = [json.loads(l)["stage"] for l in f]
        self.assertTrue(stages)
        self.assertEqual(set(stages), {"settle_probe", "settle_summary"})
        self.assertFalse(getattr(E._SETTLE_MUTE, "on", False))

    def test_cpu_cap_stops_decisions_but_not_the_final_replay(self):
        st, _rows, _top = build_hunt()
        out = []
        old = ST.CPU_CAP_S
        ST.CPU_CAP_S = 0.0
        try:
            st._evaluate(S, E, lambda stage, secs, **kw: out.append(dict(kw, stage=stage)), {})
        finally:
            ST.CPU_CAP_S = old
        probes = [o for o in out if o["stage"] == "settle_probe"]
        summ = [o for o in out if o["stage"] == "settle_summary"][0]
        self.assertTrue(summ["capped"])
        self.assertEqual(len(probes), 2)              # the first decision, then only the final replay
        self.assertTrue(probes[-1]["final"])
        self.assertEqual(summ["evaluated"], 2)

    def test_snapshot_cap_and_max_probes(self):
        st = ST.Shadow(time.time())
        old = ST.SNAP_CAP_S
        ST.SNAP_CAP_S = 0.0
        try:
            st.scored(row(1, "a", 1.0, 0.9), True)
            st._last = None
            st.scored(row(2, "b", 1.0, 0.9), True)
        finally:
            ST.SNAP_CAP_S = old
        self.assertEqual(st.probe_off, "snap_cap")
        self.assertEqual(len(st.probes), 1)
        self.assertEqual(len(st.events), 2)           # rows are still recorded for the pool
        st2 = ST.Shadow(time.time())
        oldm = ST.MAX_PROBES
        ST.MAX_PROBES = 2
        try:
            for i in range(5):
                st2._last = None
                st2.scored(row(i, "r%d" % i, 1.0, 0.9), True)
        finally:
            ST.MAX_PROBES = oldm
        self.assertEqual(len(st2.probes), 2)
        self.assertEqual(st2.probe_off, "max_probes")

    def test_the_triggering_job_is_not_pending(self):
        """A probe point taken inside the last job of a wave sees the wave done (the job has finished
        its row; only its wrapper's count is still to come)."""
        st = ST.Shadow(time.time())
        st.queued("dl_wave1", 2)
        rows = [row(1, "a", 1.0, 0.9), row(2, "b", 1.0, 0.9)]

        def work(ic):
            st._last = None
            st.scored(ic[1], True)
        run = st.wrap(work, "dl_wave1")
        run((0, rows[0]))
        run((1, rows[1]))
        self.assertEqual([(p["w1q"], p["w1p"], p["pend"]) for p in st.probes], [(2, 1, 1), (2, 0, 0)])
        self.assertEqual(st.fd, ["dl_wave1", "dl_wave1"])

    def test_a_lane_row_is_a_probe_point(self):
        st = ST.Shadow(time.time())
        st.lane_queued(2)
        st.lane_scored("rc", "https://x/1", False)      # a failed lane job: no probe
        self.assertEqual(st.probes, [])
        st.lane_scored("rc", "https://x/2", True)
        self.assertEqual(len(st.probes), 1)
        self.assertEqual((st.probes[0]["lane"], st.probes[0]["nl"]), (0, 1))

    def test_gap_rate_limits_probe_points(self):
        st = ST.Shadow(time.time())
        for i in range(10):
            st.scored(row(i, "r%d" % i, 1.0, 0.9), True)
        self.assertEqual(len(st.probes), 1)           # ten rows inside 2 s: one probe point
        self.assertEqual(len(st.events), 10)

    def test_pool_at_uses_the_copy_of_that_moment(self):
        st = ST.Shadow(time.time() - 10)
        r = row(1, "Song", 0.6, 0.5)
        st.scored(r, True)
        t1 = time.time()
        time.sleep(0.01)
        r.update(core=1.0, fp=0.9)                     # a later section re-read
        st._last = None
        st.scored(row(2, "x", 0.2, 0.4), True)         # the probe point copies the changed row
        st.pool_final([r])
        hist = collections.defaultdict(list)
        for t, c, cp, _ok in st.events:
            hist[id(c)].append((t, cp))
        for t, c, cp in st.updates:
            hist[id(c)].append((t, cp))
        early, _u = st._pool_at(t1, hist, {})
        late, _u = st._pool_at(time.time(), hist, {})
        self.assertEqual(early[0]["core"], 0.6)
        self.assertEqual(late[0]["core"], 1.0)

    def test_fast_carry_row_counts_from_its_source_row(self):
        """The fast path's scores copied onto the main search's own row (another dict, same url)."""
        st = ST.Shadow(time.time() - 10)
        t_before = time.time()
        time.sleep(0.01)
        fc = row(7, "Song (fast)", 1.0, 0.9)
        st.scored(fc, True)
        main = dict(fc, fast_carry=True)              # the carry target: never hooked itself
        st.pool_final([main])
        url_t = {fc["url"]: st.events[0][0]}
        before, u1 = st._pool_at(t_before, {}, {}, url_t)
        after, u2 = st._pool_at(time.time(), {}, {}, url_t)
        self.assertEqual((before, u1), ([], 0))
        self.assertEqual(len(after), 1)
        self.assertEqual(u2, 0)
        alone, u3 = st._pool_at(t_before, {}, {}, {})
        self.assertEqual((len(alone), u3), (1, 1))     # with no hooked source it counts from the start

    def test_hot_path_never_waits_on_the_probe_lock(self):
        st = ST.Shadow(time.time())
        st._plock.acquire()
        try:
            done = []
            th = threading.Thread(target=lambda: (st.scored(row(1, "a", 1.0, 0.9), True), done.append(1)))
            th.start()
            th.join(2.0)
            self.assertEqual(done, [1])
            self.assertEqual(len(st.events), 1)
            self.assertEqual(len(st.probes), 0)
        finally:
            st._plock.release()


class Wrappers(unittest.TestCase):
    def test_server_functions_are_wrapped_and_return_what_they_wrap(self):
        for f in (S._time_reversed_null, S._url_is_dead, S._floor_align):
            self.assertTrue(hasattr(f, "__wrapped__"))
        calls = []
        w = ST.wrap_null(lambda clip, url, core, floor=0.999, seek=None:
                         calls.append(1) or (None if core < floor else "texture"))
        self.assertEqual(w("/c.wav", "https://x/1", 1.0, seek={"cand_at": 12.0}), "texture")
        self.assertEqual(ST._memo_get("null", ST._null_key("/c.wav", "https://x/1", 1.0, {"cand_at": 12.0})),
                         "texture")
        self.assertIsNone(w("/c.wav", "https://x/2", 0.5))     # under the floor: computed, not stored
        self.assertIs(ST._memo_get("null", ST._null_key("/c.wav", "https://x/2", 0.5, None)), KeyError)
        d = ST.wrap_dead(lambda u: u.endswith("gone"))
        self.assertTrue(d("https://x/gone"))
        self.assertIs(ST._memo_get("dead", "https://x/gone"), True)
        a = ST.wrap_align(lambda clip, cand, tmp: {"pass": True})
        self.assertEqual(a("/c.wav", {"url": "u", "path": "p"}, "/tmp"), {"pass": True})


class Rules(unittest.TestCase):
    def P(self, t, crown, fig=100, w1q=10, w1p=0):
        return {"t": t, "crown": crown, "fig": fig, "w1q": w1q, "w1p": w1p}

    def test_settle_time(self):
        ps = [self.P(10, None), self.P(12, "a"), self.P(14, "b"), self.P(16, "a"), self.P(20, "a")]
        self.assertEqual(ST.settle_time(ps, "a"), 16)
        self.assertIsNone(ST.settle_time(ps + [self.P(22, "b")], "a"))
        self.assertEqual(ST.settle_time([self.P(5, None)], None), 5)

    def test_stable_rules_need_wave1_done_and_the_run_length(self):
        ps = [self.P(10, "a", w1p=3), self.P(12, "a", w1p=1), self.P(14, "a", w1p=0),
              self.P(16, "a"), self.P(19, "b"), self.P(23, "b"), self.P(25, "b"), self.P(31, "b")]
        r = ST.rules_from_probes(ps, "b", 33.0)
        self.assertEqual(r["stable5_w1"], {"t": 16, "saved": 17.0, "same": False, "crown": "a"})
        self.assertEqual(r["stable8_w1"]["t"], 31)      # 'a' only ran 6 s; 'b' from 19 to 31
        self.assertTrue(r["stable8_w1"]["same"])
        self.assertEqual(r["stable12_w1"]["t"], 31)
        self.assertEqual(r["w1done"]["t"], 14)          # settled (12 -> 14 same) with wave 1 done
        self.assertFalse(r["w1done"]["same"])

    def test_figure_rules(self):
        ps = [self.P(10, "a", fig=88, w1p=5), self.P(12, "a", fig=92, w1p=5), self.P(14, "b", fig=100, w1p=5),
              self.P(16, "b", fig=100, w1p=5)]
        r = ST.rules_from_probes(ps, "b", 20.0)
        self.assertEqual(r["fig90"]["t"], 12)
        self.assertFalse(r["fig90"]["same"])
        self.assertEqual(r["fig100"]["t"], 16)
        self.assertTrue(r["fig100"]["same"])
        self.assertIsNone(r["stable5_w1"])              # wave 1 never finished in these probes

    def test_no_crown_never_fires_figure_rules(self):
        ps = [self.P(10, None, fig=None), self.P(12, None, fig=None)]
        r = ST.rules_from_probes(ps, None, 14.0)
        self.assertIsNone(r["fig90"])
        self.assertEqual(r["w1done"]["t"], 12)
        self.assertTrue(r["w1done"]["same"])


class Extraction(unittest.TestCase):
    def test_bound_from_this_source(self):
        self.assertIsNone(ST._BOUND["why"])
        self.assertIsNotNone(ST._BOUND["code"])

    def test_refuses_a_block_that_reads_a_body_local(self):
        with open(os.path.join(HERE, "crate_engine.py")) as f:
            src = f.read()
        bad = src.replace(ST._RANK_START, ST._RANK_START + "        _x = artist_toks\n", 1)
        saved = dict(ST._BOUND)
        try:
            ST.bind(E, bad)
            self.assertIsNone(ST._BOUND["code"])
            self.assertIn("artist_toks", ST._BOUND["why"])
            ST.bind(E, src.replace(ST._RANK_END, "    ranked_x = deduped\n"))
            self.assertIn("extract", ST._BOUND["why"])
        finally:
            ST._BOUND.clear()
            ST._BOUND.update(saved)

    def test_rank_is_deterministic_and_reads_the_lock_memo(self):
        rows = [row(1, "Song (slowed)", 0.70, 0.60), row(2, "Song slowed reverb", 1.0, 0.85),
                row(3, "Song (sped up)", 1.0, 0.80, vspeed=1.25), row(4, "Other thing", 0.3, 0.5)]
        miss = collections.Counter()
        a = [c["url"] for c in ST.rank(E, [dict(c) for c in rows], rank_ctx(), miss)]
        b = [c["url"] for c in ST.rank(E, [dict(c) for c in rows], rank_ctx(), miss)]
        self.assertEqual(a, b)
        self.assertEqual(a[0], rows[1]["url"])          # core 1.000 at the clip's speed first
        self.assertNotIn(rows[3]["url"], a)             # under the keep floor
        self.assertEqual(miss["lock"], 0)
        ctx = rank_ctx()
        ctx["locks"] = {}
        ST.rank(E, [dict(c) for c in rows], ctx, miss)
        self.assertEqual(miss["lock"], 3)               # three editmatch rows with a path, none locked


if __name__ == "__main__":
    try:
        unittest.main(verbosity=1)
    finally:
        shutil.rmtree(TMP, True)
