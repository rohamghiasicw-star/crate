"""CRATE_PAIR_PICKS and CRATE_PAIR_READ never push a download out (mashup-1222, Tuesday 22 December 2026). The whole hunt,
find_edit, on random search results with the network, the downloads, verify() and the reads stubbed, run twice on a clip Shazam
heard two songs on: switches off, then on, CRATE_SONG_SLOTS on in both or off in both. Every row the hunt downloads with them
off it downloads with them on, in the same wave, every read it makes it still makes, and the rest are PAIR_PICKS rows at most.
Built on onesong's test_slots_add.py. No network.   python3 test_pairs_add.py [number of pools]"""
import asyncio
import collections
import os
import random
import socket
import sys
import time
import unittest
import zlib

os.environ.setdefault("CRATE_YTDLP_WORKER", "0")
os.environ.setdefault("CRATE_KILL_PGROUP", "1")        # live: a scan's tally follows its threads
N = int(sys.argv.pop(1)) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 16
import numpy as np  # noqa: E402
import crate_engine as E  # noqa: E402
import test_slots_add as T  # noqa: E402

PAIRS = [[T.SONG, "Fake Love"], ["Red cum", "Blow"], ["Blow", T.SONG]]
MORE = ["Red cum", "red cum (slowed)", "RedCum Tiktok Loop", "Blow", "blow sped up", "Blow hoodtrap", "red cum x blow",
        "wouldnt believe x blow", "Fake Love x Wouldn't Believe"]


def pool(rnd):
    rows = T.pool(rnd)
    for c in rows:
        if rnd.random() < .35:
            c["title"] = rnd.choice(MORE)
    return rows


