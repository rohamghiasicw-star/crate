"""CRATE_LAST_LOOK, CRATE_SETTLE_SPEED (acc-1230): the unread upload of the right length, a tempo row read whole, and a head at another speed. No network, no audio."""
import os, sys, tempfile, time
for k in [k for k in os.environ if k.startswith("CRATE_")]:
    os.environ.pop(k)
os.environ["CRATE_YT_WHOLE"] = "on"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import crate_engine as E

n = [0, 0]


def ok(what, cond):
    n[0 if cond else 1] += 1
    if not cond:
        print("FAIL:", what)


SC, YT = "https://soundcloud.com/a/%s", "https://www.youtube.com/watch?v=%s"
row = lambda u, t="One Kiss", d=214, **k: dict({"url": SC % u, "title": t, "source": "soundcloud", "duration": d}, **k)
yt = lambda u, *a, **k: row(u, *a, **dict(k, url=YT % u, source="youtube"))
ok("both off by default", not E.LAST_LOOK and not E.SETTLE_SPEED)

# ---- the length the clip's own copy has: One Kiss sped up (178 s) plays at 0.83x on the clip, the plain one is 214 s
sped = row("sped", "One Kiss (sped up)", 178, core=1.0, fp=.81, vspeed=.83, path="x", _done=True)
W = {"one", "kiss"}
pick = lambda pool, tied=(sped,): [c["url"].split("/")[-1].split("=")[-1] for c in E.last_look_rows(list(tied), list(pool), W)]
ok("the unread row of that length", pick([sped, row("other", d=190), yt("plain"), row("near", d=220)]) == ["plain"])
ok("nearest first, then the searches' own order", pick([row("b", d=216.5, site_rank=.9), row("c", d=214.4, site_rank=.1), row("a", d=214.4, site_rank=.2)]) == ["a", "c", "b"])
ok("2% off counts, 2.2% does not", pick([row("in", d=218.6), row("out", d=219.2)]) == ["in"])
ok("not one that was read, locked to 30 s, a set, a cover or another song",
   pick([row("r", _done=True, path="y", core=1.0, fp=.8), row("p", path="y"), row("f", fast_carry=True), row("s", d=30.0), row("m", "One Kiss - 1 hour mix", 214),
         row("k", "One Kiss (karaoke)"), row("o", "Two Kisses")]) == [])
for what, k in (("a stray print says nothing about length", dict(fp=.54)), ("nor another song's", dict(title="Two Kisses (sped up)")), ("nor a low core with no artist named", dict(core=.94)), ("nor one at the clip's speed", dict(vspeed=1.03)),
                ("nor one with no speed", dict(vspeed=None))):
    ok(what, pick([yt("plain")], [dict(sped, **k)]) == [])
ok("the finer speed goes first", pick([row("x", d=round(178 / .9))], [dict(sped, vspeed_locked=.9)]) == ["x"])
ok("the same recording 11% off its speed prints about 0.56: it counts", pick([yt("plain")], [dict(sped, fp=.5585)]) == ["plain"])
ok("Shazam's own 'Sped Up' is not a word of the song", [c["url"] for c in E.last_look_rows([sped], [yt("plain")], W | {"up"})] == [YT % "plain"])
ok("the artist named goes first", [c["title"] for c in E.last_look_rows([sped], [row("a", "One Kiss Big Talk", 214.4), row("b", "Dua Lipa - One Kiss", 217)], W, "Calvin Harris & Dua Lipa")]
   == ["Dua Lipa - One Kiss", "One Kiss Big Talk"])
ok("one read on its first 20 s alone, weakly, is read whole", pick([row("h", _done=True, path="p", core=.367, fp=.535)]) == ["h"])
ok("not one whose head matched, or that was read further in", pick([row("m", _done=True, path="p", core=1.0, fp=.81, vspeed=.9), row("s", _done=True, path="p", core=.4, fp=.5, seek_at=50.0),
   row("w", _done=True, path="p", core=.4, fp=.5, _seek=dict(sec=dict(fp=.6)))]) == [])
ok("one whose download failed is still unread", pick([yt("plain", _done=True)]) == ["plain"])
sal = [row("s%d" % i, "End Of The World (Sienna Spiro) - " + w, d, core=.67, fp=.56, vspeed=v, path="x") for i, (w, d, v) in enumerate((("slowed", 188, 1.111), ("sped up", 158, .936)))]
LL = lambda *a, **k: [c["url"].split("/")[-1].split("=")[-1] for c in E.last_look_rows(*a, **k)]
ok("two copies of the named artist's song at two speeds agree on one length", LL(sal, [row("far", "End Of The World", 160), row("b", "End Of The World", 169.0), yt("plain", "SIENNA SPIRO - The End Of The World (Lyrics)", 171)],
   {"end", "world"}, "SIENNA SPIRO") == ["plain", "b"])
