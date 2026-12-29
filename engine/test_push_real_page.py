#!/usr/bin/env python3
"""PUSH ASK EARLY in the real page (crate.html in headless Chrome, Playwright). The engine is
test_soft_replay's mock (one fake origin, every request answered by a route, nothing leaves the
machine) with a /health push block; the app's addifyPush handler is a stand-in that logs each
message with the page clock. Checks the trigger moment inside the real scan flow, which the node
test (test_push_page.py) cannot see.

  P1  ask_early on, permission never decided: after /base the song card is revealed (hgShow), then
      ~PUSH_EARLY_MS later the page reads the status and sends ONE arm {ask:true, leave:false}; the
      phone remembers it asked; "Go back to scrolling" still shows with the old words after after_s;
      the hunt ends on screen and the page POSTs /push/forget for that hunt
  P2  same phone, next scan, still undecided: the status read only, no arm, no second prompt
  P3  allowed: a quiet arm {ask:false, leave:false} on this hunt too
  P4  control, flag off (no ask_early): not one addifyPush message, the line still shows, no forget
usage: /usr/bin/python3 engine/test_push_real_page.py     exit 0 = all pass"""
import asyncio
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_soft_replay as T     # noqa: E402  (the mock engine, init script and payloads)

LINE = "You can go back to scrolling, we’ll notify you when the exact edit is found"

NATIVE = r"""
window.ADDIFY_NATIVE={platform:'ios',version:'pushreal',share:true,push:1};
window.__pushLog=[]; window.__pushStatus='notDetermined';
window.webkit={messageHandlers:{addify:{postMessage:function(){}},
  addifyPush:{postMessage:function(m){
    window.__pushLog.push({t:performance.now(),m:JSON.parse(JSON.stringify(m))});
    if(m.type==='status') return Promise.resolve(window.__pushStatus);
    if(m.type==='pending') return Promise.resolve(null);
    return new Promise(function(r){setTimeout(function(){r('{"ok":true}');},150);});}}}};
window.__marks={};
document.addEventListener('DOMContentLoaded',function(){
  ['hgShow','headline'].forEach(function(k){ var f=window[k]; if(typeof f!=='function') return;
    window[k]=function(){ (window.__marks[k]=window.__marks[k]||[]).push(performance.now()); return f.apply(this,arguments); }; });
});
"""

STATE = r"""() => {
  var R=document.getElementById('result'), n=document.getElementById('hleave');
  return {log:window.__pushLog, marks:window.__marks, hunt:!!window.HUNT_ON,
    line:n?n.innerText.replace(/\s+/g,' ').trim():'', asked:localStorage.getItem('addify-push-asked'),
    pn:window.PUSHQ?window.PUSHQ.pn:''};
}"""


class PushEngine(T.Engine):
    def __init__(self, html, plan, push):
        T.Engine.__init__(self, html, plan)
        self.push, self.posts = push, []

    async def handle(self, route):
        req = route.request
        u = T.urlparse(req.url)
        if u.path == "/health":
            self.log.append((round(time.time(), 3), u.path, ""))
            return await route.fulfill(status=200, content_type="application/json", body=json.dumps(
                {"ok": True, "service": "crate engine", "name": "Addify engine",
                 "features": {"fast_poll": True, "live_rows": True}, "phone_probes": {"on": False},
                 "push": self.push}))
        if u.path in ("/push/forget", "/push/arm"):
            self.posts.append((u.path, json.loads(req.post_data or "{}")))
            return await route.fulfill(status=200, content_type="application/json", body='{"ok":true}')
        if u.path == "/push/result":
            return await route.fulfill(status=404, content_type="application/json", body='{"error":"gone"}')
        if u.path == "/edits/stream":
            self.streams = getattr(self, "streams", []) + [dict(T.parse_qs(u.query))]
        return await T.Engine.handle(self, route)


def final_plain():
    d = T.base_half()
    d.update({"edits_pending": False, "hunted": True, "secs": 30.0, "exact": None, "decisive": False,
              "gates_on_rows": True, "edit_certain": False, "vid_ok": False, "candidates": []})
    return d


