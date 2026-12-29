"""PAYWALL D 1226 (CRATE_PAYWALL_D): the full-screen paywall Roham picked ("D is the cleanest one", Sat 26 Dec 2026), one real reel beside
the exact edit it turned into. Offline page + mock engine + a stand-in store; nothing reaches live. With the switch off the page, its events and
the /onb/flags answer are compared with f1d9935, live when this was merged (read from git; once today's paywall is changed on purpose, move BASE).

Runs without the real reels (test_pwd_kit makes its own); the `real` part needs CRATE_ONB_EX_DIR with pwd.json.
Usage: PW_BROWSER=chrome CRATE_ONB_EX_DIR=... SEC=... /usr/bin/python3 test_paywall_d1226.py. In five runs, each under two minutes, and
all five again with PW_FIRST=year (yearly first and picked, CRATE_PW_FIRST; the default is monthly):
  SEC=switch,off,uses,locked    SEC=own,states,hands    SEC=sizes,motion,phone,real    SEC=said,early    SEC=turn,column"""
import asyncio, copy, json, os, re, subprocess, sys, time, types, urllib.parse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import onbflags as F
import test_promise_ledger as LG
import test_pwd_kit as K
BASE = "f1d9935ea7f8db5c2197f21daa97167206485eeb"
FIRST = "year" if os.environ.get("PW_FIRST") == "year" else "month"; OTHER = "month" if FIRST == "year" else "year"   # which plan is first and picked (CRATE_PW_FIRST): everything here runs either way
NAME, COST = {"month": "Monthly", "year": "Yearly"}, {"month": "$4.99", "year": "$24.99"}
def bare(k, price=""): return "%s per %s." % (price or COST[k], k)
def term(k, price=""): return "3 days free, then " + bare(k, price)
HTML = open(os.path.join(HERE, "crate.html"), encoding="utf-8").read()
REAL = os.environ.get("CRATE_ONB_EX_DIR", ""); DIR = K.folder()
ENV = {"CRATE_ONB_TRYIT": "all", "CRATE_ONB_EXAMPLES": "1", "CRATE_ONB_PAYWALL": "0", "CRATE_ONB_SHORT": "1", "CRATE_TRIAL_OFFER": "all", "CRATE_ONB_TRIAL": "skip", "CRATE_ONB_EX_DIR": DIR, "CRATE_PW_FIRST": FIRST}
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Addify-iOS/1.1"
YEARLY, MONTHLY = "com.addify.app.unlimited.yearly", "com.addify.app.unlimited.monthly"
BIG, SE = (393, 852, 54, 30), (375, 667, 20, 0)
PAIR1 = ("Shazam not finding that edit from Instagram?", "Addify finds exact edits, mashups and remixes.")
PAIR2 = ("Found the song but not the right version?", "Addify searches SoundCloud and YouTube for it.")
REST = "Auto-renews until cancelled. Cancel anytime in your Apple ID settings at least 24 hours before renewal."
READY = "Your exact edit is ready"
bad = n = 0


def check(name, ok, got=""):
    global bad, n
    n += 1; bad += 0 if ok else 1
    print("PASS" if ok else "FAIL", name, "" if ok else (got if isinstance(got, str) else json.dumps(got, default=str, ensure_ascii=False))[:700], flush=True)


def git(path):
    r = subprocess.run(["git", "show", BASE + ":engine/" + path], cwd=HERE, capture_output=True)
    return r.stdout.decode("utf-8") if not r.returncode else None


# ---- the store, shaped like StoreKitHandler (EngineWebView.swift). window.__pwm says what it answers and can change while the page runs
STORE = r"""window.ADDIFY_NATIVE={platform:'%(P)s',version:'1.1',share:true,store:true}; window.__calls=[];
(function(){var C=window.__pwm, never=function(){return new Promise(function(){});}, yes=function(x){return Promise.resolve(x);};
 var rows=function(){var p=C.price||['$4.99',4.99,'$24.99',24.99], t=C.trial===0?{}:{trial:'3 days free',trialValue:3,trialUnit:'day'};
   var a=[Object.assign({id:'%(Y)s',name:'Addify Plus Yearly',price:p[2],amount:p[3],period:'year'},t),Object.assign({id:'%(M)s',name:'Addify Plus Monthly',price:p[0],amount:p[1],period:'month'},t)];
   return C.one?a.filter(function(q){return q.period===C.one;}):a;};
 window.webkit={messageHandlers:{addify:{postMessage:function(){}},addifyStore:{postMessage:function(m){m=m||{}; window.__calls.push(m.op+(m.id?':'+m.id.split('.').pop():''));
   if(m.op==='status') return C.status==='never'?never():yes({pro:!!C.pro});
   if(m.op==='products'){var k=C.products; return k==='never'?never():k==='fail'?Promise.reject(new Error('x')):k==='empty'?yes([]):k==='garbage'?yes([{id:'a'},null,{price:'$1'}]):+k?new Promise(function(r){setTimeout(function(){r(rows());},+k);}):yes(rows());}
   if(m.op==='buy'){var b=C.buy||'cancelled'; if(b==='success') C.pro=true; return b==='never'?never():b==='reject'?Promise.reject(new Error('gone')):b==='success'?yes({pro:true,error:''}):b==='got'?yes({pro:false,error:''}):yes({pro:false,error:b});}
   if(m.op==='restore'){var r=C.restore||''; if(r==='active') C.pro=true; return r==='never'?never():r==='active'?yes({pro:true,error:''}):yes({pro:!!C.pro,error:r});}
   return yes({});}}}};})();"""
INSET = r"""document.addEventListener('DOMContentLoaded',function(){var s=document.createElement('style'); s.id='inset';
s.textContent='#onb,#paywall.pwe{--ob-st:%dpx;--ob-sb:%dpx}'; document.head.appendChild(s);});"""
# ---- answers with songs of their own. Reel pictures sit on Instagram's address shape (oe= says when it dies), covers on SoundCloud's
NOW = int(time.time())
def ig(name, days=4.0): return "https://scontent-iad3-1.cdninstagram.com/v/t51/%s.jpg?stp=dst-jpg&oe=%X&_nc_sid=8b3546" % (name, NOW + int(days * 86400))
def sc(name): return "https://i1.sndcdn.com/artworks-%s-t200x200.jpg" % name
def find(k, title, by, thumb="", art=None, song=None, handle="ledger.test", **ex):
    d = LG.crowned(k); url = "https://soundcloud.com/%s/up-%d" % (re.sub(r"\W+", "-", by).strip("-") or "x", k)
    d["exact"] = dict(d["exact"], title=title, uploader=by, url=url, art=sc("own%d" % k) if art is None else art, **ex)
    d.update(base_song=song or "Song %d" % k, base_artist="Artist %d" % k, thumb=ig("reel%d" % k) if thumb == "" else thumb, vkey="tt:70000000000000000%02d" % k, vid_ok=True, hunted=True,
             handle=handle, candidates=[dict(d["exact"])], closest={"kind": "crown", "url": url, "title": title}, links=[])
    return d
SECRET = find(63, "Zebra Vault Unheard Flip", "hush-uploader", song="Plain Song 63")
SCEN = {60: find(60, "Night Drive (Sped Up)", "own-uploader"), 61: find(61, "Second One (Slowed)", "second-uploader"), 63: SECRET, 64: dict(copy.deepcopy(SECRET), vkey="tt:7000000000000000064", url=LG.CLIP % 64, base_song="Plain Song 64"),
        65: find(65, "Nearly It (Slowed)", "near-uploader", vspeed=1.03), 66: find(66, "Zebra Vault Unheard Flip", "hush-uploader", thumb=ig("gone66"), song="Plain Song 66")}
for k, d in SCEN.items(): LG.SCEN[k] = {"final": d, "hold": 5200 if k == 64 else 200}
PICS = {"cdninstagram.com": K.png(300, 533, (40, 80, 120)), "i1.sndcdn.com": K.png(500, 500, (120, 80, 40)), "ytimg.com": K.png(640, 360, (90, 90, 90))}

LOOK = r"""()=>{var ov=document.getElementById('paywall'), S=ov&&ov.querySelector('.pwes'), q=function(s){return S?S.querySelector(s):null;};
 var t=function(e){return e?(e.textContent||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').trim():'';}, vis=function(e){if(!e) return false; var r=e.getBoundingClientRect(), c=getComputedStyle(e); return r.width>0&&r.height>0&&c.visibility!=='hidden'&&c.display!=='none';};
 var pic=function(e){return e?{src:e.currentSrc||e.src, ok:e.complete&&e.naturalWidth>0, alt:e.getAttribute('alt'), w:e.getBoundingClientRect().width}:null;}, v=q('video'), go=q('#pwgo'), fr=q('#pwfree');
 return {open:!!ov&&!ov.hidden, d:!!S&&S.classList.contains('pwd'), old:!!q('.pwecard'), h:t(q('#pwh')), sub:t(q('.pwd-sub')), who:t(q('.pwd-who')), edit:t(q('.pwd-edit')), by:t(q('.pwd-by')), lock:vis(q('.pwd-lock')),
  label:q('[role=img]')?q('[role=img]').getAttribute('aria-label'):'', reel:pic(q('.pwd-pic img')), cov:pic(q('.pwd-cov')), imgs:S?S.querySelectorAll('img').length:0, fade:!!q('.pwd-reel')&&getComputedStyle(q('.pwd-reel'),'::after').content!=='none',
  tiles:S?[].map.call(S.querySelectorAll('.pwplan'),function(e){return {name:t(e.querySelector('.tn')),price:t(e.querySelector('.tpr')),per:t(e.querySelector('.tper span')),save:t(e.querySelector('.tsv')),on:e.getAttribute('aria-checked')==='true',off:e.disabled,label:e.getAttribute('aria-label'),fs:parseFloat(getComputedStyle(e.querySelector('.tpr')).fontSize),cut:e.querySelector('.tpr').scrollWidth>e.querySelector('.tpr').clientWidth};}):[],
  wait:t(q('.pwewait')), term:vis(q('#pwterm'))?t(q('#pwterm')):'', legal:vis(q('#pwlegal'))?t(q('#pwlegal')):'', go:go?go.textContent:'', off:go?go.disabled:null, free:vis(fr)?t(fr):'', msg:vis(q('#pwm'))?t(q('#pwm')):'',
  links:S?[].map.call(S.querySelectorAll('.pwelinks a'),function(a){return [t(a),a.getAttribute('href'),a.getAttribute('target')];}):[], x:vis(q('#pwx'))?q('#pwx').getAttribute('aria-label'):'',
  video:v?{t:+v.currentTime.toFixed(2),paused:v.paused,muted:v.muted,inline:v.playsInline,shown:q('.pwd-pic').classList.contains('on'),src:v.getAttribute('src')||''}:null, focus:!!S&&S.contains(document.activeElement),
  state:document.getElementById('app').getAttribute('data-state'), scroll:S?S.scrollHeight-S.clientHeight:0, side:S?S.scrollWidth-S.clientWidth:0, words:t(S)};}"""
BOX = r"""()=>JSON.stringify(['.pwd-reel','.pwd-cov','h2','.pwd-sub','#pwb','.pwd-term','#pwgo','.pwelegal','#pwfree','.pwelinks a:nth-child(1)','.pwelinks a:nth-child(2)','.pwelinks a:nth-child(3)'].map(function(s){
 var e=document.querySelector('#paywall '+s); if(!e) return null; var r=e.getBoundingClientRect(); return [r.left,r.top,r.width,r.height].map(function(x){return Math.round(x*10)/10;});}))"""


class Phone:
    """one phone: its page, the events it sent, every request it made. k: ls (localStorage before the first load), pwm (the store), pics (address part: bytes, 404, 'html', 'hang' or seconds to wait), flags"""
    async def open(self, b, o, size=BIG, new=False, owner=False, plat="ios", ls=None, pwm=None, pics=None, flags=None, late=0, reduced=False, path="", wait=1500, touch=True, hook=None, init="", ua=None):
        self.o, self.reqs, self.hung = o, [], []
        self.ctx = c = await b.new_context(viewport={"width": size[0], "height": size[1]}, device_scale_factor=2, has_touch=touch, is_mobile=touch, color_scheme="dark", user_agent=ua or UA, reduced_motion="reduce" if reduced else "no-preference")
        first = dict({} if new else {"addify-onboarded": "1", "addify-pin-shown": "1", "addify-free-checked": "1"}, **({"addify-own": "1"} if owner else {}))
        first.update({k: v if isinstance(v, str) else json.dumps(v) for k, v in (ls or {}).items()})
        await c.add_init_script(init + "window.__pwm=" + json.dumps(pwm or {}) + ";" + STORE % {"P": plat, "M": MONTHLY, "Y": YEARLY} + INSET % size[2:] +
                                "try{if(!sessionStorage.t){sessionStorage.t=1; var L=" + json.dumps(first) + "; for(var k in L) localStorage.setItem(k,L[k]);}}catch(e){}")
        mine = pics or {}; who = "roham" if owner else None

        async def r(route):
            u = route.request.url
            if "/ev?e=pw_tr_" not in u: self.reqs.append(u)   # TRIAL SEEN 1226: which plans carry a trial, counted at every opening since 26 Dec, tested in test_pwfirst1226
            if not u.startswith(o):
                v = next((d[k] for d in (mine, PICS) for k in d if k in u), 404)
                if v == "hang": self.hung.append(route); return
                if isinstance(v, float): await asyncio.sleep(v); v = K.png(300, 533, (10, 10, 10))
                if v == "html": return await route.fulfill(status=200, content_type="text/html", body="<!doctype html><p>Log in</p>")
                return await route.fulfill(status=404, body="") if v == 404 else await route.fulfill(status=200, content_type="image/png", body=v)
            p = u[len(o):]
            if hook and await hook(route, p): return      # a later test's own answers (test_trialfirst1229, test_nyoffer1229)
            if p.startswith("/onb/ex/"):
                if any(k in p for k in mine): return await route.fulfill(status=404, body="")
                s, h, body = F.clip(p, route.request.headers.get("range")); return await route.fulfill(status=s, headers=dict(h), body=body)
            if p.startswith("/onb/flags"):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(p).query); a = flags if flags is not None else F.flags(who, ex="ex" in q, have=(q.get("pwd") or [""])[0])
                if late: await asyncio.sleep(late)
                return await route.fulfill(status=200, content_type="application/json", body=json.dumps(a))
            return await route.continue_()
        await c.route("**/*", r)
        self.pg = pg = await c.new_page(); self.errs = []; pg.on("pageerror", lambda e: self.errs.append(str(e)[:200])); pg.set_default_timeout(12000)
        await pg.goto(o + "/" + (path or "?engine=" + o), wait_until="load"); await pg.wait_for_timeout(wait); return self

    @property
    def evs(self): return [u.split("e=")[1].split("&")[0] for u in self.reqs if "/ev?" in u]
    async def look(self, ms=0): await self.pg.wait_for_timeout(ms); return await self.pg.evaluate(LOOK)
    async def js(self, s, a=None): return await self.pg.evaluate(s, a)
    async def press(self, sel, how="click"):
        """a tap inside the paywall once it takes them: its first half second does nothing, the X aside (pwdEarly)"""
        await self.pg.wait_for_function("()=>typeof PWD_AT==='undefined'||performance.now()-PWD_AT>520"); await getattr(self.pg, how)(sel)
    async def scan(self, k=0, link=""):
        await self.pg.fill("#url", link or LG.CLIP % k); await self.pg.click("#gobtn")
        await self.pg.wait_for_function("()=>{var R=document.getElementById('result');return !!R.querySelector('.hero')&&!busy&&!HUNT_ON&&document.getElementById('app').getAttribute('data-state')==='locked';}", timeout=30000); await self.pg.wait_for_timeout(500)
    async def practise(self, i):
        await self.pg.click("#ob-ex%d" % i)
        for s in ("#exshare", "#exshareto", "#exmore", "#exaddify"): await self.pg.wait_for_timeout(480); await self.pg.click(s)
        await self.pg.wait_for_selector("#demogo"); await self.pg.wait_for_timeout(700); await self.pg.click("#demogo"); await self.pg.wait_for_selector("#pwfree")
    async def done(self):
        for r in self.hung:
            try: await r.abort()
            except Exception: pass
        try: await self.ctx.unroute_all(behavior="ignoreErrors")
        except Exception: pass
        await self.ctx.close()


