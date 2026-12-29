"""Onboarding v6 walk: the new flow /onb/flags turns on (CRATE_ONB_TRYIT, live for everyone since 16 Dec), against a page
file served by the promise-ledger mock engine. No live server, nothing leaves the machine.

The flow as it ships (ONBFIX 1216): slide 1 "Find the exact edit in any reel"; slide 2 "Share a reel to Addify" with
Instagram/TikTok tabs and Konnor's Every time + First time only rows (his PDF, 15 Dec); slide 3 "Let's try it on a reel"
(opens Instagram or TikTok, no canned replay since 46eb560). "Start scanning" and "Not now" land on Home. The share-sheet
pin card comes once, after the first real scan, with slide 2's own First time only rows. One card size through the iOS
first run. Replay onboarding (You tab) only on an owner-code phone; an owner code from the Home box or the Search tab
turns owner mode on and replays onboarding.

Each check id names the thing it guards: O* the walk, T* Try it, R* the owner replay, A* Android, NF the phone with no
flag (v5), and the audit ids of 16 Dec (F1 F3 F4 F5 F6 F8 F9 L1 L2 L3 L5 L7 V2 W1 W2 W11) for the defects fixed then.

Usage: /usr/bin/python3 test_onboarding_v6.py [crate.html]
       PW_BROWSER=chrome runs it in the installed Google Chrome (no Playwright WebKit on this Mac); default WebKit."""
import asyncio, json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_promise_ledger as LG
HTML = open(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "crate.html"), encoding="utf-8").read()
OUT = os.environ.get("ONB_SHOTS", "/tmp/onb6-shots"); os.makedirs(OUT, exist_ok=True)
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Addify-iOS/1.1"
INIT0 = r"""window.ADDIFY_NATIVE={platform:'%s',version:'1.1',share:true};
window.__opened=[]; window.webkit={messageHandlers:{addify:{postMessage:function(m){window.__opened.push(JSON.stringify(m).slice(0,200));}}}};
var _wo=window.open; window.open=function(u){window.__opened.push('window.open '+u); return null;};"""
# a phone's safe area (desktop browsers have none): the page reads it through --ob-st / --ob-sb on #onb
INSET = r"""document.addEventListener('DOMContentLoaded',function(){var s=document.createElement('style');
s.textContent='#onb{--ob-st:%dpx;--ob-sb:%dpx}'; document.head.appendChild(s);});"""
ONB = """()=>{var o=document.getElementById('onb'), b=document.getElementById('onbbody'), c=document.querySelector('#onb .onbcard');
 var vis=function(e){var r=e.getBoundingClientRect(); return r.width>0&&r.height>0&&!e.closest('[hidden]');};
 var cr=c?c.getBoundingClientRect():{top:0,bottom:0,height:0}, dr=document.getElementById('onbdots').getBoundingClientRect();
 return {open:!!o&&!o.hidden, dots:[].map.call(document.querySelectorAll('#onbdots i'),function(i){return i.className==='on'?'*':'o';}).join(''),
  h:((b&&b.querySelector('.obh')||{}).innerText||'').replace(/\\s+/g,' ').trim(),
  btns:b?[].filter.call(b.querySelectorAll('button'),vis).map(function(x){return x.textContent.trim();}):[],
  rows:b?[].map.call(b.querySelectorAll('.obstep .sx'),function(x){return x.textContent;}):[],
  hl:b?b.querySelectorAll('.obstep.hl').length:0, tab:(b&&b.querySelector('[role=tab][aria-selected=true]')||{}).textContent||'',
  card:{t:cr.top,b:cr.bottom,h:cr.height}, dotsY:dr.top, scroll:b?[b.scrollHeight,b.clientHeight]:[0,0],
  onboarded:localStorage.getItem('addify-onboarded'), at:localStorage.getItem('addify-onb-at'), pin:localStorage.getItem('addify-pin-shown'),
  own:localStorage.getItem('addify-own'), mode:typeof onbMode!=='undefined'?onbMode:'',
  state:(document.getElementById('app')||{}).getAttribute&&document.getElementById('app').getAttribute('data-state'),
  homeVis:(function(){var h=document.getElementById('s-home'); return !!h&&getComputedStyle(h).display!=='none'&&h.getBoundingClientRect().height>0;})(),
  url:(function(){var u=document.getElementById('url'); return !!u&&vis(u);})(), urlPh:(document.getElementById('url')||{}).placeholder||'',
  paste:(function(){var p=document.getElementById('pastebtn'); return !!p&&vis(p);})(),
  opened:window.__opened.slice()}}"""
