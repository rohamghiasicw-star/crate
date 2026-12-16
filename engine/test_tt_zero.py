#!/usr/bin/env python3
"""Offline tests for zero-tt (Wed 16 Dec 2026): TikTok's own page as the second route after tikwm, the
video's audio when a post has no sound asset (kelthraxx), typed verdicts (TikTokUnreadable) with the
`unreadable` block, no tikwm retry on its final "cannot read" answer, the hedged page read, and the
phone's tikwm read (phone_fetch.py, CRATE_TT_PHONE). No network.
Run: /usr/bin/python3 engine/test_tt_zero.py

Shapes replayed are the ones measured 16 Dec from the Mac and the Toronto test box:
  kelthraxx 7649302623153098015  tikwm code 0, music "", music_info title "", play = mp4;
                                 page statusCode 0, music.playUrl "", video.playAddr set
  esh2flyy  7669661504886623519  tikwm code -1 "Url parsing is failed! Please check url." (10.9 s);
                                 page statusCode 10204 "item doesn't exist"
  _joeybateman photo 7670612619178282270  page (as /video/<id>) statusCode 0, music.playUrl set, 1 image
  vt.tiktok.com/ZSzzzzzzz/       302 -> https://www.tiktok.com/?_r=1"""
import json, os, sys, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crate_engine as E
import phone_fetch as PF

KEL = "7649302623153098015"
GONE = "7669661504886623519"
PHOTO = "7670612619178282270"
FULL_KEL = "https://www.tiktok.com/@/video/%s" % KEL


def page_html(status=0, msg="", music="", video="", images=0):
    vd = {"statusCode": status, "statusMsg": msg}
    if status == 0:
        it = {"id": "1", "desc": "a caption", "author": {"uniqueId": "poster"},
              "music": {"id": "77", "title": "original sound", "authorName": "someone", "original": True,
                        "playUrl": music},
              "video": {"playAddr": video}}
        if images:
            it["imagePost"] = {"images": [{}] * images}
        vd["itemInfo"] = {"itemStruct": it}
    blob = {"__DEFAULT_SCOPE__": {"webapp.app-context": {}, "webapp.video-detail": vd}}
    return ('<html><script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">%s</script>'
            % json.dumps(blob))


SHELL = '<!DOCTYPE html><html><head><script id="slardar-config">{"slardarClient": "SlardarWAF"}</script>'


