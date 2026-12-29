#!/usr/bin/env python3
"""Push: "we'll notify you when the exact edit is found" (Roham + Konnor, Sun 13 Dec 2026).

WHY. A long exact-edit hunt keeps a user staring at the tracker. With an app build that sets
window.ADDIFY_NATIVE.push, the hunt screen offers "Go back to scrolling" once the hunt has run
AFTER_S seconds. The engine already finishes a hunt when the page stops listening (server._sse:
the worker owns the job). This module sends ONE notification when that hunt ends, and keeps the
finished answer for a while so tapping the notification opens it.

HOW, IN ONE PASS (modelled on phone_fetch.py).
  1. The page picks a random id `pn` ("n" + 32 hex) for the hunt and streams
     /edits/stream?url=..&pn=<id>. server.py binds a slot for it (bind) for that stream only.
  2. When the user leaves (taps "Go back to scrolling", or backgrounds the app with notifications
     already allowed), the app itself POSTs /push/arm {pn, token, platform, env}. The page never
     sees the device token.
  3. When the hunt's worker ends, server._sse calls finished(pn, res). If a token is armed, ONE
     push goes out (APNs HTTP/2 with a .p8 key, or FCM HTTP v1) and the token is dropped right
     there. "Found the exact edit: <title>" for a crown, a plain "Your scan is done" otherwise.
  4. Tapping it opens the app with {pn, url}; the page GETs /push/result?pn=<id> and replays that
     answer into Finds (the same replay a phone's own copy uses), or rescans the link if it expired.
  If the user comes back before the hunt ends, the page POSTs /push/forget {pn} and nothing is sent.

WHAT IS KEPT, AND FOR HOW LONG. No account, no user id, no device list. A slot holds the clip link,
the device token (only from arm until the one send, at most TTL_S) and, once the hunt ends, its
JSON answer (RESULT_TTL_S, so a tap minutes later still opens it). RAM only, never written to disk,
gone on restart. A slot is keyed by an id only that page knows. Logs carry the first 6 characters
of a token, never the whole one.

NOTHING CHANGES BY DEFAULT. CRATE_PUSH is off unless set: /health carries no push block, the page
never sends pn, bind() returns None, /push/* answers 404. With the flag on but no key configured,
/health says apns/fcm false and the page still shows nothing for that platform.

ASK EARLY (CRATE_PUSH_ASK_EARLY, default off; Roham approved Fri 18 Dec 2026). Since app 1.1 the push
reached 1 of 34 users who left a hunt: permission was only asked from "Go back to scrolling", and
almost everyone swipes away instead, so their leave-time arm (no prompt) found nothing allowed. With
this flag /health says push.ask_early and the page arms every hunt while the user is still watching,
once the song card is on screen (leave:false; the iOS prompt at most once per phone when permission
was never decided, silently when it is allowed, nothing when denied). A token armed that way is armed
while the user may watch the end in the app, and finished() runs before the page can see the end. So
with the flag on, every send waits EARLY_HOLD_S: a page that saw the end on screen POSTs /push/forget
inside the hold and nothing goes out. A user who left sends no forget, so the push goes out
EARLY_HOLD_S after the end. Flag off: no ask_early key, sends go out at once as before.

Config (all env):
  CRATE_PUSH=1
  CRATE_PUSH_APNS_KEY      path to the AuthKey_<KEYID>.p8 file (Apple Developer > Keys)
  CRATE_PUSH_APNS_KEY_ID   its 10-character Key ID
  CRATE_PUSH_APNS_TEAM_ID  the 10-character Team ID
  CRATE_PUSH_APNS_TOPIC    the app's bundle id (default com.addify.app)
  CRATE_PUSH_FCM_SA        path to a Firebase service-account JSON (project id is read from it)
  CRATE_PUSH_AFTER_S       seconds into the hunt before the page offers to leave (default 15)
  CRATE_PUSH_TTL_S         slot / token life before a send (default 900)
  CRATE_PUSH_RESULT_TTL_S  how long a finished answer stays fetchable (default 7200)
  CRATE_PUSH_ASK_EARLY     arm every hunt from the page once the song card shows (default off)
  CRATE_PUSH_EARLY_HOLD_S  with ASK_EARLY, how long a send waits for the page's forget (default 5)
"""
import base64, json, os, re, threading, time, urllib.error, urllib.parse, urllib.request

