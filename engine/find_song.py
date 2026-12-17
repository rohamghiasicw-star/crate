#!/usr/bin/env python3
"""Name the song inside a TikTok "original sound", and say how it was edited.

The bit that makes this work on TikTok specifically:

  1. TikTok's page embeds a JSON blob containing music.playUrl - a direct mp3 of
     the ISOLATED audio track. No auth, no signed headers.
  2. Shazam's own web endpoint (amp.shazam.com) takes a signature and needs no
     API key. shazamio computes the signature locally.
  3. Shazam breaks somewhere between 1.15x and 1.18x speed, and TikTok's typical
     "sped up" edit is 1.25-1.3x - just past it. So when a straight match fails,
     re-pitch the audio and retry. The factor that finally hits tells you how the
     edit was made, which is the answer to "is it sped up or slowed".

Usage:  python3 find_song.py <tiktok url> [more urls...]
"""
import asyncio, contextvars, json, re, subprocess, sys, tempfile, os, urllib.parse, urllib.request
import urllib.error   # APPLYALL 2026-09-29: _PinnedRedirect

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122.0 Safari/537.36")

# WHICH SHAZAM. shazamio is the default and the only backend that answers on this Mac.
# "shazamkit" routes through shazamkit_bridge/ShazamBridge.app (Apple's sanctioned
# ShazamKit, the launch-blocker fix in ADDIFY-PLAN.md) and needs a build signed with an
# Apple Developer Program identity - README.md in that folder has the evidence. Unknown
# values fail HERE, at import, so a typo in the env never silently runs the wrong backend.
#
# THE CHOICE LIVES IN A FILE TOO, NOT ONLY IN THE ENVIRONMENT (2026-09-25). An env-only flag
# does not survive the engine's own restarts: tunnel_watchdog.sh relaunches server.py with
# exactly IG_LOCAL_SESSION, BIND and CRATE_TIMING, so the first watchdog restart after a
# hand-set CRATE_SHAZAM_BACKEND=shazamkit would put the engine back on shazamio with nobody
# told. `shazam_backend.txt` next to this file (one word) is read when the env var is unset.
# No file = shazamio, so shipping this changes nothing until someone writes the file.
# The env var still wins when set, so a lab can pin a backend without touching the file.
# /health reports the live value and where it came from.
SHAZAM_BACKEND_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "shazam_backend.txt")


def _backend_choice():
    env = (os.environ.get("CRATE_SHAZAM_BACKEND") or "").strip()
    if env:
        return env, "env"
    try:
        with open(SHAZAM_BACKEND_FILE) as f:
            v = f.read().strip().lower()   # "ShazamKit" must not stop the engine starting
        if v:
            return v, "file"
    except OSError:
        pass
    return "shazamio", "default"


SHAZAM_BACKEND, SHAZAM_BACKEND_FROM = _backend_choice()
if SHAZAM_BACKEND not in ("shazamio", "shazamkit"):
    raise RuntimeError("shazam backend %r (from %s); expected 'shazamio' or 'shazamkit'"
                       % (SHAZAM_BACKEND, SHAZAM_BACKEND_FROM))
SHAZAMKIT_BRIDGE = os.environ.get("CRATE_SHAZAMKIT_BRIDGE", os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "shazamkit_bridge", "ShazamBridge.app",
    "Contents", "MacOS", "ShazamBridge"))
# Per-call ceiling for the bridge subprocess. Its own 20 s semaphore is a backstop; this is
# the number that matters, and the sweep's wait_for (SHAZAM_TIMEOUT 3.5 / SWEEP_PROBE 3.0)
# is tighter still. Measured on this Mac: 0.28-0.41 s to the token-service refusal, so a
# real match will land somewhere above that and below shazamio's 2.4 s worst. Re-measure on
# an entitled machine before touching either engine timeout.
SHAZAMKIT_TIMEOUT = float(os.environ.get("CRATE_SHAZAMKIT_TIMEOUT", 6.0))
# SHAZAMKIT ANSWERS WHERE SHAZAMIO GOES SILENT, AND THE ENGINE IS BUILT ON THE SILENCE.
# The speed logic assumes the shazamio contract: a hit's skew sits inside the +-6% band
# server.py trusts (0.04 <= |freqskew| <= 0.06), and anything further off is found by the
# counter-speed sweep, which only runs when the as-posted probe MISSES. ShazamKit matched
# the as-posted probe at timeSkew -0.100/-0.100/-0.100/+0.079 on the 2026-09-24 batch
# (#3, #18, #29, #43), so the sweep never ran, the band threw the skew away, `rate`
# stayed 1.0 and all four read "as posted" where shazamio read slowed/sped up. Past this
# skew the adapter answers what shazamio would have: no match at this rate. The sweep then
# names the speed exactly as it does on the default backend. 0.07 is shazamio's window as
# the same batch brackets it on the SAME master id: it did answer at +0.063 (#28, both
# backends' winning probe at rate 1.2, track 76818886) and did not return the master at
# +0.079 or -0.100 (#43, #3, #18, #29). 0.06, server.py's band edge, would also drop the
# #28 hit that both backends agree on.
SHAZAMKIT_MAX_SKEW = float(os.environ.get("CRATE_SHAZAMKIT_MAX_SKEW", 0.07))

# Try a straight match first, then counter-speed. 1/1.25 = 0.80 and 1/1.3 = 0.77
# undo the two most common TikTok "sped up" presets; 1.25 undoes a slowed edit.
SWEEP = [
    (1.00, "as posted"),
    (0.80, "sped up ~1.25x"),
    (0.77, "sped up ~1.30x"),
    (0.85, "sped up ~1.18x"),
    (0.90, "sped up ~1.11x"),
    (1.25, "slowed ~0.80x"),
    (1.15, "slowed ~0.87x"),
]