class FakeResp(object):
    def __init__(self, body):
        self.body = body.encode()

    def read(self, n=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Opener(object):
    """urllib opener stand-in: pops one canned page per open(); the cookie jar gets tt_chain_token."""
    def __init__(self, pages, jar):
        self.pages, self.jar = pages, jar

    def open(self, req, timeout=None):
        Opener.urls.append(req.full_url)
        b = self.pages.pop(0)
        if isinstance(b, Exception):
            raise b
        import http.cookiejar as cj
        c = cj.Cookie(0, "tt_chain_token", "abc", None, False, ".tiktok.com", True, True, "/", True,
                      True, None, False, None, None, {})
        self.jar.set_cookie(c)
        return FakeResp(b)


Opener.urls = []


class Base(unittest.TestCase):
    def setUp(self):
        self._saved = {k: getattr(E, k) for k in ("TT_ZERO", "TT_PHONE_LOOKUP", "tlog", "budget_call",
                                                   "_tikwm_api", "TT_PAGE_HEDGE_S", "tt_page")}
        self._build = E.urllib.request.build_opener
        self.logs = []
        E.tlog = lambda stage, secs, **kw: self.logs.append((stage, kw))
        E.budget_call = lambda kind: None
        E.TT_ZERO = True
        E.TT_PHONE_LOOKUP = None
        with E._TIKWM_LOCK:
            E._TIKWM_MEMO.clear()
        Opener.urls = []

    def tearDown(self):
        for k, v in self._saved.items():
            setattr(E, k, v)
        E.urllib.request.build_opener = self._build
        with E._TIKWM_LOCK:
            E._TIKWM_MEMO.clear()

    def pages(self, *bodies):
        lst = list(bodies)

        def build(*handlers):
            jar = [h for h in handlers if hasattr(h, "cookiejar")][0].cookiejar
            return Opener(lst, jar)
        E.urllib.request.build_opener = build
        return lst

    def stages(self, name):
        return [kw for s, kw in self.logs if s == name]


class TestPage(Base):
    def test_music(self):
        self.pages(page_html(music="https://v77.tiktokcdn.com/a.mp3", images=1))
        pg = E.tt_page(PHOTO)
        self.assertEqual(pg["status"], 0)
        self.assertEqual(pg["playUrl"], "https://v77.tiktokcdn.com/a.mp3")
        self.assertEqual(pg["images"], 1)
        self.assertEqual(Opener.urls, ["https://www.tiktok.com/@/video/%s" % PHOTO])   # the /video/ form, photo too

    def test_video_only_keeps_cookie(self):
        self.pages(page_html(video="https://v16-webapp-prime.tiktok.com/v.mp4"))
        pg = E.tt_page(KEL)
        self.assertIsNone(pg["playUrl"])
        self.assertEqual(pg["video_url"], "https://v16-webapp-prime.tiktok.com/v.mp4")
        self.assertIn("tt_chain_token=abc", pg["cookie"])

    def test_status(self):
        self.pages(page_html(status=10204, msg="item doesn't exist"))
        pg = E.tt_page(GONE)
        self.assertEqual((pg["status"], pg["msg"]), (10204, "item doesn't exist"))

    def test_shell_then_page(self):
        self.pages(SHELL, page_html(music="https://v77.tiktokcdn.com/a.mp3"))
        pg = E.tt_page(PHOTO)
        self.assertEqual(pg["status"], 0)
        self.assertEqual([kw.get("st") for kw in self.stages("tt_page")], ["shell", 200])

    def test_shell_twice_is_none(self):
        self.pages(SHELL, OSError("timed out"))
        self.assertIsNone(E.tt_page(PHOTO))


# "Free Api Limit: 1 request/second." below is a stand-in for tikwm's rate-limit refusal (not re-measured on
# 16 Dec: provoking it breaks the 1.5 s pacing rule). The code only treats "parsing is failed" as final.
class TestKinds(unittest.TestCase):
    def test_map(self):
        self.assertEqual(E._tt_status_kind(10204, "item doesn't exist"), ("gone", "gone"))
        self.assertEqual(E._tt_status_kind(10216, ""), ("private", "private"))
        self.assertEqual(E._tt_status_kind(10222, ""), ("private", "private"))
        self.assertEqual(E._tt_status_kind(10204, "item_privacy_authorization&status_self_see"),
                         ("private", "private"))
        self.assertEqual(E._tt_status_kind(10204, ""), ("private", "region"))     # yt-dlp: an IP block
        self.assertEqual(E._tt_status_kind(10999, "whatever"), ("private", "region"))

    def test_texts_match_the_page(self):
        # crate.html errLinkKind: "video is unavailable" -> gone, private|region -> private, age restricted -> age
        self.assertIn("video is unavailable", E._TT_TEXT["gone"])
        self.assertIn("video is unavailable", E._TT_TEXT["link"])
        self.assertIn("private", E._TT_TEXT["private"])
        self.assertIn("region", E._TT_TEXT["region"])
        self.assertIn("age restricted", E._TT_TEXT["age"])

    def test_tikwm_final(self):
        self.assertTrue(E._tikwm_final({"code": -1, "msg": "Url parsing is failed! Please check url."}))
        self.assertFalse(E._tikwm_final({"code": -1, "msg": "Free Api Limit: 1 request/second."}))
        self.assertFalse(E._tikwm_final({"code": 0, "data": {}}))
        self.assertFalse(E._tikwm_final(None))


class TestTikwmRetry(Base):
    def test_no_retry_on_final(self):
        calls = []
        E._tikwm_api = lambda u, force=False: calls.append(force) or {
            "code": -1, "msg": "Url parsing is failed! Please check url."}
        self.assertIsNone(E.tt_tikwm(FULL_KEL))
        self.assertEqual(calls, [False])

    def test_retry_on_rate_limit(self):
        calls = []
        E._tikwm_api = lambda u, force=False: calls.append(force) or {
            "code": -1, "msg": "Free Api Limit: 1 request/second."}
        t = time.time()
        self.assertIsNone(E.tt_tikwm(FULL_KEL))
        self.assertEqual(calls, [False, True])
        self.assertGreater(time.time() - t, 1.0)

    def test_flag_off_retries_as_before(self):
        E.TT_ZERO = False
        calls = []
        E._tikwm_api = lambda u, force=False: calls.append(force) or {
            "code": -1, "msg": "Url parsing is failed! Please check url."}
        E.tt_tikwm(FULL_KEL)
        self.assertEqual(calls, [False, True])


class TestRest(Base):
    def memo(self, d):
        with E._TIKWM_LOCK:
            E._TIKWM_MEMO[FULL_KEL] = (time.time(), d)

    def test_kelthraxx_tikwm_video(self):
        self.memo({"code": 0, "msg": "success", "data": {"music": "", "play": "https://v16m.tiktokcdn-us.com/v.mp4",
                                                           "duration": 16, "size": 2471185, "music_info": {"title": ""}}})
        E.tt_page = lambda *a, **k: self.fail("the page is not asked when tikwm already has the video")
        full, info = E._tt_zero_rest("https://vt.tiktok.com/ZSXWjGrqT/", FULL_KEL, KEL)
        self.assertTrue(info["video_only"])
        self.assertEqual(info["video_url"], "https://v16m.tiktokcdn-us.com/v.mp4")
        self.assertEqual(info["via"], "tikwm_video")

    def test_stale_memo_is_not_used(self):
        with E._TIKWM_LOCK:
            E._TIKWM_MEMO[FULL_KEL] = (time.time() - 600, {"code": 0, "data": {"music": "", "play": "https://x.tiktokcdn.com/v"}})
        self.assertIsNone(E._tikwm_video_only(FULL_KEL))

    def test_deleted_is_a_verdict(self):
        self.pages(page_html(status=10204, msg="item doesn't exist"))
        with self.assertRaises(E.TikTokUnreadable) as c:
            E._tt_zero_rest("https://www.tiktok.com/@esh2flyy/video/" + GONE,
                            "https://www.tiktok.com/@esh2flyy/video/" + GONE, GONE)
        self.assertEqual((c.exception.kind, c.exception.confirmed, c.exception.status), ("gone", True, 10204))
        self.assertEqual(str(c.exception), "tiktok video is unavailable (deleted or private)")
        self.assertIsInstance(c.exception, RuntimeError)

    def test_page_music(self):
        self.pages(page_html(music="https://v77.tiktokcdn.com/a.mp3", images=1))
        full, info = E._tt_zero_rest("u", "https://www.tiktok.com/@a/photo/" + PHOTO, PHOTO)
        self.assertEqual(info["playUrl"], "https://v77.tiktokcdn.com/a.mp3")
        self.assertEqual(info["via"], "page")
        self.assertFalse(info.get("video_only"))

    def test_page_video(self):
        self.pages(page_html(video="https://v16-webapp-prime.tiktok.com/v.mp4"))
        full, info = E._tt_zero_rest("u", FULL_KEL, KEL)
        self.assertTrue(info["video_only"])
        self.assertIn("tt_chain_token=abc", info["cookie"])
        self.assertEqual(info["via"], "page_video")

    def test_page_unreadable_is_busy_as_before(self):
        self.pages(SHELL, SHELL)
        self.assertEqual(E._tt_zero_rest("u", FULL_KEL, KEL), (FULL_KEL, None))

    def test_short_link_to_home_page(self):
        with self.assertRaises(E.TikTokUnreadable) as c:
            E._tt_zero_rest("https://vt.tiktok.com/ZSzzzzzzz/", "https://www.tiktok.com/?_r=1", None)
        self.assertEqual(c.exception.kind, "gone")
        self.assertIn("video is unavailable", str(c.exception))

    def test_unresolved_short_link_stays_busy(self):
        u = "https://vt.tiktok.com/ZSzzzzzzz/"
        self.assertEqual(E._tt_zero_rest(u, u, None), (u, None))          # resolve failed: full is the link

    def phone(self, info, why=None, land_after=None):
        asked = []

        def read(vid, timeout=None):
            asked.append(timeout)
            if land_after is not None and (timeout or 0) < land_after:
                return None, "timeout"
            return info, why
        E.TT_PHONE_LOOKUP = lambda: read
        return asked

    def test_phone_landed_first(self):
        asked = self.phone({"playUrl": "https://v16-ies-music.tiktokcdn-us.com/a", "phone": True, "via": "phone_tikwm"})
        E.tt_page = lambda *a, **k: self.fail("a landed phone read is taken before the page")
        full, info = E._tt_zero_rest("u", FULL_KEL, KEL)
        self.assertTrue(info["phone"])
        self.assertEqual(asked, [0])

    def test_page_before_waiting_on_phone(self):
        asked = self.phone({"playUrl": "https://v16-ies-music.tiktokcdn-us.com/a", "phone": True}, land_after=1)
        self.pages(page_html(music="https://v77.tiktokcdn.com/a.mp3"))
        full, info = E._tt_zero_rest("u", FULL_KEL, KEL)
        self.assertEqual(info["via"], "page")
        self.assertEqual(asked, [0])                                       # never waited

    def test_ip_block_waits_for_phone(self):
        asked = self.phone({"playUrl": "https://v16-ies-music.tiktokcdn-us.com/a", "phone": True}, land_after=1)
        self.pages(page_html(status=10204, msg=""))
        full, info = E._tt_zero_rest("u", FULL_KEL, KEL)
        self.assertTrue(info["phone"])
        self.assertEqual(asked, [0, E.TT_PHONE_WAIT_S])

    def test_deleted_does_not_wait_for_phone(self):
        asked = self.phone(None, "timeout", land_after=99)
        self.pages(page_html(status=10204, msg="item doesn't exist"))
        with self.assertRaises(E.TikTokUnreadable):
            E._tt_zero_rest("u", FULL_KEL, KEL)
        self.assertEqual(asked, [0])

    def test_hedged_page_in_hand(self):
        E.tt_page = lambda *a, **k: self.fail("the hedged page is not read twice")
        pg = {"status": 0, "playUrl": "https://v77.tiktokcdn.com/a.mp3", "music_id": "7"}
        full, info = E._tt_zero_rest("u", FULL_KEL, KEL, page=pg)
        self.assertEqual(info["playUrl"], pg["playUrl"])


class TestHedge(Base):
    def test_slow_tikwm_page_verdict_wins(self):
        E.TT_PAGE_HEDGE_S = 0.2
        E.tt_tikwm_saved = E.tt_tikwm

        def slow(full):
            time.sleep(1.5)
            return None
        E.tt_tikwm = slow
        try:
            E.tt_page = lambda iid, tries=None: {"status": 10204, "msg": "item doesn't exist"}
            t = time.time()
            info, pg = E._tt_tikwm_hedged(FULL_KEL, KEL)
            self.assertLess(time.time() - t, 1.2)
            self.assertIsNone(info)
            self.assertEqual(pg["status"], 10204)
        finally:
            E.tt_tikwm = E.tt_tikwm_saved

    def test_region_verdict_waits_for_tikwm(self):
        E.TT_PAGE_HEDGE_S = 0.2
        saved = E.tt_tikwm

        def slow(full):
            time.sleep(0.8)
            return {"playUrl": "https://v16-ies-music.tiktokcdn-us.com/a"}
        E.tt_tikwm = slow
        try:
            E.tt_page = lambda iid, tries=None: {"status": 10204, "msg": ""}
            info, pg = E._tt_tikwm_hedged(FULL_KEL, KEL)
            self.assertTrue(info["playUrl"])                      # tikwm's read beats an IP-block verdict
            self.assertIsNone(pg)
        finally:
            E.tt_tikwm = saved

    def test_fast_tikwm_no_page(self):
        E.TT_PAGE_HEDGE_S = 1.0
        saved = E.tt_tikwm
        E.tt_tikwm = lambda full: {"playUrl": "https://v16-ies-music.tiktokcdn-us.com/a"}
        try:
            E.tt_page = lambda *a, **k: self.fail("no page read when tikwm answers in time")
            info, pg = E._tt_tikwm_hedged(FULL_KEL, KEL)
            self.assertTrue(info["playUrl"])
            self.assertIsNone(pg)
        finally:
            E.tt_tikwm = saved


class TestFetchFlagOff(Base):
    def test_off_never_asks_the_rest(self):
        E.TT_ZERO = False
        E._tikwm_api = lambda u, force=False: {"code": -1, "msg": "Free Api Limit: 1 request/second."}
        saved = (E._tt_zero_rest, E.tt_embed_v2_retry, E._cffi_get)
        E._tt_zero_rest = lambda *a, **k: self.fail("CRATE_TT_ZERO=0 must not reach _tt_zero_rest")
        E.tt_embed_v2_retry = lambda iid, tries=5: None
        seen = []

        class R(object):
            status_code, text = 200, ""
        E._cffi_get = lambda url, **k: seen.append(url) or R()
        saved_sleep = E.time.sleep
        E.time.sleep = lambda s: None
        try:
            full, info = E.tiktok_fetch(FULL_KEL, _full=FULL_KEL)
        finally:
            E._tt_zero_rest, E.tt_embed_v2_retry, E._cffi_get = saved
            E.time.sleep = saved_sleep
        self.assertIsNone(info)
        self.assertTrue(any("/api/item/detail/" in u for u in seen))     # the old chain, line for line


class TestVideoFallback(Base):
    def test_phone_or_page_video_first(self):
        info = {"playUrl": "https://a/x.mp3", "video_url": "https://v16m.tiktokcdn-us.com/v.mp4", "via": "phone_tikwm"}
        fb = E._tt_video_fallback(FULL_KEL, info)
        self.assertTrue(fb["video_only"])
        self.assertIsNone(fb["playUrl"])
        self.assertEqual(fb["video_url"], info["video_url"])

    def test_tikwm_memo(self):
        with E._TIKWM_LOCK:
            E._TIKWM_MEMO[FULL_KEL] = (time.time(), {"code": 0, "data": {"music": "https://m/x.mp3",
                                                                          "play": "https://v16m.tiktokcdn-us.com/v.mp4"}})
        fb = E._tt_video_fallback(FULL_KEL, {"playUrl": "https://m/x.mp3", "via": "tikwm"})
        self.assertEqual(fb["video_url"], "https://v16m.tiktokcdn-us.com/v.mp4")
        self.assertEqual(fb["via"], "tikwm_video_fallback")

    def test_nothing_known(self):
        self.assertIsNone(E._tt_video_fallback(FULL_KEL, {"playUrl": "https://m/x.mp3"}))


class TestCover(Base):
    def test_cover_from_memo(self):
        with E._TIKWM_LOCK:
            E._TIKWM_MEMO[FULL_KEL] = (time.time(), {"code": 0, "data": {"cover": "https://p16-common-sign.tiktokcdn-us.com/c"}})
        self.assertEqual(E._tt_cover(FULL_KEL), "https://p16-common-sign.tiktokcdn-us.com/c")
        with E._TIKWM_LOCK:
            E._TIKWM_MEMO[FULL_KEL] = (time.time(), {"code": -1})
        self.assertIsNone(E._tt_cover(FULL_KEL))


def tikwm_answer(vid=KEL, code=0, music="https://v16-ies-music.tiktokcdn-us.com/a.mp3",
                 play="https://v16m.tiktokcdn-us.com/v.mp4"):
    return {"v": 1, "platform": "tiktok", "ok": code == 0, "why": "" if code == 0 else "tikwm",
            "j": {"code": code, "msg": "success" if code == 0 else "Url parsing is failed! Please check url.",
                  "data": {"id": vid, "music": music, "play": play, "hdplay": None, "duration": 16,
                           "title": "Wouldn't believe #fyp", "author": {"unique_id": "kel.poster"},
                           "music_info": {"id": "7603632299653008142", "title": "original sound - kelthraxx",
                                          "author": "kel"}}}}


class TestPhone(unittest.TestCase):
    def test_good(self):
        info, why = PF.tiktok_from(KEL, tikwm_answer())
        self.assertIsNone(why)
        self.assertEqual(info["playUrl"], "https://v16-ies-music.tiktokcdn-us.com/a.mp3")
        self.assertEqual(info["video_url"], "https://v16m.tiktokcdn-us.com/v.mp4")
        self.assertTrue(info["phone"] and info["is_original"])
        self.assertEqual(info["creator"], "kel.poster")

    def test_no_sound_asset_keeps_video(self):
        info, why = PF.tiktok_from(KEL, tikwm_answer(music=""))
        self.assertIsNone(info["playUrl"])
        self.assertEqual(info["video_url"], "https://v16m.tiktokcdn-us.com/v.mp4")

    def test_refusals(self):
        self.assertEqual(PF.tiktok_from(KEL, tikwm_answer(vid="123456789"))[1], "id_mismatch")
        self.assertEqual(PF.tiktok_from(KEL, tikwm_answer(music="https://evil.example/a.mp3",
                                                         play="http://v16m.tiktokcdn-us.com/v.mp4"))[1], "not_cdn")
        self.assertTrue(PF.tiktok_from(KEL, tikwm_answer(code=-1))[1].startswith("phone:"))
        bad = tikwm_answer(); bad["platform"] = "instagram"
        self.assertEqual(PF.tiktok_from(KEL, bad)[1], "not_tiktok")
        self.assertEqual(PF.tiktok_from(KEL, "x")[1], "no_answer")
        self.assertEqual(PF.tiktok_from("../1", tikwm_answer(vid="../1"))[1], "id_mismatch")
        self.assertIsNone(PF.tt_cdn_ok("https://user@v16m.tiktokcdn-us.com/v"))
        self.assertIsNone(PF.tt_cdn_ok("https://v16m.tiktokcdn-us.com:8443/v"))
        self.assertIsNone(PF.tt_cdn_ok("https://tiktokcdn-us.com.evil.example/v"))
        self.assertTrue(PF.tt_cdn_ok("https://www.tikwm.com/video/music/1.mp3"))

    def test_tiktok_for_off_and_on(self):
        s = PF._Slot("p" + "a" * 32)
        saved = PF.TT_ON
        try:
            PF.TT_ON = False
            self.assertIsNone(PF.tiktok_for(s))
            PF.TT_ON = True
            rd = PF.tiktok_for(s)
            self.assertEqual(rd(KEL, 0), (None, "timeout"))
            s.put(tikwm_answer())
            info, why = rd(KEL, 0)
            self.assertTrue(info["phone"] and s.used)
        finally:
            PF.TT_ON = saved

    def test_health(self):
        saved = PF.TT_ON
        try:
            PF.TT_ON = False
            self.assertNotIn("tt", PF.health())
            PF.TT_ON = True
            self.assertEqual(PF.health()["tt"], 1)
        finally:
            PF.TT_ON = saved


class TestServer(unittest.TestCase):
    def test_unreadable_block(self):
        import server as S
        e = E.TikTokUnreadable(E._TT_TEXT["gone"], "gone", confirmed=True, status=10204)
        r = S._tt_unreadable_res(e, "https://vt.tiktok.com/x/", time.time())
        self.assertEqual(r["result"], "error")
        self.assertEqual(r["error"], "tiktok video is unavailable (deleted or private)")
        self.assertEqual(r["unreadable"], {"platform": "tiktok", "kind": "gone", "fallback": "listen"})
        self.assertIsNone(S._tt_unreadable_res(RuntimeError("tiktok_rate_limited"), "k", time.time()))
        self.assertIsNone(S._tt_unreadable_res(RuntimeError("x"), "k", time.time()))


if __name__ == "__main__":
    unittest.main(verbosity=1)
