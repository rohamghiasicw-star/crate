#!/usr/bin/env python3
"""Offline tests for ig.py's logged-out routes (no network). Run: python3 test_ig.py

Replays the shapes measured on the droplet 2026-09-30 (server job B): an embed page that
carries video_url, one that says copyright_blocked and withholds it (the 0.26 s "error"),
a photo carousel, a deleted post, and a GraphQL answer that never comes back."""
import json, os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ig


def embed_html(sm, blocked=False, lsd="LSDTOKEN1"):
    cj = {"context": {"type": sm.get("__typename", "GraphVideo"), "shortcode": "X",
                      "copyright_blocked": blocked},
          "gql_data": {"shortcode_media": sm}}
    inner = json.dumps(json.dumps(cj))[1:-1]      # as the page embeds it: an escaped string
    return ('<html><script>["LSD",[],{"token":"%s"}]</script>'
            '<script>{"contextJSON":"%s"}</script></html>' % (lsd, inner))


SM_VIDEO = {"__typename": "GraphVideo", "id": "1", "video_url": "https://cdn/v.mp4",
            "owner": {"username": "maker"}, "display_url": "https://cdn/t.jpg",
            "clips_music_attribution_info": {"artist_name": "Artist", "song_name": "Song",
                                             "uses_original_audio": False, "audio_id": "9"},
            "edge_media_to_caption": {"edges": [{"node": {"text": "cap"}}]}}
SM_BLOCKED = dict(SM_VIDEO)
SM_BLOCKED.pop("video_url")
SM_BLOCKED["clips_music_attribution_info"] = {"artist_name": "prime7zoir",
                                              "song_name": "Original audio",
                                              "uses_original_audio": True}


def gql(product=None, media=True):
    if not media:
        return {"data": {"xig_polaris_media": None}}
    m = {"__typename": "XIGPolarisMedia", "if_not_gated_logged_out": product}
    return {"data": {"xig_polaris_media": m}}


PRODUCT_REEL = {"pk": "42", "media_type": 2, "user": {"username": "prime7zoir"},
                "video_versions": [{"type": 101, "url": "https://scontent/v.mp4"}],
                "image_versions2": {"candidates": [{"url": "https://scontent/t.jpg"}]},
                "caption": {"text": "from graphql"}}
PRODUCT_PHOTOS = {"pk": "43", "media_type": 8, "user": {"username": "x"},
                  "carousel_media": [{"media_type": 1}, {"media_type": 1}]}


class Resp:
    def __init__(self, status=200, text="", js=None):
        self.status_code, self.text, self._js = status, text, js

    def json(self):
        if self._js is None:
            raise ValueError("not json")
        return self._js


class FakeSession:
    """Routes by URL. `script` maps a key to a Resp or an Exception to raise."""
    def __init__(self, script):
        self.script, self.calls = script, []

    def _hit(self, key):
        self.calls.append(key)
        r = self.script.get(key)
        if isinstance(r, list):
            r = r.pop(0) if r else None
        if isinstance(r, Exception):
            raise r
        return r or Resp(404, "", {"status": "fail"})

    def get(self, url, **kw):
        if "/embed/" in url:
            return self._hit("embed")
        if "get_ruling_for_content" in url:
            return self._hit("ruling")
        return self._hit("home")

    def post(self, url, **kw):
        assert kw["data"]["doc_id"] == ig.IG_GQL_DOC
        return self._hit("graphql")


class FakeCR:
    def __init__(self, sessions):
        self.sessions = list(sessions)
        self.made = []                     # the proxies each Session() was opened with

    def Session(self, impersonate=None, proxies=None):
        self.made.append((proxies or {}).get("https"))
        return self.sessions.pop(0)


