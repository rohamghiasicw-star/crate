"""EDIT LOCK 1219 (Roham, Sat 19 Dec 2026, "yes" to idea 2; mockups ?pwmock=B3a / ?pwmock=B3b on paywall-mock-1218,
3a8acfb) and FREE SCANS 1219 (4 free scans decided, the number a server switch: CRATE_FREE_SCANS on /onb/flags).

The scan that uses a person's LAST free scan shows its card with the exact upload held back: the upload row blurs under
"Your exact edit is ready" and "See the exact edit", which opens E2 with that scan's edit, blurred, as its proof. Nothing
on or off the card carries the upload (Open in tiles, cover, share sheet, Send to a friend, the app's banner, Finds), the
vote waits, and a purchase unlocks the same card in place with Finds taking the full answer. Never for Plus, owners, a
song-only answer or a miss.

Same harness as test_paywall_live1219.py: crate.html on the promise ledger's mock engine (extra scenarios added here for
songs of their own), a StoreKit stand-in, nothing leaves the machine. Every flow runs with the server saying 3 and 4.

Check ids: L* the lock, K* no leak, U* unlock, N* never locked, F* the free-scan number, S* stats, X* errors.
Screenshots (real flow, 390x844 and 375x667) go to EDITLOCK_SHOTS (default ./shots-paywall-live): lock-card-*, lock-e2-*.

PAYWALL_D=1 runs it with the new look on (PAYWALL D 1226, test_pwd_kit.py): the finds then carry a reel picture and a cover.
Usage: PW_BROWSER=chrome /usr/bin/python3 test_editlock1219.py [crate.html]"""
import asyncio, copy, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_promise_ledger as LG
import test_pwd_kit as PD
HTML = open(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "crate.html"), encoding="utf-8").read()
OUT = os.environ.get("EDITLOCK_SHOTS", os.path.join(HERE, "shots-paywall-live")); os.makedirs(OUT, exist_ok=True)
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Addify-iOS/1.1"
YEARLY, MONTHLY = "com.addify.app.unlimited.yearly", "com.addify.app.unlimited.monthly"

# ---- scenarios with songs of their own (Finds keys on song + artist), added to the ledger mock's table
CROWN = {41: "https://soundcloud.com/lock-uploader/lock-song-41-slowed", 42: "https://soundcloud.com/lock-uploader/open-song-42-slowed",
         45: "https://soundcloud.com/lock-uploader/lock-song-45-slowed", 46: "https://soundcloud.com/lock-uploader/lock-song-46-slowed"}
YT_EXACT = "https://www.youtube.com/watch?v=LockTest441"
def crowned_as(n, song, artist="Lock Artist", yt_exact=False):
    d = LG.crowned(n)
    d["base_song"], d["base_artist"], d["credit"] = song, artist, song
    old = d["exact"]["url"]; new = CROWN.get(n, "https://soundcloud.com/lock-uploader/song-%d" % n)
    d["exact"] = dict(d["exact"], url=new, title=song + " (slowed)", uploader="lock-uploader")
    if PD.ON: d["thumb"], d["exact"]["art"] = PD.REEL, PD.COVER
    for c in d["candidates"]:
        if c["url"] == old: c.update(url=new, title=song + " (slowed)", uploader="lock-uploader")
        else: c["url"] = c["url"].replace("ledger-uploader", "lock-uploader-%d" % n).replace("LedgerTest1", "LockOther%02d" % n)
    if yt_exact:
        d["links"] = [dict(l, exact=True, url=YT_EXACT) if l["kind"] == "youtube" else l for l in d["links"]]
    return d
def bare_as(n, song):
    d = LG.found_bare(n); d["base_song"], d["base_artist"], d["credit"] = song, "Bare Artist", song; return d
LG.SCEN.update({
    41: {"final": crowned_as(41, "Lock Song 41", yt_exact=True), "hold": 300},
    42: {"final": crowned_as(42, "Open Song 42"), "hold": 300},
    43: {"final": bare_as(43, "Bare Song 43"), "hold": 300},
    45: {"final": crowned_as(45, "Lock Song 45"), "hold": 300},
    46: {"final": crowned_as(46, "Lock Song 46"), "hold": 300}})
