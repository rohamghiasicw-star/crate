"""NEW YEAR OFFER 1229 (CRATE_NY_OFFER): one sheet over Home with 70% off the first year, for somebody without Plus, only when the server's clock, its
price list and the store's own price all agree. Offline: the page on a mock engine with a stand-in store (test_trialfirst1229's phone); /onb/ny is the
real onbflags.ny. The code and the prices in here are made up. Nothing reaches live.
Usage: PW_BROWSER=chrome CRATE_ONB_EX_DIR=... NY_SHOTS=... SEC=... /usr/bin/python3 test_nyoffer1229.py   (SEC=switch,show,back   SEC=never,odd)"""
import asyncio, json, os, sys, time, urllib.parse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_trialfirst1229 as T
F, P, K, LG, BIG, SE, check = T.F, T.P, T.K, T.LG, T.BIG, T.SE, T.check
T.SHOTS = os.environ.get("NY_SHOTS", "")
DAY = 86400; NOW = 1.8e9; iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(t))
PRICES = [{"c": "US", "cur": "USD", "year": 24.99, "first": 7.49}, {"c": "CA", "cur": "CAD", "year": 34.99, "first": 10.49}, {"c": "DE", "cur": "EUR", "year": 24.99, "first": 6.99}, {"c": "JP", "cur": "JPY", "year": 4000, "first": 1200},
          {"c": "AU", "cur": "AUD", "year": 39.99, "first": 11.99}, {"c": "NZ", "cur": "NZD", "year": 39.99, "first": 9.99}, {"c": "GB", "cur": "GBP", "year": 23.99, "first": 7.99}, {"c": "SA", "cur": "SAR", "year": 99.99, "first": 29.99}, {"c": "TR", "cur": "TRY", "year": 1249.99, "first": 349.99}]
LINK = "https://apps.apple.com/redeem?ctx=offercodes&id=6815190677&code=TESTCODE1"
WORDS = "70% off your first year|$7.49|Was $24.99|Addify Plus Yearly. Unlimited scans.|3 days free, then $7.49 for the first year, then $24.99 per year.|Continue in the App Store|Auto-renews until cancelled. Cancel anytime in your Apple ID settings at least 24 hours before renewal.|Terms of Use|Privacy Policy|Restore purchases".split("|")


def setup(d=None, start=NOW - DAY, end=NOW + DAY, **env):
    """a CRATE_ONB_EX_DIR with this ny.json, and onbflags reading it"""
    f = K.folder()
    if d is not None:
        with open(os.path.join(f, "ny.json"), "w") as g: g.write(d if isinstance(d, str) else json.dumps(d))
    F.reload(dict(T.LIVE, CRATE_ONB_EX_DIR=f, CRATE_NY_OFFER="all", CRATE_NY_START=start if isinstance(start, str) else iso(start), CRATE_NY_END=end if isinstance(end, str) else iso(end), **env))


GOOD = {"code": "TESTCODE1", "trial": True, "prices": PRICES}
NYL = r"""()=>{var d=document.getElementById('nyoff'), t=function(e){return (e.textContent||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').trim();}, fs=function(s){var e=d.querySelector(s); return e?parseFloat(getComputedStyle(e).fontSize):0;};
 var o={up:!!d, state:document.getElementById('app').getAttribute('data-state'), n:localStorage.getItem('addify-ny'), used:localStorage.getItem('addify-scans-life'), pw:!!document.querySelector('#paywall:not([hidden])'), inert:document.getElementById('app').hasAttribute('inert')}; if(!d) return o;
 var S=d.querySelector('.nys'), all=[].slice.call(S.querySelectorAll('h2,.nypr b,.nypr s,.nywhat,.nyterm,#nygo,.nylg,.pwelinks a')); o.words=all.map(t); o.big=fs('.nypr b')>=1.5*Math.max(fs('h2'),fs('.nypr s'),fs('.nyterm'),fs('#nygo')); o.saving=fs('h2'); o.focus=S.contains(document.activeElement); o.msg=t(d.querySelector('#nym'));
 o.small=[].filter.call(S.querySelectorAll('button,a'),function(e){var r=e.getBoundingClientRect(); return r.width<44||r.height<44;}).map(t); o.out=all.filter(function(e){var r=e.getBoundingClientRect(); return r.left<0||r.right>innerWidth+.5||r.bottom>innerHeight+.5||r.top<0;}).map(t); o.scroll=S.scrollHeight-S.clientHeight; return o;}"""


