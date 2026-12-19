"""EARLY ORIGINAL (owner, 17 Dec 2026): "a lot of the scans people did were just normal songs, so the
speed might be annoying for those guys, but when we say we find exact edits that is our USP."

When phase 1 already shows strong evidence that the clip plays the plain official recording,
/base says so at once ("Original version", with the official links), and the edit hunt KEEPS
RUNNING in the background: an exact edit it finds replaces the early answer on the card. The
hunt is never skipped and the early answer is never cached: only the hunt's own answer is saved,
through the same guarded saves as today.

Why the hunt is not skipped (live tlog 11-18 Dec 2026, 310 hunts, fastorig-1217 TASK 1): every
Shazam-side signal of a plain original (named at 1.0x in 3+ windows, skew under 0.1 %, offsets
advancing 1 s per clip second, no edit word anywhere) also holds for 1.0x EQ edits. On the rule
below, 2 of 30 firing hunts crowned an exact 1.0x edit (Sub Urban "Cradles (10D AUDIO NOT 9D)
[BASS BOOSTED]", Jake Paul "It's Everyday Bro - [Bass Boosted]"): Shazam is built to ignore EQ,
so no phase-1 threshold separates them. Only the hunt's per-upload bass reading does.

Why fastorig (SPEED FIX 2) never fired live (0 of 310 measure decisions): it needs the studio
preview check aligned AND clean, and on live audio the check is late (22 of 46 clean clips) or
has no preview (10), and its reverb / 8D meter (tail <= 0.05, mod <= 0.5, calibrated on store
encodings) reads tail 0.3-4.2 and mod 1.1-3.3 on EVERY aligned plain clip live. Here the studio
check is optional and its only use is a bass veto, at the reading that split the live data:
plain clips eq_low -1.94..+0.84 dB, the 1.0x bass edits -2.89 / -6.17 / -9.01 dB.

Pure: no network, no audio, no engine import. server.py gathers the inputs (fastorig's
_orig_inputs, plus whatever studio check and creator evidence has already landed) and calls
`decide`; the replay (`judge_logged`) runs the SAME `judge` on a logged orig_score row.
"""
import os
import re

import fastorig as FO

# fastorig vetoes this rule does not use: the studio meter's EQ / reverb / 8D readings, which veto
# every aligned plain clip on live audio (see above). ref_speed / ref_vspeed stay (a measured
# tempo change is real), and the bass reading is judged below at the live-calibrated bar.
METER_VETOES = frozenset(("ref_eq", "ref_bass", "ref_reverb", "ref_8d"))

MIN_HITS = int(os.environ.get("CRATE_EARLY_ORIG_HITS", "3") or 3)          # Shazam windows at 1.0x
SPAN_MIN = float(os.environ.get("CRATE_EARLY_ORIG_SPAN", "4.0") or 4.0)     # s between first and last
SKEW_MAX = float(os.environ.get("CRATE_EARLY_ORIG_SKEW", "0.006") or 0.006)  # |freq / time skew|
# the bass veto (clip louder in the lows than the studio recording; negative = more bass)
EQ_LOW_MIN = float(os.environ.get("CRATE_EARLY_ORIG_EQ_LOW", "-2.0") or -2.0)        # dB, meter
BASS_DELTA_MIN = float(os.environ.get("CRATE_EARLY_ORIG_BASS", "-3.0") or -3.0)     # dB, verify


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _skews(bh):
    out = []
    for h in bh:
        for k in ("fs", "ts"):
            v = h.get(k)
            if _num(v):
                out.append(abs(float(v)))
    return out


def _span(bh):
    offs = sorted({float(h["off"]) for h in bh if _num(h.get("off"))})
    return (offs[-1] - offs[0]) if len(offs) >= 2 else 0.0


def bass_vetoes(ref):
    """The studio check, when it has landed and located the clip: a bass boost against the
    studio recording. Absent, late or not located = no reading (never a pass, never a veto)."""
    ref = ref or {}
    if not ref.get("aligned"):
        return []
    m = ref.get("meter") or {}
    v = []
    if _num(m.get("eq_low")) and float(m["eq_low"]) < EQ_LOW_MIN:
        v.append("bass_boost")
    elif _num(ref.get("bass_delta")) and float(ref["bass_delta"]) < BASS_DELTA_MIN:
        v.append("bass_boost")
    return v


def judge(fo_vetoes, bh, ref):
    """-> {"fire": bool, "vetoes": [...], "signals": {...}}. `fo_vetoes` = fastorig.vetoes(x)
    (every edit word, structure, speed and studio-speed veto), `bh` = the base hits at 1.0x
    (fastorig.base_hits: dicts with off / fs / ts / moff), `ref` = the studio check or None."""
    bh = list(bh or [])
    v = [w for w in (fo_vetoes or []) if w not in METER_VETOES]
    n = len(bh)
    if n < MIN_HITS:
        v.append("few_hits")
    span = _span(bh)
    if span < SPAN_MIN:
        v.append("one_window")
    sk = _skews(bh)
    if not sk:
        v.append("no_skew")             # nothing measured the speed / pitch on the match
    elif max(sk) > SKEW_MAX:
        v.append("skew_early")
    v.extend(bass_vetoes(ref))
    seen, out = set(), []
    for w in v:
        if w not in seen:
            seen.add(w)
            out.append(w)
    ref = ref or {}
    m = ref.get("meter") or {}
    sl = FO.align_slope(bh)
    return {"fire": not out, "vetoes": out,
            "signals": {"hits": n, "span": round(span, 2),
                        "skew": round(max(sk), 5) if sk else None,
                        "slope": round(sl, 4) if sl is not None else None,
                        "ref": ref.get("src") if ref.get("aligned") else (ref.get("why") or None),
                        "eq_low": m.get("eq_low"), "bass_delta": ref.get("bass_delta")}}


