#!/usr/bin/env python3
"""The backwards check (time-reversed null) on Konnor's issue #12 cases, read directly.

    /usr/bin/python3 engine/eval/null_cases.py [--reads 2] [--json out.json]

For each case: fetch the clip's audio, download the upload's first 20 s the way the null does,
score the clip against it forward and time-reversed with verify(), and report the fp and arr
gaps plus three verdicts: the old fp-only bar (0.10), the live rule (fp 0.10 OR arr 0.22,
CRATE_NULL_ARR), and what server._time_reversed_null itself returns on this code.

ZERO SHAZAM CALLS. Every Shazam entry point is replaced with one that raises before anything
runs, so this is safe on a Mac that already has a scanning lab on its IP (one Shazam-scanning
lab per IP, hard-rules). It only downloads (TikTok/Instagram clip, SoundCloud upload).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ENG = os.path.dirname(HERE)
sys.path.insert(0, ENG)


def _no_shazam(*a, **k):
    raise RuntimeError("null_cases.py makes no Shazam calls")


import find_song as F                      # noqa: E402
for _n in ("shazam", "shazam_call"):
    if hasattr(F, _n):
        setattr(F, _n, _no_shazam)
try:
    import shazamio                        # noqa: E402
    for _n in ("recognize", "recognize_song"):
        if hasattr(shazamio.Shazam, _n):
            setattr(shazamio.Shazam, _n, _no_shazam)
except Exception:
    pass
import crate_engine as E                   # noqa: E402
for _n in ("shazam", "shazam_call"):
    if hasattr(E, _n):
        setattr(E, _n, _no_shazam)
import verify as V                         # noqa: E402
import server as S                         # noqa: E402

CASES = [
    # name, clip, upload, what the owners said
    ("Thunder (josiah-copeland)", "https://vt.tiktok.com/ZSgas41U7/",
     "https://soundcloud.com/josiah-copeland-251812065/thunder-slowed-imagine-dragons",
     "right (issue #15 reference screen); must keep its crown"),
    ("Big League (Fozure)", "https://www.instagram.com/reel/DeE4Gy2xjUN/",
     "https://soundcloud.com/user-620930397-176343800/lil-baby-x-42-dugg-big-league",
     "right (owners named it); must keep its crown"),
    ("Hymn (Lavt0c)", "https://vt.tiktok.com/ZSgA99P91/",
     "https://on.soundcloud.com/49bQKXTDTKVQDmKgss",
     "right (Fix 3 crown); control"),
    ("Issue #1: Number Yako vs ZS4a5JyXE", "https://vt.tiktok.com/ZS4a5JyXE/",
     None, "WRONG song (Dark Knight Dummo slowed); must stay refused / never shown"),
]
YAKO_Q = "Flexx Number Yako"


def find_yako():
    rows = E._sc_api_search(YAKO_Q, limit=20)
    for r in rows:
        t = (r.get("title") or "").lower()
        if "yako" in t and "number" in t:
            return r["url"], r.get("title")
    return None, None


def read(clip_audio, url, tmp, at=None):
    dst = os.path.join(tmp, "cand.wav")
    if os.path.exists(dst):
        os.remove(dst)
    ok = (E.dl_section(url, dst, float(at), seconds=20, timeout=30) if at
          else E.dl_clip(url, dst, seconds=20, timeout=30))
    if not ok:
        return None
    rev = os.path.join(tmp, "rev.wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", dst, "-af", "areverse",
                    "-ac", "1", "-ar", "44100", rev], check=True, timeout=30)
    fv, rv = V.verify(clip_audio, dst, 20), V.verify(clip_audio, rev, 20)
    g = lambda d, k: round(float(d.get(k) or 0.0), 4)
    row = {"fwd_core": g(fv, "core"), "rev_core": g(rv, "core"), "fwd_fp": g(fv, "fp"),
           "rev_fp": g(rv, "fp"), "fwd_arr": g(fv, "arr"), "rev_arr": g(rv, "arr")}
    row["fp_gap"] = round(row["fwd_fp"] - row["rev_fp"], 4)
    row["arr_gap"] = round(row["fwd_arr"] - row["rev_arr"], 4)
    saturated = row["fwd_core"] >= 0.999 and row["rev_core"] >= 0.999
    runs = row["fwd_core"] >= 0.999
    if not runs:
        row["old_rule"] = row["live_rule"] = "check does not run (forward under 100)"
    elif row["rev_core"] < row["fwd_core"]:
        row["old_rule"] = row["live_rule"] = "passes (reversed score falls)"
    else:
        row["old_rule"] = "passes" if row["fp_gap"] >= E.NULL_FP_GAP else "REFUSED"
        row["live_rule"] = ("passes on fp" if row["fp_gap"] >= E.NULL_FP_GAP else
                            "passes on arr" if (E.NULL_ARR and row["arr_gap"] >= E.NULL_ARR_GAP)
                            else "REFUSED")
    row["saturated"] = saturated
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reads", type=int, default=2)
    ap.add_argument("--json")
    a = ap.parse_args()
    print("flags: NULL_FP_GUARDED=%s NULL_FP_GAP=%.2f NULL_ARR=%s NULL_ARR_GAP=%.2f fpcalc=%s" % (
        getattr(E, "NULL_FP_GUARDED", None), E.NULL_FP_GAP, E.NULL_ARR, E.NULL_ARR_GAP,
        "ok" if shutil.which("fpcalc") else "MISSING"))
    out = []
    for name, clip, up, truth in CASES:
        rec = {"case": name, "clip": clip, "truth": truth, "reads": []}
        tmp = tempfile.mkdtemp(prefix="nullcase-")
        try:
            if up is None:
                up, title = find_yako()
                rec["upload_title"] = title
            rec["upload"] = up
            if not up:
                rec["error"] = "upload not found on SoundCloud search"
                out.append(rec); print(json.dumps(rec)); continue
            t0 = time.time()
            src = E.get_source(clip)
            ca = src.get("audio") if src else None
            if not ca:
                rec["error"] = "clip audio not fetched"
                out.append(rec); print(json.dumps(rec)); continue
            rec["clip_fetch_s"] = round(time.time() - t0, 1)
            for i in range(a.reads):
                r = read(ca, up, tmp)
                rec["reads"].append(r)
                # what the live function itself answers on this code (None = crown stands)
                if r and r["fwd_core"] >= 0.999:
                    why = S._time_reversed_null(ca, up, r["fwd_core"])
                    r["server_null"] = "crown stands" if why is None else "REFUSED: " + why[:120]
            if name.startswith("Issue #1"):
                # the false match was a later section in August: slide 20 s windows over the upload
                wins = []
                for at in (10, 20, 30, 45, 60, 75, 90):
                    r = read(ca, up, tmp, at=at)
                    if r:
                        wins.append({"at": at, "fwd_core": r["fwd_core"], "fwd_fp": r["fwd_fp"]})
                rec["windows"] = wins
        except Exception as e:
            rec["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)    # audio is never kept (hard-rules: retention)
            _ca = locals().get("ca")
            if _ca and os.path.realpath(_ca).startswith(os.path.realpath(tempfile.gettempdir())):
                shutil.rmtree(os.path.dirname(_ca), ignore_errors=True)
        out.append(rec)
        print(json.dumps(rec, ensure_ascii=False))
    if a.json:
        json.dump(out, open(a.json, "w"), indent=1, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
