"""SHORT ONBOARDING 1223 (CRATE_ONB_SHORT): with the switch off the first run is the same, screen for screen and event for event,
as the page it was built on (096863a, read from git). On: slide 1 with an X, Share, Share to..., More, Addify, the answer opening
Instagram or TikTok, and the same two buttons on Home until the first real scan. Offline page + mock engine; nothing reaches live.
Needs the example reels (onb_ex/ next to this file, or CRATE_ONB_EX_DIR). PW_BROWSER=chrome /usr/bin/python3 test_onb_short1223.py"""
import asyncio, hashlib, json, os, subprocess, sys
os.environ.setdefault("PWLIVE_SHOTS", os.path.join(os.environ.get("TMPDIR", "/tmp"), "onbshort-shots"))
import onbflags as F
import test_paywall_live1219 as T
import test_pwd_kit as PD

BASE = {"CRATE_ONB_TRYIT": "all", "CRATE_ONB_EXAMPLES": "1", "CRATE_ONB_PAYWALL": "0", "CRATE_ONB_EX_DIR": os.environ.get("CRATE_ONB_EX_DIR", "")}
F.reload(BASE); OFF, OFF_SEEN = F.flags(None), F.flags(None, ex=False)
F.reload(dict(BASE, CRATE_ONB_SHORT="1")); ON, ON_SEEN = F.flags(None), F.flags(None, ex=False)
IG, TT = "https://www.instagram.com/reels/", "https://www.tiktok.com/foryou"
SIZES = [(375, 667), (393, 852)]
bad = n = 0


def check(name, ok, got=""):
    global bad, n
    n += 1; bad += 0 if ok else 1
    print("PASS" if ok else "FAIL", name, "" if ok else str(got)[:400], flush=True)


def switch():
    f = lambda who, **k: F.flags(who, **k).get("short")
    for v in (None, "", "0", "yes"):
        F.reload(dict(BASE, **({} if v is None else {"CRATE_ONB_SHORT": v})))
        check("switch %r: nobody, and the answer has no new key" % v, f(None) is None and f("roham") is None and F.flags("roham") == OFF)
    F.reload(dict(BASE, CRATE_ONB_SHORT="owners")); check("switch owners: owner phones only", f("roham") is True and f(None) is None and f("roham", ex=False) is True)
    for v in ("1", "all"):
        F.reload(dict(BASE, CRATE_ONB_SHORT=v)); check("switch %s: everyone" % v, f(None) is True)
    F.reload(dict(BASE, CRATE_ONB_SHORT="1", CRATE_ONB_TRYIT="0")); check("without the new flow there is no short one", f(None) is None)
    F.reload(dict(BASE, CRATE_ONB_SHORT="1"))


async def fresh(b, origin, size, on=True, store="", platform="ios", flags=None):
    ctx = await b.new_context(viewport=dict(zip(("width", "height"), size)), device_scale_factor=2, has_touch=True, color_scheme="dark", user_agent=T.UA)
    nat = T.STORE if platform == "ios" else "window.ADDIFY_NATIVE={platform:'android'};" + T.STORE
    await ctx.add_init_script("window.__pwm=" + json.dumps({"pro": False}) + ";" + (nat % {"P": platform, "M": T.MONTHLY, "Y": T.YEARLY}) +
                              (T.INSET % ((20, 0) if size[1] < 700 else (47, 34))) + "if(!sessionStorage.t){sessionStorage.t=1;" + store + "}")
    ctx.evs, ctx.out = [], []
    full, seen = flags or ((ON, ON_SEEN) if on else (OFF, OFF_SEEN))

    async def r(route):
        u = route.request.url
        if not u.startswith(origin):
            if route.request.is_navigation_request():
                ctx.out.append(u); return await route.fulfill(status=204, body="")      # the app opens instead: the page stays where it is
            if PD.pic(u): return await route.fulfill(status=200, content_type="image/png", body=PD.pic(u))   # PAYWALL_D=1 only
            return await route.fulfill(status=404, body="")
        p = u[len(origin):]
        if p.startswith("/ev?"): ctx.evs.append(p.split("e=")[1])
        if p.startswith("/onb/ex/"):
            c, h, body = F.clip(p, route.request.headers.get("range")); return await route.fulfill(status=c, headers=dict(h), body=body)
        if p.startswith("/onb/flags"):
            return await route.fulfill(status=200, content_type="application/json", body=json.dumps(full if "ex=1" in p else seen))
        return await route.continue_()
    await ctx.route("**/*", r)
    pg = await ctx.new_page(); pg.errs = []; pg.on("pageerror", lambda e: pg.errs.append(str(e)[:200])); pg.set_default_timeout(12000)
    await pg.goto(origin + "/?engine=" + origin, wait_until="load"); await pg.wait_for_function("()=>document.getElementById('splash').hidden")
    await pg.wait_for_timeout(500)
    return ctx, pg


