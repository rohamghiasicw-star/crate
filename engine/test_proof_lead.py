"""CRATE_PROOF_LEAD (proof-1227): a finished reading that proves the clip is never dropped for a row that may be the answer, and takes
the card from a weaker answer. No network.   python3 test_proof_lead.py"""
import concurrent.futures as cf
import copy
import json
import os
import random
import tempfile
import time
import unittest

import test_keep_proven as TK
import test_same_sound as TS
from test_same_sound import E, S, row


def fut(v=None, weak=True, **kw):
    f = cf.Future()
    f._weak = weak
    if v is not None:
        f.set_result(dict({"entry": "song", "meas": "section", "adopt": True, "mix": False, "head_ok": False, "alt": None, "slide": True,
                           "weak": weak, "v": v, "path": "/win.wav", "row": {"seek_at": 13.1, "seek_clip_at": None}, "fp": v["fp"],
                           "core": v["core"]}, **kw))
    return f


def weak_row(title, url, head, f):
    """a row as wave 1 leaves it: scored on its first 20 s, its whole-upload read beside it"""
    hv = TK.v(*head)
    return {"title": title, "url": url, "_done": True, "_ah": False, "path": "/head", "fp": hv["fp"], "core": hv["core"], "vspeed": 1.0,
            "speed_conf": hv["speed_conf"], "_slide_fut": f, "_slide_head": {"v": hv, "path": "/head"}}


