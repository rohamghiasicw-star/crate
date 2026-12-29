"""ONBOARDING PAYWALL OFF 1222: with the server's onb_pw false, "Try it on a reel" goes straight to the Instagram / TikTok
slide and "Start scanning" to Home; with it true or missing the step still shows. FREE SCANS 1222: a phone part way through
4 keeps 4, a fresh one gets 3 and the 3rd scan is the locked one's turn (lockDue).
Usage: PW_BROWSER=chrome /usr/bin/python3 test_onb_nopaywall1222.py"""
import asyncio, json, os, sys
import test_paywall_live1219 as T
async def main():
    from playwright.async_api import async_playwright
    mock = T.LG.Mock(T.HTML); origin = mock.start()
    async with async_playwright() as p:
        b = await (p.chromium.launch(channel="chrome", headless=True) if os.environ.get("PW_BROWSER") == "chrome" else p.webkit.launch(headless=True))
        async def fresh(flags, store="", own=False):
            ctx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, has_touch=True, color_scheme="dark", user_agent=T.UA)
            await ctx.add_init_script("window.__pwm=" + json.dumps({"pro": False}) + ";" + (T.STORE % {"P": "ios", "M": T.MONTHLY, "Y": T.YEARLY}) + T.INSET % (47, 34) + "try{" + store + "}catch(e){}")
            ctx.reqs = []; ctx.on("request", lambda r: ctx.reqs.append(r.url))
            async def outside(route):
                if route.request.url.startswith(origin): return await route.continue_()
                return await route.fulfill(status=404, body="")
            await ctx.route("**/*", outside)
            await ctx.route("**/onb/flags*", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(flags)))
            pg = await ctx.new_page(); pg.errs = []; pg.on("pageerror", lambda e: pg.errs.append(str(e)[:200]))
            await pg.goto(origin + "/?engine=" + origin, wait_until="load"); await pg.wait_for_timeout(1800)
            return ctx, pg
        off = {"tryit": True, "free_scans": 3, "onb_pw": False}
        ctx, pg = await fresh(off); s0 = await pg.evaluate(T.ONB)
        await pg.click("#ob-next"); await pg.wait_for_timeout(650); s1 = await pg.evaluate(T.ONB)
        await pg.click("#ob-try"); await pg.wait_for_timeout(800); s2 = await pg.evaluate(T.ONB)
        await pg.screenshot(path=os.path.join(T.OUT, "onb-nopaywall-tryit.png"))
        T.check("N1", "off: three dots, and Try it goes straight to the Instagram / TikTok slide", s0["dots"] == "*oo" and s1["dots"] == "o*o" and
                s2["h"] == "Let's try it on a reel" and s2["dots"] == "oo*" and s2["btns"] == ["Instagram", "TikTok", "Not now"], [s0["dots"], s1["dots"], s2])
        T.check("N2", "off: no paywall event is sent", "onb_try" in T.evs(ctx) and not T.pwevs(ctx), T.evs(ctx))
        T.check("N3", "off: a fresh phone has 3 free scans, no page errors", await pg.evaluate("()=>FREE_SCANS") == 3 and not pg.errs, pg.errs)
        lk = await pg.evaluate("()=>{var o=[]; [0,1,2].forEach(function(n){localStorage.setItem(scanKey(),String(n)); o.push(lockDue());}); return o;}")
        T.check("N4", "3 free: only the 3rd scan is due the lock", lk == [False, False, True], lk); await ctx.close()
        ctx, pg = await fresh(off); await pg.click("#ob-next"); await pg.wait_for_timeout(650); await pg.click("#ob-go"); await pg.wait_for_timeout(800)
        s = await pg.evaluate(T.ONB); T.check("N5", "off: Start scanning lands on Home, onboarding done", not s["open"] and s["onboarded"] == "1", s); await ctx.close()
        for f in ({"tryit": True, "free_scans": 3}, {"tryit": True, "free_scans": 3, "onb_pw": True}):
            ctx, pg = await fresh(f); await pg.click("#ob-next"); await pg.wait_for_timeout(650); await pg.click("#ob-try"); await pg.wait_for_timeout(800)
            s = await pg.evaluate(T.PW, "onb"); T.check("N6", "on or missing (%s): the step still shows" % f.get("onb_pw"), s["open"], s["open"]); await ctx.close()
        for used, want in ((0, 3), (2, 4), (3, 4)):
            ctx, pg = await fresh(off, T.SEEN + "localStorage.setItem('addify-free-n','4');localStorage.setItem('addify-scans-life','%d');" % used)
            n = await pg.evaluate("()=>[FREE_SCANS,scansUsed()]"); T.check("N7", "told 4, %d used: keeps %d" % (used, want), n == [want, used], n); await ctx.close()
        await b.close()
if __name__ == "__main__":
    asyncio.run(main()); f = sum(1 for r in T.res if not r[2]); print(len(T.res), "checks", f, "fail", T.OUT); sys.exit(1 if f else 0)
