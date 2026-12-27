"""TRIAL OFFER 1223 (CRATE_TRIAL_OFFER): the approved paywall, once per phone, after its first finished answer. Offline page +
mock engine + StoreKit stand-in; nothing reaches live. Every phone runs at the same time.
PAYWALL_D=1 runs it on the new look (PAYWALL D 1226, test_pwd_kit.py).
Usage: PW_BROWSER=chrome /usr/bin/python3 test_trialoffer1223.py   (screenshots: TRIAL_SHOTS, default $TMPDIR/trial-shots)"""
import asyncio, json, os, sys
os.environ.setdefault("EDITLOCK_SHOTS", os.path.join(os.environ.get("TMPDIR", "/tmp"), "trial-shots"))
import onbflags as F
import test_editlock1219 as T
LG, PD = T.LG, T.PD
OUT = os.environ.get("TRIAL_SHOTS", T.OUT); os.makedirs(OUT, exist_ok=True)
NAME = os.environ.get("TRIAL_SONG", "Trial Song"); BY = os.environ.get("TRIAL_BY", "trial-uploader")
bad = n = 0


def check(name, ok, got=""):
    global bad, n
    n += 1; bad += 0 if ok else 1
    print("PASS" if ok else "FAIL", name, "" if ok else json.dumps(got, default=str)[:600], flush=True)


def scen(i, **kw):
    d = T.crowned_as(i, NAME if i == 51 else "%s %d" % (NAME, i), "Trial Artist"); d["exact"]["uploader"] = BY
    for c in d["candidates"]:
        if c["url"] == d["exact"]["url"]: c["uploader"] = BY
    LG.SCEN[i] = dict({"final": d, "hold": 300}, **kw)


for i in (51, 52, 53): scen(i)
LG.SCEN[54] = {"final": T.bare_as(54, "Bare Trial Song"), "hold": 300}
LG.SCEN[55] = {"final": {"result": "no_match", "base_song": "", "platform": "tiktok", "handle": "x", "url": LG.CLIP % 55, "secs": 5.0}, "hold": 300}
BOTH = T.STORE   # both plans carry the trial, as in the App Store
NONE = T.STORE.replace(",trial:'3 days free',trialValue:3,trialUnit:'day'", "")
assert BOTH.count("trial:'3 days free'") == 2 and "trial:'3" not in NONE
ST = """()=>{var p=document.getElementById('paywall'), o=!!p&&!p.hidden, x=document.getElementById('pwx'), r=x&&x.getBoundingClientRect(), t=function(s){var e=p&&p.querySelector(s); return e?e.textContent.replace(/\\u00a0/g,' ').replace(/\\s+/g,' ').trim():'';};
 return {open:o, h:o?t('#pwh'):'', edit:o?t('.pwe-edit,.pwd-edit'):'', by:o?t('.pwe-by,.pwd-by'):'', lock:o&&!!p.querySelector('.pwelock,.pwd-lock'), go:o?t('#pwgo'):'', legal:o?(t('#pwterm')+' '+t('#pwlegal')).trim():'',
  x:!!(r&&r.width>=36&&document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)&&x.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2))),
  over:o?p.querySelector('.pwes').scrollHeight-p.querySelector('.pwes').clientHeight:0, seen:localStorage.getItem('addify-trial-offer'),
  state:document.getElementById('app').getAttribute('data-state'), pin:!document.getElementById('onb').hidden, armed:!!TRIAL, used:scansUsed()}}"""


def switch():
    g = lambda who: F.flags(who).get("trial_offer")
    for v in (None, "", "0", "yes"):
        F.reload({} if v is None else {"CRATE_TRIAL_OFFER": v}); check("switch %r: nobody, no new key" % v, "trial_offer" not in F.flags(None) and "trial_offer" not in F.flags("roham"))
    F.reload({"CRATE_TRIAL_OFFER": "owners"}); check("switch owners", g("roham") == "owner" and g(None) is None)
    for v in ("1", "all"): F.reload({"CRATE_TRIAL_OFFER": v}); check("switch %s" % v, g("roham") is True and g(None) is True)
    F.reload({})