class IGTests(unittest.TestCase):
    def setUp(self):
        self._cr, self._have = getattr(ig, "_cr", None), ig.HAVE_CFFI
        self._env = os.environ.pop("IG_LOCAL_SESSION", None)
        ig.HAVE_CFFI = True
        # relay fallback off by default here (no relays, no direct retry); RelayTests turn it on
        self._relay = (ig.IG_RELAY_ON, ig.IG_RELAYS, ig.IG_DIRECT_RETRY_S, ig._tlog)
        ig.IG_RELAYS, ig.IG_DIRECT_RETRY_S = [], 0

    def tearDown(self):
        ig._cr, ig.HAVE_CFFI = self._cr, self._have
        ig.IG_RELAY_ON, ig.IG_RELAYS, ig.IG_DIRECT_RETRY_S, ig._tlog = self._relay
        if self._env is not None:
            os.environ["IG_LOCAL_SESSION"] = self._env

    def run_fetch(self, *sessions, code="Dd5RwwHomX9"):
        ig._cr = FakeCR(sessions)
        return ig.fetch_reel("https://www.instagram.com/reel/%s/" % code)

    def test_embed_with_video_is_one_request(self):
        s = FakeSession({"embed": Resp(200, embed_html(SM_VIDEO))})
        r = self.run_fetch(s)
        self.assertEqual(r["video_url"], "https://cdn/v.mp4")
        self.assertEqual(r["music"]["title"], "Song")
        self.assertNotIn("via", r)
        self.assertEqual(s.calls, ["embed"])

    def test_copyright_blocked_uses_graphql_and_keeps_embed_naming(self):
        s = FakeSession({"embed": Resp(200, embed_html(SM_BLOCKED, blocked=True)),
                         "graphql": Resp(200, "", gql(PRODUCT_REEL))})
        r = self.run_fetch(s)
        self.assertEqual(r["via"], "graphql")
        self.assertEqual(r["video_url"], "https://scontent/v.mp4")
        self.assertEqual(r["music"]["artist"], "prime7zoir")
        self.assertTrue(r["music"]["is_original"])
        self.assertEqual(r["owner"], "prime7zoir")
        self.assertEqual(r["caption"], "cap")
        self.assertEqual(s.calls, ["embed", "graphql"])

    def test_photo_carousel_says_photo_post(self):
        s = FakeSession({"embed": Resp(200, embed_html({"__typename": "GraphSidecar"})),
                         "graphql": Resp(200, "", gql(PRODUCT_PHOTOS))})
        with self.assertRaises(RuntimeError) as c:
            self.run_fetch(s)
        self.assertIn("photo post", str(c.exception))

    def test_carousel_with_a_video_slide_is_readable(self):
        p = dict(PRODUCT_PHOTOS, carousel_media=[
            {"media_type": 1}, {"media_type": 2, "video_versions": [{"url": "https://s/2.mp4"}]}])
        s = FakeSession({"embed": Resp(200, embed_html({"__typename": "GraphSidecar"})),
                         "graphql": Resp(200, "", gql(p))})
        self.assertEqual(self.run_fetch(s)["video_url"], "https://s/2.mp4")

    def test_carousel_with_only_silent_video_slides_says_photo_post(self):
        # Konnor's /p/Dgdy-DmEUGK/ (2026-12-04): 13 slides, 2 video slides with has_audio False
        # and the song on top of the post. The silent slide used to crash ffmpeg.
        p = dict(PRODUCT_PHOTOS, carousel_media=[
            {"media_type": 1},
            {"media_type": 2, "has_audio": False, "video_versions": [{"url": "https://s/mute.mp4"}]}])
        s = FakeSession({"embed": Resp(200, embed_html({"__typename": "GraphSidecar"})),
                         "graphql": Resp(200, "", gql(p))})
        with self.assertRaises(RuntimeError) as c:
            self.run_fetch(s)
        self.assertIn("photo post", str(c.exception))

    def test_carousel_skips_a_silent_slide_for_one_with_sound(self):
        p = dict(PRODUCT_PHOTOS, carousel_media=[
            {"media_type": 2, "has_audio": False, "video_versions": [{"url": "https://s/mute.mp4"}]},
            {"media_type": 2, "has_audio": True, "video_versions": [{"url": "https://s/sound.mp4"}]}])
        s = FakeSession({"embed": Resp(200, embed_html({"__typename": "GraphSidecar"})),
                         "graphql": Resp(200, "", gql(p))})
        self.assertEqual(self.run_fetch(s)["video_url"], "https://s/sound.mp4")

    def test_ig_comments_off_without_login_switch(self):
        # IG comment hints ride IG_LOCAL_SESSION (setUp pops it): no switch, no request
        ig._cr = FakeCR([])
        self.assertEqual(ig.ig_comments("https://www.instagram.com/reel/DgTc3DmInob/"), [])

    def test_ig_comments_reads_the_replies_under_a_song_question(self):
        import re
        top = {"comments": [
            {"pk": "1", "text": "Name of song please", "comment_like_count": 53,
             "child_comment_count": 2, "user": {"username": "a"}},
            {"pk": "2", "text": "This weather is my fav", "comment_like_count": 2,
             "child_comment_count": 0, "user": {"username": "b"}}]}
        kids = {"child_comments": [
            {"text": "Struct", "comment_like_count": 7, "user": {"username": "c"}},
            {"text": "Struct", "comment_like_count": 4, "user": {"username": "d"}}]}

        class S(object):
            def __init__(self):
                self.urls = []

            def get(self, url, **kw):
                self.urls.append(url)
                body = kids if "child_comments" in url else top
                return Resp(200, "", body)
        s = S()
        Resp.headers = {"content-type": "application/json; charset=utf-8"}
        ig._cr = FakeCR([s])
        old_ck, old_budget = ig.ig_cookies, ig._igc_budget
        ig.ig_cookies = lambda: {"sessionid": "x", "csrftoken": "y"}
        ig._igc_budget = lambda: True
        os.environ["IG_LOCAL_SESSION"] = "1"
        try:
            rows = ig.ig_comments("https://www.instagram.com/reel/DgTc3DmInob/",
                                  ask_re=re.compile(r"song", re.I), poster="b")
        finally:
            ig.ig_cookies, ig._igc_budget = old_ck, old_budget
            os.environ.pop("IG_LOCAL_SESSION", None)
            del Resp.headers
        self.assertEqual(len(s.urls), 2)                       # top page + one reply thread
        self.assertEqual([t for t, m in rows if m.get("reply")], ["Struct", "Struct"])
        self.assertTrue(all(m["to_ask"] for t, m in rows if m.get("reply")))
        self.assertTrue([m for t, m in rows if t == "This weather is my fav"][0]["creator"])

    def test_deleted_says_video_is_unavailable(self):
        s = FakeSession({"embed": Resp(200, "<html>no context</html>"),
                         "graphql": Resp(200, "", gql(media=False)),
                         "ruling": Resp(404, "", {"message": "Media cannot be found",
                                                  "status": "fail"})})
        with self.assertRaises(RuntimeError) as c:
            self.run_fetch(s, code="DAAAAAAAAAA")
        self.assertIn("video is unavailable", str(c.exception))

    def test_restricted_ruling_says_age_restricted(self):
        s = FakeSession({"embed": Resp(200, embed_html(SM_BLOCKED, blocked=True)),
                         "graphql": Resp(200, "", gql(None)),
                         "ruling": Resp(200, "", {"title": "Restricted Video",
                                                  "description": "You must be 18 years old",
                                                  "status": "ok"})})
        with self.assertRaises(RuntimeError) as c:
            self.run_fetch(s)
        self.assertIn("age restricted", str(c.exception))

    def test_graphql_timeout_retries_once_then_says_did_not_answer(self):
        s1 = FakeSession({"embed": Resp(200, embed_html(SM_BLOCKED, blocked=True)),
                          "graphql": TimeoutError("20 s, 0 bytes")})
        s2 = FakeSession({"home": Resp(200, '<script id="__eqmc">{"l":"FRESH"}</script>'),
                          "graphql": Resp(200, "<!DOCTYPE html>", None)})
        with self.assertRaises(RuntimeError) as c:
            self.run_fetch(s1, s2)
        self.assertIn("did not answer", str(c.exception))
        self.assertEqual(s2.calls, ["home", "graphql"])

    def test_graphql_retry_can_succeed(self):
        s1 = FakeSession({"embed": Resp(200, embed_html(SM_BLOCKED, blocked=True)),
                          "graphql": Resp(200, "<!DOCTYPE html>", None)})
        s2 = FakeSession({"home": Resp(200, '<script id="__eqmc">{"l":"FRESH"}</script>'),
                          "graphql": Resp(200, "", gql(PRODUCT_REEL))})
        self.assertEqual(self.run_fetch(s1, s2)["via"], "graphql")

    def test_private_share_code_decodes_to_the_real_media_id(self):
        base = "Dd5RwwHomX9"
        self.assertEqual(ig.shortcode_to_mediaid(base + "A" * 28), ig.shortcode_to_mediaid(base))

    def test_ui_regexes_match_the_messages(self):
        # crate.html's error card keys off these substrings
        self.assertIn("photo post", ig._why_unreadable("X", "photo", None))
        self.assertIn("did not answer", ig._why_unreadable("X", "fail", None))