class Phone(T.Phone):
    """an ordinary person: the app open before, one scan done. now: the server's clock (changeable while it runs). ask: /onb/ny ('fail': no answer)"""
    async def ny(self, b, o, size=BIG, now=NOW, ask=None, ls=None, tf=False, **k):
        self.now, self.ask, self.asked = now, ask, []; me = self; owner = "roham" if k.get("owner") else None

        class Fl(dict):          # /onb/flags as the server would answer at its own clock
            def __getitem__(s, key):
                real = time.time; time.time = lambda: me.now
                try: return F.flags(owner, ex=key == "ex", ua=T.UA("1.2"))
                finally: time.time = real
        k.setdefault("new", False); k["pwm"] = dict({"kc": 1}, **(k.get("pwm") or {}))
        base = P.Phone.open

        async def open_(s, b_, o_, size_, hook=None, **kk):
            async def h(route, p):
                if p.startswith("/onb/ny"):
                    me.asked.append(p)
                    if me.ask == "fail": await route.abort(); return True
                    q = urllib.parse.parse_qs(urllib.parse.urlparse(p).query); await route.fulfill(status=200, content_type="application/json", body=json.dumps(F.ny(owner, (q.get("p") or [""])[0], (q.get("a") or [""])[0], now=me.now))); return True
                return await hook(route, p)
            return await base(s, b_, o_, size_, hook=h, **kk)
        self.open = lambda *a, **kk: open_(self, *a, **kk)
        init = k.pop("init", "") + "window.__open=[]; window.open=function(u,t){window.__open.push([u,t]); return null;};"
        return await self.go(b, o, size, tf=tf, fl=Fl(), ls=dict({"addify-scans-life": "1", "addify-first-scan": "1", "addify-trial-offer": "1"}, **(ls or {})), init=init, **k)
    async def look(self, ms=0): await self.pg.wait_for_timeout(ms); return await self.pg.evaluate(NYL)


VIS = "(h)=>{Object.defineProperty(document,'hidden',{configurable:true,get:function(){return h;}}); document.dispatchEvent(new Event('visibilitychange'));}"
async def away_(p, ms=700): await p.js("()=>{NY_AWAY=400;}"); await p.js(VIS, True); await p.pg.wait_for_timeout(ms); await p.js(VIS, False)          # half an hour in the background, sped up
def ny_evs(p): return [e for e in p.evs if e.startswith("ny_")]


