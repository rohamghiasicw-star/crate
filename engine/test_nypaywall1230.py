"""NEW YEAR PAYWALL 1230 (CRATE_NY_PW_END): until that moment every paywall is Konnor's 70% off one. Offline, on test_nyoffer1229's phone, with its made-up
code and prices. Usage: PW_BROWSER=chrome CRATE_ONB_EX_DIR=... NYPW_SHOTS=... /usr/bin/python3 test_nypaywall1230.py"""
import asyncio, json, os, re, sys
sys.argv = sys.argv[:1]
import test_nyoffer1229 as N
import electric as E
T, F, P, LG, check, NOW, DAY, LINK = N.T, N.F, N.P, N.LG, N.check, N.NOW, N.DAY, N.LINK
SHOTS = os.environ.get("NYPW_SHOTS", ""); SZ = {"393": (393, 852, 54, 30), "375": (375, 667, 20, 0), "440": (440, 956, 54, 34), "320": (320, 568, 20, 0), "390": (390, 844, 47, 34)}
LOOK = r"""()=>{var S=document.querySelector('#paywall:not([hidden]) .pwes'); if(!S) return {up:false,n:document.getElementById('nyoff')?1:0}; var v=function(e){var r=e.getBoundingClientRect(); return r.width>0&&r.height>0&&getComputedStyle(e).visibility!=='hidden';}, t=function(e){return (e.textContent||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').trim();};
 var all=[].filter.call(S.querySelectorAll('h2,.nyl li,.nye,button,.kxnp,.nyth,.pwelegal,.pwelinks a'),v), money=[].filter.call(S.querySelectorAll('*'),function(e){return v(e)&&[].some.call(e.childNodes,function(c){return c.nodeType===3&&/[$\u20ac]\s?\d|\d\s?\u20ac/.test(c.data);});}).sort(function(a,b){return parseFloat(getComputedStyle(b).fontSize)-parseFloat(getComputedStyle(a).fontSize);});
 return {up:true, k:S.className, w:all.map(t).filter(Boolean), top:money[0]&&t(money[0]), over:S.scrollHeight-S.clientHeight, wide:S.scrollWidth-S.clientWidth, out:all.filter(function(e){var r=e.getBoundingClientRect(); return r.left<0||r.right>innerWidth+.5||r.bottom>innerHeight+.5||e.scrollWidth>e.clientWidth+1;}).map(t), small:[].filter.call(S.querySelectorAll('button,a'),v).filter(function(e){var r=e.getBoundingClientRect(); return r.height<44||r.width<44;}).map(t), wrap:[].filter.call(S.querySelectorAll('.nyl b,.kxnp,.kxmo,.obcta,.nyth,.nye span'),v).filter(function(e){return e.getClientRects().length>1||e.getBoundingClientRect().height>44&&!/BUTTON/.test(e.tagName);}).map(t)};}"""
WORDS = ["New Year\u2019s sale 70% off yearly", "Unlimited scansScan as many reels as you want.", "The exact editSlowed, reverb, sped up and remixes.", "TikTok and InstagramShare a reel and find the song.", None, "Was $24.99$7.49 first year", "Claim 70% off", "$7.49 for year one, then $24.99 a year",
         "Or $4.99 a month", "Auto-renews until cancelled. Cancel anytime in your Apple ID settings at least 24 hours before renewal.", "Terms of Use", "Privacy Policy", "Restore purchases"]
SALE = dict(N.GOOD, trial=False)
CARD = r"""()=>{var c=document.getElementById('nycard'); if(!c) return {up:false}; var r=c.getBoundingClientRect(), t=function(e){return e.textContent.replace(/\u00a0/g,' ').replace(/\s+/g,' ').trim();}, f=document.getElementById('form').getBoundingClientRect(), h=document.getElementById('s-home'), x=document.getElementById('nycx').getBoundingClientRect();
 return {up:r.width>0, w:t(c), l:r.left, r:innerWidth-r.right, h:r.height, over:h.scrollHeight-h.clientHeight, cut:[].filter.call(c.querySelectorAll('p>*'),function(e){return e.getBoundingClientRect().right>(e.className?1e9:document.getElementById('nycx').getBoundingClientRect().left+8)&&e.tagName==='SPAN'||e.getClientRects().length>1||e.getBoundingClientRect().height>27;}).map(t), form:f.bottom<=document.getElementById('tabbar').getBoundingClientRect().top+1, x:[x.width,x.height]};}"""


