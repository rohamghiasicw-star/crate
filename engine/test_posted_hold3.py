#!/usr/bin/env python3
"""CRATE_POSTED_HOLD3, offline: no network, no port, no Shazam, no audio.
Three exact as-posted windows keep the name from a song heard only on counter-speed probes, on the
shapes read from the live probe rows of 12-16..12-23 (titles made up here). Part 1 tests the rule,
part 2 runs the real _fingerprint_core on a stubbed probe, switch off and on.
Run from this folder: /usr/bin/python3 test_posted_hold3.py"""
import asyncio
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for _k in ("CRATE_POSTED_HOLD", "CRATE_POSTED_HOLD_N", "CRATE_POSTED_HOLD3"):
    os.environ.pop(_k, None)
import crate_engine as E

PASS = FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    ok = got == want
    PASS += ok
    FAIL += (not ok)
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else "  got %r want %r" % (got, want)))


def H(song, off, rate, moff, ts):
    return {"title": song[0], "artist": song[1], "key": song[2], "offset": off, "rate": rate,
            "offset_in_master": moff, "timeskew": ts}


REAL = ("Paper Lantern", "The Band", "real1")
RIVAL = ("Copper Kettle", "Someone Else", "rival1")
posted = [H(REAL, o, 1.0, 24.15 + o, ts) for o, ts in ((0.0, 0.0002), (6.0, -0.0001), (12.0, 0.0002))]
rival = [H(RIVAL, 0.0, 1.12, 20.1, -0.0345), H(RIVAL, 0.0, 1.2, 20.1, 0.0345)]


def hold(on, p, r, hw=None, scan=None):
    was, E.POSTED_HOLD3 = E.POSTED_HOLD3, on
    try:
        return E._posted_hold(p[0], p, r, hw, scan or p)
    finally:
        E.POSTED_HOLD3 = was


# ------------------------------------------------------------------ 1. the rule
check("switch off by default", E.POSTED_HOLD3, False)
check("off: 3 windows, the vote decides", hold(False, posted, rival), None)
r = hold(True, posted, rival) or {}
check("on: 3 exact windows hold the name", (r.get("n"), r.get("short")), (3, True))
check("on: 2 exact windows, the vote decides", hold(True, posted[:2], rival), None)
check("on: skew 0.03 is not exact", hold(True, [dict(h, timeskew=0.03) for h in posted], rival), None)
check("on: no place in the track, the vote decides",
      hold(True, [dict(h, offset_in_master=None) for h in posted], rival), None)
check("on: two places (2+1), the vote decides",
      hold(True, posted[:2] + [dict(posted[2], offset_in_master=99.0)], rival), None)
check("on: three different tracks of one title, the vote decides",
      hold(True, [dict(h, key="k%d" % i) for i, h in enumerate(posted)], rival), None)
# the edit itself, sold in several speeds: the plain title is the first hit, the tempo word is on the
# second, which POSTED_HOLD's own test does not read
edit = [rival[0], dict(rival[1], title="Copper Kettle (SPEED UP)", key="rival2")]
check("on: a later rival hit says SPEED UP, the vote decides", hold(True, posted, edit), None)
check("on: the first rival hit says Slowed, the vote decides",
      hold(True, posted, [dict(rival[0], title="Copper Kettle (Slowed)"), rival[1]]), None)
check("on: two different recordings of the rival, the vote decides",
      hold(True, posted, [rival[0], dict(rival[1], title="We Love Copper Kettle", artist="A Third", key="rival3")]), None)
stray = H(("We Love Copper Kettle", "A Third", "rival3"), 0.0, 1.2, 9.0, 0.0)
check("one rival track, a second recording outside its title group: two recordings",
      (E._two_recordings(rival[:1]), E._two_recordings(rival[:1], [stray]),
       E._two_recordings(rival[:1], [dict(stray, title="Blue Door")]), E._two_recordings(rival[:1], [dict(stray, rate=1.0)])),
      (False, True, False, False))
