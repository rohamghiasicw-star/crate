#!/usr/bin/env python3
"""CRATE_RIVAL_READ, offline: no network, no port, no Shazam. Two songs heard at one steady speed each: the one its own
upload proves takes the name. Titles are made up; the audio of part 3 is made here (random notes) and read by fpcalc.
Run from this folder: /usr/bin/python3 test_rival_read.py"""
import asyncio
import os
import sys
import tempfile
import time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("CRATE_RIVAL_READ", None)
import numpy as np
import crate_engine as E

PASS = FAIL = 0


def check(name, got, want):
    global PASS, FAIL
    ok = got == want
    PASS += ok
    FAIL += (not ok)
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else "  got %r want %r" % (got, want)))


def H(song, off, rate, speed, m0):
    """An answer for `song` at `rate`, on a clip that plays it at `speed` with the song's second m0 under its start."""
    sk = speed * rate - 1.0
    return {"title": song[0], "artist": song[1], "key": song[2], "offset": off, "rate": rate, "freqskew": sk, "timeskew": sk,
            "offset_in_master": None if m0 is None else m0 + off * speed}


LEAD, RIVAL, THIRD = ("Paper Lantern", "The Band", "s1"), ("Copper Kettle", "Someone Else", "s2"), ("Blue Door", "A Third", "s3")
lead = [H(LEAD, 0.0, r, 0.8884, 4.9) for r in (1.08, 1.12, 1.15, 1.18)]
rival = [H(RIVAL, 0.0, r, 0.8, m) for r, m in ((1.2, 15.1), (1.25, 175.1), (1.3, 175.1))]

# ------------------------------------------------------------------ 1. which songs are steady
check("switch off by default", E.RIVAL_READ, False)
got = E.rival_songs(lead + rival)
check("two steady songs, the most answers first", [(s["title"], s["n"], round(s["s"], 3), s["m0"]) for s in got],
      [("Paper Lantern", 4, 0.888, 4.9), ("Copper Kettle", 2, 0.8, 175.1)])
check("one answer is not steady", [s["title"] for s in E.rival_songs(lead + rival[:1])], ["Paper Lantern"])
check("two answers at two speeds are not steady", E.rival_songs([H(RIVAL, 0, 1.2, 0.8, 9.0), H(RIVAL, 0, 1.25, 0.85, 9.0)]), [])
check("two answers at two places are not steady", E.rival_songs([H(RIVAL, 0, 1.2, 0.8, 9.0), H(RIVAL, 0, 1.25, 0.8, 90.0)]), [])
check("the same probe twice counts once", E.rival_songs([rival[1], dict(rival[1])]), [])
check("no place given: the speed is enough", [(s["n"], s["m0"]) for s in E.rival_songs([H(RIVAL, 0, r, 0.8, None) for r in (1.2, 1.25)])], [(2, None)])
check("windows count as probes do", [s["n"] for s in E.rival_songs([H(RIVAL, o, 1.0, 1.0, 12.0) for o in (0.0, 6.0, 12.0)])], [3])
check("one song sold in several speeds is one song",
      len(E.rival_songs([H(("Kettle Funk - Slowed", "Q", "a"), 0, r, 0.89, 3.0) for r in (1.08, 1.12)]
                        + [H(("Kettle Funk - Ultra Slowed", "Q", "b"), 0, r, 1.12, 4.0) for r in (0.85, 0.9)])), 1)
check("key-kept answers and karaoke do not count", E.rival_songs([dict(h, pitch_kept=True) for h in rival[1:]]
      + [H(("Paper Lantern (Karaoke)", "Mill", "k"), 0, r, 0.9, 1.0) for r in (1.08, 1.12)]), [])

# ------------------------------------------------------------------ 2. who gets the name


def run(reads, title=None, left=(), late=False, windows=None, own=None):
    """`reads`: (song, reading), the lead first. `windows`: song -> how many windows heard it as posted."""
    rr = E._RivalRead("clip")
    for s, r in reads:
        w = (windows or {}).get(s[0], 0)
        rr.songs.append({"title": s[0], "artist": s[1], "read": r, "left": int(s[0] in left), "n": max(2, w), "own": own if s is reads[0][0] else None,
                         "hits": [H(s, 6.0 * i, 1.0, 1.0, 9.0) for i in range(w)] or [H(s, 0.0, x, 0.8, 9.0) for x in (1.2, 1.25)]})
    c = rr.choice(title or reads[0][0][0], late)
    return c["title"] if c else c


