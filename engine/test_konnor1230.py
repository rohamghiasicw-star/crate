"""KONNOR 1230: his payment screens (CRATE_PAYWALL_K) and the scan row (CRATE_SCAN_ROW). Offline, every phone at once.
Usage: CRATE_ONB_EX_DIR=<folder with pwd.json> PW_BROWSER=chrome PAYWALL_D=1 /usr/bin/python3 test_konnor1230.py"""
import asyncio, json, os, sys
sys.argv = sys.argv[:1]
import onbflags as F
import test_trialfirst1229 as T
P, LG = T.P, T.LG
bad = n = 0
SZ = {"393": (393, 852, 54, 30), "375": (375, 667, 20, 0), "440": (440, 956, 54, 34), "320": (320, 568, 20, 0)}
LOOK = """()=>{var S=document.querySelector('#paywall:not([hidden]) .pwes'); if(!S) return null; var px=function(e){return parseFloat(getComputedStyle(e).fontSize);}, v=function(e){var r=e.getBoundingClientRect(); return r.width>0&&r.height>0&&getComputedStyle(e).visibility!=='hidden';};
 var money=[].filter.call(S.querySelectorAll('*'),function(e){return v(e)&&[].some.call(e.childNodes,function(c){return c.nodeType===3&&/\\$\\d/.test(c.data);});}).map(function(e){return [px(e),e.textContent.replace(/\\s+/g,' ').trim()];}).sort(function(a,b){return b[0]-a[0];});
 return {k:S.className, over:S.scrollHeight-S.clientHeight, wide:S.scrollWidth-S.clientWidth, go:document.getElementById('pwgo').textContent, on:!document.getElementById('pwgo').disabled, goY:Math.round(document.getElementById('pwgo').getBoundingClientRect().bottom), h:innerHeight,
  t:S.innerText.replace(/\\s+/g,' '), top:money[0]&&money[0][1], links:S.querySelectorAll('.pwelinks a').length, x:v(document.getElementById('pwx')), term:document.getElementById('pwterm').textContent}}"""


def check(name, ok, got=""):
    global bad, n
    n += 1; bad += 0 if ok else 1; print("PASS" if ok else "FAIL", name, "" if ok else json.dumps(got, default=str)[:600], flush=True)


def switch():
    base = dict(T.LIVE); F.reload(base); off = [json.dumps(F.flags(w, ex=e)) for w in (None, "roham") for e in (True, False)]
    for v in ("", "off", "0", "yes", "cards;", "owners", "Mix white"):
        F.reload(dict(base, CRATE_PAYWALL_K=v, CRATE_SCAN_ROW=v)); check("switches %r: the answer is what it was" % v, off == [json.dumps(F.flags(w, ex=e)) for w in (None, "roham") for e in (True, False)])
    for v in ("reg-white", "one", "days", "phones-white", "mix", "cards", "split"):
        F.reload(dict(base, CRATE_PAYWALL_K=v)); check("paywall %s: everyone" % v, F.flags(None)["paywall_k"] == F.flags("roham")["paywall_k"] == v and "scan_row" not in F.flags(None))
    F.reload(dict(base, CRATE_PAYWALL_K="owners:mix-white", CRATE_SCAN_ROW="owners:wave")); a, b = F.flags(None), F.flags("roham")
    check("owners only", "paywall_k" not in a and "scan_row" not in a and b["paywall_k"] == "mix-white" and b["scan_row"] == "wave")
    F.reload({"CRATE_PAYWALL_K": "mix"}); check("never without paywall D, whose example it needs", "paywall_k" not in F.flags(None)); check("the three pictures stay shut", F.clip("/onb/ex/kx-scan.jpg")[0] == 404)
    F.reload(dict(base)); check("off: no picture is served", F.clip("/onb/ex/kx-scan.jpg")[0] == 404); F.reload({})


def electric():
    import electric as E, re
    b = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "crate.html"), "rb").read()
    for v in ("", "0", "off", "yes"): check("electric %r: nobody" % v, E.reload({"CRATE_ELECTRIC": v}) == "0" and not E.on("roham"))
    E.reload({"CRATE_ELECTRIC": "owners"}); check("electric owners", E.on("roham") and not E.on(None)); E.reload({"CRATE_ELECTRIC": "all"}); check("electric all", E.on(None)); E.reload({})
    v = E.dress(b); s = v.decode(); i = s.index('<style id="electric">')
    check("electric: no old purple left, the block sits at the real end of the head, once", not E._RE.search(s.replace("--ob-a:#4D32F8", "")) and s.count('<style id="electric">') == 1 and re.match(r"\s*</head>\s*<body", s[s.index("</style>", i) + 8:]) is not None)
    check("electric: only colours and that block changed", len(s.splitlines()) == len(b.decode().splitlines()) + E.CSS.count("\n") and re.sub(r"<style id=.electric.>.*?</style>", "", s, flags=re.S).count("<") == b.decode().count("<"))
    check("electric: the same page twice is made once", E.dress(b) is v)


