#!/usr/bin/env python3
"""Phone fetch: the scanning phone reads the public Instagram reel, the server does the rest.

WHY. Instagram throttles the droplet's own IP in bursts ("instagram did not answer", 13 scans on
2026-12-13; references/findings/instagram-relay-2026-12-13.md). Every scan already has a phone on a
residential or mobile IP. That phone can read the same logged-out embed page (and the logged-out
GraphQL when the embed withholds the video) that ig.py reads, so the droplet's IP is only asked
when the phone could not answer. Page JS cannot do it itself: the embed page sends no
Access-Control-Allow-Origin, so this needs the app's own handler (iOS `addifyIG`, Android the same
name through NativeShim) - an app update.

HOW, IN ONE PASS (modelled on phone_probes.py).
  1. The page (inside an app build that sets window.ADDIFY_NATIVE.igfetch, and only when /health
     says phone_fetch.on) picks a random id `pf`, asks the native handler to read the reel, and
     calls /base?url=...&pf=<id> straight away. It does not wait for the phone.
  2. When the phone's read lands (or fails), the page POSTs it to /phonefetch?pf=<id>.
  3. server.py binds the slot for that pf (CUR, a ContextVar) for the length of the /base call.
     ig.get_reel asks it after its own reel cache misses: wait up to WAIT_S for the phone's
     answer, check it, and use it. No answer in time, a phone error, or a failed check: the
     server's own read (direct, relays, patience) runs exactly as before.
  4. crate_engine downloads the CDN video itself (the signed link is not tied to the phone's IP,
     measured for relay-read links 2026-12-13). If that download fails, the server's own read.

WHAT IS CHECKED (the phone is client input).
  - the answer names the scanned reel: its shortcode is the link's, and the media id inside the
    answer is the one that shortcode decodes to;
  - the video link is https on an Instagram CDN host (*.cdninstagram.com / *.fbcdn.net), no
    userinfo, no odd port; the download follows redirects only on those hosts and is size-capped;
  - the thumbnail is dropped unless it is on those hosts too; text fields are length-capped.
  A scripted client can still hand over another reel's real CDN video. So an answer built from a
  phone's read never enters a shared cache (server._phone_unconfirmed reads `_phone_fetched`),
  never feeds the reel cache, and a stranger's vote cannot store it. It stays with that one scan.

NOTHING CHANGES BY DEFAULT. CRATE_PHONE_FETCH is off unless set: /health carries no phone_fetch
block, the page never sends pf, bind() returns None, /phonefetch answers 404.

NO LOGIN, NO AUDIO STORED. The phone reads logged out, in a throwaway session (no cookies kept).
A slot holds a few hundred bytes of JSON (links, music fields, caption) for TTL seconds; the
video is downloaded into the scan's temp dir and removed with it, as for any reel.
"""
import contextvars, json, os, re, threading, time, urllib.error, urllib.parse, urllib.request

import ig


def _flag(name, default):
    v = os.environ.get(name)
    if v is None or not v.strip():
        return default
    return v.strip().lower() not in ("0", "false", "no", "off")


ON = _flag("CRATE_PHONE_FETCH", False)
# How long get_reel waits for the phone, counted from the moment it asks (the phone usually
# started before /base reached the engine). The native reads time out at 3.5 s each, embed then
# GraphQL; a healthy read measured 0.4-1.0 s from a home IP (curl_cffi safari_ios, 2026-12-13).
WAIT_S = float(os.environ.get("CRATE_PHONE_FETCH_WAIT_S") or 5.0)
TTL = float(os.environ.get("CRATE_PHONE_FETCH_TTL_S") or 180.0)
MAX_SLOTS = 512
MAX_BODY = 64 * 1024
MAX_VIDEO = int(float(os.environ.get("CRATE_PHONE_FETCH_MAX_MB") or 80) * 1024 * 1024)
PROTOCOL = 1
_PF_ID = re.compile(r"^p[a-f0-9]{32}$")
_CDN_HOST = re.compile(r"^(?:[a-z0-9-]+\.)+(?:cdninstagram\.com|fbcdn\.net)$")
_USER = re.compile(r"^[A-Za-z0-9._]{1,30}$")

