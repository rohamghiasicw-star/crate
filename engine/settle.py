"""CRATE_SETTLE_SHADOW (settle-1219, default off). How soon a hunt's answer settles, measured
in shadow: nothing here changes the answer, the timing or the order of work.

Why: the hunt is time-boxed (hunt budget T 25 s / C 35 s from find_edit start, extensions,
capped at request start + 78 s), so it runs to its budget whatever the evidence says. This
records, on live traffic, when the would-be crown first became the final crown and stayed it,
and what a few stop rules would have answered.

HOW IT STAYS SAFE
- During the hunt the engine only APPENDS to lists here (one dict copy per scored row, GIL
  atomic list.append, no lock a hunt thread can wait on). A probe point (at most one every
  CRATE_SETTLE_GAP_S, default 2 s, taken by the scoring thread that crossed the gap under a
  non-blocking try-lock) records the clock, the counts and a copy of any row whose scores
  changed since its last copy. Its CPU is metered and capped (CRATE_SETTLE_SNAP_CAP_S).
- The crown decision for each probe point runs AFTER the scan's answer is final, on a daemon
  thread at nice 19, on fresh copies of the rows as they stood at that moment, with the hunt's
  own expensive readings looked up, never recomputed: the speed locks the ranking pass took
  (path -> value), and the server's dead-link checks, time-reversed nulls, fp-floor aligns and
  aligned EQ re-reads (memos filled by wrappers that only record). A lookup that misses takes
  the real code's own fail-open value and is counted. No download, decode, network call or
  file read happens in a probe. Its CPU is metered and capped (CRATE_SETTLE_CPU_CAP_S).
- The decision is the engine's REAL ranking pass: the block of crate_engine._find_edit_body
  between `for c in cands: c["not_other"] = ...` and `ranked = deduped`, read from the very
  file this process imported (at import time), compiled into a function whose closure names
  are its parameters, and run with tlog, the clip decode and the speed lock stubbed. Then a
  mirror of server._phase2's crown chain (verified rows, dead links, the CORE_KEEP bar, the
  five crown gates, the walk with its null, _crown_by_figure, the owners' correction) calling
  the server's own gate functions. One deliberate difference: the clip's measured speed is the
  real chain's end-of-hunt reading, not re-measured per probe.
- Fidelity: the same machinery runs once more on the exact pre-ranking final pool and is
  compared with the real ranked list and the real crown (settle_summary.fid). A hunt whose
  replay does not reproduce the real crown says so, and the report leaves it out.

tlog rows: `settle_probe` (one per probe point) and `settle_summary` (one per hunt).
"""
import collections
import math
import os
import random
import re
import sys
import textwrap
import threading
import time

GAP_S = float(os.environ.get("CRATE_SETTLE_GAP_S", "2.0"))
CPU_CAP_S = float(os.environ.get("CRATE_SETTLE_CPU_CAP_S", "1.5"))     # probe decisions, per hunt
SNAP_CAP_S = float(os.environ.get("CRATE_SETTLE_SNAP_CAP_S", "0.25"))  # in-hunt probe points, per hunt
MAX_PROBES = int(os.environ.get("CRATE_SETTLE_MAX_PROBES", "48"))
EVAL_DELAY_S = float(os.environ.get("CRATE_SETTLE_EVAL_DELAY_S", "1.0"))
EVAL_NICE = int(os.environ.get("CRATE_SETTLE_NICE", "19"))
MEMO_MAX = 4096

# the fields a later re-read can change; a probe point copies a row again only when one moved
_SIG_KEYS = ("core", "fp", "arr", "spectral", "same", "vspeed", "path", "cand_tilt", "clip_tilt",
             "bass_delta", "slope_delta", "seek_at", "seek_clip_at", "aligned_at", "eq_window",
             "speed_conf", "lag", "title")


def _sig(c):
    return tuple(c.get(k) if not isinstance(c.get(k), list) else tuple(c.get(k)) for k in _SIG_KEYS)


def _scoredish(c):
    """A row the ranking pass can admit: it was downloaded (or failed) and scored. Rows that never
    reached verify carry neither key and can never enter `keep` (core floor 0.30, the speed-family
    rescue needs spectral >= 0.45), so leaving them out of a probe changes nothing it decides."""
    return "core" in c or "spectral" in c


# ---------------------------------------------------------------- the engine's ranking pass
_RANK_START = ('    for c in cands:\n'
               '        c["not_other"] = not OTHER_RENDITION.search(_ascii_fold(c["title"]))\n')
