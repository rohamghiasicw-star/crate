#!/usr/bin/env python3
"""Instagram reel -> audio URL + music metadata, with NO login.

The trick is the TLS fingerprint. Plain curl/yt-dlp get a bot-flagged degraded
response from Instagram, which is why older builds thought a login was required.
Impersonating a real Chrome (curl_cffi) makes `/reel/{code}/embed/captioned/`
hand back the full media JSON for any PUBLIC reel - no cookies, no per-user login,
so a shared tool works for everyone, not just the owner.

When the embed withholds the video (context "copyright_blocked": licensed music), the
same logged-out session asks the GraphQL query instagram.com's own logged-out post page
uses (see _logged_out_reel). Still no cookies from any account.

Falls back to the owner's local Chrome session only for private/owner-only reels
the guest path can't see, and only with IG_LOCAL_SESSION=1.
"""
import os, sys, json, re, sqlite3, shutil, tempfile, subprocess, threading, time, urllib.request

try:
    from curl_cffi import requests as _cr
    HAVE_CFFI = True
except Exception:
    HAVE_CFFI = False

CHROME_DIR = os.path.expanduser("~/Library/Application Support/Google/Chrome/Default/Cookies")
IG_APP_ID = "936619743392459"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36")
ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def parse_code(url):
    m = re.search(r"instagram\.com/(?:reel|reels|p|tv)/([A-Za-z0-9_-]+)", url)
    return m.group(1) if m else None


# --------------------------------------------------------- no-login (primary)
def _extract_json_string(text, key):
    """Pull the value of a JSON string field out of raw HTML, honouring \\-escapes."""
    i = text.find(key)
    if i < 0:
        return None
    i += len(key)
    buf = []
    while i < len(text):
        c = text[i]
        if c == "\\":
            buf.append(text[i:i + 2]); i += 2; continue
        if c == '"':
            break
        buf.append(c); i += 1
    return "".join(buf)


# WHAT INSTAGRAM SAID (2026-12-13). The 16 "did not answer" scans of 12-12/12-13 logged no status,
# so nobody could tell a 429 from a login wall from an empty page. Every attempt now writes it into
# `info` (embed_st / embed_kind, gql_st / gql_kind) and fetch_reel puts it on the tlog. Kinds:
# ctx (the page carried its contextJSON), noctx (200 without it), login (sent to the login page),
# http (any other status), net (no response at all). Never headers, never cookies.
_BLOCK_ST = (401, 403, 429)


def _blocked(info):
    """A measured block on this IP: 401/403/429 or the login page from either request."""
    info = info or {}
    return bool(info.get("embed_st") in _BLOCK_ST or info.get("gql_st") in _BLOCK_ST
                or info.get("embed_kind") == "login" or info.get("gql_kind") == "login")


def _embed_page(code, sess=None, timeout=25, info=None):
    """GET the embed page. -> {"sm": shortcode_media or {}, "ctx": context or {}, "lsd": token}
    or None when the page itself did not come back (network, non-200). `info` (a dict) gets
    embed_st and embed_kind."""
    info = {} if info is None else info
    if not HAVE_CFFI:
        return None
    url = "https://www.instagram.com/reel/%s/embed/captioned/" % code
    try:
        if sess is not None:
            r = sess.get(url, timeout=timeout)
        else:
            r = _cr.get(url, impersonate="chrome", timeout=timeout)
    except Exception:
        info["embed_st"], info["embed_kind"] = None, "net"
        return None
    info["embed_st"] = r.status_code
    if "/accounts/login" in str(getattr(r, "url", "") or ""):
        info["embed_kind"] = "login"
        return None
    if r.status_code != 200:
        info["embed_kind"] = "http"
        return None
    out = {"sm": {}, "ctx": {}, "lsd": None}
    m = re.search(r'\["LSD",\[\],\{"token":"([^"]+)"', r.text)
    if m:
        out["lsd"] = m.group(1)
    raw = _extract_json_string(r.text, '"contextJSON":"')
    if raw:
        try:
            cj = json.loads(json.loads('"' + raw + '"'))
            out["ctx"] = cj.get("context") or {}
            out["sm"] = ((cj.get("gql_data") or {}).get("shortcode_media")) or {}
        except Exception:
            pass
    info["embed_kind"] = "ctx" if raw else "noctx"
    return out


def _embed_music(sm):
    mi = sm.get("clips_music_attribution_info") or {}
    song = mi.get("song_name")
    is_orig = bool(mi.get("uses_original_audio")) or (song or "").strip().lower() in (
        "original audio", "original sound")
    # WITHHELD (2026-12-10, reel DewW-59tQD9): logged out, the embed can send
    # clips_music_attribution_info = null. The card then says "Original audio" while is_original
    # read bool(None) = False, so server._edit_worthy saw a plain licensed track at 1.0x and the
    # scan stopped at "named" with 0 downloads; the right upload (an outro edit, fp 0.977 at 1:00,
    # reversed 0.646) was never searched. Null is UNKNOWN, not "not original": flagged so the
    # hunt runs. A reel that does carry the info (DgeYUDgxsKk, Dd1ukvoqw_H, DeNnAkcs2_Y: song_name
    # "Original audio", uses_original_audio true) is unchanged.
    return {"title": song or "Original audio",
            "artist": mi.get("artist_name") or (sm.get("owner") or {}).get("username"),
            "is_original": is_orig, "id": mi.get("audio_id"),
            "withheld": not sm.get("clips_music_attribution_info")}


def _embed_caption(sm):
    try:
        return sm["edge_media_to_caption"]["edges"][0]["node"]["text"][:120]
    except Exception:
        return (sm.get("accessibility_caption") or "")[:120]


def _embed_reel(code, page=None, fetched=False):
    """Resolve a public reel with no login, via the embed page + Chrome TLS. fetched=True: the
    caller already asked for the page (None = it did not come back), so never ask again here.
    RELAY LEAK (2026-12-13): _logged_out_reel used to call this with page=None after a failed
    fetch, and this refetched the embed with NO session and NO proxy: a relay attempt sent one
    request from the droplet's own (throttled) IP, and a direct failure sent a second one."""
    if page is None and not fetched:
        page = _embed_page(code)
    sm = (page or {}).get("sm") or {}
    vurl = sm.get("video_url")
    if not vurl:
        return None
    return {"code": code, "media_id": sm.get("id"), "music": _embed_music(sm),
            "video_url": vurl, "thumbnail": sm.get("display_url") or sm.get("thumbnail_src"),
            "owner": (sm.get("owner") or {}).get("username"), "caption": _embed_caption(sm)}


# LOGGED-OUT GRAPHQL (2026-09-30, server job B). The embed page WITHHOLDS video_url when its
# context says "copyright_blocked": true - Meta will not play licensed music inside an embed.
# That was the droplet's IG "error" in 0.26 s (Dd5RwwHomX9, Dd05qIQPGAl: 2 of 9 public reels
# tested). The Mac never saw it because IG_LOCAL_SESSION=1 quietly took the owner's login next.
# instagram.com's own logged-out post page asks this GraphQL query for the same media and
# gets video_versions with the audio track intact (measured on the droplet: 9 of 9 reels,
# 0.3-1.1 s; the copyright_blocked reel's mp4 was 6.8 MB, h264 + AAC 33 s, 0.22 s from
# scontent.cdninstagram.com). No cookies from any account: the LSD token and the guest
# cookies (mid, ig_did, datr) come from the embed page the same session just fetched. Same
# doc_id and headers as yt-dlp 2026.08.19's logged-out path; override with CRATE_IG_GQL_DOC
# if Instagram rotates it. It gives NO music fields logged out, so naming stays the embed's.
IG_GQL_DOC = os.environ.get("CRATE_IG_GQL_DOC", "27130156389949648")
IG_GQL_TIMEOUT = float(os.environ.get("CRATE_IG_GQL_TIMEOUT_S", "8"))
_GQL_NAME = "PolarisLoggedOutDesktopWWWPostRootContentQuery"
_API_HDR = {"X-IG-App-ID": IG_APP_ID, "X-ASBD-ID": "359341", "X-IG-WWW-Claim": "0",
            "Origin": "https://www.instagram.com", "Accept": "*/*"}


