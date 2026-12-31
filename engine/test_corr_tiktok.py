"""Offline tests for CRATE_CORR_TIKTOK (tt-1229, 29 Dec 2026): a TikTok video or sound as a correction's right upload.

The case: "heart attack club" by @neverbadagain is only on TikTok (video 7708197403874118919) and three reels play it at
1.19x. Covered: the store (which links count, one spelling, the clip itself refused, the saved speed), the `add` command,
the engine's read of a post (page first, then tikwm, one ask, a refusal costs one wait), the server's speed rule, cover,
closest card, song links and notification, and the share page. Every network call is a stand-in; ffmpeg runs for real.
run: cd <engine dir> && /usr/bin/python3 test_corr_tiktok.py [-v]"""
import atexit
import contextlib
import http.server
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="corrtt.")
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "ADDIFY_SHARES": os.path.join(TMP, "shares.sqlite"),
                   "CRATE_PERSIST_DIR": os.path.join(TMP, "store"), "CRATE_PERSIST_CACHE": "0", "PORT": "8988",
                   "ADDIFY_X_ALERT": "0", "CRATE_CORR_TIKTOK": "1", "CRATE_TIMING": os.path.join(TMP, "tlog.jsonl")})
sys.path.insert(0, HERE)
import corrections as CX   # noqa: E402
import push as PUSH        # noqa: E402
import server as S         # noqa: E402
import sharelink as SL     # noqa: E402
import test_same_sound as TS   # noqa: E402
E = S.E

VID, SND = "7708197403874118919", "7708197482054404884"
TT = "https://www.tiktok.com/@neverbadagain/video/" + VID
TTS = "https://www.tiktok.com/music/original-sound-" + SND
SC = "https://soundcloud.com/a/heart-attack-hoodtrap"
IG = "https://www.instagram.com/reel/reel16/"
CAPTION = "heart attack club #demilovato #trendingvideo #producertok #neverbadagain "
LINKS = [TT, TT + "?is_from_webapp=1&sender_device=pc", TT.replace("www.", "m."), TT.replace("https", "http"), TT + "/",
         "https://www.tiktok.com/@/video/" + VID, TTS, "https://www.tiktok.com/music/x-%s?lang=en" % SND,
         "https://www.tiktok.com/music/" + SND]
NOT_LINKS = ["https://www.tiktok.com/@neverbadagain", "https://vt.tiktok.com/ZSxxxxxxx/", "https://www.tiktok.com/@a/photo/" + VID,
             "https://www.tiktok.com/music/original-sound", "https://www.tiktok.com.evil.io/@a/video/" + VID,
             "https://evil.io/www.tiktok.com/@a/video/" + VID, "https://www.tiktok.com/@a/video/12",
             "javascript:alert(1)//www.tiktok.com/@a/video/" + VID]


def rows(at=None, u=TT, title="heart attack club", by="neverbadagain"):
    return E.comment_candidates([{"url": u, "likes": 0, "from_creator": False, "correction": True, "at": at,
                                  "right_title": title, "by": by}])


class swap(object):
    """with swap(module, name=value): ... puts every name back after."""
    def __init__(self, mod, **kw):
        self.mod, self.kw = mod, kw

    def __enter__(self):
        self.was = {k: getattr(self.mod, k) for k in self.kw}
        for k, v in self.kw.items():
            setattr(self.mod, k, v)

    def __exit__(self, *a):
        for k, v in self.was.items():
            setattr(self.mod, k, v)


def quiet(fn, *a):
    b = io.StringIO()
    with contextlib.redirect_stdout(b):
        r = fn(*a)
    return r, b.getvalue()