# ------------------------------------------------------------------ the server's half
async def switch(b, o):
    F.reload(T.LIVE); base = json.dumps(F.flags(None)); ask = lambda price="$24.99", amount="24.99", who=None, now=NOW: F.ny(who, price, amount, now); no = {"ok": False}
    check("off: nothing in the answer, and the ask says no", "ny_offer" not in F.flags(None) and ask() == no and json.dumps(F.flags("roham")) != "" and base == json.dumps(F.flags(None)))
    setup(GOOD); check("on: the first year's price, the trial and the link", ask() == {"ok": True, "first": 7.49, "trial": True, "link": LINK}, ask())
    for v in ("0", "off", "", "yes", "owner"): setup(GOOD, CRATE_NY_OFFER_="x"); F.reload(dict(T.LIVE, CRATE_NY_OFFER=v, CRATE_NY_START=iso(NOW - 9), CRATE_NY_END=iso(NOW + 9), CRATE_ONB_EX_DIR=F.EX_DIR)); check("switch %r: nobody" % v, ask() == no and F.ny_on("roham", NOW) is False)
    setup(GOOD); F.NYM = "owners"; check("owners: an owner's phone only", ask() == no and ask(who="roham")["ok"] and F.ny_on("roham", NOW) == "owner" and F.ny_on(None, NOW) is False)
    setup(GOOD); check("the server's clock: before the start, at it, just before the end, at it", [F.ny_on(None, t) for t in (NOW - DAY - 1, NOW - DAY, NOW + DAY - 1, NOW + DAY)] == [False, True, True, False] and ask(now=NOW + DAY) == no)
    for s, e in ((None, iso(NOW + 9)), (iso(NOW - 9), ""), ("2026-12-30T12:00", iso(NOW + 9)), ("soon", iso(NOW + 9)), (iso(NOW + 9), iso(NOW - 9))): setup(GOOD, start=s or "", end=e); check("times %r to %r: off" % (s and s[:16], e[:16]), F.NY is None and ask() == no)
    setup(GOOD, start="2027-01-15T03:00-05:00", end="2027-01-16T08:00Z"); check("a zone of any kind is read right", F.NY and F.NY["from"] == NOW and F.NY["to"] == NOW + DAY, F.NY and [F.NY["from"], F.NY["to"]])
    for name, d in (("missing", None), ("broken", "{no"), ("no code", dict(GOOD, code=None)), ("an odd code", dict(GOOD, code="A B&x=1")), ("another address", dict(GOOD, link="https://example.com/redeem?id=6815190677&code=A")), ("another app", dict(GOOD, link="https://apps.apple.com/redeem?ctx=offercodes&id=1&code=A")),
                    ("no word on the trial", {k: v for k, v in GOOD.items() if k != "trial"}), ("no prices", dict(GOOD, prices=[])), ("a price that is no price", dict(GOOD, prices=[{"cur": "USD", "year": 24.99, "first": 0}])), ("first year dearer", dict(GOOD, prices=[{"cur": "USD", "year": 24.99, "first": 30}]))):
        setup(d); check("ny.json, %s: off" % name, F.NY is None and ask() == no and "ny_offer" not in F.flags(None))
    setup(dict(GOOD, link=LINK + "2")); check("Apple's own example link is used when it's given", ask()["link"] == LINK + "2")
    setup(GOOD); got = lambda p, a: ask(p, a).get("first")
    for p, a, want in (("$34.99", "34.99", 10.49), ("24,99\u00a0\u20ac", "24.99", 6.99), ("US$24.99", "24.99", 7.49), ("\u00a54,000", "4000", 1200), ("SAR\u00a099.99", "99.99", 29.99), ("\u20ba1.249,99", "1249.99", 349.99), ("1.249,99\u00a0TL", "1249.99", 349.99)): check("%s is found" % p, got(p, a) == want, got(p, a))
    for name, p, a in (("no such price", "$25.99", "25.99"), ("the sign is another currency's", "\u00a324.99", "24.99"), ("two dollar countries, one price, two offers", "$39.99", "39.99"), ("under 70% off", "\u00a323.99", "23.99"), ("no amount", "$24.99", ""), ("odd amount", "$24.99", "nan"), ("no price", "", "24.99"), ("infinite", "$24.99", "inf")): check("%s: no" % name, ask(p, a) == no, ask(p, a))
    txt = "".join(open(os.path.join(HERE, x), encoding="utf-8").read() for x in ("crate.html", "onbflags.py", "server.py")); check("no code and no price of the offer in the public files", "7.49 for" not in txt and "code=TEST" not in txt and "NEWYEAR" not in txt.upper().replace("NEW YEAR", ""))


