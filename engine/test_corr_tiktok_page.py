"""TIKTOK AS THE ANSWER in the real page (tt-1229, 29 Dec 2026). crate.html in a headless browser on the promise-ledger mock
engine; the answers are the test box's own for reel reel01, whose sound exists only as @neverbadagain's TikTok.
No live server, no scan, no outside request (every one is answered here).
  T1  the card: the edit's own name, cover, speed and maker on top, its row says "neverbadagain on TikTok", four Open in
      tiles with TikTok first and marked, one version card
  T2  nothing on it tries to play the post: the cover's button and the row's triangle open TikTok, no player opens
  T3  Finds keeps the TikTok link, and its row says where it opens
  T4  Send to a friend carries the link and the cover; the app's banner names the edit and its maker
  T5  the last free scan's locked card names the song only: no link to the post anywhere, no TikTok tile
  T6  a reel that plays the post as posted reads "The exact version playing"
  T7  a cover TikTok no longer serves falls back to the usual sleeve
  T8  a SoundCloud answer still has its player, its tile and its row as before
  T9  (with T8) the wait card's last flip takes a TikTok answer's cover and says "on TikTok"
Usage: PW_BROWSER=chrome /usr/bin/python3 test_corr_tiktok_page.py [T1 T2 ...]
TT_SHOTS=<folder> writes the screenshots, TT_COVER=<jpg> is the cover they show (else a flat square)."""
import asyncio
import json
import os
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_promise_ledger as LG   # noqa: E402

TT = "https://www.tiktok.com/@neverbadagain/video/7708197403874118919"
COVER = "https://addify.app/ttcover/video-7708197403874118919.jpg"
SHOTS = os.environ.get("TT_SHOTS") or ""
ONLY = [a for a in sys.argv[1:] if a.startswith("T")]


def flat(w=300, h=400, rgb=b"\x4a\x46\x60"):
    """A plain PNG over 120 px wide (the page takes anything smaller for a host's grey stand-in)."""
    part = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + part(b"IDAT", zlib.compress((b"\0" + rgb * w) * h)) + part(b"IEND", b""))


PNG = flat()
RES = []


def check(cid, what, ok, ev=None):
    RES.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + cid + "  " + what + ("" if ok else "  :: " + json.dumps(ev, default=str, ensure_ascii=False)[:1200]), flush=True)


def row(title, by, src, url, core, fp, v, fig, **k):
    return dict({"title": title, "uploader": by, "source": src, "url": url, "score": 0.9, "core": core, "fp_raw": fp, "plays": 0,
                 "bass": 0.4, "vspeed": v, "slope": 0.1, "from_comment": None, "claim": None, "art": None, "fig": fig}, **k)


