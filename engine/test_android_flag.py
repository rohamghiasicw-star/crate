#!/usr/bin/env python3
"""Android flag test (Android v1, branch android-1212). The Android app (android/) loads the same page with
window.ADDIFY_NATIVE={platform:'android',...,store:1}, the same addifyStore ops (Google Play Billing behind them)
and a user agent ending Addify-Android/<version>. This checks that the page:

  A1  takes the app paths from the Android user agent alone (html.native)
  A2  turns its store on for the Android flag (STORE, PLAY)
  A3  names Google Play, never Apple, in the paywall legal line, the purchase lines and Restore's answers
  A4  sends Manage subscription to Google Play's subscriptions page
  A5  keeps every iOS string exactly as it was (the iOS flag reads the Apple words, unchanged)
  A6  skips the iOS-only pin-to-share-sheet steps on Android, and keeps them on iOS

Runs one copy of crate.html on the promise ledger's MOCK engine (no real engine, no network), Chromium, phone size.
Usage: /usr/bin/python3 engine/test_android_flag.py [--file crate.html]
Exit 0 = every check passed.
"""
import argparse, asyncio, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_promise_ledger as LG  # noqa: E402

ANDROID_UA = ("Mozilla/5.0 (Linux; Android 16; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Version/4.0 Chrome/140.0.0.0 Mobile Safari/537.36 Addify-Android/1.0.0")

# A store stand-in shaped like AddifyStore.kt's answers. platform is filled in per run.
STORE = r"""
window.ADDIFY_NATIVE={platform:'%s',version:'flag-test',share:true,store:1};
window.__opened=[];
(function(){
 var M=function(k,d){try{var v=JSON.parse(sessionStorage.getItem('mode')||'{}')[k];return v===undefined?d:v;}catch(e){return d;}};
 window.open=function(u){window.__opened.push(String(u)); return null;};
 window.webkit={messageHandlers:{addify:{postMessage:function(){}},
  addifyStore:{postMessage:function(m){m=m||{};
   if(m.op==='status') return Promise.resolve({pro:M('pro',false)});
   if(m.op==='products') return Promise.resolve([
     {id:'com.addify.app.unlimited.monthly',name:'Addify Plus Monthly',price:'$4.99',amount:4.99,period:'month'},
     {id:'com.addify.app.unlimited.yearly',name:'Addify Plus Yearly',price:'$24.99',amount:24.99,period:'year'}]);
   if(m.op==='restore'){var r=M('restore','none'); return Promise.resolve({pro:false,error:r==='failed'?'failed':''});}
   if(m.op==='scans') return Promise.resolve({used:0});
   return Promise.resolve({pro:false,error:'cancelled'});}}}};
})();
"""

FACTS = r"""() => ({
  native: document.documentElement.classList.contains('native'),
  store: typeof STORE!=='undefined' && STORE, play: typeof PLAY!=='undefined' && PLAY,
  got: PW_GOT, busy: PW_BUSY, pend: PW_PEND})"""

IOS_GOT = 'We got your purchase. Addify Plus turns on as soon as the App Store confirms it.'
IOS_BUSY = 'A purchase is already in progress with the App Store.'
IOS_PEND = 'Your purchase is pending. Addify Plus turns on as soon as the App Store confirms it.'
IOS_LEGAL_Y = ('$24.99 per year. Auto-renews until cancelled. Cancel anytime in your Apple ID settings at least '
               '24 hours before renewal.')


