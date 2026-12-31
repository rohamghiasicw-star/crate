"""CRATE_KNOWN_LIB (acc-1230): the prints of proven uploads, asked about every clip. No network; one real ffmpeg/fpcalc pass on made-up sound."""
import json, os, re, subprocess, sys, tempfile, time
for k in [k for k in os.environ if k.startswith("CRATE_")]:
    os.environ.pop(k)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import knownlib as K

n = [0, 0]


def ok(what, cond):
    n[0 if cond else 1] += 1
    if not cond:
        print("FAIL:", what)


R = np.random.RandomState(7)
up = R.randint(0, 2 ** 32, 1800, dtype=np.uint64).astype(np.uint32)


def noisy(x, share):
    """`share` of the bits turned over"""
    b = (R.rand(len(x), 32) < share)
    return x ^ np.array([sum(1 << i for i in range(32) if r[i]) for r in b], dtype=np.uint64).astype(np.uint32)


s, o = K.slide(noisy(up[500:690], .1), up)
ok("the place in the upload, and how well it agrees", o == 500 and abs(s - .9) < .02)
s, o = K.slide(np.concatenate([R.randint(0, 2 ** 32, 40, dtype=np.uint64).astype(np.uint32), up[:150]]), up)
ok("a clip that starts before the upload does", o == -40 and s > .99)
s, o = K.slide(up[-150:].tolist() + [5] * 40, up) if False else K.slide(np.concatenate([up[-150:], up[:40] ^ 0xffff]), up)
ok("...or runs on past its end", o == len(up) - 150 and s > .99)
ok("another sound reads about a half", .45 < K.slide(R.randint(0, 2 ** 32, 190, dtype=np.uint64).astype(np.uint32), up)[0] < .62)
ok("an upload shorter than most of the clip can't match", K.slide(up[:190], up[:100]) == (0.0, 0) and K.slide(up[:190], up[:140])[0] > .99)

t = tempfile.mkdtemp()
A, B, TT = "https://soundcloud.com/a/right", "https://www.youtube.com/watch?v=abcdefghijk", "https://www.tiktok.com/@n/video/1"
other = R.randint(0, 2 ** 32, 900, dtype=np.uint64).astype(np.uint32)
json.dump([dict(url="r1", right_url=A, right_title="Right (slowed)"), dict(url="r2", right_url=A, right_title="Right (slowed)", song="Right", artist="Me", ear=True, at=9),
           dict(url="r3", right_url=TT, right_title="club", song="Heart", right_by="n", speed=1.193), dict(url="r4", right_url=B, right_title="other")], open(t + "/c.json", "w"))
json.dump({A + "|1.000": up.tolist(), TT + "|1.193": other.tolist(), B + "|1.000": [1] * 20, "https://soundcloud.com/x/gone|1.000": up.tolist()}, open(t + "/p.json", "w"))
ok("one row an upload and speed, none too short, none nobody proved", K.build(t + "/c.json", t + "/p.json", t + "/k.npz") == 2)
L = K.Lib(t + "/k.npz")
rows = L.poll()
ok("the named entry's words, never its ear or its place", {m["right_url"]: m for m, _k in rows}[A] == dict(right_title="Right (slowed)", song="Right", artist="Me", right_url=A, speed=1.0))

real, logs = K.fp_file, []
log = lambda st, secs, **k: logs.append(dict(k, st=st))


def ask(clip, rev=None, lib=L):
    K.fp_file = lambda path, secs=24, reverse=False: (rev if rev is not None else R.randint(0, 2 ** 32, len(clip), dtype=np.uint64).astype(np.uint32)) if reverse else clip
    try:
        return lib.find("clip.wav", "https://www.instagram.com/reel/x/", log)
    finally:
        K.fp_file = real


e = ask(noisy(up[500:690], .08))
ok("a hit looks like a correction", e and e["right_url"] == A and e["lib"] is True and e["song"] == "Right" and abs(e["at"] - 500 * K.DT) < .1 and e["url"].endswith("/x/")
   and "speed" not in e and "ear" not in e and logs[-1]["why"] == "hit")
e = ask(noisy(other[100:290], .1))
ok("a print at another speed says so", e and e["right_url"] == TT and e["speed"] == 1.193 and e["right_by"] == "n")
ok("0.78 is not enough", ask(noisy(up[500:690], .22)) is None and logs[-1]["why"] == "under the bar")
ok("nor a sound that agrees as well backwards", ask(noisy(up[500:690], .1), rev=noisy(up[500:690], .15)) is None and logs[-1]["why"] == "as close backwards")
ok("nor seven seconds of clip", ask(up[500:555]) is None and logs[-1]["why"] == "short")
K.fp_file = lambda *a, **k: 1 / 0
ok("never raises", L.find("x", "u", log) is None and logs[-1]["why"].startswith("error"))
K.fp_file = real
ok("no file: no answer", ask(up[500:690], lib=K.Lib(t + "/none.npz")) is None)
L.next = 0
open(t + "/k.npz", "wb").write(b"broken")
ok("a broken file keeps the last good one", len(L.poll()) == 2)
os.remove(t + "/k.npz")
L.next = 0
ok("a removed file empties it", L.poll() == [])

# the real tools: noise bursts, printed whole, and a piece of it found at its place, not backwards
w, c = t + "/u.wav", t + "/clip.wav"
subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "aevalsrc='0.4*sin(2*PI*t*(200+150*floor(mod(t*3.1,7))))*(0.3+0.7*mod(t*1.7,1))+0.3*sin(2*PI*t*(900+220*floor(mod(t*1.3,5))))':d=60:s=11025", w], check=True)
subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-ss", "20", "-t", "22", "-i", w, c], check=True)
words = K.fp_file(w, secs=100)
json.dump({A + "|1.000": words.tolist()}, open(t + "/p.json", "w"))
K.build(t + "/c.json", t + "/p.json", t + "/k2.npz")
t0 = time.time()
e = K.Lib(t + "/k2.npz").find(c, "u", log)
ok("ffmpeg and fpcalc agree with the build", e is not None and abs(e["at"] - 20) < 1.0 and e["lib_fp"] > .9)
ok("in well under two seconds", time.time() - t0 < 2.0)

src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "server.py"), encoding="utf-8").read()
ok("off by default", 'os.environ.get("CRATE_KNOWN_LIB") or "0"' in src)
os.environ["CRATE_DATA_DIR"] = t
import server as S
ok("the server has none with the switch off", S.KNOWN is None)
ok("a named reel keeps its own entry", re.search(r"_corr = _corr or f\.result", src) is not None)
print("test_known_lib: %d passed, %d failed" % tuple(n))
sys.exit(1 if n[1] else 0)
