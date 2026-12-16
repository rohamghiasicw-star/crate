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
"""
import os

MODE = "0"


def reload(env=None):
    global MODE
    env = os.environ if env is None else env
    m = (env.get("CRATE_ONB_TRYIT") or "0").strip().lower()
    MODE = m if m in ("0", "owners", "1", "all") else "0"
    return MODE


def flags(owner):
    """The /onb/flags answer for a request from `owner` (owners.who: a name or None)."""
    on = MODE in ("1", "all") or (MODE == "owners" and bool(owner))
    return {"tryit": bool(on)}


reload()
