"""ONBOARDING EXAMPLES 1222: slide 1's three reels. A tap opens the reel, Share, Share to..., Addify, then the saved answer
plays back with no scan used and no engine call but /ev. Offline page + mock engine. PW_BROWSER=chrome /usr/bin/python3 test_onb_examples1222.py"""
import asyncio, json, os, sys
os.environ.setdefault("PWLIVE_SHOTS", os.path.join(os.environ.get("TMPDIR", "/tmp"), "onbex-shots"))
import onbflags as F
import test_paywall_live1219 as T

F.reload({"CRATE_ONB_TRYIT": "all", "CRATE_ONB_EXAMPLES": "1", "CRATE_ONB_PAYWALL": "0"})
bad = 0


def check(name, ok, got=""):
    global bad
    bad += 0 if ok else 1
    print("PASS" if ok else "FAIL", name, "" if ok else str(got)[:300], flush=True)


async def walk(b, origin, i, size):
    ctx = await b.new_context(viewport=dict(zip(("width", "height"), size)), has_touch=True, color_scheme="dark", user_agent=T.UA)
    await ctx.add_init_script("window.__pwm=" + json.dumps({"pro": False}) + ";" + (T.STORE % {"P": "ios", "M": T.MONTHLY, "Y": T.YEARLY}) + T.INSET % (47, 34))
    reqs, evs, errs = [], [], []

    async def r(route):
        u = route.request.url
        if not u.startswith(origin):
            return await route.fulfill(status=404, body="")
        p = u[len(origin):]
        reqs.append(p.split("?")[0]); evs.append(p.split("e=")[1]) if p.startswith("/ev?") else None
        if p.startswith("/onb/ex/"):
            c, h, body = F.clip(p, route.request.headers.get("range")); return await route.fulfill(status=c, headers=dict(h), body=body)
        if p.startswith("/onb/flags"):
            return await route.fulfill(status=200, content_type="application/json", body=json.dumps(F.flags(None, ex="ex=1" in p)))
        return await route.continue_()
    await ctx.route("**/*", r)
    pg = await ctx.new_page(); pg.on("pageerror", lambda e: errs.append(str(e)[:200])); pg.set_default_timeout(12000)
    await pg.goto(origin + "/?engine=" + origin, wait_until="load"); await pg.wait_for_selector("#ob-ex%d" % i); await pg.wait_for_timeout(500)
    n, tag = len(reqs), "reel %d %dx%d: " % ((i,) + size)
    await pg.click("#ob-ex%d" % i); await pg.wait_for_timeout(500); await pg.click("#exback"); await pg.wait_for_timeout(200)
    check(tag + "back closes the reel, slide 1 is still there", await pg.evaluate("()=>!document.getElementById('exview')&&!!document.getElementById('ob-ex0')"))
    await pg.click("#ob-ex%d" % i); await pg.wait_for_timeout(1200)
    v = await pg.evaluate("()=>{var v=document.querySelector('#exview video');return [v.currentTime>0,v.paused,v.videoWidth]}")
    check(tag + "the reel plays", v[0] and not v[1] and v[2] > 0, v)
    for sel in ("#exshare", "#exshareto", "#exaddify"):
        bx = await pg.evaluate("s=>{var r=document.querySelector(s).getBoundingClientRect(),c=[].map.call(document.querySelectorAll(s+' .excoach'),x=>x.getBoundingClientRect())[0];return [r.left,r.top,r.right,r.bottom,c.left,c.top,c.right,c.bottom]}", sel)
        check(tag + sel + " and its label are on the screen", min(bx) >= 0 and max(bx[2], bx[6]) <= size[0] and max(bx[3], bx[7]) <= size[1], bx)
        if sel == "#exaddify":        # what is on top at the first frame after the reel goes away
            await pg.evaluate("""()=>{var t=setInterval(()=>{if(document.getElementById('exview')) return; clearInterval(t);
              window.__top=document.elementsFromPoint(innerWidth/2,innerHeight*.42).map(e=>(e.id||'')+'.'+(e.className.baseVal??e.className)).join(' > ');},8)}""")
        await pg.click(sel); await pg.wait_for_timeout(600)
    top = await pg.evaluate("()=>window.__top")
    check(tag + "Home never shows between Addify and the scan", "s-scan" in (top or "") or "s-match" in (top or ""), top)
    await pg.wait_for_selector("#demogo")
    await pg.wait_for_timeout(300)
    check(tag + "the exact edit's name is on the result", F.EX[i]["res"]["exact"]["title"][:12].lower() in (await pg.inner_text("#result")).lower(), F.EX[i]["res"]["exact"]["title"])
    used = await pg.evaluate("()=>localStorage.getItem(scanKey())")
    check(tag + "no free scan used", used in (None, "0"), used)
    extra = {p for p in reqs[n:] if not p.startswith("/onb/ex/")} - {"/ev", "/icon.svg", "/apple-touch-icon.png"}
    check(tag + "no engine call but /ev and the clip", not extra, extra)
    check(tag + "steps counted", [e for e in evs if e.startswith("onb_ex") or e == "onb_try_scan"] == ["onb_ex_open", "onb_ex_open", "onb_ex_share", "onb_ex_shareto", "onb_try_scan"], evs)
    await pg.click("#demogo"); await pg.wait_for_timeout(900)
    check(tag + "Try my own reel opens the share steps", await pg.locator(".obv6").count() == 1)
    check(tag + "no page errors", not errs, errs)
    await ctx.close()


