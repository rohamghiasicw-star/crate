"""cpu8-1226: the switches measured on the 8 vCPU server. Everything off by default, and what each one does alone.
No network, no audio."""
import os, sys, threading, time, inspect
for k in ("CRATE_DEEP_SC", "CRATE_DEEP_SC_WAIT", "CRATE_W1_YT_BESIDE", "CRATE_ALONE_MAX", "CRATE_DL_WORKERS", "CRATE_SONG_SLOTS"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import crate_engine as E

n = [0, 0]


def ok(what, cond):
    n[0 if cond else 1] += 1
    if not cond:
        print("FAIL:", what)


ok("all off by default", (E.DEEP_SC, E.DEEP_SC_WAIT, E.W1_YT_BESIDE, E.ALONE_MAX, E.DL_WORKERS) == (0, 0.0, False, 1, 16))

# deep_rows: SoundCloud rows of the song, in the order given, nothing another lane or wave has
row = lambda i, **k: dict({"url": "https://soundcloud.com/a/%d" % i, "title": "Song %d slowed" % i, "source": "soundcloud", "duration": 150, "title_hits": 1}, **k)
pool = [row(0), row(1, source="youtube"), row(2, _done=True), row(3, duration=30.0), row(4, title_hits=0), row(5, recall_why="length"),
        row(6, fast_carry=True), row(7), row(8), row(9)]
got = E.deep_rows(pool, [pool[0]], {id(pool[8])}, 5)
ok("deep_rows leaves out waves, lanes, YouTube, snippets and other songs", got == [pool[7], pool[9]])
ok("deep_rows stops at n", E.deep_rows(pool, [], (), 1) == [pool[0]] and E.deep_rows(pool, [], (), 0) == [])


class Fut(object):
    def __init__(self):
        self.d = False

    def done(self):
        return self.d


class Lane(object):
    dead, held, at = False, None, None

    def __init__(self, jobs=()):
        self.jobs = list(jobs)

    def start(self, rows, why=None):
        self.at, self.rows, self.why = time.time(), rows, why


f = Fut(); a, b = Lane(), Lane([({}, f)])
t = threading.Thread(target=E.deep_go, args=(a, [1, 2], b)); t0 = time.time(); t.start(); time.sleep(1.6)
ok("deep rows wait for the recall lane", a.at is None)
f.d = True; t.join(3)
ok("and start when its rows are in", a.at is not None and a.rows == [1, 2] and a.why == "deep" and a.held >= 1.5)
c = Lane(); E.deep_go(c, [3], None)
ok("no recall lane: one second", c.at is not None and 0.9 <= c.held <= 1.6)

# a deep row joins only on proof of its own (ZSG9vnK8o: three weak ones un-proved a 0.980)
ok("a matched head joins", E.deep_proven({"fp": 0.833, "core": 1.0}))
ok("a weak head does not", not E.deep_proven({"fp": 0.535, "core": 0.567}) and not E.deep_proven({"fp": 0.72, "core": 1.0}) and not E.deep_proven({"fp": 0.8, "core": 0.9}))
sec = lambda adopt, fp: {"fp": 0.53, "core": 0.4, "_seek": {"sec": {"adopt": adopt, "v": {"fp": fp, "core": 1.0}}}}
ok("an adopted section at the bar joins", E.deep_proven(sec(True, 0.86)))
ok("a section below it, or not adopted, does not", not E.deep_proven(sec(True, 0.68)) and not E.deep_proven(sec(False, 0.9)) and not E.deep_proven({"_seek": {"sec": None}}))

# another scan is near only above ALONE_MAX
ok("one other scan is near by default", E.scans_near(lambda: 1) and not E.scans_near(lambda: 0))
E.ALONE_MAX = 3
ok("ALONE_MAX=3 lets two others by", not E.scans_near(lambda: 2) and E.scans_near(lambda: 3))
ok("a broken count is nobody", not E.scans_near(lambda: 1 / 0))
E._HUNTS[0], E.SLIDE_FAST_ALL = 2, True
ok("the fast whole-upload fetch runs beside one more hunt at ALONE_MAX=3", E._slide_how(False) == "all")
E.ALONE_MAX = 1
ok("and not at 1", E._slide_how(False) is None)
E._HUNTS[0] = 0

src = inspect.getsource(E._download_and_score)
ok("CRATE_DL_WORKERS reaches the armed batch", "min(DL_WORKERS, len(todo)))" in src and "min(16, len(todo))" not in src)
body = inspect.getsource(E._find_edit_body)
ok("the sixth YouTube row is listed for the parity strip", "_w1_yt_x = _w1_yt_b + _w1_yt_x" in body)
print("%d passed, %d failed" % tuple(n))
sys.exit(1 if n[1] else 0)
