"""OWNER LOCK (Roham, 2026-12-11): which requests come from the two owners (Roham, Konnor).

Why. A check mark from an owner saves that reel's answer for good (server.py _check_lock), so
every later scan of the reel by anyone answers at once. A check mark from anyone else must never
freeze an answer, so the server has to tell an owner from everyone else. Nothing on the phone
says who is holding it (the "Unlimited" pill is the App Store purchase, which the server never
sees), and a new App Store build is off the table, so an owner proves it with a secret code.

How an owner is recognised. Each owner has a code ("addify-owner-" + 43 url-safe characters).
Only its sha256 lives on the box: ADDIFY_OWNER_KEYS="roham:<sha256hex>,konnor:<sha256hex>" in
/etc/addify/engine.local.env. The owner types the code once into the app's Search tab; /search
sees it before any search runs (never logged, never searched for, and Caddy's access log drops
the q parameter and the Cookie header), answers "Owner mode is on" and sets the cookie
addify_o=<code> (HttpOnly, a 10-year Max-Age). The app's web view keeps it and sends it with
every same-origin request, /feedback included. The page does not keep the code in its recent
searches (crate.html sRun).

ADDIFY_OWNER_KEYS unset (the Mac, the labs): nobody is an owner and nothing here changes a
thing. stdlib only, so the unit tests import it without the engine.
"""
import hashlib
import hmac
import os
import re
from http.cookies import SimpleCookie
from urllib.parse import unquote

COOKIE = "addify_o"
MAX_AGE = 10 * 365 * 86400
PREFIX = "addify-owner-"
_SHAPE = re.compile(r"^(addify-owner-[A-Za-z0-9_-]{32,64}|ao-[a-z0-9]{8})$")   # SHORT 1214: ao-xxxxxxxx (Roham: shorter)


def _norm(code):
    """Short codes are lowercase (a phone keyboard capitalises the first letter); long ones keep their case."""
    code = (code or "").strip()
    return code.lower() if re.fullmatch(r"(?i)ao-[a-z0-9]{8}", code) else code
_OWNERS = {}          # sha256 hex -> owner name


def reload(env=None):
    """(Re)read ADDIFY_OWNER_KEYS. Called once at import; the unit tests call it again."""
    env = os.environ if env is None else env
    _OWNERS.clear()
    for item in (env.get("ADDIFY_OWNER_KEYS") or "").split(","):
        name, _, hx = item.strip().rpartition(":")
        hx = hx.strip().lower()
        if re.fullmatch(r"[0-9a-f]{64}", hx):
            _OWNERS[hx] = (name.strip() or "owner")[:32]
    return len(_OWNERS)


def looks_like_code(s):
    """True for text shaped like an owner code (right or wrong): /search never searches it."""
    return bool(_SHAPE.match(_norm(s)))


def name_of(code):
    """The owner a code belongs to, or None. Constant time across the stored hashes."""
    code = _norm(code)
    if not _OWNERS or not _SHAPE.match(code):
        return None
    hx = hashlib.sha256(code.encode()).hexdigest()
    who = None
    for want, name in _OWNERS.items():
        if hmac.compare_digest(hx, want):            # no early exit
            who = name
    return who


def who(h):
    """The owner making this request (from the addify_o cookie), or None."""
    if not _OWNERS:
        return None
    try:
        c = SimpleCookie()
        c.load(h.headers.get("Cookie") or "")
        m = c.get(COOKIE)
        code = unquote(m.value or "") if m else ""
    except Exception:
        return None
    return name_of(code)


def set_cookie(code, secure=True):
    """The Set-Cookie header value that makes this phone an owner's."""
    return "%s=%s; Max-Age=%d; Path=/; HttpOnly; SameSite=Strict%s" % (
        COOKIE, _norm(code), MAX_AGE, "; Secure" if secure else "")


reload()