async def replay(b, origin):
    """An owner past onboarding (booted without the reels) taps Replay onboarding: slide 1 has the three reels."""
    ctx = await b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, color_scheme="dark", user_agent=T.UA)
    await ctx.add_init_script("if(!sessionStorage.t){sessionStorage.t=1;localStorage.setItem('addify-onboarded','1');localStorage.setItem('addify-own','1');}window.__pwm=" + json.dumps({"pro": False}) + ";" + (T.STORE % {"P": "ios", "M": T.MONTHLY, "Y": T.YEARLY}) + T.INSET % (47, 34))
    asked = []

    async def flags(route):
        ex = "ex=1" in route.request.url; asked.append(ex)
        await route.fulfill(status=200, content_type="application/json", body=json.dumps(F.flags(None, ex=ex)))
    await ctx.route("**/onb/flags*", flags)
    pg = await ctx.new_page(); await pg.goto(origin + "/?engine=" + origin, wait_until="load"); await pg.wait_for_timeout(1500)
    check("replay: a phone past onboarding boots without the reels", asked and not any(asked), asked)
    await pg.evaluate("()=>onbReplayAll()")
    try:
        await pg.wait_for_selector("#ob-ex2", timeout=4000); ok = True
    except Exception:
        ok = False
    check("replay: Replay onboarding shows the three reels", ok, asked)
    await ctx.close()


async def android_back(b, origin):
    """Android's back button inside the reel: one sheet back, then slide 1, and only then out of the app."""
    ctx = await b.new_context(viewport={"width": 411, "height": 860}, has_touch=True, color_scheme="dark", user_agent=T.UA)
    await ctx.add_init_script("window.ADDIFY_NATIVE={platform:'android'};window.__pwm=" + json.dumps({"pro": False}) + ";" + (T.STORE % {"P": "android", "M": T.MONTHLY, "Y": T.YEARLY}) + T.INSET % (47, 34))

    async def r(route):
        p = route.request.url[len(origin):]
        if p.startswith("/onb/ex/"):
            c, h, body = F.clip(p, route.request.headers.get("range")); return await route.fulfill(status=c, headers=dict(h), body=body)
        await route.fulfill(status=200, content_type="application/json", body=json.dumps(F.flags(None, ex="ex=1" in p)))
    await ctx.route("**/onb/**", r)
    pg = await ctx.new_page(); await pg.goto(origin + "/?engine=" + origin, wait_until="load"); await pg.wait_for_selector("#ob-ex1"); await pg.wait_for_timeout(500)
    check("android: the page knows it is Android", await pg.evaluate("()=>PLAY"))
    n0 = await pg.evaluate("()=>history.length")
    st = "()=>{var v=document.getElementById('exview');return v?v.getAttribute('data-s'):'slide1:'+!!document.getElementById('ob-ex1')}"
    back = "()=>history.back()"
    await pg.click("#ob-ex1"); await pg.wait_for_timeout(300); await pg.click("#exshare"); await pg.wait_for_timeout(500); await pg.click("#exshareto"); await pg.wait_for_timeout(500)
    seen = [await pg.evaluate(st)]
    for _ in range(3):
        await pg.evaluate(back); await pg.wait_for_timeout(400); seen.append(await pg.evaluate(st))
    check("android: back goes sheet 2, sheet 1, reel, slide 1", seen == ["2", "1", "0", "slide1:true"], seen)
    await pg.click("#ob-ex1"); await pg.wait_for_timeout(300); await pg.click("#exback"); await pg.wait_for_timeout(300)
    check("android: the arrow leaves no spare history entry", await pg.evaluate("()=>!(history.state&&history.state.ex)"), await pg.evaluate("()=>history.state"))
    await pg.click("#ob-ex1"); await pg.wait_for_timeout(300)
    for sel in ("#exshare", "#exshareto", "#exaddify"):
        await pg.click(sel); await pg.wait_for_timeout(600)
    await pg.wait_for_selector("#demogo", timeout=12000)
    check("android: the run still ends on the exact edit, no spare entry", await pg.evaluate("()=>!document.getElementById('exview')&&!(history.state&&history.state.ex)"))
    await ctx.close()


async def main():
    from playwright.async_api import async_playwright
    origin = T.LG.Mock(T.HTML).start()
    async with async_playwright() as p:
        b = await p.chromium.launch(channel=os.environ.get("PW_BROWSER") or None, headless=True, args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
        await asyncio.gather(walk(b, origin, 0, (390, 844)), walk(b, origin, 1, (375, 667)), walk(b, origin, 2, (430, 932)), replay(b, origin), android_back(b, origin))
        await b.close()
    print("%d failed" % bad); sys.exit(1 if bad else 0)

if __name__ == "__main__":
    asyncio.run(main())
