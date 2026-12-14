"""ONBOARDING 1214 (Konnor, Sun 13 Dec: "easier to have a demo or something on on-boarding"; Roham: test it first).

Which onboarding the page shows. CRATE_ONB_TRYIT:
  unset / "0"  nobody gets the new flow (default; the page shows Konnor's v5 onboarding unchanged)
  "owners"     only a phone holding an owner cookie (owners.who: Roham, Konnor) gets it
  "1" / "all"  everyone gets it
The new flow: slide 2's "Try it on a reel" (a canned replay of one real scan, no engine request, no free scan), and
on iOS a pin step (share sheet: More, Edit, the green +, Done) as the last first-run screen. The page asks
GET /onb/flags once at boot; an older server answers 404 and the page keeps v5. stdlib only.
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
