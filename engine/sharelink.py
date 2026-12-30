"""SEND TO A FRIEND (Konnor, 15 Dec 2026): a short addify.app/s/<id> link for one find.

The result screen's "Send to a friend" button sends this link and nothing else. The friend
opens a page with the song, the version tag, a play button that loads the official
SoundCloud / YouTube / Spotify / Apple Music / Deezer player (never our own copy of the
audio), and "Get Addify". The link carries an iMessage / X preview card (og tags).

Stored fields are the song card only: title, artist line, version tag, cover URL and the
song's own link. No user id, no IP, no clip link. Store: one sqlite file next to the
corrections file (the engine's data folder on the server, the engine folder on a Mac).

Abuse guards: the song link must be on a music service we name below, every string is
capped and escaped, the tag is one of four fixed phrases, and the page never redirects.
"""
import hashlib, html, json, os, re, secrets, sqlite3, threading, time
from urllib.parse import urlparse, parse_qs, quote

_HERE = os.path.dirname(os.path.abspath(__file__))
_DIR = os.path.dirname(os.environ.get("ADDIFY_CORRECTIONS") or "") or \
    os.environ.get("CRATE_DATA_DIR") or _HERE
PATH = os.environ.get("ADDIFY_SHARES") or os.path.join(_DIR, "shares.sqlite")
BASE = (os.environ.get("ADDIFY_PUBLIC_URL") or "https://addify.app").rstrip("/")

TAGS = {"exact": "Exact edit from the reel",
        "closest": "Closest version to the reel",
        "source": "The song from the reel",
        "song": "The song from the reel"}

# the song link may only point at a music service (never a redirect off our domain)
LINK_HOSTS = ("soundcloud.com", "youtube.com", "youtu.be", "open.spotify.com",
              "music.apple.com", "deezer.com", "deezer.page.link", "audiomack.com",
              "tidal.com")
# tt-1229: and at a TikTok video or sound, when that post is the upload the card crowned. Never a profile or a short link
_TT_LINK = re.compile(r"^https://www\.tiktok\.com/(?:@[\w.\-]{0,64}/video/|music/[\w.\-]*-)\d{15,25}$", re.A)
_ID = re.compile(r"^[A-Za-z0-9]{6,12}$")
_ALPHA = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
_LOCK = threading.Lock()
_DB = None


def _db():
    global _DB
    if _DB is None:
        os.makedirs(os.path.dirname(PATH) or ".", exist_ok=True)
        c = sqlite3.connect(PATH, check_same_thread=False, timeout=5)
        c.execute("CREATE TABLE IF NOT EXISTS shares (id TEXT PRIMARY KEY, h TEXT UNIQUE, "
                  "title TEXT, by TEXT, kind TEXT, art TEXT, link TEXT, ts INTEGER, "
                  "views INTEGER DEFAULT 0)")
        c.commit()
        _DB = c
    return _DB


def _clean(s, cap):
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", str(s or "")).strip()
    s = re.sub(r"\s+", " ", s)
    return s[:cap].strip()


def _host_ok(u, hosts):
    try:
        p = urlparse(u)
    except Exception:
        return False
    if p.scheme != "https" or not p.netloc:
        return False
    h = p.hostname or ""
    return any(h == x or h.endswith("." + x) for x in hosts)


def clean_link(u):
    u = _clean(u, 600)
    return u if u and (_host_ok(u, LINK_HOSTS) or _TT_LINK.match(u)) else ""


def clean_art(u):
    u = _clean(u, 600)
    try:
        p = urlparse(u)
    except Exception:
        return ""
    return u if p.scheme == "https" and p.netloc and '"' not in u and "<" not in u else ""


def create(body):
    """body: {title, by, kind, art, link}. Returns {"ok": True, "id", "url"} or an error."""
    if not isinstance(body, dict):
        return {"ok": False, "error": "bad body"}
    title = _clean(body.get("title"), 140)
    by = _clean(body.get("by"), 140)
    kind = body.get("kind") if body.get("kind") in TAGS else "song"
    art = clean_art(body.get("art"))
    link = clean_link(body.get("link"))
    if not title:
        return {"ok": False, "error": "no song"}
    h = hashlib.sha1(json.dumps([title, by, kind, art, link]).encode()).hexdigest()
    with _LOCK:
        db = _db()
        row = db.execute("SELECT id FROM shares WHERE h=?", (h,)).fetchone()
        if row:
            sid = row[0]
        else:
            for _ in range(8):
                sid = "".join(secrets.choice(_ALPHA) for _ in range(7))
                try:
                    db.execute("INSERT INTO shares (id,h,title,by,kind,art,link,ts) "
                               "VALUES (?,?,?,?,?,?,?,?)",
                               (sid, h, title, by, kind, art, link, int(time.time())))
                    db.commit()
                    break
                except sqlite3.IntegrityError:
                    continue
            else:
                return {"ok": False, "error": "try again"}
    return {"ok": True, "id": sid, "url": BASE + "/s/" + sid}