def by_ok(s, by, src="SoundCloud"): by = by.split(" on " + src)[0]; return s["by"] in (by, by + " on " + src)   # the whole line, or the name alone where that doesn't fit (`column` measures which)
def is_example(s): return s["open"] and s["d"] and not s["old"] and s["who"] == K.EX["who"] and s["edit"] == K.EX["edit"] and by_ok(s, "exampler") and s["reel"]["ok"] and s["cov"]["ok"] and not s["lock"] and s["reel"]["src"] == K.EX["img"] and s["cov"]["src"] == K.EX["art"]
def is_own(s, k, title, by, who="@ledger.test"): return s["open"] and s["d"] and s["edit"] == title and by_ok(s, by) and s["who"] == who and s["fade"] and s["reel"]["ok"] and s["cov"]["ok"] and "reel%d." % k in s["reel"]["src"] and "own%d-t500x500" % k in s["cov"]["src"]
def kept(*finds, **k):
    """this phone's own copies, newest first, all of them in Finds"""
    ls = {"addify-vid-v1": {d["vkey"]: dict({"t": (NOW - 60 - i * 3600 - k.get("age", 0)) * 1000, "res": d}, **k.get("e", {})) for i, d in enumerate(finds)},
          "crate-saved": [{"song": d["base_song"], "artist": d["base_artist"], "title": d["base_song"], "ts": 1, "url": "x"} for d in finds] if k.get("finds", True) else []}
    return dict(ls, **k.get("ls", {}))


# ------------------------------------------------------------------ the switch, no browser
async def switch(b, o):
    old = types.ModuleType("old_onbflags"); src = git("onbflags.py"); page = git("crate.html")
    check("f1d9935 is in this clone (the switch-off checks need it)", bool(src and page))
    if src:
        old.__file__ = os.path.join(HERE, "onbflags.py"); exec(compile(src, "old_onbflags", "exec"), old.__dict__); diff = []
        for base in ({}, ENV, dict(ENV, CRATE_ONB_TRYIT="owners", CRATE_WAIT_CARD="owners", CRATE_TRIAL_OFFER="owners"), dict(ENV, CRATE_FREE_SCANS="4", CRATE_ONB_EXAMPLES="owners"), dict(ENV, CRATE_ONB_EX_DIR="/nowhere")):
            for v in (None, "", "0", "yes", "2", "owner"):
                F.reload(dict(base, **({} if v is None else {"CRATE_PAYWALL_D": v}))); old.reload(base)
                for who in (None, "roham"):
                    for ex in (True, False):
                        if json.dumps(F.flags(who, ex=ex, have="abc")) != json.dumps(old.flags(who, ex=ex)): diff.append((v, who, ex))
                diff += [(v, p) for p in ("/onb/ex/TestReelA11.mp4", "/onb/ex/pwd-TestReelA11.mp4", "/onb/ex/pwd-TestReelB22.jpg", "/onb/ex/pwd.json") if F.clip(p) != old.clip(p)]
        check("switch off (unset, 0, anything odd): the answer is byte for byte bcf5752's, for everyone, and no new file is served", not diff, diff)
    f = lambda who, **k: F.flags(who, **k)
    F.reload(dict(ENV, CRATE_PAYWALL_D="0")); off = json.dumps(f(None)), json.dumps(f(None, ex=False))
    F.reload(dict(ENV, CRATE_PAYWALL_D="owners")); a = f("roham")
    check("owners: an owner's phone gets 'owner' with the example, everybody else today's answer", a["paywall_d"] == "owner" and a["pwd_ex"]["ex"]["who"] == "@example.reel" and (json.dumps(f(None)), json.dumps(f(None, ex=False))) == off, a.keys())
    for v in ("1", "all", " ALL "):
        F.reload(dict(ENV, CRATE_PAYWALL_D=v)); a, c = f(None), f(None, ex=False)
        check("%r: everyone, and the practice reels' files only for a phone that asked for the reels" % v, a["paywall_d"] is True and c["paywall_d"] is True and set(a["pwd_ex"]["reels"]) == {"TestReelB22", "TestReelC33"} and "reels" not in c["pwd_ex"] and c["pwd_ex"]["ex"] == K.EX, a.get("pwd_ex", {}).keys())
    F.reload(ENV); rows = f(None)["examples"]; F.reload(dict(ENV, CRATE_PAYWALL_D="1")); a = f(None)["examples"]
    check("with it on, a reel's small picture is sent once, not twice (the page puts it back), and nothing else about the reels changes", all("thumb" not in r["res"] for r in a) and [dict(r, res=dict(r["res"], thumb=r["img"])) for r in a] == rows and "thumb" in F.EX[0]["res"], [list(r["res"]) for r in a][:1])
    v = f(None, ex=False)["pwd_ex"]["v"]; s, t = f(None, ex=False, have=v), f(None, ex=False, have="zz")
    check("a phone that already holds this example isn't sent it again; one with an older one is", s["paywall_d"] is True and s["pwd_ex"] == {"v": v} and t["pwd_ex"]["ex"] == K.EX, [s, v])
    d = K.folder()
    with open(os.path.join(d, "pwd.json"), "w") as g: json.dump({"ex": dict(K.EX, edit="Other"), "reels": K.REELS}, g)
    F.reload(dict(ENV, CRATE_PAYWALL_D="1", CRATE_ONB_EX_DIR=d)); check("another example is another version", f(None)["pwd_ex"]["v"] != v)
    for name, body in (("missing", None), ("broken", "{nope"), ("a list", "[]"), ("no picture", {"ex": dict(K.EX, img="")}), ("a picture by address", {"ex": dict(K.EX, art="https://x.test/a.jpg")}), ("no title", {"ex": dict(K.EX, edit=None)})):
        d = K.folder(pwd=False)
        if body is not None:
            with open(os.path.join(d, "pwd.json"), "w") as g: g.write(body if isinstance(body, str) else json.dumps(body))
        F.reload(dict(ENV, CRATE_PAYWALL_D="1", CRATE_ONB_EX_DIR=d)); check("on, but pwd.json is %s: nobody gets the new look, the answer is today's" % name, json.dumps(f(None)) == off[0], f(None).keys())
    F.reload(dict(ENV, CRATE_PAYWALL_D="1")); g = F.clip; h = dict(g("/onb/ex/pwd-TestReelB22.jpg")[1])
    check("the files pwd.json names are served, with their type and in parts", g("/onb/ex/pwd-TestReelA11.mp4")[0] == 200 and g("/onb/ex/pwd-TestReelB22.jpg")[0] == 200 and h["Content-Type"] == "image/jpeg" and g("/onb/ex/pwd-TestReelA11.mp4", "bytes=0-1")[0] == 206 and g("/onb/ex/pwd-TestReelA11.mp4", "bytes=0-1")[2] == K.CLIP[:2])
    check("nothing else in that folder is", all(g(p)[0] == 404 for p in ("/onb/ex/pwd-TestReelA11.jpg", "/onb/ex/pwd.json", "/onb/ex/examples.json", "/onb/ex/../onbflags.py", "/onb/ex/pwd-zzzzzz.mp4")))
    F.reload(dict(ENV, CRATE_PAYWALL_D="1", CRATE_ONB_EXAMPLES="0")); check("the clip is served with the practice reels switched off too", g("/onb/ex/pwd-TestReelA11.mp4")[0] == 200 and "examples" not in f(None) and f(None)["paywall_d"] is True)
    F.reload(dict(ENV, CRATE_PAYWALL_D="1"))
    css = lambda h, i: (re.search(r'<style id="%s">(.*?)</style>' % i, h, re.S) or [None, ""])[1]
    if page: check("today's paywall styles are untouched, character for character", css(page, "pwcss") == css(HTML, "pwcss") and len(css(page, "pwcss")) > 9000)
    new = re.sub(r"/\*.*?\*/", "", css(HTML, "pwdcss"), flags=re.S); new = re.sub(r"@keyframes \w+\{.*?\}\}", "", new, flags=re.S); sel = [x.strip() for x in re.findall(r"([^{}]+)\{", new) if not x.strip().startswith("@")]
    loose = [x for x in sel if any(".pwd" not in p for p in re.split(r",(?![^(]*\))", x))]
    check("every rule of the new styles sits under .pwd, so nothing else on the page can change", len(sel) > 40 and not loose, loose or len(sel))
    if os.path.exists(os.path.join(REAL, "pwd.json")):   # the names are read from the files on this machine, never written here
        with open(os.path.join(REAL, "examples.json")) as g: rows = json.load(g)
        with open(os.path.join(REAL, "pwd.json"), encoding="utf-8") as g: px = json.load(g)["ex"]
        words = {px[k][-160:] for k in ("img", "art")} | {w for r in rows for w in (r["who"].strip("@"), r["res"]["exact"]["title"].strip(), re.search(r"([\w-]+)\.mp4", r["clip"])[1])}
        repo = "".join(open(os.path.join(HERE, x), encoding="utf-8").read() for x in ("crate.html", "onbflags.py", "server.py", "test_pwd_kit.py", "test_paywall_d1226.py"))
        check("no real reel's handle, title, code or picture in the public repo's files", len(words) >= 11 and not [w for w in words if w in repo], [w for w in words if w in repo])


# ------------------------------------------------------------------ switch off: the same page, the same events
async def off(b, o):
    page = git("crate.html")
    if not page: check("f1d9935 is in this clone", False); return
    was = LG.Mock(page).start(); F.reload(ENV); full, seen = F.flags(None), F.flags(None, ex=False); F.reload(dict(ENV, CRATE_PAYWALL_D="1")); assert "paywall_d" not in seen
    # addify-pw-first is the plan order's own (CRATE_PW_FIRST, test_pwfirst1226), kept on the phone whichever look is on
    SNAP = "()=>['paywall','onbbody'].map(function(i){var e=document.getElementById(i); return e?e.outerHTML:'';}).join('\\n')+'\\n'+Object.keys(localStorage).filter(function(k){return k!=='addify-pw-first';}).sort().join()+'\\n'+[].map.call(document.querySelectorAll('#paywall *'),function(e){var r=e.getBoundingClientRect();return [r.left,r.top,r.width,r.height].map(Math.round).join();}).join(' ')"
    async def walk(org, use, size):
        p = Phone(); first = use in ("practice", "skip", "card"); out = []
        fl = dict(full, onb_trial=False, short=False, onb_pw=True) if use == "card" else full if first else seen
        await p.open(b, org, size, new=first, flags=fl, ls={"addify-scans-life": "2"} if use == "locked" else None)
        if use == "practice": await p.practise(1)
        elif use == "skip": await p.pg.click("#ob-skip")
        elif use == "card": await p.pg.click("#ob-exgo"); await p.pg.wait_for_timeout(400); await p.js("()=>{document.getElementById('exview').remove(); openOnb(2,'first');}")
        elif use == "pill": await p.pg.click("#scanpill")
        elif use == "offer": await p.scan(60); await p.pg.click("#vfy"); await p.pg.wait_for_selector("#paywall:not([hidden])")
        elif use == "locked": await p.scan(63); await p.pg.click("#pwlkgo")
        elif use == "x": await p.scan(60); await p.pg.click("#vfn"); await p.pg.wait_for_timeout(600); await p.js("()=>goHome()"); await p.pg.wait_for_timeout(600); await p.pg.click("#scanpill")
        await p.pg.wait_for_timeout(2400); out.append((await p.js(SNAP)).replace(org, "O"))
        if use != "card":
            await p.press('.pwplan[data-i="1"]'); await p.press("#pwgo"); await p.pg.wait_for_timeout(300); out.append((await p.js(SNAP)).replace(org, "O"))
            await p.pg.click("#pwx"); await p.pg.wait_for_timeout(500); out.append((await p.js(SNAP)).replace(org, "O"))
        r = out, p.evs, p.errs, sorted(set(re.sub(r"\?.*", "", u.replace(org, "O")) for u in p.reqs)); await p.done(); return r
    async def same(use, size):
        a, c = await asyncio.gather(walk(was, use, size), walk(o, use, size)); i = next((k for k in range(len(a[0])) if a[0][k] != c[0][k]), None)
        j = next((k for k in range(min(len(a[0][i]), len(c[0][i]))) if a[0][i][k] != c[0][i][k]), 0) if i is not None else 0
        check("off, %s %dx%d: the same screen, boxes and storage as bcf5752 (open, after a cancelled buy, closed)" % (use, size[0], size[1]), i is None and len(a[0]) == len(c[0]), "" if i is None else [a[0][i][max(0, j - 80):j + 120], c[0][i][max(0, j - 80):j + 120]])
        check("off, %s %dx%d: the same events and requests, no errors" % (use, size[0], size[1]), a[1] == c[1] and a[3] == c[3] and not c[2] and "pwd_open" not in c[1], [a[1], c[1], a[3], c[3], c[2]])
    for use, size in (("practice", BIG), ("skip", SE), ("card", BIG), ("pill", SE), ("offer", BIG), ("locked", SE), ("x", BIG)): yield same(use, size)


# ------------------------------------------------------------------ what each use shows
def look_ok(s, pair, free): return s["h"] == pair[0] and s["sub"] == pair[1] and s["free"] == free and s["x"] == "Close" and s["term"] == term(FIRST) and s["legal"] == REST and s["go"] == "Start 3-day free trial" and not s["off"] and [(t["name"], t["price"], t["on"], t["save"]) for t in s["tiles"]] == [(NAME[k], COST[k], k == FIRST, "Save 58%" if k == "year" else "") for k in (FIRST, OTHER)] and s["focus"]


