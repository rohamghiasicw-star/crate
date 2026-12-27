"""ONB TRIAL 1225 (CRATE_ONB_TRIAL): the trial screen in the short first run. Offline page + mock engine; nothing reaches live.
CRATE_ONB_EX_DIR=... PW_BROWSER=chrome /usr/bin/python3 test_onb_trial1225.py
PAYWALL_D=1 runs it on the new look (PAYWALL D 1226; pwd.json has to be in that folder)."""
import asyncio, os
import test_onb_short1223 as S
T, F, PD = S.T, S.F, S.PD
bad = n = 0


def check(name, ok, got=""):
    global bad, n
    n += 1; bad += 0 if ok else 1
    print("PASS" if ok else "FAIL", name, "" if ok else str(got)[:400], flush=True)


def fl(who=None, **env):
    F.reload(dict(S.BASE, CRATE_ONB_SHORT="1", CRATE_TRIAL_OFFER="all", CRATE_PAYWALL_D="1" if PD.ON else "0", **env)); return F.flags(who), F.flags(who, ex=False)


OFF, ON, SKIP, OWN = fl(), fl(CRATE_ONB_TRIAL="1"), fl(CRATE_ONB_TRIAL="skip"), fl("roham", CRATE_ONB_TRIAL="owners")
USUAL = F.PWD["ex"]["edit"] if PD.ON else "Mashup"   # the example after Skip
NOTRIAL = ("var h=window.webkit.messageHandlers.addifyStore,o=h.postMessage;h.postMessage=function(m){return o(m).then(function(r){"
           "return m&&m.op==='products'?r.map(function(q){delete q.trial;delete q.trialValue;return q;}):r;});};")
SLOW = "var h=window.webkit.messageHandlers.addifyStore,o=h.postMessage;h.postMessage=function(m){return m&&m.op==='products'?new Promise(function(){}):o(m);};"
UP = "()=>{var p=document.getElementById('paywall');return {up:!!p&&!p.hidden,free:!!document.getElementById('pwfree'),mark:localStorage.getItem('addify-trial-offer'),state:document.getElementById('app').getAttribute('data-state'),home:!!document.getElementById('hometry'),onb:!document.getElementById('onb').hidden}}"
sz = (393, 852)


async def demo(b, o, flags, store="", size=sz):
    ctx, pg = await S.fresh(b, o, size, flags=flags, store=store); await S.practise(pg, 1)
    await pg.wait_for_selector("#demoend button"); await pg.wait_for_timeout(500); return ctx, pg


async def end(name, ctx, pg, ok, got):
    check(name, ok and not pg.errs, [got, pg.errs, ctx.evs[-6:]]); await ctx.close()


async def off(b, o):
    ctx, pg = await demo(b, o, OFF); t = await pg.evaluate("()=>[document.querySelectorAll('#demoend [data-try]').length,!!document.getElementById('demogo')]")
    await end("off: the answer still ends on Instagram and TikTok", ctx, pg, t == [2, False], t)
    ctx, pg = await S.fresh(b, o, sz, flags=OFF); await pg.click("#ob-skip"); await pg.wait_for_timeout(500); s = await pg.evaluate(UP)
    await end("off: Skip goes straight Home", ctx, pg, not s["up"] and s["home"], s)


async def free(b, o, sel, size):
    ctx, pg = await demo(b, o, ON, size=size); await pg.click("#demogo"); await pg.wait_for_selector("#pwfree"); await pg.wait_for_timeout(700)
    q = await pg.evaluate("()=>({chk:document.querySelector('#paywall .pwplan[aria-checked=true] .tn').textContent,go:document.getElementById('pwgo').textContent,free:document.getElementById('pwfree').textContent,ed:document.querySelector('#paywall .pwe-edit,#paywall .pwd-edit').textContent.replace(/\\u00a0/g,' '),img:!!document.querySelector('#paywall .pwe-img,#paywall .pwd-pic img'),fit:document.querySelector('.pwes').scrollHeight-document.querySelector('.pwes').clientHeight})")
    check("%s %s: monthly ticked, the trial button, the free button, their own reel, no scrolling" % (sel, size), q["chk"] == "Monthly" and q["go"] == "Start 3-day free trial" and q["free"] == "Start with 3 free scans" and "Levels x Good Time" in q["ed"] and q["img"] and q["fit"] <= 0, q)
    for x in ("#pwfree", "#pwgo", "#pwx"):
        w = await pg.evaluate(S.ON_TOP, x); check("%s %s: %s is on screen and big enough" % (sel, size, x), not w, w)
    await pg.click(sel); await pg.wait_for_timeout(500); s = await pg.evaluate(UP)
    ok = not s["up"] and s["state"] == "idle" and s["home"] and s["mark"] == "1" and ctx.evs.count("onb_pw_open") == 1 and ctx.evs.count("onb_pw_not_now") == 1 and "trial_open" not in ctx.evs and not ctx.out
    check("%s %s: lands on Home, counted once" % (sel, size), ok, [s, ctx.evs])
    await pg.fill("#url", T.LG.CLIP % 6); await pg.click("#gobtn"); await pg.wait_for_function("()=>document.getElementById('app').getAttribute('data-state')==='locked'&&!busy")
    await pg.wait_for_timeout(9500); s = await pg.evaluate(UP); await end("%s %s: no second offer after the first real scan" % (sel, size), ctx, pg, not s["up"] and "trial_open" not in ctx.evs, s)


