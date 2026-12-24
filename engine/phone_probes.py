#!/usr/bin/env python3
"""On-device ShazamKit: the iPhone answers the Shazam probes, the engine does everything else.

WHY. The engine is moving to a Linux server. ShazamKit is Apple-platform only, so the Mac
bridge (shazamkit_bridge/) cannot come with it, and shazamio is an unofficial client of a
service Apple owns. The one Apple device every scan already has is the phone that started
it. So the phone runs the ShazamKit match and the server keeps the rest: the fetch, the
cuts, the sweep logic, the edit hunt. Full design: docs/SHAZAMKIT-ON-DEVICE.md.

HOW, IN ONE PASS.
  1. The page (inside the iOS app, only when window.ADDIFY_NATIVE.shazamkit and this flag
     are both on) picks a random scan id `kit`, starts CONC long-polls on
     GET /probes/next?kit=<id>, then calls /base?url=...&kit=<id>.
  2. server.py binds the PhoneSession for that kit into find_song.PHONE (a ContextVar) for
     the length of the /base call. Every find_song.shazam() the fingerprint makes inside
     that call - FingerprintJob thread and gathered probe tasks included, they copy the
     context - lands in PhoneSession.shazam() instead of shazamio.
  3. PhoneSession.shazam() turns the probe WAV the engine already cut into 16 kHz mono
     s16le PCM (first 12 s, the ShazamKit catalog maximum), queues it, and a waiting poll
     hands it to the page as the response body.
  4. The page gives it to the native bridge (SHSignatureGenerator + SHSession.result), and
     POSTs the answer - the same JSON line shazamkit_bridge prints - to /probes/result.
  5. The answer goes through find_song._kit_hit, the exact mapping the Mac bridge uses, so
     the engine sees the shazamio-shaped hit it always saw.

NOTHING CHANGES BY DEFAULT. CRATE_PHONE_PROBES is off unless set, /health says so, the
page never sends a kit, and find_song.shazam() takes its old path because PHONE is unset.

WHEN THE PHONE DOES NOT ANSWER. A probe nobody claims inside CLAIM_TIMEOUT, or a phone
error, is answered by the server's own backend (find_song._shazam_server: shazamio, the
Mac bridge, whatever it is configured to be) under a per-session lock, so shazamio stays at
one call in flight. A probe claimed but unanswered by ANSWER_TIMEOUT is a stall, exactly
like a shazamio timeout: the engine's t_sink / retry_stalled logic already owns that. After
MAX_MISSES misses the session is `degraded` and every later probe of the scan goes straight
to the server backend, one at a time, at the engine's normal timeouts. A phone that never
polled at all degrades on its first probe.

AUDIO IS NEVER STORED. The PCM lives in one _Job in RAM, from the queue to the poll that
writes it out, and the reference is dropped as it is written. ffmpeg reads the probe WAV
(which _fingerprint_core already deletes in its finally) and writes to a pipe, not a file.
The phone decodes into RAM, fingerprints, and drops it. See hard-rules.md "Retention".
"""
import asyncio, collections, concurrent.futures, json, os, re, statistics, sys, threading, time, uuid

import find_song as _fs


def _flag(name, default):
    v = os.environ.get(name)
    if v is None or not v.strip():
        return default
    return v.strip().lower() not in ("0", "false", "no", "off")