hw = E._hint_words(["copper kettle someone else"])
check("on: a comment names the rival, the vote decides", hold(True, posted, rival, hw), None)
wide = posted + [H(RIVAL, o, 1.0, 20.1 + o, 0.0) for o in (18.0, 24.0)]
check("on: the rival holds as many windows, the vote decides",
      hold(True, posted, rival, None, wide), None)
check("on: a cover-mill title never holds",
      hold(True, [dict(h, title="Paper Lantern (Karaoke)") for h in posted], rival), None)
# five windows and more: the older rule, untouched by the new switch
long5 = [H(REAL, o, 1.0, 24.15 + o, 0.0001) for o in (0.0, 6.0, 12.0, 18.0, 24.0)]
check("5 windows: same answer off and on", hold(False, long5, rival), hold(True, long5, rival))
check("5 windows: held, not marked short", "short" in (hold(True, long5, rival) or {"short": 1}), False)
check("5 windows + a later SPEED UP hit: held as today, off and on",
      (bool(hold(False, long5, edit)), bool(hold(True, long5, edit))), (True, True))


# ------------------------------------------------------------------ 2. the real vote, probes stubbed
def scan(on, answers, offs, hints=None):
    """-> (title, rate, number of probes asked, posted_hold rows)"""
    asked, rows = [], []

    async def probe(wav, timeout, meta=None):
        off, rate = meta
        asked.append((off, rate))
        h = answers.get((round(float(rate), 3), round(float(off), 1)))
        return dict(h) if h else None
    keep = {k: getattr(E, k) for k in ("_shazam_probe", "cut", "duration_of", "_scan_windows",
                                       "_probe_conc", "tlog", "POSTED_HOLD3", "confirmed_hints")}
    E._shazam_probe, E.cut = probe, (lambda *a, **k: None)
    E.duration_of, E._scan_windows = (lambda a: offs[-1] + 14.0), (lambda dur, **k: list(offs))
    E._probe_conc, E.POSTED_HOLD3 = (lambda *a, **k: 1), on
    E.confirmed_hints = lambda h, wall=1.0: h
    E.tlog = lambda stage, secs=0.0, **k: rows.append(stage) if stage == "posted_hold" else None
    try:
        out = asyncio.new_event_loop().run_until_complete(E._fingerprint_core("clip", hints=hints or []))
    finally:
        for k, v in keep.items():
            setattr(E, k, v)
    out = out or {}
    LAST.clear()
    LAST.update(out)
    return out.get("title"), out.get("rate"), len(asked), len(rows)


LAST = {}
OFFS = [0.0, 6.0, 12.0]
as_posted = {(1.0, h["offset"]): h for h in posted}
# a tie: one rate each, then the counter-speed sweep repeats the rival at 0.8 and 0.85
tie = dict(as_posted)
tie.update({(rt, 0.0): H(RIVAL, 0.0, rt, 5.0, 0.0) for rt in (0.85, 0.8, 0.77)})
off, on = scan(False, tie, OFFS), scan(True, tie, OFFS)
check("tie, off: the sweep hands the name to the rival (today)", off[0], RIVAL[0])
check("tie, on: the as-posted song keeps it, as posted", on[:2], (REAL[0], 1.0))
check("tie, on: logged once, and the sweep never runs", (on[3], on[2]), (1, 6))
check("tie, on: the name says it was held", LAST.get("held_short"), True)
check("tie, on: the as-posted song keeps its own search lane",
      ((LAST.get("posted_rival") or {}).get("title"), ((LAST.get("posted_rival") or {}).get("exact") or {}).get("n")),
      (REAL[0], 3) if E.POSTED_EXACT else (REAL[0], None))
check("tie, on: that lane asks for the song and its artist",
      "%s %s" % REAL[:2] in E._extra_lane_queries(None, REAL[0], LAST.get("posted_rival"), main=[REAL[0]])[0], True)
check("tie, on: that lane is marked held", (LAST.get("posted_rival") or {}).get("held"), True)
check("tie, on: the hold skipped a sweep, so the hunt gets its seconds",
      (LAST.get("posted_rival") or {}).get("held_s"), E.POSTED_HOLD3_HUNT_S)