def answer(n, speed=1.193):
    """The engine's answer (test box, 29 Dec 2026), the rows cut to three."""
    ex = row("heart attack club", "neverbadagain", "tiktok", TT, 1.0, 0.8415, speed, 50, plays=222500, bass=7.0, slope=3.518,
             from_comment=True, art=COVER, cut_from=speed)
    d = {"result": "found", "platform": "tiktok", "url": LG.CLIP % n, "handle": "ledger.test", "credit": "Original audio - vandermediaa",
         "is_original": True, "desc": "", "clip_secs": 13.2, "win": [0.0, 12.0], "probes": 1, "secs": 39.5, "edits_pending": False,
         "base_song": "Heart Attack", "base_artist": "Demi Lovato", "speed": "sped up ~1.19x", "edit_label": "as posted",
         "edit_certain": False, "decisive": True, "fig_pitched": True, "gates_on_rows": True, "hunted": True,
         "speed_measured": speed, "speed_source": "crown_tempo", "crown_is_source": True, "crown_is_edit": True,
         "from_correction": True, "correction": {"url": TT, "title": "heart attack club", "ok": True},
         "closest": {"kind": "crown", "url": TT, "title": "heart attack club", "fig": 50, "why": "the crowned upload"},
         "version_card": {"step": 1, "kind": "version"}, "preview_url": LG.PREVIEW, "exact": ex,
         "links": [{"name": "Apple Music", "kind": "apple", "exact": True, "url": "https://music.apple.com/us/album/heart-attack/1?i=2"},
                   {"name": "SoundCloud", "kind": "soundcloud", "exact": False, "url": "https://soundcloud.com/search?q=Demi%20Lovato%20Heart%20Attack"},
                   {"name": "Spotify", "kind": "spotify", "exact": False, "url": "https://open.spotify.com/search/Demi%20Lovato%20Heart%20Attack"},
                   {"name": "YouTube", "kind": "youtube", "exact": False, "url": "https://www.youtube.com/results?search_query=Demi%20Lovato%20Heart%20Attack"}]}
    d["candidates"] = [dict(ex), row("P.S. I Love You sped up", "someone", "soundcloud", "https://soundcloud.com/x/ps-i-love-you", 0.256, 0.55, 1.0096, 0),
                       row("yad - english version", "other", "youtube", "https://www.youtube.com/watch?v=LedgerTest2", 0.62, 0.57, 1.0, 62)]
    return d


def as_posted(n):
    d = answer(n)
    for k in ("crown_is_source", "crown_is_edit", "speed_source"):
        d.pop(k)
    d.update(speed="as posted", speed_measured=1.0, fig_pitched=False)
    for r in (d["exact"], d["candidates"][0]):
        r.update(vspeed=1.0, bass=0.3, slope=0.1, fig=100)
        r.pop("cut_from")
    return d


LG.SCEN.update({61: {"final": answer(61), "hold": 300}, 62: {"final": as_posted(62), "hold": 300}, 63: {"final": LG.crowned(63), "hold": 300}})

NATIVE = r"""window.ADDIFY_NATIVE={platform:'ios',version:'1.1',share:true%s};
window.__posts=[]; window.webkit={messageHandlers:{addify:{postMessage:function(m){window.__posts.push(m);}}%s}};
try{localStorage.setItem('addify-pin-shown','1');localStorage.setItem('addify-free-checked','1');%s}catch(e){}"""
STORE = """,addifyStore:{postMessage:function(m){m=m||{};
  if(m.op==='products') return Promise.resolve([{id:'m',name:'Monthly',price:'$4.99',amount:4.99,period:'month'},{id:'y',name:'Yearly',price:'$24.99',amount:24.99,period:'year'}]);
  return Promise.resolve({pro:false,error:''});}}"""
DONE = ("()=>{var R=document.getElementById('result'); return !!R&&!!R.querySelector('.hero')&&!document.getElementById('livelist')"
        "&&!document.querySelector('#result .htrack .rl:not(.done)')&&document.getElementById('app').getAttribute('data-state')==='locked';}")
