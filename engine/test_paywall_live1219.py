"""PAYWALL LIVE 1219 (Roham approved, Sat 19 Dec 2026: "do the full, do Instagram, and then add the paywall in"). The
approved mockups (branch paywall-mock-1218, 0ee2e37: ?pwmock=A2i and ?pwmock=E2r3) built into the real page:

  A2i  the onboarding card's paywall step, between "Share a reel to Addify" and "Let's try it on a reel", so it is
       seen before the Instagram / TikTok buttons take the person out of the app. "Not now" goes on to Try it.
       ONB FREE 1219: "Not now" is now a real button right under the purple one, "Start with N free scans" (N the
       server's free_scans), and "Start scanning" shows the step too, as the last screen before Home (section 1d).
  E2   the full-screen paywall wherever openPaywall() opens it: the free-scan pill, Upgrade, a clip after the free
       scans, back home after the last one, the owners' "Show paywall" row.

Same harness as test_ownerpw1218.py / test_onboarding_v6.py: crate.html on the promise ledger's mock engine with a
StoreKit stand-in shaped like StoreKitHandler (EngineWebView.swift); nothing leaves the machine. Each phone sets its
store answers in window.__pwm before the page boots.

Check ids: O* the onboarding step, B* buying from it, P* phones that skip it (Plus, no answer, no store, owner), R* the
owners' replay, E* the full-screen paywall, C* copy, M* motion, S* stats events, L* layout, A* Android, X* errors,
F* the free button (ONB FREE 1219), G* the "Start scanning" way to the step.

Screenshots of the real flow (not the mock) at 390x844 and 375x667 go to PWLIVE_SHOTS (default ./shots-paywall-live):
onb-paywall-*, onb-start-*, e2-pill-*, plus-skip-*.

PAYWALL_D=1 runs it with the new look on (PAYWALL D 1226, test_pwd_kit.py): the onboarding card must stay as it is, and the full-screen
checks read the new screen; the ones about E2's own look (its two-tone headline, its motion) are left to test_paywall_d1226.py.

Usage: PW_BROWSER=chrome /usr/bin/python3 test_paywall_live1219.py [crate.html]
       PW_BROWSER=chrome uses the installed Google Chrome, PW_BROWSER=chromium Playwright's; default WebKit."""
import asyncio, json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_promise_ledger as LG
import test_pwd_kit as PD
HTML = open(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "crate.html"), encoding="utf-8").read()
OUT = os.environ.get("PWLIVE_SHOTS", os.path.join(HERE, "shots-paywall-live")); os.makedirs(OUT, exist_ok=True)
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Addify-iOS/1.1"
YEARLY, MONTHLY = "com.addify.app.unlimited.yearly", "com.addify.app.unlimited.monthly"
STORE = r"""window.ADDIFY_NATIVE={platform:'%(P)s',version:'1.1',share:true,store:true};
window.__calls=[];
(function(){var C=window.__pwm||{};
 var rows=function(){return [{id:'%(M)s',name:'Addify Plus Monthly',price:'$4.99',amount:4.99,period:'month',trial:'3 days free',trialValue:3,trialUnit:'day'},
   {id:'%(Y)s',name:'Addify Plus Yearly',price:'$24.99',amount:24.99,period:'year',trial:'3 days free',trialValue:3,trialUnit:'day'}];};
 window.webkit={messageHandlers:{addify:{postMessage:function(){}},
  addifyStore:{postMessage:function(m){m=m||{}; window.__calls.push(m.op);
   if(m.op==='status') return C.status==='never'?new Promise(function(){}):C.statusMs?new Promise(function(r){setTimeout(function(){r({pro:!!C.pro});},C.statusMs);}):Promise.resolve({pro:!!C.pro});
   if(m.op==='products') return Promise.resolve(rows());
   if(m.op==='buy') return C.buy==='reject'?Promise.reject(new Error('gone')):Promise.resolve(C.buy==='success'?{pro:true,error:''}:{pro:!!C.pro,error:C.buy||'cancelled'});
   if(m.op==='restore') return Promise.resolve({pro:!!C.pro,error:''});
   return Promise.resolve({});}}}};})();"""
NOSTORE = r"""window.ADDIFY_NATIVE={platform:'ios',version:'1.1',share:true}; window.__calls=[];
window.webkit={messageHandlers:{addify:{postMessage:function(){}}}};"""
# a phone's safe area (a desktop browser has none): the page reads it through --ob-st / --ob-sb
INSET = r"""document.addEventListener('DOMContentLoaded',function(){var s=document.createElement('style');
s.textContent='#onb,#paywall.pwe{--ob-st:%dpx;--ob-sb:%dpx}'; document.head.appendChild(s);});"""
SEEN = "localStorage.setItem('addify-onboarded','1');localStorage.setItem('addify-pin-shown','1');"
LEGAL_Y = ("3 days free, then $4.99 per month. Auto-renews until cancelled. Cancel anytime in your Apple ID settings "
           "at least 24 hours before renewal.")
LEGAL_Y_PLAY = ("3 days free, then $4.99 per month. Auto-renews until cancelled. Cancel anytime in the Google Play app "
                "under Payments and subscriptions.")
