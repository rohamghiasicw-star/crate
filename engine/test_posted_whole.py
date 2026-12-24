#!/usr/bin/env python3
"""CRATE_POSTED_WHOLE, offline: no network, no port, no Shazam, no audio. The as-posted title that holds every song word of
the rival's title and more keeps the name on two exact windows. Part 1 tests the rule, part 2 runs the real _fingerprint_core
on a stubbed probe shaped like reel DhLab-hAS1o (titles made up), switch off and on.
Run from this folder: /usr/bin/python3 test_posted_whole.py"""
import asyncio
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for _k in ("CRATE_POSTED_HOLD", "CRATE_POSTED_HOLD_N", "CRATE_POSTED_HOLD3", "CRATE_POSTED_WHOLE", "CRATE_VOTE_ALIAS"):
    os.environ.pop(_k, None)
import crate_engine as E

PASS = FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    ok = got == want
    PASS += ok
    FAIL += (not ok)
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else "  got %r want %r" % (got, want)))


def H(song, off, rate, moff, ts=0.0):
    return {"title": song[0], "artist": song[1], "key": song[2], "offset": off, "rate": rate, "offset_in_master": moff,
            "timeskew": ts}


WHOLE = ("PAPER LANTERN x you left at dawn (feat. A Singer)", "The Pair", "w1")
FAST = ("PAPER LANTERN x you left at dawn - sped up (feat. A Singer)", "The Pair", "w2")
PART = ("Paper Lantern - PHONK REMIX", "Someone Else", "p1")
OTHER = ("Copper Kettle", "A Third", "o1")
posted = [H(WHOLE, 0.0, 1.0, 69.3, -0.0021), H(WHOLE, 6.0, 1.0, 75.3), H(WHOLE, 12.0, 1.0, 15.4, 0.0007)]
part = [H(PART, 0.0, r, 56.0) for r in (1.15, 1.18, 1.25)]


def rule(p, r, hw=None, on=True):
    was, E.POSTED_WHOLE = E.POSTED_WHOLE, on
    try:
        return E._posted_whole(p[0], p, r, hw)
    finally:
        E.POSTED_WHOLE = was


check("off by default", E.POSTED_WHOLE, False)
check("three exact windows, two at one place: kept", rule(posted, part), {"n": 3, "more": ["at", "dawn", "left", "you"]})
check("switch off: never", rule(posted, part, on=False), None)
check("two exact windows are enough", (rule(posted[:2], part) or {}).get("n"), 2)
check("one is not", rule(posted[:1], part), None)
check("two windows, one of them skewed: not", rule([posted[0], H(WHOLE, 6.0, 1.0, 75.3, 0.03)], part), None)
check("two windows, two different tracks: not", rule([posted[0], H(("PAPER LANTERN x you left at dawn", "x", "zz"), 6.0, 1.0, 75.3)], part), None)
check("no track id: not", rule([H(WHOLE[:2] + (None,), o, 1.0, 1.0) for o in (0.0, 6.0)], part), None)
check("a rival with a word of its own: not", rule(posted, [H(OTHER, 0.0, 1.15, 1.0)]), None)
check("the same song words, only the treatment differs: not",
      (rule([H(("Paper Lantern (slowed)", "x", "a"), o, 1.0, o) for o in (0.0, 6.0)], part),
       rule(posted, [H(FAST, 0.0, 1.12, 3.0)])), (None, None))
check("the other way round, the rival has more words: not",
      rule([H(("Paper Lantern", "x", "a"), o, 1.0, o) for o in (0.0, 6.0)], [H(WHOLE, 0.0, 1.12, 3.0)]), None)
check("a rival of edit words only: not", rule(posted, [H(("Phonk Remix", "x", "e"), 0.0, 1.15, 1.0)]), None)
check("a cover-mill title as posted: not",
      rule([dict(h, artist="Mr. Rodger Hane PhD", title="Paper Lantern You Left (Cover)") for h in posted], part) if E._junk_id(
          {"title": "Paper Lantern You Left (Cover)", "artist": "Mr. Rodger Hane PhD"}) else None, None)

