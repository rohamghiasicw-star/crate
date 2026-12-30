"""CRATE_SITE_RANK (site-1227): what each site put first, read whole beside wave 1. No network, no audio."""
import os, sys, tempfile, time
for k in [k for k in os.environ if k.startswith("CRATE_")]:
    os.environ.pop(k)
os.environ["CRATE_YT_WHOLE"] = "on"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import crate_engine as E
import server as S

n = [0, 0]


def ok(what, cond):
    n[0 if cond else 1] += 1
    if not cond:
        print("FAIL:", what)


SC, YT = "https://soundcloud.com/a/%s", "https://www.youtube.com/watch?v=%s"
row = lambda u, **k: dict({"url": SC % u, "title": u, "source": "soundcloud", "duration": 150}, **k)
yt = lambda u, **k: row(u, url=YT % u, source="youtube", **k)

# off: nothing is written on a row
ok("off by default", (E.SITE_RANK, E.SITE_SC, E.SITE_YT, E.SITE_WAIT) == (False, 4, 0, 2.0))
ok("off: rows as before", all("site_rank" not in c for c in E._merge_rows([[row("x"), row("y")]])))
E.SITE_RANK = True
m = {c["title"]: c for c in E._merge_rows([[row("x"), row("y")], [row("y"), row("z"), row("x")]])}
ok("the sum of 1 / (10 + place)", abs(m["x"]["site_rank"] - (1 / 11.0 + 1 / 13.0)) < 1e-4 and abs(m["y"]["site_rank"] - (1 / 12.0 + 1 / 11.0)) < 1e-4)
ok("one row a url, first place kept", [c["title"] for c in E._merge_rows([[row("x"), row("y")], [row("y"), row("x")]])] == ["x", "y"])

pool = [row("a", site_rank=.1), row("b", site_rank=.5), row("c", site_rank=.4, _done=True), row("d", site_rank=.45, duration=30.0),
        row("e", site_rank=.44, duration=1200), row("f", site_rank=.3), yt("g", site_rank=.9), row("h"), row("i", site_rank=.2)]
ok("the site's order, less what is scored, a snippet, too long, another site or unranked",
   [c["title"] for c in E.site_rows(pool, {pool[8]["url"]}, "soundcloud", 9, 900.0)] == ["b", "f", "a"])

# the lane: a locked upload gives its place to the next, SITE_SC uploads with audio and no more
class HB(object):
    dead, near = False, None


def lane(rows, wave=(), others=(), ck=None, fetch=None, v=None, rev=0.5, wait=5.0, during=None, lock=1.0):
    t = tempfile.mkdtemp()
    got = []

    def get(u, dst, span, timeout, abort, info):
        got.append(u)
        r = fetch(u) if fetch else True
        info["len"] = span
        if r is True:
            open(dst, "wb").write(b"x")
        else:
            info["hls_err"] = r
        return dst if r is True else None
    keep = E._mash_get, E._verify._fp_raw, E._fp_line, E.cut, E._verify.verify, E._SeekRun._reversed_fp, E.duration_of, E._spec_of, E._RecallLane._yield_cpu
    fine, E._speed_master.candidate_speed_lock = E._speed_master.candidate_speed_lock, lambda clip, path: lock
    base = dict(spectral=.9, fp=.95, arr=.5, core=1.0, score=1.0, speed=1.0, speed_conf=.5, bass_delta=0.0, lag=0.0, same=True, clip_tilt=0, cand_tilt=0)
    E._mash_get, E._verify._fp_raw, E._fp_line = get, (lambda p, length=24: np.zeros(9, np.uint32)), (lambda a, b, minov=.7: (.9, 100))
    E.cut = lambda src, dst, *a, **k: open(dst, "wb").write(b"w")
    E._verify.verify = lambda *a, **k: dict(base, **(v or {}))
    E._SeekRun._reversed_fp = lambda *a: rev
    E.duration_of, E._spec_of, E._RecallLane._yield_cpu = (lambda p: 24.0), (lambda p: None), staticmethod(lambda inf, idle=False: None)
    try:
        l = E._SiteLane("clip", {"fp": np.zeros(9, np.uint32)}, t, HB())
        l.launch(rows, wave, others, ck)
        t0 = time.time()
        while not all(f.done() for f in l.futs) and time.time() - t0 < wait:
            time.sleep(.01)
        l.on_disk = sorted(os.listdir(t))
        if during:
            during(l, t)
        out = l.take(0.0)
        l.left = sorted(os.listdir(t))
        return l, got, out
    finally:
        (E._mash_get, E._verify._fp_raw, E._fp_line, E.cut, E._verify.verify, E._SeekRun._reversed_fp, E.duration_of, E._spec_of) = keep[:8]
        E._RecallLane._yield_cpu, E._speed_master.candidate_speed_lock = staticmethod(keep[8]), fine


