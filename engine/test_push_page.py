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
  ASK EARLY (CRATE_PUSH_ASK_EARLY, /health push.ask_early; Roham approved Fri 18 Dec 2026):
  E1  flag off (no ask_early, or anything but true), an old build, Android without FCM: the trigger
      sends nothing at all, not even the status read
  E2  never decided: status, then ONE arm {ask:true, leave:false}, remembered per phone; the next
      hunt reads the status and arms nothing
  E3  allowed (authorized / provisional / ephemeral): {ask:false, leave:false} on every hunt, no storage
  E4  denied: the status read only
  E5  hidden at the trigger, the answer already in hand (HG_GOT), the hunt over before the beat, a
      second trigger on the same hunt: nothing more
  E6  armed early, the user leaves: no second arm, and the end while away forgets nothing; armed
      early and the end seen here: /push/forget
  E7  Apple's prompt answered after the hunt ended on screen: the arm is taken back; ended and still
      away: kept
  E8  the leave button after an early arm still asks to arm WITH the prompt and leave, same words
  E9  a status read that fails, or no localStorage: never a prompt (allowed still arms silently)
  E10 the trigger sits right after the song card's reveal in onBase, and nowhere else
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
var ARM={ok:true}, STATUS='notDetermined', STATUS_ERR=false, ARM_DELAY=0, HG_GOT=false;
var LS={}, LS_THROW=false;
var localStorage={getItem:function(k){if(LS_THROW) throw new Error('denied'); return k in LS?LS[k]:null;},
  setItem:function(k,v){if(LS_THROW) throw new Error('denied'); LS[k]=String(v);}};
