"""ONBOARDING 1214 (Konnor, Sun 13 Dec: "easier to have a demo or something on on-boarding"; Roham: test it first).

Which onboarding the page shows. CRATE_ONB_TRYIT:
  unset / "0"  nobody gets the new flow (default; the page shows Konnor's v5 onboarding unchanged)
  "owners"     only a phone holding an owner cookie (owners.who: Roham, Konnor) gets it
  "1" / "all"  everyone gets it
The new flow (as of ONBFIX 1216): three slides, Welcome, "Share a reel to Addify" (Konnor's Every time + First time
only share-sheet rows, 15 Dec) and "Let's try it on a reel", which opens Instagram or TikTok so the person shares a
real reel (that is a real scan and counts like any other; the canned replay was dropped in 46eb560). "Start scanning"
and "Not now" land on Home; on iOS the pin card comes once, after the first real scan. The page asks GET /onb/flags
once at boot and opens a fresh install's onboarding after the answer (at most 1.5 s); an older server answers 404 and
the page keeps v5. stdlib only.

FREE SCANS 1219 (Konnor and Roham, Sat 19 Dec 2026: 4 free scans, the exact edit held back on the 4th; the number is a
server switch so it can change with no page rebuild). CRATE_FREE_SCANS (default 3, a whole number 1 to 50; anything
else is 3) rides on the same answer as `free_scans`. The page (crate.html, freeScansSet) takes it into FREE_SCANS, keeps
it for the next launch, and every count it shows or gates on follows it: the free-scan pill, the You tab's line, the
"N scans left" note, the paywall's gate and the edit lock on the last free scan. The friend's share page
(sharelink.py) prints the same number.

ONBOARDING PAYWALL OFF 1222 (Roham, Tue 22 Dec 2026: "they need to use the app before they buy"). CRATE_ONB_PAYWALL
rides on the same answer as `onb_pw`: unset or anything else = the paywall step shows in onboarding as before, "0" /
"off" = it never does, and "Try it on a reel" goes straight to the Instagram / TikTok slide.

ONBOARDING EXAMPLES 1222. CRATE_ONB_EXAMPLES: unset / "0" nobody, "owners" only an owner's phone, "1" / "all" everyone.
When on, the answer to a phone that asks for them (?ex=1: its onboarding is not done, or an owner replays it) carries
`examples` (examples.json: three reels Shazam misses, with the answers Addify gave them) and slide 1 shows them to tap.
A tap plays the reel's short clip (GET /onb/ex/<reel code>.mp4 with byte ranges, which an iPhone's video player needs)
and the person does the three share taps on it. examples.json and the clips live in CRATE_ONB_EX_DIR (default onb_ex/
next to this file) and are never committed: they are other people's reels and the repo is public. New reels = new files
in that folder and a restart, no page rebuild and no deploy.

SHORT ONBOARDING 1223 (Roham, Wed 23 Dec 2026: "too drawn out"). CRATE_ONB_SHORT: unset / "0" nobody, "owners" only an
owner's phone, "1" / "all" everyone. When on, the answer of a phone that has the new flow carries `short`: true (left out
otherwise, so the answer is unchanged while it is off). The page (crate.html, onbShort) then runs the example reels as the
whole first run on iPhone: an X on every screen, Addify under More as on a new phone, the answer opening Instagram or
TikTok, and those two buttons on Home until the first real scan. It needs CRATE_ONB_EXAMPLES; without the reels the
first run stays as it is.

TRIAL OFFER 1223 (Roham, Wed 23 Dec 2026). CRATE_TRIAL_OFFER: unset / "0" nobody, "owners" only an owner's phone (sent as
`trial_offer`: "owner", an uncounted preview that shows even with owner mode on), "1" / "all" everyone (`trial_offer`: true).
Left out of the answer while it is off. The page (crate.html, trialArm) then opens the approved paywall once per phone, after
its first finished answer, only when the App Store gives that Apple ID a free trial.

ONB TRIAL 1225. CRATE_ONB_TRIAL: unset / "0" nobody, "owners" an owner's Replay onboarding (`onb_trial`: "owner", uncounted), "1" /
"all" everyone (true), "skip" everyone, and after Skip or the X too (`onb_trial_skip`). Left out of the answer while it is off. The page
(crate.html, onbTrial) then shows the trial screen once in the short first run, in place of the offer after the first scan.

WAIT CARD 1223 (Roham, Wed 23 Dec 2026, Konnor's pick of the two designs). CRATE_WAIT_CARD: unset / "0" nobody, "owners" only
an owner's phone (`wait_card`: "owner"), "1" / "all" everyone (true). The song card shown while the exact edit is hunted then
flips through the covers of the uploads being checked, and the server lists those uploads on /progress (`looks`).

RESULT BANNER 1226 (from the look at Konnor's 44 clips: the app's own "Match found" banner sits on the song's name for 3 seconds just as
it lands). CRATE_RESULT_BANNER: "0" / "off" sends `banner`: false and the page asks for no banner while the answer is on the screen; the
banner still comes when the person is on another tab. Unset / anything else = as before, and the answer is unchanged.

PLAN ORDER 1226 (Roham, Sat 26 Dec 2026: "sure if yealry first converts better than go for it"). CRATE_PW_FIRST: "year" sends
`pw_first`: "year" and every paywall shows Yearly first and picked; unset / anything else = Monthly first, and the answer is unchanged.
"""
import json
import os
import re