H_ONB, S_ONB = "Shazam not finding that edit from Instagram?", "Addify finds exact edits, mashups and remixes."
H_E2, S_E2 = "Found the song but not the right version?", "Addify searches SoundCloud and YouTube for it."
EDIT = "Teach Me How to Dougie x Only Time - Cali Swag District x Enya (Mashup)"
E2_EDIT, E2_BY, E2_SAVE, E2_LINE, E2_OPEN = (PD.EX["edit"], "exampler on SoundCloud", "Save 58%", "", ["pw_open", "pwd_open"]) if PD.ON else (EDIT, "aaron on SoundCloud", "SAVE 58%", "About $2.08 a month", ["pw_open"])
# one read of whichever paywall is up: the onboarding card's step (prefix ob-) or E2 (#paywall)
PW = r"""(which)=>{var onb=which==='onb', p=onb?'ob-':'', root=onb?document.getElementById('onbbody'):document.getElementById('paywall');
 var vis=function(e){if(!e) return false; var r=e.getBoundingClientRect(), c=getComputedStyle(e);
   return r.width>0&&r.height>0&&c.visibility!=='hidden'&&c.display!=='none'&&!e.closest('[hidden]');};
 var box=function(e){if(!e) return null; var r=e.getBoundingClientRect(); return {t:Math.round(r.top),b:Math.round(r.bottom),l:Math.round(r.left),r:Math.round(r.right),h:Math.round(r.height),w:Math.round(r.width)};};
 var txt=function(e){return e?(e.innerText||e.textContent||'').replace(/\u00a0/g,' ').replace(/\s+/g,' ').trim():'';};
 var open=onb?(!!root&&root.classList.contains('obpw')&&!document.getElementById('onb').hidden):(!!root&&!root.hidden&&root.classList.contains('pwe'));
 var hd=root&&root.querySelector(onb?'#ob-pwh':'#pwh'), qi=hd&&hd.querySelector('.qi'), go=document.getElementById(p+'pwgo');
 var tiles=root?[].map.call(root.querySelectorAll('.pwplan'),function(t){return {checked:t.getAttribute('aria-checked'), label:t.getAttribute('aria-label'),
   name:txt(t.querySelector('.tn')), tag:txt(t.querySelector('.pwetag,.tsv')), price:txt(t.querySelector('.tpr')), per:txt(t.querySelector('.tper span')||t.querySelector('.tper')),
   small:txt(t.querySelector('.tsm')), green:!!t.querySelector('.tsm.pm'), disabled:t.disabled};}):[];
 var scroller=onb?root:(root&&root.querySelector('.pwes'));
 var dlg=onb?document.querySelector('#onb .onbcard'):(root&&root.querySelector('[role=dialog]'));
 return {open:open, h:txt(hd), qi:txt(qi), qiColor:qi?getComputedStyle(qi).color:'', hColor:hd?getComputedStyle(hd).color:'',
  sub:txt(root&&root.querySelector(onb?'.obs':'.pwesub,.pwd-sub')),
  found:txt(root&&root.querySelector('.pwe-found')), edit:txt(root&&root.querySelector('.pwe-edit,.pwd-edit')),
  hi:txt(root&&root.querySelector('.pwe-edit span')), by:txt(root&&root.querySelector('.pwe-by,.pwd-by')),
  ig:!!(root&&root.querySelector('.pwereel .pwe-tt svg rect')), bars:root?root.querySelectorAll('.pwe-wave i').length:0,
  heroLabel:(root&&root.querySelector('.pwehero')||{getAttribute:function(){return '';}}).getAttribute('aria-label'),
  tiles:tiles, go:go?{text:go.textContent, disabled:go.disabled, vis:vis(go), box:box(go)}:null,
  legal:(txt(document.getElementById(p+'pwterm'))+' '+txt(document.getElementById(p+'pwlegal'))).trim(), msg:txt(document.getElementById(p+'pwm')),
  links:root?[].map.call(root.querySelectorAll('.pwelinks a'),function(a){return [a.textContent,a.getAttribute('href'),a.getAttribute('target')];}):[],
  notnow:vis(document.getElementById('ob-pwno')), free:(function(f){if(!f) return null; var c=getComputedStyle(f);
    return {text:txt(f), vis:vis(f), box:box(f), tag:f.tagName, bg:c.backgroundColor, bw:parseFloat(c.borderTopWidth)||0, bc:c.borderTopColor, color:c.color,
      fs:parseFloat(c.fontSize), afterGo:!!go&&go.nextElementSibling===f};})(onb?document.getElementById('ob-pwno'):null), x:(function(x){return x?{vis:vis(x),label:x.getAttribute('aria-label')}:null;})(onb?null:document.getElementById('pwx')),
  all:txt(root), dlgLabel:dlg?dlg.getAttribute('aria-label'):'', focusIn:!!dlg&&dlg.contains(document.activeElement),
  box:box(onb?document.querySelector('#onb .onbcard'):scroller), vw:innerWidth, vh:innerHeight,
  scroll:scroller?[scroller.scrollHeight,scroller.clientHeight]:null, overX:document.documentElement.scrollWidth-innerWidth,
  dots:[].map.call(document.querySelectorAll('#onbdots i'),function(i){return i.className==='on'?'*':'o';}).join(''),
  pwcard:!!document.querySelector('#onb .onbcard.pwcard'), pro:typeof PRO!=='undefined'?PRO:null, preview:typeof PW_PREVIEW!=='undefined'?PW_PREVIEW:null,
  calls:(window.__calls||[]).slice()}}"""
ONB = r"""()=>{var o=document.getElementById('onb'), b=document.getElementById('onbbody');
 var vis=function(e){var r=e.getBoundingClientRect(); return r.width>0&&r.height>0&&!e.closest('[hidden]');};
 return {open:!!o&&!o.hidden, cls:b?b.className:'', h:((b&&b.querySelector('.obh')||{}).innerText||'').replace(/\s+/g,' ').trim(),
  btns:b?[].filter.call(b.querySelectorAll('button'),vis).map(function(x){return x.textContent.trim();}):[],
  dots:[].map.call(document.querySelectorAll('#onbdots i'),function(i){return i.className==='on'?'*':'o';}).join(''),
  onboarded:localStorage.getItem('addify-onboarded'), pwOpen:!!document.querySelector('#paywall:not([hidden])'),
  pill:(document.getElementById('scanpill')||{}).textContent||'', calls:(window.__calls||[]).slice(),
  state:document.getElementById('app').getAttribute('data-state')}}"""