def failing():
    """A session on a throttled IP: embed answers 429, GraphQL answers the HTML shell."""
    return FakeSession({"embed": Resp(429, "Please wait a few minutes"),
                        "graphql": Resp(200, "<!DOCTYPE html>", None)})


def reading():
    return FakeSession({"embed": Resp(200, embed_html(SM_VIDEO))})


class RelayTests(IGTests):
    """RELAY FALLBACK (2026-12-13): a "fail" from this IP retries through the relays. Inherits
    every IGTests case on purpose: they must all still hold with five relays configured."""
    RELAYS = ["http://r%d:8888" % i for i in range(5)]

    def setUp(self):
        super().setUp()
        ig.IG_RELAY_ON, ig.IG_RELAYS, ig.IG_DIRECT_RETRY_S = True, list(self.RELAYS), 0.01
        ig._relay_next[0] = 0
        self.rows = []
        ig._tlog = lambda stage, secs, **kw: self.rows.append(dict(kw, stage=stage))

    def direct_fail(self):
        # the direct attempt: one session plus its fresh-identity retry (home page, GraphQL)
        s2 = FakeSession({"home": Resp(200, '<script id="__eqmc">{"l":"FRESH"}</script>'),
                          "graphql": Resp(200, "<!DOCTYPE html>", None)})
        return [failing(), s2]

    def route(self):
        rows = [r for r in self.rows if r["stage"] == "ig_route"]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_direct_success_never_touches_a_relay(self):
        self.run_fetch(reading())
        self.assertEqual(ig._cr.made, [None])
        self.assertEqual(self.route()["route"], "direct")
        self.assertEqual(self.route()["relay_tries"], 0)

    def test_first_relay_reads_the_reel(self):
        r = self.run_fetch(*(self.direct_fail() + [reading()]))
        self.assertEqual(r["video_url"], "https://cdn/v.mp4")
        self.assertEqual(r["music"]["title"], "Song")             # naming from the relay's embed
        self.assertEqual(ig._cr.made, [None, None, "http://r0:8888"])
        row = self.route()
        self.assertEqual((row["route"], row["relay_tries"], row["relay"]), ("relay", 1, 0))

    def test_relay_copyright_blocked_uses_graphql_through_the_relay(self):
        rs = FakeSession({"embed": Resp(200, embed_html(SM_BLOCKED, blocked=True)),
                          "graphql": Resp(200, "", gql(PRODUCT_REEL))})
        r = self.run_fetch(*(self.direct_fail() + [rs]))
        self.assertEqual(r["via"], "graphql")
        self.assertEqual(rs.calls, ["embed", "graphql"])            # one try, no fresh identity
        self.assertEqual(self.route()["route"], "relay")

    def test_second_relay_after_the_first_fails(self):
        r = self.run_fetch(*(self.direct_fail() + [failing(), reading()]))
        self.assertEqual(r["video_url"], "https://cdn/v.mp4")
        self.assertEqual(ig._cr.made[2:], ["http://r0:8888", "http://r1:8888"])
        self.assertEqual(self.route()["relay_tries"], 2)

    def test_at_most_three_relays_then_one_direct_retry(self):
        r = self.run_fetch(*(self.direct_fail() + [failing(), failing(), failing(), reading()]))
        self.assertEqual(r["video_url"], "https://cdn/v.mp4")
        self.assertEqual(ig._cr.made[2:], ["http://r0:8888", "http://r1:8888", "http://r2:8888", None])
        row = self.route()
        self.assertEqual((row["route"], row["relay_tries"]), ("direct_retry", 3))

    def test_everything_fails_says_did_not_answer(self):
        with self.assertRaises(RuntimeError) as c:
            self.run_fetch(*(self.direct_fail() + [failing(), failing(), failing(), failing()]))
        self.assertIn("did not answer", str(c.exception))
        self.assertEqual(self.route()["route"], "failed")

    def test_relay_photo_answer_is_kept_and_stops_the_rotation(self):
        rs = FakeSession({"embed": Resp(200, embed_html({"__typename": "GraphSidecar"})),
                          "graphql": Resp(200, "", gql(PRODUCT_PHOTOS))})
        with self.assertRaises(RuntimeError) as c:
            self.run_fetch(*(self.direct_fail() + [rs]))
        self.assertIn("photo post", str(c.exception))
        self.assertEqual(len(ig._cr.made), 3)                      # no second relay, no retry
        self.assertEqual(self.route()["route"], "relay_answer")

    def test_relay_deleted_answer_asks_the_ruling_through_the_relay(self):
        rs = FakeSession({"embed": Resp(200, "<html>no context</html>"),
                          "graphql": Resp(200, "", gql(media=False)),
                          "ruling": Resp(404, "", {"status": "fail"})})
        with self.assertRaises(RuntimeError) as c:
            self.run_fetch(*(self.direct_fail() + [rs]))
        self.assertIn("video is unavailable", str(c.exception))
        self.assertEqual(rs.calls, ["embed", "graphql", "ruling"])

    def test_rotation_starts_where_the_last_scan_stopped(self):
        with self.assertRaises(RuntimeError):
            self.run_fetch(*(self.direct_fail() + [failing(), failing(), failing(), failing()]))
        self.rows = []
        self.run_fetch(*(self.direct_fail() + [reading()]))
        self.assertEqual(ig._cr.made[2:], ["http://r3:8888"])

    def test_flag_off_is_the_old_path(self):
        ig.IG_RELAY_ON = False
        with self.assertRaises(RuntimeError) as c:
            self.run_fetch(*self.direct_fail())
        self.assertIn("did not answer", str(c.exception))
        self.assertEqual(ig._cr.made, [None, None])
        self.assertEqual(self.route()["route"], "failed")

    def test_no_relays_configured_still_gets_the_direct_retry(self):
        ig.IG_RELAYS = []
        r = self.run_fetch(*(self.direct_fail() + [reading()]))
        self.assertEqual(r["video_url"], "https://cdn/v.mp4")
        self.assertEqual(self.route()["route"], "direct_retry")

    def test_relays_default_to_the_shazam_relays(self):
        import subprocess
        out = subprocess.run([sys.executable, "-c", "import ig; print(len(ig.IG_RELAYS), ig.IG_RELAY_ON)"],
                             cwd=os.path.dirname(os.path.abspath(__file__)), capture_output=True, text=True,
                             env=dict(os.environ, CRATE_SHAZAM_PROXIES="http://a:1, http://b:2",
                                      CRATE_IG_PROXIES="", CRATE_IG_RELAY=""))
        self.assertEqual(out.stdout.split(), ["2", "True"])
        out = subprocess.run([sys.executable, "-c", "import ig; print(len(ig.IG_RELAYS), ig.IG_RELAY_ON)"],
                             cwd=os.path.dirname(os.path.abspath(__file__)), capture_output=True, text=True,
                             env=dict(os.environ, CRATE_SHAZAM_PROXIES="http://a:1", CRATE_IG_PROXIES="http://c:3",
                                      CRATE_IG_RELAY="0"))
        self.assertEqual(out.stdout.split(), ["1", "False"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
