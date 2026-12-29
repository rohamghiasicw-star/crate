"""TRIAL FIRST 1229 (CRATE_TRIAL_FIRST): a new person starts the free trial to scan, everybody who already has the app keeps the free scans, and it
lets go whenever it can't be sure of the offer. Offline: the page on a mock engine with a stand-in store (test_paywall_d1226's phone), plus the
server's half with no network. Nothing reaches live.
Usage: PW_BROWSER=chrome CRATE_ONB_EX_DIR=... TF_SHOTS=... SEC=... /usr/bin/python3 test_trialfirst1229.py, in runs under four minutes:
  SEC=switch,server,first,plans,buy    SEC=old,open,share    SEC=flip,words,owner,data"""
import asyncio, copy, io, json, os, re, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import onbflags as F
import test_paywall_d1226 as P
LG, K, BIG, SE, check = P.LG, P.K, P.BIG, P.SE, P.check
REAL = os.environ.get("CRATE_ONB_EX_DIR", ""); SHOTS = os.environ.get("TF_SHOTS", "")
REELS = REAL if os.path.exists(os.path.join(REAL, "pwd.json")) else K.folder()      # the real practice reels on this Mac, else the kit's own
LIVE = {"CRATE_ONB_TRYIT": "all", "CRATE_ONB_EXAMPLES": "1", "CRATE_ONB_PAYWALL": "0", "CRATE_ONB_SHORT": "1", "CRATE_TRIAL_OFFER": "all", "CRATE_ONB_TRIAL": "1", "CRATE_PAYWALL_D": "1",
        "CRATE_PW_FIRST": "year", "CRATE_FREE_SCANS": "3", "CRATE_ONB_EX_DIR": REELS}
P.STORE = P.STORE.replace("   return yes({});}}}};", "   if(m.op==='scans'){if(C.kc===undefined) return yes({}); if(C.kc==='bad') return Promise.reject(new Error('bad op')); if(C.kc==='never') return never(); if(m.set!=null) C.kc=m.set; return yes({used:C.kc});}\n   return yes({});}}}};")
assert "C.kc" in P.STORE
UA = lambda v: P.UA.replace("Addify-iOS/1.1", "Addify/" + v)          # as the app writes it (EngineWebView.swift); the switch starts at 1.2
WORDS = ["Try Addify free for 3 days", "Unlimited scans. It searches SoundCloud and YouTube for the exact edit in your reel.", "No payment due now", "Start free trial", "3 days free, then $24.99 a year",
         "View all plans", "Auto-renews until cancelled. Cancel anytime in your Apple ID settings at least 24 hours before renewal.", "Terms of Use", "Privacy Policy", "Restore purchases"]
TFL = r"""()=>{var S=document.querySelector('#paywall:not([hidden]) .pwes'), t=function(e){return e?(e.textContent||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').trim():'';}, vis=function(e){if(!e) return false; var r=e.getBoundingClientRect(), c=getComputedStyle(e); return r.width>0&&r.height>0&&c.visibility!=='hidden'&&c.display!=='none';};
 var q=function(s){return S?S.querySelector(s):null;}, words=[]; if(S) [].forEach.call(S.querySelectorAll('h2,.pwd-sub,.one-ok,#pwgo,.one-pr,.one-all,.pwelegal,.pwelinks a,.pwplan,.pwd-term,#pwfree'),function(e){if(vis(e)) words.push(t(e));});
 var small=S?[].filter.call(S.querySelectorAll('button,a'),vis).filter(function(e){var r=e.getBoundingClientRect(); return r.height<44||r.width<44;}).map(t):[], out=S?[].filter.call(S.querySelectorAll('h2,.pwd-sub,button,a,.one-ok,.one-pr,.pwelegal'),vis).filter(function(e){var r=e.getBoundingClientRect(); return r.left<0||r.right>innerWidth+.5||r.bottom>innerHeight+.5||e.scrollWidth>e.clientWidth+1;}).map(t):[];
 var fs=function(e){return parseFloat(getComputedStyle(e).fontSize);}, b=q('.one-pr b'), rest=S?[].filter.call(S.querySelectorAll('h2,.pwd-sub,.pwd-edit,.one-ok,#pwgo,.one-pr,.one-all,.pwelegal,.pwelinks a'),vis).map(fs):[];
 var pill=document.getElementById('scanpill');
 return {price:b&&vis(b)?t(b):'', big:!!b&&fs(b)>=1.8*fs(q('.one-pr'))&&fs(b)>=1.1*Math.max.apply(null,rest),
  up:!!S, one:!!S&&S.classList.contains('pwd-one'), d:!!S&&S.classList.contains('pwd'), words:words, who:t(q('.pwd-who')), edit:t(q('.pwd-edit')), go:t(q('#pwgo')), off:q('#pwgo')?q('#pwgo').disabled:null, msg:vis(q('#pwm'))?t(q('#pwm')):'', small:small, out:out, scroll:S?S.scrollHeight-S.clientHeight:0,
  state:document.getElementById('app').getAttribute('data-state'), pill:pill&&!pill.hidden&&pill.style.visibility!=='hidden'?t(pill):'', used:+(localStorage.getItem('addify-scans-life')||0), mark:localStorage.getItem('addify-tf'), box:document.getElementById('url').value, onb:!document.getElementById('onb').hidden,
  note:vis(document.getElementById('plannote'))?t(document.getElementById('plannote')):'', plan:t(document.querySelector('.pfplan')), pro:PRO}}"""
SHARE = "(u)=>{var f=function(){run(u);}; setTimeout(f,0);}"          # EngineBridge: the app calls run(link) with no tap on the page


def flags(**env): F.reload(dict(LIVE, CRATE_TRIAL_FIRST="all", **env)); return {k: F.flags(w, ex=e, ua=UA("1.2")) for k, w, e in (("ex", None, True), ("seen", None, False), ("own", "roham", True))}