async def uses(b, o):
    FREE = "Start with 3 free scans"

    async def practice(i, who, edit, by, code, label, own=False):
        p = await Phone().open(b, o, new=True, owner=False); g = await p.js("()=>ONB_EX.every(function(x){return !!x.img&&x.res.thumb===x.img;})"); await p.practise(i); s = await p.look(900); ex = i == 0
        check("practice reel %d: its answer card still has the reel's small picture" % i, g and await p.js("()=>!document.querySelector('#result .clippill')||!!document.querySelector('#result .clippill img')"))
        check("practice reel %d: that reel, its handle, its exact edit, the free button" % i, s["d"] and s["who"] == who and s["edit"] == edit and by_ok(s, by) and s["label"] == label and look_ok(s, PAIR1, FREE), s)
        check("practice reel %d: the sharp still and the 500 px cover, both in" % i, s["reel"]["ok"] and s["cov"]["ok"] and (s["reel"]["src"] == K.EX["img"] if ex else s["reel"]["src"].endswith("/onb/ex/pwd-%s.jpg" % code) and s["cov"]["src"].endswith("artworks-%s-t500x500.jpg" % code)), [s["reel"], s["cov"]])
        check("practice reel %d: counted as today, plus pwd_open last" % i, [e for e in p.evs if e in ("pw_open", "onb_pw_open", "pwd_open", "trial_open", "lock_tap")] == ["pw_open", "onb_pw_open", "pwd_open"] and not p.errs, [p.evs, p.errs])
        await p.press("#pwfree"); s = await p.look(500); check("practice reel %d: the free button lands on Home, counted once" % i, not s["open"] and s["state"] == "idle" and p.evs.count("onb_pw_not_now") == 1 and p.evs.count("pw_close") == 1, [s["state"], p.evs]); await p.done()
    yield practice(1, "@practice.two", "Practice Song x Two (Slowed)", "two-uploader", "TestReelB22", "A reel, found as its exact upload: Practice Song x Two (Slowed), by two-uploader on SoundCloud.")
    yield practice(2, "@practice.three", "Loose - Dash song, that ends on one", "three-uploader", "TestReelC33", "A reel, found as its exact upload: Loose -Dash song, that ends on one -, by three-uploader on SoundCloud.")
    yield practice(0, "@example.reel", "Example Edit (Slowed)", "exampler", "TestReelA11", "A reel, found as its exact upload: Example Edit (Slowed), by exampler on SoundCloud.")

    async def practice_bad(what, pics, want):
        p = await Phone().open(b, o, new=True, pics=pics); await p.practise(1); s = await p.look(500)
        check("practice reel, %s" % what, want(s) and look_ok(s, PAIR1, FREE) and not p.errs, [s["who"], s["reel"], s["cov"], p.errs]); await p.done()
    yield practice_bad("its cover won't load: the whole example, never half of each", {"artworks-TestReelB22": 404}, is_example)
    yield practice_bad("its cover hangs: the whole example, no wait", {"artworks-TestReelB22": "hang"}, is_example)
    yield practice_bad("the sharp still won't load: the one the phone already has", {"pwd-TestReelB22.jpg": 404}, lambda s: s["who"] == "@practice.two" and s["reel"]["ok"] and s["reel"]["src"].startswith("data:image/png") and s["reel"]["src"] != K.EX["img"] and s["cov"]["ok"])

    async def skip(sel):
        p = await Phone().open(b, o, SE, new=True); await p.pg.click(sel); s = await p.look(900)
        check("after %s: the example, whole and honest, with its creator's handle" % sel, is_example(s) and look_ok(s, PAIR1, FREE) and s["scroll"] <= 0, s)
        check("after %s: no picture asks the network, only the clip" % sel, not [u for u in p.reqs if re.search(r"\.(jpg|png|webp)", u) and "sndcdn" not in u] and p.evs[-3:] == ["pw_open", "onb_pw_open", "pwd_open"] and not p.errs, [p.evs, p.errs]); await p.done()
    yield skip("#ob-skip"); yield skip("#ob-x")

    async def offer(k, home):
        p = await Phone().open(b, o); await p.scan(k)
        if home: await p.js("()=>goHome()")
        else: await p.pg.click("#vfy")
        await p.pg.wait_for_selector("#paywall:not([hidden])"); s = await p.look(800); w = "back on Home" if home else "after a check"
        if k == 60: check("offer %s: their own reel and their own exact edit" % w, is_own(s, 60, "Night Drive (Sped Up)", "own-uploader") and look_ok(s, PAIR1, "") and s["label"] == "A reel, found as its exact upload: Night Drive (Sped Up), by own-uploader on SoundCloud.", s)
        else: check("offer, a find the card only calls the closest: the example", is_example(s) and look_ok(s, PAIR1, ""), s)
        check("offer %s, reel %d: counted as today, plus pwd_open last" % (w, k), [e for e in p.evs if re.match("pw_|trial_|pwd_|lock_t", e)] == ["pw_open", "trial_open", "pwd_open"] and not p.errs, [p.evs, p.errs])
        await p.pg.click("#pwx"); s = await p.look(400); check("offer %s, reel %d: closing it is counted as today" % (w, k), not s["open"] and p.evs[-2:] == ["pw_close", "trial_close"], p.evs[-4:]); await p.done()
    yield offer(60, False); yield offer(60, True); yield offer(65, False)

    async def pill():
        p = await Phone().open(b, o, ls=kept(SCEN[60], SCEN[61]), wait=4200); n0 = len(p.reqs); await p.pg.click("#scanpill"); s = await p.look(700)
        check("the scans pill: their own last exact find, pair 2, no free scans button", is_own(s, 60, "Night Drive (Sped Up)", "own-uploader") and look_ok(s, PAIR2, ""), s)
        check("the scans pill: opening it asks the network for nothing but the two counts", sorted(re.sub(r"\?.*", "", u[len(o):]) + (u.split("e=")[1] if "/ev?" in u else "") for u in p.reqs[n0:]) == ["/evpw_open", "/evpwd_open"] and not p.errs, p.reqs[n0:])
        await p.pg.click("#pwx"); await p.pg.click("#tb-prof"); await p.pg.wait_for_timeout(500); await p.pg.click("#upbtn"); s = await p.look(500)
        check("Upgrade on the You tab: the same", is_own(s, 60, "Night Drive (Sped Up)", "own-uploader") and p.evs.count("pwd_open") == 2, s); await p.done()
    yield pill()

    async def nothing():
        p = await Phone().open(b, o, ls={"addify-scans-life": "3"}); await p.pg.fill("#url", LG.CLIP % 61); await p.pg.click("#gobtn"); s = await p.look(700)
        check("a clip after the free scans, nothing found on this phone: the example, pair 2", is_example(s) and look_ok(s, PAIR2, ""), s); await p.done()
    yield nothing()

    async def owner():
        F2 = dict(F.flags(None, ex=False), paywall_d="owner"); p = await Phone().open(b, o, owner=True, flags=F2); await p.pg.click("#tb-prof"); await p.pg.wait_for_timeout(500); await p.pg.click("#pfpw"); s = await p.look(700)
        check("owners: Show paywall opens the new look, and nothing is counted", is_example(s) and look_ok(s, PAIR2, "") and not [e for e in p.evs if re.match("pw|onb_pw|trial|lock", e)], [s, p.evs]); await p.done()
        p = await Phone().open(b, o, flags=F2, ls={"addify-pwd": "x"}); await p.pg.click("#scanpill"); s = await p.look(500)
        check("'owner' on a phone that isn't an owner's: today's screen", s["open"] and s["old"] and not s["d"] and "pwd_open" not in p.evs and not p.errs, s); await p.done()
    yield owner()

    async def replay():
        F2 = dict(F.flags(None), paywall_d="owner", onb_trial="owner", onb_trial_skip=True); p = await Phone().open(b, o, owner=True, flags=F2); await p.pg.click("#tb-prof"); await p.pg.wait_for_timeout(500); await p.pg.click("#pfonbre"); await p.pg.wait_for_selector("#ob-ex2"); await p.pg.wait_for_timeout(500)
        await p.practise(2); s = await p.look(700); check("owners: Replay onboarding shows it with the reel they tried, uncounted", s["d"] and s["who"] == "@practice.three" and look_ok(s, PAIR1, FREE) and not [e for e in p.evs if re.match("pw|onb_pw|trial|lock", e)] and not p.errs, [s["who"], p.evs, p.errs]); await p.done()
    yield replay()


# ------------------------------------------------------------------ the locked last scan: nothing gives the edit away
TELL = ("zebra", "vault", "unheard", "hush-uploader", "hush", "own63", "own64", "own66", "up-63", "up-64", "up-66", "soundcloud.com/")


async def locked(b, o):
    async def one(k, late):
        w = "locked%s" % (", the edit found after the card was up" if late else ""); p = await Phone().open(b, o, ls={"addify-scans-life": "2"}); await p.scan(k); await p.pg.wait_for_selector("#pwlkgo", timeout=15000); n0 = len(p.reqs); await p.pg.click("#pwlkgo"); s = await p.look(1500)
        check("%s: their reel and handle, the lock, the approved line, pair 2" % w, s["d"] and s["lock"] and s["edit"] == READY and s["label"] == READY and not s["by"] and not s["cov"] and s["imgs"] == 1 and s["who"] == "@ledger.test" and s["reel"]["ok"] and "reel63" in s["reel"]["src"] and look_ok(s, PAIR2, ""), s)
        html = urllib.parse.unquote(await p.js("()=>document.getElementById('paywall').outerHTML")).lower(); after = urllib.parse.unquote(" ".join(p.reqs[n0:])).lower()
        check("%s: no word, address or cover of the edit anywhere in the screen" % w, not [t for t in TELL if t in html], [t for t in TELL if t in html])
        check("%s: nor in anything the phone asks for after the tap" % w, not [t for t in TELL if t in after] and [e for e in p.evs if re.match("pw|lock_t", e)] == ["lock_tap", "pw_open", "pwd_open"], [[t for t in TELL if t in after], p.evs])
        await p.pg.click("#pwx"); await p.pg.wait_for_timeout(300); await p.js("()=>goHome()"); await p.pg.wait_for_selector("#paywall:not([hidden])"); s = await p.look(600)
        check("%s: the paywall back on Home doesn't show it either" % w, is_example(s) and look_ok(s, PAIR2, ""), s)
        await p.pg.click("#pwx"); await p.pg.reload(wait_until="load"); await p.pg.wait_for_timeout(1800); await p.pg.click("#scanpill"); s = await p.look(600)
        check("%s: nor after a relaunch" % w, is_example(s) and not p.errs, [s, p.errs]); await p.done()
    yield one(63, False); yield one(64, True)

    async def before():
        p = await Phone().open(b, o, ls={"addify-scans-life": "1"}); await p.scan(60); await p.js("()=>goHome()"); await p.pg.wait_for_timeout(700); await p.js("()=>closePaywall()"); await p.scan(63); await p.js("()=>goHome()"); await p.pg.wait_for_selector("#paywall:not([hidden])"); s = await p.look(600)
        check("the last free scan used up, back on Home: the exact find before it, never the held one", is_own(s, 60, "Night Drive (Sped Up)", "own-uploader") and not p.errs, [s, p.errs]); await p.done()
    yield before()

    async def dead():
        p = await Phone().open(b, o, ls={"addify-scans-life": "2"}, pics={"gone66": 404}); await p.scan(66); await p.pg.click("#pwlkgo"); s = await p.look(600); html = (await p.js("()=>document.getElementById('paywall').outerHTML")).lower()
        check("locked, their reel's picture is gone: the whole example, and still nothing of the edit", is_example(s) and look_ok(s, PAIR2, "") and READY not in s["words"] and not [t for t in TELL[:4] if t in html] and not p.errs, s); await p.done()
    yield dead()

    async def again():
        p = await Phone().open(b, o, ls={"addify-scans-life": "2"}); await p.scan(63); await p.js("()=>{PW_DUE=false; goHome();}"); await p.pg.wait_for_timeout(400); await p.scan(63); await p.pg.click("#pwlkgo"); s = await p.look(700)
        check("the locked reel opened again later: still their reel and the lock", s["d"] and s["lock"] and "reel63" in s["reel"]["src"], s)
        await p.js("()=>{__pwm.buy='success';}"); await p.press("#pwgo"); s = await p.look(900); t = await p.js("()=>[document.getElementById('result').classList.contains('pwlock'),document.getElementById('result').textContent.indexOf('hush-uploader')>=0]")
        check("buying from it closes it, opens the card and counts lock_buy and lock_paid once", not s["open"] and t == [False, True] and [p.evs.count(e) for e in ("pw_buy", "pw_buy_%sly" % FIRST, "lock_buy", "pw_paid_%sly" % FIRST, "lock_paid")] == [1] * 5 and not p.errs, [s["open"], t, p.evs, p.errs]); await p.done()
    yield again()


