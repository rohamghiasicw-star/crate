"""SEND TO A FRIEND 2026-12-15: sharelink.py (create, dedupe, guards, page). Offline, stdlib only.
Usage: /usr/bin/python3 test_sharelink.py"""
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sharelink as SL

SC = "https://soundcloud.com/forss/flickermood"


class ShareLink(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        SL.PATH = os.path.join(self.d, "shares.sqlite"); SL._DB = None

    def tearDown(self):
        if SL._DB is not None:
            SL._DB.close()
        SL._DB = None

    def test_create_and_dedupe(self):
        a = SL.create({"title": "Flickermood", "by": "Forss", "kind": "exact", "link": SC})
        b = SL.create({"title": "Flickermood", "by": "Forss", "kind": "exact", "link": SC})
        self.assertTrue(a["ok"]); self.assertEqual(a["id"], b["id"])
        self.assertTrue(a["url"].endswith("/s/" + a["id"]))
        self.assertEqual(SL.get(a["id"])["link"], SC)

    def test_guards(self):
        r = SL.create({"title": "<b>x</b>", "kind": "nope", "art": "javascript:alert(1)",
                       "link": "https://evil.example/p"})
        s = SL.get(r["id"])
        self.assertEqual(s["link"], ""); self.assertEqual(s["art"], ""); self.assertEqual(s["kind"], "song")
        self.assertNotIn("<b>x</b>", SL.page(s)); self.assertIn("&lt;b&gt;x&lt;/b&gt;", SL.page(s))
        self.assertFalse(SL.create({"title": ""})["ok"])
        self.assertIsNone(SL.get("../etc")); self.assertIsNone(SL.get("zzzzzzz"))

    def test_embeds(self):
        self.assertTrue(SL.embed(SC)[0].startswith("https://w.soundcloud.com/player/"))
        self.assertIn("/embed/dQw4w9WgXcQ", SL.embed("https://www.youtube.com/watch?v=dQw4w9WgXcQ")[0])
        self.assertIn("/embed/track/4uLU6hMCjMI75M1A2tKUQC",
                      SL.embed("https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC")[0])
        self.assertEqual(SL.embed("https://open.spotify.com/search/geeked")[0], "")

    def test_page_tag_and_cta(self):
        r = SL.create({"title": "Geeked", "by": "West Coast 4 Life", "kind": "exact", "link": SC})
        p = SL.page(SL.get(r["id"]))
        for want in ("Your friend found this with Addify", "Exact edit from the reel",
                     "/get?src=share", "Get Addify &middot; 3 free scans", 'property="og:title"'):
            self.assertIn(want, p)

    def test_cta_follows_free_scans(self):
        # FREE SCANS 1219: the friend's page offers what CRATE_FREE_SCANS gives (onbflags), 4 as decided
        import onbflags
        try:
            onbflags.reload({"CRATE_FREE_SCANS": "4"})
            r = SL.create({"title": "Geeked", "by": "West Coast 4 Life", "kind": "song", "link": SC})
            p = SL.page(SL.get(r["id"]))
            self.assertIn("Get Addify &middot; 4 free scans", p)
            self.assertNotIn("3 free scans", p)
        finally:
            onbflags.reload({})


if __name__ == "__main__":
    unittest.main()
