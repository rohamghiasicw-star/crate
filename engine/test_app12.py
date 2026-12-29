"""APP 1.2 (Mon 28 Dec 2026): what the page does with the three things the 1.2 iPhone app adds. Offline page + mock engine; nothing reaches live.
  the tracking question  the app is told {type:'onb_done'} once, only after the first run is closed and Home is free; never over the paywall
  a failed purchase      the App Store's code is counted (pw_why_<code>), its words never leave the phone; 1.1 (no code) counts what it did
  Redeem a code          the Profile row, only in an app that can open Apple's sheet and only without Plus
PW_BROWSER=chrome /usr/bin/python3 test_app12.py; APP12_SHOTS=folder keeps a picture"""
import asyncio, json, os, re
import test_promise_ledger as LG
import test_paywall_live1219 as L
bad = n = 0
SHOTS = os.environ.get("APP12_SHOTS", "")
HTML = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "crate.html"), encoding="utf-8").read()
# the 1.2 app: L.STORE's stand-in, plus the redeem and att marks, the page's posts kept, and answers with a code
V12 = r"""(function(){var N=window.ADDIFY_NATIVE,H=window.webkit.messageHandlers,S=H.addifyStore,o=S.postMessage,C=window.__pwm||{};
 N.version=C.v||'1.2'; if(!C.old){N.redeem=1; N.att=C.att==null?1:C.att;} window.__posts=[]; H.addify.postMessage=function(m){window.__posts.push(m);};
 S.postMessage=function(m){if(m.op==='buy'&&C.why){window.__calls.push('buy'); return Promise.resolve({pro:false,error:C.err||'failed',code:C.why,words:C.words||''});}
  if(m.op==='redeem'){window.__calls.push('redeem'); if(C.redeem==='pro') C.pro=true; return Promise.resolve(C.redeem==='failed'?{pro:false,error:'failed',code:'net1009',words:'x'}:{pro:!!C.pro,error:''});} return o(m);};})();"""
DONE = "()=>window.__posts.filter(function(m){return m&&m.type==='onb_done';}).length"


def check(name, ok, got=""):
    global bad, n
    n += 1; bad += 0 if ok else 1
    print("PASS" if ok else "FAIL", name, "" if ok else str(got)[:500], flush=True)