async def main_async(html):
    from playwright.async_api import async_playwright
    mock = LG.Mock(html)
    origin = mock.start()
    rows = []

    def check(cid, what, ok, detail=""):
        rows.append((cid, "PASS" if ok else "FAIL", what, "" if ok else str(detail)[:300]))

    async with async_playwright() as p:
        try:
            b = await p.chromium.launch(headless=True)
        except Exception:
            b = await p.chromium.launch(headless=True, channel="chrome")

        async def page(platform=None, ua=None, mode=None):
            ctx = await b.new_context(viewport={"width": 393, "height": 852}, device_scale_factor=2,
                                      is_mobile=True, has_touch=True, color_scheme="dark", user_agent=ua)
            init = "try{localStorage.setItem('addify-onboarded','1');}catch(e){}\n"
            if platform:
                init += STORE % platform
            await ctx.add_init_script(init)

            async def outside(route):
                if route.request.url.startswith(origin):
                    return await route.continue_()
                if route.request.resource_type in ("document", "sub_frame"):
                    return await route.fulfill(status=200, content_type="text/html", body="<!doctype html><body>stub</body>")
                return await route.fulfill(status=404, body="")
            await ctx.route("**/*", outside)
            pg = await ctx.new_page()
            pg.errs = []
            pg.on("pageerror", lambda e: pg.errs.append(str(e)[:200]))
            await pg.goto(origin + "/?engine=" + origin, wait_until="load")
            await pg.evaluate("(m)=>{sessionStorage.setItem('mode',JSON.stringify(m||{}));"
                              "var o=document.getElementById('onb'); if(o) o.remove();"
                              "var s=document.getElementById('splash'); if(s) s.hidden=true;}", mode or {})
            await pg.wait_for_timeout(400)
            return ctx, pg

        async def paywall(pg):
            await pg.evaluate("()=>{localStorage.setItem('addify-scans-life','5'); openPaywall();}")
            await pg.wait_for_timeout(900)
            return await pg.evaluate("()=>({open:!!document.getElementById('paywall')&&!document.getElementById('paywall').hidden,"
                                     "legal:(document.getElementById('pwlegal')||{}).textContent||''})")

        async def restore(pg):
            await pg.evaluate("()=>document.getElementById('pwr').click()")
            await pg.wait_for_timeout(500)
            return await pg.evaluate("()=>(document.getElementById('pwm')||{}).textContent||''")

        # A1: the Android user agent alone marks the app (an Android build before the flag, or a flag lost)
        ctx, pg = await page(ua=ANDROID_UA)
        f = await pg.evaluate(FACTS)
        check("A1", "Android user agent alone: html.native, store stays off without the flag",
              f["native"] and not f["store"] and not f["play"], f)
        await ctx.close()

        # A2-A4: the Android flag
        ctx, pg = await page("android", ua=ANDROID_UA)
        f = await pg.evaluate(FACTS)
        check("A2", "Android flag: store on, PLAY true", f["native"] and f["store"] and f["play"], f)
        check("A3a", "Android purchase lines name Google Play",
              all("Google Play" in f[k] and "App Store" not in f[k] for k in ("got", "busy", "pend")), f)
        st = await paywall(pg)
        check("A3b", "Android paywall opens with the Google Play legal line",
              st["open"] and "Google Play" in st["legal"] and "Apple" not in st["legal"]
              and st["legal"].startswith("$24.99 per year. Auto-renews until cancelled."), st)
        msg = await restore(pg)
        check("A3c", "Android Restore with no subscription: 'on this Google account'",
              msg == "No active subscription found on this Google account.", msg)
        await pg.evaluate("()=>sessionStorage.setItem('mode',JSON.stringify({restore:'failed'}))")
        msg = await restore(pg)
        check("A3d", "Android Restore that fails: 'Couldn't reach Google Play'", msg == "Couldn’t reach Google Play. Try again.", msg)
        pin = await pg.evaluate("()=>{PIN_DUE=true; return pinShow();}")
        check("A6a", "Android never shows the iOS pin-to-share-sheet steps", pin is False, pin)
        check("A3e", "no page errors (Android)", not pg.errs, pg.errs)
        await ctx.close()

        ctx, pg = await page("android", ua=ANDROID_UA, mode={"pro": True})
        await pg.evaluate("()=>storeRefresh()")   # the boot-time status ran before the mode was set
        await pg.evaluate("()=>{renderProf(); var b=document.getElementById('pfcancel'); if(b) b.click();}")
        opened = await pg.evaluate("()=>window.__opened")
        check("A4", "Android Manage subscription opens Google Play subscriptions",
              opened == ["https://play.google.com/store/account/subscriptions?package=com.addify.app"], opened)
        await ctx.close()

        # A5: iOS unchanged
        ctx, pg = await page("ios")
        f = await pg.evaluate(FACTS)
        check("A5a", "iOS flag: PLAY false, purchase lines exactly as before",
              f["store"] and not f["play"] and f["got"] == IOS_GOT and f["busy"] == IOS_BUSY and f["pend"] == IOS_PEND, f)
        st = await paywall(pg)
        check("A5b", "iOS paywall legal line exactly as before", st["open"] and st["legal"] == IOS_LEGAL_Y, st)
        pin = await pg.evaluate("()=>{PIN_DUE=true; return pinShow();}")
        check("A6b", "iOS still shows the pin steps when due", pin is True, pin)
        msg = await restore(pg)
        check("A5c", "iOS Restore with no subscription: 'on this Apple ID'", msg == "No active subscription found on this Apple ID.", msg)
        await ctx.close()

        ctx, pg = await page("ios", mode={"pro": True})
        await pg.evaluate("()=>storeRefresh()")   # the boot-time status ran before the mode was set
        await pg.evaluate("()=>{renderProf(); var b=document.getElementById('pfcancel'); if(b) b.click();}")
        opened = await pg.evaluate("()=>window.__opened")
        check("A5d", "iOS Manage subscription still opens Apple's page",
              opened == ["https://apps.apple.com/account/subscriptions"], opened)
        await ctx.close()
        await b.close()
    mock.stop() if hasattr(mock, "stop") else None
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=os.path.join(HERE, "crate.html"))
    a = ap.parse_args()
    html = open(a.file, encoding="utf-8").read()
    rows = asyncio.run(main_async(html))
    for cid, res, what, detail in rows:
        print(f"{res} {cid}  {what}" + (f"  {detail}" if detail else ""))
    bad = [r for r in rows if r[1] != "PASS"]
    print(f"{len(rows) - len(bad)}/{len(rows)} passed")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