def _home_lsd(sess):
    """A fresh LSD token (and guest cookies into sess) from the logged-out home page."""
    try:
        h = sess.get("https://www.instagram.com/", timeout=IG_GQL_TIMEOUT)
    except Exception:
        return None
    m = re.search(r'<script\b[^>]*\bid="__eqmc"[^>]*>(\{.*?\})</script>', h.text)
    if m:
        try:
            tok = json.loads(m.group(1)).get("l")
            if tok:
                return tok
        except Exception:
            pass
    m = re.search(r'\["LSD",\[\],\{"token":"([^"]+)"', h.text)
    return m.group(1) if m else None


def _graphql_media(code, sess, lsd, timeout=None, info=None, tag="gql"):
    """-> (state, product). state: "ok" (product = if_not_gated_logged_out), "none" (Instagram
    answered: no such media for a logged-out viewer), "gated" (media exists, logged-out view
    withheld), "fail" (no usable answer: timeout, HTML instead of JSON, rate limit).
    `info` gets <tag>_st and <tag>_kind (json / html / login / other / net)."""
    info = {} if info is None else info
    hdr = dict(_API_HDR, **{"X-FB-Friendly-Name": _GQL_NAME, "X-Requested-With": "XMLHttpRequest",
                            "Content-Type": "application/x-www-form-urlencoded",
                            "Referer": "https://www.instagram.com/reel/%s/" % code})
    data = {"fb_api_caller_class": "RelayModern", "fb_api_req_friendly_name": _GQL_NAME,
            "server_timestamps": "true", "doc_id": IG_GQL_DOC,
            "variables": json.dumps({"media_id": str(shortcode_to_mediaid(code))},
                                    separators=(",", ":"))}
    if lsd:
        hdr["X-FB-LSD"] = lsd
        data["lsd"] = lsd
    try:
        r = sess.post("https://www.instagram.com/api/graphql", data=data, headers=hdr,
                      timeout=timeout or IG_GQL_TIMEOUT)
    except Exception:
        info[tag + "_st"], info[tag + "_kind"] = None, "net"
        return "fail", None
    info[tag + "_st"] = getattr(r, "status_code", None)
    try:
        j = r.json()
        info[tag + "_kind"] = "json"
    except Exception:
        body = (getattr(r, "text", "") or "")[:4000]
        info[tag + "_kind"] = ("login" if "/accounts/login" in str(getattr(r, "url", "") or "")
                               else "html" if body.lstrip().startswith("<") else "other")
        return "fail", None
    if not isinstance(j, dict) or "data" not in j:
        return "fail", None
    media = (j.get("data") or {}).get("xig_polaris_media")
    if not media:
        return "none", None
    pi = media.get("if_not_gated_logged_out")
    if not pi:
        return "gated", None
    return "ok", pi


def _product_video(pi):
    """The first playable video in a logged-out product: the reel itself, or the first video
    slide of a carousel. None for a photo post."""
    vv = pi.get("video_versions") or []
    if vv and vv[0].get("url"):
        return vv[0]["url"]
    for it in pi.get("carousel_media") or []:
        # SILENT SLIDES (2026-12-04, Konnor's /p/Dgdy-DmEUGK/): a photo carousel with a song on
        # top can hold video slides with no sound (has_audio False). Taking one handed ffmpeg a
        # video-only mp4 and the scan died with "Error opening output file". The song on a
        # photo post is only served to a logged-in viewer, so such a carousel reads as a photo
        # post here and goes to the login fallback (or the photo-post card) instead.
        if (it or {}).get("has_audio") is False:
            continue
        vv = (it or {}).get("video_versions") or []
        if vv and vv[0].get("url"):
            return vv[0]["url"]
    return None


def _ruling(code, sess):
    """Instagram's own accessibility verdict for a logged-out viewer.
    -> (http status or None, "title: description" or "")."""
    try:
        r = sess.get("https://www.instagram.com/api/v1/web/get_ruling_for_content/",
                     params={"content_type": "MEDIA",
                             "target_id": str(shortcode_to_mediaid(code))},
                     headers=_API_HDR, timeout=IG_GQL_TIMEOUT)
    except Exception:
        return None, ""
    try:
        j = r.json()
    except Exception:
        j = {}
    msg = ": ".join(x for x in ((j.get("title") or "").strip(),
                                (j.get("description") or "").strip()) if x)
    return r.status_code, msg


# WHY A REEL IS NOT PUBLIC (zero-ig, Wed 16 Dec 2026, reel DayHqd3srh5). The logged-out GraphQL said
# "none" (xig_polaris_media null) and the embed said "The link to this photo or video may be broken",
# from the droplet (US), the test box (Toronto) and the Mac (home IP) alike, and get_ruling_for_content
# answered 200 with an empty title, the same as for a public reel. So the card guessed "private,
# region-locked, or unavailable" and the negative cache kept that guess 10 minutes. Instagram's own
# oEmbed route answers logged out and says which one it is (measured 16 Dec, curl_cffi Chrome):
#   200 = public (Dg5V6EoIgvx, Dgpkhf4HMKn), 404 "No Media Match" = deleted (Dd5RwwHomX9, Dd05qIQPGAl),
#   403 "Private media" = a private account (the 39-character share link DgtHas-FVMODQ_...),
#   400 "geoblock_required" + "People under 15 can't see this content" = an age-gated account
#   (DayHqd3srh5: no logged-out viewer anywhere can read it; only the mic can).
# _verdict asks the old ruling first (its 404 and its "restricted" text are kept as they were) and
# oEmbed when the ruling says nothing. A "none" that oEmbed calls public is not an answer: it goes
# to the relays and patience like a "did not answer". Only a confirmed verdict is negative-cached.
IG_OEMBED = (os.environ.get("CRATE_IG_OEMBED") or "1").strip().lower() not in ("0", "off", "false", "no")
_AGE_WORDS = ("restricted", "years old", "can't see", "can’t see", "geoblock")


def _oembed(code, sess):
    """Instagram's logged-out oEmbed answer for a post -> (http status or None, json dict)."""
    try:
        r = sess.get("https://www.instagram.com/api/v1/oembed/",
                     params={"url": "https://www.instagram.com/p/%s/" % code},
                     headers=_API_HDR, timeout=IG_GQL_TIMEOUT)
    except Exception:
        return None, {}
    try:
        j = r.json()
    except Exception:
        j = {}
    return getattr(r, "status_code", None), (j if isinstance(j, dict) else {})


def _verdict(code, sess, memo=None):
    """What Instagram says about a post a logged-out read could not see.
    -> {"kind": "gone" | "age" | "private" | "public" | None, "msg": text, "src": ruling | oembed | code}.
    `memo` (a dict) keeps the answer so one scan asks once."""
    if memo is not None and "kind" in memo:
        return memo
    v = {"kind": None, "msg": "", "src": None}
    status, msg = _ruling(code, sess) if sess is not None else (None, "")
    low = msg.lower()
    if status == 404:
        v.update(kind="gone", src="ruling")
    elif msg and any(w in low for w in _AGE_WORDS):
        v.update(kind="age", msg=msg, src="ruling")
    elif len(code) > 28:
        v.update(kind="private", src="code")
    elif sess is not None:
        if IG_OEMBED:
            st, j = _oembed(code, sess)
            m = " ".join(str(j.get(k) or "") for k in ("message", "title", "description")).strip()
            mlow = m.lower()
            if st == 200 and (j.get("author_name") or j.get("media_id")):
                v.update(kind="public", src="oembed")
            elif st == 404:
                v.update(kind="gone", src="oembed")
            elif st == 403 or "private media" in mlow:
                v.update(kind="private", src="oembed")
            elif st == 400 and any(w in mlow for w in _AGE_WORDS):
                v.update(kind="age", msg=(j.get("title") or j.get("description") or "").strip(),
                         src="oembed")
            v["oembed_st"] = st
    if memo is not None:
        memo.update(v)
        return memo
    return v