def get(sid, count=True):
    if not sid or not _ID.match(sid):
        return None
    with _LOCK:
        db = _db()
        row = db.execute("SELECT id,title,by,kind,art,link FROM shares WHERE id=?",
                         (sid,)).fetchone()
        if row and count:
            db.execute("UPDATE shares SET views=views+1 WHERE id=?", (sid,))
            db.commit()
    if not row:
        return None
    return dict(zip(("id", "title", "by", "kind", "art", "link"), row))


def service(link):
    h = (urlparse(link).hostname or "") if link else ""
    for key, name in (("soundcloud.com", "SoundCloud"), ("youtube.com", "YouTube"),
                      ("youtu.be", "YouTube"), ("spotify.com", "Spotify"),
                      ("apple.com", "Apple Music"), ("deezer", "Deezer"),
                      ("audiomack.com", "Audiomack"), ("tidal.com", "TIDAL"),
                      ("tiktok.com", "TikTok")):
        if key in h:
            return name
    return ""


def embed(link):
    """(iframe src, height) for the service's own player, or ("", 0) when it has none."""
    if not link:
        return "", 0
    p = urlparse(link)
    h = p.hostname or ""
    if h.endswith("soundcloud.com") and not h.startswith("on."):
        return ("https://w.soundcloud.com/player/?url=" + quote(link, safe="") +
                "&color=%237466f0&auto_play=true&visual=false&hide_related=true"
                "&show_comments=false&show_reposts=false&show_teaser=false", 120)
    yt = ""
    if h == "youtu.be":
        yt = p.path.strip("/").split("/")[0]
    elif h.endswith("youtube.com"):
        if p.path == "/watch":
            yt = (parse_qs(p.query).get("v") or [""])[0]
        elif p.path.startswith(("/shorts/", "/embed/", "/live/")):
            yt = p.path.split("/")[2] if len(p.path.split("/")) > 2 else ""
    if yt and re.match(r"^[A-Za-z0-9_-]{6,20}$", yt):
        return ("https://www.youtube-nocookie.com/embed/" + yt + "?autoplay=1&playsinline=1", -1)
    m = re.match(r"^/(?:intl-[a-z-]+/)?(track|album|playlist)/([A-Za-z0-9]{10,40})", p.path)
    if h == "open.spotify.com" and m:
        return ("https://open.spotify.com/embed/%s/%s?theme=0" % (m.group(1), m.group(2)), 152)
    if h == "music.apple.com" and re.match(r"^/[a-z]{2}/(album|song)/", p.path):
        return ("https://embed.music.apple.com" + p.path + ("?" + p.query if p.query else ""), 175)
    m = re.match(r"^/(?:[a-z]{2}/)?track/(\d{3,15})", p.path)
    if h.endswith("deezer.com") and m:
        return ("https://widget.deezer.com/widget/dark/track/" + m.group(1), 150)
    return "", 0


def _bars(sid, n=34):
    """Decorative bar heights, fixed per link so the page does not reshuffle on reload."""
    d = hashlib.sha1(sid.encode()).digest() * 2
    out = []
    for i in range(n):
        v = d[i] / 255.0
        env = 0.55 + 0.45 * abs(((i * 7) % 11) - 5) / 5.0
        out.append(int(22 + 78 * v * env))
    return out


def _free_scans():
    """FREE SCANS 1219: the friend's page offers the same number of free scans the app gives (onbflags, CRATE_FREE_SCANS).
    TRIAL FIRST 1229: while new people start with the trial, it offers none."""
    try:
        import onbflags
        return " &middot; %d free scans" % onbflags.free_scans() if onbflags.free_promise() else ""
    except Exception:
        return " &middot; 3 free scans"