KONNOR = {   # SHARE STEPS 1215, Konnor's PDF, word for word (textContent, so no bold)
    "ig_every": ["Tap Share on the reel", "Tap Share to…", "Tap Addify"],
    "ig_first": ["Tap Share on the reel", "Tap Share to…", "Swipe over to More", "Tap Edit, then + next to Addify", "Tap the checkmark"],
    "tt_every": ["Tap Share on the reel", "Swipe the middle row, tap More", "Tap Addify"],
    "tt_first": ["Tap Share on the reel", "Swipe the middle row, tap More", "Swipe over to More again", "Tap Edit, then + next to Addify", "Tap the checkmark"]}
OWNER_JSON = '{"ok": false, "owner": true, "error": "Owner mode is on for this phone. Your check marks now save answers for good."}'
res = []
def check(cid, what, ok, ev): res.append((cid, what, bool(ok), ev)); print(("PASS " if ok else "FAIL ") + cid + "  " + what + ("" if ok else "  " + json.dumps(ev, default=str)[:500]))
def evs(ctx, since=0): return [u.split("e=")[1].split("&")[0] for u in ctx.reqs[since:] if "/ev?" in u]
async def main():
    from playwright.async_api import async_playwright
    mock = LG.Mock(HTML); origin = mock.start()
    async with async_playwright() as p:
        eng = os.environ.get("PW_BROWSER", "webkit")
        if eng == "chrome": b = await p.chromium.launch(channel="chrome", headless=True)
        elif eng == "chromium": b = await p.chromium.launch(headless=True)
        else: b = await p.webkit.launch(headless=True)
        async def fresh(w=390, h=844, pre=None, path="/", plat="ios", scheme="dark", owner=True, flags_ms=0, flags_fail=False, inset=(47, 34), wait=1800):
            ctx = await b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, has_touch=True, color_scheme=scheme, user_agent=UA)
            await ctx.add_init_script(INIT0 % plat + (INSET % inset if inset else "") + (pre or ""))
            ctx.reqs = []; ctx.on("request", lambda r: ctx.reqs.append(r.url))
            async def outside(route):
                if route.request.url.startswith(origin): return await route.continue_()
                return await route.fulfill(status=404, body="")
            await ctx.route("**/*", outside)
            async def flags(route):
                if flags_fail: return await route.abort()
                if flags_ms: await asyncio.sleep(flags_ms / 1000.0)
                if owner: return await route.fulfill(status=200, content_type="application/json", body='{"tryit":true}')
                return await route.fulfill(status=404, body="")
            await ctx.route("**/onb/flags*", flags)
            pg = await ctx.new_page(); errs = []; pg.on("pageerror", lambda e: errs.append(str(e)[:200])); pg.errs = errs
            sep = "&" if "?" in path else "?"
            await pg.goto(origin + path + sep + "engine=" + origin, wait_until="load")
            if wait: await pg.wait_for_timeout(wait)
            return ctx, pg
        async def st(pg): return await pg.evaluate(ONB)
        async def owner_search(route): await route.fulfill(status=200, content_type="application/json", body=OWNER_JSON)
        async def section(name, fn):   # a section that throws is one FAIL, and the next section still runs
            try: await fn()
            except Exception as e: check("X-" + name, "section ran to the end", False, str(e)[:300])

        # ---- 1. fresh install, iOS, the new flow
        async def _s1():
            ctx, pg = await fresh()
            s1 = await st(pg); await pg.screenshot(path=OUT + "/1-slide1.png")
            check("O1", "Fresh install (iOS) opens slide 1: 3 dots, 'Find the exact edit in any reel', Get started + Skip",
                  s1["open"] and s1["dots"] == "*oo" and s1["h"] == "Find the exact edit in any reel" and s1["btns"] == ["Get started", "Skip"], s1)
            await pg.click("#ob-next"); await pg.wait_for_timeout(700)
            s2 = await st(pg); await pg.screenshot(path=OUT + "/2-slide2-ig.png")
            check("O2", "Slide 2: 'Share a reel to Addify', tabs, Konnor's Instagram rows (Every time + First time only), row 1 lit, Try it on a reel + Start scanning",
                  s2["open"] and s2["h"] == "Share a reel to Addify" and s2["dots"] == "o*o" and s2["hl"] == 1 and
                  s2["rows"] == KONNOR["ig_every"] + KONNOR["ig_first"] and s2["btns"] == ["Instagram", "TikTok", "Try it on a reel", "Start scanning"], s2)
            await pg.click("#ob-tab-tt"); await pg.wait_for_timeout(400); await pg.screenshot(path=OUT + "/2b-slide2-tt.png")
            s2t = await st(pg)
            check("O2b", "TikTok tab: Konnor's TikTok rows, same card size", s2t["rows"] == KONNOR["tt_every"] + KONNOR["tt_first"] and s2t["card"] == s2["card"], s2t)
            await pg.click("#ob-tab-ig"); await pg.wait_for_timeout(300)
            await pg.click("#ob-try"); await pg.wait_for_timeout(800)
            s3 = await st(pg); await pg.screenshot(path=OUT + "/3-tryit.png")
            check("T1", "Try it card: 'Let's try it on a reel', Instagram + TikTok + Not now", s3["open"] and s3["h"] == "Let's try it on a reel" and s3["btns"] == ["Instagram", "TikTok", "Not now"], s3)
            # FIT 1217 (Roham picked it, 17 Dec, overriding the one-card-size rule): slides 1 and 3 hug their
            # content; slide 2 keeps the tall size. Same width throughout, and 1 and 3 never taller than 2.
            check("L1", "First run: slides 1 and 3 fit their content (never taller than slide 2), slide 2 keeps the tall size",
                  s1["card"]["h"] <= s2["card"]["h"] and s3["card"]["h"] <= s2["card"]["h"] and s1["card"]["t"] >= s2["card"]["t"],
                  [s1["card"], s2["card"], s3["card"]])
            check("L1b", "Try it lights dot 3 (it kept dot 2 lit)", s3["dots"] == "oo*", s3["dots"])
            tops = []
            for _ in range(6):
                tops.append(await pg.evaluate("()=>[].map.call(document.querySelectorAll('.trysb .tcap'),function(e){return Math.round(e.getBoundingClientRect().top*10)/10;})"))
                await pg.wait_for_timeout(600)
            check("L3", "Try it strip: the three captions stay on one line through the animation", all(len(t) == 3 and max(t) - min(t) <= 0.5 for t in tops), tops)
            n0 = len(ctx.reqs)
            await pg.click("#ob-notnow"); await pg.wait_for_timeout(900)
            s = await st(pg); await pg.screenshot(path=OUT + "/4-home-after-notnow.png")
            check("T4", "'Not now' on Try it lands on Home, marked done, no pin card", (not s["open"]) and s["onboarded"] == "1" and s["homeVis"] and s["pin"] is None, s)
            check("T4b", "/ev counts onb_try_skip", "onb_try_skip" in evs(ctx, n0), evs(ctx, n0))
            check("O4", "Home shows the paste-a-link box and its Paste button", s["url"] and s["paste"] and "Paste a TikTok or Insta" in s["urlPh"], s)
            check("O5", "Nothing opened TikTok, Instagram or any outside link", not any(("tiktok" in x or "instagram" in x or "window.open" in x) for x in s["opened"]), s["opened"])
            await pg.reload(wait_until="load"); await pg.wait_for_timeout(1500)
            s = await st(pg)
            check("O6", "Onboarding never reopens after it is done", not s["open"], s)
            await pg.click("#tb-prof"); await pg.wait_for_timeout(700)
            rb = await pg.evaluate("()=>!!document.getElementById('pfonbre')")
            check("R0", "Not an owner (new flow on for everyone): no Replay onboarding row on the You tab", not rb, rb)
            await pg.click("#pfhowto"); await pg.wait_for_timeout(700)
            s = await st(pg); await pg.screenshot(path=OUT + "/5-replay-howto.png")
            check("O7", "You > How to add Addify replays slide 2 with 'Got it', no Skip", s["open"] and s["h"] == "Share a reel to Addify" and s["btns"][-1:] == ["Got it"] and "Skip" not in s["btns"], s)
            check("F9", "The one-screen replay has no progress dots", s["dots"] == "", s["dots"])
            await pg.click("#ob-go"); await pg.wait_for_timeout(700)
            s = await st(pg)
            check("O8", "In the replay, 'Got it' just closes it", not s["open"], s)
            check("E1", "No page errors in the fresh-install walk", not pg.errs, pg.errs)
            await ctx.close()

        await section("s1", _s1)
        # ---- 2. Start scanning closes on Home (F1); the pin card comes once, after the first real scan
        async def _s2():
            ctx, pg = await fresh()
            await pg.click("#ob-next"); await pg.wait_for_timeout(700)
            n0 = len(ctx.reqs)
            await pg.click("#ob-go"); await pg.wait_for_timeout(900)
            s = await st(pg); await pg.screenshot(path=OUT + "/6-home-after-start.png")
            check("F1", "'Start scanning' closes onboarding on Home (no third card teaching the pin again), marked done",
                  (not s["open"]) and s["onboarded"] == "1" and s["homeVis"] and s["pin"] is None and "onb_start" in evs(ctx, n0) and "onb_pin" not in evs(ctx, n0), [s, evs(ctx, n0)])
            await pg.evaluate("()=>run('" + LG.CLIP % 7 + "')")
            for _ in range(40):
                if await pg.evaluate("()=>document.getElementById('app').getAttribute('data-state')==='locked'&&!HUNT"): break
                await pg.wait_for_timeout(250)
            await pg.wait_for_timeout(600)
            n1 = len(ctx.reqs)
            await pg.evaluate("()=>goHome()"); await pg.wait_for_timeout(1000)
            s = await st(pg); await pg.screenshot(path=OUT + "/7-pin-after-scan.png")
            check("O14", "After the first real scan, Home shows the pin card: tabs, Got it, no dots", s["open"] and s["mode"] == "pin" and s["h"] == "Pin Addify to your share sheet" and
                  s["btns"] == ["Instagram", "TikTok", "Got it"] and s["dots"] == "", s)
            check("W1", "Pin card rows are slide 2's First time only rows for the scan's app (TikTok here), word for word", s["tab"] == "TikTok" and s["rows"] == KONNOR["tt_first"], s["rows"])
            await pg.click("#ob-tab-ig"); await pg.wait_for_timeout(400); si = await st(pg); await pg.screenshot(path=OUT + "/7b-pin-ig.png")
            check("W2", "Instagram tab on the pin card goes through Share to... and ends on the checkmark, as slide 2 does (no 'Done', no 'swipe the apps to the end')",
                  si["rows"] == KONNOR["ig_first"] and not any("Done" in r or "to the end" in r for r in si["rows"]), si["rows"])
            ic = await pg.evaluate("()=>[].map.call(document.querySelectorAll('#onbbody .obstep .si2'),function(e){return e.className;})")
            check("V2", "The pin card's + and check icons are slide 2's iOS ones", ic[3:] == ["si2 ios", "si2 ios"], ic)
            check("O14b", "/ev counts pin_after once", evs(ctx, n1).count("pin_after") == 1, evs(ctx, n1))
            check("F8a", "The pin card is not marked asked while it is still on screen", s["pin"] is None, s["pin"])
            await pg.click("#ob-pinok"); await pg.wait_for_timeout(600)
            s = await st(pg)
            check("O15a", "'Got it' closes the pin card and marks it asked", (not s["open"]) and s["pin"] == "1", s)
            await pg.evaluate("()=>{pinNote('tiktok'); goHome();}"); await pg.wait_for_timeout(900)
            s = await st(pg)
            check("O15", "The pin card never shows a second time", not s["open"], s)
            check("E2", "No page errors in the Start scanning + first scan walk", not pg.errs, pg.errs)
            await ctx.close()

        await section("s2", _s2)
        # ---- F5: Back while the hunt is still running: the card shows when the hunt ends, not after the next scan
        async def _s3():
            ctx, pg = await fresh(pre="try{localStorage.setItem('addify-onboarded','1');}catch(e){}")
            await pg.evaluate("()=>run('" + LG.CLIP % 7 + "')")   # clip 7: the song card shows, then the edit hunt runs a few seconds more
            for _ in range(40):
                if await pg.evaluate("()=>document.getElementById('app').getAttribute('data-state')==='locked'"): break
                await pg.wait_for_timeout(100)
            hunting = await pg.evaluate("()=>!!HUNT")
            await pg.evaluate("()=>goHome()"); await pg.wait_for_timeout(300)
            early = await st(pg)
            for _ in range(60):
                if (await st(pg))["open"]: break
                await pg.wait_for_timeout(250)
            await pg.wait_for_timeout(600)
            s = await st(pg); await pg.screenshot(path=OUT + "/8-pin-after-early-back.png")
            check("F5", "Back while the edit hunt still runs: the pin card opens on Home when the hunt ends (it waited for a second scan)", hunting and (not early["open"]) and s["open"] and s["mode"] == "pin" and s["state"] == "idle", [hunting, early, s])
            await pg.click("#ob-pinok"); await pg.wait_for_timeout(500)
            await pg.evaluate("()=>{localStorage.removeItem('addify-pin-shown'); var u=document.getElementById('url'); u.focus(); u.value='https://www.tiktok.com/@a/video/1'; pinNote('tiktok');}")
            await pg.wait_for_timeout(900); typing = await st(pg)
            await pg.evaluate("()=>goHome()"); await pg.wait_for_timeout(900); later = await st(pg)
            check("F5b", "The pin card never pops over someone typing a link on Home; it waits for the next time Home is reached", (not typing["open"]) and later["open"] and later["mode"] == "pin", [typing, later])
            check("E3", "No page errors in the early-Back walk", not pg.errs, pg.errs)
            await ctx.close()

        await section("s3", _s3)
        # ---- F8: kill the app while the pin card is up: it comes back after the next scan; the first run keeps its tab
        async def _s4():
            ctx, pg = await fresh(pre="try{localStorage.setItem('addify-onboarded','1');}catch(e){}")
            await pg.evaluate("()=>{pinNote('instagram'); goHome();}"); await pg.wait_for_timeout(900)
            up = await st(pg)
            await pg.reload(wait_until="load"); await pg.wait_for_timeout(1500)
            await pg.evaluate("()=>{pinNote('instagram'); goHome();}"); await pg.wait_for_timeout(900)
            s = await st(pg)
            check("F8", "Pin card killed before Got it: it shows again after the next scan", up["open"] and s["open"] and s["mode"] == "pin", [up, s])
            await ctx.close()
            ctx, pg = await fresh()
            await pg.click("#ob-next"); await pg.wait_for_timeout(600); await pg.click("#ob-tab-tt"); await pg.wait_for_timeout(400)
            await pg.reload(wait_until="load"); await pg.wait_for_timeout(1800)
            s = await st(pg)
            check("F8b", "The first run reopens on slide 2 with the TikTok tab the person picked", s["open"] and s["h"] == "Share a reel to Addify" and s["tab"] == "TikTok", s)
            await ctx.close()

        await section("s4", _s4)
        # ---- Try it hands off to Instagram / TikTok: no scan, nothing in Finds, onboarding done
        async def _s5():
            for app, bid, host in (("ig", "#ob-open-ig", "https://www.instagram.com/reels/"), ("tt", "#ob-open-tt", "https://www.tiktok.com/foryou")):
                ctx, pg = await fresh()
                await pg.click("#ob-next"); await pg.wait_for_timeout(600); await pg.click("#ob-try"); await pg.wait_for_timeout(700)
                n0 = len(ctx.reqs)
                await pg.click(bid); await pg.wait_for_timeout(1200)
                went = any(u.startswith(host) for u in ctx.reqs[n0:])
                e = evs(ctx, n0)
                await pg.goto(origin + "/?engine=" + origin, wait_until="load"); await pg.wait_for_timeout(1500)
                back = await st(pg)
                used = await pg.evaluate("()=>{try{return scansUsed()+'|'+JSON.stringify(loadCrate());}catch(x){return 'n/a';}}")
                check("T2-" + app, "Try it > %s opens %s, counts onb_try_%s, marks onboarding done; back in Addify nothing reopens, no scan used, Finds empty" % (app, host, app),
                      went and ("onb_try_" + app) in e and back["onboarded"] == "1" and not back["open"] and used.startswith("0|") and "Test Song" not in used, [went, e, back["onboarded"], back["open"], used[:80]])
                await ctx.close()

        await section("s5", _s5)
        # ---- small phone (iPhone SE, 20 px status bar, no home bar)
        async def _s6():
            ctx, pg = await fresh(w=375, h=667, inset=(20, 0))
            s1 = await st(pg)
            await pg.click("#ob-next"); await pg.wait_for_timeout(700)
            s = await st(pg); await pg.screenshot(path=OUT + "/9-se-slide2.png")
            g = await pg.evaluate("()=>{var c=document.querySelector('.onbcard').getBoundingClientRect(), a=document.getElementById('ob-go').getBoundingClientRect(), t=document.getElementById('ob-try').getBoundingClientRect(); return {ct:c.top, cb:c.bottom, gb:a.bottom, tb:t.bottom, h:innerHeight};}")
            check("L5", "iPhone SE: the card starts below the 20 px status bar, slide 2 fits with no scrolling, both buttons inside the card",
                  g["ct"] >= 20 and s["scroll"][0] <= s["scroll"][1] + 1 and g["gb"] <= g["cb"] and g["tb"] <= g["cb"] and s1["card"]["h"] <= s["card"]["h"], [g, s["scroll"], s1["card"], s["card"]])
            await pg.click("#ob-try"); await pg.wait_for_timeout(700)
            fs = await pg.evaluate("()=>[].map.call(document.querySelectorAll('.trysb .tcap'),function(e){return parseFloat(getComputedStyle(e).fontSize);})")
            fit = await pg.evaluate("()=>{var c=document.querySelector('.onbcard').getBoundingClientRect(), n=document.getElementById('ob-notnow').getBoundingClientRect(); return {cb:c.bottom, nb:n.bottom};}")
            await pg.screenshot(path=OUT + "/10-se-tryit.png")
            check("L7a", "iPhone SE: Try it captions never under 11 px, Not now inside the card", min(fs) >= 11 and fit["nb"] <= fit["cb"] + 0.5, [fs, fit])
            await pg.click("#ob-notnow"); await pg.wait_for_timeout(700)
            await pg.evaluate("()=>{pinNote('instagram'); goHome();}"); await pg.wait_for_timeout(900)
            pr = await pg.evaluate("""()=>{var c=document.querySelector('.onbcard').getBoundingClientRect(), k=document.getElementById('ob-pinok').getBoundingClientRect();
              return {fs:[].map.call(document.querySelectorAll('#onbbody .obstep .sx'),function(e){return parseFloat(getComputedStyle(e).fontSize);}),
                lines:[].map.call(document.querySelectorAll('#onbbody .obstep .sx'),function(e){return Math.round(e.getBoundingClientRect().height/parseFloat(getComputedStyle(e).lineHeight));}),
                cb:c.bottom, kb:k.bottom, ct:c.top}}""")
            await pg.screenshot(path=OUT + "/11-se-pin.png")
            check("L7b", "iPhone SE pin card: rows at 13 px, Got it inside the card", min(pr["fs"]) >= 13 and pr["kb"] <= pr["cb"] and pr["ct"] >= 20, pr)
            check("L2-se", "iPhone SE pin card: every row on one line (no lone 'Addify')", pr["lines"] and max(pr["lines"]) == 1, pr["lines"])
            check("E4", "No page errors on the SE", not pg.errs, pg.errs)
            await ctx.close()
            for (w, h, ins) in ((390, 844, (47, 34)), (430, 932, (59, 34))):
                ctx, pg = await fresh(w=w, h=h, inset=ins, pre="try{localStorage.setItem('addify-onboarded','1');}catch(e){}")
                await pg.evaluate("()=>{pinNote('instagram'); goHome();}"); await pg.wait_for_timeout(900)
                ln = await pg.evaluate("()=>[].map.call(document.querySelectorAll('#onbbody .obstep .sx'),function(e){return Math.round(e.getBoundingClientRect().height/parseFloat(getComputedStyle(e).lineHeight));})")
                await pg.screenshot(path=OUT + "/12-pin-%dx%d.png" % (w, h))
                check("L2-%d" % w, "%dx%d pin card: every row on one line" % (w, h), ln and max(ln) == 1, ln)
                await ctx.close()

        await section("s6", _s6)
        # ---- old saved resume point, share-sheet first open, existing users
        async def _s7():
            ctx, pg = await fresh(pre="try{localStorage.setItem('addify-onb-at','2');localStorage.setItem('addify-onb3','1');}catch(e){}")
            s = await st(pg)
            check("O9", "An old saved resume point lands on slide 2, never a pin or Try it step", s["open"] and s["h"] == "Share a reel to Addify" and s["dots"] == "o*o", s)
            await ctx.close()
            ctx, pg = await fresh(path="/share?url=" + "https%3A%2F%2Fwww.tiktok.com%2F%40ledger.test%2Fvideo%2F7000000000000000001")
            s = await st(pg)
            check("O10", "First open from the share sheet: no onboarding over the scan, marked done", (not s["open"]) and s["onboarded"] == "1", s)
            await ctx.close()
            ctx, pg = await fresh(pre="try{localStorage.setItem('addify-onboarded','1');localStorage.setItem('addify-onb3','1');}catch(e){}", path="/share?url=" + "https%3A%2F%2Fwww.tiktok.com%2F%40ledger.test%2Fvideo%2F7000000000000000002")
            s = await st(pg)
            check("O11", "Existing users: a share never opens an onboarding screen", not s["open"], s)
            await ctx.close()
            ctx, pg = await fresh()
            await pg.click("#ob-skip"); await pg.wait_for_timeout(600)
            s = await st(pg)
            check("O13", "Skip closes onboarding on Home and marks it done", (not s["open"]) and s["onboarded"] == "1" and s["homeVis"], s)
            await ctx.close()

        await section("s7", _s7)
        # ---- F4: a slow /onb/flags never repaints one flow into the other under the person's finger
        async def _s8():
            ctx, pg = await fresh(flags_ms=1000, wait=0)
            seen = []
            for _ in range(30):
                s = await st(pg)
                if s["open"]: seen.append(s["dots"])
                await pg.wait_for_timeout(100)
            check("F4a", "Flags answer after 1 s: onboarding opens once the answer is in, in the new flow (never 2 dots first)", seen and all(d == "*oo" for d in seen), seen)
            await ctx.close()
            ctx, pg = await fresh(flags_ms=2600, wait=1700)
            a = await st(pg)
            await pg.click("#ob-next"); await pg.wait_for_timeout(1500)
            b2 = await st(pg)
            await pg.click("#ob-go"); await pg.wait_for_timeout(700)
            nw = await pg.evaluate("()=>ONB_NEW")
            check("F4b", "Flags later than 1.5 s: v5 opens, the answer landing on slide 2 leaves the slide as it was, and counts after onboarding closes",
                  a["open"] and a["dots"] == "*o" and b2["btns"] == ["Instagram", "TikTok", "Start scanning", "Skip"] and b2["dots"] == "o*" and nw is True, [a, b2, nw])
            check("E5", "No page errors with slow flags", not pg.errs, pg.errs)
            await ctx.close()

        await section("s8", _s8)
        # ---- the phone /onb/flags says no to (or a failed answer): Konnor's v5, and the same pin card rows
        async def _s9():
            ctx, pg = await fresh(owner=False)
            s = await st(pg)
            await pg.click("#ob-next"); await pg.wait_for_timeout(600)
            s2 = await st(pg)
            await pg.click("#ob-go"); await pg.wait_for_timeout(700)
            s3 = await st(pg)
            await pg.click("#tb-prof"); await pg.wait_for_timeout(600)
            rb = await pg.evaluate("()=>!!document.getElementById('pfonbre')")
            check("NF", "No flag: 2 dots, slide 2 is v5 (Every time rows only, Start scanning + Skip), Start scanning lands on Home, no Replay onboarding row",
                  s["dots"] == "*o" and s2["btns"] == ["Instagram", "TikTok", "Start scanning", "Skip"] and s2["rows"] == KONNOR["ig_every"] and
                  not s3["open"] and s3["onboarded"] == "1" and not rb, [s, s2, s3, rb])
            await pg.click("#tb-home"); await pg.wait_for_timeout(500)
            await pg.evaluate("()=>{pinNote('instagram'); goHome();}"); await pg.wait_for_timeout(900)
            s = await st(pg); await pg.screenshot(path=OUT + "/13-pin-noflag.png")
            check("W11", "No flag: the pin card after the first scan shows the same First time only rows (no 'Drag Addify to the front')",
                  s["open"] and s["rows"] == KONNOR["ig_first"] and s["btns"] == ["Instagram", "TikTok", "Got it"], s)
            await ctx.close()

        await section("s9", _s9)
        # ---- OWNER: You tab > Replay onboarding (owner-code phones only)
        async def _s10():
            ctx, pg = await fresh(pre="try{localStorage.setItem('addify-onboarded','1');localStorage.setItem('addify-pin-shown','1');localStorage.setItem('addify-own','1');}catch(e){}")
            s = await st(pg)
            await pg.click("#tb-prof"); await pg.wait_for_timeout(700)
            await pg.screenshot(path=OUT + "/14-owner-profile.png")
            row = await pg.evaluate("()=>{var b=document.getElementById('pfonbre'); return b?b.textContent.trim():null;}")
            await pg.click("#pfonbre"); await pg.wait_for_timeout(1000)
            s2 = await st(pg)
            check("R1", "Owner: You tab shows 'Replay onboarding'; it opens slide 1 of the new flow (3 dots) and clears the seen state",
                  (not s["open"]) and row == "Replay onboarding" and s2["open"] and s2["h"] == "Find the exact edit in any reel" and s2["dots"] == "*oo" and s2["onboarded"] is None, [s, row, s2])
            await pg.click("#ob-next"); await pg.wait_for_timeout(600); await pg.click("#ob-try"); await pg.wait_for_timeout(600)
            s3 = await st(pg)
            await pg.click("#ob-notnow"); await pg.wait_for_timeout(800)
            s4 = await st(pg)
            check("R2", "The replayed flow walks to Try it, and Not now ends it marked done on Home", s3["h"] == "Let's try it on a reel" and (not s4["open"]) and s4["onboarded"] == "1" and s4["homeVis"], [s3, s4])
            check("E6", "No page errors in the owner replay", not pg.errs, pg.errs)
            await ctx.close()

        await section("s10", _s10)
        # ---- F3: the owner code typed in the Search tab does what the Home box does
        async def _s11():
            ctx, pg = await fresh(pre="try{localStorage.setItem('addify-onboarded','1');localStorage.setItem('addify-scans-life','3');}catch(e){}")
            await ctx.route("**/search?*", owner_search)
            await pg.click("#tb-search"); await pg.wait_for_timeout(500)
            await pg.fill("#sq", "ao-abcd1234"); await pg.press("#sq", "Enter"); await pg.wait_for_timeout(400)
            said = await pg.evaluate("()=>document.getElementById('sbody').innerText")
            await pg.screenshot(path=OUT + "/15-search-owner.png")
            await pg.wait_for_timeout(900)
            s = await st(pg)
            fr = await pg.evaluate("()=>({OWN:OWN, used:(function(){try{return scansUsed();}catch(e){return 'n/a';}})(), out:outOfScans()})")
            check("F3", "Search tab owner code: 'Owner mode on', owner mode on in the page, free scans reset, onboarding replays from slide 1 (new flow)",
                  "Owner mode on" in said and s["own"] == "1" and fr["OWN"] is True and fr["used"] == 0 and not fr["out"] and s["open"] and s["mode"] == "first" and s["dots"] == "*oo", [said[:80], s, fr])
            await pg.click("#ob-skip"); await pg.wait_for_timeout(600)
            await pg.click("#tb-prof"); await pg.wait_for_timeout(600)
            rb = await pg.evaluate("()=>!!document.getElementById('pfonbre')")
            check("F3b", "After the Search tab code, the You tab shows Replay onboarding", rb, rb)
            check("E7", "No page errors with the Search tab owner code", not pg.errs, pg.errs)
            await ctx.close()

        await section("s11", _s11)
        # ---- F6: the owner code in the Home box while /onb/flags fails: owner mode on, onboarding replays, no "Couldn't check"
        async def _s12():
            ctx, pg = await fresh(pre="try{localStorage.setItem('addify-onboarded','1');}catch(e){}")
            await ctx.route("**/search?*", owner_search)
            async def flags_dead(route): await route.abort()
            await ctx.unroute("**/onb/flags*"); await ctx.route("**/onb/flags*", flags_dead)
            await pg.evaluate("()=>run('ao-abcd1234')"); await pg.wait_for_timeout(1200)
            s = await st(pg)
            err = await pg.evaluate("()=>{var e=document.getElementById('err'); return e&&!e.hidden?e.textContent:'';}")
            check("F6", "Home box owner code with /onb/flags failing: owner mode on, onboarding replays (the flow it had), no error line",
                  s["own"] == "1" and s["open"] and s["dots"] == "*oo" and "Couldn't check" not in err, [s, err])
            await ctx.close()

        await section("s12", _s12)
        # ---- Android: no pin card anywhere, three slides with Try it
        async def _s13():
            ctx, pg = await fresh(plat="android")
            s = await st(pg)
            check("A1", "Android: 3 dots (Welcome, Share a reel, Try it)", s["open"] and s["dots"] == "*oo", s)
            await pg.click("#ob-next"); await pg.wait_for_timeout(600); await pg.click("#ob-go"); await pg.wait_for_timeout(700)
            s = await st(pg)
            check("A2", "Android: 'Start scanning' closes onboarding on Home", (not s["open"]) and s["onboarded"] == "1", s)
            await pg.evaluate("()=>{pinNote('tiktok'); goHome();}"); await pg.wait_for_timeout(900)
            s = await st(pg)
            check("A3", "Android: no pin card after a scan (its share sheet has no Edit or +)", not s["open"], s)
            await ctx.close()
        await section("s13", _s13)
        await b.close()
    mock.stop() if hasattr(mock, "stop") else None
    n = len(res); f = sum(1 for r in res if not r[2]); print(f"{n} checks, {n-f} pass, {f} fail")
if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(1 if any(not r[2] for r in res) else 0)
