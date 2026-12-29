"""WAIT CARD 1223 (CRATE_WAIT_CARD): the song card flips through the covers being checked while the exact edit is hunted.
Offline page + mock engine + StoreKit stand-in; nothing reaches live. Every phone runs at the same time.
Usage: PW_BROWSER=chrome /usr/bin/python3 test_waitcard1223.py [scenario ...]   (WAIT_ART: a folder of jpgs for the covers;
screenshots: WAIT_SHOTS, default $TMPDIR/wait-shots)"""
import asyncio, base64, glob, json, os, re, sys, time
from urllib.parse import urlparse, parse_qs
os.environ.setdefault("EDITLOCK_SHOTS", os.path.join(os.environ.get("TMPDIR", "/tmp"), "wait-shots"))
WANT = sys.argv[1:]; del sys.argv[1:]     # test_editlock1219 reads argv for a page path
import onbflags as F
import test_editlock1219 as T
LG = T.LG
OUT = os.environ.get("WAIT_SHOTS", T.OUT); os.makedirs(OUT, exist_ok=True)
ART = sorted(glob.glob(os.path.join(os.environ.get("WAIT_ART", "/nonexistent"), "*.jpg")))
DOT = base64.b64decode("/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wAALCADIAMgBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAAA//EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AR//Z")
bad = n = 0


def check(name, ok, got=""):
    global bad, n
    n += 1; bad += 0 if ok else 1
    print("PASS" if ok else "FAIL", name, "" if ok else json.dumps(got, default=str)[:700], flush=True)


for i in range(61, 70):
    d = T.crowned_as(i, "Wait Song %d" % i, "Wait Artist"); d["art"] = "https://i1.sndcdn.com/artworks-base%d-t500x500.jpg" % i
    d["exact"]["art"] = "https://i1.sndcdn.com/artworks-crown%d-t200x200.jpg" % i
    LG.SCEN[i] = {"final": d, "hold": 13000}
CUT = LG.nocrown(80); CUT.update(base_song="Cut Song", base_artist="Cut Artist", vkey="tt:" + re.search(r"(\d{6,25})", LG.CLIP % 80).group(1), hunt_budget={"t": 25.0, "rows": 3}, hunted=True, vid_ok=False, vid_hit=False, unsure=True)
for k, c in enumerate(CUT["candidates"]): c["art"] = "https://i1.sndcdn.com/artworks-cut%d-t200x200.jpg" % k
LG.SCEN[80] = {"final": CUT, "hold": 5000}
LOOKS = [{"t": "Found upload %02d <b>" % k, "b": "uploader %d" % k, "s": "youtube" if k % 3 == 0 else "soundcloud",
          "a": ("https://i.ytimg.com/vi/abcdefgh%03d/mqdefault.jpg" % k) if k % 3 == 0 else "https://i1.sndcdn.com/artworks-k%02d-t200x200.jpg" % k} for k in range(24)]
ST = """()=>{var R=document.getElementById('result'), w=R.querySelector('.wcard'), q=function(s){return R.querySelector(s);}, x=function(e){return e?e.textContent.replace(/\\s+/g,' ').trim():'';};
 return {w:!!w, n:document.querySelectorAll('#wst .wci:not(.wcout)').length, line:x(q('.wcline b')), by:x(q('.wcline span')), best:!!q('.wbest.on'), bestT:x(q('.wbest b')), tr:!!q('.htrack'),
  open:!!q('.openin'), ttl:x(document.getElementById('matchttl')), vc:!!q('.vcheck'), leave:!!q('.hleave'), hero:x(q('.hero .rtitle')), vote:!!q('.vfrow,.vf,.verdict'), app:document.getElementById('app').getAttribute('data-state'),
  html:R.innerHTML.indexOf('<b>&quot;')<0, b:!!document.querySelector('.wcline b b'), lib:(localStorage.getItem('crate-lib')||localStorage.getItem('addify-lib')||'').length}}"""