class Phone(P.Phone):
    """tf: the switch as this phone meets it (False: off). net: what /free says ('fail', 'hang' or a dict). fl: its /onb/flags answers, changeable while it runs"""
    async def go(self, b, o, size=BIG, tf=True, net=None, fl=None, flate=0, init="", new=True, **k):
        self.fl, self.net, self.flate, self.based = fl if fl is not None else ON if tf else OFF, net or {"block": False, "seen": False}, flate, []
        async def hook(route, p):
            if p.startswith("/free/spent"): await route.fulfill(status=200, content_type="application/json", body='{"ok": true}'); return True
            if p.startswith("/free"):
                if self.net == "hang": self.hung.append(route); return True
                await (route.abort() if self.net == "fail" else route.fulfill(status=200, content_type="application/json", body=json.dumps(self.net))); return True
            if p.startswith("/onb/flags"):
                if self.flate: await asyncio.sleep(self.flate)
                if self.fl == "fail": await route.abort(); return True
                a = self.fl["own" if k.get("owner") else "ex" if "ex=1" in p else "seen"]; await route.fulfill(status=200, content_type="application/json", body=json.dumps(a)); return True
            if p.startswith(("/base", "/listen")): self.based.append(p)
            return False
        pics = {"cdninstagram.com": P.PICS["cdninstagram.com"], "sndcdn.com": P.PICS["i1.sndcdn.com"]}
        k["pwm"] = dict({"kc": 0}, **(k.get("pwm") or {})); k.setdefault("ua", UA("1.2"))
        await self.open(b, o, size, new=new, hook=hook, init=("window.ADDIFY_TF=1;" if tf else "") + init + "window.__mic=0; try{navigator.mediaDevices.getUserMedia=function(){window.__mic++; return new Promise(function(){});};}catch(e){}", pics=pics, **k); return self
    async def tf(self, ms=0): await self.pg.wait_for_timeout(ms); return await self.pg.evaluate(TFL)
    async def skip(self): await self.pg.wait_for_selector("#ob-skip"); await self.pg.wait_for_timeout(300); await self.pg.click("#ob-skip"); await self.pg.wait_for_timeout(500)
    async def find(self, k=60, ms=900): await self.pg.fill("#url", LG.CLIP % k); await self.pg.click("#gobtn"); await self.pg.wait_for_timeout(ms); return await self.tf()
    async def share(self, k=60, ms=900): await self.pg.wait_for_timeout(1600); await self.pg.evaluate(SHARE, LG.CLIP % k); await self.pg.wait_for_timeout(ms); return await self.tf()
    async def shot(self, name):
        if SHOTS: await self.pg.evaluate("()=>{document.getAnimations().forEach(function(a){try{if(a.effect&&a.effect.getTiming().iterations!==Infinity) a.finish();}catch(e){}});}"); await self.pg.wait_for_timeout(250); await self.pg.screenshot(path=os.path.join(SHOTS, name + ".png"))
    async def keep(self): return await self.pg.evaluate("()=>{var o={}; for(var i=0;i<localStorage.length;i++) o[localStorage.key(i)]=localStorage.getItem(localStorage.key(i)); return o;}")
    async def landed(self): await self.pg.wait_for_function("()=>document.getElementById('app').getAttribute('data-state')==='locked'&&!busy", timeout=30000); await self.pg.wait_for_timeout(300)
    async def practise(self, i=1):
        await self.pg.click("#ob-ex%d" % i)
        for s in ("#exshare", "#exshareto", "#exmore", "#exaddify"): await self.pg.wait_for_timeout(480); await self.pg.click(s)
        await self.pg.wait_for_selector("#demoend button"); await self.pg.wait_for_timeout(700)
    async def end(self, name, ok, got=""): check(name, ok and not self.errs, [got, self.errs, self.evs[-12:]]); await self.done()


def tf_evs(p): return [e for e in p.evs if e.startswith("tf_")]
def is_one(s, words=None): return s["big"] and s["price"] == (words or WORDS)[4].split("then ")[1] and s["up"] and s["one"] and s["words"] == (words or WORDS) and not s["small"] and not s["out"] and s["scroll"] <= 0
def free(s, left="3 left"): return not s["up"] and s["mark"] is None and s["pill"] == left


# ------------------------------------------------------------------ the switch and the server's half, no browser
async def switch(b, o):
    F.reload(LIVE); base = json.dumps(F.flags(None)), json.dumps(F.flags("roham", ex=False))
    for v in (None, "", "0", "off", "yes", "owner"):
        F.reload(dict(LIVE, **({} if v is None else {"CRATE_TRIAL_FIRST": v, "CRATE_TRIAL_BTN": "Try for $0.00"})))
        check("switch %r: nobody, and the answer is the same byte for byte" % v, (json.dumps(F.flags(None)), json.dumps(F.flags("roham", ex=False))) == base and F.trial_first("roham") is False)
    F.reload(dict(LIVE, CRATE_TRIAL_FIRST="owners")); a, c = F.flags(None), F.flags("roham")
    check("owners: an owner's phone only", json.dumps(a) == base[0] and c["trial_first"] == "owner" and c["trial_btn"] == "Start free trial")
    for v in ("1", "all", " ALL "):
        F.reload(dict(LIVE, CRATE_TRIAL_FIRST=v)); a = F.flags(None, ua=UA("1.2")); check("%r: everyone on 1.2" % v, a["trial_first"] is True and a["trial_btn"] == "Start free trial")
    F.reload(dict(LIVE, CRATE_TRIAL_FIRST="all")); on = lambda ua, who=None: F.trial_first(who, ua)
    check("from 1.2 up", all(on(UA(v)) is True for v in ("1.2", "1.2.0", "1.2.1", "1.3", "1.10", "2.0")), [on(UA(v)) for v in ("1.2", "1.2.0", "1.2.1", "1.3", "1.10", "2.0")])
    for name, ua in (("1.0", UA("1.0")), ("1.1", UA("1.1")), ("1.1.9", UA("1.1.9")), ("a browser", P.UA.split(" Addify")[0]), ("Android", "Mozilla/5.0 (Linux; Android 16) Chrome/140 Mobile Safari/537.36 Addify-Android/1.2"), ("no version", UA("")), ("an odd one", UA("1.2x")), ("nothing", None)):
        check("%s: the answer is the same byte for byte" % name, on(ua) is False and json.dumps(F.flags(None, ua=ua)) == base[0], on(ua))
    check("an owner's phone on 1.1 can still look at it", on(UA("1.1"), "roham") == "owner" and on(UA("1.2"), "roham") is True)
    for m, yes, no in (("1.1", "1.1", "1.0"), ("1.3", "1.3", "1.2"), ("0", "1.0", ""), ("", "1.2", "1.1"), ("soon", "1.2", "1.1"), ("1.2.0", "1.2", "1.1")):
        F.reload(dict(LIVE, CRATE_TRIAL_FIRST="all", CRATE_TRIAL_FIRST_MIN=m)); check("lowest version %r: %s yes, %s no" % (m, yes, no or "a browser"), on(UA(yes)) is True and on(UA(no)) is False)
    for w, want in (("Try it free", "Try it free"), ("Try for $0.00", "Start free trial"), ("Try for 0 \u20ac", "Start free trial"), ("  Start free trial ", "Start free trial"), ("", "Start free trial"), ("x" * 29, "Start free trial"), ("a\nb", "Start free trial")):
        F.reload(dict(LIVE, CRATE_TRIAL_FIRST="all", CRATE_TRIAL_BTN=w)); check("the button's words %r -> %r" % (w[:20], want), F.flags(None, ua=UA("1.2"))["trial_btn"] == want)


