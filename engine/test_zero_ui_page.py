"""ZERO ERRORS, the page half (Wednesday 16 December 2026, Roham: "there needs to be 0 errors. Whatever it takes.").
A scan never ends on an error card: every failure is asked again quietly on the scan screen (zeroBase, zeroListen,
zeroHunt), and what still has no song lands on the rescue card (Listen + Search by lyric), which never spends a free
scan. Checked in a headless browser against the promise-ledger mock engine; every outside request is stubbed and the
engine's answers are mocked per failure kind. No network, no live server, no real scan.

  Z1  "instagram did not answer" twice, then the song: the scan holds on RZ.hold and ends on the song card
  Z2  an error that never clears: the rescue card after the window, Listen + Search + Scan the link again, no error words
  Z3  Addify busy (Shazam) that never clears: the rescue card, never "Addify is busy"
  Z4  TikTok busy (rate_limited, no busy field): the rescue card, never "TikTok is busy"
  Z5  engine down (a 500 with no JSON, then a dropped connection): the rescue card, never "Couldn't reach Addify"
  Z6  an Instagram photo post: the rescue card at once (one /base ask), the photo-post line, Back to Instagram
  Z7  a private reel: the rescue card at once, the private line
  Z8  zero-ig's `unreadable` block {kind, fallback:listen}: the rescue card at once with that kind's reason;
      {kind:busy, fallback:retry} is asked again quietly instead (Z8b)
  Z9  a 4xx with JSON (bad_link): the rescue card at once, never "That link didn't work"
  Z10 the engine's scan limit (retry_after longer than the window): the rescue card, Search only (no Listen)
  Z11 offline: the scan holds on "Waiting for a connection…" and runs by itself when the network is back
  Z12 the rescue card's Listen button starts Listen mode; Search opens Search (and runs the engine's search_q)
  Z13 a rescue card never spends a free scan, and its toast says "That scan didn't count"
  Z14 a Listen recording that fails is sent again quietly, then the listen rescue card
  Z15 a version check that failed is asked again quietly and the crown still lands (no "Versions didn't load")
  Z16 Search asks again quietly after a 502 and a dropped connection, then shows results

Screenshots go to --shots (default ~/crate-zero-ui/shots).
Usage: /usr/bin/python3 engine/test_zero_ui_page.py [--file engine/crate.html] [--shots DIR] [--only 1,3]
       PW_BROWSER=chromium to use Chromium instead of WebKit.
"""
import argparse, asyncio, json, os, re, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_promise_ledger as LG
from test_reviewer_fixes2 import STORE_STUB

CLIP = LG.CLIP
IGR = "https://www.instagram.com/reel/DgZeroUi%02d/"
FAST = "ZERO_SECS=6; ZERO_STEPS=[1,1,1]; BUSY_QUIET_SECS=3; BUSY_QUIET_MIN=1; ZERO_NET_POLL=2; ZERO_HUNT_SECS=6; S_QUIET=6000; S_STEPS=[0.5,0.5];"
ERRWORDS = re.compile(r"Try again soon|Link not readable|Couldn.t reach Addify|Addify is busy|TikTok is busy|"
                      r"Couldn.t get that clip|Couldn.t read that link|That link didn.t work|took too long|Scan limit reached|"
                      r"You.re offline|Instagram didn.t answer|Couldn.t check versions", re.I)
RES = []


def check(cid, what, ok, ev=None):
    RES.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + cid + "  " + what + ("" if ok else "  " + json.dumps(ev, default=str)[:900]))


# --origin: drive the page a real engine serves (this worktree's server.py on a free port). Only these paths reach
# it; every scan, search and listen path is mocked here, so it never runs a scan or touches Shazam or Instagram.
REAL_OK = ("/health", "/progress", "/ev", "/onb/flags", "/cfg/meta", "/fixes", "/icon", "/manifest")


