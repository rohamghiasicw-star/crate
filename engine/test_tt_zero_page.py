#!/usr/bin/env python3
"""ZERO TT, the page half (crate.html ttOK / ttStart / call). Runs the page's own functions in node with
stand-ins for /health and fetch: no browser, no engine, no network.

  T1  an engine without phone_fetch.tt (CRATE_TT_PHONE off, or an older engine): no pf, tikwm never asked
  T2  on, a TikTok link: a pf id (p + 32 hex), tikwm asked once from the phone for that link, and the
      cut-down answer POSTed to /phonefetch?pf=<id> with platform tiktok
  T3  a retry of the same scan keeps its id; a good read is not asked again, a failed one is
  T4  an Instagram link: no TikTok read
  T5  call('/base') asks ttStart only when pfStart gave nothing, and only on /base
Run: /usr/bin/python3 engine/test_tt_zero_page.py"""
import json, os, re, shutil, subprocess, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = open(os.path.join(HERE, "crate.html"), encoding="utf-8").read()
NODE = shutil.which("node") or "/opt/homebrew/bin/node"


def block():
    a = PAGE.index("var TTQ=null;")
    b = PAGE.index("/* END ZERO TT */")
    rid = re.search(r"function rid\(p\)\{.*?\.join\(''\);\}", PAGE, re.S).group(0)
    return rid + "\n" + PAGE[a:b]


HARNESS = r"""
var out={tikwm:[],posts:[],ids:[]};
var ENGINE='https://addify.app';
global.crypto=require('crypto').webcrypto;
var window={fetch:true, AbortController:AbortController}; var engineInfo=null; var MODE='ok';
function fetch(u,o){
  if(u.indexOf('https://www.tikwm.com/')===0){out.tikwm.push({u:u,cred:o.credentials,ref:o.referrerPolicy});
    var j=MODE==='ok'?{code:0,msg:'success',data:{id:'7649302623153098015',music:'',play:'https://v16m.tiktokcdn-us.com/v.mp4',
      hdplay:'https://v19.tiktokcdn-us.com/h.mp4',duration:16,title:'Wouldn’t believe #fyp',author:{unique_id:'kel',nickname:'x'},
      music_info:{id:'7603632299653008142',title:'',author:'',play:''},cover:'https://p16.tiktokcdn-us.com/c',play_count:9}}
      :{code:-1,msg:'Free Api Limit: 1 request/second.'};
    return Promise.resolve({json:function(){return Promise.resolve(j);}});}
  out.posts.push({u:u,body:JSON.parse(o.body)}); return Promise.resolve({ok:true});}
%s
var T='https://vt.tiktok.com/ZSXWjGrqT/';
var step=process.argv[process.argv.length-1];
if(step==='off'){engineInfo={phone_fetch:{on:true}}; out.ids.push(ttStart(T)); engineInfo=null; out.ids.push(ttStart(T));}
if(step==='on'){engineInfo={phone_fetch:{on:true,tt:1}}; out.ids.push(ttStart(T));
  setTimeout(function(){out.ids.push(ttStart(T));},20);}
if(step==='fail'){engineInfo={phone_fetch:{on:true,tt:1}}; MODE='bad'; out.ids.push(ttStart(T));
  setTimeout(function(){MODE='ok'; out.ids.push(ttStart(T));},20);}
if(step==='ig'){engineInfo={phone_fetch:{on:true,tt:1}}; out.ids.push(ttStart('https://www.instagram.com/reel/Dg5V6EoIgvx/'));
  out.ids.push(ttStart('https://tiktok.com.evil.example/x'));}
setTimeout(function(){console.log(JSON.stringify(out));},120);
"""


def run(step):
    p = subprocess.run([NODE, "-e", HARNESS % block(), step], capture_output=True, text=True, timeout=30)
    if p.returncode:
        raise AssertionError(p.stderr)
    return json.loads(p.stdout.strip().splitlines()[-1])


class Page(unittest.TestCase):
    def test_t1_off(self):
        o = run("off")
        self.assertEqual(o["ids"], ["", ""])
        self.assertEqual(o["tikwm"], [])
        self.assertEqual(o["posts"], [])

    def test_t2_t3_on(self):
        o = run("on")
        pf = o["ids"][0]
        self.assertRegex(pf, r"^p[a-f0-9]{32}$")
        self.assertEqual(o["ids"][1], pf)                               # T3: same scan, same id
        self.assertEqual(len(o["tikwm"]), 1)                            # a good read is not asked again
        self.assertEqual(o["tikwm"][0]["u"], "https://www.tikwm.com/api/?url=https%3A%2F%2Fvt.tiktok.com%2FZSXWjGrqT%2F&hd=1")
        self.assertEqual(o["tikwm"][0]["cred"], "omit")
        self.assertEqual(o["tikwm"][0]["ref"], "no-referrer")
        self.assertEqual(len(o["posts"]), 1)
        p = o["posts"][0]
        self.assertEqual(p["u"], "https://addify.app/phonefetch?pf=" + pf)
        b = p["body"]
        self.assertEqual((b["platform"], b["ok"], b["v"]), ("tiktok", True, 1))
        d = b["j"]["data"]
        self.assertEqual(d["id"], "7649302623153098015")
        self.assertEqual(d["play"], "https://v16m.tiktokcdn-us.com/v.mp4")
        self.assertNotIn("cover", d)                                    # cut down to what the engine checks
        self.assertNotIn("play_count", d)

    def test_t3_failed_read_is_read_again(self):
        o = run("fail")
        self.assertEqual(o["ids"][0], o["ids"][1])
        self.assertEqual(len(o["tikwm"]), 2)
        self.assertEqual([p["body"]["ok"] for p in o["posts"]], [False, True])

    def test_t4_not_tiktok(self):
        o = run("ig")
        self.assertEqual(o["ids"], ["", ""])
        self.assertEqual(o["tikwm"], [])

    def test_t5_call(self):
        i = PAGE.index("function call(path,url,opt){")
        body = PAGE[i:i + 2600]
        self.assertIn("var pf=(path==='/base'&&opt&&opt.kit)?pfStart(url):'';", body)
        self.assertIn("if(!pf&&path==='/base'&&opt&&opt.kit) pf=ttStart(url);", body)
        self.assertIn("(pf?'&pf='+pf:'')", body)


if __name__ == "__main__":
    unittest.main(verbosity=1)
