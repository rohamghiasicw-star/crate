#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trending_tiktok.py - REAL TikTok trending sounds for the Trending tab.

Why not the TikTok Creative Center API: it's dead. The old
creative_radar_api/v1/popular_trend/sound/rank_list now answers
{"code":0,"msg":"deprecated"} even with a valid user-sign (the signing scheme
is MD5("A7B&9z#1G6$2K@8M!3-<uuid>-<ts>") with digit-fold XOR - implemented and
verified against the live server 2026-08-03; the auth passes, the chart is
gone). TikTok One, its replacement, ships hashtag/creator/video trends only -
no music tab at all. Full paper trail in trending_tiktok_NOTES.md.

What this uses instead (both fetched live, nothing invented):

1. tokchart.com  - an independent live TikTok chart (their own crawler).
   Since its December 2026 redesign it publishes TikTok SONG charts, global
   and per country (tiktok-trending-songs[/united-states|canada|uk|...]),
   10 free rows each with Apple cover art. fetch() reads the user's country
   first, then the other English-language charts, then global, deduped, so
   20 rows come from 2 to 3 pages. Paywalled numbers are never read.
   fetch_sounds() reads the SOUND charts (real TikTok sound ids) for
   daily/discover.py.
2. Apple Music playlist "TikTok Songs <month> 2026" (Filtr) - only tops the
   list up when the tokchart charts fail or run short. The page embeds the
   full track list as JSON (id="serialized-server-data"); no auth, no key.

fetch(limit=20, region='US') -> list of dicts:
    rank            1-based position in the merged list
    title           song / sound title
    by              artist (or sound author)
    plays_or_uses   None on song-chart and Apple rows (tokchart paywalls the
                    song numbers); fetch_sounds() rows carry the video count
    url             a TikTok search for the song until resolve_rows swaps in
                    the Apple Music track page; Apple rows: the song page
    art             cover art URL or ''
    kind            '' | 'slowed' | 'sped up' | 'remix' (detected from title)
    src             'tokchart' | 'applemusic'   (extra, for debugging/UI)
    chart           tokchart rows: which chart ('united-states', 'global', ...)
    tiktok_search   (Apple rows only, extra) tiktok.com search URL for the song

2 to 3 tokchart pages per call (up to 5 if charts overlap or fail), plus the
Apple page only when tokchart runs short. Stdlib only. Python 3.9.