try:
    import crate_engine as _E
    _tlog = _E.tlog
except Exception:                        # unit tests import this alone
    def _tlog(*a, **k):
        pass


def _flag(name, default):
    v = os.environ.get(name)
    if v is None or not v.strip():
        return default
    return v.strip().lower() not in ("0", "false", "no", "off")


ON = _flag("CRATE_PUSH", False)
PROTOCOL = 1
AFTER_S = float(os.environ.get("CRATE_PUSH_AFTER_S") or 15.0)
TTL_S = float(os.environ.get("CRATE_PUSH_TTL_S") or 900.0)
RESULT_TTL_S = float(os.environ.get("CRATE_PUSH_RESULT_TTL_S") or 7200.0)
ASK_EARLY = _flag("CRATE_PUSH_ASK_EARLY", False)
EARLY_HOLD_S = float(os.environ.get("CRATE_PUSH_EARLY_HOLD_S") or 5.0)
APNS_KEY = os.environ.get("CRATE_PUSH_APNS_KEY") or ""
APNS_KEY_ID = (os.environ.get("CRATE_PUSH_APNS_KEY_ID") or "").strip()
APNS_TEAM_ID = (os.environ.get("CRATE_PUSH_APNS_TEAM_ID") or "").strip()
APNS_TOPIC = (os.environ.get("CRATE_PUSH_APNS_TOPIC") or "com.addify.app").strip()
FCM_SA = os.environ.get("CRATE_PUSH_FCM_SA") or ""
APNS_HOST = {"production": "https://api.push.apple.com",
             "sandbox": "https://api.sandbox.push.apple.com"}
FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
MAX_SLOTS = 1024
MAX_BODY = 4096
MAX_TITLE = 120

_PN_ID = re.compile(r"^n[a-f0-9]{32}$")
# APNs device tokens are hex (64 today, Apple says treat the length as variable); FCM
# registration tokens are base64url-ish with a colon. Both capped.
_APNS_TOKEN = re.compile(r"^[0-9a-fA-F]{32,200}$")
_FCM_TOKEN = re.compile(r"^[A-Za-z0-9_:\-]{20,400}$")

_LOCK = threading.Lock()
_SLOTS = {}          # pn -> _Slot


class _Slot(object):
    __slots__ = ("pn", "t", "link", "token", "platform", "env", "res", "t_done", "sent", "t_arm")

    def __init__(self, pn, link):
        self.pn, self.t, self.link = pn, time.time(), link
        self.token = self.platform = self.env = None
        self.res, self.t_done, self.sent, self.t_arm = None, None, False, None


def tok_hint(token):
    """What a log may carry of a device token: its first 6 characters."""
    return (str(token or "")[:6] + "...") if token else ""


def _prune(now=None):
    now = now or time.time()
    for pn, s in list(_SLOTS.items()):
        if s.res is not None:
            if now - (s.t_done or s.t) > RESULT_TTL_S:
                _SLOTS.pop(pn, None)
        elif now - s.t > TTL_S:
            _SLOTS.pop(pn, None)
        if s.token is not None and s.t_arm is not None and now - s.t_arm > TTL_S:
            s.token = None               # a token never outlives TTL_S, sent or not


# ---------------------------------------------------------------- config

_KEY_CACHE = {}


def _apns_key():
    if "apns" in _KEY_CACHE:
        return _KEY_CACHE["apns"]
    k = None
    try:
        if APNS_KEY and APNS_KEY_ID and APNS_TEAM_ID:
            from cryptography.hazmat.primitives.serialization import load_pem_private_key
            with open(APNS_KEY, "rb") as f:
                k = load_pem_private_key(f.read(), password=None)
    except Exception as e:
        _tlog("push_config", 0.0, which="apns", ok=False, why=type(e).__name__)
        k = None
    _KEY_CACHE["apns"] = k
    return k


def _fcm_sa():
    if "fcm" in _KEY_CACHE:
        return _KEY_CACHE["fcm"]
    sa = None
    try:
        if FCM_SA:
            with open(FCM_SA, "r", encoding="utf-8") as f:
                j = json.load(f)
            if j.get("client_email") and j.get("private_key") and j.get("project_id"):
                from cryptography.hazmat.primitives.serialization import load_pem_private_key
                sa = {"email": j["client_email"], "project": j["project_id"],
                      "token_uri": j.get("token_uri") or "https://oauth2.googleapis.com/token",
                      "key": load_pem_private_key(j["private_key"].encode(), password=None)}
    except Exception as e:
        _tlog("push_config", 0.0, which="fcm", ok=False, why=type(e).__name__)
        sa = None
    _KEY_CACHE["fcm"] = sa
    return sa