_RANK_END = '    ranked = deduped\n'
_RANK_PARAMS = ("cands", "clip_audio", "base_artist", "edit_label", "cred_toks", "_artist_hit")
_BOUND = {"E": None, "code": None, "why": None, "ns": None}


def bind(E, source):
    """crate_engine calls this at import (flag on) with its own module and the source text it
    was imported from. Extracts and compiles the ranking pass once. On any doubt the shadow
    stays off for the life of the process and says why in every summary row."""
    _BOUND["E"] = E
    try:
        if source.count(_RANK_START) != 1:
            raise ValueError("start marker found %d times" % source.count(_RANK_START))
        i = source.index(_RANK_START)
        j = source.find(_RANK_END, i)
        if j < 0:
            raise ValueError("end marker missing")
        block = source[i:j + len(_RANK_END)]
        fn = ("def _settle_rank(%s):\n" % ", ".join(_RANK_PARAMS)
              + textwrap.indent(textwrap.dedent(block), "    ")
              + "    return ranked, keep, bassy, target_tilt\n")
        code = compile(fn, "<settle: crate_engine ranking pass>", "exec")
        # every name the block reads must be a parameter, a name it binds, a module global or a
        # builtin. A name that is a LOCAL of _find_edit_body but not a parameter would silently
        # resolve to a module global (or fail) here, so it refuses the whole shadow instead.
        import symtable
        st = symtable.symtable(fn, "<settle>", "exec").get_children()[0]
        body = E._find_edit_body.__code__
        body_locals = set(body.co_varnames) | set(body.co_cellvars)
        free = set()

        def _walk(t):
            # a name a nested scope reads freely is bound by an enclosing scope inside the wrapper
            # (symtable resolved it); only the names read as GLOBALS leave the wrapper
            for s in t.get_symbols():
                if s.is_referenced() and s.is_global():
                    free.add(s.get_name())
            for ch in t.get_children():
                _walk(ch)
        _walk(st)
        import builtins
        bad = sorted(n for n in free if n not in vars(E) and not hasattr(builtins, n))
        leak = sorted(n for n in free if n in body_locals)
        if bad or leak:
            raise ValueError("unbound names %s, body locals %s" % (bad[:6], leak[:6]))
        _BOUND["code"] = code
        _BOUND["why"] = None
    except Exception as e:
        _BOUND["code"] = None
        _BOUND["why"] = "extract: %s: %s" % (type(e).__name__, str(e)[:120])


class _SerialPool(object):
    """ThreadPoolExecutor's shape for the speed-lock map, run inline (the locks are lookups)."""

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def map(self, fn, it):
        return [fn(x) for x in it]


class _VerifyStub(object):
    """The ranking pass reads the clip's tilt as _verify._tilt_db(_verify._decode(clip)). The
    real pass's value is handed in, so nothing is decoded and no decode cache is touched."""

    def __init__(self, tilt):
        self.tilt = tilt

    def _decode(self, *a, **k):
        return None

    def _tilt_db(self, _x):
        return self.tilt


class _LockStub(object):
    """speed_from_master.candidate_speed_lock(clip, path) -> the real pass's value for that path.
    A path the real pass never locked reads None, the pass's own 'lock inconclusive' value."""

    def __init__(self, memo, miss):
        self.memo, self.miss = memo, miss

    def candidate_speed_lock(self, _clip, path):
        if path in self.memo:
            return self.memo[path]
        self.miss["lock"] += 1
        return None


def _noop(*a, **k):
    return None


def rank(E, pool, ctx, miss):
    """The real ranking pass on `pool` (fresh row copies). -> ranked."""
    if _BOUND["ns"] is None:
        _BOUND["ns"] = dict(vars(E))
    ns = dict(_BOUND["ns"])
    ns.update(tlog=_noop, ThreadPoolExecutor=_SerialPool, _verify=_VerifyStub(ctx["clip_tilt"]),
              _speed_master=_LockStub(ctx["locks"], miss))
    exec(_BOUND["code"], ns)
    ranked, _keep, _bassy, _tt = ns["_settle_rank"](
        pool, "<settle-clip>", ctx["base_artist"], ctx["edit_label"], ctx["cred_toks"],
        ctx["artist_hit"])
    return ranked


# ---------------------------------------------------------------- memos (server side)
_MEMO = {"null": collections.OrderedDict(), "dead": collections.OrderedDict(),
         "align": collections.OrderedDict()}