# another scan is running when the name is decided: 096863a's sweep runs, then the hold is asked again
E.SCANS_NEAR.set(lambda: [1.0])
busy = scan(True, tie, OFFS)
check("tie, on, second scan running: as many probes as off, and the name is kept",
      (busy[0], busy[1], busy[2]), (REAL[0], 1.0, off[2]))
check("tie, on, second scan running: held, own lane, no extra hunt seconds",
      (LAST.get("held_short"), (LAST.get("posted_rival") or {}).get("held"), (LAST.get("posted_rival") or {}).get("held_s")),
      (True, True, 0.0))
speedup = dict(tie)
speedup[(0.8, 0.0)] = H((RIVAL[0] + " (Sped Up)", RIVAL[1], "rival2"), 0.0, 0.8, 5.0, 0.0)
check("same, and the sweep shows the rival sold as SPED UP: today's answer, sweep not run twice",
      scan(True, speedup, OFFS)[:3], scan(False, speedup, OFFS)[:3])
E.SCANS_NEAR.set(lambda: [])
check("no second scan: the sweep is skipped", scan(True, tie, OFFS), on)
E.SCANS_NEAR.set(lambda: 1 / 0)
check("the server can't say: as if alone", scan(True, tie, OFFS), on)
E.SCANS_NEAR.set(None)
PR, TERMS = {"title": REAL[0], "held": True, "held_s": E.POSTED_HOLD3_HUNT_S}, {"paper", "lantern"}
up = {"title": "Paper Lantern  [Produced By Z] $$", "source": "soundcloud", "sc_top": 1}
check("held: the song's plain upload, first for a SoundCloud search, downloads early", E.held_plain_row(up, PR, TERMS), True)
check("held: not an edit, a mashup, a longer title, a YouTube row or a row no search put first",
      [E.held_plain_row(dict(up, **x), PR, TERMS) for x in (
          {"title": "Paper Lantern (slowed)"}, {"title": "Blue x Paper Lantern"}, {"title": "My Paper Lantern Party"},
          {"source": "youtube"}, {"sc_top": 0})], [False] * 5)
check("not held: never", (E.held_plain_row(up, None, TERMS), E.held_plain_row(up, {"title": REAL[0]}, TERMS)), (False, False))
check("held: the hunt gets the skipped sweep's seconds, never past the scan's deadline, never less than today",
      (E.held_hunt_s(PR, 100.0), E.held_hunt_s(PR, 100.0, 200.0), E.held_hunt_s(PR, 100.0, 100.0 + E.HUNT_CAP + 3.0),
       E.held_hunt_s(PR, 100.0, 110.0)), (E.POSTED_HOLD3_HUNT_S, E.POSTED_HOLD3_HUNT_S, 3.0, 0.0))
check("not held, or held after the sweep: today's budget",
      (E.held_hunt_s(None, 100.0), E.held_hunt_s({"title": REAL[0]}, 100.0), E.held_hunt_s(dict(PR, held_s=0.0), 100.0)),
      (0.0, 0.0, 0.0))


