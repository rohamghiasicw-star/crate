"""Offline test for the result card's "Open in" tap pings (wave 3, 2026-12-13): every Open in tile and
the hero's Apple Music line carry data-ev="open_<sc|yt|spotify|apple|other>", and one delegated click
listener sends that name to /ev (onbEv, fire-and-forget). Runs the page's own functions in node with a
stub document and fetch. run: /usr/bin/python3 test_open_ev.py"""
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
html = open(os.path.join(HERE, "crate.html"), encoding="utf-8").read()
node = shutil.which("node")
fails = []
if 'data-ev="\'+openEvName(l.kind)+\'"' not in html:
    fails.append("Open in tile has no data-ev")
if 'data-ev="open_apple"' not in html:
    fails.append("hero Apple Music line has no data-ev")
if node:
    fn = re.search(r"function onbEv\(e\)\{.*?\n", html).group(0)
    oe = re.search(r"function openEvName\(k\)\{[\s\S]*?\}\n", html).group(0)
    li = re.search(r"document\.addEventListener\('click',function\(e\)\{var a=e\.target[\s\S]*?\},true\);", html).group(0)
    js = """
var sent=[], L=null, ENGINE='https://x';
var fetch=function(u,o){sent.push([u,o&&o.keepalive]); return {catch:function(){}};};
var document={addEventListener:function(t,f,c){L=[t,f,c];}};
%s
%s
%s
function el(ev){return {closest:function(s){return ev===null?null:{getAttribute:function(){return ev;}};}};}
L[1]({target:el('open_sc')}); L[1]({target:el(null)}); L[1]({target:el('open_x y')}); L[1]({target:el('open_spotify')});
console.log(JSON.stringify({sent:sent, kinds:['soundcloud','youtube','spotify','apple','deezer'].map(openEvName), cap:L[2]}));
""" % (fn, oe, li)
    out = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout)
    if out["sent"] != [["https://x/ev?e=open_sc", True], ["https://x/ev?e=open_spotify", True]]:
        fails.append("pings %r" % out["sent"])
    if out["kinds"] != ["open_sc", "open_yt", "open_spotify", "open_apple", "open_other"]:
        fails.append("kinds %r" % out["kinds"])
    if out["cap"] is not True:
        fails.append("listener not on capture")
else:
    print("no node: static checks only")
print("FAIL " + "; ".join(fails) if fails else "OK")
sys.exit(1 if fails else 0)