NO, OK, WEAK = (0.61, 0.61), (0.86, 0.66), (0.69, 0.60)
check("the lead reads as noise, the rival is proven: the rival", run([(LEAD, NO), (RIVAL, OK)]), RIVAL[0])
check("nothing of the lead could be read: the name stays, however good the rival", run([(LEAD, None), (RIVAL, (0.97, 0.62))]), False)
check("neither is proven: the name stays", run([(LEAD, NO), (RIVAL, WEAK)]), False)
check("both are proven: the name stays", run([(LEAD, OK), (RIVAL, OK)]), False)
check("the lead reads well enough to be the clip: the name stays", run([(LEAD, WEAK), (RIVAL, OK)]), False)
check("high both ways is texture, not the song", run([(LEAD, NO), (RIVAL, (0.80, 0.72))]), False)
check("two rivals proven: the better one", run([(LEAD, NO), (RIVAL, OK), (THIRD, (0.95, 0.66))]), THIRD[0])
check("the lead is still being read: wait", run([(LEAD, None), (RIVAL, OK)], left=(LEAD[0],)), None)
check("...and out of time: the name stays when nobody is proven", run([(LEAD, None), (RIVAL, NO)], left=(RIVAL[0],), late=True), False)
check("...and out of time with the lead unread: the name stays", run([(LEAD, None), (RIVAL, OK)], left=(LEAD[0],), late=True), False)
check("the lead is proven while the rival is still read: no wait", run([(LEAD, OK), (RIVAL, None)], left=(RIVAL[0],)), False)


def beside(lead_read, rival_read, **k):
    rr = E._RivalRead("clip")
    for sg, rd in ((LEAD, lead_read), (RIVAL, rival_read)):
        rr.songs.append({"title": sg[0], "artist": sg[1], "read": rd, "left": 0, "n": 2, "hits": [H(sg, 0.0, x, 0.8, 9.0) for x in (1.2, 1.25)]})
    return (rr.beside(dict({"title": LEAD[0]}, **k)) or {}).get("title")


check("nothing of the lead could be read: the proven rival gets a lane beside it", beside(None, OK), RIVAL[0] if E.POSTED_LANE else None)
check("...not a rival that is not proven, not when the lead was read, not over a lane that is there",
      (beside(None, WEAK), beside(NO, OK), beside(None, OK, posted_rival={"title": THIRD[0]})), (None, None, None))
W3, W2 = {RIVAL[0]: 3}, {LEAD[0]: 2}
check("a rival three windows heard as posted takes the name from a song that may be the clip too", run([(LEAD, (0.70, 0.62)), (RIVAL, (0.99, 0.69))], windows=W3), RIVAL[0])
check("...not when it reads about the same", run([(LEAD, (0.84, 0.62)), (RIVAL, OK)], windows=W3), False)
check("...and it is waited for", run([(LEAD, (0.70, 0.62)), (RIVAL, None)], windows=W3, left=(RIVAL[0],)), None)
check("...and it waits for the last of the lead's own reads", run([(LEAD, (0.70, 0.62)), (RIVAL, (0.99, 0.69))], windows=W3, left=(LEAD[0],)), None)
check("two windows heard the lead as posted, its record was not read: the name stays", run([(LEAD, NO), (RIVAL, OK)], windows=W2), False)
check("...its record was read there and is not the clip: the rival", run([(LEAD, NO), (RIVAL, OK)], windows=W2, own=0.60), RIVAL[0])
ONCE = H(THIRD, 0.0, 1.0, 1.0, 7.0)
st = E.rival_songs(lead + rival)
check("a song heard once exactly as posted is read too", [(s["title"], s["n"], s["posted"]) for s in E.rival_posted([ONCE] + lead + rival, st)], [(THIRD[0], 1, True)])
check("...not off speed, not at another rate, not in a window of its own, not a steady one again",
      [E.rival_posted([h] + lead + rival, st) for h in (H(THIRD, 0.0, 1.0, 1.02, 7.0), H(THIRD, 0.0, 1.12, 1.0, 7.0), H(THIRD, 18.0, 1.0, 1.0, 7.0), H(LEAD, 0.0, 1.0, 1.0, 4.9))],
      [[], [], [], []])