async def drag(b, o):
    ctx, pg = await demo(b, o, ON); await pg.click("#demogo"); await pg.wait_for_selector("#pwfree"); await pg.evaluate("()=>closePaywall()"); await pg.wait_for_timeout(400)
    s = await pg.evaluate(UP); await end("closed any other way (drag, back): Home too", ctx, pg, not s["up"] and s["state"] == "idle" and ctx.evs.count("onb_pw_not_now") == 1, s)


async def buy(b, o, how):
    ctx, pg = await demo(b, o, ON, store="window.__pwm.buy='%s';" % how); await pg.click("#demogo"); await pg.wait_for_selector("#pwgo:not([disabled])"); await pg.wait_for_timeout(700)
    await pg.click("#pwgo"); await pg.wait_for_timeout(900); s = await pg.evaluate(UP); e = ctx.evs
    if how == "success": ok = not s["up"] and s["state"] == "idle" and "onb_pw_buy" in e and "onb_pw_paid" in e and "pw_buy_monthly" in e and "onb_pw_not_now" not in e
    else: ok = s["up"] and "onb_pw_buy" in e and "pw_cancel_monthly" in e and "onb_pw_paid" not in e
    await end("buy, %s" % how, ctx, pg, ok, [s, e])


async def skip(b, o):
    ctx, pg = await S.fresh(b, o, sz, flags=ON); await pg.wait_for_timeout(300); await pg.click("#ob-skip"); await pg.wait_for_timeout(600); s = await pg.evaluate(UP)
    await end("on, without skip: Skip goes straight Home, the later offer still open", ctx, pg, not s["up"] and s["mark"] is None and s["home"], s)
    for sel, k in (("#ob-skip", None), ("#ob-x", None), ("#exclose", 1)):
        ctx, pg = await S.fresh(b, o, sz, flags=SKIP); await pg.wait_for_timeout(300)
        if k is not None: await S.practise(pg, 1, k)
        await pg.click(sel); await pg.wait_for_timeout(700); s = await pg.evaluate(UP); w = await pg.evaluate("()=>[!!document.getElementById('exview'),(document.querySelector('#paywall .pwe-edit,#paywall .pwd-edit')||{}).textContent]")
        ok = s["up"] and s["free"] and not s["onb"] and not w[0] and USUAL in (w[1] or "") and ctx.evs.count("onb_skip") == 1
        check("skip on: %s opens it, with the usual example" % sel, ok, [s, w, ctx.evs]); await pg.click("#pwfree"); await pg.wait_for_timeout(400); s = await pg.evaluate(UP)
        await end("skip on: %s, then the free button lands on Home" % sel, ctx, pg, not s["up"] and s["home"], s)


async def none(b, o):
    for name, store in (("no trial on this Apple ID", NOTRIAL), ("no prices yet", SLOW), ("Plus on", "window.__pwm.pro=true;"), ("entitlement not in", "window.__pwm.status='never';"), ("already offered", "localStorage.setItem('addify-trial-offer','1');")):
        ctx, pg = await demo(b, o, SKIP, store=store); t = await pg.evaluate("()=>document.querySelectorAll('#demoend [data-try]').length"); s = await pg.evaluate(UP)
        await end("%s: the answer ends on Instagram and TikTok, no trial screen" % name, ctx, pg, t == 2 and not s["up"], [t, s])


async def main():
    from playwright.async_api import async_playwright
    check("off by default, nothing new in the answer", "onb_trial" not in OFF[0] and "onb_trial_skip" not in OFF[0]); check("owners: owner phones only", OWN[0].get("onb_trial") == "owner" and "onb_trial" not in fl(None, CRATE_ONB_TRIAL="owners")[0])
    o = T.LG.Mock(T.HTML).start()
    async with async_playwright() as p:
        b = await p.chromium.launch(channel=os.environ.get("PW_BROWSER") or None, headless=True, args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
        jobs = [off(b, o), free(b, o, "#pwfree", sz), free(b, o, "#pwx", (375, 667)), drag(b, o), buy(b, o, "success"), buy(b, o, "cancelled"), skip(b, o), none(b, o)]
        g = asyncio.Semaphore(3)

        async def one(j):
            async with g:
                try: await j
                except Exception as e: check("ran to the end", False, repr(e))
        await asyncio.gather(*map(one, jobs)); await b.close()
    print("%d checks, %d fail" % (n, bad)); raise SystemExit(1 if bad else 0)

if __name__ == "__main__": asyncio.run(main())