def switch():
    g = lambda who: F.flags(who).get("wait_card")
    for v in (None, "", "0", "yes"):
        F.reload({} if v is None else {"CRATE_WAIT_CARD": v}); check("switch %r: nobody, nothing listed" % v, "wait_card" not in F.flags("roham") and not F.wait_on())
    F.reload({"CRATE_WAIT_CARD": "owners"}); check("switch owners", g("roham") == "owner" and g(None) is None and F.wait_on())
    for v in ("1", "all"): F.reload({"CRATE_WAIT_CARD": v}); check("switch %s" % v, g("roham") is True and g(None) is True and F.wait_on())
    F.reload({})


def rows():   # the server's list: order, no link, no doubles, no row without a cover
    try: import server as S
    except Exception as e: print("SKIP server rows:", type(e).__name__, e); return
    S._PROG["k"] = {}; S._look_add("k", [{"url": "https://soundcloud.com/a/b", "title": "A", "uploader": "u", "source": "soundcloud", "thumb": "https://i1.sndcdn.com/artworks-x-original.jpg"},
        {"url": "https://www.youtube.com/watch?v=abcdefghijk", "title": "B", "source": "youtube"}, {"url": "https://soundcloud.com/a/c", "title": "no cover"}])
    S._look_add("k", [{"url": "https://soundcloud.com/a/b", "title": "A", "thumb": "https://i1.sndcdn.com/artworks-x-original.jpg"}]); S._look_add("gone", [{"url": "x"}])
    L = S._PROG.pop("k")["looks"]
    check("server rows: in order, covers only, once each, no link", [r["t"] for r in L] == ["A", "B"] and L[0]["a"].endswith("-t200x200.jpg") and "mqdefault" in L[1]["a"] and "http://" not in json.dumps(L) and "soundcloud.com/a" not in json.dumps(L), L)