Proof run:  python3 trending_tiktok.py [limit] [region]
"""

import gzip
import html as _html
import json
import re
import sys
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

TOKCHART_URL = "https://tokchart.com/"
# Filtr "TikTok Songs <month> 2026" - refreshed monthly, so the fill rows are songs
# going around RIGHT NOW. The year-long Topsify list (pl.35b7d6e334854d1585237d106e69bdc2)
# ranked months-old catalogue cuts as "trending this week" and Roham called it fake
# (war room, 2026-09-24). Both candidates were verified fetchable in the NOTES file.
APPLE_PLAYLIST_ID = "pl.d9dcaa71eae146549c216c6fc81640bd"  # TikTok Songs monthly (Filtr)

# tokchart free tier renders paywalled rows with placeholder text - any row
# carrying one of these is subscription bait, not data. Skip, never parse.
_PAYWALL_MARKERS = ("Hidden Song Title", "Premium Track", "Unlock to Reveal",
                    "Subscribe to See", "Pro Access Only", "preview-row-blur")

_EDIT_PATTERNS = (
    ("slowed",  re.compile(r"slowed|slow\s*\+?\s*reverb", re.I)),
    ("sped up", re.compile(r"sped[\s-]*up|speed\s*up|nightcore", re.I)),
    ("remix",   re.compile(r"remix|flip|bootleg|edit\b", re.I)),
)


def _kind(title):
    for label, pat in _EDIT_PATTERNS:
        if pat.search(title or ""):
            return label
    return ""


def _get(url, timeout=25):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip" or raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
    return raw.decode("utf-8", "replace")


# ---------------------------------------------------------------- tokchart --

def _strip_cell(td_html):
    """td HTML -> list of visible text fragments."""
    x = re.sub(r"<script.*?</script>", "", td_html, flags=re.S)
    x = re.sub(r"<svg.*?</svg>", "", x, flags=re.S)
    x = re.sub(r"x-data='[^']*'", "", x)
    x = re.sub(r"<[^>]+>", "\x00", x)
    out = []
    for part in x.split("\x00"):
        t = _html.unescape(part).strip()
        # alpine.js leftovers look like '{ if ($refs.img) ... }">'
        if t and "verifyImage" not in t and not t.startswith("{"):
            out.append(re.sub(r"\s+", " ", t))
    return out


def _full_int(texts):
    """['57K', '57,443'] -> 57443 (prefer the full comma form, else any int)."""
    best = None
    for t in texts:
        m = re.fullmatch(r"[\d,]+\+?", t.strip())
        if m:
            v = int(m.group(0).rstrip("+").replace(",", ""))
            if best is None or v >= best:
                best = v
    return best


# TOKCHART CHANGED ITS PAGES (found 2026-12-18). The homepage rows now link
# tokchart.com/sounds/<slug>_<id> instead of a tiktok-sound/<id> path, the columns moved, and
# the free tier shows 10 rows, so the old parser read 0 rows and every Trending row was the
# Apple playlist. tokchart also publishes SONG charts (the song behind the sounds, with Apple
# cover art) globally and per country, 10 free rows each. The Trending tab now reads those, in
# the order _song_chart_order gives, and only falls back to the Apple playlist when they fail.
# The song charts' "videos / day" numbers sit behind a paywall button (class ui-blv, aria
# "Locked. See plans"), so they are never read: a locked number is not data we were given.

_SONG_CHARTS = {"US": "united-states", "CA": "canada", "GB": "uk", "UK": "uk",
                "AU": "australia", "PH": "philippines", "NG": "nigeria"}
# English-language charts after the user's own, then the global chart
_SONG_CHART_FILL = ("united-states", "canada", "uk", "australia", None)


def _song_chart_order(region="US"):
    first = _SONG_CHARTS.get((region or "US").strip().upper())
    order = [first] if first else []
    for c in _SONG_CHART_FILL:
        if c not in order:
            order.append(c)
    return order


def _song_chart_url(chart):
    return TOKCHART_URL + "tiktok-trending-songs" + ("/" + chart if chart else "")


def _cell_texts(td_html):
    return _strip_cell(td_html)


def _parse_song_chart(page, chart=None):
    """One tokchart song chart page -> rows in chart order (title, by, art)."""
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        if any(mkr in tr for mkr in _PAYWALL_MARKERS):
            continue
        m = re.search(r'class="ui-t[^"]*">(.*?)</div>\s*<div class="ui-a[^"]*">(.*?)</div>', tr, re.S)
        if not m:
            continue                       # header row
        title = _html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
        by = _html.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
        if not title or not by or by in ("\u2013", "-"):
            continue
        am = re.search(r'<img[^>]+src="(https://[^"]+)"', tr)
        art = am.group(1) if am else ""
        if art and not re.search(r"mzstatic\.com|scdn\.co|dzcdn\.net", art):
            art = ""                       # cover art only: never a video frame
        q = urllib.parse.quote_plus(("%s %s" % (title, by))[:80])
        rows.append({
            "title": title,
            "by": by,
            "plays_or_uses": None,         # the chart's numbers are paywalled, see above
            "url": "https://www.tiktok.com/search?q=" + q,
            "art": art,
            "kind": _kind(title),
            "src": "tokchart",
            "chart": chart or "global",
            "need_url": True,              # resolve_rows swaps in the Apple Music track page
        })
    return rows


def _fetch_tokchart(region="US", want=20, get=None):
    """tokchart's TikTok SONG charts, the user's country first, deduped, until `want` rows.
    Raises only when no chart gave a row."""
    get = get or _get
    rows, seen, errors = [], set(), []
    for chart in _song_chart_order(region):
        try:
            got = _parse_song_chart(get(_song_chart_url(chart), timeout=12), chart)
        except Exception as e:
            errors.append("%s: %s" % (chart or "global", e))
            continue
        if not got:
            errors.append("%s: page fetched, 0 rows parsed" % (chart or "global"))
        for r in got:
            k = _dedupe_key(r)
            if k in seen:
                continue
            seen.add(k)
            rows.append(r)
        if len(rows) >= want:
            break
    if not rows:
        raise RuntimeError("tokchart: no song chart rows (%s)" % "; ".join(errors))
    return rows


_SOUND_LINK = re.compile(r'href="https://(?:www\.tiktok\.com/music/[^"]*?-|tokchart\.com/sounds/[^"]*_)(\d{8,})"')


def _parse_sound_chart(page, chart=None):
    """A tokchart SOUND chart (homepage or tiktok-trending-sounds[/country]) -> rows with the
    real TikTok sound id. The Song column (homepage only) names the catalogue song in a sound."""
    trs = re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S)
    if not trs:
        return []
    heads = [_html.unescape(re.sub(r"<[^>]+>", "", h)).strip().lower()
             for h in re.findall(r"<th[^>]*>(.*?)</th>", trs[0], re.S)]
    col = lambda name: next((i for i, h in enumerate(heads) if h == name), None)
    i_song, i_all = col("song"), (col("all videos") if col("all videos") is not None else col("videos"))
    rows = []
    for tr in trs[1:]:
        if any(mkr in tr for mkr in _PAYWALL_MARKERS):
            continue
        m = _SOUND_LINK.search(tr)
        if not m:
            continue
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
        if len(tds) < 2:
            continue
        snd = _cell_texts(tds[1])
        if not snd or "Ad" in snd[:2]:
            continue
        title = snd[0]
        by = re.sub(r"^by\s+", "", snd[1]) if len(snd) > 1 else ""
        song = _cell_texts(tds[i_song]) if (i_song is not None and i_song < len(tds)) else []
        uses = None
        if i_all is not None and i_all < len(tds) and "ui-blv" not in tds[i_all]:
            uses = _full_int(_cell_texts(tds[i_all]))
        rows.append({
            "title": title,
            "by": by,
            "song": song[0] if song else None,
            "song_by": song[1] if len(song) > 1 else None,
            "plays_or_uses": uses,
            "url": "https://www.tiktok.com/music/x-%s" % m.group(1),
            "art": "",
            "kind": _kind(title),
            "src": "tokchart",
            "chart": chart or "global",
        })
    return rows


def fetch_sounds(limit=40, region=None, get=None):
    """Trending TikTok SOUNDS with real sound ids (for daily/discover.py, which needs a sound
    page to find clips). The homepage chart, then the per-country sound charts."""
    get = get or _get
    charts = [_SONG_CHARTS.get((region or "").upper())] + ["united-states", "canada", "uk", "australia"]
    pages = [(TOKCHART_URL, None)] + [(TOKCHART_URL + "tiktok-trending-sounds/" + c, c)
                                      for i, c in enumerate(charts) if c and c not in charts[:i]]
    rows, seen, errors = [], set(), []
    for url, chart in pages:
        try:
            got = _parse_sound_chart(get(url, timeout=12), chart)
        except Exception as e:
            errors.append("%s: %s" % (chart or "home", e))
            continue
        for r in got:
            if r["url"] in seen:
                continue
            seen.add(r["url"])
            rows.append(r)
        if len(rows) >= limit:
            break
    if not rows:
        raise RuntimeError("tokchart: no sound chart rows (%s)" % "; ".join(errors))
    return rows[:limit]


# ------------------------------------------------------------- apple music --

def _fetch_apple(region="US"):
    """Track list of the actively-updated TikTok viral playlist (Topsify)."""
    sf = (region or "US").strip().lower()
    sf = {"uk": "gb"}.get(sf, sf)
    if not re.fullmatch(r"[a-z]{2}", sf):
        sf = "us"
    try:
        page = _get("https://music.apple.com/%s/playlist/tiktok/%s"
                    % (sf, APPLE_PLAYLIST_ID))
    except Exception:
        if sf == "us":
            raise
        sf = "us"  # storefront may not carry the playlist - retry on US
        page = _get("https://music.apple.com/us/playlist/tiktok/%s"
                    % APPLE_PLAYLIST_ID)
    m = re.search(r'<script type="application/json" id="serialized-server-data">'
                  r"(.*?)</script>", page, re.S)
    if not m:
        raise RuntimeError("apple: serialized-server-data blob not found")
    data = json.loads(m.group(1))

    tracks = []

    def walk(o):
        if isinstance(o, dict):
            if (o.get("artistName") and o.get("title")
                    and str(o.get("id", "")).startswith("track-lockup")):
                tracks.append(o)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(data)
    rows = []
    for t in tracks:
        title = t["title"]
        by = t["artistName"]
        art = ""
        try:
            art = (t["artwork"]["dictionary"]["url"]
                   .replace("{w}x{h}", "300x300").replace("{f}", "jpg"))
        except Exception:
            pass
        blob = json.dumps(t)
        um = re.search(r'https://music\.apple\.com/[^"]+\?i=\d+', blob)
        if not um:
            um = re.search(r'https://music\.apple\.com/[^"]+', blob)
        q = urllib.parse.quote_plus(("%s %s" % (title, by))[:80])
        rows.append({
            "title": title,
            "by": by,
            "plays_or_uses": None,
            "url": um.group(0) if um else "https://www.tiktok.com/search?q=" + q,
            "art": art,
            "kind": _kind(title),
            "src": "applemusic",
            "tiktok_search": "https://www.tiktok.com/search?q=" + q,
        })
    if not rows:
        raise RuntimeError("apple: playlist page parsed but zero tracks found")
    return rows


# ------------------------------------------------------------------- fetch --

def _dedupe_key(row):
    t = re.sub(r"[^a-z0-9]+", " ", row["title"].lower()).strip()
    a = re.sub(r"[^a-z0-9]+", " ", row["by"].lower()).split()
    return (t, a[0] if a else "")


def fetch(limit=20, region="US", get=None, apple=None):
    """Live TikTok trending songs. tokchart's TikTok song charts (the user's
    country, then the other English-language charts, then global) fill the
    list; the Apple Music TikTok playlist only tops it up when those charts
    fail or run short. Raises only if BOTH sources fail; otherwise returns
    whatever was truly fetched. Never fabricates."""
    rows, errors = [], []
    try:
        rows.extend(_fetch_tokchart(region, limit, get=get))
    except Exception as e:
        errors.append("tokchart: %s" % e)
    if len(rows) < limit:
        try:
            seen = {_dedupe_key(r) for r in rows}
            for r in (apple or _fetch_apple)(region):
                if _dedupe_key(r) in seen:
                    continue
                seen.add(_dedupe_key(r))
                rows.append(r)
                if len(rows) >= limit:
                    break
        except Exception as e:
            errors.append("apple: %s" % e)
    if not rows:
        raise RuntimeError("all trending sources failed: " + " | ".join(errors))
    rows = rows[:limit]
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows


# ---------- RESOLVE A TIKTOK SOUND TO THE SONG, OR DO NOT RANK IT ----------
# Konnor, 2026-09-23: "Trending rows show the song, not the raw TikTok sound name -
# 'Compa Coleto - Aria Vega - slowed', with real artwork. If a sound can't be resolved,
# don't rank it." tokchart hands back the TikTok SOUND label, which is whatever the
# uploader typed: "COMPA COLETO (uy_como)", "zxc8228", and "Puede Nang Mangarap" with
# "Apr 2015" in the artist slot. Printed as-is those read as noise, and a row with a
# generic note icon reads as a placeholder.
#
# So every row without artwork is looked up on the iTunes Search API (keyless) and kept
# ONLY when the catalogue agrees on BOTH the title and the artist. A title-only hit is
# not enough: "Nights" matches a hundred songs. A sound nobody can name is dropped rather
# than ranked, because ranking an unnamed sound is the same overclaim the result screen
# refuses to make. Rows that arrive with art (the Apple Music playlist) are already
# catalogue entries and pass straight through.
#
# Runs only when the server's 6h trending cache expires, never on a user's request path.

_RESOLVED = {}          # title|by -> resolved dict or None, survives across refreshes
_HANDLE_PAREN = re.compile(r"\s*\((?:[a-z0-9_.]+|@[^)]*)\)\s*$", re.I)   # "(uy_como)"
_NOT_ARTIST = re.compile(r"^(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{4}$|^\d", re.I)

def _norm(s):
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", (s or "").lower())
    s = re.sub(r"\b(feat|ft|featuring|with)\b.*", " ", s)
    return " ".join(re.findall(r"[a-z0-9\u00c0-\u024f]+", s))

def _agree(a, b):
    """True when two names are the same name: equal after normalising, or one fully
    contains the other with at least 4 characters of overlap."""
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= 4 and (" " + short + " ") in (" " + long_ + " ")

# Words that make a recording a different version. A song-chart row only takes an Apple track
# page that carries the same set: "DOD" by JT must not open "DOD (Sped Up)" (seen 2026-12-18).
_VERSION_WORDS = ("slowed", "sped", "speed", "reverb", "nightcore", "daycore", "remix", "live",
                  "acoustic", "instrumental", "karaoke", "cover", "mashup", "bass", "boosted",
                  "lofi", "chopped", "screwed", "extended", "acapella", "demo", "reprise",
                  "orchestral", "female", "male")


def _versions(s):
    s = (s or "").lower()
    return {w for w in _VERSION_WORDS if re.search(r"\b%s\b" % w, s)}


def _itunes_song(title, by, timeout=5, same_version=False):
    term = (title + " " + by).strip()
    url = ("https://itunes.apple.com/search?media=music&entity=song&limit=8&term="
           + urllib.parse.quote(term))
    raw = _get(url, timeout=timeout)
    data = json.loads(raw if isinstance(raw, str) else raw.decode("utf-8", "replace"))
    for r in data.get("results", []):
        if _agree(r.get("trackName"), title) and _agree(r.get("artistName"), by):
            if same_version and _versions(r.get("trackName")) != _versions(title):
                continue
            art = (r.get("artworkUrl100") or "").replace("100x100bb", "300x300bb")
            # the track page keeps ?i=<id> (the page's Apple preview player reads it), drops &uo=
            url = re.sub(r"[&?]uo=\d+", "", r.get("trackViewUrl") or "")
            return {"title": r.get("trackName"), "by": r.get("artistName"), "art": art,
                    "url": url if url.startswith("https://music.apple.com/") else ""}
    return None

def _display(name):
    """Presentation only. Strip a trailing uploader handle like "(uy_como)" and soften
    names shouted in all caps ("COMPA COLETO" -> "Compa Coleto"). Mixed-case names are
    left exactly as the catalogue has them: stylised lowercase ("bloodstream") and
    deliberate caps inside a name ("KAROL G") are the artist's choice, not noise."""
    n = _HANDLE_PAREN.sub("", name or "").strip()
    letters = [c for c in n if c.isalpha()]
    if len(letters) > 3 and all(c.isupper() for c in letters):
        n = " ".join(w if (len(w) <= 2 and w.isalpha()) else w.capitalize() for w in n.split())
    return n