def fl(k, **e): return T.flags(CRATE_PAYWALL_K=k, CRATE_PW_FIRST="year", **e)


async def main():
    from playwright.async_api import async_playwright
    o = LG.Mock(P.HTML).start()
    async with async_playwright() as p:
        b = await p.chromium.launch(channel="chrome", headless=True, args=["--mute-audio"]); gate = asyncio.Semaphore(4)

        async def pay(k, z):
            async with gate:
                q = await T.Phone().go(b, o, SZ[z], fl=fl(k)); await q.skip(); await q.pg.wait_for_timeout(700); await q.find(60, 1500); s = await q.pg.evaluate(LOOK); kind = k.split("-")[0]; nm = "%s %s: " % (k, z)
                check(nm + "opens where the trial starts", bool(s) and " kx" in s["k"] and s["on"], s)
                if not s: return await q.done()
                check(nm + "nothing cut sideways, and on a normal phone nothing scrolls", s["wide"] <= 0 and (z == "320" or s["over"] <= 4) and (z == "320" or s["goY"] <= s["h"]), s)
                check(nm + "the price billed is the biggest price", (s["top"] or "").startswith("$24.99"), s)
                check(nm + "says free days, the price after, renewal, and has X, Terms, Privacy and Restore", all(w in s["t"] for w in ("3 days free, then $24.99 a year", "Auto-renews until cancelled", "Restore purchases")) and s["links"] == 3 and s["x"], s)
                check(nm + "promises no reminder", "remind" not in s["t"].lower(), s["t"])
                if kind == "reg":
                    w = await q.pg.evaluate("()=>[].filter.call(document.querySelectorAll('.pwes h2,.kxd li,.kxok,.pwes button,.pwd-term,.pwelegal,.pwelinks a'),function(e){var r=e.getBoundingClientRect(); return r.height>0&&getComputedStyle(e).visibility!=='hidden';}).map(function(e){return e.textContent.replace(/[\\s\\u00a0]+/g,' ').trim();}).filter(Boolean)")
                    d = await q.pg.evaluate("()=>kxDay({n:3,unit:'day'})")
                    check(nm + "Konnor's screen, every word in his order", w == ["Find the exact edit in your reels Free for 3 days", "TodayEverything unlocked.", "Until %sScan as many reels as you want." % d, d + ", billing starts$24.99 a year. Cancel anytime.", "No payment due now", "Try for $0.00", "3 days free, then $24.99 a year", "Or $4.99 a month",
                          "Auto-renews until cancelled. Cancel anytime in your Apple ID settings at least 24 hours before renewal.", "Terms of Use", "Privacy Policy", "Restore purchases"], w)
                    if os.environ.get("REG_SHOTS"): await q.pg.screenshot(path=os.path.join(os.environ["REG_SHOTS"], "%s-%s.png" % (k, z)))
                    if z in ("393", "375"):
                        y = z == "393"; await q.pg.wait_for_timeout(500); await q.pg.click("#pwgo" if y else "#kxmo"); await q.pg.wait_for_timeout(700)
                        check(nm + ("the big button starts Yearly" if y else "the small one starts Monthly") + ", counted once, and both come back after a cancel", [e for e in q.evs if e in ("pw_buy_yearly", "pw_buy_monthly")] == ["pw_buy_yearly" if y else "pw_buy_monthly"] and q.evs.count("pwk_open_reg") == 1 and q.evs.count("pwk_buy_reg") == 1 and await q.pg.evaluate("()=>!document.getElementById('pwgo').disabled&&!document.getElementById('kxmo').disabled&&document.getElementById('pwgo').textContent==='Try for $0.00'"), q.evs[-12:])
                        await q.pg.click("#pwx"); await q.pg.wait_for_timeout(300); check(nm + "the X closes it", await q.pg.evaluate("()=>document.getElementById('paywall').hidden") and "pwk_close_reg" in q.evs, q.evs[-6:])
                elif z == "393":
                    await q.pg.click(".pwplan:nth-child(2)"); s = await q.pg.evaluate(LOOK); check(nm + "Monthly changes the price line", s["term"] == "3 days free, then $4.99 a month", s)
                    await q.pg.wait_for_timeout(500); await q.pg.click("#pwgo"); await q.pg.wait_for_timeout(700); check(nm + "the button buys the picked plan, counted once", q.evs.count("pwk_open_" + kind) == 1 and q.evs.count("pwk_buy_" + kind) == 1 and "pw_buy_monthly" in q.evs and "pwd_open" not in q.evs, q.evs[-12:])
                    await q.pg.click("#pwx"); await q.pg.wait_for_timeout(300); check(nm + "the X closes it", await q.pg.evaluate("()=>document.getElementById('paywall').hidden") and "pwk_close_" + kind in q.evs, q.evs[-6:])
                check(nm + "no page errors", not q.errs, q.errs); await q.done()

        async def noK(name, k, js, **kw):
            async with gate:
                q = await T.Phone().go(b, o, SZ["393"], fl=fl(k), **kw); await q.skip(); await q.pg.wait_for_timeout(900); r = await q.pg.evaluate(js); check(name, r is True and not q.errs, [r, q.errs]); await q.done()
        R = "TF_ROWS=null; KX_ROWS=null; "
        await asyncio.gather(*[pay(k, z) for k in (("reg-white", "reg") if os.environ.get("REG_ONLY") else ("reg-white", "reg", "one-white", "days", "phones-white", "cards", "mix", "mix-white")) for z in (SZ if k in ("reg-white", "one-white", "mix", "phones-white") else ("393", "375"))],
            noK("no free trial in the store's list: D as before", "mix", "()=>{%sreturn kxPick({},PWD.x)==='';}" % R), noK("a locked answer keeps its own screen", "mix", "()=>kxPick({lock:{}},PWD.x)===''&&kxPick({},PWD.x)==='mix'"),
            noK("reg: free days on Monthly only, or on nothing: D as before", "reg-white", "()=>{var y=(TF_ROWS||KX_ROWS).map(function(q){q=Object.assign({},q); if(q.period==='year') delete q.trial; return q;}); if(kxPick({},PWD.x)!=='reg-white') return 'not on'; TF_ROWS=null; KX_ROWS=y; if(kxPick({},PWD.x)!=='') return 'monthly only'; KX_ROWS=null; return kxPick({},PWD.x)==='';}"),
            noK("three phones wait for their pictures", "phones", "()=>{KX_PIC=[new Image(),new Image(),new Image()]; return kxPick({},PWD.x)==='';}"),
            noK("split: one of the two, kept on the phone", "split", "()=>/^(days|phones)$/.test(KX)&&localStorage.getItem('addify-pwk')===KX"))
        async def row(k):
            async with gate:
                q = await T.Phone().go(b, o, SZ["393"], fl=T.flags(CRATE_SCAN_ROW=k)); await q.skip()
                r = await q.pg.evaluate("""(k)=>{var h=document.createElement('div'); h.style.cssText='width:340px'; h.id='zz'; document.body.appendChild(h); wvJump(wvH,0); h.innerHTML=huntTracker(); var t=h.firstChild, a=t.getBoundingClientRect().height, out=[HSX,a]; hsxDraw(t,42.4); out.push(t.querySelector('.wv-pct').textContent, t.querySelector('.hprog .wv-pct').textContent==='0', t.scrollWidth<=340, t.getAttribute('aria-label')); var pp=t.querySelector('.p'), tt=t.querySelector('.t'); out.dash=pp?[getComputedStyle(pp).strokeDasharray,Math.round(100*(pp.getBBox().width)/tt.getBBox().width),pp.getAttribute('d').split('M').length]:null; t.classList.add('hdone'); out.push(t.getBoundingClientRect().height, out.dash); h.remove(); return out;}""", k)
                want = k if k in ("wave", "bar", "sound", "count") else ""
                check("row %s: its own 85 px, the shown number, the old words for a screen reader" % k, r[0] == k and r[1] == 85 and r[2] == "42" and r[4] and r[5] == "Song identified. Matching the edit." and r[6] == 85 and not q.errs and (k != "wave" or r[7] == ["none", 42, 2]), [r, q.errs]); await q.done()
        await asyncio.gather(*[row(k) for k in ("wave", "bar", "sound", "count")])
        print("DONE", n, "checks,", bad, "bad", flush=True); os._exit(1 if bad else 0)      # Chrome can hang on closing, and everything is said by now
    print("DONE", n, "checks,", bad, "bad", flush=True); os._exit(1 if bad else 0)

if __name__ == "__main__":
    switch(); electric(); asyncio.run(main())
