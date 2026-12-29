#!/usr/bin/env python3
"""Offline tests for PHONE FETCH (phone_fetch.py, CRATE_PHONE_FETCH): the scanning phone reads the
public Instagram reel and hands the server the CDN video link plus the music and caption fields.
No network, no Shazam, no HTTP server. Run: /usr/bin/python3 engine/test_phone_fetch.py

Covers: what the server accepts from a phone (CDN host, shortcode, media id, capped text), the
slot (bind, POST, wait, timeout, first answer stands, flag off = nothing), ig.get_reel asking the
phone after its cache and never caching the phone's answer, crate_engine downloading the phone's
link and falling back to its own read, and server.py keeping a phone-fetched answer out of every
shared store."""
import json, os, sys, tempfile, threading, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="pfetch.")
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "CRATE_PERSIST_CACHE": "0", "PORT": "8991", "ADDIFY_X_ALERT": "0",
                   "CRATE_TIMING": os.path.join(TMP, "tlog.jsonl")})
os.environ.pop("CRATE_PHONE_FETCH", None)
sys.path.insert(0, HERE)
import ig                      # noqa: E402
import phone_fetch as PF       # noqa: E402

CODE = "Dg5V6EoIgvx"
MID = str(ig.shortcode_to_mediaid(CODE))          # 4051365689471142897
URL = "https://www.instagram.com/reel/%s/" % CODE
VID = ("https://scontent-yyz1-1.cdninstagram.com/o1/v/t2/f2/m86/AQM.mp4"
       "?efg=x&_nc_ht=scontent-yyz1-1.cdninstagram.com&oe=%X&_nc_sid=5e9851" % int(time.time() + 86400))
THUMB = "https://scontent-yyz1-1.cdninstagram.com/v/t51/t.jpg"


def sm(**kw):
    d = {"id": MID, "shortcode": CODE, "video_url": VID, "display_url": THUMB,
         "owner": {"username": "sean.wd"},
         "clips_music_attribution_info": {"artist_name": "sean.wd", "song_name": "Original audio",
                                          "uses_original_audio": True},
         "edge_media_to_caption": {"edges": [{"node": {"text": "cap"}}]}}
    d.update(kw)
    return d


def pi(**kw):
    d = {"pk": MID, "id": MID + "_123", "code": CODE, "user": {"username": "sean.wd"},
         "video_versions": [{"url": VID}],
         "image_versions2": {"candidates": [{"url": THUMB}]}, "caption": {"text": "gql cap"}}
    d.update(kw)
    return d


def ans(**kw):
    d = {"v": 1, "ok": True, "code": CODE, "via": "embed", "sm": sm()}
    d.update(kw)
    return d


class Rows(object):
    def __init__(self):
        self.rows = []

    def __call__(self, stage, secs, **kw):
        self.rows.append(dict(kw, stage=stage, secs=secs))


class On(unittest.TestCase):
    def setUp(self):
        self.saved = (PF.ON, PF.WAIT_S)
        PF.ON, PF.WAIT_S = True, 0.3
        PF._SLOTS.clear()

    def tearDown(self):
        PF.ON, PF.WAIT_S = self.saved
        PF._SLOTS.clear()


class CdnHost(unittest.TestCase):
    def test_instagram_cdn_hosts_pass(self):
        for u in (VID, "https://instagram.fyvr4-1.fna.fbcdn.net/v/t50/x.mp4?oe=1",
                  "https://scontent.cdninstagram.com/v.mp4",
                  "https://scontent-lax3-2.cdninstagram.com:443/v.mp4"):
            self.assertEqual(PF.cdn_ok(u), u, u)

    def test_everything_else_fails(self):
        for u in ("http://scontent.cdninstagram.com/v.mp4",             # not https
                  "https://cdninstagram.com/v.mp4",                     # bare apex
                  "https://scontent.cdninstagram.com.evil.io/v.mp4",    # look-alike
                  "https://evilcdninstagram.com/v.mp4",
                  "https://user:pw@scontent.cdninstagram.com/v.mp4",    # userinfo
                  "https://scontent.cdninstagram.com:8443/v.mp4",       # odd port
                  "https://www.instagram.com/reel/X/",                  # not the CDN
                  "https://169.254.169.254/latest/meta-data",
                  "file:///etc/passwd", "", None, 42, "https://x.fbcdn.net/" + "a" * 5000):
            self.assertIsNone(PF.cdn_ok(u), u)


