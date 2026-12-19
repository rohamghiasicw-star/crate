"""Offline checks for CRATE_YTDLP_WORKER (ytworker-1218): the persistent yt-dlp worker pool.

Part A drives ytdl_pool.YtdlPool against a FAKE worker (a stub speaking the same JSON-lines
protocol, its behaviour picked by a marker in the request): reuse, the hunt cap's kill through
abort.procs, a cancel by abort.dead, a request past its deadline, a timeout, a crash, a worker
that says bye, the hard memory cap, a busy pool, a worker that cannot start, a worker that died
while idle. Every stopped worker must be gone (its process group too) and replaced.

Part B imports crate_engine with the flag on and checks the wiring:
  * dl_clip's SoundCloud yt-dlp fallback through the REAL worker (yt-dlp + ffmpeg, a local HTTP
    file, no internet) writes the same bytes as today's subprocess, and logs one `ytw` row;
  * a worker that cannot start falls back to today's subprocess with exactly one `ytw` row;
  * the hunt cap (_HuntBudget.abandon) stops a dl_clip running on a worker, and no fallback runs;
  * the YouTube cookie route (_dl_yt_ckf_go) hands the worker the same argv with this account's
    private copy (youtube.com rows only), removes the copy after, keeps the caps and verdicts,
    and carries route=worker on its yt_ck row. The cookie file is a synthetic fixture.

Run:  /usr/bin/python3 engine/test_ytworker.py      (exit 0 = all PASS)"""
import functools, hashlib, http.server, json, os, shutil, signal, subprocess, sys, tempfile
import threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
SCR = tempfile.mkdtemp(prefix="ytworker_test_")
os.environ.update({"CRATE_TIMING": os.path.join(SCR, "tlog.jsonl"), "PORT": "8989",
                   "CRATE_PERSIST_CACHE": "0", "ADDIFY_X_ALERT": "0",
                   "ADDIFY_CORRECTIONS": os.path.join(SCR, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(SCR, "fixqueue.jsonl"),
                   "CRATE_YTDLP_WORKER": "1", "CRATE_YTDLP_WORKER_WAIT": "5"})
os.environ.setdefault("CRATE_PHONE_PROBES", "0")
for k in ("CRATE_KILL_PGROUP", "CRATE_YT_COOKIES_FILE", "CRATE_YT_COOKIES_FILES"):
    os.environ.pop(k, None)
sys.path.insert(0, HERE)
import ytdl_pool as P          # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    # a zombie still answers kill(0); read its state
    try:
        out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout
        return (not out.strip()) or out.strip().startswith("Z")
    except Exception:
        return False


FAKE = os.path.join(SCR, "fake_worker.py")
with open(FAKE, "w") as f:
    f.write(r'''
import json, os, re, subprocess, sys, time, wave
out = os.fdopen(os.dup(1), "w", buffering=1)
mode = os.environ.get("FAKE_START", "")
if mode == "fail":
    out.write(json.dumps({"id": "fail", "err": "no yt_dlp"}) + "\n"); sys.exit(3)
if mode == "never":
    time.sleep(3600)
out.write(json.dumps({"id": "ready", "pid": os.getpid(), "ver": "fake"}) + "\n")
jobs = 0
for line in sys.stdin:
    req = json.loads(line); argv = req["argv"]; s = " ".join(argv); jobs += 1
    rc, err, bye = 0, "WARNING: fake warning\n", False
    if "CRASH" in s:
        os._exit(9)
    if "CHILD" in s:
        c = subprocess.Popen(["sleep", "60"])
        open(os.environ["FAKE_CHILD"], "w").write(str(c.pid))
        time.sleep(3600)
    if "HANG" in s:
        time.sleep(3600)
    m = re.search(r"SLEEP([0-9.]+)", s)
    if m:
        time.sleep(float(m.group(1)))
    if "BYE" in s:
        bye = True
    if "REFUSE" in s:
        rc, err = 1, "ERROR: [youtube] abc: Sign in to confirm you're not a bot. Use --cookies\n"
    if "--cookies" in argv and os.environ.get("FAKE_LOG"):
        ck = argv[argv.index("--cookies") + 1]
        rows = [l.split("\t")[0] for l in open(ck) if "\t" in l]
        with open(os.environ["FAKE_LOG"], "a") as g:
            g.write(json.dumps({"ck": ck, "doms": rows, "argv": argv}) + "\n")
    if "-o" in argv and rc == 0:
        dst = argv[argv.index("-o") + 1].replace(".%(ext)s", ".wav")
        w = wave.open(dst, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(b"\0\0" * 8000); w.close()
    out.write(json.dumps({"id": req["id"], "rc": rc, "err": err, "cpu": 0.01, "wall": 0.01,
                          "rss_kb": 50000, "jobs": jobs, "bye": bye}) + "\n")
    if bye:
        break
''')


class Abort(object):
    """What dl_clip's abort objects share: dead, lock, procs (and abandon() like _HuntBudget)."""

    def __init__(self):
        self.dead = False
        self.lock = threading.Lock()
        self.procs = set()

    def abandon(self):
        with self.lock:
            self.dead = True
            procs = list(self.procs)
        for p in procs:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except Exception:
                pass


LOG = []


def mk(size=2, wait=5.0, env=None, rss_fn=None, rss_mb=600):
    e = dict(os.environ)
    e.update(env or {})
    return P.YtdlPool([sys.executable, FAKE], size=size, wait=wait, env=e, rss_fn=rss_fn,
                      rss_mb=rss_mb, log=lambda ev, **k: LOG.append((ev, k)), spawn_timeout=10)


def later(s, fn):
    t = threading.Timer(s, fn)
    t.daemon = True
    t.start()
    return t


# ============================================================ PART A: pool lifecycle
pool = mk(size=2)
pool.warm()
r1 = pool.run(["ok"], 5)
r2 = pool.run(["ok"], 5)
check("A1 a request runs on a worker (rc 0, not a fallback)", r1.ok and not r1.fallback and r1.rc == 0, r1)
check("A1 the worker is reused (same pid, jobs 1 -> 2)",
      r1.pid == r2.pid and r1.jobs == 1 and r2.jobs == 2, (r1, r2))
check("A1 the reply carries the CLI's stderr text", "WARNING: fake warning" in r2.err, r2.err)

# A2: cancel by abort.dead (the request is polled every 0.25 s)
ab = Abort()
pid_before = r2.pid
later(0.6, lambda: setattr(ab, "dead", True))
t = time.time()
r = pool.run(["HANG"], 30, abort=ab)
el = time.time() - t
check("A2 abort.dead mid-request -> cancelled, not a fallback, within ~1 s",
      r.cancelled and not r.fallback and el < 1.5, (r, round(el, 2)))
time.sleep(0.2)
check("A2 the cancelled worker is killed", gone(r.pid), r.pid)
check("A2 abort.procs is empty again", not ab.procs, ab.procs)
r = pool.run(["ok"], 5)
check("A2 the next request runs on a live worker", r.ok, r)

# A3: the hunt cap's own kill through abort.procs (abandon kills the process group), child included
ab = Abort()
childf = os.path.join(SCR, "child.pid")
os.environ["FAKE_CHILD"] = childf
pool2 = mk(size=1, env={"FAKE_CHILD": childf})
pool2.warm()
later(0.8, ab.abandon)
t = time.time()
r = pool2.run(["CHILD"], 30, abort=ab)
el = time.time() - t
check("A3 the cap's abandon() stops a running request at once -> cancelled",
      r.cancelled and not r.fallback and el < 1.5, (r, round(el, 2)))
time.sleep(0.3)
cpid = int(open(childf).read()) if os.path.exists(childf) else None
check("A3 the worker AND its child process (ffmpeg's place) are gone",
      gone(r.pid) and cpid is not None and gone(cpid), (r.pid, cpid))
r = pool2.run(["ok"], 5)
check("A3 a fresh worker serves the next request", r.ok and r.pid != pid_before, r)
pool2.close()

# A4: an absolute deadline
t = time.time()
r = pool.run(["HANG"], 30, deadline=time.time() + 0.8)
el = time.time() - t
check("A4 a request past its deadline is stopped (timed_out, why=deadline)",
      r.timed_out and r.why == "deadline" and 0.6 < el < 1.5, (r, round(el, 2)))
time.sleep(0.2)
check("A4 its worker is recycled (killed)", gone(r.pid), r.pid)
before = pool.health()["recycled"]
r = pool.run(["ok"], 5, deadline=time.time() - 1)
check("A4 a request whose deadline already passed is never started, worker kept",
      r.cancelled and r.why == "deadline" and pool.health()["recycled"] == before,
      (r, pool.health()))

# A5: a plain timeout (a hung worker)
t = time.time()
r = pool.run(["HANG"], 0.7)
el = time.time() - t
check("A5 a hung request times out (timed_out, why=timeout) at its timeout",
      r.timed_out and r.why == "timeout" and 0.6 < el < 1.4, (r, round(el, 2)))
time.sleep(0.2)
check("A5 the hung worker is killed", gone(r.pid), r.pid)

# A6: dead before start
ab = Abort()
ab.dead = True
before = pool.health()["recycled"]
r = pool.run(["ok"], 5, abort=ab)
check("A6 abort already dead -> cancelled, nothing sent, no recycle",
      r.cancelled and pool.health()["recycled"] == before, (r, pool.health()))

# A7: a crash mid-request -> fallback, and a replacement serves the next one
r = pool.run(["CRASH"], 5)
check("A7 a worker crash mid-request asks for the fallback (why=crash)",
      r.fallback and r.why == "crash", r)
r2 = pool.run(["ok"], 5)
check("A7 the next request runs on a replacement worker", r2.ok and r2.pid != r.pid, (r, r2))

# A8: bye (the worker's own memory cap / job quota)
r = pool.run(["BYE"], 5)
time.sleep(0.3)
r2 = pool.run(["ok"], 5)
check("A8 a worker that says bye answers, exits, and is replaced",
      r.ok and gone(r.pid) and r2.ok and r2.pid != r.pid, (r, r2))

# A9: the hard memory cap on a running request
calls = []
pool3 = mk(size=1, rss_fn=lambda pid: (calls.append(pid), 10 ** 9)[1], rss_mb=200)
pool3.warm()
t = time.time()
r = pool3.run(["SLEEP5"], 30)
el = time.time() - t
check("A9 a request over the hard memory cap is killed (why=mem, failed, not a fallback)",
      r.why == "mem" and not r.ok and not r.fallback and el < 2.5 and calls, (r, round(el, 2)))
time.sleep(0.2)
check("A9 the over-memory worker is gone", gone(r.pid), r.pid)
pool3.close()

# A10: busy pool -> fallback after `wait`; a longer wait gets the worker
pool4 = mk(size=1)
pool4.warm()
time.sleep(1.0)
res = {}
th = threading.Thread(target=lambda: res.__setitem__("a", pool4.run(["SLEEP1.5"], 10)))
th.start()
time.sleep(0.2)
t = time.time()
rb = pool4.run(["ok"], 5, wait=5.0)
check("A10 every worker busy, none starting -> fallback why=busy at once (no queueing)",
      rb.fallback and rb.why == "busy" and time.time() - t < 0.3, (rb, round(time.time() - t, 2)))
rc = pool4.run(["ok"], 5, busy_wait=5.0)
th.join()
check("A10 a request given busy_wait gets the worker when it frees", rc.ok and res["a"].ok, (rc, res))
# a cold pool: requests wait (up to `wait`) for the workers being started, not fall back
pool4b = mk(size=2)
t = time.time()
rcold = pool4b.run(["ok"], 5, wait=10.0)
check("A10 on a cold pool a request waits for a starting worker instead of falling back",
      rcold.ok and rcold.waited > 0.01, (rcold, round(time.time() - t, 2)))
pool4b.close()
pool4.close()

# A11: a worker that cannot start -> spawn_failed fallback, then backoff
pool5 = mk(size=2, wait=3.0, env={"FAKE_START": "fail"})
t = time.time()
r = pool5.run(["ok"], 5)
el1 = time.time() - t
t = time.time()
r2 = pool5.run(["ok"], 5)
el2 = time.time() - t
check("A11 no worker can start -> fallback why=spawn_failed",
      r.fallback and r.why == "spawn_failed" and el1 < 3.5, (r, round(el1, 2)))
check("A11 during the backoff the next request falls back at once", r2.fallback and el2 < 0.3,
      (r2, round(el2, 2)))
check("A11 the failed start is logged", any(e == "worker_fail" for e, _k in LOG))
pool5.close()

# A12: a worker that died while idle is noticed and replaced
pool6 = mk(size=1)
pool6.warm()
time.sleep(1.0)
idle = pool6.pids()
os.kill(idle[0], signal.SIGKILL)
time.sleep(0.2)
r = pool6.run(["ok"], 5)
check("A12 a worker killed while idle is replaced on the next request",
      r.ok and r.pid != idle[0], (idle, r))
pool6.close()
pool.close()

# A13: a lane pool's worker runs at the lane's niceness (the real worker script, absolute --nice)
pool7 = P.YtdlPool([sys.executable, os.path.join(HERE, "ytdl_worker.py"), "--nice", "7"], size=1,
                   wait=10, log=lambda ev, **k: LOG.append((ev, k)), spawn_timeout=20)
pool7.warm()
for _ in range(100):
    if pool7.pids():
        break
    time.sleep(0.1)
pid7 = (pool7.pids() or [None])[0]
nice7 = subprocess.run(["ps", "-o", "nice=", "-p", str(pid7)], capture_output=True, text=True).stdout.strip() if pid7 else ""
check("A13 a worker started with --nice 7 runs at nice 7", nice7 == "7", (pid7, nice7))
pool7.close()

# ============================================================ PART B: engine wiring
import crate_engine as E       # noqa: E402

check("B0 the flag reads on", E.YTDLP_WORKER is True)
WWW = os.path.join(SCR, "www")
os.makedirs(WWW)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=440:d=40", "-f", "lavfi",
                "-i", "sine=f=660:d=40", "-filter_complex", "amix=inputs=2", "-c:a", "aac", "-b:a",
                "128k", "-movflags", "+faststart", os.path.join(WWW, "a.m4a")], check=True)


