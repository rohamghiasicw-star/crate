#!/usr/bin/env python3
"""Offline tests for ig.py's 2026-12-13 layer on top of the relay fallback (no network):
the relay leak, what Instagram said on every attempt, get_reel's reel cache, cooldown and
patience, and the server-mode default of the login backup. Run: python3 test_ig_cache.py

test_ig.py (the relay agent's file) is left as it was and must still pass on its own."""
import os, sys, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ig
from test_ig import (FakeSession, Resp, embed_html, gql, SM_VIDEO, SM_BLOCKED, PRODUCT_REEL,
                     PRODUCT_PHOTOS, failing, reading)


class CountingCR(object):
    """Like test_ig.FakeCR, plus a module-level get() that records any request made with NO
    session (no proxy): the relay leak sent exactly such a request from the droplet's IP."""
    def __init__(self, sessions):
        self.sessions = list(sessions)
        self.made = []
        self.gets = []

    def Session(self, impersonate=None, proxies=None):
        self.made.append((proxies or {}).get("https"))
        return self.sessions.pop(0)

    def get(self, url, **kw):
        self.gets.append(url)
        return Resp(429, "Please wait a few minutes")


def direct_fail():
    s2 = FakeSession({"home": Resp(200, '<script id="__eqmc">{"l":"FRESH"}</script>'),
                      "graphql": Resp(200, "<!DOCTYPE html>", None)})
    return [failing(), s2]


def reading_oe(hours):
    sm = dict(SM_VIDEO, video_url="https://scontent/v.mp4?_nc_ht=x&oe=%X&_nc_sid=y"
              % int(time.time() + hours * 3600))
    return FakeSession({"embed": Resp(200, embed_html(sm))})


class Base(unittest.TestCase):
    RELAYS = ["http://r%d:8888" % i for i in range(5)]

    def setUp(self):
        self.saved = dict((k, getattr(ig, k)) for k in (
            "_cr", "HAVE_CFFI", "IG_RELAY_ON", "IG_RELAYS", "IG_DIRECT_RETRY_S", "_tlog",
            "IG_PATIENCE_STEPS", "IG_PATIENCE_GAP", "IG_COOL_S", "IG_CACHE_H", "IG_NEG_S",
            "IG_PATIENCE_S"))
        self.env = {k: os.environ.pop(k, None) for k in (
            "IG_LOCAL_SESSION", "CRATE_IG_COOKIE_REEL", "ADDIFY_SCAN_SLOTS")}
        ig.HAVE_CFFI = True
        ig.IG_RELAY_ON, ig.IG_RELAYS, ig.IG_DIRECT_RETRY_S = True, list(self.RELAYS), 0.01
        ig.IG_PATIENCE_STEPS, ig.IG_PATIENCE_GAP = (0.01, 0.02), 0.0
        ig._relay_next[0] = 0
        ig._REEL_CACHE.clear()
        ig._NEG_CACHE.clear()
        ig._COOL["until"] = 0.0
        ig.set_wait_note(None)
        self.rows = []
        ig._tlog = lambda stage, secs, **kw: self.rows.append(dict(kw, stage=stage))

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(ig, k, v)
        for k, v in self.env.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        ig._REEL_CACHE.clear()
        ig._NEG_CACHE.clear()
        ig._COOL["until"] = 0.0
        ig.set_wait_note(None)

    def cr(self, *sessions):
        ig._cr = CountingCR(sessions)
        return ig._cr

    def stage(self, name):
        return [r for r in self.rows if r["stage"] == name]