class Checks(unittest.TestCase):
    def test_embed_answer_maps_like_the_server_read(self):
        r, why = PF.reel_from(CODE, ans())
        self.assertIsNone(why)
        self.assertEqual(r["video_url"], VID)
        self.assertEqual(r["via"], "phone_embed")
        self.assertTrue(r["phone"])
        self.assertEqual(r["owner"], "sean.wd")
        self.assertEqual(r["caption"], "cap")
        self.assertEqual(r["music"]["title"], "Original audio")
        self.assertTrue(r["music"]["is_original"])
        self.assertEqual(r["thumbnail"], THUMB)
        # the same fields ig._embed_reel gives the server's own read of the same page
        own = ig._embed_reel(CODE, {"sm": sm()}, fetched=True)
        for k in ("video_url", "owner", "caption", "thumbnail", "media_id"):
            self.assertEqual(r[k], own[k], k)
        self.assertEqual(r["music"]["artist"], own["music"]["artist"])

    def test_graphql_answer_when_the_embed_withheld_the_video(self):
        blocked = sm()
        blocked.pop("video_url")
        r, why = PF.reel_from(CODE, ans(via="graphql", sm=blocked, pi=pi()))
        self.assertIsNone(why)
        self.assertEqual(r["via"], "phone_graphql")
        self.assertEqual(r["video_url"], VID)
        self.assertEqual(r["caption"], "cap")              # the embed's caption wins, as in ig.py
        r2, _ = PF.reel_from(CODE, {"v": 1, "ok": True, "code": CODE, "pi": pi()})
        self.assertEqual(r2["caption"], "gql cap")
        self.assertEqual(r2["music"]["title"], "Original audio")

    def test_another_reel_is_refused(self):
        self.assertEqual(PF.reel_from("DehTIa-Igz4", ans())[1], "code_mismatch")
        self.assertEqual(PF.reel_from(CODE, ans(code="DehTIa-Igz4"))[1], "code_mismatch")
        self.assertEqual(PF.reel_from(CODE, ans(sm=sm(id="4008569284935683320")))[1],
                         "media_mismatch")
        self.assertEqual(PF.reel_from(CODE, ans(sm=sm(shortcode="DehTIa-Igz4")))[1],
                         "media_mismatch")
        self.assertEqual(PF.reel_from(CODE, {"v": 1, "ok": True, "code": CODE,
                                             "pi": pi(pk="4008569284935683320", id=None)})[1],
                         "media_mismatch")
        self.assertEqual(PF.reel_from(CODE, {"v": 1, "ok": True, "code": CODE,
                                             "pi": pi(code="DehTIa-Igz4")})[1], "media_mismatch")

    def test_a_private_link_is_never_taken_from_a_phone(self):
        long_code = CODE + "x" * 28
        self.assertEqual(PF.reel_from(long_code, ans(code=long_code))[1], "code_mismatch")

    def test_a_link_off_the_cdn_is_refused(self):
        self.assertEqual(PF.reel_from(CODE, ans(sm=sm(video_url="https://evil.example/v.mp4")))[1],
                         "not_cdn")
        self.assertEqual(PF.reel_from(CODE, {"v": 1, "ok": True, "code": CODE, "pi": pi(
            video_versions=[{"url": "http://scontent.cdninstagram.com/v.mp4"}])})[1], "not_cdn")

    def test_phone_refusals_and_junk(self):
        self.assertEqual(PF.reel_from(CODE, {"v": 1, "ok": False, "code": CODE, "why": "http 429"})[1],
                         "phone:http 429")
        self.assertEqual(PF.reel_from(CODE, None)[1], "no_answer")
        self.assertEqual(PF.reel_from(CODE, "x")[1], "no_answer")
        self.assertEqual(PF.reel_from(CODE, {"v": 1, "ok": True, "code": CODE})[1], "no_video")
        self.assertEqual(PF.reel_from(CODE, {"v": 1, "ok": True, "code": CODE, "sm": {}})[1],
                         "no_video")
        photos = pi(video_versions=[], carousel_media=[{"has_audio": False,
                                                         "video_versions": [{"url": VID}]}])
        self.assertEqual(PF.reel_from(CODE, {"v": 1, "ok": True, "code": CODE, "pi": photos})[1],
                         "phone:photo")
        r, why = PF.reel_from(CODE, ans(sm=["not", "a", "dict"], pi=7))
        self.assertEqual(why, "no_video")

    def test_text_is_capped_and_links_and_names_cleaned(self):
        r, _ = PF.reel_from(CODE, ans(sm=sm(
            display_url="https://evil.example/t.jpg", owner={"username": "<script>"},
            edge_media_to_caption={"edges": [{"node": {"text": "c" * 500}}]},
            clips_music_attribution_info={"song_name": "s" * 900, "artist_name": "a" * 900,
                                          "audio_id": 12345}), audio_url="https://evil/a.m4a"))
        self.assertIsNone(r["thumbnail"])
        self.assertIsNone(r["owner"])
        self.assertEqual(len(r["caption"]), 120)
        self.assertEqual(len(r["music"]["title"]), 200)
        self.assertEqual(len(r["music"]["artist"]), 200)
        self.assertEqual(r["music"]["id"], "12345")
        self.assertNotIn("audio_url", r)

    def test_withheld_music_stays_unknown(self):
        r, _ = PF.reel_from(CODE, ans(sm=sm(clips_music_attribution_info=None)))
        self.assertTrue(r["music"]["withheld"])
        self.assertFalse(r["music"]["is_original"])


