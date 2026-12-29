#!/usr/bin/env python3
"""Offline tests for zero-ig (Wed 16 Dec 2026): Instagram's own verdict (oEmbed) on a post no
logged-out read could see, the typed Unreadable error and its negative cache, the phone's read asked
again before every retry and before any error, and the paid route (off unless a key is set).
No network. Run: /usr/bin/python3 engine/test_ig_zero.py

Shapes replayed are the ones measured 16 Dec from the Mac's home IP and the Toronto test box:
  DayHqd3srh5  embed 200 noctx, GraphQL {"xig_polaris_media": null}, ruling 200 empty,
               oEmbed 400 {"message": "geoblock_required", "title": "People under 15 can't see this content"}
  Dd5RwwHomX9  oEmbed 404 {"message": "No Media Match"}
  DgtHas-...   (39-character private share link) oEmbed 403 {"message": "Private media"}
  Dg5V6EoIgvx  oEmbed 200 {"author_name": "sean.wd", ...}"""
import os, sys, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ig
from test_ig import (FakeSession, Resp, embed_html, gql, SM_VIDEO, PRODUCT_PHOTOS, failing, reading)


class OSession(FakeSession):
    """test_ig.FakeSession plus the oEmbed route."""
    def get(self, url, **kw):
        if "/oembed/" in url:
            return self._hit("oembed")
        return FakeSession.get(self, url, **kw)


class CR(object):
    def __init__(self, sessions, paid=None):
        self.sessions, self.made, self.paid, self.paid_calls = list(sessions), [], paid, []

    def Session(self, impersonate=None, proxies=None):
        self.made.append((proxies or {}).get("https"))
        return self.sessions.pop(0)

    def get(self, url, **kw):                  # module-level get: only the paid route uses it
        self.paid_calls.append((url, kw.get("params"), sorted((kw.get("headers") or {}).keys())))
        return self.paid if self.paid is not None else Resp(500, "")


AGE = Resp(400, "", {"message": "geoblock_required", "buttons": [],
                     "description": "This account has set limits on who can see their profile and content.",
                     "gating_type": "unappealable", "title": "People under 15 can't see this content",
                     "status": "fail"})
PUBLIC = Resp(200, "", {"version": "1.0", "author_name": "sean.wd", "media_id": "1_2"})
GONE = Resp(404, "", {"message": "No Media Match", "status": "fail"})
PRIVATE = Resp(403, "", {"message": "Private media", "status": "fail"})
RULING_EMPTY = Resp(200, "", {"title": "", "description": "", "status": "ok"})


def none_session(oembed, ruling=RULING_EMPTY):
    """DayHqd3srh5's shape: an embed with no context, GraphQL media null."""
    return OSession({"embed": Resp(200, "<html>The link to this photo or video may be broken</html>"),
                     "graphql": Resp(200, "", gql(media=False)), "ruling": ruling, "oembed": oembed})


def throttled():
    return OSession({"embed": Resp(429, "Please wait a few minutes"),
                     "graphql": Resp(200, "<!DOCTYPE html>", None),
                     "home": Resp(200, '<script id="__eqmc">{"l":"FRESH"}</script>')})


class Base(unittest.TestCase):
    URL = "https://www.instagram.com/reel/DayHqd3srh5/"

    def setUp(self):
        self.saved = dict((k, getattr(ig, k)) for k in (
            "_cr", "HAVE_CFFI", "IG_RELAY_ON", "IG_RELAYS", "IG_DIRECT_RETRY_S", "_tlog",
            "IG_PATIENCE_STEPS", "IG_PATIENCE_GAP", "IG_COOL_S", "IG_CACHE_H", "IG_NEG_S",
            "IG_PATIENCE_S", "IG_PAID_KEY", "IG_PAID_FOR", "IG_OEMBED"))
        self.env = {k: os.environ.pop(k, None) for k in ("IG_LOCAL_SESSION", "ADDIFY_SCAN_SLOTS")}
        ig.HAVE_CFFI, ig.IG_RELAY_ON, ig.IG_RELAYS, ig.IG_DIRECT_RETRY_S = True, True, [], 0
        ig.IG_PATIENCE_STEPS, ig.IG_PATIENCE_GAP, ig.IG_PATIENCE_S = (0.01, 0.02), 0.0, 60
        ig.IG_PAID_KEY, ig.IG_OEMBED = "", True
        ig._relay_next[0] = 0
        ig._REEL_CACHE.clear()
        ig._NEG_CACHE.clear()
        ig._COOL["until"] = 0.0
        self.rows = []
        ig._tlog = lambda stage, secs, **kw: self.rows.append(dict(kw, stage=stage))

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(ig, k, v)
        for k, v in self.env.items():
            if v is not None:
                os.environ[k] = v
        ig._REEL_CACHE.clear()
        ig._NEG_CACHE.clear()
        ig._COOL["until"] = 0.0

    def cr(self, *sessions, paid=None):
        ig._cr = CR(sessions, paid)
        return ig._cr

    def stage(self, name):
        return [r for r in self.rows if r["stage"] == name]