class Hunt(T.Hunt):
    test_every_download_is_still_made = None            # onesong's own tests, run by their own file

    def pair_hunt(self, rows, on, slots, pair, good, slow, slide, fast=False, max_dl=14, tally=None,
                  keep=None, proven=0.0, read=None):
        """-> (downloads [(file prefix, url)], pair fetches, slide reads, log, result). `keep`: CRATE_KEEP_PROVEN and
        its head switch; `proven`: the share of uploads whose section read proves them (test_keep_proven.py);
        `read`: stands in for the whole-upload read (test_read_dir_hold.py)"""
        saved, got, log, whole, reads, tried = [], [], [], [], [], []

        def put(o, k, v):
            saved.append((o, k, getattr(o, k)))
            setattr(o, k, v)

        def search(spec, *a, **k):
            q = str(spec[0] if isinstance(spec, (tuple, list)) else spec)
            r = random.Random(zlib.crc32(q.encode()))
            return [dict(c, query=q) for c in rows if r.random() < .5]

        def dl(url, dst, seconds=20, timeout=15, abort=None, **kw):
            p = os.path.basename(dst)[:2]
            got.append((p, url, seconds))
            self.assertEqual({"pk": "pick_download", "mp": "pick_download", "so": "slot_download"}.get(p), getattr(E._LANE_TL, "dl_kind", None), dst)      # counted apart (dl_clip)
            if slow:
                time.sleep(slow * (zlib.crc32(url.encode()) % 7) / 7.0)
            with open(dst, "w") as f:
                f.write(url)
            return dst

        def verify(clip, path, seconds=20, clip_ctx=None, **kw):
            with open(path) as f:
                x = zlib.crc32(f.read().encode()) % 1000 / 1000.0
            hit = x < good
            # a cover at core 0.7 that only the fast lane finds: it may be the answer, so a "Me vs Me" is not used there
            near = (keep is not None and x > .8
                    and int("".join(ch for ch in os.path.basename(path) if ch.isdigit()) or 0) >= E.FAST_FILE_BASE)
            return {"spectral": .5, "fp": .8 if hit else .55 if near else .4 + x / 5, "arr": .1,
                    "core": 1.0 if hit else .7 if near else x / 2, "score": x, "same": hit, "speed": 1.0, "bass_delta": 0.0, "lag": 0.0, "speed_conf": .5, "clip_tilt": 0.0, "cand_tilt": 0.0}

        def pair_get(url, dst, *a, **k):
            whole.append(url)
            time.sleep(slow)
            if zlib.crc32(url.encode()) % 5 == 0:
                return None
            with open(dst, "w") as f:
                f.write(url)
            return dst

        def cut_head(src, dst, *a, **k):                # a pick's head comes out of its whole upload
            p = os.path.basename(dst)[:2]
            if p in ("pk", "mp"):                       # (CRATE_MASH_POP's too, test_mash_pop.py)
                with open(src) as f, open(dst, "w") as g:
                    u = f.read()
                    g.write(u)
                got.append((p, u, 30)), tried.append((p, u, True))

        def pair_read(run, j):                          # one upload in six holds the clip
            u = j["row"]["url"]
            j["pre"].result()
            if zlib.crc32(u.encode()) % 6:
                return {"adopt": False}
            return {"adopt": True, "v": dict(j["v"], fp=.79, core=1.0, score=1.0, same=True), "path": "/x", "fp": .79, "core": 1.0,
                    "row": {"seek_at": 30.0, "seek_clip_at": None, "core_head": j["v"]["core"], "fp_head": j["v"]["fp"]}}

        def proves(u, share=1.0):
            return zlib.crc32((u or "").encode()[::-1]) % 1000 < 1000 * proven * share

        def section(u, tmp, idx, v):                    # the window a section read hands over
            w = os.path.join(tmp, "win%d.wav" % idx)
            with open(w, "w") as f:
                f.write("window of " + u)
            fp = .70 + zlib.crc32(u.encode()) % 28 / 100.0
            return {"meas": "section", "head_ok": False, "alt": None, "v": dict(v, fp=fp, core=1.0, score=1.0, same=True), "path": w,
                    "fp": fp, "core": 1.0, "row": {"seek_at": 40.0, "seek_clip_at": None, "core_head": v["core"], "fp_head": v["fp"]}}

        def rescore(run, c, v, got, clip, ctx, tmp, idx, bud=None, _f=E._SeekRun.rescore, **k):
            if k.get("fast") and proves(c.get("url")):  # the fast lane's read of a "Me vs Me": proved, and put aside
                s_ = section(c["url"], tmp, idx, v)
                return dict(s_, entry="me", adopt=False, mix=True, **({"own_mix": True} if len(c["url"]) % 2 else {}),
                            alt={n: s_[n] for n in ("v", "path", "row", "fp", "core")})
            return _f(run, c, v, got, clip, ctx, tmp, idx, bud, **k)

        def slide_read(run, c, v, clip, ctx, tmp, idx, *a, **k):
            reads.append((idx >= 700000, c.get("url")))
            if proves(c.get("url"), .3):
                return dict(section(c.get("url"), tmp, idx, v), entry=E._title_key(T.SONG), adopt=True, mix=False, slide=True)
            return {"entry": E._title_key(T.SONG), "meas": "absent", "adopt": False, "mix": False, "head_ok": False, "alt": None,
                    "slide": True}

        def no_net(*a, **k):
            raise OSError("no network in this test")
        put(E, "SONG_SLOTS", slots), put(E, "PAIR_READ", on), put(E, "PAIR_PICKS_ON", on), put(E, "W1_SRC_QUOTA", True)
        put(E, "SEEK_MOFF", True), put(E, "SEEK_SLIDE", True), put(E, "SLIDE_WEAK", slide)
        put(E, "SLIDE_MAX", 99), put(E, "SLIDE_WEAK_MAX", 99)       # first come first read: with room for all, all are read
        if keep is not None:
            put(E, "PAIR_FETCH_MAX", 99)                            # the same for the whole uploads
            put(E, "KEEP_PROVEN", keep), put(E, "KEEP_PROVEN_HEAD", keep), put(E, "SEEK_OWN_MIX", True)
            put(E._SeekRun, "rescore", rescore), put(E._SeekRun, "_reversed_fp", lambda *a, **k: .5)
            put(E._speed_master, "candidate_speed_lock", lambda *a, **k: None)
        # popular rows only the web search finds take places in dl_main's head: the rows of wave 1 they push out are wiped
        late = [dict(c, title="%s - %s (slowed)" % (T.ART, T.SONG), plays=10 ** 8, url="https://soundcloud.com/w/%d" % i, source="soundcloud",
                     query="web") for i, c in enumerate(rows[:9])] if keep is not None else []
        put(E, "_run_search", search), put(E, "web_search_edits", lambda *a, **k: late)
        if tally is None:
            put(E, "dl_clip", dl)
        else:                                       # the real dl_clip, so the scan's own ceiling is asked
            real = E.dl_clip

            def counted(url, dst, *a, **k):
                r = real(url, dst, *a, **k)
                tried.append((os.path.basename(dst)[:2], url, bool(r)))
                return r
            put(E, "dl_clip", counted), put(E, "_dl_direct", lambda url, dst, *a, **k: dl(url, dst))
        put(E, "_producer_search", lambda *a, **k: [dict(rows[0], url="https://soundcloud.com/kryd/own", source="soundcloud",
                                                         uploader="kryd", title="wouldnt believe flipp (prod.kryd)",
                                                         duration=150.0, query="producer")])
        put(E._verify, "verify", verify), put(E._verify, "prepare_clip", lambda *a, **k: {"fp": np.arange(99), "s": None})
        put(E, "_spec_of", lambda *a, **k: None), put(E, "eq_reread", lambda *a, **k: None)
        put(E, "_load", lambda p, *a, _f=E._load: _f(p, *a) if p == self.clip else no_net())
        put(E, "cut", cut_head), put(E, "_pair_get", pair_get), put(E._SeekRun, "_pair_read", pair_read), put(E._SeekRun, "_slide_read", read or slide_read)
        put(E, "whisper_segs", lambda *a, **k: None)            # not the real speech model: up to 30 s a hunt on a busy Mac
        put(E, "tlog", lambda stage, secs, **kw: log.append((stage, kw)))
        put(socket.socket, "connect", no_net)
        plan = {"entries": [], "cut": [], "mashup": keep is None or len(rows) % 3 == 0, "pair": pair,
                "slide": {"title": T.SONG, "tkey": E._title_key(T.SONG), "s": 1.0} if slide else None}
        tok = E.SCAN_TALLY.set(tally)
        try:
            E.seek_plan_arm(plan)
            r = asyncio.run(E.find_edit(self.clip, "", "", T.SONG, T.ART, "", max_dl=max_dl,
                                        **({"hints": ["%s x %s" % tuple(pair)], "pair": list(pair)} if fast else {})))
        finally:
            E.SCAN_TALLY.reset(tok)
            for o, k, v in reversed(saved):
                setattr(o, k, v)
        self.tried = tried
        return got, whole, reads, log, r

    def test_every_download_is_still_made(self):
        rnd, n = random.Random(int(os.environ.get("SEED", 11))), collections.Counter()
        for k in range(N):
            rows, good = pool(rnd), rnd.choice([0.0, 0.0, 0.0, .03, .1])
            slots, slide, pair, slow = rnd.random() < .6, rnd.random() < .5, rnd.choice(PAIRS), rnd.choice([0.0, .02])
            fast = rnd.random() < .5                    # comments named the pair: the fast lane runs first
            a, wa, ra, la, A = self.pair_hunt(rows, False, slots, pair, good, slow, slide, fast)
            b, wb, rb, lb, B = self.pair_hunt(rows, True, slots, pair, good, slow, slide, fast)
            why = (k, slots, slide, pair, good, slow, fast)
            self.assertFalse([1 for p, _u, _s in a if p == "pk"] + wa + [1 for st, _k in la if st.startswith("pair_")], why)
            err = [(st, kw) for st, kw in lb if (st.startswith("pair_") or st == "seek_settle") and kw.get("error")]
            self.assertFalse(err, why)
            main = [x for x in b if x[0] != "pk"]
            picks = [u for p, u, _s in b if p == "pk"]
            # the hunt's own downloads, file by file (so wave by wave) and at the same length: nothing gone, nothing new
            self.assertEqual(sorted(a), sorted(main), why)
            self.assertTrue(len(picks) <= E.PAIR_PICKS and all("soundcloud.com" in u for u in picks), why)
            self.assertEqual(len(picks), len(set(picks)), why)
            n["picks from one fetch"] += len({u for u in picks if wb.count(u) == 1 and zlib.crc32(u.encode()) % 5})
            self.assertFalse({u for p, u, _s in b if p == "c0"} & set(picks) if len(a) < 10 else set(), why)
            if not good:                                # (a settling row stops these reads by the clock)
                self.assertEqual(sorted(u for lane, u in ra if not lane), sorted(u for lane, u in rb if not lane), why)
            # no new row = the same ranking, row for row; and where the hunt had its answer there is no new row
            va = [(c["url"], c.get("core"), c.get("fp")) for c in A["ranked"]]
            vb = [(c["url"], c.get("core"), c.get("fp")) for c in B["ranked"]]
            new = {c["url"] for c in B["ranked"] if c.get("pair_pick") or c.get("pair_read") == "adopted"}
            self.assertTrue(all(c.get("slot_lane") for c in B["ranked"] if c.get("pair_pick")), why)     # see onesong's test
            if not new:
                self.assertEqual(va, vb, why)
            end = next((kw for st, kw in lb if st == "pair_picks_end"), {})
            settled = any(core >= E.CORE_SAME and fp > E.FP_FLOOR for _u, core, fp in va)
            if settled:
                self.assertFalse(new, why)
            n["hunts"] += 1
            n["fast lane first"] += any(st == "fast_dl_score" for st, _k in lb)
            n["picks"] += len(picks)
            n["with picks"] += bool(picks)
            n["picks ranked"] += bool({c["url"] for c in B["ranked"] if c.get("pair_pick")})
            n["reads adopted"] += bool([1 for c in B["ranked"] if c.get("pair_read") == "adopted"])
            n["settled by the hunt"] += settled
            n["need %s" % end.get("need")] += 1
            n["slot rows too"] += any(p == "so" for p, _u, _s in b)
        print(dict(n))
        self.assertGreater(n["with picks"], N // 8)

    def test_a_hunt_at_the_download_ceiling_keeps_all_of_its_own(self):
        """the 64 downloads a scan may make are all the hunt's, with the picks and the reads on"""
        rnd, full, picks = random.Random(9), 0, 0
        for n in range(max(4, N // 3)):
            rows, made, md = T.pool(rnd, 150, 260), [], [62, 64, 70][n % 3]
            for c in rows:
                if rnd.random() < .1:
                    c["title"] = rnd.choice(MORE)
            for on in (False, True):
                t = E.ScanTally()
                _a, whole, _r, lb, _res = self.pair_hunt(rows, on, n % 2 == 0, PAIRS[n % 3], 0.0, 0.0, False, max_dl=md, tally=t)
                mine = [x for x in self.tried if x[0] not in ("so", "pk")]
                made.append((sorted(u for _p, u, _ok in mine), sum(ok for _p, _u, ok in mine), t.calls.get("download", 0),
                             t.over.get("download", 0)))
            full += made[0][3] > 0
            picks += sum(1 for x in self.tried if x[0] == "pk")
            self.assertEqual(made[0], made[1], n)           # asked for, made, counted, refused: all as without them
        print("hunts at the ceiling: %d of %d refused some of their own already, picks made %d" % (full, max(4, N // 3), picks))
        self.assertGreater(full, 0)
        self.assertGreater(picks, 0)


if __name__ == "__main__":
    unittest.main()