ON_TOP = """s=>{var e=document.querySelector(s); if(!e) return 'missing'; var r=e.getBoundingClientRect(), t=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
  if(r.left<0||r.top<0||r.right>innerWidth||r.bottom>innerHeight) return 'off screen '+[r.left,r.top,r.right,r.bottom]; if(Math.min(r.width,r.height)<44) return 'small '+[r.width,r.height];
  if(!(t&&e.contains(t))) return 'covered by '+(t&&t.className); var c=e.querySelector('.excoach'); if(c){var q=c.getBoundingClientRect(); if(q.left<0||q.top<0||q.right>innerWidth||q.bottom>innerHeight) return 'label off screen';} return ''}"""
ST = """()=>{var v=document.getElementById('exview'), o=document.getElementById('onb'); return {s:v?v.getAttribute('data-s'):null, onb:!o.hidden, slide1:!o.hidden&&!!document.getElementById('ob-ex0'),
  state:document.getElementById('app').getAttribute('data-state'), done:localStorage.getItem('addify-onboarded')==='1', home:!!document.getElementById('hometry'), used:localStorage.getItem(scanKey())}}"""
STEPS = [("#exshare", "0"), ("#exshareto", "1"), ("#exmore", "2"), ("#exaddify", "3")]


async def shot(pg, name, size):
    await pg.screenshot(path=os.path.join(T.OUT, "%s-%dx%d.png" % (name, size[0], size[1])))


async def practise(pg, i, upto=4, tag="", size=None):
    """slide 1, reel i, then the first `upto` taps"""
    await pg.click("#ob-ex%d" % i); await pg.wait_for_timeout(600)
    for k, (sel, s) in enumerate(STEPS):
        if tag:
            for c in (sel, "#exclose", "#exback") + (("#exx",) if s == "2" else ()):
                w = await pg.evaluate(ON_TOP, c); check("%s step %s: %s is on screen, on top and big enough" % (tag, s, c), not w or (c == "#exx" and w.startswith("small")), w)
            await shot(pg, "2-practice-%s" % s, size)
        if k == upto: return
        await pg.click(sel); await pg.wait_for_timeout(550)