def resolve_rows(rows, budget_s=12):
    """Replace raw TikTok sound labels with the catalogue song, attach real artwork,
    and drop anything that cannot be confirmed. Never invents a name or a cover."""
    import concurrent.futures as cf, time as _t
    todo = []
    for r in rows:
        if r.get("art") and not r.get("need_url"):
            continue
        # a song-chart title is a catalogue name: "(Female)" is the version, not a handle
        clean = ((r.get("title") or "").strip() if r.get("need_url")
                 else _HANDLE_PAREN.sub("", r.get("title") or "").strip())
        by = (r.get("by") or "").strip()
        r["_clean"] = clean
        if _NOT_ARTIST.search(by) and not r.get("need_url"):   # "Apr 2015" is a date, not an artist
            # (a song chart's artist is a catalogue name: "21 Savage" is an artist)
            r["_unresolvable"] = True
            continue
        key = clean.lower() + "|" + by.lower() + ("|v" if r.get("need_url") else "")
        if key in _RESOLVED:
            r["_hit"] = _RESOLVED[key]
        else:
            todo.append((r, key, clean, by, bool(r.get("need_url"))))
    # iTunes throttles bursts, so a small pool; explicit shutdown(wait=False) so a hung
    # lookup cannot hold the refresh past its budget (a with-block would re-block on it).
    ex = cf.ThreadPoolExecutor(max_workers=4)
    try:
        futs = {ex.submit(_itunes_song, c, b, 5, v): (r, k) for r, k, c, b, v in todo}
        deadline = _t.time() + budget_s
        for f in futs:
            r, k = futs[f]
            try:
                hit = f.result(timeout=max(0.1, deadline - _t.time()))
            except Exception:
                hit = False                  # timeout/error: unknown, not cached as a miss
            if hit is not False:
                _RESOLVED[k] = hit
            r["_hit"] = hit or None
    finally:
        ex.shutdown(wait=False)
    out = []
    for r in rows:
        need = r.pop("need_url", False)
        if need and r.get("art"):
            # A TikTok SONG chart row is already a named catalogue song with its cover: it is
            # kept either way. iTunes agreeing on title AND artist only swaps the TikTok search
            # link for the Apple Music track page (playable preview in Finds, like the Apple rows).
            hit = r.pop("_hit", None)
            r.pop("_clean", None)
            r.pop("_unresolvable", None)
            if hit and hit.get("url"):
                r["url"] = hit["url"]
            out.append(r)
            continue
        if r.get("art"):
            out.append(r)
            continue
        hit = r.pop("_hit", None)
        raw_title = r.get("title") or ""
        r.pop("_clean", None)
        if r.pop("_unresolvable", False) or not hit:
            if need:
                out.append(r)                 # a chart song keeps its place, with the branded tile
            continue                          # a raw sound nobody can name: do not rank it
        r["kind"] = r.get("kind") or _kind(raw_title)
        if need:                              # a chart song with no cover: keep its own name
            r["art"] = hit["art"]
        else:
            r["title"], r["by"], r["art"] = _display(hit["title"]), _display(hit["by"]), hit["art"]
        if hit.get("url") and (need or not r.get("url")):
            r["url"] = hit["url"]
        r["resolved_from"] = raw_title        # kept for debugging, never shown
        out.append(r)
    for i, r in enumerate(out, 1):
        r["rank"] = i
    return out


if __name__ == "__main__":
    lim = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    reg = sys.argv[2] if len(sys.argv) > 2 else "US"
    out = fetch(lim, reg)
    for r in out:
        n = r["plays_or_uses"]
        print("%2d. [%s] %s - %s%s%s" % (
            r["rank"], r["src"][:3], r["title"], r["by"],
            ("  (%s videos)" % format(n, ",")) if n else "",
            ("  [%s]" % r["kind"]) if r["kind"] else ""))
        print("      url: %s" % r["url"])
        if r["art"]:
            print("      art: %s" % r["art"][:100])
