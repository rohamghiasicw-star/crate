"""Owner paywall preview (Roham approved, Fri 18 Dec 2026: "Yes show paywall for owner codes"). The You tab's owner-only
"Show paywall" row, right under "Replay onboarding", opens the real paywall with its plans on a phone that has Plus or
owner mode, and none of that sheet's pw_* events reach /ev. A free user's paywall still counts pw_open.

Same harness as test_onboarding_v6.py: crate.html on the promise ledger's mock engine, nothing leaves the machine. The
StoreKit stand-in is shaped like test_paywall_sheet.py's (StoreKitHandler in EngineWebView.swift); each phone sets its
answers in window.__pwm before the page boots.

PAYWALL LIVE 1219: the paywall is now E2, full screen (#paywall .pwes): the plan tiles are .pwplan, the title is Roham's
"Found the song but not the right version?" (it was 'Addify+'), the line under it his "Addify searches SoundCloud and
YouTube for it." (there is no free-scans line), and there is no backdrop to tap, so the preview closes by X and Escape.

PAYWALL_D=1 runs it on the new look (PAYWALL D 1226, test_pwd_kit.py).

Usage: PW_BROWSER=chromium /usr/bin/python3 test_ownerpw1218.py [crate.html]
       PW_BROWSER=chrome uses the installed Google Chrome; default WebKit. Shots go to OWNERPW_SHOTS (default ./shots-ownerpw)."""
import asyncio, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_promise_ledger as LG
import test_pwd_kit as PD
HTML = open(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "crate.html"), encoding="utf-8").read()
OUT = os.environ.get("OWNERPW_SHOTS", os.path.join(HERE, "shots-ownerpw")); os.makedirs(OUT, exist_ok=True)
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Addify-iOS/1.1"
YEARLY, MONTHLY = "com.addify.app.unlimited.yearly", "com.addify.app.unlimited.monthly"
STORE = r"""window.ADDIFY_NATIVE={platform:'ios',version:'1.1',share:true,store:true};
window.__calls=[]; window.__opened=[];
(function(){var C=window.__pwm||{};
 var rows=function(){return [{id:'%(M)s',name:'Addify Plus Monthly',price:'$4.99',amount:4.99,period:'month',trial:'3 days free',trialValue:3,trialUnit:'day'},
   {id:'%(Y)s',name:'Addify Plus Yearly',price:'$24.99',amount:24.99,period:'year',trial:'3 days free',trialValue:3,trialUnit:'day'}];};
 window.webkit={messageHandlers:{addify:{postMessage:function(m){window.__opened.push(JSON.stringify(m).slice(0,200));}},
  addifyStore:{postMessage:function(m){m=m||{}; window.__calls.push(m.op);
   if(m.op==='status') return C.status==='never'?new Promise(function(){}):Promise.resolve({pro:!!C.pro});
   if(m.op==='products') return Promise.resolve(rows());
   if(m.op==='buy') return Promise.resolve(C.buy==='cancelled'?{pro:!!C.pro,error:'cancelled'}:{pro:true,error:''});
   if(m.op==='restore') return Promise.resolve({pro:!!C.pro,error:''});
   return Promise.resolve({});}}}};})();""" % {"M": MONTHLY, "Y": YEARLY}
NOSTORE = r"""window.ADDIFY_NATIVE={platform:'ios',version:'1.1',share:true}; window.__calls=[]; window.__opened=[];
window.webkit={messageHandlers:{addify:{postMessage:function(m){window.__opened.push(JSON.stringify(m).slice(0,200));}}}};"""
SEEN = "localStorage.setItem('addify-onboarded','1');localStorage.setItem('addify-pin-shown','1');"
PW = r"""()=>{var ov=document.getElementById('paywall'), vis=function(e){if(!e) return false; var r=e.getBoundingClientRect();
  return r.width>0&&r.height>0&&!e.closest('[hidden]');};
 var rows=[].map.call(document.querySelectorAll('#profbody .setlist .setrow'),function(r){return r.id||'';});
 return {open:!!ov&&!ov.hidden, title:((ov&&ov.querySelector('#pwh'))||{}).textContent||'',
  plans:ov?[].map.call(ov.querySelectorAll('.pwplan'),function(p){return p.getAttribute('aria-label');}):[],
  checked:ov?[].map.call(ov.querySelectorAll('.pwplan'),function(p){return p.getAttribute('aria-checked');}):[],
  go:ov&&ov.querySelector('#pwgo')?{text:ov.querySelector('#pwgo').textContent, disabled:ov.querySelector('#pwgo').disabled, vis:vis(ov.querySelector('#pwgo'))}:null,
  sub:((ov&&ov.querySelector('.pwesub,.pwd-sub'))||{}).textContent||'', legal:[].map.call(ov?ov.querySelectorAll('#pwterm,#pwlegal'):[],function(e){return e.textContent;}).join(' '),
  row:(function(b){return b?b.textContent.trim():null;})(document.getElementById('pfpw')),
  rowVis:vis(document.getElementById('pfpw')), rows:rows, pro:typeof PRO!=='undefined'?PRO:null,
  own:typeof OWN!=='undefined'?OWN:null, known:typeof PRO_KNOWN!=='undefined'?PRO_KNOWN:null,
  preview:typeof PW_PREVIEW!=='undefined'?PW_PREVIEW:null, after:typeof PW_AFTER==='string'?PW_AFTER:null,
  calls:(window.__calls||[]).slice(), state:document.getElementById('app').getAttribute('data-state')}}"""
