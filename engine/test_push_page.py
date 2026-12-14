#!/usr/bin/env python3
"""PUSH, the page half (crate.html pushOK / pushHuntStart / the leave button / addifyPushOpen). Runs
the page's own PUSH block in node with stand-ins for the native handler, /health, fetch and the DOM:
no browser, no engine, no network.

  U1  no app handler, an old build, push off, or this platform's sender missing: no pn, no line
  U2  both on: a pn (n + 32 hex); the line shows only after push.after_s and only while hunting,
      with Roham's exact words
  U3  "Go back to scrolling": the app is asked to arm WITH the prompt and to leave; ok -> armed
      and the line says so; a hunt that then ends on screen takes it back (/push/forget)
  U4  leaving the app mid-hunt arms WITHOUT a prompt; coming back takes it back
  U5  a tapped notification: a bad id or a non-clip link is refused; a good one fetches
      /push/result and replays it (PUSH_OPEN + run(url, {reopen:true}))
  U6  the app's pending tap is drained once the page is up
Run: /usr/bin/python3 engine/test_push_page.py"""
import json, os, re, shutil, subprocess, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = open(os.path.join(HERE, "crate.html"), encoding="utf-8").read()
NODE = shutil.which("node") or "/opt/homebrew/bin/node"


def block():
    a = PAGE.index("var PUSHQ=null, PUSH_OPEN=null;")
    b = PAGE.index("/* END PUSH */")
    rid = re.search(r"function rid\(p\)\{.*?\.join\(''\);\}", PAGE, re.S).group(0)
    return rid + "\n" + PAGE[a:b]


HARNESS = r"""
var out={asked:[],fetches:[],ids:[],runs:[],lines:[]};
var ENGINE='https://addify.app';
global.crypto=require('crypto').webcrypto;
var window={}, engineInfo=null, HUNT_ON=false, HUNT=null, busy=false, curURL='', waveState='idle';
var listeners={};
var lineNode=null;
var document={hidden:false,
  addEventListener:function(t,f){(listeners[t]=listeners[t]||[]).push(f);},
  getElementById:function(id){return id==='hleave'?lineNode:(id==='result'?resultEl:null);}};
var resultEl={querySelector:function(sel){ if(sel==='#hleave') return lineNode; if(sel==='.htrack') return trackEl; return null; }};
var trackEl={parentNode:{insertBefore:function(n){lineNode=n;}},nextSibling:null};
function fakeNode(html){var n={html:html, ptxt:null, btn:true, remove:function(){lineNode=null;},
  querySelector:function(s){ if(s==='p') return {set textContent(t){n.ptxt=t;}}; if(s==='button') return n.btn?{remove:function(){n.btn=false;}}:null; return null;}};
  return n;}
document.createElement=function(){var w={set innerHTML(h){w.firstChild=h?fakeNode(h):null;},firstChild:null}; return w;};
function esc(s){return String(s);}
function parseLink(u){return /tiktok\.com|instagram\.com/.test(u)?{host:'x',url:u}:{};}
function run(u,o){out.runs.push({u:u,o:o,open:PUSH_OPEN}); PUSH_OPEN=null;}
var RES={result:'found',base_song:'Feel it',exact:{url:'https://soundcloud.com/x',title:'Feel it (Slowed)'}};
function fetch(u,o){out.fetches.push({u:u,body:o&&o.body?JSON.parse(o.body):null});
  if(/\/push\/result\?pn=n0{32}/.test(u)) return Promise.resolve({ok:false,json:function(){return Promise.resolve({});}});
  return Promise.resolve({ok:true,json:function(){return Promise.resolve(RES);}});}
var ARM={ok:true};
function native(platform,ver){
  window.ADDIFY_NATIVE={platform:platform||'ios',push:ver===undefined?1:ver};
  window.webkit={messageHandlers:{addifyPush:{postMessage:function(m){out.asked.push(m);
    if(m.type==='pending') return Promise.resolve(JSON.stringify({pn:'n'+'ab'.repeat(16),url:'https://www.tiktok.com/@a/video/123'}));
    return Promise.resolve(JSON.stringify(ARM));}}}};
}
function fire(t,e){(listeners[t]||[]).forEach(function(f){f(e||{});});}
function btnEvent(){return {target:{closest:function(s){return s==='#hleavebtn'?{setAttribute:function(){},removeAttribute:function(){}}:null;}}};}
%s
var R='https://www.instagram.com/reel/Dg5V6EoIgvx/';
var step=process.argv[process.argv.length-1];
function later(f,ms){setTimeout(f,ms||20);}
if(step==='none'){engineInfo={push:{on:true,apns:true,fcm:true}}; out.ids.push(pushHuntStart(R));
  native('ios',0); out.ids.push(pushHuntStart(R));
  native('ios'); engineInfo={push:{on:false,apns:true}}; out.ids.push(pushHuntStart(R));
  engineInfo={push:{on:true,apns:false,fcm:true}}; out.ids.push(pushHuntStart(R));
  native('android'); engineInfo={push:{on:true,apns:true,fcm:false}}; out.ids.push(pushHuntStart(R));
  engineInfo={phone_fetch:{on:true}}; out.ids.push(pushHuntStart(R));}
if(step==='show'){native('ios'); engineInfo={push:{on:true,apns:true,after_s:0.03}}; HUNT_ON=true;
  var pn=pushHuntStart(R); out.ids.push(pn);
  out.lines.push(pushLineHTML());
  later(function(){out.lines.push(pushLineHTML()); out.painted=!!lineNode;
    HUNT_ON=false; out.lines.push(pushLineHTML());},80);}
if(step==='leave'){native('ios'); engineInfo={push:{on:true,apns:true,after_s:0}}; HUNT_ON=true;
  var pn=pushHuntStart(R); out.ids.push(pn);
  later(function(){ fire('click',btnEvent());
    later(function(){ out.armed=PUSHQ&&PUSHQ.armed; out.said=lineNode&&lineNode.ptxt;
      pushHuntEnd(); later(function(){},5); },30); },20);}
if(step==='denied'){native('ios'); ARM={ok:false,why:'denied'}; engineInfo={push:{on:true,apns:true,after_s:0}}; HUNT_ON=true;
  pushHuntStart(R);
  later(function(){ fire('click',btnEvent()); later(function(){ out.armed=PUSHQ.armed; out.said=lineNode&&lineNode.ptxt; },30); },20);}
if(step==='background'){native('android'); engineInfo={push:{on:true,fcm:true,after_s:99}}; HUNT_ON=true;
  var pn=pushHuntStart(R); out.ids.push(pn);
  document.hidden=true; fire('visibilitychange');
  later(function(){ out.armedHidden=PUSHQ.armed; document.hidden=false; fire('visibilitychange');
    later(function(){ out.armedBack=PUSHQ.armed; },20); },20);}
if(step==='open'){native('ios');
  out.bad=[window.addifyPushOpen({pn:'nope',url:R}), window.addifyPushOpen({pn:'n'+'ab'.repeat(16),url:'https://evil.example/x'}), window.addifyPushOpen(null)];
  out.good=window.addifyPushOpen({pn:'n'+'ab'.repeat(16),url:R});
  later(function(){ out.gone=window.addifyPushOpen({pn:'n'+'0'.repeat(32),url:R}); },20);}
if(step==='pending'){native('ios'); pushPending();}
setTimeout(function(){console.log(JSON.stringify(out)); process.exit(0);},200);
"""