# ------------------------------------------------------------------ their own last find, or the example
async def own(b, o):
    T1, B1 = "Night Drive (Sped Up)", "own-uploader"; own60 = lambda s: is_own(s, 60, T1, B1)
    def v(k=60, **c): d = copy.deepcopy(SCEN[k]); x = c.pop("exact", {}); d.update(c); d["exact"].update(x); return d

    async def case(what, ls, want, pics=None, ms=0, asked=None):
        p = await Phone().open(b, o, ls=ls, pics=pics, wait=4200); await p.pg.click("#scanpill"); s = await p.look(500 + ms)
        ok = want(s) and look_ok(s, PAIR2, "") and not p.errs and (asked is None or asked(p.reqs)); check("own find: " + what, ok, [s["who"], s["edit"], s["by"], s["reel"], s["cov"], p.errs]); await p.done()
    no = lambda part: lambda reqs: not [u for u in reqs if part in u]
    yield case("the newest exact one with both pictures", kept(SCEN[60], SCEN[61]), own60)
    yield case("its reel's address has run out: the next one, and the dead address is never asked", kept(v(thumb=ig("reel60", -1)), SCEN[61]), lambda s: is_own(s, 61, "Second One (Slowed)", "second-uploader"), asked=no("reel60"))
    yield case("a TikTok address that has run out", kept(v(thumb="https://p16.tiktokcdn-us.com/reel60.jpeg?x-expires=%d&x-signature=a" % (NOW - 60))), is_example, asked=no("tiktokcdn"))
    for w, pics in (("404", {"reel60": 404}), ("a web page instead of a picture", {"reel60": "html"}), ("never answers", {"reel60": "hang"})): yield case("its reel's picture: %s: the whole example" % w, kept(SCEN[60]), is_example, pics)
    yield case("its reel's picture 404s and there's an older find: that one, whole", kept(SCEN[60], SCEN[61]), lambda s: is_own(s, 61, "Second One (Slowed)", "second-uploader"), {"reel60": 404})
    for w, pics in (("404", {"own60": 404}), ("never answers", {"own60": "hang"})): yield case("its cover: %s: the whole example, never one picture of each" % w, kept(SCEN[60]), is_example, pics)
    yield case("a picture that comes after the screen is up never swaps in", kept(SCEN[60]), is_example, {"reel60": 5.0}, ms=2600)
    yield case("no reel picture", kept(v(thumb=None)), is_example); yield case("no cover", kept(v(exact={"art": None})), is_example)
    yield case("the card only calls it the closest", kept(SCEN[65]), is_example)
    yield case("older than the phone's 90 days", kept(SCEN[60], age=91 * 86400), is_example)
    yield case("an unconfirmed copy past its 12 hours", kept(SCEN[60], age=13 * 3600, e={"soft": 1}), is_example)
    yield case("held back by the edit lock", kept(SECRET, SCEN[61], ls={"addify-lock": {"keys": [SECRET["vkey"]], "finds": {}}}), lambda s: is_own(s, 61, "Second One (Slowed)", "second-uploader"))
    yield case("the last counted scan with none left, lock not saved", kept(SECRET, SCEN[61], ls={"addify-scans-life": "3", "addify-scans-life-urls": [SCEN[61]["vkey"], "https://tiktok.com/a", SECRET["vkey"], "https://tiktok.com/b"]}), lambda s: is_own(s, 61, "Second One (Slowed)", "second-uploader"))
    yield case("they cleared their finds", kept(SCEN[60], finds=False), is_example)
    yield case("they never save finds by themselves (that setting off): their copy still counts", kept(SCEN[60], finds=False, ls={"addify-autosave": "off"}), own60)
    yield case("no handle: the reel without a name, and no fade under one", kept(v(url="https://www.instagram.com/reel/AAAAAAAAA/", handle="", poster="")), lambda s: s["d"] and s["who"] == "" and s["edit"] == T1 and s["reel"]["ok"] and not s["fade"] and "@" not in s["words"])
    yield case("a title of 120 characters is cut, not swapped for the example", kept(v(exact={"title": "Don't Stop The Music x Memories x Time To Pretend (Slowed + Reverb) - Festival Edit - VIP Mix For The Summer - Part Two Extended"})), lambda s: s["d"] and s["edit"].startswith("Don't Stop The Music x Memories") and s["edit"].endswith("\u2026") and not re.search(r"[-\s]\u2026$", s["edit"]) and by_ok(s, B1))
    yield case("markup in a title or a name is only text", kept(v(exact={"title": "<img src=x onerror=alert(1)> & \"it\"", "uploader": "<b>me</b>"})), lambda s: s["edit"] == "<img src=x onerror=alert(1)> & \"it\"" and by_ok(s, "<b>me</b>") and s["imgs"] == 2)
    yt = v(exact={"source": "youtube", "url": "https://www.youtube.com/watch?v=AAAAAAAAAAA", "art": None}); yt["candidates"] = [dict(yt["exact"])]; yt["closest"]["url"] = yt["exact"]["url"]
    yield case("a YouTube upload: its large cover", kept(yt), lambda s: by_ok(s, "own-uploader", "YouTube") and s["label"].endswith("by own-uploader on YouTube.") and "AAAAAAAAAAA/hq720.jpg" in s["cov"]["src"] and s["cov"]["ok"])
    yield case("a YouTube upload with no large one (YouTube's grey stand-in): the small one", kept(yt), lambda s: by_ok(s, "own-uploader", "YouTube") and s["label"].endswith("by own-uploader on YouTube.") and "mqdefault.jpg" in s["cov"]["src"] and s["cov"]["ok"], {"hq720": K.png(120, 90, (128, 128, 128)), "mqdefault": K.png(320, 180, (9, 99, 9))})
    yield case("the phone's copies are junk", {"addify-vid-v1": "[1,{", "crate-saved": "nope"}, is_example)
    yield case("odd copies among good ones", {"addify-vid-v1": {"tt:1": None, "tt:2": {"t": "x"}, "tt:3": {"t": NOW * 1000, "res": {"exact": {"url": "x"}, "thumb": 5}}, SCEN[60]["vkey"]: {"t": NOW * 1000 - 9e6, "res": SCEN[60]}}, "crate-saved": kept(SCEN[60])["crate-saved"]}, own60)

    async def xed():
        p = await Phone().open(b, o); await p.scan(60); await p.pg.click("#vfn"); await p.pg.wait_for_timeout(500); await p.js("()=>goHome()"); await p.pg.wait_for_timeout(700); await p.pg.click("#scanpill"); s = await p.look(500)
        check("own find: one they marked wrong never comes back", is_example(s) and not p.errs, [s["edit"], p.errs]); await p.done()
    yield xed()

    async def cleared():
        p = await Phone().open(b, o, ls=kept(SCEN[60]), wait=4200); await p.js("()=>{storeCrate([]);}"); await p.pg.click("#scanpill"); s = await p.look(500); check("own find: cleared while the app is open", is_example(s), s["edit"]); await p.done()
    yield cleared()


# ------------------------------------------------------------------ the store's states
async def states(b, o):
    async def up(size=BIG, use="skip", **k):
        p = await Phone().open(b, o, size, new=use == "skip", **k)
        await p.pg.click("#ob-skip" if use == "skip" else "#scanpill"); return p

    async def loading(size):
        t = "%dx%d " % size[:2]; p = await Phone().open(b, o, size, new=True); await p.js("()=>{__pwm.products=1600;}"); await p.pg.click("#ob-skip"); s = await p.look(700); a = await p.js(BOX)
        check(t + "loading: the words, no price anywhere, the button off, everything else works", s["wait"] == "Loading prices..." and s["off"] and s["go"] == "Continue" and not s["term"] and not s["legal"] and "$" not in s["words"] and s["x"] and s["free"] and is_example(s), s)
        s = await p.look(1500); c = await p.js(BOX); check(t + "prices land: nothing moves", look_ok(s, PAIR1, "Start with 3 free scans") and a == c, [a, c])
        await p.js("()=>{__pwm.products='fail';}"); await p.pg.click("#pwx"); await p.js("()=>openPaywall()"); s = await p.look(500)
        check(t + "couldn't load: says so, Try again, no price", s["wait"] == "Couldn't load prices right now." and s["go"] == "Try again" and not s["off"] and not s["term"] and not s["legal"], s)
        await p.js("()=>{__pwm.products='never';}"); await p.press("#pwgo"); s = await p.look(300); check(t + "Try again while it loads: the button is off again", s["wait"] == "Loading prices..." and s["off"], s)
        await p.pg.click("#pwx"); await p.js("()=>{__pwm.products=''; openPaywall();}"); await p.look(300); await p.js("()=>{__pwm.products='never';}"); s = await p.look(200); check(t + "and the next opening has them", s["term"].startswith("3 days free") and not p.errs, [s["term"], p.errs]); await p.done()
    yield loading(BIG); yield loading(SE); yield loading((320, 568, 20, 0))

    async def odd():
        for k in ("empty", "garbage"):
            p = await up(use="pill", pwm={"products": k}); s = await p.look(500); check("the store answers with %s: couldn't load, never a blank" % k, s["wait"] == "Couldn't load prices right now." and s["go"] == "Try again" and not s["tiles"] and not p.errs, [s, p.errs])
            await p.js("()=>{__pwm.products='';}"); await p.press("#pwgo"); s = await p.look(400); check("then Try again brings the plans", len(s["tiles"]) == 2 and s["term"] == term(FIRST), s); await p.done()
        p = await up(use="pill", pwm={"products": "never"}); s = await p.look(500); check("the store never answers: the screen is there and closes", s["wait"] == "Loading prices..." and is_example(s), s); await p.pg.click("#pwx"); s = await p.look(200); check("never answers: X works", not s["open"]); await p.done()
    yield odd()

    async def plans(size):
        t = "%dx%d " % size[:2]; p = await up(size); await p.look(600); a = await p.js(BOX); await p.press('.pwplan[data-i="1"]', "tap"); s = await p.look(300)
        check(t + "%s: the price line and Apple's line follow, the trial stays, nothing moves" % NAME[OTHER].lower(), s["tiles"][1]["on"] and not s["tiles"][0]["on"] and s["term"] == term(OTHER) and s["legal"] == REST and s["go"] == "Start 3-day free trial" and a == await p.js(BOX), s)
        await p.pg.focus('.pwplan[data-i="1"]')
        for key, i, k in (("ArrowLeft", "0", FIRST), ("ArrowUp", "1", OTHER), ("ArrowRight", "0", FIRST), ("ArrowDown", "1", OTHER)):
            await p.pg.keyboard.press(key); g = await p.js("()=>[document.activeElement.getAttribute('data-i'),document.getElementById('pwterm').textContent]"); check(t + key + " moves the choice and the focus together", g[0] == i and g[1] == term(k), g)
        await p.done()
        p = await up(size, "pill", pwm={"trial": 0}); s = await p.look(500)
        check(t + "no trial for this Apple ID: '%s' and Continue" % bare(FIRST), s["term"] == bare(FIRST) and s["go"] == "Continue" and "free" not in s["words"] and s["legal"] == REST and s["scroll"] <= 0, s); await p.done()
        for one, name, price in (("month", "Monthly", "$4.99"), ("year", "Yearly", "$24.99")):
            p = await up(size, "pill", pwm={"one": one}); s = await p.look(500); w = await p.js("()=>{var a=document.querySelector('.pwplan').getBoundingClientRect(),c=document.getElementById('pwgo').getBoundingClientRect();return Math.round(a.width-c.width)}")
            check(t + "one plan only (%s): full width, picked, no saving claimed" % one, len(s["tiles"]) == 1 and s["tiles"][0]["name"] == name and s["tiles"][0]["price"] == price and s["tiles"][0]["on"] and not s["tiles"][0]["save"] and w == 0, [s["tiles"], w]); await p.done()
    yield plans(BIG); yield plans(SE)

    async def buying():
        p = await up(use="pill", pwm={"buy": "never"}); await p.look(400); a = await p.js(BOX); await p.press('.pwplan[data-i="1"]', "tap"); await p.press("#pwgo"); s = await p.look(300); f = await p.js("()=>document.querySelector('#paywall .pwes').contains(document.activeElement)")
        check("buying: the button and the tiles are off, the plan stays picked, nothing moves, the focus stays inside", s["off"] and all(t["off"] for t in s["tiles"]) and s["tiles"][1]["on"] and s["go"] == "Start 3-day free trial" and a == await p.js(BOX) and f, s)
        await p.js("()=>{document.getElementById('pwgo').click(); document.querySelector('.pwplan').click();}"); await p.pg.click("#pwx"); await p.js("()=>openPaywall()"); s = await p.look(400)
        check("reopened while it runs: still off, on the plan being bought, one buy only", s["d"] and s["off"] and s["tiles"][1]["on"] and s["term"] == term(OTHER) and await p.js("()=>__calls.filter(function(c){return c.indexOf('buy')===0}).join()") == "buy:%sly" % OTHER, s); await p.done()
    yield buying()

    async def ends():
        for how, ev, msg, held in (("cancelled", "pw_cancel_", "", False), ("failed", "pw_fail_", "The purchase did not go through. Try again.", False), ("reject", "pw_err_", "The purchase did not go through. Try again.", False), ("busy", "pw_busy_", "A purchase is already in progress with the App Store.", True),
                                   ("pending", "pw_pend_", "Your purchase is pending. Addify Plus turns on as soon as the App Store confirms it.", True), ("unverified", "pw_unver_", "We got your purchase. Addify Plus turns on as soon as the App Store confirms it.", True), ("got", "pw_paid_", "We got your purchase. Addify Plus turns on as soon as the App Store confirms it.", True)):
            p = await up(SE, "pill", pwm={"buy": how}); await p.look(600); a = await p.js(BOX); await p.press("#pwgo"); s = await p.look(500); z = await p.js(BOX)
            check("a buy that ends %s: its line, its event once, nothing moves" % how, s["msg"] == msg and s["off"] is held and [e for e in p.evs if e.startswith("pw_")] == ["pw_open", "pw_buy", "pw_buy_%sly" % FIRST, ev + FIRST + "ly"] and a == z, [s["msg"], s["off"], p.evs, a, z])
            if how == "pending":
                await p.pg.click("#pwx"); await p.js("()=>openPaywall()"); s = await p.look(400); check("a pending buy keeps its line on a reopened screen", s["d"] and s["msg"] == msg and s["off"], s["msg"])
                await p.js("()=>{__pwm.pro=true; storeRefresh();}"); s = await p.look(400); check("Plus turns on while it's up: it closes by itself", not s["open"])
            check("%s: no page errors" % how, not p.errs, p.errs); await p.done()
    yield ends()

    async def restore():
        p = await up(SE, "pill"); await p.look(400); a = await p.js(BOX)
        for r, msg in (("", "No active subscription found on this Apple ID."), ("failed", "Couldn\u2019t reach the App Store. Try again."), ("cancelled", "")):
            await p.js("(r)=>{__pwm.restore=r;}", r); await p.press("#pwr"); s = await p.look(300); check("restore, answered %r: its line, nothing moves" % r, s["msg"] == msg and a == await p.js(BOX), [s["msg"], a, await p.js(BOX)])
        await p.js("()=>{__pwm.restore='never';}"); await p.pg.focus("#pwr"); await p.pg.keyboard.press(" "); s = await p.look(300)
        check("restoring (from the Space key): says so, nothing moves", s["msg"] == "Checking your Apple ID..." and s["links"][2][0] == "Restoring..." and a == await p.js(BOX), [s["msg"], s["links"], a, await p.js(BOX)]); await p.done()
        p = await up(use="pill", pwm={"restore": "active"}); await p.look(500); await p.press("#pwr"); s = await p.look(400); check("restore finds a subscription: it closes, no errors", not s["open"] and not p.errs, p.errs); await p.done()
    yield restore()

    async def money(size):
        for pr in (["₹499.00", 499, "₹2,499.00", 2499], ["CA$6.99", 6.99, "CA$34.99", 34.99], ["€5,99", 5.99, "€29,99", 29.99], ["Rp 79.000", 79000, "Rp 399.000", 399000], ["NT$170.00", 170, "NT$830.00", 830], ["R$ 29,90", 29.9, "R$ 149,90", 149.9], ["TSh 12,900.00", 12900, "TSh 64,900.00", 64900]):
            p = await up(size, "pill", pwm={"price": pr}); await p.press('.pwplan[data-i="1"]', "tap"); s = await p.look(400); z = [t["fs"] for t in s["tiles"]]
            h = await p.js("()=>[].map.call(document.querySelectorAll('.tpr,#pwterm'),function(e){return Math.round(e.getBoundingClientRect().height/parseFloat(getComputedStyle(e).lineHeight))})")
            check("%dx%d %s: both prices whole on one line at one size, the line under them too" % (size[0], size[1], pr[2]), [t["price"] for t in s["tiles"]] == ([pr[0], pr[2]] if FIRST == "month" else [pr[2], pr[0]]) and not any(t["cut"] for t in s["tiles"]) and z[0] == z[1] >= 16 and h == [1, 1, 1] and s["term"] == term(OTHER, pr[2] if OTHER == "year" else pr[0]), [s["tiles"], h, s["term"]]); await p.done()
    yield money(SE)

    async def android():
        p = await Phone().open(b, o, plat="android", pwm={"buy": "pending"}); await p.pg.click("#scanpill"); s = await p.look(500)
        check("Android: the same screen with Google Play's words", is_example(s) and s["legal"] == "Auto-renews until cancelled. Cancel anytime in the Google Play app under Payments and subscriptions." and s["term"] == term(FIRST) and "Apple" not in s["words"], s)
        await p.press("#pwgo"); s = await p.look(300); check("Android: the store's line names Google Play", s["msg"].endswith("as soon as Google Play confirms it."), s["msg"])
        await p.js("()=>closePaywall()"); s = await p.look(200); check("Android's back button closes it", not s["open"] and not p.errs, p.errs); await p.done()
    yield android()


