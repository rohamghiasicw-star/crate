"""META KEYS FROM THE SERVER (Mon 14 Dec 2026). The 1.1 apps read the Meta App ID and Client Token from GET /cfg/meta
at launch, so Meta measurement switches on with a server change and no app update (the Meta developer app did not
exist yet when 1.1 shipped).

  CRATE_META_APP_ID        the Meta app's numeric App ID
  CRATE_META_CLIENT_TOKEN  its Client Token (Meta app dashboard > Settings > Advanced > Security), hex

Both set and well formed: {"appId": ..., "clientToken": ...}. Anything else: {} and the apps never start the SDK.
Both values ship inside every app that uses them (Meta's own model: they sit in Info.plist / the manifest), so serving
them is not a leak; the app secret is never here. Read-only, nothing kept, no request data used. stdlib only.
"""
import os
import re

CFG = {}


def reload(env=None):
    global CFG
    env = os.environ if env is None else env
    app_id = (env.get("CRATE_META_APP_ID") or "").strip()
    token = (env.get("CRATE_META_CLIENT_TOKEN") or "").strip()
    if re.fullmatch(r"[0-9]{5,20}", app_id) and re.fullmatch(r"[0-9a-fA-F]{16,64}", token):
        CFG = {"appId": app_id, "clientToken": token}
    else:
        CFG = {}
    return CFG


def answer():
    """The /cfg/meta body: both keys, or {}."""
    return dict(CFG)


reload()