class Unreadable(RuntimeError):
    """A post the logged-out routes could not read. str() keeps the old wording (crate.html's error
    card matches on it). `kind` is the reason for the page: age | gone | private | photo | busy.
    `confirmed` = Instagram itself said so (only those are negative-cached)."""
    def __init__(self, msg, kind, confirmed=False):
        RuntimeError.__init__(self, msg)
        self.kind, self.confirmed = kind, confirmed


def _logged_out_reel(code, page, sess, retry=True, timeout=None, info=None):
    """Embed first (one request, carries the naming). If it withholds the video, the
    logged-out GraphQL query. -> (result or None, why) where why explains a None:
    "photo", "none", "gated", "fail". retry=False skips the fresh-identity retry (a relay
    attempt gets one try; its fresh session would leave the relay). `page` is the embed
    page the caller already fetched (None = it did not come back: never refetched here)."""
    r = _embed_reel(code, page, fetched=True)
    if r:
        return r, None
    if sess is None:
        return None, "fail"
    lsd = (page or {}).get("lsd")
    state, pi = _graphql_media(code, sess, lsd, timeout, info=info)
    if state == "fail" and retry:
        # one retry with a fresh guest identity + token from the home page
        try:
            sess2 = _cr.Session(impersonate="chrome")
            lsd2 = _home_lsd(sess2)
            if lsd2:
                sess = sess2
                state, pi = _graphql_media(code, sess, lsd2, info=info, tag="gql2")
        except Exception:
            pass
    if state != "ok":
        return None, state
    return _product_reel(code, pi, page)


def _product_reel(code, pi, page=None):
    """A logged-out GraphQL product (+ the embed page, for the naming) -> (result, None), or
    (None, "photo") when it holds no playable video. Shared by the server's own read and the
    phone's (phone_fetch.py), so both map Instagram's answer the same way."""
    vurl = _product_video(pi)
    if not vurl:
        return None, "photo"
    sm = (page or {}).get("sm") or {}
    user = (pi.get("user") or {}).get("username")
    img = ((pi.get("image_versions2") or {}).get("candidates") or [{}])[0].get("url")
    if sm:
        music = _embed_music(sm)
        cap = _embed_caption(sm)
    else:
        music = {"title": "Original audio", "artist": user, "is_original": True, "id": None}
        cap = ""
    if not cap:
        cap = ((pi.get("caption") or {}).get("text") or "")[:120]
    return {"code": code, "media_id": str(pi.get("pk") or pi.get("id") or ""),
            "music": music, "video_url": vurl,
            "thumbnail": sm.get("display_url") or sm.get("thumbnail_src") or img,
            "owner": user or (sm.get("owner") or {}).get("username"), "caption": cap,
            "via": "graphql"}, None


# RELAY FALLBACK (2026-12-13, Konnor's reels Dg5V6EoIgvx / DfOQ03kpoMn / DehTIa-Igz4). Instagram
# throttles the droplet's own IP in bursts: 13 IG scans on 12-13 died in 1.3-1.8 s with "did not
# answer" (cluster 20:02-20:05 UTC), and the same reels read fine on embed + GraphQL from the same
# box minutes later. When the logged-out route says "fail" from this IP, the same logged-out
# requests go once through each of up to CRATE_IG_RELAY_TRIES relays: the Shazam relays
# (CRATE_SHAZAM_PROXIES, tinyproxy on small droplets, open to this server only) unless
# CRATE_IG_PROXIES names others. Round-robin across scans, short timeouts, a budget for the whole
# relay phase. Still no login and no cookies from any account. The CDN video URL a relay gets is
# not tied to the relay's IP (measured: 206 from the droplet directly), so the download is direct.
# With no relay left (or none configured, the Mac) one direct retry after CRATE_IG_DIRECT_RETRY_S.
# A relay's real answer (photo / none / gated) is kept, so the error card says why, not "busy".
# CRATE_IG_RELAY=0 turns all of it off. tlog stage "ig_route" says which route won.
IG_RELAY_ON = (os.environ.get("CRATE_IG_RELAY") or "1").strip().lower() not in ("0", "off", "false", "no")
IG_RELAYS = [u.strip() for u in (os.environ.get("CRATE_IG_PROXIES")
                                 or os.environ.get("CRATE_SHAZAM_PROXIES") or "").split(",") if u.strip()]
IG_RELAY_TRIES = int(os.environ.get("CRATE_IG_RELAY_TRIES") or 3)
IG_RELAY_TIMEOUT = float(os.environ.get("CRATE_IG_RELAY_TIMEOUT_S") or 4)
IG_RELAY_BUDGET = float(os.environ.get("CRATE_IG_RELAY_BUDGET_S") or 12)
IG_DIRECT_RETRY_S = float(os.environ.get("CRATE_IG_DIRECT_RETRY_S") or 1.5)    # 0 = no direct retry
_RELAY_LOCK = threading.Lock()
_relay_next = [0]


def _relay_order(n):
    """Indexes of the next n relays. Each call starts where the last one stopped, so back-to-back
    failing scans do not hammer the same relay."""
    with _RELAY_LOCK:
        if not IG_RELAYS or n <= 0:
            return []
        n = min(n, len(IG_RELAYS))
        i = _relay_next[0] % len(IG_RELAYS)
        _relay_next[0] = i + n
        return [(i + k) % len(IG_RELAYS) for k in range(n)]


def _tlog(stage, secs, **kw):
    # crate_engine owns the timing log and imports this module, so it is looked up, not imported
    E = sys.modules.get("crate_engine")
    if E is not None:
        try:
            E.tlog(stage, secs, **kw)
        except Exception:
            pass


def _try_row(route, t0, code, info, why, relay=None):
    """One tlog row per attempt (direct, each relay, the direct retry): what Instagram said."""
    _tlog("ig_try", time.time() - t0, code=code, route=route, relay=relay, why=why,
          **{k: info.get(k) for k in ("embed_st", "embed_kind", "gql_st", "gql_kind",
                                      "gql2_st", "gql2_kind", "verdict") if k in info})


def _relay_reel(code):
    """The logged-out route through the relays, one attempt each.
    -> (result or None, why, tries, relay index or None, session or None)."""
    t0, tries = time.time(), 0
    for idx in _relay_order(IG_RELAY_TRIES):
        if time.time() - t0 >= IG_RELAY_BUDGET:
            break
        tries += 1
        px = IG_RELAYS[idx]
        try:
            s = _cr.Session(impersonate="chrome", proxies={"http": px, "https": px})
        except Exception:
            continue
        t1, info = time.time(), {}
        page = _embed_page(code, s, timeout=IG_RELAY_TIMEOUT, info=info)
        r, why = _logged_out_reel(code, page, s, retry=False, timeout=IG_RELAY_TIMEOUT, info=info)
        _try_row("relay", t1, code, info, why, relay=idx)
        if r and r.get("video_url"):
            return r, None, tries, idx, s
        if why != "fail":
            # Instagram answered (photo post, no such media, gated): another IP will not change it
            return None, why, tries, idx, s
    return None, "fail", tries, None, None