MODE = "0"
FREE_DEFAULT = 3
FREE = FREE_DEFAULT
ONB_PW = True
EX_MODE = "0"
SHORT = "0"
TRIAL = "0"
WAIT = "0"
ONBT = "0"
FIRST = "month"
BANNER = True
EX = None
EX_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "onb_ex")
_EX_HERE = EX_DIR


def reload(env=None):
    global MODE, FREE, ONB_PW, EX_MODE, EX, EX_DIR, SHORT, TRIAL, WAIT, ONBT, FIRST, BANNER
    env = os.environ if env is None else env
    m = (env.get("CRATE_ONB_TRYIT") or "0").strip().lower()
    MODE = m if m in ("0", "owners", "1", "all") else "0"
    FREE = free_from(env.get("CRATE_FREE_SCANS"))
    ONB_PW = (env.get("CRATE_ONB_PAYWALL") or "1").strip().lower() not in ("0", "off")
    x = (env.get("CRATE_ONB_EXAMPLES") or "0").strip().lower()
    EX_MODE = x if x in ("owners", "1", "all") else "0"
    y = (env.get("CRATE_ONB_SHORT") or "0").strip().lower()
    SHORT = y if y in ("owners", "1", "all") else "0"
    FIRST = "year" if (env.get("CRATE_PW_FIRST") or "").strip().lower() in ("year", "yearly") else "month"
    BANNER = (env.get("CRATE_RESULT_BANNER") or "1").strip().lower() not in ("0", "off")
    z = (env.get("CRATE_TRIAL_OFFER") or "0").strip().lower()
    TRIAL = z if z in ("owners", "1", "all") else "0"
    w = (env.get("CRATE_WAIT_CARD") or "0").strip().lower()
    WAIT = w if w in ("owners", "1", "all") else "0"
    o = (env.get("CRATE_ONB_TRIAL") or "0").strip().lower()
    ONBT = o if o in ("owners", "1", "all", "skip") else "0"
    EX_DIR = (env.get("CRATE_ONB_EX_DIR") or "").strip() or _EX_HERE
    EX = examples_from() if EX_MODE != "0" else None
    return MODE


def examples_from(path=None):
    """The three example reels, or None when the file is missing or not three whole rows (slide 1 stays as it is)."""
    try:
        with open(path or os.path.join(EX_DIR, "examples.json"), encoding="utf-8") as f:
            rows = json.load(f)
        ok = isinstance(rows, list) and len(rows) == 3 and all(r["img"] and r["who"] and r["res"]["url"] and r["res"]["base_song"] for r in rows)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return rows if ok else None


def clip(path, rng=None):
    """GET /onb/ex/<reel code>.mp4: (status, headers, body). 404 while the switch is off or the clip isn't one of ours;
    `rng` is the Range header (206 with that part, 416 when it is past the end)."""
    m = re.fullmatch(r"/onb/ex/([A-Za-z0-9_-]{5,20})\.mp4", path or "")
    if not (EX and m and any(r.get("clip") == path for r in EX)):
        return 404, [], b""
    try:
        with open(os.path.join(EX_DIR, m.group(1) + ".mp4"), "rb") as f:
            b = f.read()
    except OSError:
        return 404, [], b""
    head = [("Content-Type", "video/mp4"), ("Accept-Ranges", "bytes"), ("Cache-Control", "public, max-age=86400")]
    r = re.fullmatch(r"bytes=(\d*)-(\d*)", (rng or "").strip())
    if not r or r.group(1) == r.group(2) == "":
        return 200, head, b
    n = len(b)
    if r.group(1) == "":
        lo, hi = max(0, n - int(r.group(2))), n - 1
    else:
        lo, hi = int(r.group(1)), min(n - 1, int(r.group(2)) if r.group(2) else n - 1)
    if lo > hi or lo >= n:
        return 416, [("Content-Range", "bytes */%d" % n)], b""
    return 206, head + [("Content-Range", "bytes %d-%d/%d" % (lo, hi, n))], b[lo:hi + 1]


def free_from(raw):
    """CRATE_FREE_SCANS as a number: a whole number 1 to 50, else the default (3)."""
    try:
        n = int(str(raw).strip())
    except (TypeError, ValueError):
        return FREE_DEFAULT
    return n if 1 <= n <= 50 else FREE_DEFAULT


def free_scans():
    return FREE


def flags(owner, ex=True):
    """The /onb/flags answer for a request from `owner` (owners.who: a name or None). `ex`: this phone asked for the examples."""
    on = MODE in ("1", "all") or (MODE == "owners" and bool(owner))
    out = {"tryit": bool(on), "free_scans": FREE, "onb_pw": ONB_PW}
    if ex and EX and on and (EX_MODE in ("1", "all") or bool(owner)):
        out["examples"] = EX
    if on and (SHORT in ("1", "all") or (SHORT == "owners" and bool(owner))):
        out["short"] = True
    if TRIAL in ("1", "all"):
        out["trial_offer"] = True
    elif TRIAL == "owners" and owner:
        out["trial_offer"] = "owner"
    if ONBT in ("1", "all", "skip"):
        out["onb_trial"] = True
    elif ONBT == "owners" and owner:
        out["onb_trial"] = "owner"
    if ONBT == "skip":
        out["onb_trial_skip"] = True
    if FIRST == "year":
        out["pw_first"] = "year"
    if not BANNER:
        out["banner"] = False
    if WAIT in ("1", "all"):
        out["wait_card"] = True
    elif WAIT == "owners" and owner:
        out["wait_card"] = "owner"
    return out


def wait_on():
    """The hunt lists the uploads it checks on /progress (only while some phone may show them)."""
    return WAIT != "0"


reload()