class Verdict(Base):
    def test_age_gated_reel_says_age_restricted_and_is_confirmed(self):
        self.cr(none_session(AGE))
        with self.assertRaises(ig.Unreadable) as c:
            ig.fetch_reel(self.URL)
        e = c.exception
        self.assertIn("age restricted", str(e))                    # crate.html's 'age' card
        self.assertIn("People under 15", str(e))
        self.assertEqual((e.kind, e.confirmed), ("age", True))
        self.assertIsInstance(e, RuntimeError)                     # every old except still holds

    def test_the_verdict_is_asked_once_per_scan(self):
        s = none_session(AGE)
        self.cr(s)
        with self.assertRaises(ig.Unreadable):
            ig.fetch_reel(self.URL)
        self.assertEqual(s.calls.count("oembed"), 1)
        self.assertEqual(s.calls.count("ruling"), 1)

    def test_deleted_and_private_verdicts(self):
        for resp, kind, words in ((GONE, "gone", "video is unavailable"),
                                  (PRIVATE, "private", "private")):
            self.rows = []
            self.cr(none_session(resp))
            with self.assertRaises(ig.Unreadable) as c:
                ig.fetch_reel(self.URL)
            self.assertEqual((c.exception.kind, c.exception.confirmed), (kind, True))
            self.assertIn(words, str(c.exception))

    def test_old_ruling_answers_still_win(self):
        self.cr(none_session(PUBLIC, ruling=Resp(404, "", {"status": "fail"})))
        with self.assertRaises(ig.Unreadable) as c:
            ig.fetch_reel(self.URL)
        self.assertEqual(c.exception.kind, "gone")

    def test_none_that_instagram_calls_public_goes_to_the_relays(self):
        ig.IG_RELAYS = ["http://r0:8888"]
        c = self.cr(none_session(PUBLIC), reading())
        r = ig.fetch_reel(self.URL)
        self.assertEqual(r["video_url"], "https://cdn/v.mp4")
        self.assertEqual(c.made, [None, "http://r0:8888"])
        self.assertEqual(self.stage("ig_try")[0]["verdict"], "public")
        self.assertEqual(self.stage("ig_route")[0]["route"], "relay")

    def test_none_that_instagram_calls_public_is_not_negative_cached(self):
        ig.IG_PATIENCE_S = 0
        # direct: none, oEmbed public -> fail; no relay; the generic line, unconfirmed
        self.cr(none_session(PUBLIC), none_session(PUBLIC))
        with self.assertRaises(RuntimeError) as c:
            ig.get_reel(self.URL)
        self.assertIn("did not answer", str(c.exception))
        self.assertEqual(ig._NEG_CACHE, {})

    def test_oembed_off_switch_is_the_old_wording(self):
        ig.IG_OEMBED = False
        s = none_session(AGE)
        self.cr(s)
        with self.assertRaises(ig.Unreadable) as c:
            ig.fetch_reel(self.URL)
        self.assertIn("private, region-locked, or unavailable", str(c.exception))
        self.assertNotIn("oembed", s.calls)
        self.assertFalse(c.exception.confirmed)

    def test_photo_and_busy_kinds(self):
        self.assertEqual(ig._unreadable("X", "photo", None).kind, "photo")
        self.assertTrue(ig._unreadable("X", "photo", None).confirmed)
        b = ig._unreadable("X", "fail", None)
        self.assertEqual((b.kind, b.confirmed), ("busy", False))
        self.assertIn("did not answer", str(b))


class NegCache(Base):
    def test_confirmed_verdict_is_kept_with_its_kind(self):
        c = self.cr(none_session(AGE))
        for _ in range(2):
            with self.assertRaises(ig.Unreadable) as e:
                ig.get_reel(self.URL)
            self.assertEqual(e.exception.kind, "age")
        self.assertEqual(len(c.made), 1)
        self.assertEqual(self.stage("ig_cache")[0]["kind"], "neg")

    def test_unconfirmed_verdict_is_not_kept(self):
        ig.IG_OEMBED = False
        c = self.cr(none_session(AGE), none_session(AGE))
        for _ in range(2):
            with self.assertRaises(ig.Unreadable):
                ig.get_reel(self.URL)
        self.assertEqual(len(c.made), 2)
        self.assertEqual(self.stage("ig_cache"), [])