def run(step):
    p = subprocess.run([NODE, "-e", HARNESS % block(), step], capture_output=True, text=True, timeout=30)
    if p.returncode:
        raise AssertionError(p.stderr)
    return json.loads(p.stdout.strip().splitlines()[-1])


class PushPage(unittest.TestCase):
    def test_u1_nothing_without_both_sides(self):
        o = run("none")
        self.assertEqual(o["ids"], ["", "", "", "", "", ""])
        self.assertEqual(o["asked"], [])
        self.assertEqual(o["fetches"], [])

    def test_u2_line_after_the_wait_with_his_words(self):
        o = run("show")
        self.assertRegex(o["ids"][0], r"^n[a-f0-9]{32}$")
        self.assertEqual(o["lines"][0], "")                         # not before after_s
        self.assertIn("You can go back to scrolling, we’ll notify you when the exact edit is found",
                      o["lines"][1])
        self.assertIn(">Go back to scrolling</button>", o["lines"][1])
        self.assertTrue(o["painted"])
        self.assertEqual(o["lines"][2], "")                         # hunt over: no line
        self.assertNotIn("—", o["lines"][1])

    def test_u3_leave_arms_with_prompt_and_end_on_screen_forgets(self):
        o = run("leave")
        arm = [m for m in o["asked"] if m["type"] == "arm"]
        self.assertEqual(len(arm), 1)
        self.assertEqual((arm[0]["ask"], arm[0]["leave"], arm[0]["url"], arm[0]["pn"]),
                         (True, True, "https://www.instagram.com/reel/Dg5V6EoIgvx/", o["ids"][0]))
        self.assertTrue(o["armed"])
        self.assertEqual(o["said"], "We’ll notify you when the exact edit is found.")
        fg = [f for f in o["fetches"] if f["u"].endswith("/push/forget")]
        self.assertEqual(len(fg), 1)
        self.assertEqual(fg[0]["body"], {"pn": o["ids"][0]})

    def test_u3b_denied_says_so(self):
        o = run("denied")
        self.assertFalse(o["armed"])
        self.assertEqual(o["said"], "Notifications are off for Addify. You can turn them on in Settings.")

    def test_u4_background_arms_without_prompt_and_return_forgets(self):
        o = run("background")
        arm = [m for m in o["asked"] if m["type"] == "arm"]
        self.assertEqual(len(arm), 1)
        self.assertEqual((arm[0]["ask"], arm[0]["leave"]), (False, False))
        self.assertTrue(o["armedHidden"])
        self.assertFalse(o["armedBack"])
        self.assertTrue(any(f["u"].endswith("/push/forget") for f in o["fetches"]))

    def test_u5_tapped_notification(self):
        o = run("open")
        self.assertEqual(o["bad"], [False, False, False])
        self.assertTrue(o["good"])
        self.assertTrue(o["gone"])
        self.assertTrue(any(re.search(r"/push/result\?pn=n(ab){16}$", f["u"]) for f in o["fetches"]))
        self.assertEqual(len(o["runs"]), 2)
        first, second = o["runs"]
        self.assertEqual(first["o"], {"reopen": True})
        self.assertEqual(first["open"]["res"]["exact"]["title"], "Feel it (Slowed)")
        self.assertIsNone(second["open"])                           # expired: a plain rescan of the link

    def test_u6_pending_tap_is_drained(self):
        o = run("pending")
        self.assertEqual([m["type"] for m in o["asked"]], ["pending"])
        self.assertEqual(len(o["runs"]), 1)
        self.assertEqual(o["runs"][0]["u"], "https://www.tiktok.com/@a/video/123")


if __name__ == "__main__":
    unittest.main(verbosity=1)
