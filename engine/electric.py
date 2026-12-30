"""ELECTRIC 1230 (Konnor, Wed 30 Dec 2026: "same exact sharpness of colour", "our app is gonna be sharper color looking"; Roham: "You want everything to look
like electric"). The page in the new icon's purples: every purple the page writes is swapped for its sharper one as it's served, and the main buttons get
Konnor's pill; the icon in the share steps and Home's mark are the new one. CRATE_ELECTRIC: unset / "off" / "0" nobody (the page is byte for byte what it was), "owners" an owner's phone, "all" / "1" everyone.
The new paywalls (.kx) carry these colours by themselves. stdlib only."""
import base64
import os
import re

MODE = "0"
# old purple -> electric. The icon runs #8558F5 to #481ED6, Konnor's button #4D32F8 to #2004DA (read off his picture, its lighting taken out)
HEX = {"#6B5FE0": "#5429F2", "#6C5CE7": "#5429F2", "#6A5CE6": "#5A2DF0", "#5A4ECB": "#4119D6", "#5245BE": "#3A14C4", "#5446D2": "#4119D6", "#5B4BE8": "#4B22EC",
       "#8C82F0": "#8F70FF", "#7566F0": "#7A52FF", "#8172FF": "#7A52FF", "#A294DC": "#A78BFF", "#7B6BFF": "#7448FF", "#7F77DD": "#6A3DFF",
       "#8A81EE": "#8558F5", "#6A5EDE": "#5A2DEB", "#5A4FD0": "#3F17D2", "#9A90F8": "#8B62FA", "#5144DA": "#4118D6", "#5B4DE0": "#4118D6", "#6355E0": "#4D26F0",
       "#4A2FB0": "#3A12B8", "#7B4BE0": "#6A34F0", "#9B5CF0": "#9A5CFF"}
RGB = {"107,95,224": "84,41,242", "140,130,240": "143,112,255", "90,78,203": "65,25,214", "112,98,235": "98,58,255", "110,95,235": "92,48,255", "125,112,242": "112,76,255",
       "132,120,242": "122,88,255", "143,132,245": "143,112,255"}
BTN = [(re.compile(r"--ob-a:\s*#6A5EDE;(\s*)--ob-b:\s*#7466EA", re.I), r"--ob-a:#4D32F8;\1--ob-b:#2004DA")]
CSS = """<style id="electric">
.obcta{border-radius:999px!important;font-weight:800!important}
.obcta:not(:disabled){box-shadow:0 8px 22px -4px rgba(61,24,240,.5)}
#s-home .form .pastebtn,#s-home .form .go{font-weight:750}
</style>"""
ICON = ICON_SVG = ""
try:                                     # the new icon as a picture and as a drawing, beside the page
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pages", "icon-electric.svg"), encoding="utf-8") as _f:
        ICON_SVG = _f.read().strip()
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "apple-touch-icon.png"), "rb") as _f:
        ICON = "data:image/png;base64," + base64.b64encode(_f.read()).decode()
except OSError:
    pass
_RE = re.compile("|".join(map(re.escape, HEX)) + r"|(?<![\d.])(?:" + "|".join(k.replace(",", r",\s?") for k in RGB) + r")(?![\d.])", re.I)
_LAST = (None, None)


def reload(env=None):
    global MODE
    m = ((os.environ if env is None else env).get("CRATE_ELECTRIC") or "0").strip().lower()
    MODE = m if m in ("owners", "1", "all") else "0"
    return MODE


def on(owner=None):
    return MODE in ("1", "all") or (MODE == "owners" and bool(owner))


def dress(b):
    """The page (bytes) in Electric. The last one is kept: the page is the same for everybody until it changes."""
    global _LAST
    k, v = _LAST
    if k == b:
        return v
    s = b.decode("utf-8")
    if ICON and ICON_SVG:
        s = re.sub(r"var APP_ICON='data:image/[^']+'", lambda m: "var APP_ICON='" + ICON + "'", s, count=1)      # the share steps' Addify
        s = re.sub(r"(function markGlyph\(\)\{return ')<svg.*?</svg>(';\})", lambda m: m[1] + ICON_SVG.replace("<svg ", '<svg width="26" height="26" ', 1).replace('id="g"', 'id="mg"').replace("url(#g)", "url(#mg)") + m[2], s, count=1)   # Home's mark
    for r, to in BTN:
        s = r.sub(to, s)
    s = _RE.sub(lambda m: HEX.get(m[0].upper()) or RGB[re.sub(r"\s", "", m[0])], s)
    # the real end of the head: the page's own notes write "</head>" too
    m = re.search(r"</head>\s*<body", s)
    v = (s[:m.start()] + CSS + s[m.start():] if m else s).encode("utf-8")
    _LAST = (b, v)
    return v


reload()