Z = "MONTAGEM ZETORIA XST (Super Slowed)"
ztied, zp = [row("t", "MONTAGEM ZETORIA XST (SLOWED + REVERB)", 101, core=1.0, fp=.735, vspeed=1.121, path="x")], [yt("w90", "MONTAGEM ZETORIA XST", 90), yt("right", Z, 105), yt("w2", "MONTAGEM ZETORIA XST", 90.5)]
ok("the version Shazam named is opened too, in turn with the length's", LL(ztied, zp, {"montagem", "zetoria", "xst"}, "xst", Z) == ["w90", "right", "w2"])
ok("but not when the name has no speed word", LL(ztied, zp, {"montagem", "zetoria", "xst"}, "xst", "MONTAGEM ZETORIA XST") == ["w90", "w2"])
ok("a mashup goes last, unless the song is one", LL([sped], [row("m", "One Kiss x Gluh (Mashup)", 213.5), row("p", d=215)], W) == ["p", "m"] and LL([sped], [row("m", "One Kiss x Gluh", 214), row("p", d=216)], W, None, "One Kiss x Gluh") == ["m", "p"])
ok("no song tied, nothing read", pick([yt("plain")], []) == [])

ok("a tempo row at the clip's speed is the answer", E._ll_near(dict(core=1.0, fp=.72, vspeed=1.0)) and not E._ll_near(dict(core=1.0, fp=.66, vspeed=1.0))
   and not E._ll_near(dict(core=1.0, fp=.9, vspeed=.9)))
ok("a tempo row is read whole when its head says nothing", E._ll_weak(row("t", core=.3, fp=.57)) and not E._ll_weak(row("t", core=1.0, fp=.8, vspeed=.9))
   and not E._ll_weak(yt("t", core=.3, fp=.57)) and not E._ll_weak(row("t", d=20, core=.3, fp=.57)))


class HB(object):
    dead, near = False, None


class CK(object):
    cap, picked = 6, []


def lane(fit=(), tempo=(), fetch=None, v=None, rev=0.5, lock=1.0, logins=True, take=3.0, slow=0.0):
    t, got, ytgot = tempfile.mkdtemp(), [], []

    def get(u, dst, span, timeout, abort, info):
        got.append(u)
        time.sleep(slow)
        r = fetch(u) if fetch else True
        info["len"] = span
        if r is True:
            open(dst, "wb").write(b"x")
        else:
            info["hls_err"] = r
        return dst if r is True else None

    def ytgo(u, dst, sec, abort, scan):
        ytgot.append((u, u in scan.picked, scan.cap))
        scan.whole[u]["raw"] = dst
        open(dst, "wb").write(b"x")
        return dst
    keep = {(o, k): o.__dict__[k] if isinstance(o, type) else getattr(o, k) for o, k in (
        (E, "_mash_get"), (E._verify, "_fp_raw"), (E, "_fp_line"), (E, "cut"), (E._verify, "verify"), (E._SeekRun, "_reversed_fp"), (E, "duration_of"),
        (E, "_spec_of"), (E._speed_master, "candidate_speed_lock"), (E, "_dl_yt_ckf_go"), (E, "_ytckf_arm"))}
    base = dict(spectral=.9, fp=.95, arr=.5, core=1.0, score=1.0, speed=1.0, speed_conf=.5, bass_delta=0.0, lag=0.0, same=True, clip_tilt=0, cand_tilt=0)
    E._mash_get, E._verify._fp_raw, E._fp_line = get, (lambda p, length=24: np.zeros(9, np.uint32)), (lambda a, b, minov=.7: (.9, 100))
    E.cut = lambda src, dst, *a, **k: open(dst, "wb").write(b"w")
    E._verify.verify, E._SeekRun._reversed_fp = (lambda *a, **k: dict(base, **(v or {}))), (lambda *a: rev)
    E.duration_of, E._spec_of = (lambda p: 24.0), (lambda p: None)
    E._speed_master.candidate_speed_lock, E._dl_yt_ckf_go, E._ytckf_arm = (lambda clip, path: lock), ytgo, (lambda: CK() if logins else None)
    try:
        site = E._SiteLane("clip", {"fp": np.zeros(9, np.uint32)}, t, HB())      # CRATE_SITE_RANK's is open beside it
        l = E._LastLook("clip", {"fp": np.zeros(9, np.uint32)}, t, HB())
        l.left = l.fits(list(fit))
        l.begin(list(tempo), "tempo")
        t0 = time.time()
        out = l.take(take)
        l.took_s = time.time() - t0
        for f in l.futs:
            f.exception() if not f.cancelled() else None
        time.sleep(.05)
        ok("no reader crashed", "crashed" not in l.info)
        l.disk = sorted(os.listdir(t))
        l.site_open = E._SITE_LANES.get(t) is site and not site.closed
        site.close()
        return l, got, ytgot, out
    finally:
        for (o, k), f in keep.items():
            setattr(o, k, f)


