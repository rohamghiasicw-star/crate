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

PAYWALL D 1226 (Roham, Sat 26 Dec 2026, of four designs: "D is the cleanest one"). CRATE_PAYWALL_D: unset / "0" nobody, "owners" only
an owner's phone (`paywall_d`: "owner"), "1" / "all" everyone (true). Left out of the answer while it is off. The page (crate.html,
pwdPick) then draws the full-screen paywall as one real reel beside the exact edit it turned into. `pwd_ex` carries the example it
falls back to, pictures and all, so the screen never waits for one; without a whole pwd.json (CRATE_ONB_EX_DIR, never committed)
both stay out and the paywall looks as before. {"ex":{id,who,edit,by,src,img,art,clip,from,to,y},"reels":{"<reel code>":{img,clip,from,
to,y}}}: img and art of `ex` are data: pictures, the rest are files beside it, served as /onb/ex/<name>; `reels` (the practice
reels' sharp stills and short clips) goes only to a phone that asked for the reels. The phone keeps the example and says which one
it holds (?pwd=<v>), so it is sent once.

RESULT BANNER 1226 (from the look at Konnor's 44 clips: the app's own "Match found" banner sits on the song's name for 3 seconds just as
it lands). CRATE_RESULT_BANNER: "0" / "off" sends `banner`: false and the page asks for no banner while the answer is on the screen; the
banner still comes when the person is on another tab. Unset / anything else = as before, and the answer is unchanged.

PLAN ORDER 1226 (Roham, Sat 26 Dec 2026: "sure if yealry first converts better than go for it"). CRATE_PW_FIRST: "year" sends
`pw_first`: "year" and every paywall shows Yearly first and picked; unset / anything else = Monthly first, and the answer is unchanged.
The phone keeps a "year" until an answer comes without it, for the paywall that opens before a launch's answer is in.

TRIAL FIRST 1229 (Konnor's ask, agreed with Roham, Mon 28 Dec 2026: new people start the 3 day trial to scan). CRATE_TRIAL_FIRST: unset / "off" /
"0" nobody, "owners" only an owner's phone (`trial_first`: "owner", a preview from Replay onboarding and Show paywall, never counted), "all" / "1"
everyone (true) whose app is new enough: CRATE_TRIAL_FIRST_MIN, the lowest version ("1.2" unless it says otherwise), read from the "Addify/1.2" at the
end of the app's user agent. The 1.1 app's store text promises 3 free scans, so 1.1 keeps them, and the switch can be on while Apple reviews 1.2. An owner's
phone under it gets the preview. Who is new is the phone's call (crate.html, tfJudge); anyone it isn't sure about keeps the free scans. `trial_btn`
carries the button's words, CRATE_TRIAL_BTN (up to 28 characters, default "Start free trial"). Words with a number in them are turned down: "Try for
$0.00" would make the zero the price that stands out, and Apple wants that to be the amount billed. While it's on for a phone the server also puts
ADDIFY_TF in the page itself (server.py _send_page), so a phone can wait for this answer before its first scan, and /free says whether its network has a
record (`seen`). Off: every one of those is what it was, byte for byte.

NEW YEAR OFFER 1229 (Konnor, Mon 28 Dec 2026: 70% off pop up). CRATE_NY_OFFER: unset / "off" / "0" nobody, "owners" only an owner's phone, "all" / "1"
everyone. It needs all of: CRATE_NY_START and CRATE_NY_END (ISO times with their zone, "2026-12-30T12:00-05:00", read against this server's clock at
every ask) and ny.json in CRATE_ONB_EX_DIR (never committed: the repo is public):
  {"code": "<the custom code>", "trial": true, "prices": [{"c": "US", "cur": "USD", "year": 24.99, "first": 7.49}, ...]}
`code` is Apple's custom offer code on the yearly plan ("link" instead takes Apple's own example link). `trial` says whether the offer was made with
"also redeem the introductory offer" on. `prices` is the offer's price list, a row per country. Then /onb/flags carries `ny_offer` (true or "owner")
inside the window, and the page asks GET /onb/ny?p=<the store's yearly price>&a=<it as a number> right before it shows: ny() answers with the first
year's price and the link, or {"ok": false} when the switch is off, the clock is outside the window, no row fits that price, two countries write the
price the same way with different offers, or it is under 70% off. Anything missing or not whole = off.

NEW YEAR SALE 1230 (Konnor's confirmed pictures, Wed 30 Dec 2026). CRATE_NY_PW_END (an ISO time with its zone): until then /onb/flags also carries `ny_pw`, and
every paywall is the 70% off one, with a card for it on Home; /onb/ny then adds `ends` (that time's last day, "January 2" and "Jan 2") and `left`, the seconds
to go. Unset or not a time with a zone = off. CRATE_NY_BELOW ("1.2"): the whole offer is only for apps older than that version, owners' phones aside.

SALE IN THE APP 1231 (Konnor, Wed 30 Dec 2026: "See how Linemate's just pops up at bottom of screen"). CRATE_NY_DIRECT: unset / "off" nobody, "owners" an owner's phone,
"all" / "1" everyone: /onb/ny then adds `direct`, and Claim opens Apple's own payment sheet over the app instead of the redeem page. It needs the first year's price to be
the yearly plan's INTRODUCTORY OFFER in the App Store (pay up front, in place of the free trial), and the page checks that on each phone (crate.html, nyDirect): a phone
where it isn't so keeps the redeem page.

KONNOR 1230 (his texts of Tue 29 Dec 2026). CRATE_PAYWALL_K: unset / "off" = nobody, "reg" (his screen for after the sale), "one", "days", "phones", "cards", "mix" or "split" (half the phones days, half phones), with "-white" for the
white ground, and "owners:" in front ("owners:days") for an owner's phone only. Sent as `paywall_k`; it rides on CRATE_PAYWALL_D, whose example it shows.
CRATE_SCAN_ROW: unset / "off", "wave", "bar", "sound" or "count", with "owners:" in front the same way. Sent as `scan_row`: the row under the song while
the edit is looked for. Anything else, or off: the answer is what it was.
"""
import datetime
import hashlib
import json
import os
import re
import time
import unicodedata

MODE = "0"
FREE_DEFAULT = 3
FREE = FREE_DEFAULT
ONB_PW = True
EX_MODE = "0"
SHORT = "0"
TRIAL = "0"
WAIT = "0"
ONBT = "0"
PWDM = "0"
FIRST = "month"
BANNER = True
TF = "0"
TF_MIN = (1, 2)
TF_WORDS = "Start free trial"
TF_BTN = TF_WORDS
NYM = "0"
NY = None
NYPW = None
NYPW_ENDS = None
NY_BELOW = None
NYD = "0"
PWK = ("", False)
ROW = ("", False)
EX = None
PWD = None
EX_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "onb_ex")
_EX_HERE = EX_DIR


def reload(env=None):
    global MODE, FREE, ONB_PW, EX_MODE, EX, EX_DIR, SHORT, TRIAL, WAIT, ONBT, PWDM, PWD, FIRST, BANNER, TF, TF_MIN, TF_BTN, NYM, NY, NYPW, NYPW_ENDS, NY_BELOW, NYD, PWK, ROW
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
    d = (env.get("CRATE_PAYWALL_D") or "0").strip().lower()
    PWDM = d if d in ("owners", "1", "all") else "0"
    EX_DIR = (env.get("CRATE_ONB_EX_DIR") or "").strip() or _EX_HERE
    EX = examples_from() if EX_MODE != "0" else None
    PWD = pwd_from() if PWDM != "0" else None
    t = (env.get("CRATE_TRIAL_FIRST") or "0").strip().lower()
    TF = t if t in ("owners", "1", "all") else "0"
    v = (env.get("CRATE_TRIAL_FIRST_MIN") or "").strip()
    TF_MIN = _ver(v) if re.fullmatch(r"\d{1,4}(\.\d{1,4}){0,3}", v) else (1, 2)
    b = (env.get("CRATE_TRIAL_BTN") or "").strip()
    TF_BTN = b if 0 < len(b) <= 28 and b.isprintable() and not any(c.isdigit() for c in b) else TF_WORDS
    n = (env.get("CRATE_NY_OFFER") or "0").strip().lower()
    NYM = n if n in ("owners", "1", "all") else "0"
    NY = ny_from(env.get("CRATE_NY_START"), env.get("CRATE_NY_END")) if NYM != "0" else None
    NYPW = _when(env.get("CRATE_NY_PW_END")) if NY else None      # NEW YEAR PAYWALL 1230: until then the offer is the paywall itself
    NYPW_ENDS = _day(env.get("CRATE_NY_PW_END")) if NYPW else None
    v = (env.get("CRATE_NY_BELOW") or "").strip()
    NY_BELOW = _ver(v) if re.fullmatch(r"\d{1,4}(\.\d{1,4}){0,3}", v) else None
    x = (env.get("CRATE_NY_DIRECT") or "0").strip().lower()
    NYD = x if x in ("owners", "1", "all") else "0"
    PWK = _pick(env.get("CRATE_PAYWALL_K"), r"(reg|one|days|phones|cards|mix|split)(-white)?")
    ROW = _pick(env.get("CRATE_SCAN_ROW"), r"wave|bar|sound|count")
    return MODE


def _pick(raw, names):
    """(value, owners only) of a switch written "x" or "owners:x"; ("", False) for anything it doesn't know."""
    m = re.fullmatch(r"(owners:)?(%s)" % names, (raw or "").strip().lower())
    return (m.group(2), bool(m.group(1))) if m else ("", False)


def _ver(s):
    """A version as numbers: 1.2 and 1.2.0 are the same, 1.10 is a later one."""
    v = [int(x) for x in s.split(".")]
    while v and not v[-1]:
        v.pop()
    return tuple(v)


def app_version(ua):
    """The iPhone app's version from its user agent ("... Mobile/15E148 Addify/1.2"), or None: a browser, the Android app ("Addify-Android/...")."""
    m = re.search(r"(?:^|\s)Addify(?:-iOS)?/(\d{1,4}(?:\.\d{1,4}){0,3})(?=\s|$)", str(ua or ""))
    return _ver(m.group(1)) if m else None


def trial_first(owner, ua=None):
    """TRIAL FIRST 1229 for a request from `owner` in the app that sent this user agent: "owner", True or False."""
    v = app_version(ua)
    if TF in ("1", "all") and v is not None and v >= TF_MIN:
        return True
    return "owner" if TF != "0" and owner else False


def free_promise():
    """May a page outside the app promise free scans? Not while new people start with the trial: a browser can't say which app they'll get."""
    return TF not in ("1", "all")


# how the App Store writes each currency's sign; any other one has to come with its own code in the price ("SAR 99.99")
SIGNS = {"USD": ("$", "US$"), "CAD": ("$", "CA$"), "AUD": ("$", "A$", "AU$"), "NZD": ("$", "NZ$"), "SGD": ("$", "S$", "SG$"), "HKD": ("$", "HK$"), "MXN": ("$", "MX$"),
         "TWD": ("$", "NT$"), "CLP": ("$",), "COP": ("$",), "BRL": ("R$",), "GBP": ("\u00a3",), "EUR": ("\u20ac",), "INR": ("\u20b9",), "JPY": ("\u00a5", "\uffe5", "JP\u00a5"), "CNY": ("\u00a5", "\uffe5", "CN\u00a5"),
         "KRW": ("\u20a9",), "TRY": ("\u20ba", "TL"), "ILS": ("\u20aa",), "PHP": ("\u20b1",), "VND": ("\u20ab", "\u0111"), "NGN": ("\u20a6",), "KZT": ("\u20b8",), "THB": ("\u0e3f",), "PLN": ("z\u0142",),
         "CZK": ("K\u010d",), "HUF": ("Ft",), "SEK": ("kr",), "NOK": ("kr",), "DKK": ("kr",), "ZAR": ("R",), "MYR": ("RM",), "IDR": ("Rp",), "PEN": ("S/",), "RON": ("lei",), "PKR": ("Rs",)}


def _when(raw):
    try:
        t = datetime.datetime.fromisoformat(re.sub(r"[zZ]$", "+00:00", str(raw or "").strip()))
    except ValueError:
        return None
    return t.timestamp() if t.tzinfo else None      # no zone, no guess


def _day(raw):
    """The last whole day of a time written with its zone, in that zone, long and short: ("January 2", "Jan 2")."""
    t = datetime.datetime.fromisoformat(re.sub(r"[zZ]$", "+00:00", str(raw).strip())) - datetime.timedelta(seconds=1)
    return [t.strftime("%B ") + str(t.day), t.strftime("%b ") + str(t.day)]


def ny_from(start, end):
    """The New Year offer (NEW YEAR OFFER 1229), or None when a time, the code or the price list is missing or not whole."""
    a, b = _when(start), _when(end)
    if not a or not b or b <= a:
        return None
    try:
        with open(os.path.join(EX_DIR, "ny.json"), encoding="utf-8") as f:
            d = json.load(f)
        link = d.get("link") or ("https://apps.apple.com/redeem?ctx=offercodes&id=6815190677&code=" + d["code"])
        rows = [(str(r["cur"]).upper(), float(r["year"]), float(r["first"])) for r in d["prices"]]
        ok = re.fullmatch(r"https://apps\.apple\.com/redeem\?[A-Za-z0-9=&_%-]+", link) and "id=6815190677" in link and re.search(r"[?&]code=[A-Za-z0-9]+(&|$)", link)
        ok = ok and rows and isinstance(d["trial"], bool) and all(re.fullmatch("[A-Z]{3}", c) and 0 < x < y for c, y, x in rows)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return {"from": a, "to": b, "link": link, "trial": d["trial"], "rows": rows} if ok else None


def ny_on(owner, now=None, ua=None):
    """The offer runs for this phone right now, by this server's clock: "owner", True or False. CRATE_NY_BELOW ("1.2"): only for apps older than that, so
    App Review sees the paywall its description talks about; an owner's phone has it either way."""
    if NY_BELOW and not owner and (app_version(ua) or (0,)) >= NY_BELOW:
        return False
    if not NY or not NY["from"] <= (time.time() if now is None else now) < NY["to"]:
        return False
    return True if NYM in ("1", "all") else "owner" if owner else False


def ny(owner, price, amount, now=None, ua=None):
    """GET /onb/ny: what the first year costs somebody whose App Store sells the yearly plan at `price` (its own words) = `amount`."""
    no = {"ok": False}
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return no
    if not ny_on(owner, now, ua) or not 0 < amount < 1e9:
        return no
    sign = "".join(c for c in str(price or "")[:40] if not c.isdigit() and unicodedata.category(c)[0] not in "ZC" and c not in ".,'\u2019\u066b\u066c")
    fit = {x for c, y, x in NY["rows"] if abs(y - amount) < 0.005 and (sign in SIGNS.get(c, ()) or sign.upper() == c or ("$" in SIGNS.get(c, ()) and sign == "$" + c[:2]))}   # "24,99 $US", "34,99 $ CA": a phone in French
    if len(fit) != 1 or min(fit) > 0.3 * amount + 1e-9:
        return no
    out = {"ok": True, "first": min(fit), "trial": NY["trial"], "link": NY["link"]}
    if NYD in ("1", "all") or (NYD == "owners" and owner):
        out["direct"] = True
    left = NYPW - (time.time() if now is None else now) if NYPW else 0
    if left > 0:
        out["ends"], out["left"] = NYPW_ENDS, int(left)
    return out


def examples_from(path=None):
    """The three example reels, or None when the file is missing or not three whole rows (slide 1 stays as it is)."""
    try:
        with open(path or os.path.join(EX_DIR, "examples.json"), encoding="utf-8") as f:
            rows = json.load(f)
        ok = isinstance(rows, list) and len(rows) == 3 and all(r["img"] and r["who"] and r["res"]["url"] and r["res"]["base_song"] for r in rows)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return rows if ok else None


def pwd_from():
    """The paywall's example and the practice reels' files (PAYWALL D 1226), or None when pwd.json is missing or not whole."""
    try:
        with open(os.path.join(EX_DIR, "pwd.json"), encoding="utf-8") as f:
            d = json.load(f)
        ex, reels = d["ex"], d.get("reels") or {}
        ok = all(isinstance(ex[k], str) and ex[k] for k in ("id", "who", "edit", "by", "src")) and all(ex[k].startswith("data:image/") for k in ("img", "art"))
        files = {r.get(k) for r in [{"clip": ex.get("clip")}] + list(reels.values()) for k in ("img", "clip")}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return {"v": hashlib.sha1(json.dumps(ex, sort_keys=True).encode()).hexdigest()[:10], "ex": ex, "reels": reels, "files": files} if ok else None


def clip(path, rng=None):
    """GET /onb/ex/<reel code>.mp4: (status, headers, body). 404 while the switch is off or the clip isn't one of ours;
    `rng` is the Range header (206 with that part, 416 when it is past the end). And the files pwd.json names, while its switch is on."""
    m = re.fullmatch(r"/onb/ex/([A-Za-z0-9_-]{5,20}\.(mp4|jpg))", path or "")
    if not (m and (any(r.get("clip") == path for r in EX or []) or (PWD and (path in PWD["files"] or (PWK[0] and re.fullmatch(r"/onb/ex/kx-(scan|find|home)\.jpg", path)))))):
        return 404, [], b""
    try:
        with open(os.path.join(EX_DIR, m.group(1)), "rb") as f:
            b = f.read()
    except OSError:
        return 404, [], b""
    head = [("Content-Type", "video/mp4" if m.group(2) == "mp4" else "image/jpeg"), ("Accept-Ranges", "bytes"), ("Cache-Control", "public, max-age=86400")]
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


def flags(owner, ex=True, have="", ua=None):
    """The /onb/flags answer for a request from `owner` (owners.who: a name or None). `ex`: this phone asked for the examples.
    `have`: the paywall example it already holds (PAYWALL D 1226)."""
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
    if PWD and (PWDM != "owners" or owner):
        out["paywall_d"] = "owner" if PWDM == "owners" else True
        out["pwd_ex"] = {"v": PWD["v"]}
        if have != PWD["v"]:
            out["pwd_ex"]["ex"] = PWD["ex"]
        if ex:
            out["pwd_ex"]["reels"] = PWD["reels"]
        if "examples" in out:   # each reel's small picture is in there twice (img, res.thumb): once is enough, the page puts it back (exSet)
            out["examples"] = [dict(r, res={k: v for k, v in r["res"].items() if k != "thumb" or v != r["img"]}) for r in EX]
    if PWK[0] and "paywall_d" in out and (owner or not PWK[1]):
        out["paywall_k"] = PWK[0]
    if ROW[0] and (owner or not ROW[1]):
        out["scan_row"] = ROW[0]
    if trial_first(owner, ua):
        out["trial_first"] = trial_first(owner, ua)
        out["trial_btn"] = TF_BTN
    if ny_on(owner, ua=ua):
        out["ny_offer"] = ny_on(owner, ua=ua)
        if NYPW and "paywall_k" in out and time.time() < NYPW:
            out["ny_pw"] = out["ny_offer"]
    return out


def wait_on():
    """The hunt lists the uploads it checks on /progress (only while some phone may show them)."""
    return WAIT != "0"


reload()