def posted_run(pr, left=0, late=False):
    rr = E._RivalRead("clip")
    for sg, rd, h, x in ((LEAD, NO, lead, {}), (RIVAL, OK, rival[1:], {}), (THIRD, pr, [ONCE], {"posted": True, "left": left})):
        rr.songs.append(dict({"title": sg[0], "artist": sg[1], "read": rd, "left": 0, "n": len(h), "hits": h}, **x))
    c = rr.choice(LEAD[0], late)
    return c["title"] if c else c


check("the song heard as posted is proven: it leads, though the other reads better", posted_run((0.80, 0.62)), THIRD[0])
check("...it is not proven: the other one", posted_run(NO), RIVAL[0])
check("...it is still being read: wait, and out of time the name stays", (posted_run(None, 1), posted_run(None, 1, True)), (None, False))
rr = E._RivalRead("clip")
for sg, offs, rd in ((LEAD, (0.0, 6.0), NO), (RIVAL, (12.0, 18.0, 24.0), OK)):
    rr.songs.append({"title": sg[0], "artist": sg[1], "read": rd, "left": 0, "n": len(offs), "own": 0.6, "hits": [H(sg, o, 1.0, 1.0, 9.0) for o in offs]})
check("a song heard in other windows is the clip's other half, not a rival", rr.choice(LEAD[0]), False)
MIX = ("Copper Kettle x Blue Door", "DJ", "m")
check("the lead is a mashup nobody could read: the name stays", run([(MIX, NO), (THIRD, OK)]), False)
check("a good rival does not wait for a better one", run([(LEAD, NO), (RIVAL, (0.90, 0.66)), (THIRD, None)], left=(THIRD[0],)), RIVAL[0])
check("...a fair one does", run([(LEAD, NO), (RIVAL, (0.78, 0.62)), (THIRD, None)], left=(THIRD[0],)), None)

rows = [{"title": t, "uploader": u, "url": "https://soundcloud.com/x/%d" % i, "duration": d, "source": "soundcloud"} for i, (t, u, d) in enumerate((
    ("Copper Kettle type beat x Lantern", "zz", 100), ("copper kettle (slowed)", "fan", 100), ("Copper Kettle", "Someone Else", 100),
    ("Someone Else - Copper Kettle bass boosted", "fan", 100), ("Copper Kettle (Cover)", "Someone Else", 100), ("Copper Kettle 1 hour", "fan", 3600),
    ("Kettle", "fan", 100)))]
check("uploads: the record itself, then the artist's name, then the bare title; no type beat, cover, hour of it or other title",
      [r["title"] for r in E._rival_rows(rows, "Copper Kettle (feat. Q)", "Someone Else")],
      ["Copper Kettle", "Someone Else - Copper Kettle bass boosted", "copper kettle (slowed)"])
check("a store record: the same words and a word of the artist", [E._rival_record(t, a, "Copper Kettle (feat. Q)", "Someone Else & Q") for t, a in (
    ("Copper Kettle", "Someone Else"), ("Copper Kettle (Slowed)", "Someone Else"), ("Copper Kettle", "Tribute Kings"), ("\u0627\u0644\u0644\u0647", "Someone Else"))],
      [True, False, False, False])

rr = E._RivalRead("clip")
fp = dict(lead[0], songs=[dict(lead[0])], multi=False, probes=9)
keep = dict(fp)
out = rr.lead(fp, dict(E.rival_songs(rival)[0], read=OK, url="u"))
check("the rival leads in the shape the sweep's winner has",
      (out["title"], out["artist"], [h["title"] for h in out["songs"]], out["multi"], out["probes"], out["at"], out["rival_over"]["title"]),
      (RIVAL[0], RIVAL[1], [RIVAL[0]], False, 9, 0.0, LEAD[0]))