# THE FLAG. Off by default: with it off, nothing in this file runs for any request.
# The switch can also be a file beside the engine (phone_probes.on), so every way the engine
# gets started (restart script, launchd watchdog after a crash, a server's systemd unit)
# keeps the same setting without each one having to carry the env var.
ON = _flag("CRATE_PHONE_PROBES", os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "phone_probes.on")))
# Page-side pollers = engine-side probes in flight while the phone is healthy. 2 is what the
# Mac bridge measured safe for ShazamKit (30/30 at 2 in flight, crate_engine PROBE_CONC);
# it has NOT been measured on an iPhone. CRATE_PHONE_CONC=1 is the serial engine.
CONC = max(1, int(os.environ.get("CRATE_PHONE_CONC", "2")))
# The phone must PICK UP a probe within this. Its pollers are already waiting when the
# probe is queued, so a healthy pickup is one response write; missing it means the page is
# gone (backgrounded, closed, old build) and the server answers instead.
CLAIM_TIMEOUT = float(os.environ.get("CRATE_PHONE_CLAIM", 1.5))
# Queue to answer, all in: download ~384 KB, signature, SHSession.result, the POST back.
# ShazamKit alone was 0.63 s/probe serial on the Mac bridge; the rest is the network.
ANSWER_TIMEOUT = float(os.environ.get("CRATE_PHONE_ANSWER", 4.0))
# The engine's per-probe wait_for while the phone is healthy (find_song.probe_ceiling).
# ANSWER_TIMEOUT plus room, so an unclaimed probe still has ~3 s for the server backend
# (the engine's own SWEEP_PROBE_TIMEOUT) after the claim window closes.
CEILING = float(os.environ.get("CRATE_PHONE_CEILING", ANSWER_TIMEOUT + 0.5))
# Answer from the server backend when the phone does not. Off = ShazamKit-only (a phone
# miss is then a miss), which is the App Store posture once the phone path is proven.
FALLBACK = _flag("CRATE_PHONE_FALLBACK", True)
MAX_MISSES = max(1, int(os.environ.get("CRATE_PHONE_MAX_MISSES", "2")))
# PHONE FIRST, SERVER AS BACKUP (2026-12-16, zero Shazam busy; findings/zero-shazam-busy-2026-12-16.md).
# Live tlog 9-16 Dec: 2,999 phone answers, p50 0.92 s, p95 2.76 s, p99 4.43 s, max 6.94 s. But 94 of the
# 147 "late" probes were a scan's FIRST TWO (ShazamKit cold start on the phone; the late answers that
# were logged came 7.2-18.2 s after the probe, 12 of 20 of them matches), and the old rule turned each
# into a stall, then the third probe found both page pollers still busy ("unclaimed"), the session was
# `degraded` for the rest of the scan and the server carried it: 11 such scans sent 122 server calls,
# while 111 healthy phone scans sent 1. Every busy answer since 13 Dec had this shape. So, with
# CRATE_PHONE_HEDGE_S > 0 (0 = the old rule, byte for byte):
#   * HEDGE: a probe the phone has not answered HEDGE_S after it was queued also goes to the server;
#     the first real answer (a hit or a real no-match) wins, the other is dropped. A server refusal
#     is not an answer: the probe keeps waiting for the phone, up to LATE_MAX_S. Only a probe neither
#     answered by then is a stall (TimeoutError) or, if Shazam refused it, Throttled.
#   * BUSY IS NOT GONE: a probe arriving while every page poller holds a probe younger than LATE_MAX_S
#     (the phone is working, just slow) goes straight to the server and is no miss; nothing degrades.
#   * RESCUE: a probe the server could not get through (Throttled) on a degraded or busy session is
#     offered to the phone, which has its own Apple quota, before the probe gives up.
#   * RECOVERY: a late answer proves the phone alive: misses reset, a "late" / "unclaimed" degrade ends.
HEDGE_S = float(os.environ.get("CRATE_PHONE_HEDGE_S", "4.0") or 0)
LATE_MAX_S = float(os.environ.get("CRATE_PHONE_LATE_MAX_S", "20") or 20)
if HEDGE_S > 0 and not (os.environ.get("CRATE_PHONE_CEILING") or "").strip():
    # the engine's own wait_for (unpaced engines only; a paced probe has none) must not cut
    # a probe that is still waiting for the phone behind a server refusal
    CEILING = max(CEILING, LATE_MAX_S + 0.5)


# CRATE_PHONE_HEDGE2_S (0 = off, the default): the wait once this phone has shown it is slow. Roham's scan of
# Thu 24 Dec 2026 on a choking Wi-Fi: three rounds of probes each gave the phone its full 4 s before the server
# was asked, and the server then answered in 0.3 s; the name took 26.6 s. 7 days of live scans: 25 of 565 had
# three or more such probes, median 28.2 s to the name against 9.4 s with none. So after one hedged probe the
# next ones wait this long, until the phone answers one inside it again (a cold start is slow once, then fast).
HEDGE2_S = float(os.environ.get("CRATE_PHONE_HEDGE2_S", "0") or 0)


def _hedge_s(slow=False):
    """How long the phone has a probe to itself: HEDGE_S, never past ANSWER_TIMEOUT."""
    h = min(HEDGE_S, HEDGE2_S) if slow and HEDGE2_S > 0 else HEDGE_S
    return min(h, ANSWER_TIMEOUT) if HEDGE_S > 0 else 0.0