# --------------------------------------------------------- login (fallback)
def _keychain_key():
    pw = subprocess.check_output(
        ["security", "find-generic-password", "-w", "-s", "Chrome Safe Storage", "-a", "Chrome"]
    ).strip()
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives import hashes
    kdf = PBKDF2HMAC(algorithm=hashes.SHA1(), length=16, salt=b"saltysalt", iterations=1003)
    return kdf.derive(pw)


def _decrypt_v10(enc, key):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    dec = Cipher(algorithms.AES(key), modes.CBC(b" " * 16)).decryptor()
    pt = dec.update(enc[3:]) + dec.finalize()
    pt = pt[: -pt[-1]]
    try:
        return pt.decode("utf-8")
    except UnicodeDecodeError:
        return pt[32:].decode("utf-8", "replace")


def ig_cookies():
    # On the server there is no Chrome: the owner's exported login lives in a file
    # (IG_COOKIE_FILE, mode 0640 root:addify, values never logged). Owner decision 2026-09-30.
    path = os.environ.get("IG_COOKIE_FILE")
    if path and os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    key = _keychain_key()
    tmp = tempfile.mktemp(); shutil.copy(CHROME_DIR, tmp)
    con = sqlite3.connect(tmp); cur = con.cursor()
    cur.execute("SELECT name, encrypted_value FROM cookies WHERE host_key LIKE '%instagram%'")
    jar = {}
    for name, enc in cur.fetchall():
        if enc[:3] == b"v10":
            try:
                jar[name] = _decrypt_v10(enc, key)
            except Exception:
                pass
    con.close(); os.remove(tmp)
    return jar


def shortcode_to_mediaid(code):
    # A private account's share link carries the shortcode plus 28 more characters
    # (yt-dlp's _id_to_pk does the same). Decoding all of it gives a media id that exists
    # nowhere, so every lookup of a private link used to read as "removed".
    if len(code) > 28:
        code = code[:-28]
    mid = 0
    for c in code:
        mid = mid * 64 + ALPHABET.index(c)
    return mid


def _cookie_reel(url):
    """Owner's local login - only for private/owner reels the guest path can't see."""
    code = parse_code(url)
    mid = shortcode_to_mediaid(code)
    jar = ig_cookies()
    cookie = "; ".join("%s=%s" % (k, v) for k, v in jar.items())
    api = "https://www.instagram.com/api/v1/media/%d/info/" % mid
    req = urllib.request.Request(api, headers={
        "User-Agent": UA, "X-IG-App-ID": IG_APP_ID, "X-CSRFToken": jar.get("csrftoken", ""),
        "Cookie": cookie, "Referer": "https://www.instagram.com/reel/%s/" % code})
    with urllib.request.urlopen(req, timeout=30) as r:
        item = json.load(r)["items"][0]
    return _item_reel(code, item, mid)


def _item_reel(code, item, mid=None):
    """One media item in Instagram's private-API shape (media/<id>/info items[0]) -> the reel dict.
    Shared by the owner's login backup and the paid route (_paid_reel), which answers the same shape."""
    if mid is None:
        mid = item.get("pk") or str(item.get("id") or "").split("_")[0]
    out = {"code": code, "media_id": str(mid), "music": None, "video_url": None,
           "thumbnail": None, "owner": (item.get("user") or {}).get("username"), "caption": ""}
    vv = item.get("video_versions") or []
    if vv:
        out["video_url"] = vv[0]["url"]
    img = (item.get("image_versions2") or {}).get("candidates") or []
    if img:
        out["thumbnail"] = img[0].get("url")
    # PHOTO POSTS AND SLIDESHOWS CARRY MUSIC TOO.
    # Reels put it in clips_metadata; a carousel or single photo (media_type 8/1) has no
    # clips_metadata at all and puts the same structure under music_metadata instead.
    # Only reels were being read, so a slideshow with a licensed track attached looked
    # like it had no audio whatsoever - and with no video_url there was nothing to
    # fingerprint either. music_metadata gives BOTH the naming and a downloadable asset.
    clips = item.get("clips_metadata") or {}
    mm = item.get("music_metadata") or {}
    mus = clips.get("music_info") or mm.get("music_info")
    if mus:
        a = mus.get("music_asset_info") or {}
        out["music"] = {"title": a.get("title"), "artist": a.get("display_artist"),
                        "is_original": False, "id": a.get("audio_cluster_id")}
        # the track's own audio, when the post has no video to pull from
        out["audio_url"] = (a.get("progressive_download_url")
                            or a.get("fast_start_progressive_download_url"))
        if a.get("cover_artwork_uri"):
            out["art"] = a.get("cover_artwork_uri")
    else:
        osi = clips.get("original_sound_info") or mm.get("original_sound_info") or {}
        out["music"] = {"title": osi.get("original_audio_title") or "Original audio",
                        "artist": (osi.get("ig_artist") or {}).get("username"),
                        "is_original": True, "id": osi.get("audio_asset_id")}
        out["audio_url"] = osi.get("progressive_download_url")
    return out


# IG COMMENT HINTS (2026-12-05, Roham's X taps on DgTc3DmInob / DgeYUDgxsKk / DgQTKPKBtJ4).
# TikTok's comments have fed the base-song vote since September; Instagram's never did, so an
# IG "Original audio" clip was named by Shazam alone. On phonk edits Shazam's catalogue is full
# of re-titled copies: DgTc3DmInob's audio answered "nuts - SLIDE02" at four rates (one
# corrected speed, 1.24x), the engine searched Lil Peep "nuts", and the clip's own replies say
# "Struct" (7 and 4 likes, under "Name of song please", 53 likes). Same shape as TikTok's
# reader: top-level rows plus the replies under song questions, where the answer lives.
# Comments need a login (logged out, the API answers the HTML shell), so this rides the same
# switch as the logged-in reel path, IG_LOCAL_SESSION=1, and is capped per hour.
IG_COMMENTS_ON = (os.environ.get("CRATE_IG_COMMENTS") or "1").strip().lower() in ("1", "on", "true", "yes")
IG_COMMENTS_PER_HOUR = int(os.environ.get("CRATE_IG_COMMENTS_PER_HOUR") or 40)
IG_COMMENTS_THREADS = 2          # reply threads read per clip, the most-liked song questions
_igc_calls = []


def _igc_budget():
    import time
    now = time.time()
    _igc_calls[:] = [t for t in _igc_calls if now - t < 3600]
    if len(_igc_calls) >= IG_COMMENTS_PER_HOUR:
        return False
    _igc_calls.append(now)
    return True