function native(platform,ver){
  window.ADDIFY_NATIVE={platform:platform||'ios',push:ver===undefined?1:ver};
  window.webkit={messageHandlers:{addifyPush:{postMessage:function(m){out.asked.push(m);
    if(m.type==='pending') return Promise.resolve(JSON.stringify({pn:'n'+'ab'.repeat(16),url:'https://www.tiktok.com/@a/video/123'}));
    if(m.type==='status') return STATUS_ERR?Promise.reject(new Error('bad message')):Promise.resolve(STATUS);   // a plain string, as both apps reply
    if(ARM_DELAY) return new Promise(function(r){setTimeout(function(){r(JSON.stringify(ARM));},ARM_DELAY);});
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
// ---- ASK EARLY
PUSH_EARLY_MS=10;
var EI={push:{on:true,apns:true,fcm:true,after_s:99,ask_early:true}};
function arms(){return out.asked.filter(function(m){return m.type==='arm';});}
function forgetPNs(){return out.fetches.filter(function(f){return /\/push\/forget$/.test(f.u);}).map(function(f){return f.body.pn;});}
if(step==='early_off'){native('ios'); HUNT_ON=true;
  [{on:true,apns:true,after_s:99},{on:true,apns:true,after_s:99,ask_early:false},
   {on:true,apns:true,after_s:99,ask_early:1},{on:true,apns:true,after_s:99,ask_early:'true'}].forEach(function(p){
    engineInfo={push:p}; out.ids.push(pushHuntStart(R)); pushEarly(); });
  native('ios',0); engineInfo=EI; out.ids.push(pushHuntStart(R)); pushEarly();
  native('android'); engineInfo={push:{on:true,apns:true,fcm:false,ask_early:true}}; out.ids.push(pushHuntStart(R)); pushEarly();
  later(function(){ out.ls=LS; },60);}
if(step==='early_new'){native('ios'); engineInfo=EI; HUNT_ON=true; STATUS='notDetermined';
  out.ids.push(pushHuntStart(R)); pushEarly();
  later(function(){ out.armed1=PUSHQ.armed; out.ls1=JSON.parse(JSON.stringify(LS));
    pushHuntEnd(); out.forgets1=forgetPNs();
    out.ids.push(pushHuntStart(R)); pushEarly();
    later(function(){ out.armed2=PUSHQ.armed; },60); },60);}
if(step==='early_allowed'){native('ios'); engineInfo=EI; HUNT_ON=true; out.armedN=[];
  var sts=['authorized','provisional','ephemeral'], i=0;
  (function next(){ if(i>=sts.length){ out.ls=LS; return; } STATUS=sts[i++]; out.ids.push(pushHuntStart(R)); pushEarly();
    later(function(){ out.armedN.push(PUSHQ.armed); next(); },40); })();}
if(step==='early_denied'){native('ios'); engineInfo=EI; HUNT_ON=true; STATUS='denied';
  pushHuntStart(R); pushEarly(); later(function(){ out.armed=PUSHQ.armed; out.ls=LS; },60);}
if(step==='early_skip'){native('ios'); engineInfo=EI; HUNT_ON=true; STATUS='authorized';
  pushHuntStart(R); pushEarly(); document.hidden=true;                 // away when the card shows
  later(function(){ document.hidden=false; out.a1=out.asked.length;
    pushHuntStart(R); HG_GOT=true; pushEarly();                        // the answer is already here
    later(function(){ HG_GOT=false; out.a2=out.asked.length;
      pushHuntStart(R); pushEarly(); pushHuntEnd();                    // over before the beat
      later(function(){ out.a3=out.asked.length;
        pushHuntStart(R); pushEarly(); pushEarly();                    // twice on one hunt
        later(function(){ out.a4=out.asked.map(function(m){return m.type;}); },40); },40); },40); },40);}
if(step==='early_left'){native('ios'); engineInfo=EI; HUNT_ON=true; STATUS='authorized';
  out.ids.push(pushHuntStart(R)); pushEarly();
  later(function(){ out.armed=PUSHQ.armed;
    document.hidden=true; fire('visibilitychange');                    // swiped away, already armed
    pushHuntEnd();                                                     // the end while away
    later(function(){ out.leftArms=arms().length; out.leftForgets=forgetPNs().length;
      document.hidden=false;
      out.ids.push(pushHuntStart(R)); pushEarly();
      later(function(){ pushHuntEnd(); out.seenForgets=forgetPNs(); },40); },40); },40);}
if(step==='early_late'){native('ios'); engineInfo=EI; HUNT_ON=true; STATUS='notDetermined'; ARM_DELAY=60;
  out.ids.push(pushHuntStart(R)); pushEarly();
  later(function(){ out.f0=forgetPNs().length; pushHuntEnd();            // the prompt is up, the hunt ends on screen
    later(function(){ out.f1=forgetPNs();
      LS={}; out.ids.push(pushHuntStart(R)); pushEarly();
      later(function(){ document.hidden=true; pushHuntEnd();             // ends while away, still away at the answer
        later(function(){ out.f2=forgetPNs(); },100); },30); },100); },30);}
if(step==='early_button'){native('ios'); engineInfo={push:{on:true,apns:true,after_s:0.02,ask_early:true}}; HUNT_ON=true; STATUS='authorized';
  out.ids.push(pushHuntStart(R)); pushEarly();
  later(function(){ out.armed=PUSHQ.armed; fire('click',btnEvent());
    later(function(){ out.said=lineNode&&lineNode.ptxt; },30); },50);}
if(step==='early_fail'){native('ios'); engineInfo=EI; HUNT_ON=true; STATUS_ERR=true;
  pushHuntStart(R); pushEarly();
  later(function(){ STATUS_ERR=false; LS_THROW=true; STATUS='notDetermined'; pushHuntStart(R); pushEarly();
    later(function(){ STATUS='authorized'; pushHuntStart(R); pushEarly();
      later(function(){ out.types=out.asked.map(function(m){return m.type+(m.type==='arm'?(m.ask?':ask':':quiet'):'');}); },40); },40); },40);}
setTimeout(function(){console.log(JSON.stringify(out)); process.exit(0);},600);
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

    # ---- ASK EARLY

    def test_e1_flag_off_old_build_android_no_fcm_send_nothing(self):
        o = run("early_off")
        self.assertEqual(o["asked"], [])                            # not even the status read
        self.assertEqual(o["fetches"], [])
        self.assertEqual(o["ls"], {})
        self.assertEqual(o["ids"][4:], ["", ""])                    # old build, Android without FCM

    def test_e2_never_decided_prompts_once_per_phone(self):
        o = run("early_new")
        self.assertEqual([m["type"] for m in o["asked"]], ["status", "arm", "status"])
        self.assertEqual(o["asked"][1], {"type": "arm", "pn": o["ids"][0], "url": R,
                                         "ask": True, "leave": False})
        self.assertEqual(o["ls1"], {"addify-push-asked": "1"})
        self.assertTrue(o["armed1"])
        self.assertEqual(o["forgets1"], [o["ids"][0]])              # the end seen here takes it back
        self.assertFalse(o["armed2"])                               # asked once: the next hunt arms nothing

    def test_e3_allowed_arms_quietly_every_hunt(self):
        o = run("early_allowed")
        a = [m for m in o["asked"] if m["type"] == "arm"]
        self.assertEqual(len(a), 3)
        self.assertEqual([(m["ask"], m["leave"]) for m in a], [(False, False)] * 3)
        self.assertEqual([m["pn"] for m in a], o["ids"])
        self.assertEqual(o["armedN"], [True, True, True])
        self.assertEqual(o["ls"], {})

    def test_e4_denied_does_nothing(self):
        o = run("early_denied")
        self.assertEqual([m["type"] for m in o["asked"]], ["status"])
        self.assertFalse(o["armed"])
        self.assertEqual(o["ls"], {})

    def test_e5_skips(self):
        o = run("early_skip")
        self.assertEqual((o["a1"], o["a2"], o["a3"]), (0, 0, 0))
        self.assertEqual(o["a4"], ["status", "arm"])

    def test_e6_left_keeps_it_seen_here_forgets(self):
        o = run("early_left")
        self.assertTrue(o["armed"])
        self.assertEqual((o["leftArms"], o["leftForgets"]), (1, 0))
        self.assertEqual(o["seenForgets"], [o["ids"][1]])

    def test_e7_prompt_answered_after_the_end(self):
        o = run("early_late")
        self.assertEqual(o["f0"], 0)
        self.assertEqual(o["f1"], [o["ids"][0]])                    # ended on screen: taken back
        self.assertEqual(o["f2"], [o["ids"][0]])                    # ended away, still away: kept
        a = [m for m in o["asked"] if m["type"] == "arm"]
        self.assertEqual([(m["ask"], m["leave"]) for m in a], [(True, False), (True, False)])

    def test_e8_leave_button_unchanged_after_an_early_arm(self):
        o = run("early_button")
        self.assertTrue(o["armed"])
        a = [m for m in o["asked"] if m["type"] == "arm"]
        self.assertEqual([(m["ask"], m["leave"]) for m in a], [(False, False), (True, True)])
        self.assertEqual(o["said"], "We’ll notify you when the exact edit is found.")

    def test_e9_failures_never_prompt(self):
        o = run("early_fail")
        self.assertEqual(o["types"], ["status", "status", "status", "arm:quiet"])

    def test_e10_trigger_right_after_the_card_reveal_only(self):
        calls = [m.start() for m in re.finditer(r"pushEarly\(\);", PAGE)]
        self.assertEqual(len(calls), 1)
        head = PAGE[calls[0] - 200:calls[0]]
        self.assertIn("say(EO_ON?'Original version':'Locking in the exact version'); hgShow();", head)
        # no new words on screen: the block's only strings are the storage key and the native messages
        a = PAGE.index("/* PUSH ASK EARLY")
        b = PAGE.index("function pushResult(pn){")
        code = re.sub(r"/\*.*?\*/", "", PAGE[a:b], flags=re.S)
        code = re.sub(r"//[^\n]*", "", code)
        self.assertEqual(sorted(set(re.findall(r"'([^']*)'", code))),
                         ["", "1", "addify-push-asked", "authorized", "ephemeral", "notDetermined",
                          "provisional", "status", "string"])


R = "https://www.instagram.com/reel/Dg5V6EoIgvx/"


if __name__ == "__main__":
    unittest.main(verbosity=1)