class Store(unittest.TestCase):
    def test_which_links_count(self):
        for u in LINKS:
            self.assertTrue(CX.audio_url_ok(u), u)
        for u in NOT_LINKS:
            self.assertFalse(CX.audio_url_ok(u), u)

    def test_one_spelling_and_the_engine_agrees(self):
        self.assertEqual({CX.norm_audio_url(u) for u in LINKS[:5]}, {TT})
        self.assertEqual({CX.norm_audio_url(u) for u in LINKS[6:]}, {TTS})
        for u in LINKS + NOT_LINKS + [SC + "?si=1", "https://youtu.be/dQw4w9WgXcQ"]:
            self.assertEqual(CX.norm_audio_url(u), E._norm_audio_url(u), u)
            self.assertEqual((CX.tiktok_right(u) or (None, None))[:2], E.tt_right_id(u) or (None, None), u)

    def test_captions_become_titles_the_same_way(self):
        for s, want in ((CAPTION, "heart attack club"), ("song on spotify nvrbdgn! #hoodtrap", "song on spotify nvrbdgn!"),
                        ("drop or nah? @PANDEMXNIUM #club", "drop or nah?"), ("#fyp #viral", ""), (None, ""),
                        ("me @ the club - https://x.co/1", "me @ the club")):
            self.assertEqual((CX.tt_title(s), E._tt_title(s)), (want, want), s)

    def test_flag_off_neither_accepts_nor_loads(self):
        with swap(CX, TT_ON=False):
            self.assertFalse(CX.audio_url_ok(TT))
            self.assertIsNone(CX._clean_entry({"url": IG, "right_url": TT}))
        with swap(E, TT_RIGHT_ON=False):
            self.assertFalse(E._is_tt(TT))

    def test_off_unless_switched_on_and_a_saved_one_is_never_dropped(self):
        """no CRATE_CORR_TIKTOK in the environment = off; an `add` typed without it leaves the TikTok entries in the file"""
        env = {k: v for k, v in os.environ.items() if k != "CRATE_CORR_TIKTOK"}
        env["ADDIFY_CORRECTIONS"] = f = os.path.join(TMP, "off.json")
        with open(f, "w") as h:
            json.dump([{"url": IG, "right_url": TT}], h)
        run = lambda *a: subprocess.run([sys.executable, os.path.join(HERE, "corrections.py")] + list(a), env=env, capture_output=True, text=True)
        x = run("add", "https://www.instagram.com/reel/AAAAAAAAAAA/", TT)
        self.assertEqual(x.returncode, 65)
        self.assertIn("CRATE_CORR_TIKTOK=1", x.stdout)
        x = run("add", "https://www.instagram.com/reel/AAAAAAAAAAA/", "https://soundcloud.com/a/b", "--title", "b")
        self.assertEqual(x.returncode, 0, x.stdout + x.stderr)
        with open(f) as h:
            self.assertEqual(sorted(e["right_url"] for e in json.load(h)), sorted([TT, "https://soundcloud.com/a/b"]))

    def test_the_clip_itself_is_no_correction(self):
        self.assertIsNone(CX._clean_entry({"url": TT, "right_url": TT}))
        self.assertIsNone(CX._clean_entry({"url": "https://vt.tiktok.com/ZSabc/", "aliases": [TT], "right_url": TT}))
        self.assertIsNotNone(CX._clean_entry({"url": "https://www.tiktok.com/@b/video/7700000000000000001", "right_url": TT}))
        self.assertIsNone(CX.owner_pick({"kind": "correction", "verdict": "pick", "url": TT, "pick_url": TT}, "roham"))

    def test_a_speed_is_a_number_in_range(self):
        for v, want in ((1.193, 1.193), ("0.8", 0.8), (None, None), ("", None), (0, None), (9, None), ("x", None)):
            self.assertEqual(CX.stated_speed({"speed": v}), want, v)
        self.assertIsNone(CX.stated_speed({}))

    def test_every_other_entry_loads_as_before(self):
        e = {"url": IG, "right_url": SC, "right_title": "t", "at": 12.0, "last_check": {"ok": True}}
        self.assertEqual(CX._clean_entry(e), e)