class Off(unittest.TestCase):
    def test_flag_off_binds_nothing_and_post_is_404(self):
        saved = PF.ON
        PF.ON = False
        try:
            self.assertIsNone(PF.bind("p" + "a" * 32))
            self.assertIsNone(PF.phone_for(None))
            self.assertEqual(PF.http_post({"pf": ["p" + "a" * 32]}, b"{}")[0], 404)
        finally:
            PF.ON = saved

    def test_default_is_off(self):
        self.assertFalse(PF._flag("CRATE_PHONE_FETCH", False))


class Slots(On):
    PFID = "p" + "0123456789abcdef" * 2

    def test_bad_ids_bind_nothing(self):
        for x in ("", "x", "p" + "a" * 31, "p" + "A" * 32, "k" + "a" * 32, "p" + "a" * 32 + "/"):
            self.assertIsNone(PF.bind(x), x)
        self.assertIsNotNone(PF.bind(self.PFID))

    def test_post_checks(self):
        self.assertEqual(PF.http_post({"pf": ["bad"]}, b"{}")[0], 400)
        self.assertEqual(PF.http_post({"pf": [self.PFID]}, b"")[0], 400)
        self.assertEqual(PF.http_post({"pf": [self.PFID]}, b"x" * (PF.MAX_BODY + 1))[0], 400)
        self.assertEqual(PF.http_post({"pf": [self.PFID]}, b"{nope")[0], 400)
        self.assertEqual(PF.http_post({"pf": [self.PFID]}, b"[1,2]")[0], 400)
        self.assertEqual(PF.http_post({"pf": [self.PFID]}, json.dumps(ans()).encode()),
                         (200, {"ok": True}))

    def test_answer_before_base_is_used_at_once(self):
        PF.http_post({"pf": [self.PFID]}, json.dumps(ans()).encode())
        slot = PF.bind(self.PFID)
        t = time.time()
        r, why = PF.phone_for(slot)(CODE)
        self.assertLess(time.time() - t, 0.1)
        self.assertEqual(r["video_url"], VID)
        self.assertTrue(slot.used)

    def test_answer_after_base_wakes_the_wait(self):
        slot = PF.bind(self.PFID)
        PF.WAIT_S = 3.0
        threading.Timer(0.15, lambda: PF.http_post({"pf": [self.PFID]},
                                                    json.dumps(ans()).encode())).start()
        t = time.time()
        r, why = slot.reel(CODE)
        self.assertTrue(0.1 < time.time() - t < 1.5)
        self.assertIsNone(why)

    def test_no_answer_times_out(self):
        slot = PF.bind(self.PFID)
        t = time.time()
        r, why = slot.reel(CODE)
        self.assertIsNone(r)
        self.assertEqual(why, "timeout")
        self.assertLess(time.time() - t, 1.0)

    def test_the_first_answer_stands(self):
        PF.http_post({"pf": [self.PFID]}, json.dumps(ans()).encode())
        PF.http_post({"pf": [self.PFID]}, json.dumps(ans(sm=sm(video_url=VID + "&swap=1"))).encode())
        r, _ = PF.bind(self.PFID).reel(CODE)
        self.assertEqual(r["video_url"], VID)

    def test_slots_expire_and_are_bounded(self):
        saved = (PF.TTL, PF.MAX_SLOTS)
        try:
            PF.TTL, PF.MAX_SLOTS = 0.05, 8
            for i in range(20):
                PF.bind("p%032x" % i)
            self.assertLessEqual(len(PF._SLOTS), 8)
            time.sleep(0.08)
            PF.bind("p%032x" % 99)
            self.assertEqual(len(PF._SLOTS), 1)
        finally:
            PF.TTL, PF.MAX_SLOTS = saved


