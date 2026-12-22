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
"""
import os

MODE = "0"
FREE_DEFAULT = 3
FREE = FREE_DEFAULT
ONB_PW = True


def reload(env=None):
    global MODE, FREE, ONB_PW
    env = os.environ if env is None else env
    m = (env.get("CRATE_ONB_TRYIT") or "0").strip().lower()
    MODE = m if m in ("0", "owners", "1", "all") else "0"
    FREE = free_from(env.get("CRATE_FREE_SCANS"))
    ONB_PW = (env.get("CRATE_ONB_PAYWALL") or "1").strip().lower() not in ("0", "off")
    return MODE


def free_from(raw):
    """CRATE_FREE_SCANS as a number: a whole number 1 to 50, else the default (3)."""
    try:
        n = int(str(raw).strip())
    except (TypeError, ValueError):
        return FREE_DEFAULT
    return n if 1 <= n <= 50 else FREE_DEFAULT


def free_scans():
    return FREE


def flags(owner):
    """The /onb/flags answer for a request from `owner` (owners.who: a name or None)."""
    on = MODE in ("1", "all") or (MODE == "owners" and bool(owner))
    return {"tryit": bool(on), "free_scans": FREE, "onb_pw": ONB_PW}


reload()