# ------------------------------------------------------------------ every phone, long titles
PHONES = [("SE zoomed", 320, 568, 20, 0), ("small Android", 360, 640, 0, 0), ("SE", 375, 667, 20, 0), ("Galaxy S8", 360, 740, 0, 0), ("8 Plus", 414, 736, 20, 0), ("Pixel 2", 411, 731, 0, 0), ("Android 360x800", 360, 800, 0, 0), ("13 mini", 375, 812, 50, 34), ("14", 390, 844, 47, 34),
          ("16", 393, 852, 59, 34), ("16 Pro", 402, 874, 62, 34), ("Pixel 8", 412, 915, 0, 0), ("a very tall Android", 411, 960, 0, 0), ("11", 414, 896, 48, 34), ("Air", 420, 912, 68, 34), ("15 Pro Max", 430, 932, 59, 34), ("16 Pro Max", 440, 956, 62, 34), ("tablet", 768, 1024, 24, 20)]
MEASURE = r"""()=>{var q=function(s){return document.querySelector('#paywall '+s);}, r=function(s){var e=q(s); return e?e.getBoundingClientRect():null;}, f=function(x){return Math.round(x*10)/10;}, S=q('.pwd'), L=function(s){var e=q(s); return e?Math.round(e.getBoundingClientRect().height/parseFloat(getComputedStyle(e).lineHeight)):0;};
 var a=r('.pwd-reel'), c=r('.pwd-cov')||r('.pwd-lock'), x=r('.pwex'), li=[].map.call(document.querySelectorAll('.pwelinks a'),function(e){var g=document.createRange(); g.selectNodeContents(e); return g.getBoundingClientRect();}), y=r('.pwd-by')||r('.pwd-edit');
 return {side:S.scrollWidth-S.clientWidth, down:S.scrollHeight-S.clientHeight, ratio:f(a.height/a.width*100)/100, reel:[f(a.left),f(a.top),f(a.width),f(a.height)], cover:c?[f(c.width),f(c.height)]:null, hits:!!c&&c.right>x.left&&c.top<x.bottom, h2:L('h2'), sub:L('.pwd-sub'), term:L('#pwterm'), edit:L('.pwd-edit'), foot:f(y.bottom-a.bottom), xTop:f(x.top),
  small:[].filter.call(document.querySelectorAll('#paywall button,#paywall a'),function(e){var b=e.getBoundingClientRect(); return b.width<43.9||b.height<43.9;}).map(function(e){return e.textContent||'X';}), cut:[].filter.call(document.querySelectorAll('#paywall h2,.pwd-sub,.pwd-term,.pwelegal,.obcta,.obfree,.pwelinks a,.tpr,.tper,.tn'),function(e){return e.scrollWidth>e.clientWidth+1;}).map(function(e){return e.className||e.tagName;}),
  gap:f(Math.min(li[1].left-li[0].right,li[2].left-li[1].right)), under:f(innerHeight-r('.pwelinks').bottom), go:f(r('#pwgo').bottom), free:r('#pwfree')?f(r('#pwfree').bottom):null, vh:innerHeight};}"""


async def sizes(b, o):
    async def run(use):
        p = await Phone().open(b, o, ls=kept(SCEN[60]), wait=4200)
        for name, w, h, st, sb in PHONES:
            await p.pg.set_viewport_size({"width": w, "height": h}); await p.js("(a)=>{document.getElementById('inset').textContent='#onb,#paywall.pwe{--ob-st:'+a[0]+'px;--ob-sb:'+a[1]+'px}'; closePaywall();}", [st, sb])
            await p.js("(u)=>openPaywall(undefined,u==='free'?{onbt:{proof:null}}:{})", use); await p.pg.wait_for_timeout(420); m = await p.js(MEASURE); tiny = h <= 640
            why = [k for k, x in (("sideways", m["side"] > 0), ("scrolls", m["down"] > 0 and not tiny), ("reel under 5:4", m["ratio"] < (1.24 if w > 340 else 1.04)), ("cover under the X", m["hits"]), ("headline %d lines" % m["h2"], m["h2"] != 2), ("line under it wraps", m["sub"] != 1), ("price line wraps", m["term"] != 1), ("small tap", bool(m["small"])), ("cut", bool(m["cut"])), ("X in the clock", m["xTop"] < st), ("links touch", m["gap"] < 10),
                                  ("over the home bar", not tiny and m["under"] < max(sb, 8) - .5), ("the free button is off the first screen", use == "free" and m["free"] > h), ("the uploader is off the reel's foot", not 3 <= m["foot"] <= 5)) if x]
            check("%s %dx%d, %s: fits" % (name, w, h, use), not why, [why, m])
        check("sizes, %s: no page errors" % use, not p.errs, p.errs); await p.done()
    yield run("free"); yield run("full")

    async def words(size):
        LONG = [("long", "Don\u2019t Stop The Music x Memories x Time To Pretend (Slowed + Reverb) - Festival Edit 2026 VIP", "somebody.with.a.very.long.name.that.goes.on"), ("one long word", "SUPERCALIFRAGILISTIC_EXPIALIDOCIOUS_BOOTLEG", "dj"), ("emoji", "\ud83d\udd25 Levels x Good Time \ud83d\ude2d\ud83d\udc94 (Slowed)".encode("utf-16", "surrogatepass").decode("utf-16"), "murase \u2728"),
                ("Arabic", "\u0631\u064a\u0645\u0643\u0633 \u062d\u0628\u064a\u0628\u064a - \u0628\u0637\u064a\u0621 (Slowed)", "\u0646\u0648\u0631"), ("Hindi", "\u0915\u0947\u0938\u0930\u093f\u092f\u093e - \u0938\u094d\u0932\u094b\u0921 \u0930\u0940\u092e\u093f\u0915\u094d\u0938", "\u0930\u093e\u0939\u0941\u0932"), ("two letters", "ily", "x"), ("only dashes", "- - -", "x"), ("no uploader", "Night Drive", "")]
        for name, t, by in LONG:
            d = copy.deepcopy(SCEN[60]); d["exact"].update(title=t, uploader=by); d["candidates"] = [dict(d["exact"])]; p = await Phone().open(b, o, size, ls=kept(d), wait=4200); await p.pg.click("#scanpill"); s = await p.look(500); m = await p.js(MEASURE)
            g = await p.js("()=>{var e=document.querySelector('.pwd-edit'),r=document.createRange(),R=e.closest('.pwd-find').getBoundingClientRect(),b=document.querySelector('.pwd-by').getBoundingClientRect(),x=document.querySelector('.pwex').getBoundingClientRect(),t=e.getBoundingClientRect(); return {in:t.left>=R.left-.5&&t.right<=R.right+.5&&b.right<=R.right+.5,top:t.top>=x.bottom-2||t.right<x.left,lines:Math.round(t.height/22),dash:/^[\\s\\-]|[\\s\\-]$/.test(e.textContent)}}")
            check("%dx%d title, %s: whole lines in its column, clear of the X, never on a loose dash" % (size[0], size[1], name), (s["d"] and m["side"] <= 0 and m["down"] <= 0 and not m["cut"] and g["in"] and g["top"] and 1 <= g["lines"] <= 5 and not g["dash"]) or (name == "only dashes" and s["d"] and m["side"] <= 0), [s["edit"], s["by"], g, m]); await p.done()
    yield words(BIG); yield words(SE)


# ------------------------------------------------------------------ the one thing that moves
PIXEL = "()=>{var v=document.querySelector('#paywall video'); if(!v||!v.videoWidth) return null; var c=document.createElement('canvas'); c.width=c.height=8; var x=c.getContext('2d'); x.drawImage(v,0,0,8,8); return [].slice.call(x.getImageData(4,4,1,1).data,0,3);}"


async def motion(b, o):
    async def plays():
        p = await Phone().open(b, o, new=True); await p.pg.click("#ob-skip"); a = await p.look(150); check("the clip isn't asked for while the screen slides in", a["d"] and a["video"] and not a["video"]["src"] and a["video"]["paused"], a["video"])
        can = await p.js("()=>!!document.createElement('video').canPlayType('video/mp4; codecs=\"avc1.42E01E\"')")
        if not can: print("SKIP the clip: this browser has no H.264"); await p.done(); return
        await p.pg.wait_for_function("()=>document.querySelector('.pwd-pic').classList.contains('on')"); s = await p.look(); c = await p.js(PIXEL)
        check("then it plays muted and inline, and shows only from its own moment (never the frames before it)", s["video"]["muted"] and s["video"]["inline"] and s["video"]["t"] >= .8 and c and c[1] > 60 > c[0], [s["video"], c])
        s = await p.look(1300); c = await p.js(PIXEL); check("it stops after its moment and holds the last frame", s["video"]["paused"] and 1.4 <= s["video"]["t"] <= 1.62 and s["video"]["shown"] and c[1] > 60, [s["video"], c])
        s = await p.look(900); check("and doesn't start again by itself", s["video"]["paused"], s["video"]); await p.press(".pwd-reel", "tap"); s = await p.look(250); check("a tap plays it again from its start", not s["video"]["paused"] and .8 <= s["video"]["t"] <= 1.4, s["video"]); s = await p.look(1200); check("once", s["video"]["paused"], s["video"])
        await p.press(".pwd-reel", "tap"); await p.pg.wait_for_timeout(120); await p.pg.click("#pwx"); v = await p.js("()=>{var v=document.querySelector('#paywall video'); return !v||(v.paused&&!v.getAttribute('src'));}"); check("closing the screen stops it for good", v and not p.errs, p.errs); await p.done()
        p = await Phone().open(b, o, pwm={"buy": "success"}); await p.pg.click("#scanpill"); await p.pg.wait_for_function("()=>document.querySelector('.pwd-pic').classList.contains('on')"); await p.press(".pwd-reel", "tap"); await p.js("()=>proOn()"); v = await p.js("()=>{var v=document.querySelector('#paywall video'); return !v||(v.paused&&!v.getAttribute('src'));}"); check("so does Plus turning on", v); await p.done()
        p = await Phone().open(b, o); await p.js("()=>{openPaywall(); setTimeout(closePaywall,150);}"); await p.pg.wait_for_timeout(900); s = await p.look(); check("closed before it starts: it never loads", not s["open"] and not [u for u in p.reqs if ".mp4" in u], p.reqs); await p.done()
    yield plays()

    async def still():
        p = await Phone().open(b, o, new=True, reduced=True); await p.pg.click("#ob-skip"); s = await p.look(900); r = await p.js("()=>document.getAnimations().filter(function(a){var t=a.effect&&a.effect.target;return t&&document.getElementById('paywall').contains(t)}).length")
        check("Reduce Motion: no video in the page, no request for one, nothing animates", is_example(s) and s["video"] is None and not [u for u in p.reqs if ".mp4" in u] and r == 0, [s["video"], r]); await p.done()
        p = await Phone().open(b, o, pics={"pwd-TestReelA11.mp4": 404}); await p.pg.click("#scanpill"); s = await p.look(1200); await p.press(".pwd-reel", "tap"); s = await p.look(300)
        check("a clip that won't load: the still stays, a tap breaks nothing", is_example(s) and not s["video"]["shown"] and not p.errs, [s["video"], p.errs]); await p.done()
        p = await Phone().open(b, o); await p.js("()=>{HTMLMediaElement.prototype.play=function(){return Promise.reject(new DOMException('no','NotAllowedError'));};}"); await p.pg.click("#scanpill"); s = await p.look(900); check("a phone that refuses to play it (Low Power Mode): the still stays, no errors", is_example(s) and not s["video"]["shown"] and not p.errs, [s["video"], p.errs]); await p.done()
        p = await Phone().open(b, o, ls=kept(SCEN[60]), wait=4200); await p.pg.click("#scanpill"); s = await p.look(700); check("their own reel is a still: no video, no request", s["video"] is None and s["who"] == "@ledger.test" and not [u for u in p.reqs if ".mp4" in u], s["video"]); await p.done()
    yield still()


# ------------------------------------------------------------------ the example stays on the phone
async def phone(b, o):
    OFF = {k: v for k, v in F.flags(None, ex=False).items() if k not in ("paywall_d", "pwd_ex")}
    share = lambda: "share?engine=%s&url=%s" % (urllib.parse.quote(o, ""), urllib.parse.quote(LG.CLIP % 61, ""))

    async def keep():
        p = await Phone().open(b, o); k = await p.js("()=>localStorage.getItem('addify-pwd')"); check("the example is kept on the phone after the first answer", bool(k) and K.EX["img"] in k and "reels" not in k, (k or "")[:120])
        n0 = len(p.reqs); await p.pg.reload(wait_until="load"); await p.pg.wait_for_timeout(1200); a = [u for u in p.reqs[n0:] if "/onb/flags" in u]; v = F.flags(None, ex=False)["pwd_ex"]["v"]
        check("the next launch says which one it holds, so it isn't sent again, and keeps it", len(a) == 1 and a[0].endswith("/onb/flags?pwd=" + v) and k == await p.js("()=>localStorage.getItem('addify-pwd')"), a)
        await p.pg.click("#scanpill"); s = await p.look(500); check("and the screen has it", is_example(s) and not p.errs, [s, p.errs]); await p.done()
        kv = {"addify-pwd": k, "addify-scans-life": "3", **({"addify-pw-first": "year"} if FIRST == "year" else {})}   # a phone that has had the server's answer before
        p = await Phone().open(b, o, ls=kv, late=4, path=share(), wait=900); s = await p.look(); check("a reel shared into the closed app with no scans left, the answer still on its way: the new screen, whole", is_example(s) and look_ok(s, PAIR2, ""), s)
        await p.pg.wait_for_timeout(3800); check("the answer landing under it changes nothing", (await p.look()) == s or is_example(await p.look()), ""); await p.done()
        p = await Phone().open(b, o, ls=dict(kept(SCEN[60]), **kv), late=4, path=share(), wait=900); s = await p.look(); check("the same, with an exact find of their own on the phone: that one", is_own(s, 60, "Night Drive (Sped Up)", "own-uploader") and look_ok(s, PAIR2, "") and not p.errs, [s, p.errs]); await p.done()
        p = await Phone().open(b, o, ls=kv, flags=OFF); await p.pg.click("#scanpill"); s = await p.look(500); check("switched off: the kept example goes with the first answer, and it's today's screen", s["old"] and not s["d"] and await p.js("()=>localStorage.getItem('addify-pwd')") is None and "pwd_open" not in p.evs, s); await p.done()
        old = json.loads(k); old["v"] = "older"; old["ex"]["edit"] = "Old Example"; p = await Phone().open(b, o, ls={"addify-pwd": old}); await p.pg.click("#scanpill"); s = await p.look(500); check("a newer example replaces the kept one", is_example(s) and "Old Example" not in await p.js("()=>localStorage.getItem('addify-pwd')"), s["edit"]); await p.done()
        o2 = dict(json.loads(k), on="owner"); p = await Phone().open(b, o, ls={"addify-pwd": o2, "addify-scans-life": "3"}, late=4, path=share(), wait=900); s = await p.look(); check("an owner's copy on a phone that isn't one: today's screen", s["open"] and s["old"], s); await p.done()
    yield keep()

    async def junk():
        for name, v in (("not JSON", "{oops"), ("null", "null"), ("a number", "7"), ("no pictures", {"on": True, "v": "a", "ex": {"edit": "x"}}), ("an address for a picture", {"on": True, "v": "a", "ex": dict(K.EX, img="https://evil.test/x.jpg")}), ("a picture that can't be drawn", {"on": True, "v": "a", "ex": dict(K.EX, img="data:image/png;base64,AAAA")})):
            p = await Phone().open(b, o, ls={"addify-pwd": v, "addify-scans-life": "3"}, late=3, path=share(), wait=1200); s = await p.look(); check("a bad copy on the phone (%s): today's screen until the answer comes, no errors" % name, s["open"] and s["old"] and not s["d"] and not p.errs and not [u for u in p.reqs if "evil" in u], [s["d"], s["reel"], p.errs])
            await p.pg.wait_for_timeout(2600); await p.js("()=>{closePaywall(); openPaywall();}"); s = await p.look(500); check("then the new one (%s)" % name, is_example(s) and not p.errs, [s["d"], p.errs]); await p.done()
        p = await Phone().open(b, o, wait=50); await p.js("()=>{Storage.prototype.setItem=function(){throw new DOMException('full','QuotaExceededError');};}"); await p.pg.wait_for_timeout(1500); await p.pg.click("#scanpill"); s = await p.look(500); check("a full phone: the screen still works this time", is_example(s) and not p.errs, [s["d"], p.errs]); await p.done()
        p = await Phone().open(b, o, flags=OFF, wait=1500); r = [u for u in p.reqs if "/onb/flags" in u]; check("a phone that never had it asks as today", r == [o + "/onb/flags"], r); await p.done()
    yield junk()