class GetReel(On):
    def setUp(self):
        On.setUp(self)
        self.saved_ig = (ig.fetch_reel, ig._tlog, ig.IG_CACHE_H, ig.IG_NEG_S, ig.IG_PATIENCE_S)
        ig._REEL_CACHE.clear()
        ig._NEG_CACHE.clear()
        self.rows = Rows()
        ig._tlog = self.rows
        ig.IG_CACHE_H, ig.IG_NEG_S, ig.IG_PATIENCE_S = 24, 600, 0
        self.server_reads = []

        def fake_fetch(url, **kw):
            self.server_reads.append(url)
            return {"code": CODE, "video_url": "https://scontent.cdninstagram.com/server.mp4?oe=%X"
                    % int(time.time() + 86400), "music": {"title": "Song"}}
        ig.fetch_reel = fake_fetch

    def tearDown(self):
        (ig.fetch_reel, ig._tlog, ig.IG_CACHE_H, ig.IG_NEG_S, ig.IG_PATIENCE_S) = self.saved_ig
        ig._REEL_CACHE.clear()
        ig._NEG_CACHE.clear()
        On.tearDown(self)

    def test_phone_answer_is_used_and_never_cached(self):
        slot = PF.bind("p" + "1" * 32)
        slot.put(ans())
        r = ig.get_reel(URL, phone=PF.phone_for(slot))
        self.assertEqual(r["video_url"], VID)
        self.assertTrue(r["phone"])
        self.assertEqual(self.server_reads, [])                 # the droplet's IP asked nothing
        self.assertEqual(ig._REEL_CACHE, {})                    # client input stays out
        route = [x for x in self.rows.rows if x["stage"] == "ig_route"]
        self.assertEqual(len(route), 1)
        self.assertEqual(route[0]["route"], "phone")
        self.assertEqual(route[0]["via"], "phone_embed")
        # the next scan with no phone reads it itself
        r2 = ig.get_reel(URL)
        self.assertNotIn("phone", r2)
        self.assertEqual(len(self.server_reads), 1)

    def test_phone_miss_falls_back_to_the_server_read(self):
        slot = PF.bind("p" + "2" * 32)
        slot.put({"v": 1, "ok": False, "code": CODE, "why": "http 429"})
        r = ig.get_reel(URL, phone=PF.phone_for(slot))
        self.assertNotIn("phone", r)
        self.assertEqual(len(self.server_reads), 1)
        miss = [x for x in self.rows.rows if x["stage"] == "ig_phone"]
        self.assertEqual(miss[0]["why"], "phone:http 429")
        self.assertFalse(miss[0]["ok"])

    def test_silent_phone_waits_only_the_short_timeout(self):
        slot = PF.bind("p" + "3" * 32)
        t = time.time()
        r = ig.get_reel(URL, phone=PF.phone_for(slot))
        self.assertLess(time.time() - t, PF.WAIT_S + 0.5)
        self.assertEqual(len(self.server_reads), 1)
        self.assertEqual([x["why"] for x in self.rows.rows if x["stage"] == "ig_phone"], ["timeout"])

    def test_a_cached_reel_never_waits_for_the_phone(self):
        ig.get_reel(URL)
        asked = []
        r = ig.get_reel(URL, phone=lambda code: asked.append(code) or (None, "x"))
        self.assertEqual(asked, [])
        self.assertEqual(len(self.server_reads), 1)

    def test_a_raising_phone_is_a_miss(self):
        def boom(code):
            raise ValueError("x")
        r = ig.get_reel(URL, phone=boom)
        self.assertEqual(len(self.server_reads), 1)
        self.assertEqual([x["why"] for x in self.rows.rows if x["stage"] == "ig_phone"],
                         ["error:ValueError"])