async def server(b, o):
    t = tempfile.mkdtemp(prefix="tf1229-"); K.MADE.append(t)
    os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(t, "c.json"), "ADDIFY_FIXQUEUE": os.path.join(t, "q.jsonl"), "CRATE_PERSIST_CACHE": "0", "PORT": "8991", "ADDIFY_X_ALERT": "0", "CRATE_TIMING": os.path.join(t, "tlog.jsonl")})
    import hashlib, owners, server as S, sharelink as SL
    CODE = "addify-owner-" + "T" * 43; owners.reload({"ADDIFY_OWNER_KEYS": "tester:" + hashlib.sha256(CODE.encode()).hexdigest()})

    def page(cookie="", v="1.2"):
        class H: pass
        h = H(); h.wfile = io.BytesIO(); h.headers = dict({"Cookie": cookie} if cookie else {}, **({"User-Agent": UA(v)} if v else {})); h.send_response = h.send_header = lambda *a: None; h.end_headers = lambda: None
        S.H._send_page(h) if hasattr(S, "H") else next(v for v in vars(S).values() if isinstance(v, type) and "_send_page" in vars(v))._send_page(h); return h.wfile.getvalue()
    raw = open(S.PAGE, "rb").read(); stamp = lambda x: raw.replace(b"<script>", ('<script>window.ADDIFY_BUILD="%s";%s</script><script>' % (S._page_build(), x)).encode(), 1)
    S.ONBF.reload({}); check("off: the page goes out byte for byte as before", page() == stamp("") and page("addify_o=" + CODE) == stamp("") and b"ADDIFY_TF=1" not in page())
    S.ONBF.reload({"CRATE_TRIAL_FIRST": "owners"}); check("owners: only an owner's page says so", page() == stamp("") and page("addify_o=" + CODE) == stamp("window.ADDIFY_TF=1;"))
    S.ONBF.reload({"CRATE_TRIAL_FIRST": "all"}); check("all: every page for 1.2 says so, in its first line; 1.1, 1.0 and a browser get today's page", page() == stamp("window.ADDIFY_TF=1;") and page().index(b"ADDIFY_TF=1") < page().index(b"</script>") and page(v="1.1") == page(v="1.0") == page(v=None) == stamp(""))
    now = 1.8e9; S._FREE_SPENT.clear(); S.ONBF.reload({}); a = S._free_guard("/free", "203.0.113.9", now)
    S.ONBF.reload({"CRATE_TRIAL_FIRST": "all"}); c = S._free_guard("/free", "203.0.113.9", now); S._free_guard("/free/spent", "203.0.113.9", now); d = S._free_guard("/free", "203.0.113.9", now + 60); e = S._free_guard("/free", "203.0.113.9", now + 8 * 86400)
    u = S._free_guard("/free", "unknown", now); S.ONBF.reload({}); z = S._free_guard("/free", "203.0.113.9", now + 60)
    check("/free: off, today's answer; on, it also says whether this network used free scans up this week, and an unknown network counts as yes", a == {"block": False} and z == {"block": False} and c == {"block": False, "seen": False} and d == {"block": False, "seen": True} and e["seen"] is False and u["seen"] is True, [a, c, d, e, u, z])
    F.reload({"CRATE_FREE_SCANS": "4"}); x = SL._free_scans(); F.reload({"CRATE_TRIAL_FIRST": "all"}); y = SL._free_scans(); F.reload({"CRATE_TRIAL_FIRST": "owners"}); w = SL._free_scans()
    read = lambda n: re.sub(r"<[^>]+>", " ", open(os.path.join(HERE, "pages", n), encoding="utf-8").read()); t, m = read("terms.html"), read("home.html")
    check("the Terms and the website promise nobody 3 free scans without the trial beside it", "Every new user gets" not in t and "either 3 free scans or a free trial" in t and all("free trial" in m[i.start():i.start() + 60] for i in re.finditer(r"\b\d+ (free )?scans", m)) and "3 scans" not in m, [m[i.start() - 40:i.start() + 60] for i in re.finditer(r"\b\d+ (free )?scans", m)])
    check("the friend's page stops offering free scans while new people get none", x == " &middot; 4 free scans" and y == "" and w == " &middot; 3 free scans", [x, y, w]); owners.reload({}); F.reload(LIVE)


