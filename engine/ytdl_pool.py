"""A small pool of persistent yt-dlp download workers (CRATE_YTDLP_WORKER, ytworker-1218).

crate_engine hands a pool the argv it would have run through `yt-dlp` and gets back a Result:

  definitive   the worker ran it (Result.fallback False): rc / err are what the CLI would have
               returned, or the request was stopped (timed_out, cancelled, deadline, mem) and the
               worker was killed with its whole process group and replaced. The caller treats it
               exactly like the subprocess it stands in for and never runs a second download.
  fallback     no worker could run it (Result.fallback True, Result.why = spawn_failed, busy,
               crash, pipe, proto, closed): the caller runs today's subprocess.

Lifecycle. Workers start in the background (warm(), or on first use) and wait idle. A request
takes an idle worker; while one is being started it waits up to `wait` s (never past its own stop
condition). When all `size` workers exist and are busy it falls back at once (`busy_wait` 0): a
queued request would wait out someone else's download, which today's subprocess never does. A worker serves one request at a time. It is killed (SIGKILL to its process group, so
yt-dlp's ffmpeg and JS runtime children go too) and replaced when its request times out, passes
its deadline, is cancelled by the caller's `abort`, or its memory passes the hard cap; it is
replaced when it crashes (EOF on its pipe) or says `bye` (soft memory cap or job quota, checked by
the worker itself after each job). A worker that dies while idle is noticed and replaced the next
time it is taken. Spawning that fails backs off SPAWN_BACKOFF_S, falling back meanwhile.

`abort` is any object crate_engine already passes dl_clip (_HuntBudget, the lanes): `.dead`,
`.lock`, `.procs`. The worker's Popen joins `abort.procs` under `abort.lock` for the length of
the request, so the hunt cap's own kill (it SIGKILLs every process group in procs) stops it at the
same instant it stops a subprocess, and a request is never started once `abort.dead` is set.

Stdlib only; runs under the engine's interpreter. The worker side is ytdl_worker.py."""
import json
import os
import select
import signal
import subprocess
import sys
import threading
import time

SPAWN_BACKOFF_S = 60.0


class Result(object):
    __slots__ = ("fallback", "why", "rc", "err", "cpu", "wall", "pid", "jobs", "rss_kb",
                 "timed_out", "cancelled", "waited")

    def __init__(self, fallback=False, why=None, rc=None, err="", cpu=None, wall=0.0, pid=None,
                 jobs=None, rss_kb=None, timed_out=False, cancelled=False, waited=0.0):
        self.fallback, self.why, self.rc, self.err = fallback, why, rc, err
        self.cpu, self.wall, self.pid, self.jobs, self.rss_kb = cpu, wall, pid, jobs, rss_kb
        self.timed_out, self.cancelled, self.waited = timed_out, cancelled, waited

    @property
    def ok(self):
        return (not self.fallback and not self.timed_out and not self.cancelled
                and self.rc == 0)

    def __repr__(self):
        return "Result(%s)" % ", ".join("%s=%r" % (k, getattr(self, k)) for k in self.__slots__
                                         if k != "err")


class _Gone(Exception):
    pass


def _rss_kb_linux(pid):
    """Resident KB of one process from /proc (Linux), else None (the hard cap is then the
    worker's own after-job check only)."""
    try:
        with open("/proc/%d/statm" % pid) as f:
            return int(f.read().split()[1]) * (os.sysconf("SC_PAGE_SIZE") // 1024)
    except Exception:
        return None


def _killpg(p):
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except Exception:
        try:
            p.kill()
        except Exception:
            pass
    try:
        p.wait(timeout=5)
    except Exception:
        pass
    for f in (p.stdin, p.stdout):
        try:
            f.close()
        except Exception:
            pass


class _Worker(object):
    def __init__(self, cmd, spawn_timeout, env=None):
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, start_new_session=True, env=env)
        self.pid = self.p.pid
        self.buf = b""
        self.jobs = 0
        self.ver = None
        try:
            d = json.loads(self.read_line(time.time() + spawn_timeout))
        except Exception:
            _killpg(self.p)
            raise
        if d.get("id") != "ready":
            _killpg(self.p)
            raise _Gone("not ready: %s" % str(d.get("err") or d)[:120])
        self.ver = d.get("ver")

    def alive(self):
        return self.p.poll() is None

    def read_line(self, until, slice_s=None, check=None):
        """One protocol line, waiting until `until` (epoch). `check()` runs every slice and may
        raise to stop the wait. Raises _Gone on EOF, TimeoutError past `until`."""
        fd = self.p.stdout.fileno()
        while True:
            i = self.buf.find(b"\n")
            if i >= 0:
                line, self.buf = self.buf[:i], self.buf[i + 1:]
                return line.decode("utf-8", "replace")
            left = until - time.time()
            if left <= 0:
                raise TimeoutError()
            r, _w, _x = select.select([fd], [], [], min(left, slice_s or left))
            if r:
                chunk = os.read(fd, 1 << 16)
                if not chunk:
                    raise _Gone("eof")
                self.buf += chunk
            elif check is not None:
                check()

    def send(self, obj):
        self.p.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
        self.p.stdin.flush()