check("...at its own speed", (out.get("edit_label"), "held_short" in out), ("slowed ~0.80x", False))
check("...and the name it displaced keeps a search lane", (out.get("posted_rival") or {}).get("title"), LEAD[0] if E.POSTED_LANE else None)
out3 = rr.lead(dict(fp, posted_rival={"title": THIRD[0], "artist": THIRD[1], "held": True}), dict(E.rival_songs(rival)[0], read=OK, url="u"))
check("an as-posted song the vote overruled keeps the lane it had", out3.get("posted_rival"), {"title": THIRD[0], "artist": THIRD[1]} if E.POSTED_LANE else None)
check("the scan's fp is not touched", fp, keep)
posted = [H(RIVAL, o, 1.0, 1.0, 12.0) for o in (0.0, 6.0)]
out = rr.lead(dict(fp, multi=True, songs=[dict(lead[0]), dict(posted[0])]), dict(E.rival_songs(posted)[0], read=OK, url="u"))
pr = out.get("posted_rival") or {}
check("a rival heard as posted is hunted as a held name is, the other song stays in the list",
      (out["held_short"], pr.get("held"), [h["title"] for h in out["songs"]], out["multi"]),
      (True, True if E.POSTED_LANE else None, [RIVAL[0], LEAD[0]], True))
check("...its lane asks for its plain title, and the displaced name rides beside it",
      (pr.get("title"), (pr.get("also") or {}).get("title")), (RIVAL[0], LEAD[0]) if E.POSTED_LANE else (None, None))
q, rel = E._extra_lane_queries(None, "Kettle Funk - Slowed", {"title": "Kettle Funk - Slowed", "artist": "Q", "held": True, "also": {"title": LEAD[0], "artist": LEAD[1]}},
                               main=["Kettle Funk - Slowed"])
check("...both are searched", (q[0], LEAD[0] in q, len(rel)), ("Kettle Funk", True, 2) if E.POSTED_LANE else (None, False, 0))
check("without a second name the lane is today's", E._extra_lane_queries(None, "X y", {"title": LEAD[0], "artist": LEAD[1]}, main=["X y"]),
      ([LEAD[0], "%s %s" % LEAD[:2]], [{"paper", "lantern"}]))

# ------------------------------------------------------------------ 3. the reading, on audio made here
SR = E._verify.SR