CUR = contextvars.ContextVar("addify_phone_fetch", default=None)

_LOCK = threading.Lock()
_SLOTS = {}          # pf -> _Slot


class _Slot(object):
    __slots__ = ("pf", "t", "ev", "answer", "used")

    def __init__(self, pf):
        self.pf, self.t, self.ev, self.answer, self.used = pf, time.time(), threading.Event(), None, False

    def put(self, answer):
        # The first READ stands: a later answer never swaps a read that carried a video. A failed
        # read (ok false: the phone's own network, Instagram slow on that phone) is replaced by a
        # later good one, which is what the page's re-read on a retry of the scan sends (zero-ig,
        # 16 Dec 2026: before, a retry inside 120 s reused the failed answer and never asked again).
        if self.answer is None or (not _ok(self.answer) and _ok(answer)):
            self.answer = answer
        self.ev.set()

    def reel(self, code, timeout=None):
        """-> (result or None, why). Waits up to `timeout` (WAIT_S) for the phone's answer."""
        if not self.ev.wait(WAIT_S if timeout is None else timeout):
            return None, "timeout"
        r, why = reel_from(code, self.answer)
        if r is not None:
            self.used = True
        return r, why


def health():
    """The /health block, only sent when ON (server.py), so /health is unchanged when off."""
    # doc: the logged-out GraphQL doc_id the server itself uses (CRATE_IG_GQL_DOC), handed to the
    # phone so a rotation by Instagram is fixed with an env change, not an app update
    return {"on": True, "v": PROTOCOL, "wait": WAIT_S, "doc": ig.IG_GQL_DOC}


def _prune(now):
    for k in [k for k, s in _SLOTS.items() if now - s.t > TTL]:
        _SLOTS.pop(k, None)
    if len(_SLOTS) >= MAX_SLOTS:
        for k in sorted(_SLOTS, key=lambda k: _SLOTS[k].t)[:len(_SLOTS) - MAX_SLOTS + 1]:
            _SLOTS.pop(k, None)


def _slot(pf):
    now = time.time()
    with _LOCK:
        s = _SLOTS.get(pf)
        if s is None or now - s.t > TTL:
            _prune(now)
            s = _SLOTS[pf] = _Slot(pf)
        return s


def bind(pf):
    """The slot for a /base or /find that carried ?pf=, or None (flag off, no pf, bad id)."""
    pf = (pf or "").strip()
    if not ON or not _PF_ID.match(pf):
        return None
    return _slot(pf)


def _ok(ans):
    return isinstance(ans, dict) and bool(ans.get("ok"))


def phone_for(slot):
    """The callable ig.get_reel takes, or None. ig.get_reel asks it once with the full wait, then
    again with timeout 0 before each retry and before any error (a read that landed late)."""
    if slot is None:
        return None
    return lambda code, timeout=None: slot.reel(code, timeout)


def http_post(q, body):
    """POST /phonefetch?pf=<id> -> (status, json body)."""
    if not ON:
        return 404, {"error": "not found"}
    pf = ((q.get("pf") or [""])[0] or "").strip()
    if not _PF_ID.match(pf):
        return 400, {"ok": False, "error": "bad pf"}
    if not body or len(body) > MAX_BODY:
        return 400, {"ok": False, "error": "bad body size"}
    try:
        ans = json.loads(body.decode("utf-8"))
    except Exception:
        return 400, {"ok": False, "error": "bad json"}
    if not isinstance(ans, dict):
        return 400, {"ok": False, "error": "bad json"}
    _slot(pf).put(ans)
    return 200, {"ok": True}


# ------------------------------------------------------------------ checking the answer
def cdn_ok(link):
    """An https Instagram CDN link with no userinfo and the default port, or None."""
    if not isinstance(link, str) or len(link) > 4096:
        return None
    try:
        u = urllib.parse.urlsplit(link)
        port = u.port
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if u.scheme != "https" or u.username or u.password or port not in (None, 443):
        return None
    if not _CDN_HOST.match(host):
        return None
    return link