async def main(html, shots, only, real=None):
    from playwright.async_api import async_playwright
    os.makedirs(shots, exist_ok=True)
    mock = None
    if real:
        origin = real.rstrip("/")
    else:
        mock = LG.Mock(html); origin = mock.start()
    want = lambda n: not only or n in only
    async with async_playwright() as p:
        b = await (p.chromium if os.environ.get("PW_BROWSER") == "chromium" else p.webkit).launch(headless=True)

        async def page(routes=None, store=False):
            ctx = await b.new_context(viewport={"width": 393, "height": 852}, device_scale_factor=2, has_touch=True,
                                      color_scheme="dark")
            await ctx.add_init_script(LG.INIT + (STORE_STUB if store else ""))
            seen = []

            async def outside(route):
                u = route.request.url
                if u.startswith(origin):
                    pth = u.split(origin, 1)[1]; seen.append((time.time(), route.request.method, pth))
                    for key, fn in (routes or {}).items():
                        if key in pth:
                            return await fn(route)
                    if pth.startswith("/progress") and not real:
                        return await route.fulfill(status=200, content_type="application/json",
                                                   body='{"pct":30,"label":"Reading the clip"}')
                    if real and not (pth in ("", "/") or pth.startswith("/?") or pth.startswith(REAL_OK)):
                        return await route.fulfill(status=404, content_type="application/json", body="{}")
                    return await route.continue_()
                if route.request.resource_type in ("document", "sub_frame"):
                    return await route.fulfill(status=200, content_type="text/html", body="<!doctype html><body>stub</body>")
                return await route.fulfill(status=404, body="")
            await ctx.route("**/*", outside)
            pg = await ctx.new_page(); pg.errs = []; pg.seen = seen
            pg.on("pageerror", lambda e: pg.errs.append(str(e)[:200]))
            await pg.goto(origin + "/", wait_until="load")
            await pg.wait_for_timeout(900)
            await pg.evaluate("()=>{var o=document.getElementById('onb'); if(o) o.hidden=true; var s=document.getElementById('splash'); if(s) s.hidden=true;}")
            await pg.evaluate("()=>{" + FAST + "}")
            return ctx, pg

        async def go(pg, link):
            await pg.fill("#url", link); await pg.wait_for_timeout(120)
            await pg.evaluate("()=>{var b=document.getElementById('gobtn'); if(b) b.click();}")

        async def until(pg, js, secs):
            t = time.time()
            while time.time() - t < secs:
                try:
                    v = await pg.evaluate(js)
                    if v: return v
                except Exception:
                    pass
                await pg.wait_for_timeout(150)
            return None

        def asks(pg, what):
            return [x[2] for x in pg.seen if x[2].startswith(what)]

        async def close(ctx):
            try: await asyncio.wait_for(ctx.close(), 15)
            except Exception: pass

        def fixed(code, body, ctype="application/json"):
            async def fn(route):
                await asyncio.sleep(0.2)
                return await route.fulfill(status=code, content_type=ctype, body=body if isinstance(body, str) else json.dumps(body))
            return fn

        def seq(*steps):
            st = {"n": 0}
            async def fn(route):
                st["n"] += 1
                s = steps[min(st["n"] - 1, len(steps) - 1)]
                if s == "abort":
                    return await route.abort("failed")
                code, body = s
                await asyncio.sleep(0.2)
                return await route.fulfill(status=code, content_type="application/json", body=body if isinstance(body, str) else json.dumps(body))
            fn.st = st
            return fn

        def slowfirst(secs, inner):                 # the first answer comes late, so the dial is up when the asks start
            st = {"n": 0}
            async def fn(route):
                st["n"] += 1
                if st["n"] == 1:
                    await asyncio.sleep(secs)
                return await inner(route)
            fn.st = inner.st
            return fn

        RESCUE = "()=>!!document.querySelector('#result .bigq.rz')&&document.getElementById('app').getAttribute('data-state')==='locked'&&!busy"
        CARD = r"""()=>{var r=document.getElementById('result'), q=function(s){return !!r.querySelector(s);};
          return {state:document.getElementById('app').getAttribute('data-state'), title:(document.getElementById('matchttl')||{}).textContent||'',
            text:r.innerText, listen:q('#golisten'), search:q('#gosearch'), again:q('#retrybtn'), back:[].map.call(r.querySelectorAll('a.navbtn'),function(a){return a.textContent.trim();}),
            rz:q('.bigq.rz'), busy:busy, used:localStorage.getItem('addify-scans-life'), note:(document.getElementById('scannote')||{}).textContent||'',
            stage:(document.querySelector('#dstage .on')||{}).textContent||''};}"""
        HOLD = lambda rx: ("()=>{var s=document.querySelector('#dstage .on'); return !!s&&document.getElementById('app').getAttribute('data-state')==='scanning'"
                           "&&/%s/.test(s.textContent)&&s.textContent;}" % rx)

        def clean(c):
            return not ERRWORDS.search((c.get("text") or "") + " " + (c.get("title") or ""))

        # ---------------- Z1: a hiccup that clears ends on the song ----------------
        if want(1):
            link = CLIP % 1
            found = LG.nocrown(1)
            ig = {"result": "error", "error": "instagram did not answer (busy or rate limited), try again in a minute"}
            base = seq((200, ig), (200, ig), (200, LG.split(found)))
            async def stream(route):
                return await route.fulfill(status=200, content_type="text/event-stream", body="event: done\ndata: " + json.dumps(found) + "\n\n")
            ctx, pg = await page({"/base?url=": base, "/edits": stream})
            try:
                await go(pg, link)
                hold = await until(pg, HOLD("Still on it"), 8)
                if hold:
                    await pg.screenshot(path=os.path.join(shots, "z1-hold-still-on-it.png"))
                ok = await until(pg, "()=>!!document.querySelector('#result .rtitle')&&document.getElementById('app').getAttribute('data-state')==='locked'", 25)
                c = await pg.evaluate(CARD)
                check("Z1a", "the scan screen holds on RZ.hold between quiet asks", bool(hold), hold)
                check("Z1b", "after two failed answers the third ask names the song (3 /base asks, no rescue card)",
                      ok and base.st["n"] == 3 and not c["rz"] and clean(c), {"n": base.st["n"], "c": c})
            finally:
                await close(ctx)

        # ---------------- Z2-Z5: failures that never clear end on the rescue card ----------------
        cases = [
            ("Z2", "error", CLIP % 2, slowfirst(4, seq((200, {"result": "error", "error": "upstream timed out"}))), "z2-error-rescue.png"),
            ("Z3", "busy (Shazam)", CLIP % 3, slowfirst(4, seq((200, {"result": "rate_limited", "busy": "shazam", "retry_after": 1,
                                                         "error": "Addify is busy right now. Try again in a minute."}))), "z3-rate-limited-busy-rescue.png"),
            ("Z4", "TikTok busy", CLIP % 4, seq((200, {"result": "rate_limited", "error": "tiktok rate limited"})), "z4-rate-limited-tiktok-rescue.png"),
            ("Z5", "engine down", CLIP % 5, seq((500, "<html>oops</html>"), "abort"), "z5-engine-down-rescue.png"),
        ]
        for cid, what, link, route, shot in cases:
            n = int(cid[1:])
            if not want(n):
                continue
            ctx, pg = await page({"/base?url=": route, "/health": fixed(200, {"ok": True})})
            try:
                t0 = time.time()
                await go(pg, link)
                hold = await until(pg, HOLD("Still on it|keeping your place|Waiting for Addify"), 12)
                await pg.wait_for_timeout(600)                   # the number's last eased step (300 ms) lands first
                pct, ok = [], None
                while time.time() - t0 < 45:                     # the dial number from the hold to the rescue card
                    v = await pg.evaluate("()=>({rz:!!document.querySelector('#result .bigq.rz')&&!busy, p:(document.getElementById('dpct')||{}).textContent||''})")
                    if v["rz"]: ok = True; break
                    if v["p"].strip().isdigit(): pct.append(int(v["p"]))
                    await pg.wait_for_timeout(200)
                secs = round(time.time() - t0, 1)
                c = await pg.evaluate(CARD)
                await pg.screenshot(path=os.path.join(shots, shot))
                check(cid + "a", what + ": held on the scan screen first, asked /base again (%d asks), the dial never climbs while it asks again (%s)"
                      % (route.st["n"], "%s to %s" % (pct[0], pct[-1]) if pct else "no samples"),
                      bool(hold) and route.st["n"] >= 3 and pct and all(b <= a for a, b in zip(pct, pct[1:]))
                      and (real or cid not in ("Z2", "Z3") or pct[0] > 0), {"hold": hold, "n": route.st["n"], "pct": pct[:40]})
                # (a real engine's /progress for a mocked clip never moves, so its dial holds at 0 from the start)
                check(cid + "b", what + ": ends on the rescue card in %.1f s (Listen, Search, Scan the link again), no error words" % secs,
                      ok and c["listen"] and c["search"] and c["again"] and c["title"] == "One more way" and clean(c) and not c["busy"], c)
            finally:
                await close(ctx)

        # ---------------- Z6-Z9: a link nobody can read: the rescue card at once ----------------
        cases = [
            ("Z6", "photo post", IGR % 6, {"result": "error", "error": "instagram photo post: Instagram only shows the song on photo posts to logged-in viewers"},
             200, "photo posts", "z6-photo-post-rescue.png"),
            ("Z7", "private reel", IGR % 7, {"result": "error", "error": "instagram reel is private (only the account's followers can see it)"},
             200, "private or region locked", "z7-private-reel-rescue.png"),
            ("Z8", "zero-ig's unreadable block {kind:gone, fallback:listen}", IGR % 8,
             {"result": "error", "unreadable": {"platform": "instagram", "kind": "gone", "fallback": "listen"}, "error": "whatever the engine says"},
             200, "deleted or made private", "z8-unreadable-field-rescue.png"),
            ("Z9", "a 4xx link refusal (bad_link)", CLIP % 9, {"error": "pass ?url=<a tiktok or instagram link>"},
             400, "Copy the link again", "z9-bad-link-rescue.png"),
        ]
        for cid, what, link, body, code, line, shot in cases:
            n = int(cid[1:])
            if not want(n):
                continue
            route = seq((code, body))
            ctx, pg = await page({"/base?url=": route})
            try:
                t0 = time.time()
                await go(pg, link)
                ok = await until(pg, RESCUE, 15)
                secs = round(time.time() - t0, 1)
                c = await pg.evaluate(CARD)
                await pg.screenshot(path=os.path.join(shots, shot))
                plat = "Instagram" if "instagram" in link else "TikTok"
                check(cid, what + ": rescue card in %.1f s after ONE /base ask, its reason line, Listen + Search + Back to %s, no Scan again, no error words"
                      % (secs, plat),
                      ok and route.st["n"] == 1 and line in c["text"] and c["listen"] and c["search"] and not c["again"]
                      and ("Back to " + plat) in c["back"] and clean(c), {"n": route.st["n"], "c": c})
            finally:
                await close(ctx)

        # ---------------- Z8b: zero-ig's busy verdict is asked again, not a rescue ----------------
        if want(8):
            found = LG.nocrown(18)
            busyig = {"result": "error", "error": "instagram did not answer (busy or rate limited), try again in a minute",
                      "unreadable": {"platform": "instagram", "kind": "busy", "fallback": "retry"}}
            base = seq((200, busyig), (200, LG.split(found)))
            async def stream8(route):
                return await route.fulfill(status=200, content_type="text/event-stream", body="event: done\ndata: " + json.dumps(found) + "\n\n")
            ctx, pg = await page({"/base?url=": base, "/edits": stream8})
            try:
                await go(pg, IGR % 18)
                ok = await until(pg, "()=>!!document.querySelector('#result .rtitle')&&document.getElementById('app').getAttribute('data-state')==='locked'", 20)
                c = await pg.evaluate(CARD)
                check("Z8b", "zero-ig's {kind:busy, fallback:retry} is asked again quietly and the second ask names the song (%d /base asks)" % base.st["n"],
                      ok and base.st["n"] == 2 and not c["rz"] and clean(c), {"n": base.st["n"], "c": c})
            finally:
                await close(ctx)

        # ---------------- Z10: the engine's scan limit ----------------
        if want(10):
            route = seq((200, {"result": "rate_limited", "busy": "limit", "retry_after": 600, "error": "scan limit"}))
            ctx, pg = await page({"/base?url=": route})
            try:
                await go(pg, CLIP % 10)
                ok = await until(pg, RESCUE, 15)
                c = await pg.evaluate(CARD)
                await pg.screenshot(path=os.path.join(shots, "z10-scan-limit-rescue.png"))
                check("Z10", "scan limit past the window: rescue card with Search, no Listen (the limit covers /listen), the wait in minutes",
                      ok and c["search"] and not c["listen"] and "about 10 min" in c["text"] and clean(c), c)
            finally:
                await close(ctx)

        # ---------------- Z11: offline holds, then runs ----------------
        if want(11):
            found = LG.nocrown(11)
            async def base_ok(route):
                await asyncio.sleep(0.3)
                return await route.fulfill(status=200, content_type="application/json", body=json.dumps(LG.split(found)))
            async def stream(route):
                return await route.fulfill(status=200, content_type="text/event-stream", body="event: done\ndata: " + json.dumps(found) + "\n\n")
            ctx, pg = await page({"/base?url=": base_ok, "/edits": stream})
            try:
                await pg.evaluate("()=>{engineUp=null;}")
                await ctx.set_offline(True)
                await go(pg, CLIP % 11)
                hold = await until(pg, HOLD("connection"), 25)
                if hold:
                    await pg.screenshot(path=os.path.join(shots, "z11-offline-hold.png"))
                await pg.wait_for_timeout(3000)
                still = await pg.evaluate("()=>document.getElementById('app').getAttribute('data-state')")
                await ctx.set_offline(False)
                ok = await until(pg, "()=>!!document.querySelector('#result .rtitle')&&document.getElementById('app').getAttribute('data-state')==='locked'", 30)
                c = await pg.evaluate(CARD)
                check("Z11a", "offline: the scan screen holds on 'Waiting for a connection…' (no offline card)", bool(hold) and still == "scanning",
                      {"hold": hold, "still": still})
                check("Z11b", "the network comes back: the same scan runs by itself and names the song", ok and not c["rz"] and clean(c), c)
            finally:
                await close(ctx)

        # ---------------- Z12: the rescue buttons ----------------
        if want(12):
            route = seq((200, {"result": "error", "error": "instagram photo post: x", "search_q": "mmm whatcha say"}))
            async def search(route2):
                return await route2.fulfill(status=200, content_type="application/json", body=json.dumps(
                    {"ok": True, "mode": "lyric", "results": [{"title": "Whatcha Say", "artist": "Jason Derulo", "url": "https://soundcloud.com/x/y", "src": "soundcloud"}]}))
            ctx, pg = await page({"/base?url=": route, "/search": search})
            try:
                await go(pg, IGR % 12)
                await until(pg, RESCUE, 15)
                await pg.evaluate("()=>{window.__sl=0; startListen=function(){window.__sl=(window.__sl||0)+1;};}")
                await pg.click("#golisten")
                await pg.wait_for_timeout(400)
                sl = await pg.evaluate("()=>({sl:window.__sl, state:document.getElementById('app').getAttribute('data-state')})")
                check("Z12a", "Listen on the rescue card starts Listen mode (from Home)", sl["sl"] == 1 and sl["state"] == "idle", sl)
                route.st["n"] = 0
                await go(pg, IGR % 13)
                await until(pg, RESCUE, 15)
                await pg.click("#gosearch")
                ok = await until(pg, "()=>document.getElementById('app').getAttribute('data-state')==='search'&&document.getElementById('sq').value==='mmm whatcha say'&&document.querySelectorAll('#sbody .srow').length>0", 8)
                await pg.screenshot(path=os.path.join(shots, "z12-search-from-rescue.png"))
                check("Z12b", "Search on the rescue card opens Search and runs the engine's search_q", bool(ok),
                      await pg.evaluate("()=>({st:document.getElementById('app').getAttribute('data-state'), q:document.getElementById('sq').value, rows:document.querySelectorAll('#sbody .srow').length})"))
            finally:
                await close(ctx)

        # ---------------- Z13: a rescue card never spends a free scan ----------------
        if want(13):
            route = seq((200, {"result": "error", "error": "instagram reel is private"}))
            ctx, pg = await page({"/base?url=": route}, store=True)
            try:
                await pg.evaluate("()=>{localStorage.setItem('addify-scans-life','1'); paintPill();}")
                await go(pg, IGR % 14)
                ok = await until(pg, RESCUE, 15)
                note = await until(pg, "()=>{var n=document.getElementById('scannote'); return n&&n.classList.contains('on')&&n.textContent;}", 5)
                c = await pg.evaluate(CARD)
                await pg.screenshot(path=os.path.join(shots, "z13-rescue-toast-free.png"))
                check("Z13", "the rescue card spends no free scan (count stays 1) and the toast says it didn't count",
                      ok and c["used"] == "1" and note and "didn't count" in note and "Couldn" not in note, {"c": c, "note": note})
            finally:
                await close(ctx)

        # ---------------- Z14: listen mode ----------------
        if want(14):
            st = {"n": 0}
            async def listen(route):
                st["n"] += 1
                await asyncio.sleep(0.2)
                return await route.fulfill(status=200, content_type="application/json", body=json.dumps({"result": "error", "error": "shazam timed out"}))
            ctx, pg = await page({"/listen": listen})
            try:
                await pg.evaluate("()=>{sendListen(new Blob([new Uint8Array(9000)],{type:'audio/webm'}));}")
                ok = await until(pg, RESCUE, 40)
                c = await pg.evaluate(CARD)
                await pg.screenshot(path=os.path.join(shots, "z14-listen-rescue.png"))
                check("Z14", "a failed Listen recording is sent again quietly (%d sends), then the listen rescue card (Listen + Search, no Back to app)" % st["n"],
                      ok and st["n"] >= 3 and c["listen"] and c["search"] and not c["back"] and "recording" in c["text"] and clean(c), {"n": st["n"], "c": c})
            finally:
                await close(ctx)

        # ---------------- Z15: the version check asks again ----------------
        if want(15):
            crown = LG.crowned(15)
            base = dict(LG.split(crown)); base["edits_pending"] = True
            async def b15(route):
                await asyncio.sleep(0.3)
                return await route.fulfill(status=200, content_type="application/json", body=json.dumps(base))
            async def stream_fail(route):
                return await route.fulfill(status=200, content_type="text/event-stream", body="event: fail\ndata: {}\n\n")
            ed = seq((200, {"result": "error", "error": "engine restarting"}), (502, ""), (200, crown))
            ctx, pg = await page({"/base?url=": b15, "/edits/stream": stream_fail, "/edits?url=": ed})
            try:
                await go(pg, CLIP % 15)
                ok = await until(pg, "()=>{var t=document.querySelector('#result .rtitle'); return t&&/slowed/i.test(document.getElementById('result').innerText)&&!document.querySelector('#result .vcheck')&&!busy;}", 40)
                c = await pg.evaluate(CARD)
                await pg.screenshot(path=os.path.join(shots, "z15-hunt-retry-crown.png"))
                check("Z15", "a version check that failed twice is asked again and the crown lands (%d /edits asks), no versions note" % ed.st["n"],
                      ok and ed.st["n"] >= 3 and clean(c) and "load this time" not in c["text"], {"n": ed.st["n"], "c": c["text"][:300]})
            finally:
                await close(ctx)

        # ---------------- Z16: Search asks again ----------------
        if want(16):
            sr = seq((502, ""), "abort", (200, {"ok": True, "mode": "lyric", "results": [{"title": "Whatcha Say", "artist": "Jason Derulo", "url": "https://soundcloud.com/x/y", "src": "soundcloud"}]}))
            ctx, pg = await page({"/search": sr})
            try:
                await pg.evaluate("()=>{nav('search'); sRun('mmm whatcha say','auto');}")
                ok = await until(pg, "()=>document.querySelectorAll('#sbody .srow').length>0", 15)
                txt = await pg.evaluate("()=>document.getElementById('sbody').innerText")
                check("Z16", "Search asks again after a 502 and a dropped connection, then shows results (%d asks)" % sr.st["n"],
                      ok and sr.st["n"] == 3 and "did not answer" not in txt, {"n": sr.st["n"], "txt": txt[:200]})
            finally:
                await close(ctx)

        await b.close()
    if mock:
        mock.stop()
    errs = sum(1 for r in RES if not r)
    print("\n%d checks, %d failed" % (len(RES), errs))
    return 1 if errs else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=os.path.join(HERE, "crate.html"))
    ap.add_argument("--shots", default=os.path.join(os.path.dirname(HERE), "shots"))
    ap.add_argument("--only", default="")
    ap.add_argument("--origin", default="", help="a running engine to load the page from (scan paths stay mocked)")
    a = ap.parse_args()
    only = [int(x) for x in a.only.split(",") if x.strip()]
    sys.exit(asyncio.run(main(open(a.file, encoding="utf-8").read(), a.shots, only, a.origin or None)))
