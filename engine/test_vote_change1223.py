"""THE VOTE CAN BE CHANGED, AND AN OWNER'S PICK IS KEPT (Roham, Wed 23 Dec 2026). Page part in a headless browser on the
promise-ledger mock engine, engine part on the real functions. No live server, no scan, no outside request.
  V1  a check, then X: both votes are sent in order, the X shows, the list opens
  V2  X, a pick, then X again: the list opens again and a second pick is sent; the X itself is not sent twice
  V3  X, then a check: the list closes, the clip leaves the "we'll tell you" list, the check shows
  V4  a check, a relaunch, then X: it still changes
  V5  a check while the network is down, then X: only the X is offered again, and it is what the phone keeps
  V6  a slow check then a quick X: the engine gets them in the order they were tapped
  R1  this phone's saved answer, corrected since on the engine: the old copy goes and the engine is asked
  R2  the same with nothing corrected, and with /fixes failing: the saved copy plays, no scan
  O1  an owner's pick files an `ear` correction; a stranger's does nothing; picking our own answer does nothing
  O2  an owner's X on a corrected answer takes the correction away; a hand-made one (no ear) stays
  O3  the title gate refuses "(Slowed + Reverb)" and the measured speed gate does not
Usage: PW_BROWSER=chrome /usr/bin/python3 test_vote_change1223.py [--only V1,R1]"""
import asyncio, json, os, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
TMP = tempfile.mkdtemp(prefix="votechg")
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"), "ADDIFY_FIXQUEUE": os.path.join(TMP, "fq.jsonl"), "ADDIFY_FEEDBACK": os.path.join(TMP, "fb.jsonl")})
ONLY = set((sys.argv[sys.argv.index("--only") + 1]).split(",")) if "--only" in sys.argv else set()
want = lambda n: not ONLY or n in ONLY
RES = []
def check(cid, what, ok, ev=None):
    RES.append(bool(ok)); print(("PASS " if ok else "FAIL ") + cid + "  " + what + ("" if ok else "  :: " + json.dumps(ev, default=str, ensure_ascii=False)[:900]), flush=True)
CLIP = "https://www.instagram.com/reel/TESTreel123/"; BAD = "https://soundcloud.com/test-one/song-bass-boosted"; GOOD = "https://soundcloud.com/test-two/song-slowed-reverb"
def engine():
    import corrections as CX
    P = os.environ["ADDIFY_CORRECTIONS"]; rd = lambda: CX.read_entries(P)
    pick = {"kind": "correction", "verdict": "pick", "url": CLIP + "?igsh=x", "crown_url": BAD, "pick_url": GOOD, "pick_title": "Slowed + Reverb"}
    if want("O1"):
        a = CX.owner_pick(pick, None, path=P), rd(); b = CX.owner_pick(dict(pick, pick_url=BAD), "roham", path=P), rd()
        c = CX.owner_pick(dict(pick, pick_url="https://evil.example/x"), "roham", path=P), rd(); d = CX.owner_pick(pick, "roham", path=P); e = rd()
        CX.owner_pick(dict(pick, url="https://vt.tiktok.com/ZSabc123/"), "konnor", "tt:7000000000000000007", P); t = rd()[-1]
        check("O1", "owner's pick files it with ear, matched with or without the link's tail, a short link by its video too; nobody else's, our own answer or a bad link files nothing",
              a == (None, []) and b == (None, []) and c == (None, []) and d == "pinned" and len(e) == 1 and e[0]["ear"] is True and e[0]["right_url"] == GOOD and e[0]["added_by"] == "roham"
              and CX.clip_keys(CLIP) & CX.entry_keys(e[0]) and "tt:7000000000000000007" in CX.entry_keys(t), [a, b, c, d, e, t])
    if want("O2"):
        CX.modify(lambda c: [], P); CX.owner_pick(pick, "roham", path=P); x = {"kind": "result", "verdict": "wrong", "url": CLIP, "crown_url": GOOD}
        n0 = CX.owner_pick(x, None, path=P), len(rd()); n1 = CX.owner_pick(dict(x, crown_url=BAD), "roham", path=P), len(rd()); n2 = CX.owner_pick(x, "roham", path=P), len(rd())
        CX.put_entry({"url": CLIP, "right_url": GOOD, "added_by": "session"}, P); n3 = CX.owner_pick(x, "roham", path=P), len(rd())
        check("O2", "only an owner's X on that very upload takes an ear entry away, a hand-made one stays", [n0, n1, n2, n3] == [(None, 1), (None, 1), ("unpinned", 0), (None, 1)], [n0, n1, n2, n3])
    if want("O3"):
        import server as S
        row = {"title": "Test Singer - Test Song (Slowed + Reverb)", "uploader": "Test Two", "url": GOOD, "core": 1.0, "fp": 0.9205, "vspeed": 1.0, "vspeed_locked": 1.0}
        t = S._crown_tempo_mismatch(row, None, "Test Song", res={}); w = S._crown_contradicts(row, "as posted", None, measured=None, named="Test Song")
        src = open(os.path.join(HERE, "server.py"), encoding="utf-8").read(); g = src.index("def _cgate(c):"); body = src[g:g + 1700]
        check("O3", "the title gate is what refused it, the speed gate is clean, and the ear rule sits between the two", t[0] is None and bool(w) and "nothing measured" in w
              and body.index("_crown_tempo_mismatch") < body.index('_corr.get("ear")') < body.index("_crown_contradicts"), [t, w])
