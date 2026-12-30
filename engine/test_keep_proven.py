"""CRATE_KEEP_PROVEN: a row the hunt proved and then wiped is offered beside the shelf, and nothing else changes. CRATE_SLIDE_FAST:
the whole-upload read's faster fetch (mashup-1222, Tuesday 22 December 2026).
No network.   python3 test_keep_proven.py [number of hunts]"""
import collections
import concurrent.futures as cf
import copy
import os
import random
import sys
import tempfile
import time
import unittest
import unittest.mock

N = int(sys.argv.pop(1)) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 80
import crate_engine as E  # noqa: E402
import server as S  # noqa: E402
import test_pairs_add as TP  # noqa: E402
import test_same_sound as TS  # noqa: E402


def v(fp, core=1.0, speed=1.0):
    return {"spectral": .5, "fp": fp, "arr": .1, "core": core, "score": core, "same": core > .9, "speed": speed, "bass_delta": 0.0,
            "lag": 0.0, "speed_conf": .5, "clip_tilt": 0.0, "cand_tilt": 0.0}


def seek_row(title, url, head, sec=None, entry="song", meas="section", path="/none", **kw):
    """a row as a wave leaves it, scored on its head, with a section reading put beside it"""
    hv = v(*head)
    c = {"title": title, "url": url, "_done": True, "_ah": False, "path": "/head", "fp": hv["fp"], "core": hv["core"], "vspeed": 1.0,
         "_seek": dict({"entry": entry, "meas": meas, "head_ok": False, "mix": False, "head": {"v": hv, "path": "/head"},
                        "sec": None, "state": "head", "slide": False}, **kw)}
    if sec:
        c["_seek"]["sec"] = {"v": v(*sec), "path": path, "fp": sec[0], "core": 1.0, "row": {"seek_at": 40.0, "seek_clip_at": None}}
    return c


class Base(unittest.TestCase):
    def setUp(self):
        self.was, self.run_ = [], E._SeekRun({"entries": [], "slide": {"title": "My House", "tkey": "my house", "s": 1.0}})
        for k, x in (("KEEP_PROVEN", True), ("KEEP_PROVEN_HEAD", False), ("SEEK_OWN_MIX", True), ("_spec_of", lambda p: None),
                     ("tlog", lambda *a, **k: None)):
            self.was.append((k, getattr(E, k)))
            setattr(E, k, x)
        self.tls, E._SEEK_TLS.run = getattr(E._SEEK_TLS, "run", None), self.run_
        self.dir = tempfile.mkdtemp(prefix="kept_")

    def tearDown(self):
        E._SEEK_TLS.run = self.tls
        for k, x in self.was:
            setattr(E, k, x)

    def kept(self, kept, rows=()):
        return E.kept_proven(kept, list(rows), self.run_, "clip", {}, self.dir)