async def main():
    from playwright.async_api import async_playwright
    html = open(os.path.join(HERE, "crate.html"), encoding="utf-8").read()
    rows = []

    def check(cid, what, ok, detail=""):
        rows.append((cid, bool(ok), what, str(detail)[:400]))

    HOLD = 8.0
    plan = {T.SHORT[k]: {"base": T.base_half(), "final": final_plain(), "hold": HOLD, "stream": "done"}
            for k in ("AAA", "BBB", "CCC", "DDD")}

    async with async_playwright() as p:
        try:
            br = await p.chromium.launch(headless=True)
        except Exception:
            br = await p.chromium.launch(headless=True, channel="chrome")

        async def context(push):
            ctx = await br.new_context(viewport={"width": 402, "height": 874}, device_scale_factor=2,
                                       is_mobile=True, has_touch=True, color_scheme="dark")
            await ctx.add_init_script(T.INIT)
            await ctx.add_init_script(NATIVE)
            eng = PushEngine(html, plan, push)
            errs = []

            async def router(route):
                if route.request.url.startswith(T.ORIGIN):
                    return await eng.handle(route)
                return await route.fulfill(status=404, body="")
            await ctx.route("**/*", router)
            pg = await ctx.new_page()
            pg.on("pageerror", lambda e: errs.append(str(e)[:200]))
            await pg.goto(T.ORIGIN + "/", wait_until="load")
            await pg.evaluate("()=>{var o=document.getElementById('onb'); if(o) o.remove();"
                              "var s=document.getElementById('splash'); if(s) s.hidden=true;}")
            await pg.wait_for_timeout(400)
            return ctx, pg, eng, errs

        async def scan(pg, link):
            await pg.fill("#url", link)
            await pg.tap("#gobtn")

        async def settled(pg):
            await pg.wait_for_function(T.SETTLED_JS, timeout=30000, polling=100)
            await pg.wait_for_timeout(300)

        on = {"on": True, "v": 1, "apns": True, "fcm": False, "after_s": 5, "ask_early": True}

        # P1 + P2: undecided phone, two scans
        ctx, pg, eng, errs = await context(on)
        await scan(pg, T.SHORT["AAA"])
        await pg.wait_for_function("()=>window.__pushLog.some(function(x){return x.m.type==='arm';})",
                                   timeout=15000, polling=50)
        s = await pg.evaluate(STATE)
        log = s["log"]
        arm = [x for x in log if x["m"]["type"] == "arm"]
        st = [x for x in log if x["m"]["type"] == "status"]
        reveal = (s["marks"].get("hgShow") or [None])[-1]
        named = (s["marks"].get("headline") or [None])[-1]
        pn = (eng.streams[-1].get("pn") or [""])[0] if getattr(eng, "streams", None) else ""
        check("P1a", "one status read, then one arm {ask:true, leave:false} for this hunt's pn",
              len(st) == 1 and len(arm) == 1 and arm[0]["m"]["ask"] is True and arm[0]["m"]["leave"] is False
              and arm[0]["m"]["pn"] == pn and pn and st[0]["t"] < arm[0]["t"], log)
        gap = (st[0]["t"] - reveal) if (st and reveal is not None) else None
        timing = "song named->status %s ms, card reveal->status %s ms, status->arm %s ms" % (
            None if not (st and named) else round(st[0]["t"] - named), None if gap is None else round(gap),
            None if not (st and arm) else round(arm[0]["t"] - st[0]["t"]))
        check("P1b", "the status read comes 0.6-1.5 s after the song card's reveal (PUSH_EARLY_MS 700)",
              gap is not None and 600 <= gap <= 1500, timing)
        print("P1 timing: " + timing)
        check("P1c", "the phone remembers it asked", s["asked"] == "1", s["asked"])
        await pg.wait_for_function("()=>!!document.getElementById('hleave')", timeout=15000, polling=100)
        s = await pg.evaluate(STATE)
        check("P1d", "the leave line still shows, word for word, with its button",
              s["line"].startswith(LINE) and "Go back to scrolling" in s["line"][len(LINE):], s["line"])
        await settled(pg)
        fg = [b for (pth, b) in eng.posts if pth == "/push/forget"]
        check("P1e", "the hunt ended on screen: /push/forget for that hunt", fg == [{"pn": pn}], eng.posts)
        n0 = len((await pg.evaluate(STATE))["log"])
        # the next link, as test_soft_replay does; the mock gives every link one video id, so drop the
        # phone's copy of the first answer or this scan replays it with no hunt
        await pg.evaluate("(u)=>{localStorage.removeItem('addify-vid-v1'); localStorage.removeItem('addify-vid-links');"
                          " nav('idle'); urlEl.value=u; run(u);}", T.SHORT["BBB"])
        await pg.wait_for_function("()=>!!window.PUSHQ", timeout=15000, polling=50)
        await pg.wait_for_timeout(4500)
        s = await pg.evaluate(STATE)
        types = [x["m"]["type"] for x in s["log"][n0:]]
        check("P2", "same phone, still undecided: the status read only, never a second prompt",
              types == ["status"], types)
        await settled(pg)
        check("P1f", "no page errors", not errs, errs)
        await ctx.close()

        # P3: allowed
        ctx, pg, eng, errs = await context(on)
        await pg.evaluate("()=>{window.__pushStatus='authorized';}")
        await scan(pg, T.SHORT["CCC"])
        await pg.wait_for_function("()=>window.__pushLog.some(function(x){return x.m.type==='arm';})",
                                   timeout=15000, polling=50)
        s = await pg.evaluate(STATE)
        arm = [x["m"] for x in s["log"] if x["m"]["type"] == "arm"]
        check("P3a", "allowed: a quiet arm {ask:false, leave:false}",
              len(arm) == 1 and arm[0]["ask"] is False and arm[0]["leave"] is False, arm)
        check("P3b", "nothing remembered for an allowed phone", s["asked"] is None, s["asked"])
        await settled(pg)
        check("P3c", "no page errors", not errs, errs)
        await ctx.close()

        # P4: control, flag off
        off = dict(on)
        off.pop("ask_early")
        ctx, pg, eng, errs = await context(off)
        await pg.wait_for_timeout(300)                   # the boot's {type:'pending'} drain is not the scan's
        n0 = len((await pg.evaluate(STATE))["log"])
        await scan(pg, T.SHORT["DDD"])
        await pg.wait_for_function("()=>!!document.getElementById('hleave')", timeout=15000, polling=100)
        s = await pg.evaluate(STATE)
        check("P4a", "flag off: the leave line shows as before", s["line"].startswith(LINE), s["line"])
        await settled(pg)
        s = await pg.evaluate(STATE)
        check("P4b", "flag off: not one addifyPush message during the scan", s["log"][n0:] == [], s["log"])
        check("P4c", "flag off: nothing posted to /push/*, nothing remembered",
              eng.posts == [] and s["asked"] is None, (eng.posts, s["asked"]))
        check("P4d", "no page errors", not errs, errs)
        await ctx.close()
        await br.close()

    bad = 0
    for cid, ok, what, det in rows:
        bad += not ok
        print("%-5s %s  %s  %s" % (cid, "PASS" if ok else "FAIL", what, "" if ok else det))
    print("%d checks, %d failed" % (len(rows), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