# ---- CRATE_EARLY_ORIG_SPEEDCHECK (fasthit-1219, default off) -------------------------------------
# With CRATE_EARLY_ORIGINAL=on, live fired 4 cards on 19 Dec and the hunt disagreed on all 4
# (early_orig_check): two "not sure: clip plays 6% / 10% ... than this upload", one weak
# ("not sure: 0.01"), one crowned another upload (Iced Coffee o Mango Shake? - Hev Abi). The rule
# above never needs the studio check: on 2 of those 4 it was still pending at /base. The guard: the
# card fires only when the studio check has LANDED, located the clip and measured it at the
# release's own speed (speed and vspeed within fastorig's REF_SPEED_TOL of 1.0, confident, the
# preview confirmed as the named recording, fp at or over REF_FP_MIN and core at or over
# REF_CORE_MIN on the located stretch), and no landed search row names this song with an edit word
# (an upload of an edit of this song is already on SoundCloud / YouTube). A missing reading is a
# veto, never a pass. The Shazam skew bar stays SKEW_MAX above.
SPEED_TOL = float(os.environ.get("CRATE_EARLY_ORIG_SPEED_TOL", "") or FO.REF_SPEED_TOL)
REF_FP_MIN = float(os.environ.get("CRATE_EARLY_ORIG_REF_FP", "") or FO.REF_FP_STRONG)
REF_CORE_MIN = float(os.environ.get("CRATE_EARLY_ORIG_REF_CORE", "") or 0.95)


def edit_uploads(rows, title):
    """-> how many search rows name the song `title` (fastorig's loose title key, inside the
    row's own key) and carry an edit word (fastorig.AUDIO_EDIT) in their title."""
    k = FO._key(title)
    if not k or len(k) < 3:
        return 0
    n = 0
    for r in rows or ():
        t = (r or {}).get("title") or ""
        if t and k in FO._key(re.sub(r"[\(\[]|[\)\]]", " ", t)) and FO.AUDIO_EDIT.search(t):
            n += 1
    return n


def speed_vetoes(ref, rows=None, title=None):
    """The speed check's own vetoes (see above). `ref` = the studio check as /base read it,
    `rows` = the landed prefetch search rows for this song, `title` = the named song."""
    ref = ref or {}
    v = []
    if not ref.get("aligned") or not ref.get("confident"):
        v.append("speed_unproven")         # pending, late, no preview, not located, unsure
    else:
        sp, vs = ref.get("speed"), ref.get("vspeed")
        if not _num(sp) or abs(float(sp) - 1.0) > SPEED_TOL or \
                (vs is not None and (not _num(vs) or abs(float(vs) - 1.0) > SPEED_TOL)):
            v.append("speed_off")
        fp, core = ref.get("fp"), ref.get("core")
        if not (_num(fp) and float(fp) >= REF_FP_MIN) or not (_num(core) and float(core) >= REF_CORE_MIN):
            v.append("ref_weak")
        if not ref.get("confirm"):
            v.append("ref_unconfirmed")
    if edit_uploads(rows, title):
        v.append("edit_upload")
    return v


def with_speedcheck(d, ref, rows=None, title=None):
    """`d` (judge / decide) with the speed check's vetoes added; signals gain `speedcheck`."""
    sv = speed_vetoes(ref, rows, title)
    out = list(d.get("vetoes") or [])
    for w in sv:
        if w not in out:
            out.append(w)
    sig = dict(d.get("signals") or {})
    ref = ref or {}
    sig["speedcheck"] = {"vetoes": sv, "speed": ref.get("speed"), "vspeed": ref.get("vspeed"),
                         "fp": ref.get("fp"), "core": ref.get("core"),
                         "confirm": ref.get("confirm"), "rows": len(rows or ()),
                         "edit_rows": edit_uploads(rows, title)}
    return dict(d, fire=not out, vetoes=out, signals=sig)


def decide(x):
    """The live decision on fastorig's inputs (server._orig_inputs, with x["ref"] and the
    creator evidence merged when they have landed)."""
    return judge(FO.vetoes(x), FO.base_hits(x), x.get("ref"))


def judge_logged(row, speedcheck=False, rows=None, title=None):
    """Replay: the same `judge` on one logged `orig_score` tlog row (its fastorig vetoes, its
    base hits [off, span, moff, fs, ts] and the studio check it read). speedcheck=True adds
    the speed check (with_speedcheck) on the same studio check and the given rows / title."""
    bh = []
    for h in row.get("bh") or []:
        try:
            off, span, moff, fs, ts = (list(h) + [None] * 5)[:5]
        except TypeError:
            continue
        bh.append({"off": off, "span": span, "moff": moff, "fs": fs, "ts": ts})
    d = judge(row.get("vetoes") or [], bh, row.get("ref") or {})
    if speedcheck:
        d = with_speedcheck(d, row.get("ref") or {}, rows, title)
    return d
