"""PULSE 1229 (Konnor: "pulsing on the lines around the scan on home page but scan doesn't pulse, just the lines"). Home's three thin rings leave the
scan button's edge one after the other and are gone before the words under it; the button, the wave and SCAN never move. Held under a sheet, the first run
and the background, gone with Home, the two still lines with reduced motion. Laid out against the page it was built on (4b4ae39, read from git): not one
box moves. Offline page and mock engine, nothing reaches live.
PULSE_SHOTS=<folder> also writes pulse.jpg (12 frames over 3 s) and a picture per phone.
Usage: PW_BROWSER=chrome /usr/bin/python3 test_pulse1229.py [crate.html]"""
import asyncio, io, json, os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_promise_ledger as LG
import test_paywall_live1219 as T
HTML = open(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "crate.html"), encoding="utf-8").read()
OLD = subprocess.run(["git", "-C", HERE, "show", "4b4ae39:engine/crate.html"], capture_output=True).stdout.decode("utf-8")
SHOTS = os.environ.get("PULSE_SHOTS", "")
PHONES = [("ios", 320, 568, 20, 0), ("ios", 375, 667, 20, 0), ("ios", 393, 852, 59, 34), ("ios", 440, 956, 62, 34), ("android", 360, 800, 24, 0)]
bad = n = 0


def check(name, ok, got=""):
    global bad, n
    n += 1; bad += 0 if ok else 1
    print("PASS" if ok else "FAIL", name, "" if ok else json.dumps(got, default=str)[:700], flush=True)


# every box of Home, whether anything scrolls, and what is under a tap just outside the button
LAYOUT = r"""()=>{var q=function(s){var e=document.querySelector(s); if(!e) return null; var r=e.getBoundingClientRect(); return [r.x,r.y,r.width,r.height].map(function(v){return Math.round(v*100)/100;});};
 var o={}; ['#s-home','#s-home .hd','#scanpill','#s-home .mid','#s-home .orbwrap','#go','#orbmark','#s-home .scanword','#s-home .tap','#s-home .tap b','#s-home .tap span','#hometry','#form','#url','#pastebtn','#tabbar'].forEach(function(s){o[s]=q(s);});
 var d=document.scrollingElement, a=document.getElementById('app'), h=document.getElementById('s-home'), m=document.querySelector('#s-home .mid');
 o.scroll=[d,a,h,m].map(function(e){return [e.scrollWidth,e.scrollHeight,e.clientWidth,e.clientHeight];}); return o;}"""
# the three rings: where each is now, how clear, whether it runs
RINGS = r"""()=>{var g=document.getElementById('go').getBoundingClientRect(), cs=getComputedStyle;
 return {rings:[].map.call(document.querySelectorAll('#s-home .rg'),function(e){var r=e.getBoundingClientRect(), a=e.getAnimations()[0], c=cs(e);
   return {d:r.width/g.width, dx:Math.abs(r.x+r.width/2-g.x-g.width/2), dy:Math.abs(r.y+r.height/2-g.y-g.height/2), top:r.top, bottom:r.bottom, left:r.left, right:r.right, o:+c.opacity,
     play:a?a.playState:'none', t:a?a.currentTime:null, blur:c.filter+c.boxShadow, bg:c.backgroundColor, pe:c.pointerEvents};}),
  still:[cs(document.querySelector('#s-home .orbwrap'),'::before').opacity,cs(document.querySelector('#s-home .orbwrap'),'::after').opacity],
  go:[g.x,g.y,g.width,g.height], tap:document.querySelector('#s-home .tap b').getBoundingClientRect().top, hd:document.querySelector('#s-home .hd').getBoundingClientRect().bottom,
  away:document.documentElement.classList.contains('away'), W:innerWidth}}"""
SEEK = "t=>document.querySelectorAll('#s-home .rg').forEach(function(e,i){var a=e.getAnimations()[0]; a.pause(); a.currentTime=t;})"


async def fresh(b, origin, ph, scheme="dark", reduced=False, first=False, pro=False, tryit=False):
    plat, w, h, st, sb = ph
    ctx = await b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, has_touch=True, color_scheme=scheme, reduced_motion="reduce" if reduced else "no-preference", user_agent=T.UA)
    seen = {"addify-pin-shown": "1", "addify-free-checked": "1"}
    if not first: seen.update({"addify-ob-v": "9", "addify-onb": "1"})
    nat = T.STORE if plat == "ios" else "window.ADDIFY_NATIVE={platform:'android'};" + T.STORE
    await ctx.add_init_script("window.__pwm=" + json.dumps({"pro": pro}) + ";" + (nat % {"P": plat, "M": T.MONTHLY, "Y": T.YEARLY}) + (T.INSET % (st, sb)) + ("" if first else LG.INIT) +
                              "try{" + "".join("localStorage.setItem('%s','%s');" % kv for kv in seen.items()) + "}catch(e){}")

    async def r(route):
        u = route.request.url
        if u.startswith(origin):
            if "/onb/flags" in u: return await route.fulfill(status=200, content_type="application/json", body=json.dumps({"tryit": True, "free_scans": 3, "short": tryit}))
            return await route.continue_()
        return await route.fulfill(status=404, body="")
    await ctx.route("**/*", r)
    pg = await ctx.new_page(); pg.errs = []; pg.on("pageerror", lambda e: pg.errs.append(str(e)[:200])); pg.set_default_timeout(12000)
    await pg.goto(origin + "/?engine=" + origin, wait_until="load")
    if not first: await pg.wait_for_function("()=>document.getElementById('splash').hidden&&!document.documentElement.classList.contains('lx-in')")
    await pg.wait_for_timeout(400)
    return ctx, pg


