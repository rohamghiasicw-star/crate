#!/usr/bin/env python3
"""Offline tests for PUSH (push.py, CRATE_PUSH): one notification when a hunt the user left ends.
No network: the HTTP sender is replaced, keys are generated in a temp dir.
Run: /usr/bin/python3 engine/test_push.py

Covers: flag off = nothing (no bind, 404s); slot binding; arm checks (id, token shape, platform,
sender configured, unknown hunt); one send per hunt, token dropped after it, arm after the end sends
at once, forget stops it; the message (crown vs no crown); the APNs ES256 provider token verifies
with the public key and the request carries topic, push type and the device path; FCM's OAuth grant
and v1 message; one retry on 5xx/network only; TTLs; logs never carry a whole token; and server.py
wiring (/health block only when on, /push/* routes, the stream worker reporting the end).
ASK EARLY (CRATE_PUSH_ASK_EARLY): /health push.ask_early only when on; with it on, every send waits
EARLY_HOLD_S (the end, and an arm after the end) and a forget inside the hold sends nothing; the
forget log says whether it took back a finished hunt; flag off keeps the old block, timing and log."""
import base64, http.client, json, os, sys, tempfile, threading, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="push.")
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "CRATE_PERSIST_CACHE": "0", "PORT": "8992", "ADDIFY_X_ALERT": "0",
                   "CRATE_TIMING": os.path.join(TMP, "tlog.jsonl")})
for _k in ("CRATE_PUSH", "CRATE_PUSH_APNS_KEY", "CRATE_PUSH_APNS_KEY_ID", "CRATE_PUSH_APNS_TEAM_ID",
           "CRATE_PUSH_FCM_SA", "CRATE_PUSH_ASK_EARLY", "CRATE_PUSH_EARLY_HOLD_S"):
    os.environ.pop(_k, None)
sys.path.insert(0, HERE)
import push as PUSH            # noqa: E402

from cryptography.hazmat.primitives import hashes, serialization          # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa     # noqa: E402
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature  # noqa: E402

PN = "n" + "ab" * 16
LINK = "https://www.instagram.com/reel/Dg5V6EoIgvx/"
IOS_TOK = "a1b2c3d4" * 8
AND_TOK = "dXk1:APA91b" + "Q" * 140
CROWN = {"result": "found", "base_song": "Feel it", "base_artist": "d4vd",
         "exact": {"url": "https://soundcloud.com/x/feel-it-slowed", "title": "Feel it (Slowed + Reverb)"},
         "closest": {"kind": "crown"}}

EC_KEY = ec.generate_private_key(ec.SECP256R1())
P8 = os.path.join(TMP, "AuthKey_TEST123456.p8")
with open(P8, "wb") as f:
    f.write(EC_KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption()))
RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
SA = os.path.join(TMP, "sa.json")
with open(SA, "w") as f:
    json.dump({"type": "service_account", "project_id": "addify-test", "client_email": "push@addify-test.iam",
               "token_uri": "https://oauth2.googleapis.com/token",
               "private_key": RSA_KEY.private_bytes(serialization.Encoding.PEM,
                                                    serialization.PrivateFormat.PKCS8,
                                                    serialization.NoEncryption()).decode()}, f)


def b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class Rows(object):
    def __init__(self):
        self.rows = []

    def __call__(self, stage, dur, **kw):
        kw["stage"] = stage
        self.rows.append(kw)


class Net(object):
    """Stands in for push._http_post. `answers` is a list of (status, text) popped per call."""
    def __init__(self, answers=None):
        self.calls, self.answers, self.ev = [], list(answers or []), threading.Event()

    def __call__(self, url, data, headers, h2=False, timeout=10.0):
        self.calls.append({"url": url, "data": data, "headers": headers, "h2": h2})
        self.ev.set()
        if self.answers:
            a = self.answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
        return 200, ""


class Base(unittest.TestCase):
    def setUp(self):
        self.saved = {k: getattr(PUSH, k) for k in ("ON", "APNS_KEY", "APNS_KEY_ID", "APNS_TEAM_ID",
                                                   "FCM_SA", "_http_post", "_tlog", "TTL_S",
                                                   "RESULT_TTL_S", "_send_async", "ASK_EARLY",
                                                   "EARLY_HOLD_S", "_send_held")}
        PUSH._reset_for_tests()
        PUSH.ON = True
        PUSH.APNS_KEY, PUSH.APNS_KEY_ID, PUSH.APNS_TEAM_ID = P8, "TEST123456", "TEAM123456"
        PUSH.FCM_SA = SA
        self.net = Net()
        PUSH._http_post = self.net
        self.rows = Rows()
        PUSH._tlog = self.rows
        PUSH._send_async = PUSH._send          # synchronous in tests
        PUSH.ASK_EARLY = False

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(PUSH, k, v)
        PUSH._reset_for_tests()

    def arm(self, platform="ios", token=IOS_TOK, pn=PN, env="production"):
        return PUSH.arm({"pn": pn, "token": token, "platform": platform, "env": env})