async def main():
    from playwright.async_api import async_playwright
    mock = LG.Mock(T.HTML); origin = mock.start()
    async with async_playwright() as p:
        b = await p.chromium.launch(channel="chrome", headless=True)

        async def fresh(offer=True, store=BOTH, used=0, owner=False, size="390x844", pin=True, pro=False, buy=""):
            w, h, st_, sb = T.SIZES[size]
            ctx = await b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, has_touch=True, color_scheme="dark", user_agent=T.UA)
            ls = {"addify-free-checked": "1", "addify-scans-life": str(used)}
            if pin: ls["addify-pin-shown"] = "1"
            if owner: ls["addify-own"] = "1"
            await ctx.add_init_script("window.__pwm=" + json.dumps({"pro": pro, "buy": buy}) + ";" + store + LG.INIT + (T.INSET % (st_, sb)) +
                                      "if(!sessionStorage.t){sessionStorage.t=1;" + "".join("localStorage.setItem(%s,%s);" % (json.dumps(k), json.dumps(v)) for k, v in ls.items()) + "}")
            ctx.evs = []
            fl = {"tryit": True, "free_scans": 3, "onb_pw": False}
            if offer: fl["trial_offer"] = offer
            fl = PD.add(fl)

            async def r(route):
                u = route.request.url
                if "/ev?" in u: ctx.evs.append(u.split("e=")[1].split("&")[0])
                if "/onb/flags" in u: return await route.fulfill(status=200, content_type="application/json", body=json.dumps(fl))
                if PD.pic(u): return await route.fulfill(status=200, content_type="image/png", body=PD.pic(u))
                return await route.continue_() if u.startswith(origin) else await route.fulfill(status=404, body="")
            await ctx.route("**/*", r)
            pg = await ctx.new_page(); pg.errs = []; pg.on("pageerror", lambda e: pg.errs.append(str(e)[:200])); pg.set_default_timeout(20000)
            await pg.goto(origin + "/?engine=" + origin, wait_until="load"); await pg.wait_for_timeout(1500)
            return ctx, pg

        async def scan(pg, i, final=True):
            await pg.fill("#url", LG.CLIP % i); await pg.click("#gobtn")
            if final: await pg.wait_for_function(T.FINAL, timeout=30000)
            await pg.wait_for_function("()=>!busy&&!HUNT_ON", timeout=30000)
        st = lambda pg: pg.evaluate(ST)

        async def opened(pg, ms):
            for _ in range(ms // 200):
                s = await st(pg)
                if s["open"]: await pg.wait_for_timeout(700); return await st(pg)
                await pg.wait_for_timeout(200)
            return await st(pg)

        async def shot(pg, name): await pg.screenshot(path=os.path.join(OUT, name + ".png"))

        async def timer(size):
            ctx, pg = await fresh(size=size); await scan(pg, 51); await pg.wait_for_timeout(3500); s = await st(pg)
            check(size + " the answer is theirs first: nothing for 3.5 s", not s["open"] and s["armed"], s); await shot(pg, "answer-" + size)
            s = await opened(pg, 9000)
            check(size + " then the offer, with approved words and an X", s["open"] and s["h"] == "Shazam not finding that edit from Instagram?" and s["x"] and s["go"] == "Start 3-day free trial" and s["legal"].startswith("3 days free, then $4.99 per month."), s)
            check(size + " the proof is their own find, open, not blurred", NAME in s["edit"] and BY in s["by"] and not s["lock"], s)
            check(size + " it fits the screen", s["over"] <= 0, s["over"]); await pg.wait_for_timeout(1600); await shot(pg, "offer-" + size)
            await pg.click('.pwplan[data-i="1"]'); await pg.wait_for_timeout(200); s = await st(pg)
            check(size + " yearly offers the trial too", s["go"] == "Start 3-day free trial" and s["legal"].startswith("3 days free, then $24.99 per year."), s); await shot(pg, "offer-yearly-" + size)
            await pg.click("#pwx"); await pg.wait_for_timeout(400); s = await st(pg)
            check(size + " the X goes back to the answer", not s["open"] and s["state"] == "locked" and s["seen"] == "1", s)
            check(size + " counted once", [ctx.evs.count(e) for e in ("trial_open", "trial_close", "pw_open", "pw_close")] == [1, 1, 1, 1], ctx.evs)
            await pg.evaluate("()=>goHome()"); await pg.wait_for_timeout(900); await scan(pg, 52); s = await opened(pg, 10500)
            check(size + " never a second time", not s["open"] and s["used"] == 2 and not pg.errs, [s, pg.errs]); await ctx.close()

        async def home():
            ctx, pg = await fresh(pin=False); await scan(pg, 51); await pg.wait_for_timeout(1500); await pg.evaluate("()=>goHome()"); s = await opened(pg, 2500)
            check("Home: the offer, not the pin card", s["open"] and s["state"] == "idle" and not s["pin"], s)
            await pg.click("#pwx"); await pg.wait_for_timeout(1200); s = await st(pg); check("Home: no second card straight after", not s["open"] and not s["pin"], s)
            await scan(pg, 52); await pg.evaluate("()=>goHome()"); await pg.wait_for_timeout(1200); s = await st(pg)
            check("Home: the pin card comes on the next visit", s["pin"] and not s["open"] and not pg.errs, [s, pg.errs]); await ctx.close()

        async def back():
            ctx, pg = await fresh(); await scan(pg, 51); await pg.wait_for_timeout(1000)
            await pg.evaluate("()=>{Object.defineProperty(document,'hidden',{configurable:true,get:function(){return true;}});document.dispatchEvent(new Event('visibilitychange'));}"); await pg.wait_for_timeout(3000)
            s = await st(pg); check("away: nothing opens while the app is away", not s["open"], s)
            await pg.evaluate("()=>{delete document.hidden;document.dispatchEvent(new Event('visibilitychange'));}"); s = await opened(pg, 2500)
            check("away: it opens when they come back from the song", s["open"] and not pg.errs, [s, pg.errs]); await ctx.close()

        async def votes():
            ctx, pg = await fresh(); await scan(pg, 51); await pg.click("#vfy"); s = await opened(pg, 3500); check("a check: the offer follows it", s["open"], s); await ctx.close()
            ctx, pg = await fresh(); await scan(pg, 51); await pg.click("#vfn"); s = await opened(pg, 10500)
            check("an X: no offer on a wrong answer", not s["open"] and s["seen"] is None, s)
            await pg.evaluate("()=>goHome()"); await pg.wait_for_timeout(900); await scan(pg, 52); s = await opened(pg, 10500); check("an X: the next answer gets it", s["open"] and not pg.errs, [s, pg.errs]); await ctx.close()

        async def never(name, i=51, final=True, **kw):
            ctx, pg = await fresh(**kw); await scan(pg, i, final); s = await opened(pg, 10500)
            check("never: " + name, not s["open"] and s["seen"] is None and "trial_open" not in ctx.evs and not pg.errs, [s, ctx.evs, pg.errs]); await ctx.close()

        async def bare():
            ctx, pg = await fresh(); await scan(pg, 54, False); s = await opened(pg, 10500)
            check("a song with no exact upload: the usual example is the proof", s["open"] and s["edit"].startswith(PD.EX["edit"] if PD.ON else "Teach Me How to Dougie") and not pg.errs, [s, pg.errs]); await ctx.close()

        async def owner():
            ctx, pg = await fresh(offer="owner", owner=True); await scan(pg, 51); s = await opened(pg, 10500)
            check("owner: sees it, and nothing is counted", s["open"] and not [e for e in ctx.evs if e.startswith(("pw_", "pwd_", "trial_"))] and not pg.errs, [s, ctx.evs, pg.errs]); await ctx.close()

        async def buy():
            ctx, pg = await fresh(buy="success"); await scan(pg, 51); await pg.click("#vfy"); await opened(pg, 3500); await pg.click("#pwgo"); await pg.wait_for_timeout(1500); s = await st(pg)
            check("buying closes it and is counted", not s["open"] and ctx.evs.count("trial_buy") == 1 and ctx.evs.count("trial_paid") == 1 and not pg.errs, [s, ctx.evs, pg.errs]); await ctx.close()
        jobs = [timer("390x844"), timer("375x667"), home(), back(), votes(), bare(), owner(), buy(), never("switch off", offer=None), never("owner switch, not an owner", offer="owner"),
                never("no free trial left on this Apple ID", store=NONE), never("Plus", pro=True), never("a miss", i=55, final=False), never("the last free scan", used=2)]
        sem = asyncio.Semaphore(int(os.environ.get("TRIAL_JOBS", "5")))

        async def run(j):
            async with sem:
                try: await j
                except Exception as e: check("section ran to the end", False, str(e)[:400])
        await asyncio.gather(*[run(j) for j in jobs]); await b.close()
    print("%d of %d passed" % (n - bad, n)); sys.exit(1 if bad else 0)

switch(); asyncio.run(main())