UPLOADS = {41: [c["url"] for c in LG.SCEN[41]["final"]["candidates"]] + [YT_EXACT, "LockTest441", "LockOther41"]}

STORE = r"""window.ADDIFY_NATIVE={platform:'ios',version:'1.1',share:true,store:true};
window.__calls=[]; window.__opened=[];
(function(){var C=window.__pwm||{};
 var rows=function(){return [{id:'%(M)s',name:'Addify Plus Monthly',price:'$4.99',amount:4.99,period:'month',trial:'3 days free',trialValue:3,trialUnit:'day'},
   {id:'%(Y)s',name:'Addify Plus Yearly',price:'$24.99',amount:24.99,period:'year',trial:'3 days free',trialValue:3,trialUnit:'day'}];};
 window.webkit={messageHandlers:{addify:{postMessage:function(m){window.__opened.push(m);}},
  addifyStore:{postMessage:function(m){m=m||{}; window.__calls.push(m.op);
   if(m.op==='status') return Promise.resolve({pro:!!C.pro});
   if(m.op==='products') return Promise.resolve(rows());
   if(m.op==='buy') return Promise.resolve(C.buy==='success'?{pro:true,error:''}:{pro:!!C.pro,error:'cancelled'});
   if(m.op==='restore') return Promise.resolve({pro:!!C.pro,error:''});
   return Promise.resolve({});}}}};})();""" % {"M": MONTHLY, "Y": YEARLY}
INSET = r"""document.addEventListener('DOMContentLoaded',function(){var s=document.createElement('style');
s.textContent='#onb,#paywall.pwe{--ob-st:%dpx;--ob-sb:%dpx}'; document.head.appendChild(s);});"""
SIZES = {"390x844": (390, 844, 47, 34), "375x667": (375, 667, 20, 0)}
FINAL = ("()=>{var R=document.getElementById('result'); return !!R&&!!R.querySelector('.hero')&&!document.getElementById('livelist')"
         "&&!document.querySelector('#result .htrack .rl:not(.done)')&&document.getElementById('app').getAttribute('data-state')==='locked';}")
CARD = r"""(uploads)=>{var R=document.getElementById('result'), vis=function(e){if(!e) return false; var r=e.getBoundingClientRect(), c=getComputedStyle(e);
   return r.width>0&&r.height>0&&c.display!=='none'&&c.visibility!=='hidden'&&!e.closest('[hidden]');};
 var hrefs=[].map.call(R.querySelectorAll('[href]'),function(a){return a.getAttribute('href');});
 var plays=[].concat.apply([],[].map.call(R.querySelectorAll('[data-play],[data-url],[data-ytid],[data-src],iframe'),function(a){
   return ['data-play','data-url','data-ytid','data-src','src'].map(function(k){return a.getAttribute(k)||'';});}));
 var lk=R.querySelector('.pwlk'), btn=document.getElementById('pwlkgo'), send=document.getElementById('sendbtn');
 var tiles=[].map.call(R.querySelectorAll('.openin .opl'),function(a){return [a.textContent.trim(),a.getAttribute('href'),a.getAttribute('aria-label')];});
 var crown=R.querySelector('.pwshelf .pwlist')||null;
 var leak=hrefs.concat(plays).filter(function(h){return uploads.some(function(u){return h&&h.indexOf(u)>=0;});});
 return {locked:R.classList.contains('pwlock'), lk:!!lk&&vis(lk), lkText:lk?(lk.innerText||'').replace(/\s+/g,' ').trim():'',
  btn:btn?btn.textContent:'', title:(R.querySelector('.hero .rtitle')||{}).textContent||'', artist:(R.querySelector('.hero .rartist')||{}).textContent||'',
  xchip:vis(R.querySelector('.hero .xchip')), xchipText:(R.querySelector('.hero .xchip')||{}).textContent||'',
  tiles:tiles, leak:leak, vote:vis(document.getElementById('vfy'))||vis(document.getElementById('vfn'))||vis(document.getElementById('vfeed')),
  sendBg:send?getComputedStyle(send).backgroundColor:'', sendVis:vis(send),
  rowInert:!!(crown&&crown.firstElementChild&&crown.firstElementChild.hasAttribute('inert')),
  crownRow:(function(){var a=R.querySelector('.list .trk.top,.list a.trk'); return a?a.getAttribute('href'):null;})(),
  opened:(window.__opened||[]).slice(), calls:(window.__calls||[]).slice(),
  finds:JSON.parse(localStorage.getItem('crate-saved')||'[]'), used:+(localStorage.getItem('addify-scans-life')||0),
  free:typeof FREE_SCANS!=='undefined'?FREE_SCANS:null, pill:(document.getElementById('scanpill')||{}).textContent||'',
  pillBars:document.querySelectorAll('#scanpill .sbars i').length, pillLabel:(document.getElementById('scanpill')||{getAttribute:function(){return '';}}).getAttribute('aria-label')}}"""