class _Stop(Exception):
    def __init__(self, why):
        Exception.__init__(self, why)
        self.why = why


class YtdlPool(object):
    """`cmd` starts one worker (e.g. [python, ytdl_worker.py], or with a `nice -n N` prefix).
    `size` workers at most; `rss_mb` = the hard memory cap a running request is killed at
    (Linux); `log(event, **kw)` gets worker_start / worker_fail / worker_exit rows."""

    def __init__(self, cmd, size=8, wait=1.0, rss_mb=600, spawn_timeout=30.0, log=None,
                 name="ytdl", env=None, rss_fn=None):
        self.cmd, self.size, self.wait, self.name, self.env = list(cmd), int(size), wait, name, env
        self.rss_hard_kb = int(rss_mb * 1024) if rss_mb else 0
        self.spawn_timeout = float(spawn_timeout)
        self.log = log or (lambda *a, **k: None)
        self.rss_fn = rss_fn or (_rss_kb_linux if sys.platform.startswith("linux") else None)
        self.cv = threading.Condition()
        self.idle = []
        self.count = 0                  # workers alive or being started
        self.pending = 0                # workers being started right now
        self.fail_until = 0.0
        self.closed = False
        self.started = self.failed = self.recycled = 0

    # ---------------------------------------------------------------- spawning
    def warm(self, n=None):
        """Start workers in the background until `n` (default: size) exist."""
        want = self.size if n is None else min(self.size, int(n))
        with self.cv:
            k = 0
            while (not self.closed and self.count < want
                   and time.time() >= self.fail_until):
                self.count += 1
                self.pending += 1
                k += 1
        for _ in range(k):
            self._spawn_bg()
        return k

    def _spawn_bg(self):
        t = threading.Thread(target=self._spawn_one, name="%s-spawn" % self.name, daemon=True)
        t.start()

    def _spawn_one(self):
        """The caller already counted this worker in self.count."""
        t0 = time.time()
        try:
            w = _Worker(self.cmd, self.spawn_timeout, self.env)
        except Exception as e:
            with self.cv:
                self.count -= 1
                self.pending -= 1
                self.failed += 1
                self.fail_until = time.time() + SPAWN_BACKOFF_S
                self.cv.notify_all()
            self.log("worker_fail", secs=time.time() - t0, err="%s: %s" % (type(e).__name__, e))
            return
        with self.cv:
            self.pending -= 1
            if self.closed:
                self.count -= 1
                late = True
            else:
                self.idle.append(w)
                self.started += 1
                late = False
                self.cv.notify_all()
        if late:
            _killpg(w.p)
            return
        self.log("worker_start", secs=time.time() - t0, pid=w.pid, ver=w.ver)

    # ---------------------------------------------------------------- take / give back
    def _take(self, wait, stop, busy_wait=0.0):
        """An idle live worker, or raise _Stop(why). Waits up to `wait` s while a worker is being
        started; when every worker exists and is busy, up to `busy_wait` s (default: none, the
        caller's own path runs at once instead of queueing behind a running download)."""
        t_in = time.time()
        until = t_in + max(0.0, wait)
        busy_until = t_in + max(0.0, busy_wait)
        dead = []
        try:
            with self.cv:
                while True:
                    while self.idle:
                        w = self.idle.pop()
                        if w.alive():
                            return w
                        dead.append(w)          # died while idle: replaced below
                        self.count -= 1
                    if self.closed:
                        raise _Stop("closed")
                    grow = 0
                    if time.time() >= self.fail_until:
                        while self.count < self.size:
                            self.count += 1
                            self.pending += 1
                            grow += 1
                    if grow:
                        self.cv.release()
                        try:
                            for _ in range(grow):
                                self._spawn_bg()
                        finally:
                            self.cv.acquire()
                        continue
                    if self.count == 0 and time.time() < self.fail_until:
                        raise _Stop("spawn_failed")
                    left = (until if self.pending > 0 else busy_until) - time.time()
                    if left <= 0:
                        raise _Stop("busy")
                    if stop is not None and stop():
                        raise _Stop("cancelled")
                    self.cv.wait(min(left, 0.1))
        finally:
            for w in dead:
                self.log("worker_exit", pid=w.pid, why="died_idle", rc=w.p.returncode)
                _killpg(w.p)

    def _give(self, w, recycle, why=None):
        if recycle:
            _killpg(w.p)
            self.log("worker_exit", pid=w.pid, why=why, jobs=w.jobs)
        with self.cv:
            if recycle or self.closed or not w.alive():
                self.count -= 1
                self.recycled += 1 if recycle else 0
                refill = not self.closed and time.time() >= self.fail_until
                if refill:
                    self.count += 1
                    self.pending += 1
            else:
                self.idle.append(w)
                refill = False
            self.cv.notify_all()
        if not recycle and (self.closed or not w.alive()):
            _killpg(w.p)
        if refill:
            self._spawn_bg()

    # ---------------------------------------------------------------- one request
    def run(self, argv, timeout, abort=None, deadline=None, wait=None, busy_wait=0.0):
        """Run one yt-dlp argv (the CLI's arguments after the runner) on a worker."""
        t0 = time.time()
        stop = (lambda: bool(abort.dead)) if abort is not None else None
        try:
            w = self._take(self.wait if wait is None else wait, stop, busy_wait)
        except _Stop as s:
            if s.why == "cancelled":
                return Result(cancelled=True, why="cancelled", waited=time.time() - t0)
            return Result(fallback=True, why=s.why, waited=time.time() - t0)
        waited = time.time() - t0
        if deadline is not None and time.time() >= deadline:
            self._give(w, False)                  # past its deadline: never started
            return Result(cancelled=True, why="deadline", waited=waited)
        reg = abort is not None and hasattr(abort, "lock") and hasattr(abort, "procs")
        if reg:
            with abort.lock:
                if abort.dead:
                    self._give(w, False)
                    return Result(cancelled=True, why="cancelled", waited=waited)
                abort.procs.add(w.p)
        elif abort is not None and abort.dead:
            self._give(w, False)
            return Result(cancelled=True, why="cancelled", waited=waited)
        recycle, rwhy = False, None
        try:
            t1 = time.time()
            try:
                w.send({"id": "j%d" % (w.jobs + 1), "argv": list(argv)})
            except Exception:
                recycle, rwhy = True, "pipe"
                return Result(fallback=True, why="pipe", pid=w.pid, waited=waited)
            kill_at = t1 + float(timeout)
            why_to = "timeout"
            if deadline is not None and deadline < kill_at:
                kill_at, why_to = float(deadline), "deadline"
            state = {"next_rss": time.time() + 1.0}

            def check():
                if abort is not None and abort.dead:
                    raise _Stop("cancelled")
                if self.rss_fn is not None and self.rss_hard_kb and time.time() >= state["next_rss"]:
                    state["next_rss"] = time.time() + 1.0
                    r = self.rss_fn(w.pid)
                    if r is not None and r > self.rss_hard_kb:
                        raise _Stop("mem")

            try:
                line = w.read_line(kill_at, 0.25, check)
            except TimeoutError:
                recycle, rwhy = True, why_to
                return Result(timed_out=True, why=why_to, pid=w.pid, wall=time.time() - t1,
                              jobs=w.jobs, waited=waited)
            except _Stop as s:
                recycle, rwhy = True, s.why
                return Result(cancelled=(s.why == "cancelled"), timed_out=False, why=s.why,
                              rc=None if s.why == "cancelled" else 1, pid=w.pid,
                              wall=time.time() - t1, jobs=w.jobs, waited=waited)
            except _Gone:
                recycle = True
                if abort is not None and abort.dead:
                    rwhy = "cancelled"            # the hunt cap killed it through abort.procs
                    return Result(cancelled=True, why="cancelled", pid=w.pid,
                                  wall=time.time() - t1, jobs=w.jobs, waited=waited)
                rwhy = "crash"
                return Result(fallback=True, why="crash", pid=w.pid, wall=time.time() - t1,
                              waited=waited)
            try:
                d = json.loads(line)
                if not str(d.get("id", "")).startswith("j"):
                    raise ValueError(d.get("id"))
            except Exception:
                recycle, rwhy = True, "proto"
                return Result(fallback=True, why="proto", pid=w.pid, wall=time.time() - t1,
                              waited=waited)
            w.jobs = int(d.get("jobs") or (w.jobs + 1))
            if d.get("bye"):
                recycle, rwhy = True, "bye"
            if abort is not None and abort.dead:
                # landed after the cap: the caller drops it, as abort.run does
                return Result(cancelled=True, why="cancelled", rc=d.get("rc"), pid=w.pid,
                              cpu=d.get("cpu"), wall=time.time() - t1, jobs=w.jobs,
                              rss_kb=d.get("rss_kb"), waited=waited)
            return Result(rc=d.get("rc"), err=d.get("err") or "", cpu=d.get("cpu"),
                          wall=time.time() - t1, pid=w.pid, jobs=w.jobs, rss_kb=d.get("rss_kb"),
                          waited=waited)
        finally:
            if reg:
                with abort.lock:
                    abort.procs.discard(w.p)
            self._give(w, recycle, rwhy)

    # ---------------------------------------------------------------- misc
    def pids(self):
        with self.cv:
            return [w.pid for w in self.idle]

    def close(self):
        with self.cv:
            self.closed = True
            idle, self.idle = self.idle, []
            self.count -= len(idle)
            self.cv.notify_all()
        for w in idle:
            _killpg(w.p)

    def health(self):
        with self.cv:
            return {"size": self.size, "alive": self.count, "idle": len(self.idle), "pending": self.pending,
                    "started": self.started, "failed": self.failed, "recycled": self.recycled,
                    "backoff": max(0.0, round(self.fail_until - time.time(), 1))}