def apns_ready():
    return _apns_key() is not None


def fcm_ready():
    return _fcm_sa() is not None


def health():
    """/health's push block (only sent when ON). The page offers "Go back to scrolling" only when
    its own platform's sender is configured. ask_early only when CRATE_PUSH_ASK_EARLY is on, so the
    block is unchanged when it is off."""
    h = {"on": True, "v": PROTOCOL, "apns": apns_ready(), "fcm": fcm_ready(),
         "after_s": AFTER_S}
    if ASK_EARLY:
        h["ask_early"] = True
    return h


# ---------------------------------------------------------------- slots

def bind(pn, link):
    """The hunt stream's ?pn=: a fresh slot for it, or None (flag off, bad id, full)."""
    if not ON or not pn or not _PN_ID.match(pn) or not link:
        return None
    with _LOCK:
        _prune()
        s = _SLOTS.get(pn)
        if s is not None:
            # a second stream for the same id (the page's /edits fallback never streams, so this
            # is a retry of the same hunt): same slot, same link only
            return pn if s.link == link else None
        if len(_SLOTS) >= MAX_SLOTS:
            return None
        _SLOTS[pn] = _Slot(pn, link)
    return pn


def _valid_token(platform, token):
    if platform == "ios":
        return bool(_APNS_TOKEN.match(token or ""))
    if platform == "android":
        return bool(_FCM_TOKEN.match(token or ""))
    return False


def arm(body):
    """POST /push/arm from the app: {pn, token, platform: ios|android, env: production|sandbox}.
    -> (status, reply). The token is held until the one send, or TTL_S."""
    if not isinstance(body, dict):
        return 400, {"ok": False, "error": "bad body"}
    pn = str(body.get("pn") or "")
    platform = str(body.get("platform") or "")
    token = str(body.get("token") or "")
    env = str(body.get("env") or "production")
    if not _PN_ID.match(pn):
        return 400, {"ok": False, "error": "bad pn"}
    if platform not in ("ios", "android") or not _valid_token(platform, token):
        return 400, {"ok": False, "error": "bad token"}
    if env not in APNS_HOST:
        env = "production"
    if platform == "ios" and not apns_ready():
        return 409, {"ok": False, "error": "push off"}
    if platform == "android" and not fcm_ready():
        return 409, {"ok": False, "error": "push off"}
    send_now = False
    with _LOCK:
        _prune()
        s = _SLOTS.get(pn)
        if s is None:
            return 404, {"ok": False, "error": "no such scan"}
        if s.sent:
            return 200, {"ok": True, "sent": True}
        s.token, s.platform, s.env, s.t_arm = token, platform, env, time.time()
        send_now = s.res is not None    # the hunt ended while the app was getting its token
    _tlog("push_arm", 0.0, platform=platform, env=env, tok=tok_hint(token), done=send_now)
    if send_now:
        # ASK EARLY: an arm that lands after the end can be the page's early arm (the iOS prompt
        # answered after the hunt ended on screen); the page takes it back inside the hold
        (_send_held if ASK_EARLY else _send_async)(pn)
    return 200, {"ok": True}


def forget(body):
    """POST /push/forget {pn}: the user came back before the hunt ended. Drops the token."""
    pn = str((body or {}).get("pn") or "") if isinstance(body, dict) else ""
    if not _PN_ID.match(pn):
        return 400, {"ok": False, "error": "bad pn"}
    with _LOCK:
        s = _SLOTS.get(pn)
        had = bool(s is not None and s.token)
        done = bool(s is not None and s.res is not None)
        if s is not None:
            s.token = None
    if had:
        if ASK_EARLY:
            # done: the hunt had ended, so this forget took back a held send (the end seen on screen)
            _tlog("push_forget", 0.0, done=done)
        else:
            _tlog("push_forget", 0.0)
    return 200, {"ok": True}