class Engine(On):
    """crate_engine's Instagram branch: the phone's link is downloaded by phone_fetch.download, a
    failed download means the server's own read; old callers (no phone) are unchanged."""

    @classmethod
    def setUpClass(cls):
        import crate_engine as E
        cls.E = E

    def setUp(self):
        On.setUp(self)
        E = self.E
        self.saved_e = (E.ig.get_reel, E.fetch, E.subprocess.run, PF.download, E.tlog)
        self.calls = []
        self.rows = Rows()
        E.tlog = self.rows

        def get_reel(url, phone=None):
            self.calls.append(("get_reel", phone is not None))
            if phone is not None:
                r, why = phone(CODE)
                if r:
                    return r
            return {"code": CODE, "video_url": "https://scontent.cdninstagram.com/server.mp4",
                    "music": {"title": "Song", "artist": "A"}, "owner": "srv", "caption": "c"}
        E.ig.get_reel = get_reel
        E.fetch = lambda url, binary=False, timeout=30: (self.calls.append(("fetch", url)) or b"mp4")
        E.subprocess.run = lambda *a, **kw: self.calls.append(("ffmpeg",))

    def tearDown(self):
        E = self.E
        (E.ig.get_reel, E.fetch, E.subprocess.run, PF.download, E.tlog) = self.saved_e
        On.tearDown(self)

    def _src(self, phone):
        tmp = tempfile.mkdtemp(dir=TMP)
        return self.E._get_source_impl(URL, False, tmp, phone)

    def test_phone_link_is_downloaded_by_the_capped_downloader(self):
        got = []
        PF.download = lambda link, path, timeout=90, ua=None: got.append(link) or 10
        slot = PF.bind("p" + "4" * 32)
        slot.put(ans())
        src = self._src(PF.phone_for(slot))
        self.assertEqual(got, [VID])
        self.assertTrue(src["phone_fetched"])
        self.assertNotIn(("fetch", VID), self.calls)
        self.assertEqual(src["handle"], "sean.wd")
        self.assertEqual(src["credit_title"], "Original audio")
        self.assertIn(("ffmpeg",), self.calls)
        ok = [x for x in self.rows.rows if x["stage"] == "ig_phone"]
        self.assertTrue(ok and ok[0]["ok"])

    def test_failed_download_reads_the_reel_itself(self):
        def bad(link, path, timeout=90, ua=None):
            raise OSError("403")
        PF.download = bad
        slot = PF.bind("p" + "5" * 32)
        slot.put(ans())
        src = self._src(PF.phone_for(slot))
        self.assertNotIn("phone_fetched", src)
        self.assertEqual(self.calls[:2], [("get_reel", True), ("get_reel", False)])
        self.assertIn(("fetch", "https://scontent.cdninstagram.com/server.mp4"), self.calls)
        self.assertEqual(src["handle"], "srv")
        rows = [x for x in self.rows.rows if x["stage"] == "ig_phone"]
        self.assertEqual(rows[0]["why"], "download:OSError")

    # NO SOUND 1223: Instagram's logged-out copy can come without the reel's licensed track
    def test_phone_copy_without_sound_reads_the_reel_itself(self):
        PF.download = lambda link, path, timeout=90, ua=None: 10
        said = []
        self.E._has_sound, was = (lambda p: said.append(1) or len(said) > 1), self.E._has_sound
        try:
            slot = PF.bind("p" + "6" * 32); slot.put(ans())
            src = self._src(PF.phone_for(slot))
        finally:
            self.E._has_sound = was
        self.assertEqual([c for c in self.calls if c[0] == "get_reel"], [("get_reel", True), ("get_reel", False)])
        self.assertEqual(src["handle"], "srv")
        self.assertNotIn("phone_fetched", src)
        self.assertFalse(src["credit_is_audio"])
        self.assertEqual([x["why"] for x in self.rows.rows if x["stage"] == "ig_phone"], ["download", "no_sound"])

    def test_server_copy_without_sound_asks_the_paid_read_for_the_track(self):
        ig = self.E.ig
        was = (self.E._has_sound, ig._paid_reel, ig.IG_CACHE_H)
        self.E._has_sound, asked = (lambda p: False), []
        song = {"code": CODE, "video_url": "https://scontent.cdninstagram.com/mute.mp4", "owner": "o", "caption": "c",
                "audio_url": "https://scontent.cdninstagram.com/a.m4a?oe=7FFFFFFF",
                "music": {"title": "Lose It", "artist": "Em", "is_original": False}}
        blank = dict(song, audio_url=None, music={"title": "", "artist": None, "is_original": False})
        try:
            ig.IG_CACHE_H = 1
            ig._paid_reel = lambda code, kind: asked.append(kind) or (blank if len(asked) == 1 else dict(song))
            src = self._src(None)
            self.assertEqual(asked, ["nosound", "nosound"])
            self.assertIn(("fetch", song["audio_url"]), self.calls)
            self.assertEqual((src["credit_title"], src["credit_author"], src["is_original"]), ("Lose It", "Em", False))
            self.assertTrue(src["credit_is_audio"])
            self.assertTrue(ig._cache_get(ig._REEL_CACHE, CODE, 0)["audio_url"])
            ig._paid_reel = lambda code, kind: None
            with self.assertRaises(ig.Unreadable) as e:
                self._src(None)
            self.assertEqual(e.exception.kind, "private")
        finally:
            self.E._has_sound, ig._paid_reel, ig.IG_CACHE_H = was
            ig._REEL_CACHE.pop(CODE, None)

    def test_has_sound_on_real_files(self):
        import shutil, subprocess
        if not shutil.which("ffmpeg"):
            self.skipTest("no ffmpeg")
        run = self.saved_e[2]; self.E.subprocess.run = run
        v, a = os.path.join(TMP, "mute.mp4"), os.path.join(TMP, "loud.mp4")
        pic = ["-f", "lavfi", "-i", "color=c=red:s=64x64:d=1"]
        run(["ffmpeg", "-y", "-loglevel", "error"] + pic + [v], check=True)
        run(["ffmpeg", "-y", "-loglevel", "error"] + pic + ["-f", "lavfi", "-i", "sine=d=1", "-shortest", a], check=True)
        self.assertFalse(self.E._has_sound(v))
        self.assertTrue(self.E._has_sound(a))
        self.assertTrue(self.E._has_sound(os.path.join(TMP, "missing.mp4")))

    def test_no_phone_is_the_old_path(self):
        src = self._src(None)
        self.assertEqual(self.calls[0], ("get_reel", False))
        self.assertNotIn("phone_fetched", src)

    def test_real_downloader_refuses_a_non_cdn_link(self):
        with self.assertRaises(RuntimeError):
            self.saved_e[3]("https://evil.example/v.mp4", os.path.join(TMP, "x.mp4"))