# ------------------------------------------------------------------ on the phone
async def show(b, o):
    async def run(size, tag):
        p = await Phone().ny(b, o, size); s = await p.look(2600); await p.shot("new-year-%dx%d" % size[:2])
        check(tag + " it comes up on Home, every word", s["up"] and s["state"] == "idle" and s["words"] == WORDS, s); check(tag + " what's billed is by far the biggest, the saving smaller; nothing small, cut or scrolling; focus is in it, Home is held", s["big"] and s["saving"] <= 22 and not s["small"] and not s["out"] and s["scroll"] <= 0 and s["focus"] and s["inert"], s)
        check(tag + " it asked with the store's own price", len(p.asked) == 1 and "p=%2424.99&a=24.99" in p.asked[0], p.asked)
        await p.pg.click("#nyx"); s = await p.look(3500); check(tag + " the X closes it, and it doesn't come back in this opening", not s["up"] and s["n"] == "1" and not s["inert"] and ny_evs(p) == ["ny_open", "ny_close"], [s, p.evs]); ls = await p.keep(); await p.end(tag + " no errors", True)
        q = await Phone().ny(b, o, size, ls=ls); s = await q.look(2600); await q.pg.keyboard.press("Escape"); s1 = await q.look(200); ls = await q.keep(); await q.end(tag + " the next opening: the second and last time; Escape closes it", s["up"] and s["n"] == "2" and not s1["up"], [s, s1])
        q = await Phone().ny(b, o, size, ls=ls); s = await q.look(3000); await q.end(tag + " never a third", not s["up"] and not q.asked and not ny_evs(q), s)
    yield run(BIG, "393:"); yield run(SE, "375:")
    async def other(size):
        p = await Phone().ny(b, o, size); s = await p.look(2600); await p.end("%dx%d: whole" % size[:2], s["up"] and not s["out"] and not s["small"] and s["scroll"] <= 0, s)
    for z in ((320, 568, 20, 0), (440, 956, 62, 34)): yield other(z)
    async def notrial():
        p = await Phone().ny(b, o, pwm={"trial": 0}); s = await p.look(2600); await p.shot("new-year-no-trial-393x852"); await p.end("no trial for this Apple ID: it says the first year is charged today", s["up"] and s["words"][4] == "$7.49 today for the first year, then $24.99 per year.", s)
        setup(dict(GOOD, trial=False)); p = await Phone().ny(b, o); s = await p.look(2600); setup(GOOD); await p.end("an offer made without the trial says so too", s["up"] and s["words"][4].startswith("$7.49 today"), s)
    yield notrial()
    async def money():
        for price, amount, first, off in (("$34.99", 34.99, "$10.49", "70%"), ("24,99\u00a0\u20ac", 24.99, "6,99 \u20ac", "72%"), ("\u00a54,000", 4000, "\u00a51,200", "70%")):
            p = await Phone().ny(b, o, pwm={"price": ["$4.99", 4.99, price, amount]}); s = await p.look(2600); await p.end("%s: %s, %s off" % (price, first, off), s["up"] and s["words"][1] == first and s["words"][0].startswith(off) and price.replace("\u00a0", " ") in s["words"][4], s)
    yield money()
    async def later():
        p = await Phone().ny(b, o, ls={"addify-scans-life": "0", "addify-first-scan": "0"}, pwm={"kc": 0, "trial": 0}); await p.js("()=>{localStorage.removeItem('addify-first-scan');}"); s = await p.look(2500); await p.find(60, 200); await p.landed(); s1 = await p.look(3500); await p.js("()=>{PIN_DUE=false; goHome();}"); s2 = await p.look(700); s3 = await p.look(2300)
        await p.end("nobody who hasn't had an answer yet; never over the answer; back on Home, after a moment, yes", not s["up"] and not s1["up"] and s1["state"] == "locked" and not s2["up"] and s3["up"], [s, s1, s2, s3])
    yield later()
    async def owner():
        F.NYM = "owners"; p = await Phone().ny(b, o, owner=True); s = await p.look(2600); await p.pg.click("#nyx"); await p.pg.wait_for_timeout(300); q = await Phone().ny(b, o); s2 = await q.look(2600); await p.end("owners: an owner sees it, Plus or not, nothing counted", s["up"] and s["n"] is None and not ny_evs(p), s); await q.end("and nobody else does", not s2["up"] and not q.asked, s2); F.NYM = "all"
    LAST.append(owner)


