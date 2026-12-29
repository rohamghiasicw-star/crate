"""PAYWALL D 1226, for the tests: an example of our own (plain generated colours, nobody's reel), so they run where onb_ex/ is missing.
  folder()      a CRATE_ONB_EX_DIR: three practice reels (examples.json), pwd.json and the files it names
  PAYWALL_D=1   in the environment: the older paywall tests (add(flags)) run on the new look. Without it they check today's."""
import atexit, base64, copy, json, os, shutil, struct, sys, tempfile, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_promise_ledger as LG
ON = os.environ.get("PAYWALL_D", "0") not in ("", "0")
MADE = []


@atexit.register
def clean():
    """the folders made here go when the test ends"""
    while MADE: shutil.rmtree(MADE.pop(), ignore_errors=True)


def png(w, h, rgb):
    """a w x h picture in one colour"""
    c = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + c(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + c(b"IDAT", zlib.compress((b"\0" + bytes(rgb) * w) * h, 9)) + c(b"IEND", b"")


def data(w, h, rgb): return "data:image/png;base64," + base64.b64encode(png(w, h, rgb)).decode()


# 2.3 s of 90x160, no sound: red to 0.8 s, green to 1.7 s, blue to the end
CLIP = base64.b64decode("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")
EX = {"id": "TestReelA11", "who": "@example.reel", "edit": "Example Edit (Slowed)", "by": "exampler", "src": "SoundCloud", "img": data(540, 960, (60, 90, 70)),
      "art": data(500, 500, (150, 90, 60)), "clip": "/onb/ex/pwd-TestReelA11.mp4", "from": 0.84, "to": 1.5, "y": "84%"}
REELS = {"TestReelB22": {"img": "/onb/ex/pwd-TestReelB22.jpg", "clip": "/onb/ex/pwd-TestReelB22.mp4", "from": 0.84, "to": 1.5, "y": "71%"},
         "TestReelC33": {"img": "/onb/ex/pwd-TestReelC33.jpg", "clip": "/onb/ex/pwd-TestReelC33.mp4", "from": 0.84, "to": 1.5, "y": "18%"}}
ROWS = [("TestReelA11", "@example.reel", "Example Edit (Slowed)", "exampler", 0.2), ("TestReelB22", "@practice.two", "Practice Song x Two (Slowed)", "two-uploader", 0.2),
        ("TestReelC33", "@practice.three", "Loose -Dash song, that ends on one -", "three-uploader", 2.6)]   # the third isn't "exact" by the card's own rule, like two of the real three


def examples():
    out = []
    for i, (code, who, edit, by, slope) in enumerate(ROWS):
        r = LG.crowned(80 + i); url = "https://soundcloud.com/%s/%s" % (by, code.lower())
        r["exact"] = dict(r["exact"], title=edit, uploader=by, url=url, slope=slope, art="https://i1.sndcdn.com/artworks-%s-t200x200.jpg" % code)
        r.update(url="https://www.instagram.com/reel/%s/" % code, platform="instagram", base_song="Practice Song %d" % i, handle=who[1:], candidates=[dict(r["exact"])],
                 closest={"kind": "crown", "url": url, "title": edit}, version_card={"step": 1, "kind": "none", "q": "x", "search": {}, "searched": True})
        img = data(240, 426, (40 + 30 * i, 60, 90)); r["thumb"] = img        # in there twice, as in the real file
        out.append({"img": img, "who": who, "res": r, "clip": "/onb/ex/%s.mp4" % code, "likes": 1200, "comments": 12})
    return out


def folder(pwd=True):
    d = tempfile.mkdtemp(prefix="pwd1226-"); MADE.append(d)
    with open(os.path.join(d, "examples.json"), "w") as f: json.dump(examples(), f)
    for code in ("TestReelA11", "TestReelB22", "TestReelC33"):
        with open(os.path.join(d, "pwd-%s.mp4" % code), "wb") as f: f.write(CLIP)
        with open(os.path.join(d, "pwd-%s.jpg" % code), "wb") as f: f.write(png(540, 960, (90, 60, 120)))
    if pwd:
        with open(os.path.join(d, "pwd.json"), "w") as f: json.dump({"ex": EX, "reels": REELS}, f)
    return d


REEL, COVER = "https://scontent.cdninstagram.com/v/t51/find.jpg", "https://i1.sndcdn.com/artworks-find-t200x200.jpg"


def pic(url):
    """the pictures a find shows on the new look, for the older tests' routes (None: not one of them, or the new look is off)"""
    return png(300, 300, (80, 60, 90)) if ON and ("cdninstagram.com" in url or "sndcdn.com" in url) else None


def add(flags, on=True):
    """the server's answer with the new look on, when PAYWALL_D=1 (else the answer as it came)"""
    return dict(flags, paywall_d=on, pwd_ex={"v": "test1", "ex": copy.deepcopy(EX)}) if ON else flags