class Off(unittest.TestCase):
    def test_default_is_off(self):
        self.assertFalse(PUSH._flag("CRATE_PUSH_NOPE", False))
        self.assertFalse(PUSH.ON)
        self.assertFalse(PUSH.ASK_EARLY)
        self.assertEqual(PUSH.EARLY_HOLD_S, 5.0)

    def test_flag_off_binds_nothing_and_routes_are_404(self):
        self.assertIsNone(PUSH.bind(PN, LINK))
        self.assertEqual(PUSH.http_post("/push/arm", b'{"pn":"x"}')[0], 404)
        self.assertEqual(PUSH.http_post("/push/forget", b'{"pn":"x"}')[0], 404)
        self.assertEqual(PUSH.http_get({"pn": [PN]})[0], 404)


class Slots(Base):
    def test_bad_ids_bind_nothing(self):
        for bad in ("", "n123", "p" + "ab" * 16, "n" + "AB" * 16, PN + "0", None):
            self.assertIsNone(PUSH.bind(bad, LINK))
        self.assertIsNone(PUSH.bind(PN, ""))

    def test_same_id_same_link_only(self):
        self.assertEqual(PUSH.bind(PN, LINK), PN)
        self.assertEqual(PUSH.bind(PN, LINK), PN)
        self.assertIsNone(PUSH.bind(PN, "https://www.tiktok.com/@a/video/1"))

    def test_bounded(self):
        saved = PUSH.MAX_SLOTS
        try:
            PUSH.MAX_SLOTS = 2
            self.assertTrue(PUSH.bind("n" + "01" * 16, LINK))
            self.assertTrue(PUSH.bind("n" + "02" * 16, LINK))
            self.assertIsNone(PUSH.bind("n" + "03" * 16, LINK))
        finally:
            PUSH.MAX_SLOTS = saved


class Arm(Base):
    def test_checks(self):
        PUSH.bind(PN, LINK)
        self.assertEqual(self.arm(pn="nope")[0], 400)
        self.assertEqual(self.arm(token="zz")[0], 400)
        self.assertEqual(self.arm(platform="web")[0], 400)
        self.assertEqual(self.arm(platform="android", token=IOS_TOK + "!")[0], 400)
        self.assertEqual(self.arm(pn="n" + "cd" * 16)[0], 404)      # no hunt bound it
        self.assertEqual(PUSH.arm("junk")[0], 400)
        self.assertEqual(PUSH.http_post("/push/arm", b"{not json")[0], 400)
        self.assertEqual(PUSH.http_post("/push/arm", b"x" * 5000)[0], 400)
        self.assertEqual(self.arm()[0], 200)

    def test_sender_not_configured_is_409(self):
        PUSH.bind(PN, LINK)
        PUSH.APNS_KEY = os.path.join(TMP, "missing.p8")
        PUSH._KEY_CACHE.clear()
        self.assertEqual(self.arm()[0], 409)
        PUSH.FCM_SA = ""
        PUSH._KEY_CACHE.clear()
        self.assertEqual(self.arm(platform="android", token=AND_TOK)[0], 409)
        h = PUSH.health()
        self.assertEqual((h["apns"], h["fcm"], h["on"]), (False, False, True))

    def test_health_when_configured(self):
        h = PUSH.health()
        self.assertTrue(h["apns"] and h["fcm"])
        self.assertEqual(h["after_s"], PUSH.AFTER_S)