async def back(b, o):
    async def run():
        p = await Phone().ny(b, o); await p.look(2600); await p.pg.click("#nygo"); w = await p.js("()=>window.__open"); n0 = await p.js("()=>window.__calls.filter(function(c){return c==='status';}).length")
        check("the button opens Apple's page for the code, once", w == [[LINK, "_blank"]], w); await p.js("()=>document.dispatchEvent(new Event('visibilitychange'))"); s = await p.look(300); check("back without buying: it's still there, nothing says otherwise", s["up"] and ny_evs(p) == ["ny_open", "ny_tap", "ny_back"], [s, p.evs])
        await p.js("()=>{window.__pwm.pro=true;}"); await p.pg.wait_for_function("()=>!document.getElementById('nyoff')", timeout=6000); s = await p.look(400); pill = (await p.tf())["pill"]; n1 = await p.js("()=>window.__calls.filter(function(c){return c==='status';}).length")
        await p.end("the store says Plus a few seconds later: it closes, the pill says Unlimited, and it's counted", pill == "Unlimited" and ny_evs(p)[-1] == "ny_paid" and n1 - n0 >= 3 and await p.js("()=>localStorage.getItem('addify-ny-tap')") is None, [s, pill, p.evs, n0, n1])
        p = await Phone().ny(b, o, ls={"addify-ny-tap": str(int(time.time() * 1000) - 60000), "addify-ny": "1"}, pwm={"pro": True}); s = await p.look(2500); await p.end("the app was closed meanwhile: counted at the next opening, and no offer", not s["up"] and ny_evs(p) == ["ny_paid"], [s, p.evs])
    yield run()
    async def tap():
        p = await Phone().ny(b, o, init="window.__taps=0; new MutationObserver(function(){var g=document.getElementById('nygo'); if(g&&!window.__taps){window.__taps=1; g.click();}}).observe(document,{childList:true,subtree:true});")   # from inside the page the moment it's there: a busy Mac is late from out here
        s = await p.look(2600); w = await p.js("()=>[window.__taps,window.__open.length]"); await p.pg.click("#nygo"); w2 = await p.js("()=>window.__open.length"); await p.end("a tap already on its way when it comes up opens nothing; one on it does", s["up"] and w == [1, 0] and w2 == 1, [s, w, w2])
    yield tap()
    async def restore():
        p = await Phone().ny(b, o); await p.look(2600); await p.pg.click("#nyr"); s = await p.look(200); await p.js("()=>{window.__pwm.restore='failed';}"); await p.pg.click("#nyr"); s1 = await p.look(200); await p.shot("new-year-restore-393x852"); await p.js("()=>{window.__pwm.restore='active';}"); await p.pg.click("#nyr"); s2 = await p.look(300)
        await p.end("Restore purchases says what it found, and Plus closes it", s["msg"] == "No active subscription found on this Apple ID." and s1["msg"] == "Couldn\u2019t reach the App Store. Try again." and not s2["up"] and (await p.tf())["pill"] == "Unlimited", [s["msg"], s1["msg"], s2])
    yield restore()
    async def share():
        p = await Phone().ny(b, o); await p.look(2600); await p.js(T.SHARE, LG.CLIP % 60); s = await p.look(500); await p.landed(); s1 = await p.look(); await p.end("a reel shared while it's up: it goes and the scan is in front", not s["up"] and s["state"] == "scanning" and not s1["up"] and s1["used"] == "2", [s, s1])
    yield share()
    async def over():
        p = await Phone().ny(b, o); await p.look(2600); p.now = NOW + DAY + 5; await p.js("()=>document.dispatchEvent(new Event('visibilitychange'))"); s = await p.look(500); await p.end("the offer ended while the app was in the background: it goes on return", not s["up"], s)
        p = await Phone().ny(b, o, wait=300); p.now = NOW + DAY + 5; s = await p.look(3500); await p.end("ended between the launch and Home: it never shows", not s["up"] and len(p.asked) == 1 and not ny_evs(p), [s, p.asked])
    yield over()