# ------------------------------------------------------------------ hands, keys and VoiceOver
async def hands(b, o):
    async def order():
        p = await Phone().open(b, o, new=True); await p.pg.click("#ob-skip"); s = await p.look(700); await p.js("()=>pwMsg('A line from the store')")
        r = await p.js(r"""()=>{var out=[]; (function w(e){if(e.nodeType!==1||e.hidden||e.getAttribute('aria-hidden')==='true'||getComputedStyle(e).visibility==='hidden') return; var role=e.getAttribute('role'), tag=e.tagName, l=e.getAttribute('aria-label'), t=(e.textContent||'').replace(/\u00a0/g,' ').trim();
          if(role==='img'||role==='radio'||role==='status'||role==='button'||/^(BUTTON|H2|A)$/.test(tag)||(tag==='P'&&!e.children.length)){out.push((role||tag.toLowerCase())+': '+(l||t)); return;} [].forEach.call(e.children,w);})(document.querySelector('#paywall .pwes')); return out;}""")
        want = ["button: Close", "img: A reel, found as its exact upload: Example Edit (Slowed), by exampler on SoundCloud.", "status: A line from the store", "h2: " + PAIR1[0], "p: " + PAIR1[1], *["radio: " + {"month": "Addify Plus Monthly, 3 days free, $4.99 per month", "year": "Addify Plus Yearly, Save 58%, 3 days free, $24.99 per year"}[k] for k in (FIRST, OTHER)], "p: " + term(FIRST), "button: Start 3-day free trial", "p: " + REST, "button: Start with 3 free scans", "a: Terms of Use", "a: Privacy Policy", "button: Restore purchases"]
        check("VoiceOver, in order", r == want, [x for x in zip(r + [None] * 20, want) if x[0] != x[1]]); g = await p.js("()=>{var d=document.querySelector('#paywall [role=dialog]'); return [d.getAttribute('aria-label'),d.getAttribute('aria-modal'),d===document.activeElement,document.getElementById('app').hasAttribute('inert'),document.getElementById('pwb').getAttribute('role')]}")
        check("a dialog named Addify Plus with the focus, the page behind it out of reach", g == ["Addify Plus", "true", True, True, "radiogroup"], g); check("Terms and Privacy open where they do today", s["links"] == [["Terms of Use", "https://support.addify.app/terms.html", "_blank"], ["Privacy Policy", "https://support.addify.app/privacy.html", "_blank"], ["Restore purchases", "#", None]], s["links"])
        await p.pg.keyboard.press("Escape"); s = await p.look(300); check("Escape closes it", not s["open"] and s["state"] == "idle" and p.evs.count("onb_pw_not_now") == 1 and "pw_close" not in p.evs, p.evs); await p.done()
    yield order()
    DRAG = """(d)=>{var S=document.querySelector('#paywall .pwes'), g=document.querySelector('.pwd-reel'), r=g.getBoundingClientRect(), y=r.top+40, x=r.left+20;
      var mk=function(yy){return new Touch({identifier:1,target:g,clientX:x,clientY:yy,pageX:x,pageY:yy});}, ev=function(t,yy){var T=t==='touchend'?[]:[mk(yy)]; g.dispatchEvent(new TouchEvent(t,{bubbles:true,cancelable:true,touches:T,changedTouches:[mk(yy)],targetTouches:T}));};
      ev('touchstart',y); ev('touchmove',y+d/2); ev('touchmove',y+d); var m=S.style.transform; ev('touchend',y+d); return m;}"""

    async def drag():
        p = await Phone().open(b, o); await p.pg.click("#scanpill"); await p.look(500); m = await p.js(DRAG, 40); s = await p.look(400); check("a short drag springs back", s["open"] and "40" in m, m); await p.js(DRAG, 140); s = await p.look(400); check("a drag down closes it, counted as today", not s["open"] and "pw_close" not in p.evs, p.evs); await p.done()
        p = await Phone().open(b, o, (320, 568, 20, 0), new=True); await p.pg.click("#ob-skip"); await p.look(500); await p.js("()=>{document.querySelector('#paywall .pwes').scrollTop=30;}"); await p.js(DRAG, 140); s = await p.look(300); x = await p.js("()=>{var r=document.getElementById('pwx').getBoundingClientRect();return [r.top>=0,r.bottom<=100]}"); check("a tiny phone scrolls: a drag from inside the scroll doesn't close it and the X stays in reach", s["open"] and x == [True, True], [s["open"], x]); await p.done()
    yield drag()

    async def double():
        p = await Phone().open(b, o, SE); g = await p.js("()=>{var r=document.getElementById('scanpill').getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]}")
        await p.pg.touchscreen.tap(*g); await p.pg.wait_for_timeout(110); await p.pg.touchscreen.tap(*g); s = await p.look(700); check("a double tap on the scans pill opens it once and leaves it open", s["open"] and p.evs == ["pw_open", "pwd_open"], p.evs)
        x = await p.js("()=>{var r=document.getElementById('pwx').getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]}"); await p.pg.touchscreen.tap(*x); await p.pg.wait_for_timeout(110); await p.pg.touchscreen.tap(*x); s = await p.look(700)
        check("a double tap on the X closes it, and the second tap doesn't reach the pill behind it", not s["open"] and p.evs == ["pw_open", "pwd_open", "pw_close"], p.evs); await p.pg.touchscreen.tap(*g); s = await p.look(600); check("and the pill works again right after", s["open"], p.evs)
        await p.pg.wait_for_timeout(400); await p.pg.touchscreen.tap(*x); await p.pg.wait_for_timeout(90); await p.pg.touchscreen.tap(*(await p.js("()=>{var r=document.getElementById('tb-prof').getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]}"))); s = await p.look(500); check("a quick tap somewhere else after closing it still counts", s["state"] == "profile" and not s["open"] and not p.errs, s["state"]); await p.done()
        p = await Phone().open(b, o, ls={"addify-scans-life": "2"}); await p.scan(63); g = await p.js("()=>{var r=document.getElementById('pwlkgo').getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]}")
        await p.pg.touchscreen.tap(*g); await p.pg.wait_for_timeout(200); await p.pg.touchscreen.tap(*g); s = await p.look(700); c = await p.js("()=>__calls.filter(function(c){return c.indexOf('buy')===0}).length"); check("a double tap on See the exact edit never buys and never closes it", s["open"] and s["lock"] and c == 0 and "pw_buy" not in p.evs and not p.errs, [s["open"], c, p.evs]); await p.done()
    yield double()

    async def twice():
        p = await Phone().open(b, o); await p.js("()=>{openPaywall(); openPaywall(undefined,{onbt:{proof:null}}); openPaywall();}"); s = await p.look(700); c = await p.js("()=>[document.querySelectorAll('#paywall').length,document.querySelectorAll('.pwd').length,document.querySelectorAll('#pwgo').length,document.querySelectorAll('#paywall video').length]")
        check("opened three times in a row: one screen, one clip, still whole", c == [1, 1, 1, 1] and is_example(s) and look_ok(s, PAIR2, ""), [c, s]); await p.press("#pwgo", "dblclick"); s = await p.look(300); k = await p.js("()=>__calls.filter(function(c){return c.indexOf('buy')===0}).length"); check("two quick taps on the button: Apple is asked once at a time", k <= 2 and p.evs.count("pw_buy") == k and not p.errs, [k, p.errs]); await p.done()
        p = await Phone().open(b, o, (852, 393, 0, 20)); await p.pg.click("#scanpill"); s = await p.look(500); m = await p.js("()=>{var S=document.querySelector('.pwd');S.scrollTop=9999;var r=document.querySelector('.pwelinks').getBoundingClientRect();return [S.scrollWidth-S.clientWidth,r.bottom<=innerHeight]}"); check("turned on its side: it scrolls to the end, nothing sideways", is_example(s) and m == [0, True], m)
        await p.pg.set_viewport_size({"width": 393, "height": 852}); await p.pg.wait_for_timeout(300); m = await p.js(MEASURE); check("and turned back it fits again", m["down"] <= 0 and m["side"] <= 0 and m["h2"] == 2, m); await p.done()
        p = await Phone().open(b, o, ls={"addify-theme": "light"}); await p.js("()=>document.documentElement.setAttribute('data-theme','light')"); await p.pg.click("#scanpill"); await p.look(400); g = await p.js("()=>['.pwd','.pwplan[aria-checked=true]','#pwgo'].map(function(s){return getComputedStyle(document.querySelector('#paywall '+s)).backgroundColor})"); check("a light phone still gets the dark screen", g == ["rgb(23, 20, 31)", "rgb(42, 36, 57)", "rgb(107, 95, 224)"], g); await p.done()
    yield twice()


# ------------------------------------------------------------------ the newest answer counts, and an edit marked wrong is out for good
SHORT = "https://vt.tiktok.com/ZS%02d%s/"   # TikTok makes a new one for every share, and the video's key can't be read off it
_of = LG.scen_of
LG.scen_of = lambda u: (lambda m: LG.SCEN.get(int(m[1])) if m else _of(u))(re.search(r"vt\.tiktok\.com/ZS(\d\d)", u or ""))
REPLAY, BUSY = dict(replay=True, soft_hit=True, vid_ok=False), dict(uncached=True, vid_ok=False)   # answers the phone keeps no copy of


async def said(b, o):
    A, R = ("Night Drive (Sped Up)", "own"), ("Corrected Upload (Slowed)", "right")
    def ans(k, e=A, near=False, **c):
        d = find(k, e[0], e[1] + "-up", art=sc("%s%d" % (e[1], k)), **({"vspeed": 1.03} if near else {})); d.update(c); LG.SCEN[k] = {"final": d, "hold": 200}; return d
    shows = lambda s, k, e: s["open"] and s["d"] and s["edit"] == e[0] and s["by"].startswith(e[1] + "-up") and "reel%d." % k in s["reel"]["src"] and "%s%d-t500x500" % (e[1], k) in s["cov"]["src"]
    NOOFFER = {"addify-trial-offer": "1"}

    async def home(p, ms=700): await p.js("()=>goHome()"); await p.pg.wait_for_timeout(ms)
    async def pill(p, ms=0): await home(p, 700 + ms); await p.pg.click("#scanpill"); s = await p.look(500); await p.js("()=>closePaywall()"); return s

    async def wrong(k, what, first):
        ans(k, **first); p = await Phone().open(b, o, ls=NOOFFER); await p.scan(link=SHORT % (k, "a")); await p.pg.click("#vfn"); s = await pill(p)
        check("an X on a short link the phone can't read, %s: that edit is off the paywall" % what, is_example(s), [s["who"], s["edit"]])
        ans(k, R); await p.scan(link=SHORT % (k, "a")); s = await pill(p); check("scanned again, the right edit this time (%s): that one" % what, shows(s, k, R), [s["edit"], s["by"], s["cov"]])
        ans(k, **first); p2 = p; p = await Phone().open(b, o); await p.scan(link=SHORT % (k, "a")); await p.pg.click("#vfn"); await home(p); ans(k, R); await p.scan(link=SHORT % (k, "a")); await p.pg.click("#vfy"); await p.pg.wait_for_selector("#paywall:not([hidden])"); s = await p.look(700); p.errs += p2.errs; await p2.done()
        check("and the offer after the check shows what the card behind it does (%s)" % what, shows(s, k, R) and p.evs.count("trial_open") == 1 and not p.errs, [s["edit"], p.evs, p.errs]); await p.done()
    yield wrong(70, "the engine's own replay", REPLAY); yield wrong(71, "an answer marked uncached", BUSY)

    async def changed():
        for k, near, e in ((72, False, R), (73, True, A)):
            ans(k, **BUSY); p = await Phone().open(b, o, ls=NOOFFER); await p.scan(k); s = await pill(p); one = shows(s, k, A); ans(k, e, near, **(BUSY if near else {})); await p.scan(k); s = await pill(p, 2600)
            check("the same reel again, " + ("now only the closest version: the example" if near else "another edit: the new one"), one and (is_example(s) if near else shows(s, k, R)) and not p.errs, [one, s["edit"], s["by"], p.errs]); await p.done()
    yield changed()

    async def again():
        ans(74); p = await Phone().open(b, o, ls=NOOFFER); await p.scan(link=SHORT % (74, "a")); await p.pg.click("#vfn"); await home(p); await p.scan(link=SHORT % (74, "b")); s = await pill(p, 2600)
        check("marked wrong, shared again, and the engine says the same: still not theirs", is_example(s) and await p.js("(k)=>!!(lsGet('addify-vid-v1','{}')||{})[k]", LG.SCEN[74]["final"]["vkey"]), s["edit"])
        await p.pg.reload(wait_until="load"); await p.pg.wait_for_timeout(4200); await p.pg.click("#scanpill"); s = await p.look(500); check("nor after a relaunch, with the phone's own copy there", is_example(s), s["edit"]); await p.js("()=>closePaywall()")
        await p.scan(link=SHORT % (74, "b")); await p.pg.click("#vfy"); await home(p); await p.scan(link=SHORT % (74, "b")); s = await pill(p); check("a check takes the X back", shows(s, 74, A) and not p.errs, [s["edit"], p.errs]); await p.done()
    yield again()

    async def older():
        ans(75); p = await Phone().open(b, o, ls=dict(kept(SCEN[61]), **NOOFFER), wait=4200); await p.scan(75); s = await pill(p); one = shows(s, 75, A); await p.scan(75); await p.pg.click("#vfn"); s = await pill(p, 2600)
        check("marked wrong with an older exact find on the phone: that one", one and is_own(s, 61, "Second One (Slowed)", "second-uploader") and not p.errs, [one, s["edit"], p.errs]); await p.done()
    yield older()

    async def copy_left():
        d = copy.deepcopy(ans(76)); p = await Phone().open(b, o, ls=dict(kept(d), **NOOFFER), wait=4200); await p.pg.click("#scanpill"); s = await p.look(500); one = shows(s, 76, A); await p.js("()=>closePaywall()"); ans(76, A, True, **BUSY); await p.scan(link=SHORT % (76, "z")); s = await pill(p, 2600)
        check("a copy the phone still holds doesn't come back once a newer card said otherwise", one and is_example(s) and not p.errs, [one, s["edit"], p.errs]); await p.done()
        p = await Phone().open(b, o, ls=dict(kept(d), **{"addify-verdicts": {d["url"]: "wrong"}}), wait=4200); await p.pg.click("#scanpill"); s = await p.look(500); check("a copy whose X is still on (marked while this look was off): the example", is_example(s) and not p.errs, s["edit"]); await p.done()
    yield copy_left()

    async def before():
        url = LG.CLIP % 78; ans(78); p = await Phone().open(b, o, ls=dict(NOOFFER, **{"addify-verdicts": {url: "wrong"}})); await p.scan(78); s = await pill(p, 2600)
        check("an X from before this version, where only the link was kept: scanned again and still marked, that reel has no edit here", is_example(s) and not p.errs, [s["edit"], p.errs])
        await p.scan(78); await p.pg.click("#vfy"); await home(p); await p.scan(78); s = await pill(p); check("until a check takes it back", shows(s, 78, A) and not p.errs, [s["edit"], p.errs]); await p.done()
    yield before()

    async def twolinks():
        ans(77); p = await Phone().open(b, o); await p.scan(link=SHORT % (77, "a")); await p.js("()=>trialOff()"); await home(p); await p.scan(link=SHORT % (77, "b")); await p.pg.click("#vfy"); await p.pg.wait_for_selector("#paywall:not([hidden])"); s = await p.look(500); n = sum("own77-t500x500" in u for u in p.reqs if "/ev" not in u)
        check("the same reel by two links, the same edit: theirs in the offer", shows(s, 77, A) and not p.errs, [s["edit"], n, p.errs]); await p.done()
    yield twolinks()