E2 = r"""()=>{var ov=document.getElementById('paywall'), c=ov&&ov.querySelector('.pwecard'), h=ov&&ov.querySelector('.pwehero,.pwd-hero');
 return {open:!!ov&&!ov.hidden, lock:!!c&&c.classList.contains('pwelock')||!!(ov&&ov.querySelector('.pwd-lock')), line:(ov&&ov.querySelector('.pwe-lockln,.pwd-lock+.pwd-edit')||{}).textContent||'', text:ov?ov.textContent:'',
  heroLabel:h?h.getAttribute('aria-label'):'', h:((ov&&ov.querySelector('#pwh'))||{}).textContent||'',
  editBlur:c?getComputedStyle(c.querySelector('.pwe-edit')).filter:'', tiles:ov?ov.querySelectorAll('.pwplan').length:0}}"""
res = []
def check(cid, what, ok, ev): res.append((cid, what, bool(ok), ev)); print(("PASS " if ok else "FAIL ") + cid + "  " + what + ("" if ok else "  " + json.dumps(ev, default=str)[:800]))
def evs(ctx, since=0): return [u.split("e=")[1].split("&")[0] for u in ctx.reqs[since:] if "/ev?" in u]
async def main():
    from playwright.async_api import async_playwright
    mock = LG.Mock(HTML); origin = mock.start()
    async with async_playwright() as p:
        eng = os.environ.get("PW_BROWSER", "webkit")
        if eng == "chrome": b = await p.chromium.launch(channel="chrome", headless=True)
        elif eng == "chromium": b = await p.chromium.launch(headless=True)
        else: b = await p.webkit.launch(headless=True)
        async def fresh(free=4, used=0, pwm=None, owner=False, size="390x844", dsf=2):
            w, h, st_, sb = SIZES[size]
            ctx = await b.new_context(viewport={"width": w, "height": h}, device_scale_factor=dsf, has_touch=True, color_scheme="dark", user_agent=UA)
            pre = "window.__pwm=" + json.dumps(pwm or {"pro": False}) + ";" + STORE + LG.INIT + (INSET % (st_, sb))
            pre += "try{localStorage.setItem('addify-pin-shown','1');localStorage.setItem('addify-free-checked','1');" + \
                   ("localStorage.setItem('addify-scans-life','%d');" % used) + ("localStorage.setItem('addify-own','1');" if owner else "") + "}catch(e){}"
            await ctx.add_init_script(pre)
            ctx.reqs = []; ctx.posts = []
            ctx.on("request", lambda r: ctx.reqs.append(r.url))
            async def outside(route):
                u = route.request.url
                if u.startswith(origin): return await route.continue_()
                if PD.pic(u): return await route.fulfill(status=200, content_type="image/png", body=PD.pic(u))
                if u.startswith("https://w.soundcloud.com/player/api.js"): return await route.fulfill(status=200, content_type="application/javascript", body=LG.SC_API)
                if u.startswith("https://www.youtube.com/iframe_api"): return await route.fulfill(status=200, content_type="application/javascript", body=LG.YT_API)
                if route.request.resource_type in ("document", "sub_frame"): return await route.fulfill(status=200, content_type="text/html", body="<!doctype html><body>stub</body>")
                return await route.fulfill(status=404, body="")
            await ctx.route("**/*", outside)
            await ctx.route("**/onb/flags*", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(PD.add({"tryit": True, "free_scans": free}))))
            async def share(route):
                ctx.posts.append(route.request.post_data or "")
                await route.fulfill(status=200, content_type="application/json", body='{"ok":true,"url":"https://addify.app/s/locktest"}')
            await ctx.route("**/sharelink", share)
            pg = await ctx.new_page(); errs = []; pg.on("pageerror", lambda e: errs.append(str(e)[:200])); pg.errs = errs
            await pg.goto(origin + "/?engine=" + origin, wait_until="load"); await pg.wait_for_timeout(1500)
            return ctx, pg
        async def scan(pg, n):
            await pg.evaluate("()=>{if(document.getElementById('app').getAttribute('data-state')!=='idle') goHome();}"); await pg.wait_for_timeout(700)
            await pg.evaluate("()=>{var p=document.getElementById('paywall'); if(p&&!p.hidden) closePaywall();}")
            await pg.fill("#url", LG.CLIP % n); await pg.click("#gobtn")
            await pg.wait_for_function(FINAL, timeout=40000); await pg.wait_for_timeout(1500)
        async def card(pg, n=41):   # every upload this scenario carries: none may be linked from a locked card
            fin = LG.SCEN[n]["final"]; ups = list(UPLOADS.get(n, [])) + [c["url"] for c in (fin.get("candidates") or [])]
            if fin.get("exact"): ups.append(fin["exact"]["url"])
            return await pg.evaluate(CARD, ups)
        async def section(name, fn):
            if os.environ.get("SEC") and name not in os.environ["SEC"].split(","): return   # run part of the file
            try: await fn()
            except Exception as e: check("X-" + name, "section ran to the end", False, str(e)[:300])

        for N in (3, 4):
            # ---- 1. the scans before the last stay open; the last free scan is locked
            async def _s1(N=N):
                ctx, pg = await fresh(free=N, used=N - 2)
                await scan(pg, 42); a = await card(pg, 42)
                check("L1-%d" % N, "%d free: scan %d of %d (not the last) shows the whole card, nothing locked" % (N, N - 1, N),
                      not a["locked"] and not a["lk"] and a["crownRow"] == CROWN[42] and a["free"] == N, {k: a[k] for k in ("locked", "crownRow", "free", "used")})
                n0 = len(ctx.reqs)
                await scan(pg, 41); c = await card(pg, 41)
                check("L2-%d" % N, "%d free: the last free scan (%d of %d) holds the exact edit back: 'Your exact edit is ready' and 'See the exact edit'" % (N, N, N),
                      c["locked"] and c["lk"] and c["lkText"].startswith("Your exact edit is ready") and c["lkText"].endswith("See the exact edit") and c["btn"] == "See the exact edit" and c["used"] == N,
                      {k: c[k] for k in ("locked", "lk", "lkText", "btn", "used")})
                check("L3-%d" % N, "%d free: song, artist, the 'Matched, exact version' chip and the cover stay; the upload row is inert" % N,
                      c["title"] == "Lock Song 41" and c["artist"] == "Lock Artist" and c["xchip"] and "Matched, exact version" in c["xchipText"] and c["rowInert"], c)
                check("K1-%d" % N, "%d free: no link, play button or player on the card points at the upload (SoundCloud and YouTube tiles search the song)" % N,
                      not c["leak"] and not any("slowed" in (t[1] or "") for t in c["tiles"]) and any(t[0] == "SoundCloud" and "soundcloud.com/search" in (t[1] or "") for t in c["tiles"]) and
                      any(t[0] == "YouTube" and "youtube.com/results" in (t[1] or "") for t in c["tiles"]), {"leak": c["leak"], "tiles": c["tiles"]})
                check("L4-%d" % N, "%d free: the right / X vote waits, and Send to a friend steps down to the secondary look" % N,
                      not c["vote"] and c["sendVis"] and c["sendBg"] in ("rgb(33, 28, 46)",), {"vote": c["vote"], "sendBg": c["sendBg"]})
                bridge = [m for m in c["opened"] if isinstance(m, dict) and m.get("type") == "result"]
                check("K2-%d" % N, "%d free: the app's Match found banner gets the song only (no upload, no uploader, no speed)" % N,
                      bridge and bridge[-1].get("exact") is None and bridge[-1].get("song") == "Lock Song 41" and not bridge[-1].get("speed"), bridge[-1:])
                f = [x for x in c["finds"] if x.get("song") == "Lock Song 41"]
                check("K3-%d" % N, "%d free: Finds stores the song only (the song's name and link, no edit, no speed), marked held" % N,
                      f and f[0].get("lk") == 1 and f[0].get("title") == "Lock Song 41" and not f[0].get("speed") and not f[0].get("edit") and
                      not any(u in json.dumps(f[0]) for u in UPLOADS[41] + [CROWN[41]]) and "(slowed)" not in json.dumps(f[0]), f)
                await pg.click("#sendbtn"); await pg.wait_for_timeout(700)
                await pg.click("#share"); await pg.wait_for_timeout(700)
                c2 = await card(pg, 41)
                shares = [m for m in c2["opened"] if isinstance(m, dict) and m.get("type") == "share"]
                check("K4-%d" % N, "%d free: Send to a friend and the share button send the song only (the share link's body names no upload)" % N,
                      len(shares) >= 2 and ctx.posts and all(not any(u in p for u in UPLOADS[41] + [CROWN[41]]) and '"kind": "song"' in p.replace('":"', '": "') for p in ctx.posts),
                      {"shares": shares, "posts": ctx.posts})
                check("S1-%d" % N, "%d free: /ev counts lock_shown once for the locked card" % N, evs(ctx, n0).count("lock_shown") == 1, evs(ctx, n0))
                if N == 4:
                    for size in SIZES:
                        await pg.set_viewport_size({"width": SIZES[size][0], "height": SIZES[size][1]})
                        await pg.wait_for_function("()=>!document.querySelector('#scannote.on')", timeout=8000)   # the count toast has gone
                        await pg.evaluate("()=>{var l=document.querySelector('.pwlk'); if(l) l.scrollIntoView({block:'nearest'});}")
                        await pg.wait_for_timeout(1200)
                        await pg.screenshot(path=os.path.join(OUT, "lock-card-%s.png" % size))
                    await pg.set_viewport_size({"width": 390, "height": 844})
                # ---- the button opens E2 with this scan's edit
                n1 = len(ctx.reqs)
                await pg.click("#pwlkgo"); await pg.wait_for_timeout(2600)
                e = await pg.evaluate(E2)
                check("L5-%d" % N, "%d free: 'See the exact edit' opens E2 (R3 copy) with this scan's edit blurred under the lock line%s" % (N, " (not there at all on the new look)" if PD.ON else ""),
                      e["open"] and e["lock"] and e["line"] == "Your exact edit is ready" and e["heroLabel"] == "Your exact edit is ready" and
                      e["h"] == "Found the song but not the right version?" and ("blur" in e["editBlur"] if not PD.ON else "Lock Song" not in e["text"] and "lock-uploader" not in e["text"]) and e["tiles"] == 2, e)
                check("S2-%d" % N, "%d free: /ev counts lock_tap then pw_open" % N, evs(ctx, n1)[:2] == ["lock_tap", "pw_open"], evs(ctx, n1))
                if N == 4:
                    for size in SIZES:
                        await pg.set_viewport_size({"width": SIZES[size][0], "height": SIZES[size][1]}); await pg.wait_for_timeout(300)
                        await pg.screenshot(path=os.path.join(OUT, "lock-e2-%s.png" % size))
                    await pg.set_viewport_size({"width": 390, "height": 844})
                await pg.click("#pwx"); await pg.wait_for_timeout(400)
                # ---- reopening the same clip stays locked
                await scan(pg, 41); c3 = await card(pg, 41)
                check("L6-%d" % N, "%d free: the same clip scanned again stays locked and uses no scan" % N, c3["locked"] and c3["used"] == N and not c3["leak"], {k: c3[k] for k in ("locked", "used", "leak")})
                check("X1-%d" % N, "%d free: no page errors" % N, not pg.errs, pg.errs)
                await ctx.close()
            await section("s1-%d" % N, _s1)

            # ---- 2. a purchase unlocks the card in place and Finds takes the full answer
            async def _s2(N=N):
                ctx, pg = await fresh(free=N, used=N - 1, pwm={"pro": False, "buy": "success"})
                await scan(pg, 41); c = await card(pg, 41)
                based = sum(1 for _, path, clip in mock.log if path == "/base" and clip == LG.CLIP % 41)
                await pg.click("#pwlkgo"); await pg.wait_for_timeout(900)
                n0 = len(ctx.reqs)
                await pg.click("#pwgo"); await pg.wait_for_timeout(1200)
                u = await card(pg, 41)
                based2 = sum(1 for _, path, clip in mock.log if path == "/base" and clip == LG.CLIP % 41)
                f = [x for x in u["finds"] if x.get("song") == "Lock Song 41"]
                check("U1-%d" % N, "%d free: buying unlocks the same card in place (no rescan): the upload row and its link are back, the vote too" % N,
                      c["locked"] and not u["locked"] and not u["lk"] and u["crownRow"] == CROWN[41] and based2 == based, {"before": c["locked"], "after": {k: u[k] for k in ("locked", "crownRow")}, "base": [based, based2]})
                check("U2-%d" % N, "%d free: Finds takes the full answer (the upload's link and title), no longer held" % N,
                      f and f[0].get("url") == CROWN[41] and not f[0].get("lk") and f[0].get("title") != "Lock Song 41", f)
                check("S3-%d" % N, "%d free: /ev counts pw_buy, pw_buy_monthly, lock_buy, pw_paid_monthly and lock_paid" % N,
                      all(x in evs(ctx, n0) for x in ("pw_buy", "pw_buy_monthly", "lock_buy", "pw_paid_monthly", "lock_paid")), evs(ctx, n0))
                check("X2-%d" % N, "%d free: no page errors unlocking" % N, not pg.errs, pg.errs)
                await ctx.close()
            await section("s2-%d" % N, _s2)

            # ---- 3. never locked: Plus, owner, song-only, a miss
            async def _s3(N=N):
                for label, kw in (("Plus", {"pwm": {"pro": True}}), ("owner", {"owner": True})):
                    ctx, pg = await fresh(free=N, used=N - 1, **kw)
                    await scan(pg, 45); c = await card(pg, 45)
                    check("N1-%d-%s" % (N, label), "%d free: a phone with %s is never locked (the upload row and its link show)" % (N, label),
                          not c["locked"] and not c["lk"] and c["crownRow"] == CROWN[45], {k: c[k] for k in ("locked", "crownRow")})
                    await ctx.close()
                ctx, pg = await fresh(free=N, used=N - 1)
                await scan(pg, 43); c = await pg.evaluate(CARD, [])
                check("N2-%d" % N, "%d free: a song-only answer on the last free scan stays fully open (nothing to hold back) and counts" % N,
                      not c["locked"] and not c["lk"] and c["title"] == "Bare Song 43" and c["used"] == N, {k: c[k] for k in ("locked", "title", "used")})
                await ctx.close()
                ctx, pg = await fresh(free=N, used=N - 1)
                await pg.fill("#url", LG.CLIP % 5); await pg.click("#gobtn"); await pg.wait_for_timeout(4000)
                c = await pg.evaluate(CARD, [])
                check("N3-%d" % N, "%d free: a miss on the last free scan stays free: no lock, still one scan left" % N, not c["locked"] and c["used"] == N - 1, {k: c[k] for k in ("locked", "used")})
                await scan(pg, 46); c = await card(pg, 46)
                check("N4-%d" % N, "%d free: so the next scan with an upload is the last free one, and it is locked" % N, c["locked"] and c["used"] == N, {k: c[k] for k in ("locked", "used")})
                await ctx.close()
            await section("s3-%d" % N, _s3)

        # ---- 4. the free-scan number follows the server
        async def _s4():
            for N in (3, 4):
                ctx, pg = await fresh(free=N, used=0)
                c = await pg.evaluate(CARD, [])
                kept = await pg.evaluate("()=>localStorage.getItem('addify-free-n')")
                check("F1-%d" % N, "Server says %d: FREE_SCANS is %d, the pill reads '%d left' with %d bars, the phone keeps %d for the next launch" % (N, N, N, N, N),
                      c["free"] == N and c["pill"] == "%d left" % N and c["pillBars"] == N and c["pillLabel"] == "%d free scans left" % N and kept == str(N), c)
                await pg.click("#tb-prof"); await pg.wait_for_timeout(600)
                you = await pg.evaluate("()=>(document.querySelector('#profbody .avarow div > span')||{}).textContent||''")
                check("F2-%d" % N, "Server says %d: the You tab says 'Free · %d scans left'" % (N, N), you == "Free · %d scans left" % N, you)
                # ONB FREE 1219: the onboarding card's paywall step says the same number on its free button (was "Not now")
                await pg.evaluate("()=>{nav('idle'); openOnb(2,'first');}"); await pg.wait_for_timeout(600)
                ob = await pg.evaluate("()=>{var f=document.getElementById('ob-pwno'), b=document.getElementById('onbbody');"
                                       "return {step:!!b&&b.classList.contains('obpw'), text:f?f.textContent:'', notnow:!!b&&/Not now/.test(b.textContent)};}")
                check("F5-%d" % N, "Server says %d: the onboarding card's free button reads 'Start with %d free scans', no 'Not now'" % (N, N),
                      ob["step"] and ob["text"] == "Start with %d free scans" % N and not ob["notnow"], ob)
                await ctx.close()
            ctx, pg = await fresh(free=4, used=3)
            await pg.fill("#url", LG.CLIP % 42); await pg.click("#gobtn"); await pg.wait_for_function(FINAL, timeout=40000); await pg.wait_for_timeout(1200)
            c = await card(pg, 42)
            check("F3", "4 free with 3 used: a 4th scan still runs (no paywall) and it is the locked one", c["locked"] and c["used"] == 4, {k: c[k] for k in ("locked", "used")})
            await pg.evaluate("()=>goHome()"); await pg.wait_for_timeout(300)
            await pg.fill("#url", LG.CLIP % 45); await pg.click("#gobtn"); await pg.wait_for_timeout(1200)
            gate = await pg.evaluate("()=>({pw:!!document.querySelector('#paywall:not([hidden])'), used:+localStorage.getItem('addify-scans-life'), pill:(document.getElementById('scanpill')||{}).textContent})")
            check("F4", "4 free, all 4 used: a 5th clip opens the paywall and no scan runs", gate["pw"] and gate["used"] == 4, gate)
            await ctx.close()
        await section("s4", _s4)
        check("S4", "Every lock event name fits the stats log (24 characters)", all(len(n) <= 24 for n in ("lock_shown", "lock_tap", "lock_buy", "lock_paid")), None)
        await b.close()
    mock.stop()
    n = len(res); f = sum(1 for r in res if not r[2]); print(f"{n} checks, {n-f} pass, {f} fail   shots: {OUT}")
if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(1 if any(not r[2] for r in res) else 0)
