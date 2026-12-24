#!/usr/bin/env python3
"""CRATE_POSTED_HOLD (_posted_hold), offline: no network, no port, no Shazam.
Recorded hits from the droplet's tlog (reel DfXu3B2skGM, Tue 15 Dec 2026 20:22 UTC) plus the
cases that must keep today's vote. Run from this folder: /usr/bin/python3 test_posted_hold.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("CRATE_POSTED_HOLD", None)
os.environ.pop("CRATE_POSTED_HOLD_N", None)
os.environ.pop("CRATE_POSTED_HOLD3", None)      # its own test: test_posted_hold3.py
import crate_engine as E

PASS = FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    ok = got == want
    PASS += ok
    FAIL += (not ok)
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else "  got %r want %r" % (got, want)))


def H(title, artist, key, off, rate, moff, ts):
    return {"title": title, "artist": artist, "key": key, "offset": off, "rate": rate,
            "offset_in_master": moff, "timeskew": ts}


ODELL = ("When I Close My Eyes", "Tom Odell", "odell1")
MELO = ("Melô de Maverick (Reggae Remix)", "Pancadão Imperatriz", "melo1")
# the as-posted read: 6 windows, timeskew as logged, track offset - window offset = 124.65
posted = [H(*ODELL, off=o, rate=1.0, moff=124.65 + o + d, ts=ts) for o, d, ts in
          ((0.0, -0.05, 0.0003), (6.0, 0.05, -0.0003), (18.0, 0.05, 0.0), (24.0, 0.05, 0.0001),
           (36.0, 0.05, 0.0002), (42.0, 0.05, 0.0004))]
rival = [H(*MELO, off=0.0, rate=1.12, moff=140.62, ts=0.0103),
         H(*MELO, off=0.0, rate=1.15, moff=140.62, ts=0.0375)]

check("POSTED_HOLD on by default", E.POSTED_HOLD, True)
check("POSTED_HOLD_N default 5", E.POSTED_HOLD_N, 5)
r = E._posted_hold(posted[0], posted, rival, None, posted)
check("DfXu3B2skGM: Odell keeps the name", bool(r), True)
check("DfXu3B2skGM: n, m0, rival windows", (r or {}).get("n"), 6)
check("DfXu3B2skGM: rival heard on 1 window", (r or {}).get("rival_windows"), 1)
check("DfXu3B2skGM: m0 = 124.65 (live posted_rival exact m0)", abs((r or {}).get("m0", 0) - 124.65) < 0.11, True)

# 4 exact windows is not enough (the three n=3 reels of the week stay on the vote)
check("4 exact windows: vote decides", E._posted_hold(posted[0], posted[:4], rival, None, posted[:4]), None)
# skew too large on the posted windows = not exact
loose = [dict(h, timeskew=0.03) for h in posted]
check("posted skew 0.03: vote decides", E._posted_hold(loose[0], loose, rival, None, loose), None)
# the windows answer the posted track at two different places = not one continuous read
split = [dict(h, offset_in_master=h["offset_in_master"] + (40.0 if i % 2 else 0.0))
         for i, h in enumerate(posted)]
check("posted read at two places (3+3): vote decides", E._posted_hold(split[0], split, rival, None, split), None)
# a comment named the rival
hw = E._hint_words(["melo de maverick reggae remix"])
check("a comment names the rival: vote decides", E._posted_hold(posted[0], posted, rival, hw, posted), None)
# the re-upload case: a tempo word on either side
sped = [dict(h, title="Softcore (Sped Up)") for h in rival]
check("rival 'Softcore (Sped Up)': vote decides", E._posted_hold(posted[0], posted, sped, None, posted), None)
slow_posted = [dict(h, title="When I Close My Eyes (slowed)") for h in posted]
check("posted '... (slowed)': vote decides", E._posted_hold(slow_posted[0], slow_posted, rival, None, slow_posted), None)
# the rival heard as posted on as many windows as the posted read
many = [H(*MELO, off=o, rate=1.0, moff=140.0 + o, ts=0.0) for o in (0.0, 6.0, 12.0, 18.0, 24.0, 30.0)]
check("rival on 6 windows: vote decides", E._posted_hold(posted[0], posted, rival, None, posted + many), None)
# same song key on both sides
check("same song both sides: None", E._posted_hold(posted[0], posted, posted[:2], None, posted), None)
# flag off
E.POSTED_HOLD = False
check("CRATE_POSTED_HOLD=0: None", E._posted_hold(posted[0], posted, rival, None, posted), None)
E.POSTED_HOLD = True
# junk posted read
check("no rival hits: None", E._posted_hold(posted[0], posted, [], None, posted), None)

print("\n%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