class Engine(TK.Base):
    MOOT = ("I'm never looking back (edit)", "https://soundcloud.com/w/edit", (.6881, 1.0, 1.1764))       # reel02: 18% off the clip

    def setUp(self):
        super().setUp()
        self.was += [("PROOF_LEAD", E.PROOF_LEAD), ("SLIDE_WEAK", E.SLIDE_WEAK)]
        E.PROOF_LEAD = E.SLIDE_WEAK = True
        self.run_.slides_weak = 3

    def reel(self):
        t, u, h = self.MOOT
        moot = {"title": t, "url": u, "path": "/m", "_ah": True, "fp": h[0], "core": h[1], "vspeed": h[2], "vspeed_locked": None}
        return [moot, weak_row("I'm Never Looking Back (prod. me)", "https://soundcloud.com/purestsnow/x", (.558, .124), fut(TK.v(.827))),
                weak_row("im never looking back slowed", "https://soundcloud.com/lost-koga/x", (.557, .136), fut(TK.v(.839, 1.0, 1.2458))),
                weak_row("im never looking back", "https://soundcloud.com/late/x", (.55, .1), fut())]

    def test_the_reel(self):
        """reel02: the finished reading that _weak_moot throws away is handed over; the hunt's own rows read what they read before"""
        rows = self.reel()
        self.assertTrue(E._weak_moot(rows))
        self.assertEqual(self.run_.slide_join(rows), 0)
        E.seek_settle(rows, "rank")
        self.assertEqual([r["fp"] for r in rows], [.6881, .558, .557, .55])
        self.assertFalse(any(r.get("_seek") or r.get("_slide_fut") for r in rows))
        got = E.proof_rows(rows)
        self.assertEqual([(r["url"], r["fp"], r["core"], r["vspeed"], r["seek_at"], r["proof"], r["proof_rev"]) for r in got],
                         [("https://soundcloud.com/purestsnow/x", .827, 1.0, 1.0, 13.1, "dropped", True)])
        rows[3]["_proof_fut"].set_result(fut(TK.v(.9)).result())            # it ends while the ranking runs: it counts
        self.assertEqual([r["fp"] for r in E.proof_rows(rows)], [.9, .827])

    def test_a_youtube_row_read_whole(self):
        """reel17 with CRATE_YT_WHOLE on: dropped today because "Faded [Bass Boosted]" (core 0.645, fp 0.590, another speed) may be the
        answer. Handed over at 0.80 and up, and not at the 0.772 it read (0.75 is no bar here: reel04)"""
        moot = {"title": "Alan Walker - Faded [Bass Boosted]", "url": "u1", "path": "/m", "_ah": True, "fp": .5901, "core": .6454, "vspeed": .834}
        rows = [moot, weak_row("alan walker - faded", "https://www.youtube.com/watch?v=5_1b5mNIu00", (.5363, .6597), fut(TK.v(.812, 1.0, 1.0096))),
                weak_row("faded", "https://www.youtube.com/watch?v=x", (.5363, .6597), fut(TK.v(.772, 1.0, 1.0096)))]
        self.assertTrue(E._weak_moot([moot]))
        self.run_.slide_join(rows)
        self.assertEqual([(r["fp"], r["vspeed"]) for r in E.proof_rows(rows)], [(.812, 1.0096)])

    def test_off_means_off(self):
        E.PROOF_LEAD = False
        rows = self.reel()
        self.run_.slide_join(rows)
        self.assertFalse(any(k.startswith("_proof") for r in rows for k in r))

    def test_joined_first_then_moot(self):
        """the reads were waited for, and only then a row turns out to be a possible answer (slide_join's second look)"""
        rows = self.reel()[1:3]
        real, seen = E._weak_moot, []
        E._weak_moot = lambda r: bool(seen.append(1)) or len(seen) > 1
        try:
            self.run_.slide_join(rows)
        finally:
            E._weak_moot = real
        self.assertFalse(any(r.get("_seek") for r in rows))
        self.assertEqual([r["fp"] for r in E.proof_rows(rows)], [.827])

    def test_the_bar(self):
        def one(v, **kw):
            return [r["fp"] for r in E.proof_rows([dict(weak_row("t", "u", (.5, .1), None), _proof=dict({"v": v, "path": "/w", "row": {}}, **kw))])]
        self.assertEqual(one(TK.v(.80, .95)), [.80])
        for bad in (TK.v(.7999), TK.v(.75, .999), TK.v(.79, .99), TK.v(.749), TK.v(.9, .94), TK.v(.9, 1.0, 1.0102), TK.v(.9, 1.0, .9898), TK.v(.9, 1.0, 0)):
            self.assertEqual(one(bad), [], bad)
        self.assertEqual(one(TK.v(.9, 1.0, 1.0096)), [.9])                  # one step of verify()'s speed grid
        self.assertEqual(one(TK.v(.9), own_bar=True), [.9])
        self.assertEqual(one(dict(TK.v(.9), speed_conf=.09)), [])           # verify()'s bare 1.0: a speed nobody measured
        self.assertEqual(one(dict(TK.v(.9), speed_conf=None)), [])
        r = dict(weak_row("t", "u", (.9, 1.0), None), speed_conf=.05)
        self.assertEqual(E.proof_rows([dict(r, vspeed_locked=None)]), [])
        self.assertEqual([x["fp"] for x in E.proof_rows([dict(r, vspeed_locked=1.003)])], [.9])     # the lock read it
        self.assertFalse(E.proof_rows([dict(weak_row("t", "u", (.5, .1), None), _proof={"v": TK.v(.9), "path": "/w", "row": {}, "own_bar": True})])[0]["proof_rev"])

    def test_rows_as_they_stand_and_what_settle_left_out(self):
        a = dict(weak_row("a", "ua", (.85, 1.0), None))                     # its first 20 s: the reversed copy is still to be asked
        b = TK.seek_row("b", "ub", (.70, .9), (.91, 1.0), slide=True)       # seek_settle left it on its head
        m = TK.seek_row("a x b", "um", (.70, .9), (.95, 1.0), mix=True)     # a mashup put aside stays aside
        l = dict(weak_row("l", "ul", (.85, 1.0), None), vspeed_locked=1.03)
        self.assertEqual([(r["url"], r["fp"], r["proof_rev"]) for r in E.proof_rows([a, b, m, l])], [("ub", .91, True), ("ua", .85, False)])
        self.assertEqual((b["fp"], b["_seek"]["state"]), (.70, "head"))     # read only


