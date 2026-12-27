"""RESULT BANNER 1226 (CRATE_RESULT_BANNER): no native "Match found" banner over an answer the person is looking at. Offline page + mock engine.
CRATE_ONB_EX_DIR=... PW_BROWSER=chrome /usr/bin/python3 test_banner1226.py"""
import asyncio, os
import test_onb_trial1225 as X
S, T, F = X.S, X.T, X.F
bad = n = 0


def check(name, ok, got=""):
    global bad, n
    n += 1; bad += 0 if ok else 1
    print("PASS" if ok else "FAIL", name, "" if ok else str(got)[:500], flush=True)


NO, OFF = X.fl(), X.fl(CRATE_RESULT_BANNER="0")
SEEN = "localStorage.setItem('addify-onboarded','1');localStorage.setItem('addify-first-scan','1');"
HOOK = "window.__msgs=[];window.webkit.messageHandlers.addify={postMessage:function(m){window.__msgs.push(m);}};"


async def scan(b, o, flags, clip, away=False):
    ctx, pg = await S.fresh(b, o, (393, 852), flags=flags, store=SEEN); await ctx.add_init_script(HOOK); await pg.reload(); await pg.wait_for_timeout(900)
    await pg.fill("#url", T.LG.CLIP % clip); await pg.click("#gobtn")
    if away: await pg.wait_for_timeout(250); await pg.evaluate("()=>nav('profile')")
    await pg.wait_for_function("()=>window.__msgs.some(function(m){return m&&m.type==='result';})", timeout=20000); await pg.wait_for_timeout(500)
    m = await pg.evaluate("()=>window.__msgs.filter(function(m){return m&&m.type==='result';})"); s = await pg.evaluate("()=>document.getElementById('app').getAttribute('data-state')")
    e = pg.errs; await ctx.close(); return m, s, e


async def main():
    from playwright.async_api import async_playwright
    check("off by default: nothing new in the answer", "banner" not in NO[0] and "banner" not in NO[1])
    check("switched off: said in both answers", OFF[0].get("banner") is False and OFF[1].get("banner") is False)
    check("anything else leaves it on", all("banner" not in X.fl(CRATE_RESULT_BANNER=v)[0] for v in ("", "1", "on", "yes")) and X.fl(CRATE_RESULT_BANNER="off")[0].get("banner") is False)
    o = T.LG.Mock(T.HTML).start()
    async with async_playwright() as p:
        b = await p.chromium.launch(channel=os.environ.get("PW_BROWSER") or None, headless=True, args=["--mute-audio"])
        A, B, C = await asyncio.gather(scan(b, o, NO, 6), scan(b, o, OFF, 6), scan(b, o, OFF, 6, True))
        check("as before: one message with the song's name", len(A[0]) == 1 and bool(A[0][0].get("song")) and not A[2], A)
        check("switched off, looking at the answer: the app hears the scan ended, with no song, so no banner", len(B[0]) == 1 and B[0][0] == {"type": "result", "song": ""} and B[1] == "locked" and not B[2], B)
        check("switched off, on another tab: the banner still comes", len(C[0]) == 1 and bool(C[0][0].get("song")) and C[1] != "locked" and not C[2], C)
        await b.close()
    print("%d checks, %d fail" % (n, bad)); os._exit(1 if bad else 0)

if __name__ == "__main__": asyncio.run(main())