async def main():
    from playwright.async_api import async_playwright
    new, old = LG.Mock(HTML), LG.Mock(OLD); N, O = new.start(), old.start()
    async with async_playwright() as p:
        b = await p.chromium.launch(channel="chrome" if os.environ.get("PW_BROWSER", "chrome") == "chrome" else None, headless=True)
        for ph in PHONES:
            for scheme in ("dark", "light"):
                for tryit in (False, True):
                    who = "%s %dx%d %s%s" % (ph[0], ph[1], ph[2], scheme, " with the two app buttons" if tryit else "")
                    c0, p0 = await fresh(b, O, ph, scheme, tryit=tryit); a = await p0.evaluate(LAYOUT); await c0.close()
                    c1, p1 = await fresh(b, N, ph, scheme, tryit=tryit); z = await p1.evaluate(LAYOUT)
                    check(who + ": every box of Home where it was, nothing scrolls that didn't", a == z and bool(z["#hometry"]) == (tryit and ph[0] == "ios"), {k: [a[k], z[k]] for k in a if a[k] != z[k]})
                    s = await p1.evaluate(RINGS)
                    check(who + ": three rings run, the still lines have given way", [r["play"] for r in s["rings"]] == ["running"] * 3 and s["still"] == ["0", "0"], s)
                    out = []
                    for t in range(0, 2700, 90):
                        await p1.evaluate(SEEK, t); s = await p1.evaluate(RINGS)
                        out += [dict(r, at=t, tap=s["tap"], hd=s["hd"], W=s["W"]) for r in s["rings"][:1]]
                    seen_ = [r for r in out if r["o"] > .02]
                    d = [r["d"] for r in out]
                    check(who + ": a ring leaves the button's edge and only grows, to one and a half of it", d[0] < 1 and abs(max(d) - 1.5) < .03 and d == sorted(d), d)
                    check(who + ": centred on the button all the way", max(max(r["dx"], r["dy"]) for r in out) < .6, out[:2])
                    check(who + ": in sight only inside the screen, clear of the words under it and the bar above", all(r["left"] >= 0 and r["right"] <= r["W"] and r["bottom"] <= r["tap"] and r["top"] >= r["hd"] for r in seen_),
                          [r for r in seen_ if not (r["left"] >= 0 and r["right"] <= r["W"] and r["bottom"] <= r["tap"] and r["top"] >= r["hd"])][:2])
                    check(who + ": fades out, never above .6, no blur, shadow or fill, no taps", out[0]["o"] == 0 and max(r["o"] for r in out) <= .6 and out[-1]["o"] < .08 and all(r["blur"] == "nonenone" and r["bg"] == "rgba(0, 0, 0, 0)" and r["pe"] == "none" for r in out), out[-1])
                    if SHOTS and scheme == "dark" and not tryit:
                        await p1.evaluate("()=>document.querySelectorAll('#s-home .rg').forEach(function(e,i){e.getAnimations()[0].currentTime=300+900*i;})")
                        await p1.screenshot(path=os.path.join(SHOTS, "pulse-home-%s-%dx%d.png" % ph[:3]))
                    check(who + ": no page errors", not p1.errs, p1.errs); await c1.close()

        ph = PHONES[2]
        # ---- the clock: 2.7 s a round, a third of a round apart; the button's own pixels never change
        c, pg = await fresh(b, N, ph); s = await pg.evaluate(RINGS); t = [r["t"] % 2700 for r in s["rings"]]
        tm = await pg.evaluate("()=>[].map.call(document.querySelectorAll('#s-home .rg'),function(e){var k=e.getAnimations()[0], g=k.effect.getComputedTiming(), p={}; k.effect.getKeyframes().forEach(function(f){Object.keys(f).forEach(function(x){p[x]=1;});}); return [g.duration,g.delay,g.iterations===Infinity,Object.keys(p).sort().join()];})")
        check("2.7 s a round, one after the other, transform and opacity only", tm == [[2700, -d, True, "composite,computedOffset,easing,offset,opacity,transform"] for d in (0, 900, 1800)], tm)
        from PIL import Image, ImageChops
        g = s["go"]; r = g[2] / 2 - 2; clip = {"x": g[0] + g[2] / 2 - r * .7, "y": g[1] + g[3] / 2 - r * .7, "width": r * 1.4, "height": r * 1.4}; fr = []
        for i in range(12):
            fr.append(Image.open(io.BytesIO(await pg.screenshot(clip=clip))).convert("RGB")); await pg.wait_for_timeout(180)
        diff = [max(x[1] for x in ImageChops.difference(fr[0], f).getextrema()) for f in fr[1:]]
        check("the button, the wave and SCAN: the same pixels in 12 pictures while the rings run", max(diff) == 0, diff)
        s2 = await pg.evaluate(RINGS); check("the button's box hasn't moved", s2["go"] == s["go"], [s["go"], s2["go"]])
        if SHOTS:
            fr = []; w = 330; x0 = g[0] + g[2] / 2 - w / 2; y0 = g[1] + g[3] / 2 - 160
            for i in range(12):
                await pg.evaluate("t=>document.querySelectorAll('#s-home .rg').forEach(function(e,i){var a=e.getAnimations()[0]; a.pause(); a.currentTime=t+900*i;})", i * 250)
                fr.append(Image.open(io.BytesIO(await pg.screenshot(clip={"x": x0, "y": y0, "width": w, "height": 400}))).convert("RGB"))
            W, H = fr[0].size; sheet = Image.new("RGB", (W * 6, H * 2))
            for i, f in enumerate(fr): sheet.paste(f, (W * (i % 6), H * (i // 6)))
            sheet.save(os.path.join(SHOTS, "pulse.jpg"), quality=90)
        await c.close()

        # ---- when it holds and when it stops
        c, pg = await fresh(b, N, ph); play = lambda q=pg: q.evaluate("()=>[].map.call(document.querySelectorAll('#s-home .rg'),function(e){var a=e.getAnimations()[0]; return a?a.playState:'none';}).join()")
        run, held, gone = "running,running,running", "paused,paused,paused", "none,none,none"
        for scr in ("search", "library", "profile"):
            await pg.click('#tabbar [data-tab="%s"]' % scr); await pg.wait_for_timeout(120); check("on the %s tab there is no pulse at all" % scr, await play() == gone, await play())
        await pg.click('#tabbar [data-tab="idle"]'); await pg.wait_for_timeout(120); check("back on Home it runs", await play() == run, await play())
        await pg.evaluate("()=>openPaywall()"); await pg.wait_for_timeout(700); t0 = (await pg.evaluate(RINGS))["rings"][0]["t"]; await pg.wait_for_timeout(300); t1 = (await pg.evaluate(RINGS))["rings"][0]["t"]
        check("under the paywall it holds still", await play() == held and t0 == t1, [await play(), t0, t1])
        await pg.click("#pwx"); await pg.wait_for_timeout(700); check("the paywall closed: it runs on", await play() == run, await play())
        await pg.evaluate("()=>{document.getElementById('player').hidden=false;}"); await pg.wait_for_timeout(80); check("under the player it holds", await play() == held, await play())
        await pg.evaluate("()=>{document.getElementById('player').hidden=true;}"); await pg.wait_for_timeout(80); check("and runs again after", await play() == run, await play())
        await pg.evaluate("()=>{var u=document.createElement('div'); u.id='updsheet'; document.body.appendChild(u);}"); await pg.wait_for_timeout(80); check("under the update sheet it holds", await play() == held, await play())
        await pg.evaluate("()=>document.getElementById('updsheet').remove()"); await pg.wait_for_timeout(80)
        hide = "h=>{Object.defineProperty(document,'hidden',{configurable:true,get:function(){return h;}}); Object.defineProperty(document,'visibilityState',{configurable:true,get:function(){return h?'hidden':'visible';}}); document.dispatchEvent(new Event('visibilitychange'));}"
        await pg.evaluate(hide, True); await pg.wait_for_timeout(80); check("in the background it holds", await play() == held, await play())
        await pg.evaluate(hide, False); await pg.wait_for_timeout(80); check("and runs again when the app is back", await play() == run, await play())
        await pg.evaluate("()=>setState('scanning')"); check("on the scanning screen Home's rings are gone", await play() == gone, await play())
        await pg.evaluate("()=>setState('idle')"); check("no page errors in any of it", not pg.errs, pg.errs); await c.close()
        c, pg = await fresh(b, N, ph, first=True); await pg.wait_for_function("()=>onbOpen()"); await pg.wait_for_timeout(900); check("under the first run it holds", await play(pg) == held, await play(pg)); await c.close()
        c, pg = await fresh(b, N, ph, reduced=True); s = await pg.evaluate(RINGS)
        check("reduced motion: no rings, the two still lines", [r["play"] for r in s["rings"]] == ["none"] * 3 and all(r["o"] == 0 for r in s["rings"]) and s["still"] == ["1", "1"], s)
        now = await pg.screenshot(); await c.close(); c, pg = await fresh(b, O, ph, reduced=True); was = await pg.screenshot(); await c.close()
        dif = ImageChops.difference(Image.open(io.BytesIO(now)).convert("RGB"), Image.open(io.BytesIO(was)).convert("RGB")).getbbox()
        check("reduced motion: the same picture as before, pixel for pixel", dif is None, dif)
        await b.close()
    print("%d checks, %d failed" % (n, bad)); return 1 if bad else 0
if __name__ == "__main__": sys.exit(asyncio.run(main()))