class LeakAndStatus(Base):
    def test_relay_with_no_page_never_refetches_without_the_proxy(self):
        relay_dead = FakeSession({"embed": Resp(429, "slow down"),
                                  "graphql": Resp(200, "<!DOCTYPE html>", None)})
        c = self.cr(*(direct_fail() + [relay_dead, reading()]))
        r = ig.fetch_reel("https://www.instagram.com/reel/Dg5V6EoIgvx/")
        self.assertEqual(r["video_url"], "https://cdn/v.mp4")
        self.assertEqual(c.gets, [])             # 0 requests from this IP outside a session

    def test_direct_failure_costs_four_requests_and_no_bare_refetch(self):
        ig.IG_RELAYS = []
        ig.IG_DIRECT_RETRY_S = 0
        a, b = direct_fail()
        c = self.cr(a, b)
        with self.assertRaises(RuntimeError):
            ig.fetch_reel("https://www.instagram.com/reel/Dg5V6EoIgvx/")
        # embed + GraphQL, then home + GraphQL with a fresh identity: was 5 (+ the bare embed)
        self.assertEqual(len(a.calls) + len(b.calls), 4)
        self.assertEqual(c.gets, [])

    def test_every_attempt_logs_what_instagram_said(self):
        self.cr(*(direct_fail() + [reading()]))
        ig.fetch_reel("https://www.instagram.com/reel/Dg5V6EoIgvx/")
        tries = self.stage("ig_try")
        self.assertEqual(tries[0]["route"], "direct")
        self.assertEqual((tries[0]["embed_st"], tries[0]["embed_kind"]), (429, "http"))
        self.assertEqual((tries[0]["gql_st"], tries[0]["gql_kind"]), (200, "html"))
        self.assertEqual(tries[0]["gql2_kind"], "html")
        route = self.stage("ig_route")[0]
        self.assertEqual((route["route"], route["embed_st"], route["block"]), ("relay", 429, True))

    def test_login_redirect_is_a_block(self):
        r = Resp(200, "<html>login</html>")
        r.url = "https://www.instagram.com/accounts/login/?next=/reel/X/"
        info = {}
        self.assertIsNone(ig._embed_page("X", FakeSession({"embed": r}), info=info))
        self.assertEqual(info["embed_kind"], "login")
        self.assertTrue(ig._blocked(info))
        self.assertFalse(ig._blocked({"embed_st": 200, "embed_kind": "noctx"}))

    def test_good_page_kind_is_ctx(self):
        info = {}
        ig._embed_page("X", reading(), info=info)
        self.assertEqual((info["embed_st"], info["embed_kind"]), (200, "ctx"))


class Cache(Base):
    URL = "https://www.instagram.com/reel/DeXagCbtScT/"

    def test_second_scan_of_a_reel_asks_instagram_nothing(self):
        c = self.cr(reading_oe(33))
        r1 = ig.get_reel(self.URL)
        r2 = ig.get_reel(self.URL)
        self.assertEqual(r1, r2)
        self.assertEqual(len(c.made), 1)
        self.assertEqual(self.stage("ig_cache")[0]["kind"], "hit")
        r2["video_url"] = "mutated"
        self.assertNotEqual(ig.get_reel(self.URL)["video_url"], "mutated")   # a copy each time

    def test_ttl_is_24h_or_the_link_expiry_minus_an_hour(self):
        now = time.time()
        self.assertAlmostEqual(ig._cache_ttl({"video_url": "https://s/v.mp4?oe=%X" % int(now + 33 * 3600)}, now),
                               24 * 3600, delta=5)
        self.assertAlmostEqual(ig._cache_ttl({"video_url": "https://s/v.mp4?oe=%X" % int(now + 3 * 3600)}, now),
                               2 * 3600, delta=5)
        self.assertEqual(ig._cache_ttl({"video_url": "https://cdn/v.mp4"}, now), 3600.0)

    def test_a_link_about_to_expire_is_not_kept(self):
        c = self.cr(reading_oe(1.01), reading_oe(1.01))
        ig.get_reel(self.URL)
        ig.get_reel(self.URL)
        self.assertEqual(len(c.made), 2)

    def test_did_not_answer_is_never_kept(self):
        ig.IG_PATIENCE_S = 0
        c = self.cr(*(direct_fail() + [failing()] * 3 + [reading()]))
        with self.assertRaises(RuntimeError) as e:
            ig.get_reel(self.URL)
        self.assertIn("did not answer", str(e.exception))
        self.assertEqual(ig._NEG_CACHE, {})
        ig._COOL["until"] = 0.0
        self.assertEqual(ig.get_reel(self.URL)["video_url"], "https://cdn/v.mp4")

    def test_a_definite_answer_is_kept_ten_minutes(self):
        s = FakeSession({"embed": Resp(200, embed_html({"__typename": "GraphSidecar"})),
                         "graphql": Resp(200, "", gql(PRODUCT_PHOTOS))})
        c = self.cr(s)
        for _ in range(2):
            with self.assertRaises(RuntimeError) as e:
                ig.get_reel(self.URL)
            self.assertIn("photo post", str(e.exception))
        self.assertEqual(len(c.made), 1)
        self.assertEqual(self.stage("ig_cache")[0]["kind"], "neg")

    def test_cache_off_switch(self):
        ig.IG_CACHE_H = 0
        c = self.cr(reading_oe(33), reading_oe(33))
        ig.get_reel(self.URL)
        ig.get_reel(self.URL)
        self.assertEqual(len(c.made), 2)