# ------------------------------------------------------------------ the first run, Home, scan, Listen, share
async def first(b, o):
    async def run(size, tag):
        p = await Phone().go(b, o, size); s = await p.tf(); check(tag + " a new phone: the first run opens, and it's marked new", s["onb"] and s["mark"] == "new" and not s["up"], s)
        await p.practise(1); t = await p.js("()=>document.getElementById('demoend').innerText.replace(/\\s+/g,' ').trim()"); check(tag + " the practice reel's answer leads on", "Try my own reel" in t, t)
        await p.pg.click("#demogo"); s = await p.tf(900); await p.shot("trial-paywall-first-run-%dx%d" % size[:2])
        check(tag + " it ends on the one-plan paywall: every word, nothing cut, nothing small, no scrolling, no free button", is_one(s) and "free scan" not in " ".join(s["words"]).lower() and not s["off"], s)
        r = await p.js("()=>{var a=document.querySelector('.pwd-reel').getBoundingClientRect(), c=document.querySelector('.pwd-cov').getBoundingClientRect(), x=document.querySelector('#pwx').getBoundingClientRect(); return [a.height,c.width,c.top-x.top,document.querySelector('.pwd-pic img').naturalWidth>200]}")
        check(tag + " the reel they just tried, and its cover clear of the X", r[0] > 190 and r[1] > 100 and r[3], r)
        await p.pg.click("#pwx"); s = await p.tf(700); await p.shot("trial-home-%dx%d" % size[:2])
        check(tag + " the X lands on Home, where the pill says 3 days free", not s["up"] and s["state"] == "idle" and s["pill"] == "3 days free" and s["used"] == 0, s)
        check(tag + " counted once each", tf_evs(p) == ["tf_new", "tf_open_run", "tf_close"] and p.evs.count("pw_open") == 1 and "onb_pw_open" not in p.evs and "onb_pw_not_now" not in p.evs, p.evs)
        await p.pg.click("#tb-prof"); s = await p.tf(300); await p.shot("trial-profile-%dx%d" % size[:2]); check(tag + " Profile promises no free scans", "scan" not in s["plan"] and "Finds" in s["plan"], s["plan"])
        await p.pg.click("#upbtn"); s = await p.tf(900); check(tag + " Upgrade opens the same paywall", is_one(s) and tf_evs(p)[-1] == "tf_open_tap", s); await p.pg.click("#pwx"); await p.pg.click("#tb-home"); await p.pg.wait_for_timeout(400)
        for k in ("tb-search", "tb-lib"): await p.pg.click("#" + k); s = await p.tf(300); check(tag + " looking around is free: " + k, not s["up"], s)
        await p.pg.click("#tb-home"); s = await p.find(60); await p.shot("trial-paywall-%dx%d" % size[:2])
        check(tag + " a pasted link opens it, the link stays in the box, nothing is asked of the engine", is_one(s) and s["box"] == LG.CLIP % 60 and not p.based and tf_evs(p)[-1] == "tf_open_scan", [s, p.based]); await p.pg.click("#pwx"); s = await p.tf(500)
        check(tag + " closed: no scan starts, none is counted", s["state"] == "idle" and s["used"] == 0 and not p.based, s)
        await p.pg.fill("#url", ""); await p.pg.click("#go"); s = await p.tf(900); check(tag + " Listen opens it before the microphone is asked for", is_one(s) and await p.js("()=>window.__mic") == 0 and tf_evs(p)[-1] == "tf_open_mic", s); await p.pg.click("#pwx")
        s = await p.share(61); check(tag + " so does a shared reel, and it waits in the box", is_one(s) and s["box"] == LG.CLIP % 61 and not p.based and tf_evs(p)[-1] == "tf_open_share", [s, p.based])
        await p.pg.keyboard.press("Escape"); s = await p.tf(300); check(tag + " Escape closes it too", not s["up"], s); await p.end(tag + " no errors", True)
    yield run(BIG, "393:"); yield run(SE, "375:")
    async def other(size):
        p = await Phone().go(b, o, size); await p.skip(); s = await p.tf(); t = "%dx%d" % size[:2]; check(t + ": Skip goes to Home with no paywall", not s["up"] and s["pill"] == "3 days free", s)
        s = await p.find(60); w = [x for x in s["out"]]; check(t + ": the paywall has every word, nothing cut off sideways", s["words"] == WORDS and not s["small"], s); await p.shot("trial-paywall-" + t); await p.end(t + ": fits, or scrolls to the rest", s["scroll"] <= 0 or size[1] < 640, [s["scroll"], w])
    for z in ((320, 568, 20, 0), (360, 740, 24, 0), (390, 844, 47, 34), (440, 956, 62, 34)): yield other(z)
    async def slow():
        p = await Phone().go(b, o, pwm={"products": "never"}); await p.practise(1); t = await p.js("()=>document.querySelectorAll('#demoend [data-try]').length"); s = await p.tf()
        await p.end("the store silent through the first run: it ends on Instagram and TikTok, no paywall, no promise on the pill", t == 2 and not s["up"] and s["pill"] == "", [t, s])
    yield slow()
    async def modes():
        fl = flags(CRATE_ONB_TRIAL="skip"); F.reload(LIVE); p = await Phone().go(b, o, fl=fl); await p.skip(); s = await p.tf(700); await p.pg.click("#pwx"); s1 = await p.tf(500)
        await p.end("CRATE_ONB_TRIAL=skip: Skip leads to the same paywall, the X to Home", is_one(s) and not s1["up"] and s1["state"] == "idle" and "tf_open_run" in p.evs and "onb_pw_not_now" not in p.evs, [s, s1])
        fl = flags(CRATE_ONB_TRIAL="0", CRATE_TRIAL_OFFER="0"); F.reload(LIVE); p = await Phone().go(b, o, fl=fl); await p.practise(1); await p.pg.click("#demogo"); s = await p.tf(900); await p.end("it doesn't need the older trial switches", is_one(s), s)
        fl = flags(CRATE_ONB_SHORT="0", CRATE_ONB_EXAMPLES="0", CRATE_ONB_PAYWALL="1"); F.reload(LIVE); p = await Phone().go(b, o, fl=fl); await p.pg.click("#ob-next"); await p.pg.wait_for_timeout(600); await p.pg.click("#ob-go"); s = await p.tf(700); t = await p.js("()=>document.getElementById('onbbody').textContent"); s1 = await p.find(60)
        await p.end("the older first run: its card that offers free scans stays away, and the scan opens the paywall", not s["up"] and not s["onb"] and "free scan" not in t and is_one(s1), [s, t[:200], s1])
    yield modes()
    async def e2():
        fl = {k: {x: y for x, y in v.items() if x not in ("paywall_d", "pwd_ex")} for k, v in ON.items()}
        p = await Phone().go(b, o, fl=fl); await p.skip(); s = await p.find(60); await p.end("without paywall D the older look opens, both plans, no free button", s["up"] and not s["d"] and s["go"] == "Start 3-day free trial" and "tf_open_scan" in p.evs, s)
    yield e2()


async def plans(b, o):
    async def run(size, tag):
        p = await Phone().go(b, o, size); await p.skip(); await p.find(60); await p.press("#pwall"); s = await p.tf(400); await p.shot("trial-all-plans-%dx%d" % size[:2])
        a = await p.look(); t = a["tiles"]
        check(tag + " View all plans: today's paywall, both plans, yearly picked", s["up"] and not s["one"] and a["h"] == P.PAIR2[0] and a["sub"] == P.PAIR2[1] and [x["name"] for x in t] == ["Yearly", "Monthly"] and t[0]["on"] and t[0]["price"] == "$24.99" and t[1]["price"] == "$4.99" and a["term"] == P.term("year") and a["go"] == "Start 3-day free trial" and a["legal"] == P.REST, [s, a])
        check(tag + " nothing cut, small or scrolling, none of the one-plan lines left", not s["out"] and not s["small"] and s["scroll"] <= 0 and "No payment due now" not in s["words"] and "View all plans" not in s["words"], s)
        await p.press('.pwplan[data-i="1"]'); a = await p.look(100); check(tag + " monthly can be picked", a["term"] == P.term("month"), a["term"]); await p.press("#pwgo"); await p.pg.wait_for_timeout(300)
        check(tag + " counted: tf_all, then the plan they tapped", p.evs.count("tf_all") == 1 and "tf_buy" in p.evs and "pw_buy_monthly" in p.evs and "pw_cancel_monthly" in p.evs, p.evs)
        q = await Phone().go(b, o, size, tf=False, new=False); await q.js("()=>openPaywall()"); await q.pg.wait_for_timeout(700); x, y = await q.js(P.BOX), None; await q.done()
        p2 = await Phone().go(b, o, size); await p2.skip(); await p2.find(60); await p2.press("#pwall"); await p2.pg.wait_for_timeout(500); y = await p2.js(P.BOX); await p2.done()
        check(tag + " every box sits where today's paywall has it", x == y, [x, y]); await p.end(tag + " no errors", True)
    yield run(BIG, "393:"); yield run(SE, "375:")


