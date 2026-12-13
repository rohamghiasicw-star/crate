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


def _embed_page(code, sess=None, timeout=25):
    """GET the embed page. -> {"sm": shortcode_media or {}, "ctx": context or {}, "lsd": token}
    or None when the page itself did not come back (network, non-200)."""
    if not HAVE_CFFI:
        return None
    url = "https://www.instagram.com/reel/%s/embed/captioned/" % code
    try:
        if sess is not None:
            r = sess.get(url, timeout=timeout)
        else:
            r = _cr.get(url, impersonate="chrome", timeout=timeout)
    except Exception:
        return None
    if r.status_code != 200:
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


def _embed_reel(code, page=None):
    """Resolve a public reel with no login, via the embed page + Chrome TLS."""
    page = page if page is not None else _embed_page(code)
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


def _graphql_media(code, sess, lsd, timeout=None):
    """-> (state, product). state: "ok" (product = if_not_gated_logged_out), "none" (Instagram
    answered: no such media for a logged-out viewer), "gated" (media exists, logged-out view
    withheld), "fail" (no usable answer: timeout, HTML instead of JSON, rate limit)."""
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
        j = r.json()
    except Exception:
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


def _logged_out_reel(code, page, sess, retry=True, timeout=None):
    """Embed first (one request, carries the naming). If it withholds the video, the
    logged-out GraphQL query. -> (result or None, why) where why explains a None:
    "photo", "none", "gated", "fail". retry=False skips the fresh-identity retry (a relay
    attempt gets one try; its fresh session would leave the relay)."""
    r = _embed_reel(code, page)
    if r:
        return r, None
    if sess is None:
        return None, "fail"
    lsd = (page or {}).get("lsd")
    state, pi = _graphql_media(code, sess, lsd, timeout)
    if state == "fail" and retry:
        # one retry with a fresh guest identity + token from the home page
        try:
            sess2 = _cr.Session(impersonate="chrome")
            lsd2 = _home_lsd(sess2)
            if lsd2:
                sess = sess2
                state, pi = _graphql_media(code, sess, lsd2)
        except Exception:
            pass
    if state != "ok":
        return None, state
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
        page = _embed_page(code, s, timeout=IG_RELAY_TIMEOUT)
        r, why = _logged_out_reel(code, page, s, retry=False, timeout=IG_RELAY_TIMEOUT)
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


def fetch_reel(url):
    """Public reels: no login (embed, then logged-out GraphQL). Private/owner reels: the
    owner's own session, and only when IG_LOCAL_SESSION=1 (the Mac; off on the server).

    The errors are worded for crate.html's error card, which matches on them:
    "video is unavailable" (deleted), "age restricted", "photo post", "did not answer"."""
    code = parse_code(url)
    if not code:
        raise ValueError("not an instagram reel/post url")
    sess = None
    if HAVE_CFFI:
        try:
            sess = _cr.Session(impersonate="chrome")
        except Exception:
            sess = None
    t0 = time.time()
    page = _embed_page(code, sess)
    r, why = _logged_out_reel(code, page, sess)
    route, tries, relay = "direct", 0, None
    if not (r and r.get("video_url")) and why == "fail" and IG_RELAY_ON and HAVE_CFFI:
        # this IP got no usable answer: the relays, then one direct retry (RELAY FALLBACK above)
        r2, why2, tries, relay, s2 = _relay_reel(code)
        if r2:
            r, why, route = r2, None, "relay"
        elif why2 != "fail":
            why, sess, route = why2, s2, "relay_answer"
        elif IG_DIRECT_RETRY_S > 0:
            time.sleep(IG_DIRECT_RETRY_S)
            try:
                s3 = _cr.Session(impersonate="chrome")
                page3 = _embed_page(code, s3, timeout=IG_GQL_TIMEOUT)
                r3, why3 = _logged_out_reel(code, page3, s3, retry=False)
            except Exception:
                r3, why3, s3 = None, "fail", None
            route = "direct_retry"
            if r3 and r3.get("video_url"):
                r, why = r3, None
            elif why3 != "fail":
                why, sess = why3, s3
    if not (r and r.get("video_url")) and route != "relay_answer":
        route = "failed"
    _tlog("ig_route", time.time() - t0, code=code, route=route, why=why, relay_tries=tries,
          relay=relay, via=(r or {}).get("via") or ("embed" if r else None))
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
    if os.environ.get("IG_LOCAL_SESSION") == "1":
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
    raise RuntimeError(_why_unreadable(code, why, sess))


def _why_unreadable(code, why, sess):
    """One honest sentence for a reel no logged-out route could read."""
    if why == "photo":
        return ("instagram photo post: Instagram only shows the song on photo posts "
                "to logged-in viewers")
    if why == "fail":
        return "instagram did not answer (busy or rate limited), try again in a minute"
    # "none" / "gated" / no embed page: ask Instagram's own accessibility verdict once.
    status, msg = _ruling(code, sess) if sess is not None else (None, "")
    if status == 404:
        return "instagram video is unavailable (deleted or private)"
    low = msg.lower()
    if msg and ("restricted" in low or "years old" in low or "can't see" in low
                or "can\u2019t see" in low):
        return "instagram account limits who can see this post (age restricted: %s)" % msg[:80]
    if len(code) > 28:
        return "instagram reel is private (only the account's followers can see it)"
    if why == "gated":
        return ("instagram reel is private, region-locked, or limited to logged-in viewers"
                + (" (%s)" % msg[:80] if msg else ""))
    return "instagram reel is private, region-locked, or unavailable"


if __name__ == "__main__":
    print(json.dumps(fetch_reel(sys.argv[1]), indent=2, ensure_ascii=False))