# ------------------------------------------------------------------ a tap already on its way when the screen slides in
WATCH = """()=>{window.__t={open:0,taps:[]}; var up, o=openPaywall; window.__up=new Promise(function(r){up=r;}); openPaywall=function(f,x){var r=o(f,x), p=document.getElementById('paywall'); if(p&&!p.hidden){window.__t.open=performance.now(); up();} return r;};
  var h=window.webkit.messageHandlers.addifyStore, m=h.postMessage; h.postMessage=function(q){if(q.op==='buy'||q.op==='restore') window.__t.taps.push([q.op,Math.round(performance.now()-window.__t.open)]); return m.call(h,q);};}"""
MID = "(s)=>{var r=document.querySelector(s).getBoundingClientRect(); return [r.left+r.width/2,r.top+r.height/2];}"


async def early(b, o):
    async def tries(what, go):
        for i in range(4):   # a tap this Mac got there later than half a second doesn't count, it's done again
            p = await go(i); await p.pg.wait_for_timeout(500); t = await p.js("()=>window.__t.taps"); s = await p.look(); e = p.errs; await p.done()
            if not t or t[0][1] <= 500: break
        check(what, s["open"] and s["d"] and not t and not e, [t, e] if t or e else s)
    async def twice(p, sel, ms): xy = await p.js(MID, sel); await p.pg.touchscreen.tap(*xy); await p.pg.wait_for_timeout(ms); await p.pg.touchscreen.tap(*xy)

    def back(k, xy, ls=None):
        async def go(i):   # Home, and a finger that comes down as the paywall slides in by itself
            p = await Phone().open(b, o, ls=ls); await p.scan(k); await p.js(WATCH); await p.pg.click("#back"); await p.js("()=>window.__up"); await p.pg.wait_for_timeout(200 - 40 * i); await p.pg.touchscreen.tap(*xy); return p
        return go
    LAST = {"addify-scans-life": "2"}
    yield tries("back Home after the last free scan, a tap meant for the paste box: Apple isn't asked", back(61, (140, 718), LAST)); yield tries("the same with the offer after the first answer", back(60, (140, 718))); yield tries("the same with the You tab, where Restore purchases comes up", back(61, (332, 801), LAST))

    async def see(i): p = await Phone().open(b, o, ls=LAST); await p.scan(63); await p.pg.wait_for_selector("#pwlkgo"); await p.js(WATCH); await twice(p, "#pwlkgo", 400 - 30 * i); return p
    async def skip(i): p = await Phone().open(b, o, new=True); await p.js(WATCH); await twice(p, "#ob-skip", 400 - 30 * i); return p
    yield tries("See the exact edit tapped twice, 0.4 s apart: nothing bought", see); yield tries("Skip tapped twice, 0.4 s apart: nothing bought", skip)

    async def real():
        p = await Phone().open(b, o); await p.pg.click("#scanpill"); await p.pg.wait_for_timeout(650); await p.pg.touchscreen.tap(*await p.js(MID, "#pwgo")); s = await p.look(300); check("a real tap on the button, 0.65 s after it opened: asks Apple, once", p.evs.count("pw_buy") == 1 and await p.js("()=>__calls.filter(function(c){return c.indexOf('buy')===0}).length") == 1 and not p.errs, p.evs)
        await p.js("()=>{closePaywall(); openPaywall();}"); await p.pg.wait_for_timeout(200); await p.pg.touchscreen.tap(*await p.js(MID, "#pwx")); s = await p.look(300); check("the X works from the start", not s["open"] and p.evs.count("pw_close") == 1, p.evs); await p.done()
    yield real()

    async def late():   # the page is busy for 0.7 s right as the screen opens (a slow phone): nobody saw it before that
        p = await Phone().open(b, o); await p.js(WATCH); await p.js("()=>{setTimeout(function(){openPaywall(); var t=performance.now(); while(performance.now()-t<700);},50);}")
        await p.js("()=>new Promise(function(r){setTimeout(function(){requestAnimationFrame(r);},60);})"); await p.pg.touchscreen.tap(*await p.js(MID, "#pwgo")); await p.pg.wait_for_timeout(300); t = await p.js("()=>[window.__t.taps,Math.round(performance.now()-PWD_AT)]")
        check("a phone busy for 0.7 s as it opens: the half second starts when it can be seen", not t[0] and t[1] < 1000 and not p.errs, t); await p.done()
        p = await Phone().open(b, o); await p.js("()=>{pwdLay=function(){throw new Error('x');}; pwdClip=pwdLay;}"); await p.pg.click("#scanpill"); await p.pg.wait_for_timeout(700); await p.press("#pwgo"); await p.pg.wait_for_timeout(200)
        check("the tidying up breaks: the button still buys", p.evs.count("pw_buy") == 1 and not p.errs, [p.evs, p.errs]); await p.pg.click("#pwx"); check("and the X still closes", not (await p.look(300))["open"], p.evs); await p.done()
    yield late()

    F.reload(dict(ENV, CRATE_PAYWALL_D="0")); plain = F.flags(None, ex=False); F.reload(dict(ENV, CRATE_PAYWALL_D="1"))

    async def e2():   # a phone the server hasn't told about this look yet draws the one before it
        p = await Phone().open(b, o, flags=plain, ls=LAST); await p.scan(61); await p.js(WATCH); await p.pg.click("#back"); await p.js("()=>window.__up"); await p.pg.wait_for_timeout(150); await p.pg.touchscreen.tap(*await p.js(MID, "#pwgo")); await p.pg.wait_for_timeout(500); t = await p.js("()=>window.__t.taps"); s = await p.look()
        check("the look before this one: a tap in the first half second doesn't ask Apple either", s["open"] and s["old"] and not t, t); await p.press("#pwgo"); await p.pg.wait_for_timeout(200); check("and one after it does", p.evs.count("pw_buy") == 1 and not p.errs, [p.evs, p.errs]); await p.done()
    yield e2()

    async def after():
        p = await Phone().open(b, o, new=True); await p.pg.click("#ob-skip"); await p.look(700); g = await p.js("()=>{var r=document.getElementById('pwfree').getBoundingClientRect(); return [r.left+120,r.top+12];}"); await p.pg.touchscreen.tap(*g); await p.pg.wait_for_timeout(140); await p.pg.touchscreen.tap(*g); s = await p.look(400); f = await p.js("()=>[(document.activeElement||{}).id,(document.elementFromPoint(%f,%f)||{}).id]" % tuple(g))
        check("Start with 3 free scans tapped twice: Home, and the paste box under the finger doesn't take the cursor", not s["open"] and s["state"] == "idle" and f[0] != "url" and not p.errs, [f, p.errs]); await p.done()
        p = await Phone().open(b, o, pwm={"products": "fail"}); await p.pg.click("#scanpill"); await p.look(700); await p.js("()=>{__pwm.products=40;}"); await twice(p, "#pwgo", 170); s = await p.look(500); check("Try again tapped twice, the prices back at once: the second tap doesn't buy", s["go"] == "Start 3-day free trial" and "pw_buy" not in p.evs, [s["go"], p.evs])
        await p.press("#pwgo"); await p.pg.wait_for_timeout(200); check("and a tap after that does", p.evs.count("pw_buy") == 1 and not p.errs, [p.evs, p.errs]); await p.done()
    yield after()


# ------------------------------------------------------------------ a pull that never ends, a phone on its side, large text
async def turn(b, o):
    PULL = """(how)=>{var S=document.querySelector('#paywall .pwes'), g=document.querySelector('.pwd-reel'), r=g.getBoundingClientRect(), y=r.top+40, x=r.left+20;
      var mk=function(i,yy){return new Touch({identifier:i,target:g,clientX:x+40*i,clientY:yy,pageX:x+40*i,pageY:yy});}, ev=function(t,T,C){g.dispatchEvent(new TouchEvent(t,{bubbles:true,cancelable:true,touches:T,changedTouches:C,targetTouches:T}));};
      ev('touchstart',[mk(1,y)],[mk(1,y)]); ev('touchmove',[mk(1,y+60)],[mk(1,y+60)]); ev('touchmove',[mk(1,y+120)],[mk(1,y+120)]); var m=S.style.transform;
      if(how==='cancel') ev('touchcancel',[],[mk(1,y+120)]); else {ev('touchstart',[mk(1,y+120),mk(2,y)],[mk(2,y)]); ev('touchend',[mk(1,y+120)],[mk(2,y)]); ev('touchend',[],[mk(1,y+120)]);} return m;}"""

    async def pull():
        for how, what in (("cancel", "the phone takes over (Notification Center, a call)"), ("two", "a second finger lands on")):
            p = await Phone().open(b, o); await p.pg.click("#scanpill"); await p.look(500); m = await p.js(PULL, how); s = await p.look(400); t = await p.js("()=>Math.round(document.querySelector('#paywall .pwes').getBoundingClientRect().top)"); check("a pull %s: the screen goes back up, and stays" % what, s["open"] and t == 0 and "120" in m and not p.errs, [t, m, p.errs]); await p.done()
    yield pull()

    async def side(size):
        p = await Phone().open(b, o, size + (0, 0), plat="android"); await p.pg.click("#scanpill"); await p.look(500); m = await p.js("()=>{var S=document.querySelector('.pwd'), t=function(s){return document.querySelector(s).getBoundingClientRect();}, o; S.scrollTop=0; o=[Math.round(t('.pwd-reel').top),Math.round(t('.pwd-cov').top),Math.round(t('#pwx').top)]; S.scrollTop=99999; o.push(Math.round(innerHeight-t('.pwelinks').bottom)); return o;}")
        check("%dx%d, a phone on its side: the top of the reel and the X at the top of the scroll, the links at its end" % size, min(m) >= 0 and not p.errs, m); await p.done()
    for z in ((852, 393), (740, 360), (915, 412), (640, 360)): yield side(z)

    async def tablet():
        for h in (1024, 900, 760):
            p = await Phone().open(b, o, (768, h, 24, 20)); await p.pg.click("#scanpill"); await p.look(400); m = await p.js("()=>{var S=document.querySelector('.pwd'); return [Math.round(document.querySelector('.pwd-reel').getBoundingClientRect().top),Math.round(innerHeight-document.querySelector('.pwelinks').getBoundingClientRect().bottom),S.scrollHeight-S.clientHeight];}")
            check("a tablet 768x%d: centred, or from the top when it doesn't fit" % h, m[0] >= 24 and (m[2] > 0 or abs(m[0] - m[1]) < 40), m); await p.done()
    yield tablet()

    async def turned():
        d = find(78, "Don\u2019t Stop The Music x Memories x Time To Pretend (Slowed + Reverb) - Festival Edit 2026 VIP Mix", "own-uploader"); k = dict(plat="android", pwm={"price": ["TSh 12,900.00", 12900, "TSh 64,900.00", 64900]}, ls=kept(d), wait=4200); out = []
        for size in ((852, 393, 0, 0), (393, 852, 0, 0)):
            p = await Phone().open(b, o, size, **k); await p.pg.click("#scanpill"); s = await p.look(500)
            if size[0] == 852: a = s; await p.pg.set_viewport_size({"width": 393, "height": 852}); s = await p.look(400)
            f = await p.js("()=>[].map.call(document.querySelectorAll('.pwplan'),function(e){var p=e.querySelector('.tpr'), r=document.createRange(); r.selectNodeContents(p); return Math.round(e.getBoundingClientRect().right-r.getBoundingClientRect().right-parseFloat(getComputedStyle(e).paddingRight));})")
            out.append((s["edit"], s["by"], [t["fs"] for t in s["tiles"]])); check("prices keep off the tile's edge" + (", opened on its side and turned upright" if size[0] == 852 else ""), min(f) >= -1 and not p.errs, f); await p.done()
        check("turned upright, the title, the uploader and the prices are what they'd be opened upright", out[0] == out[1] and a["edit"].endswith("Mix") and " on SoundCloud" in a["by"] and out[1][0].endswith("\u2026") and out[1][1] == "own-uploader", [out, a["edit"], a["by"]])
    yield turned()

    async def large(size, use):
        ls = kept(SCEN[60]) if use == "own" else {"addify-scans-life": "2"}; p = await Phone().open(b, o, size + (0, 0), plat="android", ls=ls, wait=4200 if use == "own" else 1500)
        if use == "locked": await p.scan(63)
        await p.js("()=>{var s=document.createElement('style'); s.textContent='html{-webkit-text-size-adjust:200%;text-size-adjust:200%}'; document.head.appendChild(s);}"); await p.pg.wait_for_timeout(200); await p.js("(u)=>{if(u==='locked') document.getElementById('pwlkgo').click(); else openPaywall();}", use); await p.look(600)
        m = await p.js("""()=>{var r=function(s){return document.querySelector('#paywall '+s).getBoundingClientRect();}, h=r('.pwd-reel'), c=r('.pwd-cov,.pwd-lock'), e=r('.pwd-edit'), g=document.createRange(), G=function(s){g.selectNodeContents(document.querySelector('#paywall '+s)); return g.getBoundingClientRect();}, go=r('#pwgo'), t=G('#pwgo');
          return {big:e.height/Math.round(e.height/44)>30, cover:Math.round(c.height), top:Math.round(c.top-h.top), title:Math.round(e.top-c.bottom), reel:h.height/h.width>1.24, name:Math.round(r('.pwplan .pwedot').left-G('.pwplan .tn').right), button:t.top>=go.top&&t.bottom<=go.bottom&&t.left>=go.left&&t.right<=go.right};}""")
        check("%dx%d with Android's largest text, %s: the edit keeps its picture, nothing above the screen, the plan's name clear of its dot, the button round its words" % (size + (use,)), m["big"] and m["cover"] >= 40 and m["top"] >= 0 and m["title"] >= 0 and m["reel"] and m["name"] >= 0 and m["button"] and not p.errs, [m, p.errs]); await p.done()
    for z in ((360, 740), (412, 915)): yield large(z, "own"); yield large(z, "locked")

    async def quiet():
        p = await Phone().open(b, o); await p.pg.click("#scanpill"); await p.look(500); check("the clip is no stop of its own for a screen reader", await p.js("()=>document.querySelector('#paywall video').getAttribute('aria-hidden')") == "true"); await p.done()
    yield quiet()