async def full(b, origin, size, i, app):
    """every tap in order, the answer, the app button, Home, then the first real scan"""
    tag = "%dx%d reel %d:" % (size + (i,)); ctx, pg = await fresh(b, origin, size)
    w = await pg.evaluate(ON_TOP, "#ob-x"); check(tag + " slide 1 has its X", not w, w)
    g = await pg.evaluate("()=>{var q=s=>document.querySelector(s).getBoundingClientRect(),x=q('#ob-x i'),c=q('#onb .onbcard'),r=q('#ob-ex2');return [Math.round(c.right-x.right),Math.round(x.top-c.top),Math.round(r.top-x.bottom)]}")
    check(tag + " the X sits in the card's corner, clear of the reels", g[0] <= 16 and g[1] <= 16 and g[2] >= 0, g)
    s = await pg.evaluate(T.ONB); check(tag + " slide 1 is still pick a reel", s["h"] == "Find the exact edit in any reel" and s["btns"][-2:] == ["Show me", "Skip"] and s["dots"] == "", s)
    await shot(pg, "1-slide", size)
    await practise(pg, i, tag=tag, size=size)
    await pg.wait_for_selector("#demoend [data-try]"); await pg.wait_for_timeout(900)
    t = await pg.evaluate("()=>[document.getElementById('demoend').innerText.replace(/\\s+/g,' ').trim(),!!document.getElementById('demogo')]")
    check(tag + " the answer ends on Instagram and TikTok", t == ["Let's try it on a reel Instagram TikTok", False], t)
    check(tag + " the reel's own answer shows", F.EX[i]["res"]["exact"]["title"][:12].lower() in (await pg.inner_text("#result")).lower())
    for a in ("ig", "tt"):
        w = await pg.evaluate(ON_TOP, "#demoend [data-try=%s]" % a); check(tag + " the %s button is on screen" % a, not w, w)
    await shot(pg, "3-answer", size)
    await pg.click("#demoend [data-try=%s]" % app); await pg.wait_for_timeout(700)
    s = await pg.evaluate(ST); check(tag + " it opens the app once, with Home behind and no more cards", ctx.out == [IG if app == "ig" else TT] and s["state"] == "idle" and not s["onb"], [ctx.out, s])
    check(tag + " no free scan used", s["used"] in (None, "0"), s)
    want = ["onb_open", "onb_s1", "onb_ex_open", "onb_ex_share", "onb_ex_shareto", "onb_ex_more", "onb_try_scan", "onb_try_done", "onb_try_" + app]
    check(tag + " every tap counted once, in order", ctx.evs == want, ctx.evs)
    check(tag + " Home shows the two buttons", s["home"], s)
    for a in ("ig", "tt"):
        w = await pg.evaluate(ON_TOP, "#home-" + a); check(tag + " Home's %s button is on screen" % a, not w, w)
    fits = await pg.evaluate("()=>{var h=document.getElementById('s-home'),f=document.getElementById('form').getBoundingClientRect(),t=document.getElementById('tabbar').getBoundingClientRect();return [h.scrollHeight-h.clientHeight,f.bottom<=t.top]}")
    check(tag + " Home still fits with no scrolling", fits[0] <= 0 and fits[1], fits)
    await shot(pg, "4-home", size)
    ctx.evs.clear(); ctx.out.clear()
    await pg.click("#home-ig"); await pg.wait_for_timeout(250); await pg.click("#home-tt"); await pg.wait_for_timeout(250)
    check(tag + " Home's buttons open the apps and are counted", ctx.out == [IG, TT] and ctx.evs == ["home_open_ig", "home_open_tt"], [ctx.out, ctx.evs])
    await pg.reload(wait_until="load"); await pg.wait_for_timeout(1500)
    s = await pg.evaluate(ST); check(tag + " after a relaunch: Home, no onboarding, buttons still there", s["home"] and not s["onb"], s)

    async def scan(k):
        await pg.fill("#url", T.LG.CLIP % k); await pg.click("#gobtn"); await pg.wait_for_timeout(500)
        await pg.wait_for_function("()=>document.getElementById('app').getAttribute('data-state')==='locked'&&!busy"); await pg.wait_for_timeout(300)
        await pg.evaluate("()=>goHome()"); await pg.wait_for_timeout(300)
    if app == "ig":
        await scan(5); s = await pg.evaluate(ST); check(tag + " a scan that finds no song leaves them there", s["home"], s)
    await scan(6); s = await pg.evaluate(ST); check(tag + " the first real scan takes them off Home", not s["home"], s)
    check(tag + " first_scan still counted once", ctx.evs.count("first_scan") == 1, ctx.evs)
    await shot(pg, "5-home-after-scan", size)
    await pg.reload(wait_until="load"); await pg.wait_for_timeout(1500)
    await pg.evaluate("()=>{localStorage.removeItem('crate-saved'); localStorage.removeItem('addify-first-scan'); localStorage.setItem(scanKey(),'0'); paintHome();}")
    s = await pg.evaluate(ST); check(tag + " and they never come back", not s["home"], s)
    check(tag + " no page errors", not pg.errs, pg.errs); await ctx.close()


async def leave(b, origin, size, upto, sel):
    """the X from slide 1 (upto None) or from a practice screen: Home, onboarding done, one onb_skip"""
    ctx, pg = await fresh(b, origin, size); tag = "%dx%d X %s step %s:" % (size + (sel, upto))
    if upto is not None: await practise(pg, 1, upto)
    await pg.click(sel); await pg.wait_for_timeout(500); s = await pg.evaluate(ST)
    check(tag + " leaves to Home", s["s"] is None and not s["onb"] and s["done"] and s["state"] == "idle" and s["home"], s)
    check(tag + " counted once as onb_skip, no scan", ctx.evs.count("onb_skip") == 1 and "onb_try_scan" not in ctx.evs and s["used"] in (None, "0"), ctx.evs)
    await pg.reload(wait_until="load"); await pg.wait_for_timeout(1800); s = await pg.evaluate(ST)
    check(tag + " never asked again, no page errors", not s["onb"] and not pg.errs, [s, pg.errs]); await ctx.close()