async def main(want):
    from playwright.async_api import async_playwright
    mock = LG.Mock(T.HTML); origin = mock.start()
    async with async_playwright() as p:
        b = await p.chromium.launch(channel="chrome", headless=True)

        async def fresh(flag=True, used=0, owner=False, size="390x844", looks=LOOKS, img=True, fail="", motion="no-preference", dsf=2, extra=""):
            w, h, st_, sb = T.SIZES[size]
            ctx = await b.new_context(viewport={"width": w, "height": h}, device_scale_factor=dsf, has_touch=True, color_scheme="dark", user_agent=T.UA, reduced_motion=motion)
            ls = {"addify-free-checked": "1", "addify-scans-life": str(used), "addify-pin-shown": "1"}
            if owner: ls["addify-own"] = "1"
            await ctx.add_init_script("window.__pwm=" + json.dumps({"pro": False, "buy": ""}) + ";" + T.STORE + LG.INIT + (T.INSET % (st_, sb)) + extra +
                                      "if(!sessionStorage.t){sessionStorage.t=1;" + "".join("localStorage.setItem(%s,%s);" % (json.dumps(k), json.dumps(v)) for k, v in ls.items()) + "}")
            ctx.evs, ctx.lk, ctx.t0 = [], [], {}
            fl = {"tryit": True, "free_scans": 3, "onb_pw": False}
            if flag: fl["wait_card"] = flag

            async def r(route):
                u = route.request.url; up = urlparse(u)
                if "/ev?" in u: ctx.evs.append(u.split("e=")[1].split("&")[0])
                if "/onb/flags" in u: return await route.fulfill(status=200, content_type="application/json", body=json.dumps(fl))
                if up.path == "/progress":
                    q = parse_qs(up.query); clip = q["url"][0]; sc = LG.scen_of(clip); o = {"pct": 30, "label": "Reading the clip"}
                    if "lk" in q: ctx.lk.append(int(q["lk"][0]))
                    if clip in mock.based and sc:
                        t = time.time() - ctx.t0.setdefault(clip, time.time()); have = 0 if t < .8 else 14 if t < 7 else 24
                        o = {"pct": 92, "label": "Matching the edit", "hunt": {"q": have, "d": have, "c": int(min(have, t * 2)), "b": 1, "k": 0, "st": "check"}, "cands": sc["final"]["candidates"][:2] if t > 6 else []}
                        if "lk" in q and looks and have:
                            i = int(q["lk"][0]); o["ln"] = min(have, len(looks))
                            if i < o["ln"]: o["looks"] = looks[i:o["ln"]]
                    return await route.fulfill(status=200, content_type="application/json", body=json.dumps(o))
                if up.path == "/edits/stream" and fail:
                    await asyncio.sleep(7); return await route.fulfill(status=200, content_type="text/event-stream", body="event: done\ndata: %s\n\n" % json.dumps({"result": fail}))
                if up.path == "/edits" and fail: return await route.fulfill(status=200, content_type="application/json", body=json.dumps({"result": fail}))
                if up.hostname in ("i1.sndcdn.com", "i.ytimg.com"):
                    if not img: return await route.fulfill(status=404, body="")
                    body = open(ART[sum(map(ord, up.path)) % len(ART)], "rb").read() if ART else DOT
                    return await route.fulfill(status=200, content_type="image/jpeg", body=body)
                return await route.continue_() if u.startswith(origin) else await route.fulfill(status=404, body="")
            await ctx.route("**/*", r)
            pg = await ctx.new_page(); pg.errs = []; pg.on("pageerror", lambda e: pg.errs.append(str(e)[:300])); pg.set_default_timeout(20000)
            await pg.goto(origin + "/?engine=" + origin, wait_until="load"); await pg.wait_for_timeout(1500)
            return ctx, pg

        st = lambda pg: pg.evaluate(ST)
        async def go(pg, i): await pg.fill("#url", LG.CLIP % i); await pg.click("#gobtn")
        async def locked(pg): await pg.wait_for_function("()=>document.getElementById('app').getAttribute('data-state')==='locked'", timeout=30000)
        async def over(pg, ms=40000): await pg.wait_for_function("()=>!busy&&!HUNT_ON&&!huntPollU&&document.querySelector('#result .card')&&!document.querySelector('#result .htrack')", timeout=ms)
        async def shot(pg, name): await pg.screenshot(path=os.path.join(OUT, name + ".png"))

        async def watch(pg, name=None):
            seen, last, i, t0 = [], None, 0, time.time()
            while time.time() - t0 < 30:
                s = await st(pg)
                if not s["w"]: break
                last = s
                if s["line"] and (not seen or seen[-1] != s["line"]): seen.append(s["line"])
                if name and i % 10 == 0 and i < 60: await shot(pg, "%s-%d" % (name, i // 10))
                i += 1; await pg.wait_for_timeout(150)
            return seen, last

        async def on(size="390x844"):
            ctx, pg = await fresh(size=size, dsf=2); await go(pg, 61); await locked(pg); s = await st(pg)
            check(size + " the first card is the covers, with the tracker and the song", s["w"] and s["tr"] and s["hero"] == "Wait Song 61" and s["ttl"] == "Finding the exact edit" and not s["open"], s)
            seen, last = await watch(pg, "on-" + size)
            check(size + " they flip in the order the engine took them", len(seen) >= 8 and [x for x in seen if x.startswith("Found")][:3] == ["Found upload 00 <b>", "Found upload 01 <b>", "Found upload 02 <b>"], seen)
            check(size + " titles are text, never markup", not last["b"], last)
            check(size + " best so far showed", last["best"] and bool(last["bestT"]), last)
            check(size + " the answer's cover came to the front last", seen[-1] == "Wait Song 61 (slowed)", seen[-3:])
            await over(pg); await pg.wait_for_timeout(1500); s = await st(pg); await shot(pg, "after-" + size)
            check(size + " then the result card, whole", not s["w"] and s["open"] and s["hero"].startswith("Wait Song 61") and s["ttl"] == "Match found", s)
            check(size + " one wait_card event, rows asked for from where it was", ctx.evs.count("wait_card") == 1 and 0 in ctx.lk and 14 in ctx.lk and max(ctx.lk) == 24, [ctx.evs, ctx.lk[-4:]])
            check(size + " no page errors", not pg.errs, pg.errs); await ctx.close()

        async def off():
            ctx, pg = await fresh(flag=None); await go(pg, 62); await locked(pg); s = await st(pg); await pg.wait_for_timeout(5000); s2 = await st(pg)
            check("off: today's card, nothing asked for", not s["w"] and not s2["w"] and s2["tr"] and s2["open"] and s2["ttl"] == "Match found" and not ctx.lk, [s, s2, ctx.lk]); await ctx.close()

        async def owner():
            ctx, pg = await fresh(flag="owner"); await go(pg, 63); await locked(pg); s = await st(pg); check("owners only: a stranger gets today's card", not s["w"] and not ctx.lk, s); await ctx.close()
            ctx, pg = await fresh(flag="owner", owner=True); await go(pg, 63); await locked(pg); s = await st(pg); check("owners only: owner mode gets the covers", s["w"], s); await ctx.close()

        async def lock():
            ctx, pg = await fresh(used=2); await go(pg, 64); await locked(pg); s = await st(pg); await pg.wait_for_timeout(6000); s2 = await st(pg)
            check("the locked last scan never names a version", not s["w"] and not s2["w"] and not ctx.lk and "Found upload" not in await pg.content(), [s, s2, ctx.lk]); await ctx.close()

        async def failing(kind):
            ctx, pg = await fresh(fail=kind); await go(pg, 65); await locked(pg); s = await st(pg); check(kind + ": covers first", s["w"], s)
            await over(pg, 110000); await pg.wait_for_timeout(900); s = await st(pg); await shot(pg, "fail-" + kind)
            check(kind + ": the normal card is back, with its note and its tiles", not s["w"] and s["open"] and s["vc"] and not s["tr"] and s["hero"] == "Wait Song 65", s)
            check(kind + ": no page errors", not pg.errs, pg.errs); await ctx.close()

        async def bare():
            ctx, pg = await fresh(looks=[]); await go(pg, 66); await locked(pg); await pg.wait_for_timeout(4000); s = await st(pg)
            check("no rows: the song's own cover holds", s["w"] and s["n"] == 1 and s["line"] == "", s); await over(pg); s = await st(pg); check("no rows: still ends right", s["open"] and not s["w"], s); await ctx.close()
            ctx, pg = await fresh(img=False); await go(pg, 66); await locked(pg); await pg.wait_for_timeout(4000); s = await st(pg)
            check("dead covers: skipped, nothing broken on screen", s["w"] and s["n"] == 1 and not pg.errs, [s, pg.errs]); await ctx.close()

        async def motion():
            ctx, pg = await fresh(motion="reduce"); await go(pg, 67); await locked(pg); await pg.wait_for_timeout(5500); s = await st(pg)
            t = await pg.evaluate("()=>getComputedStyle(document.querySelector('#wst .wci')).transitionProperty"); check("reduced motion: fades only", s["w"] and t in ("opacity", "none") and s["line"].startswith("Found"), [s, t]); await ctx.close()

        async def leave():
            ctx, pg = await fresh(); await go(pg, 68); await locked(pg); await pg.wait_for_timeout(3000); await pg.click("#back"); await pg.wait_for_timeout(800); s = await st(pg); a = s["app"]
            await go(pg, 69); await locked(pg); s = await st(pg); check("back out, scan another: its own covers, from the top", a != "locked" and s["w"] and s["hero"] == "Wait Song 69" and s["line"] in ("", "Found upload 00 <b>", "Found upload 01 <b>"), [a, s])
            await over(pg); await pg.wait_for_timeout(600); s = await st(pg); check("and it ends on its own answer", s["hero"].startswith("Wait Song 69") and s["open"] and not pg.errs, [s, pg.errs]); await ctx.close()

        async def push():
            ctx, pg = await fresh(size="375x667"); await go(pg, 61); await locked(pg); await pg.wait_for_timeout(6500)
            r = await pg.evaluate("()=>{PUSHQ={shown:true,url:curURL,pn:'x'}; HUNT_ON=true; pushLinePaint(); var a=document.querySelector('.wbest'), l=document.querySelector('.hleave'); return {after:!!l&&l.previousElementSibling===a, sw:document.documentElement.scrollWidth, iw:innerWidth};}")
            await pg.wait_for_timeout(300); await shot(pg, "leave-line-small"); check("the go back to scrolling line sits under best so far; nothing spills sideways", r["after"] and r["sw"] <= r["iw"], r); await ctx.close()

        async def again():   # Konnor, 23 Dec: "even the 2nd and third time it's still slow the whole time"
            async def rescan(pg, name):
                n0 = sum(1 for x in mock.log if x[1] == "/edits/stream"); await pg.evaluate("()=>goHome()"); await pg.wait_for_timeout(500)
                t = time.time(); await go(pg, 80); await locked(pg)
                if os.environ.get("WAIT_DBG"):
                    for _ in range(25): print(round(time.time() - t, 2), await pg.evaluate("()=>[!!waitCard(),WC.q.length,WC.q.map(r=>r.st).join(),WC.in||0,!!WC.won,result.className,!!document.querySelector('.wvm'),busy,HUNT_ON]")); await pg.wait_for_timeout(200)
                seen, last = await watch(pg); await over(pg); return time.time() - t, sum(1 for x in mock.log if x[1] == "/edits/stream") - n0, seen, await st(pg)
            ctx, pg = await fresh(); await go(pg, 80); await locked(pg); await over(pg); await pg.wait_for_timeout(500)
            e = await pg.evaluate("()=>{var s=JSON.parse(localStorage.getItem('addify-vid-v1')||'{}'), k=Object.keys(s)[0]; return s[k]?{k:k,soft:s[k].soft,cut:s[k].cut}:null;}")
            check("a hunt the budget cut short is kept on this phone", e and e["soft"] == 1 and e["cut"] == 1, e)
            t, hunts, seen, s = await rescan(pg, "2nd"); check("the 2nd scan comes from this phone, in seconds, no new hunt", hunts == 0 and t < 11 and s["hero"].startswith("Cut Song") and s["open"], [t, hunts, s])
            check("and its own versions flip while it lands", len([x for x in seen if x]) >= 1 and not any(x.startswith("Found") for x in seen), seen)
            age = "(h)=>{var s=JSON.parse(localStorage.getItem('addify-vid-v1')); Object.keys(s).forEach(function(k){s[k].t=Date.now()-h*36e5;}); localStorage.setItem('addify-vid-v1',JSON.stringify(s)); return !!devGet(Object.keys(s)[0]);}"
            check("a stranger's copy: 25 minutes yes, 35 no", await pg.evaluate(age, .4) and not await pg.evaluate(age, .58)); await ctx.close()
            ctx, pg = await fresh(owner=True); await go(pg, 80); await locked(pg); await over(pg); await pg.wait_for_timeout(500)
            check("owner mode: 11 hours yes, 13 no", await pg.evaluate(age, 11) and not await pg.evaluate(age, 13)); await ctx.close()
            ctx, pg = await fresh(); await go(pg, 80); await locked(pg); await over(pg); await pg.wait_for_timeout(500); await pg.evaluate("()=>devDrop(curURL)")
            r = await pg.evaluate("()=>Object.keys(JSON.parse(localStorage.getItem('addify-vid-v1')||'{}')).length"); check("an X drops it", r == 0, r)
            for k in ("hunt_starved", "uncached", "shazam_partial", "busy", "edits_pending"): check("never kept: " + k, not await pg.evaluate("(k)=>{var d={hunt_budget:{t:1}}; d[k]=true; return devSoftOK(d);}", k))
            await ctx.close()

        jobs = {"again": again, "on": lambda: on(), "small": lambda: on("375x667"), "off": off, "owner": owner, "lock": lock, "error": lambda: failing("error"), "down": lambda: failing("engine_down"), "bare": bare, "motion": motion, "leave": leave, "push": push}

        async def safe(k):
            try: await jobs[k]()
            except Exception as e: check(k + " ran", False, "%s %s" % (type(e).__name__, str(e)[:500]))
        await asyncio.gather(*[safe(k) for k in jobs if not want or k in want]); await b.close()


if __name__ == "__main__":
    if not WANT: switch(); rows()
    asyncio.run(main(WANT)); print("%d of %d passed" % (n - bad, n)); sys.exit(1 if bad else 0)