class Send(Base):
    def test_one_push_after_the_hunt_and_the_token_is_dropped(self):
        PUSH.bind(PN, LINK)
        self.assertEqual(self.arm()[0], 200)
        self.assertEqual(self.net.calls, [])                        # nothing until the hunt ends
        self.assertTrue(PUSH.finished(PN, CROWN))
        self.assertEqual(len(self.net.calls), 1)
        c = self.net.calls[0]
        self.assertTrue(c["h2"])
        self.assertEqual(c["url"], "https://api.push.apple.com/3/device/" + IOS_TOK)
        self.assertEqual(c["headers"]["apns-topic"], "com.addify.app")
        self.assertEqual(c["headers"]["apns-push-type"], "alert")
        body = json.loads(c["data"])
        self.assertEqual(body["aps"]["alert"]["body"], "Found the exact edit: Feel it (Slowed + Reverb)")
        self.assertEqual(body["addify"], {"pn": PN, "url": LINK})
        self.assertIsNone(PUSH._SLOTS[PN].token)
        # never twice: a second end, a re-arm
        self.assertFalse(PUSH.finished(PN, CROWN))
        self.assertEqual(self.arm()[1].get("sent"), True)
        self.assertEqual(len(self.net.calls), 1)
        sent = [r for r in self.rows.rows if r["stage"] == "push_sent"]
        self.assertEqual((len(sent), sent[0]["ok"], sent[0]["crown"]), (1, True, True))

    def test_sandbox_host_for_a_debug_build(self):
        PUSH.bind(PN, LINK)
        self.arm(env="sandbox")
        PUSH.finished(PN, CROWN)
        self.assertTrue(self.net.calls[0]["url"].startswith("https://api.sandbox.push.apple.com/3/device/"))

    def test_no_arm_no_push(self):
        PUSH.bind(PN, LINK)
        self.assertFalse(PUSH.finished(PN, CROWN))
        self.assertEqual(self.net.calls, [])

    def test_arm_after_the_end_sends_at_once(self):
        PUSH.bind(PN, LINK)
        PUSH.finished(PN, CROWN)
        self.assertEqual(self.arm()[0], 200)
        self.assertEqual(len(self.net.calls), 1)

    def test_forget_stops_it(self):
        PUSH.bind(PN, LINK)
        self.arm()
        self.assertEqual(PUSH.forget({"pn": PN})[0], 200)
        self.assertFalse(PUSH.finished(PN, CROWN))
        self.assertEqual(self.net.calls, [])
        self.assertEqual(PUSH.forget({"pn": "bad"})[0], 400)

    def test_logs_never_carry_a_whole_token(self):
        PUSH.bind(PN, LINK)
        self.arm()
        PUSH.finished(PN, CROWN)
        blob = json.dumps(self.rows.rows)
        self.assertNotIn(IOS_TOK, blob)
        self.assertIn(IOS_TOK[:6] + "...", blob)

    def test_retry_once_on_5xx_never_on_a_bad_token(self):
        PUSH.bind(PN, LINK)
        self.net.answers = [(503, '{"reason":"ServiceUnavailable"}'), (200, "")]
        saved = time.sleep
        try:
            time.sleep = lambda s: None
            self.arm()
            PUSH.finished(PN, CROWN)
        finally:
            time.sleep = saved
        self.assertEqual(len(self.net.calls), 2)
        pn2 = "n" + "ef" * 16
        PUSH.bind(pn2, LINK)
        self.net.calls, self.net.answers = [], [(410, '{"reason":"Unregistered"}')]
        self.arm(pn=pn2)
        PUSH.finished(pn2, CROWN)
        self.assertEqual(len(self.net.calls), 1)
        last = [r for r in self.rows.rows if r["stage"] == "push_sent"][-1]
        self.assertEqual((last["ok"], last["why"]), (False, "410 Unregistered"))

    def test_network_error_retries_once(self):
        PUSH.bind(PN, LINK)
        self.net.answers = [OSError("down"), OSError("down")]
        saved = time.sleep
        try:
            time.sleep = lambda s: None
            self.arm()
            PUSH.finished(PN, CROWN)
        finally:
            time.sleep = saved
        self.assertEqual(len(self.net.calls), 2)