async def main():
    from playwright.async_api import async_playwright
    mock = LG.Mock(HTML); origin = mock.start()
    async with async_playwright() as p:
        b = await p.chromium.launch(channel=os.environ.get("PW_BROWSER") or None, headless=True)

        async def phone(pwm=None, seen=True, flags=None):
            ctx = await b.new_context(viewport={"width": 393, "height": 852}, device_scale_factor=2, has_touch=True, color_scheme="dark", user_agent=L.UA)
            await ctx.add_init_script("window.__pwm=" + json.dumps(pwm or {}) + ";" + L.STORE % {"P": "ios", "M": L.MONTHLY, "Y": L.YEARLY} + V12 + L.INSET % (54, 34) + ("try{" + L.SEEN + "}catch(e){}" if seen else ""))
            ctx.reqs = []; ctx.on("request", lambda r: ctx.reqs.append(r.url + " " + (r.post_data or "")))

            async def outside(route):
                return await (route.continue_() if route.request.url.startswith(origin) else route.fulfill(status=404, body=""))
            await ctx.route("**/*", outside)
            await ctx.route("**/onb/flags*", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(flags or {"tryit": True, "onb_pw": True})))
            pg = await ctx.new_page(); pg.errs = []; pg.alerts = []; pg.on("pageerror", lambda e: pg.errs.append(str(e)[:200]))

            async def dlg(d):
                pg.alerts.append(d.message); await d.accept()
            pg.on("dialog", dlg)
            await pg.goto(origin + "/?engine=" + origin, wait_until="load"); await pg.wait_for_timeout(1800); return ctx, pg

        def evs(ctx): return [re.split("[& ]", u.split("e=")[1])[0] for u in ctx.reqs if "/ev?" in u]

        # 1. the tracking question
        ctx, pg = await phone(seen=False); await pg.wait_for_timeout(4000)
        check("first open: 6 seconds in, onboarding up, the app isn't told", await pg.evaluate("onbOpen()") and await pg.evaluate(DONE) == 0)
        await pg.evaluate("()=>{onbDone(); nav('idle'); openPaywall(true);}"); await pg.wait_for_timeout(4000)
        check("a paywall right after it: still not told", await pg.evaluate("()=>!document.getElementById('paywall').hidden") and await pg.evaluate(DONE) == 0)
        await pg.evaluate("()=>{PIN_DUE=false; closePaywall();}"); await pg.wait_for_timeout(4500)
        check("the paywall closed and Home free: told", await pg.evaluate(DONE) == 1, await pg.evaluate("()=>[window.__posts,document.getElementById('app').getAttribute('data-state'),onbOpen(),PIN_DUE]"))
        await pg.wait_for_timeout(4000); check("told once only, no page errors", await pg.evaluate(DONE) == 1 and not pg.errs, pg.errs); await ctx.close()
        ctx, pg = await phone(); await pg.wait_for_timeout(2500)
        check("a phone past the first run: told on Home", await pg.evaluate(DONE) == 1); await ctx.close()
        ctx, pg = await phone(); await pg.evaluate("()=>openPaywall(true)"); await pg.wait_for_timeout(300); k = await pg.evaluate(DONE); await pg.wait_for_timeout(4000)
        check("a paywall opened at once: nothing more while it is up", await pg.evaluate(DONE) == k, k); await ctx.close()
        for name, pwm in (("already answered (att 0)", {"att": 0}), ("the 1.1 app", {"old": 1, "v": "1.1"})):
            ctx, pg = await phone(pwm); await pg.wait_for_timeout(4000); check("%s: never told" % name, await pg.evaluate(DONE) == 0); await ctx.close()

        # 2. why a purchase failed
        async def buy(pwm):
            ctx, pg = await phone(pwm); await pg.evaluate("()=>openPaywall()"); await pg.wait_for_selector("#pwgo:not([disabled])"); await pg.wait_for_timeout(300)
            await pg.click("#pwgo"); await pg.wait_for_timeout(700); e = [x for x in evs(ctx) if x.startswith(("pw_fail", "pw_why", "pw_cancel"))]
            m = await pg.evaluate("()=>[(document.getElementById('pwm')||{}).textContent,STORE_WHY]"); r = [u for u in ctx.reqs if "Secret" in u]; errs = pg.errs; await ctx.close(); return e, m, r, errs
        e, m, r, errs = await buy({"why": "asd500_srv3532", "words": "Secret sentence"})
        check("failed with a code: pw_fail and pw_why, the same line on screen", e == ["pw_fail_monthly", "pw_why_asd500_srv3532"] and m[0] == "The purchase did not go through. Try again.", [e, m])
        check("Apple's words stay on the phone", m[1] == {"code": "asd500_srv3532", "words": "Secret sentence"} and not r and not errs, [m, r, errs])
        e, m, r, errs = await buy({"why": "A Very/long CODE that never ends 123"})
        check("any code fits the engine's rule", len(e) == 2 and re.fullmatch(r"[a-z0-9_]{1,24}", e[1]), e)
        check("closed by the person: cancel only", (await buy({"why": "", "buy": "cancelled"}))[0] == ["pw_cancel_monthly"])
        check("the 1.1 app: pw_fail only, as before", (await buy({"old": 1, "v": "1.1", "buy": "failed"}))[0] == ["pw_fail_monthly"])

        # 3. Redeem a code
        ROW = "()=>{var r=document.getElementById('pfredeem');return r?r.textContent:null;}"
        async def prof(pwm):
            ctx, pg = await phone(pwm); await pg.evaluate("()=>nav('profile')"); await pg.wait_for_timeout(500); return ctx, pg
        ctx, pg = await prof({"redeem": "pro"}); t = await pg.evaluate(ROW)
        if SHOTS: await pg.screenshot(path=os.path.join(SHOTS, "profile-redeem-row.png"))
        await pg.click("#pfredeem"); await pg.wait_for_timeout(900)
        check("the row opens Apple's sheet, and Plus shows after it", t == "Redeem a code" and "redeem" in await pg.evaluate("window.__calls") and await pg.evaluate("PRO") is True and await pg.evaluate(ROW) is None and "rc_open" in evs(ctx) and not pg.errs, [t, evs(ctx), pg.errs]); await ctx.close()
        ctx, pg = await prof({"redeem": "failed"}); await pg.click("#pfredeem"); await pg.wait_for_timeout(500)
        check("the sheet can't open: said so, counted", pg.alerts == ["Couldn’t reach the App Store. Try again."] and [x for x in evs(ctx) if x[:3] == "rc_" or x[:6] == "pw_why"] == ["rc_open", "rc_fail", "pw_why_net1009"], [pg.alerts, evs(ctx)]); await ctx.close()
        for name, pwm in (("with Plus", {"pro": True}), ("the 1.1 app", {"old": 1, "v": "1.1"})):
            ctx, pg = await prof(pwm); check("%s: no row" % name, await pg.evaluate(ROW) is None and not pg.errs, pg.errs); await ctx.close()
        await b.close()
    print("%d checks, %d fail" % (n, bad)); raise SystemExit(1 if bad else 0)

if __name__ == "__main__": asyncio.run(main())
