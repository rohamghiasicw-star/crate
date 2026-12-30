"""NEW YEAR PAYWALL 1230 (CRATE_NY_PW_END): until that moment every paywall is Konnor's 70% off one. Offline, on test_nyoffer1229's phone, with its made-up
code and prices. Usage: PW_BROWSER=chrome CRATE_ONB_EX_DIR=... NYPW_SHOTS=... /usr/bin/python3 test_nypaywall1230.py"""
import asyncio, json, os, re, sys
sys.argv = sys.argv[:1]
import test_nyoffer1229 as N
import electric as E
T, F, P, LG, check, NOW, DAY, LINK = N.T, N.F, N.P, N.LG, N.check, N.NOW, N.DAY, N.LINK
SHOTS = os.environ.get("NYPW_SHOTS", ""); SZ = {"393": (393, 852, 54, 30), "375": (375, 667, 20, 0), "440": (440, 956, 54, 34), "320": (320, 568, 20, 0), "390": (390, 844, 47, 34)}
LOOK = r"""()=>{var S=document.querySelector('#paywall:not([hidden]) .pwes'); if(!S) return {up:false,n:document.getElementById('nyoff')?1:0}; var v=function(e){var r=e.getBoundingClientRect(); return r.width>0&&r.height>0&&getComputedStyle(e).visibility!=='hidden';}, t=function(e){return (e.textContent||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').trim();};
 var all=[].filter.call(S.querySelectorAll('h2,.kxd li,.kxok,button,.kxnp,.pwelegal,.pwelinks a'),v), money=[].filter.call(S.querySelectorAll('*'),function(e){return v(e)&&[].some.call(e.childNodes,function(c){return c.nodeType===3&&/[$\u20ac]\s?\d|\d\s?\u20ac/.test(c.data);});}).sort(function(a,b){return parseFloat(getComputedStyle(b).fontSize)-parseFloat(getComputedStyle(a).fontSize);});
 return {up:true, k:S.className, w:all.map(t).filter(Boolean), top:money[0]&&t(money[0]), over:S.scrollHeight-S.clientHeight, wide:S.scrollWidth-S.clientWidth, out:all.filter(function(e){var r=e.getBoundingClientRect(); return r.left<0||r.right>innerWidth+.5||r.bottom>innerHeight+.5||e.scrollWidth>e.clientWidth+1;}).map(t), small:[].filter.call(S.querySelectorAll('button,a'),v).filter(function(e){var r=e.getBoundingClientRect(); return r.height<44||r.width<44;}).map(t), wrap:[].filter.call(S.querySelectorAll('.kxd b,.kxnp,.kxmo,.obcta,.kxok span'),v).filter(function(e){return e.getClientRects().length>1||e.getBoundingClientRect().height>38&&!/BUTTON/.test(e.tagName);}).map(t)};}"""
TRIAL = ["New Year\u2019s offer 70% off", "Today, free for 3 daysEverything unlocked.", None, "After 1 year$24.99 a year. Cancel anytime.", "You save $17.50 your first year", "Get 70% off", "Was $24.99$7.49 first year", "Or $4.99 a month",
         "3 days free, then $7.49 for the first year, then auto-renews at $24.99/year until cancelled. Cancel anytime in your Apple ID settings at least 24 hours before renewal.", "Terms of Use", "Privacy Policy", "Restore purchases"]


class New(T.Phone):
    """a phone that has never had the app, on 1.2, with /onb/ny answered by the real onbflags.ny"""
    async def open(self, *a, hook=None, **k):
        async def h(route, p):
            if p.startswith("/onb/ny"): q = N.urllib.parse.parse_qs(N.urllib.parse.urlparse(p).query); await route.fulfill(status=200, content_type="application/json", body=json.dumps(F.ny(None, q["p"][0], q["a"][0], now=NOW))); return True
            return await hook(route, p)
        return await super().open(*a, hook=h, **k)


def on(end=NOW + DAY / 2, **env): N.setup(N.GOOD, CRATE_PAYWALL_K=env.pop("k", "one-white"), CRATE_NY_PW_END=end if isinstance(end, str) else N.iso(end), **env)


def switch():
    import time
    real = time.time; at = lambda t, who=None: (setattr(time, "time", lambda: t), F.flags(who), setattr(time, "time", real))[1].get("ny_pw")
    on(); check("on until its own end, and the sheet's offer goes on after it", [at(NOW), at(NOW + DAY / 2 - 1), at(NOW + DAY / 2)] == [True, True, None] and F.ny_on(None, NOW + DAY / 2) is True)
    for v in ("", "soon", "2026-12-31T23:59"): on(end=v); check("end %r: nobody" % v, at(NOW) is None)
    on(k="off"); check("never without the paywall it stands in for", at(NOW) is None)
    N.setup(N.GOOD, CRATE_PAYWALL_K="one-white"); check("no end given: the answer has no word of it", at(NOW) is None)
    on(); F.NYM = "owners"; check("owners: an owner only", at(NOW) is None and at(NOW, "roham") == "owner")
    on(); F.NY = None; check("no offer, no paywall for it", at(NOW) is None); on()


