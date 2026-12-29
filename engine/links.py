#!/usr/bin/env python3
"""Real listening destinations for a named track.

The app was only ever handing out SEARCH urls for the base song ("open a Spotify search
for these words"), which is not a link to anything - the user still has to pick. This
resolves actual track pages.

Two public, keyless APIs: Apple's iTunes Search and Deezer. Both are free, neither needs
an account, and between them they cover most commercially released music.

THE CATCH, AND WHY EVERY RESULT IS VERIFIED: these endpoints always answer. Searching
"223s YNW Melly" on iTunes returns "223s" by Precious Brown - a different artist's song
that happens to share a title - with total confidence. A wrong link is worse than no link,
so a candidate is only accepted when BOTH the title and the artist actually resemble what
was asked for. Deezer got that same query right, which is exactly why both are queried.

This also has a legal dimension. The case-law pass (review/caselaw-corrections.md) found
that contributory liability turns on whether an operator "could take simple measures" and
did not. Offering the official, licensed destination alongside an unofficial upload IS
that measure, and it rebuts the EU GS Media for-profit presumption. So this is not only a
convenience feature.
"""
import difflib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
TIMEOUT = 6.0


def _norm(s):
    """Fold for comparison: lowercase, drop bracketed extras and punctuation."""
    s = (s or "").lower()
    s = re.sub(r"\((?:feat|ft|with)[^)]*\)", " ", s)
    s = re.sub(r"\[[^\]]*\]", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _close(a, b, bar=0.72):
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= bar


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.load(r)


def _apple_track_url(u):
    """trackViewUrl -> the album page plus ?i=<track id>, so the link opens the track itself.
    Every other parameter (uo=, ls=) is dropped."""
    base = (u or "").split("?")[0]
    m = re.search(r"[?&]i=(\d+)", u or "")
    return base + "?i=" + m.group(1) if (base and m) else base


def _itunes(song, artist):
    """The Apple Music link for a named track.

    STRICT FIRST (2026-12-18, same rule as _spotify): same base title, same version words, lead
    artist agrees. A strict row keeps its track id (?i=), so the tile opens that recording. The
    old loose check took the first row whose title CONTAINED the asked one and cut the track id:
    plain "Blinding Lights" by The Weeknd opened the album "Blinding Lights (Remix) - Single" with
    ROSALIA, the first iTunes row for that search on 18 Dec.

    With no strict row (no artist given, or names that only roughly agree) it falls back to the
    old loose match and the album page, as before, except that a row naming a different version
    (remix, live, slowed and the rest of _SP_VERSION) is never taken: that is a known wrong
    version, not an unsure one, and the page's Apple Music search tile covers it."""
    q = urllib.parse.quote(("%s %s" % (artist or "", song or "")).strip())
    d = _get("https://itunes.apple.com/search?term=%s&entity=song&limit=5" % q)
    rows = d.get("results") or []

    def hit(r, url, strict):
        return {"name": "Apple Music", "kind": "apple", "url": url,
                "preview": r.get("previewUrl"),
                "art": (r.get("artworkUrl100") or "").replace("100x100", "400x400"),
                "title": r.get("trackName"), "artist": r.get("artistName"), "strict": strict}

    if artist:
        for r in rows:
            if _strict_name(r.get("trackName"), [r.get("artistName")], song, artist):
                return hit(r, _apple_track_url(r.get("trackViewUrl")), True)
    for r in rows:
        if not _close(r.get("trackName"), song):
            continue
        # artist must agree too - this is the check that rejects the Precious Brown case
        if artist and not _close(r.get("artistName"), artist):
            continue
        if _sp_versions(r.get("trackName")) != _sp_versions(song):
            continue
        return hit(r, (r.get("trackViewUrl") or "").split("?")[0], False)
    return None


def _deezer(song, artist):
    q = urllib.parse.quote(("%s %s" % (artist or "", song or "")).strip())
    d = _get("https://api.deezer.com/search?q=%s&limit=5" % q)
    for r in (d.get("data") or []):
        if not _close(r.get("title"), song):
            continue
        who = (r.get("artist") or {}).get("name")
        if artist and not _close(who, artist):
            continue
        return {"name": "Deezer", "kind": "deezer", "url": r.get("link"),
                "preview": r.get("preview"),
                "art": (r.get("album") or {}).get("cover_big"),
                "title": r.get("title"), "artist": who}
    return None


# ---- SPOTIFY TRACK LINK (Roham 30 Sep, Telegram 1673c: "tapping Spotify must land the exact
# track, not a search"). Spotify's Web API needs an app token for search; the client-credentials
# grant gives one with no user sign-in, but it needs the app's CLIENT SECRET, and neither the
# server nor the Mac holds one (checked 2026-12-18: no SPOTIFY_* name in /etc/addify, none in
# ~/.addify-keys; the old PKCE sign-in only ever carried the public client id). song.link's
# keyless API now answers 401 PUBLIC_API_ACCESS_DEPRECATED, and open.spotify.com/search is
# rendered in the browser, so there is no keyless route. So this is OFF until both
# SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET are in the engine's env, and with them it
# resolves the track by title + artist with a strict match. Anything less than a strict match
# keeps today's search link: a wrong track is worse than a search (the Precious Brown case
# above). CRATE_SPOTIFY_TRACK=0 turns it off even with the keys.
import base64
import os
import threading
import time

_SP = {"tok": None, "exp": 0.0, "cool": 0.0, "lock": threading.Lock(), "cache": {}}
_SP_CACHE_MAX = 512
_SP_CACHE_TTL = 24 * 3600
# Words that make a recording a different version. The requested title and the track's name
# must carry the same set: "Blinding Lights" never lands on "Blinding Lights - Live", and a
# "(Slowed)" name lands only on a track that says slowed too.
_SP_VERSION = ("slowed", "sped", "speed", "reverb", "nightcore", "daycore", "remix", "live",
               "acoustic", "instrumental", "karaoke", "cover", "mashup", "bass", "boosted",
               "lofi", "chopped", "screwed", "extended", "acapella", "demo", "reprise")


def _sp_keys():
    if os.environ.get("CRATE_SPOTIFY_TRACK", "1").strip().lower() in ("0", "off", "false", "no"):
        return None
    cid = (os.environ.get("SPOTIFY_CLIENT_ID") or "").strip()
    sec = (os.environ.get("SPOTIFY_CLIENT_SECRET") or "").strip()
    return (cid, sec) if cid and sec else None


def _sp_http(url, data=None, headers=None):
    """One HTTP call -> (status, json_or_None, retry_after_s). Never raises on an HTTP error."""
    req = urllib.request.Request(url, data=data, headers=dict({"User-Agent": UA}, **(headers or {})))
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, json.load(r), 0.0
    except urllib.error.HTTPError as e:
        ra = 0.0
        try:
            ra = float(e.headers.get("Retry-After") or 0)
        except Exception:
            pass
        return e.code, None, ra


def _sp_token(keys):
    with _SP["lock"]:
        if _SP["tok"] and time.time() < _SP["exp"]:
            return _SP["tok"]
    auth = base64.b64encode(("%s:%s" % keys).encode()).decode()
    st, j, _ = _sp_http("https://accounts.spotify.com/api/token",
                        data=b"grant_type=client_credentials",
                        headers={"Authorization": "Basic " + auth,
                                 "Content-Type": "application/x-www-form-urlencoded"})
    if st != 200 or not j or not j.get("access_token"):
        return None
    with _SP["lock"]:
        _SP["tok"] = j["access_token"]
        _SP["exp"] = time.time() + max(60.0, float(j.get("expires_in") or 3600) - 60.0)
        return _SP["tok"]


def _sp_versions(s):
    s = (s or "").lower()
    return {w for w in _SP_VERSION if re.search(r"\b%s" % w, s)}


def _sp_base(s):
    """'Song - Remastered 2011' / 'Song (feat. X)' / 'Song [Live]' -> 'song'."""
    s = re.split(r"\s+[-–—]\s+", s or "", 1)[0]
    s = re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", s)
    return _norm(s)


def _sp_same_name(a, b):
    """Equal after folding, or one holds the other as whole words with 4+ letters."""
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= 4 and (" " + short + " ") in (" " + long_ + " ")


def _strict_name(name, artist_names, song, artist):
    """The strict match both store links use: same base title, same version words, and the
    asked lead artist (or the whole artist string) agrees with one of the track's artists."""
    if not name or not artist or _sp_base(name) != _sp_base(song):
        return False
    if _sp_versions(name) != _sp_versions(song):
        return False
    lead = re.split(r"\s*(?:,|&|\bx\b|\bfeat\.?|\bft\.?|\bfeaturing\b|\bwith\b|\band\b)\s*",
                    artist or "", 1, flags=re.I)[0]
    return any(_sp_same_name(lead, n) or _sp_same_name(artist, n) for n in artist_names if n)


def _sp_strict(track, song, artist):
    return _strict_name(track.get("name"),
                        [a.get("name") for a in (track.get("artists") or [])], song, artist)


def _spotify(song, artist):
    """-> {"name","kind","url","title","artist"} for a strictly matching Spotify track, or None.
    None (never an exception) for: no keys, no artist, a cool-down after a 429, a failed token,
    or no strict match. The caller then keeps the search link."""
    keys = _sp_keys()
    if not keys or not song or not artist:
        return None
    ck = (_norm(song), _norm(artist))
    now = time.time()
    hit = _SP["cache"].get(ck)
    if hit and now - hit[0] < _SP_CACHE_TTL:
        return hit[1]
    if now < _SP["cool"]:
        return None
    tok = _sp_token(keys)
    if not tok:
        return None
    found = None
    for q in ("track:%s artist:%s" % (song, artist), "%s %s" % (artist, song)):
        st, j, ra = _sp_http("https://api.spotify.com/v1/search?type=track&limit=10&q="
                             + urllib.parse.quote(q), headers={"Authorization": "Bearer " + tok})
        if st == 429:
            _SP["cool"] = time.time() + max(30.0, ra)
            return None
        if st == 401:
            with _SP["lock"]:
                _SP["tok"], _SP["exp"] = None, 0.0
            return None
        if st != 200 or not j:
            return None
        for t in ((j.get("tracks") or {}).get("items") or []):
            if t and t.get("id") and _sp_strict(t, song, artist):
                found = {"name": "Spotify", "kind": "spotify",
                         "url": "https://open.spotify.com/track/" + t["id"],
                         "title": t.get("name"),
                         "artist": ", ".join(a.get("name") or "" for a in t.get("artists") or [])}
                break
        if found:
            break
    if len(_SP["cache"]) >= _SP_CACHE_MAX:
        _SP["cache"].clear()
    _SP["cache"][ck] = (time.time(), found)
    return found


def official_links(song, artist=None):
    """-> {"links": [...], "preview": url_or_None, "art": url_or_None}

    `links` always contains something usable: verified track pages first, then search
    destinations for the services that have no keyless lookup (Spotify needs an app token,
    YouTube needs an API key), clearly marked so the UI can style them differently. With
    SPOTIFY_CLIENT_ID + SPOTIFY_CLIENT_SECRET set, the Spotify tile is the track itself when
    a strict title + artist match exists (see _spotify), in the same slot."""
    out, preview, art = [], None, None
    if not song:
        return {"links": [], "preview": None, "art": None}

    ex = ThreadPoolExecutor(max_workers=2)
    sp_fut = None
    t_end = time.time() + TIMEOUT + 1     # one deadline for both lookups, as before
    try:
        futs = {"apple": ex.submit(_itunes, song, artist),
                }
        if _sp_keys():
            sp_fut = ex.submit(_spotify, song, artist)
        # Deezer dropped (Roham 2026-09-04): nobody here uses it, and the row is four
        # chips wide on a phone. SoundCloud replaces it below - it is where the edits
        # actually live, which is the whole product.
        for key in ("apple",):
            try:
                hit = futs[key].result(timeout=max(0.1, t_end - time.time()))
            except Exception:
                hit = None
            if hit and hit.get("url"):
                out.append({"name": hit["name"], "kind": hit["kind"],
                            "url": hit["url"], "exact": True})
                preview = preview or hit.get("preview")
                art = art or hit.get("art")
        sp = None
        if sp_fut is not None:
            try:
                sp = sp_fut.result(timeout=max(0.1, t_end - time.time()))
            except Exception:
                sp = None
    finally:
        ex.shutdown(wait=False)

    q = urllib.parse.quote(("%s %s" % (artist or "", song)).strip())
    out.append({"name": "SoundCloud", "kind": "soundcloud", "exact": False,
                "url": "https://soundcloud.com/search?q=" + q})
    if sp and sp.get("url"):
        out.append({"name": "Spotify", "kind": "spotify", "exact": True, "url": sp["url"]})
    else:
        out.append({"name": "Spotify", "kind": "spotify", "exact": False,
                    "url": "https://open.spotify.com/search/" + q})
    out.append({"name": "YouTube", "kind": "youtube", "exact": False,
                "url": "https://www.youtube.com/results?search_query=" + q})
    return {"links": out, "preview": preview, "art": art}


if __name__ == "__main__":
    import sys
    song = sys.argv[1] if len(sys.argv) > 1 else "223's (feat. 9lokknine)"
    artist = sys.argv[2] if len(sys.argv) > 2 else "YNW Melly"
    r = official_links(song, artist)
    for l in r["links"]:
        print("%-14s %-6s %s" % (l["name"], "exact" if l["exact"] else "search", l["url"]))
    print("preview:", (r["preview"] or "-")[:80])
    print("art    :", (r["art"] or "-")[:80])