async def back(b, origin, size):
    ctx, pg = await fresh(b, origin, size); await practise(pg, 0, 3); seen = []
    for _ in range(4):
        seen.append((await pg.evaluate(ST))["s"]); await pg.click("#exback"); await pg.wait_for_timeout(450)
    s = await pg.evaluate(ST); check("%dx%d back: Apps, sheet, Instagram sheet, reel, slide 1" % size, seen == ["3", "2", "1", "0"] and s["slide1"] and not s["done"] and not pg.errs, [seen, s, pg.errs])
    await practise(pg, 0); await pg.wait_for_selector("#demoend [data-try]"); check("%dx%d back, then all the way through still works" % size, not pg.errs, pg.errs)
    await pg.wait_for_timeout(900); await pg.locator("button[aria-label=Back]:visible").first.click(); await pg.wait_for_timeout(500); s = await pg.evaluate(ST)
    check("%dx%d the answer's own back arrow lands on Home with the two buttons" % size, s["state"] == "idle" and s["home"] and not s["onb"] and not ctx.out and not pg.errs, [s, ctx.out, pg.errs])
    await ctx.close()


async def others(b, origin):
    """who doesn't get it: a phone that has scanned before, Android, no reels in the answer; and an owner's replay, who does"""
    sz = (393, 852)
    for name, st in (("first_scan", "localStorage.setItem('addify-first-scan','1');"), ("a used scan", "localStorage.setItem('addify-scans-life','1');")):
        ctx, pg = await fresh(b, origin, sz, store=T.SEEN + st); s = await pg.evaluate(ST); check("a phone with %s has no Home buttons" % name, not s["home"] and not s["onb"], s); await ctx.close()
    ctx, pg = await fresh(b, origin, sz, platform="android"); await pg.click("#ob-ex1"); await pg.wait_for_timeout(400)
    s = await pg.evaluate("()=>[PLAY,ONB_SHORT,!!document.getElementById('ob-x'),!!document.getElementById('exclose'),!!document.getElementById('exmore'),!!document.getElementById('hometry')]")
    check("Android is unchanged", s == [True, False, False, False, False, False], s); await ctx.close()
    ctx, pg = await fresh(b, origin, sz, flags=(ON_SEEN, ON_SEEN)); await pg.click("#ob-next"); await pg.wait_for_timeout(500); s = await pg.evaluate(T.ONB)
    check("no reels in the answer: the usual first run", s["h"] == "Share a reel to Addify" and s["dots"] == "o*o", s); await ctx.close()
    ctx, pg = await fresh(b, origin, sz, store="localStorage.setItem('addify-onb-at','1');"); s = await pg.evaluate(ST)
    check("a phone that quit on the old share-steps card gets slide 1", s["slide1"], s); await ctx.close()
    F.reload(dict(BASE, CRATE_ONB_SHORT="owners")); own = (F.flags("roham"), F.flags("roham", ex=False)); F.reload(dict(BASE, CRATE_ONB_SHORT="1"))
    ctx, pg = await fresh(b, origin, sz, flags=own, store=T.SEEN + "localStorage.setItem('addify-own','1');localStorage.setItem('addify-first-scan','1');localStorage.setItem('addify-home-try-off','1');")
    s0 = await pg.evaluate(ST); await pg.click("#tabbar [data-nav=profile], #tab-profile, #tabbar button:last-child"); await pg.wait_for_selector("#pfonbre"); await pg.click("#pfonbre")
    await pg.wait_for_selector("#ob-x"); await pg.wait_for_timeout(500); await practise(pg, 2); await pg.wait_for_selector("#demoend [data-try]"); await pg.click("#demoend [data-try=tt]"); await pg.wait_for_timeout(500)
    s = await pg.evaluate(ST); check("owners: Replay onboarding runs the new flow, Home buttons included", not s0["home"] and s["home"] and ctx.out == [TT] and not pg.errs, [s0, s, ctx.out, pg.errs]); await ctx.close()


NORM = "()=>['onbbody','onbdots','exview','demoend','s-home','s-prof'].map(function(i){var e=document.getElementById(i); return i+'|'+(e?e.outerHTML:'');}).join('\\n')"


