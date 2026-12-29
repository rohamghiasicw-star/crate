"""X counts at the tap (Roham, Friday 18 December 2026: "when someone clicks x, just take the x and count it, dont
keep pestering them. when you click x, its wrong right away, the whole not in the list is a bonus."), checked in a
headless browser against the page file and the promise-ledger mock engine. No network, no live server: every outside
request is stubbed.

  X1  An X on a card with version rows: the result row's "wrong" goes to /feedback at the tap, and the line says
      "We're on it ..." as soon as the engine has it, with the "Which one was it?" list open under it as an optional
      extra. The line never reads "Which one was it?"; that is the list's own label (visible, and its accessible
      name). The row stays where it was; the X recentres by a few px when the longer line wraps (as after a pick).
  X2  The same card drawn again on the same visit (a late /versions answer, an upgrade) keeps the list it had.
  X3  Back and the same link again, and a relaunch and the same link again: "We're on it", the X kept, no list.
  X4  A pick from the list still sends the correction (kind "correction", verdict "pick", pick_url) and the list goes;
      "Not in the list" still sends verdict "none".
  X5  An X on a dead network: "Couldn't send that." with Try again above the list, which stays usable.
  X6  page-tests.yml runs this suite on WebKit and Chromium

Usage: /usr/bin/python3 engine/test_xvote1218.py [--file engine/crate.html] [--shots DIR --tag after] [--only 1,3]
       PW_BROWSER=chromium to use Chromium instead of WebKit (WebKit is the iOS engine). With no Playwright browser
       build installed, Chromium falls back to the installed Google Chrome (headless, its own throwaway profile).
"""
import argparse, asyncio, json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_promise_ledger as LG
from test_reviewer_fixes2 import STORE_STUB

RES = []
def check(cid, what, ok, ev=None):
    RES.append((cid, bool(ok))); print(("PASS " if ok else "FAIL ") + cid + "  " + what + ("" if ok else "  :: " + json.dumps(ev, default=str)[:1200]), flush=True)
def plain(s):
    return (s or "").replace("’", "'").replace("‘", "'").replace("…", "...").strip()

ONIT = "We're on it. We'll tell you when we find the version you heard."
ASK = "Which one was it?"
FAIL = "Couldn't send that."
FOUND = {"result": "found", "base_song": "Card Song", "base_artist": "Card Artist", "speed": "as posted",
         "candidates": [], "exact": None, "edits_pending": False, "clip_secs": 12.0}
WATCH = r"""(function(){window.__w={vfq:[]};
  document.addEventListener('DOMContentLoaded',function(){
    new MutationObserver(function(){var q=document.getElementById('vfq'), W=window.__w;
      if(q&&W.vfq[W.vfq.length-1]!==q.textContent) W.vfq.push(q.textContent);})
      .observe(document.body,{childList:true,characterData:true,subtree:true});});})();"""
FINAL = "()=>document.getElementById('app').getAttribute('data-state')==='locked'&&!!document.querySelector('#result .rtitle')&&!busy"
ROW = r"""()=>{var q=document.getElementById('vfq'), n=document.getElementById('vfn'), y=document.getElementById('vfy'),
    box=document.getElementById('vfpick'), r=document.getElementById('vfretry'), vis=function(e){if(!e) return false;
      var b=e.getBoundingClientRect(), c=getComputedStyle(e); return b.width>0&&b.height>0&&c.display!=='none'&&c.visibility!=='hidden';};
  var lab=box&&box.querySelector('.vph'), first=box&&box.querySelector('.vpr:not([hidden])'), lb=box&&box.getAttribute('aria-labelledby');
  return {q:q?q.textContent:null, seen:window.__w.vfq.slice(), xOn:!!n&&n.classList.contains('on'), xDis:!!n&&n.disabled,
    yDis:!!y&&y.disabled, lists:document.querySelectorAll('#vfpick').length, list:vis(box), rows:box?box.querySelectorAll('.vpr').length:0,
    label:lab?lab.textContent:'', labelVis:vis(lab), name:box?(lb&&document.getElementById(lb)?document.getElementById(lb).textContent:box.getAttribute('aria-label')):'',
    labelAbove:!!(lab&&first&&lab.getBoundingClientRect().bottom<=first.getBoundingClientRect().top+0.5),
    none:vis(box&&box.querySelector('#vfnone')), retry:vis(r), retryAbove:!!(r&&box&&r.compareDocumentPosition(box)&Node.DOCUMENT_POSITION_FOLLOWING),
    rowTop:(function(r){return r?Math.round(r.getBoundingClientRect().top+scrollY):null;})(document.getElementById('vfeed')),
    xTop:n?Math.round(n.getBoundingClientRect().top+scrollY):null,
    over:document.documentElement.scrollWidth-innerWidth};}"""