res = []
def check(cid, what, ok, ev): res.append((cid, what, bool(ok), ev)); print(("PASS " if ok else "FAIL ") + cid + "  " + what + ("" if ok else "  " + json.dumps(ev, default=str)[:600]))
def evs(ctx, since=0): return [u.split("e=")[1].split("&")[0] for u in ctx.reqs[since:] if "/ev?" in u]
def pwevs(ctx, since=0): return [e for e in evs(ctx, since) if e.startswith(("pw_", "pwd_"))]
async def main():
    from playwright.async_api import async_playwright
    mock = LG.Mock(HTML); origin = mock.start()
    async with async_playwright() as p:
        eng = os.environ.get("PW_BROWSER", "webkit")
        if eng == "chrome": b = await p.chromium.launch(channel="chrome", headless=True)
        elif eng == "chromium": b = await p.chromium.launch(headless=True)
        else: b = await p.webkit.launch(headless=True)
        async def fresh(owner=False, store=True, pwm=None, w=390, h=844, wait=1600):
            ctx = await b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, has_touch=True, color_scheme="dark", user_agent=UA)
            pre = "window.__pwm=" + json.dumps(pwm or {}) + ";" + (STORE if store else NOSTORE)
            pre += "try{" + SEEN + ("localStorage.setItem('addify-own','1');" if owner else "") + "}catch(e){}"
            await ctx.add_init_script(pre)
            ctx.reqs = []; ctx.on("request", lambda r: ctx.reqs.append(r.url))
            async def outside(route):
                if route.request.url.startswith(origin): return await route.continue_()
                return await route.fulfill(status=404, body="")
            await ctx.route("**/*", outside)
            await ctx.route("**/onb/flags*", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(PD.add({"tryit": True}))))
            pg = await ctx.new_page(); errs = []; pg.on("pageerror", lambda e: errs.append(str(e)[:200])); pg.errs = errs
            await pg.goto(origin + "/?engine=" + origin, wait_until="load")
            if wait: await pg.wait_for_timeout(wait)
            return ctx, pg
        async def st(pg): return await pg.evaluate(PW)
        async def you(pg): await pg.click("#tb-prof"); await pg.wait_for_timeout(700)
        async def section(name, fn):
            if os.environ.get("SEC") and name not in os.environ["SEC"].split(","): return   # run part of the file
            try: await fn()
            except Exception as e: check("X-" + name, "section ran to the end", False, str(e)[:300])

        # ---- 1. the row: owner phones only, right under Replay onboarding
        async def _s1():
            ctx, pg = await fresh(owner=True, pwm={"pro": False})
            await you(pg); s = await st(pg)
            await pg.screenshot(path=OUT + "/1-you-owner-rows.png")
            i = s["rows"].index("pfonbre") if "pfonbre" in s["rows"] else -1
            check("W1", "Owner phone: You tab shows 'Show paywall', visible, right under 'Replay onboarding'",
                  s["row"] == "Show paywall" and s["rowVis"] and i >= 0 and s["rows"][i + 1:i + 2] == ["pfpw"], s)
            check("W1e", "No page errors on the owner You tab", not pg.errs, pg.errs)
            await ctx.close()
            ctx, pg = await fresh(owner=False, pwm={"pro": False})
            await you(pg); s = await st(pg)
            check("W2", "Non-owner free phone: no 'Show paywall' row (and no Replay onboarding)", s["row"] is None and "pfonbre" not in s["rows"], s)
            await ctx.close()
            ctx, pg = await fresh(owner=False, pwm={"pro": True})
            await you(pg); s = await st(pg)
            check("W2b", "Non-owner phone with Plus: no 'Show paywall' row", s["row"] is None and s["pro"] is True, s)
            await ctx.close()
        await section("s1", _s1)

        # ---- 2 + 3. owner mode (PRO from OWN): the real sheet with its plans, and no pw_* stats
        async def _s2():
            ctx, pg = await fresh(owner=True, pwm={"pro": False})
            await you(pg); s0 = await st(pg); n0 = len(ctx.reqs)
            await pg.click("#pfpw"); await pg.wait_for_timeout(900)
            s = await st(pg)
            await pg.screenshot(path=OUT + "/2-paywall-from-owner-row.png")
            check("P1", "Owner mode (PRO true): Show paywall opens #paywall (E2), Roham's title, both plans (Monthly first and selected), Continue on",
                  s0["pro"] is True and s["open"] and s["title"] == "Found the song but not the right version?" and len(s["plans"]) == 2 and
                  s["plans"][0].startswith("Addify Plus Monthly") and s["plans"][1].startswith("Addify Plus Yearly") and
                  s["checked"] == ["true", "false"] and s["go"] and s["go"]["vis"] and not s["go"]["disabled"] and
                  s["go"]["text"] == "Start 3-day free trial" and "$4.99 per month" in s["legal"], [s0, s])
            check("P1b", "Same paywall a free user gets: products asked from the store, Roham's line and the legal line drawn",
                  "products" in s["calls"] and s["sub"] == "Addify searches SoundCloud and YouTube for it." and "Auto-renews until cancelled" in s["legal"], s)
            check("S1", "Opening the preview sends no /ev?e=pw_ request", pwevs(ctx, n0) == [], evs(ctx, n0))
            # pick Monthly, tap Continue: the store answers Plus (as a subscribed Apple ID would), proOn closes the sheet
            await pg.click(".pwplan[data-i='0']"); await pg.wait_for_timeout(300)
            s1 = await st(pg)
            await pg.click("#pwgo"); await pg.wait_for_timeout(900)
            s2 = await st(pg)
            check("B1", "Continue in preview: the buy goes to the store, Plus stays on, the sheet closes, no scan starts, no page error",
                  s1["checked"] == ["true", "false"] and s2["calls"].count("buy") == 1 and s2["pro"] is True and not s2["open"] and
                  s2["after"] == "" and s2["state"] != "scanning" and not pg.errs, [s1, s2, pg.errs])
            # open again, close with X, open again, close with Escape (E2 is full screen: no backdrop)
            await pg.click("#pfpw"); await pg.wait_for_timeout(700); await pg.click("#pwx"); await pg.wait_for_timeout(400)
            await pg.click("#pfpw"); await pg.wait_for_timeout(700)
            await pg.keyboard.press("Escape"); await pg.wait_for_timeout(400)
            s3 = await st(pg)
            check("S2", "No /ev?e=pw_ request through the whole preview (open, buy, close by X, close with Escape)",
                  pwevs(ctx, n0) == [] and not s3["open"], [evs(ctx, n0), s3])
            # the flag is per opening: once the phone is free again, a real opening counts pw_open again
            n1 = len(ctx.reqs)
            await pg.evaluate("()=>{OWN=false; PRO=false; openPaywall();}"); await pg.wait_for_timeout(600)
            s4 = await st(pg)
            check("S3", "After a preview, the next real opening resets the preview flag and counts pw_open",
                  s4["open"] and s4["preview"] is False and "pw_open" in evs(ctx, n1), [s4, evs(ctx, n1)])
            check("E2", "No page errors in the owner-mode preview", not pg.errs, pg.errs)
            await ctx.close()
        await section("s2", _s2)

        # ---- owner phone that also has Plus, Apple's sheet cancelled: nothing breaks, nothing counted
        async def _s3():
            ctx, pg = await fresh(owner=True, pwm={"pro": True, "buy": "cancelled"})
            await you(pg); n0 = len(ctx.reqs)
            await pg.click("#pfpw"); await pg.wait_for_timeout(900)
            s = await st(pg)
            check("P2", "Owner phone with Plus: Show paywall opens the sheet with both plans", s["open"] and len(s["plans"]) == 2 and s["pro"] is True, s)
            await pg.click("#pwgo"); await pg.wait_for_timeout(700)
            s2 = await st(pg)
            # the app answers {pro: isPro(), error} (EngineWebView.swift purchase()), so a cancelled sheet on a Plus phone
            # still says pro: true and the page treats it as paid (proOn). Without PW_PREVIEW that would count pw_paid_yearly.
            check("B2", "Continue, then Apple's sheet cancelled on a Plus phone: the sheet closes, Plus stays on, no pw_* sent (no false pw_paid)",
                  not s2["open"] and s2["calls"].count("buy") == 1 and s2["pro"] is True and pwevs(ctx, n0) == [] and not pg.errs, [s2, evs(ctx, n0), pg.errs])
            await pg.click("#pfpw"); await pg.wait_for_timeout(700)
            await pg.click("#pwr"); await pg.wait_for_timeout(700)
            s3 = await st(pg)
            check("B3", "Restore purchases in preview on a Plus phone just closes the sheet, Plus on, no pw_* sent",
                  not s3["open"] and s3["pro"] is True and pwevs(ctx, n0) == [] and not pg.errs, [s3, evs(ctx, n0), pg.errs])
            await ctx.close()
        await section("s3", _s3)

        # ---- the store has not answered yet: the preview opens at once (no PRO_KNOWN wait)
        async def _s4():
            ctx, pg = await fresh(owner=True, pwm={"status": "never"})
            await you(pg); n0 = len(ctx.reqs)
            await pg.click("#pfpw"); await pg.wait_for_timeout(800)
            s = await st(pg)
            check("P3", "Before the store's first answer (PRO_KNOWN false), Show paywall opens the sheet with its plans at once",
                  s["known"] is False and s["open"] and len(s["plans"]) == 2 and pwevs(ctx, n0) == [], [s, evs(ctx, n0)])
            await ctx.close()
        await section("s4", _s4)

        # ---- a browser with no store: the row does nothing, same as openPaywall today
        async def _s5():
            ctx, pg = await fresh(owner=True, store=False)
            await you(pg); n0 = len(ctx.reqs)
            await pg.click("#pfpw"); await pg.wait_for_timeout(600)
            s = await st(pg)
            check("N1", "No store (plain browser): tapping Show paywall opens nothing, sends nothing, no error",
                  not s["open"] and pwevs(ctx, n0) == [] and not pg.errs, [s, evs(ctx, n0), pg.errs])
            await ctx.close()
        await section("s5", _s5)

        # ---- 4. a normal free user's paywall still counts
        async def _s6():
            ctx, pg = await fresh(owner=False, pwm={"pro": False})
            await you(pg); n0 = len(ctx.reqs)
            await pg.click("#upbtn"); await pg.wait_for_timeout(900)
            s = await st(pg)
            check("F1", "Free non-owner: Upgrade opens the paywall and /ev counts pw_open", s["open"] and s["preview"] is not True and len(s["plans"]) == 2 and
                  "pw_open" in evs(ctx, n0), [s, evs(ctx, n0)])
            await pg.click("#pwx"); await pg.wait_for_timeout(400)
            check("F2", "Free non-owner: closing with X counts pw_close", "pw_close" in evs(ctx, n0), evs(ctx, n0))
            n1 = len(ctx.reqs)
            await pg.click("#tb-home"); await pg.wait_for_timeout(500); await pg.click("#scanpill"); await pg.wait_for_timeout(800)
            s2 = await st(pg)
            check("F3", "Free non-owner: the scan pill (a click passes an event, not true) opens the counted paywall",
                  s2["open"] and s2["preview"] is not True and "pw_open" in evs(ctx, n1), [s2, evs(ctx, n1)])
            await pg.click(".pwplan[data-i='0']"); await pg.wait_for_timeout(200); await pg.click("#pwgo"); await pg.wait_for_timeout(800)
            check("F4", "Free non-owner: Continue still counts pw_buy, pw_buy_monthly and pw_paid_monthly",
                  all(e in evs(ctx, n1) for e in ("pw_buy", "pw_buy_monthly", "pw_paid_monthly")), evs(ctx, n1))
            check("E6", "No page errors on the free user's paywall", not pg.errs, pg.errs)
            await ctx.close()
        await section("s6", _s6)
        await b.close()
    mock.stop() if hasattr(mock, "stop") else None
    n = len(res); f = sum(1 for r in res if not r[2]); print(f"{n} checks, {n-f} pass, {f} fail")
if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(1 if any(not r[2] for r in res) else 0)