_MEMO_LOCK = threading.Lock()


def _memo_put(kind, key, val):
    with _MEMO_LOCK:
        m = _MEMO[kind]
        m[key] = val
        m.move_to_end(key)
        while len(m) > MEMO_MAX:
            m.popitem(last=False)


def _memo_get(kind, key, default=KeyError):
    with _MEMO_LOCK:
        if key in _MEMO[kind]:
            return _MEMO[kind][key]
    return default


def _seek_key(seek):
    if not seek:
        return None
    return (seek.get("cand_at"), seek.get("clip_at"))


def _null_key(clip_audio, cand_url, fwd_core, seek):
    return (clip_audio, cand_url, None if fwd_core is None else round(float(fwd_core), 6),
            _seek_key(seek))


def wrap_null(fn):
    """server._time_reversed_null, recorded. The result depends on the clip, the upload, the
    section and the forward core the reversed copy is compared with, so that is the key."""
    def _time_reversed_null(clip_audio, cand_url, fwd_core, floor=0.999, seek=None):
        r = fn(clip_audio, cand_url, fwd_core, floor=floor, seek=seek)
        try:
            if clip_audio and cand_url and fwd_core is not None and fwd_core >= floor:
                _memo_put("null", _null_key(clip_audio, cand_url, fwd_core, seek), r)
        except Exception:
            pass
        return r
    _time_reversed_null.__wrapped__ = fn
    return _time_reversed_null


def wrap_dead(fn):
    def _url_is_dead(u):
        r = fn(u)
        try:
            _memo_put("dead", u, bool(r))
        except Exception:
            pass
        return r
    _url_is_dead.__wrapped__ = fn
    return _url_is_dead


def _align_key(clip_audio, cand):
    return (clip_audio, cand.get("url"), cand.get("path"))


def wrap_align(fn):
    def _floor_align(clip_audio, cand, tmpdir):
        r = fn(clip_audio, cand, tmpdir)
        try:
            _memo_put("align", _align_key(clip_audio, cand), r)
        except Exception:
            pass
        return r
    _floor_align.__wrapped__ = fn
    return _floor_align