async def main():
    from playwright.async_api import async_playwright
    if os.environ.get("ELECTRIC", "1") == "1": E.reload({"CRATE_ELECTRIC": "all"}); h = P.HTML; P.HTML = E.dress(h.encode()).decode() if isinstance(h, str) else E.dress(h)
    o = LG.Mock(P.HTML).start()
    async with async_playwright() as p:
        b = await p.chromium.launch(channel=os.environ.get("PW_BROWSER", "chrome"), headless=True, args=["--mute-audio"]); gate = asyncio.Semaphore(4)

        async def go(c):
            async with gate:
                try: await c
                except Exception as e: check("ran to the end", False, repr(e)[:500])

        async def ph(size="393", js="()=>openPaywall()", ms=700, ls=None, **k):
            q = await N.Phone().ny(b, o, SZ[size], ls=dict({"addify-ny": "2"}, **(ls or {})), **k); await q.pg.wait_for_timeout(900)
            if js: await q.js(js)
            await q.pg.wait_for_timeout(ms); return q, await q.js(LOOK)

        async def shot(q, name):
            if SHOTS: os.makedirs(SHOTS, exist_ok=True); await q.pg.screenshot(path=os.path.join(SHOTS, name + ".png"))

        async def size(z):
            q, s = await ph(z); await shot(q, "trial-" + z); w = list(TRIAL); w[2] = s["w"][2] if s["up"] else ""
            check(z + ": Konnor's screen, every word", s["up"] and "kx-ny" in s["k"] and s["w"] == w and re.fullmatch(r"[A-Z][a-z]{2} \d{1,2}, \$7\.49 for your first yearScan as many reels as you want\.", w[2]), s)
            check(z + ": the first year's price is the biggest", s.get("top") == "$7.49", s); check(z + ": nothing cut, small, wrapped or sideways" + ("" if z == "320" else ", and nothing scrolls"), s["up"] and not s["small"] and s["wide"] <= 0 and not s["wrap"] and (z == "320" or (s["over"] <= 2 and not s["out"])), s); await q.end(z + " no errors", True)
            q, s = await ph(z, pwm={"trial": 0}); await shot(q, "no-trial-" + z)
            check(z + ": no trial left on this Apple ID: billed today, as in the picture", s["up"] and s["w"][1:3] == ["Today, $7.49 for your first yearEverything unlocked.", "All yearScan as many reels as you want."] and s["w"][8].startswith("$7.49 for the first year, then auto-renews at $24.99/year") and s["over"] <= (400 if z == "320" else 2) and not s["wrap"], s); await q.end(z + " no errors, no trial", True)

        async def buy():
            q, s = await ph(); await q.pg.click("#nypgo"); w = await q.js("()=>window.__open"); check("the big button opens Apple's page for the code, once", w == [[LINK, "_blank"]] and q.evs.count("pwk_tap_ny") == 1 and q.evs.count("ny_tap") == 1 and "pw_buy" not in q.evs, [w, q.evs])
            await q.js("()=>document.dispatchEvent(new Event('visibilitychange'))"); s = await q.js(LOOK); check("back without buying: it's still there", s["up"] and "ny_back" in q.evs, q.evs)
            await q.js("()=>{window.__pwm.pro=true;}"); await q.pg.wait_for_function("()=>document.getElementById('paywall').hidden", timeout=7000); await q.end("bought in the App Store: it closes, Plus is on, and it's counted", (await q.tf())["pill"] == "Unlimited" and "ny_paid" in q.evs, q.evs)

        async def month():
            q, s = await ph(pwm={"buy": "success"}); await q.pg.click("#pwgo"); await q.pg.wait_for_timeout(700); s = await q.js(LOOK); await q.end("the small button buys Monthly, never Yearly, and Plus closes it", "pw_buy_monthly" in q.evs and "pw_buy_yearly" not in q.evs and "pwk_buy_ny" in q.evs and "pwk_paid_ny" in q.evs and not s["up"] and await q.js("()=>window.__open.length") == 0, [s, q.evs])
            q, s = await ph(); await q.pg.click("#pwgo"); await q.pg.wait_for_timeout(600); s = await q.js(LOOK); await q.end("Apple's sheet cancelled: everything is back as it was", s["up"] and s["w"][7] == "Or $4.99 a month" and not await q.js("()=>document.getElementById('nypgo').disabled||document.getElementById('pwgo').disabled"), s)

        async def close():
            q, s = await ph(ls={"addify-ny": "0"}); await q.pg.click("#pwx"); await q.pg.wait_for_timeout(3000); s = await q.js(LOOK); await q.end("the X closes it, and no other offer comes up after it", not s["up"] and not s["n"] and "pwk_close_ny" in q.evs and q.evs.count("pwk_open_ny") == 1, [s, q.evs])
            q, s = await ph(js="()=>{openPaywall(); document.getElementById('nypgo').click();}"); await q.end("a tap already on its way opens nothing", s["up"] and await q.js("()=>window.__open.length") == 0, s)
            q, s = await ph(); await q.pg.click("#pwr"); await q.pg.wait_for_timeout(300); t = await q.js("()=>document.getElementById('pwm').textContent"); await q.js("()=>{window.__pwm.restore='active';}"); await q.pg.click("#pwr"); await q.pg.wait_for_timeout(400); await q.end("Restore purchases works from here", "No active subscription" in t and not (await q.js(LOOK))["up"], t)

        async def lock():
            q, s = await ph(js="()=>{window.__k=kxPick({lock:{}},PWD.x);}"); await q.end("a locked answer gets the 70% too", await q.js("()=>window.__k") == "ny-white")
            q, s = await ph(ls={"addify-scans-life": "3"}, js=None); await q.find(60, 1200); s = await q.js(LOOK); await shot(q, "out-of-scans"); await q.end("out of free scans: a pasted link opens it", s["up"] and "kx-ny" in s["k"], s)
            q, s = await ph(js=None); await q.pg.click("#tb-prof"); await q.pg.click("#upbtn"); await q.pg.wait_for_timeout(600); s = await q.js(LOOK); await q.end("so does Upgrade in Profile", s["up"] and "kx-ny" in s["k"], s)

        async def first():
            fl = {"ex": None, "seen": None, "own": None}; import time; real = time.time; time.time = lambda: NOW; fl = {"ex": F.flags(None, ua=T.UA("1.2")), "seen": F.flags(None, ex=False, ua=T.UA("1.2")), "own": F.flags(None, ua=T.UA("1.2"))}; time.time = real
            q = await New().go(b, o, SZ["393"], fl=fl); await q.skip(); await q.pg.wait_for_timeout(900); await q.find(60, 1300); s = await q.js(LOOK); await q.end("a new person on 1.2, whose first scan starts the trial: the same screen, no free scans on it", s["up"] and "kx-ny" in s["k"] and "free scan" not in " ".join(s["w"]).lower() and not q.based, [s, q.based])

        async def off(name, **k):
            q, s = await ph(**k); await q.end(name + ": the paywall it was", s["up"] and "kx-ny" not in s["k"] and "Free for 3 days" in " ".join(s["w"]), s)

        async def money():
            for price, amount, first, save, cut in (("$34.99", 34.99, "$10.49", "$24.50", "70%"), ("24,99\u00a0\u20ac", 24.99, "6,99 \u20ac", "18,00 \u20ac", "72%")):
                q, s = await ph(pwm={"price": ["$4.99", 4.99, price, amount]}); t = " ".join(s.get("w", [])); await q.end("%s a year: %s, %s off, %s saved" % (price, first, cut, save), s["up"] and all(x in t for x in (first + " first year", "Get %s off" % cut, "You save %s your" % save)) and s["over"] <= 2 and not s["wrap"], s)

        async def owner():
            F.NYM = "owners"; q, s = await ph(owner=True, js="()=>openPaywall(true)"); await q.end("owners: Show paywall has it", s["up"] and "kx-ny" in s["k"], s); q, s = await ph(); await q.end("and nobody else does", s["up"] and "kx-ny" not in s["k"], s); on()
        on(); await asyncio.gather(*[go(size(z)) for z in SZ], *[go(c) for c in (buy(), month(), close(), lock(), money(), off("our answer doesn't come", ask="fail"), off("a price that isn't on the list", pwm={"price": ["$4.99", 4.99, "$26.99", 26.99]}), off("after its end", now=NOW + DAY * .6), off("after the whole offer", now=NOW + 2 * DAY))])
        await go(owner()); on(CRATE_TRIAL_FIRST="all"); await go(first()); print("DONE", P.n, "checks,", P.bad, "bad", flush=True); os._exit(1 if P.bad else 0)

if __name__ == "__main__": switch(); asyncio.run(main())