class Rule(Base):
    THUNDER = ("thunder by imagine dragons slowed & revrb", "https://soundcloud.com/quinn-leash/thunder", (.620, .411), (.728, 1.0))
    ME = ("SlimeGetEm & Jaeychino - Me vs Me", "https://soundcloud.com/dahveed/me-vs-me", (.6143, .3782), (.9315, 1.0))

    def test_thunder(self):
        c, sinatra = seek_row(*self.THUNDER, slide=True), seek_row("I'll Never Smile Again", "u2", (.548, .105))
        self.assertTrue(E._kept_wants(c))
        self.assertFalse(E._kept_wants(sinatra))
        got = self.kept([dict(c)], [sinatra])
        self.assertEqual([(x["fp"], x["core"], x["seek_at"], x["kept_why"]) for x in got], [(.728, 1.0, 40.0, "section")])

    def test_me_vs_me_comes_back_from_the_fast_lane(self):
        w = os.path.join(self.dir, "win.wav")
        with open(w, "wb") as f:
            f.write(b"window")
        c = seek_row(*self.ME, mix=True, own_mix=True, path=w)
        k = E._kept_from_fast([c, seek_row("x", "u3", (.5, .1), (.65, 1.0))])
        os.remove(w)                                            # the fast lane's folder goes
        again = seek_row(self.ME[0], self.ME[1], self.ME[2], meas="unmeasured", mix=True, own_mix=True)      # wave 1's, "cap"
        got = self.kept(k, [again])
        self.assertEqual([x["fp"] for x in got], [.9315])
        with open(got[0]["path"], "rb") as f:
            self.assertEqual(f.read(), b"window")
        self.assertNotIn("_kept_wav", got[0])
        E.SEEK_OWN_MIX = False                                  # a mashup, then, and Shazam heard none
        self.assertEqual(self.kept(E._kept_from_fast([dict(c, _seek=dict(c["_seek"], sec=dict(c["_seek"]["sec"], path=got[0]["path"])))])), [])

    def test_what_a_wrong_song_reaches_is_not_enough(self):
        self.assertEqual(self.kept([seek_row("a", "u", (.5, .2), (.690, 1.0)), seek_row("b", "u4", (.5, .2), (.9, .61)),
                                    seek_row("c", "u5", (.5, .2), (.72, 1.0), weak=True, slide=True)]), [])
        self.assertEqual(len(self.kept([seek_row("c", "u5", (.5, .2), (.74, 1.0), weak=True, slide=True)])), 1)

    def test_a_row_that_may_be_the_answer_keeps_nothing_back(self):
        """The server asks only once the scan has no answer: a row that looked like one must not have cost it this one."""
        maybe = seek_row("Girls Like You - Maroon 5 (Acoustic Cover)", "u6", (.542, .849), entry="other")
        self.assertTrue(E._weak_moot([maybe]))
        for c in (seek_row("c", "u5", (.5, .2), (.9, 1.0), weak=True, slide=True), seek_row(*self.ME, mix=True, own_mix=True)):
            self.assertEqual([x["url"] for x in self.kept([c], [maybe])], [c["url"]])

    def test_a_weak_read_still_running_is_not_waited_for(self):
        c = seek_row("c", "u5", (.5, .2), None, weak=True, slide=True)
        c["_slide_fut"] = fut = cf.Future()
        fut._weak = True
        self.run_.slide_join = lambda *a, **k: self.fail("waited")
        self.assertEqual(self.kept([c], [seek_row("the answer", "u6", (.8, 1.0), entry="other")]), [])

    def test_heads_have_a_switch_of_their_own(self):
        c = {"title": "a", "url": "u", "path": "/head", "fp": .72, "core": .99, "vspeed": 1.0, "_done": True}
        self.assertFalse(E._kept_wants(c))
        self.assertEqual(self.kept([dict(c)]), [])
        E.KEEP_PROVEN_HEAD = True
        self.assertTrue(E._kept_wants(c))
        for rev, n in ((.50, 1), (.61, 0), (None, 0)):          # against the reversed copy, SEEK_REV_GAP
            self.run_._reversed_fp = lambda *a, _r=rev, **k: _r
            self.assertEqual(len(self.kept([dict(c)])), n, rev)
        self.assertFalse(E._kept_wants(dict(c, fp=.69)))

    def test_three_at_most_best_first_one_an_upload(self):
        rows = [seek_row("r", "u%d" % (i % 5), (.5, .2), (.75 + i / 100., 1.0), entry="e%d" % i) for i in range(9)]
        self.assertEqual([x["url"] for x in self.kept(rows)], ["u3", "u2", "u1"])

    def test_the_same_rules_as_seek_settle(self):
        """20,000 random groups: a set-aside row is used exactly when seek_settle would use its section among the hunt's rows"""
        rnd, yes = random.Random(3), 0
        for n in range(20000):
            self.run_.mashup = rnd.random() < .5
            E.SEEK_OWN_MIX = rnd.random() < .7

            def one(i, sec):
                own = rnd.random() < .3
                head = (round(rnd.uniform(.45, .9), 3), rnd.choice([.2, .45, .7, 1.0]))
                sl = rnd.random() < .4
                c = seek_row("t%d" % i, "u%d" % i, head, (round(rnd.uniform(.70, .95), 3), 1.0) if sec else None,
                             entry=rnd.choice(["a", "a", "b"]), meas="section" if sec else rnd.choice(["head", "unmeasured", "absent"]),
                             mix=own or rnd.random() < .2, slide=sl)
                if own:
                    c["_seek"]["own_mix"] = True
                c["_seek"]["head_ok"] = head[1] >= E.CORE_EDIT and head[0] >= E.SEEK_FP_OK
                return c
            rows, c = [one(i, rnd.random() < .4) for i in range(rnd.randint(0, 5))], one(9, True)
            both = copy.deepcopy(rows + [c])
            before = copy.deepcopy(rows)
            mine = E._kept_use(c, rows, self.run_)
            self.assertEqual(rows, before)
            blocked_by_itself = c["_seek"]["meas"] == "unmeasured"
            with unittest.mock.patch.object(E, "_weak_moot", lambda rows: False):       # what _kept_use leaves out
                E.seek_settle(both)
            self.assertEqual(mine, both[-1]["_seek"]["state"] == "section", (n, blocked_by_itself))
            yes += mine
        self.assertTrue(5000 < yes < 18000, yes)