# ---------------------------------------------------------------- the server's crown chain
def server_crown(S, E, ranked, g, memo, miss):
    """A mirror of server._phase2's crown chain from find_edit's `ranked` to `top`, read only, on
    the probe's copies. `S` is the server module (its own gate functions run), `g` the context
    captured right before the real gate loop, `memo` this hunt's captured readings. Returns
    (top, source_v, pitched, info). Keep in step with server._phase2: the fidelity replay at the
    end of every hunt checks it against the real crown."""
    res = dict(g["res"])
    audio = g["audio"]
    measured, gate_label, mdir = g["measured"], g["gate_label"], g["mdir"]
    reup, base_title = g["reup"], g["base_title"]
    rk = [c for c in ranked if c.get("final", c.get("score", -1)) > 0]
    verified = [c for c in rk if c.get("editmatch")]

    def _dead(u):
        if u in memo["dead_pre"]:
            return memo["dead_pre"][u]
        v = _memo_get("dead", u)
        if v is KeyError:
            miss["dead"] += 1
            return False                 # the real check fails open too
        return v

    # DROP UPLOADS THAT HAVE BEEN TAKEN DOWN: the same display window and fail-open rule
    _dn, _live, _i = 0, [], 0
    while _i < len(verified) and len(_live) < 6:
        _chunk = verified[_i:_i + (6 - len(_live))]
        for c in _chunk:
            if _dead(c.get("url")):
                _dn += 1
            else:
                _live.append(c)
        _i += len(_chunk)
    _live.extend(verified[_i:])
    if _dn:
        verified = _live
    # PAST A WEAK ROW 1 the walk's rows read their EQ on the aligned window: the real re-read
    if (verified and (verified[0].get("core") or 0) < E.CORE_KEEP and hasattr(E, "eq_reread")):
        for c in verified:
            if ((c.get("core") or 0) >= E.CORE_KEEP and c.get("eq_window") is None
                    and c.get("path")):
                m = memo["eq"].get(c.get("path"), KeyError)
                if m is KeyError:
                    miss["eq"] += 1
                elif m is not None:
                    c.update(m)
    shown = {c.get("url") for c in verified[:6]}
    top = verified[0] if verified else None
    _above = (next((c for c in verified if (c.get("core") or 0) >= E.CORE_KEEP), None)
              if top and (top.get("core") or 0) < E.CORE_KEEP else None)
    if _above is not None:
        top = _above
    if top and (top.get("core") or 0) < E.CORE_KEEP:
        res["weak_exact"] = round(top.get("core") or 0, 3)
        res["unsure"] = True
        top = None
    gate_pool = [c for c in (verified or []) if (c.get("core") or 0) >= E.CORE_KEEP] if top else []
    rejects, clean, fa_n = {}, [], [0]
    for i, cand in enumerate(gate_pool):
        why, sv = S._crown_tempo_mismatch(cand, measured, base_title, res=res)
        if not why:
            why = S._crown_contradicts(cand, gate_label, mdir, measured=measured,
                                       tilt_readable=(sv is None), named=base_title)
        if not why:
            why = S._crown_other_song(cand, base_title, reup, res)
        if not why:
            why = S._rendition_original_why(cand, res.get("rendition"))
        if not why:
            why = S._crown_fp_floor(cand, sv)
            if (why and S.FP_FLOOR_ALIGN and fa_n[0] < S._FA_MAX_ROWS
                    and (cand.get("core") or 0) >= E.CORE_EDIT):
                fa_n[0] += 1
                fa = _memo_get("align", _align_key(audio, cand))
                if fa is KeyError:
                    miss["align"] += 1
                    fa = None                # the real align fails to None
                if fa and fa.get("pass"):
                    why = None
        if why:
            rejects[i] = (why, cand)
            continue
        clean.append((i, cand, sv))
    clean_all = list(clean)

    def _null(c, floor=0.999):
        core = c.get("core")
        if not audio or not c.get("url") or core is None or core < floor:
            return None                  # the real function returns here without measuring
        v = _memo_get("null", _null_key(audio, c.get("url"), core, S._seek_of(c)))
        if v is KeyError:
            miss["null"] += 1
            return None                  # a control that cannot be measured never refuses
        return v

    def _tempo_d(c):
        _v = c.get("vspeed_locked")
        if _v is None:
            _v = c.get("vspeed")
        return abs(math.log2(float(_v))) if _v and float(_v) > 0 else 0.0

    def _tempo_known(c):
        return (c.get("vspeed_locked") is not None
                or (c.get("vspeed") is not None and float(c["vspeed"]) != 1.0))

    top, source_v = None, None
    while clean:
        _i0, _c0, _s0 = clean[0]
        if _s0 is None and _tempo_d(_c0) <= S._TEMPO_EXACT:
            pick = clean[0]
        else:
            band = [r for r in clean
                    if r is clean[0]
                    or ((r[1].get("core") or 0) >= (_c0.get("core") or 0) - 0.05
                        and _tempo_known(r[1]))]
            pick = min(band, key=lambda r: (0 if r[2] is None else 1, _tempo_d(r[1]), r[0]))
        why = _null(pick[1])
        if why:
            rejects[pick[0]] = (why, pick[1])
            clean.remove(pick)
            continue
        top, source_v = pick[1], pick[2]
        break
    try:
        okrows = [r for r in clean_all if r[0] not in rejects]

        def _p_of(c, sv):
            return bool(S._FIG_PITCH.search(S._fig_label(res, measured, reup, c, sv) or ""))
        top, source_v, _fi = S._crown_by_figure(okrows, top, source_v, shown, _p_of,
                                                lambda c: _null(c, floor=0.0))
    except Exception:
        pass
    corr = g.get("corr")
    if corr is not None:
        def _cgate(c):
            _w, _s = S._crown_tempo_mismatch(c, measured, base_title, res=res)
            if not _w:
                _w = S._crown_contradicts(c, gate_label, mdir, measured=measured,
                                          tilt_readable=(_s is None), named=base_title)
            if not _w:
                _w = S._crown_other_song(c, corr.get("song") or base_title, reup, res)
            if not _w:
                _w = S._rendition_original_why(c, res.get("rendition"))
            return _w, _s
        try:
            _crow, _csv, _cwhy, _ctr = S.CX.verify_pick(
                corr["right_url"], verified, ranked, g.get("corr_rows") or [], E.CORE_KEEP,
                _cgate, lambda c: _null(c), _dead)
        except Exception:
            _crow, _csv = None, None
        if _crow is not None:
            top, source_v = _crow, _csv
    pitched = None
    try:
        pitched = bool(S._FIG_PITCH.search(S._fig_label(res, measured, reup, top, source_v) or ""))
    except Exception:
        pass
    return top, source_v, pitched, {"verified": len(verified), "rk0": (rk[0].get("url") if rk else None)}