# ------------------------------------------------------------------ where it must not be
async def never(b, o):
    async def run(name, do=None, asked=0, ms=3000, **k):
        p = await Phone().ny(b, o, **k)
        if do: await p.js(do)
        s = await p.look(ms); await p.end("never: " + name, not s["up"] and len(p.asked) <= asked and not ny_evs(p), [s, p.asked, p.evs])
    yield run("somebody with Plus or in the trial", pwm={"pro": True}); yield run("the plan isn't known", pwm={"status": "never"}); yield run("Android", plat="android"); yield run("a browser", init="Object.defineProperty(window,'webkit',{get:function(){return undefined;},set:function(){}});")
    yield run("the store is silent", pwm={"products": "never"}); yield run("the store refuses", pwm={"products": "fail"}); yield run("no yearly plan", pwm={"one": "month"}); yield run("the price isn't on the list", asked=1, pwm={"price": ["$4.99", 4.99, "$26.99", 26.99]}); yield run("our answer doesn't come", asked=1, ask="fail")
    yield run("before it starts", now=NOW - 2 * DAY); yield run("after it ends", now=NOW + 2 * DAY); yield run("over the first run", new=True); yield run("while a link is in the box", "()=>{document.getElementById('url').value='https://www.tik';}"); yield run("over a paywall, or after one closes in the same opening", "()=>{openPaywall(); setTimeout(closePaywall,900);}", ms=4500)
    yield run("on another tab", "()=>nav('library')"); yield run("over How to add Addify", "()=>openOnb(1,'replay')"); yield run("over the player", "()=>{document.getElementById('player').hidden=false;}")
    async def scan():
        p = await Phone().ny(b, o, path="share?url=" + LG.CLIP % 64, wait=300, pwm={"trial": 0}); up = []
        for _ in range(45): up.append((await p.look(150))["up"])
        await p.end("never: over a scan, its hunt or its answer", not any(up) and not p.asked, up)
    yield scan()
    async def shared():
        p = await Phone().ny(b, o, ls={"addify-scans-life": "3"}, pwm={"kc": 3}); await p.pg.wait_for_timeout(200); await p.js(T.SHARE, LG.CLIP % 60); await p.pg.wait_for_selector("#paywall:not([hidden])"); await p.pg.wait_for_timeout(700); await p.pg.click("#pwx"); s = await p.look(3500); await p.end("never: a cheaper price after somebody says no to the paywall", not s["up"] and not p.asked, s)
    yield shared()