def fetch(url, binary=False, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read() if binary else r.read().decode("utf-8", "replace")


try:
    import ratelimit as _RL          # APPLYALL 2026-09-29: the host rule; off unless set
except Exception:                    # never take the engine down for it
    _RL = None


class _PinnedRedirect(urllib.request.HTTPRedirectHandler):
    """APPLYALL 2026-09-29, ADDIFY_STRICT_LINKS: every redirect hop must stay on http(s)
    tiktok.com / instagram.com, so a short link cannot bounce the engine onto another host."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _RL.url_ok(newurl):
            raise urllib.error.HTTPError(newurl, code, "redirect off the allowlist",
                                         headers, fp)
        return urllib.request.HTTPRedirectHandler.redirect_request(
            self, req, fp, code, msg, headers, newurl)


def resolve(url):
    """Follow vt.tiktok.com short links, which is what Share actually gives you."""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    if _RL is not None and _RL.STRICT_LINKS:      # APPLYALL 2026-09-29
        if not _RL.url_ok(url):
            raise RuntimeError("link not readable")
        with urllib.request.build_opener(_PinnedRedirect).open(req, timeout=30) as r:
            out = r.geturl()
        if not _RL.url_ok(out):
            raise RuntimeError("link not readable")
        return out
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.geturl()


def scrape_music(url):
    """Pull the isolated audio track + sound metadata out of the page JSON."""
    html = fetch(url)
    m = re.search(
        r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise RuntimeError("page JSON blob not found (TikTok changed the page, or we got a wall)")
    data = json.loads(m.group(1))
    item = data["__DEFAULT_SCOPE__"]["webapp.video-detail"]["itemInfo"]["itemStruct"]
    mus = item.get("music") or {}
    return {
        "playUrl": mus.get("playUrl"),
        "sound_title": mus.get("title"),
        "sound_author": mus.get("authorName"),
        "is_original": mus.get("original"),
        "duration": mus.get("duration"),
        "desc": (item.get("desc") or "")[:90],
        "creator": (item.get("author") or {}).get("uniqueId"),
    }


def duration_of(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", path], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        return 0.0


def windows_for(dur, span=20):
    """Sport edits and storytime clips bury the song at the END behind commentary
    or a voiceover, so sampling only the first seconds misses it. Walk the clip."""
    if dur <= span + 1:
        return [0.0]
    offs, t = [], 0.0
    while t + 5 < dur:
        offs.append(round(t, 1))
        t += span * 0.75          # overlap, so a drop never lands on a seam
    # the tail is where the payoff usually is, so try it early
    tail = max(0.0, dur - span)
    if tail not in offs:
        offs.append(round(tail, 1))
    offs.sort(key=lambda o: abs(o - tail))   # end first, then outwards
    return offs[:6]


def cut(src, dst, offset, rate, span=20, kept=False):
    """Re-pitch (speed and pitch together, like a nightcore edit) so we can undo one.
    kept=True (CRATE_TEMPO_KEPT): change the TEMPO only (atempo), to undo an edit that was
    slowed or sped with its key kept, which a resample probe can never undo."""
    if rate == 1.0:
        af = []
    elif kept:
        af = ["-af", "atempo=%f" % rate]
    else:
        af = ["-af", "asetrate=44100*%f,aresample=44100" % rate]
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(offset), "-i", src,
                    "-t", str(span)] + af + ["-ac", "1", "-ar", "44100", dst], check=True)


# SHAZAM RELAYS 2026-10-01 (Roham: "find a way to avoid rate limit"). Shazam throttles each data-
# centre IP to about 5 lookups a minute. CRATE_SHAZAM_PROXIES lists HTTP relays (small droplets
# running tinyproxy, open to this server's IP only); lookups go round-robin across the server's
# own IP plus every relay, so each IP stays inside its own budget. Unset = direct only, as before.
# The pacer's CRATE_SHAZAM_PACE_N is set to 5 x (relays + 1) alongside it.
import itertools as _it, threading as _shz_thr
_SHZ_ROUTES = [""] + [u.strip() for u in (os.environ.get("CRATE_SHAZAM_PROXIES") or "").split(",") if u.strip()]
_SHZ_CYCLE = _it.cycle(_SHZ_ROUTES)
_SHZ_LOCK = _shz_thr.Lock()


def _shazam_route():
    with _SHZ_LOCK:
        return next(_SHZ_CYCLE)


# The route (index into _SHZ_ROUTES) the paced pacer picked for the probe now being sent, or None
# (then the round-robin above picks, as before). Set by _paced_shazamio around its send.
_ROUTE_CV = contextvars.ContextVar("addify_shazam_route", default=None)


def _route_url(ri):
    if ri is not None and 0 <= ri < len(_SHZ_ROUTES):
        return _SHZ_ROUTES[ri]
    return _shazam_route()


async def _shazam_shazamio(path):
    from shazamio import Shazam
    route = _shazam_route()
    out = await (Shazam().recognize(path, proxy=route) if route else Shazam().recognize(path))
    return _shazamio_answer(out, path)


# SERVER SHAZAM KEEPS ITS MATCH OFFSET (CRATE_SHZ_MOFF, shz-moff-1217, default on). Shazam's
# answer carries matches[0].offset, the track time the query matched at, and this mapping used
# to drop it, so a scan with no phone (web, Android, harness, an admin re-run) never got a SEEK
# plan and every candidate was scored on its first 20 s. Everyday Bro without the phone: the clip
# starts 6.4 s into the song, every head read sat at fp 0.625-0.644, and the section reads that
# separate the right upload (0.924-0.943) from the crowned one (0.880) never ran.
# shazamio_core signs only the MIDDLE SHZ_SEG_S seconds of a longer probe, so its offset is the
# track time at (dur - 10) / 2 s into the probe, not at its start. Measured on Everyday Bro (track
# time of the clip's start 6.38 s, from the phone's ShazamKit): a 6.5 s probe read 0.00 s late, 10 s
# 0.00, 12 s 1.00, 16 s 3.00, 18.5 s 4.25 (= (dur - 10) / 2 every time); corrected, 12 s windows at
# clip 0 / 6 / 12 s land at 6.38 / 12.38 / 18.38 against the phone's 6.38 / 12.385 / 18.378. The
# corrected value rides as `srv_moff`, read by the SEEK plan only (seek_hit_row): the name vote
# (VOTE_OFFSET) and POSTED_EXACT still see the server's answers exactly as before.
SHZ_MOFF = (os.environ.get("CRATE_SHZ_MOFF") or "1").strip().lower() not in ("0", "false", "no", "off")
SHZ_SEG_S = 10.0


def _wav_secs(path):
    try:
        import wave
        with wave.open(path, "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except Exception:
        return None


def _shazamio_moff(ms, path):
    """CRATE_SHZ_MOFF: the track time at the START of the probe at `path`, or None."""
    if not (SHZ_MOFF and ms and path):
        return None
    try:
        mo = ms[0].get("offset")
        dur = _wav_secs(path)
        if mo is None or not dur:
            return None
        ts = ms[0].get("timeskew")
        ts = float(ts) if ts is not None and abs(float(ts)) < 0.2 else 0.0
        return round(float(mo) - max(0.0, (dur - SHZ_SEG_S) / 2.0) * (1.0 + ts), 3)
    except (TypeError, ValueError, AttributeError):
        return None


def _shazamio_answer(out, path=None):
    """shazamio's raw response -> the probe answer (None = not in the catalogue). `path` is the
    probe wav (CRATE_SHZ_MOFF reads its length to place the match offset at the probe start)."""
    tr = (out or {}).get("track")
    if not tr:
        return None
    # frequencyskew = exact pitch deviation vs Shazam's master (speed - 1),
    # reliable within about +-5%. The trustworthy "is this actually sped/slowed"
    # signal - far better than comparing against a random re-pitched re-upload.
    ms = (out or {}).get("matches") or []
    # KEEP THE COVER SHAZAM ALREADY HANDED US. It rides along in the same response we
    # have already paid for, and throwing it away meant the result screen fell back to a
    # generated gradient sleeve on every track iTunes does not carry - which is most
    # bootlegs and slowed edits, i.e. exactly the tracks this product exists to name.
    # Roham, on seeing one: "a real cover would've been nice so it doesn't look gimmicky",
    # while Shazam's own page for that same track was showing the real artwork.
    # coverarthq first, coverart second; both are plain https URLs on Shazam's CDN.
    _img = tr.get("images") or {}
    ans = {"title": tr.get("title"), "artist": tr.get("subtitle"),
           "url": tr.get("url"), "key": tr.get("key"),
           "art": _img.get("coverarthq") or _img.get("coverart") or None,
           "freqskew": ms[0].get("frequencyskew") if ms else None,
           "timeskew": ms[0].get("timeskew") if ms else None}
    _sm = _shazamio_moff(ms, path)
    if _sm is not None:
        ans["srv_moff"] = _sm
    return ans


async def _shazam_shazamkit(path):
    """Same answer shape as _shazam_shazamio, from Apple's ShazamKit via the bridge.

    One subprocess per probe, no daemon of our own: the bridge is ~0.03 s to launch and
    shazamd (Apple's) is the long-lived part. Serialised by the caller's Semaphore(1)
    exactly like shazamio - ShazamKit's rate limits are unpublished, so we assume the
    same concurrency rule until measured otherwise.
    """
    if not os.path.exists(SHAZAMKIT_BRIDGE):
        # Fail loud. A silent fall-back to shazamio would make a "ShazamKit is live"
        # claim unfalsifiable, and that claim is the whole point of the flag.
        raise RuntimeError("CRATE_SHAZAM_BACKEND=shazamkit but no bridge at %s "
                           "(run engine/shazamkit_bridge/build.sh)" % SHAZAMKIT_BRIDGE)
    proc = await asyncio.create_subprocess_exec(
        SHAZAMKIT_BRIDGE, path,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=SHAZAMKIT_TIMEOUT)
    except asyncio.TimeoutError:
        # Kill our child, then re-raise so the sweep's own wait_for/t_sink logic sees the
        # same TimeoutError it gets from a stalled shazamio call and re-fires the probe.
        proc.kill()
        raise
    except asyncio.CancelledError:
        # The caller's wait_for (SHAZAM_TIMEOUT 3.5 < this 6.0) and FingerprintJob.cancel()
        # arrive here as a cancel, not a timeout: kill the child too, or it outlives us.
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        raise
    if proc.returncode != 0 or not out.strip():
        raise RuntimeError("shazamkit bridge exit %s: %s" % (
            proc.returncode, (err or out or b"").decode("utf-8", "replace").strip()[:300]))
    _j = json.loads(out.decode("utf-8").splitlines()[-1])
    if PROBE_LOG:
        _probe_meta_put(path, _j)
    return _kit_hit(_j)


# FAST-NAME 5 (CRATE_PROBE_LOG, default off). The bridge's own timings for the probe that
# cut `path`, handed to crate_engine's shazam_probe row (which pops it by path). Read-only
# logging: the hit dict the engine reads is untouched. Bounded so a probe that never pops
# (a timeout) cannot grow it.
PROBE_LOG = os.environ.get("CRATE_PROBE_LOG", "").strip().lower() not in (
    "", "0", "false", "no", "off")
PROBE_META = {}


def _probe_meta_put(path, j):
    try:
        if len(PROBE_META) > 512:
            PROBE_META.clear()
        PROBE_META[path] = {"t_total": j.get("t_total"), "t_sig": j.get("t_signature"),
                            "reason": None if j.get("matched") else j.get("reason")}
    except Exception:
        pass


def _kit_hit(r, backend="shazamkit"):
    """A ShazamKit answer (the bridge's JSON line) as the hit shape every consumer reads.

    Shared by the Mac bridge and the phone (phone_probes.py), which POSTs the same JSON
    line, so one ShazamKit answer maps to one engine hit whichever device produced it."""
    if not r.get("matched"):
        # no_match is a real "not in the catalog" answer -> None, same as shazamio.
        # error (today: ShazamCore 102 from an unentitled build) is NOT a no-match; raise
        # so the probe log says why instead of quietly reading as "song not found".
        if r.get("reason") == "no_match":
            return None
        raise RuntimeError("shazamkit bridge: %s %s/%s %s" % (
            r.get("reason"), r.get("domain"), r.get("code"), r.get("error", "")))
    sid = r.get("shazam_id") or None
    # frequencySkew: Apple defines 0.05 as "the query plays at 105 Hz where the original
    # plays at 100 Hz", i.e. query/reference - 1, the same sign and scale server.py assumes
    # for shazamio's frequencyskew (speed = 1 + skew). No flip, no rescale.
    fs = r.get("frequency_skew")
    fs = float(fs) if fs is not None else None
    # timeSkew: not a SHMatchedMediaItem property, but ShazamKit's webURL carries it
    # (...&timeSkew=-0.020357788&...). Same convention: (1 + timeSkew) / sweep rate matched
    # the bass-robust speed_measured to 0.5% on #5, #9, #12, #27, #30 and #31.
    ts = _url_timeskew(r.get("web_url"))
    skews = [abs(x) for x in (fs, ts) if x is not None]
    if skews and max(skews) > SHAZAMKIT_MAX_SKEW:
        return None       # outside shazamio's window: let the counter-speed sweep answer
    return {"title": r.get("title") or None, "artist": r.get("artist") or None,
            "url": r.get("web_url") or (sid and "https://www.shazam.com/track/%s" % sid),
            "key": sid,
            "freqskew": fs if fs is not None else ts,
            # crate_engine's mashup tempo-gap test reads this (a difference, so only the
            # scale matters); None there silently drops it to the run-count vote.
            "timeskew": ts,
            "offset_in_master": r.get("offset_seconds"),
            "backend": backend}


def _url_timeskew(u):
    try:
        return float(urllib.parse.parse_qs(urllib.parse.urlsplit(u or "").query)["timeSkew"][0])
    except (KeyError, IndexError, ValueError):
        return None


# SHAZAMKIT AS THE THROTTLE VALVE (2026-09-25, launch week). Roham: "Shazamkit is live ... use
# it and add it". Measured on 14 note clips + the 4-clip gate: ShazamKit as the PRIMARY is 2
# better (#8 right song, #25 real credit), 3 worse (#27 wrong song, #36 loses Winning and
# the Nonstop vocals, #43 loses the speed), gate unchanged. So shazamio stays first for
# accuracy, and ShazamKit answers any probe shazamio cannot: an error (the 429 wall when many
# testers scan at once) or no answer inside SHAZAMIO_SOFT seconds (a throttled call hangs).
# A plain "no match" is an answer and is NOT retried, so healthy scans are untouched.
SHAZAMKIT_FALLBACK = os.environ.get("CRATE_SHAZAMKIT_FALLBACK", "1") != "0"
SHAZAMIO_SOFT = float(os.environ.get("CRATE_SHAZAMIO_SOFT", 2.0))


# ON-DEVICE SHAZAMKIT (2026-09-27, docs/SHAZAMKIT-ON-DEVICE.md). The iPhone that started the
# scan answers its probes with Apple's ShazamKit; the engine keeps everything else. server.py
# binds the scan's phone_probes.PhoneSession here for the length of one /base call, and
# because asyncio tasks and FingerprintJob's loop copy the context they were started from,
# every probe of that scan and no other sees it. Unset (the default, and always unless
# CRATE_PHONE_PROBES=1 and the page asked) = the server path below, byte for byte.
PHONE = contextvars.ContextVar("addify_phone_session", default=None)


def probe_ceiling(default):
    """The engine's per-probe wait_for. The phone's round trip needs more than shazamio's
    3.0-3.5 s, so a healthy phone session raises it; a degraded one (every probe back on
    the server backend) and every scan without a phone keep the engine's own number."""
    ph = PHONE.get()
    if ph is None or ph.degraded is not None:
        return default
    return max(default, ph.ceiling)


def phone_degraded():
    """True while a phone scan has fallen back to the server backend: the engine then runs
    its probes one at a time, as it does for shazamio."""
    ph = PHONE.get()
    return ph is not None and ph.degraded is not None


async def shazam(path):
    ph = PHONE.get()
    if ph is not None:
        return await ph.shazam(path, _shazam_server)
    return await _shazam_server(path)


async def _shazam_server(path):
    # Dispatch only. Name, signature and return keys are what crate_engine imports and
    # what server.py reads (url, freqskew), so consumers never learn which backend ran.
    if SHAZAM_BACKEND == "shazamkit":
        return await _shazam_shazamkit(path)
    if SHAZAMKIT_FALLBACK and os.path.exists(SHAZAMKIT_BRIDGE):
        try:
            return await asyncio.wait_for(_shazam_shazamio(path), timeout=SHAZAMIO_SOFT)
        except Exception:
            hit = await _shazam_shazamkit(path)
            if hit:
                hit["backend"] = "shazamkit-fallback"
            return hit
    return await _shazam_shazamio(path)


# ------------------------------------------------ SHAZAM PACING, ONE SERVER (server-kit)
# CRATE_SHAZAM_PACE=1, shazamio only. Unset (the Mac, ShazamKit) = none of this runs and
# shazam_call() below is exactly the old probe: asyncio.wait_for(shazam(path), timeout).
#
# WHAT SHAZAM ALLOWS ONE IP, measured from a datacenter box 2026-09-27 (server-kit README):
# amp.shazam.com answered 22 calls back to back, then HTTP 429 to every call until its minute
# was up, then took calls again. It is a count per 60 s window, not a bucket that refills
# while you wait: a burst of 22 bought nothing more for the rest of that minute, and the
# 429s themselves cost nothing. A kyks-type sweep makes about 21-24 probes, so a pacer that
# lets a burst through and then fails is exactly how kyks came back "No match" on an idle
# box (HOSTING-VERIFY). One 429 still came back at 20 a rolling 60.5 s under load, so the
# default is 18 a rolling 61 s. So:
#   * at most PACE_N calls in any rolling PACE_WINDOW_S, which keeps every 60 s window of
#     Shazam's under its 22 whatever its phase;
#   * a probe with no free slot WAITS for one, outside its own timeout, capped per probe
#     (PACE_MAX_WAIT_S) and per scan (PACE_SCAN_WAIT_S); the oldest scan goes first, so
#     under load scans finish one after another instead of all running late together;
#   * one shazamio client per call with retries OFF (its default quietly retries a 429 for
#     up to 60 s, which turned a throttle into a stall and then a "No match");
#   * a real 429 (or 5xx) holds every probe for PACE_429_BACKOFF_S (doubling while they
#     repeat), then that probe tries once more;
#   * so does ANY other refusal (a 403, a 404, a body that is not JSON) and any network
#     failure (DNS, connect, reset): a blocked or unreachable Shazam is not "not in the
#     catalogue", so it can never read as a miss (SERVER-VERIFY-1 S5);
#   * a probe that times out stays what it always was to the engine (a stall it may re-fire),
#     but it is counted on the scan, and a scan that found nothing after a Shazam timeout is
#     answered "busy", not "No match" (server.py _phase1);
#   * what we could not get past raises Throttled and is counted on the scan
#     (SCAN / scan_begin), and server.py answers that scan "busy, try again": never
#     "No match", never a crown, never cached;
#   * DEADLINE (server.py sets it per request): a scan may wait for slots as long as its
#     probe still goes out PACE_TAIL_S before the request's deadline, instead of a fixed
#     PACE_SCAN_WAIT_S. kyks alone needs about 55 s of waiting for its 19th-21st probes
#     (21 probes > 18 a window), so a fixed 62 s left it 7 s of slack and any other scan in
#     the same minute turned it into "busy" (SERVER-VERIFY-1 S6). The deadline keeps the
#     whole /base answer under the edge's patience instead.
import collections as _collections
import contextvars as _contextvars
import threading as _threading
import time as _time

PACE = (os.environ.get("CRATE_SHAZAM_PACE", "0").strip() == "1"
        and SHAZAM_BACKEND == "shazamio")
PACE_N = int(os.environ.get("CRATE_SHAZAM_PACE_N", 18))
PACE_WINDOW_S = float(os.environ.get("CRATE_SHAZAM_PACE_WINDOW_S", 61))
PACE_MAX_WAIT_S = float(os.environ.get("CRATE_SHAZAM_PACE_MAX_WAIT_S", 58))
PACE_SCAN_WAIT_S = float(os.environ.get("CRATE_SHAZAM_PACE_SCAN_WAIT_S", 62))
PACE_429_BACKOFF_S = float(os.environ.get("CRATE_SHAZAM_429_BACKOFF_S", 4))
PACE_TAIL_S = float(os.environ.get("CRATE_SHAZAM_PACE_TAIL_S", 6))
# FIX 4 round 3 (issue #11, 2026-11-04): PROBE, DON'T PREDICT. Shazam's limit for one address,
# measured on the test box one call at a time (lab-k4r3/meas w1-w3): a burst of 5 to 7 answers,
# then 429s, and the room comes back anywhere from 3 s to 62 s later (w1: one answer 34 s after
# the first call, then refused to 62 s; w2: one answer 3 s after the first 429; w3: refused to
# 62 s, then one call every 10 s got 11 of 12 answered; 2026-11-01: 6 answered, then 6 more 17 s
# later). No fixed window fits all of them. Round 2 learned "5 a minute" from a 429 and stopped
# scans on that prediction before asking: Born To Die went out with 0 calls 36 s after another
# clip and was named from a comment, where Shazam answered 6 in the same spot. So with one route
# (no CRATE_SHAZAM_PROXIES) nothing is predicted: calls go until Shazam refuses one; after a 429
# the next call waits PACE_429_BACKOFF_S, and while Shazam keeps refusing, ONE call at a time
# (a canary) goes every PACE_PROBE_S, every other probe waiting behind it, until Shazam answers.
# Whether a scan keeps waiting through refusals is the scan's own call (scan["patient"], set by
# server.py); a scan that does not wait stops at its second refusal, as on release-next.
# CRATE_SHAZAM_PROBE_S=0 = the old doubling back-off on one route too.
PACE_PROBE_S = float(os.environ.get("CRATE_SHAZAM_PROBE_S", "5") or 0)
PACE_MAX_TRIES = 64                       # refusals one probe may wait through (deadline caps it first)


class Throttled(RuntimeError):
    """Shazam would not take this probe (refused or unreachable twice, or no slot inside
    the wait cap).
    NOT a "no match". A plain RuntimeError, so the engine's probe code logs it as a probe
    error exactly like any other; the scan record is what tells server.py.
    `why` ("slot", "http 429", ...) is what the scan record gets when this probe is the one
    that marks the scan (ZERO_BUSY: a phone backup call raises it unmarked, see shazam_call)."""

    def __init__(self, msg="", why=None):
        RuntimeError.__init__(self, msg)
        self.why = why


class _Refused(Exception):
    def __init__(self, status):
        Exception.__init__(self, "shazam http %s" % status)
        self.status = status


# The scan this probe belongs to. server.py sets a fresh dict at the start of a scan; asyncio
# copies it into every task the fingerprint starts (FingerprintJob's thread included), and
# the dict is shared, so every probe of that scan counts into it. None outside a scan.
SCAN = _contextvars.ContextVar("addify_scan", default=None)
# When the request this scan answers must be answered by (epoch seconds), or None. server.py
# sets it in the request's thread before the scan starts; scan_begin copies it.
DEADLINE = _contextvars.ContextVar("addify_deadline", default=None)


# True while server.py runs a forced scan (?nocache=1): its probes skip the answer memo below.
FORCED = _contextvars.ContextVar("addify_scan_forced", default=False)


def scan_begin():
    # answered: calls Shazam itself answered for this scan (memo hits are counted apart).
    # FIX 4, set by server.py: patient = True, False or a callable: does this scan keep waiting
    # for Shazam's room through refusals (round 3), or stop at its second refusal? wait_t0: since
    # when this scan has been waiting for Shazam without an answer (a refusal or a slot wait
    # started it, its next answer ends it; /progress "sw").
    d = {"t0": _time.time(), "sent": 0, "waited": 0.0, "throttled": 0, "http429": 0,
         "timeouts": 0, "why": None, "deadline": DEADLINE.get(), "memo": 0,
         "forced": bool(FORCED.get()), "answered": 0, "patient": False,
         "wait_t0": None, "refused": 0}
    SCAN.set(d)
    return d


def _patient(scan):
    """FIX 4 round 3: should this scan's probe keep waiting through Shazam's refusals?"""
    p = (scan or {}).get("patient")
    try:
        return bool(p()) if callable(p) else bool(p)
    except Exception:
        return False


def shazam_waiting(scan):
    """Seconds this scan has been waiting for Shazam without an answer, or 0.0 (/progress)."""
    t = (scan or {}).get("wait_t0")
    return max(0.0, _time.time() - t) if t else 0.0


def _wait_mark(scan, t=None):
    if scan is not None and not scan.get("wait_t0"):
        scan["wait_t0"] = t or _time.time()


# SHAZAM ANSWER MEMO (Fix 4, issue #11, 2026-11-01). Shazam lets one datacenter IP make about 5
# lookups a minute (test box tlog 10-14..10-31: 5 or 6 answered calls in the 61 s before 108 of
# the 127 refusals). A scan answered "busy" had usually been answered on most of its windows
# already, and its retry (the page's quiet retry, Try again, the same clip shared again) asked
# Shazam for every one of them again, out of the same minute that had just run out. Paced mode
# only: an answer Shazam itself gave (a hit, or a real "not in the catalogue") is kept for
# CRATE_SHAZAM_MEMO_S seconds (default 1200, 0 = off), keyed by the probe's own signature, and a
# probe with the same signature gets that answer back without a pacer slot or a Shazam call.
# Same signature, same answer, so nothing the sweep decides can change. Never kept: a refusal, a
# timeout, a phone's ShazamKit answer (client input stays with its own scan). A forced scan
# (nocache) neither reads nor fills it. A signature is a fingerprint, not audio (hard rules).
MEMO_S = float(os.environ.get("CRATE_SHAZAM_MEMO_S", "1200") or 0)
MEMO_MAX = int(os.environ.get("CRATE_SHAZAM_MEMO_MAX", "4000") or 4000)
_MEMO = _collections.OrderedDict()            # key -> (time kept, answer)
_MEMO_LOCK = _threading.Lock()


def _memo_key(sig):
    try:
        import hashlib
        s = sig.signature
        return "%s:%d" % (hashlib.sha1(s.uri.encode("utf-8")).hexdigest(), int(s.samples))
    except Exception:
        return None


def _memo_get(key):
    """-> (answer, True) for a kept answer, else (None, False)."""
    if not key or MEMO_S <= 0:
        return None, False
    with _MEMO_LOCK:
        v = _MEMO.get(key)
        if v is None:
            return None, False
        if _time.time() - v[0] > MEMO_S:
            _MEMO.pop(key, None)
            return None, False
        return (dict(v[1]) if isinstance(v[1], dict) else v[1]), True


def _memo_put(key, ans):
    if not key or MEMO_S <= 0 or not (ans is None or isinstance(ans, dict)):
        return
    with _MEMO_LOCK:
        _MEMO[key] = (_time.time(), dict(ans) if isinstance(ans, dict) else None)
        _MEMO.move_to_end(key)
        while len(_MEMO) > MEMO_MAX:
            _MEMO.popitem(last=False)


def retry_hint(lo=2.0, hi=75.0):
    """Seconds until a retry of a Shazam-busy scan can get its next call out, for the busy
    answer's retry_after: when the pacer next has a slot (PACE_N a window, and the 429 hold,
    which on one route is the next canary's time), plus 1 s. Nothing predicts when Shazam has
    room (round 3), so the hint is short; the retried scan reuses every answer it already had
    (the memo) and waits inside its own ask for the room. None when pacing is off."""
    if not PACE:
        return None
    with _PACER.lock:
        now = _time.time()
        at = _PACER._slot_at(now, 0)
    return int(round(min(hi, max(lo, at - now + 1.0))))


def pace_waited():
    """Seconds this scan has spent waiting for Shazam slots (0.0 when pacing is off). The
    engine's sweep and mashup clocks subtract it: queueing is not a stall."""
    d = SCAN.get() if PACE else None
    return d["waited"] if d else 0.0


# SHAZAM ROUTE HEALTH (2026-12-13, CRATE_SHAZAM_ROUTE_HEALTH, default ON, only with 2+ routes).
# With 11 relays the old pacer still treated Shazam as ONE address: routes went round-robin blind,
# and a single 429 from any one relay put a hold on EVERY route (4 s, doubling to 30 s while
# refusals repeated), while the other 11 routes sat idle. Live tlog 2026-12-13 06:54 UTC
# (ZSGhWKp1J, idle box, in_window 5): 7 calls, 6 refused, the pacer's hold reached 30 s and the
# scan answered busy "no Shazam slot for 30s (cap 10s)"; its retry 70 s later did the same. Measured
# from the live box the same day: one relay answered 5 calls 0.6 s apart, then 429, while the next
# relay answered at once, and the refused relay had room again 15-30 s later. So the limit is per
# address and short, and one refusal says nothing about the other routes. Here:
#   * every route keeps its own state: calls in its own rolling ROUTE_WINDOW_S (at most ROUTE_N,
#     under the 5 measured), a cool-down after a refusal (ROUTE_COOL_S, doubling while that route
#     keeps refusing, ROUTE_COOL_MAX_S cap), a longer one after a network failure (ROUTE_NET_COOL_S
#     doubling to ROUTE_NET_COOL_MAX_S: a dead relay is ejected, then re-tried now and then), a
#     short one after a timeout, and a success score that heals with time (ROUTE_SCORE_HALF_S);
#   * each probe takes the free route with the best score, least recently used first, so a burst
#     spreads over every address before any address gets a second call;
#   * a refusal cools THAT route only; the probe's retry goes straight out on another free route,
#     no global hold. Only when every route is cooling or full does a probe wait (for the first one
#     to free up), inside the same per-probe / per-scan / deadline caps as before;
#   * a probe that is not patient gives up after refusals from ROUTE_TRIES routes (one route: 2,
#     as before), so a scan is busy only when several addresses refused it in a row;
#   * every call is logged (tlog "shazam_route": route index, outcome, seconds) and /health "pace"
#     carries per-route counts, so the next look at relay health reads data, not guesses.
# CRATE_SHAZAM_ROUTE_HEALTH=0 = the old blind round-robin and global hold, byte for byte.
ROUTE_HEALTH = (os.environ.get("CRATE_SHAZAM_ROUTE_HEALTH", "1").strip() != "0")
ROUTE_N = int(os.environ.get("CRATE_SHAZAM_ROUTE_N", "4") or 4)
ROUTE_WINDOW_S = float(os.environ.get("CRATE_SHAZAM_ROUTE_WINDOW_S", "61") or 61)
ROUTE_COOL_S = float(os.environ.get("CRATE_SHAZAM_ROUTE_COOL_S", "20") or 20)
ROUTE_COOL_MAX_S = float(os.environ.get("CRATE_SHAZAM_ROUTE_COOL_MAX_S", "120") or 120)
ROUTE_NET_COOL_S = float(os.environ.get("CRATE_SHAZAM_ROUTE_NET_COOL_S", "30") or 30)
ROUTE_NET_COOL_MAX_S = float(os.environ.get("CRATE_SHAZAM_ROUTE_NET_COOL_MAX_S", "600") or 600)
ROUTE_TIMEOUT_COOL_S = float(os.environ.get("CRATE_SHAZAM_ROUTE_TIMEOUT_COOL_S", "8") or 0)
ROUTE_SCORE_HALF_S = float(os.environ.get("CRATE_SHAZAM_ROUTE_SCORE_HALF_S", "600") or 600)
ROUTE_TRIES = max(2, int(os.environ.get("CRATE_SHAZAM_ROUTE_TRIES", "3") or 3))

# ZERO SHAZAM BUSY (2026-12-16, CRATE_SHAZAM_ZERO_BUSY, default ON; "0" = every line below is the
# 4e43e7a behaviour). Roham: "there needs to be 0 errors". Live tlog Wed 10 to Tue 15 Dec 2026, every
# scan that ended rate_limited on Shazam, read probe by probe (findings/zero-shazam-busy-2026-12-16.md):
#   * "timeout" (all 5 busy answers since route health went live, 13 Dec 20:54 UTC): the phone's
#     first ShazamKit probes came back after ANSWER_TIMEOUT (7.0 s; their answers landed 7.2-18 s),
#     the probe raised a stall, the window was re-asked and ANSWERED (phone or server, 633 of 633
#     server calls answered since route health), and the scan, a real "not in Shazam", still said
#     busy because scan["timeouts"] never forgot the stall. Here a stall counts only while its
#     window has no answer (open_timeouts), and a server call that times out is re-sent on
#     another route (ROUTE_TIMEOUT_TRIES) before it is a stall at all.
#   * "http 429" / "slot" (all before route health): one route's refusal held every route, so the
#     scan ran out of patience. Route health fixed the cause; here a routed probe also never gives
#     up while its scan's deadline allows (patient: server.py _wait_for_shazam), and waits for a
#     route by the deadline alone, not the old 58 s per-probe cap.
#   * a single no-match scan with no phone waited 51.6 s at 35 calls (Dg8yPprRA22, 15 Dec 02:33):
#     CRATE_SHAZAM_PACE_N=35 was set for 7 routes; with 12 routes the per-route caps (ROUTE_N each)
#     are the real limit, so the global cap is at least ROUTE_N x routes (_pace_n).
ZERO_BUSY = os.environ.get("CRATE_SHAZAM_ZERO_BUSY", "1").strip() != "0"
ROUTE_TIMEOUT_TRIES = int(os.environ.get("CRATE_SHAZAM_ROUTE_TIMEOUT_TRIES", "2") or 0)
# The server call a phone probe falls back to keeps the engine's own probe timeout, not the
# phone's longer ceiling (a stalled route is re-sent on another one instead of waited out).
SERVER_BACKUP_S = float(os.environ.get("CRATE_SHAZAM_BACKUP_TIMEOUT_S", "3.5") or 3.5)
# Called as TLOG(stage, secs, **kw) when set (crate_engine sets it to its tlog). None = no rows.
TLOG = None


def _routed():
    """Route health is on: pacing on, the flag on, and more than one route to choose from."""
    return PACE and ROUTE_HEALTH and len(_SHZ_ROUTES) > 1


def _pace_n():
    """ZERO_BUSY: the global calls-a-window cap. With route health the per-route caps are the
    real limit, so the global one never sits below them (live had 35 for 12 routes x 4 = 48)."""
    if ZERO_BUSY and _routed():
        return max(PACE_N, ROUTE_N * len(_SHZ_ROUTES))
    return PACE_N


def _wkey(meta):
    """A probe's window, (offset, rate), or None when the caller gave none."""
    if isinstance(meta, (tuple, list)) and len(meta) == 2 and None not in meta:
        try:
            return (round(float(meta[0]), 2), round(float(meta[1]), 3))
        except (TypeError, ValueError):
            return None
    return None


def _window_stalled(scan, meta):
    if scan is None:
        return
    k = _wkey(meta)
    if k is None:
        scan["to_nometa"] = int(scan.get("to_nometa") or 0) + 1
    else:
        scan.setdefault("to_open", {})[k] = _time.time()


def _window_answered(scan, meta):
    k = _wkey(meta)
    if scan is not None and k is not None:
        (scan.get("to_open") or {}).pop(k, None)


def open_timeouts(scan):
    """How many of this scan's stalls are still unanswered. ZERO_BUSY: a window that stalled
    and was later answered (the engine's re-fire, the server behind a late phone, another
    route) is an answer, not a stall. Off: every stall ever counted, as before."""
    if scan is None:
        return 0
    if not ZERO_BUSY:
        return int(scan.get("timeouts") or 0)
    return len(scan.get("to_open") or {}) + int(scan.get("to_nometa") or 0)


def _route_kind(status):
    """A refusal's status -> 429 / 'net' / 'other' (route bookkeeping)."""
    if status == 429:
        return 429
    if isinstance(status, str) and status.startswith("net"):
        return "net"
    return "other"


class _Routes(object):
    """Per-route health. Every method runs with _PACER.lock held."""

    def __init__(self):
        self.r = []

    def _all(self):
        while len(self.r) < len(_SHZ_ROUTES):
            self.r.append({"sent": _collections.deque(), "cool_until": 0.0, "fails": 0,
                           "net_fails": 0, "last": 0.0, "score": 1.0, "score_t": 0.0,
                           "ok": 0, "r429": 0, "net": 0, "other": 0, "to": 0, "lat": None})
        return self.r[:len(_SHZ_ROUTES)]

    @staticmethod
    def _score(st, now):
        """Success score in [0, 1]; what was lost heals by half every ROUTE_SCORE_HALF_S."""
        if st["score"] < 1.0 and st["score_t"]:
            k = 0.5 ** (max(0.0, now - st["score_t"]) / ROUTE_SCORE_HALF_S)
            return 1.0 - (1.0 - st["score"]) * k
        return st["score"]

    def _set_score(self, st, now, v):
        st["score"], st["score_t"] = max(0.0, min(1.0, v)), now

    @staticmethod
    def _free_at(st, now):
        while st["sent"] and st["sent"][0] <= now - ROUTE_WINDOW_S:
            st["sent"].popleft()
        at = max(now, st["cool_until"])
        n = len(st["sent"])
        if n >= ROUTE_N:
            at = max(at, st["sent"][n - ROUTE_N] + ROUTE_WINDOW_S)
        return at

    def pick(self, now):
        """-> (index of the free route to use, now) or (None, when the first route frees up)."""
        best, best_key, first = None, None, None
        for i, st in enumerate(self._all()):
            at = self._free_at(st, now)
            first = at if first is None else min(first, at)
            if at <= now:
                key = (-round(self._score(st, now), 1), st["last"], i)
                if best_key is None or key < best_key:
                    best, best_key = i, key
        if best is not None:
            return best, now
        return None, (first if first is not None else now)

    def take(self, i, now):
        st = self._all()[i]
        st["sent"].append(now)
        st["last"] = now

    def report(self, i, kind, now, lat=None):
        """kind: 'ok', 429, 'net', 'other' or 'timeout'. -> seconds this route now cools."""
        if i is None or not (0 <= i < len(_SHZ_ROUTES)):
            return 0.0
        st = self._all()[i]
        sc = self._score(st, now)
        cool = 0.0
        if kind == "ok":
            st["ok"] += 1
            st["fails"] = st["net_fails"] = 0
            self._set_score(st, now, 0.8 * sc + 0.2)
            if lat is not None:
                st["lat"] = round(lat if st["lat"] is None else 0.7 * st["lat"] + 0.3 * lat, 3)
        elif kind == "timeout":
            st["to"] += 1
            self._set_score(st, now, 0.8 * sc)
            cool = ROUTE_TIMEOUT_COOL_S
        elif kind == "net":
            st["net"] += 1
            st["net_fails"] += 1
            self._set_score(st, now, 0.5 * sc)
            cool = min(ROUTE_NET_COOL_MAX_S, ROUTE_NET_COOL_S * 2 ** (st["net_fails"] - 1))
        else:
            st["r429" if kind == 429 else "other"] += 1
            st["fails"] += 1
            self._set_score(st, now, 0.8 * sc)
            cool = min(ROUTE_COOL_MAX_S, ROUTE_COOL_S * 2 ** (st["fails"] - 1))
        if cool > 0:
            st["cool_until"] = max(st["cool_until"], now + cool)
        return cool

    def free_now(self, now):
        return sum(1 for st in self._all() if self._free_at(st, now) <= now)

    def snapshot(self, now):
        out = []
        for i, st in enumerate(self._all()):
            self._free_at(st, now)
            out.append({"i": i, "ok": st["ok"], "r429": st["r429"], "net": st["net"],
                        "other": st["other"], "to": st["to"], "in_window": len(st["sent"]),
                        "cool_s": round(max(0.0, st["cool_until"] - now), 1),
                        "score": round(self._score(st, now), 2), "lat": st["lat"]})
        return out


def _route_log(ri, kind, secs, cool=0.0):
    f = TLOG
    if f is None or ri is None:
        return
    try:
        f("shazam_route", secs, r=ri, st=kind, cool=round(cool, 1))
    except Exception:
        pass


class _Pacer(object):
    def __init__(self):
        self.lock = _threading.Lock()
        self.sent = _collections.deque()      # when each recent call went out
        self.hold_until = 0.0                 # 429 back-off: nobody sends before this
        self.bad_run = 0                      # 429/5xx in a row
        self.canary = False                   # FIX 4 round 3: a call sent into a refusal run is out
        self.canary_t = 0.0
        self.stall_t0 = None                  # when the current run of 429s began (one route)
        self.waiters = {}                     # ticket -> (priority, ticket)
        self.seq = 0
        self.routes = _Routes()               # SHAZAM ROUTE HEALTH (used only when _routed())
        self.stats = {"sent": 0, "waited_probes": 0, "wait_s": 0.0, "throttled": 0,
                      "http429": 0, "http5xx": 0, "http4xx": 0, "net_err": 0,
                      "timeouts": 0, "last_wait": 0.0, "last_429": None, "last_err": None,
                      "memo_hits": 0, "canaries": 0, "last_stall_s": None, "max_stall_s": 0.0}

    def _probing(self):
        """One route, PACE_PROBE_S on, and Shazam's last answer was a refusal: one call at a
        time until it answers again (FIX 4 round 3)."""
        return PACE_PROBE_S > 0 and len(_SHZ_ROUTES) == 1 and self.bad_run > 0

    def _slot_at(self, now, k, n=None):
        """When the (k+1)-th next free slot opens (k=0: the next one), with at most n calls
        (default PACE_N) in any PACE_WINDOW_S, and none before the 429 hold ends."""
        while self.sent and self.sent[0] <= now - PACE_WINDOW_S:
            self.sent.popleft()
        if n is None:
            n = _pace_n()
        base = max(now, self.hold_until)
        i = len(self.sent) + k - n
        if i < 0:
            return base
        if i >= len(self.sent):              # more waiters than a window holds: an estimate
            last = self.sent[-1] if self.sent else now
            return max(base, last + PACE_WINDOW_S * (1 + (i - len(self.sent)) // n))
        return max(base, self.sent[i] + PACE_WINDOW_S)

    async def acquire(self, scan, pick=None):
        """Wait for a slot. ROUTE HEALTH: `pick` (a dict) gets "route", the route to send on."""
        prio = scan["t0"] if scan else _time.time()
        with self.lock:
            self.seq += 1
            me = (prio, self.seq)
            self.waiters[me] = me
        t_in = _time.time()
        try:
            while True:
                with self.lock:
                    now = _time.time()
                    ahead = sum(1 for w in self.waiters if w < me)
                    at = self._slot_at(now, ahead)
                    ri = None
                    if _routed():
                        ri, r_at = self.routes.pick(now)
                        at = max(at, r_at)
                    if self._probing() and self.canary and now - self.canary_t < 15.0:
                        # FIX 4 round 3: a call already went out into Shazam's refusals; the
                        # rest wait for its answer (expires after 15 s: a probe that timed out)
                        at = max(at, now + 0.25)
                    if ahead == 0 and at <= now and (ri is not None or not _routed()):
                        del self.waiters[me]
                        if ri is not None:
                            self.routes.take(ri, now)
                        if pick is not None:
                            pick["route"] = ri
                        if self._probing():
                            self.canary, self.canary_t = True, now
                            self.stats["canaries"] += 1
                        self.sent.append(now)
                        w = now - t_in
                        self.stats["sent"] += 1
                        self.stats["last_wait"] = round(w, 2)
                        if w > 0.05:
                            self.stats["waited_probes"] += 1
                            self.stats["wait_s"] = round(self.stats["wait_s"] + w, 2)
                        if scan is not None:
                            scan["sent"] += 1
                            scan["waited"] += w
                        return w
                    cap = PACE_MAX_WAIT_S
                    if scan is not None and scan.get("deadline"):
                        # ZERO_BUSY: the scan's deadline is the only cap (a slower answer beats busy)
                        cap = (scan["deadline"] - PACE_TAIL_S - t_in) if ZERO_BUSY else \
                            min(cap, scan["deadline"] - PACE_TAIL_S - t_in)
                    elif scan is not None:
                        cap = min(cap, PACE_SCAN_WAIT_S - scan["waited"])
                    if at - t_in > cap:
                        del self.waiters[me]
                        self.stats["throttled"] += 1
                        raise Throttled("no Shazam slot for %.0fs (cap %.0fs)"
                                        % (at - t_in, max(0.0, cap)), why="slot")
                    nap = min(0.25, max(0.02, at - now))
                    if at - now > 0.5:
                        _wait_mark(scan, t_in)      # /progress "sw": this scan waits on Shazam
                await asyncio.sleep(nap)
        except BaseException:
            with self.lock:
                self.waiters.pop(me, None)
            raise

    def answered(self, t_sent=None, ri=None):
        with self.lock:
            if ri is not None:
                self.routes.report(ri, "ok", _time.time(),
                                   lat=(_time.time() - t_sent) if t_sent else None)
            self.bad_run = 0
            self.canary = False
            if self.stall_t0 is not None:     # how long Shazam's last run of 429s lasted
                st = round(_time.time() - self.stall_t0, 1)
                self.stats["last_stall_s"] = st
                self.stats["max_stall_s"] = max(self.stats["max_stall_s"], st)
                self.stall_t0 = None

    def refused(self, status, scan, ri=None):
        with self.lock:
            now = _time.time()
            self.bad_run += 1
            hold = min(30.0, PACE_429_BACKOFF_S * (2 ** (self.bad_run - 1)))
            until = now + hold
            self.canary = False
            if ri is not None:
                # ROUTE HEALTH: only the route that refused cools; no hold on the other routes
                hold = self.routes.report(ri, _route_kind(status), now)
                until = 0.0
            if PACE_PROBE_S > 0 and len(_SHZ_ROUTES) == 1:
                # FIX 4 round 3: one address. Nothing tells when Shazam has room again (3 to 62 s
                # measured), so ask: the first retry after the old back-off, then one call every
                # PACE_PROBE_S while it keeps refusing (acquire lets one out at a time)
                hold = PACE_429_BACKOFF_S if self.bad_run == 1 else PACE_PROBE_S
                until = now + hold
                if status == 429 and self.stall_t0 is None:
                    self.stall_t0 = now
            self.hold_until = max(self.hold_until, until)
            if scan is not None:              # FIX 4 round 3: Shazam itself refused this scan
                scan["refused"] = scan.get("refused", 0) + 1
            if status == 429:
                self.stats["http429"] += 1
                self.stats["last_429"] = int(_time.time())
                if scan is not None:
                    scan["http429"] += 1
            elif isinstance(status, int) and status >= 500:
                self.stats["http5xx"] += 1
            elif isinstance(status, int):
                self.stats["http4xx"] += 1
            else:
                self.stats["net_err"] += 1
            self.stats["last_err"] = "%s at %d" % (status, int(_time.time()))
        return hold

    def route_timeout(self, ri):
        with self.lock:
            return self.routes.report(ri, "timeout", _time.time())

    def snapshot(self):
        with self.lock:
            now = _time.time()
            self._slot_at(now, 0)
            out = dict(self.stats)
            if _routed():
                out["routes"] = self.routes.snapshot(now)
                out["routes_free"] = self.routes.free_now(now)
            out.update(in_window=len(self.sent), waiting=len(self.waiters),
                       limit=_pace_n(), window_s=PACE_WINDOW_S,
                       hold_s=round(max(0.0, self.hold_until - now), 1),
                       probing=self._probing())      # FIX 4 round 3: one call at a time now
            return out


_PACER = _Pacer()


def pace_stats():
    return _PACER.snapshot() if PACE else None


def _oneshot_shazam():
    """A Shazam client whose HTTP layer makes ONE request and reports any refusal (HTTP 4xx
    or 5xx, or a body that is not JSON) as _Refused instead of retrying it behind our back
    (shazamio's default: 20 attempts, 60 s) or handing the engine an empty "no match"."""
    from shazamio import Shazam
    from shazamio.interfaces.client import HTTPClientInterface
    import aiohttp

    class _OneShot(HTTPClientInterface):
        async def request(self, method, url, *args, **kwargs):
            # SHAZAM RELAYS: the paced probes come through here, so the round-robin route is
            # picked per request (this server's IP, then each CRATE_SHAZAM_PROXIES relay).
            # SHAZAM ROUTE HEALTH: the pacer picked a healthy route for this probe (_ROUTE_CV).
            route = _route_url(_ROUTE_CV.get())
            if route:
                kwargs["proxy"] = route
            async with aiohttp.ClientSession() as s:
                async with s.request(method.upper(), url, **kwargs) as resp:
                    if resp.status >= 400:
                        raise _Refused(resp.status)
                    try:
                        return await resp.json(content_type=None)
                    except Exception:
                        raise _Refused("not json")
    return Shazam(http_client=_OneShot())


def _scan_throttled(scan, why):
    if scan is not None:
        scan["throttled"] += 1
        scan["why"] = scan["why"] or why


async def shazam_call(path, timeout, meta=None):
    """ONE Shazam probe as the engine makes it. Pacing off: the old line, unchanged.
    `meta` (offset, rate) is only recorded with the answer (_count_hit)."""
    if not PACE:
        return await asyncio.wait_for(shazam(path), timeout=timeout)
    scan = SCAN.get()
    if scan is not None and scan["throttled"]:
        # This scan already lost a probe, so it will answer "busy" whatever the rest say:
        # spend no more of the IP's Shazam budget and no more of the user's time on it.
        raise Throttled("scan already throttled (%s)" % scan["why"], why=scan["why"])
    ph = PHONE.get()
    if ph is not None:
        # ON-DEVICE SHAZAMKIT on the server (server-kit S4). The phone that started this
        # scan answers the probe with Apple's ShazamKit, which costs none of this IP's 18
        # calls a minute. Only a probe the phone does not answer (unclaimed, an error, a
        # degraded session) falls back to the paced shazamio path below, so phones without
        # build 15+ get exactly what they got before. A phone that answered late is a stall
        # to the engine, like a shazamio timeout, and is counted on the scan the same way.
        # ZERO_BUSY: the server call behind the phone is a BACKUP. It does not mark the scan
        # throttled when Shazam refuses it (the phone may still answer, phone_probes HEDGE);
        # only a probe that neither the phone nor the server answered marks it, here.
        n0 = scan.get("timeouts", 0) if scan is not None else 0
        _bt = min(timeout, SERVER_BACKUP_S) if ZERO_BUSY else timeout
        try:
            hit = await ph.shazam(
                path, lambda p: _paced_shazamio(p, _bt, scan, mark=not ZERO_BUSY))
        except asyncio.TimeoutError:
            if scan is not None and scan.get("timeouts", 0) == n0:
                _scan_timeout(scan)
            _window_stalled(scan, meta)
            raise
        except Throttled as e:
            if ZERO_BUSY:
                _scan_throttled(scan, e.why or "slot")
                if scan is not None:
                    scan["wait_t0"] = None
            raise
        _window_answered(scan, meta)
        return _count_hit(scan, hit, meta)
    try:
        hit = await _paced_shazamio(path, timeout, scan)
    except asyncio.TimeoutError:
        _window_stalled(scan, meta)
        raise
    _window_answered(scan, meta)
    return _count_hit(scan, hit, meta)


def _count_hit(scan, hit, meta=None):
    """NAMING.md 2026-09-30: every answer a probe of this scan got back, phone or shazamio (a
    title, or "" for a real no-match), with the probe's (offset, rate), so a scan throttled
    later can tell a song two windows agreed on from one window read at two speeds (server.py
    _name_fallback, ADDIFY_NAME_FALLBACK). Paced mode only; errors never get here."""
    if scan is not None and (hit is None or isinstance(hit, dict)):
        off, rate = (meta if isinstance(meta, (tuple, list)) and len(meta) == 2 else (None, None))
        scan.setdefault("hits", []).append(
            {"t": str((hit or {}).get("title") or "")[:200], "off": off, "rate": rate,
             # server.py _nf_split: (1 + timeskew) / rate is the clip's speed this answer implies
             "sk": (hit or {}).get("timeskew")})
    return hit


async def _paced_shazamio(path, timeout, scan, mark=True):
    """shazamio under the pacer: signature, a slot, one request, one retry on a refusal (the
    retry waits out the hold in acquire()). FIX 4 round 3: a `patient` scan (server.py) keeps
    retrying through refusals, one canary call every PACE_PROBE_S on one route, until Shazam
    answers or the wait passes the scan's deadline (Throttled "slot"); any other scan stops at
    the second refusal, as on release-next. Nothing stops a probe before Shazam refused it.
    mark=False (ZERO_BUSY, a phone probe's backup call): a Throttled raised here does not mark
    the scan; shazam_call marks it only if the phone does not answer either.
    ZERO_BUSY: a call that times out on a route is re-sent on another healthy route, up to
    ROUTE_TIMEOUT_TRIES times while the scan's deadline allows, before it is a stall."""
    import aiohttp
    shz = _oneshot_shazam()
    loop = asyncio.get_event_loop()
    t0 = loop.time()
    # The signature is local work (no request), so it runs before the slot is taken and
    # inside the probe's own timeout, as it always did. The wait for a slot sits between
    # the two and is not charged to the timeout.
    rec = getattr(shz, "core_recognizer", None)
    send = getattr(shz, "send_recognize_request_v2", None)
    sig = None
    if rec is not None and send is not None:
        try:
            sig = await asyncio.wait_for(rec.recognize_path(path), timeout=timeout)
        except asyncio.TimeoutError:
            _scan_timeout(scan)
            raise
    sig_s = loop.time() - t0
    mkey = None
    if sig is not None and MEMO_S > 0 and not (scan or {}).get("forced"):
        mkey = _memo_key(sig)
        ans, kept = _memo_get(mkey)
        if kept:                         # Shazam already answered this exact window: no call
            with _PACER.lock:
                _PACER.stats["memo_hits"] += 1
            if scan is not None:
                scan["memo"] = scan.get("memo", 0) + 1
            return ans
    to_retries = 0
    for attempt in range(1, PACE_MAX_TRIES + 1):
        pick = {}
        try:
            await _PACER.acquire(scan, pick)
        except Throttled:
            ans, got = await _audd_try(path, scan)      # CRATE_AUDD (default off)
            if got:
                return ans
            if mark:
                _scan_throttled(scan, "slot")
            if scan is not None:
                scan["wait_t0"] = None
            raise
        ri = pick.get("route")           # ROUTE HEALTH: the route picked for this call, or None
        t_sent = _time.time()
        left = max(0.5, timeout - sig_s) if attempt == 1 else timeout
        tok = _ROUTE_CV.set(ri)
        try:
            try:
                if sig is not None:
                    out = await asyncio.wait_for(send(sig=sig), timeout=left)
                else:
                    out = await asyncio.wait_for(shz.recognize(path), timeout=left)
            except asyncio.TimeoutError:     # an OSError on 3.11+: must not read as "net"
                raise
            except (aiohttp.ClientError, OSError) as e:
                raise _Refused("net %s" % type(e).__name__)
        except asyncio.TimeoutError:
            with _PACER.lock:
                _PACER.canary = False    # no answer either way: the next probe may ask
            if ri is not None:
                _route_log(ri, "timeout", _time.time() - t_sent, _PACER.route_timeout(ri))
            _scan_timeout(scan)          # the engine's stall path; server.py sees the count
            # ZERO_BUSY: one stalled route says nothing about the others (the timed-out route
            # now cools ROUTE_TIMEOUT_COOL_S); re-send on another while the deadline allows
            if (ZERO_BUSY and ri is not None and to_retries < ROUTE_TIMEOUT_TRIES
                    and attempt < PACE_MAX_TRIES and not _past_deadline(scan, timeout)):
                to_retries += 1
                continue
            raise
        except _Refused as e:
            cool = _PACER.refused(e.status, scan, ri)
            if ri is not None:
                _route_log(ri, e.status, _time.time() - t_sent, cool)
            _wait_mark(scan)
            # one route: a first ask stops at its 2nd refusal; ROUTE HEALTH: after refusals from
            # ROUTE_TRIES routes (each retry goes out on another, healthy route)
            if attempt >= (ROUTE_TRIES if ri is not None else 2) + to_retries and (
                    attempt >= PACE_MAX_TRIES or not _patient(scan)):
                ans, got = await _audd_try(path, scan)  # CRATE_AUDD (default off)
                if got:
                    return ans
                if scan is not None:
                    scan["wait_t0"] = None
                with _PACER.lock:
                    _PACER.stats["throttled"] += 1
                _why = "http %s" % e.status if isinstance(e.status, int) else str(e.status)
                if mark:
                    _scan_throttled(scan, _why)
                raise Throttled("shazam refused twice (%s)" % e.status if ri is None else
                                "shazam refused on %d routes (%s)" % (attempt, e.status),
                                why=_why)
            continue                     # the retry waits out the hold in acquire()
        finally:
            _ROUTE_CV.reset(tok)
        if ri is not None:
            _route_log(ri, "ok", _time.time() - t_sent)
        _PACER.answered(t_sent, ri)
        if scan is not None:
            scan["answered"] = scan.get("answered", 0) + 1
            scan["wait_t0"] = None       # an answer: this scan is not waiting any more
        ans = _shazamio_answer(out, path)
        _memo_put(mkey, ans)
        return ans


# AUDD FALLBACK (2026-12-13, CRATE_AUDD, default OFF, no key wired: a paid service is Roham's call).
# Only where a probe is about to give up on Shazam (refused on ROUTE_TRIES routes, or no slot inside
# its caps), the same cut window goes to AudD (api.audd.io, licensed, ~12 s window). Its answer comes
# back in the probe's hit shape with backend "audd" and no skews (AudD gives none), so the sweep's
# speed reading never rests on it. Capped per scan (CRATE_AUDD_PER_SCAN, default 2) and per hour
# (CRATE_AUDD_PER_HOUR, default 30) so a bad Shazam day has a ceiling on spend. Never memoised.
# Any AudD failure (no token, error code, timeout) = the old Throttled, unchanged.
# Needs CRATE_AUDD=1 AND CRATE_AUDD_TOKEN. Price (2026-12-13, audd.io): 300 free, then $5/month
# for 1,000. findings/shazam-routes-2026-12-13.md has the accuracy run on the regression clips.
AUDD = os.environ.get("CRATE_AUDD", "0").strip() == "1"
AUDD_TOKEN = (os.environ.get("CRATE_AUDD_TOKEN") or "").strip()
AUDD_URL = os.environ.get("CRATE_AUDD_URL", "https://api.audd.io/")
AUDD_TIMEOUT_S = float(os.environ.get("CRATE_AUDD_TIMEOUT_S", "6") or 6)
AUDD_PER_SCAN = int(os.environ.get("CRATE_AUDD_PER_SCAN", "2") or 0)
AUDD_PER_HOUR = int(os.environ.get("CRATE_AUDD_PER_HOUR", "30") or 0)
_AUDD_SENT = _collections.deque()
_AUDD_LOCK = _threading.Lock()


def _audd_answer(js):
    """AudD's JSON -> (answer, True) for a match (hit shape) or a real no-match (None);
    (None, False) for an error (never a no-match)."""
    if not isinstance(js, dict) or js.get("status") != "success":
        return None, False
    r = js.get("result")
    if not r:
        return None, True
    if not isinstance(r, dict) or not r.get("title"):
        return None, False
    return {"title": r.get("title"), "artist": r.get("artist"), "url": r.get("song_link"),
            "key": None, "art": None, "freqskew": None, "timeskew": None,
            "backend": "audd"}, True


async def _audd_call(path):
    """One AudD request for this wav. -> (answer, True) or (None, False)."""
    import aiohttp
    with open(path, "rb") as f:
        data = f.read()
    form = aiohttp.FormData()
    form.add_field("api_token", AUDD_TOKEN)
    form.add_field("file", data, filename=os.path.basename(path), content_type="audio/wav")
    async with aiohttp.ClientSession() as s:
        async with s.post(AUDD_URL, data=form,
                          timeout=aiohttp.ClientTimeout(total=AUDD_TIMEOUT_S)) as resp:
            if resp.status >= 400:
                return None, False
            return _audd_answer(await resp.json(content_type=None))


async def _audd_try(path, scan):
    """CRATE_AUDD: ask AudD for a probe Shazam would not take. -> (answer, True) or (None, False)."""
    if not (AUDD and AUDD_TOKEN and path):
        return None, False
    if scan is not None and AUDD_PER_SCAN >= 0 and scan.get("audd", 0) >= AUDD_PER_SCAN:
        return None, False
    now = _time.time()
    with _AUDD_LOCK:
        while _AUDD_SENT and _AUDD_SENT[0] <= now - 3600:
            _AUDD_SENT.popleft()
        if AUDD_PER_HOUR >= 0 and len(_AUDD_SENT) >= AUDD_PER_HOUR:
            return None, False
        _AUDD_SENT.append(now)
    if scan is not None:
        scan["audd"] = scan.get("audd", 0) + 1
    t0 = _time.time()
    try:
        ans, ok = await asyncio.wait_for(_audd_call(path), timeout=AUDD_TIMEOUT_S + 1)
    except Exception as e:
        ans, ok = None, False
        _audd_log(t0, "error %s" % type(e).__name__, None)
        return None, False
    _audd_log(t0, "ok" if ok else "error", ans)
    if ok and scan is not None:
        scan["audd_answered"] = scan.get("audd_answered", 0) + 1
    return ans, ok


def _audd_log(t0, st, ans):
    f = TLOG
    if f is None:
        return
    try:
        f("audd_probe", _time.time() - t0, st=st, hit=bool(ans),
          title=str((ans or {}).get("title") or "")[:120])
    except Exception:
        pass


def _past_deadline(scan, need):
    """True when a call of `need` seconds sent now would end inside the scan's last
    PACE_TAIL_S (or past its deadline). No deadline = never."""
    d = (scan or {}).get("deadline")
    return bool(d) and _time.time() + float(need or 0) > d - PACE_TAIL_S


def _scan_timeout(scan):
    with _PACER.lock:
        _PACER.stats["timeouts"] += 1
    if scan is not None:
        scan["timeouts"] = scan.get("timeouts", 0) + 1


async def identify(url):
    print("\n" + "=" * 68)
    print(url)
    try:
        full = resolve(url)
        if full != url:
            print("  short link ->", full.split("?")[0])
        info = scrape_music(full)
    except Exception as e:
        print("  FAILED to read page:", e)
        return

    print("  sound credit : %s - %s   (original=%s)"
          % (info["sound_title"], info["sound_author"], info["is_original"]))
    print("  video        : %s" % info["desc"])
    if not info["playUrl"]:
        print("  no playUrl on the page")
        return

    tmp = tempfile.mkdtemp()
    raw = os.path.join(tmp, "a.mp3")
    try:
        open(raw, "wb").write(fetch(info["playUrl"], binary=True, timeout=60))
        print("  audio        : %.0f KB of isolated sound track" % (os.path.getsize(raw) / 1024))
    except Exception as e:
        print("  audio fetch failed:", e)
        return

    dur = duration_of(raw)
    offs = windows_for(dur)
    print("  length       : %.0fs -> probing %d windows at %s"
          % (dur, len(offs), ", ".join("%.0fs" % o for o in offs)))

    # Straight match across every window first: it's the common case and cheap.
    # Only then start undoing speed edits, which multiplies the work.
    tried = 0
    for rate, label in SWEEP:
        for off in offs:
            wav = os.path.join(tmp, "w%s_%s.wav" % (off, rate))
            try:
                cut(raw, wav, off, rate)
                hit = await shazam(wav)
                tried += 1
            except Exception as e:
                print("  %-16s @%-5.0fs error: %s" % (label, off, str(e)[:40]))
                continue
            if hit:
                print("\n  *** FOUND *** (after %d probes)" % tried)
                print("      song   : %s" % hit["title"])
                print("      artist : %s" % hit["artist"])
                print("      edit   : %s" % label)
                print("      at     : %.0fs into the sound" % off)
                if hit.get("url"):
                    print("      shazam : %s" % hit["url"])
                return hit
        print("  %-16s no match across %d windows" % (label, len(offs)))

    print("\n  no match: %d probes, every window at every speed" % tried)
    return None


async def main():
    for u in sys.argv[1:]:
        await identify(u)

if __name__ == "__main__":
    asyncio.run(main())