# another scan starts while the name is held: the first download wave waits for 096863a's moment
def wave(pr, starts, now, ends=9e9):
    """The hunt began at 100 s and wave 1 is ready at `now`; the others started at `starts`, end at `ends`."""
    t = [now]
    w = E.held_wave_wait(pr, 100.0, lambda: [x for x in starts if t[0] < ends],
                         clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    return round(w, 1)


was, E.tlog = E.tlog, (lambda *a, **k: None)
check("mid-hold start: wave 1 waits until 24 s into the hunt", wave(PR, [102.0], 112.0), E.POSTED_HOLD3_WAVE_S - 12.0)
check("same, the second scan ends first: the wait ends with it", wave(PR, [102.0], 112.0, ends=115.0), 3.0)
check("no second scan, or one that started later than 5 s in: no wait",
      (wave(PR, [], 112.0), wave(PR, [107.0], 112.0)), (0.0, 0.0))
check("wave 1 ready after that moment: no wait", wave(PR, [102.0], 125.0), 0.0)
check("not held, held after the sweep, or no gate: no wait",
      (wave({"title": REAL[0]}, [102.0], 112.0), wave(dict(PR, held_s=0.0), [102.0], 112.0),
       E.held_wave_wait(PR, 100.0, None)), (0.0, 0.0, 0.0))
E.tlog = was
check("tie, off: more probes than on", off[2] > on[2], True)
# outvoted: the rival at two counter-speeds
two = dict(as_posted)
two.update({(1.12, 0.0): rival[0], (1.2, 0.0): rival[1]})
check("outvoted, off: rival (today)", scan(False, two, OFFS)[0], RIVAL[0])
check("outvoted, on: as posted", scan(True, two, OFFS)[0], REAL[0])
check("outvoted, on, a comment names the rival: rival",
      scan(True, two, OFFS, ["copper kettle someone else"])[0], RIVAL[0])
# the edit sold in several speeds keeps the vote
ed = dict(as_posted)
ed.update({(1.12, 0.0): edit[0], (1.2, 0.0): edit[1]})
check("rival also sold as SPEED UP: same answer off and on",
      (scan(False, ed, OFFS)[0], scan(True, ed, OFFS)[0]), (RIVAL[0], RIVAL[0]))
fam = dict(as_posted)
fam.update({(1.12, 0.0): dict(stray, rate=1.12), (1.2, 0.0): rival[1]})
check("two recordings of the rival at two rates: same answer off and on",
      scan(False, fam, OFFS)[:2], scan(True, fam, OFFS)[:2])
# nothing to hold: one song only, or silence at 1.0x
check("one song only: same off and on", scan(False, as_posted, OFFS), scan(True, as_posted, OFFS))
check("one song only: nothing was held", "held_short" in LAST, False)
quiet = {(rt, 0.0): H(RIVAL, 0.0, rt, 5.0, 0.0) for rt in (1.12, 1.15, 1.2)}
E_w = E.windows_for
E.windows_for = lambda dur: [0.0]
check("silent as posted: same off and on", scan(False, quiet, OFFS), scan(True, quiet, OFFS))
E.windows_for = E_w

# ------------------------------------------------------------------ 3. a held name still hunts
import server as S
plain = {"platform": "instagram", "is_original": False, "credit_title": "Paper Lantern", "credit_author": "The Band"}
check("licensed Instagram sound, as posted: no hunt (today)", S._edit_worthy(plain, {"rate": 1.0}), False)
check("same, name held against a rival: hunt", S._edit_worthy(plain, {"rate": 1.0, "held_short": True}), True)

# the gate names the other scans, never this one
G = S._ScanGate(3)
G._new("/base", "clip-a")
G._new("/edits/stream", "clip-b")
G.reserve(G._new("/base", "clip-c"), "clip-c")
check("gate: a scan sees the two others, a new clip sees three", (len(G.others("clip-a")), len(G.others("clip-z"))), (2, 3))
G.began["clip-c"] -= 30.0
was = sorted(G.others("clip-a"))[0]
tok = G.claim("clip-c", "/edits/stream")
check("gate: a scan's hunt keeps the scan's start", (sorted(G.others("clip-a"))[0], G.busy()), (was, 3))
G.release(tok)
G._new("/base", "clip-c")
check("gate: the same clip scanned again is a new scan", sorted(G.others("clip-a"))[0] > was + 20, True)
check("gate: a finished scan is gone", (len(G.others("clip-z")), G.claim("clip-c")), (3, None))
was = E.POSTED_HOLD3, S.GATE
E.POSTED_HOLD3, S.GATE = False, G
check("switch off: nobody asks", S._scans_near("clip-a"), None)
E.POSTED_HOLD3 = True
check("switch on: the server's answer", len(S._scans_near("clip-a")()), 2)
S.GATE = None
check("switch on, no gate: nobody asks", S._scans_near("clip-a"), None)
E.POSTED_HOLD3, S.GATE = was

print("%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