CARD = r"""()=>{var R=document.getElementById('result'), q=function(s){return R.querySelector(s);}, tx=function(e){return e?e.innerText.replace(/\s+/g,' ').trim():'';};
  var ap=q('.hero .artplay'), im=q('.hero img.art'), top=q('.list .trk.top'), tiles=[].slice.call(R.querySelectorAll('.openin .opl'));
  var plays=[].concat.apply([],[].map.call(R.querySelectorAll('[data-play],[data-url],[data-ipurl],iframe'),function(a){
    return ['data-play','data-url','data-ipurl','src'].map(function(k){return a.getAttribute(k)||'';});}));
  return {title:tx(q('.rtitle')), artist:tx(q('.rartist')), badge:tx(q('.hero .badge:not(.xchip)')), xchip:!!q('.xchip'), art:im?im.getAttribute('src'):'', sleeve:!!q('.hero .art.ph'),
    btn:ap?{tag:ap.tagName,href:ap.getAttribute('href'),label:ap.getAttribute('aria-label'),target:ap.getAttribute('target')}:null,
    heads:[].map.call(R.querySelectorAll('.sect'),tx).map(function(s){return s.toLowerCase();}), row:tx(top), rowHref:top?top.getAttribute('href'):'', src:top?tx(top.querySelector('.src')):'',
    rowArt:top&&top.querySelector('img')?top.querySelector('img').getAttribute('src'):'', plb:top&&top.nextElementSibling?top.nextElementSibling.className:'',
    tiles:tiles.map(function(a){return [tx(a),a.getAttribute('aria-label'),a.getAttribute('href'),!!a.querySelector('svg,img')];}), oneLine:tiles.every(function(a){return a.offsetTop===tiles[0].offsetTop;}),
    plays:plays.filter(Boolean), links:[].map.call(R.querySelectorAll('[href]'),function(a){return a.getAttribute('href');}),
    wide:document.documentElement.scrollWidth>innerWidth, player:!document.getElementById('player').hidden||!!(document.getElementById('ipl')&&!document.getElementById('ipl').hidden),
    locked:R.classList.contains('pwlock'), text:tx(R), posts:window.__posts, finds:JSON.parse(localStorage.getItem('crate-saved')||'[]')};}"""