def tune(seed, secs):
    """`secs` of random notes over a beat: two tunes share nothing but the way they are made"""
    r = np.random.RandomState(seed)
    x = np.zeros(int(secs * SR), dtype=np.float32)
    n = int(0.25 * SR)
    t = np.arange(n) / float(SR)
    env = np.exp(-5.0 * t)
    for i in range(len(x) // n):
        y = sum(np.sin(2 * np.pi * 110.0 * 2 ** (k / 12.0) * t) * w for k, w in ((r.randint(0, 12), .5), (r.randint(12, 30), .4), (r.randint(24, 44), .3)))
        x[i * n:(i + 1) * n] = (y * env + 0.05 * r.randn(n)).astype(np.float32)
    return x * 0.4


tmp = tempfile.mkdtemp()
tempfile.tempdir = os.path.join(tmp, "t")            # everything the reads make lands here
os.mkdir(tempfile.tempdir)
song, other = tune(1, 90), tune(2, 90)
clip = E._verify._resample_by(song[int(40 * SR):int(62 * SR)], 0.8)[:24 * SR]
cw = os.path.join(tmp, "clip.wav")
E._verify._write_wav(clip, cw)
cf = E._verify._fp_raw(cw)
f, r = E._rival_line(cf, song[30 * SR:], 10.0, 0.8, tmp)
check("the song at Shazam's place and speed is proven (%.3f, reversed %.3f)" % (f, r), E.rival_proven((f, r)), True)
f, r = E._rival_line(cf, song, None, 0.8, tmp)
check("...and with no place given", E.rival_proven((f, r)), True)
check("at another speed it is not", E.rival_holds(E._rival_line(cf, song[30 * SR:], 10.0, 0.95, tmp)), False)
check("another song is not", E.rival_holds(E._rival_line(cf, other[30 * SR:], 10.0, 0.8, tmp)), False)
check("nothing is left in the folder but the clip", (sorted(os.listdir(tmp)), os.listdir(tempfile.tempdir)), (["clip.wav", "t"], []))

# ------------------------------------------------------------------ 4. a whole scan, searches and downloads stubbed
CALLS = []
UP = {"u/lead": other, "u/rival": song}


def search(q, limit=0, timeout=0):
    CALLS.append(q)
    return [{"title": s[0], "uploader": s[1], "url": u, "source": "soundcloud", "duration": 90.0, "plays": 5}
            for s, u in ((LEAD, "u/lead"), (RIVAL, "u/rival")) if s[0].lower() in q.lower()]


def section(url, dst, start, seconds=20, timeout=15, abort=None, direct_only=False):
    if SLOW:
        time.sleep(SLOW)
    E._verify._write_wav(UP[url][int(start * SR):int((start + seconds) * SR)], dst)
    return dst


SLOW = 0.0
E._sc_api_search, E.dl_section = search, section
E._RivalRead._store = lambda self, st, s, shop: None
ROWS = []
E.tlog = lambda stage, secs=0.0, **k: ROWS.append((stage, k))
hl = [H(LEAD, 0.0, r, 0.8884, 5.0) for r in (1.08, 1.12, 1.15)]
hr = [H(RIVAL, 0.0, r, 0.8, 40.0) for r in (1.2, 1.25)]


def scan(on, hits, wait=None):
    """the wrapper around a sweep that heard `hits` and named the first of them"""
    async def core(audio, stats=None, **k):
        for h in hits:
            if on:
                stats["rival"](h)
            await asyncio.sleep(0)
        return dict(hits[0], songs=[dict(hits[0])], multi=False)
    keep = E._fingerprint_core, E.RIVAL_READ, E.RIVAL_WAIT
    E._fingerprint_core, E.RIVAL_READ = core, on
    if wait is not None:
        E.RIVAL_WAIT = wait
    del CALLS[:], ROWS[:]
    st, t0 = {}, time.time()
    try:
        out = asyncio.new_event_loop().run_until_complete(E.fingerprint(cw, stats=st))
    finally:
        E._fingerprint_core, E.RIVAL_READ, E.RIVAL_WAIT = keep
    return out, st, time.time() - t0


out, st, _t = scan(False, hl + hr)
check("off: the sweep's name, no search, nothing left in the stats", (out["title"], CALLS, st), (LEAD[0], [], {}))
out, st, _t = scan(True, hl + hr, wait=20.0)
check("on: the song the audio proves leads", (out["title"], out["rival_over"]["title"]), (RIVAL[0], LEAD[0]))
check("on: logged once, with both readings", [(s, k["moved"], len(k["songs"])) for s, k in ROWS if s.startswith("rival")], [("rival_read", True, 2)])
check("on: nothing left in the stats", st, {})
out, st, t = scan(True, hl)
check("on, one steady song: no search, no row, no wait", (out["title"], CALLS, [r for r in ROWS if r[0].startswith("rival")], t < 0.2), (LEAD[0], [], [], True))
out, st, t = scan(True, [H(LEAD, o, 1.0, 1.0, 5.0) for o in (0.0, 6.0)] + [H(RIVAL, o, 1.0, 1.0, 5.0) for o in (12.0, 18.0)])
check("on, two songs one after the other: no search, no wait", (out["title"], CALLS, t < 0.2), (LEAD[0], [], True))
SLOW = 1.5
out, st, t = scan(True, hl + hr, wait=0.3)
check("on, slow downloads: the name waits RIVAL_WAIT and stays", (out["title"], 0.25 < t < 1.2), (LEAD[0], True))
time.sleep(1.8)
SLOW = 0.0


def broken(*a, **k):
    raise RuntimeError("search is down")


E._sc_api_search = broken
out, st, t = scan(True, hl + hr)
check("on, the search is down: today's name at once", (out["title"], t < 1.0), (LEAD[0], True))
E._sc_api_search = search
left = [d for d in os.listdir(tempfile.gettempdir()) if d.startswith("rival_")]
check("no folder of a read is left", left, [])
import shutil
shutil.rmtree(tmp, ignore_errors=True)
print("%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