l, got, ytgot, out = lane([yt("p1"), row("p2"), row("p3")])
ok("three of the right length, a YouTube one on a login of its own", len(ytgot) == 1 and ytgot[0] == (YT % "p1", True, 1) and sorted(got) == [SC % "p2", SC % "p3"])
ok("two YouTube ones at most", len(lane([yt("y%d" % i) for i in range(4)])[2]) == 2)
ok("what proves goes over like the site's", out and all(c["kept_why"] == "site" and c["fp"] == .95 and c["vspeed_locked"] == 1.0 for c in out))
ok("only windows are left, under its own name, and the site's reader stays open", l.disk and all(f.startswith("ll") and f.endswith("_w.wav") for f in l.disk) and l.site_open)
l, got, ytgot, out = lane([yt("p1"), row("p2"), row("p3")], logins=False)
ok("no login: YouTube is left out and the next has its place", ytgot == [] and sorted(got) == [SC % "p2", SC % "p3"])
l, got, ytgot, out = lane([row("p1"), row("p2"), row("p3")], fetch=lambda u: u == SC % "p3" or "locked")
ok("a locked one gives its place on", len(got) == 3 and [c["url"] for c in out] == [SC % "p3"])
l, got, ytgot, out = lane(tempo=[row("t%d" % i) for i in range(4)])
ok("the tempo rows, each on its own", len(got) >= 1 and out and l.took_s < 1.0)
for what, v, rev, lock, want in (("0.80 counts", dict(fp=.80), .5, 1.0, True), ("0.79 does not", dict(fp=.79), .5, 1.0, False), ("another speed does not", dict(speed=.95), .5, .95, False),
                                 ("3.1 dB of bass off does not", dict(bass_delta=3.1), .5, 1.0, False), ("0.11 over reversed does not", dict(fp=.85), .74, 1.0, False),
                                 ("core 0.94 does not", dict(core=.94), .5, 1.0, False)):
    ok(what, bool(lane(tempo=[row("t")], v=v, rev=rev, lock=lock)[3]) == want)
for what, v, lock, want in (("a short clip, a step off, print 0.91: counts", dict(fp=.91, speed=1.0096), None, True), ("at 0.89 it does not", dict(fp=.89, speed=1.0096), None, False),
                            ("two steps off never does", dict(fp=.97, speed=1.0194), None, False), ("the finer reading has the last word", dict(fp=.97, speed=1.0), .9822, False)):
    ok(what, bool(lane(tempo=[row("t")], v=v, lock=lock)[3]) == want)
full = lambda **k: dict(dict(spectral=.9, fp=.91, arr=.5, core=1.0, score=1.0, speed=1.0, speed_conf=.5, bass_delta=0.0, lag=0.0, same=True, clip_tilt=0, cand_tilt=0), **k)
ok("CRATE_SITE_RANK's own bar is what it was", (E._SiteLane._speed_ok(full(speed=1.0096), None), E._SiteLane._speed_ok(full(), None), E._LastLook._speed_ok(full(speed=1.0096), None)) == (False, True, True))
l, got, ytgot, out = lane(tempo=[row("t")], slow=2.0, take=.3)
ok("it never waits past its time", out == [] and l.took_s < 1.0 and l.closed)
time.sleep(2.0)
ok("and what lands late leaves no file", not [f for f in os.listdir(l.tmp) if f.startswith("ll")])
ok("nothing to read, no wait", lane()[3] == [] and lane(take=5.0)[0].took_s < .5)

# ---- CRATE_SETTLE_SPEED: reel27: 0.768 at the clip's speed further in, against a copy's head at 0.768 and 1.087x


def settle(on, head_v, sec_fp=.768, head_fp=.768):
    V = lambda fp, sp: dict(spectral=.9, fp=fp, arr=.5, core=1.0, score=1.0, speed=sp, speed_conf=.5, bass_delta=0.0, lag=0.0, same=True, clip_tilt=0, cand_tilt=0)
    right = row("right", _seek=dict(entry="e", slide=True, meas="section", head_ok=False, head=dict(v=V(.55, 1.0), path="h1"),
                                    sec=dict(v=V(sec_fp, 1.0), fp=sec_fp, path="s1", row=dict(seek_at=197.6, seek_clip_at=None))))
    copy = row("copy", _seek=dict(entry="e", slide=True, meas="head", head_ok=True, head=dict(v=V(head_fp, head_v), path="h2"), sec=None))
    keep = E._seek_run, E.SETTLE_SPEED
    run = type("R", (), dict(mashup=False, settle={}))()
    E._seek_run, E.SETTLE_SPEED = (lambda: run), on
    try:
        E.seek_settle([right, copy], "test")
        return right["_seek"]["state"], right.get("fp")
    finally:
        E._seek_run, E.SETTLE_SPEED = keep


ok("off: the reading goes back to its head", settle(False, 1.087) == ("head", .55))
ok("on: a head at another speed has no say", settle(True, 1.087) == ("section", .768) and settle(True, .942) == ("section", .768))
ok("on: a head at the clip's speed still does", settle(True, 1.0) == ("head", .55) and settle(True, 1.03) == ("head", .55))
ok("on: a reading well over it is used as ever", settle(True, 1.0, sec_fp=.93) == ("section", .93) and settle(False, 1.0, sec_fp=.93) == ("section", .93))
print("test_last_look: %d passed, %d failed" % tuple(n))
sys.exit(1 if n[1] else 0)
