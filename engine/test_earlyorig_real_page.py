#!/usr/bin/env python3
"""EARLY ORIGINAL in the real page (crate.html in headless Chromium, Playwright). The engine is
test_soft_replay's mock: one fake origin, every request answered by a route, no sockets, no real
engine, no Shazam, nothing leaves the machine.

  EO1  /base carries early_original: within ~2 s of /base the card shows the original release and
       ONE quiet line ("still checking for an exact edit"), not the three-step tracker; the phone
       keeps nothing yet. The hunt answers "no upload" 6 s later: the line goes, the card settles.
  EO2  same start, the hunt crowns an exact edit 6 s later: the card is upgraded to the crown and
       the phone keeps the hunt's answer (exact set), never the early one.
  EO3  control: /base without early_original draws today's tracker.
usage: /usr/bin/python3 engine/test_earlyorig_real_page.py     exit 0 = all pass"""
import asyncio
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_soft_replay as T     # noqa: E402  (the mock engine, init script and payloads)

CARD = {"step": 3, "kind": "original", "title": T.SONG, "artist": T.ARTIST, "source": "apple",
        "url": None, "preview": "https://audio-ssl.itunes.apple.com/itunes-assets/x/soft.m4a", "art": None}


def base_early():
    d = T.base_half()
    d["preview_url"] = CARD["preview"]           # the engine builds the step-3 card from it
    d["early_original"] = {"label": "Original version", "checking": True, "card": dict(CARD),
                           "signals": {"hits": 4, "span": 18.0, "skew": 0.0003}, "at": 6.1}
    return d


def final_plain():
    d = T.base_half()
    d.update({"edits_pending": False, "hunted": True, "secs": 48.0, "exact": None, "decisive": False,
              "gates_on_rows": True, "edit_certain": False, "vid_ok": False, "candidates": [],
              "version_card": dict(CARD), "preview_url": CARD["preview"]})
    return d


STATE = r"""() => {
  var R=document.getElementById('result');
  return {eo:!!window.EO_ON, hunt:!!window.HUNT_ON,
    quiet:!!(R&&R.querySelector('.htrack.eoq')), tracker:!!(R&&R.querySelector('.htrack.hdial')),
    text:R?R.innerText.replace(/\s+/g,' ').trim():'',
    crown:R?[].map.call(R.querySelectorAll('a.trk'),function(a){return a.getAttribute('href');}):[],
    store:JSON.parse(localStorage.getItem('addify-vid-v1')||'{}')};
}"""


async def main():
    from playwright.async_api import async_playwright
    html = open(os.path.join(HERE, "crate.html"), encoding="utf-8").read()
    rows = []

    def check(cid, what, ok, detail=""):
        rows.append((cid, bool(ok), what, str(detail)[:300]))

    async with async_playwright() as p:
        try:
            br = await p.chromium.launch(headless=True)
        except Exception:
            br = await p.chromium.launch(headless=True, channel="chrome")

        async def scenario(plan, link):
            ctx = await br.new_context(viewport={"width": 402, "height": 874}, device_scale_factor=2,
                                       is_mobile=True, has_touch=True, color_scheme="dark")
            await ctx.add_init_script(T.INIT)
            eng = T.Engine(html, plan)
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
            await pg.fill("#url", link)
            t = time.time()
            await pg.tap("#gobtn")
            return ctx, pg, eng, errs, t

        async def wait_for(pg, js, timeout=20000):
            await pg.wait_for_function(js, timeout=timeout, polling=50)

        # EO1: early original, the hunt finds no upload
        link = T.SHORT["AAA"]
        ctx, pg, eng, errs, t = await scenario(
            {link: {"base": base_early(), "final": final_plain(), "hold": 6.0, "stream": "done"}}, link)
        await wait_for(pg, "()=>{var R=document.getElementById('result');"
                           " return !!(R&&R.querySelector('.htrack.eoq'));}")
        dt = time.time() - t
        s = await pg.evaluate(STATE)
        check("EO1a", "quiet line, not the tracker, within 3 s of tapping (mock /base 0.6 s)",
              s["quiet"] and not s["tracker"] and dt < 3.0, "%.2f s %s" % (dt, {k: s[k] for k in ("quiet", "tracker")}))
        check("EO1b", "the line says the hunt is still running", "still checking for an exact edit" in s["text"],
              s["text"][:200])
        check("EO1c", "the card shows the original release", "The original release" in s["text"], s["text"][:200])
        check("EO1d", "EO_ON while the hunt runs", s["eo"], s)
        await pg.wait_for_timeout(4500)          # past the page's 4 s budget: the card drawn mid-hunt
        s = await pg.evaluate(STATE)
        check("EO1h", "past the budget (HUNT_ON): still the quiet line and the original release",
              s["hunt"] and s["quiet"] and not s["tracker"] and "The original release" in s["text"], s)
        check("EO1e", "nothing kept on the phone before the hunt answers", T.VKEY not in s["store"],
              list(s["store"].keys()))
        await wait_for(pg, "()=>!window.HUNT_ON&&!window.EO_ON", timeout=20000)
        await pg.wait_for_timeout(1500)
        s = await pg.evaluate(STATE)
        check("EO1f", "after the hunt: line gone, card still the original release",
              not s["quiet"] and not s["tracker"] and "The original release" in s["text"], s["text"][:200])
        check("EO1g", "no page errors", not errs, errs)
        await ctx.close()

        # EO2: early original, the hunt crowns an exact edit
        link = T.SHORT["BBB"]
        fin = T.final_confirmed()
        ctx, pg, eng, errs, t = await scenario(
            {link: {"base": base_early(), "final": fin, "hold": 6.0, "stream": "done"}}, link)
        await wait_for(pg, "()=>{var R=document.getElementById('result');"
                           " return !!(R&&R.querySelector('.htrack.eoq'));}")
        await wait_for(pg, "()=>!window.HUNT_ON&&!window.EO_ON", timeout=20000)
        await pg.wait_for_timeout(1500)
        s = await pg.evaluate(STATE)
        check("EO2a", "the crown replaces the early card", fin["exact"]["url"] in s["crown"] and not s["quiet"],
              s["crown"])
        kept = (s["store"].get(T.VKEY) or {}).get("res") or {}
        check("EO2b", "the phone keeps the hunt's answer, with its crown and no early block",
              (kept.get("exact") or {}).get("url") == fin["exact"]["url"] and "early_original" not in kept,
              list(kept.keys())[:12])
        check("EO2c", "no page errors", not errs, errs)
        await ctx.close()

        # EO3: control, no early_original
        link = T.SHORT["CCC"]
        ctx, pg, eng, errs, t = await scenario(
            {link: {"base": T.base_half(), "final": final_plain(), "hold": 6.0, "stream": "done"}}, link)
        await wait_for(pg, "()=>{var R=document.getElementById('result');"
                           " return !!(R&&R.querySelector('.htrack'));}")
        s = await pg.evaluate(STATE)
        check("EO3a", "today's tracker, no quiet line", s["tracker"] and not s["quiet"] and not s["eo"], s)
        check("EO3b", "no page errors", not errs, errs)
        await ctx.close()
        await br.close()

    bad = 0
    for cid, ok, what, det in rows:
        print("%-5s %s  %s  %s" % (cid, "PASS" if ok else "FAIL", what, "" if ok else det))
        bad += 0 if ok else 1
    print("%d checks, %d failed" % (len(rows), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