class Hunt(TP.Hunt):
    test_every_download_is_still_made = test_a_hunt_at_the_download_ceiling_keeps_all_of_its_own = None

    def test_the_hunt_is_the_same_and_the_row_is_beside_it(self):
        rnd, n = random.Random(int(os.environ.get("SEED", 5))), collections.Counter()
        for k in range(N):
            rows, good = TP.pool(rnd), rnd.choice([0.0, 0.0, .05])
            pair, fast, picks = rnd.choice(TP.PAIRS), rnd.random() < .5, rnd.random() < .3
            r = []
            for keep in (False, True):
                r.append(self.pair_hunt(rows, picks, False, pair, good, 0.0, True, fast, keep=keep, proven=.4))
            (a, wa, _ra, la, A), (b, wb, _rb, lb, B) = r
            self.assertEqual(sorted(a), sorted(b), k)
            self.assertEqual(sorted(wa), sorted(wb), k)
            err = [kw for st, kw in lb if st in ("kept_proven", "slide_join", "seek_settle") and kw.get("error")]
            self.assertFalse(err, k)
            mine = B.pop("kept_proven", [])
            self.assertNotIn("kept_proven", A)
            strip = [[kw.get("stripped") for st, kw in lg if st == "dl_main"] for lg in (la, lb)]
            self.assertEqual(strip[0], strip[1])

            def rk(x):
                return [{q: c.get(q) for q in ("url", "core", "fp", "final", "editmatch", "vspeed", "seek_at", "dedup_back", "slot_lane")}
                        for c in x["ranked"]]
            for _ in range(20):                         # a hunt with a settling row races itself: 1 in 8 off runs differs from the rest
                if rk(A) == rk(B):
                    break
                n["raced"] += 1
                self.assertTrue(good, k)
                A = self.pair_hunt(rows, picks, False, pair, good, 0.0, True, fast, keep=False, proven=.4)[4]
            self.assertEqual(rk(A), rk(B), k)
            for q in ("decisive", "clip_ok", "bass_boosted", "clip_tilt", "target_tilt", "master_core"):
                self.assertEqual(A.get(q), B.get(q), (k, q))
            self.assertEqual(sorted(A), sorted(B), k)
            shelf = {id(c) for c in B["ranked"]}
            for c in mine:
                self.assertTrue(c["fp"] >= E.KEEP_PROVEN_FP and c["core"] >= E.CORE_EDIT and c["editmatch"] and id(c) not in shelf, k)
                self.assertTrue(os.path.exists(c["path"]), k)   # the server may measure it
                n["row from the " + c["_kept_from"] + ", on its " + c["kept_why"]] += 1
            n["hunts"] += 1
            n["with a row"] += bool(mine)
            n["and no row of the hunt's own near"] += bool(mine) and not any(c["core"] >= E.CORE_KEEP for c in B["ranked"])
        print(dict(n))
        if N >= 60:
            self.assertTrue(all(n[q] for q in ("with a row", "row from the strip, on its section", "row from the strip, on its head",
                                               "row from the fast, on its section")), n)


