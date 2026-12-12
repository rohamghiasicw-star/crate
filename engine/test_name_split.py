#!/usr/bin/env python3
"""ADDIFY_NAME_SPLIT (server._nf_split), offline: no network, no port, no Shazam.
A throttled scan whose answers split across songs: when may it keep fp's name instead of
answering busy? Recorded scans from the droplet's tlog, plus the cases that must stay busy.
Run from this folder: /usr/bin/python3 test_name_split.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for k in ("ADDIFY_NAME_FALLBACK", "ADDIFY_NAME_SPLIT"):
    os.environ.pop(k, None)
import server as S

PASS = FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    ok = got == want
    PASS += ok
    FAIL += (not ok)
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else "  got %r want %r" % (got, want)))


def H(t, off, rate, sk=None):
    return {"t": t, "off": off, "rate": rate, "sk": sk}


def nf(title, hits, src=None, hints=()):
    return S._name_fallback({"title": title}, {"hits": hits}, src or {}, list(hints))


check("NAME_SPLIT on by default", S.NAME_SPLIT, True)

# Df7MRMkPfat, droplet tlog Sat 12 Dec 2026 05:11:30-05:12:01 UTC: 11 answers + 2 memo replays,
# then 5 x http 429. Live answered busy (name_fallback mode=evidence agree=3 hits=7).
LY, MO, PK = "Loved You in the Open Road", "My Own X Rj", "The Pale King’s Returna"
df7 = [H(LY, 0.0, 1.0, -0.03610283), H("", 0.0, 1.12), H("", 0.0, 1.2),
       H(MO, 0.0, 0.85, 0.025164843), H(LY, 6.0, 1.0, -0.03572613),
       H(PK, 0.0, 0.9, -0.036643565), H(MO, 0.0, 0.85, 0.025164843),   # memo replay
       H(MO, 0.0, 0.8, -0.034879982), H("", 0.0, 0.77), H("", 0.0, 0.7),
       H(LY, 0.0, 1.08, 0.042007923), H("", 0.0, 1.12), H("", 0.0, 1.15)]
r = nf(LY, df7)
check("Df7MRMkPfat: kept", r["mode"], "kept")
check("Df7MRMkPfat: the other carried song", r.get("split"), ["my own x rj"])
check("Df7MRMkPfat: counts as logged live", (r["agree"], r["hits"], r["answered"]), (3, 7, 13))
check("Df7MRMkPfat, fp on the second song: evidence", nf(MO, df7)["mode"], "evidence")
S.NAME_SPLIT = False
check("Df7MRMkPfat with ADDIFY_NAME_SPLIT=0: evidence (the old rule)", nf(LY, df7)["mode"], "evidence")
S.NAME_SPLIT = True

# 2 of 3 agree, fp heard only as posted, the stray at a counter-speed. Stays busy ON PURPOSE:
# the throttled LV Sandals scan (droplet, fp "LV Sandals") is this exact record, and all three full
# scans of that reel in the same tlog named "Softcore (Remix)", the counter-speed song.
lv = [H("", 6.0, 1.0), H("", 0.0, 1.0), H("LV Sandals", 6.0, 1.0, 5.221367e-05),
      H("LV Sandals", 0.0, 1.0, -9.149313e-05), H("Softcore (Sped Up)", 0.0, 1.12, 0.03435719)]
check("LV Sandals (DgzaSJUB6gz, 2 of 3 agree, full scans named the stray): evidence",
      nf("LV Sandals", lv)["mode"], "evidence")
inlb = [H("I'm Never Looking Back", 0.0, 1.0, -0.001), H("", 0.0, 1.12), H("", 0.0, 1.2),
        H("Goggins Motivation 3 (Slowed)", 0.0, 0.85, -0.028), H("I'm Never Looking Back", 6.0, 1.0, 0.0)]
check("I'm Never Looking Back (DghbxJSsogc, 2 of 3, fp only as posted): evidence",
      nf("I'm Never Looking Back", inlb)["mode"], "evidence")
lvx = lv + [H("LV Sandals", 0.0, 0.85, 0.15)]      # the same, fp also heard at 0.85 at speed 1.353 vs 1.000
check("2 of 3, fp's counter-speed answer at another speed: evidence", nf("LV Sandals", lvx)["mode"], "evidence")
lvok = lv + [H("LV Sandals", 0.0, 0.85, -0.1497)]  # fp heard at 0.85 at speed 1.0004: one song plus a stray
r = nf("LV Sandals", lvok)
check("2 of 3 plus fp heard at a counter-speed at the same speed: kept", (r["mode"], r.get("split")), ("kept", []))

# thin answers stay busy
thin = [H("Alpha Song", 0.0, 1.25)] + [H("", 0.0, r) for r in (1.0, 1.12, 1.2, 0.85)]
check("one counter-speed hit, mostly empty: evidence", nf("Alpha Song", thin)["mode"], "evidence")
check("one stray rival hit and fp never heard: evidence",
      nf("Alpha Song", [H("Bravo Tune", 0.0, 1.0)] + thin[1:])["mode"], "evidence")
check("one fp hit + one rival hit, 5 answers: evidence",
      nf("A Song", [H("A Song", 0.0, 1.0), H("Other Tune", 6.0, 1.0)] + [H("", 0.0, r) for r in (1.12, 1.2, 0.85)])["mode"],
      "evidence")
lv4 = lv[2:]   # the same 2-of-3 cut to 3 answers
check("2 of 3 with only 3 answers: evidence", nf("LV Sandals", lv4)["mode"], "evidence")
akai = [H("", 0.0, 1.0), H("AKAI (Slowed)", 0.0, 0.9, 0.033), H("AKAI (Slowed)", 0.0, 0.85, -0.024),
        H("MINIATURE (ULTRA SLOWED)", 0.0, 0.8, -0.026), H("", 0.0, 0.77)]
check("one window at two speeds + a stray (AKAI, the HM lesson): evidence", nf("AKAI (Slowed)", akai)["mode"], "evidence")
misery = [H("Misery. (sped up)", 0.0, 1.0, 0.0), H("", 0.0, 1.12), H("slander audio final boss", 0.0, 1.2, 0.005),
          H("Misery.", 0.0, 0.85, -0.022)]
check("4 answers (Dd1ukvoqw_H Misery): evidence", nf("Misery. (sped up)", misery)["mode"], "evidence")

# rivals that are one song read two ways stay evidence (mason, SERVER-VERIFY-2 B1)
mason = [H("Teach Me How to Dougie", 0.0, 1.0), H("Teach Me How to Dougie", 6.0, 1.0),
         H("Dougie Freestyle (feat. noli)", 12.0, 1.0), H("Dougie Freestyle (feat. noli)", 18.0, 1.0),
         H("white boy rippin the dougie", 24.0, 1.0)]
check("mason, fp Dougie Freestyle: evidence", nf("Dougie Freestyle (feat. noli)", mason)["mode"], "evidence")
check("mason, fp Teach Me How to Dougie: evidence", nf("Teach Me How to Dougie", mason)["mode"], "evidence")
mason3 = mason[:2] + [H("Teach Me How to Dougie", 12.0, 1.0), H("Dougie Freestyle (feat. noli)", 18.0, 1.0),
                      H("Dougie Freestyle (feat. noli)", 24.0, 1.0)]
check("shared word, fp strictly on top: still evidence", nf("Teach Me How to Dougie", mason3)["mode"], "evidence")
sya = [H("", 0.0, 1.0), H("", 6.0, 1.0), H("See You Again (feat. Kali Uchis)", 12.0, 1.0, -0.001),
       H("See You Again (feat. Kali Uchis)", 24.0, 1.0, 0.003), H("See You Again", 12.0, 1.12, 0.019),
       H("Okay Okay La La See You Again", 12.0, 1.2, 0.009)]
check("a stray sharing fp's words (See You Again): evidence", nf("See You Again (feat. Kali Uchis)", sya)["mode"], "evidence")

# the coherence floors
A, B, C, D = "Alpha Song", "Bravo Tune", "Charlie Beat", "Delta Track"
two = [H(A, 0.0, 1.0), H(A, 6.0, 1.0), H(B, 0.0, 0.85), H(B, 0.0, 0.8), H("", 0.0, 1.2)]
check("tie between two carried songs: evidence", nf(A, two)["mode"], "evidence")
three = [H(A, 0.0, 1.0, 0.0), H(A, 6.0, 1.0, 0.0), H(A, 0.0, 1.12, 0.12), H(B, 0.0, 0.85), H(B, 0.0, 0.8)]
check("fp on top, a second carried song: kept", (nf(A, three)["mode"], nf(A, three).get("split")), ("kept", ["bravo tune"]))
check("two strays: evidence", nf(A, three + [H(C, 0.0, 0.77), H(D, 0.0, 0.7)])["mode"], "evidence")
four = [H(A, o, 1.0, 0.0) for o in (0.0, 6.0, 12.0, 18.0)] + [H(A, 0.0, 1.08, 0.08)] + [H(B, 0.0, r) for r in (0.85, 0.8)] + \
       [H(C, 0.0, r) for r in (0.9, 0.77)] + [H(D, 0.0, r) for r in (1.12, 1.2)]
check("four carried songs: evidence", nf(A, four)["mode"], "evidence")
check("three carried songs: kept", nf(A, four[:-2])["mode"], "kept")
memo = [H(A, 0.0, 1.0, 0.0), H(A, 6.0, 1.0, 0.0), H(A, 0.0, 1.12, 0.12), H(B, 0.0, 0.85), H(B, 0.0, 0.85), H(C, 0.0, 0.9)]
check("a memo replay is one window, not two (so two strays): evidence", nf(A, memo)["mode"], "evidence")
bad_speed = [H(A, 0.0, 1.0, 0.0), H(A, 6.0, 1.0, 0.0), H(A, 0.0, 1.12, 0.12),
             H(B, 0.0, 0.85, 0.02), H(B, 0.0, 0.8, 0.02), H("", 0.0, 1.2)]
check("second song's answers disagree on speed (1.200 vs 1.275): evidence", nf(A, bad_speed)["mode"], "evidence")
bad_mine = [H(A, 0.0, 1.0, 0.0), H(A, 6.0, 1.0, 0.0), H(A, 0.0, 1.12, 0.0),
            H(B, 0.0, 0.85, 0.02), H(B, 0.0, 0.8, -0.04), H("", 0.0, 1.2)]
check("fp's own answers disagree on speed: evidence", nf(A, bad_mine)["mode"], "evidence")
reup = [H(A, o, 1.0, 0.0) for o in (0.0, 6.0, 12.0)] + [H(B, 0.0, 1.12, 0.03), H(B, 0.0, 1.08, -0.007), H("", 0.0, 0.85)]
check("fp only as posted, rival carried at counter-speeds (Mist / Streetlight Serenade shape): evidence",
      nf(A, reup)["mode"], "evidence")
nosk = [H(A, 0.0, 1.0), H(A, 6.0, 1.0), H(A, 0.0, 1.12), H(B, 0.0, 0.85), H(B, 0.0, 0.8)]
check("no timeskew to tie fp's rates together: evidence", nf(A, nosk)["mode"], "evidence")
one_off = [H(A, 0.0, 0.85), H(A, 0.0, 0.8), H(A, 0.0, 0.9), H(B, 0.0, 1.12), H(B, 0.0, 1.2)]
check("fp only at one offset, no as-posted probe: evidence", nf(A, one_off)["mode"], "evidence")

# unchanged: one song, no rivals, still the old rule
dd3 = [H("Flights", 0.0, 1.0), H("", 0.0, 1.12), H("", 0.0, 1.2), H("", 0.0, 0.85), H("Flights", 6.0, 1.0)]
r = nf("Flights", dd3)
check("no rival (Dd3qlQKozJp): kept, no split key", (r["mode"], "split" in r), ("kept", False))

print("\n%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