class New(T.Phone):
    """a phone that has never had the app, on 1.2, with /onb/ny answered by the real onbflags.ny"""
    async def open(self, *a, hook=None, **k):
        async def h(route, p):
            if p.startswith("/onb/ny"): q = N.urllib.parse.parse_qs(N.urllib.parse.urlparse(p).query); await route.fulfill(status=200, content_type="application/json", body=json.dumps(F.ny(None, q["p"][0], q["a"][0], now=NOW))); return True
            return await hook(route, p)
        return await super().open(*a, hook=h, **k)


def on(end=NOW + DAY / 2, **env): N.setup(env.pop("d", SALE), CRATE_PAYWALL_K=env.pop("k", "one-white"), CRATE_NY_PW_END=end if isinstance(end, str) else N.iso(end), **env)


def switch():
    import time
    real = time.time; at = lambda t, who=None: (setattr(time, "time", lambda: t), F.flags(who), setattr(time, "time", real))[1].get("ny_pw")
    on(); check("on until its own end, and the sheet's offer goes on after it", [at(NOW), at(NOW + DAY / 2 - 1), at(NOW + DAY / 2)] == [True, True, None] and F.ny_on(None, NOW + DAY / 2) is True)
    for v in ("", "soon", "2026-12-31T23:59"): on(end=v); check("end %r: nobody" % v, at(NOW) is None)
    on(k="off"); check("never without the paywall it stands in for", at(NOW) is None)
    N.setup(N.GOOD, CRATE_PAYWALL_K="one-white"); check("no end given: the answer has no word of it", at(NOW) is None)
    on(); F.NYM = "owners"; check("owners: an owner only", at(NOW) is None and at(NOW, "roham") == "owner")
    on(); F.NY = None; check("no offer, no paywall for it", at(NOW) is None); on()
    ask = lambda who=None, ua=None, t=NOW: F.ny(who, "$24.99", "24.99", now=t, ua=ua)
    on(end="2027-01-02T23:59-05:00"); r = F.ny(None, "$24.99", "24.99", now=NOW); check("the last day, in its own zone", F.NYPW_ENDS == ["January 2", "Jan 2"], F.NYPW_ENDS)
    on(end="2027-01-03T00:00-05:00"); check("midnight is the day before", F.NYPW_ENDS == ["January 2", "Jan 2"], F.NYPW_ENDS)
    on(); r = ask(); check("the ask says when it ends and how long is left", r["ok"] and r["left"] == int(DAY / 2) and len(r["ends"]) == 2 and r["trial"] is False, r)
    check("after its end the ask has no word of it", "ends" not in ask(t=NOW + DAY * .6) and ask(t=NOW + DAY * .6)["ok"])
    for v, a, b in (("", None, None), ("off", None, None), ("yes", None, None), ("owners", None, True), ("all", True, True)): on(CRATE_NY_DIRECT=v); check("direct %r" % v, [ask().get("direct"), ask("roham").get("direct")] == [a, b])
    on(); check("a phone in French writes the store's dollars its own way, and other dollars never fit", [F.ny(None, p, "24.99", now=NOW)["ok"] for p in ("24,99\u00a0$US", "24,99 $", "24,99 $CA", "24,99 $AU")] == [True, True, False, False])
    on(CRATE_NY_BELOW="1.2"); n, f = NOW, lambda who, ua: (setattr(time, "time", lambda: n), F.flags(who, ua=ua), setattr(time, "time", real))[1]
    check("only below 1.2: 1.1 has it, 1.2 and 1.2.1 don't, an owner's 1.2 does", [("ny_pw" in f(w, T.UA(v)), ask(w, T.UA(v))["ok"]) for w, v in ((None, "1.1"), (None, "1.2"), (None, "1.2.1"), ("roham", "1.2"))] == [(True, True), (False, False), (False, False), (True, True)])
    check("and 1.2 still starts new people with the trial", (F.reload(dict(os.environ, CRATE_TRIAL_FIRST="all")), F.trial_first(None, T.UA("1.2")))[1] is True); on()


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
            q, s = await ph(z); await shot(q, "sale-" + z); w = list(WORDS); w[4] = s["w"][4] if s["up"] else ""
            check(z + ": Konnor's screen, every word", s["up"] and "kx-ny" in s["k"] and s["w"] == w and re.fullmatch(r"Ends in\d\dd\d\dh\d\dm\d\ds", w[4]), s)
            check(z + ": the first year's price is the biggest", s.get("top") == "$7.49", s); check(z + ": nothing cut, small, wrapped or sideways" + ("" if z == "320" else ", and nothing scrolls"), s["up"] and not s["small"] and s["wide"] <= 0 and not s["wrap"] and (z == "320" or (s["over"] <= 2 and not s["out"])), s); await q.end(z + " no errors", True)

        async def card(z):
            q, s = await ph(z, js=None, ls={"addify-ny": "2"}); await q.pg.wait_for_timeout(500); c = await q.js(CARD); await shot(q, "home-" + z)
            check(z + ": Home's card, every word", c["up"] and re.fullmatch(r"New Year\u2019s sale ends in \d\dd\d\dh\d\dm\d\ds70% off yearly\$7\.49 Was \$24\.99 first yearGet deal", c["w"]) and not s["up"], c)
            check(z + ": it fits, even at the sides, and the paste bar is still above the tabs", c["up"] and not c["cut"] and abs(c["l"] - c["r"]) < 1.5 and (z == "320" or (c["over"] <= 1 and c["form"])) and c["x"][0] >= 44, c)
            await q.pg.click("#nydeal"); await q.pg.wait_for_timeout(600); s = await q.js(LOOK); check(z + ": Get deal opens the paywall", s["up"] and "kx-ny" in s["k"] and q.evs.count("ny_deal") == 1 and q.evs.count("ny_card") == 1, [s, q.evs])
            await q.pg.click("#pwx"); await q.pg.wait_for_timeout(400); check(z + ": closed, the card is still there", (await q.js(CARD))["up"])
            await q.pg.click("#nycx"); await q.pg.wait_for_timeout(700); a = (await q.js(CARD))["up"]; await q.js("()=>{localStorage.setItem('addify-ny-x','2020-1-1');}"); await q.pg.wait_for_timeout(700); await q.end(z + ": its X hides it for the day, not for good", not a and (await q.js(CARD))["up"], q.evs)

        async def auto():
            q, s = await ph(js=None, ms=3200, ls={"addify-ny": "0"}); check("by itself once on Home: the paywall, not the old sheet", s["up"] and "kx-ny" in s["k"] and not await q.js("()=>!!document.getElementById('nyoff')"), s)
            await q.pg.click("#pwx"); await q.pg.wait_for_timeout(3000); s = await q.js(LOOK); await q.end("closed: not again in this opening, and it counts toward the two", not s["up"] and await q.js("()=>localStorage.getItem('addify-ny')") == "1", [s, q.evs])
            q, s = await ph(js=None, ms=3200); await q.end("shown twice already: never by itself again", not s["up"] and (await q.js(CARD))["up"], s)
            q, s = await ph(ms=300); g = "()=>[].map.call(document.querySelectorAll('.nye .nyc b'),function(b){return +b.textContent;})"; t0 = await q.js("()=>{NYP.at=Date.now(); NYP.left=2*86400+3*3600+4*60+5; nyClock(); return 1;}"); v = await q.js(g); await q.pg.wait_for_timeout(2300); w = await q.js(g)
            await q.end("the clock: days, hours, minutes, seconds, and it runs", v == [2, 3, 4, 5] and w[:3] == [2, 3, 4] and w[3] in (2, 3), [v, w])
            q, s = await ph(); await q.js("()=>{NYP.left=1; NYP.at=Date.now()-5000;}"); await q.pg.click("#nypgo"); await q.pg.wait_for_timeout(500); s = await q.js(LOOK); await q.end("over while it was open: the button opens the usual paywall, not a dead code", s["up"] and "kx-ny" not in s["k"] and await q.js("()=>window.__open.length") == 0, s)
            q, s = await ph(js="()=>{proOn();}", ms=700); await q.end("Plus: no card", not (await q.js(CARD))["up"], s)
            q, s = await ph(js="()=>{NYP.left=1; NYP.at=Date.now()-2000;}", ms=700); a = (await q.js(CARD))["up"]; await q.js("()=>openPaywall()"); await q.pg.wait_for_timeout(500); s = await q.js(LOOK); await q.end("it ends while the app is open: no card, and the paywall it was", not a and s["up"] and "kx-ny" not in s["k"], s)

        async def buy():
            q, s = await ph(); await q.pg.click("#nypgo"); w = await q.js("()=>window.__open"); check("the big button opens Apple's page for the code, once", w == [[LINK, "_blank"]] and q.evs.count("pwk_tap_ny") == 1 and q.evs.count("ny_tap") == 1 and "pw_buy" not in q.evs, [w, q.evs])
            await q.js("()=>document.dispatchEvent(new Event('visibilitychange'))"); s = await q.js(LOOK); check("back without buying: it's still there", s["up"] and "ny_back" in q.evs, q.evs)
            await q.js("()=>{window.__pwm.pro=true;}"); await q.pg.wait_for_function("()=>document.getElementById('paywall').hidden", timeout=7000); await q.end("bought in the App Store: it closes, Plus is on, and it's counted", (await q.tf())["pill"] == "Unlimited" and "ny_paid" in q.evs, q.evs)

        async def direct():
            """SALE IN THE APP 1231: Claim buys the yearly plan right there, only where its first year is the App Store's own first offer"""
            NOY = "var _p=storeCall; storeCall=function(op,x){return _p(op,x).then(function(r){if(op==='products'&&Array.isArray(r)) r.forEach(function(q){if(%s) {delete q.trial; delete q.trialValue; delete q.trialUnit;}}); return r;});}; NYP=null; nyPwSet({ny_pw:true});"
            async def at(cond, **k):
                q, s = await ph(js=None, **k); await q.js("()=>{%s}" % (NOY % cond)); await q.pg.wait_for_timeout(500); await q.js("()=>openPaywall()"); await q.pg.wait_for_timeout(700); return q, await q.js(LOOK)
            on(CRATE_NY_DIRECT="all")
            q, s = await at("q.period==='year'", pwm={"buy": "success"}); w = await q.js("()=>[NYP.direct,window.__open.length]"); await q.pg.click("#nypgo"); await q.pg.wait_for_timeout(800); a = await q.js(LOOK)
            await q.end("sale in the app: Claim buys Yearly, no page opens, Plus closes it, all counted", s["up"] and s["w"][:4] == WORDS[:4] and s["w"][7] == WORDS[7] and w == [True, 0] and await q.js("()=>window.__open.length") == 0 and [e for e in q.evs if e.startswith("pw_buy_")] == ["pw_buy_yearly"] and all(q.evs.count(e) == 1 for e in ("ny_tap", "pwk_tap_ny", "pwk_buy_ny", "pw_paid_yearly", "ny_paid")) and not a["up"], [s, w, a, q.evs])
            q, s = await at("q.period==='year'"); await q.pg.click("#nypgo"); await q.pg.wait_for_timeout(700); a = await q.js(LOOK); t = await q.js("()=>[localStorage.getItem('addify-ny-tap'),document.getElementById('nypgo').disabled,document.getElementById('pwgo').disabled]")
            check("cancelled: the screen is as it was and the tap is forgotten", a["up"] and a["w"][8] == "Or $4.99 a month" and t == [None, False, False] and "pw_cancel_yearly" in q.evs and "ny_paid" not in q.evs, [a, t, q.evs]); await q.pg.click("#pwgo"); await q.pg.wait_for_timeout(600); await q.end("and the small button still buys Monthly", "pw_buy_monthly" in q.evs, q.evs)
            q, s = await at("q.period==='year'", pwm={"buy": "never"}); await q.pg.click("#nypgo"); await q.pg.wait_for_timeout(400); t = await q.js("()=>{document.getElementById('pwx').click(); openPaywall(); return new Promise(function(r){setTimeout(function(){r([document.getElementById('nypgo').disabled,document.getElementById('pwgo').disabled,document.getElementById('pwgo').textContent]);},500);});}"); await q.end("Apple's sheet still up: reopened, both buttons are off and Monthly is still Monthly", t == [True, True, "Or $4.99 a month"], t)
            for nm, c in (("the free days are still on Yearly", "false"), ("no free days on either (this Apple ID has had its first offer)", "true")):
                q, s = await at(c); w = await q.js("()=>NYP.direct"); await q.pg.click("#nypgo"); await q.pg.wait_for_timeout(500); await q.end(nm + ": the redeem page, never a full-price sheet", w is False and await q.js("()=>window.__open.length") == 1 and "pw_buy" not in q.evs, [w, q.evs])
            on(); q, s = await at("q.period==='year'"); await q.pg.click("#nypgo"); await q.pg.wait_for_timeout(500); await q.end("switch off: the redeem page", await q.js("()=>window.__open.length") == 1 and "pw_buy" not in q.evs, q.evs)

        async def month():
            q, s = await ph(pwm={"buy": "success"}); await q.pg.click("#pwgo"); await q.pg.wait_for_timeout(700); s = await q.js(LOOK); await q.end("the small button buys Monthly, never Yearly, and Plus closes it", "pw_buy_monthly" in q.evs and "pw_buy_yearly" not in q.evs and "pwk_buy_ny" in q.evs and "pwk_paid_ny" in q.evs and not s["up"] and await q.js("()=>window.__open.length") == 0, [s, q.evs])
            q, s = await ph(); await q.pg.click("#pwgo"); await q.pg.wait_for_timeout(600); s = await q.js(LOOK); await q.end("Apple's sheet cancelled: everything is back as it was", s["up"] and s["w"][8] == "Or $4.99 a month" and not await q.js("()=>document.getElementById('nypgo').disabled||document.getElementById('pwgo').disabled"), s)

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
            for price, amount, first, cut in (("$34.99", 34.99, "$10.49", "70%"), ("24,99\u00a0\u20ac", 24.99, "6,99 \u20ac", "72%")):
                q, s = await ph(pwm={"price": ["$4.99", 4.99, price, amount]}); t = " ".join(s.get("w", [])); await q.end("%s a year: %s, %s off" % (price, first, cut), s["up"] and all(x in t for x in (first + " first year", "Claim %s off" % cut, "%s off yearly" % cut, first + " for year one")) and s["over"] <= 2 and not s["wrap"], s)

        async def owner():
            F.NYM = "owners"; q, s = await ph(owner=True, js="()=>openPaywall(true)"); await q.end("owners: Show paywall has it", s["up"] and "kx-ny" in s["k"], s); q, s = await ph(); await q.end("and nobody else does", s["up"] and "kx-ny" not in s["k"], s); on()
        async def trial():
            on(d=N.GOOD); q, s = await ph(); await q.end("an offer that comes on top of the trial says so", s["up"] and s["w"][7] == "3 days free, then $7.49 for year one, then $24.99 a year", s); on()
        await trial(); on(); await asyncio.gather(*[go(size(z)) for z in SZ], *[go(card(z)) for z in SZ], go(auto()), *[go(c) for c in (buy(), month(), close(), lock(), money(), off("our answer doesn't come", ask="fail"), off("a price that isn't on the list", pwm={"price": ["$4.99", 4.99, "$26.99", 26.99]}), off("after its end", now=NOW + DAY * .6), off("after the whole offer", now=NOW + 2 * DAY))])
        await go(owner()); await go(direct()); on(CRATE_TRIAL_FIRST="all"); await go(first()); print("DONE", P.n, "checks,", P.bad, "bad", flush=True); os._exit(1 if P.bad else 0)

if __name__ == "__main__": switch(); asyncio.run(main())