class Add(unittest.TestCase):
    def setUp(self):
        self.p = swap(CX, _tiktok_facts=lambda t, timeout=12: {"by": "neverbadagain", "title": "heart attack club"},
                      _first_hop=lambda u, timeout=6: None)
        self.p.__enter__()
        CX._write_entries([], CX.PATH)

    def tearDown(self):
        self.p.__exit__()

    def add(self, *a):
        rc, out = quiet(CX.cmd_add, list(a))
        return rc, out, CX.read_entries()

    def test_video(self):
        rc, _, e = self.add(IG, TT + "?x=1", "--title", "heart attack club", "--song", "Heart Attack", "--speed", "1.193x")
        self.assertEqual((rc, len(e)), (0, 1))
        self.assertEqual({k: e[0].get(k) for k in ("right_url", "right_title", "right_title_from", "right_by", "speed")},
                         {"right_url": TT, "right_title": "heart attack club", "right_title_from": "given",
                          "right_by": "neverbadagain", "speed": 1.193})

    def test_the_caption_names_it_and_the_link_gets_its_owner(self):
        _, _, e = self.add(IG, "https://www.tiktok.com/@/video/" + VID)
        self.assertEqual((e[0]["right_url"], e[0]["right_title"], e[0]["right_title_from"]), (TT, "heart attack club", "caption"))
        self.assertNotIn("speed", e[0])

    def test_share_links_open_first(self):
        for loc, want in ((TT + "?_r=1", TT), (TTS + "?_t=1", TTS)):
            with swap(CX, _first_hop=lambda u, timeout=6, loc=loc: loc):
                rc, _, e = self.add(IG, "https://vt.tiktok.com/ZSxxxxxxx/", "--title", "t")
            self.assertEqual((rc, e[0]["right_url"]), (0, want))

    def test_refusals_write_nothing(self):
        with swap(CX, _tiktok_facts=lambda t, timeout=12: {"gone": "item doesn't exist"}):
            self.assertEqual(self.add(IG, TT)[0::2], (65, []))
        self.assertEqual(self.add(TT, TT)[0::2], (65, []))
        self.assertEqual(self.add(IG, "https://vt.tiktok.com/ZSxxxxxxx/")[0::2], (65, []))
        self.assertEqual(self.add(IG, TT, "--speed", "fast")[0::2], (64, []))

    def test_tiktok_not_answering_still_saves(self):
        with swap(CX, _tiktok_facts=lambda t, timeout=12: {}):
            rc, out, e = self.add(IG, TT, "--title", "t")
        self.assertEqual((rc, e[0]["right_by"]), (0, "neverbadagain"))
        self.assertIn("could not be read now", out)

    def test_a_soundcloud_entry_is_written_as_before(self):
        _, _, e = self.add(IG, SC, "--title", "t")
        self.assertEqual(sorted(e[0]), ["added_at", "added_by", "evidence", "right_title", "right_title_from", "right_url", "url"])


class Cdn(http.server.BaseHTTPRequestHandler):
    files, gets = {}, []

    def do_GET(self):
        Cdn.gets.append((self.path, self.headers.get("Cookie") or ""))
        b = Cdn.files.get(self.path)
        self.send_response(200 if b else 403)
        self.send_header("Content-Length", str(len(b or b"")))
        self.end_headers()
        self.wfile.write(b or b"")

    def log_message(self, *a):
        pass


