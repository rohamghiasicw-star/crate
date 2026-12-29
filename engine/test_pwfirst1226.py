"""PLAN ORDER 1226 (CRATE_PW_FIRST): which plan is first and picked on every paywall. Offline page + mock engine; nothing reaches live.
CRATE_ONB_EX_DIR=... PW_BROWSER=chrome /usr/bin/python3 test_pwfirst1226.py     PAYWALL_D=1 runs it on the new look (PAYWALL D 1226)"""
import asyncio, json, os, urllib.parse
import test_onb_trial1225 as X
import test_paywall_d1226 as D
S, T, F, ON = X.S, X.T, X.F, X.PD.ON
bad = n = 0


def check(name, ok, got=""):
    global bad, n
    n += 1; bad += 0 if ok else 1
    print("PASS" if ok else "FAIL", name, "" if ok else str(got)[:500], flush=True)


NO, YEAR = X.fl(CRATE_ONB_TRIAL="skip"), X.fl(CRATE_ONB_TRIAL="skip", CRATE_PW_FIRST="year")
Q = """()=>{var r=[].slice.call(document.querySelectorAll('#paywall .pwplan'));return {names:r.map(function(x){return x.querySelector('.tn').textContent;}),picked:r.filter(function(x){return x.getAttribute('aria-checked')==='true';}).map(function(x){return x.querySelector('.tn').textContent;}),
 tag:r.map(function(x){var t=x.querySelector('.pwetag,.tsv');return t?t.textContent.toUpperCase():'';}),go:document.getElementById('pwgo').textContent,legal:['pwterm','pwlegal'].map(function(i){return (document.getElementById(i)||{textContent:''}).textContent;}).join(' ').trim(),bought:(window.__pwm.log||window.__pwm.calls||[]).filter(function(c){return c&&c.op==='buy';}).map(function(c){return c.id;})}}"""


async def one(b, o, flags, want, other, pick_other=False):
    ctx, pg = await S.fresh(b, o, (393, 852), flags=flags, store="window.__pwm.buy='cancelled';"); await pg.wait_for_timeout(300)
    await pg.click("#ob-skip"); await pg.wait_for_selector("#pwgo:not([disabled])"); await pg.wait_for_timeout(600); q = await pg.evaluate(Q)
    price = {"Yearly": "$24.99 per year", "Monthly": "$4.99 per month"}; k = {"Yearly": "yearly", "Monthly": "monthly"}; tr = {"Yearly": "pw_tr_y1_m1", "Monthly": "pw_tr_m1_y1"}
    ok = q["names"] == [want, other] and q["picked"] == [want] and q["go"] == "Start 3-day free trial" and q["legal"].replace("\u00a0", " ").startswith("3 days free, then " + price[want]) and q["tag"][q["names"].index("Yearly")] == "SAVE 58%"
    check("%s first: first, picked, its price in Apple's line, the save tag on Yearly" % want, ok, q)
    check("%s first: the counter says so" % want, tr[want] in ctx.evs and ctx.evs.count(tr[want]) == 1, ctx.evs)
    if pick_other: await pg.click(".pwplan[data-i='1']"); await pg.wait_for_timeout(150); want = other
    await pg.click("#pwgo"); await pg.wait_for_timeout(500)
    check("%s: the button buys %s" % ("the other plan" if pick_other else "as it opens", want), "pw_buy_" + k[want] in ctx.evs and "pw_cancel_" + k[want] in ctx.evs and not pg.errs, [ctx.evs, pg.errs]); await ctx.close()


def answer(**env): F.reload(dict(D.ENV, CRATE_PAYWALL_D="1" if ON else "0", **env)); return F.flags(None, ex=False)


async def cold(b, o, year, month):
    """a reel shared into the closed app with no free scans left opens the paywall before this launch's answer is in"""
    KEY, share = "addify-pw-first", "share?engine=%s&url=%s" % (urllib.parse.quote(o, ""), urllib.parse.quote(T.LG.CLIP % 61, "")); order = lambda s: [t["name"] + ("*" if t["on"] else "") for t in s["tiles"]]; Y, M = ["Yearly*", "Monthly"], ["Monthly*", "Yearly"]
    keep = "()=>{var o={}; ['%s','addify-pwd'].forEach(function(k){var v=localStorage.getItem(k); if(v) o[k]=v;}); return o;}" % KEY
    p = await D.Phone().open(b, o, flags=year); k = await p.js(keep); await p.done(); check("the server's year is kept on the phone", k.get(KEY) == "year", list(k))
    p = await D.Phone().open(b, o, ls=dict(k, **{"addify-scans-life": "3"}), flags=year, late=1.5, path=share, wait=1000); s = await p.look(); await p.pg.wait_for_timeout(1500); z = await p.look()
    check("the next launch, its answer 1.5 s late: Yearly first and picked from the start, and nothing changes under it", s["open"] and s["d"] == ON and order(s) == Y and order(z) == Y and not p.errs, [order(s), order(z), s["d"], p.errs]); await p.done()
    p = await D.Phone().open(b, o, ls=k, flags=month); left = await p.js(keep); await p.pg.click("#scanpill"); s = await p.look(500); check("the server goes back to monthly: so does the phone, and nothing stays on it", KEY not in left and order(s) == M and not p.errs, [list(left), order(s)]); await p.done()
    p = await D.Phone().open(b, o, ls={KEY: "{oops", "addify-scans-life": "3"}, flags=month, late=1.5, path=share, wait=1000); s = await p.look(); check("junk on the phone is monthly", s["open"] and order(s) == M and not p.errs, [order(s), p.errs]); await p.pg.wait_for_timeout(900); await p.done()


async def main():
    from playwright.async_api import async_playwright
    check("off by default: nothing new in the answer", "pw_first" not in NO[0] and "pw_first" not in NO[1])
    check("year: in both answers, with and without the reels", YEAR[0].get("pw_first") == "year" and YEAR[1].get("pw_first") == "year")
    check("anything else is monthly", all("pw_first" not in X.fl(CRATE_PW_FIRST=v)[0] for v in ("", "month", "0", "1", "all")) and X.fl(CRATE_PW_FIRST=" Yearly ")[0].get("pw_first") == "year")
    o = T.LG.Mock(T.HTML).start(); year, month = answer(CRATE_PW_FIRST="year"), answer(CRATE_PW_FIRST="")
    async with async_playwright() as p:
        b = await p.chromium.launch(channel=os.environ.get("PW_BROWSER") or None, headless=True, args=["--autoplay-policy=no-user-gesture-required", "--mute-audio"])
        r = await asyncio.gather(one(b, o, YEAR, "Yearly", "Monthly"), one(b, o, YEAR, "Yearly", "Monthly", True), one(b, o, NO, "Monthly", "Yearly"), one(b, o, NO, "Monthly", "Yearly", True), cold(b, o, year, month), return_exceptions=True)
        for e in r:
            if isinstance(e, BaseException): check("ran to the end", False, repr(e))
        await b.close()
    print("%d checks, %d fail" % (n, bad)); raise SystemExit(1 if bad else 0)

if __name__ == "__main__": asyncio.run(main())