ten = [row("s%d" % i, site_rank=1.0 / (i + 1)) for i in range(10)]
l, got, out = lane(ten, wave=[ten[0]], others=[ten[2]["url"]])
ok("four uploads, none of wave 1's or a lane's", sorted(u[-2:] for u in got) == ["s1", "s3", "s4", "s5"])
ok("two proven rows at most, as copies", len(out) == 2 and all(c["kept_why"] == "site" and c["fp"] == .95 and c["seek_at"] > 0 for c in out)
   and all("fp" not in c and "path" not in c for c in ten))
ok("only the windows are left on disk", all(f.endswith("_w.wav") for f in l.left))

# one upload is asked for once a hunt: what a later wave or lane wants of an upload the lane has is cut from that
cuts, keep_cut = [], E._yt_whole_cut
E._yt_whole_cut = lambda src, dst, st, sec: (cuts.append((os.path.basename(src), st, sec)), open(dst, "wb").write(b"c"), (dst, sec))[2]


def later(l, t):
    have, other = SC % "s1", SC % "s9"
    ok("the whole uploads stay while the lane is open", [f for f in l.on_disk if not f.endswith("_w.wav")] == ["sr%d.wav" % i for i in range(4)])
    net, direct = [], E._dl_direct
    E._dl_direct = lambda u, dst, sec, bud: net.append(u) or dst
    try:
        ok("a later wave's download is cut from it", E.dl_clip(have, os.path.join(t, "c40.wav"), seconds=20) and net == [] and cuts[-1][1:] == (0.0, 20))
        E.dl_clip(other, os.path.join(t, "c41.wav"), seconds=20)
        E.dl_clip(have, os.path.join(tempfile.mkdtemp(), "c1.wav"), seconds=20)
        ok("one it never read, and another hunt's, are downloaded as ever", net == [other, have])
    finally:
        E._dl_direct = direct
    inf = {}
    ok("a whole-upload read too, at its place", E._slide_fetch(have, os.path.join(t, "sl1.wav"), 0.0, 100.0, 9, None, inf) and inf == {"via": "site"}
       and cuts[-1][1:] == (0.0, 100.0) and E.site_whole(have, os.path.join(t, "x.wav"), 60.0, 200.0) == 150.0 and cuts[-1][1:] == (60.0, 90.0))
    direct, E._dl_direct_section = E._dl_direct_section, lambda *a: net.append("section") or a[1]
    try:
        ok("the section a phone's answer points at too", E.dl_section(have, os.path.join(t, "sk1.wav"), 47.2, 35.0) and "section" not in net
           and cuts[-1][1:] == (47.2, 35.0))
        E.dl_section(have, os.path.join(t, "sk2.wav"), 149.0, 20.0)
        ok("one past what is here is asked for", net[-1] == "section")
    finally:
        E._dl_direct_section = direct
    run, asked = E._SeekRun({"entries": []}), []
    run.get, run.cpu = (lambda *a: asked.append(a[0])), (lambda inf, idle=False: None)
    got, _s, info = run._pair_fetch(have, 150.0, t, 7, None)
    ok("and a pair or mashup read, the stream as it came", got and asked == [] and info == {"via": "site", "len": 150.0} and open(got, "rb").read() == b"x")
    run._pair_fetch(other, 150.0, t, 8, None)
    ok("which fetches what is not here itself", asked == [other])
    l.whole[SC % "set"] = (os.path.join(t, "sr0.wav"), 600.0)
    ok("of a set only the first 10 minutes are here", E.site_whole(SC % "set", os.path.join(t, "y.wav"), 500.0, 200.0) == 0.0
       and E.site_whole(SC % "set", os.path.join(t, "y.wav"), 0.0, 20) == 600.0)
    ok("nothing is left to cut after 12 s of the end", E.site_whole(have, os.path.join(t, "z.wav"), 140.0, 20) == 0.0)
    l.late = (have, os.path.join(t, "late.wav"))


l, got, out = lane(ten, wave=[ten[0]], others=[ten[2]["url"]], during=later)
ok("closed: nothing whole is left, nothing more is cut", not l.whole and E.site_whole(*l.late, span=20) == 0.0 and E._SITE_LANES == {}
   and not any(f.startswith("sr") and not f.endswith("_w.wav") for f in l.left))