def launch(p):
    if os.environ.get("PW_BROWSER") == "chromium":
        async def go():
            try: return await p.chromium.launch(headless=True)
            except Exception: return await p.chromium.launch(headless=True, channel="chrome")
        return go()
    return p.webkit.launch(headless=True)


async def main(html, yml, only, shots, tag):
    from playwright.async_api import async_playwright
    want = lambda n: not only or n in only
    mock = LG.Mock(html); origin = mock.start()
    if shots: os.makedirs(shots, exist_ok=True)
    async with async_playwright() as p:
        b = await launch(p)

        async def page(routes=None):
            ctx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=3, has_touch=True, color_scheme="dark")
            await ctx.add_init_script(LG.INIT + STORE_STUB + WATCH)
            async def outside(route):
                u = route.request.url
                if u.startswith(origin):
                    pth = u.split(origin, 1)[1]
                    for key, fn in (routes or {}).items():
                        if key in pth: return await fn(route)
                    return await route.continue_()
                if u.startswith("https://w.soundcloud.com/player/api.js"):
                    return await route.fulfill(status=200, content_type="application/javascript", body=LG.SC_API)
                if u.startswith("https://www.youtube.com/iframe_api"):
                    return await route.fulfill(status=200, content_type="application/javascript", body=LG.YT_API)
                if route.request.resource_type in ("document", "sub_frame"):
                    return await route.fulfill(status=200, content_type="text/html", body="<!doctype html><body style='margin:0;background:#000'>stub</body>")
                return await route.fulfill(status=404, body="")
            await ctx.route("**/*", outside)
            pg = await ctx.new_page(); pg.errs = []; pg.ctx = ctx
            pg.on("pageerror", lambda e: pg.errs.append(str(e)[:200]))
            await pg.goto(origin + "/", wait_until="load"); await unveil(pg)
            return ctx, pg
        async def unveil(pg):
            await pg.wait_for_timeout(900)
            await pg.evaluate("()=>{var o=document.getElementById('onb'); if(o) o.hidden=true; var s=document.getElementById('splash'); if(s) s.hidden=true;}")
        async def go(pg, link):
            await pg.evaluate("(u)=>{var e=document.getElementById('url'); e.value=u; e.dispatchEvent(new Event('input'));}", link)
            await pg.wait_for_timeout(120)
            await pg.evaluate("()=>{var b=document.getElementById('gobtn'); if(b) b.click();}")
        async def until(pg, js, secs):
            t = time.time()
            while time.time() - t < secs:
                try:
                    v = await pg.evaluate(js)
                    if v: return v
                except Exception: pass
                await pg.wait_for_timeout(100)
            return None
        async def card(pg, c):
            await go(pg, c); await until(pg, FINAL, 25); await pg.wait_for_timeout(2600)
            return await until(pg, "()=>!!document.getElementById('vfn')", 8)
        async def shot(pg, name):
            if not shots: return
            await pg.evaluate("()=>{var r=document.getElementById('vfeed'); if(r) window.scrollTo(0, Math.max(0, r.getBoundingClientRect().top+scrollY-210));}")
            await pg.wait_for_timeout(450)
            await pg.screenshot(path=os.path.join(shots, "%s-%s.png" % (tag, name)))
        def fbroute(st):
            async def fb(route):
                if route.request.method != "POST": return await route.continue_()
                st["bodies"].append(json.loads(route.request.post_data or "{}"))
                try:
                    if st.get("delay"): await asyncio.sleep(st["delay"])
                    if st.get("down"): return await route.fulfill(status=500, content_type="text/html", body="<h1>500</h1>")
                    return await route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "id": st["bodies"][-1].get("id")}))
                except Exception: pass
            return fb
        async def ls(pg, *keys):
            return await pg.evaluate("(ks)=>{var o={}; ks.forEach(function(k){try{o[k]=JSON.parse(localStorage.getItem(k)||'null');}catch(e){o[k]=null;}}); return o;}", list(keys))
        async def close(ctx):
            try: await asyncio.wait_for(ctx.close(), 15)
            except Exception: pass

        c = LG.CLIP % 7   # the ledger's crowned card: a crown and three other versions on screen
        try:
            if want(1) or want(2) or want(3):
                st = {"bodies": [], "delay": 0.25}
                ctx, pg = await page(routes={"/feedback": fbroute(st)})
                await card(pg, c)
                pre = await pg.evaluate(ROW)
                await shot(pg, "01-before-tap")
                t0 = time.time()
                await pg.evaluate("()=>document.getElementById('vfn').click()")
                await pg.wait_for_timeout(60)
                tap = await pg.evaluate(ROW)
                thx = await until(pg, "()=>/on it/.test((document.getElementById('vfq')||{}).textContent||'')", 5)
                secs = round(time.time() - t0, 2)
                await pg.wait_for_timeout(400)
                a = await pg.evaluate(ROW); s = await ls(pg, "addify-verdicts", "addify-vfpicks")
                await shot(pg, "02-after-x")
                res = [x for x in st["bodies"] if x.get("kind") == "result"]
                if want(1):
                    ok = (len(res) == 1 and res[0].get("verdict") == "wrong" and res[0].get("url") == c
                          and not [x for x in st["bodies"] if x.get("kind") == "correction"]
                          and bool(thx) and secs < 2.0 and plain(a["q"]) == ONIT and a["xOn"] and not a["xDis"] and not a["yDis"]
                          and a["lists"] == 1 and a["list"] and a["rows"] >= 2 and a["none"]
                          and plain(a["label"]) == ASK and a["labelVis"] and a["labelAbove"] and plain(a["name"]) == ASK
                          and not any(plain(x) == ASK for x in a["seen"]) and tap["lists"] == 1
                          and pre["rowTop"] == a["rowTop"] and abs(pre["xTop"] - a["xTop"]) <= 4 and a["over"] <= 0
                          and (s["addify-verdicts"] or {}).get(c) == "wrong" and not (s["addify-vfpicks"] or {}).get(c) and not pg.errs)
                    check("X1", "An X sends \"wrong\" at the tap and the line says \"We're on it\" in %.2f s with \"Which one was it?\" as the open list's own label, never as the line; the row stays put (the X moves at most 4 px as the longer line wraps)" % secs,
                          ok, {"before": pre, "at_tap": tap, "after": a, "bodies": st["bodies"], "stored": s, "secs": secs, "errs": pg.errs})
                if want(2):
                    await pg.evaluate("()=>renderResult(lastResult,false)"); await pg.wait_for_timeout(300)
                    z = await pg.evaluate(ROW)
                    check("X2", "The card drawn again on the same visit keeps its one open list and the \"We're on it\" line",
                          z["lists"] == 1 and z["list"] and plain(z["q"]) == ONIT and z["xOn"] and len(st["bodies"]) == 1 and not pg.errs,
                          {"after": z, "bodies": st["bodies"], "errs": pg.errs})
                if want(3):
                    await pg.evaluate("()=>goHome()"); await pg.wait_for_timeout(800)
                    await card(pg, c)
                    back = await pg.evaluate(ROW)
                    await shot(pg, "03-revisit")
                    await pg.reload(wait_until="load"); await unveil(pg)
                    await card(pg, c)
                    rel = await pg.evaluate(ROW)
                    ok = all(plain(x["q"]) == ONIT and x["xOn"] and not x["xDis"] and x["lists"] == 0 for x in (back, rel)) \
                        and len(st["bodies"]) == 1 and not pg.errs
                    check("X3", "Back and the same link, then a relaunch and the same link: \"We're on it\", the X kept, the list never shown again, nothing sent again",
                          ok, {"back": back, "relaunch": rel, "bodies": st["bodies"], "errs": pg.errs})
                await close(ctx)
        except Exception as e:
            check("H", "section finished: X1-X3", False, "%s: %s" % (type(e).__name__, str(e)[:300]))

        try:
            if want(4):
                got = {}
                for which in ("pick", "none"):
                    st = {"bodies": []}
                    ctx, pg = await page(routes={"/feedback": fbroute(st)})
                    await card(pg, c)
                    await pg.evaluate("()=>document.getElementById('vfn').click()")
                    await until(pg, "()=>!!document.querySelector('#vfpick .vpr')", 5)
                    sel = "#vfpick .vpr" if which == "pick" else "#vfnone"
                    await pg.evaluate("(s)=>document.querySelector(s).click()", sel)
                    await until(pg, "()=>!document.getElementById('vfpick')", 3); await pg.wait_for_timeout(700)
                    z = await pg.evaluate(ROW); s = await ls(pg, "addify-vfpicks")
                    cor = [x for x in st["bodies"] if x.get("kind") == "correction"]
                    got[which] = {"row": z, "cor": cor, "picks": s["addify-vfpicks"], "errs": pg.errs}
                    await close(ctx)
                p_, n_ = got["pick"], got["none"]
                ok = (len(p_["cor"]) == 1 and p_["cor"][0].get("verdict") == "pick" and str(p_["cor"][0].get("pick_url", "")).startswith("https://")
                      and p_["row"]["lists"] == 0 and plain(p_["row"]["q"]) == ONIT and (p_["picks"] or {}).get(c) == "pick"
                      and len(n_["cor"]) == 1 and n_["cor"][0].get("verdict") == "none" and "pick_url" not in n_["cor"][0]
                      and n_["row"]["lists"] == 0 and plain(n_["row"]["q"]) == ONIT and (n_["picks"] or {}).get(c) == "none"
                      and not p_["errs"] and not n_["errs"])
                check("X4", "A pick still sends the correction (verdict \"pick\" with pick_url) and \"Not in the list\" still sends verdict \"none\"; the list goes, the line stays \"We're on it\"",
                      ok, got)
        except Exception as e:
            check("H", "section finished: X4", False, "%s: %s" % (type(e).__name__, str(e)[:300]))

        try:
            if want(5):
                st = {"bodies": [], "down": True}
                ctx, pg = await page(routes={"/feedback": fbroute(st)})
                await card(pg, c)
                await pg.evaluate("()=>document.getElementById('vfn').click()")
                await until(pg, "()=>!!document.getElementById('vfretry')", 25)
                a = await pg.evaluate(ROW)
                await shot(pg, "04-x-offline")
                ok = (plain(a["q"]) == FAIL and a["retry"] and a["retryAbove"] and a["lists"] == 1 and a["list"]
                      and not any("on it" in plain(x) for x in a["seen"]) and not pg.errs)
                check("X5", "An X on a dead network: \"Couldn't send that.\" with Try again above the list, which stays open",
                      ok, {"row": a, "posts": len(st["bodies"]), "errs": pg.errs})
                await close(ctx)
        except Exception as e:
            check("H", "section finished: X5", False, "%s: %s" % (type(e).__name__, str(e)[:300]))

        await b.close()
    mock.stop()
    if want(6):
        y = open(yml).read() if os.path.exists(yml) else ""
        check("X6", "page-tests.yml runs test_xvote1218.py on WebKit and Chromium",
              "run: python -u engine/test_xvote1218.py" in y and "run: PW_BROWSER=chromium python -u engine/test_xvote1218.py" in y)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=os.path.join(HERE, "crate.html"))
    ap.add_argument("--yml", default=os.path.join(HERE, "..", ".github", "workflows", "page-tests.yml"))
    ap.add_argument("--only", default="")
    ap.add_argument("--shots", default="")
    ap.add_argument("--tag", default="shot")
    a = ap.parse_args()
    only = [int(x) for x in a.only.split(",") if x.strip()]
    asyncio.run(main(open(a.file).read(), a.yml, only, a.shots, a.tag))
    bad = [c for c, ok in RES if not ok]
    print("%d checks, %d pass, %d fail" % (len(RES), len(RES) - len(bad), len(bad)))
    sys.exit(1 if bad else 0)