def page(s):
    e = lambda x: html.escape(x or "", quote=True)
    title, by, link, art = s["title"], s["by"], s["link"], s["art"]
    tag = TAGS.get(s["kind"], TAGS["song"])
    name = title + (" \u00b7 " + by if by else "")   # no dash as punctuation (Roham's rule)
    src, hgt = embed(link)
    svc = service(link)
    og_img = art or BASE + "/og.png?v=3"
    bars = "".join('<i style="height:%d%%"></i>' % b for b in _bars(s["id"]))
    cover = ('<img class="art" src="%s" alt="" width="240" height="240" '
             'onerror="this.replaceWith(document.getElementById(\'ph\').content.cloneNode(true))">'
             % e(art)) if art else '<div class="art ph"></div>'
    if src:
        play = ('<div class="player" id="pl"><button class="pbtn" id="pb" type="button" '
                'aria-label="Play %s"><svg viewBox="0 0 24 24"><path d="M8 5.5v13l11-6.5z"/></svg>'
                '</button><div class="wave" aria-hidden="true">%s</div></div>'
                '<div class="embed" id="em" hidden data-src="%s" data-h="%d"></div>'
                % (e(name), bars, e(src), hgt))
    elif link:
        play = ('<a class="player" href="%s" rel="noopener"><span class="pbtn">'
                '<svg viewBox="0 0 24 24"><path d="M8 5.5v13l11-6.5z"/></svg></span>'
                '<span class="wave" aria-hidden="true">%s</span></a>' % (e(link), bars))
    else:
        play = ""
    open_in = ('<a class="openin" href="%s" rel="noopener">Open on %s</a>' % (e(link), e(svc))
               if link and svc else "")
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>%(name)s \u00b7 found with Addify</title>
<meta name="description" content="%(tag)s, found with Addify.">
<meta property="og:type" content="music.song">
<meta property="og:site_name" content="Addify">
<meta property="og:url" content="%(url)s">
<meta property="og:title" content="%(name)s">
<meta property="og:description" content="Found with Addify. %(tag)s.">
<meta property="og:image" content="%(img)s">
<meta name="twitter:card" content="%(card)s">
<meta name="twitter:title" content="%(name)s">
<meta name="twitter:description" content="Found with Addify. %(tag)s.">
<meta name="twitter:image" content="%(img)s">
<meta name="apple-itunes-app" content="app-id=6815190677">
<meta name="robots" content="noindex">
<meta name="theme-color" content="#110F18">
<link rel="apple-touch-icon" href="/og-icon.png">
<link rel="icon" href="/og-icon.png">
<style>
:root{--bg:#110F18;--card:#1B1726;--card2:#221D31;--line:rgba(255,255,255,.08);--ink:#F4F2FA;--sub:#A7A1BE;
--mute:#6F6A86;--pur:#5A2DF0;--pur2:#9A78FF;--pur3:#C7B5FF;--mint:#5DCAA5;--ease:cubic-bezier(.2,.7,.2,1)}
*{box-sizing:border-box}
[hidden]{display:none!important}
html{-webkit-text-size-adjust:100%%}
body{margin:0;min-height:100vh;min-height:100dvh;background:var(--bg);color:var(--ink);
font:16px/1.5 -apple-system,BlinkMacSystemFont,"SF Pro Text",system-ui,sans-serif;-webkit-font-smoothing:antialiased;
display:flex;justify-content:center}
.glow{position:fixed;inset:-20%% -20%% auto;height:70vh;background:radial-gradient(closest-side,rgba(90,45,240,.32),transparent 70%%);
pointer-events:none;z-index:0}
main{position:relative;z-index:1;width:100%%;max-width:440px;padding:max(28px,env(safe-area-inset-top)) 22px
max(26px,env(safe-area-inset-bottom));display:flex;flex-direction:column;align-items:center;min-height:100vh;min-height:100dvh}
.who{display:inline-flex;align-items:center;gap:9px;padding:7px 15px 7px 8px;border-radius:999px;background:rgba(255,255,255,.05);
border:1px solid var(--line);font-size:14px;font-weight:600;color:var(--ink)}
.who img{width:22px;height:22px;border-radius:7px}
.art{display:block;width:240px;height:240px;border-radius:26px;object-fit:cover;margin:30px 0 0;
box-shadow:0 30px 70px -20px rgba(90,45,240,.55),0 0 0 1px rgba(255,255,255,.06)}
.ph{background:linear-gradient(140deg,#C76BF2,#5A2DF0 55%%,#2E12C4)}
h1{margin:26px 0 0;font:700 30px/1.15 -apple-system,BlinkMacSystemFont,"SF Pro Display",system-ui,sans-serif;
letter-spacing:-.02em;text-align:center;text-wrap:balance;overflow-wrap:anywhere}
.by{margin:6px 0 0;color:var(--sub);font-size:17px;text-align:center;overflow-wrap:anywhere}
.tag{margin:14px 0 0;padding:5px 12px;border-radius:9px;background:rgba(90,45,240,.16);border:1px solid rgba(154,120,255,.25);
color:var(--pur3);font-size:13px;font-weight:650}
.player{margin:26px 0 0;width:100%%;display:flex;align-items:center;gap:14px;padding:12px 16px 12px 12px;border-radius:20px;
background:var(--card);border:1px solid var(--line);text-decoration:none;color:inherit}
.pbtn{flex:none;width:50px;height:50px;border-radius:50%%;border:0;background:var(--pur);display:grid;place-items:center;cursor:pointer;
box-shadow:0 8px 22px -6px rgba(90,45,240,.8);transition:transform .2s var(--ease)}
.pbtn:active{transform:scale(.94)}
.pbtn svg{width:22px;height:22px;fill:#fff;margin-left:3px}
.wave{flex:1;height:40px;display:flex;align-items:center;gap:3px;min-width:0}
.wave i{flex:1;max-width:5px;border-radius:3px;background:linear-gradient(var(--pur3),var(--pur))}
.embed{margin:26px 0 0;width:100%%;border-radius:16px;overflow:hidden;background:var(--card)}
.embed iframe{display:block;width:100%%;border:0}
.embed.yt{aspect-ratio:16/9}.embed.yt iframe{height:100%%}
.openin{margin:12px 0 0;color:var(--sub);font-size:14px;text-decoration:none}
.openin:active{color:var(--ink)}
.cta{margin-top:auto;padding-top:44px;width:100%%;text-align:center}
.cta p{margin:0 0 14px;font-size:16px;font-weight:600}
.get{display:flex;align-items:center;justify-content:center;gap:8px;height:58px;border-radius:18px;
background:linear-gradient(180deg,#6A3DFF,var(--pur));color:#fff;font-weight:700;font-size:17px;text-decoration:none;
box-shadow:0 14px 34px -10px rgba(90,45,240,.75);transition:transform .2s var(--ease)}
.get:active{transform:scale(.98)}
.small{margin:11px 0 0;color:var(--mute);font-size:13px}
a:focus-visible,button:focus-visible{outline:2px solid var(--pur2);outline-offset:3px}
@media (prefers-reduced-motion:reduce){.pbtn,.get{transition:none}}
</style>
</head>
<body>
<div class="glow"></div>
<main>
<div class="who"><img src="/og-icon.png" alt="">Your friend found this with Addify</div>
%(cover)s
<template id="ph"><div class="art ph"></div></template>
<h1>%(title)s</h1>
%(byline)s
<div class="tag">%(tag)s</div>
%(play)s
%(openin)s
<div class="cta">
<p>Hear a song in a reel and want the exact edit?</p>
<a class="get" href="/get?src=share">Get Addify%(free)s</a>
<div class="small">Free on the App Store</div>
</div>
</main>
<script>
(function(){
  var pb=document.getElementById('pb'), em=document.getElementById('em'), pl=document.getElementById('pl');
  if(!pb||!em) return;
  pb.onclick=function(){
    var src=em.getAttribute('data-src'), h=+em.getAttribute('data-h');
    var f=document.createElement('iframe');
    f.src=src; f.allow='autoplay; encrypted-media; picture-in-picture'; f.title='Player';
    if(h>0) f.style.height=h+'px'; else em.className='embed yt';
    f.setAttribute('allowfullscreen','');
    em.appendChild(f); em.hidden=false; pl.hidden=true;
  };
})();
</script>
</body>
</html>""" % {
        "name": e(name), "tag": e(tag), "url": e(BASE + "/s/" + s["id"]), "img": e(og_img),
        "card": "summary" if art else "summary_large_image", "cover": cover,
        "title": e(title), "byline": ('<p class="by">%s</p>' % e(by)) if by else "",
        "play": play, "openin": open_in, "free": _free_scans()}