ok("what was shared is logged", l.shared.count(SC % "s1") == 5)
E._yt_whole_cut = keep_cut
l, got, out = lane(ten, fetch=lambda u: u[-2:] not in ("s0", "s1", "s2") or "locked")
ok("three locked ones give their places on", sorted(u[-2:] for u in got) == ["s0", "s1", "s2", "s3", "s4", "s5", "s6"])
l, got, out = lane(ten, fetch=lambda u: "preview")
ok("eight tries and no more", len(got) == 8 and out == [])
l, got, out = lane(ten, fetch=lambda u: "HTTPError")
ok("a site that refuses is not asked again", len(got) == 4 and out == [])
for what, v, rev, want in (("0.80 counts", dict(fp=.80), .5, 2), ("0.799 does not", dict(fp=.799), .5, 0), ("core 0.94 does not", dict(core=.94), .5, 0),
                           ("1% off counts", dict(speed=1.0096), .5, 2), ("2% off does not", dict(speed=.98), .5, 0),
                           ("3.0 dB off the clip's bass counts", dict(bass_delta=-3.0), .5, 2), ("3.1 dB does not", dict(bass_delta=3.1), .5, 0),
                           ("nor 3.1 dB the other way", dict(bass_delta=-3.1), .5, 0),
                           # guard reel reel07: this copy of "Work Song" was shown as its exact version. It has to end with none
                           ("reel07: 6.2 dB off is no answer", dict(fp=.847, core=1.0, bass_delta=-6.21), .5935, 0),
                           ("0.11 over the reversed copy does not", dict(fp=.85), .74, 0), ("no reversed reading does not", {}, None, 0)):
    ok(what, len(lane(ten, v=v, rev=rev)[2]) == want)

# both speed readings have to say it: verify()'s goes in steps of 1%, the finer one (candidate_speed_lock) does not
for what, v, lock, want in (("reel05: 0.9905, and 0.9822 on the finer reading, is another edit", dict(fp=.8649, speed=.9905, bass_delta=1.2), .9822, 0),
                            ("0.9905 and 0.9999 is this one", dict(speed=.9905), .9999, 2), ("the finer one alone is not enough", dict(speed=.98), 1.0, 0),
                            ("1.0101 is over 1%", {}, 1.0102, 0), ("no finer reading: 1.0 stands (reel22)", dict(fp=.9331), None, 2),
                            ("a step beside it does not", dict(speed=.9905), None, 0), ("nor on the other side", dict(speed=1.0096), None, 0),
                            ("unless nobody measured that one either", dict(speed=1.0, speed_conf=.09), None, 0),
                            ("a speed the finer one read needs no other", dict(speed=1.0, speed_conf=.09), 1.0003, 2)):
    got = lane(ten, v=v, lock=lock)[2]
    ok(what, len(got) == want and all(c["vspeed_locked"] == lock for c in got))

# a mashup needs 0.92: another one of the same song reads up to 0.901 (reel08 with its right upload taken away)
why = [row("why-hxh-gon-x-electrosouls", title="Why? (HxH- Gon) x ELECTROSOULS", site_rank=.3)]
for fp, want in ((.9011, 0), (.919, 0), (.92, 1)):
    ok("a mashup at %s" % fp, len(lane(why, v=dict(fp=fp, bass_delta=.18))[2]) == want)
ok("a remix is no mashup", len(lane([row("r", title="Chunk Up The Deuce (hairitage remix)", site_rank=.3)], v=dict(fp=.8433))[2]) == 1)

p = lambda t, fp, bass: {"title": t, "fp": fp, "bass_delta": bass}
ok("the best print first", [c["title"] for c in E.site_first([p("a", .81, 0), p("b", .95, -9), p("c", .88, 0)])] == ["b", "c", "a"])
ok("the clip's own bass decides a near tie", [c["title"] for c in E.site_first([p("boosted", .94, -9), p("plain", .93, .5)])] == ["plain", "boosted"])
mix, plain = "Golden Brown x Love Story", "Golden Brown"
ok("a mashup's section does not go before the plain song", E.site_first([p(mix, .86, 0), p(plain, .85, 0)])[0]["title"] == plain
   and E.site_first([p(mix, .97, 3), p(plain, .85, 0)])[0]["title"] == mix)

# another scan on the box, or a row that settled the clip: nothing more is read
HB.near = staticmethod(lambda: 1)
ok("beside another scan nothing is read", lane(ten)[1] == [])
HB.near = None