def ig_comments(url, ask_re=None, thanks_re=None, poster=None, timeout=6.0):
    """The post's comments, shaped like crate_engine.tiktok_comments rows so comment_song_hints
    reads them unchanged: (text, {"likes", "who"[, "creator"]}) for top-level comments and
    (text, {"reply": True, "to_ask": True, "likes", "thanked", "who", "parent"}) for replies
    under a song question. [] whenever it cannot run (no login switch, no session, cap, error):
    a missing hint must never fail a scan."""
    if not (IG_COMMENTS_ON and HAVE_CFFI and os.environ.get("IG_LOCAL_SESSION") == "1"):
        return []
    code = parse_code(url)
    if not code:
        return []
    try:
        jar = ig_cookies()
    except Exception:
        return []
    if not jar.get("sessionid") or not _igc_budget():
        return []
    mid = shortcode_to_mediaid(code)
    hdr = {"X-IG-App-ID": IG_APP_ID, "X-CSRFToken": jar.get("csrftoken", ""),
           "X-Requested-With": "XMLHttpRequest",
           "Referer": "https://www.instagram.com/p/%s/" % code}
    try:
        s = _cr.Session(impersonate="chrome")
        r = s.get("https://www.instagram.com/api/v1/media/%d/comments/"
                  "?can_support_threading=true&permalink_enabled=false" % mid,
                  headers=hdr, cookies=jar, timeout=timeout)
        if r.status_code != 200 or "json" not in (r.headers.get("content-type") or ""):
            return []
        top = r.json().get("comments") or []
    except Exception:
        return []
    owners = {(p or "").lower() for p in ([poster] if isinstance(poster, str) else (poster or [])) if p}
    out, asks = [], []
    for c in top:
        t = (c.get("text") or "").strip()
        who = (c.get("user") or {}).get("username")
        m = {"likes": int(c.get("comment_like_count") or 0), "who": who}
        if who and who.lower() in owners:
            m["creator"] = True
        if t:
            out.append((t, m))
        if ask_re is not None and t and ask_re.search(t) and (c.get("child_comment_count") or 0) > 0:
            asks.append(c)
    asks.sort(key=lambda c: -(c.get("comment_like_count") or 0))
    for c in asks[:IG_COMMENTS_THREADS]:
        try:
            rr = s.get("https://www.instagram.com/api/v1/media/%d/comments/%s/child_comments/"
                       % (mid, c.get("pk")), headers=hdr, cookies=jar, timeout=timeout)
            kids = (rr.json().get("child_comments") or []) if rr.status_code == 200 else []
        except Exception:
            kids = []
        texts = [(k.get("text") or "").strip() for k in kids]
        thanked = bool(thanks_re is not None and any(thanks_re.search(t) for t in texts if t))
        for k, t in zip(kids, texts):
            if not t:
                continue
            who = (k.get("user") or {}).get("username")
            m = {"reply": True, "to_ask": True, "likes": int(k.get("comment_like_count") or 0),
                 "thanked": thanked, "who": who, "parent": (c.get("text") or "")[:100]}
            if who and who.lower() in owners:
                m["creator"] = True
            out.append((t, m))
    return out


def fetch_reel(url, direct=True, login_on_fail=True, info=None, retry_blocked=True):
    """Public reels: no login (embed, then logged-out GraphQL). Private/owner reels: the
    owner's own session, and only when IG_LOCAL_SESSION=1 (the Mac; off on the server).

    direct=False skips this IP (both the first attempt and the direct retry) and goes straight
    to the relays: get_reel's cooldown after a measured block. login_on_fail=False keeps the
    login fallback for a definite answer only (get_reel asks again later on a "fail").
    retry_blocked=False: no direct retry after a measured block on this IP (get_reel; the
    retry 1.5 s later can only land on the same throttle). `info` (a dict) comes back with
    route, block and what Instagram said to the direct attempt.

    The errors are worded for crate.html's error card, which matches on them:
    "video is unavailable" (deleted), "age restricted", "photo post", "did not answer"."""
    code = parse_code(url)
    if not code:
        raise ValueError("not an instagram reel/post url")
    info = {} if info is None else info
    sess = None
    t0 = time.time()
    dinfo, vmemo = {}, {}
    if direct:
        if HAVE_CFFI:
            try:
                sess = _cr.Session(impersonate="chrome")
            except Exception:
                sess = None
        page = _embed_page(code, sess, info=dinfo)
        r, why = _logged_out_reel(code, page, sess, info=dinfo)
        route = "direct"
        if why in ("none", "gated") and sess is not None:
            # Instagram says the post is public, yet this read saw nothing: not an answer
            v = _verdict(code, sess, vmemo)
            dinfo["verdict"] = v.get("kind")
            if v.get("kind") == "public":
                why = "fail"
                vmemo.clear()
        if not (r and r.get("video_url")):
            _try_row("direct", t0, code, dinfo, why)
    else:
        r, why, route = None, "fail", "cooled"
    tries, relay = 0, None
    if not (r and r.get("video_url")) and why == "fail" and IG_RELAY_ON and HAVE_CFFI:
        # this IP got no usable answer (or is cooling down): the relays, then one direct retry
        r2, why2, tries, relay, s2 = _relay_reel(code)
        if r2:
            r, why, route = r2, None, "relay"
        elif why2 != "fail":
            why, sess, route = why2, s2, "relay_answer"
        elif IG_DIRECT_RETRY_S > 0 and direct and (retry_blocked or not _blocked(dinfo)):
            time.sleep(IG_DIRECT_RETRY_S)
            t3, rinfo = time.time(), {}
            try:
                s3 = _cr.Session(impersonate="chrome")
                page3 = _embed_page(code, s3, timeout=IG_GQL_TIMEOUT, info=rinfo)
                r3, why3 = _logged_out_reel(code, page3, s3, retry=False, info=rinfo)
            except Exception:
                r3, why3, s3 = None, "fail", None
            route = "direct_retry"
            if not (r3 and r3.get("video_url")):
                _try_row("direct_retry", t3, code, rinfo, why3)
            if r3 and r3.get("video_url"):
                r, why = r3, None
            elif why3 != "fail":
                why, sess = why3, s3
    if not (r and r.get("video_url")) and route != "relay_answer":
        route = "failed"
    # a measured block on this IP, or a relay reading what this IP could not: get_reel cools down
    block = _blocked(dinfo) or (direct and route == "relay")
    info.update(route=route, block=block, direct=direct, relay_tries=tries, why=why,
                **{k: dinfo[k] for k in ("embed_st", "embed_kind", "gql_st", "gql_kind", "verdict")
                   if k in dinfo})
    _tlog("ig_route", time.time() - t0, code=code, route=route, why=why, relay_tries=tries,
          relay=relay, via=(r or {}).get("via") or ("embed" if r else None), direct=direct,
          block=block, **{k: dinfo[k] for k in ("embed_st", "embed_kind", "gql_st", "gql_kind",
                                                "verdict") if k in dinfo})
    if r and r.get("video_url"):
        return r
    # LOGGED-IN FALLBACK - off unless IG_LOCAL_SESSION=1.
    #
    # Meta's platform-terms wins (BrandTotal, Voyager) were all logged-in fact patterns;
    # their one loss (Bright Data, 2024) was logged-out-only. So a HOSTED Addify serving
    # other people must never take this path - default off, and production leaves it off.
    #
    # But this server also runs on one person's own Mac reading their own Instagram
    # session to look at their own feed, which is a different thing entirely from a
    # service scraping on behalf of strangers. Killing it outright just broke local
    # testing for no safety gain, so it is a switch rather than a deletion.
    if (os.environ.get("IG_LOCAL_SESSION") == "1" and _cookie_reel_on()
            and (login_on_fail or why != "fail")):
        try:
            return _cookie_reel(url)
        except urllib.error.HTTPError as e:
            # AGE-GATED ACCOUNTS answer 400 {"message":"geoblock_required",
            # "title":"People under 25 can't see this content"}. Nothing retries past
            # that, so say so instead of the generic private/region line.
            try:
                body = e.read().decode("utf-8", "replace")
            except Exception:
                body = ""
            if "geoblock_required" in body or "can't see this content" in body:
                raise RuntimeError("instagram account limits who can see this post (age restricted)")
        except Exception:
            pass
    raise _unreadable(code, why, sess, vmemo)


