"""Onboarding v6 walk (Konnor's v5 clean version 2026-12-12 + ONBOARDING 1214: Try it demo, pin step in the first run)
in Playwright WebKit against a page file served by the promise-ledger mock engine. No live server. The new flow only
shows when /onb/flags says tryit (CRATE_ONB_TRYIT, owners only live): this walk answers it as an owner's phone, and
checks a phone without the flag keeps v5 (test_onboarding_v5.py walks that one in full).
Usage: /usr/bin/python3 test_onboarding_v6.py <crate.html>"""
import asyncio, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_promise_ledger as LG
HTML = open(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "crate.html"), encoding="utf-8").read()
OUT = os.environ.get("ONB_SHOTS", "/tmp/onb6-shots"); os.makedirs(OUT, exist_ok=True)
PLAT = {"p": "ios"}
INIT0 = r"""window.ADDIFY_NATIVE={platform:'%s',version:'onb6',share:true};
window.__opened=[]; window.webkit={messageHandlers:{addify:{postMessage:function(m){window.__opened.push(JSON.stringify(m).slice(0,200));}}}};
var _wo=window.open; window.open=function(u){window.__opened.push('window.open '+u); return null;};"""
ONB = """()=>{var o=document.getElementById('onb'), b=document.getElementById('onbbody');
 var vis=function(e){var r=e.getBoundingClientRect(); return r.width>0&&r.height>0&&!e.closest('[hidden]');};
 return {open:!!o&&!o.hidden, dots:document.querySelectorAll('#onbdots i').length,
  h:(b&&b.querySelector('.obh')||{}).textContent||'', btns:b?[].filter.call(b.querySelectorAll('button'),vis).map(function(x){return x.textContent.trim();}):[],
  onboarded:localStorage.getItem('addify-onboarded'), at:localStorage.getItem('addify-onb-at'),
  state:(document.getElementById('app')||{}).getAttribute&&document.getElementById('app').getAttribute('data-state'),
  homeVis:(function(){var h=document.getElementById('s-home'); return !!h&&getComputedStyle(h).display!=='none'&&h.getBoundingClientRect().height>0;})(),
  url:(function(){var u=document.getElementById('url'); return !!u&&vis(u);})(), urlPh:(document.getElementById('url')||{}).placeholder||'',
  paste:(function(){var p=document.getElementById('pastebtn'); return !!p&&vis(p);})(),
  opened:window.__opened.slice()};}"""