# YouTube: those of the first three that wave 1 has no login for, on a count of their own
Y = [yt("y%d" % i, site_rank=1.0 / (i + 1)) for i in range(6)] + [yt("long", site_rank=9.0, duration=700)]
ck = E._YtCkfScan(2)
seen = []
keep = E._dl_yt_ckf_go
E._dl_yt_ckf_go = lambda u, dst, s, ab, scan: seen.append((u, scan is ck, scan.cap, list(scan.picked), scan.whole[u]["why"])) or None
E.SITE_YT = 3
l, got, out = lane(Y, wave=[Y[1], Y[4], Y[0]], ck=ck)           # two logins: y1 and y4, so y0 is left without
ok("y0 and y2 get a login each", sorted(x[0][-2:] for x in seen) == ["y0", "y2"])
ok("not the scan's own", all(not x[1] and x[2] == 2 and x[4] == "site" for x in seen) and ck.picked == [] and ck.n == 0)
def landed(u, dst, sec, ab, scan):
    scan.whole[u]["raw"] = dst[:-4] + ".whole.webm"
    for f in (dst, scan.whole[u]["raw"]):
        open(f, "wb").write(b"x")
    return dst


E._dl_yt_ckf_go = landed
l, got, out = lane(Y, wave=[Y[1], Y[4], Y[0]], ck=ck)
ok("a whole track is read like any upload and goes at once", {c["url"][-2:] for c in out} == {"y0", "y2"} and all(f.endswith("_w.wav") for f in l.left))
E._dl_yt_ckf_go = lambda u, dst, s, ab, scan: seen.append(u) or None
seen[:] = []; E.YT_WHOLE = "measure"; lane(Y, wave=[], ck=ck)
ok("none without CRATE_YT_WHOLE=on", seen == [])
E.YT_WHOLE = "on"; E.SITE_YT = 0; lane(Y, wave=[], ck=ck)
ok("none by default", seen == [])
E._dl_yt_ckf_go = keep

# who may give up the crown (numbers from the reels)
site = lambda fp, u="right": {"kept_why": "site", "fp": fp, "core": 1.0, "vspeed": 1.0, "url": SC % u}
top = lambda fp, core, v=1.0, **k: dict({"fp": fp, "core": core, "vspeed": v, "url": SC % "top"}, **k)
ok("Everyday Bro: the crown settled the clip and stays", S._site_over(top(.628, 1.0), None, [site(.907)]) == [])
ok("so does one a lane found", S._site_over(top(.803, 1.0, recall_lane=True), None, [site(.929)]) == [])
ok("Lemoyne: 0.654 / core 0.743 gives way", len(S._site_over(top(.654, .743), None, [site(.935)])) == 1)
ok("not to a row less than 0.08 closer", S._site_over(top(.75, .80), None, [site(.82)]) == [])
ok("a source gives way to the version itself", len(S._site_over(top(.833, 1.0, .80), .80, [site(.889)])) == 1)
own = dict(top(.658, .94), url=SC % "lil-tony-x-luh-dyl-wouldnt-believe")
for c in (own, dict(own, core=1.0, fp=.61), dict(own, core=1.0, fp=.668, vspeed=1.03)):         # none of the three settled the clip
    ok("the clip creator's own upload stays", len(S._site_over(c, None, [site(.95)])) == 1 and S._site_over(c, None, [site(.95)], [c["url"]]) == [])
ok("as a mere source too", S._site_over(own, .8, [site(.95)], [own["url"]]) == [] and len(S._site_over(own, .8, [site(.95)], [SC % "x"])) == 1)
ok("an owner's correction never does", S._site_over(top(.65, .7, correction=True), None, [site(.95)]) == [])
ok("nor to a row CRATE_KEEP_PROVEN kept, nor to itself", S._site_over(top(.65, .7), None, [dict(site(.95), kept_why="section"), site(.95, "top")]) == [])

# the server's own walk on made-up shelves (test_keep_proven's), with site rows beside them
import collections, random, unittest
import test_keep_proven as K
TS = K.TS