FINISH = "()=>{document.getAnimations().forEach(function(a){try{if(a.effect&&a.effect.getTiming().iterations!==Infinity) a.finish();}catch(e){}});}"
res = []
def check(cid, what, ok, ev): res.append((cid, what, bool(ok), ev)); print(("PASS " if ok else "FAIL ") + cid + "  " + what + ("" if ok else "  " + json.dumps(ev, default=str)[:700]))
def evs(ctx, since=0): return [u.split("e=")[1].split("&")[0] for u in ctx.reqs[since:] if "/ev?" in u and "e=pw_tr_" not in u]   # TRIAL SEEN 1226: counted at every opening since 26 Dec, tested in test_pwfirst1226
def pwevs(ctx, since=0): return [e for e in evs(ctx, since) if e.startswith(("pw_", "pwd_", "onb_pw_"))]
SIZES = {"390x844": (390, 844, 47, 34), "375x667": (375, 667, 20, 0)}
async def main():
    from playwright.async_api import async_playwright
    mock = LG.Mock(HTML); origin = mock.start()
    async with async_playwright() as p:
        eng = os.environ.get("PW_BROWSER", "webkit")
        if eng == "chrome": b = await p.chromium.launch(channel="chrome", headless=True)
        elif eng == "chromium": b = await p.chromium.launch(headless=True)
        else: b = await p.webkit.launch(headless=True)
        async def fresh(size="390x844", store=True, pwm=None, seen=False, owner=False, plat="ios", reduced=False, dsf=2, wait=1800, free=None):
            w, h, st_, sb = SIZES[size]
            ctx = await b.new_context(viewport={"width": w, "height": h}, device_scale_factor=dsf, has_touch=True, color_scheme="dark",
                                      user_agent=UA, reduced_motion="reduce" if reduced else "no-preference")
            pre = "window.__pwm=" + json.dumps(pwm or {}) + ";" + ((STORE % {"P": plat, "M": MONTHLY, "Y": YEARLY}) if store else NOSTORE)
            pre += INSET % (st_, sb)
            pre += "try{" + (SEEN if seen else "") + ("localStorage.setItem('addify-own','1');" if owner else "") + "}catch(e){}"
            await ctx.add_init_script(pre)
            ctx.reqs = []; ctx.on("request", lambda r: ctx.reqs.append(r.url))
            async def outside(route):
                if route.request.url.startswith(origin): return await route.continue_()
                return await route.fulfill(status=404, body="")
            await ctx.route("**/*", outside)
            flags = PD.add({"tryit": True})
            if free is not None: flags["free_scans"] = free   # FREE SCANS 1219: the server's number (no answer: the page's default, 3)
            await ctx.route("**/onb/flags*", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(flags)))
            pg = await ctx.new_page(); errs = []; pg.on("pageerror", lambda e: errs.append(str(e)[:200])); pg.errs = errs
            await pg.goto(origin + "/?engine=" + origin, wait_until="load")
            if wait: await pg.wait_for_timeout(wait)
            return ctx, pg
        async def pw(pg, which): return await pg.evaluate(PW, which)
        async def onb(pg): return await pg.evaluate(ONB)
        async def to_share(pg):
            await pg.click("#ob-next"); await pg.wait_for_timeout(650)
        async def tap_try(pg, settle=900):
            await pg.click("#ob-try"); await pg.wait_for_timeout(settle)
        async def section(name, fn):   # a section that throws is one FAIL, and the next section still runs
            if os.environ.get("SEC") and name not in os.environ["SEC"].split(","): return   # run part of the file
            try: await fn()
            except Exception as e: check("X-" + name, "section ran to the end", False, str(e)[:300])

        # ---- 1. a fresh install, free (the store says no Plus): the paywall step comes before Try it, both sizes
        #      (ONB FREE 1219: the server says 4 free scans, as live)
        async def _s1():
            for size in SIZES:
                ctx, pg = await fresh(size, pwm={"pro": False}, dsf=3, free=4)
                s0 = await onb(pg); await to_share(pg); s1 = await onb(pg)
                n0 = len(ctx.reqs)
                await tap_try(pg)
                await pg.evaluate(FINISH); await pg.wait_for_timeout(300)
                s = await pw(pg, "onb")
                await pg.screenshot(path=os.path.join(OUT, "onb-paywall-%s.png" % size))
                lab = size
                check("O1", lab + ": welcome and share slides count four dots when the paywall step is due",
                      s0["dots"] == "*ooo" and s1["dots"] == "o*oo" and s1["h"] == "Share a reel to Addify", [s0["dots"], s1["dots"], s1["h"]])
                check("O2", lab + ": 'Try it on a reel' opens the paywall step (not Try it), dot 3 of 4, in the onboarding card at full height",
                      s["open"] and s["dots"] == "oo*o" and s["pwcard"] and s["h"] == H_ONB, s)
                check("C1", lab + ": onboarding copy word for word, 'Shazam not finding' muted on its own line",
                      s["h"] == H_ONB and s["sub"] == S_ONB and s["qi"] == "Shazam not finding" and s["qiColor"] != s["hColor"], [s["h"], s["sub"], s["qi"], s["qiColor"], s["hColor"]])
                check("O3", lab + ": the proof: Instagram reel tile, the wave, 'Exact version found', the mashup title with (Mashup) lit, aaron on SoundCloud",
                      s["ig"] and s["bars"] == 16 and s["found"] == "Exact version found" and s["edit"] == EDIT and s["hi"] == "(Mashup)" and
                      s["by"] == "aaron on SoundCloud" and s["heroLabel"] == "A reel, found as its exact upload: " + EDIT + ", by aaron on SoundCloud.", s)
                t = s["tiles"]
                check("O4", lab + ": plan tiles side by side, Monthly first and chosen ('Billed every month'), Yearly beside it with SAVE 58% and 'About $2.08 a month'",
                      len(t) == 2 and t[1]["name"] == "Yearly" and t[1]["checked"] == "false" and t[1]["tag"] == "SAVE 58%" and t[1]["price"] == "$24.99" and
                      t[1]["per"] == "per year" and t[1]["small"] == "About $2.08 a month" and t[1]["green"] and
                      t[0]["name"] == "Monthly" and t[0]["checked"] == "true" and t[0]["price"] == "$4.99" and t[0]["per"] == "per month" and
                      t[0]["small"] == "Billed every month" and not t[0]["tag"], t)
                check("O5", lab + ": 'Start 3-day free trial', Apple's terms line, Terms / Privacy / Restore, the free button; no close X",
                      s["go"] and s["go"]["text"] == "Start 3-day free trial" and not s["go"]["disabled"] and s["go"]["vis"] and s["legal"] == LEGAL_Y and
                      s["links"] == [["Terms of Use", "https://support.addify.app/terms.html", "_blank"],
                                     ["Privacy Policy", "https://support.addify.app/privacy.html", "_blank"], ["Restore purchases", "#", None]] and
                      s["notnow"] and s["x"] is None, s)
                check("C2", lab + ": no 'Cancel by' anywhere on the card", "cancel by" not in s["all"].lower(), s["all"])
                f, g = s["free"], s["go"]
                check("F1", lab + ": 'Not now' is now a real button right under the purple one: 'Start with 4 free scans' (the server's 4), "
                      "full width, 44 pt or taller, a filled ground and a border, readable type",
                      f and f["tag"] == "BUTTON" and f["text"] == "Start with 4 free scans" and f["vis"] and f["afterGo"] and
                      f["box"]["h"] >= 44 and f["box"]["l"] == g["box"]["l"] and f["box"]["r"] == g["box"]["r"] and 0 <= f["box"]["t"] - g["box"]["b"] <= 16 and
                      f["bg"] not in ("rgba(0, 0, 0, 0)", "transparent") and f["bw"] >= 1 and f["fs"] >= 15 and "Not now" not in s["all"], [f, g["box"]])
                check("L1", lab + ": the card fits the screen with nothing scrolled or cut off, every control on screen",
                      s["box"]["t"] >= 0 and s["box"]["b"] <= s["vh"] and s["scroll"][0] <= s["scroll"][1] + 1 and s["overX"] <= 0 and
                      s["go"]["box"]["b"] <= s["box"]["b"], [s["box"], s["scroll"], s["vh"], s["go"]])
                check("S1", lab + ": /ev counts onb_try then onb_pw_open (never pw_open)",
                      evs(ctx, n0)[:2] == ["onb_try", "onb_pw_open"] and "pw_open" not in evs(ctx, n0), evs(ctx, n0))
                n1 = len(ctx.reqs)
                await pg.click("#ob-pwno"); await pg.wait_for_timeout(800)
                s2 = await onb(pg)
                check("O6", lab + ": 'Start with 4 free scans' goes on to 'Let's try it on a reel' (dot 4 of 4), with Instagram, TikTok and Not now",
                      s2["open"] and s2["h"] == "Let's try it on a reel" and s2["dots"] == "ooo*" and s2["btns"] == ["Instagram", "TikTok", "Not now"], s2)
                check("S2", lab + ": /ev counts onb_pw_not_now, and no purchase was asked for",
                      evs(ctx, n1) == ["onb_pw_not_now"] and "buy" not in s2["calls"], [evs(ctx, n1), s2["calls"]])
                await pg.click("#ob-notnow"); await pg.wait_for_timeout(800)
                s3 = await onb(pg)
                check("O7", lab + ": Try it's own Not now still lands on Home, onboarding done", not s3["open"] and s3["onboarded"] == "1", s3)
                check("X1", lab + ": no page errors through the walk", not pg.errs, pg.errs)
                await ctx.close()
        await section("s1", _s1)

        # ---- 1b. what the finish review asked for: a store line never reflows the card, the links keep 44 pt, the dots
        #      follow a late plan answer
        LAYOUT = r"""(which)=>{var onb=which==='onb', root=onb?document.getElementById('onbbody'):document.querySelector('#paywall .pwes');
          var r=function(e){var b=e.getBoundingClientRect(); return {t:Math.round(b.top),b:Math.round(b.bottom),l:Math.round(b.left),r:Math.round(b.right)};};
          var found=root.querySelector('.pwe-found,.pwd-cov'), dots=document.getElementById('onbdots'), m=document.getElementById((onb?'ob-':'')+'pwm');
          var links=[].map.call(root.querySelectorAll('.pwelinks a'),function(a){var b=a.getBoundingClientRect(), x=b.left+b.width/2;
            return b.height>=43.5&&[b.top+2,b.top+b.height/2,b.bottom-2].every(function(y){var e=document.elementFromPoint(x,y); return !!e&&(e===a||a.contains(e));});});
          return {hero:r(root.querySelector('.pwehero,.pwd-hero')), found:r(found), dots:dots&&dots.children.length?r(dots):null, go:r(document.getElementById((onb?'ob-':'')+'pwgo')),
            msg:m&&!m.hidden?{text:m.textContent, box:r(m)}:null, links:links};}"""
        async def _s1b():
            ctx, pg = await fresh("375x667", pwm={"pro": False})
            await to_share(pg); await tap_try(pg); await pg.evaluate(FINISH); await pg.wait_for_timeout(200)
            a = await pg.evaluate(LAYOUT, "onb")
            await pg.evaluate("()=>pwMsg(PW_GOT)"); await pg.wait_for_timeout(200)
            b2 = await pg.evaluate(LAYOUT, "onb")
            check("L3", "375x667 card: a two-line store line floats over the proof's edge; the proof, the pill and the button stay put, clear of the dots",
                  b2["msg"] and b2["msg"]["text"].startswith("We got your purchase.") and b2["hero"] == a["hero"] and b2["found"] == a["found"] and
                  b2["go"] == a["go"] and b2["found"]["t"] > a["dots"]["b"], [a, b2])
            check("L4", "375x667 card: Terms, Privacy and Restore each answer a tap over a 44 pt height (the card's last row)",
                  a["links"] == [True, True, True], a["links"])
            await ctx.close()
            ctx, pg = await fresh("375x667", pwm={"pro": False}, seen=True)
            await pg.click("#scanpill"); await pg.wait_for_timeout(600); await pg.evaluate(FINISH); await pg.wait_for_timeout(200)
            a = await pg.evaluate(LAYOUT, "e2")
            await pg.evaluate("()=>pwMsg(PW_PEND)"); await pg.wait_for_timeout(200)
            b2 = await pg.evaluate(LAYOUT, "e2")
            check("L5", "375x667 E2: a two-line store line moves nothing (proof, pill, button), and the links keep 44 pt",
                  b2["msg"] and b2["hero"] == a["hero"] and b2["found"] == a["found"] and b2["go"] == a["go"] and a["links"] == [True, True, True], [a, b2])
            await ctx.close()
            ctx, pg = await fresh(pwm={"pro": False, "statusMs": 4500}, wait=600)
            await pg.wait_for_function("()=>!document.getElementById('onb').hidden", timeout=8000)
            d0 = (await onb(pg))["dots"]
            await pg.wait_for_function("()=>PRO_KNOWN===true", timeout=8000); await pg.wait_for_timeout(200)
            d1 = (await onb(pg))["dots"]
            await to_share(pg); d2 = (await onb(pg))["dots"]
            check("O8", "A plan answer that lands while onboarding is up redraws the dots at once (no 3 to 4 jump between slides)",
                  d1 == "*ooo" and d2 == "o*oo", [d0, d1, d2])
            await ctx.close()
        await section("s1b", _s1b)

        # ---- 1c. ONB FREE 1219: the free button's number is the server's free_scans
        async def _s1c():
            for N in (3, 4):
                ctx, pg = await fresh(pwm={"pro": False}, free=N)
                await to_share(pg); await tap_try(pg)
                s = await pw(pg, "onb")
                check("F2-%d" % N, "Server says free_scans %d: the card's free button reads 'Start with %d free scans' (FREE_SCANS %d)" % (N, N, N),
                      s["open"] and s["free"] and s["free"]["text"] == "Start with %d free scans" % N and
                      await pg.evaluate("()=>FREE_SCANS") == N, [s["open"], s["free"]])
                await ctx.close()
            ctx, pg = await fresh(pwm={"pro": False}, free=4)
            await to_share(pg); await tap_try(pg)
            await pg.evaluate("()=>freeScansSet(3)"); a = (await pw(pg, "onb"))["free"]["text"]
            await pg.evaluate("()=>freeScansSet(1)"); b1 = (await pw(pg, "onb"))["free"]["text"]
            check("F3", "A new number with the card up relabels the button at once (3 scans; 1 scan, singular)",
                  a == "Start with 3 free scans" and b1 == "Start with 1 free scan", [a, b1])
            await ctx.close()
        await section("s1c", _s1c)

        # ---- 1d. ONB FREE 1219: "Start scanning" (the "Or copy the link and open Addify" way) shows the step too, as the
        #      last screen before Home; its free button lands on Home
        async def _s1d():
            for size in SIZES:
                ctx, pg = await fresh(size, pwm={"pro": False}, dsf=3, free=4)
                await to_share(pg); s1 = await onb(pg)
                n0 = len(ctx.reqs)
                await pg.click("#ob-go"); await pg.wait_for_timeout(900)
                await pg.evaluate(FINISH); await pg.wait_for_timeout(300)
                s = await pw(pg, "onb")
                await pg.screenshot(path=os.path.join(OUT, "onb-start-%s.png" % size))
                lab = size
                check("G1", lab + ": 'Start scanning' (under 'Or copy the link and open Addify') opens the paywall step, same card, prices drawn",
                      "Start scanning" in s1["btns"] and s["open"] and s["pwcard"] and s["h"] == H_ONB and s["sub"] == S_ONB and len(s["tiles"]) == 2 and
                      s["go"]["text"] == "Start 3-day free trial" and s["legal"] == LEGAL_Y and s["free"]["text"] == "Start with 4 free scans", [s1["btns"], s])
                check("G2", lab + ": the card fits the screen with nothing scrolled or cut off, the free button on screen",
                      s["box"]["t"] >= 0 and s["box"]["b"] <= s["vh"] and s["scroll"][0] <= s["scroll"][1] + 1 and s["overX"] <= 0 and
                      s["free"]["box"]["b"] <= s["box"]["b"], [s["box"], s["scroll"], s["vh"], s["free"]["box"]])
                check("S8", lab + ": /ev counts onb_start then onb_pw_open (never pw_open)",
                      evs(ctx, n0)[:2] == ["onb_start", "onb_pw_open"] and "pw_open" not in evs(ctx, n0), evs(ctx, n0))
                n1 = len(ctx.reqs)
                await pg.click("#ob-pwno"); await pg.wait_for_timeout(900)
                s2 = await onb(pg)
                check("G3", lab + ": 'Start with 4 free scans' lands on Home (no Try it card), onboarding done, 4 free scans on the pill, nothing bought",
                      not s2["open"] and s2["onboarded"] == "1" and s2["state"] == "idle" and not s2["pwOpen"] and "4" in s2["pill"] and "buy" not in s2["calls"], s2)
                check("S9", lab + ": /ev counts onb_pw_not_now, nothing else", evs(ctx, n1) == ["onb_pw_not_now"], evs(ctx, n1))
                check("X4", lab + ": no page errors on the Start scanning way", not pg.errs, pg.errs)
                await ctx.close()
            # a quick double tap on Start scanning: on the short phone the second tap lands on the card's links
            ctx, pg = await fresh("375x667", pwm={"pro": False}, free=4)
            await to_share(pg)
            r = await pg.evaluate("()=>{var b=document.getElementById('ob-go').getBoundingClientRect(); return [b.left+b.width/2, b.top+b.height/2];}")
            await pg.mouse.click(r[0], r[1]); await pg.wait_for_timeout(120)
            under = await pg.evaluate("(p)=>{var e=document.elementFromPoint(p[0],p[1]); return e?(e.id||e.className||e.tagName)+'|'+(e.textContent||'').trim().slice(0,30):'';}", r)
            await pg.mouse.click(r[0], r[1]); await pg.wait_for_timeout(700)
            s = await pw(pg, "onb")
            check("G4", "375x667: the second tap of a quick double tap on 'Start scanning' opens nothing (no Terms or Privacy page, no restore); the card stays",
                  s["open"] and "restore" not in s["calls"] and len(ctx.pages) == 1 and not s["msg"], [under, s["open"], s["calls"], len(ctx.pages), s["msg"]])
            await ctx.close()
            # buying from the Start scanning way: Plus on lands on Home
            ctx, pg = await fresh(pwm={"pro": False, "buy": "success"}, free=4)
            await to_share(pg); await pg.click("#ob-go"); await pg.wait_for_timeout(900)
            await pg.click("#ob-pwgo"); await pg.wait_for_timeout(900)
            s = await onb(pg)
            check("G5", "Start 3-day free trial from the Start scanning way: one buy, Plus on lands on Home (onboarding done), the pill reads Unlimited",
                  s["calls"].count("buy") == 1 and not s["open"] and s["onboarded"] == "1" and s["state"] == "idle" and s["pill"] == "Unlimited", s)
            await ctx.close()
            # phones that skip the step skip it here too
            for lab, kw in (("Plus", {"pwm": {"pro": True}}), ("no store", {"store": False}), ("owner", {"pwm": {"pro": False}, "owner": True}),
                            ("no answer yet", {"pwm": {"status": "never"}})):
                ctx, pg = await fresh(**kw)
                await to_share(pg); n0 = len(ctx.reqs)
                await pg.click("#ob-go"); await pg.wait_for_timeout(900)
                s = await onb(pg)
                check("G6-" + lab.replace(" ", ""), lab + ": 'Start scanning' lands straight on Home as today, no paywall step, no onb_pw_open",
                      not s["open"] and s["onboarded"] == "1" and not s["pwOpen"] and "onb_pw_open" not in evs(ctx, n0), [s, evs(ctx, n0)])
                await ctx.close()
        await section("s1d", _s1d)

        # ---- 2. buying from the onboarding card
        async def _s2():
            ctx, pg = await fresh(pwm={"pro": False, "buy": "success"})
            await to_share(pg); await tap_try(pg, 300)
            await pg.click("#ob-pwgo"); await pg.wait_for_timeout(300)
            s0 = await onb(pg)
            check("B0", "A quick second tap where 'Try it on a reel' was (within 450 ms) buys nothing", "buy" not in s0["calls"], s0["calls"])
            await pg.wait_for_timeout(400)
            n0 = len(ctx.reqs)
            await pg.click("#ob-pwgo"); await pg.wait_for_timeout(900)
            s = await onb(pg)
            check("B1", "Start 3-day free trial buys the monthly plan; Plus on goes on to Try it; the pill reads Unlimited",
                  s["calls"].count("buy") == 1 and s["open"] and s["h"] == "Let's try it on a reel" and s["pill"] == "Unlimited", s)
            check("S3", "/ev counts the purchase as pw_buy, pw_buy_monthly, pw_paid_monthly (the paywall's own names) plus onb_pw_buy, onb_pw_paid",
                  all(e in evs(ctx, n0) for e in ("pw_buy", "pw_buy_monthly", "onb_pw_buy", "pw_paid_monthly", "onb_pw_paid")) and
                  "pw_open" not in evs(ctx, n0), evs(ctx, n0))
            check("X2", "No page errors buying from the card", not pg.errs, pg.errs)
            await ctx.close()
            ctx, pg = await fresh(pwm={"pro": False, "buy": "cancelled"})
            await to_share(pg); await tap_try(pg, 900)
            await pg.click("#ob-pwb .pwplan[data-i='1']"); await pg.wait_for_timeout(250)
            s1 = await pw(pg, "onb")
            n0 = len(ctx.reqs)
            await pg.click("#ob-pwgo"); await pg.wait_for_timeout(700)
            s = await pw(pg, "onb")
            check("B2", "Yearly chosen: the terms follow it, the button keeps the trial; Apple's sheet cancelled leaves the card as it was, button on, no message",
                  s1["tiles"][1]["checked"] == "true" and s1["go"]["text"] == "Start 3-day free trial" and s1["legal"].startswith("3 days free, then $24.99 per year.") and s["open"] and not s["go"]["disabled"] and not s["msg"] and
                  s["calls"].count("buy") == 1, [s1["go"], s["go"], s["msg"]])
            check("S4", "/ev counts pw_buy, pw_buy_yearly, onb_pw_buy and pw_cancel_yearly", 
                  all(e in evs(ctx, n0) for e in ("pw_buy", "pw_buy_yearly", "onb_pw_buy", "pw_cancel_yearly")) and "onb_pw_paid" not in evs(ctx, n0), evs(ctx, n0))
            await ctx.close()
            # PAYLOG 1224: every way a buy can end leaves one step name, and none of them reads as a paid or cancelled one
            for ans, ev in (("failed", "pw_fail_monthly"), ("pending", "pw_pend_monthly"), ("unverified", "pw_unver_monthly"),
                            ("busy", "pw_busy_monthly"), ("reject", "pw_err_monthly")):
                ctx, pg = await fresh(pwm={"pro": False, "buy": ans})
                await to_share(pg); await tap_try(pg, 900)
                await pg.click("#ob-pwb .pwplan[data-i='0']"); await pg.wait_for_timeout(250)
                n0 = len(ctx.reqs)
                await pg.click("#ob-pwgo"); await pg.wait_for_timeout(700)
                got = [e for e in evs(ctx, n0) if e.startswith("pw_")]
                check("L-" + ans, "A buy that ends '" + ans + "' logs " + ev + " once and no paid or cancel",
                      sorted(got) == sorted(["pw_buy", "pw_buy_monthly", ev]) and not pg.errs, [got, pg.errs])
                await ctx.close()
        await section("s2", _s2)

        # ---- 3. phones that skip the step
        async def _s3():
            for size in SIZES:
                ctx, pg = await fresh(size, pwm={"pro": True}, dsf=3)
                s0 = await onb(pg); await to_share(pg); n0 = len(ctx.reqs)
                await tap_try(pg); await pg.evaluate(FINISH); await pg.wait_for_timeout(200)
                s = await onb(pg)
                await pg.screenshot(path=os.path.join(OUT, "plus-skip-%s.png" % size))
                check("P1", size + ": a phone with Plus: three dots, 'Try it on a reel' goes straight to Try it, no paywall, no onb_pw_open",
                      s0["dots"] == "*oo" and s["h"] == "Let's try it on a reel" and s["dots"] == "oo*" and "obpw" not in s["cls"] and
                      not s["pwOpen"] and "products" not in s["calls"] and evs(ctx, n0) == ["onb_try"], [s0["dots"], s, evs(ctx, n0)])
                await ctx.close()
            ctx, pg = await fresh(pwm={"status": "never"})
            await to_share(pg); await tap_try(pg)
            s = await onb(pg)
            check("P2", "No entitlement answer yet (a subscriber is never shown it): straight to Try it",
                  s["h"] == "Let's try it on a reel" and "obpw" not in s["cls"], s)
            await ctx.close()
            ctx, pg = await fresh(store=False)
            await to_share(pg); await tap_try(pg)
            s = await onb(pg)
            await pg.evaluate("()=>openPaywall()"); await pg.wait_for_timeout(300)
            s2 = await onb(pg)
            check("P3", "An older build with no store: straight to Try it as today, and openPaywall() shows nothing",
                  s["h"] == "Let's try it on a reel" and s["dots"] == "oo*" and not s2["pwOpen"] and not pg.errs, [s, s2, pg.errs])
            await ctx.close()
            ctx, pg = await fresh(pwm={"pro": False}, owner=True)
            await to_share(pg); await tap_try(pg)
            s = await onb(pg)
            check("P4", "An owner-code phone on a plain first run (owner mode is Plus): straight to Try it",
                  s["h"] == "Let's try it on a reel" and "obpw" not in s["cls"], s)
            await ctx.close()
        await section("s3", _s3)

        # ---- 4. the owners' Replay onboarding: shown, muted
        async def _s4():
            ctx, pg = await fresh(pwm={"pro": False, "buy": "cancelled"}, seen=True, owner=True)
            await pg.click("#tb-prof"); await pg.wait_for_timeout(700)
            n0 = len(ctx.reqs)
            await pg.click("#pfonbre"); await pg.wait_for_timeout(1000)
            s0 = await onb(pg)
            await to_share(pg); await tap_try(pg)
            s = await pw(pg, "onb")
            check("R1", "Owner replay: four dots, the paywall step shows (owner mode is Plus, the replay shows it anyway), prices drawn",
                  s0["dots"] == "*ooo" and s["open"] and s["h"] == H_ONB and len(s["tiles"]) == 2 and s["preview"] is True, [s0, s])
            await pg.click("#ob-pwgo"); await pg.wait_for_timeout(700)
            await pg.click("#ob-pwno"); await pg.wait_for_timeout(700)
            s2 = await onb(pg)
            check("R2", "Owner replay: the buy still reaches the store, the free button goes on to Try it",
                  s2["calls"].count("buy") == 1 and s2["h"] == "Let's try it on a reel", s2)
            check("S5", "Owner replay: no onb_pw_* or pw_* event reaches /ev (open, buy, cancel, the free button)", pwevs(ctx, n0) == [], evs(ctx, n0))
            await ctx.close()
        await section("s4", _s4)

        # ---- 5. E2, the full-screen paywall, from the pill and from Upgrade; the owners' row muted
        async def _s5():
            for size in SIZES:
                ctx, pg = await fresh(size, pwm={"pro": False}, seen=True, dsf=3)
                n0 = len(ctx.reqs)
                await pg.click("#scanpill"); await pg.wait_for_timeout(700)
                await pg.evaluate(FINISH); await pg.wait_for_timeout(300)
                s = await pw(pg, "e2")
                await pg.screenshot(path=os.path.join(OUT, "e2-pill-%s.png" % size))
                lab = size
                check("E1", lab + ": the free-scan pill opens E2 full screen (edge to edge), a dialog named Addify Plus with the focus in it",
                      s["open"] and s["box"]["t"] == 0 and s["box"]["l"] == 0 and s["box"]["w"] == s["vw"] and s["box"]["h"] == s["vh"] and
                      s["dlgLabel"] == "Addify Plus" and s["focusIn"], s)
                check("C3", lab + ": E2 copy word for word, 'Found the song but' muted on its own line" + (" (one colour on the new look)" if PD.ON else ""),
                      s["h"] == H_E2 and s["sub"] == S_E2 and s["qi"] == "Found the song but" and (s["qiColor"] != s["hColor"]) is not PD.ON, [s["h"], s["sub"], s["qi"]])
                t = s["tiles"]
                check("E2", lab + ": the same proof, tiles, button, terms and links, and a Close button",
                      s["edit"] == E2_EDIT and s["by"] == E2_BY and (PD.ON or s["found"] == "Exact version found" and s["ig"]) and
                      len(t) == 2 and t[0]["checked"] == "true" and t[0]["name"] == "Monthly" and t[1]["small"] == E2_LINE and t[1]["tag"] == E2_SAVE and
                      s["go"]["text"] == "Start 3-day free trial" and s["legal"] == LEGAL_Y and len(s["links"]) == 3 and
                      s["x"] and s["x"]["vis"] and s["x"]["label"] == "Close" and not s["notnow"], s)
                check("C4", lab + ": no 'Cancel by' and no free-scan count on E2", "cancel by" not in s["all"].lower() and "free scan" not in s["all"].lower(), s["all"])
                check("L2", lab + ": everything on one screen, no scrolling, the button fully on screen",
                      s["scroll"][0] <= s["scroll"][1] + 1 and s["go"]["box"]["b"] <= s["vh"] and s["overX"] <= 0, [s["scroll"], s["go"]["box"], s["vh"]])
                check("S6", lab + ": /ev counts pw_open", evs(ctx, n0) == E2_OPEN, evs(ctx, n0))
                n1 = len(ctx.reqs)
                await pg.click("#pwx"); await pg.wait_for_timeout(400)
                s2 = await pw(pg, "e2")
                check("E3", lab + ": Close shuts it and /ev counts pw_close", not s2["open"] and evs(ctx, n1) == ["pw_close"], [s2["open"], evs(ctx, n1)])
                check("X3", lab + ": no page errors on E2", not pg.errs, pg.errs)
                await ctx.close()
            ctx, pg = await fresh(pwm={"pro": False}, seen=True)
            await pg.click("#tb-prof"); await pg.wait_for_timeout(700)
            n0 = len(ctx.reqs)
            await pg.click("#upbtn"); await pg.wait_for_timeout(800)
            s = await pw(pg, "e2")
            check("E4", "Upgrade on the You tab opens the same E2, counted", s["open"] and s["h"] == H_E2 and len(s["tiles"]) == 2 and evs(ctx, n0) == E2_OPEN, [s, evs(ctx, n0)])
            await pg.keyboard.press("Escape"); await pg.wait_for_timeout(300)
            s2 = await pw(pg, "e2")
            check("E5", "Escape closes E2", not s2["open"], s2["open"])
            await ctx.close()
            ctx, pg = await fresh(pwm={"pro": False}, seen=True, owner=True)
            await pg.click("#tb-prof"); await pg.wait_for_timeout(700)
            n0 = len(ctx.reqs)
            await pg.click("#pfpw"); await pg.wait_for_timeout(800)
            s = await pw(pg, "e2")
            await pg.click("#pwx"); await pg.wait_for_timeout(300)
            check("R3", "Owners' Show paywall opens E2 with its plans, muted: no pw_* reaches /ev",
                  s["open"] and s["h"] == H_E2 and len(s["tiles"]) == 2 and s["preview"] is True and pwevs(ctx, n0) == [], [s["open"], evs(ctx, n0)])
            await ctx.close()
            ctx, pg = await fresh(pwm={"pro": True}, seen=True)
            await pg.evaluate("()=>openPaywall()"); await pg.wait_for_timeout(400)
            s = await pw(pg, "e2"); o = await onb(pg)
            check("P5", "A phone with Plus: the pill reads Unlimited and openPaywall() shows nothing", not s["open"] and o["pill"] == "Unlimited", [s["open"], o["pill"]])
            await ctx.close()
            ctx, pg = await fresh(pwm={"pro": False}, seen=True)
            await pg.evaluate("()=>{localStorage.setItem('addify-scans-life','3'); paintPill();}")
            await pg.fill("#url", LG.CLIP % 3); await pg.click("#gobtn"); await pg.wait_for_timeout(900)
            s = await pw(pg, "e2")
            check("E6", "A clip after the free scans opens E2 (the gate), not a scan", s["open"] and s["h"] == H_E2, s["open"])
            await ctx.close()
        await section("s5", _s5)

        # ---- 6. motion: one moment, then still; Reduce Motion shows the finished proof at once
        async def _s6():
            ctx, pg = await fresh(pwm={"pro": False}, seen=True)
            await pg.click("#scanpill"); await pg.wait_for_timeout(150)
            a0 = await pg.evaluate("()=>{var r=document.getElementById('paywall'); return document.getAnimations().filter(function(a){var t=a.effect&&a.effect.target; return t&&r.contains(t);}).map(function(a){return [a.animationName||'', a.effect.getTiming().iterations];});}")
            await pg.wait_for_timeout(2800)
            a1 = await pg.evaluate("()=>{var r=document.getElementById('paywall'); return document.getAnimations().filter(function(a){var t=a.effect&&a.effect.target; return t&&r.contains(t)&&a.playState==='running';}).length;}")
            names = sorted(set(x[0] for x in a0))
            check("M1", "E2 plays one sequence (the scan, the edit arriving, the pill landing), finite, and is still after it",
                  {"pwescan", "pwein", "pwewipe", "pwepop"} <= set(names) and all(x[1] != float("inf") and x[1] is not None for x in a0) and a1 == 0, [names, a1])
            await ctx.close()
            ctx, pg = await fresh(pwm={"pro": False}, seen=True, reduced=True)
            await pg.click("#scanpill"); await pg.wait_for_timeout(200)
            r = await pg.evaluate("()=>{var R=document.getElementById('paywall'), q=function(s){return getComputedStyle(R.querySelector(s));};"
                                  "return {running:document.getAnimations().filter(function(a){var t=a.effect&&a.effect.target; return t&&R.contains(t);}).length,"
                                  "found:q('.pwe-found').opacity, card:q('.pwecard').opacity, scan:q('.pwe-scan').opacity, clip:q('.pwe-edit').clipPath};}")
            check("M2", "Reduce Motion: nothing animates and the finished proof (card, title, found pill) shows at once",
                  r["running"] == 0 and r["found"] == "1" and r["card"] == "1" and r["scan"] == "0" and r["clip"] in ("none", ""), r)
            await ctx.close()
        if PD.ON: print("SKIP M1, M2: E2's own motion (the new look's is in test_paywall_d1226.py)")
        else: await section("s6", _s6)

        # ---- 7. Android: the card's terms name Google Play, as E2's always did
        async def _s7():
            ctx, pg = await fresh(pwm={"pro": False}, plat="android")
            await to_share(pg); await tap_try(pg)
            s = await pw(pg, "onb")
            check("A1", "Android: the paywall step shows with Google Play's terms line", s["open"] and s["legal"] == LEGAL_Y_PLAY, [s["open"], s["legal"]])
            await ctx.close()
        await section("s7", _s7)

        # ---- 8. the event names fit the stats log (stats.py keeps the first 24 characters of ?e=)
        names = ["onb_pw_open", "onb_pw_not_now", "onb_pw_buy", "onb_pw_paid", "pw_buy", "pw_buy_yearly", "pw_buy_monthly",
                 "pw_paid_yearly", "pw_paid_monthly", "pw_cancel_yearly", "pw_cancel_monthly", "pw_fail_yearly", "pw_fail_monthly", "pw_unver_monthly", "pw_busy_monthly", "pw_pend_monthly", "pw_err_monthly", "pw_open", "pw_close"]
        check("S7", "Every paywall event name is 24 characters or fewer, and each new one is in the page",
              all(len(n) <= 24 for n in names) and all(("'" + n + "'") in HTML for n in ("onb_pw_not_now", "onb_pw_open")) and
              "tag:'onb_pw_'" in HTML and "onbEv(o.tag+'buy')" in HTML and "onbEv(o.tag+'paid')" in HTML,   # onb_pw_buy / onb_pw_paid
              [n for n in names if len(n) > 24])
        check("C5", "The mock code is not in the page (no ?pwmock= reader, no PWMOCK stand-in, no #pwvcss sheet)",
              "PWMOCK" not in HTML and "pwvcss" not in HTML and "[?&]pwmock=" not in HTML and "pwEdge(" not in HTML, "mock code found")
        await b.close()
    mock.stop() if hasattr(mock, "stop") else None
    n = len(res); f = sum(1 for r in res if not r[2]); print(f"{n} checks, {n-f} pass, {f} fail   shots: {OUT}")
if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(1 if any(not r[2] for r in res) else 0)