class Hunt(TK.TP.Hunt):
    test_every_download_is_still_made = test_a_hunt_at_the_download_ceiling_keeps_all_of_its_own = None

    def test_the_hunt_is_the_same(self):
        """whole find_edit on random pools, the switch off and on: same downloads, same shelf, same figures; the proofs come beside them"""
        rnd, n, was = random.Random(11), {"hunts": 0, "with a proof": 0, "raced": 0}, E.PROOF_LEAD

        def rk(x):
            return [{q: c.get(q) for q in ("url", "core", "fp", "final", "editmatch", "vspeed", "seek_at", "dedup_back", "slot_lane")} for c in x["ranked"]]
        try:
            for k in range(60):
                rows, good, pair, fast = TK.TP.pool(rnd), rnd.choice([0.0, 0.0, .05]), rnd.choice(TK.TP.PAIRS), rnd.random() < .5

                def hunt(on):
                    E.PROOF_LEAD = on
                    return self.pair_hunt(rows, False, False, pair, good, 0.0, True, fast, keep=True, proven=.4)
                (a, wa, _ra, _la, A), (b, wb, _rb, lb, B) = hunt(False), hunt(True)
                self.assertEqual((sorted(a), sorted(wa)), (sorted(b), sorted(wb)), k)
                self.assertFalse([kw for st, kw in lb if st == "proof_rows"], k)
                pr = B.pop("proofs", [])
                self.assertFalse({"proofs", "proof_own"} & set(A), k)
                self.assertIsInstance(B.pop("proof_own", []), list)         # the clip creator's own uploads, for the server only
                for _ in range(20):                     # a hunt with a settling row races itself, as test_keep_proven says
                    if rk(A) == rk(B):
                        break
                    n["raced"] += 1
                    A = hunt(False)[4]
                self.assertEqual(rk(A), rk(B), k)
                for x in (A, B):                        # which reads of the fast lane are back in time differs from run to run, off and off too
                    x.pop("kept_proven", None)
                self.assertEqual(sorted(A), sorted(B), k)
                self.assertEqual(len({c["url"] for c in pr}), len(pr))
                for c in pr:
                    self.assertTrue(c["fp"] >= .80 and c["core"] >= .95 and c["proof"] in ("row", "dropped") and os.path.exists(c["path"]), k)
                    if c["proof"] == "dropped":
                        self.assertGreaterEqual(c["final"], round(0.85 * c["core"], 4), k)
                n["hunts"] += 1
                n["with a proof"] += bool(pr)
        finally:
            E.PROOF_LEAD = was
        print(n)
        self.assertGreater(n["with a proof"], 5)


    def test_the_creators_uploads_go_over_with_either_switch(self):
        """server._site_over and _proof_pick read the list; "original sound - zelmira" and zelmira's own upload among the results"""
        rnd, was, find, U = random.Random(5), (E.PROOF_LEAD, E.SITE_RANK, E._SiteLane), E.find_edit, "https://soundcloud.com/"
        made = []

        class Lane(object):
            closed, stopped_at, t0, waited, info, whole = False, None, None, 0.0, {}, {}

            def __init__(self, *a):
                made.append(self)

            def launch(self, *a):
                pass

            def close(self, wait=False):
                self.closed = True

            def take(self, wait):
                return [dict(TS.row("%s (slowed)" % TK.TP.T.SONG, fp=.93), url=U + "copy/x", kept_why="site", path="/w", seek_at=40.0)]
        E.find_edit = lambda clip, title, author, *a, **k: (E.hunt_budget_arm(), find(clip, title, "zelmira", *a, **k))[1]      # the scan's own hunt
        try:
            for proof, site in ((False, False), (True, False), (False, True), (True, True)):
                E.PROOF_LEAD, E.SITE_RANK, E._SiteLane = proof, site, Lane
                rows = [dict(url=U + "zelmira/x", source="soundcloud", uploader="zelmira", title="wouldnt believe flipp", duration=150.0, plays=9, likes=0)]
                rows += TK.TP.pool(rnd)[:6]
                r = self.pair_hunt(rows, False, False, TK.TP.PAIRS[0], 1.0, 0.0, True, keep=True, proven=.4)[4]
                own = r.get("proof_own")
                self.assertEqual(any(c.get("kept_why") == "site" for c in r.get("kept_proven") or ()), site)
                if not (proof or site):
                    self.assertIsNone(own)
                    continue
                self.assertIn(U + "zelmira/x", own, (proof, site))
                self.assertLessEqual(set(own), {U + "zelmira/x", U + "w/0"}, (proof, site))       # w/0: the harness's web copy of that row
        finally:
            (E.PROOF_LEAD, E.SITE_RANK, E._SiteLane), E.find_edit = was, find
        self.assertEqual(len(made), 2)


