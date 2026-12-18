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
import ipaddress
import os
import re
import time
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


# STATS 1217 (Roham: count every user, Canadians included, leave out only the two owners).
# addify.app/stats used to drop every en-CA phone, because that was the only way to drop Roham and
# Konnor. The stats read Caddy's access log, which never holds the cookie and keeps only the first
# block of the IP. So whenever a request carries a valid owner cookie, the engine writes one
# owner_seen row with exactly what that log does keep: the IP's first block, the Accept-Language
# header and the User-Agent. The stats page drops the app requests that match it. Phones roam, so
# the row follows the cookie, not a fixed address. At most one row per owner and network every
# SEEN_EVERY_S. Never the code, the cookie or the full IP.
SEEN_EVERY_S = 300
_seen_last = {}


def mask_ip(ip):
    """The IP as Caddy's access log keeps it (ip_mask ipv4 8 / ipv6 32): 71.12.3.4 -> 71.0.0.0."""
    try:
        a = ipaddress.ip_address((ip or "").strip())
        if a.version == 6 and a.ipv4_mapped:
            a = a.ipv4_mapped
        return str(ipaddress.ip_network("%s/%d" % (a, 8 if a.version == 4 else 32), strict=False).network_address)
    except ValueError:
        return "?"


def _peer_ip(h):
    """The phone's address: Caddy overwrites CF-Connecting-IP with the real peer, and only a
    loopback peer (Caddy, the tunnel) is trusted to send it."""
    peer = ((getattr(h, "client_address", None) or ("",))[0] or "")
    if peer in ("127.0.0.1", "::1", "") or peer.startswith("127."):
        return (h.headers.get("CF-Connecting-IP") or h.headers.get("X-Real-IP") or peer).strip()
    return peer


def seen(h, log, now=None):
    """Write an owner_seen row through `log` (crate_engine.tlog) when this request carries a
    valid owner cookie. Returns the owner's name or None. Never raises."""
    try:
        if not _OWNERS or log is None or COOKIE not in (h.headers.get("Cookie") or ""):
            return None
        name = who(h)
        if not name:
            return None
        ip8 = mask_ip(_peer_ip(h))
        al = (h.headers.get("Accept-Language") or "")[:80]
        ua = (h.headers.get("User-Agent") or "")[:90]
        now = time.time() if now is None else now
        key = (name, ip8, al, ua)
        if now - _seen_last.get(key, 0) >= SEEN_EVERY_S:
            _seen_last[key] = now
            log("owner_seen", 0.0, owner=name, ip8=ip8, al=al, ua=ua)
        return name
    except Exception:
        return None


reload()