async def odd(b, o):
    async def clock():
        for d in (-400, 400):
            c = "(function(){var D=Date.now; Date.now=function(){return D()+%d*864e5;};})();" % d; p = await Phone().ny(b, o, init=c); s = await p.look(2600); await p.done(); q = await Phone().ny(b, o, init=c, now=NOW + 2 * DAY); s2 = await q.look(2600)
            await q.end("the phone's clock %+d days: only the server's counts" % d, s["up"] and not s2["up"], [s, s2])
    yield clock()
    async def away():
        p = await Phone().ny(b, o); await p.look(2600); await p.pg.click("#nyx")
        await p.js(VIS, True); await p.js(VIS, False); s = await p.look(2600); await p.js("()=>{NY_AWAY=400;}"); await p.js(VIS, True); await p.pg.wait_for_timeout(700); await p.js(VIS, False); s1 = await p.look(2800); await p.end("a quick look elsewhere isn't a new opening; half an hour away is", not s["up"] and s1["up"] and s1["n"] == "2", [s, s1])
    yield away()
    async def paywall():
        async def run(name, up, shut="()=>document.getElementById('pwx').click()", **k):
            p = await Phone().ny(b, o, wait=300, **k); await up(p); await p.pg.wait_for_selector("#paywall:not([hidden])"); await away_(p); s0 = await p.look(400); await p.js(shut); s = await p.look(4000); e = [x for x in p.evs if x in ("pw_open", "pw_close") or x.startswith("ny_")]; await away_(p); s1 = await p.look(2800)
            await p.end("%s, half an hour away with it up, then closed: no cheaper offer behind it; only in the next opening" % name, s0["pw"] and not s["up"] and not s["pw"] and "ny_open" not in e and s1["up"], [s0, s, e, s1])
        out = {"ls": {"addify-scans-life": "3"}, "pwm": {"kc": 3}}
        await run("the paywall from the count at the top", lambda p: p.pg.click("#scanpill")); await run("the paywall from a reel shared with none left", lambda p: p.js(T.SHARE, LG.CLIP % 60), shut="()=>{document.getElementById('pwx').click(); document.getElementById('url').value='';}", **out)
        await run("the paywall, pulled down", lambda p: p.pg.click("#scanpill"), shut="()=>closePaywall()"); await run("the paywall, Escape", lambda p: p.pg.click("#scanpill"), shut="()=>window.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))")
    LAST.append(paywall)
    async def asking():
        p = await Phone().ny(b, o, wait=300, pwm={"products": 2500}); await p.pg.wait_for_function("()=>NY_DONE", timeout=9000); await p.js("()=>openPaywall()"); await p.pg.wait_for_timeout(300); await p.js("()=>document.getElementById('pwx').click()"); s = await p.look(4000)
        await p.end("a paywall opened and closed while the offer is still asking for its price: the offer is dropped", not s["up"] and "pw_close" in p.evs and not ny_evs(p), [s, p.evs])
    yield asking()
    async def begins():
        p = await Phone().ny(b, o, now=NOW - 2 * DAY); s = await p.look(2600); p.now = NOW; await p.js(VIS, True); await p.js(VIS, False); s1 = await p.look(2600); await away_(p); s2 = await p.look(2800)
        await p.end("it starts while the app sits in the background: a quick look elsewhere changes nothing, half an hour away brings it up", not s["up"] and not s1["up"] and s2["up"] and ny_evs(p) == ["ny_open"], [s, s1, s2])
        p = await Phone().ny(b, o); await p.look(2600); await p.pg.click("#nyx"); p.now = NOW + 2 * DAY; n = len(p.asked); await away_(p); s = await p.look(2800); await p.end("it ended meanwhile: nothing comes up", not s["up"] and len(p.asked) - n <= 1, [s, p.asked])
        p = await Phone().ny(b, o, now=NOW - 2 * DAY, pwm={"pro": True}); n = sum("/onb/flags" in u for u in p.reqs); p.now = NOW; await away_(p); s = await p.look(2800); await p.end("somebody with Plus: nothing is asked, nothing comes up", not s["up"] and sum("/onb/flags" in u for u in p.reqs) == n, s)
    yield begins()
    async def touch():
        p = await Phone().ny(b, o, wait=300)
        for _ in range(8): await p.js("()=>document.body.dispatchEvent(new Event('touchstart',{bubbles:true}))"); s = await p.look(500)
        s1 = await p.look(2600); await p.end("it waits while somebody is touching Home", not s["up"] and s1["up"], [s, s1])
    yield touch()
    async def both():
        F.reload(dict({k: v for k, v in T.LIVE.items()}, CRATE_ONB_EX_DIR=F.EX_DIR, CRATE_NY_OFFER="all", CRATE_NY_START=iso(NOW - DAY), CRATE_NY_END=iso(NOW + DAY), CRATE_TRIAL_FIRST="all"))
        p = await Phone().ny(b, o, new=True, tf=True, ls={}, pwm={"kc": 0}); await p.js("()=>{for(var k of Object.keys(localStorage)) localStorage.removeItem(k); sessionStorage.setItem('t','1'); location.reload();}"); await p.pg.wait_for_timeout(1800); await p.skip(); s = await p.look(3000); t = await p.tf(); s2 = await p.find(60); await p.pg.click("#pwx"); s3 = await p.look(3000)
        await p.end("both switches on: a new person has the trial only", not s["up"] and t["mark"] == "new" and s2["one"] and not s3["up"] and not p.asked, [s, t, s2, s3]); q = await Phone().ny(b, o, tf=True); s = await q.look(2600); await q.end("and somebody who has the app gets the offer", s["up"], s); setup(GOOD)
    LAST.append(both)


LAST = []
PARTS = {"switch": switch, "show": show, "back": back, "never": never, "odd": odd}


async def wrap(part, b, o):
    setup(GOOD)
    async for c in part(b, o): yield c


async def last(b, o):         # these change the switches, so each has the browser to itself
    async def one(f): setup(GOOD); await f()
    async def all_():
        while LAST: await one(LAST.pop(0))
    yield all_()

if __name__ == "__main__":
    names = [s for s in os.environ.get("SEC", ",".join(PARTS)).split(",") if s in PARTS]; os.environ["SEC"] = ",".join(names + ["last"]); table = {}
    for x in names: table[x] = switch if x == "switch" else (lambda f: lambda b, o: wrap(f, b, o))(PARTS[x])
    table["last"] = last; asyncio.run(T.main(table))