class AskEarly(Base):
    """CRATE_PUSH_ASK_EARLY: the page arms while the user may still be watching, so the engine holds
    each send for EARLY_HOLD_S and a forget from a page that saw the end takes it back."""

    def setUp(self):
        Base.setUp(self)
        PUSH.ASK_EARLY = True
        self.held = []
        PUSH._send_held = self.held.append

    def test_health_key_only_when_on(self):
        self.assertIs(PUSH.health()["ask_early"], True)
        PUSH.ASK_EARLY = False
        self.assertEqual(sorted(PUSH.health()), ["after_s", "apns", "fcm", "on", "v"])

    def test_the_end_is_held_and_a_forget_inside_it_sends_nothing(self):
        PUSH.bind(PN, LINK)
        self.arm()
        self.assertTrue(PUSH.finished(PN, CROWN))
        self.assertEqual((self.held, self.net.calls), ([PN], []))       # held, not sent
        self.assertEqual(PUSH.forget({"pn": PN})[0], 200)                # the page saw the end
        self.assertFalse(PUSH._send(PN))                                 # the hold runs out
        self.assertEqual(self.net.calls, [])
        fg = [r for r in self.rows.rows if r["stage"] == "push_forget"]
        self.assertEqual(fg, [{"stage": "push_forget", "done": True}])
        self.assertFalse(any(r["stage"] == "push_sent" for r in self.rows.rows))

    def test_no_forget_sends_once_after_the_hold(self):
        PUSH.bind(PN, LINK)
        self.arm()
        PUSH.finished(PN, CROWN)
        self.assertEqual(self.net.calls, [])
        self.assertTrue(PUSH._send(PN))
        self.assertFalse(PUSH._send(PN))
        self.assertEqual(len(self.net.calls), 1)
        self.assertIn("Found the exact edit", json.loads(self.net.calls[0]["data"])["aps"]["alert"]["body"])

    def test_an_arm_after_the_end_is_held_too(self):
        PUSH.bind(PN, LINK)
        PUSH.finished(PN, CROWN)                                         # nothing armed yet
        self.assertEqual(self.held, [])
        self.assertEqual(self.arm()[0], 200)                             # the prompt answered late
        self.assertEqual((self.held, self.net.calls), ([PN], []))
        PUSH.forget({"pn": PN})
        self.assertFalse(PUSH._send(PN))
        self.assertEqual(self.net.calls, [])

    def test_forget_mid_hunt_then_rearm(self):
        PUSH.bind(PN, LINK)
        self.arm()
        PUSH.forget({"pn": PN})                                          # came back mid-hunt
        self.arm()                                                       # left again
        PUSH.finished(PN, CROWN)
        self.assertTrue(PUSH._send(PN))
        fg = [r for r in self.rows.rows if r["stage"] == "push_forget"]
        self.assertEqual(fg, [{"stage": "push_forget", "done": False}])

    def test_real_hold_timer(self):
        PUSH._send_held = self.saved["_send_held"]
        PUSH.EARLY_HOLD_S = 0.15
        PUSH.bind(PN, LINK)
        self.arm()
        PUSH.finished(PN, CROWN)
        self.assertEqual(self.net.calls, [])
        self.assertTrue(self.net.ev.wait(2.0))
        self.assertEqual(len(self.net.calls), 1)
        pn2 = "n" + "ef" * 16
        PUSH.bind(pn2, LINK)
        self.arm(pn=pn2)
        PUSH.finished(pn2, CROWN)
        PUSH.forget({"pn": pn2})
        time.sleep(0.4)
        self.assertEqual(len(self.net.calls), 1)                         # taken back inside the hold

    def test_flag_off_keeps_the_old_timing_and_log(self):
        PUSH.ASK_EARLY = False
        PUSH.bind(PN, LINK)
        self.arm()
        PUSH.forget({"pn": PN})
        self.arm()
        PUSH.finished(PN, CROWN)
        self.assertEqual((self.held, len(self.net.calls)), ([], 1))      # sent at once, no hold
        fg = [r for r in self.rows.rows if r["stage"] == "push_forget"]
        self.assertEqual(fg, [{"stage": "push_forget"}])


class Message(unittest.TestCase):
    def test_crown_and_not(self):
        self.assertEqual(PUSH.message(CROWN), "Found the exact edit: Feel it (Slowed + Reverb)")
        plain = "Your scan is done. Tap to see what we found."
        for r in (dict(CROWN, exact=None), dict(CROWN, weak_exact=True), dict(CROWN, unsure=True),
                  dict(CROWN, crown_rejected=True), dict(CROWN, closest={"kind": "plain"}),
                  dict(CROWN, result="rate_limited"), {"result": "error"}, None):
            self.assertEqual(PUSH.message(r), plain)
        self.assertTrue(PUSH.crowned(dict(CROWN, closest=None)))

    def test_long_title_is_cut_and_spaces_folded(self):
        r = dict(CROWN, exact={"url": "https://x", "title": "a\n b " + "x" * 300})
        m = PUSH.message(r)
        self.assertTrue(m.startswith("Found the exact edit: a b x"))
        self.assertLessEqual(len(m), len("Found the exact edit: ") + PUSH.MAX_TITLE)
        self.assertNotIn("—", m)