# NAMING.md 2026-09-30. The page also sends ?kit= on /edits and /edits/stream, and the engine
# binds it there too, so a hunt that has to redo the naming half (its /base session is gone:
# a restart, the page's /edits fallback) asks the same phone instead of the server's Shazam,
# which on the droplet's IP answers 5 calls a minute. Off = only /base and /find bind a kit.
HUNT = _flag("CRATE_PHONE_HUNT", False)
SR = 16000            # a rate SHSignatureGenerator accepts (48k/44.1k/32k/16k, SDK header)
MAX_SECS = 12.0       # SHCatalog.maximumQuerySignatureDuration (ShazamBridge --info)
POLL_MAX = 20.0       # longest a /probes/next holds its thread
SESSION_TTL = 600.0
MAX_SESSIONS = 256
PROTOCOL = 1
_KIT_ID = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
_PROBE_ID = re.compile(r"^[a-f0-9]{16,32}$")


def _tlog(stage, secs, **kw):
    # crate_engine owns the timing log and imports find_song, which this imports, so it is
    # looked up rather than imported: it is always loaded by the time a probe runs.
    E = sys.modules.get("crate_engine")
    if E is not None:
        try:
            E.tlog(stage, secs, **kw)
        except Exception:
            pass


async def _pcm16k(path):
    """The probe WAV as 16 kHz mono s16le, first MAX_SECS. Same ffmpeg the cut used, to a
    pipe: nothing lands on disk. shazamio resamples to 16 kHz mono before it signs, so the
    phone signs the same signal shazamio would have."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-v", "error", "-i", path, "-t", str(MAX_SECS), "-ac", "1",
        "-ar", str(SR), "-f", "s16le", "-",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await proc.communicate()
    except BaseException:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        raise
    if proc.returncode != 0:
        raise RuntimeError("pcm16k: ffmpeg exit %s: %s" % (
            proc.returncode, (err or b"").decode("utf-8", "replace").strip()[:200]))
    return out


def _clean_answer(r):
    """What the phone POSTed, reduced to the bridge contract's keys with sane types. The
    phone is a client: never pass its dict through unfiltered."""
    if not isinstance(r, dict):
        return {"matched": False, "reason": "error", "domain": "addify",
                "code": 0, "error": "answer is not an object"}

    def s(k, n=300):
        v = r.get(k)
        return v[:n] if isinstance(v, str) else ""

    def f(k):
        v = r.get(k)
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    out = {"matched": r.get("matched") is True,
           "reason": s("reason", 40) or ("match" if r.get("matched") is True else "error")}
    for k in ("title", "artist", "shazam_id", "isrc"):
        out[k] = s(k)
    for k in ("web_url", "apple_music_url", "artwork_url"):
        v = s(k, 600)
        out[k] = v if v.startswith("https://") else ""
    for k in ("offset_seconds", "predicted_offset_seconds", "frequency_skew", "confidence",
              "signature_seconds", "t_signature", "t_total"):
        out[k] = f(k)
    out["domain"] = s("domain", 80)
    out["code"] = r.get("code") if isinstance(r.get("code"), int) else None
    out["error"] = s("error", 200)
    return out


class _Job(object):
    __slots__ = ("id", "pcm", "secs", "t0", "claimed", "answer", "t_claim")

    def __init__(self, pcm):
        self.id = uuid.uuid4().hex[:20]
        self.pcm = pcm
        self.secs = round(len(pcm) / 2.0 / SR, 3)
        self.t0 = time.time()
        self.t_claim = None
        # concurrent futures: resolved from the HTTP threads, awaited on an engine loop
        self.claimed = concurrent.futures.Future()
        self.answer = concurrent.futures.Future()


class PhoneSession(object):
    """One scan's channel to one phone. Engine side: shazam(). HTTP side: next_job(),
    post_result(). Both sides meet on self._cv."""

    def __init__(self, kit):
        self.kit = kit
        self.t0 = time.time()
        self.conc = CONC
        self.ceiling = CEILING
        self.polled = False
        self.closed = False
        self.degraded = None          # None, or why: "absent" / "unclaimed" / "late" / "errors"
        self.slow = False             # CRATE_PHONE_HEDGE2_S: the last hedge ran out on this phone
        self.misses = 0
        self._cv = threading.Condition()
        self._queue = collections.deque()
        self._claimed = {}            # id -> job handed to the phone, answer pending
        self._fb = {}                 # event loop -> asyncio.Lock around the server backend
        self._lat = []
        self._late = collections.OrderedDict()   # job id -> when it was queued, for late answers
        self.n = {"asked": 0, "matched": 0, "no_match": 0, "errors": 0, "unclaimed": 0,
                  "late": 0, "server": 0, "hedged": 0, "overflow": 0, "rescued": 0,
                  "late_answers": 0}

    # ------------------------------------------------------------------ HTTP side
    def next_job(self, wait):
        """Block up to `wait` s for a probe. -> _Job (pcm handed over), None (nothing yet),
        or "closed"."""
        end = time.time() + max(0.0, min(wait, POLL_MAX))
        with self._cv:
            self.polled = True
            while True:
                if self.closed:
                    return "closed"
                while self._queue:
                    job = self._queue.popleft()
                    if job.claimed.done():        # withdrawn by the engine side
                        continue
                    try:
                        job.claimed.set_result(time.time())
                    except concurrent.futures.InvalidStateError:
                        continue                  # cancelled by the engine a moment ago
                    job.t_claim = time.time()
                    self._claimed[job.id] = job
                    return job
                left = end - time.time()
                if left <= 0:
                    return None
                self._cv.wait(left)

    def post_result(self, job_id, answer):
        with self._cv:
            job = self._claimed.pop(job_id, None)
            t_late = self._late.pop(job_id, None) if job is None else None
        if job is None and t_late is not None:
            # LATE ANSWERS (2026-12-13): the phone did answer, after ANSWER_TIMEOUT. It used to
            # be dropped here without a trace (caddy said: median 4.72 s, max 8.37 s on 12-13).
            _tlog("phone_late_answer", time.time() - t_late,
                  matched=bool((answer or {}).get("matched")) if isinstance(answer, dict) else None)
            if HEDGE_S > 0 and isinstance(answer, dict) and (
                    answer.get("matched") or answer.get("reason") == "no_match"):
                # RECOVERY: the phone is alive, only slow (a cold start): ask it again
                self.n["late_answers"] += 1
                self.misses = 0
                if self.degraded in ("late", "unclaimed"):
                    _tlog("phone_recovered", time.time() - self.t0, was=self.degraded)
                    self.degraded = None
            return False
        if job is None or job.answer.done():
            return False
        try:
            job.answer.set_result(answer)
        except concurrent.futures.InvalidStateError:
            return False
        return True

    def close(self):
        with self._cv:
            self.closed = True
            for job in list(self._queue) + list(self._claimed.values()):
                job.pcm = None
                job.claimed.cancel()
                job.answer.cancel()
            self._queue.clear()
            self._claimed.clear()
            self._cv.notify_all()

    def report(self):
        """Per-scan numbers, returned on the /base response (never cached with it)."""
        out = dict(self.n)
        out["degraded"] = self.degraded
        out["polled"] = self.polled
        if self._lat:
            out["answer_ms_p50"] = int(statistics.median(self._lat) * 1000)
            out["answer_ms_max"] = int(max(self._lat) * 1000)
        return out

    # ---------------------------------------------------------------- engine side
    def _miss(self, why):
        self.misses += 1
        if self.misses >= MAX_MISSES and self.degraded is None:
            self.degraded = why
            _tlog("phone_degraded", time.time() - self.t0, why=why, misses=self.misses)

    def _forget(self, job):
        with self._cv:
            try:
                self._queue.remove(job)
            except ValueError:
                pass
            self._claimed.pop(job.id, None)
            job.pcm = None

    async def _server(self, path, server):
        if not FALLBACK:
            raise RuntimeError("phone did not answer and CRATE_PHONE_FALLBACK=0")
        if HEDGE_S > 0 and _fs._routed():
            # HEDGE: with route health the pacer spreads calls over every route itself, so a
            # hedged call never queues behind another probe's slot wait on this lock
            self.n["server"] += 1
            return await server(path)
        loop = asyncio.get_event_loop()
        lk = self._fb.get(loop)
        if lk is None:
            lk = self._fb[loop] = asyncio.Lock()   # created ON this loop (3.9 binds at init)
        async with lk:                             # shazamio: one call in flight, always
            self.n["server"] += 1
            return await server(path)

    def _busy(self, now=None):
        """HEDGE: is the phone working through probes it holds (every page poller has one,
        none older than LATE_MAX_S)? Then a new probe would wait for a free poller: it is not a
        phone that went away."""
        now = now or time.time()
        with self._cv:
            # a probe the server answered while the phone still works on it sits in _late until
            # the phone's answer arrives: its poller is just as busy as one on a claimed probe
            held = [j.t_claim or j.t0 for j in self._claimed.values()] + list(self._late.values())
        held = [t for t in held if now - t < LATE_MAX_S]
        return len(held) >= self.conc

    def _rescuable(self):
        """May a probe the server could not get through still be offered to this phone?"""
        return (HEDGE_S > 0 and self.polled and not self.closed
                and self.degraded not in ("absent", "errors"))

    @staticmethod
    def _late_end(job):
        """When this probe stops waiting for the phone: LATE_MAX_S after it was queued, and
        never inside the scan's last PACE_TAIL_S (find_song deadline)."""
        end = job.t0 + LATE_MAX_S
        sc = _fs.SCAN.get()
        d = (sc or {}).get("deadline")
        if d:
            end = min(end, d - _fs.PACE_TAIL_S)
        return end

    def _late_mark(self, job):
        with self._cv:
            self._late[job.id] = job.t0
            while len(self._late) > 64:
                self._late.popitem(last=False)

    def _answer_hit(self, r, job, kind_extra=None):
        """A phone answer (matched / no_match / error) -> (True, hit-or-None) when it is a real
        answer, (False, None) for an error (already counted and logged)."""
        dt = time.time() - job.t0
        self._lat.append(dt)
        _tlog("phone_probe", dt, kind=r.get("reason"), matched=bool(r.get("matched")),
              claim=round((job.t_claim or job.t0) - job.t0, 3),
              native=r.get("t_total"), audio_secs=job.secs,
              **({"via": kind_extra} if kind_extra else {}))
        if r.get("matched"):
            self.misses = 0
            self.n["matched"] += 1
            hit = _fs._kit_hit(r, backend="shazamkit-phone")
            if hit is not None and r.get("artwork_url"):
                hit["art"] = r["artwork_url"]
            return True, hit
        if r.get("reason") == "no_match":
            self.misses = 0
            self.n["no_match"] += 1
            return True, None                # a real answer: never re-asked elsewhere
        self.n["errors"] += 1
        self._miss("errors")
        _tlog("phone_probe_error", dt, domain=r.get("domain"), code=r.get("code"),
              err=(r.get("error") or "")[:120])
        return False, None

    def _queue_job(self, pcm):
        job = _Job(pcm)
        with self._cv:
            if self.closed:
                return None
            self._queue.append(job)
            self.n["asked"] += 1
            self._cv.notify()
        return job

    async def _server_first(self, path, server, kind):
        """The server answers; if Shazam will not take the call (Throttled), the phone gets the
        probe and LATE_MAX_S to answer it (RESCUE) before the probe gives up."""
        try:
            return await self._server(path, server)
        except _fs.Throttled as ex:
            if not self._rescuable():
                raise
            err = ex
        try:
            pcm = await _pcm16k(path)
        except Exception:
            raise err
        job = self._queue_job(pcm)
        if job is None:
            raise err
        cf = asyncio.wrap_future(job.claimed)
        af = asyncio.wrap_future(job.answer)
        try:
            # a phone that does not pick the probe up soon is not there: give up quickly
            done, _ = await asyncio.wait({cf}, timeout=max(0.05, min(
                2.0 * CLAIM_TIMEOUT, self._late_end(job) - time.time())))
            if not done:
                _tlog("phone_probe", time.time() - job.t0, kind="rescue_unclaimed", after=kind)
                raise err
            done, _ = await asyncio.wait({af}, timeout=max(0.05, self._late_end(job) - time.time()))
            if done and not af.cancelled():
                ok, hit = self._answer_hit(af.result(), job, kind_extra="rescue")
                if ok:
                    self.n["rescued"] += 1
                    return hit
            if not done:
                self._late_mark(job)
            _tlog("phone_probe", time.time() - job.t0, kind="rescue_failed", after=kind)
            raise err
        finally:
            for fut in (cf, af):
                if not fut.done():
                    fut.cancel()
            self._forget(job)

    async def _hedged(self, job, af, path, server):
        """HEDGE: the phone alone until HEDGE_S after the probe was queued, then the phone and
        the server together; the first real answer wins. -> ("phone", answer dict),
        ("server", hit) or raises (TimeoutError: nobody answered by LATE_MAX_S; Throttled:
        Shazam refused the server's call and the phone never answered)."""
        done, _ = await asyncio.wait({af}, timeout=max(0.05, job.t0 + _hedge_s(self.slow) - time.time()))
        if done:
            if time.time() - job.t0 <= HEDGE2_S:
                self.slow = False
            return "phone", af
        self.slow = True                        # only read with HEDGE2_S on
        self.n["hedged"] += 1
        st = asyncio.ensure_future(self._server(path, server))
        srv_err = None
        pending = {af, st}
        try:
            while pending:
                left = self._late_end(job) - time.time()
                if left <= 0:
                    break
                done, pending = await asyncio.wait(pending, timeout=left,
                                                   return_when=asyncio.FIRST_COMPLETED)
                if not done:
                    break
                if af in done:
                    if af.cancelled():          # the session closed under the probe
                        continue
                    ok, hit = self._answer_hit(af.result(), job)
                    if ok:
                        return "answered", hit
                    continue                    # a phone error: the server is already asked
                if st in done:
                    try:
                        hit = st.result()
                    except asyncio.CancelledError:
                        raise
                    except Exception as ex:     # Shazam refused it: the phone may still answer
                        srv_err = ex
                        continue
                    return "server", hit
        finally:
            if not st.done():
                st.cancel()
        if srv_err is not None and not af.done():
            raise srv_err
        if srv_err is not None and not isinstance(srv_err, asyncio.TimeoutError):
            raise srv_err
        raise asyncio.TimeoutError()

    async def shazam(self, path, server):
        """find_song.shazam() for a scan with a phone attached. Same contract: a hit dict,
        None for a real no-match, TimeoutError for a stall, anything else is an error."""
        hedge = HEDGE_S > 0
        if self.degraded is not None or self.closed:
            if hedge:
                return await self._server_first(path, server, "degraded")
            return await self._server(path, server)
        if hedge and self._busy():
            # BUSY IS NOT GONE: both pollers hold a probe; the server takes this one, no miss
            self.n["overflow"] += 1
            _tlog("phone_probe", 0.0, kind="overflow")
            return await self._server_first(path, server, "overflow")
        try:
            pcm = await _pcm16k(path)
        except Exception as ex:
            # ffmpeg could not read the cut: the probe still deserves an answer
            _tlog("phone_pcm_failed", 0.0, err=str(ex)[:120])
            return await self._server(path, server)
        job = self._queue_job(pcm)
        if job is None:
            return await self._server(path, server)
        cf = asyncio.wrap_future(job.claimed)
        af = None
        try:
            # asyncio.wait, not wait_for: a timeout here must not cancel the future the
            # HTTP thread may be resolving at this very moment. Withdraw under the lock.
            done, _ = await asyncio.wait({cf}, timeout=CLAIM_TIMEOUT)
            if not done:
                with self._cv:
                    withdrawn = job in self._queue
                    if withdrawn:
                        self._queue.remove(job)
                        job.pcm = None
                if withdrawn:
                    self.n["unclaimed"] += 1
                    if not self.polled:
                        self.degraded = "absent"
                        _tlog("phone_degraded", time.time() - self.t0, why="absent")
                    elif hedge and self._busy():
                        self.n["overflow"] += 1     # the pollers are busy, the phone is not gone
                    else:
                        self._miss("unclaimed")
                    _tlog("phone_probe", time.time() - job.t0, kind="unclaimed")
                    if hedge:
                        return await self._server_first(path, server, "unclaimed")
                    return await self._server(path, server)
            af = asyncio.wrap_future(job.answer)
            if hedge:
                how, got = await self._hedged_guard(job, af, path, server)
                if how == "answered":
                    return got
                if how == "server":
                    self._late_mark(job)
                    _tlog("phone_probe", time.time() - job.t0, kind="hedged")
                    return got
                if got.cancelled():            # "phone": the session closed under the probe
                    return await self._server(path, server)
                r = got.result()               # "phone": answered inside HEDGE_S
            else:
                left = job.t0 + ANSWER_TIMEOUT - time.time()
                done, _ = await asyncio.wait({af}, timeout=max(0.05, left))
                if not done:
                    self.n["late"] += 1
                    self._late_mark(job)
                    self._miss("late")
                    _tlog("phone_probe", time.time() - job.t0, kind="late")
                    raise asyncio.TimeoutError()
                if af.cancelled():
                    # the session closed under a live probe (the scan ended some other way):
                    # never let that surface as a CancelledError that would unwind the scan
                    return await self._server(path, server)
                r = af.result()
        finally:
            for fut in (cf, af):
                if fut is not None and not fut.done():
                    fut.cancel()
            self._forget(job)
        ok, hit = self._answer_hit(r, job)
        if ok:
            return hit
        return await self._server(path, server)

    async def _hedged_guard(self, job, af, path, server):
        """_hedged plus the bookkeeping of a probe nobody answered in time."""
        try:
            return await self._hedged(job, af, path, server)
        except asyncio.TimeoutError:
            self.n["late"] += 1
            self._late_mark(job)
            self._miss("late")
            _tlog("phone_probe", time.time() - job.t0, kind="late")
            raise
        except _fs.Throttled:
            if not af.done():
                self._late_mark(job)
            _tlog("phone_probe", time.time() - job.t0, kind="late_refused")
            raise