class ServerStores(unittest.TestCase):
    """A phone-fetched answer never enters a shared store, and a stranger's vote cannot put it
    there; the owner's own check mark still can."""

    @classmethod
    def setUpClass(cls):
        import server as S
        cls.S = S

    def test_unconfirmed_and_kept_out_of_the_url_cache(self):
        S = self.S
        res = {"result": "found", "base_song": "Song", "base_artist": "A", "_phone_fetched": True,
               "url": URL}
        self.assertTrue(S._phone_unconfirmed(res))
        self.assertFalse(S._phone_unconfirmed({"result": "found"}))
        key = "test-pf-key"
        S.CACHE.pop(key, None)
        S._cache_put(key, res)
        self.assertNotIn(key, S.CACHE)
        S._cache_put(key, {"result": "found", "base_song": "Song"})
        self.assertIn(key, S.CACHE)
        S.CACHE.pop(key, None)

    def test_video_store_refuses_even_a_proven_crown(self):
        S = self.S
        res = {"result": "found", "base_song": "Song", "base_artist": "A", "_phone_fetched": True,
               "vkey": "ig:" + CODE, "exact": {"url": "https://soundcloud.com/a/song"}}
        saved = (S.VC.confirmed, S._phone_proven, S.E.tlog)
        rows = Rows()
        try:
            S.VC.confirmed = lambda r: (True, "ok")
            S._phone_proven = lambda r: (True, "ok")
            S.E.tlog = rows
            S.VID_CACHE.pop("ig:" + CODE, None)
            self.assertFalse(S._vid_put(URL, res))
            self.assertNotIn("ig:" + CODE, S.VID_CACHE)
            skip = [x for x in rows.rows if x["stage"] == "vid_skip"]
            self.assertEqual(skip[-1]["why"], "phone_named")
            self.assertEqual(skip[-1]["phone_why"], "phone_fetched")
        finally:
            (S.VC.confirmed, S._phone_proven, S.E.tlog) = saved

    def test_phase1_marks_the_answer(self):
        S = self.S
        import inspect
        src = inspect.getsource(S._phase1)
        self.assertIn('if src.get("phone_fetched"):', src)
        self.assertIn('res["_phone_fetched"] = True', src)

    def test_health_has_no_block_when_off(self):
        S = self.S
        self.assertFalse(S.PF.ON)
        src = open(os.path.join(HERE, "server.py")).read()
        self.assertIn('if PF.ON:\n', src)
        self.assertIn('_hb["phone_fetch"] = PF.health()', src)


if __name__ == "__main__":
    unittest.main(verbosity=1)