class Server(TS.Hunt):
    """all of _phase2 on made-up shelves"""

    def setUp(self):
        super().setUp()
        self.pl, E.PROOF_LEAD = E.PROOF_LEAD, True
        self.rev, E.proof_reversed = E.proof_reversed, lambda c, a, t, m=15: self.back.get(c["url"], .55)
        self.back = {}

    def tearDown(self):
        E.PROOF_LEAD, E.proof_reversed = self.pl, self.rev
        super().tearDown()

    def go(self, pool, proofs=(), label="as posted", mdir=None, title="Highest In The Room", artist="Travis Scott", same=False, own=(), kept=(), corr=None, crows=()):
        self.n += 1

        async def find(*a, **k):
            return {"ranked": copy.deepcopy(pool), "decisive": False, "ref_paths": [], "tmp": None, "proofs": copy.deepcopy(list(proofs)),
                    "proof_own": list(own), "kept_proven": copy.deepcopy(list(kept)), "corr_rows": copy.deepcopy(list(crows))}
        E.find_edit, S.SAME_SOUND, st = find, same, tempfile.mkdtemp(prefix="pl_")
        ctx = {"src": {"audio": os.path.join(st, "none.wav"), "tmp": st, "handle": None}, "fp": {"songs": [], "k": 1},
               "res": {"result": "found", "speed": label, "base_song": title, "base_artist": artist}, "key": "k%d" % self.n,
               "t0": time.time(), "url": "https://vt.tiktok.com/x/", "base_title": title, "base_artist": artist, "edit_label": label,
               "mdir": mdir, "hint_texts": [], "shazam_reliable": True}
        if corr:
            ctx["correction"] = corr
        S._phase2(ctx)
        r = dict(ctx["res"])
        for k in ("total", "hunt_secs", "secs", "t", "key"):
            r.pop(k, None)
        return r

    @staticmethod
    def pf(t="Highest in the room - outro edit", fp=.8434, i=9, rev=True, **kw):
        return dict(row(t, fp=fp, i=i, **kw), song_cov=kw.get("song_cov", 1.0), proof="row", proof_rev=rev)

    CARD = row("Travis Scott Highest In The Room- Edit audio", fp=.7158, core=.975, v=.9905, i=1, bass_delta=-.5)

    def url(self, r):
        return (r.get("exact") or {}).get("url")

    def test_a_proof_takes_the_card(self):                                  # reel03
        p = self.pf()
        self.assertEqual(self.url(self.go([self.CARD])), self.CARD["url"])
        self.assertEqual(self.url(self.go([self.CARD, p], [p])), p["url"])
        r = self.go([self.CARD, p], [p])
        self.assertFalse(r.get("unsure") or r.get("crown_rejected") or r.get("weak_exact"))

    def test_the_lead(self):
        for fp, moves in ((.7957, False), (.7958, False), (.80, True), (.9, True)):
            c = dict(self.CARD, fp=.7158 if fp < .8 else .72)
            self.assertEqual(self.url(self.go([c], [self.pf(fp=fp)])) != c["url"], moves, fp)
        self.assertEqual(self.url(self.go([dict(self.CARD, fp=.7701)], [self.pf(fp=.85)])), self.CARD["url"])
        # the answer's own upload read as well: it stays
        self.assertEqual(self.url(self.go([self.CARD], [self.pf(fp=.90), self.pf(fp=.85, i=1)])), self.CARD["url"])

    def test_whatever_its_title_says(self):                                 # reel18, reel19
        card = row("Highest In The Room bass", fp=.814, v=.9717, i=1)
        p = self.pf("Highest In The Room (Slowed + Reverb)", fp=.9205)
        self.assertEqual(self.url(self.go([p, card], [p], same=True)), p["url"])
        self.assertEqual(self.url(self.go([p, card], [], same=True)), card["url"])

    def test_nothing_was_crowned(self):                                     # reel02
        off = row("Highest in the room (edit)", fp=.6881, v=1.1764, i=1)
        self.assertIsNone(self.url(self.go([off])))
        self.assertEqual(self.url(self.go([off], [self.pf(fp=.827)])), self.pf()["url"])
        self.assertEqual(self.url(self.go([], [self.pf(fp=.827)])), self.pf()["url"])

    def test_guard_reel_with_no_known_upload(self):
        """reel04, live, Saturday 26 December 2026 21:47 UTC, with the numbers its log has: no upload of "Do I Wanna Know" is proven to be
        the clip, so the card shows no link. At a bar of 0.75 the "(slowed)" one took it."""
        U = "https://soundcloud.com/"
        moot = {"title": "Arctic Monkeys - Do I Wanna Know? [SLOWED - BASS BOOSTED]", "url": U + "alexandros-isaac/arctic-monkeys-do-i-wanna-know",
                "path": "/m", "_ah": True, "fp": .8883, "core": 1.0, "vspeed": .9443, "speed_conf": .5, "vspeed_locked": None}
        rows = [moot] + [weak_row(t, U + u, h, fut(TK.v(fp, 1.0, v))) for t, u, h, fp, v in (
            ("Arctic Monkeys - Do I Wanna Know", "empty_00/arctic-monkeys-do-i-wanna-know", (.5869, .2171), .905, 1.0794),
            ("arctic monkeys - do i wanna know (slowed)", "slowner/arctic-monkeys-do-i-wanna-know-slowed", (.5139, .4923), .7734, 1.0096),
            ("Arctic Monkeys - Do I Wanna Know (slowed+reverb)", "user-895671440/arctic-monkeys-do-i-wanna-know-slowedreverb", (.5214, .4528), .7915, 1.0),
            ("do i wanna know (slowed + reverb)", "wedrinkjuice/do-i-wanna-know-slowed-reverb", (.5089, .4233), .7799, 1.0193),
            ("do i wanna know arric monkeys", "user-441266307/do-i-wanna-know-arric-monkeys", (.5268, .1492), .7957, .8917),
            ("do i wanna know slowed", "moonlitdare/do-i-wanna-know-o-slowed", (.5215, .4155), .7744, .9443))]
        run = E._SeekRun({"entries": [], "slide": {"title": "Do I Wanna Know", "tkey": "do i wanna know", "s": .9259}})
        run.slides_weak = 3
        was, E.SLIDE_WEAK = E.SLIDE_WEAK, True
        try:
            run.slide_join(rows)
        finally:
            E.SLIDE_WEAK = was
        got = [dict(c, song_cov=1.0) for c in E.proof_rows(rows)]
        self.assertEqual(got, [])
        shelf = [dict(row(c["title"], i=k + 1, fp=c["fp"], core=c["core"], v=c["vspeed"]), url=c["url"]) for k, c in enumerate(rows)]
        self.assertIsNone(self.url(self.go(shelf, got, title="Do I Wanna Know", artist="Arctic Monkeys")))

    def test_the_creators_own_upload_stays(self):
        """kelthraxx (0.658) and bouch (0.668): a copy ripped from the video names the song and prints closer"""
        card, p = dict(self.CARD, fp=.658), self.pf(fp=.95)
        self.assertEqual(self.url(self.go([card, p], [p])), p["url"])
        self.assertEqual(self.url(self.go([card, p], [p], own=[card["url"]])), card["url"])
        self.assertEqual(self.url(self.go([], [p], own=[card["url"]])), p["url"])       # nothing on the card: nothing to protect
        self.assertEqual(self.url(self.go([card, p], [p], own=[p["url"]])), p["url"])

    def test_three_rows_and_three_seconds(self):
        rows, asked, clock = [self.pf(fp=.95 - k * .03, i=k + 2) for k in range(5)], [], [100.0]
        def gate(cost, why="no"):
            def g(c, left):
                asked.append(round(left, 2))
                clock[0] += cost
                return why
            return g
        pick = lambda g, rev=None, rows=rows: S._proof_pick(None, rows, g, rev, now=lambda: clock[0])
        got, log = pick(gate(.1))
        self.assertEqual((got, len(asked), log[-1]), (None, 3, "stopped after 3 rows"))
        self.assertEqual(asked, [3.0, 2.9, 2.8])
        asked[:] = []
        got, log = pick(gate(2.0))
        self.assertEqual((got, asked, log[-1]), (None, [3.0, 1.0], "stopped after 2 rows"))
        other = [self.pf("Other", fp=.99, i=k + 20, song_cov=0.0) for k in range(6)]        # a title that names another song costs nothing
        self.assertEqual(pick(gate(.1, None), rows=other + rows)[0], rows[0])

        def late(c, left):
            raise S._ProofLate()
        self.assertIsNone(pick(late)[0])
        self.assertIsNone(pick(gate(.1, None), rev=late, rows=[dict(rows[0], proof_rev=False)])[0])

    def test_a_link_check_that_hangs(self):
        """SoundCloud doesn't answer: today's answer, after PROOF_SECS and not after 6 s a row"""
        was, dead, S.PROOF_SECS = S.PROOF_SECS, S._url_is_dead, .5
        S._url_is_dead = lambda u: time.sleep(3) or False
        try:
            t = time.time()
            r = self.go([], [self.pf(fp=.95 - k * .03, i=k + 2) for k in range(4)])
            self.assertIsNone(self.url(r))
            self.assertLess(time.time() - t, 2.5)
        finally:
            S.PROOF_SECS, S._url_is_dead = was, dead

    def test_every_link_check_shares_the_three_seconds(self):
        """SoundCloud's page hangs on a scan with a correction nobody could read, two site rows and proofs: one PROOF_SECS, not one each"""
        was, dead, S.PROOF_SECS, asked = S.PROOF_SECS, S._url_is_dead, 1.0, []
        S._url_is_dead = lambda u: asked.append(u) or time.sleep(4) or False
        site = [dict(self.pf(fp=.93 - k / 100, i=k + 20), kept_why="site", seek_at=40.0) for k in range(2)]
        proofs = [self.pf(fp=.95 - k * .03, i=k + 2) for k in range(3)]
        corr = {"url": "https://www.instagram.com/reel/x/", "right_url": "https://soundcloud.com/p/gone", "right_title": "x"}
        try:
            for kw in (dict(kept=site), dict(proofs=proofs), dict(kept=site, proofs=proofs),
                       dict(kept=site, proofs=proofs, corr=corr, crows=[{"url": corr["right_url"], "core": 0.0, "unread": True}])):
                asked[:], t = [], time.time()
                self.assertIsNone(self.url(self.go([], **kw)))
                self.assertLess(time.time() - t, 1.9, list(kw))
                self.assertEqual(len(asked), 1, list(kw))               # none left: nobody else is asked
        finally:
            S.PROOF_SECS, S._url_is_dead = was, dead
        self.assertEqual(S._proof_pick(None, proofs, lambda c, left: 1 / 0, None, secs=0.0), (None, ["stopped after 0 rows"]))

    def test_the_finer_speed_reading(self):
        """a dropped reading was never locked: 0.9905 in verify()'s 1% steps can be 0.9822, another edit (reel05, there a site row)"""
        real, p = E._speed_master.candidate_speed_lock, dict(self.pf(fp=.9, v=.9905), path="/w", proof="dropped")
        try:
            for v, lock, moves in ((.9905, .9822, False), (1.0, 1.0102, False), (.9905, .9999, True), (.9905, None, False), (1.0, None, True)):
                E._speed_master.candidate_speed_lock = lambda a, b: lock
                r = self.go([self.CARD], [dict(p, vspeed=v)])
                self.assertEqual(self.url(r) == p["url"], moves, (v, lock))
                if moves:
                    self.assertEqual(r["exact"]["vspeed"], lock or v)             # the card prints the reading that counted
            E._speed_master.candidate_speed_lock = lambda a, b: 1 / 0             # one the hunt locked is not read again
            self.assertEqual(self.url(self.go([self.CARD], [dict(p, vspeed_locked=1.0003)])), p["url"])
        finally:
            E._speed_master.candidate_speed_lock = real

    def test_an_owners_correction_never_moves(self):
        """a saved upload the clip plays at its own speed (corrections.py --speed) reads like a mere source: no rule here may replace it"""
        c = dict(row("heart attack club", fp=.80, v=1.193, i=5), correction=True)
        corr = {"url": "https://www.instagram.com/reel/x/", "right_url": c["url"], "right_title": c["title"], "speed": 1.193}
        site = dict(self.pf(fp=.97, i=7), kept_why="site", seek_at=40.0)
        for kw in ({}, {"proofs": [self.pf(fp=.98)]}, {"kept": [site]}, {"proofs": [self.pf(fp=.98)], "kept": [site]}):
            r = self.go([c, self.CARD], corr=corr, **kw)
            self.assertEqual(self.url(r), c["url"], kw)
            self.assertTrue(r.get("crown_is_edit"))
        self.assertEqual(self.url(self.go([self.CARD], kept=[site])), self.CARD["url"])      # 0.7158 / 0.975 at its speed settled the clip
        self.assertEqual(self.url(self.go([dict(self.CARD, fp=.61)], kept=[site])), site["url"])

    def test_a_row_the_site_rule_turned_down(self):
        """CRATE_SITE_RANK beside this: its row against a crown that settled the clip stays off the card (Everyday Bro)"""
        sure = dict(self.CARD, fp=.628, core=1.0, vspeed=1.0)
        site = dict(self.pf(fp=.907), kept_why="site", seek_at=40.0)
        self.assertEqual(self.url(self.go([sure], kept=[site])), sure["url"])
        with open(E.__file__) as f:
            src = f.read()
        self.assertIn('_pf_kept = [c for c in result.get("kept_proven") or () if c.get("kept_why") != "site"]', src)

    def test_it_names_the_song_on_the_card(self):                           # reel20
        card = row("Kodak Black - Already (Bass boosted + slowed)", fp=.841, i=1)
        p = self.pf("A Heart Remembering", fp=.988, song_cov=0.0)
        self.assertEqual(self.url(self.go([card, p], [p], title="Already", artist="Kodak Black", label="slowed ~0.80x", mdir="slowed")), card["url"])

    def test_plain_beside_a_mashup(self):
        card = row("Highest In The Room x Wonderwall", fp=.75, i=1)
        self.assertEqual(self.url(self.go([card], [self.pf(fp=.9)])), card["url"])
        for fp, moves in ((.90, False), (.919, False), (.92, True)):        # the wrong partner's mashup reads up to 0.901 (reel08)
            self.assertEqual(self.url(self.go([card], [self.pf("Wonderwall x Highest In The Room (tiktok)", fp=fp)])) != card["url"], moves, fp)
        self.assertIsNone(self.url(self.go([], [self.pf("Wonderwall x Highest In The Room (tiktok)", fp=.90)])))

    def test_a_place_against_a_first_20_s(self):
        """reel15: the answer may hold the clip further in as well, so a section has to read 0.90 against it"""
        far = dict(seek_at=36.55)
        for new, card, moves in ((dict(far, fp=.883), {}, False), (dict(far, fp=.90), {}, True), (dict(far, fp=.883), dict(seek_at=52.0), True),
                                 (dict(fp=.843), {}, True), (dict(fp=.883, seek_clip_at=9.0), {}, False), (dict(far, fp=.883), dict(aligned_at=30.0), True)):
            self.assertEqual(self.url(self.go([dict(self.CARD, **card)], [dict(self.pf(), **new)])) != self.CARD["url"], moves, (new, card))
        self.assertEqual(self.url(self.go([], [dict(self.pf(), fp=.827, **far)])), self.pf()["url"])      # nothing shown: nothing to be unfair to

    def test_a_clip_the_audio_says_plays_two_songs(self):
        """one song's upload is never its answer, also when nothing was crowned (plain "LV Sandals" at 0.832 on reel21)"""
        ok, plain, pair = lambda c, left: None, self.pf("LV Sandals", fp=.832), self.pf("lv sandals x softcore", fp=.935, i=3)
        self.assertIs(S._proof_pick(None, [plain], ok, None, True)[0], None)
        self.assertIs(S._proof_pick(None, [plain, pair], ok, None, True)[0], pair)
        self.assertIs(S._proof_pick(None, [plain], ok, None, False)[0], plain)
        self.assertEqual(S._proof_pick(dict(pair, fp=0.0), [plain], ok, None)[0], None)      # an answer with no print read is not beaten on it

    def test_every_other_gate_reads_it(self):
        self.assertEqual(self.url(self.go([self.CARD], [self.pf(fp=.9, bass_delta=23.0)])), self.CARD["url"])
        self.assertIsNone(self.url(self.go([], [self.pf(fp=.9, bass_delta=23.0)])))
        self.assertEqual(self.url(self.go([self.CARD], [self.pf(fp=.9, v=1.06)])), self.CARD["url"])

    def test_the_bass(self):
        for card, new, moves in ((-.5, -1.4, True), (2.8, 3.1, True), (.8, 5.9, True), (.8, 6.0, False), (-.5, -8.0, False), (-15.3, .9, True),
                                 (-9.0, 8.0, True), (-7.0, 8.0, False)):
            c = dict(self.CARD, bass_delta=card, title="Highest In The Room")
            self.assertEqual(self.url(self.go([c], [self.pf(fp=.9, bass_delta=new)], label="slowed ~0.84x", mdir="slowed")) != c["url"], moves, (card, new))

    def test_the_reversed_copy(self):
        p = self.pf(fp=.85, rev=False)
        self.back = {p["url"]: .74}
        self.assertEqual(self.url(self.go([self.CARD], [p])), self.CARD["url"])
        self.back = {p["url"]: .73}
        self.assertEqual(self.url(self.go([self.CARD], [p])), p["url"])
        self.back = {p["url"]: None}
        self.assertEqual(self.url(self.go([self.CARD], [p])), self.CARD["url"])

    def test_copies_of_one_sound_the_most_played_first(self):
        a, b, c = self.pf(fp=.8396, i=3, plays=900), self.pf(fp=.827, i=4, plays=794660), self.pf(fp=.80, i=5, plays=9999999)
        self.assertEqual(self.url(self.go([], [a, b, c])), b["url"])
        self.back = {b["url"]: .8}
        self.assertEqual(self.url(self.go([], [a, dict(b, proof_rev=False), c])), a["url"])

    def test_random_shelves(self):
        """1,500 shelves with proofs on them. No proof, or none past the rule: byte for byte today's answer. A new answer is always a
        proof at the clip's speed, naming the song, 0.08 over the old one."""
        rnd, n = random.Random(27), {"same": 0, "won": 0, "moved": 0}
        T = ["Highest In The Room (slowed + reverb)", "Highest In The Room (Official Video)", "Highest In The Room", "Wonderwall x Highest In The Room", "Other"]
        for k in range(1500):
            def one(i):
                t = rnd.choice(T)
                return dict(row(t + " %d" % i, i=i, fp=round(rnd.uniform(.45, .98), 3), core=rnd.choice([1.0, 1.0, round(rnd.uniform(.2, 1), 3)]),
                                v=rnd.choice([1.0, 1.0, 1.004, round(rnd.uniform(.75, 1.3), 3)]), bass_delta=round(rnd.uniform(-12, 12), 1),
                                plays=rnd.randint(0, 10 ** 6)), song_cov=0.0 if t == "Other" else 1.0, path="/p")
            pool = [one(i) for i in range(rnd.randint(0, 5))]
            for r in pool:
                r["_seek"] = {"state": rnd.choice(["head", "section"]), "sec": None}
            self.null = {r["url"] for r in pool if rnd.random() < .1}
            self.back = {r["url"]: round(rnd.uniform(.5, .8), 3) for r in pool}
            lab = rnd.choice([("as posted", None), ("slowed ~0.84x", "slowed")])
            proofs = E.proof_rows(pool)
            a, b = self.go(pool, label=lab[0], mdir=lab[1], same=True), self.go(pool, proofs, label=lab[0], mdir=lab[1], same=True)
            if self.url(a) == self.url(b):
                self.assertEqual(json.dumps(a, sort_keys=True, default=str), json.dumps(b, sort_keys=True, default=str))
                n["same"] += 1
                continue
            new, old = next(x for x in pool if x["url"] == self.url(b)), next((x for x in pool if x["url"] == self.url(a)), None)
            self.assertTrue(new["core"] >= .95 and abs(new["vspeed"] - 1) <= .0101 and new["song_cov"] == 1.0
                            and (lab[1] or new["bass_delta"] <= 9), new)       # the tilt gate reads a clip that plays as posted
            self.assertTrue(new["_seek"]["state"] == "section" or new["fp"] - self.back[new["url"]] >= .12 - 1e-9, new)
            if old is None:
                self.assertGreaterEqual(new["fp"], .80)
                n["won"] += 1
            else:
                self.assertTrue(new["fp"] >= .80 and new["fp"] - old["fp"] >= .08 - 1e-9, (new["fp"], old["fp"]))
                self.assertTrue(abs(new["bass_delta"]) < max(6, abs(old["bass_delta"])))
                n["moved"] += 1
        print(n)
        self.assertTrue(min(n.values()) >= 20, n)


if __name__ == "__main__":
    unittest.main()