# ------------------------------------------------------------------ buying, restoring, a paid phone, an expired one
async def buy(b, o):
    async def shared():
        p = await Phone().go(b, o, pwm={"buy": "success"}); await p.skip(); await p.share(60); await p.press("#pwgo"); await p.landed(); s = await p.tf(400)
        check("a shared reel scans by itself once the trial starts", not s["up"] and s["state"] == "locked" and s["used"] == 0 and s["mark"] is None and len([x for x in p.based if "0060" in x or "url=" in x]) == 1, [s, p.based])
        check("counted", [e for e in p.evs if e.startswith(("tf_", "pw_buy", "pw_paid"))] == ["tf_new", "tf_open_share", "pw_buy", "pw_buy_yearly", "tf_buy", "pw_paid_yearly", "tf_paid"], p.evs)
        await p.js("()=>goHome()"); s = await p.find(61, 200); await p.landed(); s = await p.tf(); check("then every scan is open", not s["up"] and s["used"] == 0 and s["state"] == "locked", s); await p.js("()=>goHome()"); s = await p.tf(500); check("the pill says Unlimited", s["pill"] == "Unlimited", s)
        ls = await p.keep(); await p.end("no errors", True)
        q = await Phone().go(b, o, ls=ls, pwm={"pro": True}, path="share?url=" + LG.CLIP % 64, wait=250); a = await q.js("()=>document.getElementById('app').getAttribute('data-state')"); await q.landed(); s = await q.tf()
        await q.end("a trial person's next cold share starts on the scan screen at once and never meets the paywall", a == "scanning" and not s["up"] and not tf_evs(q), [a, s])
        q = await Phone().go(b, o, ls=ls, pwm={"pro": False, "trial": 0}); s = await q.tf(); await q.find(65, 200); await q.landed(); s2 = await q.tf()
        await q.end("a trial that ran out without paying: the 3 free scans, as the app gives today", free(s) and s2["used"] == 1 and not s2["up"] and not tf_evs(q), [s, s2])
        q = await Phone().go(b, o, pwm={"pro": False, "trial": 0}); await q.skip(); s = await q.tf(400); await q.find(65, 200); await q.landed(); s2 = await q.tf()
        await q.end("the same after deleting the app and coming back: no second trial, so 3 free scans", free(s) and s2["used"] == 1 and tf_evs(q) in (["tf_notrial"], ["tf_new", "tf_notrial"]), [s, s2])
    yield shared()
    async def run():
        p = await Phone().go(b, o, pwm={"buy": "success"}); await p.practise(1); await p.pg.click("#demogo"); await p.pg.wait_for_timeout(700); await p.press("#pwgo"); s = await p.tf(900)
        await p.end("the trial started at the end of the first run lands on Home, Unlimited", not s["up"] and s["state"] == "idle" and s["pill"] == "Unlimited" and not p.based and "tf_paid" in p.evs, s)
    yield run()
    async def held(how, msg, on):
        p = await Phone().go(b, o, pwm={"buy": how}); await p.skip(); await p.share(60); await p.press("#pwgo"); s = await p.tf(500); ok = s["up"] and s["one"] and s["msg"] == msg and s["off"] is (not on) and not p.based and s["words"][3] == "Start free trial"
        if how == "pending": await p.js("()=>{window.__pwm.pro=true; window.dispatchEvent(new CustomEvent('addify:entitlements'));}"); await p.landed(); ok = ok and len(p.based) == 1
        await p.end("buy ends %s: %s" % (how, "the reel scans when it is approved" if how == "pending" else "the paywall stays and says what happened"), ok, s)
    for h in (("cancelled", "", True), ("failed", "The purchase did not go through. Try again.", True), ("pending", "Your purchase is pending. Addify Plus turns on as soon as the App Store confirms it.", False)): yield held(*h)
    async def restore():
        p = await Phone().go(b, o, pwm={"restore": "active"}); await p.skip(); await p.share(60); await p.press("#pwr"); await p.landed(); s = await p.tf(); await p.end("Restore purchases with Plus on this Apple ID: the shared reel scans", not s["up"] and s["mark"] is None and len(p.based) == 1, s)
    yield restore()
    async def paid(name, **k):
        p = await Phone().go(b, o, **k); s0 = await p.tf(); await p.js("()=>{try{if(onbOpen()) onbDone();}catch(e){}}"); s = await p.share(60, 200); await p.landed(); s2 = await p.tf()
        await p.end(name, s0["pill"] in ("Unlimited", "") and not s2["up"] and s2["used"] == 0 and not tf_evs(p) and s2["mark"] is None and "pw_open" not in p.evs, [s0, s2])
    yield paid("a paid person on a new or wiped phone: never sees it", pwm={"pro": True}); yield paid("a person the mark says is new, who has Plus by now (bought on another phone)", pwm={"pro": True}, ls={"addify-tf": "new", "addify-onboarded": "1"})
    async def two():
        p = await Phone().go(b, o, pwm={"buy": "success"}); await p.skip(); await p.share(60); await p.share(61); await p.press("#pwgo"); await p.landed(); s = await p.tf()
        await p.end("two reels shared while it's up: the newest one scans, once", len(p.based) == 1 and "0061" in p.based[0] or (len(p.based) == 1 and p.based[0].endswith(LG.CLIP % 61)) or (len(p.based) == 1 and (LG.CLIP % 61).split("/")[-1] in p.based[0]), p.based)
    yield two()
    async def tap():
        p = await Phone().go(b, o, pwm={"buy": "success"}); await p.skip(); await p.pg.fill("#url", LG.CLIP % 60); await p.js("()=>{var o=openPaywall; openPaywall=function(){var r=o.apply(null,arguments); return r;};}"); await p.pg.click("#gobtn"); await p.pg.wait_for_selector("#pwgo:not([disabled])")
        x = await p.pg.evaluate("()=>{var r=document.getElementById('pwgo').getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]}"); await p.pg.mouse.click(*x); await p.pg.wait_for_timeout(150); s = await p.tf()
        await p.end("a tap already on its way when it opens starts nothing", s["up"] and "tf_buy" not in p.evs, s)
    yield tap()