async def main():
    from playwright.async_api import async_playwright
    mock = LG.Mock(open(os.path.join(HERE, "crate.html"), encoding="utf-8").read())
    origin = mock.start()
    cover = PNG
    if os.environ.get("TT_COVER"):
        with open(os.environ["TT_COVER"], "rb") as f:
            cover = f.read()
    async with async_playwright() as p:
        b = await (p.chromium.launch(channel="chrome", headless=True) if os.environ.get("PW_BROWSER") == "chrome" else p.webkit.launch(headless=True))

        async def open_(n, size=(390, 844), locked=False, no_cover=False):
            ctx = await b.new_context(viewport={"width": size[0], "height": size[1]}, device_scale_factor=2, has_touch=True, color_scheme="dark")
            await ctx.add_init_script(LG.INIT + NATIVE % ((",store:true", STORE, "localStorage.setItem('addify-scans-life','3');") if locked else ("", "", "")))
            ctx.opened, ctx.shared = [], []

            async def outside(route):
                u, r = route.request.url, route.request
                if u.startswith(origin + "/sharelink"):
                    ctx.shared.append(json.loads(r.post_data or "{}"))
                    return await route.fulfill(status=200, content_type="application/json", body='{"ok":true,"url":"https://addify.app/s/tttest1"}')
                if u.startswith(origin + "/onb/flags"):
                    return await route.fulfill(status=200, content_type="application/json", body=json.dumps({"tryit": True, "free_scans": 4}))
                if u.startswith(origin):
                    return await route.continue_()
                if u == COVER:
                    return await route.fulfill(status=404 if no_cover else 200, content_type="image/jpeg" if cover[:2] == b"\xff\xd8" else "image/png",
                                               headers={"Access-Control-Allow-Origin": "*"}, body=b"" if no_cover else cover)
                if u.startswith("https://w.soundcloud.com/player/api.js"):
                    return await route.fulfill(status=200, content_type="application/javascript", body=LG.SC_API)
                if r.resource_type in ("document", "sub_frame"):
                    try:
                        top = r.frame.parent_frame is None
                    except Exception:
                        top = True              # a page just opening has no frame yet
                    if top and r.is_navigation_request():
                        ctx.opened.append(u)
                    return await route.fulfill(status=200, content_type="text/html", body="<body>stub")
                return await route.fulfill(status=404, body="")
            await ctx.route("**/*", outside)
            pg = await ctx.new_page()
            pg.errs = []
            pg.on("pageerror", lambda e: pg.errs.append(str(e)[:200]))
            await pg.goto(origin + "/", wait_until="load")
            await pg.wait_for_timeout(1200)
            await pg.evaluate("()=>{var o=document.getElementById('onb'); if(o) o.hidden=true; var s=document.getElementById('splash'); if(s) s.hidden=true;}")
            await pg.evaluate("(u)=>{var e=document.getElementById('url'); e.value=u; e.dispatchEvent(new Event('input'));}", LG.CLIP % n)
            await pg.wait_for_timeout(120)
            await pg.evaluate("()=>document.getElementById('gobtn').click()")
            await pg.wait_for_function(DONE, timeout=40000)
            await pg.wait_for_timeout(1800)
            return ctx, pg

        async def shot(pg, name, full=True):
            if SHOTS:
                os.makedirs(SHOTS, exist_ok=True)
                await pg.evaluate("()=>{var t=document.getElementById('tip'); if(t) t.hidden=true;}")
                await pg.screenshot(path=os.path.join(SHOTS, name + ".png"))
                if full:
                    await pg.evaluate("()=>{var c=document.querySelector('#result .openin'); if(c) c.scrollIntoView({block:'start'});}")
                    await pg.wait_for_timeout(400)
                    await pg.screenshot(path=os.path.join(SHOTS, name + "-lower.png"))

        async def T1():
            for size in ((390, 844), (375, 667)):
                ctx, pg = await open_(61, size)
                c = await pg.evaluate(CARD)
                await shot(pg, "tiktok-answer-%dx%d" % size)
                check("T1-%d" % size[0], "the card names the edit, its maker and TikTok", c["title"] == "heart attack club" and c["artist"] == "Demi Lovato"
                      and c["badge"] == "Sped up ~1.19x · edit by @neverbadagain" and not c["xchip"] and c["art"] == COVER and c["rowArt"] == COVER
                      and "the recording this clip was cut from" in c["heads"] and "the closest version we found" not in c["heads"]
                      and c["src"] == "neverbadagain on TikTok" and c["rowHref"] == TT and "223K plays" in c["row"] and "clip 19% faster" in c["row"]
                      and [t[0] for t in c["tiles"]] == ["TikTok", "Apple Music", "SoundCloud", "Spotify"] and c["tiles"][0][1:] == ["Open in TikTok", TT, True]
                      and c["oneLine"] and not c["wide"] and not pg.errs, [c, pg.errs])
                await ctx.close()

        async def T2():
            ctx, pg = await open_(61)
            c = await pg.evaluate(CARD)
            got = []
            for sel in (".hero .artplay", ".list .trk.top .pl", ".openin .opl"):
                async with ctx.expect_page() as pop:
                    await pg.click("#result " + sel)
                await (await pop.value).close()
                got.append((ctx.opened[-1], (await pg.evaluate(CARD))["player"]))
            check("T2", "the play buttons are links to the post, no player opens", c["btn"] == {"tag": "A", "href": TT, "label": "Open in TikTok", "target": "_blank"}
                  and c["plb"] != "plb" and not [x for x in c["plays"] if "tiktok" in x] and got == [(TT, False)] * 3 and not pg.errs, [c["btn"], c["plb"], c["plays"], got, pg.errs])
            await ctx.close()

        async def T3():
            ctx, pg = await open_(61)
            f = (await pg.evaluate(CARD))["finds"]
            await pg.evaluate("()=>{goHome(); nav('library');}")
            await pg.wait_for_timeout(900)
            await shot(pg, "tiktok-finds", False)
            l = await pg.evaluate("()=>[].map.call(document.querySelectorAll('.fplay'),function(a){return [a.tagName,a.getAttribute('href'),a.getAttribute('aria-label'),a.getAttribute('data-play')];})")
            check("T3", "Finds keeps it", len(f) == 1 and (f[0]["title"], f[0]["by"], f[0]["url"], f[0]["speed"]) == ("heart attack club", "Demi Lovato", TT, "sped up ~1.19x")
                  and l == [["A", TT, "Open heart attack club on TikTok", None]] and not pg.errs, [f, l, pg.errs])
            await ctx.close()

        async def T4():
            ctx, pg = await open_(61)
            await pg.click("#sendbtn")
            await pg.wait_for_timeout(700)
            await pg.evaluate("()=>{RESULT_BANNER=true; postBridge(lastResult);}")
            posts = (await pg.evaluate(CARD))["posts"]
            r = [m for m in posts if m.get("type") == "result" and m.get("song")]
            check("T4", "share and banner", ctx.shared and {k: ctx.shared[0].get(k) for k in ("title", "link", "art", "kind")} == {"title": "heart attack club", "link": TT, "art": COVER, "kind": "source"}
                  and r and r[-1]["song"] == "heart attack club" and r[-1]["exact"] == {"url": TT, "uploader": "neverbadagain", "label": "Source recording"}
                  and any(m.get("type") == "share" and m.get("url") == "https://addify.app/s/tttest1" for m in posts) and not pg.errs, [ctx.shared, posts, pg.errs])
            await ctx.close()

        async def T5():
            ctx, pg = await open_(61, locked=True)
            c = await pg.evaluate(CARD)
            await shot(pg, "tiktok-locked", False)
            check("T5", "the locked card holds it back", c["locked"] and c["title"] == "Heart Attack" and not [u for u in c["links"] + c["plays"] if "neverbadagain" in u]
                  and "TikTok" not in [t[0] for t in c["tiles"]] and all("neverbadagain" not in json.dumps(x) for x in c["finds"]) and not pg.errs,
                  [c["locked"], c["title"], c["links"], c["tiles"], c["finds"], pg.errs])
            await ctx.close()

        async def T6():
            ctx, pg = await open_(62)
            c = await pg.evaluate(CARD)
            await shot(pg, "tiktok-as-posted")
            check("T6", "as posted: the exact version", c["title"] == "heart attack club" and c["xchip"] and c["heads"].count("the exact version playing") == 1
                  and c["btn"]["href"] == TT and c["src"] == "neverbadagain on TikTok" and c["tiles"][0][0] == "TikTok" and not pg.errs, [c, pg.errs])
            await ctx.close()

        async def T7():
            ctx, pg = await open_(61, no_cover=True)
            c = await pg.evaluate(CARD)
            await shot(pg, "tiktok-no-cover", False)
            check("T7", "no cover: the usual sleeve", c["sleeve"] and c["title"] == "heart attack club" and c["btn"]["href"] == TT and not pg.errs, [c, pg.errs])
            await ctx.close()

        async def T8():
            ctx, pg = await open_(63)
            c = await pg.evaluate(CARD)
            check("T8", "a SoundCloud answer is as it was", c["btn"]["tag"] == "SPAN" and LG.SC_CROWN in c["plays"] and c["plb"] == "plb" and c["src"] == "SoundCloud"
                  and "TikTok" not in [t[0] for t in c["tiles"]] and len(c["tiles"]) == 4 and not pg.errs, [c, pg.errs])
            w = await pg.evaluate("(c)=>[waitArt(c), waitArt('https://x.io/a.jpg'), waitOnTxt('tiktok'), waitOnTxt('')]", COVER)
            check("T9", "the wait card's last flip takes the answer's cover", w == [COVER, "", "TikTok", ""], w)
            await ctx.close()

        for name, fn in (("T1", T1), ("T2", T2), ("T3", T3), ("T4", T4), ("T5", T5), ("T6", T6), ("T7", T7), ("T8", T8)):
            if ONLY and name not in ONLY:
                continue
            try:
                await fn()
            except Exception as e:
                check(name, "ran to the end", False, repr(e)[:500])
        print("%d checks, %d fail" % (len(RES), RES.count(False)), flush=True)
        try:                                    # a browser that won't close never holds the run
            await asyncio.wait_for(b.close(), 10)
        except Exception:
            os._exit(1 if RES.count(False) else 0)


if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(1 if RES.count(False) else 0)