# THE LOGIN BACKUP ON THE SERVER (CRATE_IG_COOKIE_REEL, 2026-12-13). On the droplet every failed
# scan sent the owner's sessionid through urllib, whose TLS fingerprint gets Instagram's HTML
# shell (measured 12-13: 200 text/html, 637,640 bytes -> JSONDecodeError). It rescued no scan and
# showed his account to Instagram as a bot from a datacenter IP, the account ig_comments needs.
# Default: off in server mode (ADDIFY_SCAN_SLOTS set), on everywhere else (the owner's Mac, as
# before). CRATE_IG_COOKIE_REEL=1 / 0 forces it. ig_comments is untouched.
def _cookie_reel_on():
    v = (os.environ.get("CRATE_IG_COOKIE_REEL") or "").strip().lower()
    if v:
        return v not in ("0", "off", "false", "no")
    return not (os.environ.get("ADDIFY_SCAN_SLOTS") or "").strip()


# GET_REEL (2026-12-13): what the engine calls. Three things on top of fetch_reel, each its own
# switch, all on by default:
# - REEL CACHE (CRATE_IG_CACHE_H=24, 0 = off). fetch_reel's answer (URLs, music, owner, caption:
#   JSON only, never audio) kept in RAM by shortcode until the lower of 24 h and the CDN link's
#   own expiry (oe=) minus 1 h; 1 h when the link carries none. Live tlog 12-06..12-13: 43 of
#   227 IG scans re-scanned a reel read fine in the previous 24 h, and 6 of the 16 "did not
#   answer" failures were such reels. A definite answer (photo post, deleted, private, gated) is
#   kept CRATE_IG_NEG_S=600 s. A "did not answer" is never kept.
# - COOLDOWN (CRATE_IG_COOL_S=180, 0 = off). After a measured block on this IP (401 / 403 / 429
#   or the login page) or a relay reading a reel this IP could not, no request leaves this IP
#   for 180 s; every attempt goes through the relays. The morning window of 12-13 lasted 147 s,
#   and the retry storm (DeXagCbtScT failed 7 times in 2.5 min) landed on the throttled IP.
# - PATIENCE (CRATE_IG_PATIENCE_S=30, 0 = off). A "did not answer" is asked again at +5 s and
#   +15 s (fresh relays from the round-robin, this IP only when not cooling) before the error
#   card, and the page's step line says so (set_wait_note). Absorbs short gaps, not a whole
#   47-147 s window: that is what the relays and the page's own 20 s retry are for.
IG_CACHE_H = float(os.environ.get("CRATE_IG_CACHE_H") or 24)
IG_NEG_S = float(os.environ.get("CRATE_IG_NEG_S") or 600)
IG_COOL_S = float(os.environ.get("CRATE_IG_COOL_S") or 180)
# ZERO ERRORS (zero-ig, 16 Dec 2026): 30 s / two retries covered a short gap only. The measured windows
# were 147 s (13 Dec 10:44-10:46, DeXagCbtScT failed 7 times) and ~3 min (20:02-20:05). Patience is
# now 60 s over four retries (+5, +15, +30, +45 s), each through fresh relays, and every try first
# looks for the phone's own read (PHONE FETCH) in case it landed late. The page's step line keeps
# moving ("Instagram is slow, still trying (n)"), so its 30 s liveness bound never cuts the scan;
# the page's own 20 s auto-retry then adds a second 60 s pass.
IG_PATIENCE_S = float(os.environ.get("CRATE_IG_PATIENCE_S") or 60)
IG_PATIENCE_STEPS = tuple(float(x) for x in (os.environ.get("CRATE_IG_PATIENCE_STEPS")
                                             or "5,15,30,45").split(",") if x.strip())
IG_PATIENCE_GAP = 2.0      # at least this long between the end of one try and the next
IG_CACHE_MAX = 2000
_CACHE_LOCK = threading.Lock()
_REEL_CACHE = {}           # code -> (expires, result dict)
_NEG_CACHE = {}            # code -> (expires, error message)
_COOL = {"until": 0.0}
_NOTE = threading.local()


def set_wait_note(cb):
    """server.py: a callable(message) for this thread's scan, or None. get_reel tells the page
    through it that it is still trying."""
    _NOTE.cb = cb


def _wait_note(msg):
    cb = getattr(_NOTE, "cb", None)
    if cb is not None:
        try:
            cb(msg)
        except Exception:
            pass


def _oe_expiry(link):
    """The epoch second an Instagram CDN link stops working (its oe= query value, hex), or None."""
    m = re.search(r"[?&]oe=([0-9A-Fa-f]{6,10})(?:&|$)", link or "")
    if not m:
        return None
    try:
        return int(m.group(1), 16)
    except ValueError:
        return None


def _cache_ttl(r, now):
    ttl = IG_CACHE_H * 3600.0
    oe = _oe_expiry(r.get("video_url") or r.get("audio_url"))
    if oe is None:
        return min(ttl, 3600.0)
    return min(ttl, oe - 3600.0 - now)