# ------------------------------------------------------------------ people who already have the app
async def old(b, o):
    async def run(name, left="3 left", used=0, **k):
        k.setdefault("new", True); p = await Phone().go(b, o, **k); await p.js("()=>{if(onbOpen()) onbDone(); var u=document.getElementById('updsheet'); if(u) u.remove();}"); s = await p.tf(300); await p.find(60, 200); await p.landed(); s2 = await p.tf()
        await p.end("already using it (%s): the free scans, no paywall" % name, free(s, left) and not s2["up"] and s2["used"] == used + 1 and not [e for e in tf_evs(p) if e != "tf_new"] and "pw_open" not in p.evs, [s, s2])
    yield run("opened the app once, never scanned", new=False)
    for key in ("addify-onb3", "addify-theme", "crate-saved"): yield run("only %s on the phone" % key, ls={key: "[]" if key == "crate-saved" else "1"})
    yield run("one scan used", "2 left", 1, new=False, ls={"addify-scans-life": "1"}, pwm={"kc": 1})
    yield run("reinstalled after one scan: the Keychain knows", "2 left", 1, pwm={"kc": 1})
    yield run("a build that keeps no Keychain count", pwm={"kc": "bad"}); yield run("a store that says nothing about it", pwm={"kc": None})
    yield run("this network used free scans up this week", net={"block": False, "seen": True}); yield run("our own record didn't answer", net="fail"); yield run("an older server's answer", net={"block": False})
    yield run("the 1.0 app", ua=P.UA.replace("Addify-iOS/1.1", "Addify/1.0"))
    yield run("the page moved to another of our servers", path="?moved=1&engine=" + o)
    async def spent():
        p = await Phone().go(b, o, net={"block": True, "seen": True}); await p.js("()=>{if(onbOpen()) onbDone();}"); s = await p.find(60); a = await p.look()
        await p.end("a network over the limit starts with none, as today: today's paywall, both plans", s["up"] and not s["one"] and len(a["tiles"]) == 2 and not tf_evs(p), [s, a["words"]])
        p = await Phone().go(b, o, new=False, ls={"addify-scans-life": "3"}, pwm={"kc": 3}); s = await p.find(60); await p.end("3 of 3 used: today's paywall", s["up"] and not s["one"] and s["pill"] == "None left" and not tf_evs(p), s)
        p = await Phone().go(b, o, pwm={"kc": 3}); await p.js("()=>{if(onbOpen()) onbDone();}"); s = await p.find(60); await p.end("reinstalled with none left: today's paywall", s["up"] and not s["one"] and not tf_evs(p), s)
    yield spent()
    async def next_day():
        p = await Phone().go(b, o); await p.skip(); await p.find(60); await p.pg.click("#pwx"); ls = await p.keep(); await p.done()
        q = await Phone().go(b, o, ls=ls); s = await q.tf(); s2 = await q.find(60); await q.end("a new person who said no is still new the next day: Home, and the paywall when they scan", not s["up"] and not s["onb"] and s["pill"] == "3 days free" and is_one(s2) and "tf_new" not in q.evs, [s, s2])
        q = await Phone().go(b, o, pwm={"kc": 0}); await q.skip(); s2 = await q.find(60); await q.end("and after deleting the app and coming back", is_one(s2), s2)
    yield next_day()


# ------------------------------------------------------------------ it lets go when it can't be sure
async def open_(b, o):
    async def run(name, ev=(), cap=True, left="2 left", **k):
        p = await Phone().go(b, o, init="window.__cap=1;", **k); await p.js("()=>{TF_CAP=1500; if(onbOpen()) onbDone();}"); s0 = await p.tf(); s = await p.find(60, 700)
        waits = s["note"] == "Checking your plan..." and not s["up"]; await p.landed(); s2 = await p.tf(); await p.js("()=>{trialOff(); PIN_DUE=false; goHome();}"); s3 = await p.tf(700); await p.find(61, 200); await p.landed(); s4 = await p.tf()
        await p.end("%s: the scan goes, counted as today, and it stays that way" % name, (waits or not cap) and s2["used"] == 1 and s2["mark"] is None and s3["pill"] == left and s4["used"] == 2 and not any(x["up"] for x in (s0, s, s2, s4)) and set(ev) <= set(tf_evs(p)) and "pw_open" not in p.evs, [s0, s, s2, s3, s4])
    yield run("no prices", ["tf_slow"], pwm={"products": "never"}); yield run("the store refuses", ["tf_slow"], pwm={"products": "fail"}); yield run("an empty list", ["tf_slow"], pwm={"products": "empty"}); yield run("a price list that makes no sense", ["tf_slow"], pwm={"products": "garbage"})
    yield run("no trial for this Apple ID", ["tf_notrial"], cap=False, pwm={"trial": 0}); yield run("our flags didn't come", cap=False, fl="fail"); yield run("our record hangs", ["tf_slow"], net="hang"); yield run("the Keychain hangs", ["tf_slow"], pwm={"kc": "never"})
    async def status():
        p = await Phone().go(b, o, pwm={"status": "never"}); await p.js("()=>{TF_CAP=1500; PRO_CAP=10000; if(onbOpen()) onbDone();}"); s = await p.find(60, 200); await p.landed(); s2 = await p.tf()
        await p.end("the store never says whether they have Plus: the scan goes, uncounted, as today", not s2["up"] and s2["used"] == 0 and "pw_open" not in p.evs, [s, s2])
    yield status()
    async def late():
        p = await Phone().go(b, o, pwm={"products": 2500}, wait=600); await p.js("()=>{if(onbOpen()) onbDone();}"); s = await p.find(60, 600); await p.pg.wait_for_selector("#paywall:not([hidden])"); s2 = await p.tf(700)
        await p.end("prices a little late: it waits with Checking your plan..., then opens", s["note"] == "Checking your plan..." and is_one(s2) and not s2["note"] and not p.based, [s, s2])
        p = await Phone().go(b, o, pwm={"products": 2500}, wait=600); await p.js("()=>{if(onbOpen()) onbDone();}"); await p.pg.click("#go"); await p.pg.wait_for_selector("#paywall:not([hidden])"); s = await p.tf(700); await p.end("Listen waits the same way", is_one(s) and await p.js("()=>window.__mic") == 0, s)
        p = await Phone().go(b, o, pwm={"products": 2500}, wait=600); await p.js("()=>{if(onbOpen()) onbDone();}"); await p.pg.click("#go"); await p.pg.wait_for_timeout(200); await p.pg.click("#tb-lib"); s = await p.tf(3500); await p.end("Listen tapped, then another tab: nothing pops up over it", not s["up"] and await p.js("()=>window.__mic") == 0, s)
    yield late()
    async def android():
        for name, k in (("Android", {"plat": "android"}), ("a browser", {"init": "Object.defineProperty(window,'webkit',{get:function(){return undefined;},set:function(){}});"})):
            p = await Phone().go(b, o, **k); await p.js("()=>{if(onbOpen()) onbDone();}"); s = await p.tf(); await p.find(60, 200); await p.landed(); s2 = await p.tf()
            await p.end("%s: as today" % name, not s2["up"] and s2["mark"] is None and not tf_evs(p) and s["pill"] == ("3 left" if name == "Android" else ""), [s, s2])
    yield android()
    async def clock():
        for d in (400, -400):
            p = await Phone().go(b, o, init="(function(){var D=Date.now; Date.now=function(){return D()+%d*864e5;};})();" % d); await p.skip(); s = await p.find(60); await p.end("the phone's clock %+d days: the same" % d, is_one(s), s)
    yield clock()
    async def promised():
        p = await Phone().go(b, o, pwm={"kc": "never"}); await p.practise(1); await p.pg.click("#demogo"); s = await p.tf(900); await p.js("()=>tfKept({used:0})"); await p.pg.click("#pwfree"); s2 = await p.tf(500); await p.find(60, 200); await p.landed(); s3 = await p.tf()
        await p.end("free scans offered while it wasn't settled yet: they stay theirs", any("Start with 3 free scans" in w for w in s["words"]) and free(s2) and s3["used"] == 1 and not s3["up"], [s, s2, s3])
    yield promised()