# ------------------------------------------------------------------ the right column: the uploader's line, long titles, the cover's edge, the store's line
GAP = """()=>{var r=function(s){return document.querySelector('#paywall '+s).getBoundingClientRect();}, h=r('.pwd-set'), c=r('.pwd-cov,.pwd-lock'), e=document.querySelector('.pwd-edit'), x=h.right-32, f=function(n){return Math.round(n*10)/10;};
 return {lines:Math.round(e.getBoundingClientRect().height/22), under:f(c.top-(h.top+32)), side:f(x-c.right), edge:f(h.right-c.right), foot:f(r('.pwd-by,.pwd-edit').bottom), down:document.querySelector('.pwd').scrollHeight-document.querySelector('.pwd').clientHeight};}"""


async def column(b, o):
    LONG5 = "Don\u2019t Stop The Music x Memories x Time To Pretend (Slowed + Reverb) - Festival Edit 2026 VIP"
    async def size_to(p, w, h, st, sb): await p.js("()=>closePaywall()"); await p.pg.set_viewport_size({"width": w, "height": h}); await p.js("(a)=>{document.getElementById('inset').textContent='#onb,#paywall.pwe{--ob-st:'+a[0]+'px;--ob-sb:'+a[1]+'px}';}", [st, sb])

    async def uploader(size):
        seen = set()
        for by, src in (("Joakin", "soundcloud"), ("wavemagnitude", "soundcloud"), ("SongAudios Channel", "youtube"), ("own-uploader", "soundcloud"), ("QUIET RIVER RECORDS OFFICIAL AND FRIENDS", "soundcloud"), ("\u0646\u0648\u0631 \u0627\u0644\u062f\u064a\u0646 \u0627\u0644\u0645\u0648\u0633\u064a\u0642\u0649", "soundcloud")):
            d = find(79, "Night Drive (Sped Up)", by, source=src); p = await Phone().open(b, o, size, ls=kept(d), wait=4200); await p.pg.click("#scanpill"); s = await p.look(400); name = {"soundcloud": "SoundCloud", "youtube": "YouTube"}[src]; full = by + " on " + name
            m = await p.js("(t)=>{var y=document.querySelector('.pwd-by'), w=document.querySelector('.pwd-find').getBoundingClientRect().width, f=function(x){var c=y.cloneNode(false); c.style.cssText='position:absolute;max-width:none;width:max-content;visibility:hidden'; c.textContent=x; y.parentNode.appendChild(c); var n=c.getBoundingClientRect().width; c.remove(); return n;}; return [f(t[0])<=w-.5,f(t[1])<=w,y.scrollWidth>y.clientWidth];}", [full, by])
            want = full if m[0] else by; seen.add((m[0], m[1])); check("%dx%d, by %s: %s" % (size[0], size[1], full, "the whole line" if m[0] else "the name alone, whole" if m[1] else "the name alone, cut at its end"), s["by"] == want and m[2] is (not m[0] and not m[1]) and s["label"].endswith(", by %s." % full) and not p.errs, [s["by"], s["label"], m]); await p.done()
        check("%dx%d: a line that fits, one that doesn't and a name too long by itself were all there" % size[:2], seen == {(True, True), (False, True), (False, False)}, list(seen))
    yield uploader(BIG); yield uploader(SE)

    async def long():
        for t, n in ((LONG5, 5), ("Silver Maple -Your hands, What A Sudden Kind Of Quietness -", 0)):
            p = await Phone().open(b, o, ls=kept(find(79, t, "dj")), wait=4200); bad5 = []
            for name, w, h, st, sb in PHONES:
                if w > 599: continue
                await size_to(p, w, h, st, sb); await p.js("()=>openPaywall()"); await p.pg.wait_for_timeout(420); m = await p.js(GAP)
                if (m["side"] < 0 and m["under"] < (12 if h >= 780 else 0)) or m["down"] > (0 if h > 640 else 60) or (n and w > 340 and w < 430 and m["lines"] != n): bad5.append([name, m])
            check("a title of %s lines on every phone: the cover never reaches under the X, 12 px clear where they meet" % (n or "3 or 4"), not bad5 and not p.errs, bad5 or p.errs); await p.done()
    yield long()

    async def edge():
        p = await Phone().open(b, o, ls={"addify-scans-life": "2"}); await p.scan(63); off = []
        for w, h, st, sb in ((414, 896, 48, 34), (420, 912, 68, 34), (430, 932, 59, 34), (440, 956, 62, 34), (412, 915, 0, 0)):
            for u in ("example", "locked"):
                await size_to(p, w, h, st, sb); await p.js("(u)=>openPaywall(undefined,u==='locked'?{lock:lastResult}:{})", u); await p.pg.wait_for_timeout(420); m = await p.js(GAP)
                if abs(m["edge"]) > .6 or m["down"] > 0: off.append([w, h, u, m])
        check("the biggest phones, without the free button: the cover (or the lock) ends on the column's edge", not off, off)
        await size_to(p, 440, 956, 62, 34); await p.js("()=>openPaywall(undefined,{onbt:{proof:null}})"); await p.pg.wait_for_timeout(420); m = await p.js(GAP); check("and with it, the cover stays the smaller one", m["edge"] > 30 and not p.errs, [m, p.errs]); await p.done()
    yield edge()

    async def lines():
        p = await Phone().open(b, o); await p.pg.click("#scanpill"); await p.look(400)
        r = await p.js("(T)=>{var e=document.querySelector('.pwd-edit'), n=function(){return Math.round(e.getBoundingClientRect().height/22);}, o=[]; e.style.webkitLineClamp='99'; T.forEach(function(t){e.textContent=pwdTitle(t); var a=n(); e.style.textWrap='wrap'; var w=n(); e.style.textWrap=''; if(a>w) o.push([t,a,w]);}); return o;}",
                       ["Silver Maple -Your hands, What A Sudden Kind Of Quietness -", LONG5, "Lanterns x Good Day (Slowed)", "MONTAGEM FAROL (SUPER SLOWED + REVERB) - DJ PALMARES", "Teach Me How to Dougie x Only Time - Cali Swag District x Enya (Mashup)", "after hours x blinding lights but it's the best transition ever", "Somebody That I Used To Know (HARDTEKK REMIX)", "Night Drive (Sped Up)"])
        check("a title never takes more lines than it needs (Safari did, one in ten)", not r and not p.errs, r); await p.done()
    yield lines()

    async def line(size):
        t = "%dx%d " % size[:2]; p = await Phone().open(b, o, size, new=True); await p.pg.click("#ob-skip"); await p.look(500); out = []
        for msg in ("Checking your Apple ID...", "Your purchase is pending. Addify Plus turns on as soon as the App Store confirms it.", "Couldn\u2019t reach the App Store. Your purchase is pending. Addify Plus turns on as soon as the App Store confirms it."):
            await p.js("(m)=>pwMsg(m)", msg); m = await p.js("()=>{var r=function(s){return document.querySelector('#paywall '+s).getBoundingClientRect();}, a=r('.pwemsg'), g=document.createRange(); g.selectNodeContents(document.querySelector('#paywall .pwemsg')); var w=g.getBoundingClientRect(); return {h:Math.round(a.height),over:Math.round(r('.pwd-edit').top-a.top),mid:Math.round((w.top-a.top)-(a.bottom-w.bottom)),wide:Math.round(a.width-r('.pwd-set').width),ring:getComputedStyle(document.querySelector('#paywall .pwemsg')).boxShadow};}")
            out.append(m)
        check(t + "the store's line covers a two-line title whole, its words in the middle, on a hairline of its own", [x["h"] for x in out] == [68, 68, 90] and all(x["over"] >= -2 and abs(x["mid"]) <= 1 and x["wide"] == 0 and "0px 0px 0px 1px" in x["ring"] for x in out) and not p.errs, out); await p.done()
    yield line(BIG); yield line(SE)

    async def small():
        TINY = (320, 568, 20, 0); p = await Phone().open(b, o, TINY, pwm={"price": ["NGN 7,900.00", 7900, "NGN 39,900.00", 39900]}); await p.pg.click("#scanpill"); s = await p.look(500)
        m = await p.js("()=>[].map.call(document.querySelectorAll('.pwplan'),function(e){var p=e.querySelector('.tpr'), r=document.createRange(); r.selectNodeContents(p); return Math.round(e.getBoundingClientRect().right-r.getBoundingClientRect().right-parseFloat(getComputedStyle(e).paddingRight));})"); c = await p.js("()=>getComputedStyle(document.querySelector('.pwd-pic img')).objectPosition")
        check("320x568: the longest price stays in its tile, never under 14 px", min(m) >= -4 and s["tiles"][0]["fs"] == s["tiles"][1]["fs"] >= 14 and not p.errs, [m, s["tiles"]]); check("320x568: the crop sits a sixth higher, clear of the top of a head", c.startswith("50% 69.7"), c); await p.done()
    yield small()


# ------------------------------------------------------------------ the reels it ships with
async def real(b, o):
    if not (REAL and os.path.exists(os.path.join(REAL, "pwd.json"))): print("SKIP the real reels: no pwd.json in CRATE_ONB_EX_DIR"); return
    F.reload(dict(ENV, CRATE_ONB_EX_DIR=REAL, CRATE_PAYWALL_D="1")); X = F.flags(None); E = X["pwd_ex"]
    check("the real files: pwd.json loads, and every file it names is there", X["paywall_d"] is True and all(F.clip(p)[0] == 200 for p in [E["ex"]["clip"]] + [r[k] for r in E["reels"].values() for k in ("img", "clip")]))
    size = len(json.dumps(F.flags(None, ex=False))); check("the answer a phone gets once is under 110 KB, then under 300 bytes", size < 110000 and len(json.dumps(F.flags(None, ex=False, have=E["v"]))) < 300, size)
    names = [(r["who"], r["res"]["exact"]["title"]) for r in X["examples"]]; check("every practice reel has its still and clip", all(re.search(r"([\w-]+)\.mp4", r["clip"])[1] in E["reels"] or re.search(r"([\w-]+)\.mp4", r["clip"])[1] == E["ex"]["id"] for r in X["examples"]))

    async def play(i):
        p = await Phone().open(b, o, new=True)
        if i is None: await p.pg.click("#ob-skip")
        else: await p.practise(i)
        s = await p.look(400); w = "the example" if i is None else "practice reel %d" % i; who = E["ex"]["who"] if i is None else names[i][0]; ok = s["d"] and s["who"] == who and s["reel"]["ok"] and s["cov"]["ok"] and look_ok(s, PAIR1, "Start with 3 free scans") and not re.search(r"^[\s-]|[\s-]$", s["edit"])
        z = await p.js("()=>[document.querySelector('.pwd-pic img').naturalWidth,document.querySelector('.pwd-cov').naturalWidth]"); check("%s: %s, its still at 540 px" % (w, who), ok and z[0] == 540, [s, z])
        try: await p.pg.wait_for_function("()=>document.querySelector('.pwd-pic').classList.contains('on')", timeout=5000); await p.pg.wait_for_function("()=>document.querySelector('#paywall video').paused||document.querySelector('#paywall video').ended", timeout=4000); v = (await p.look())["video"]; f = E["ex"] if i is None or who == E["ex"]["who"] else next(r for c, r in E["reels"].items() if c in X["examples"][i]["clip"]); check("%s: its clip plays its moment and rests" % w, v["shown"] and v["t"] > f["from"] + .9 and not p.errs, [v, f["from"], f.get("to"), p.errs])
        except Exception as e: check("%s: its clip plays its moment and rests" % w, False, [str(e)[:200], (await p.look())["video"]])
        await p.done()
    for i in (None, 0, 1, 2): yield play(i)


PARTS = {"switch": switch, "off": off, "uses": uses, "locked": locked, "own": own, "states": states, "sizes": sizes, "motion": motion, "phone": phone, "hands": hands, "said": said, "early": early, "turn": turn, "column": column, "real": real}


async def main():
    from playwright.async_api import async_playwright
    pick = [s for s in os.environ.get("SEC", ",".join(PARTS)).split(",") if s in PARTS]; mock = LG.Mock(HTML); o = mock.start(); F.reload(dict(ENV, CRATE_PAYWALL_D="1"))
    async with async_playwright() as p:
        eng = os.environ.get("PW_BROWSER", "chrome"); b = None
        gate = asyncio.Semaphore(int(os.environ.get("JOBS", "3")))   # three pages at a time in one browser

        async def go(c):
            async with gate:
                try: await c
                except Exception as e: check("ran to the end", False, repr(e)[:500])
        for s in pick:
            t = time.time()
            if s == "switch": await switch(None, o); print("-- switch %.0f s" % (time.time() - t), flush=True); continue
            if b is None: b = await (p.webkit.launch(headless=True) if eng == "webkit" else p.chromium.launch(channel=None if eng == "chromium" else eng, headless=True, args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"]))
            F.reload(dict(ENV, CRATE_PAYWALL_D="1")); await asyncio.gather(*[go(c) async for c in PARTS[s](b, o)]); print("-- %s %.0f s" % (s, time.time() - t), flush=True)
        print("%d checks, %d fail" % (n, bad), flush=True)
        try: await asyncio.wait_for(b.close() if b else asyncio.sleep(0), 10)
        except asyncio.TimeoutError: pass        # headless Chrome can hang here on a Mac; it goes with its driver
        K.clean(); os._exit(1 if bad else 0)

if __name__ == "__main__": asyncio.run(main())