async def old_walk(b, origin, size):
    """the whole first run with the switch off, as (screen, hash) and the events"""
    ctx, pg = await fresh(b, origin, size, on=False); out = []

    async def snap(name): out.append((name, hashlib.sha1((await pg.evaluate(NORM)).replace(origin, "O").encode()).hexdigest(), await pg.evaluate("()=>[].map.call(document.querySelectorAll('#onb .onbcard,#exview .exsheet,#s-home .mid,#s-home .form,#demoend'),function(e){var r=e.getBoundingClientRect();return [r.left,r.top,r.width,r.height].map(Math.round)})")))
    await snap("slide 1"); await pg.click("#ob-exgo"); await pg.wait_for_timeout(500); await snap("reel")
    await pg.click("#exshare"); await pg.wait_for_timeout(500); await snap("Instagram sheet"); await pg.click("#exshareto"); await pg.wait_for_timeout(500); await snap("iPhone sheet")
    await pg.click("#exaddify"); await pg.wait_for_selector("#demogo"); await pg.wait_for_timeout(700); await snap("answer")
    await pg.click("#demogo"); await pg.wait_for_timeout(900); await snap("share steps"); await pg.click("#ob-try"); await pg.wait_for_timeout(700); await snap("try it")
    await pg.click("#ob-open-tt"); await pg.wait_for_timeout(500); await snap("Home")
    await pg.fill("#url", T.LG.CLIP % 6); await pg.click("#gobtn"); await pg.wait_for_timeout(400)
    await pg.wait_for_function("()=>document.getElementById('app').getAttribute('data-state')==='locked'&&!busy")
    ls = await pg.evaluate("()=>Object.keys(localStorage).sort()"); r = (out, list(ctx.evs), list(ctx.out), ls, list(pg.errs)); await ctx.close(); return r


async def unchanged(b, origin, old, size):
    a, c = await asyncio.gather(old_walk(b, old, size), old_walk(b, origin, size)); t = "off %dx%d: " % size
    for x, y in zip(a[0], c[0]): check(t + "%s is the same as 096863a" % x[0], x == y, [x, y])
    check(t + "same events, same app opened, same storage, no page errors", a[1:] == c[1:] and not c[4] and "onb_try_tt" in c[1], [a[1:], c[1:]])


async def main():
    from playwright.async_api import async_playwright
    if not F.EX: print("FAIL the example reels are not on this machine (onb_ex/ or CRATE_ONB_EX_DIR)"); sys.exit(1)
    switch(); origin = T.LG.Mock(T.HTML).start()
    was = subprocess.run(["git", "show", "096863a:engine/crate.html"], cwd=T.HERE, capture_output=True)
    if was.returncode: check("096863a is in this clone (needed for the switch-off check)", False, was.stderr)
    old = T.LG.Mock(was.stdout.decode("utf-8")).start() if not was.returncode else None
    async with async_playwright() as p:
        b = await p.chromium.launch(channel=os.environ.get("PW_BROWSER") or None, headless=True, args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
        gate = asyncio.Semaphore(6)                      # six pages at a time: quick, and the timings stay honest

        async def go(c):
            async with gate: await c
        jobs = [full(b, origin, SIZES[0], 0, "tt"), full(b, origin, SIZES[1], 1, "ig"), others(b, origin)] + [back(b, origin, s) for s in SIZES]
        if old: jobs += [unchanged(b, origin, old, s) for s in SIZES]
        jobs += [leave(b, origin, s, k, x) for s in SIZES for k, x in ((None, "#ob-x"), (0, "#exclose"), (1, "#exclose"), (2, "#exclose"), (2, "#exx"), (3, "#exclose"))]
        for r in await asyncio.gather(*[go(j) for j in jobs], return_exceptions=True):
            if isinstance(r, BaseException): check("a walk ended early", False, repr(r))
        print("%d checks, %d failed, pictures in %s" % (n, bad, T.OUT), flush=True)
        try: await asyncio.wait_for(b.close(), 10)
        except asyncio.TimeoutError: pass        # two headless Chromes at once can hang here on a Mac, whatever page they had open
        os._exit(1 if bad else 0)                # every check is in by now; Chrome goes when its driver does

if __name__ == "__main__":
    asyncio.run(main())