# ------------------------------------------------------------------ a share into the closed app
async def share(b, o):
    async def cold(name, ls=None, ok=True, **k):
        p = await Phone().go(b, o, path="share?url=" + LG.CLIP % 60, wait=250, ls=ls, **k); st = []
        for _ in range(12): st.append(await p.js("()=>document.getElementById('app').getAttribute('data-state')")); await p.pg.wait_for_timeout(120)
        if ok:
            await p.pg.wait_for_selector("#paywall:not([hidden])"); s = await p.tf(800); await p.js("()=>{window.__pwm.buy='success';}"); await p.press("#pwgo"); await p.landed(); s2 = await p.tf()
            await p.end(name, "scanning" not in st and is_one(s) and s["box"] == LG.CLIP % 60 and not s["onb"] and len(p.based) == 1 and s2["used"] == 0 and "tf_open_share" in p.evs, [st, s["words"], s["box"], s["onb"], s2["used"], p.based])
        else: await p.landed(); s = await p.tf(); await p.end(name, not s["up"] and s["used"] == 1 and not [e for e in tf_evs(p) if e != "tf_slow"], [st, s])
    yield cold("the very first open is a share: the paywall, never a scan screen first, and the reel scans once the trial starts"); yield cold("the same with our answer a second late", flate=1.0)
    yield cold("a new person's later share into the closed app", ls={"addify-tf": "new", "addify-onboarded": "1", "addify-pin-shown": "1"}); yield cold("the same, prices two seconds late", ls={"addify-tf": "new", "addify-onboarded": "1"}, pwm={"products": 2000})
    yield cold("somebody who already has the app: the scan runs at once", ls={"addify-onboarded": "1", "addify-pin-shown": "1"}, ok=False); yield cold("a network with a record, on the very first open: it scans", ok=False, pwm={"kc": 0}, net={"block": False, "seen": True})
    async def off():
        p = await Phone().go(b, o, tf=False, path="share?url=" + LG.CLIP % 60, wait=250, flate=1.5); a = await p.js("()=>document.getElementById('app').getAttribute('data-state')"); await p.pg.wait_for_timeout(500); n = len(p.based); await p.landed(); s = await p.tf()
        await p.end("switch off: a brand new phone's first share starts at once, before our answer is in", a == "scanning" and n == 1 and s["used"] == 1 and not tf_evs(p) and s["mark"] is None, [a, n, s])
    yield off()


# ------------------------------------------------------------------ the switch turned while the app is open
async def flip(b, o):
    async def off():
        p = await Phone().go(b, o); await p.skip(); s = await p.find(60); p.fl = OFF; await p.pg.click("#pwx"); s1 = await p.tf(700); await p.pg.click("#gobtn"); await p.landed(); s2 = await p.tf()
        await p.end("turned off while the paywall is up: after the X the pill says 3 left and the next scan goes", is_one(s) and free(s1) and s2["used"] == 1 and not s2["up"], [s1, s2])
        p = await Phone().go(b, o); await p.skip(); p.fl = OFF; await p.js("()=>document.dispatchEvent(new Event('visibilitychange'))"); s = await p.tf(500); ls = await p.keep(); await p.end("turned off while the app was in the background: seen on return", free(s), s)
        q = await Phone().go(b, o, ls=ls); s = await q.tf(); await q.end("and on again later: they were given free scans, so they keep them", free(s), s)
        p = await Phone().go(b, o); await p.skip(); s = await p.tf(); ls = await p.keep(); await p.done(); q = await Phone().go(b, o, ls=ls, tf=False); s1 = await q.tf(); ls1 = await q.keep(); await q.done(); r = await Phone().go(b, o, ls=ls1); s2 = await r.tf(); await r.find(60, 200); await r.landed(); s3 = await r.tf()
        await r.end("on, then off across a fresh launch, then on: Home showed them 3 left, so the 3 scans stay theirs", s["mark"] == "new" and s["pill"] == "3 days free" and free(s1) and free(s2) and s3["used"] == 1 and not s3["up"] and "pw_open" not in r.evs, [s, s1, s2, s3])
    yield off()
    async def on():
        p = await Phone().go(b, o, tf=False); await p.skip(); p.fl = ON; await p.js("()=>document.dispatchEvent(new Event('visibilitychange'))"); s = await p.tf(500); ls = await p.keep(); await p.find(60, 200); await p.landed(); s2 = await p.tf(); await p.end("turned on while a new person has the app open: nothing changes for them", free(s) and s2["used"] == 1 and not s2["up"] and not tf_evs(p), [s, s2])
        q = await Phone().go(b, o, ls=ls); s = await q.tf(); await q.end("nor the next day: they already have the app", free(s) and not tf_evs(q), s)
    yield on()
    async def spent():
        p = await Phone().go(b, o); await p.skip(); await p.find(60); await p.js("()=>{window.__pwm.trial=0;}"); await p.pg.click("#pwx"); s = await p.tf(700); await p.end("the trial went on another phone meanwhile: the free scans", free(s) and "tf_notrial" in p.evs, s)
    yield spent()