class Walk(K.Server):
    def site(self, t="Give Me Everything", **kw):
        return dict(TS.row(t, **dict({"fp": .93, "url": SC % "site"}, **kw)), kept_why="site", seek_at=40.0)

    def test_who_is_shown(self):
        shown = lambda pool, kept, **k: (self.run_kept(pool, kept, **k).get("exact") or {}).get("url")
        weak, sure = TS.row("Give Me Everything", fp=.654, core=.743, url=SC % "weak"), TS.row("Give Me Everything", fp=.628, core=1.0, url=SC % "sure")
        self.assertEqual([shown(p, None) for p in ([], [weak], [sure])], [None, weak["url"], sure["url"]])
        self.assertEqual([shown(p, [self.site()]) for p in ([], [weak], [sure])], [SC % "site", SC % "site", sure["url"]])
        self.assertEqual(shown([weak], [self.site(fp=.72)]), weak["url"])
        for kw in ({"v": 1.2}, {"t": "Give Me Everything (slowed)"}, {"bass_delta": 23.0}):         # every crown gate
            self.assertEqual(shown([weak], [self.site(**kw)]), weak["url"], kw)
            self.assertIsNone(shown([], [self.site(**kw)]), kw)

    def test_a_clip_that_plays_two_songs(self):
        """an upload of one of them (plain "LV Sandals" read 0.860 on the Softcore mashup) needs 0.92 as well"""
        two, shown = {"pair": None, "why": "test"}, lambda fp, two: (self.run_kept([], [self.site(fp=fp)], mash=two).get("exact") or {}).get("url")
        self.assertEqual([shown(.86, None), shown(.86, two), shown(.95, two)], [SC % "site", None, SC % "site"])

    def test_a_link_check(self):
        """a dead link is no answer, and one SoundCloud doesn't answer for in PROOF_SECS leaves today's (it was 6 s a row)"""
        shown = lambda pool: (self.run_kept(pool, [self.site()]).get("exact") or {}).get("url")
        weak, was, dead = TS.row("Give Me Everything", fp=.654, core=.743, url=SC % "weak"), S.PROOF_SECS, S._url_is_dead
        S.PROOF_SECS = .4
        try:
            for f, want in ((lambda u: False, SC % "site"), (lambda u: u == SC % "site", weak["url"]),
                            (lambda u: u == SC % "site" and time.sleep(3) is None and False, weak["url"])):
                S._url_is_dead = f
                t = time.time()
                self.assertEqual(shown([weak]), want)
                self.assertLess(time.time() - t, 2.5)
        finally:
            S.PROOF_SECS, S._url_is_dead = was, dead

    def test_link_checks_share_one_limit(self):
        """two site rows and a SoundCloud page that hangs: PROOF_SECS in all, not PROOF_SECS each"""
        was, dead, S.PROOF_SECS, asked = S.PROOF_SECS, S._url_is_dead, 1.0, []
        S._url_is_dead = lambda u: asked.append(u) or time.sleep(4) or False
        try:
            t = time.time()
            r = self.run_kept([], [self.site(url=SC % ("s%d" % i), fp=.93 - i / 100.0) for i in range(2)])
            self.assertLess(time.time() - t, 1.9)
            self.assertEqual((r.get("exact"), asked), (None, [SC % "s0"]))
        finally:
            S.PROOF_SECS, S._url_is_dead = was, dead

    def test_an_answer_that_settled_the_clip_never_changes(self):
        rnd, c = random.Random(8), collections.Counter()
        T = ["Give Me Everything (slowed)", "Give Me Everything", "Give Me Everything (sped up)", "other thing", "Give Me Everything x Timber"]
        for _ in range(400):
            pool = [TS.row(rnd.choice(T), fp=round(rnd.uniform(.5, .98), 3), core=rnd.choice([1.0, .97, .8, .7, .45]),
                           v=rnd.choice([1.0, 1.0, .985, 1.03, .87]), url=SC % i) for i in range(rnd.randint(0, 4))]
            kept = [self.site(rnd.choice(T), fp=round(rnd.uniform(.80, .98), 3), url=SC % ("s%d" % i)) for i in range(rnd.randint(1, 2))]
            x, y = self.run_kept(pool, None), self.run_kept(pool, kept)
            a, b = (r.get("exact") or {} for r in (x, y))
            top = next((r for r in pool if r["url"] == a.get("url")), None)
            if top is not None and E.recall_settles(dict(top, path=1)) and not x.get("crown_is_source"):
                c["settled"] += 1
                self.assertEqual(x, y)
            elif a.get("url") != b.get("url"):
                c["taken over" if a else "given"] += 1
                self.assertIn(b["url"], [r["url"] for r in kept])
                self.assertTrue(not a or x.get("crown_is_source") or b["fp_raw"] >= a["fp_raw"] + .0799, (a, b))
            else:
                c["same"] += 1
        self.assertTrue(min(c.values()) > 15 and len(c) == 4, c)
        print(dict(c))


for _n in [x for x in dir(K.Server) if x.startswith("test_")]:
    setattr(Walk, _n, None)
r = unittest.TextTestRunner(verbosity=0).run(unittest.defaultTestLoader.loadTestsFromTestCase(Walk))
ok("the server's walk", r.wasSuccessful() and r.testsRun == 5)
print("%d ok, %d failed" % tuple(n))
sys.exit(1 if n[1] else 0)