def _cache_put(table, code, until, val):
    with _CACHE_LOCK:
        if len(table) >= IG_CACHE_MAX:
            now = time.time()
            for k in [k for k, v in table.items() if v[0] <= now] or list(table)[:IG_CACHE_MAX // 4]:
                table.pop(k, None)
        table[code] = (until, val)


def _cache_get(table, code, now):
    with _CACHE_LOCK:
        v = table.get(code)
        if v is None:
            return None
        if v[0] <= now:
            table.pop(code, None)
            return None
        return v[1]


def cool_left():
    """Seconds this IP still skips Instagram (0 = not cooling)."""
    return max(0.0, _COOL["until"] - time.time()) if IG_COOL_S > 0 else 0.0


def _cool(why):
    if IG_COOL_S <= 0:
        return
    until = time.time() + IG_COOL_S
    if until > _COOL["until"] + 1:
        _COOL["until"] = until
        _tlog("ig_cool", IG_COOL_S, why=why)


# PAID ROUTE (CRATE_IG_PAID_KEY, unset = off; zero-ig 16 Dec 2026, NOT turned on, Roham's call). Two
# kinds of post have no logged-out reader anywhere, so no phone, relay or residential IP changes them:
#   - a photo post with a song (Dgpkhf4HMKn, DgaJBv-BNQN, DgtHas-...: the embed, the logged-out
#     GraphQL product, the post page and oEmbed carry no music field; media/<id>/info answers 401
#     require_login; the PolarisPostActionLoadPostQuery doc answers "Rate limit exceeded" 1675004
#     logged out; measured from the Mac's home IP 16 Dec);
#   - an age-gated account (DayHqd3srh5, oEmbed 400 geoblock_required).
# A data API that reads Instagram with its OWN logged-in accounts answers both in Instagram's
# private-API shape (items[0] with music_metadata / clips_metadata), which _item_reel already maps
# (a photo post comes back with the track's own audio_url, which get_source scans like a reel).
# Default vendor: HikerAPI GET /v2/media/info/by/code, header x-access-key (openapi.json read
# 16 Dec; pay as you go, no monthly fee). Addify sends only the shortcode, never a cookie. Used
# only for the kinds in CRATE_IG_PAID_FOR (default photo,age) and only after every free route.
# Measured 17 Dec against the real API (Konnor's key): the answer is wrapped in media_or_ad, which
# _paid_reel unwraps. tlog ig_paid (ok, why, kind, secs); the key is never logged.
IG_PAID_KEY = (os.environ.get("CRATE_IG_PAID_KEY") or "").strip()
IG_PAID_URL = (os.environ.get("CRATE_IG_PAID_URL")
               or "https://api.hikerapi.com/v2/media/info/by/code").strip()
IG_PAID_FOR = {x.strip() for x in (os.environ.get("CRATE_IG_PAID_FOR") or "photo,age").split(",")
               if x.strip()}
IG_PAID_TIMEOUT = float(os.environ.get("CRATE_IG_PAID_TIMEOUT_S") or 12)


def _paid_reel(code, kind):
    """The paid route for a post no free route could read, or None (off, kind not covered, no
    answer, nothing playable). Never raises."""
    if not IG_PAID_KEY or (kind not in IG_PAID_FOR and kind != "nosound") or not HAVE_CFFI:
        return None
    t0, why, out = time.time(), None, None
    base = code[:-28] if len(code) > 28 else code
    try:
        r = _cr.get(IG_PAID_URL, params={"code": base}, headers={"x-access-key": IG_PAID_KEY,
                                                                  "accept": "application/json"},
                    impersonate="chrome", timeout=IG_PAID_TIMEOUT)
        st = getattr(r, "status_code", None)
        j = r.json() if st == 200 else {}
        # HikerAPI v2 wraps the post as {"media_or_ad": {...}, "status": "ok"} (measured 17 Dec
        # on photo post DgELVu2jo7_: music_metadata inside, _item_reel maps it to the track audio).
        if isinstance(j, dict) and isinstance(j.get("media_or_ad"), dict):
            j = j["media_or_ad"]
        items = (j.get("items") if isinstance(j, dict) else None) or (
            [j] if isinstance(j, dict) and (j.get("pk") or j.get("code")) else [])
        if st != 200:
            why = "http %s" % st
        elif not items:
            why = "no item"
        else:
            out = _item_reel(code, items[0])
            if not (out.get("video_url") or out.get("audio_url")):
                why, out = "no media", None
    except Exception as e:
        why = "error:%s" % type(e).__name__
    _tlog("ig_paid", time.time() - t0, code=code, kind=kind, ok=out is not None, why=why)
    if out is not None:
        out["via"] = "paid"
    return out


def sound_read(code):
    """NO SOUND 1223: the track of a reel whose free copies came as a mute video. Logged out, Instagram leaves a
    licensed song out of the file and names nothing ("Original audio"); the paid read carries the song's name and
    its own audio file, but not on every answer, so it is asked twice.
    -> a reel dict with audio_url and music, no video, or None. Kept in the reel cache: a rescan costs nothing."""
    import copy
    for _ in range(2):
        r = _paid_reel(code, "nosound")
        if r and r.get("audio_url"):
            r["video_url"] = None
            ttl = _cache_ttl(r, time.time())
            if IG_CACHE_H > 0 and ttl > 60:
                _cache_put(_REEL_CACHE, code, time.time() + ttl, copy.deepcopy(r))
            return r
    return None


# PAID HINTS (CRATE_IG_PAID_HINTS, play-1218, default off: Roham's call, each read costs ~$0.02).
# Instagram comments need a logged-in session (0 rows on the server), and the audio page's most
# viral reel (the move tiktok-sound-id makes on TikTok) has no logged-out route at all. HikerAPI
# reads both with its own accounts (openapi.json read 18 Dec 2026):
#   GET /v2/media/info/by/code  clips_metadata.original_sound_info: audio_asset_id, original_media_id,
#                               audio_parts (songs Instagram itself found inside an original audio)
#   GET /v2/track/by/id         the audio page: items[].media with play_count (the viral reel)
#   GET /v2/media/comments      15 comments per read, Instagram's own ranking
# At most IG_PAID_HINTS_CALLS reads a scan and IG_PAID_HINTS_DAY a day per process; every read
# writes one `ig_hiker` tlog row (path, status, secs, code; never the key). The engine asks for
# this only when no crown is near by a set point of the hunt (crate_engine IG_PAID_AFTER_S).
# Measured 18 Dec on 7 no-crown reels: the reel's own top 15 comments named no song on any of
# them (2 had a "Song?" ask; the one reply read named the base song), so it ships off.
IG_PAID_HINTS = (os.environ.get("CRATE_IG_PAID_HINTS") or "off").strip().lower() in ("1", "on", "true", "yes")
IG_PAID_HINTS_CALLS = int(os.environ.get("CRATE_IG_PAID_HINTS_CALLS") or 3)
IG_PAID_HINTS_DAY = int(os.environ.get("CRATE_IG_PAID_HINTS_DAY") or 20)
IG_HIKER_BASE = (os.environ.get("CRATE_IG_HIKER_BASE") or "https://api.hikerapi.com").rstrip("/")
_HIKER_DAY = {"day": None, "n": 0}
_HIKER_LOCK = threading.Lock()


def _hiker(path, params, code, budget):
    """One HikerAPI GET -> parsed JSON or None. `budget` is the scan's own [left] counter."""
    if not (IG_PAID_KEY and HAVE_CFFI) or budget[0] <= 0:
        return None
    day = time.strftime("%Y-%m-%d", time.gmtime())
    with _HIKER_LOCK:
        if _HIKER_DAY["day"] != day:
            _HIKER_DAY.update(day=day, n=0)
        if _HIKER_DAY["n"] >= IG_PAID_HINTS_DAY:
            _tlog("ig_hiker", 0.0, path=path, code=code, skipped="day_cap", n=_HIKER_DAY["n"])
            return None
        _HIKER_DAY["n"] += 1
        n = _HIKER_DAY["n"]
    budget[0] -= 1
    t0, st, j = time.time(), None, None
    try:
        r = _cr.get(IG_HIKER_BASE + path, params=params,
                    headers={"x-access-key": IG_PAID_KEY, "accept": "application/json"},
                    impersonate="chrome", timeout=IG_PAID_TIMEOUT)
        st = getattr(r, "status_code", None)
        j = r.json() if st == 200 else None
    except Exception as e:
        st = "error:%s" % type(e).__name__
    _tlog("ig_hiker", time.time() - t0, path=path, code=code, status=st, n_today=n, ok=j is not None)
    return j


def _hiker_rows(j, owners=()):
    """/v2/media/comments -> rows shaped like tiktok_comments (text, meta)."""
    r = (j or {}).get("response") if isinstance(j, dict) else None
    out = []
    for c in ((r or {}).get("comments") or []):
        t = (c.get("text") or "").strip()
        if not t:
            continue
        who = (c.get("user") or {}).get("username")
        m = {"likes": int(c.get("comment_like_count") or 0), "who": who}
        if who and who.lower() in owners:
            m["creator"] = True
        out.append((t, m))
    return out


def paid_hint_rows(url, poster=None):
    """CRATE_IG_PAID_HINTS: (rows, info) for a reel no free route can read comments for. rows are
    tiktok_comments-shaped; info says which reads ran, the audio page's top reel and Instagram's
    own audio_parts names ("Artist - Title"). ([], info) when off or nothing came back."""
    info = {"calls": 0, "top": None, "parts": [], "why": None}
    code = parse_code(url)
    if not (IG_PAID_HINTS and IG_PAID_KEY and code):
        info["why"] = "off"
        return [], info
    budget = [IG_PAID_HINTS_CALLS]
    owners = {(p or "").lower() for p in ([poster] if isinstance(poster, str) else (poster or [])) if p}
    base = code[:-28] if len(code) > 28 else code
    mid = str(shortcode_to_mediaid(base))
    read_mid = mid
    j = _hiker("/v2/media/info/by/code", {"code": base}, code, budget)
    m = (j or {}).get("media_or_ad") if isinstance(j, dict) else None
    osi = (((m or {}).get("clips_metadata") or {}).get("original_sound_info") or {}) if m else {}
    for p in (osi.get("audio_parts") or []):
        try:
            mi = p.get("music_info") or p
            a = (mi.get("music_asset_info") or mi)
            t, ar = a.get("title"), a.get("display_artist")
            if t:
                info["parts"].append("%s - %s" % (ar, t) if ar else t)
        except Exception:
            continue
    aid = osi.get("audio_asset_id")
    src_mid = str(osi.get("original_media_id") or "")
    if src_mid and src_mid != mid:
        read_mid = src_mid                  # the sound came from another reel: its comments
        info["top"] = {"media_id": src_mid, "why": "original_media_id"}
    elif aid:
        jt = _hiker("/v2/track/by/id", {"track_id": str(aid)}, code, budget)
        items = (((jt or {}).get("response") or {}).get("items") or []) if isinstance(jt, dict) else []
        best = None
        for it in items:
            md = (it or {}).get("media") or {}
            if not md.get("pk"):
                continue
            pc = int(md.get("play_count") or md.get("ig_play_count") or 0)
            if best is None or pc > best[0]:
                best = (pc, str(md.get("pk")), md.get("code"), int(md.get("comment_count") or 0))
        if best and best[1] != mid and best[3] > 0:
            read_mid = best[1]
            info["top"] = {"media_id": best[1], "code": best[2], "plays": best[0], "why": "audio_page"}
    jc = _hiker("/v2/media/comments", {"id": read_mid}, code, budget)
    rows = _hiker_rows(jc, owners)
    info["calls"] = IG_PAID_HINTS_CALLS - budget[0]
    info["rows"] = len(rows)
    return rows, info


def _ask_phone(phone, code, timeout=None):
    """The phone's read, waiting up to `timeout` (None = phone_fetch's own WAIT_S, 0 = only if it has
    landed). An older callable that takes no timeout is asked only for the first, full wait."""
    try:
        if timeout is None:
            return phone(code)
        try:
            return phone(code, timeout)
        except TypeError:
            return None, "timeout"
    except Exception as e:
        return None, "error:%s" % type(e).__name__


def _phone_route(pr, code, secs, late=False):
    _tlog("ig_route", secs, code=code, route="phone", why=None, relay_tries=0, relay=None,
          via=pr.get("via"), direct=False, block=False, **({"late": True} if late else {}))
    return pr


def get_reel(url, phone=None):
    """fetch_reel with the reel cache, the cooldown and patience (GET_REEL above).

    PHONE FETCH (CRATE_PHONE_FETCH, phone_fetch.py). `phone` is a callable(code[, timeout]) ->
    (result or None, why) that waits a few seconds for the scanning phone's own logged-out read of
    this reel and returns it already checked (Instagram CDN link, matching shortcode and media id).
    It is asked first, right after the reel cache misses, and asked AGAIN (no wait) before every
    server retry and before any error leaves here, so a phone read that lands late still wins over
    an error card. A phone answer is used for this scan and NEVER put in the reel cache (it is
    client input); its result carries phone=True.

    Errors are ig.Unreadable (a RuntimeError, same wording as before) with .kind = age | gone |
    private | photo | busy. Only a verdict Instagram itself gave (.confirmed) is negative-cached."""
    import copy
    code = parse_code(url)
    if not code:
        return fetch_reel(url)
    now = time.time()
    if IG_CACHE_H > 0:
        hit = _cache_get(_REEL_CACHE, code, now)
        if hit is not None:
            _tlog("ig_cache", 0.0, code=code, kind="hit")
            return copy.deepcopy(hit)
    tp = time.time()
    if phone is not None:
        pr, pwhy = _ask_phone(phone, code)
        if pr and (pr.get("video_url") or pr.get("audio_url")):
            return _phone_route(pr, code, time.time() - tp)
        _tlog("ig_phone", time.time() - tp, code=code, ok=False, why=pwhy)

    def late_phone():
        # the phone's read may have landed after the first wait (or a page retry re-read it)
        if phone is None:
            return None
        pr2, w2 = _ask_phone(phone, code, 0)
        if pr2 and (pr2.get("video_url") or pr2.get("audio_url")):
            return _phone_route(pr2, code, time.time() - tp, late=True)
        return None

    if IG_NEG_S > 0:
        neg = _cache_get(_NEG_CACHE, code, now)
        if neg is not None:
            _tlog("ig_cache", 0.0, code=code, kind="neg")
            msg, kind = neg if isinstance(neg, tuple) else (neg, None)
            raise Unreadable(msg, kind, confirmed=True)
    t0 = time.time()
    steps = list(IG_PATIENCE_STEPS) if IG_PATIENCE_S > 0 else []
    n = 0
    while True:
        info = {}
        direct = cool_left() <= 0
        try:
            r = fetch_reel(url, direct=direct, login_on_fail=not steps, info=info,
                           retry_blocked=IG_COOL_S <= 0)
        except RuntimeError as e:
            msg = str(e)
            if info.get("block"):
                _cool("embed %s/%s gql %s/%s" % (info.get("embed_st"), info.get("embed_kind"),
                                                  info.get("gql_st"), info.get("gql_kind")))
            pr = late_phone()
            if pr is not None:
                return pr
            if "did not answer" not in msg:
                if IG_NEG_S > 0 and getattr(e, "confirmed", False):
                    _cache_put(_NEG_CACHE, code, time.time() + IG_NEG_S, (msg, getattr(e, "kind", None)))
                pd = _paid_reel(code, getattr(e, "kind", None))
                if pd is not None:
                    return pd
                raise
            if not steps or time.time() - t0 >= IG_PATIENCE_S:
                _tlog("ig_patience", time.time() - t0, code=code, tries=n + 1, ok=False)
                pd = _paid_reel(code, "busy")
                if pd is not None:
                    return pd
                raise
            n += 1
            _wait_note("Instagram is slow, still trying (%d)" % n)
            until = time.time() + max(IG_PATIENCE_GAP, t0 + steps.pop(0) - time.time())
            if phone is not None:
                # wait on the phone's slot instead of a blind sleep: a late read is taken at once
                pr2, _w = _ask_phone(phone, code, max(0.0, until - time.time()))
                if pr2 and (pr2.get("video_url") or pr2.get("audio_url")):
                    return _phone_route(pr2, code, time.time() - tp, late=True)
            time.sleep(max(0.0, until - time.time()))
            continue
        if info.get("block"):
            _cool("relay read it")
        if n:
            _tlog("ig_patience", time.time() - t0, code=code, tries=n + 1, ok=True)
        if IG_CACHE_H > 0 and (r.get("video_url") or r.get("audio_url")):
            ttl = _cache_ttl(r, time.time())
            if ttl > 60:
                _cache_put(_REEL_CACHE, code, time.time() + ttl, copy.deepcopy(r))
        return r


def _unreadable(code, why, sess, memo=None):
    """One honest sentence for a post no logged-out route could read, as an Unreadable error:
    the wording crate.html matches on, the kind the page shows, and whether Instagram said so."""
    if why == "photo":
        return Unreadable("instagram photo post: Instagram only shows the song on photo posts "
                          "to logged-in viewers", "photo", confirmed=True)
    if why == "fail":
        return Unreadable("instagram did not answer (busy or rate limited), try again in a minute",
                          "busy")
    # "none" / "gated" / no embed page: Instagram's own verdict (ruling, then oEmbed), asked once
    v = _verdict(code, sess, memo)
    kind, msg = v.get("kind"), v.get("msg") or ""
    if kind == "gone":
        return Unreadable("instagram video is unavailable (deleted or private)", "gone", True)
    if kind == "age":
        return Unreadable("instagram account limits who can see this post (age restricted: %s)"
                          % msg[:80], "age", True)
    if kind == "private":
        return Unreadable("instagram reel is private (only the account's followers can see it)",
                          "private", True)
    if why == "gated":
        return Unreadable("instagram reel is private, region-locked, or limited to logged-in viewers"
                          + (" (%s)" % msg[:80] if msg else ""), "private")
    return Unreadable("instagram reel is private, region-locked, or unavailable", "private")


def _why_unreadable(code, why, sess):
    """The sentence alone (older callers and tests)."""
    return str(_unreadable(code, why, sess))


if __name__ == "__main__":
    print(json.dumps(fetch_reel(sys.argv[1]), indent=2, ensure_ascii=False))