class Phone(Base):
    PHONE_R = {"code": "DayHqd3srh5", "video_url": "https://scontent.cdninstagram.com/v.mp4",
               "music": {"title": "Song"}, "phone": True, "via": "phone_embed"}

    def late_phone(self, after_calls):
        """A phone callable whose read lands after `after_calls` asks (the first is the full wait)."""
        calls = []

        def phone(code, timeout=None):
            calls.append(timeout)
            if len(calls) > after_calls:
                return dict(self.PHONE_R), None
            return None, "timeout"
        return phone, calls

    def test_phone_first_and_never_cached(self):
        phone, calls = self.late_phone(0)
        c = self.cr()
        r = ig.get_reel(self.URL, phone=phone)
        self.assertTrue(r["phone"])
        self.assertEqual(c.made, [])                       # the server never asked Instagram
        self.assertEqual(ig._REEL_CACHE, {})

    def test_a_late_phone_read_beats_a_did_not_answer(self):
        ig.IG_PATIENCE_S = 0
        phone, calls = self.late_phone(1)
        self.cr(throttled(), throttled())
        r = ig.get_reel(self.URL, phone=phone)
        self.assertTrue(r["phone"])
        self.assertEqual(calls, [None, 0])                 # full wait, then a no-wait look
        row = [x for x in self.stage("ig_route") if x["route"] == "phone"][0]
        self.assertTrue(row["late"])

    def test_a_late_phone_read_beats_a_definite_answer(self):
        phone, calls = self.late_phone(1)
        self.cr(none_session(AGE))
        r = ig.get_reel(self.URL, phone=phone)
        self.assertTrue(r["phone"])
        self.assertEqual(ig._NEG_CACHE, {})

    def test_patience_waits_on_the_phone_slot(self):
        phone, calls = self.late_phone(2)
        # try 1 fails; its no-wait look finds nothing; the patience wait on the slot gets the read
        self.cr(throttled(), throttled())
        r = ig.get_reel(self.URL, phone=phone)
        self.assertTrue(r["phone"])
        self.assertEqual(calls[:2], [None, 0])
        self.assertGreater(calls[2], 0)

    def test_an_old_phone_callable_without_timeout_still_works(self):
        ig.IG_PATIENCE_S = 0
        asked = []
        self.cr(throttled(), throttled())
        with self.assertRaises(RuntimeError) as c:
            ig.get_reel(self.URL, phone=lambda code: asked.append(code) or (None, "timeout"))
        self.assertIn("did not answer", str(c.exception))
        self.assertEqual(asked, ["DayHqd3srh5"])


class Paid(Base):
    URL = "https://www.instagram.com/p/Dgpkhf4HMKn/"
    ITEM = {"pk": 4046926371813638823, "media_type": 8, "user": {"username": "bilalalvi007"},
            "music_metadata": {"music_info": {"music_asset_info": {
                "title": "Song", "display_artist": "Artist", "audio_cluster_id": "77",
                "progressive_download_url": "https://scontent.cdninstagram.com/a.m4a"}}}}

    def photo(self):
        return OSession({"embed": Resp(200, embed_html({"__typename": "GraphSidecar"})),
                         "graphql": Resp(200, "", gql(PRODUCT_PHOTOS))})

    def test_off_without_a_key(self):
        c = self.cr(self.photo())
        with self.assertRaises(ig.Unreadable) as e:
            ig.get_reel(self.URL)
        self.assertEqual(e.exception.kind, "photo")
        self.assertEqual(c.paid_calls, [])
        self.assertEqual(self.stage("ig_paid"), [])

    def test_photo_post_song_from_the_paid_route(self):
        ig.IG_PAID_KEY, ig.IG_PAID_FOR = "k", {"photo", "age"}
        c = self.cr(self.photo(), paid=Resp(200, "", {"items": [self.ITEM], "status": "ok"}))
        r = ig.get_reel(self.URL)
        self.assertEqual(r["audio_url"], "https://scontent.cdninstagram.com/a.m4a")
        self.assertEqual((r["music"]["title"], r["music"]["artist"]), ("Song", "Artist"))
        self.assertEqual(r["via"], "paid")
        url, params, hdrs = c.paid_calls[0]
        self.assertEqual(params, {"code": "Dgpkhf4HMKn"})
        self.assertIn("x-access-key", hdrs)
        self.assertTrue(self.stage("ig_paid")[0]["ok"])
        self.assertNotIn("k", [v for row in self.rows for v in row.values() if isinstance(v, str)])

    def test_paid_failure_keeps_the_free_answer(self):
        ig.IG_PAID_KEY, ig.IG_PAID_FOR = "k", {"photo"}
        self.cr(self.photo(), paid=Resp(401, "", {"detail": "bad key"}))
        with self.assertRaises(ig.Unreadable) as e:
            ig.get_reel(self.URL)
        self.assertEqual(e.exception.kind, "photo")
        self.assertEqual(self.stage("ig_paid")[0]["why"], "http 401")

    def test_paid_not_used_for_kinds_it_does_not_cover(self):
        ig.IG_PAID_KEY, ig.IG_PAID_FOR = "k", {"photo"}
        c = self.cr(none_session(AGE))
        with self.assertRaises(ig.Unreadable):
            ig.get_reel("https://www.instagram.com/reel/DayHqd3srh5/")
        self.assertEqual(c.paid_calls, [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
