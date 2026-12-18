#!/usr/bin/env python3
"""EARLY ORIGINAL, the page half (crate.html EO_ON / eoLine / huntTracker / onBase). Runs the page's
own code in node with stand-ins for the tracker's helpers: no browser, no engine, no network.

  P1  no early_original on /base (the engine's flag off, a weak clip, a demo): today's tracker,
      today's words, no version card set
  P2  early_original with its ladder card: EO_ON, the card is the original release, the tracker is
      one quiet line that still says the hunt is running, and the push line still follows it
  P3  a /base that already carries a version card keeps it; a card that is not "original" is
      never taken
  P4  the hunt's answer turns it off (finalize), and nothing else in the page reads EO_ON
Run: /usr/bin/python3 engine/test_earlyorig_page.py"""
import json
import os
import re
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = open(os.path.join(HERE, "crate.html"), encoding="utf-8").read()
NODE = shutil.which("node") or "/opt/homebrew/bin/node"


def tracker_block():
    a = PAGE.index("var HUNT_ON=false;")
    b = PAGE.index("/* VERDICT 2026-09-29", a)
    return PAGE[a:b]


def onbase_lines():
    a = PAGE.index("      // EARLY ORIGINAL: the engine already showed this is the plain recording")
    b = PAGE.index("say(EO_ON?'Original version':d.edits_pending?'Matching the edit':'Song found');", a)
    return PAGE[a:b] + "say(EO_ON?'Original version':d.edits_pending?'Matching the edit':'Song found');"


HARNESS = r"""
var out={};
var said=[];
function say(t){said.push(t);}
function esc(s){return String(s);}
function vcOf(d){var v=d&&d.version_card; return (v&&typeof v==='object'&&v.kind)?v:null;}
var wvH=null, hgShown=false, HT_OK='<i>ok</i>';
function wvAt(){return 40;} function pgClock(){return 0;} function rlText(v){return String(v);}
function wvSmHTML(){return '<span class="wv2"></span>';} function huntPctVT(t){return t+'%';}
var PUSHLINE='';
function pushLineHTML(){return PUSHLINE;}
@@TRACKER@@
function onBase(d){
@@ONBASE@@
  return d;}
var CARD={step:3,kind:'original',title:'Pocketful of Sunshine',artist:'Natasha Bedingfield',source:'apple',
  preview:'https://audio-ssl.itunes.apple.com/x.m4a'};
var base={result:'found',base_song:'Pocketful of Sunshine',edits_pending:true};
var step=process.argv[process.argv.length-1];
if(step==='p1'){
  var d=onBase(JSON.parse(JSON.stringify(base)));
  out.eo=EO_ON; out.card=d.version_card||null; out.said=said; out.track=huntTracker();
  var d2=onBase(Object.assign({},base,{early_original:{label:'Original version',card:CARD},demo:true}));
  out.demo=EO_ON;
  var d3=onBase(Object.assign({},base,{edits_pending:false,early_original:{label:'Original version',card:CARD}}));
  out.nohunt=EO_ON; out.said2=said.slice(1);}
if(step==='p2'){
  PUSHLINE='<div id="hleave">Go back to scrolling</div>';
  var d=onBase(Object.assign({},base,{early_original:{label:'Original version',checking:true,card:CARD}}));
  out.eo=EO_ON; out.card=d.version_card; out.said=said; out.track=huntTracker();}
if(step==='p3'){
  var own={step:2,kind:'title'};
  var d=onBase(Object.assign({},base,{version_card:own,early_original:{card:CARD}}));
  out.kept=d.version_card;
  var d2=onBase(Object.assign({},base,{early_original:{card:{step:4,kind:'none'}}}));
  out.none=d2.version_card||null; out.eo=EO_ON;
  var d3=onBase(Object.assign({},base,{early_original:{card:null}}));
  out.nocard=d3.version_card||null; out.eo3=EO_ON;}
console.log(JSON.stringify(out));
"""


def run(step):
    p = subprocess.run([NODE, "-e", HARNESS.replace("@@TRACKER@@", tracker_block()).replace("@@ONBASE@@", onbase_lines()), step],
                       capture_output=True, text=True, timeout=30)
    if p.returncode:
        raise AssertionError(p.stderr)
    return json.loads(p.stdout.strip().splitlines()[-1])


class EarlyOriginalPage(unittest.TestCase):
    def test_p1_without_the_block_nothing_changes(self):
        o = run("p1")
        self.assertFalse(o["eo"])
        self.assertIsNone(o["card"])
        self.assertEqual(o["said"][0], "Matching the edit")
        self.assertIn('class="htrack hdial', o["track"])           # today's three-step tracker
        self.assertIn("Matching the edit", o["track"])
        self.assertFalse(o["demo"])                                  # the Try-it replay never
        self.assertFalse(o["nohunt"])                                # no hunt parked, no early state
        self.assertEqual(o["said2"], ["Matching the edit", "Song found"])

    def test_p2_strong_evidence_shows_the_original_and_one_quiet_line(self):
        o = run("p2")
        self.assertTrue(o["eo"])
        self.assertEqual(o["card"]["kind"], "original")
        self.assertEqual(o["said"], ["Original version"])
        self.assertIn('class="htrack eoq"', o["track"])
        self.assertIn("Original version · still checking for an exact edit", o["track"])
        self.assertNotIn("hdial", o["track"])
        self.assertTrue(o["track"].endswith('<div id="hleave">Go back to scrolling</div>'))
        self.assertNotIn("—", o["track"])
        self.assertNotIn("–", o["track"])

    def test_p3_an_existing_card_is_kept_and_only_an_original_card_is_taken(self):
        o = run("p3")
        self.assertEqual(o["kept"], {"step": 2, "kind": "title"})
        self.assertIsNone(o["none"])
        self.assertTrue(o["eo"])                                     # still early, the page asks /versions
        self.assertIsNone(o["nocard"])
        self.assertTrue(o["eo3"])

    def test_p4_the_hunts_answer_ends_it_and_nothing_else_reads_it(self):
        fin = PAGE.index("var finalize=function(fd){")
        self.assertIn("EO_ON=false;", PAGE[fin:fin + 400])
        uses = [m.start() for m in re.finditer(r"\bEO_ON\b", PAGE)]
        lines = sorted({PAGE.count("\n", 0, u) + 1 for u in uses})
        # declaration, huntTracker, the onBase set + card + say, the scan-screen say, finalize,
        # renderResult's hunting shelf (the original release instead of the loading state)
        self.assertEqual(len(lines), 8, lines)
        self.assertIn("say(EO_ON?'Original version':'Locking in the exact version'); hgShow();", PAGE)
        self.assertIn("if(hunting&&EO_ON&&ncPlay(d)){ shelf=songShelf()+", PAGE)


if __name__ == "__main__":
    unittest.main(verbosity=1)