# ------------------------------------------------------------------ 2. the real vote on a stubbed probe
LAST = {}


def scan(on, table, hints=None, near=None):
    asked, rows = [], []

    async def probe(wav, timeout, meta=None):
        off, rate = meta
        asked.append((off, round(rate, 3)))
        h = table.get((round(rate, 3), off))
        return dict(h) if h else None
    keep = {k: getattr(E, k) for k in ("_shazam_probe", "cut", "duration_of", "_scan_windows", "_probe_conc", "tlog",
                                       "POSTED_WHOLE", "POSTED_HOLD3", "confirmed_hints")}
    E._shazam_probe, E.cut, E.duration_of = probe, (lambda *a, **k: None), (lambda a: 26.0)
    E._scan_windows, E._probe_conc = (lambda dur, **k: [0.0, 6.0, 12.0]), (lambda *a, **k: 1)
    E.POSTED_WHOLE, E.POSTED_HOLD3, E.confirmed_hints = on, True, (lambda h, wall=1.0: h)
    E.tlog = lambda stage, secs=0.0, **k: rows.append(stage) if stage.startswith("posted_whole") else None
    E.SCANS_NEAR.set(near)
    try:
        out = asyncio.new_event_loop().run_until_complete(E._fingerprint_core("clip", hints=hints or [])) or {}
    finally:
        E.SCANS_NEAR.set(None)
        for k, v in keep.items():
            setattr(E, k, v)
    LAST.clear()
    LAST.update(out)
    return out.get("title"), out.get("rate"), len(asked), rows


reel = {(1.0, h["offset"]): h for h in posted}
reel.update({(r, 0.0): H(FAST, 0.0, r, 3.0) for r in (1.08, 1.12)})
reel.update({(h["rate"], 0.0): h for h in part})
reel[(1.2, 0.0)] = H(OTHER, 0.0, 1.2, 372.0, -0.045)
off, on = scan(False, reel), scan(True, reel)
check("the reel, off: the remix of its first half takes the name (today)", off[0], PART[0])
check("the reel, on: the whole title keeps it, as posted", on[:2], (WHOLE[0], 1.0))
check("on: as many probes as off, so the hunt starts no sooner", on[2], off[2])
check("on: logged once", on[3], ["posted_whole"])
check("on: a licensed sound still hunts, with the title's own search lane, and no extra hunt time",
      (LAST.get("held_short"), (LAST.get("posted_rival") or {}).get("title"), (LAST.get("posted_rival") or {}).get("held")),
      (True, WHOLE[0], None))
near = scan(True, reel, near=lambda: 1)
check("on, another scan running: today's answer", (near[:3], near[3]), (off[:3], ["posted_whole_near"]))
check("on, a comment names the remix: the remix", scan(True, reel, ["paper lantern phonk remix someone else"])[0],
      scan(False, reel, ["paper lantern phonk remix someone else"])[0])
check("on, a comment names the whole title: kept", scan(True, reel, ["paper lantern x you left at dawn"])[0], WHOLE[0])
check("on, a comment names only what both share: kept", scan(True, reel, ["paper lantern"])[0], WHOLE[0])
# outright, without a sweep: the rival at both cheap counter-speeds
two = {(1.0, h["offset"]): h for h in posted}
two.update({(r, 0.0): H(PART, 0.0, r, 8.0) for r in (1.12, 1.2)})
a, b = scan(False, two), scan(True, two)
check("outvoted at two cheap rates: the remix off, the whole title on, same probes", (a[0], b[0], a[2] == b[2]), (PART[0], WHOLE[0], True))
# nothing to do with it
ot = {(1.0, h["offset"]): h for h in posted}
ot.update({(r, 0.0): H(OTHER, 0.0, r, 8.0) for r in (0.77, 0.8, 0.85)})
check("a rival with other words: the same off and on", scan(False, ot), scan(True, ot))
one = {(1.0, h["offset"]): h for h in posted}
check("one song only: the same off and on", scan(False, one), scan(True, one))

print("%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