def finished(pn, res):
    """server._sse's worker, when the hunt for this pn ends (any outcome). Sends at most once."""
    if not pn or not isinstance(res, dict):
        return False
    with _LOCK:
        s = _SLOTS.get(pn)
        if s is None or s.res is not None:
            return False
        s.res, s.t_done = res, time.time()
        go = bool(s.token) and not s.sent
    if go:
        # ASK EARLY: the token may have been armed while the user watches; wait for the page's forget
        (_send_held if ASK_EARLY else _send_async)(pn)
    return go


def result(pn):
    """GET /push/result?pn=: the finished answer the notification points at."""
    if not pn or not _PN_ID.match(pn):
        return 400, {"error": "bad pn"}
    with _LOCK:
        _prune()
        s = _SLOTS.get(pn)
        res = s.res if s is not None else None
        link = s.link if s is not None else None
    if res is None:
        return 404, {"error": "gone"}
    out = dict(res)
    out["replayed"] = True
    out["pushed"] = True
    out.setdefault("url", link)
    return 200, out


# ---------------------------------------------------------------- the message

def crowned(res):
    """True when the answer crowns an exact edit (the page's postBridge rule: an `exact` upload,
    and `closest`, when set, agrees it is the crown; no withheld or unsure crown)."""
    if not isinstance(res, dict) or res.get("result") != "found":
        return False
    ex = res.get("exact")
    if not isinstance(ex, dict) or not ex.get("url") or not (ex.get("title") or "").strip():
        return False
    if res.get("crown_rejected") or res.get("weak_exact") or res.get("unsure"):
        return False
    cl = res.get("closest")
    if isinstance(cl, dict) and cl.get("kind") and cl.get("kind") != "crown":
        return False
    return True


def _clip(s, n):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[:n - 3].rstrip() + "..."


def message(res):
    """The one line the notification says. Plain, no em dashes."""
    if crowned(res):
        return "Found the exact edit: " + _clip(res["exact"]["title"], MAX_TITLE)
    return "Your scan is done. Tap to see what we found."


def _payload_data(s):
    return {"pn": s.pn, "url": s.link or ""}


# ---------------------------------------------------------------- transports

def _b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


_JWT = {}