async def page_part():
    import test_promise_ledger as LG, test_xvote1218 as X
    from test_reviewer_fixes2 import STORE_STUB
    from playwright.async_api import async_playwright
    mock = LG.Mock(open(os.path.join(HERE, "crate.html"), encoding="utf-8").read()); origin = mock.start(); U = "https://www.tiktok.com/@ledger.test/video/7000000000000000007"
    ST = "()=>{var y=document.getElementById('vfy'),n=document.getElementById('vfn'),g=function(k){return JSON.parse(localStorage.getItem(k)||'null')};return {y:y&&y.classList.contains('on'),n:n&&n.classList.contains('on'),dis:!!((y&&y.disabled)||(n&&n.disabled)),press:[y&&y.getAttribute('aria-pressed'),n&&n.getAttribute('aria-pressed')],list:!!document.getElementById('vfpick'),q:(document.getElementById('vfq')||{}).textContent,retry:!!document.getElementById('vfretry'),v:Object.values(g('addify-verdicts')||{}),p:Object.values(g('addify-vfpicks')||{}),pend:(g('addify-pending-fixes')||[]).length,out:(g('addify-fbout')||[]).map(function(b){return b.verdict;})}}"
    async with async_playwright() as p:
        b = await (p.chromium.launch(channel="chrome") if os.environ.get("PW_BROWSER") == "chrome" else p.webkit.launch())
        async def open_(st):
            ctx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, has_touch=True, color_scheme="dark"); await ctx.add_init_script(LG.INIT + STORE_STUB + X.WATCH)
            async def outside(route):
                u = route.request.url; pth = u.split(origin, 1)[1] if u.startswith(origin) else ""
                if pth.startswith("/feedback") and route.request.method == "POST":
                    d = json.loads(route.request.post_data or "{}"); n = len(st["sent"]); st["sent"].append(d["verdict"])
                    if st.get("slow") and n == 0: await asyncio.sleep(st["slow"])
                    if st.get("down"): return await route.fulfill(status=500, body="x")
                    st["got"].append(d["verdict"]); return await route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "id": d.get("id")}))
                if pth.startswith("/fixes"):
                    st["fixes"] = st.get("fixes", 0) + 1; f = st.get("fix"); return await route.fulfill(status=500 if f == "bad" else 200, content_type="application/json", body=json.dumps({"fixes": [{"url": U, "right_url": GOOD, "right_title": "Right one"}] if f == "yes" else []}))
                if pth.startswith("/base"): st["base"] = st.get("base", 0) + 1
                if pth: return await route.continue_()
                if u.startswith("https://w.soundcloud.com/player/api.js"): return await route.fulfill(status=200, content_type="application/javascript", body=LG.SC_API)
                if route.request.resource_type in ("document", "sub_frame"): return await route.fulfill(status=200, content_type="text/html", body="<body>stub")
                return await route.fulfill(status=404, body="")
            await ctx.route("**/*", outside); pg = await ctx.new_page(); pg.errs = []; pg.on("pageerror", lambda e: pg.errs.append(str(e)[:200])); await boot(pg); return pg
        async def boot(pg):
            await pg.goto(origin + "/", wait_until="load"); await pg.wait_for_timeout(900); await pg.evaluate("()=>{var o=document.getElementById('onb'); if(o) o.hidden=true; var s=document.getElementById('splash'); if(s) s.hidden=true;}")
        async def scan(pg):
            await pg.evaluate("(u)=>{var e=document.getElementById('url'); e.value=u; e.dispatchEvent(new Event('input'));}", U); await pg.wait_for_timeout(120); await pg.evaluate("()=>document.getElementById('gobtn').click()")
            await pg.wait_for_function("()=>!!document.getElementById('vfn')", timeout=30000); await pg.wait_for_timeout(2600)
        tap = lambda pg, i: pg.evaluate("(i)=>document.getElementById(i).click()", i)
        async def pickn(pg, k): await pg.evaluate("(k)=>document.querySelectorAll('#vfpick .vpr')[k].click()", k); await pg.wait_for_timeout(700)
        new = lambda **k: dict({"sent": [], "got": []}, **k)
        async def V1():
            st = new(); pg = await open_(st); await scan(pg); await tap(pg, "vfy"); await pg.wait_for_timeout(500); a = await pg.evaluate(ST); await tap(pg, "vfn"); await pg.wait_for_timeout(600); z = await pg.evaluate(ST)
            check("V1", "check then X", a["y"] and not a["n"] and not a["dis"] and z["n"] and not z["y"] and z["press"] == ["false", "true"] and z["list"] and z["v"] == ["wrong"] and z["pend"] == 1 and st["got"] == ["right", "wrong"] and not pg.errs, [a, z, st, pg.errs])
        async def V2():
            st = new(); pg = await open_(st); await scan(pg); await tap(pg, "vfn"); await pg.wait_for_timeout(400); await pickn(pg, 1); a = await pg.evaluate(ST); await tap(pg, "vfn"); await pg.wait_for_timeout(400); m = await pg.evaluate(ST); await pickn(pg, 2); z = await pg.evaluate(ST)
            check("V2", "X, pick, X again, another pick", not a["list"] and m["list"] and not z["list"] and st["got"] == ["wrong", "pick", "pick"] and z["n"] and not pg.errs, [a, m, z, st, pg.errs])
        async def V3():
            st = new(); pg = await open_(st); await scan(pg); await tap(pg, "vfn"); await pg.wait_for_timeout(400); await pickn(pg, 1); await tap(pg, "vfn"); await pg.wait_for_timeout(300); await tap(pg, "vfy"); await pg.wait_for_timeout(600); z = await pg.evaluate(ST)
            check("V3", "X then check", z["y"] and not z["n"] and not z["list"] and z["v"] == ["right"] and z["p"] == [] and z["pend"] == 0 and st["got"] == ["wrong", "pick", "right"] and not pg.errs, [z, st, pg.errs])
        async def V4():
            st = new(); pg = await open_(st); await scan(pg); await tap(pg, "vfy"); await pg.wait_for_timeout(500); await boot(pg); await scan(pg); a = await pg.evaluate(ST); await tap(pg, "vfn"); await pg.wait_for_timeout(600); z = await pg.evaluate(ST)
            check("V4", "check, relaunch, X", a["y"] and not a["dis"] and z["n"] and not z["y"] and z["list"] and st["got"] == ["right", "wrong"] and not pg.errs, [a, z, st, pg.errs])
        async def V5():
            st = new(down=True); pg = await open_(st); await scan(pg); await tap(pg, "vfy"); await pg.wait_for_timeout(300); await tap(pg, "vfn"); await pg.wait_for_timeout(9500); a = await pg.evaluate(ST); st["down"] = False
            await tap(pg, "vfretry"); await pg.wait_for_timeout(900); z = await pg.evaluate(ST)
            check("V5", "both tapped while the network is down", a["n"] and a["retry"] and a["out"] == ["wrong"] and st["got"] == ["wrong"] and z["v"] == ["wrong"] and z["out"] == [] and not z["retry"] and not pg.errs, [a, z, st, pg.errs])
        async def V6():
            st = new(slow=2.0); pg = await open_(st); await scan(pg); await tap(pg, "vfy"); await pg.wait_for_timeout(150); await tap(pg, "vfn"); await pg.wait_for_timeout(3200); z = await pg.evaluate(ST)
            check("V6", "slow check, quick X", st["got"] == ["right", "wrong"] and z["v"] == ["wrong"] and z["n"] and z["out"] == [] and not pg.errs, [z, st, pg.errs])
        SAVE = "()=>{var s=JSON.parse(localStorage.getItem('addify-vid-v1')||'{}');return Object.keys(s).length}"
        async def R(cid, fix):
            st = new(fix=None); pg = await open_(st); await scan(pg); k = await pg.evaluate(SAVE); n0 = st.get("base", 0)
            if not k: await pg.evaluate("(u)=>{var d=JSON.parse(JSON.stringify(lastResult)); d.vkey='tt:7000000000000000007'; d.vid_ok=true; delete d.replay; delete d.dev_hit; devPut(u,d);}", U); k = await pg.evaluate(SAVE)
            await boot(pg); st["fix"] = fix; await scan(pg); return k, st.get("base", 0) - n0, st, pg
        async def R1():
            k, n, st, pg = await R("R1", "yes"); check("R1", "corrected since: the engine is asked", k == 1 and n == 1 and not pg.errs, [k, n, st, pg.errs])
        async def R2():
            (k, n, st, pg), (k2, n2, st2, pg2) = await asyncio.gather(R("R2", None), R("R2", "bad")); check("R2", "nothing corrected, or no answer: the saved copy plays", (k, n, k2, n2) == (1, 0, 1, 0) and not pg.errs + pg2.errs, [k, n, k2, n2, st, st2, pg.errs, pg2.errs])
        await asyncio.gather(*[f() for n, f in dict(V1=V1, V2=V2, V3=V3, V4=V4, V5=V5, V6=V6, R1=R1, R2=R2).items() if want(n)])
        await b.close()
if __name__ == "__main__":
    engine(); asyncio.run(page_part()); print("%d checks, %d fail" % (len(RES), RES.count(False))); sys.exit(1 if RES.count(False) else 0)