class Cooldown(Base):
    def test_a_block_sends_the_next_scans_straight_to_the_relays(self):
        ig.IG_PATIENCE_S = 0
        c = self.cr(*(direct_fail() + [reading()] + [reading()]))
        ig.get_reel("https://www.instagram.com/reel/Dg5V6EoIgvx/")
        self.assertGreater(ig.cool_left(), 170)
        self.assertEqual(self.stage("ig_cool")[0]["stage"], "ig_cool")
        n = len(c.made)
        ig.get_reel("https://www.instagram.com/reel/DfOQ03kpoMn/")
        self.assertEqual(c.made[n:], ["http://r3:8888"])          # the next relay; no direct session
        route = self.stage("ig_route")[-1]
        self.assertEqual((route["route"], route["direct"]), ("relay", False))

    def test_no_block_no_cooldown(self):
        s = FakeSession({"embed": Resp(200, embed_html(SM_BLOCKED, blocked=True)),
                         "graphql": Resp(200, "", gql(PRODUCT_REEL))})
        self.cr(s)
        ig.get_reel("https://www.instagram.com/reel/Dg5V6EoIgvx/")
        self.assertEqual(ig.cool_left(), 0.0)

    def test_cooling_with_every_relay_failing_never_touches_this_ip(self):
        ig.IG_PATIENCE_S = 0
        ig._COOL["until"] = time.time() + 100
        c = self.cr(failing(), failing(), failing())
        with self.assertRaises(RuntimeError) as e:
            ig.get_reel("https://www.instagram.com/reel/Dg5V6EoIgvx/")
        self.assertIn("did not answer", str(e.exception))
        self.assertNotIn(None, c.made)                              # no direct, no direct retry
        self.assertEqual(c.gets, [])

    def test_cooldown_off_switch(self):
        ig.IG_COOL_S = 0
        ig.IG_PATIENCE_S = 0
        self.cr(*(direct_fail() + [reading()]))
        ig.get_reel("https://www.instagram.com/reel/Dg5V6EoIgvx/")
        self.assertEqual(ig.cool_left(), 0.0)