class Tokens(Base):
    def test_apns_jwt_verifies_and_is_reused(self):
        t = PUSH.apns_jwt(now=1000000)
        h, b, s = t.split(".")
        self.assertEqual(json.loads(b64d(h)), {"alg": "ES256", "kid": "TEST123456"})
        self.assertEqual(json.loads(b64d(b)), {"iss": "TEAM123456", "iat": 1000000})
        raw = b64d(s)
        self.assertEqual(len(raw), 64)
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        EC_KEY.public_key().verify(der, (h + "." + b).encode(), ec.ECDSA(hashes.SHA256()))
        self.assertEqual(PUSH.apns_jwt(now=1000000 + 2000), t)            # under 40 minutes: same
        self.assertNotEqual(PUSH.apns_jwt(now=1000000 + 2500), t)         # refreshed after

    def test_fcm_grant_and_message(self):
        self.net.answers = [(200, json.dumps({"access_token": "ya29.test", "expires_in": 3599})), (200, "{}")]
        PUSH.bind(PN, LINK)
        self.assertEqual(self.arm(platform="android", token=AND_TOK)[0], 200)
        PUSH.finished(PN, dict(CROWN, exact=None))
        grant, send = self.net.calls
        self.assertEqual(grant["url"], "https://oauth2.googleapis.com/token")
        form = dict(x.split("=", 1) for x in grant["data"].decode().split("&"))
        self.assertEqual(form["grant_type"], "urn%3Aietf%3Aparams%3Aoauth%3Agrant-type%3Ajwt-bearer")
        h, b, s = form["assertion"].split(".")
        claims = json.loads(b64d(b))
        self.assertEqual((claims["iss"], claims["scope"]), ("push@addify-test.iam", PUSH.FCM_SCOPE))
        RSA_KEY.public_key().verify(b64d(s), (h + "." + b).encode(), padding.PKCS1v15(), hashes.SHA256())
        self.assertEqual(send["url"], "https://fcm.googleapis.com/v1/projects/addify-test/messages:send")
        self.assertEqual(send["headers"]["Authorization"], "Bearer ya29.test")
        m = json.loads(send["data"])["message"]
        self.assertEqual(m["token"], AND_TOK)
        self.assertEqual(m["notification"]["body"], "Your scan is done. Tap to see what we found.")
        self.assertEqual(m["data"], {"pn": PN, "url": LINK})
        self.assertFalse(send["h2"])
        self.assertNotIn(AND_TOK, json.dumps(self.rows.rows))


class Results(Base):
    def test_result_for_the_tap_and_its_ttl(self):
        PUSH.bind(PN, LINK)
        self.assertEqual(PUSH.result(PN)[0], 404)                        # not finished yet
        PUSH.finished(PN, CROWN)
        st, out = PUSH.http_get({"pn": [PN]})
        self.assertEqual(st, 200)
        self.assertEqual((out["pushed"], out["replayed"], out["url"]), (True, True, LINK))
        self.assertEqual(out["exact"]["title"], CROWN["exact"]["title"])
        self.assertNotIn("pushed", CROWN)                                # a copy
        self.assertEqual(PUSH.result("nbad")[0], 400)
        PUSH._SLOTS[PN].t_done -= PUSH.RESULT_TTL_S + 1
        self.assertEqual(PUSH.result(PN)[0], 404)

    def test_unfinished_slot_and_token_expire(self):
        PUSH.bind(PN, LINK)
        self.arm()
        s = PUSH._SLOTS[PN]
        s.t_arm -= PUSH.TTL_S + 1
        with PUSH._LOCK:
            PUSH._prune()
        self.assertIsNone(s.token)
        s.t -= PUSH.TTL_S + 1
        with PUSH._LOCK:
            PUSH._prune()
        self.assertNotIn(PN, PUSH._SLOTS)