def _fig(S, top, pitched):
    if top is None:
        return None
    try:
        return S._version_figure(S._cand_row(top), bool(pitched))[0]
    except Exception:
        return None


# ---------------------------------------------------------------- stop rules
RULES = ("stable5_w1", "stable8_w1", "stable12_w1", "w1done", "fig90", "fig100")


def rules_from_probes(probes, final_url, rank_t):
    """-> {rule: {"t", "saved", "same", "crown"} or None (never fired)}. `probes` in time order,
    each {"t", "crown", "fig", "w1q", "w1p"}; the last may be the final pseudo-probe. A rule
    stops the hunt at the first probe that satisfies it; its answer is that probe's crown.
    'settled' = the would-be crown equals the previous probe's. 'stableX_w1' = the crown has been
    the same at every probe for at least X s (since the first probe of the current run) and wave 1
    has started and has no download pending. 'w1done' = settled with wave 1 started and done.
    'figX' = settled, a crown, and its figure at least X."""
    out = {r: None for r in RULES}
    run_start = None
    prev = KeyError
    for p in probes:
        cur = p.get("crown")
        if prev is KeyError or cur != prev:
            run_start = p["t"]
        settled = prev is not KeyError and cur == prev
        w1done = (p.get("w1q") or 0) > 0 and (p.get("w1p") or 0) == 0
        fig = p.get("fig")
        cand = {}
        for x in (5, 8, 12):
            if w1done and p["t"] - run_start >= x:
                cand["stable%d_w1" % x] = True
        if settled and w1done:
            cand["w1done"] = True
        if settled and cur is not None and isinstance(fig, (int, float)):
            if fig >= 90:
                cand["fig90"] = True
            if fig >= 100:
                cand["fig100"] = True
        for r in cand:
            if out[r] is None:
                out[r] = {"t": round(p["t"], 2),
                          "saved": (round(max(0.0, rank_t - p["t"]), 2) if rank_t is not None else None),
                          "same": cur == final_url, "crown": cur}
        prev = cur
    return out


def settle_time(probes, final_url):
    """The first probe time after which every probe's crown equals the final crown."""
    t = None
    for p in probes:
        if p.get("crown") == final_url:
            if t is None:
                t = p["t"]
        else:
            t = None
    return t