res = []
def check(cid, what, ok, ev): res.append((cid, what, bool(ok), ev)); print(("PASS " if ok else "FAIL ") + cid + "  " + what + ("" if ok else "  " + json.dumps(ev)[:400]))
async def main():
    from playwright.async_api import async_playwright
    mock = LG.Mock(HTML); origin = mock.start()
    async with async_playwright() as p:
        b = await p.webkit.launch(headless=True)
        async def fresh(w=393, h=852, pre=None, path="/", plat="ios", scheme="dark", owner=True):
            ctx = await b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, has_touch=True, color_scheme=scheme,
                user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Addify-iOS/1.0")
            await ctx.add_init_script(INIT0 % plat + (pre or ""))
            ctx.reqs = []; ctx.on("request", lambda r: ctx.reqs.append(r.url))
            async def outside(route):
                u = route.request.url
                if u.startswith(origin): return await route.continue_()
                return await route.fulfill(status=404, body="")
            await ctx.route("**/*", outside)
            if owner:
                async def flags(route): await route.fulfill(status=200, content_type="application/json", body='{"tryit":true}')
                await ctx.route("**/onb/flags", flags)
            pg = await ctx.new_page(); errs = []; pg.on("pageerror", lambda e: errs.append(str(e)[:200])); pg.errs = errs
            sep = "&" if "?" in path else "?"
            await pg.goto(origin + path + sep + "engine=" + origin, wait_until="load"); await pg.wait_for_timeout(1800)
            if scheme == "light":   # live forces dark (UI CLEANUP 2026-12-10); the light tokens still ship, so they are checked too
                await pg.evaluate("()=>{document.documentElement.setAttribute('data-theme','light'); paintTheme();}"); await pg.wait_for_timeout(200)
            return ctx, pg
        # 1-5 fresh install
        ctx, pg = await fresh()
        s = await pg.evaluate(ONB); await pg.screenshot(path=OUT + "/1-screen1.png")
        check("O1", "Fresh install (iOS) opens slide 1: 3 dots, 'Find the exact song in any reel', Get started + Skip", s["open"] and s["dots"] == 3 and "Find the exact song" in s["h"] and s["btns"] == ["Get started", "Skip"], s)
        await pg.click("#ob-next"); await pg.wait_for_timeout(700)
        s = await pg.evaluate(ONB); await pg.screenshot(path=OUT + "/2-screen2.png")
        check("O2", "Slide 2 is 'Share a reel to Addify' with Instagram/TikTok tabs, Try it on a reel + Start scanning", s["open"] and "Share a reel to Addify" in s["h"] and s["btns"] == ["Instagram", "TikTok", "Try it on a reel", "Start scanning"], s)
        st = await pg.evaluate("()=>[].map.call(document.querySelectorAll('#onbbody .sx'),function(x){return x.textContent;})")
        await pg.click("#ob-tab-tt"); await pg.wait_for_timeout(400); await pg.screenshot(path=OUT + "/2b-tiktok.png")
        st2 = await pg.evaluate("()=>[].map.call(document.querySelectorAll('#onbbody .sx'),function(x){return x.textContent;})")
        lit = await pg.evaluate("()=>document.querySelectorAll('#onbbody .obstep.lit').length")
        check("O2b", "TikTok tab swaps step 2 to 'Swipe the middle row, tap More', one step lit", st[1] == "Tap More" and st2[1] == "Swipe the middle row, tap More" and lit == 1, {"ig": st, "tt": st2, "lit": lit})
        await pg.click("#ob-go"); await pg.wait_for_timeout(900)
        s = await pg.evaluate(ONB); await pg.screenshot(path=OUT + "/2c-pin-first.png")
        check("P1", "iOS: 'Start scanning' goes to the pin step (3 dots, More, Edit, green +, Done), one 'Got it'",
              s["open"] and "Pin Addify" in s["h"] and s["dots"] == 3 and s["btns"] == ["Got it"] and s["onboarded"] is None, s)
        st = await pg.evaluate("()=>[].map.call(document.querySelectorAll('#onbbody .sx'),function(x){return x.textContent;})")
        check("P2", "Pin steps say More, Edit + the green +, Done", len(st) == 3 and "More" in st[0] and "Edit" in st[1] and "+" in st[1] and "Done" in st[2], st)
        await pg.click("#ob-pinok"); await pg.wait_for_timeout(900)
        s = await pg.evaluate(ONB); await pg.screenshot(path=OUT + "/3-home.png")
        check("O3", "'Got it' on the pin step closes onboarding and lands on Home", (not s["open"]) and s["onboarded"] == "1" and s["homeVis"], s)
        check("O4", "Home shows the paste-a-link box and its Paste button", s["url"] and s["paste"] and "Paste a TikTok or Insta" in s["urlPh"], s)
        check("O5", "Nothing opened TikTok, Instagram or any outside link", not any(("tiktok" in x or "instagram" in x or "window.open" in x) for x in s["opened"]), s["opened"])
        await pg.reload(wait_until="load"); await pg.wait_for_timeout(1500)
        s = await pg.evaluate(ONB)
        check("O6", "Onboarding never reopens after it is done", not s["open"], s)
        # 7 replay from You tab
        await pg.click("#tb-prof"); await pg.wait_for_timeout(700)
        await pg.click("#pfhowto"); await pg.wait_for_timeout(700)
        s = await pg.evaluate(ONB)
        check("O7", "You > How to add Addify replays slide 2 with 'Got it', no Skip", s["open"] and "Share a reel" in s["h"] and s["btns"][-1:] == ["Got it"] and "Skip" not in s["btns"], s)
        await pg.click("#ob-go"); await pg.wait_for_timeout(700)
        s = await pg.evaluate(ONB)
        check("O8", "In the replay, 'Got it' just closes it", not s["open"], s)
        check("E1", "No page errors in the fresh-install walk", not pg.errs, pg.errs)
        await ctx.close()
        # 9 an old saved resume point (screen 3 of the old flow)
        ctx, pg = await fresh(pre="try{localStorage.setItem('addify-onb-at','2');localStorage.setItem('addify-onb3','1');}catch(e){}")
        s = await pg.evaluate(ONB)
        check("O9", "An old saved resume point lands on slide 2, never the pin or demo step", s["open"] and "Share a reel" in s["h"] and s["dots"] == 3, s)
        await ctx.close()
        # 10 first open from the share sheet
        ctx, pg = await fresh(path="/share?url=" + "https%3A%2F%2Fwww.tiktok.com%2F%40ledger.test%2Fvideo%2F7000000000000000001")
        s = await pg.evaluate(ONB)
        check("O10", "First open from the share sheet: no onboarding over the scan, marked done", (not s["open"]) and s["onboarded"] == "1", s)
        await ctx.close()
        # 11 old v3 user who started but never saw the green card: a later share must not open anything
        ctx, pg = await fresh(pre="try{localStorage.setItem('addify-onboarded','1');localStorage.setItem('addify-onb3','1');}catch(e){}", path="/share?url=" + "https%3A%2F%2Fwww.tiktok.com%2F%40ledger.test%2Fvideo%2F7000000000000000002")
        s = await pg.evaluate(ONB)
        check("O11", "Existing users: a share never opens an onboarding screen", not s["open"], s)
        await ctx.close()
        # 12 small phone
        ctx, pg = await fresh(w=375, h=667)
        await pg.click("#ob-next"); await pg.wait_for_timeout(700)
        bb = await pg.evaluate("()=>{var r=document.getElementById('ob-go').getBoundingClientRect(); return {top:r.top,bottom:r.bottom,h:innerHeight};}")
        await pg.screenshot(path=OUT + "/4-se-screen2.png")
        sk = await pg.evaluate("()=>{var c=document.querySelector('.onbcard').getBoundingClientRect(), r=document.getElementById('ob-try').getBoundingClientRect(); return {cb:c.bottom, sb:r.bottom};}")
        check("O12", "iPhone SE: 'Start scanning' and 'Try it on a reel' fully on screen inside the card", bb["bottom"] <= bb["h"] and bb["top"] > 0 and sk["sb"] <= sk["cb"] + 0.5, [bb, sk])
        await pg.evaluate("()=>onbGo(0)"); await pg.wait_for_timeout(500)   # Skip lives on slide 1
        await pg.click("#ob-skip"); await pg.wait_for_timeout(600)
        s = await pg.evaluate(ONB)
        check("O13", "Skip closes onboarding on Home and marks it done", (not s["open"]) and s["onboarded"] == "1" and s["homeVis"], s)
        await pg.evaluate("()=>{PIN_DUE=true; goHome();}"); await pg.wait_for_timeout(900)
        s = await pg.evaluate(ONB); await pg.screenshot(path=OUT + "/5-pin.png")
        check("O14", "After a first real scan, Home shows the pin prompt once with 'Got it'", s["open"] and "Pin Addify" in s["h"] and s["btns"] == ["Got it"], s)
        await pg.click("#ob-pinok"); await pg.wait_for_timeout(500)
        await pg.evaluate("()=>{pinNote(); goHome();}"); await pg.wait_for_timeout(900)
        s = await pg.evaluate(ONB)
        check("O15", "The pin prompt never shows a second time", not s["open"], s)
        await ctx.close()
        # ---- the flag: a phone /onb/flags says no to (everyone today) keeps v5 exactly
        ctx, pg = await fresh(owner=False)
        s = await pg.evaluate(ONB)
        await pg.click("#ob-next"); await pg.wait_for_timeout(600)
        s2 = await pg.evaluate(ONB)
        await pg.click("#ob-go"); await pg.wait_for_timeout(700)
        s3 = await pg.evaluate(ONB)
        await pg.click("#tb-prof"); await pg.wait_for_timeout(600)
        rb = await pg.evaluate("()=>!!document.getElementById('pfonbre')")
        check("F1", "No flag: 2 dots, slide 2 is v5 (Start scanning + Skip), Start scanning lands on Home, no Replay onboarding row",
              s["dots"] == 2 and s2["btns"] == ["Instagram", "TikTok", "Start scanning", "Skip"] and not s3["open"] and s3["onboarded"] == "1" and not rb, [s, s2, s3, rb])
        await ctx.close()
        # ---- NOT AN OWNER (new flow on for everyone): the You tab never shows Replay onboarding (Roham, Wed 16 Dec 2026)
        ctx, pg = await fresh(pre="try{localStorage.setItem('addify-onboarded','1');localStorage.setItem('addify-pin-shown','1');}catch(e){}")
        await pg.click("#tb-prof"); await pg.wait_for_timeout(700)
        rb = await pg.evaluate("()=>!!document.getElementById('pfonbre')")
        check("R0", "Not an owner, new flow on: no Replay onboarding row on the You tab", not rb, rb)
        await ctx.close()
        # ---- OWNER: You tab > Replay onboarding, on an owner phone that finished onboarding long ago
        ctx, pg = await fresh(pre="try{localStorage.setItem('addify-onboarded','1');localStorage.setItem('addify-pin-shown','1');localStorage.setItem('addify-own','1');}catch(e){}")
        s = await pg.evaluate(ONB)
        await pg.click("#tb-prof"); await pg.wait_for_timeout(700)
        await pg.screenshot(path=OUT + "/12-owner-profile.png")
        row = await pg.evaluate("()=>{var b=document.getElementById('pfonbre'); return b?b.textContent.trim():null;}")
        await pg.click("#pfonbre"); await pg.wait_for_timeout(1000)
        s2 = await pg.evaluate(ONB)
        check("R1", "Owner: You tab shows 'Replay onboarding'; it opens slide 1 of the new flow (3 dots) and clears the seen state",
              (not s["open"]) and row == "Replay onboarding" and s2["open"] and "Find the exact song" in s2["h"] and s2["dots"] == 3 and s2["onboarded"] is None, [s, row, s2])
        await pg.click("#ob-next"); await pg.wait_for_timeout(600); await pg.click("#ob-try"); await pg.wait_for_timeout(600)
        s3 = await pg.evaluate(ONB)
        await pg.click("#ob-notnow"); await pg.wait_for_timeout(600); await pg.click("#ob-pinok"); await pg.wait_for_timeout(700)
        s4 = await pg.evaluate(ONB)
        check("R2", "The replayed flow walks to the demo card and the pin step, and ends marked done on Home",
              "Try it on a real reel" in s3["h"] and (not s4["open"]) and s4["onboarded"] == "1" and s4["homeVis"], [s3, s4])
        check("E3", "No page errors in the owner replay", not pg.errs, pg.errs)
        await ctx.close()
        # ---- ONBOARDING 1214: the Try it demo (iOS). A replay: no engine request, no free scan, nothing saved.
        for scheme in ("dark", "light"):
            ctx, pg = await fresh(scheme=scheme)
            free0 = await pg.evaluate("()=>{try{return scansUsed();}catch(e){return 'n/a';}}")
            await pg.click("#ob-next"); await pg.wait_for_timeout(700)
            await pg.click("#ob-try"); await pg.wait_for_timeout(700)
            s = await pg.evaluate(ONB); await pg.screenshot(path=OUT + "/6-tryit-card-%s.png" % scheme)
            check("D1-" + scheme, "'Try it on a reel' opens the demo card: 'Try it on a real reel', Scan this reel + Not now, dot 2 lit",
                  s["open"] and "Try it on a real reel" in s["h"] and s["btns"] == ["Scan this reel", "Not now"] and
                  (await pg.evaluate("()=>[].map.call(document.querySelectorAll('#onbdots i'),function(i){return i.className;}).join(',')")) == ",on,", s)
            n0 = len(ctx.reqs)
            await pg.click("#ob-scan"); await pg.wait_for_timeout(2600)
            st = await pg.evaluate("()=>document.getElementById('app').getAttribute('data-state')")
            await pg.screenshot(path=OUT + "/7-demo-scanning-%s.png" % scheme)
            check("D2-" + scheme, "'Scan this reel' closes onboarding (marked done) and the scanning screen plays", st == "scanning" and (await pg.evaluate(ONB))["onboarded"] == "1", st)
            for _ in range(40):
                if await pg.evaluate("()=>!!document.getElementById('demoend')"): break
                await pg.wait_for_timeout(500)
            await pg.wait_for_timeout(1800)
            await pg.screenshot(path=OUT + "/8-demo-result-%s.png" % scheme)
            r = await pg.evaluate("""()=>({state:document.getElementById('app').getAttribute('data-state'),
              txt:(document.getElementById('result')||{}).innerText||'', end:!!document.getElementById('demoend'), vote:!!document.getElementById('vfeed'),
              log:localStorage.getItem('addify-scanlog')||localStorage.getItem('crate-log')||'', vid:localStorage.getItem('addify-vid-v1')||'',
              pend:sessionStorage.getItem('addify-pending'), used:(function(){try{return scansUsed();}catch(e){return 'n/a';}})(),
              opened:window.__opened.slice()})""")
            check("D3-" + scheme, "The demo lands on the result card with the crowned remix and the 'Try my own reel' row, no vote row",
                  r["state"] == "locked" and "THIS PLACE ABOUT TO BLOW" in r["txt"] and r["end"] and not r["vote"], {k: r[k] for k in ("state", "end", "vote")} | {"txt": r["txt"][:200]})
            demo_reqs = ctx.reqs[n0:]
            eng = [u for u in demo_reqs if u.startswith(origin) and "/ev?" not in u and not u.split("?")[0].endswith((".svg", ".png", ".jpg", ".webp", ".woff2"))]
            evs = [u.split("e=")[1] for u in demo_reqs if "/ev?" in u]
            check("D4-" + scheme, "No engine request during the demo (only /ev pings)", not eng, eng)
            check("D5-" + scheme, "The demo used no free scan, saved no find, no phone copy, no parked scan, no app banner",
                  r["used"] == free0 and "bouch" not in r["vid"] and "7651437319941066005" not in r["vid"] and not r["pend"] and
                  not any('"result"' in x for x in r["opened"]), {"free0": free0, "used": r["used"], "vid": r["vid"][:80], "pend": r["pend"], "opened": r["opened"]})
            check("D6-" + scheme, "/ev counts onb_try_scan and onb_try_done", "onb_try_scan" in evs and "onb_try_done" in evs, evs)
            fl = await pg.evaluate("()=>{try{return JSON.stringify(scanLog())+'|'+JSON.stringify(loadCrate());}catch(e){return 'n/a';}}")
            check("D7-" + scheme, "The demo is not in Finds (autosave on) or the scan log", "Blow" not in fl and "n/a" != fl, fl[:200])
            n1 = len(ctx.reqs)
            await pg.click("#demogo"); await pg.wait_for_timeout(1300)
            s = await pg.evaluate(ONB); await pg.screenshot(path=OUT + "/9-pin-after-demo-%s.png" % scheme)
            evs2 = [u.split("e=")[1] for u in ctx.reqs[n1:] if "/ev?" in u]
            check("D8-" + scheme, "'Try my own reel' goes Home and shows the pin card once (onb_pin)", s["open"] and "Pin Addify" in s["h"] and s["btns"] == ["Got it"] and "onb_pin" in evs2, [s, evs2])
            await pg.click("#ob-pinok"); await pg.wait_for_timeout(600)
            await pg.evaluate("()=>{pinNote(); goHome();}"); await pg.wait_for_timeout(900)
            s = await pg.evaluate(ONB)
            check("D9-" + scheme, "After the demo's pin card, a first real scan never asks again", not s["open"], s)
            check("E2-" + scheme, "No page errors in the demo walk", not pg.errs, pg.errs)
            await ctx.close()
        # 'Not now' on the demo card goes to the pin step
        ctx, pg = await fresh()
        await pg.click("#ob-next"); await pg.wait_for_timeout(600); await pg.click("#ob-try"); await pg.wait_for_timeout(600)
        await pg.click("#ob-notnow"); await pg.wait_for_timeout(700)
        s = await pg.evaluate(ONB)
        check("D10", "'Not now' on the demo card goes to the pin step", s["open"] and "Pin Addify" in s["h"], s)
        await ctx.close()
        # SE size: the demo card's buttons fit
        ctx, pg = await fresh(w=375, h=667)
        await pg.click("#ob-next"); await pg.wait_for_timeout(600); await pg.click("#ob-try"); await pg.wait_for_timeout(600)
        fit = await pg.evaluate("()=>{var c=document.querySelector('.onbcard').getBoundingClientRect(), a=document.getElementById('ob-scan').getBoundingClientRect(), n=document.getElementById('ob-notnow').getBoundingClientRect(); return {cb:c.bottom, ab:a.bottom, nb:n.bottom, at:a.top, ct:c.top};}")
        await pg.screenshot(path=OUT + "/10-se-tryit.png")
        await pg.evaluate("()=>onbGo(2)"); await pg.wait_for_timeout(500)
        fit2 = await pg.evaluate("()=>{var c=document.querySelector('.onbcard').getBoundingClientRect(), a=document.getElementById('ob-pinok').getBoundingClientRect(), s=[].map.call(document.querySelectorAll('#onbbody .obstep'),function(x){return x.getBoundingClientRect().bottom;}); return {cb:c.bottom, ab:a.bottom, rows:s, at:a.top};}")
        await pg.screenshot(path=OUT + "/11-se-pin.png")
        check("D11", "iPhone SE: demo card and pin card fit inside the card, rows above the button",
              fit["nb"] <= fit["cb"] + 0.5 and fit["ab"] <= fit["cb"] and fit2["ab"] <= fit2["cb"] and max(fit2["rows"]) <= fit2["at"], [fit, fit2])
        await ctx.close()
        # ---- Android: no pin step (the Android share sheet has no Edit / + ), the demo still runs
        ctx, pg = await fresh(plat="android")
        s = await pg.evaluate(ONB)
        check("A1", "Android: 2 dots (no pin step)", s["open"] and s["dots"] == 2, s)
        await pg.click("#ob-next"); await pg.wait_for_timeout(600); await pg.click("#ob-go"); await pg.wait_for_timeout(700)
        s = await pg.evaluate(ONB)
        check("A2", "Android: 'Start scanning' closes onboarding on Home", (not s["open"]) and s["onboarded"] == "1", s)
        await ctx.close()
        ctx, pg = await fresh(plat="android")
        await pg.click("#ob-next"); await pg.wait_for_timeout(600); await pg.click("#ob-try"); await pg.wait_for_timeout(600)
        n0 = len(ctx.reqs); await pg.click("#ob-scan")
        for _ in range(40):
            if await pg.evaluate("()=>!!document.getElementById('demoend')"): break
            await pg.wait_for_timeout(500)
        await pg.wait_for_timeout(1500)
        eng = [u for u in ctx.reqs[n0:] if u.startswith(origin) and "/ev?" not in u and not u.split("?")[0].endswith((".svg", ".png", ".jpg", ".webp", ".woff2"))]
        await pg.click("#demogo"); await pg.wait_for_timeout(1200)
        s = await pg.evaluate(ONB)
        check("A3", "Android: the demo plays with no engine request and ends on Home with no pin card", not eng and not s["open"] and s["homeVis"], [eng, s])
        await ctx.close()
        await b.close()
    mock.stop() if hasattr(mock, "stop") else None
    n = len(res); f = sum(1 for r in res if not r[2]); print(f"{n} checks, {n-f} pass, {f} fail")
if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(1 if any(not r[2] for r in res) else 0)