class Read(unittest.TestCase):
    """_dl_tt against a local file server standing in for TikTok's: 30 s of 440 Hz, then 10 s of silence."""
    @classmethod
    def setUpClass(cls):
        mp3 = os.path.join(TMP, "s.mp3")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=440:d=30", "-af", "apad=pad_dur=10",
                        "-b:a", "128k", mp3], check=True)
        with open(mp3, "rb") as f:
            cls.sound = f.read()
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Cdn)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_port

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        Cdn.files, Cdn.gets[:] = {"/snd": self.sound, "/vid": self.sound}, []
        E._TT_RIGHT.clear(), E._TT_COVERS.clear()
        self.asked = []
        real, base = urllib.request.Request, self.base
        # tt_right only takes https links: the stand-in host is swapped in as the request is built
        self.p = [swap(E, tt_page=self.page, _tikwm_api=self.tikwm),
                  swap(urllib.request, Request=lambda u, *a, **k: real(u.replace("https://cdn.test", base), *a, **k))]
        for p in self.p:
            p.__enter__()
        self.answer, self.wm = dict(self.PAGE), None
        self.d = tempfile.mkdtemp(dir=TMP)
        self.dst = os.path.join(self.d, "c0.wav")

    def tearDown(self):
        for p in self.p:
            p.__exit__()

    PAGE = {"status": 0, "msg": "", "playUrl": "https://cdn.test/snd", "video_url": "https://cdn.test/vid", "cookie": "tt=1",
            "is_original": True, "music_id": SND, "desc": CAPTION, "creator": "neverbadagain", "plays": 222500, "sound_title": "original sound",
            "sound_author": "neverbadagain", "cover": "https://p16-common-sign.tiktokcdn.com/a.image?x-expires=%d&s=1" % (time.time() + 90000)}

    def page(self, vid, tries=None, timeout=12):
        self.asked.append(("page", vid))
        return dict(self.answer) if self.answer else None

    def tikwm(self, url, force=False):
        self.asked.append(("tikwm", url))
        return self.wm

    def loud(self, path):
        x = E._verify._decode(path, 60)
        return round(float(E.duration_of(path)), 1), float(abs(x[: 22050]).mean()) > 0.01

    def test_head_and_sections(self):
        self.assertEqual(E.dl_clip(TT, self.dst), self.dst)
        self.assertEqual(self.loud(self.dst), (20.0, True))
        self.assertEqual(E.dl_section(TT, self.dst, 31.0), self.dst)         # past the tone: silence, and what is left of it
        d, on = self.loud(self.dst)
        self.assertTrue(8.5 <= d <= 9.3 and not on, (d, on))
        self.assertEqual({g[0] for g in Cdn.gets}, {"/snd"})
        self.assertIsNone(E.dl_section(TT, self.dst, 36.0))                  # 4 s left: no reading (the video is asked
        self.assertEqual(Cdn.gets[-1][0], "/vid")                            # too, a long post's sound can be cut short)
        self.assertEqual(os.listdir(self.d), [])                             # RETENTION: nothing kept
        self.assertEqual(self.asked, [("page", VID)])                        # one ask for all three reads

    def test_a_licensed_sound_reads_the_video_itself(self):
        self.answer["is_original"] = False
        self.assertTrue(E.dl_clip(TT, self.dst))
        self.assertEqual(Cdn.gets, [("/vid", "tt=1")])

    def test_the_other_link_when_one_is_refused(self):
        Cdn.files.pop("/snd")
        self.assertTrue(E.dl_clip(TT, self.dst))
        self.assertEqual([g[0] for g in Cdn.gets], ["/snd", "/vid"])

    def test_tikwm_when_the_page_says_nothing(self):
        self.answer = None
        self.wm = {"code": 0, "data": {"music": "https://cdn.test/snd", "play": "https://cdn.test/vid", "title": CAPTION,
                                       "music_info": {"title": "original sound - neverbadagain"}, "play_count": 5,
                                       "author": {"unique_id": "neverbadagain"}}}
        self.assertTrue(E.dl_clip(TT, self.dst))
        self.assertEqual([a[0] for a in self.asked], ["page", "tikwm"])

    def test_tiktok_refusing_is_a_failed_download_asked_once(self):
        self.answer = None
        t = time.time()
        for _ in range(4):
            self.assertIsNone(E.dl_clip(TT, self.dst))
        self.assertLess(time.time() - t, 2.0)
        self.assertEqual([a[0] for a in self.asked], ["page", "tikwm"])
        self.assertEqual(os.listdir(self.d), [])

    def verdict(self, c, gone=None):
        """the hunt's own download and score pass on correction rows `c`, then the correction rule on what the hunt hands over"""
        clip = os.path.join(self.d, "clip.wav")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=d=20:c=pink:a=0.4:s=1", clip], check=True)
        E._download_and_score(c, clip, self.d, 0, 1, clip_ctx=E._verify.prepare_clip(clip, 20))
        self.assertIsInstance(c[0].get("core"), float)                       # a failed download writes a 0.0 like any score
        r = CX.verify_pick(c[0]["url"], [], [x for x in c if x["core"] >= E.CORE_KEEP], E.corr_rows(c), E.CORE_KEEP, None, None, None, gone=gone)
        self.assertIsNone(r[0])
        return r[2], r[3]

    def test_a_refused_tiktok_was_never_scored(self):
        """reel01 in a lab scan with TikTok not answering: 0.000 is no score, so nothing is saved and the next scan tries again"""
        self.answer = None
        self.assertEqual(self.verdict(rows(), gone=lambda u: False), ("never scored (its download failed)", True))
        self.assertEqual(self.verdict(rows(at=12.0)), ("never scored (its download failed)", True))
        why, again = self.verdict(rows(), gone=lambda u: True)               # TikTok says the post is gone: no later scan does better
        self.assertEqual((why, again), ("the upload's page is gone (404/410)", False))

    def test_a_tiktok_that_answers_is_scored(self):
        why, again = self.verdict(rows())
        self.assertTrue(why.startswith("did not verify against the clip") and not again, why)

    def test_the_first_20_s_alone_are_no_score_for_a_later_place(self):
        real = E.dl_section, E.dl_clip
        for sec, whole, want in ((None, None, True), (None, real[1], False), (real[0], real[1], False)):
            E._TT_RIGHT.clear()
            with swap(E, dl_section=sec or (lambda *a, **k: None),
                      dl_clip=lambda u, dst, seconds=20, **k: (real[1] if seconds == 20 else whole or (lambda *a, **k: None))(u, dst, seconds=seconds, **k)):
                self.assertEqual(self.verdict(rows(at=12.0))[1], want, (sec, whole))

    def test_soundcloud_and_youtube_follow_their_own_switch(self):
        self.assertFalse(E.CORR_UNREAD)                                      # off unless CRATE_CORR_UNREAD says so
        for u in (SC, "https://www.youtube.com/watch?v=dQw4w9WgXcQ"):
            with swap(E, dl_clip=lambda *a, **k: None):
                self.assertEqual(self.verdict(rows(u=u)), ("did not verify against the clip (core 0.000)", False))
                with swap(E, CORR_UNREAD=True):
                    self.assertEqual(self.verdict(rows(u=u)), ("never scored (its download failed)", True))
                    c = [dict(rows(u=u)[0], correction=None)]                # a search result is no correction
                    E._download_and_score(c, "none.wav", self.d, 0, 1)
                    self.assertNotIn("unread", c[0])

    def test_links_that_stopped_serving_are_asked_for_again(self):
        Cdn.files.clear()
        self.assertIsNone(E.dl_clip(TT, self.dst))
        Cdn.files["/snd"] = self.sound
        self.assertTrue(E.dl_clip(TT, self.dst))
        self.assertEqual(len(self.asked), 2)

    def test_gone_or_private_is_dead_and_a_region_refusal_is_not(self):
        self.answer = {"status": 10204, "msg": "item doesn't exist"}
        self.assertTrue(S._url_is_dead(TT) and S._source_is_dead(TT))
        self.assertIsNone(E.dl_clip(TT, self.dst))
        E._TT_RIGHT.clear()
        self.answer = {"status": 10204, "msg": "status_deleted_by_region"[:6]}
        self.assertFalse(S._url_is_dead(TT))

    def test_a_sound_link(self):
        with swap(E, sound_page=lambda mid, stop=None: {"embedInfo": {"artist": "neverbadagain", "coverUrl": self.PAGE["cover"]},
                                                       "videoList": [{"id": "7700000000000000001"}, {"id": VID}]}):
            self.answer["music_id"] = "1"
            self.assertIsNone(E.dl_clip(TTS, self.dst))                       # videos of another sound never stand in
            E._TT_RIGHT.clear()
            self.answer["music_id"] = SND
            self.assertTrue(E.dl_clip(TTS, self.dst))
            self.assertEqual(E._meta(TTS), (0, "", "neverbadagain", None))

    def test_the_row(self):
        c = rows()[0]
        self.assertEqual({k: c.get(k) for k in ("source", "title", "uploader", "correction", "url")},
                         {"source": "tiktok", "title": "heart attack club", "uploader": "neverbadagain", "correction": True, "url": TT})
        self.answer["desc"] = "should i drop this? #hoodtrap"
        c = E._comment_meta(rows())[0]
        self.assertEqual((c["title"], c["uploader"], c["plays"]), ("heart attack club", "neverbadagain", 222500))
        c = E._comment_meta(rows(title=""))[0]                               # saved with no title: the caption's words
        self.assertEqual(c["title"], "should i drop this?")
        self.assertFalse(E._late_url_ok(c))

    def test_scored_like_any_upload_with_its_position(self):
        seen = []
        real = E.dl_section
        with swap(E, dl_section=lambda *a, **k: (seen.append(a[2]), real(*a, **k))[1]):
            clip = os.path.join(self.d, "clip.wav")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=d=20:c=pink:a=0.4:s=1", clip], check=True)
            c = rows(at=12.0)
            E._download_and_score(c, clip, self.d, 0, 1, clip_ctx=E._verify.prepare_clip(clip, 20))
        self.assertEqual(seen[0], 12.0)
        self.assertIsInstance(c[0].get("core"), float)
        self.assertLess(c[0]["core"], E.CORE_EDIT)                           # a tone is not that noise: not a match

    def test_a_head_that_proves_nothing_is_read_at_its_place(self):
        """core 1.000 with a print of 0.55 is refused by the server (_corr_unproven): the place the owner named is read then."""
        clip, took = os.path.join(self.d, "clip.wav"), []
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=d=20:c=pink:a=0.4:s=1", clip], check=True)
        head = dict(E._verify.verify(clip, clip), core=1.0, fp=0.55)
        def go(at_place, h=head, u=TT):
            del took[:]
            def dl(url, dst, start, *a, **k):
                took.append(start); shutil.copy(clip, dst); return dst
            def ver(a, b, **k): return dict(at_place(took[-1]) if "_at" in os.path.basename(b) else h)
            c = rows(u=u, at=12.0)
            with swap(E, dl_section=dl, dl_clip=lambda url, dst, *a, **k: shutil.copy(clip, dst)), swap(E._verify, verify=ver):
                E._download_and_score(c, clip, self.d, 0, 1, clip_ctx=None)
            return c[0]
        c = go(lambda t: dict(head, fp=0.94))
        self.assertEqual((took, c["fp"], c["core"], c["seek_at"]), ([12.0], 0.94, 1.0, 12.0))
        self.assertIsNone(S._corr_unproven(c))
        c = go(lambda t: dict(head, fp=0.94 if t == 15.0 else 0.5))          # a few seconds off is still found
        self.assertEqual((took, c["fp"], c["seek_at"]), ([12.0, 9.0, 15.0], 0.94, 15.0))
        c = go(lambda t: dict(head, fp=0.5))                                 # nothing better there: the head stands, refused as before
        self.assertEqual((len(took), c["fp"], c.get("seek_at")), (5, 0.55, None))
        self.assertTrue(S._corr_unproven(c))
        go(lambda t: dict(head, fp=0.94), h=dict(head, fp=0.9))              # a head that proves it is all it takes
        self.assertEqual(took, [])
        go(lambda t: dict(head, fp=0.94), u=SC)                              # any other upload goes by its core alone
        self.assertEqual(took, [])

    def test_the_cover_is_the_link_of_the_day(self):
        self.assertEqual(E.tt_right_cover(TT), self.PAGE["cover"])
        E._TT_RIGHT.clear()
        self.answer = None
        self.assertEqual(E.tt_right_cover(TT), self.PAGE["cover"])           # kept, not asked again
        E._TT_COVERS.clear()
        self.assertEqual(E.tt_right_cover(TT), "")
        n = len(self.asked)
        self.assertEqual((E.tt_right_cover(TT), len(self.asked)), ("", n))   # nor asked again at once after a refusal
        E._TT_RIGHT.clear(), E._TT_COVERS.clear()
        self.answer = dict(self.PAGE, cover="https://evil.io/x.jpg")
        self.assertEqual(E.tt_right_cover(TT), "")                           # only TikTok's own image host

    def test_the_cover_route(self):
        CX._write_entries([{"url": IG, "right_url": TT}, {"url": "https://www.instagram.com/reel/Dzzzzzzzzzz/", "right_url": SC}], CX.PATH)
        S.CORR.poll(force=True)
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), S.H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        class No(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        op = urllib.request.build_opener(No)

        def get(path):
            try:
                op.open("http://127.0.0.1:%d%s" % (srv.server_port, path), timeout=10)
            except urllib.error.HTTPError as e:
                return e.code, e.headers.get("Location")
        try:
            self.assertEqual(get("/ttcover/video-%s.jpg" % VID), (302, self.PAGE["cover"]))
            for p in ("/ttcover/video-7700000000000000001.jpg", "/ttcover/music-%s.jpg" % VID, "/ttcover/../corrections.json", "/ttcover/"):
                self.assertEqual(get(p), (404, None), p)
        finally:
            srv.shutdown()
            srv.server_close()


class Crown(unittest.TestCase):
    C = {"url": TT, "title": "heart attack club", "uploader": "neverbadagain", "source": "tiktok", "core": 1.0, "fp": 0.906,
         "vspeed": 1.1991, "speed_conf": 0.819, "vspeed_locked": None}

    def said(self, corr, **c):
        return S._corr_said_speed(corr, dict(self.C, **c))

    def test_the_gate_still_refuses_without_a_saved_speed(self):
        self.assertIn("different edit", S._crown_tempo_mismatch(self.C)[0])
        self.assertIsNone(self.said({}))
        self.assertIsNone(self.said({"right_url": TT}))

    def test_a_saved_speed_counts_only_when_the_reading_agrees(self):
        self.assertEqual(self.said({"speed": 1.193}), 1.193)
        for bad in (1.30, 1.10, 0.83):
            self.assertIsNone(self.said({"speed": bad}), bad)
        self.assertIsNone(self.said({"speed": 1.193}, vspeed=1.0))           # this clip plays it as posted
        self.assertIsNone(self.said({"speed": 1.193}, speed_conf=0.04))      # verify() read no speed
        self.assertIsNone(self.said({"speed": 1.193}, vspeed_locked=1.0))    # the better reading disagrees
        self.assertIsNone(self.said({"speed": 1.01}, vspeed=1.01))           # as posted is the ordinary road

    def test_another_post_by_the_same_maker_is_not_proven(self):
        """The test box's own control on reel16: post 7708141474071792914 read core 0.686, fp 0.502 at 1.2106x."""
        self.assertIsNone(self.said({"speed": 1.193}, core=0.686, fp=0.502, vspeed=1.2106))
        self.assertIsNone(self.said({"speed": 1.193}, core=1.0, fp=0.69))    # a full core alone proves nothing
        self.assertIn("fingerprint 0.502", S._corr_unproven(dict(self.C, core=0.686, fp=0.502)))
        self.assertIsNone(S._corr_unproven(self.C))
        with open(os.path.join(HERE, "server.py"), encoding="utf-8") as f:
            src = f.read()
        g = src[src.index("def _cgate(c):"):][:1900]                         # a TikTok meets the proof before any other gate
        self.assertLess(g.index("_corr_unproven(c)"), g.index("_crown_tempo_mismatch(c"))

    def test_the_closest_card_and_the_notification_name_it(self):
        r = {"result": "found", "base_song": "Heart Attack", "base_artist": "Demi Lovato", "url": IG,
             "exact": S._cand_row(self.C), "crown_is_source": True, "crown_is_edit": True}
        r["candidates"] = [r["exact"]]
        S._closest_pick(r)
        self.assertEqual((r["closest"]["kind"], r["closest"]["url"]), ("crown", TT))
        self.assertEqual(PUSH.message(r), "Found the exact edit: heart attack club")
        r2 = dict(r, crown_is_edit=None)                                     # any other source crown: as before
        S._closest_pick(r2)
        self.assertNotEqual(r2["closest"]["kind"], "crown")

    def test_the_cover_address_does_not_run_out(self):
        self.assertEqual(S._cand_row(self.C)["art"], "%s/ttcover/video-%s.jpg" % (SL.BASE, VID))
        self.assertIsNone(S._cand_art({"url": SC}))

    def test_song_links_follow_the_saved_song(self):
        res = {"base_song": "Heart Attack", "base_artist": "Demi Lovato", "links": [{"kind": "apple", "exact": True, "url": "old"}],
               "preview_url": "old", "art": "old", "shazam": "old"}
        new = {"links": [{"kind": "apple", "exact": True, "url": "new"}], "preview": "p", "art": "a"}
        with swap(S.L, official_links=lambda s, a=None: dict(new, asked=(s, a))):
            same = dict(res)
            S._corr_song_links(same, ("Heart Attack", "Demi Lovato"))
            self.assertEqual(same, res)                                      # Shazam named the same song: untouched
            S._corr_song_links(same, ("Heart Attack", "luvletter"))          # its name, by someone else
            self.assertEqual(same["links"][0]["url"], "new")
            S._corr_song_links(res, ("I Felt Love", "x"))
            self.assertEqual((res["links"][0]["url"], res["preview_url"], res["art"], "shazam" in res), ("new", "p", "a", False))
        with swap(S.L, official_links=lambda s, a=None: 1 / 0):              # the look-up failed: never the other song's
            res["exact"] = {"art": "cover"}
            S._corr_song_links(res, ("I Felt Love", "x"))
        self.assertEqual((res["links"], res["preview_url"], res["art"]), ([], None, "cover"))


class Saved(TS.Hunt):
    """all of _phase2 on a made-up shelf: what a scan writes down for the next ones"""

    def scan(self, u=TT, gone=False, **row):
        kept, wrote = [TS.row("I Felt Love (slowed)", fp=.52, core=.1)], []
        note = lambda name: lambda *a, **k: wrote.append(name)

        async def find(*a, **k):
            return {"ranked": kept, "decisive": False, "ref_paths": [], "tmp": None, "corr_rows": [dict({"url": u, "core": 0.0, "editmatch": False}, **row)]}
        E.find_edit, st = find, tempfile.mkdtemp(prefix="sv_", dir=TMP)
        ctx = {"src": {"audio": os.path.join(st, "none.wav"), "tmp": st, "handle": None}, "fp": {"songs": [], "k": 1}, "key": "sv", "t0": time.time(),
               "res": {"result": "found", "speed": "as posted", "base_song": "I Felt Love", "base_artist": "x"}, "url": IG, "base_title": "I Felt Love",
               "base_artist": "x", "edit_label": "as posted", "mdir": None, "hint_texts": [], "shazam_reliable": True,
               "correction": {"url": IG, "right_url": u, "right_title": "heart attack club"}}
        with swap(S, _cache_put=note("reel"), _sound_cache_put=note("sound"), _vid_put=note("video"), _url_is_dead=lambda x: gone), \
                swap(S.CORR, note_check=note("correction")):
            S._phase2(ctx)
        self.assertIsNone(ctx["res"].get("exact"))
        self.assertFalse(ctx["res"]["correction"]["ok"])
        return sorted(wrote), ctx["res"]["correction"]["why"]

    def test_a_refused_download_saves_nothing(self):
        every = ["correction", "reel", "sound", "video"]
        for u in (TT, SC):
            self.assertEqual(self.scan(u, unread=True), ([], "never scored (its download failed)"))
            self.assertEqual(self.scan(u, unread=True, gone=True), (every, "the upload's page is gone (404/410)"))
            self.assertEqual(self.scan(u, core=.31), (every, "did not verify against the clip (core 0.310)"))
        self.assertEqual(self.scan(SC), (every, "did not verify against the clip (core 0.000)"))        # as today without the mark


for _n in [x for x in dir(TS.Hunt) if x.startswith("test_")]:
    setattr(Saved, _n, None)


class Share(unittest.TestCase):
    def test_the_friends_page_opens_tiktok(self):
        r = SL.create({"title": "heart attack club", "by": "Demi Lovato", "kind": "source", "link": TT, "art": "https://addify.app/ttcover/video-1.jpg"})
        h = SL.page(SL.get(r["id"], count=False))
        self.assertIn('href="%s"' % TT, h)
        self.assertIn("Open on TikTok", h)
        self.assertNotIn("<iframe", h.split("<script")[0])
        self.assertEqual(SL.embed(TT), ("", 0))

    def test_only_a_post_or_a_sound(self):
        for u in (TT, TTS):
            self.assertEqual(SL.clean_link(u), u)
        for u in NOT_LINKS + ["https://www.tiktok.com/", TT + "?x=1"]:
            self.assertEqual(SL.clean_link(u), "", u)


if __name__ == "__main__":
    unittest.main()