# ---------------------------------------------------------------- one hunt
class Shadow(object):
    def __init__(self, t0, url=None):
        self.t0 = float(t0)
        self.url = url
        self.sid = "%08x" % random.getrandbits(32)
        self.events = []        # (t, row, copy, ok)       scored rows, in order
        self.updates = []       # (t, row, copy)           a later re-read changed a row
        self.lanes = []         # (t, url, prefix, ok)     a lane job finished
        self.lane_q = []        # n                         lane jobs handed out
        self.qd = []            # (wave, n)                 rows handed to a download batch
        self.fd = []            # wave                      a download job ended
        self.probes = []        # dicts, see _probe
        self._plock = threading.Lock()
        self._tl = threading.local()    # the wave of the download job running on this thread
        self._last = None
        self.snap_cpu = 0.0
        self.probe_off = None
        self.final = None       # [(id, copy)] the ranking pass's input, before it ran
        self.rank_t = None
        self.ctx = None         # ranking-pass context (clip tilt, locks, closures)
        self.real_ranked = None
        self.gate = None
        self.crown = None       # the real crown (url, title)
        self.eq = {}
        self.dead_pre = {}
        self.done = False
        self.err = None
        self.hunt_budget = None

    # ---- in the hunt (hot path: list appends only, a try-lock for the probe point) ----
    def queued(self, wave, n):
        self.qd.append((wave, int(n)))

    def finished(self, wave):
        self.fd.append(wave)

    def wrap(self, fn, wave):
        def run(ic):
            self._tl.wave = wave
            try:
                return fn(ic)
            finally:
                self._tl.wave = None
                self.fd.append(wave)
        return run

    def scored(self, c, ok):
        _c0 = time.thread_time()
        try:
            now = time.time()
            self.events.append((now, c, dict(c), bool(ok)))
            # the job that scored this row is done with it, but its wrapper has not counted it yet
            self._maybe_probe(now, getattr(self._tl, "wave", None))
        except Exception as e:
            self.probe_off = self.probe_off or ("scored: %s" % type(e).__name__)
        finally:
            self.snap_cpu += time.thread_time() - _c0
            if self.snap_cpu > SNAP_CAP_S and self.probe_off is None:
                self.probe_off = "snap_cap"

    def _maybe_probe(self, now, trig=None):
        if (self.probe_off is None and (self._last is None or now - self._last >= GAP_S)
                and self._plock.acquire(False)):
            try:
                if self._last is None or now - self._last >= GAP_S:
                    self._last = now
                    self._probe(now, trig)
            finally:
                self._plock.release()

    def lane_queued(self, n):
        self.lane_q.append(int(n))

    def lane_scored(self, prefix, url, ok):
        """A lane job ended (its row can join the ranking from now). A probe point too: when the
        last thing to land is a lane row, the pool it changes is seen before the final replay."""
        _c0 = time.thread_time()
        try:
            now = time.time()
            self.lanes.append((now, url, prefix, bool(ok)))
            if ok:
                self._maybe_probe(now)
        except Exception as e:
            self.probe_off = self.probe_off or ("lane: %s" % type(e).__name__)
        finally:
            self.snap_cpu += time.thread_time() - _c0
            if self.snap_cpu > SNAP_CAP_S and self.probe_off is None:
                self.probe_off = "snap_cap"

    def _probe(self, now, trig=None):
        if len(self.probes) >= MAX_PROBES:
            self.probe_off = "max_probes"
            return
        latest = {}
        for t, c, cp, _ok in list(self.events):
            latest[id(c)] = (c, cp)
        for t, c, cp in list(self.updates):
            latest[id(c)] = (c, cp)
        for _i, (c, cp) in latest.items():
            if _sig(c) != _sig(cp):
                self.updates.append((now, c, dict(c)))
        q = collections.Counter()
        for w, n in list(self.qd):
            q[w] += n
        f = collections.Counter(list(self.fd))
        if trig is not None:
            f[trig] += 1                # the job that triggered this probe has finished its row
        lanes = list(self.lanes)
        ev = list(self.events)
        self.probes.append({
            "t": now, "n": sum(1 for e in ev if e[3]), "nf": sum(1 for e in ev if not e[3]),
            "pend": max(0, sum(q.values()) - sum(f.values())),
            "w1q": q.get("dl_wave1", 0), "w1p": max(0, q.get("dl_wave1", 0) - f.get("dl_wave1", 0)),
            "lane": max(0, sum(self.lane_q) - len(lanes)), "nl": sum(1 for x in lanes if x[3])})

    # ---- the end of the hunt (find_edit thread, then server thread) ----
    def pool_final(self, cands):
        self.rank_t = time.time()
        self.final = [(id(c), dict(c)) for c in cands if _scoredish(c)]

    def rank_final(self, cands, keep, ranked, clip_tilt, base_artist, edit_label, cred_toks,
                   artist_hit):
        locks = {}
        for c in keep:
            if c.get("editmatch") and c.get("path") and "vspeed_locked" in c:
                locks[c["path"]] = c["vspeed_locked"]
        self.ctx = {"clip_tilt": clip_tilt, "locks": locks, "base_artist": base_artist,
                    "edit_label": edit_label, "cred_toks": cred_toks, "artist_hit": artist_hit}
        self.real_ranked = [c.get("url") for c in ranked]

    def gate_ctx(self, **kw):
        self.gate = kw

    def crown_final(self, top, verified, dead_pre):
        self.crown = ((top or {}).get("url"), (top or {}).get("title")) if top else (None, None)
        for c in verified or []:
            if c.get("path"):
                self.eq[c["path"]] = ({k: c.get(k) for k in ("eq_head", "bass_delta",
                                                             "slope_delta", "eq_window")}
                                      if c.get("eq_window") is not None else None)
        for u, f in list((dead_pre or {}).items()):
            try:
                if f.done():
                    self.dead_pre[u] = bool(f.result())
            except Exception:
                self.dead_pre[u] = False

    # ---- after the answer: the decisions, on a daemon thread ----
    def finish_async(self, S, tlog, extra=None):
        if self.done:
            return
        self.done = True
        th = threading.Thread(target=self._finish, args=(S, tlog, extra or {}),
                              name="settle-eval", daemon=True)
        th.start()
        return th

    def _pool_at(self, t, hist, lane_t, url_t=None):
        """The ranking pass's input as it stood at `t`: each final row's latest copy from at or before
        `t`. A lane row counts from its job's end. A row whose scores were COPIED onto it from a
        scored row of the same upload (the fast path's carry into the main search's row) counts from
        when that row was scored. Anything else no hook saw counts from the start (`unhooked`)."""
        pool, unhooked = [], 0
        url_t = url_t or {}
        for rid, fcp in self.final:
            h = hist.get(rid)
            if h is not None:
                cp = None
                for te, x in h:
                    if te <= t:
                        cp = x
                    else:
                        break
                if cp is not None:
                    pool.append(dict(cp))
                continue
            u = fcp.get("url")
            if u in lane_t:
                if lane_t[u] <= t:
                    pool.append(dict(fcp))
                continue
            if u in url_t:
                if url_t[u] <= t:
                    pool.append(dict(fcp))
                continue
            unhooked += 1
            pool.append(dict(fcp))      # carried in or scored where no hook sits: from the start
        return pool, unhooked

    def _finish(self, S, tlog, extra):
        E = _BOUND["E"]
        try:
            if sys.platform.startswith("linux") and EVAL_NICE > 0:
                try:
                    tid = threading.get_native_id()
                    os.setpriority(os.PRIO_PROCESS, tid,
                                   min(19, os.getpriority(os.PRIO_PROCESS, tid) + EVAL_NICE))
                except Exception:
                    pass
            if EVAL_DELAY_S > 0:
                time.sleep(EVAL_DELAY_S)
            if E is not None:
                E._SETTLE_MUTE.on = True
            self._evaluate(S, E, tlog, extra)
        except Exception as e:
            try:
                tlog("settle_summary", 0.0, sid=self.sid, url=self.url,
                     error="%s: %s" % (type(e).__name__, str(e)[:160]))
            except Exception:
                pass
        finally:
            if E is not None:
                E._SETTLE_MUTE.on = False

    def _evaluate(self, S, E, tlog, extra):
        base = {"sid": self.sid, "url": self.url}
        if _BOUND["code"] is None:
            tlog("settle_summary", 0.0, skipped=_BOUND["why"] or "not bound", **base)
            return
        if self.final is None or self.ctx is None:
            tlog("settle_summary", 0.0, skipped="no ranking pass (fast exit or early return)",
                 snap_cpu_ms=round(self.snap_cpu * 1000, 2), **base)
            return
        if self.gate is None or self.crown is None:
            tlog("settle_summary", 0.0, skipped="no crown chain (phase 2 ended early)", **base)
            return
        hist = collections.defaultdict(list)
        for t, c, cp, _ok in self.events:
            hist[id(c)].append((t, cp))
        for t, c, cp in self.updates:
            hist[id(c)].append((t, cp))
        for k in hist:
            hist[k].sort(key=lambda x: x[0])
        lane_t = {}
        for t, u, _p, ok in self.lanes:
            if ok and u not in lane_t:
                lane_t[u] = t
        url_t = {}              # url -> when a hooked row of that upload was first scored
        for t, c, _cp, _ok in self.events:
            u = c.get("url")
            if u and u not in url_t:
                url_t[u] = t
        hooked_ids = set(hist)
        carried = sum(1 for rid, fcp in self.final
                      if rid not in hooked_ids and fcp.get("url") not in lane_t
                      and fcp.get("url") in url_t)
        memo = {"eq": self.eq, "dead_pre": self.dead_pre}
        real_url = self.crown[0]
        rows, cpu_total, capped, prev_sig, prev_out = [], 0.0, False, None, None
        cpu_each = []           # decisions actually run (a reused one costs only its pool build)
        points = list(self.probes) + [{"t": self.rank_t, "final": True}]
        miss_all = collections.Counter()
        fid = None
        for k, p in enumerate(points):
            last = bool(p.get("final"))
            if cpu_total > CPU_CAP_S and not last:
                capped = True
                continue
            _c0 = time.thread_time()
            miss = collections.Counter()
            if last:
                pool, unhooked = [dict(fcp) for _r, fcp in self.final], 0
            else:
                pool, unhooked = self._pool_at(p["t"], hist, lane_t, url_t)
            psig = tuple((r.get("url"), _sig(r)) for r in pool)
            reuse = psig == prev_sig and prev_out is not None
            if reuse:
                out = prev_out
            else:
                try:
                    ranked = rank(E, pool, self.ctx, miss)
                    top, sv, pitched, info = server_crown(S, E, ranked, self.gate, memo, miss)
                    out = {"crown": (top or {}).get("url"),
                           "title": ((top or {}).get("title") or "")[:80],
                           "fig": _fig(S, top, pitched), "core": (top or {}).get("core"),
                           "fp": (top or {}).get("fp"), "ranked": [c.get("url") for c in ranked],
                           "rk0": info.get("rk0"), "nver": info.get("verified")}
                except Exception as _ex:        # one probe's failure never costs the others
                    out = {"crown": KeyError, "title": "", "fig": None, "core": None, "fp": None,
                           "ranked": None, "nver": None,
                           "error": "%s: %s" % (type(_ex).__name__, str(_ex)[:120])}
            cpu = time.thread_time() - _c0
            cpu_total += cpu
            if not reuse:
                cpu_each.append(cpu)
            miss_all.update(miss)
            prev_sig, prev_out = psig, out
            if out.get("error"):
                tlog("settle_probe", 0.0, sid=self.sid, url=self.url, t=round(p["t"] - self.t0, 2),
                     final=last, error=out["error"], cpu_ms=round(cpu * 1000, 2))
                if last:
                    fid = {"crown": False, "rank": False, "error": True}
                continue
            rec = {"t": round(p["t"] - self.t0, 2), "crown": out["crown"], "fig": out["fig"],
                   "w1q": p.get("w1q"), "w1p": p.get("w1p")}
            rows.append(rec)
            if last:
                fid = {"crown": out["crown"] == real_url,
                       "rank": out["ranked"] == self.real_ranked}
            tlog("settle_probe", 0.0, sid=self.sid, url=self.url, t=rec["t"], final=last,
                 crown=out["crown"], title=out["title"], fig=out["fig"],
                 core=(round(float(out["core"]), 4) if out["core"] is not None else None),
                 fp=(round(float(out["fp"]), 4) if out["fp"] is not None else None),
                 n=p.get("n"), nf=p.get("nf"), nl=p.get("nl"), pend=p.get("pend"),
                 w1q=p.get("w1q"), w1p=p.get("w1p"), lane=p.get("lane"),
                 nver=out.get("nver"), same=out["crown"] == real_url, reuse=reuse,
                 unhooked=unhooked, miss=dict(miss) or None, cpu_ms=round(cpu * 1000, 2))
        rank_t = round(self.rank_t - self.t0, 2)
        ok_rows = rows if (fid and fid["crown"]) else []
        rules = rules_from_probes(ok_rows, real_url, rank_t) if ok_rows else None
        cpu_each.sort()
        tlog("settle_summary", 0.0, crown=real_url, title=(self.crown[1] or "")[:80],
             fid=fid, settle_t=(settle_time(ok_rows, real_url) if ok_rows else None),
             rank_t=rank_t, probes=len(points), evaluated=len(rows), capped=capped,
             probe_off=self.probe_off, snap_cpu_ms=round(self.snap_cpu * 1000, 2),
             eval_cpu_ms=round(cpu_total * 1000, 2), miss=dict(miss_all) or None,
             decided=len(cpu_each),
             cpu_med_ms=(round(cpu_each[len(cpu_each) // 2] * 1000, 2) if cpu_each else None),
             cpu_max_ms=(round(cpu_each[-1] * 1000, 2) if cpu_each else None),
             n=len(self.events), lanes=len(self.lanes), carried=carried,
             unhooked=sum(1 for rid, fcp in self.final if rid not in hooked_ids
                          and fcp.get("url") not in lane_t and fcp.get("url") not in url_t),
             rules=rules, **dict(base, **extra))


def raw_tlog(E):
    """E.tlog for the shadow's own rows, written even on the muted evaluation thread."""
    def _t(stage, secs, **kw):
        m = getattr(E._SETTLE_MUTE, "on", False)
        E._SETTLE_MUTE.on = False
        try:
            E.tlog(stage, secs, **kw)
        finally:
            E._SETTLE_MUTE.on = m
    return _t


# ---------------------------------------------------------------- arming (find_edit's thread)
_TLS = threading.local()


def arm(t0, url=None):
    _TLS.t0, _TLS.url, _TLS.armed_at = float(t0), url, time.time()


def take_arm():
    t0, url, at = getattr(_TLS, "t0", None), getattr(_TLS, "url", None), getattr(_TLS, "armed_at", None)
    _TLS.t0 = _TLS.url = _TLS.armed_at = None
    if t0 is None or at is None or time.time() - at >= 5.0:
        return None
    return Shadow(t0, url)


def set_current(st):
    _TLS.cur = st


def current():
    return getattr(_TLS, "cur", None)


def set_last(st):
    _TLS.last = st


def take_last():
    st = getattr(_TLS, "last", None)
    _TLS.last = None
    return st