class Patience(Base):
    def test_a_later_pass_through_fresh_relays_reads_it(self):
        notes = []
        ig.set_wait_note(notes.append)
        # try 1: direct fails, 3 relays fail, cooling now so no direct retry  ->  try 2: relay 4 reads
        c = self.cr(*(direct_fail() + [failing(), failing(), failing(), reading()]))
        r = ig.get_reel("https://www.instagram.com/reel/Dg5V6EoIgvx/")
        self.assertEqual(r["video_url"], "https://cdn/v.mp4")
        self.assertEqual(c.made[2:], ["http://r0:8888", "http://r1:8888", "http://r2:8888",
                                      "http://r3:8888"])
        self.assertEqual(notes, ["Instagram is slow, still trying (1)"])
        p = self.stage("ig_patience")[0]
        self.assertEqual((p["tries"], p["ok"]), (2, True))

    def test_three_tries_then_the_error_card(self):
        sessions = direct_fail() + [failing()] * 3 + [failing()] * 3 + [failing()] * 3
        self.cr(*sessions)
        with self.assertRaises(RuntimeError) as e:
            ig.get_reel("https://www.instagram.com/reel/Dg5V6EoIgvx/")
        self.assertIn("did not answer", str(e.exception))
        p = self.stage("ig_patience")[0]
        self.assertEqual((p["tries"], p["ok"]), (3, False))

    def test_without_relays_and_without_a_block_it_asks_this_ip_again(self):
        ig.IG_RELAYS = []
        ig.IG_DIRECT_RETRY_S = 0
        quiet = lambda: FakeSession({"embed": Resp(200, "<html>no context</html>"),
                                     "graphql": Resp(200, "<!DOCTYPE html>", None),
                                     "home": Resp(200, "<html></html>")})
        c = self.cr(quiet(), quiet(), reading())   # direct, its fresh-identity retry, then try 2
        r = ig.get_reel("https://www.instagram.com/reel/Dg5V6EoIgvx/")
        self.assertEqual(r["video_url"], "https://cdn/v.mp4")
        self.assertEqual(c.made, [None, None, None])
        self.assertEqual(ig.cool_left(), 0.0)          # a page with no context is not a block

    def test_patience_off_switch(self):
        ig.IG_PATIENCE_S = 0
        self.cr(*(direct_fail() + [failing()] * 3))
        with self.assertRaises(RuntimeError):
            ig.get_reel("https://www.instagram.com/reel/Dg5V6EoIgvx/")
        self.assertEqual(self.stage("ig_patience")[0]["tries"], 1)


class LoginBackup(Base):
    def test_default_off_in_server_mode_on_elsewhere(self):
        self.assertTrue(ig._cookie_reel_on())
        os.environ["ADDIFY_SCAN_SLOTS"] = "3"
        self.assertFalse(ig._cookie_reel_on())
        os.environ["CRATE_IG_COOKIE_REEL"] = "1"
        self.assertTrue(ig._cookie_reel_on())
        os.environ.pop("ADDIFY_SCAN_SLOTS")
        os.environ["CRATE_IG_COOKIE_REEL"] = "0"
        self.assertFalse(ig._cookie_reel_on())

    def test_server_mode_never_sends_the_session_on_a_failure(self):
        os.environ["IG_LOCAL_SESSION"] = "1"
        os.environ["ADDIFY_SCAN_SLOTS"] = "3"
        ig.IG_PATIENCE_S = 0
        called = []
        saved = ig._cookie_reel
        ig._cookie_reel = lambda url: called.append(url) or {}
        try:
            self.cr(*(direct_fail() + [failing()] * 3 + [failing()]))
            with self.assertRaises(RuntimeError):
                ig.get_reel("https://www.instagram.com/reel/Dg5V6EoIgvx/")
        finally:
            ig._cookie_reel = saved
        self.assertEqual(called, [])

    def test_mac_login_backup_waits_for_the_last_try_on_a_failure(self):
        os.environ["IG_LOCAL_SESSION"] = "1"
        called = []
        saved = ig._cookie_reel
        ig._cookie_reel = lambda url: called.append(len(self.stage("ig_route"))) or {
            "video_url": "https://login/v.mp4", "music": None}
        try:
            self.cr(*(direct_fail() + [failing()] * 3 + [failing()] * 3 + [failing()] * 3))
            r = ig.get_reel("https://www.instagram.com/reel/Dg5V6EoIgvx/")
        finally:
            ig._cookie_reel = saved
        self.assertEqual(r["video_url"], "https://login/v.mp4")
        self.assertEqual(called, [3])                      # once, after the third try


if __name__ == "__main__":
    unittest.main(verbosity=1)