# ------------------------------------------------------------------ registry
_SESS = {}
_SESS_LOCK = threading.Lock()


def _prune():
    cut = time.time() - SESSION_TTL
    for k, s in list(_SESS.items()):
        if s.t0 < cut:
            s.close()
            _SESS.pop(k, None)


def session(kit, create=True):
    """The session for a kit id, made on first sight (the page's poll and its /base race,
    and either may arrive first). None when the flag is off, the id is malformed, or the
    table is full. A CLOSED session is kept until its TTL so a late poll gets 410 instead
    of creating a fresh session and waiting on it."""
    if not ON or not kit or not _KIT_ID.match(kit):
        return None
    with _SESS_LOCK:
        s = _SESS.get(kit)
        if s is None and create:
            _prune()
            if len(_SESS) >= MAX_SESSIONS:
                return None
            s = _SESS[kit] = PhoneSession(kit)
        return s


def bind(kit):
    """For /base: the open session this scan's probes should go to, or None."""
    s = session(kit)
    if s is None or s.closed:
        return None
    return s


def release(s):
    if s is not None:
        s.close()


def drop(kit):
    """APPLYALL 2026-09-29. Close and forget a session no scan ever bound (ratelimit.probe_ok,
    only with ADDIFY_RATE_LIMIT=enforce). Frees its table slot now, not after SESSION_TTL."""
    with _SESS_LOCK:
        s = _SESS.pop(kit, None)
    if s is not None:
        s.close()