class Server(TS.Hunt):
    """all of _phase2 on made-up shelves, with set-aside rows and without them"""

    def run_kept(self, pool, kept, label="as posted", mdir=None, title="Give Me Everything", artist="Pitbull", mash=None):
        self.n += 1

        async def find(*a, **k):
            r = {"ranked": copy.deepcopy(pool), "decisive": False, "ref_paths": [], "tmp": None}
            return dict(r, kept_proven=copy.deepcopy(kept)) if kept else r
        E.find_edit, st = find, tempfile.mkdtemp(prefix="kp_")
        ctx = {"src": {"audio": os.path.join(st, "none.wav"), "tmp": st, "handle": None}, "fp": dict({"songs": [], "k": 1}, **({"mashup": mash} if mash else {})),
               "res": {"result": "found", "speed": label, "base_song": title, "base_artist": artist}, "key": "k%d" % self.n,
               "t0": time.time(), "url": "https://vt.tiktok.com/x/", "base_title": title, "base_artist": artist, "edit_label": label,
               "mdir": mdir, "hint_texts": [], "shazam_reliable": True}
        S._phase2(ctx)
        r = dict(ctx["res"])
        for k in ("total", "hunt_secs", "secs", "t", "key"):
            r.pop(k, None)
        return r

    @staticmethod
    def back(t="Give Me Everything", **kw):
        return dict(TS.row(t, **dict({"fp": .728, "url": "https://soundcloud.com/back/1"}, **kw)), kept_why="section", seek_at=40.0)

    def test_thunder_with_nothing_near_on_the_shelf(self):
        """no row over the bar, or no row at all: today's walk never starts, and the set-aside row still gets its turn"""
        for pool in ([TS.row("Give Me Nothing", fp=.548, core=.105)], []):
            r = self.run_kept(pool, [self.back()])
            self.assertEqual((r.get("exact") or {}).get("url"), "https://soundcloud.com/back/1")
            self.assertFalse(r.get("unsure") or r.get("weak_exact") or r.get("crown_rejected"))
            self.assertIsNone(self.run_kept(pool, None).get("exact"))

    def test_its_own_head_row_on_the_page_gives_way(self):
        """ZSGVY1C3K: the same upload is on the shelf, scored on its head and refused"""
        mine = TS.row("Give Me Everything", fp=.55, core=.7, url="https://soundcloud.com/back/1")
        r = self.run_kept([mine], [self.back(fp=.93)])
        self.assertEqual(r["exact"]["url"], mine["url"])
        self.assertEqual([c["url"] for c in r["candidates"]], [mine["url"]])
        self.assertAlmostEqual(r["candidates"][0]["fp_raw"], .93, 2)
        self.assertFalse(r["candidates"][0].get("gate"))

    def test_every_gate_still_refuses(self):
        for kw in ({"v": 1.2}, {"bass_delta": 23.0}, {"t": "Give Me Everything (slowed)"}, {"fp": .5}, {"core": .5}):
            self.assertIsNone(self.run_kept([], [self.back(**kw)]).get("exact"), kw)
        self.null = {"https://soundcloud.com/back/1"}
        self.assertIsNone(self.run_kept([], [self.back()]).get("exact"))

    def test_an_answer_of_today_s_never_changes(self):
        rnd, n = random.Random(8), collections.Counter()
        T = ["Give Me Everything (slowed)", "Give Me Everything", "Give Me Everything (sped up)", "other thing", "Give Me Everything x Timber"]
        for _ in range(500):
            pool = [TS.row(rnd.choice(T), fp=round(rnd.uniform(.5, .98), 3), core=rnd.choice([1.0, .97, .7, .45, .2]),
                           v=rnd.choice([1.0, 1.0, .985, 1.03, .87]), url="https://soundcloud.com/u/%d" % i) for i in range(rnd.randint(0, 8))]
            kept = [self.back(rnd.choice(T), fp=round(rnd.uniform(.70, .98), 3), v=rnd.choice([1.0, .985, .87]),
                              url="https://soundcloud.com/%s" % rnd.choice(["back/%d" % i, "u/%d" % i])) for i in range(rnd.randint(1, 3))]
            x, y = self.run_kept(pool, None), self.run_kept(pool, kept)
            if (x.get("exact") or {}).get("url"):
                n["an answer today"] += 1
                self.assertEqual(x, y)
            elif (y.get("exact") or {}).get("url"):
                n["only a set-aside row"] += 1
                self.assertIn(y["exact"]["url"], [c["url"] for c in kept])
            else:
                n["none either way"] += 1
                self.assertEqual(x, y)
        print(dict(n))
        self.assertTrue(n["an answer today"] > 60 and n["only a set-aside row"] > 60 and n["none either way"] > 20, n)