class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def copyfile(self, src, dst):
        try:
            super().copyfile(src, dst)
        except (BrokenPipeError, ConnectionResetError):
            pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=WWW))
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = "http://127.0.0.1:%d/a.m4a?u=soundcloud.com" % srv.server_address[1]
REAL_DIRECT = E._dl_direct


def direct_fails(*a, **k):
    raise RuntimeError("no progressive transcoding (stub)")


def rows(stage=None):
    out = []
    try:
        with open(os.environ["CRATE_TIMING"]) as f:
            for ln in f:
                d = json.loads(ln)
                if stage is None or d.get("stage") == stage:
                    out.append(d)
    except FileNotFoundError:
        pass
    return out


def md5(p):
    return hashlib.md5(open(p, "rb").read()).hexdigest()


E._dl_direct = direct_fails
try:
    # B1: the real worker, against today's subprocess
    E.YTDLP_WORKER = False
    d_sub = os.path.join(SCR, "b1_sub.wav")
    got_sub = E.dl_clip(URL, d_sub, seconds=20, timeout=15)
    E.YTDLP_WORKER = True
    E.ytw_warm()
    time.sleep(1.5)
    n0 = len(rows("ytw"))
    d_w = os.path.join(SCR, "b1_w.wav")
    got_w = E.dl_clip(URL, d_w, seconds=20, timeout=15)
    d_w2 = os.path.join(SCR, "b1_w2.wav")
    got_w2 = E.dl_clip(URL, d_w2, seconds=20, timeout=15)
    yr = rows("ytw")[n0:]
    check("B1 today's subprocess lands the wav (flag off)", got_sub == d_sub and os.path.exists(d_sub))
    check("B1 the worker lands the wav (flag on)", got_w == d_w and got_w2 == d_w2 and os.path.exists(d_w))
    check("B1 the worker's wav is byte-identical to the subprocess's",
          os.path.exists(d_w) and os.path.exists(d_sub) and md5(d_w) == md5(d_sub))
    check("B1 one ytw row per download, route=worker kind=sc ok, with cpu and wall",
          len(yr) == 2 and all(r.get("route") == "worker" and r.get("kind") == "sc" and r.get("ok")
                               and isinstance(r.get("cpu"), (int, float)) for r in yr), yr)
    check("B1 the second download reused the first's worker", len(yr) == 2 and yr[0]["pid"] == yr[1]["pid"], yr)

    # B2: a worker that cannot start -> today's subprocess, exactly one ytw row
    for p in list(E._YTW_POOLS.values()):
        p.close()
    E._YTW_POOLS.clear()
    real_script = E._YTW_SCRIPT
    E._YTW_SCRIPT = os.path.join(SCR, "no_such_worker.py")
    n0 = len(rows("ytw"))
    d_f = os.path.join(SCR, "b2.wav")
    got = E.dl_clip(URL, d_f, seconds=20, timeout=15)
    yr = rows("ytw")[n0:]
    check("B2 a pool that cannot start still lands the wav through today's subprocess",
          got == d_f and os.path.exists(d_f) and md5(d_f) == md5(d_sub))
    check("B2 exactly one ytw row: route=subprocess, why=spawn_failed, ok",
          len(yr) == 1 and yr[0].get("route") == "subprocess" and yr[0].get("why") == "spawn_failed"
          and yr[0].get("ok") is True, yr)
    for p in list(E._YTW_POOLS.values()):
        p.close()
    E._YTW_POOLS.clear()
    E._YTW_SCRIPT = real_script

    # B3: the hunt cap stops a dl_clip running on a worker; no fallback runs after it
    real_split = E._ytw_split
    E._ytw_split = lambda args: (sys.executable, list(args[3:]) + ["HANG"])
    real_pool = E._ytw_pool
    fpool = mk(size=1)
    E._ytw_pool = lambda py, nice=0: fpool
    hb = E._HuntBudget(25.0, 35.0)
    runs = []
    real_run = hb.run
    hb.run = lambda a, t: (runs.append(a), real_run(a, t))[1]
    later(1.0, lambda: hb.abandon("dl_wave1", 1, 0))
    t = time.time()
    got = E.dl_clip(URL, os.path.join(SCR, "b3.wav"), seconds=20, timeout=15, abort=hb)
    el = time.time() - t
    check("B3 the cap kills the worker's download at once, dl_clip returns None",
          got is None and el < 2.5, (got, round(el, 2)))
    check("B3 no subprocess fallback starts after the cap", not runs, runs)
    yr = rows("ytw")[-1:]
    check("B3 its ytw row says route=worker, ok false, why=cancelled",
          yr and yr[0].get("route") == "worker" and yr[0].get("ok") is False
          and yr[0].get("why") == "cancelled", yr)
    fpool.close()
    E._ytw_split = real_split

    # B4: the YouTube cookie route on a (fake) worker
    flog = os.path.join(SCR, "fake_log.jsonl")
    cpool = mk(size=1, env={"FAKE_LOG": flog})
    E._ytw_pool = lambda py, nice=0: cpool
    E._ytw_split = lambda args: (sys.executable, list(args[1:]))
    ckdir = os.path.join(SCR, "acct")
    os.makedirs(ckdir)
    ckp = os.path.join(ckdir, "cookies.txt")
    exp = int(time.time()) + 30 * 86400
    with open(ckp, "w") as f:          # synthetic fixture: fake names' values, two domains
        f.write("# Netscape HTTP Cookie File\n")
        for dom, name in ((".youtube.com", "LOGIN_INFO"), (".youtube.com", "SAPISID"),
                          (".google.com", "SID")):
            f.write("\t".join([dom, "TRUE", "/", "TRUE", str(exp), name, "fixture"]) + "\n")
    os.chmod(ckp, 0o600)
    E.YT_CKF_PATH, E.YT_CKF_PATHS = ckp, [ckp]
    E._ytckf_live = lambda: True
    yurl = "https://www.youtube.com/watch?v=abcdefghijk"
    scan = E._YtCkfScan(2)
    scan.picked.append(yurl)
    hdir = os.path.join(SCR, "hunt")
    os.makedirs(hdir)
    n0, k0 = len(rows("ytw")), len(rows("yt_ck"))
    got = E._dl_yt_ckf_go(yurl, os.path.join(hdir, "c1.wav"), 20, None, scan)
    lg = [json.loads(l) for l in open(flog)] if os.path.exists(flog) else []
    yck = rows("yt_ck")[k0:]
    yr = rows("ytw")[n0:]
    check("B4 the cookie route lands through the worker", got == os.path.join(hdir, "c1.wav"), got)
    check("B4 the worker got --cookies <a private copy in the hunt dir> with youtube.com rows only",
          lg and os.path.dirname(lg[0]["ck"]) == hdir and lg[0]["ck"] != ckp
          and lg[0]["doms"] == [".youtube.com", ".youtube.com"], lg)
    check("B4 the private copy is removed after the download",
          lg and not os.path.exists(lg[0]["ck"]), lg)
    check("B4 the argv is today's (sectioned -x wav, warnings kept)",
          lg and "--download-sections" in lg[0]["argv"] and "--no-warnings" not in lg[0]["argv"]
          and "-x" in lg[0]["argv"], lg)
    check("B4 yt_ck row: ok, kind ok, route worker, scan_n 1",
          yck and yck[0].get("ok") and yck[0].get("kind") == "ok" and yck[0].get("route") == "worker"
          and yck[0].get("scan_n") == 1, yck)
    check("B4 ytw row kind=ytck route=worker", yr and yr[0].get("kind") == "ytck"
          and yr[0].get("route") == "worker", yr)
    # the per-scan cap still holds: a second try of the same url is refused before any worker
    again = E._dl_yt_ckf_go(yurl, os.path.join(hdir, "c1b.wav"), 20, None, scan)
    check("B4 the same url never takes a second cookie slot", again is None and scan.n == 1, scan.n)
    # a refusal through the worker is still a refusal (the verdict reads the worker's stderr)
    yurl2 = "https://www.youtube.com/watch?v=REFUSEdxxxx"
    scan.picked.append(yurl2)
    k0 = len(rows("yt_ck"))
    got = E._dl_yt_ckf_go(yurl2, os.path.join(hdir, "c2.wav"), 20, None, scan)
    yck = rows("yt_ck")[k0:]
    acct = E._ytckf_acct(ckp)
    check("B4 a bot-wall answer through the worker reads kind=refused, streak 1",
          got is None and yck and yck[0].get("kind") == "refused" and acct["streak"] == 1, (yck, acct["streak"]))
    cpool.close()
    E._ytw_pool, E._ytw_split = real_pool, real_split
finally:
    E._dl_direct = REAL_DIRECT
    for p in list(E._YTW_POOLS.values()):
        p.close()
    srv.shutdown()
    shutil.rmtree(SCR, ignore_errors=True)

print("%d FAIL" % len(FAILS) if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