class ServerWiring(Base):
    """server.py: /health block only when on, the /push routes, and the hunt stream's worker
    reporting the end of the hunt to the slot its ?pn= bound."""

    @classmethod
    def setUpClass(cls):
        import server as S
        from http.server import ThreadingHTTPServer
        cls.S = S
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.H)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def req(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body=body, headers={"Content-Type": "application/json"} if body else {})
        r = c.getresponse()
        txt = r.read().decode()
        c.close()
        return r.status, txt

    def test_health_block_only_when_on(self):
        st, txt = self.req("GET", "/health")
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(txt)["push"]["apns"], True)
        self.assertNotIn("ask_early", json.loads(txt)["push"])
        PUSH.ASK_EARLY = True
        self.assertIs(json.loads(self.req("GET", "/health")[1])["push"]["ask_early"], True)
        PUSH.ON = False
        self.assertNotIn("push", json.loads(self.req("GET", "/health")[1]))
        self.assertEqual(self.req("GET", "/push/result?pn=" + PN)[0], 404)
        self.assertEqual(self.req("POST", "/push/arm", b'{"pn":"x"}')[0], 404)

    def test_routes(self):
        self.assertEqual(self.req("GET", "/push/result?pn=" + PN)[0], 404)
        self.assertEqual(self.req("POST", "/push/arm", json.dumps({"pn": PN, "token": IOS_TOK,
                                                                  "platform": "ios"}).encode())[0], 404)
        self.assertEqual(self.req("POST", "/push/forget", json.dumps({"pn": PN}).encode())[0], 200)

    def test_stream_worker_reports_the_end(self):
        S = self.S
        if S.GATE is not None:
            self.skipTest("server-mode gate on in this environment")
        saved = S._edits_job
        done = threading.Event()

        def job(url, oc):
            done.wait(5)
            return dict(CROWN, url=url)
        S._edits_job = job
        try:
            pn = "n" + "12" * 16
            res = {}

            def stream():
                res["out"] = self.req("GET", "/edits/stream?url=%s&pn=%s" % (LINK, pn))
            t = threading.Thread(target=stream)
            t.start()
            for _ in range(100):
                if pn in PUSH._SLOTS:
                    break
                time.sleep(0.02)
            self.assertIn(pn, PUSH._SLOTS)
            st, _ = self.req("POST", "/push/arm", json.dumps({"pn": pn, "token": IOS_TOK,
                                                             "platform": "ios"}).encode())
            self.assertEqual(st, 200)
            self.assertEqual(self.net.calls, [])
            done.set()
            t.join(10)
            self.assertIn("event: done", res["out"][1])
            for _ in range(100):
                if self.net.calls:
                    break
                time.sleep(0.02)
            self.assertEqual(len(self.net.calls), 1)
            self.assertIn("Found the exact edit", json.loads(self.net.calls[0]["data"])["aps"]["alert"]["body"])
            st, txt = self.req("GET", "/push/result?pn=" + pn)
            self.assertEqual((st, json.loads(txt)["pushed"]), (200, True))
        finally:
            S._edits_job = saved

    def test_ask_early_stream_end_is_held_and_a_forget_over_http_takes_it_back(self):
        S = self.S
        if S.GATE is not None:
            self.skipTest("server-mode gate on in this environment")
        PUSH.ASK_EARLY = True
        PUSH.EARLY_HOLD_S = 0.3
        PUSH._send_held = self.saved["_send_held"]
        saved = S._edits_job
        done = threading.Event()

        def job(url, oc):
            done.wait(5)
            return dict(CROWN, url=url)
        S._edits_job = job
        try:
            for pn, seen in (("n" + "34" * 16, True), ("n" + "56" * 16, False)):
                res = {}
                done.clear()
                n0 = len(self.net.calls)

                def stream():
                    res["out"] = self.req("GET", "/edits/stream?url=%s&pn=%s" % (LINK, pn))
                t = threading.Thread(target=stream)
                t.start()
                for _ in range(100):
                    if pn in PUSH._SLOTS:
                        break
                    time.sleep(0.02)
                st, _ = self.req("POST", "/push/arm", json.dumps({"pn": pn, "token": IOS_TOK,
                                                                 "platform": "ios"}).encode())
                self.assertEqual(st, 200)               # armed while the user still watches
                done.set()
                t.join(10)
                self.assertIn("event: done", res["out"][1])
                if seen:                                # the page saw the end on screen
                    self.assertEqual(self.req("POST", "/push/forget", json.dumps({"pn": pn}).encode())[0], 200)
                time.sleep(0.8)
                self.assertEqual(len(self.net.calls) - n0, 0 if seen else 1)
        finally:
            S._edits_job = saved

    def test_a_stream_without_pn_binds_nothing(self):
        S = self.S
        if S.GATE is not None:
            self.skipTest("server-mode gate on in this environment")
        saved = S._edits_job
        S._edits_job = lambda url, oc: dict(CROWN, url=url)
        try:
            n0 = len(PUSH._SLOTS)
            st, txt = self.req("GET", "/edits/stream?url=" + LINK)
            self.assertIn("event: done", txt)
            self.assertEqual(len(PUSH._SLOTS), n0)
        finally:
            S._edits_job = saved


if __name__ == "__main__":
    unittest.main(verbosity=1)