def apns_jwt(now=None):
    """ES256 provider token, reused for 40 minutes (Apple: refresh at most every 20 minutes,
    never older than 60)."""
    now = int(now or time.time())
    c = _JWT.get("apns")
    if c and now - c[0] < 2400:
        return c[1]
    key = _apns_key()
    if key is None:
        return None
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    head = _b64u(json.dumps({"alg": "ES256", "kid": APNS_KEY_ID}, separators=(",", ":")).encode())
    body = _b64u(json.dumps({"iss": APNS_TEAM_ID, "iat": now}, separators=(",", ":")).encode())
    der = key.sign((head + "." + body).encode(), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    tok = head + "." + body + "." + _b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    _JWT["apns"] = (now, tok)
    return tok


def _http_post(url, data, headers, h2=False, timeout=10.0):
    """-> (status, body text). HTTP/2 through curl_cffi for APNs (it speaks HTTP/2 only);
    urllib for Google. Tests replace this."""
    if h2:
        from curl_cffi import requests as cr
        from curl_cffi.const import CurlHttpVersion
        r = cr.post(url, data=data, headers=headers, timeout=timeout,
                    http_version=CurlHttpVersion.V2_0)
        return r.status_code, (r.text or "")[:500]
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(4096).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try:
            txt = e.read(2048).decode("utf-8", "replace")
        except Exception:
            txt = ""
        return e.code, txt



def send_apns(token, env, text, data):
    jwt = apns_jwt()
    if jwt is None:
        return False, "no key"
    payload = {"aps": {"alert": {"body": text}, "sound": "default"}, "addify": data}
    st, txt = _http_post(
        "%s/3/device/%s" % (APNS_HOST.get(env) or APNS_HOST["production"], token),
        json.dumps(payload, separators=(",", ":")).encode(),
        {"authorization": "bearer " + jwt, "apns-topic": APNS_TOPIC, "apns-push-type": "alert",
         "apns-priority": "10", "apns-expiration": str(int(time.time()) + 3600),
         "content-type": "application/json"}, h2=True)
    if st == 200:
        return True, "200"
    why = ""
    try:
        why = (json.loads(txt) or {}).get("reason") or ""
    except Exception:
        pass
    return False, ("%s %s" % (st, why)).strip()


def fcm_access_token(now=None):
    """OAuth2 access token for the service account (JWT bearer grant), reused for 50 minutes."""
    now = int(now or time.time())
    c = _JWT.get("fcm")
    if c and now - c[0] < 3000:
        return c[1]
    sa = _fcm_sa()
    if sa is None:
        return None
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    head = _b64u(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64u(json.dumps({"iss": sa["email"], "scope": FCM_SCOPE, "aud": sa["token_uri"],
                             "iat": now, "exp": now + 3600}, separators=(",", ":")).encode())
    sig = sa["key"].sign((head + "." + body).encode(), padding.PKCS1v15(), hashes.SHA256())
    assertion = head + "." + body + "." + _b64u(sig)
    st, txt = _http_post(sa["token_uri"], urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": assertion}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
    if st != 200:
        _tlog("push_config", 0.0, which="fcm_token", ok=False, status=st)
        return None
    try:
        at = json.loads(txt).get("access_token")
    except Exception:
        at = None
    if at:
        _JWT["fcm"] = (now, at)
    return at


def send_fcm(token, text, data):
    sa = _fcm_sa()
    at = fcm_access_token() if sa else None
    if not at:
        return False, "no key"
    msg = {"message": {"token": token, "notification": {"body": text},
                       "data": {k: str(v) for k, v in data.items()},
                       "android": {"priority": "HIGH", "ttl": "3600s"}}}
    st, txt = _http_post("https://fcm.googleapis.com/v1/projects/%s/messages:send" % sa["project"],
                         json.dumps(msg, separators=(",", ":")).encode(),
                         {"Authorization": "Bearer " + at,
                          "Content-Type": "application/json; charset=utf-8"})
    if st == 200:
        return True, "200"
    why = ""
    try:
        why = ((json.loads(txt) or {}).get("error") or {}).get("status") or ""
    except Exception:
        pass
    return False, ("%s %s" % (st, why)).strip()


def _send(pn):
    with _LOCK:
        s = _SLOTS.get(pn)
        if s is None or s.sent or not s.token or s.res is None:
            return False
        s.sent = True
        token, platform, env, res = s.token, s.platform, s.env, s.res
        data = _payload_data(s)
        s.token = None                   # the token is gone the moment it is used
    text = message(res)
    t0 = time.time()
    ok, why = False, ""
    for attempt in (1, 2):
        try:
            if platform == "ios":
                ok, why = send_apns(token, env, text, data)
            else:
                ok, why = send_fcm(token, text, data)
        except Exception as e:
            ok, why = False, type(e).__name__
        # one retry, only for a network error or a 5xx/429 (a bad token is final)
        retry = (not ok and why != "no key" and
                 (not why[:1].isdigit() or why.startswith("5") or why.startswith("429")))
        if not retry:
            break
        time.sleep(1.5)
    _tlog("push_sent", time.time() - t0, platform=platform, env=env, ok=ok, why=why,
          crown=crowned(res), tok=tok_hint(token))
    return ok


def _send_async(pn):
    threading.Thread(target=_send, args=(pn,), daemon=True).start()


def _send_held(pn):
    """ASK EARLY: the one send waits EARLY_HOLD_S. A /push/forget inside it drops the token and
    _send then finds nothing to send. Two holds for one slot still send once (s.sent)."""
    t = threading.Timer(max(0.0, EARLY_HOLD_S), _send, args=(pn,))
    t.daemon = True
    t.start()


# ---------------------------------------------------------------- HTTP

def http_post(path, body):
    """server.do_POST for /push/arm and /push/forget. -> (status, reply)."""
    if not ON:
        return 404, {"error": "not found"}
    if not body or len(body) > MAX_BODY:
        return 400, {"ok": False, "error": "bad body size"}
    try:
        j = json.loads(body.decode("utf-8"))
    except Exception:
        return 400, {"ok": False, "error": "bad json"}
    if path == "/push/arm":
        return arm(j)
    if path == "/push/forget":
        return forget(j)
    return 404, {"error": "not found"}


def http_get(q):
    """server.do_GET for /push/result?pn=. -> (status, reply)."""
    if not ON:
        return 404, {"error": "not found"}
    return result((q.get("pn") or [""])[0])


def _reset_for_tests():
    with _LOCK:
        _SLOTS.clear()
    _KEY_CACHE.clear()
    _JWT.clear()