def _cap(v, n):
    return v[:n] if isinstance(v, str) else None


def _clean(r):
    """The checked result: CDN-only links, capped text, phone=True."""
    r["video_url"] = cdn_ok(r.get("video_url"))
    r.pop("audio_url", None)              # a phone only ever hands over a video
    r["thumbnail"] = cdn_ok(r.get("thumbnail"))
    r["caption"] = _cap(r.get("caption"), 120) or ""
    own = r.get("owner")
    r["owner"] = own if isinstance(own, str) and _USER.match(own) else None
    m = r.get("music") if isinstance(r.get("music"), dict) else {}
    r["music"] = {"title": _cap(m.get("title"), 200) or "Original audio",
                  "artist": _cap(m.get("artist"), 200),
                  "is_original": bool(m.get("is_original")),
                  "id": _cap(str(m["id"]), 40) if m.get("id") is not None else None,
                  "withheld": bool(m.get("withheld"))}
    r["phone"] = True
    return r


def reel_from(code, ans):
    """The phone's answer -> (ig-shaped result, None) or (None, why). Never raises."""
    try:
        return _reel_from(code, ans)
    except Exception as e:
        return None, "bad:%s" % type(e).__name__


def _reel_from(code, ans):
    if not isinstance(ans, dict):
        return None, "no_answer"
    if not ans.get("ok"):
        return None, "phone:%s" % (_cap(str(ans.get("why") or "fail"), 40))
    if not code or ans.get("code") != code or len(code) > 28:
        return None, "code_mismatch"
    want = str(ig.shortcode_to_mediaid(code))
    sm = ans.get("sm") if isinstance(ans.get("sm"), dict) and ans.get("sm") else None
    pi = ans.get("pi") if isinstance(ans.get("pi"), dict) and ans.get("pi") else None
    if sm is not None:
        if sm.get("shortcode") not in (None, code) or str(sm.get("id") or "") != want:
            return None, "media_mismatch"
    r = None
    if sm is not None and sm.get("video_url"):
        r = ig._embed_reel(code, {"sm": sm}, fetched=True)
        if r:
            r["via"] = "phone_embed"
    if r is None and pi is not None:
        pk = str(pi.get("pk") or pi.get("id") or "").split("_")[0]
        if pk != want or pi.get("code") not in (None, code):
            return None, "media_mismatch"
        r, why = ig._product_reel(code, pi, {"sm": sm} if sm else None)
        if r is None:
            return None, "phone:%s" % why
        r["via"] = "phone_graphql"
    if r is None:
        return None, "no_video"
    r = _clean(r)
    if not r.get("video_url"):
        return None, "not_cdn"
    return r, None


# ------------------------------------------------------------------ the download
class _CdnRedirect(urllib.request.HTTPRedirectHandler):
    """Every redirect hop stays on an Instagram CDN host."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not cdn_ok(newurl):
            raise urllib.error.HTTPError(newurl, code, "redirect off the CDN", headers, fp)
        return urllib.request.HTTPRedirectHandler.redirect_request(
            self, req, fp, code, msg, headers, newurl)


def download(link, path, timeout=90, ua=None):
    """The phone's CDN video into `path` (the scan's temp dir). Raises on anything off."""
    if not cdn_ok(link):
        raise RuntimeError("phone fetch: not an Instagram CDN link")
    op = urllib.request.build_opener(_CdnRedirect)
    req = urllib.request.Request(link, headers={"User-Agent": ua or ig.UA})
    n = 0
    with op.open(req, timeout=timeout) as r, open(path, "wb") as f:
        while True:
            b = r.read(256 * 1024)
            if not b:
                break
            n += len(b)
            if n > MAX_VIDEO:
                raise RuntimeError("phone fetch: video over the size cap")
            f.write(b)
    if n == 0:
        raise RuntimeError("phone fetch: empty video")
    return n
