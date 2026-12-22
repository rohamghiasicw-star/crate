"""ONBOARDING 1214: /onb/flags (onbflags.py) with owners.who. Offline, stdlib only. Usage: /usr/bin/python3 test_onbflags.py"""
import hashlib, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import onbflags as F
import owners as O

CODE = "addify-owner-" + "T" * 43           # a test code, never a real one
OTHER = "addify-owner-" + "U" * 43


HAVE_EX = os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "onb_ex", "examples.json"))

class H:                                    # the bit of a request handler owners.who reads
    def __init__(self, cookie): self.headers = {"Cookie": cookie} if cookie else {}


class OnbFlags(unittest.TestCase):
    def setUp(self):
        O.reload({"ADDIFY_OWNER_KEYS": "tester:" + hashlib.sha256(CODE.encode()).hexdigest()})

    def tearDown(self):
        O.reload({}); F.reload({})

    def ask(self, mode, cookie):
        F.reload({} if mode is None else {"CRATE_ONB_TRYIT": mode})
        return F.flags(O.who(H(cookie)))["tryit"]

    def test_default_off_for_everyone(self):
        self.assertFalse(self.ask(None, None))
        self.assertFalse(self.ask(None, "addify_o=" + CODE))
        self.assertFalse(self.ask("0", "addify_o=" + CODE))

    def test_owners_mode(self):
        self.assertTrue(self.ask("owners", "addify_o=" + CODE))
        self.assertFalse(self.ask("owners", None))
        self.assertFalse(self.ask("owners", "addify_o=" + OTHER))     # right shape, not an owner's
        self.assertFalse(self.ask("owners", "addify_o=hello"))

    def test_everyone_mode(self):
        self.assertTrue(self.ask("1", None)); self.assertTrue(self.ask("all", None))

    def test_unknown_value_is_off(self):
        self.assertFalse(self.ask("yes", "addify_o=" + CODE))

    def test_free_scans_switch(self):
        # FREE SCANS 1219: CRATE_FREE_SCANS rides on the same answer; default 3, a whole number 1 to 50, else 3
        F.reload({}); self.assertEqual(F.flags(None)["free_scans"], 3)
        F.reload({"CRATE_FREE_SCANS": "4"}); self.assertEqual(F.flags(None)["free_scans"], 4); self.assertEqual(F.free_scans(), 4)
        F.reload({"CRATE_FREE_SCANS": " 4 ", "CRATE_ONB_TRYIT": "all"}); self.assertEqual(F.flags(None), {"tryit": True, "free_scans": 4, "onb_pw": True})
        for bad in ("0", "-2", "51", "four", "", "3.5"):
            F.reload({"CRATE_FREE_SCANS": bad}); self.assertEqual(F.flags(None)["free_scans"], 3, bad)

    def test_onboarding_paywall_switch(self):
        # ONBOARDING PAYWALL OFF 1222: on unless CRATE_ONB_PAYWALL is 0 or off
        for v, want in ((None, True), ("1", True), ("", True), ("0", False), (" off ", False), ("OFF", False)):
            F.reload({} if v is None else {"CRATE_ONB_PAYWALL": v}); self.assertIs(F.flags(None)["onb_pw"], want, v)

    @unittest.skipUnless(HAVE_EX, "onb_ex/ is not on this machine (never committed)")
    def test_examples_switch(self):
        # ONBOARDING EXAMPLES 1222: off by default; owners only; everyone; and only for a phone that asks (?ex=1)
        F.reload({"CRATE_ONB_TRYIT": "all"}); self.assertNotIn("examples", F.flags("roham"))
        F.reload({"CRATE_ONB_TRYIT": "all", "CRATE_ONB_EXAMPLES": "owners"})
        self.assertNotIn("examples", F.flags(None)); self.assertEqual(len(F.flags("roham")["examples"]), 3)
        F.reload({"CRATE_ONB_TRYIT": "all", "CRATE_ONB_EXAMPLES": "1"})
        self.assertEqual(len(F.flags(None)["examples"]), 3); self.assertNotIn("examples", F.flags(None, ex=False))
        for r in F.flags(None)["examples"]:
            self.assertEqual(F.clip(r["clip"])[0], 200, r["clip"])     # every reel has its clip in onb_ex/

    @unittest.skipUnless(HAVE_EX, "onb_ex/ is not on this machine (never committed)")
    def test_clip_ranges(self):
        # an iPhone's player asks for bytes=0-1 first; the parts must join to the whole file
        F.reload({"CRATE_ONB_TRYIT": "all", "CRATE_ONB_EXAMPLES": "1"}); p = F.flags(None)["examples"][0]["clip"]
        full = F.clip(p)[2]; n = len(full)
        c, h, b = F.clip(p, "bytes=0-1"); self.assertEqual((c, len(b), dict(h)["Content-Range"]), (206, 2, "bytes 0-1/%d" % n))
        self.assertEqual(F.clip(p, "bytes=0-999")[2] + F.clip(p, "bytes=1000-")[2], full)
        self.assertEqual(F.clip(p, "bytes=-7")[2], full[-7:]); self.assertEqual(F.clip(p, "bytes=%d-" % n)[0], 416)
        for bad in ("/onb/ex/../server.mp4", "/onb/ex/zzzzzz.mp4", "/onb/ex/", "/onb/ex/%s.py" % p[8:19]):
            self.assertEqual(F.clip(bad)[0], 404, bad)
        F.reload({}); self.assertEqual(F.clip(p)[0], 404)              # switch off, no clips

    def test_no_owner_keys_on_the_box(self):
        O.reload({})
        self.assertFalse(self.ask("owners", "addify_o=" + CODE))


if __name__ == "__main__":
    unittest.main(verbosity=1)