async def words(b, o):
    async def run(price, amount):
        p = await Phone().go(b, o, pwm={"price": ["$4.99", 4.99, price, amount]}); await p.skip(); s = await p.find(60); w = price.replace("\u00a0", " ") + " a year"
        await p.end("%s: what's billed is the biggest thing said on it, whole, and nothing on it is a zero" % price, s["one"] and s["big"] and s["price"] == w and s["words"][3:5] == ["Start free trial", "3 days free, then " + w] and not s["out"] and s["scroll"] <= 0 and not re.search(r"\b0[.,]00", " ".join(s["words"])), s)
    for r in (("$24.99", 24.99), ("\u00a323.99", 23.99), ("24,99\u00a0\u20ac", 24.99), ("\u00a54,000", 4000), ("\u20b92,499.00", 2499), ("KWD\u00a07.990", 7.99), ("TSh\u00a064,900.00", 64900), ("\u0662\u0664\u066b\u0669\u0669 US$", 24.99)): yield run(*r)
    async def zero():
        fl = flags(CRATE_TRIAL_BTN="Try for $0.00"); F.reload(LIVE); p = await Phone().go(b, o, fl=fl); await p.skip(); s = await p.find(60); await p.end("the old Try for $0.00 setting changes nothing", is_one(s), s)
    yield zero()
    async def versions():
        for v, tf in (("1.0", False), ("1.1", False), ("1.2", True)):
            F.reload(dict(LIVE, CRATE_TRIAL_FIRST="all")); on = F.trial_first(None, UA(v)); fl = {"ex": F.flags(None, ua=UA(v)), "seen": F.flags(None, ex=False, ua=UA(v))}; F.reload(LIVE)
            p = await Phone().go(b, o, fl=fl, tf=on, ua=UA(v)); await p.js("()=>{if(onbOpen()) onbDone(); var u=document.getElementById('updsheet'); if(u) u.remove();}"); s0 = await p.tf(300); s = await p.find(60, 700)
            if not tf: await p.landed(); s = await p.tf()
            await p.end("switch on for all, app %s: %s" % (v, "the trial" if tf else "3 free scans, as today"), on is tf and (s0["pill"] == "3 days free" and is_one(s) if tf else free(s0) and s["used"] == 1 and not s["up"] and not tf_evs(p)), [on, s0, s])
    yield versions()
    async def other():
        p = await Phone().go(b, o, pwm={"one": "month"}); await p.skip(); s = await p.find(60); await p.end("only the monthly plan has a trial: that one, in its own words", s["one"] and s["words"][4] == "3 days free, then $4.99 a month", s["words"])
        p = await Phone().go(b, o, init="window.__wk=1;"); await p.js("()=>{var h=window.webkit.messageHandlers.addifyStore,f=h.postMessage;h.postMessage=function(m){return f(m).then(function(r){return m.op==='products'?r.map(function(q){return Object.assign({},q,{trial:'1 week free',trialValue:1,trialUnit:'week'});}):r;});}; tfStore();}"); await p.skip(); s = await p.find(60)
        await p.end("another trial length says so everywhere", s["one"] and s["words"][0] == "Try Addify free for 1 week" and s["words"][4] == "1 week free, then $24.99 a year", s["words"])
    yield other()


# ------------------------------------------------------------------ the owners' look, and Delete my data
async def owner(b, o):
    async def replay(size):
        F.reload(dict(LIVE, CRATE_TRIAL_FIRST="owners")); own = {"own": F.flags("roham"), "ex": F.flags("roham"), "seen": F.flags("roham", ex=False)}
        p = await Phone().go(b, o, size, fl=own, owner=True, new=False); s0 = await p.tf(); await p.pg.click("#tb-prof"); await p.pg.click("#pfonbre"); await p.pg.wait_for_selector("#ob-ex1"); await p.pg.wait_for_timeout(500); await p.practise(1); await p.pg.click("#demogo"); s = await p.tf(900); await p.pg.click("#pwx"); s1 = await p.find(60); await p.pg.click("#pwx"); s2 = await p.share(61)
        n = [e for e in p.evs if e.startswith(("tf_", "pw_", "pwd_"))]; await p.pg.click("#pwx"); await p.js("()=>{TF_PRE=performance.now()-1;}"); await p.find(60, 200); await p.landed(); s3 = await p.tf()
        await p.end("an owner's Replay onboarding: the first run, then a scan and a share meet the paywall, none of it counted, and ten minutes later scans are open again", s0["pill"] == "Unlimited" and is_one(s) and is_one(s1) and is_one(s2) and not n and not s3["up"], [s0, s, s1, s2, n, s3])
        p = await Phone().go(b, o, size, fl=own, owner=True, new=False); await p.find(60, 200); await p.landed(); await p.js("()=>goHome()"); await p.pg.click("#tb-prof"); await p.pg.click("#pfpw"); s = await p.tf(900); await p.end("Show paywall is the new one; an owner's scans are never stopped", is_one(s) and not [e for e in p.evs if e.startswith(("tf_", "pw_"))], s)
        p = await Phone().go(b, o, size, fl=own, owner=True, new=False, pwm={"trial": 0}); await p.pg.click("#tb-prof"); await p.pg.click("#pfpw"); s = await p.tf(900); await p.end("an owner whose Apple ID has no trial left sees today's paywall", s["up"] and not s["one"], s)
    yield replay(BIG)
    async def none():
        F.reload(dict(LIVE, CRATE_TRIAL_FIRST="owners")); fl = {"ex": F.flags(None), "seen": F.flags(None, ex=False)}
        p = await Phone().go(b, o, fl=fl, tf=False); await p.skip(); await p.find(60, 200); await p.landed(); s = await p.tf(); await p.end("owners only: everybody else is untouched", s["used"] == 1 and not s["up"] and not tf_evs(p), s)
    yield none()


async def data(b, o):
    async def run(name, want, **k):
        p = await Phone().go(b, o, **k); await p.js("()=>{if(onbOpen()) onbDone();}"); p.pg.on("dialog", lambda d: asyncio.ensure_future(d.accept())); await p.pg.click("#tb-prof"); await p.pg.wait_for_timeout(300); await p.pg.click("#pfdel"); await p.pg.wait_for_timeout(2500); await p.js("()=>{if(onbOpen()) onbDone();}"); s = await p.tf(600); k2 = await p.keep()
        await p.end(name, want(s, k2), [s, list(k2)])
    yield run("Delete my data on a phone that already had the app: free scans after it, and no mark of ours kept about it", lambda s, k: free(s) and "addify-tf" not in k, new=False)
    yield run("Delete my data by a new person: still new", lambda s, k: s["mark"] == "new" and s["pill"] == "3 days free")


PARTS = {"switch": switch, "server": server, "first": first, "plans": plans, "buy": buy, "old": old, "open": open_, "share": share, "flip": flip, "words": words, "owner": owner, "data": data}
ON = flags(); F.reload(LIVE); OFF = {"ex": F.flags(None), "seen": F.flags(None, ex=False), "own": F.flags("roham")}


async def main(parts=PARTS):
    from playwright.async_api import async_playwright
    if SHOTS: os.makedirs(SHOTS, exist_ok=True)
    pick = [s for s in os.environ.get("SEC", ",".join(parts)).split(",") if s in parts]; o = LG.Mock(P.HTML).start()
    async with async_playwright() as p:
        b = None; gate = asyncio.Semaphore(int(os.environ.get("JOBS", "3")))

        async def go(c):
            async with gate:
                try: await c
                except Exception as e: check("ran to the end", False, repr(e)[:600])
        for s in pick:
            t = time.time()
            if s in ("switch", "server"): await parts[s](None, o); print("-- %s %.0f s" % (s, time.time() - t), flush=True); continue
            if b is None: b = await p.chromium.launch(channel=os.environ.get("PW_BROWSER", "chrome"), headless=True, args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
            F.reload(LIVE); await asyncio.gather(*[go(c) async for c in parts[s](b, o)]); print("-- %s %.0f s" % (s, time.time() - t), flush=True)
        print("%d checks, %d fail" % (P.n, P.bad), flush=True)
        try: await asyncio.wait_for(b.close() if b else asyncio.sleep(0), 10)
        except asyncio.TimeoutError: pass
        K.clean(); os._exit(1 if P.bad else 0)

if __name__ == "__main__": asyncio.run(main())