for _n in [n for n in dir(TS.Hunt) if n.startswith("test_")]:       # its own tests run in test_same_sound.py
    setattr(Server, _n, None)


class Fetch(unittest.TestCase):
    """CRATE_SLIDE_FAST, CRATE_SLIDE_FAST_ALL: which read gets the one-pass fetch, and what follows when it fails"""

    def setUp(self):
        self.was, self.calls, self.broken = [], [], None

        def put(k, x):
            self.was.append((k, getattr(E, k)))
            setattr(E, k, x)

        def media(track_url=None):
            raise E._ScNoProgressive({"duration": 208500}, "x")

        def fast(e, dst, st, secs, budget, t0, mono=True, rate=None):
            self.calls.append(("fast", st, secs, mono, rate))
            if self.broken:
                raise self.broken
            open(dst, "w").close()
        put("_sc_media_url", media), put("_sc_hls_section", fast), put("SC_HLS_DIRECT", True)
        put("_sc_hls_to_wav", lambda e, dst, secs, *a: (self.calls.append(("today", secs)), open(dst, "w").close()))
        put("cut", lambda src, dst, *a, **k: open(dst, "w").close()), put("tlog", lambda *a, **k: None)
        put("dl_section", lambda *a, **k: self.calls.append(("yt-dlp",)))
        put("duration_of", lambda p: self.dur)
        self.dur, self.dst = 200.0, os.path.join(tempfile.mkdtemp(prefix="fast_"), "a.wav")

    def tearDown(self):
        for k, x in self.was:
            setattr(E, k, x)

    def fetch(self, **kw):
        self.calls, info = [], {}
        return E._slide_fetch("https://soundcloud.com/a/b", self.dst, 8.0, 200.0, 16.0, None, info, **kw), [c[0] for c in self.calls], info

    def test_the_fetch(self):
        self.assertEqual(self.fetch()[1:], (["today"], {"via": "hls"}))
        self.assertEqual(self.fetch(fast="weak"), (self.dst, ["fast"], {"via": "hls_fast"}))
        self.assertEqual(self.calls[0], ("fast", 8.0, 200.0, True, E._verify.SR))
        self.broken = RuntimeError("segment 403")
        got, calls, info = self.fetch(fast="weak")
        self.assertEqual((got, calls, info["via"], info["fast_err"]), (self.dst, ["fast", "today"], "hls", "RuntimeError segment 403"))

    def test_a_preview(self):
        for self.broken, self.dur in ((E._SectionPastEnd("x"), 200.0), (None, 22.0)):
            self.assertEqual(self.fetch(fast="weak")[:2], (None, ["fast"]))         # nothing whole to read
            self.assertEqual(self.fetch(fast="all")[1], ["fast", "today"])          # today's reads go on as today

    def test_who_gets_it(self):
        rd, seen = E._SeekRun({"entries": [], "slide": {"title": "My House", "tkey": "my house", "s": 1.0}}), []
        self.was.append(("_slide_fetch", E._slide_fetch))
        E._slide_fetch = lambda *a, **k: seen.append(k.get("fast"))
        for k in ("SLIDE_FAST", "SLIDE_FAST_ALL"):
            self.was.append((k, getattr(E, k)))
        for one, every, want in ((0, 0, [None, None]), (1, 0, ["weak", None]), (0, 1, ["weak", "all"]), (1, 1, ["weak", "all"])):
            E.SLIDE_FAST, E.SLIDE_FAST_ALL, seen[:] = bool(one), bool(every), []
            for weak in (True, False):
                rd._slide_read({"url": "https://soundcloud.com/a/b", "duration": 200}, {}, "c", {}, tempfile.gettempdir(), 1, None,
                               not weak, dict({"meas": "", "adopt": False}, **({"weak": True} if weak else {})))
            self.assertEqual(seen, want)


if __name__ == "__main__":
    unittest.main()
