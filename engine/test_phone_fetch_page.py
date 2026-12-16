#!/usr/bin/env python3
"""PHONE FETCH, the page half (crate.html pfOK / pfStart / call). Runs the page's own functions in
node with stand-ins for the native handler, /health and fetch: no browser, no engine, no network.

  P1  no app handler, or an engine with phone_fetch off: no pf, the native side is never asked
  P2  both on, an Instagram reel: a pf id (p + 32 hex), the phone is asked for that shortcode,
      and its answer is POSTed to /phonefetch?pf=<id> as it came
  P3  a retry of the same scan keeps its id and asks the phone once
  P4  a TikTok link or a private Instagram link (code + 28): no pf
  P5  a native refusal still reaches the engine as {ok:false, why:'page'}, so it stops waiting
  P6  call('/base') adds &pf= and nothing else does
  P7  a retry after a FAILED phone read reads again under the same id (and only once)
Run: /usr/bin/python3 engine/test_phone_fetch_page.py"""
import json, os, re, shutil, subprocess, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = open(os.path.join(HERE, "crate.html"), encoding="utf-8").read()
NODE = shutil.which("node") or "/opt/homebrew/bin/node"


def block():
    a = PAGE.index("var PFQ=null;")
    b = PAGE.index("/* END PHONE FETCH */")
    rid = re.search(r"function rid\(p\)\{.*?\.join\(''\);\}", PAGE, re.S).group(0)
    return rid + "\n" + PAGE[a:b]


HARNESS = r"""
var out={asked:[],posts:[],ids:[]};
var ENGINE='https://addify.app';
var crypto=require('crypto').webcrypto;
global.crypto=crypto;
var window={}; var engineInfo=null;
function fetch(u,o){out.posts.push({u:u,body:JSON.parse(o.body)}); return Promise.resolve({ok:true});}
%s
function native(mode){
  window.ADDIFY_NATIVE={platform:'ios',igfetch:1};
  window.webkit={messageHandlers:{addifyIG:{postMessage:function(m){out.asked.push(m);
    if(mode==='refuse') return Promise.reject(new Error('not the engine page'));
    return Promise.resolve(JSON.stringify({v:1,ok:true,code:m.code,via:'embed',sm:{id:'1',shortcode:m.code}}));}}}};
}
var R='https://www.instagram.com/reel/Dg5V6EoIgvx/?igsh=abc';
var step=process.argv[process.argv.length-1];
if(step==='none'){engineInfo={phone_fetch:{on:true}}; out.ids.push(pfStart(R));}
if(step==='off'){native(); engineInfo={phone_probes:{on:true}}; out.ids.push(pfStart(R));
  engineInfo={phone_fetch:{on:false}}; out.ids.push(pfStart(R));}
if(step==='old'){native(); window.ADDIFY_NATIVE={platform:'ios',shazamkit:1}; engineInfo={phone_fetch:{on:true}}; out.ids.push(pfStart(R));}
if(step==='on'){native(); engineInfo={phone_fetch:{on:true,doc:'123456789'}}; out.ids.push(pfStart(R)); out.ids.push(pfStart(R));}
if(step==='other'){native(); engineInfo={phone_fetch:{on:true}};
  out.ids.push(pfStart('https://vt.tiktok.com/ZSXWjGrqT/'));
  out.ids.push(pfStart('https://www.instagram.com/reel/Dg5V6EoIgvx'+'a'.repeat(28)+'/'));}
if(step==='refuse'){native('refuse'); engineInfo={phone_fetch:{on:true}}; out.ids.push(pfStart(R));}
if(step==='reread'){native(); engineInfo={phone_fetch:{on:true}};
  var n=0, pm=window.webkit.messageHandlers.addifyIG.postMessage;
  window.webkit.messageHandlers.addifyIG.postMessage=function(m){n++;
    if(n===1){out.asked.push(m); return Promise.resolve({v:1,ok:false,code:m.code,why:'net'});}
    return pm(m);};
  out.ids.push(pfStart(R));
  setTimeout(function(){out.ids.push(pfStart(R));
    setTimeout(function(){out.ids.push(pfStart(R));},10);},10);}
setTimeout(function(){console.log(JSON.stringify(out));},50);
"""


def run(step):
    p = subprocess.run([NODE, "-e", HARNESS % block(), step], capture_output=True, text=True,
                       timeout=30)
    if p.returncode:
        raise AssertionError(p.stderr)
    return json.loads(p.stdout.strip().splitlines()[-1])


class Page(unittest.TestCase):
    def test_p1_no_handler_or_engine_off(self):
        for step in ("none", "off", "old"):
            o = run(step)
            self.assertTrue(all(i == "" for i in o["ids"]), step)
            self.assertEqual(o["asked"], [], step)
            self.assertEqual(o["posts"], [], step)

    def test_p2_p3_on(self):
        o = run("on")
        pf = o["ids"][0]
        self.assertRegex(pf, r"^p[a-f0-9]{32}$")
        self.assertEqual(o["ids"][1], pf)                       # P3: same scan, same id
        self.assertEqual(o["asked"], [{"type": "fetch", "code": "Dg5V6EoIgvx", "v": 1, "doc": "123456789"}])
        self.assertEqual(len(o["posts"]), 1)
        self.assertEqual(o["posts"][0]["u"], "https://addify.app/phonefetch?pf=" + pf)
        self.assertEqual(o["posts"][0]["body"]["code"], "Dg5V6EoIgvx")
        self.assertTrue(o["posts"][0]["body"]["ok"])

    def test_p4_not_an_instagram_reel_it_can_read(self):
        o = run("other")
        self.assertEqual(o["ids"], ["", ""])
        self.assertEqual(o["asked"], [])

    def test_p5_refusal_reaches_the_engine(self):
        o = run("refuse")
        self.assertEqual(len(o["posts"]), 1)
        b = o["posts"][0]["body"]
        self.assertFalse(b["ok"])
        self.assertEqual(b["why"], "page")
        self.assertEqual(b["code"], "Dg5V6EoIgvx")

    def test_p7_a_failed_phone_read_is_read_again_on_the_retry(self):
        # zero-ig 16 Dec 2026: a retry used to reuse the failed answer and never ask the phone again
        o = run("reread")
        pf = o["ids"][0]
        self.assertRegex(pf, r"^p[a-f0-9]{32}$")
        self.assertEqual(o["ids"], [pf, pf, pf])                # same scan, same id throughout
        self.assertEqual(len(o["asked"]), 2)                    # failed read, then one re-read only
        self.assertEqual([p["body"]["ok"] for p in o["posts"]], [False, True])
        self.assertTrue(all(p["u"].endswith(pf) for p in o["posts"]))

    def test_p6_only_base_carries_pf(self):
        i = PAGE.index("function call(path,url,opt){")
        body = PAGE[i:i + 2500]
        self.assertIn("var pf=(path==='/base'&&opt&&opt.kit)?pfStart(url):'';", body)
        self.assertIn("(pf?'&pf='+pf:'')", body)


if __name__ == "__main__":
    unittest.main(verbosity=1)