def health():
    out = {"on": ON, "v": PROTOCOL, "conc": CONC, "sr": SR, "max_secs": MAX_SECS}
    if ON and HUNT:
        out["hunt"] = True                    # NAMING.md: the page may send a kit on hunts
    return out


# ------------------------------------------------------------------ HTTP
def _q1(q, k):
    return ((q.get(k) or [""])[0] or "").strip()


def http_next(q):
    """GET /probes/next?kit=<id>&wait=<s>
    200 + raw PCM body (X-Probe-Id, X-Probe-Sr, X-Probe-Secs) / 204 nothing yet /
    410 scan over / 404 feature off or bad id."""
    s = session(_q1(q, "kit"))
    if s is None:
        return 404, [], b""
    try:
        wait = float(_q1(q, "wait") or 15)
    except ValueError:
        wait = 15.0
    got = s.next_job(wait)
    if got == "closed":
        return 410, [], b""
    if got is None:
        return 204, [], b""
    with s._cv:
        pcm, got.pcm = got.pcm, None          # the only reference goes out on the wire
    if pcm is None:                           # withdrawn between claim and write
        return 204, [], b""
    return 200, [("X-Probe-Id", got.id), ("X-Probe-Sr", str(SR)),
                 ("X-Probe-Secs", str(got.secs))], pcm


def http_result(q, body):
    """POST /probes/result?kit=<id>  {"id": <probe id>, "r": <bridge JSON>}"""
    s = session(_q1(q, "kit"), create=False)
    if s is None:
        return 404, {"ok": False, "error": "no such scan"}
    try:
        d = json.loads(body.decode("utf-8"))
    except Exception:
        return 400, {"ok": False, "error": "bad json"}
    pid = d.get("id") if isinstance(d, dict) else None
    if not isinstance(pid, str) or not _PROBE_ID.match(pid):
        return 400, {"ok": False, "error": "bad probe id"}
    r = d.get("r")
    if isinstance(r, str):                    # the native side may hand back the raw line
        try:
            r = json.loads(r)
        except Exception:
            r = None
    ok = s.post_result(pid, _clean_answer(r))
    return 200, {"ok": ok}
