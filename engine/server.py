#!/usr/bin/env python3
"""Crate engine (local). Paste a TikTok or Instagram reel -> the exact track.

A browser can't do this itself: TikTok/Instagram send no CORS on their audio, and
Instagram needs your login. So the page (local or on GitHub Pages) calls this
local server, which does the whole job:

  1. get the isolated/clip audio + the platform's own sound credit
       TikTok    - page JSON  (music.playUrl, no auth)
       Instagram - media API with your local Chrome login (ig.py)
  2. Shazam with a counter-speed sweep -> the BASE song, and how it was pitched
  3. the base song isn't the answer when it's a hoodtrap / slowed / remix edit, so
     search SoundCloud AND YouTube and verify each candidate against the real clip
     audio -> the EXACT upload, with a link, not just a same-titled result

Run:  python3 server.py            # -> http://127.0.0.1:8788
"""
import asyncio, json, math, os, queue, re, sys, tempfile, threading, time, unicodedata, uuid
import contextvars
from concurrent.futures import ThreadPoolExecutor, TimeoutError as _cf_timeout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote

import crate_engine as E
import corrections as CX      # X-TO-FIX 2026-09-29: corrections store, fix queue, X alerts
import wrong_song
import speed_from_master
import links as L
import find_song as FS
import phone_probes as P     # on-device ShazamKit, off unless CRATE_PHONE_PROBES=1
import phone_fetch as PF     # the phone reads the Instagram reel, off unless CRATE_PHONE_FETCH=1
import push as PUSH          # one notification when a hunt the user left ends, off unless CRATE_PUSH=1
import onbflags as ONBF       # ONBOARDING 1214: the Try-it onboarding, off unless CRATE_ONB_TRYIT=owners|1
import electric as ELECTRIC          # ELECTRIC 1230: the new icon's purples through the whole page (CRATE_ELECTRIC)
import metacfg as METACFG     # META KEYS: /cfg/meta, {} unless CRATE_META_APP_ID + CRATE_META_CLIENT_TOKEN are set
# APPLYALL 2026-09-29: per-client limits, strict link check, internal pages closed. All off
# unless ADDIFY_RATE_LIMIT / ADDIFY_STRICT_LINKS / ADDIFY_CLOSE_INTERNAL are set.
import ratelimit as RL
import vidcache as VC          # SPEED FIX 1: the video key and what a saved answer may be
import owners as OWN          # OWNER LOCK 2026-12-11: which requests come from Roham or Konnor
import sharelink as SL         # SEND TO A FRIEND 2026-12-15: addify.app/s/<id>, the friend's page for one find
RL.configure(tlog=E.tlog)     # rl_seen / rl_refuse rows, only when CRATE_TIMING is set
import find_song as _FS

# ---------------------------------------------------------------- ONE-SERVER PROFILE (server-kit)
# The Linux server (one box, one IP, a quick tunnel in front; ~/addify-harness/server-kit).
# Each switch is read from the environment and every one is OFF when unset, which is the
# Mac: no gate, no drain, no pacing, and every request path below runs exactly as before.
# ADDIFY_SCAN_SLOTS  heavy scan halves at once (/base, /find, /edits, /edits/stream, /listen).
#                    A /base that parks a hunt keeps its slot for that hunt's /edits/stream.
#                    "auto" = one per 2.5 vCPU (8 vCPU -> 3, 1 vCPU -> 1): a starved hunt loses
#                    its downloads to their timeouts and can crown a lesser upload, so the cap
#                    follows the CPU (HOSTING-DATACENTER: about 110 vCPU-s per scan).
_SLOTS_ENV = (os.environ.get("ADDIFY_SCAN_SLOTS", "0") or "0").strip().lower()
SCAN_SLOTS = (max(1, int(round((os.cpu_count() or 1) / 2.5))) if _SLOTS_ENV == "auto"
              else int(_SLOTS_ENV))
SCAN_QUEUE_MAX = int(os.environ.get("ADDIFY_SCAN_QUEUE_MAX", "8") or 8)
SCAN_QUEUE_WAIT_S = float(os.environ.get("ADDIFY_SCAN_QUEUE_WAIT_S", "20") or 20)
EDITS_WAIT_S = float(os.environ.get("ADDIFY_EDITS_WAIT_S", "120") or 120)
EDITS_RESERVE_S = float(os.environ.get("ADDIFY_EDITS_RESERVE_S", "45") or 45)
BUSY_RETRY_S = int(os.environ.get("ADDIFY_BUSY_RETRY_S", "20") or 20)
# FIX 4 round 2 (issue #11): a /base (or /find) the gate turned away (its line was full, or it
# waited SCAN_QUEUE_WAIT_S without a slot) keeps its place in the line for ADDIFY_QUEUE_PLACE_S:
# the page asks again after ADDIFY_PLACE_RETRY_S and that ask rejoins the line where it left,
# ahead of everyone who came after it, and past the line's SCAN_QUEUE_MAX cap. Keyed by the clip
# (a second person on the same clip joins the first one's scan anyway). Hunts, background jobs
# and /listen keep the old rules. 0 = off.
QUEUE_PLACE_S = float(os.environ.get("ADDIFY_QUEUE_PLACE_S", "180") or 0)
PLACE_RETRY_S = int(os.environ.get("ADDIFY_PLACE_RETRY_S", "3") or 3)
# FIX 4: requests from these User-Agent prefixes are background jobs (`batch`), like a request
# that sends X-Addify-Batch: 1: they never take the gate's last free slot. Comma-separated.
# addify-prewarm = prewarm.py (which also sends the header). X-Addify-Batch: 0 makes any request
# a user scan again. Round 3: the server kit's appflow.py is NOT on this list. regress.sh runs it
# on a server's own engine to measure what a user gets, up to 3 clips at once; as a background
# job a 2-slot box held those clips to 1 slot and queued the rest, so the gate measured a line
# no user stands in. A run that should yield to users sends X-Addify-Batch: 1 (appflow --batch).
BATCH_UAS = tuple(u.strip() for u in (os.environ.get("ADDIFY_BATCH_UA", "addify-prewarm")
                                      or "").split(",") if u.strip())
# ADDIFY_DRAIN_S  on SIGTERM: stop taking scans, let running ones (both halves) finish for up
#                 to this long, delete their temp audio, exit. 0 = the old instant exit.
DRAIN_S = float(os.environ.get("ADDIFY_DRAIN_S", "0") or 0)
# ADDIFY_TMP_SWEEP=1  TMPDIR belongs to this engine alone: empty it after a drain.
TMP_SWEEP = os.environ.get("ADDIFY_TMP_SWEEP", "0").strip() == "1"
# ADDIFY_SCAN_DEADLINE_S  a /base is answered within this long of arriving (queue included):
#                 Shazam slot waits are capped by it instead of a fixed per-scan wait.
SCAN_DEADLINE_S = float(os.environ.get("ADDIFY_SCAN_DEADLINE_S", "88") or 88)
# ADDIFY_NAME_FALLBACK=1  NAMING NEVER FAILS ON A THROTTLE (~/addify-harness/server/NAMING.md,
#                 2026-09-30). Off = the old rule: any Shazam refusal in phase 1 answers "busy",
#                 even after the song was named (the droplet's IP gets 5 Shazam calls a minute,
#                 so a scan with no phone was named at 1.6 s and still answered busy at 6.8 s).
#                 On: a song two agreeing Shazam answers named (or one answer the platform
#                 credit or a comment also names, with no rival answer) is kept; a scan with
#                 no usable answer tries the evidence it already holds (the platform's music
#                 credit, a caption or comment naming Artist - Title, the hashtags, a comment
#                 the Apple/Deezer catalogue confirms) and answers "busy" only when none of it
#                 names the song. Such a scan is never cached (res["shazam_partial"]).
NAME_FALLBACK = os.environ.get("ADDIFY_NAME_FALLBACK", "0").strip() == "1"
# ADDIFY_NAME_SPLIT (default on, only acts under NAME_FALLBACK)  a throttled scan whose answers
#                 split across 2-3 songs keeps fp's name when the split is a coherent mashup,
#                 not a thin answer: see _nf_split. "0" = the old rule (any rival = evidence).
NAME_SPLIT = os.environ.get("ADDIFY_NAME_SPLIT", "1").strip() != "0"
# FIX 4 round 2 (issue #11): an early name (/progress "named") is held back from a scan Shazam
# refused, or one that waited this long for Shazam slots: such a scan can still end "busy", and
# the page put the name on screen and then the busy card over it (Thunder LOFI on 2026-11-01;
# mason on release-next itself: named at 6.9 s, busy at 7.3 s). The /base answer still carries
# the name when the scan names the song. Paced servers only.
NAME_HOLD_WAIT_S = float(os.environ.get("ADDIFY_NAME_HOLD_WAIT_S", "10") or 10)
# ADDIFY_SCAN_RESULT_S  a finished hunt the page asked for with ?scan=<its random id> is kept
#                 this long for that id alone. The page's /edits fallback (a stream that
#                 dropped before its done event: the app went to the background, the tunnel
#                 blinked) then gets that same answer instead of a second whole scan, which
#                 without the phone ran into Shazam's 429 and replaced a crowned answer with
#                 "busy" (Dd3qlQKozJp 10:41 UTC). Keyed by an id only that page knows, so a
#                 phone-named answer still never reaches another user. 0 = off.
SCAN_RESULT_S = float(os.environ.get("ADDIFY_SCAN_RESULT_S", "0") or 0)
# ADDIFY_ADMIT_CPU_PSI  a SECOND or later heavy half is only admitted while the box's CPU
#                 pressure (Linux PSI "some avg10", percent) is below this. 0 = off.
ADMIT_CPU_PSI = float(os.environ.get("ADDIFY_ADMIT_CPU_PSI", "0") or 0)
# ADDIFY_STARVE_MIN_KILLS / ADDIFY_STARVE_FRAC  a scan whose OWN candidate downloads (both
#                 halves, E.ScanTally) were killed at their time limit at least this many
#                 times, and at least this share of them, was starved: its crown may be a
#                 lesser upload. It answers "busy" and nothing is cached. 0 = off.
STARVE_MIN_KILLS = int(os.environ.get("ADDIFY_STARVE_MIN_KILLS", "0") or 0)
STARVE_FRAC = float(os.environ.get("ADDIFY_STARVE_FRAC", "0.8") or 0.8)
# ADDIFY_STARVE_EVIDENCE  a scan that lost at least this many pieces of evidence (a comment
#                 page tikwm refused, a sound-page lane that missed its wall) and still
#                 crowned answers "busy" and nothing is cached; with no crown it is shown and
#                 not cached. 0 = off. (SERVER-VERIFY-2 B1: mason's wrong crown.)
STARVE_EVIDENCE = int(os.environ.get("ADDIFY_STARVE_EVIDENCE", "0") or 0)
# ADDIFY_SLOT_MAX_S  a scan slot held longer than this is taken back by the gate (the thread
#                 is logged and left running), and /health reports a thread still alive
#                 SLOT_MAX_S after that as hung, which addify-health.sh restarts. 0 = off.
SLOT_MAX_S = float(os.environ.get("ADDIFY_SLOT_MAX_S", "0") or 0)
# ADDIFY_STARVE_HUNT_S  a hunt that ran longer than this and found no crown is answered as it
#                 is but NOT cached, so the next scan of that clip hunts again. 0 = off.
STARVE_HUNT_S = float(os.environ.get("ADDIFY_STARVE_HUNT_S", "0") or 0)

# ---------------------------------------------------------------- creator evidence
# NEW 2026-08-13. The check Roham did by hand on ZS4qqMqXq, in code: whose sound is
# this, and is it the poster's own? See creator_check.py for the measurements.
# PURELY ADDITIVE - it writes metadata onto the result and touches nothing that ranks
# or crowns, so it needs no regression gate. Seeding the edit search from it DOES
# change ranking and is deliberately left unapplied in
# research/creator-check.seed.patch until the five-clip gate can be run.
try:
    import creator_check as CC
except Exception:                                    # never take the server down for it
    CC = None
try:
    import caption_song as CS                        # hashtag pair -> catalogue song
except Exception:                                    # never take the server down for it
    CS = None

PORT = int(os.environ.get("PORT", "8788"))
CACHE = {}
# CAPACITY 2026-10-08 (Alex call, "500 people on the app at once"): CACHE had no size cap, so
# one long-lived process grew by one full answer (about 10 KB, peaks/wave/candidates included)
# per scanned link until the next restart. Past ADDIFY_CACHE_MAX answers the oldest ones go
# (insertion order). An evicted answer is only a cache miss: the video store (VID_MAX) and the
# disk rows still hold it. 0 = no cap (the old behaviour). Today's processes hold a few dozen.
CACHE_MAX = max(0, int(os.environ.get("ADDIFY_CACHE_MAX", "20000") or 0))
_NOCACHE = {}      # key -> True, set by the handler when ?nocache=1 is present
# A FAILURE IS NOT AN ANSWER, SO IT DOES NOT GET CACHED FOREVER.
# `no_match` on this engine is very often transient: Shazam stalls in bursts, TikTok
# rate-limits, a CDN download times out. Storing that outcome the same way a real ID is
# stored meant one bad minute permanently poisoned a clip - re-scanning returned the
# failure instantly, from memory, and looked like a reproducible miss. Measured: two
# clips that had answered at 1.00 came back "no match" in 0-1s, which is not a lookup,
# it is a recall. Successes keep the plain cache; failures expire and get retried.
FAIL_TTL = 120.0
_FAIL_AT = {}


SOUND_CACHE = {}          # tiktok sound id -> a finished result for that sound
# clip keys that ?nocache=1 asked to redo, so the sound cache cannot answer for them
# either. Cleared as soon as the lookup consumes it - one flag, one forced lookup.
_NO_SOUND_CACHE = set()
SOUND_CACHE_MAX = 4000


def _sound_cache_get(src):
    """A finished answer for this clip's SOUND, if another clip already resolved it.

    One TikTok sound is used by thousands of videos, so identifying it once should answer
    all of them. Measured on the recorded corpus: 59.2% of clips sit on a sound another
    clip had already used, and a hit costs no Shazam call, no candidate download and no
    verify pass - the two things that make a lookup slow. It is also the only cheap path
    that works on audio with no name at all, because it keys on the platform's id rather
    than on a title anyone had to know.

    Guarded by sound_match_core, which get_source already measures: TikTok's credited
    sound is usually the audio in the video but NOT always, and when the creator muted it
    and played something else the cached answer belongs to a different recording. Below
    the keep bar we fall through and do the real work.
    """
    sid = src.get("sound_id")
    if not sid:
        return None
    core = src.get("sound_match_core")
    if src.get("sound_mismatch") or (core is not None and core < E.CORE_KEEP):
        return None
    hit = SOUND_CACHE.get(sid)
    if not hit:
        return None
    out = dict(hit)
    out["cached"] = True
    out["from_sound_cache"] = sid
    return out



SUSPECT_RESCUE = os.environ.get("CRATE_SUSPECT_RESCUE", "1") != "0"


def _suspect_rescue(fp, base_title, rows):
    """-> (title, artist, row) when an audio-proven row (core >= CORE_SAME, arr >= 0.4) carries
    the base's own song word and names an artist in its title ("lilith - saint evangeline _ best
    part looped"), checked against Deezer for the proper spelling. None otherwise. Logs
    suspect_rescue every call."""
    import difflib, urllib.request
    def toks(x):
        return [t for t in re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKD", str(x or "")).lower())
                if len(t) >= 3]
    core_txt = re.sub(r"[\(\[].*?[\)\]]", " ", base_title or "").strip()
    core_words = [t for t in toks(core_txt) if t not in ("the", "and", "feat")]
    proven = [r for r in (rows or []) if isinstance(r, dict)
              and (r.get("core") or 0) >= E.CORE_SAME and (r.get("arr") or 0) >= 0.4
              and core_words and all(w in toks(r.get("title")) for w in core_words)]
    pick, guess = None, None
    for r in sorted(proven, key=lambda r: (-(r.get("core") or 0), -(r.get("arr") or 0))):
        segs = [x.strip() for x in re.split(r"\s+[-_|~]+\s+|\s*[|_]\s*|\s+-\s*", r.get("title") or "") if x.strip()]
        for sg in segs:
            st = toks(sg)
            if not st or all(w in core_words for w in st) or E.EDIT_WORDS.search(sg) or re.search(
                    r"\b(best part|loop|looped|edit|version|audio|official|lyrics?)\b", sg, re.I):
                continue
            guess = sg
            break
        if guess:
            pick = r
            break
    out = None
    if pick and guess:
        name, who = core_txt, guess
        try:
            d = json.load(urllib.request.urlopen(urllib.request.Request(
                "https://api.deezer.com/search?limit=8&q=" + quote("%s %s" % (guess, core_txt)),
                headers={"User-Agent": "Mozilla/5.0"}), timeout=5))
            for dz in (d.get("data") or []):
                t = dz.get("title") or ""; a = (dz.get("artist") or {}).get("name") or ""
                if (all(w in toks(t) for w in core_words) and not E.EDIT_WORDS.search(t)
                        and difflib.SequenceMatcher(None, a.lower(), guess.lower()).ratio() >= 0.75):
                    name, who = t, a
                    break
        except Exception:
            pass
        if who == guess:
            who = " ".join(w.capitalize() for w in guess.split())
            name = name[:1].upper() + name[1:]
        out = (name, who, pick)
    E.tlog("suspect_rescue", 0.0, proven=len(proven), guess=(guess or "")[:60],
           pick=("%s - %s" % (out[0], out[1]))[:80] if out else None)
    return out

def _phone_unconfirmed(res):
    """A result whose song was named by a PHONE (on-device ShazamKit) is client input: the
    title, artist, Shazam link and artwork all come from the phone. The audio check proves
    the crowned upload matches the CLIP, not that it is the song the phone named, so a
    scripted client could put any title and image into caches every user reads. Phone-named
    answers therefore never enter the shared caches; they stay with that one scan.
    (code review 2026-09-27: a core >= 0.95 crown was not enough.)"""
    _ph = FS.PHONE.get(None) if hasattr(FS, "PHONE") else None
    named = bool((res or {}).get("_phone_named")) or bool(
        _ph is not None and (getattr(_ph, "n", {}).get("matched") or 0) > 0)
    # PHONE FETCH (phone_fetch.py): the clip's audio itself came from the phone's read of the
    # reel. The server checked the link is an Instagram CDN video for that shortcode, but a
    # scripted client could hand over another reel's video, so the answer stays with this scan.
    return named or _phone_fetched(res)


def _phone_fetched(res):
    return bool(isinstance(res, dict) and res.get("_phone_fetched"))


def _phone_nomatch(res):
    """APPLYALL 2026-09-29 (review finding 2). A phone that answered a probe "no_match" is
    client input as much as a phone that named a song: phone_probes never re-asks the
    server after a phone "no". A FAILED result from such a scan stays with that scan
    instead of blanking the clip for everyone for FAIL_TTL. Found results are unaffected."""
    if (res or {}).get("_phone_nomatch"):
        return True
    _ph = FS.PHONE.get(None) if hasattr(FS, "PHONE") else None
    return bool(_ph is not None and (getattr(_ph, "n", {}).get("no_match") or 0) > 0)


def _sound_cache_put(src, res):
    sid = (src or {}).get("sound_id")
    if not sid or not res or res.get("result") != "found":
        return
    if _phone_unconfirmed(res):
        return
    if res.get("shazam_partial"):        # NAMING.md: named on partial evidence, this scan only
        return
    if (src.get("sound_match_core") is not None
            and src["sound_match_core"] < E.CORE_KEEP) or src.get("sound_mismatch"):
        return
    if len(SOUND_CACHE) > SOUND_CACHE_MAX:
        SOUND_CACHE.clear()
    # strip the clip-specific bits: the waveform, thumbnail and handle belong to the
    # video that was scanned, not to the sound every other video shares.
    keep = {k: v for k, v in res.items()
            if k not in ("peaks", "wave", "thumb", "handle", "desc", "secs", "cached")}
    SOUND_CACHE[sid] = keep
    _disk_put("sound", sid, keep)


def _cache_get(key):
    """Cached result for `key`, or None. Expires stale failures."""
    CORR.poll()     # CORRECTIONS: a new fix drops the stale answer before it is served
    c = CACHE.get(key)
    if c is None:
        return None
    if c.get("result") in ("no_match", "error", "rate_limited", "uncertain"):
        if time.time() - _FAIL_AT.get(key, 0) > FAIL_TTL:
            CACHE.pop(key, None)
            _FAIL_AT.pop(key, None)
            return None
    out = dict(c)
    out["cached"] = True
    return out


_CACHE_TRIM_LOCK = threading.Lock()


def _cache_trim():
    """CAPACITY 2026-10-08: hold CACHE at ADDIFY_CACHE_MAX answers, oldest out first."""
    if CACHE_MAX <= 0 or len(CACHE) <= CACHE_MAX:
        return
    with _CACHE_TRIM_LOCK:
        while len(CACHE) > CACHE_MAX:
            try:
                k = next(iter(CACHE))
            except (StopIteration, RuntimeError):   # emptied, or resized under us: next put
                break
            CACHE.pop(k, None)
            _FAIL_AT.pop(k, None)


def _cache_put(key, res):
    if _phone_unconfirmed(res):
        return
    if (res or {}).get("shazam_partial"):   # NAMING.md: named on partial evidence, this scan only
        return
    if res.get("result") != "found" and _phone_nomatch(res):   # APPLYALL 2026-09-29
        return
    CACHE[key] = res
    if res.get("result") in ("no_match", "error", "rate_limited", "uncertain"):
        _FAIL_AT[key] = time.time()
    else:
        _FAIL_AT.pop(key, None)
    _cache_trim()
    # only a real answer survives a restart; anything else replaces (deletes) the old row
    if res.get("result") == "found":
        _disk_put("url", key, res)
    else:
        _disk_put("url", key, None)


# ------------------------------------------------ FREE GUARD (2026-12-05, see the /free route)
FREE_GUARD_ON = (os.environ.get("CRATE_FREE_GUARD") or "1").strip().lower() in ("1", "on", "true", "yes")
FREE_GUARD_MAX = int(os.environ.get("CRATE_FREE_GUARD_MAX") or 2)
FREE_GUARD_DAYS = float(os.environ.get("CRATE_FREE_GUARD_DAYS") or 7)
_FREE_SPENT = {}                # salted network hash -> [time an install used up its free scans]
_FREE_LOCK = threading.Lock()


def _free_guard(path, ip, now=None):
    """/free -> {"block": bool}; /free/spent -> {"ok": True}. Never blocks an unknown network."""
    if not FREE_GUARD_ON or not ip or ip == "unknown":
        return dict({"block": False}, **({"seen": True} if ONBF.TF != "0" else {})) if path == "/free" else {"ok": True}
    now = time.time() if now is None else now
    bid = RL._bid(ip)
    with _FREE_LOCK:
        if len(_FREE_SPENT) > 50000:                      # bounded: old networks go first
            for k in [k for k, v in _FREE_SPENT.items() if not v or now - v[-1] > FREE_GUARD_DAYS * 86400]:
                _FREE_SPENT.pop(k, None)
        ts = [t for t in _FREE_SPENT.get(bid, []) if now - t < FREE_GUARD_DAYS * 86400]
        if path == "/free/spent":
            ts.append(now)
            _FREE_SPENT[bid] = ts[-50:]
            n = len(ts)
            out = {"ok": True}
        else:
            _FREE_SPENT[bid] = ts
            n = len(ts)
            out = {"block": n >= FREE_GUARD_MAX}
            if ONBF.TF != "0":                  # TRIAL FIRST 1229: any install on this network that used its free scans up: the phone treats this one as a returning person
                out["seen"] = n > 0
    E.tlog("free_guard", 0.0, path=path, n=n, block=out.get("block"))
    return out


# ------------------------------------------------ CORRECTIONS (X-TO-FIX 2026-09-29)
# corrections.json next to this file: clips the owners confirmed wrong, with the upload that
# is right (corrections.py). Re-read when it changes (one stat per POLL_S, no restart). A
# matching scan hunts as usual with the right upload added to its candidates; server-side it
# is crowned only when it passes the same verify gates as any crown (see _phase2). A changed
# file drops every cached answer (URL, sound, disk) the change made stale, so the next scan
# of that clip or sound does the real work instead of replaying the wrong answer.
def _corr_sid(res):
    m = re.search(r"/music/x-(\d+)", (res or {}).get("sound_url") or "")
    return m.group(1) if m else None


def _corr_sound_ok(res):
    """Same guard as the sound cache: the credited sound must BE the clip's audio."""
    c = (res or {}).get("sound_match_core")
    return not (res or {}).get("sound_mismatch") and (c is None or c >= E.CORE_KEEP)


def _corr_want(store, key, res):
    """The right_url the corrections want this cached answer to carry, or None."""
    for k in sorted(CX.clip_keys(key) | CX.clip_keys((res or {}).get("url") or "")):
        e = store.by_key.get(k)
        if e is not None:
            return e["right_url"]
    sid = _corr_sid(res)
    if sid and sid in store.by_sid and _corr_sound_ok(res):
        return store.by_sid[sid]["right_url"]
    return None


def _corr_sync(store):
    """Drop cached answers whose correction no longer matches the file: new fixes, changed
    fixes and removed fixes alike. A kept row is exactly one the file agrees with."""
    du = ds = 0
    for ck, r in list(CACHE.items()):
        want = _corr_want(store, ck, r)
        have = ((r or {}).get("correction") or {}).get("url")
        if want == have:
            continue
        CACHE.pop(ck, None)
        _FAIL_AT.pop(ck, None)
        _disk_put("url", ck, None)
        du += 1
        sid = _corr_sid(r)    # every other video on this sound was served the same answer
        if want and sid and sid in SOUND_CACHE and \
                ((SOUND_CACHE[sid].get("correction") or {}).get("url") != want):
            SOUND_CACHE.pop(sid, None)
            _disk_put("sound", sid, None)
            ds += 1
    for sid, r in list(SOUND_CACHE.items()):
        e = store.by_sid.get(sid)
        want = e["right_url"] if e is not None else None
        if want == ((r or {}).get("correction") or {}).get("url"):
            continue
        SOUND_CACHE.pop(sid, None)
        _disk_put("sound", sid, None)
        ds += 1
    dv = 0
    for vk, e in list(globals().get("VID_CACHE", {}).items()):    # SPEED FIX 1
        r = (e or {}).get("res") or {}
        ce = store.by_key.get(vk)
        want = ce["right_url"] if ce is not None else _corr_want(store, r.get("url") or "", r)
        if want != (r.get("correction") or {}).get("url"):
            _vid_drop(vk, "correction")
            dv += 1
    for vk, e in list(globals().get("NAMES", {}).items()):       # CACHE 1217: a corrected reel
        if store.by_key.get(vk) is not None or _corr_want(store, (e or {}).get("url") or "", {}):
            _name_drop(vk, "correction")                         # names from its correction scan
            dv += 1
    for vk, g in list(globals().get("GATE_STORE", {}).items()):  # CACHEBUSY 1218: a gated row
        r = (g or {}).get("res") or {}
        ce = store.by_key.get(vk)
        want = ce["right_url"] if ce is not None else _corr_want(store, r.get("url") or "", r)
        if want != (r.get("correction") or {}).get("url"):
            _gate_drop(vk, "correction")
            dv += 1
    E.tlog("corrections_sync", 0.0, entries=len(store.entries), urls=du, sounds=ds, vids=dv)


CORR = CX.Store(on_change=_corr_sync)
# CRATE_KNOWN_LIB: the prints of every upload proven right, asked about every clip (knownlib.py). A path, or 1 for the data folder's own file.
KNOWN = None
if (os.environ.get("CRATE_KNOWN_LIB") or "0").strip().lower() not in ("", "0", "off", "false", "no"):
    import knownlib as _KL
    _kl = os.environ["CRATE_KNOWN_LIB"].strip()
    KNOWN = _KL.Lib(_kl if "/" in _kl else os.path.join(os.environ.get("CRATE_DATA_DIR") or HERE, "known_prints.npz"))
XALERT = CX.XAlert(port=PORT)


# ------------------------------------------------ RESULTS THAT SURVIVE A RESTART (speed3)
# CACHE and SOUND_CACHE lived in RAM only. Measured on live 2026-09-26: 14 of 31 daytime
# scans (45%) were answered by the sound cache at a 6.2 s median; after the 19:14 restart
# it was 2 of 17, and the watchdog has restarted the engine 27 times since Sep 4
# (SPEED-RESEARCH-ARCH.md P). This is a write-through copy of exactly what those two dicts
# already hold - finished-answer JSON, no audio - reloaded at start.
#   * one SQLite file PER PORT (a lab can never write live's answers),
#   * stamped with the md5 of the engine code, so any code change starts it empty,
#   * `nocache` is untouched: it bypasses the dicts, and the dicts are the only reader,
#   * bounded by age (PERSIST_TTL) and by the dicts' own size caps.
# CRATE_PERSIST_CACHE=0 turns it off.
PERSIST_CACHE = E._speed_flag("CRATE_PERSIST_CACHE", True)
PERSIST_TTL = float(os.environ.get("CRATE_PERSIST_TTL_DAYS", 14)) * 86400.0
_DISK = {"db": None, "epoch": None}
_DISK_LOCK = threading.Lock()


def _disk_epoch():
    import hashlib
    h = hashlib.md5()
    for f in ("server.py", "crate_engine.py", "verify.py", "find_song.py",
              "speed_from_master.py", "wrong_song.py", "fastorig.py", "origref.py"):   # SPEED FIX 2
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), f), "rb") as fh:
                h.update(fh.read())
        except OSError:
            h.update(f.encode())
    # APPLYALL 2026-09-29 (review finding 8): THE TOOLCHAIN IS PART OF THE ANSWER. A dead
    # fpcalc (brew ffmpeg ABI bump) or a broken yt-dlp makes weaker "found" answers that
    # persist 14 days, and fixing the tool changed no .py, so a restart reloaded them. A
    # tool that fails to start hashes as its error: the break and the fix both start empty.
    for v in _toolchain_versions():
        h.update(v.encode("utf-8", "replace"))
    return h.hexdigest()


def _toolchain_versions():
    import subprocess, sys as _sys
    out = []
    ytd = list(getattr(E, "YTDLP_YT", None) or ["yt-dlp"])
    for name, cmd in (("fpcalc", ["fpcalc", "-version"]),
                      ("ffmpeg", ["ffmpeg", "-version"]),
                      ("yt-dlp", [ytd[0], "--version"] if ytd[0] != _sys.executable
                       else [_sys.executable, "-m", "yt_dlp", "--version"])):
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=10)
            line = ((r.stdout or r.stderr or b"").decode("utf-8", "replace")
                    .strip().splitlines() or [""])[0]
            out.append("%s rc=%d %s" % (name, r.returncode, line[:200]))
        except Exception as e:
            out.append("%s missing %s" % (name, type(e).__name__))
    try:                                   # the module SoundCloud still runs on (YTDLP_SC)
        from importlib import metadata as _md
        out.append("yt_dlp-module %s" % _md.version("yt-dlp"))
    except Exception as e:
        out.append("yt_dlp-module missing %s" % type(e).__name__)
    return out


def _disk_open():
    if not PERSIST_CACHE or _DISK["db"] is not None:
        return _DISK["db"]
    import sqlite3
    d = os.environ.get("CRATE_PERSIST_DIR") or os.path.join(
        os.path.expanduser("~"), ".addify-cache", "port%d" % PORT)
    os.makedirs(d, exist_ok=True)
    db = sqlite3.connect(os.path.join(d, "results.sqlite"), check_same_thread=False,
                         timeout=5)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS kv (kind TEXT, k TEXT, epoch TEXT, t REAL, "
               "v TEXT, PRIMARY KEY (kind, k))")
    _DISK["epoch"] = _disk_epoch()
    # SPEED FIX 1: the url/sound rows keep their rule (code md5 + PERSIST_TTL). The video rows
    # ("vid": confirmed answers, "short": short link -> resolved link) carry VC.VID_EPOCH and
    # live VC.VID_TTL_S from when they were made, so a deploy no longer empties them.
    db.execute("DELETE FROM kv WHERE kind NOT IN ('vid', 'short', 'name', 'soft', 'gate') "
               "AND (epoch != ? OR t < ?)",
               (_DISK["epoch"], time.time() - PERSIST_TTL))
    # CACHEBUSY 1218: best-so-far ('soft') and audio-gated ('gate') rows carry VC.VID_EPOCH and
    # their own lifetime (checked again on load); a row older than the longest one any of them
    # can have goes here
    db.execute("DELETE FROM kv WHERE kind IN ('soft', 'gate') AND (epoch != ? OR t < ?)",
               (VC.VID_EPOCH, time.time() - max(VC.VID_TTL_S, BSF_TTL_S, BSF_BARE_TTL_S)))
    # CACHE 1217: name rows carry VC.VID_EPOCH and live NAME_TTL_S from when they were made
    db.execute("DELETE FROM kv WHERE kind = 'name' AND (epoch != ? OR t < ?)",
               (VC.VID_EPOCH, time.time() - NAME_TTL_S))
    # OWNER LOCK: an owner-locked answer is written under epoch 'owner' (_disk_put) and is never
    # purged here, by age or by a CRATE_VID_EPOCH bump; only an owner's X, a correction or an
    # admin delete removes it (_vid_drop)
    db.execute("DELETE FROM kv WHERE kind IN ('vid', 'short') AND epoch != ? "
               "AND (epoch != ? OR t < ?)",
               (OWNER_EPOCH, VC.VID_EPOCH, time.time() - VC.VID_TTL_S))
    db.commit()
    _DISK["db"] = db
    return db


def _disk_put(kind, key, val, t=None):
    if not PERSIST_CACHE or not key:
        return
    try:
        with _DISK_LOCK:
            db = _disk_open()
            if db is None:
                return
            if val is None:
                db.execute("DELETE FROM kv WHERE kind=? AND k=?", (kind, key))
            else:
                # SPEED FIX 1: video rows carry their own epoch and their CREATED time, so a
                # re-verify never extends the 90 days
                ep = VC.VID_EPOCH if kind in ("vid", "short", "name", "soft", "gate") else _DISK["epoch"]
                if kind == "vid" and _owner_held(val.get("res")):
                    ep = OWNER_EPOCH          # OWNER LOCK: kept for good (_disk_open)
                db.execute("INSERT OR REPLACE INTO kv VALUES (?,?,?,?,?)",
                           (kind, key, ep, time.time() if t is None else float(t),
                            json.dumps({k: v for k, v in val.items() if k != "cached"})))
            db.commit()
    except Exception:
        pass                    # a cache write must never cost a user their answer


def _disk_load():
    """Refill CACHE / SOUND_CACHE from this port's store at start. -> (urls, sounds)."""
    if not PERSIST_CACHE:
        return 0, 0
    nu = ns = 0
    try:
        with _DISK_LOCK:
            db = _disk_open()
            rows = db.execute("SELECT kind, k, v FROM kv WHERE epoch=? ORDER BY t DESC LIMIT ?",
                              (_DISK["epoch"], SOUND_CACHE_MAX)).fetchall()
        for kind, k, v in rows:
            try:
                val = json.loads(v)
            except Exception:
                continue
            if kind == "sound" and k not in SOUND_CACHE:
                SOUND_CACHE[k] = val
                ns += 1
            elif kind == "url" and k not in CACHE and val.get("result") == "found":
                CACHE[k] = val
                nu += 1
    except Exception:
        pass
    nv = 0
    try:                        # SPEED FIX 1: the video rows, under their own epoch
        with _DISK_LOCK:
            db = _disk_open()
            vrows = db.execute("SELECT kind, k, t, v FROM kv WHERE kind IN ('vid', 'short') "
                               "AND epoch IN (?, ?) ORDER BY (epoch = ?) DESC, t DESC LIMIT ?",
                               (VC.VID_EPOCH, OWNER_EPOCH, OWNER_EPOCH,
                                VID_MAX * 2)).fetchall()
        for kind, k, t, v in vrows:
            try:
                val = json.loads(v)
            except Exception:
                continue
            if kind == "short" and k not in SHORT_MAP and val.get("full"):
                SHORT_MAP[k] = val["full"]
            elif kind == "vid" and k not in VID_CACHE and isinstance(val.get("res"), dict):
                val["t"] = float(t)
                VID_CACHE[k] = val
                nv += 1
    except Exception:
        pass
    nn = 0
    try:                        # CACHE 1217: the name rows, under the video epoch
        with _DISK_LOCK:
            db = _disk_open()
            nrows = db.execute("SELECT k, t, v FROM kv WHERE kind = 'name' AND epoch = ? "
                               "AND t >= ? ORDER BY t DESC LIMIT ?",
                               (VC.VID_EPOCH, time.time() - NAME_TTL_S, VID_MAX)).fetchall()
        for k, t, v in nrows:
            try:
                val = json.loads(v)
            except Exception:
                continue
            if k not in NAMES and isinstance(val.get("base"), dict):
                val["t"] = float(t)
                NAMES[k] = val
                nn += 1
    except Exception:
        pass
    nsft = ngt = 0
    if BEST_SO_FAR or AUDIO_GATE:
        try:                    # CACHEBUSY 1218: best-so-far and audio-gated rows
            with _DISK_LOCK:
                db = _disk_open()
                grows = db.execute("SELECT kind, k, t, v FROM kv WHERE kind IN ('soft', 'gate') "
                                   "AND epoch = ? ORDER BY t DESC LIMIT ?",
                                   (VC.VID_EPOCH, BSF_MAX + GATE_MAX)).fetchall()
            for kind, k, t, v in grows:
                try:
                    val = json.loads(v)
                except Exception:
                    continue
                if not isinstance(val.get("res"), dict):
                    continue
                val["t"] = float(t)
                if kind == "soft" and _bsf_on() and k not in VID_CACHE:
                    e = dict(val, soft=True)
                    if not VC.expired(e):
                        VID_CACHE[k] = e
                        nsft += 1
                elif kind == "gate" and AUDIO_GATE and k not in GATE_STORE and val.get("fp"):
                    if not VC.expired(val) and (val.get("kind") == "vid" or _bsf_on()):
                        GATE_STORE[k] = val
                        ngt += 1
        except Exception:
            pass
    E.tlog("persist_cache_load", 0.0, urls=nu, sounds=ns, vids=nv, shorts=len(SHORT_MAP), names=nn,
           **({"soft": nsft, "gate": ngt} if (BEST_SO_FAR or AUDIO_GATE) else {}))
    return nu, ns


def _cache_drop(key):
    """?nocache=1 - force a real lookup. This flag was accepted in the query string and
    never implemented, so every 'fresh' re-run silently served whatever was in memory and
    only looked fresh after a restart wiped it. Any timing or accuracy measured that way
    was measuring the cache.

    It ALSO has to drop the sound cache, which is the half that was still lying. The
    regression gate re-ran all five clips in 0s each and returned full, plausible,
    identical answers - not one of them had done any work, because the URL cache was
    cleared and the SOUND cache answered instead. A gate that replays yesterday's answers
    cannot fail, which is worse than no gate. `nocache` means redo the work; there is no
    layer it is allowed to skip."""
    CACHE.pop(key, None)
    _FAIL_AT.pop(key, None)
    _NO_SOUND_CACHE.add(key)


# ------------------------------------------------ SPEED FIX 1: ONE VIDEO, ONE ANSWER
# Konnor's "Addify Speed Fixes for Roham" (2026-10-06), fix 1: a repeat scan of a video should
# answer in 5-10 s. Measured on live and in a lab copy of a047ffd (2026-10-07) - why it did not:
#   1. the URL cache keys on the raw link and TikTok mints a new short link per share (the
#      owner's 05:01 / 05:02 scans: one video, two links, 51.5 s and 69.5 s);
#   2. a phone-named answer never enters the shared caches (_phone_unconfirmed) - every owner
#      scan on 10-06/10-07 was phone-named; in the lab a phone-named repeat of the same link
#      was a full scan each time (19.0 / 19.8 s, 22.7 / 23.0 / 23.4 s);
#   3. a deploy empties the store (code md5 epoch): 3 times on 10-06;
#   4. a hunt the budget cut short is not saved (3 of 13 owner scans on 10-06).
# This store keys on the VIDEO (VC.vkey_of: platform + id; short links resolved once and
# remembered), keeps only confirmed answers (VC.confirmed), survives deploys (own epoch,
# 90 days from creation), drops an answer whose upload page is gone, and is read before
# anything else runs. Item 2's "shared by all users" stays server-confirmed: a phone-named
# answer is client input (code review 2026-09-27) and is kept on that phone only (the page's
# device copy, item 5). CRATE_VID_CACHE=0 turns the store off (lookups and writes).
VID_CACHE_ON = E._speed_flag("CRATE_VID_CACHE", True)
VID_CACHE = {}       # vkey -> {"res", "base", "meta", "t" created, "tv" verified, "td" dead-checked}
SHORT_MAP = {}       # normalised TikTok short link -> the link it resolved to
VID_MAX = int(os.environ.get("CRATE_VID_MAX", "20000") or 20000)
VID_DEAD_RECHECK_S = float(os.environ.get("CRATE_VID_DEAD_RECHECK_S", "3600") or 3600)
_VID_LOCK = threading.Lock()
# the /edits half of a replayed hit: /base answered from a cache with edits_pending, and the
# page's /edits(/stream) that follows takes the finished answer from here
_REPLAY = {}
_REPLAY_TTL = 180.0


def _short_learn(sn, full):
    if not sn or not full or SHORT_MAP.get(sn) == full:
        return
    with _VID_LOCK:
        if len(SHORT_MAP) > VID_MAX * 2:
            SHORT_MAP.clear()
        SHORT_MAP[sn] = full
    _disk_put("short", sn, {"full": full})


def _vkey_for(link, network=True):
    """The video key of a scan link, resolving a TikTok short link with one Location hop
    (gs_resolve: 0.09-0.22 s) the first time it is seen. get_source then reads the same
    answer from SHORT_MAP instead of paying that hop again (E.SHORT_LOOKUP)."""
    vk = VC.vkey_of(link)
    if vk or not VC.is_short(link):
        return vk
    sn = VC.short_norm(link)
    full = SHORT_MAP.get(sn)
    if full is None and network:
        t0 = time.time()
        try:
            full, _how = E._fast_full(link)
        except Exception:
            full = None
        if not VC.vkey_of(full or ""):
            full = None
        E.tlog("vkey_resolve", time.time() - t0, ok=bool(full))
        if full:
            _short_learn(sn, full)
    return VC.vkey_of(full) if full else None


def _short_lookup(u):
    try:
        return SHORT_MAP.get(VC.short_norm(u)) if VC.is_short(u) else None
    except Exception:
        return None


E.SHORT_LOOKUP = _short_lookup
# ZERO TT: this scan's phone read of a TikTok (the page asked tikwm from the phone, phone_fetch.py,
# CRATE_TT_PHONE off by default). PF.CUR is bound for the length of the /base call, the same thread
# tiktok_fetch runs on.
E.TT_PHONE_LOOKUP = lambda: PF.tiktok_for(PF.CUR.get())


def _vid_disk(vk, e):
    _disk_put("vid", vk, {k: e.get(k) for k in ("res", "base", "meta", "tv", "td")},
              t=e.get("t"))
    if BEST_SO_FAR:
        _disk_put("soft", vk, None)      # CACHEBUSY 1218: a stored row replaces a held one on disk too


def _vid_drop(vk, why="drop"):
    with _VID_LOCK:
        e = VID_CACHE.get(vk)
        if e is not None and why not in _OWNER_CLEARS and _owner_held(e.get("res")):
            # OWNER LOCK: expiry, a dead upload page, a shadow hunt, an unstore or another
            # user's X never take an answer an owner ticked right
            E.tlog("vid_drop", 0.0, vkey=vk, why=why, had=True, kept="owner_lock")
            return False
        e = VID_CACHE.pop(vk, None)
    _disk_put("vid", vk, None)
    if BEST_SO_FAR:
        _disk_put("soft", vk, None)      # CACHEBUSY 1218: a best-so-far row lives on disk too
    E.tlog("vid_drop", 0.0, vkey=vk, why=why, had=e is not None)
    return e is not None


def _source_is_dead(u):
    """Is the saved answer's upload gone? SoundCloud and YouTube answer HTTP 200 to a HEAD of a
    removed page (measured from the server 2026-10-07: the removed Bat Signal track HEADs 200),
    so _url_is_dead cannot see them; their oEmbed endpoints answer 404 for a removed or unknown
    page and 200 for a live one. Fail-open like _url_is_dead: only a definite 404/410 is dead.
    3 s, not 6: it sits on a replay's path, at most once an hour per saved answer."""
    lu = (u or "").lower()
    api = None
    if "soundcloud.com/" in lu:
        api = "https://soundcloud.com/oembed?format=json&url=" + quote(u, safe="")
    elif "youtube.com/" in lu or "youtu.be/" in lu:
        api = "https://www.youtube.com/oembed?format=json&url=" + quote(u, safe="")
    if api is None:
        return _url_is_dead(u)             # TikTok's oEmbed answers 200 for anything: _url_is_dead reads its page
    import urllib.error
    import urllib.request
    try:
        urllib.request.urlopen(urllib.request.Request(api, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/124 Safari/537.36"}), timeout=3).read(2048)
        return False
    except urllib.error.HTTPError as e:
        return e.code in (404, 410)
    except Exception:
        return False


def _vid_get(vk, check_dead=True):
    """The saved entry for a video, or None. Expired entries and entries whose upload page is
    gone (a definite 404/410, _url_is_dead's fail-open rule) are dropped, so that scan runs
    the full pipeline (item 7). The dead check runs at most once per VID_DEAD_RECHECK_S."""
    if not VID_CACHE_ON or not vk:
        return None
    CORR.poll()         # a new correction drops the stale answer before it is served
    with _VID_LOCK:
        e = VID_CACHE.get(vk)
    if e is None:
        return None
    if VC.expired(e):
        _vid_drop(vk, "expired")
        return None
    # a row saved under an older, looser confirmed() rule (unsure / withheld crown, before
    # 2026-10-07) is dropped on read, so the good rows survive without a CRATE_VID_EPOCH bump
    ok, why = VC.confirmed(e.get("res"))
    if not ok and e.get("soft") and (why in _SOFT_WHY or (e.get("bsf") and _bsf_on())):
        return e                 # CRATE_SOFT_CACHE / CRATE_BEST_SO_FAR: held on purpose, for its ttl
    _own = _owner_held(e.get("res"))
    if not ok and not _own and not (PROVEN_ON and not _owner_on()
                                    and (e.get("res") or {}).get("user_locked")
                                    and (e.get("res") or {}).get("result") == "found"):
        # (an owner's check mark locked this answer, _check_lock; with CRATE_OWNER_LOCK=0 any
        # user's check mark does, as before 2026-12-11)
        _vid_drop(vk, "unconfirmed_" + why)
        return None
    if _own:
        return e                 # OWNER LOCK: no dead-page check on the replay path, no drop
    now = time.time()
    exu = ((e.get("res") or {}).get("exact") or {}).get("url")
    if check_dead and exu and now - float(e.get("td") or 0) > VID_DEAD_RECHECK_S:
        t0 = time.time()
        dead = _source_is_dead(exu)
        E.tlog("vid_dead_check", time.time() - t0, vkey=vk, dead=dead)
        if dead:
            _vid_drop(vk, "dead_source")
            return None
        e["td"] = e["tv"] = now
        if isinstance(e.get("meta"), dict):
            e["meta"]["verified"] = round(now, 1)
        _vid_disk(vk, e)
    return e


def _vid_replayed(res):
    r = res or {}
    return bool(r.get("from_sound_cache") or r.get("cached") or r.get("vid_hit")
                or r.get("replay"))


# ------------------------------------------------ ONE REEL, ONE BEST ANSWER (2026-12-10)
# ig:Dgt_4yINZ5f (UdieNnx - AKAI super slowed) crowned SoundCloud arala1320 at figure 100
# ("Matched - exact version", now "Matched, exact version") at 23:18 UTC 12-09, then crowned YouTube Y9PFExaF1xY at figure
# 90 ("closest version") for another user at 00:06 UTC 12-10. Both scans logged
# vid_skip why=phone_named: the phone's ShazamKit named the song, so _vid_put and _cache_put
# kept the answer out of every shared store and the second scan hunted from nothing (the
# hunt races its downloads, so it landed on a weaker row). The deploy between them was not
# what lost it: it was never saved.
#   1. A PROVEN crown (_proven: the crown prints figure 100, the page's own "Matched, exact
#      version", and VC.confirmed passes) goes in the video store (kind 'vid', survives
#      deploys) even when a phone named the song, when the crowned upload's own title (fetched
#      by the server, audio-verified against the clip by the server) names that song and its
#      artist (_phone_proven). Phone text the crown cannot vouch for is scrubbed
#      (_phone_scrub), so the 2026-09-27 rule (client input never reaches shared caches) holds
#      for everything except what the server proved itself.
#   2. Never downgrade (_may_replace): a stored row is replaced only by a strictly stronger
#      answer (_strength), and a hunt that finishes weaker than the stored row is answered
#      with the stored row (_hold_best). A proven row is replaced only by a correction.
#   3. An X on the stored crown drops it (_x_drop), so a wrong proven crown cannot stick.
#   4. ?nocache=1 still hunts and shows the tester the fresh answer, and corrections win.
#   5. Owner's rule (2026-12-10): a user's check mark on "right version?" LOCKS the answer that
#      user saw (_check_lock), the same as a proven crown; an X from any user clears it.
# CRATE_PROVEN_HOLD=0 turns 1-3 and 5 off (the store behaves exactly as before).
PROVEN_ON = E._speed_flag("CRATE_PROVEN_HOLD", True)
# OWNER LOCK (Roham, 2026-12-11). Rule 5 above, narrowed: only a check mark from one of the two
# owners (owners.py: Roham, Konnor, recognised by the addify_o cookie) LOCKS an answer, and that
# lock is for good: it never expires (VC.expired), survives every deploy and a CRATE_VID_EPOCH
# bump (epoch 'owner' on disk), holds even for an answer the store would not keep on its own
# (unsure, a phone-named crown that does not vouch), and only an owner's X, a correction or an
# admin delete clears it. Anyone else's check mark is a vote: it keeps a confirmed answer for the
# normal VID_TTL_S and wins ties, but a stronger answer replaces it, an X from anyone clears it,
# and it never stores an answer VC.confirmed refuses. Case: ig:DfU5PIKCL-K logged vid_skip
# why=phone_named phone_why=not_proven and every repeat scan ran the full 45 s.
# CRATE_OWNER_LOCK=0 turns this off: every user's check mark locks, as on 2026-12-10.
OWNER_LOCK_ON = E._speed_flag("CRATE_OWNER_LOCK", True)
OWNER_EPOCH = "owner"
_OWNER_CLEARS = ("owner_x", "correction", "admin")


def _owner_on():
    return bool(OWNER_LOCK_ON and PROVEN_ON and VID_CACHE_ON)


def _owner_held(res):
    """An answer an owner's check mark locked, with the owner lock on."""
    return _owner_on() and VC.owner_held(res)


VC.OWNER_KEEP = _owner_on
_PROVEN_ART_HOSTS = ("mzstatic.com", "scdn.co", "sndcdn.com", "ytimg.com", "dzcdn.net",
                     "shazam.com", "apple.com", "tiktokcdn.com", "cdninstagram.com", "fbcdn.net")
_PROVEN_LINK_HOSTS = ("shazam.com", "apple.com")


def _proven(res):
    """True for a proven exact crown: a found, confirmed answer whose crown prints figure 100
    (_row_figure: exact, never gated, never the source recording), the same flag the page's
    "Matched, exact version" chip reads."""
    r = res or {}
    if r.get("result") != "found" or not r.get("base_song") or r.get("crown_is_source"):
        return False
    ex = r.get("exact") or None
    if not isinstance(ex, dict) or not ex.get("url"):
        return False
    f = ex.get("fig")
    if not isinstance(f, (int, float)) or isinstance(f, bool) or f < 100:
        return False
    return VC.confirmed(r)[0]


def _locked(res):
    """A LOCKED answer: proven by the engine (_proven) or locked by a check mark (_check_lock):
    an owner's (owner_locked), or with CRATE_OWNER_LOCK=0 anyone's (user_locked). Owner's rule
    2026-12-10: once a reel has an answer that is right, it never changes; only an X (_x_drop),
    a correction or an admin delete clear it. 2026-12-11: only an owner's X clears an owner's."""
    r = res or {}
    if r.get("result") != "found" or not r.get("base_song"):
        return False
    if _owner_on():
        return bool(r.get("owner_locked") or _proven(r))
    return bool(r.get("user_locked") or _proven(r))


def _strength(res):
    """Order of answers for one reel: (3, 100, 1) an owner's lock, (2, 100, t) proven (or, with
    CRATE_OWNER_LOCK=0, any user's check mark), (1, fig, t) any other found answer (its crown's
    figure, else the closest card's), (0, -1, 0) anything else. t is 1 for an answer a user
    (not an owner) ticked right: it wins a tie, never a stronger answer. Two locked answers
    tie, so the stored one stays."""
    r = res or {}
    if r.get("result") != "found" or not r.get("base_song"):
        return (0, -1, 0)
    if _owner_held(r):
        return (3, 100, 1)
    if _locked(r):
        return (2, 100, 0) if not _owner_on() else (2, 100, int(bool(r.get("user_locked"))))
    f = (r.get("exact") or {}).get("fig")
    if not isinstance(f, (int, float)) or isinstance(f, bool):
        f = (r.get("closest") or {}).get("fig")
    return (1, f if isinstance(f, (int, float)) and not isinstance(f, bool) else -1,
            int(bool(r.get("user_locked"))) if _owner_on() else 0)


def _may_replace(old, new):
    """May `new` replace the stored answer `old` for one reel? Corrections win both ways;
    otherwise only a strictly stronger answer, or an equal one over a row that is not proven."""
    if (new or {}).get("from_correction"):
        return True
    if (old or {}).get("soft_cache"):
        return True              # CRATE_SOFT_CACHE: a held no-crown answer never blocks one
    if (old or {}).get("from_correction"):
        return False
    so, sn = _strength(old), _strength(new)
    return sn > so or (sn == so and so[0] < 2)


def _host_in(u, hosts):
    try:
        h = (urlparse(u if "://" in (u or "") else "https://" + (u or "")).hostname or "").lower()
    except ValueError:
        return False
    return any(h == d or h.endswith("." + d) for d in hosts)


def _phone_proven(res):
    """-> (ok, why). A phone-named answer the server can stand behind: proven, one song (no
    mashup list the crown cannot vouch for), and the crowned upload's own title names the
    song and, when the credit has one, the artist."""
    r = res or {}
    if not _proven(r):
        return False, "not_proven"
    return _crown_vouches(r)


# CRATE_PHONE_FIG90 (wave 2, 2026-12-13). A phone-named answer is kept out of the shared store
# unless its crown is proven (figure 100). Live 12-07..12-13, 57 finished scans logged vid_skip
# why=phone_named (27 not_proven), and each repeat of those reels ran the whole hunt again. A
# figure-90 crown ("closest version") is still a row the server downloaded and verified against
# the clip itself; when its own title names the song and artist (_crown_vouches) it is kept the
# same way, with the phone's text scrubbed (_phone_scrub). It is never LOCKED (_proven stays
# figure 100), so any stronger answer replaces it and an X drops it.
PHONE_FIG90 = E._speed_flag("CRATE_PHONE_FIG90", True)
# CRATE_SOFT_CACHE (wave 2, 2026-12-13). A finished answer with no crown ("unsure", a withheld or
# weak crown) is never stored (Konnor item 4), so a repeat scan within minutes hunts from nothing
# (vid_skip unsure: 90 in the same week). It is now held SOFT_TTL_S (30 min) in RAM only, under
# the reel's video key: never written to disk, replaced by any stored-quality answer, dropped by
# any X on the reel. Phone-named answers stay out (their text is client input with no crown to
# vouch for it); cut-short hunts (hunt_budget, hunt_starved) stay out too.
SOFT_CACHE = E._speed_flag("CRATE_SOFT_CACHE", True)
_SOFT_WHY = ("unsure", "weak_exact", "crown_rejected")

# ------------------------------------------------ CACHEBUSY 1218: A REPEAT OF A REEL COMES BACK AT ONCE
# Live tlog 11 Dec 00:00 to 18 Dec 20:37 UTC: 452 scans of 355 reels, 97 repeats of 54 reels, 25
# of them answered in 12 s or less (11 store hits, 2 named fast, the rest errors and busy answers).
# The store was never short of room (78 rows on disk at the last restart, CRATE_VID_MAX 20000, no
# eviction); what kept repeats slow is what it refused (vid_skip, 318 in the week):
#   * PHONE FETCH (CRATE_PHONE_FETCH=1 live since 16 Dec 01:54 UTC): 88 of 126 finished Instagram
#     scans since then read the reel through the phone (47 of 57 Instagram reads on 18 Dec), and
#     _phone_unconfirmed keeps every one out of the video store, the soft hold and the name rows;
#     37 were confirmed answers refused for that alone. -> CRATE_AUDIO_GATE.
#   * unsure (110) and hunt_budget (94) are never stored for 90 days (Konnor item 4), and the
#     30 min soft hold is RAM only while the engine restarted 55 times in the week. -> CRATE_BEST_SO_FAR.
#   * a hunt-budget answer never reached _recent_put, so an owner's check mark on it found nothing
#     to lock: all 4 check_lock why=not_seen in the week (Roham's on ig:Dgv_1NvxTwC, 11 Dec 06:12
#     UTC, included). -> CRATE_RECENT_BUDGET.
#
# CRATE_BEST_SO_FAR (default off). The soft hold becomes a best-so-far store: a finished answer the
# 90-day store refuses for its confidence alone is held BSF_TTL_S (12 h, the page's own
# DEV_SOFT_TTL for "same phone, same answer") for EVERY user, on disk (kind 'soft', VC.VID_EPOCH)
# so a restart keeps it, at most BSF_MAX rows (oldest out first). Held: unsure / weak_exact /
# crown_rejected, and a hunt-budget answer whose crown printed figure >= BSF_BUDGET_FIG and that
# VC.confirmed passes otherwise. Re-hunts of one reel in the week (no X between): a no-crown budget
# answer came back better 1 time in 7 inside 30 min (Dg8LeuEzf1h none -> figure 71 at 2.8 min),
# unsure answers only after 10 h or more (DeXagCbtScT 25 -> 33 at 10.4 h, Dg0LJLzBX8N none -> 90
# at 19.5 h), a crowned budget answer came back the same (DgzaSJUB6gz figure 100 at 64 and 85 min).
# So a no-crown budget answer is held only with CRATE_BSF_BARE_TTL_S > 0 (default 0). Never over a
# stored answer, never downgraded by a weaker one inside its window, replaced by any stored-quality
# answer, dropped by any X on the reel, a correction or an admin delete. Its replay carries
# soft_hit, never vid_hit, so the page keeps no 90-day device copy of it.
#
# CRATE_AUDIO_GATE (default off). An answer built on a phone-fetched clip is kept apart (GATE_STORE,
# disk kind 'gate') beside a chromaprint of that clip, and replayed only to a later scan of the reel
# whose OWN clip carries the same audio (VC.gate_match, checked right after get_source, before any
# Shazam call). A planted answer (another reel's video handed over by a scripted client) never
# matches the real reel's audio, so it is only ever served back to a scan holding the same planted
# audio. Otherwise the normal rules: a confirmed answer lives VID_TTL_S, a best-so-far one BSF_TTL_S
# (with CRATE_BEST_SO_FAR on), a phone-NAMED answer still needs the server's own vouch, the reel's
# display fields (caption, handle, thumbnail, credit, waveform) are never kept and come from the
# matching scan's own read. A server read that matches promotes the answer into the normal store.
# Any X on the reel, a correction or an admin delete drops it; a newer answer built on different
# audio replaces it, so a planted row can never hold a reel's slot.
BEST_SO_FAR = E._speed_flag("CRATE_BEST_SO_FAR", False)
BSF_TTL_S = float(os.environ.get("CRATE_BSF_TTL_S", "43200") or 0)
BSF_BUDGET_FIG = float(os.environ.get("CRATE_BSF_BUDGET_FIG", "90") or 90)
BSF_BARE_TTL_S = float(os.environ.get("CRATE_BSF_BARE_TTL_S", "0") or 0)
BSF_MAX = max(1, int(os.environ.get("CRATE_BSF_MAX", "5000") or 5000))
AUDIO_GATE = E._speed_flag("CRATE_AUDIO_GATE", False)
GATE_MIN = float(os.environ.get("CRATE_AUDIO_GATE_MIN", "0.90") or 0.90)
GATE_DSECS = float(os.environ.get("CRATE_AUDIO_GATE_DSECS", "1.5") or 1.5)
GATE_MAX = max(1, int(os.environ.get("CRATE_AUDIO_GATE_MAX", "5000") or 5000))
RECENT_BUDGET = E._speed_flag("CRATE_RECENT_BUDGET", False)
GATE_STORE = {}      # vkey -> {"fp", "secs", "res", "base", "kind" vid|soft, "t", "ttl"}
_GATE_FP = {}        # scan key -> {"fp", "secs", "t"}: the clip print of a phone-fetched scan
_GATE_FP_TTL = 900.0
_IN_BASE = contextvars.ContextVar("addify_in_base", default=False)
_BSF_NEVER = ("hunt_starved", "shazam_partial", "busy", "edits_pending", "base_uncertain",
              "listen", "uncached", "from_credit", "from_caption", "from_correction")
# per-scan markers a stored row never carries (a replay of it is a replay, not an answer)
_ROW_DROP = ("cached", "_phone_named", "_phone_nomatch", "_phone_fetched", "phone", "joined",
             "vid_hit", "replay", "busy", "vid_ok", "held", "soft_hit", "gate_hit")
_BASE_DROP = ("peaks", "wave", "_phone_named", "_phone_nomatch", "_phone_fetched", "phone",
              "cached", "soft_hit", "gate_hit", "replay", "vid_hit")


def _bsf_on():
    return bool(BEST_SO_FAR and SOFT_CACHE and VID_CACHE_ON and BSF_TTL_S > 0)


def _bsf_why(res):
    """-> (why, ttl) when the best-so-far store may hold this finished answer, else (None, why_not)."""
    r = res or {}
    if r.get("result") != "found" or not r.get("base_song"):
        return None, "no_song"
    for k in _BSF_NEVER:
        if r.get(k):
            return None, k
    ok, why = VC.confirmed(r)
    if ok:
        return None, "confirmed"          # the 90-day store's answer, not this one's
    if why in _SOFT_WHY:
        return why, BSF_TTL_S
    if why == "hunt_budget":
        rest = dict(r, hunt_budget=False)
        ex = r.get("exact") or {}
        f = ex.get("fig")
        if ex.get("url") and isinstance(f, (int, float)) and not isinstance(f, bool) \
                and f >= BSF_BUDGET_FIG and VC.confirmed(rest)[0]:
            return "hunt_budget", BSF_TTL_S
        if BSF_BARE_TTL_S > 0 and VC.confirmed(dict(rest, unsure=False, weak_exact=False,
                                                     crown_rejected=False))[0]:
            return "hunt_budget_bare", BSF_BARE_TTL_S
        return None, "hunt_budget_uncrowned"
    return None, why


def _clip_print(src):
    """-> (raw chromaprint of this scan's clip as ints, clip seconds), or (None, None). JSON only:
    a fingerprint, never audio (hard-rules: Retention)."""
    a = (src or {}).get("audio")
    if not a:
        return None, None
    t0 = time.time()
    fp = secs = None
    try:
        import verify as _V
        fp = _V._fp_raw(a, length=24)
        secs = float(E.duration_of(a) or 0) or None
    except Exception:
        fp = None
    ok = fp is not None and len(fp) > 0 and bool(secs)
    E.tlog("gate_print", time.time() - t0, ok=ok, n=(len(fp) if fp is not None else 0))
    if not ok:
        return None, None
    return [int(v) for v in fp], round(float(secs), 2)


def _gate_fp_keep(key, fp, secs):
    now = time.time()
    with _VID_LOCK:
        for k, v in list(_GATE_FP.items()):
            if now - v["t"] > _GATE_FP_TTL:
                _GATE_FP.pop(k, None)
        _GATE_FP[key] = {"fp": fp, "secs": secs, "t": now}


def _gate_fp_note(key, src):
    """CRATE_AUDIO_GATE: print a phone-fetched clip while its scan runs (a side thread)."""
    fp, secs = _clip_print(src)
    if fp:
        _gate_fp_keep(key, fp, secs)


def _gate_drop(vk, why="drop"):
    with _VID_LOCK:
        g = GATE_STORE.pop(vk, None)
    if g is None:
        return False
    _disk_put("gate", vk, None)
    E.tlog("gate_drop", 0.0, vkey=vk, why=why, kind=g.get("kind"))
    return True


def _gate_has(vk):
    """A live gated answer waits for this reel (CRATE_AUDIO_GATE)."""
    if not (AUDIO_GATE and VID_CACHE_ON and vk):
        return False
    with _VID_LOCK:
        g = GATE_STORE.get(vk)
    return g is not None and not VC.expired(g) and (g.get("kind") == "vid" or _bsf_on())


def _gate_put(key, vk, r, base, kind, ttl, bsf=None):
    """CRATE_AUDIO_GATE: keep an answer built on a phone-fetched clip beside that clip's print.
    kind 'vid' (a confirmed answer) or 'soft' (a best-so-far one). -> True if kept."""
    if not (AUDIO_GATE and VID_CACHE_ON and vk) or not ttl or ttl <= 0:
        return False
    with _VID_LOCK:
        p = _GATE_FP.pop(key, None)
    if not p or not p.get("fp"):
        E.tlog("gate_skip", 0.0, url=key, vkey=vk, why="no_print", kind=kind)
        return False
    # phone-NAMED as well: the server's own vouch, judged as if it had read the clip itself
    c = {k: v for k, v in r.items() if k != "_phone_fetched"}
    phone = bool(_phone_unconfirmed(c))
    pv = None
    if phone:
        if kind == "vid":
            pok, pv = _phone_proven(c) if PROVEN_ON else (False, "off")
            if not pok and pv == "not_proven" and PHONE_FIG90 and _fig90(c):
                pok, pv = _crown_vouches(c)
                pv = "fig90" if pok else pv
            if not pok and pv != "mashup" and POOL_VOUCH and _pool_vouch(c)[0]:
                pok, pv = True, "pool"
        else:
            pok, pv = _phone_name_vouched(c) if POOL_VOUCH else (False, "off")
        if not pok:
            E.tlog("gate_skip", 0.0, url=key, vkey=vk, why="phone_%s" % pv, kind=kind)
            return False
    keep = {k: v for k, v in c.items() if k not in _ROW_DROP and k not in VC.GATE_DISPLAY}
    b = ({k: v for k, v in base.items() if k not in _BASE_DROP and k not in VC.GATE_DISPLAY}
         if isinstance(base, dict) else None)
    if phone:
        keep["phone_proven"] = True
        keep["phone_vouch"] = pv
        _phone_scrub(keep)
        _phone_scrub(b)
    if kind != "vid":
        keep["soft_cache"] = True
        keep["bsf"] = bsf
    now = time.time()
    g = {"fp": p["fp"], "secs": p["secs"], "res": keep, "base": b, "kind": kind, "t": now,
         "ttl": float(ttl)}
    with _VID_LOCK:
        old = GATE_STORE.get(vk)
        if old is not None and not VC.expired(old) and VC.gate_match(
                old.get("fp"), old.get("secs"), p["fp"], p["secs"], GATE_MIN, GATE_DSECS)[0]:
            # the same audio: never downgrade (a confirmed row over a best-so-far one, else strength)
            stands = (old.get("kind") == "vid" and kind != "vid") or (
                old.get("kind") == kind and (not _may_replace(old.get("res"), keep) if kind == "vid"
                                             else _strength(old.get("res")) > _strength(keep)))
            if stands:
                E.tlog("gate_skip", 0.0, url=key, vkey=vk, why="stored_stands", kind=kind)
                return False
        GATE_STORE[vk] = g          # (different audio: the newer read replaces a planted row)
        if len(GATE_STORE) > GATE_MAX:
            for _k, _ in sorted(GATE_STORE.items(),
                                key=lambda kv: kv[1].get("t", 0))[:len(GATE_STORE) - GATE_MAX]:
                GATE_STORE.pop(_k, None)
    _disk_put("gate", vk, {k: g[k] for k in ("fp", "secs", "res", "base", "kind", "ttl")}, t=now)
    E.tlog("gate_store", 0.0, url=key, vkey=vk, kind=kind, why=bsf or "confirmed",
           frames=len(p["fp"]), ttl_h=round(float(ttl) / 3600.0, 1),
           **({"phone_vouch": pv} if phone else {}))
    return True


def _gate_promote(key, vk, g):
    """A SERVER read of the reel matched a gated answer: its audio is the reel's, so it joins the
    normal store (kind 'vid' -> the video store, 'soft' -> the best-so-far hold) and leaves the gate."""
    now = time.time()
    keep = dict(g.get("res") or {})
    keep["audio_proven"] = True
    t = float(g.get("t") or now)           # created when first built: a promotion never renews it
    e = {"res": keep, "base": g.get("base"), "meta": VC.summary(vk, keep, t, now), "t": t,
         "tv": now, "td": now}
    soft = g.get("kind") != "vid"
    if soft:
        if not _bsf_on():
            return False
        e.update(soft=True, ttl=g.get("ttl"), bsf=keep.get("bsf"))
    with _VID_LOCK:
        old = VID_CACHE.get(vk)
        if old is not None and not VC.expired(old) and not (old.get("soft") and not soft):
            return False                   # a live row stands (the early lookup serves it)
        VID_CACHE[vk] = e
    if soft:
        _disk_put("soft", vk, {k: e.get(k) for k in ("res", "base", "meta", "tv", "td", "ttl", "bsf")},
                  t=t)
    else:
        _vid_disk(vk, e)
    _gate_drop(vk, "promoted")
    E.tlog("gate_promote", 0.0, url=key, vkey=vk, kind=g.get("kind"))
    return True


def _gate_try(key, vk, src, res):
    """CRATE_AUDIO_GATE: this scan's clip against the gated answer for its reel.
    -> (answer to replay or None, (print, secs) computed here or None)."""
    if not (AUDIO_GATE and VID_CACHE_ON and vk):
        return None, None
    with _VID_LOCK:
        g = GATE_STORE.get(vk)
    if g is None:
        return None, None
    if VC.expired(g):
        _gate_drop(vk, "expired")
        return None, None
    if g.get("kind") != "vid" and not _bsf_on():
        return None, None
    fp, secs = _clip_print(src)
    ok, sc = VC.gate_match(g.get("fp"), g.get("secs"), fp, secs, GATE_MIN, GATE_DSECS)
    server_read = not (src or {}).get("phone_fetched")
    E.tlog("gate_check", 0.0, url=key, vkey=vk, ok=ok, score=sc, kind=g.get("kind"),
           server_read=server_read)
    if not ok:
        return None, ((fp, secs) if fp else None)
    out = dict(g.get("res") or {})
    for k in VC.GATE_DISPLAY:
        out.pop(k, None)
        if (res or {}).get(k) is not None:
            out[k] = res[k]
    out.update(replay=True, vkey=vk, gate_hit=True, url=key)
    out["soft_hit" if g.get("kind") != "vid" else "vid_hit"] = True
    if not server_read:
        out["_phone_fetched"] = True      # this scan's clip came from its phone, as on any scan
    base = dict(g.get("base") or {}) or None
    if PROVEN_ON:
        _recent_put(vk, out, base)         # a check mark on what this user saw can lock it
    if server_read:
        _gate_promote(key, vk, g)
    return {"full": out, "base": base}, None


def _hunt_cut_store(key, res, ctx, no_corr):
    """The end of a hunt that is not cached as a finished answer: one the hunt budget cut short,
    or a correction that was never downloaded (_phase2). vid_skip, and for a budget cut the name
    row (CACHE 1217), the check-mark record (CRATE_RECENT_BUDGET) and the best-so-far hold of a
    crowned answer (CRATE_BEST_SO_FAR)."""
    ctx = ctx or {}
    res["vid_ok"] = False
    E.tlog("vid_skip", 0.0, url=key, vkey=res.get("vkey"),
           why="hunt_budget" if res.get("hunt_budget") else "correction_transient")
    rvk = res.get("vkey")
    if RECENT_BUDGET and PROVEN_ON and VID_CACHE_ON and rvk and not _vid_replayed(res):
        # CACHEBUSY 1218: what this scan answered, so an owner's check mark can lock it (every
        # other finished answer gets this in _vid_put)
        _recent_put(rvk, res, ctx.get("base_view"))
    if res.get("hunt_budget") and no_corr and not ctx.get("forced"):
        # CACHE 1217: the song was named on full evidence; only the edit hunt was cut.
        # Keep the NAME (never this answer): the next scan names at once and hunts again.
        _name_put(key, res, ctx.get("base_view"), "hunt_budget")
        if _bsf_on() and rvk and not _vid_replayed(res):
            # CACHEBUSY 1218: a crowned budget answer (figure >= BSF_BUDGET_FIG) is held whole
            # for BSF_TTL_S; _bsf_why refuses the rest (vid_soft_skip)
            _soft_put(key, rvk, res, ctx.get("base_view"))


def _gate_reply(key, gh, t0):
    """The answer a gated hit sends: on a /base, the /base payload (edits_pending) with the whole
    answer parked in the replay slot for the page's /edits (the vid store's own /base replay,
    _answer_get); otherwise the whole answer."""
    full = gh["full"]
    full["secs"] = round(time.time() - t0, 1)
    E.tlog("gate_hit", time.time() - t0, url=key, vkey=full.get("vkey"),
           hunted=bool(full.get("hunted")), base=bool(_IN_BASE.get()))
    if _IN_BASE.get() and full.get("hunted"):
        _replay_put(key, full)
        bv = VC.base_view(full, gh.get("base"))
        bv["edits_pending"] = True
        for k in ("replay", "vid_hit", "soft_hit", "gate_hit", "vkey", "_phone_fetched",
                  "secs") + VC.GATE_DISPLAY:
            if full.get(k) is not None:
                bv[k] = full[k]
        return bv
    return full


def _fig90(res):
    """A finished, confirmed answer whose crown the server verified and prints figure >= 90."""
    r = res or {}
    if r.get("result") != "found" or not r.get("base_song") or r.get("crown_is_source"):
        return False
    ex = r.get("exact") or None
    if not isinstance(ex, dict) or not ex.get("url"):
        return False
    f = ex.get("fig")
    if not isinstance(f, (int, float)) or isinstance(f, bool) or f < 90:
        return False
    return VC.confirmed(r)[0]


def _crown_vouches(res):
    """-> (ok, why): the crowned upload (title fetched by the server, audio verified against
    the clip by the server) names the phone's song and artist, and there is one song."""
    r = res or {}
    if not isinstance(r.get("exact"), dict) or not r["exact"].get("url"):
        return False, "no_crown"
    if len(r.get("songs") or ()) > 1 or len(r.get("sections") or ()) > 1:
        return False, "mashup"
    ex = r.get("exact") or {}
    sw = _closest_song_words(r.get("base_song"))
    if not _closest_names_song(ex.get("title"), sw, _closest_words(r.get("base_artist"), sw)):
        return False, "crown_not_song"
    an = _closest_artist_names(r.get("base_artist"), sw)
    if an and not _closest_artist_named(ex, an):
        return False, "crown_not_artist"
    return True, "ok"


def _phone_scrub(d):
    """Drop phone-supplied links and art the crown cannot vouch for (any host off the lists)."""
    if not isinstance(d, dict):
        return d
    if d.get("shazam") and not _host_in(d["shazam"], _PROVEN_LINK_HOSTS):
        d["shazam"] = None
    if d.get("art") and not _host_in(d["art"], _PROVEN_ART_HOSTS):
        d["art"] = None
    d.pop("probes", None)
    return d


def _same_answer(a, b):
    """True when two finished answers are the same scan's answer (stored copy vs the dict)."""
    a, b = a or {}, b or {}
    return ((a.get("exact") or {}).get("url") == (b.get("exact") or {}).get("url")
            and a.get("secs") == b.get("secs") and a.get("base_song") == b.get("base_song"))


def _hold_best(ctx, res):
    """The stored answer for this reel when the hunt that just finished is weaker, else None.
    Never for ?nocache=1 (the tester sees the fresh hunt), a correction scan, or a shadow."""
    if not (PROVEN_ON and VID_CACHE_ON) or not isinstance(res, dict):
        return None
    if (ctx or {}).get("forced") or (ctx or {}).get("correction") is not None \
            or res.get("from_correction"):
        return None
    vk = res.get("vkey")
    if not vk:
        return None
    e = _vid_get(vk, check_dead=False)
    if e is None or _may_replace(e.get("res"), res):
        return None
    out = dict(e["res"])
    out.update(vid_hit=True, vkey=vk, replay=True, held=True)
    E.tlog("proven_hold", 0.0, url=(ctx or {}).get("key"), vkey=vk,
           kept=((out.get("exact") or {}).get("url")), kept_s=list(_strength(out)),
           new=((res.get("exact") or {}).get("url")), new_s=list(_strength(res)))
    return out


# The answers the server finished recently, per reel, whether or not the store kept them (a
# phone-named answer is not kept): a user's check mark names one of these, never an answer of
# its own. RAM only, CHECK_TTL_S, newest RECENT_MAX reels.
_RECENT = {}
RECENT_MAX = 5000
CHECK_TTL_S = float(os.environ.get("CRATE_CHECK_TTL_S", "86400") or 86400)


def _recent_put(vk, r, base=None):
    try:
        phone = bool(_phone_unconfirmed(r))
    except Exception:
        phone = True
    keep = {k: v for k, v in r.items()
            if k not in ("cached", "_phone_named", "_phone_nomatch", "_phone_fetched", "phone", "joined",
                         "vid_hit", "replay", "busy", "vid_ok", "held",
                         # CACHEBUSY 1218: a check mark on a best-so-far / gated replay locks the
                         # answer itself; a locked row carrying soft_cache would be replaceable
                         "soft_cache", "bsf", "soft_hit", "gate_hit")}
    b = ({k: v for k, v in base.items()
          if k not in ("peaks", "wave", "_phone_named", "_phone_nomatch", "_phone_fetched", "phone",
                         "cached")}
         if isinstance(base, dict) else None)
    with _VID_LOCK:
        lst = [x for x in _RECENT.pop(vk, []) if time.time() - x["t"] < CHECK_TTL_S][-3:]
        lst.append({"t": time.time(), "res": keep, "base": b, "phone": phone,
                    "pf": _phone_fetched(r)})
        _RECENT[vk] = lst
        while len(_RECENT) > RECENT_MAX:
            _RECENT.pop(next(iter(_RECENT)), None)


def _said(r):
    """(crown url, song) a user voted on: the page sends crown_url = the crown's url, or none."""
    r = r or {}
    return ((r.get("exact") or {}).get("url") or "", (r.get("base_song") or "").strip().lower())


# OWNERS ONLY (owners' decision, Thu 17 Dec 2026, 9:01 PM ET). Only the two owners' check marks
# may save or lock an answer for everyone. CRATE_CHECK_TRUSTED_ONLY (default on, with the owner
# lock on): anyone else's check mark is feedback only (the feedback log keeps it) and never writes
# or marks the shared store (check_lock why=feedback_only). Live 11-17 Dec it stored a stranger's
# confident answer for 90 days 6 times (why locked_recent / locked_stored), so a stranger ticking a
# wrong edit could make it stick. Off: the 2026-12-11 vote (user_locked, normal TTL, tiebreak).
CHECK_TRUSTED_ONLY = E._speed_flag("CRATE_CHECK_TRUSTED_ONLY", True)


def _check_lock(obj, owner=None):
    """A check mark ("right version?" yes: kind result, verdict right) on the answer that user
    saw: the reel's stored row when it is that answer, or else the matching answer this server
    finished for the reel in the last CHECK_TTL_S (a phone-named answer, a not-sure list).

    From an OWNER (`owner`: owners.who) it LOCKS that answer for good (owner_locked: never
    expires, survives deploys, beats every other answer, only an owner's X, a correction or an
    admin delete clear it), whatever the store would think of it on its own: unsure, or a
    phone-named crown that does not vouch for the song (scrubbed like a proven one).
    From anyone else (OWNER LOCK on) it is feedback only (CRATE_CHECK_TRUSTED_ONLY, default on:
    why=feedback_only, nothing written). With that flag off it is a vote (user_locked): it marks a stored row, or
    stores a confirmed answer (VC.confirmed; a phone-named one only when its crown vouches,
    _crown_vouches) for the normal VID_TTL_S, never over a stronger stored answer. With
    CRATE_OWNER_LOCK=0 anyone's check mark locks, as on 2026-12-10. Never over a different
    locked row: the first lock stands until an X clears it. -> why (str), logged as check_lock."""
    o = obj or {}
    if not (PROVEN_ON and VID_CACHE_ON) or o.get("kind") != "result" or o.get("verdict") != "right":
        return None
    url = o.get("url") if isinstance(o.get("url"), str) else ""
    vk = _vkey_for(url, network=False) if url else None
    if not vk:
        return None
    crown = (o.get("crown_url") or "").strip() if isinstance(o.get("crown_url"), str) else ""
    song = (o.get("guess_song") or "").strip().lower() if isinstance(o.get("guess_song"), str) else ""
    own = bool(owner) and _owner_on()
    gate = _owner_on()                   # the 2026-12-11 rule (else: anyone's mark locks)
    if gate and not own and CHECK_TRUSTED_ONLY:
        # OWNERS ONLY: a stranger's check mark is feedback, never a write to the shared store
        E.tlog("check_lock", 0.0, url=url.split("?")[0], vkey=vk, crown=crown or None,
               why="feedback_only")
        return "feedback_only"

    def seen(r):
        cu, sg = _said(r)
        return cu == crown and (bool(crown) or (bool(song) and sg == song))

    def mark(r):
        r["user_locked"] = True
        if own:
            r["owner_locked"] = True
            r["owner_by"] = owner
            r["owner_t"] = round(time.time(), 1)

    why = "no_match"
    with _VID_LOCK:
        e = VID_CACHE.get(vk)
    # CRATE_SOFT_CACHE: a held no-crown answer is not a stored one: a check mark reads the
    # recent answers (only an owner keeps an unsure answer) and never writes the soft row to disk
    live = e if (e is not None and not VC.expired(e) and not e.get("soft")) else None
    if live is not None and seen(live.get("res")):
        if not live["res"].get("user_locked") or (own and not live["res"].get("owner_locked")):
            mark(live["res"])
            _vid_disk(vk, live)
        why = "owner_locked_stored" if own else "locked_stored"
    elif live is not None and (_owner_held(live.get("res")) if own else _locked(live.get("res"))):
        why = "other_locked_stands"
    else:
        with _VID_LOCK:
            cands = [x for x in _RECENT.get(vk, []) if time.time() - x["t"] < CHECK_TTL_S
                     and seen(x["res"])]
        x = cands[-1] if cands else None
        if x is None and _bsf_on() and e is not None and e.get("soft") and not VC.expired(e) \
                and seen(e.get("res")):
            # CACHEBUSY 1218: a best-so-far row survives a restart, _RECENT does not; it is what
            # this user was shown (its phone text already scrubbed when it was held)
            _sr = {k: v for k, v in (e.get("res") or {}).items() if k not in ("soft_cache", "bsf")}
            x = {"res": _sr, "base": e.get("base"), "phone": bool(_sr.get("phone_vouch")),
                 "pf": False}
        r = dict(x["res"]) if x else None
        if r is None:
            why = "not_seen"
        elif r.get("result") != "found" or not r.get("base_song") or r.get("busy") \
                or (r.get("shazam_partial") and not own):
            why = "not_an_answer"
        elif x.get("pf") and not own:
            why = "phone_fetched"           # PHONE FETCH: the clip itself was client input
        elif x["phone"] and not own and not _crown_vouches(r)[0]:
            why = "phone_" + _crown_vouches(r)[1]
        elif gate and not own and not VC.confirmed(r)[0]:
            why = "vote_unconfirmed_" + VC.confirmed(r)[1]   # only an owner keeps an unsure answer
        else:
            mark(r)
            b = dict(x["base"]) if isinstance(x.get("base"), dict) else None
            if x["phone"]:
                if _crown_vouches(r)[0]:
                    r["phone_proven"] = True
                _phone_scrub(r)
                _phone_scrub(b)
            now = time.time()
            ne = {"res": r, "base": b, "meta": VC.summary(vk, r, now, now), "t": now,
                  "tv": now, "td": now}
            with _VID_LOCK:
                cur = VID_CACHE.get(vk)
                if cur is not None and cur is not e:
                    ne, why = None, "raced"       # a newer row landed meanwhile: it stands
                elif gate and live is not None and not _may_replace(live.get("res"), r):
                    ne, why = None, "stored_stands"   # a vote never beats a stronger answer
                else:
                    VID_CACHE[vk] = ne
            if ne is not None:
                _vid_disk(vk, ne)
                why = "owner_locked_recent" if own else "locked_recent"
    E.tlog("check_lock", 0.0, url=url.split("?")[0], vkey=vk, crown=crown or None, why=why,
           **({"owner": owner} if own else {}))
    return why


def _x_drop(obj, owner=None):
    """An X on a result (or the "Which one was it?" pick after it) drops the stored answer it
    was about: the video row, URL rows and the TikTok sound row holding that crown. Only rows
    whose crown is the X'd upload (or any, when the X named none). An owner-locked video row
    (_check_lock) goes only for an owner's X (`owner`: the owner's name, owners.who).
    -> counts dict or None."""
    o = obj or {}
    kind, verdict = o.get("kind"), o.get("verdict")
    if not ((kind == "result" and verdict == "wrong") or kind == "correction"):
        return None
    url = o.get("url") if isinstance(o.get("url"), str) else ""
    if not url:
        return None
    crown = (o.get("crown_url") or "").strip() if isinstance(o.get("crown_url"), str) else ""

    def hit(r):
        return not crown or ((r or {}).get("exact") or {}).get("url") == crown

    vk = _vkey_for(url, network=False)
    key = url.split("?")[0]
    dv = du = ds = 0
    sids = set()
    if vk:
        with _VID_LOCK:
            e = VID_CACHE.get(vk)
        if e is not None and (hit(e.get("res")) or e.get("soft")):
            sids.add(_corr_sid(e.get("res")))
            dv = int(_vid_drop(vk, "owner_x" if owner and _owner_on() else "x_mark"))
        _name_drop(vk, "x_mark")         # CACHE 1217: any X on the reel, the name may be what was wrong
        _gate_drop(vk, "owner_x" if owner and _owner_on() else "x_mark")   # CACHEBUSY 1218: any X
    for ck, r in list(CACHE.items()):
        if (ck == key or (vk and ((r or {}).get("vkey") == vk or VC.vkey_of(ck) == vk))) \
                and (r or {}).get("result") == "found" and hit(r):
            sids.add(_corr_sid(r))
            CACHE.pop(ck, None)
            _FAIL_AT.pop(ck, None)
            _disk_put("url", ck, None)
            du += 1
    for sid in sids - {None}:
        if sid in SOUND_CACHE and hit(SOUND_CACHE[sid]):
            SOUND_CACHE.pop(sid, None)
            _disk_put("sound", sid, None)
            ds += 1
    E.tlog("x_drop", 0.0, url=key, vkey=vk, crown=crown or None, vid=dv, urls=du, sounds=ds,
           **({"owner": owner} if owner else {}))
    return {"vid": dv, "urls": du, "sounds": ds}


def _vid_put(key, res, base=None):
    """Save a finished answer under its video key when it is confirmed (VC.confirmed) and the
    server stands behind it (never a replayed one; a phone-named one only when _phone_proven),
    and never over a stronger stored answer (_may_replace). Marks
    res["vid_ok"] for the page's device copy, which keeps phone-named answers too: the phone
    trusts its own scan. Logs vid_store / vid_skip with the reason, every finished scan."""
    r = res if isinstance(res, dict) else {}
    vk = r.get("vkey")
    ok, why = VC.confirmed(r)
    replayed = _vid_replayed(r)
    r["vid_ok"] = bool(ok and vk and not replayed and VID_CACHE_ON)
    if not VID_CACHE_ON:
        return False
    if vk and not replayed and PROVEN_ON:
        _recent_put(vk, r, base)         # what this scan answered, for a later check mark
    if not vk:
        ok, why = False, "no_vkey"
    elif replayed:
        ok, why = False, "replayed"
    phone = False
    pwhy = None
    if ok and vk and not replayed and _phone_unconfirmed(r):
        # ONE REEL, ONE BEST ANSWER: a proven crown the server verified itself is kept even
        # when the phone named the song (see _phone_proven); anything else stays phone-only
        pok, pwhy = _phone_proven(r) if PROVEN_ON else (False, "off")
        if not pok and pwhy == "not_proven" and PHONE_FIG90 and _fig90(r):
            pok, pwhy = _crown_vouches(r)
            if pok:
                pwhy = "fig90"
        if not pok and pwhy != "mashup" and POOL_VOUCH:
            # CACHE 1217: rows the server scored against the clip it fetched name the song
            _vok, _vwhy = _pool_vouch(r)
            if _vok:
                pok, pwhy = True, "pool"
            elif _vwhy not in ("no_row", "off"):
                pwhy = "%s+pool_%s" % (pwhy, _vwhy)
        if _phone_fetched(r):
            # PHONE FETCH: the crown was verified against the phone's audio, so "proven" proves
            # nothing about the reel itself
            pok, pwhy = False, "phone_fetched"
        if pok:
            phone, why = True, {"fig90": "phone_fig90", "pool": "phone_pool"}.get(pwhy, "phone_proven")
        else:
            ok, why = False, "phone_named"
    if ok and vk and not replayed and PROVEN_ON:
        with _VID_LOCK:
            _old = VID_CACHE.get(vk)
        if _old is not None and not VC.expired(_old) and not _may_replace(_old.get("res"), r):
            ok, why = False, "stored_stands"
            r["vid_ok"] = False
    E.tlog("vid_store" if ok else "vid_skip", 0.0, url=key, vkey=vk, why=why,
           **({"phone_why": pwhy} if pwhy and pwhy != "ok" else {}))
    if not ok:
        if why in _SOFT_WHY and vk and not replayed:
            _soft_put(key, vk, r, base)
            _name_put(key, r, base, why)     # CACHE 1217: the name, for the next /base
        elif why == "phone_named" and pwhy == "phone_fetched" and vk and not replayed and AUDIO_GATE:
            # CACHEBUSY 1218: a confirmed answer kept out only because the PHONE read the clip:
            # shared behind the audio gate (same audio, same answer)
            _gate_put(key, vk, r, base, "vid", VC.VID_TTL_S)
        return False
    now = time.time()
    keep = {k: v for k, v in r.items()
            if k not in ("cached", "_phone_named", "_phone_nomatch", "_phone_fetched", "phone", "joined",
                         "vid_hit", "replay", "busy", "vid_ok", "held")}
    b = None
    if isinstance(base, dict):
        b = {k: v for k, v in base.items()
             if k not in ("peaks", "wave", "_phone_named", "_phone_nomatch", "_phone_fetched", "phone",
                         "cached")}
    if phone:
        keep["phone_proven"] = True
        if why == "phone_pool":
            keep["phone_vouch"] = "pool"   # CACHE 1217: which proof let a phone-named answer in
        _phone_scrub(keep)
        _phone_scrub(b)
    e = {"res": keep, "base": b, "meta": VC.summary(vk, keep, now, now), "t": now, "tv": now,
         "td": now}
    with _VID_LOCK:
        _old = VID_CACHE.get(vk)
        if (PROVEN_ON and _old is not None and _old.get("res") is not keep
                and not VC.expired(_old) and not _may_replace(_old.get("res"), keep)):
            r["vid_ok"] = False       # a stronger row landed while this one was being built
            E.tlog("vid_skip", 0.0, url=key, vkey=vk, why="stored_stands")
            return False
        VID_CACHE[vk] = e
        if len(VID_CACHE) > VID_MAX:
            for _k, _e in sorted(((k_, e_) for k_, e_ in VID_CACHE.items()
                                  if not _owner_held(e_.get("res"))),       # OWNER LOCK: kept
                                 key=lambda kv: kv[1].get("t", 0))[:len(VID_CACHE) - VID_MAX]:
                VID_CACHE.pop(_k, None)
    _vid_disk(vk, e)
    _name_drop(vk, "stored")             # CACHE 1217: the full answer replaces the name row
    _gate_drop(vk, "stored")             # CACHEBUSY 1218: a server-read answer replaces a gated one
    return True


def _soft_put(key, vk, r, base=None):
    """CRATE_SOFT_CACHE: hold a finished no-crown answer for SOFT_TTL_S, RAM only. Never over
    a live entry that is not itself soft, never a phone-named answer the server cannot vouch for
    (CACHE 1217: _phone_name_vouched, behind CRATE_PHONE_POOL_VOUCH). -> True if held.
    CACHEBUSY 1218, CRATE_BEST_SO_FAR on: the best-so-far store instead (_bsf_why picks what it
    holds and for how long, on disk, never downgraded inside its window), and with CRATE_AUDIO_GATE
    on a phone-fetched answer goes to the audio gate (_gate_put kind 'soft')."""
    bsf = _bsf_on()
    if not (SOFT_CACHE and VID_CACHE_ON and (VC.SOFT_TTL_S > 0 or bsf)):
        return False
    if r.get("result") != "found" or not r.get("base_song"):
        return False
    bw, ttl = None, VC.SOFT_TTL_S
    if bsf:
        bw, ttl = _bsf_why(r)
        if bw is None:
            E.tlog("vid_soft_skip", 0.0, url=key, vkey=vk, why=ttl)    # (ttl holds why_not here)
            return False
        if _phone_fetched(r):
            if AUDIO_GATE:
                return _gate_put(key, vk, r, base, "soft", ttl, bw)
            E.tlog("vid_soft_skip", 0.0, url=key, vkey=vk, why="phone_fetched")
            return False
    phone = bool(_phone_unconfirmed(r))
    pv = None
    if phone:
        if not POOL_VOUCH:
            return False
        _pok, pv = _phone_name_vouched(r)
        if not _pok:
            if bsf:
                E.tlog("vid_soft_skip", 0.0, url=key, vkey=vk, why="phone_%s" % pv)
            return False
    if not bsf and any(r.get(k) for k in ("hunt_budget", "hunt_starved", "shazam_partial", "busy",
                                          "edits_pending", "base_uncertain", "listen")):
        return False
    now = time.time()
    keep = {k: v for k, v in r.items()
            if k not in ("cached", "_phone_named", "_phone_nomatch", "_phone_fetched", "phone", "joined",
                         "vid_hit", "replay", "busy", "vid_ok", "held", "soft_hit", "gate_hit")}
    keep["soft_cache"] = True
    if bsf:
        keep["bsf"] = bw
    b = None
    if isinstance(base, dict):
        b = {k: v for k, v in base.items()
             if k not in ("peaks", "wave", "_phone_named", "_phone_nomatch", "_phone_fetched", "phone",
                         "cached")}
    if phone:
        keep["phone_vouch"] = pv
        _phone_scrub(keep)
        _phone_scrub(b)
    e = {"res": keep, "base": b, "meta": VC.summary(vk, keep, now, now), "t": now, "tv": now,
         "td": now, "soft": True}
    if bsf:
        e.update(ttl=float(ttl), bsf=bw)
    with _VID_LOCK:
        _old = VID_CACHE.get(vk)
        if _old is not None and not _old.get("soft") and not VC.expired(_old):
            return False
        if bsf and _old is not None and _old.get("soft") and not VC.expired(_old) \
                and _strength(_old.get("res")) > _strength(keep):
            # BEST SO FAR: a weaker answer inside the window never replaces a stronger held one
            E.tlog("vid_soft_skip", 0.0, url=key, vkey=vk, why="stronger_held")
            return False
        VID_CACHE[vk] = e
        _gone = []
        if bsf:
            soft = [(k_, e_) for k_, e_ in VID_CACHE.items() if e_.get("soft")]
            if len(soft) > BSF_MAX:            # oldest held rows out first, never a stored one
                for _k, _ in sorted(soft, key=lambda kv: kv[1].get("t", 0))[:len(soft) - BSF_MAX]:
                    VID_CACHE.pop(_k, None)
                    _gone.append(_k)
    if bsf:
        _disk_put("soft", vk, {k: e.get(k) for k in ("res", "base", "meta", "tv", "td", "ttl", "bsf")},
                  t=now)
        for _k in _gone:
            _disk_put("soft", _k, None)
    E.tlog("vid_soft", 0.0, url=key, vkey=vk,
           why=(bw if bsf else next((k for k in _SOFT_WHY if r.get(k)), "")),
           ttl=ttl, **({"phone_vouch": pv} if phone else {}), **({"disk": True} if bsf else {}))
    return True


# ------------------------------------------------ CACHE 1217: A SCAN DONE ONCE, SHARED BY EVERYONE
# Live 11-18 Dec (tlog, 320 finished scans): 47 stored, 273 not. Of those 273, 89 were phone-named
# (vid_skip why=phone_named: 44 not_proven, 7 crown_not_song, 7 crown_not_artist, 2 mashup, 28
# phone_fetched, 1 more) and 76 were cut by the hunt budget, and 98 unsure (75 of them
# phone-named, so the 30 min soft hold refused them too). Two rules, each with its own switch:
#
# CRATE_PHONE_POOL_VOUCH (default on). The 2026-09-27 rule stands: one phone's word never reaches
# the shared stores. But the server often proves the phone's song ITSELF: it downloaded uploads
# whose own titles name that song, and scored their audio against the clip IT fetched (never a
# phone-fetched clip). A row vouches when its raw chromaprint overlap is above E.FP_FLOOR (0.62:
# over 576 labelled pairs every wrong pair read <= 0.613), its core is at E.CORE_EDIT or above, and
# _closest_usable stands it (its title is the song's own words, it is not another song or texture
# only, and below CORE_SAME the artist is named); between them the vouching rows must name EVERY
# name in the artist credit (_crown_vouches needs only one). One song only (no mashup list), and the
# phone's text must not carry a link (_phone_text_ok). A vouched answer is kept like a server-named
# one: a confirmed answer goes in the video store (why=phone_pool), an unsure one gets the soft
# hold, and the phone's links and art are scrubbed (_phone_scrub). It is never LOCKED (_proven still
# needs figure 100), so any stronger answer replaces it and any X drops it.
#
# CRATE_NAME_CACHE (default on), CRATE_NAME_TTL_DAYS (default 7). A hunt the budget cut short
# (hunt_budget) or one that ended unsure is never replayed as a final answer (Konnor item 4), but
# the SONG was named on full evidence. Its name row answers the next /base for the reel at once
# (the /base payload the first scan sent, scrubbed, edits_pending), and the page's /edits then
# finds no parked session and runs the whole scan again (_edits_job / identify_edits: the cold path
# a restart already uses), so the edit hunt always runs and its answer is saved by the normal
# rules. Name rows live NAME_TTL_S from the last scan that named the song (each budget-cut or
# unsure rescan writes it again), on disk under VC.VID_EPOCH (a deploy keeps them,
# an epoch bump or a rollback to older code drops them), and go on any X on the reel, a correction
# for it, an admin delete, a starved hunt, or a full answer stored for the reel.
POOL_VOUCH = E._speed_flag("CRATE_PHONE_POOL_VOUCH", True)
NAME_CACHE = E._speed_flag("CRATE_NAME_CACHE", True)
NAME_TTL_S = float(os.environ.get("CRATE_NAME_TTL_DAYS", "7") or 0) * 86400.0
NAMES = {}           # vkey -> {"base", "song", "artist", "url", "why", "t"}
_NAME_WHY = ("hunt_budget",) + _SOFT_WHY
_URLISH = re.compile(r"https?:|://|www\.|\.(?:com|net|org|io|ly|gg|me|co|app|link)(?:/|\b)", re.I)


def _phone_text_ok(res):
    """The phone's song and artist read like a title and a credit: short, no link, no control
    characters. A scripted client cannot ride a vouched song with a URL in the artist slot."""
    r = res or {}
    for k, cap in (("base_song", 160), ("base_artist", 160)):
        v = r.get(k) or ""
        if not isinstance(v, str) or len(v) > cap or _URLISH.search(v) \
                or any(ord(ch) < 32 for ch in v):
            return False
    return True


def _pool_vouch(res):
    """-> (ok, why). Rows the server downloaded and scored against the clip prove the phone's
    song (see CRATE_PHONE_POOL_VOUCH above). Never for a phone-fetched clip."""
    r = res or {}
    if not POOL_VOUCH:
        return False, "off"
    if _phone_fetched(r):
        return False, "phone_fetched"
    if len(r.get("songs") or ()) > 1 or len(r.get("sections") or ()) > 1:
        return False, "mashup"
    if not _phone_text_ok(r):
        return False, "phone_text"
    sw = _closest_song_words(r.get("base_song"))
    if not sw:
        return False, "no_song"
    aw = _closest_words(r.get("base_artist"), sw)
    an = _closest_artist_names(r.get("base_artist"), sw)
    rows = [x for x in [r.get("exact")] + list(r.get("candidates") or [])
            if isinstance(x, dict) and x.get("url")]
    good = []
    for x in rows:
        fp, core = x.get("fp_raw"), x.get("core")
        if not isinstance(fp, (int, float)) or isinstance(fp, bool) or fp <= E.FP_FLOOR:
            continue
        if not isinstance(core, (int, float)) or core < E.CORE_EDIT:
            continue
        if _closest_usable(x, sw, aw, an):
            good.append(x)
    if not good:
        return False, "no_row"
    if an:
        hay = set()
        for x in good:
            hay |= _closest_words("%s %s" % (x.get("title") or "", x.get("uploader") or ""),
                                  {w for n in an for w in n})
        if not all(n <= hay for n in an):
            return False, "artist_unnamed"
    return True, "pool"


def _phone_name_vouched(res):
    """-> (ok, why): the server stands behind a phone's song NAME (not the whole answer): the
    crown vouches at any figure (_crown_vouches), or the pool does (_pool_vouch)."""
    r = res or {}
    if _phone_fetched(r):
        return False, "phone_fetched"
    if not _phone_text_ok(r):
        return False, "phone_text"
    if (r.get("exact") or {}).get("url") and _crown_vouches(r)[0]:
        return True, "crown"
    return _pool_vouch(r)


def _name_ok(res):
    """-> (ok, why). The song was named on full evidence, whatever the hunt then found."""
    r = res or {}
    if r.get("result") != "found" or not r.get("base_song"):
        return False, "no_song"
    for k in ("busy", "shazam_partial", "base_uncertain", "from_credit", "from_caption", "listen",
              "edits_pending", "from_correction", "hunt_starved", "uncached"):
        if r.get(k):
            return False, k
    if (r.get("correction") or {}) and not (r.get("correction") or {}).get("ok", True):
        return False, "correction_refused"
    if _phone_unconfirmed(r):
        ok, why = _phone_name_vouched(r)
        if not ok:
            return False, "phone_" + why
    return True, "ok"


def _name_scrub_base(res, base):
    """The /base payload a name row answers with: the one the first scan sent when it is at
    hand, else the finished answer with its hunt half removed (VC.base_view). Phone-only and
    per-scan keys out, phone links and art scrubbed."""
    v = VC.base_view(res, base if isinstance(base, dict) else None)
    for k in ("_phone_named", "_phone_nomatch", "_phone_fetched", "phone", "cached",
              "replay", "vid_hit", "vid_ok", "held", "joined", "soft_cache", "user_locked",
              "owner_locked", "owner_by", "owner_t", "name_hit", "secs"):
        v.pop(k, None)
    if _phone_unconfirmed(res):
        _phone_scrub(v)
    return v


def _name_put(key, res, base=None, why=""):
    """Keep the song NAME of a finished answer the store did not keep (why in _NAME_WHY).
    -> True if a name row was written. Logs name_store / name_skip."""
    r = res if isinstance(res, dict) else {}
    vk = r.get("vkey")
    if not (NAME_CACHE and VID_CACHE_ON and NAME_TTL_S > 0 and vk) or _vid_replayed(r):
        return False
    if why not in _NAME_WHY:
        return False
    ok, nwhy = _name_ok(r)
    if not ok:
        E.tlog("name_skip", 0.0, url=key, vkey=vk, why=nwhy, cause=why)
        return False
    now = time.time()
    b = _name_scrub_base(r, base)
    e = {"base": b, "song": r.get("base_song"), "artist": r.get("base_artist"),
         "url": key, "why": why, "t": now,
         "phone": bool(_phone_unconfirmed(r))}
    with _VID_LOCK:
        NAMES[vk] = e
        if len(NAMES) > VID_MAX:
            for _k, _ in sorted(NAMES.items(), key=lambda kv: kv[1].get("t", 0))[:len(NAMES) - VID_MAX]:
                NAMES.pop(_k, None)
    _disk_put("name", vk, {k: e.get(k) for k in ("base", "song", "artist", "url", "why", "phone")},
              t=now)
    E.tlog("name_store", 0.0, url=key, vkey=vk, why=why, phone=e["phone"],
           ttl_d=round(NAME_TTL_S / 86400.0, 1))
    return True


def _name_get(vk):
    if not (NAME_CACHE and VID_CACHE_ON and vk):
        return None
    with _VID_LOCK:
        e = NAMES.get(vk)
    if e is None:
        return None
    if time.time() - float(e.get("t") or 0) > NAME_TTL_S:
        _name_drop(vk, "expired")
        return None
    return e


def _name_drop(vk, why="drop"):
    with _VID_LOCK:
        e = NAMES.pop(vk, None)
    if e is None:
        return False
    _disk_put("name", vk, None)
    E.tlog("name_drop", 0.0, vkey=vk, why=why)
    return True


def _name_answer(key, vk, e):
    """A name row shaped as a real /base: the song, edits_pending, no hunt half. Not `replay`
    or `cached`: the hunt that follows is a real one (the page counts the scan, and it does not
    hold the name back as a believable replay)."""
    out = dict(e.get("base") or {})
    out["result"] = "found"
    out["edits_pending"] = True
    out["exact"] = None
    out["candidates"] = []
    out["decisive"] = False
    out["name_hit"] = True
    out["vkey"] = vk
    for k in ("replay", "vid_hit", "cached", "hunted"):
        out.pop(k, None)
    return out


# CACHE 1217 B (zero errors): THE HUNT AFTER A NAME HIT. The page's /edits after a name hit finds
# no parked session and runs the whole scan (_name_hunt). It must not lose a route the first scan
# had: the relays, the reel cache, the patience and the paid route live inside ig.get_reel and run
# there as on any scan, and the phone's own read of the reel (?pf=, bound only on /base and /find)
# is carried over from the /base the name answered (_NAME_HITS keeps its phone_fetch slot, the same
# slot the phone POSTs its read into). And it must not end in an error card the first scan never
# showed: when the whole scan cannot read the reel, is refused (busy, rate_limited, starved) or ends
# with no song, the user keeps the name, as a finished named answer with no hunt (name_rescue, tlog
# name_rescue), never stored anywhere. A song the new scan names, or the engine's own retraction
# (base_uncertain), still stands.
_NAME_HITS = {}       # scan key -> {"t", "vk", "slot", "base"}: a /base a name row answered
_NAME_HUNTS = {}      # scan key -> that entry, while its hunt runs (the gate's starve guard reads it)
_NAME_HIT_TTL = 300.0
_NAME_FAILED = ("error", "rate_limited", "no_match", "engine_down", "busy", "aborted_server")


def _name_hit_note(key, vk, e):
    now = time.time()
    with _VID_LOCK:
        for k, v in list(_NAME_HITS.items()):
            if now - v["t"] > _NAME_HIT_TTL:
                _NAME_HITS.pop(k, None)
        _NAME_HITS[key] = {"t": now, "vk": vk, "slot": PF.CUR.get(),
                           "base": dict((e or {}).get("base") or {})}


def _name_hit_take(key):
    with _VID_LOCK:
        v = _NAME_HITS.pop(key, None)
    if v is not None and time.time() - v["t"] <= _NAME_HIT_TTL:
        return v
    return None


def _name_hunt_failed(res):
    """True for a hunt outcome that must not replace the name the user already has."""
    if not isinstance(res, dict):
        return True
    if res.get("busy") or res.get("result") in _NAME_FAILED:
        return True
    return res.get("result") == "found" and not res.get("base_song") and not res.get("base_uncertain")


def _name_rescue(nh, key, why):
    """The name the user already has, as a finished named answer with no hunt. Never stored."""
    out = _name_answer(key, nh["vk"], {"base": nh.get("base") or {}})
    out.pop("name_hit", None)
    out["edits_pending"] = False
    out["name_rescue"] = (why or "failed")[:80]
    out["uncached"] = True               # the page keeps no soft copy of it either
    out["vid_ok"] = False
    E.tlog("name_rescue", 0.0, url=key, vkey=nh["vk"], why=out["name_rescue"])
    return out


def _name_hunt(url, key, forced, nh, on_cand=None):
    """The whole scan for the /edits that follows a name hit (identify_edits / _edits_job cold path),
    with the /base's phone-fetch slot bound, and the name kept on any failure (see above)."""
    _NAME_HUNTS[key] = nh
    ctx = None
    try:
        tok = PF.CUR.set(nh.get("slot")) if nh.get("slot") is not None else None
        try:
            res, ctx = _p1(url, key, forced)
        finally:
            if tok is not None:
                PF.CUR.reset(tok)
        if ctx and ctx.get("worth"):
            res = _p2(ctx, on_cand=on_cand)
        elif ctx and not _name_hunt_failed(res):
            _cache_put(key, res)                 # named, nothing to hunt: as _edits_job does
            _sound_cache_put(ctx.get("src") or {}, res)
            _vid_put(key, res)
    except Exception as e:
        return _name_rescue(nh, key, "error: %s" % type(e).__name__)
    finally:
        if ctx:
            _cleanup((ctx.get("src") or {}).get("tmp"))
        if GATE is None:
            _NAME_HUNTS.pop(key, None)   # (the gated path pops it after its starve guard, _hunt_owner)
    if _name_hunt_failed(res):
        return _name_rescue(nh, key, (res or {}).get("result") or "failed")
    return res


def _replay_put(key, full):
    now = time.time()
    for k, (t, _) in list(_REPLAY.items()):
        if now - t > _REPLAY_TTL:
            _REPLAY.pop(k, None)
    _REPLAY[key] = (now, full)


def _replay_get(key):
    v = _REPLAY.pop(key, None)
    if v is None or time.time() - v[0] > _REPLAY_TTL:
        return None
    return dict(v[1])


# ---- SPEED FIX 1, item 7: the admin's delete (and a peek/list to find the entry). Answered
# only on the box itself (RL.is_local: loopback peer, no tunnel headers - ssh in, or ssh -L) or
# with an admin key (ADDIFY_ADMIN_KEYS="name:sha256hex,..."; send X-Addify-Admin: <key>).
# Anything else gets the same 404 an unknown path gets.
def _admin_keys():
    out = []
    for item in (os.environ.get("ADDIFY_ADMIN_KEYS") or "").split(","):
        hx = item.strip().rpartition(":")[2].strip().lower()
        if re.fullmatch(r"[0-9a-f]{64}", hx):
            out.append(hx)
    return out


_ADMIN_KEYS = _admin_keys()


def _admin_ok(h):
    try:
        if RL.is_local(h):
            return True
    except Exception:
        pass
    k = (h.headers.get("X-Addify-Admin") or "").strip()
    if not k or not _ADMIN_KEYS:
        return False
    import hashlib, hmac
    hx = hashlib.sha256(k.encode()).hexdigest()
    ok = False
    for w in _ADMIN_KEYS:
        ok = hmac.compare_digest(hx, w) or ok
    return ok


def _admin_key_of(raw):
    """A vkey ("tt:..."/"ig:...") as given, else the video key of a link (short links resolve)."""
    raw = (raw or "").strip()
    if re.fullmatch(r"(tt|ig):[A-Za-z0-9_-]{3,80}", raw):
        return raw
    return _vkey_for(raw) if raw else None


def _admin_cache(q):
    """GET /admin/cache?key=<vkey or link> -> that entry's row; without key -> the newest rows."""
    raw = (q.get("key") or [""])[0]
    if raw:
        vk = _admin_key_of(raw)
        with _VID_LOCK:
            e = VID_CACHE.get(vk) if vk else None
        return {"key": vk, "found": e is not None, "meta": (e or {}).get("meta"),
                "expired": bool(e and VC.expired(e)),
                "result": ({k: (e["res"].get(k)) for k in ("result", "base_song", "base_artist",
                                                            "speed", "exact", "url")}
                           if e else None)}
    try:
        n = max(1, min(500, int((q.get("n") or ["50"])[0])))
    except ValueError:
        n = 50
    with _VID_LOCK:
        rows = sorted(VID_CACHE.values(), key=lambda e: e.get("t", 0), reverse=True)[:n]
    return {"count": len(VID_CACHE), "shorts": len(SHORT_MAP),
            "rows": [e.get("meta") for e in rows]}


def _admin_delete(raw):
    """Drop one saved answer everywhere it could be served from: the video row, the URL rows
    whose answer is that video, and its TikTok sound's row (or the sound cache would hand the
    same wrong answer straight back)."""
    vk = _admin_key_of(raw)
    if not vk:
        return {"ok": False, "error": "not a tiktok/instagram link or video key"}
    with _VID_LOCK:
        e = VID_CACHE.get(vk)
    res = (e or {}).get("res") or {}
    had = _vid_drop(vk, "admin")
    had = _name_drop(vk, "admin") or had      # CACHE 1217
    had = _gate_drop(vk, "admin") or had      # CACHEBUSY 1218
    du = 0
    for ck, r in list(CACHE.items()):
        if (r or {}).get("vkey") == vk or (VC.vkey_of(ck) == vk):
            CACHE.pop(ck, None)
            _FAIL_AT.pop(ck, None)
            _disk_put("url", ck, None)
            du += 1
    sid = _corr_sid(res) if res else None
    ds = 0
    if sid and sid in SOUND_CACHE:
        SOUND_CACHE.pop(sid, None)
        _disk_put("sound", sid, None)
        ds = 1
    E.tlog("admin_delete", 0.0, vkey=vk, vid=had, urls=du, sounds=ds)
    return {"ok": True, "key": vk, "deleted": {"vid": had, "urls": du, "sounds": ds}}


def _answer_peek(key, link, path=None):
    """True when _answer_get would answer (no dead check, no logging): the gate and the
    limiter use it to decide that a request costs no slot. CACHE 1217: a name row answers a
    /base only (its /edits is the charged work)."""
    if key in _REPLAY:
        return True
    _c = _cache_get(key)
    if _c is not None and _c.get("result") not in ("no_match", "error", "rate_limited",
                                                   "uncertain"):
        return True
    if not VID_CACHE_ON:
        return False
    vk = _vkey_for(link)
    with _VID_LOCK:
        e = VID_CACHE.get(vk) if vk else None
    if e is None and path == "/base" and vk:
        return _name_get(vk) is not None
    return e is not None and not VC.expired(e)


def _answer_get(key, link, half):
    """SPEED FIX 1: an answer this engine already holds for this clip, shaped for `half`
    ("base" | "edits" | "find"), or None. Order: the /edits half of a replay, the URL cache
    (exactly as before, `cached` and all), then the video store.

    NO UI STEP IS SKIPPED. A cached answer used to come back from /base whole, so the page
    jumped from the naming dial to the card and never showed the exact-version step. Now a
    /base hit for an answer that came out of a hunt answers the way a real /base does (the
    phase-1 payload, edits_pending) and the /edits(/stream) the page sends next gets the
    finished answer at once: every step plays, only the waiting is gone.

    Free-scan counting is untouched: the page counts a scan when the answer is not `cached`
    (crate.html finish()). URL-cache answers keep `cached` as before. Video-store answers do
    not carry it, so they count exactly like the full scan they replace (same link again:
    already counted on that phone; a new link: counted, as a full scan of it was)."""
    if half != "base":
        rp = _replay_get(key)
        if rp is not None:
            return rp
    t0 = time.time()
    via, ent = "url", None
    c = _cache_get(key)
    if c is not None and half != "edits" and c.get("result") in (
            "no_match", "error", "rate_limited", "uncertain"):
        # Konnor item 4, "never cache failures": a NEW scan never gets a remembered failure (the
        # 120 s FAIL_TTL memo still answers the same scan's /edits fallback, as before)
        E.tlog("cache_skip", 0.0, url=key, why="failure", result=c.get("result"))
        CACHE.pop(key, None)             # consumed: this scan's own /edits must not read it
        _FAIL_AT.pop(key, None)
        c = None
    if c is not None and PROVEN_ON and VID_CACHE_ON and not c.get("from_correction"):
        # ONE REEL, ONE BEST ANSWER: a URL row (a nocache rescan, an older weaker scan) never
        # beats a stronger answer the video store holds for the same reel
        _uvk = c.get("vkey") or _vkey_for(link, network=False)
        with _VID_LOCK:
            _ue = VID_CACHE.get(_uvk) if _uvk else None
        if _ue is not None and _strength(_ue.get("res")) > _strength(c) \
                and not (half != "base" and key in SESSIONS):
            E.tlog("cache_skip", 0.0, url=key, why="weaker_than_vid", vkey=_uvk)
            c = None
    if c is None:
        if not VID_CACHE_ON:
            return None
        if half != "base" and key in SESSIONS:
            # a fresh /base parked this clip's hunt (a miss, or nocache): it finishes the hunt,
            # it never swaps in a saved answer for the scan it already started
            return None
        vk = _vkey_for(link)
        ent = _vid_get(vk) if vk else None
        if ent is None:
            # CACHE 1217: a name row answers /base only; /edits and /find never read it, so the
            # hunt the page asks for next runs in full (no parked session: the cold path)
            nm = _name_get(vk) if (vk and half == "base") else None
            if nm is None:
                return None
            out = _name_answer(key, vk, nm)
            _name_hit_note(key, vk, nm)          # its hunt keeps this /base's routes (_name_hunt)
            E.tlog("scan_path", time.time() - t0, url=key, path="name", via="name",
                   vkey=vk, oscore=None, total=round(time.time() - t0, 3), hunted=False,
                   name_why=nm.get("why"))
            return out
        c = dict(ent["res"])
        if ent.get("soft") and _bsf_on():
            # CACHEBUSY 1218: a best-so-far replay is not a stored answer: soft_hit, never vid_hit
            # (the page keeps no 90-day device copy of it), and the scan_path row says so
            c["soft_hit"] = True
            via = "soft"
        else:
            c["vid_hit"] = True
            via = "vid"
        c["vkey"] = vk
    c["replay"] = True
    out = c
    if half == "base":
        if c.get("hunted"):
            _replay_put(key, c)
            out = VC.base_view(c, (ent or {}).get("base"))
            out["edits_pending"] = True
            for k in ("replay", "vid_hit", "soft_hit", "vkey", "cached"):
                if c.get(k) is not None:
                    out[k] = c[k]
        E.tlog("scan_path", time.time() - t0, url=key, path="cache", via=via,
               vkey=c.get("vkey"), oscore=None, total=round(time.time() - t0, 3),
               hunted=bool(c.get("hunted")))
    elif half == "find":
        E.tlog("scan_path", time.time() - t0, url=key, path="cache", via=via,
               vkey=c.get("vkey"), oscore=None, total=round(time.time() - t0, 3))
    return out
HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "crate.html")
# The legal/support pages (/privacy, /support, /terms). App Store Connect wants a privacy
# policy URL and a support URL, and review wants both reachable from inside the app, so
# they are served from the same origin the page and the API already share. Plain files
# in engine/pages/, no templating: they are read from disk on every hit, like crate.html.
PAGES = os.path.join(HERE, "pages")
STATIC_PAGES = ("privacy", "support", "terms", "backend-map")


def _page_build():
    """The page's build id = crate.html's mtime. Changes on every edit, costs one stat."""
    try:
        return str(int(os.path.getmtime(PAGE)))
    except OSError:
        return "0"


# ---------------------------------------------------------------- creator evidence
# NEW 2026-08-13. Both helpers are additive: they attach fields and never feed anything
# that ranks, searches or crowns, so no regression gate is owed on them.
def _creator_start(url, src):
    """Kick off the creator-side lookup in its own thread.

    Non-blocking on purpose. creator_evidence() makes two TikTok page requests
    (~0.7s + ~1.1s measured, worse under the embed wall's 503 backoff) and phase 1 is
    already waiting on Shazam for longer than that, so overlapping it costs nothing.
    Returns a handle for _creator_attach, or None when there is nothing to look up."""
    if CC is None or (src or {}).get("platform") != "tiktok":
        return None
    try:
        ex = ThreadPoolExecutor(max_workers=1)
        return ex, ex.submit(CC.creator_evidence, url)
    except Exception:
        return None


def _creator_attach(res, h, budget=5.0):
    """Attach the evidence if it landed inside the budget. Silent on anything else -
    a missing creator block must never cost the user their answer."""
    if not h:
        return
    ex, fut = h
    try:
        ev = fut.result(timeout=budget)
    except Exception:
        ev = None
    finally:
        try:
            ex.shutdown(wait=False)
        except Exception:
            pass
    if not ev or not ev.get("ok"):
        return
    res["creator"] = ev
    try:
        res["creator_line"] = CC.summary(ev)
    except Exception:
        pass
    # THE REAL @HANDLE. `handle` has been the SOUND's author DISPLAY NAME on every clip
    # that came through embed/v2 (tt_embed_v2 sets creator = musicInfos.authorName), so
    # on ZS4qqMqXq it was "Sᴏᴜɴᴅᴇʀ" and the review page's "see the creator" link pointed
    # at tiktok.com/@Sᴏᴜɴᴅᴇʀ, which is not an account. Measured across the recorded
    # corpus: handle == the credit's author string on 132 of 158 TikTok clips.
    # Only the UI reads res["handle"]; the edit hunt reads src["handle"], which is left
    # exactly as it was so nothing about ranking moves here.
    if ev.get("clip_creator"):
        res["handle"] = ev["clip_creator"]
    if ev.get("third_party_edit"):
        res["third_party_edit"] = True


def _creator_peek(h, budget=1.0):
    """Read the creator evidence WITHOUT closing its executor, so _creator_attach at the
    end of phase 1 still collects the same future (a finished future can be read again).
    None on anything short of a usable answer inside `budget`."""
    if not h:
        return None
    try:
        ev = h[1].result(timeout=budget)
    except Exception:
        return None
    return ev if (ev and ev.get("ok")) else None


def _caption_song(src, cr_handle, budget=1.0):
    """The uploader's hashtags, checked as an (artist, title) PAIR against Deezer.

    Only ever called when Shazam named nothing, no platform credit names the track and no
    hint names an artist - the spot that used to end in "No song here". TikTok captions
    arrive with the creator evidence (src["desc"] was empty on embed-fetched clips, measured
    on ZSbLB6ptR / ZSbLBcfGV; it now carries oEmbed's caption when oEmbed answers, see
    tiktok_fetch); Instagram captions carry their hashtags inline in desc. The
    creator thread has had the whole Shazam sweep to land, so the 1s peek is a backstop."""
    if CS is None:
        return None
    ev = _creator_peek(cr_handle, budget) or {}
    tags = list(ev.get("caption_tags") or []) + list(ev.get("origin_tags") or [])
    tags += CS.hashtags(src.get("desc") or "")
    if not tags:
        return None
    handles = [ev.get("clip_creator") or "", ev.get("sound_owner") or "",
               src.get("handle") or ""]
    return CS.caption_song(list(dict.fromkeys(tags)), handles=handles)


TT_ALWAYS_HUNT = os.environ.get("CRATE_TT_ALWAYS_HUNT", "1") != "0"


def _edit_worthy(src, fp):
    """Only spend the slow SoundCloud/YouTube pass when the clip could BE an edit:
    an original sound, a pitched clip, or a credit that names a remix. A plain
    licensed track used straight is already exact from Shazam."""
    if src.get("is_original"):
        return True
    # INSTAGRAM WITHHELD THE MUSIC INFO (logged out, clips_music_attribution_info null). The card
    # shows "Original audio", so nothing says the clip is a plain licensed track: hunt. Reel
    # DewW-59tQD9 stopped at "named" with 0 downloads while its audio was an outro edit.
    if src.get("credit_withheld"):
        return True
    # TIKTOK HUNTS LIKE INSTAGRAM (Konnor 2026-12-09: "Everytime I scan a song on TikTok it just
    # shows closest version and can't play it, can't find 'other version' ... It needs to be same
    # as how IG works"). A TikTok clip on a licensed sound at 1.0x stopped at /base (KTE, North
    # Pole: path "named" in 10-18 s), so the card had the song itself, no play row and no shelf.
    # The hunt now runs on every TikTok clip; a plain clip keeps the original on top
    # (_tt_plain_guard), so no slowed upload gets crowned over a clip played straight.
    if TT_ALWAYS_HUNT and src.get("platform") == "tiktok":
        return True
    if fp and fp.get("rate", 1.0) != 1.0:
        return True
    # CRATE_POSTED_HOLD3 kept the as-posted name against a counter-speed rival. The rival's rate is
    # what started the hunt on a licensed Instagram sound; without this, two reels on the box came
    # back named right in 6 s with no upload, where the wrong name had led to an exact one.
    if fp and fp.get("held_short"):
        return True
    # A credit that NAMES AN EDIT ("... (slowed + reverb)", "hoodtrap remix") is worth
    # hunting. A credit that merely names a real licensed track is NOT: Shazam already
    # gave the exact answer, and hunting it anyway is how a plain "Crave You - Flight
    # Facilities" clip marked "as posted" came back crowned with a slowed+reverb upload
    # it never used. This used to fire on ANY named credit, which is most of them.
    if E.names_an_edit(src.get("credit_title"), src.get("credit_author")):
        return True
    return False


# Speed-invariant bass bar for CLAIMING "bass boosted" (verify()'s slope_delta, dB per
# decade; negative = the candidate carries more bass than the clip). Ground truth in
# testruns/gt: a real 14 dB shelf reads 0.734, slowing alone reads 0.225 and reverb alone
# 0.208. 0.40 sits above both confounds and below the real boost.
SLOPE_BOOST_GAP = 0.40
SESSIONS = {}        # key -> the phase-1 context, kept alive between /base and /edits
SESSION_TTL = 900

# ---- WHAT THE ENGINE IS DOING RIGHT NOW, so the app can say it.
#
# /base is one awaited call. Everything inside it - resolving the link, pulling the mp4,
# building the waveform, the 1.0x scan, the counter-speed sweep - is invisible to the
# page, which therefore had exactly one thing it could honestly draw: a bar that creeps
# to 30% and stops until the song is named. On a hard clip that is 20-60s of a frozen
# 30%, then a jump. Konnor hit it twice tonight and read it as the app being hung.
#
# These are milestones the engine ACTUALLY passes, written as they happen and read back
# by GET /progress. Nothing here is a timer: if the engine stalls, the number stops,
# which is the truth and is what a stall should look like.
_PROG = {}
_PROG_TTL = 300.0

# ---- FAST-NAME (2026-09-27, ~/addify-harness/FAST-NAME-PLAN.md). ALL DEFAULT OFF. ----
# 6. publish the song on /progress the moment the fingerprint decides it (after the credit
#    cross-check settled with no swap), not after mashup tier 2, the sound-page wait and
#    Apple Music. The name is built exactly as /base builds it; `name_fp_check` logs it.
NAME_AT_DECIDE = E._speed_flag("CRATE_NAME_AT_DECIDE", True)   # gated 2026-09-29: reg x2 + 45-clip ABAB, 0 crowns lost
# 11. the Apple Music lookup starts at the first published name; /base takes it when its
#     own (title, artist) is the same key, else calls it as today
LINKS_EARLY = E._speed_flag("CRATE_LINKS_EARLY", True)   # gated 2026-09-29: reg x2 + 45-clip ABAB, 0 crowns lost
# 9 / 10. page behaviour, served to the page in /health "features"
PAGE_FAST_POLL = E._speed_flag("CRATE_PAGE_FAST_POLL", True)   # gated 2026-09-29: reg x2 + 45-clip ABAB, 0 crowns lost
PAGE_LIVE_ROWS = E._speed_flag("CRATE_PAGE_LIVE_ROWS", True)   # gated 2026-09-29: reg x2 + 45-clip ABAB, 0 crowns lost
# OWNER CALL 1 kill switch: every early name waits for the credit cross-check to settle
# (no swap, no sound-cache hit) before it is shown. Off = today (early names can go out
# before the check; 0 audio swaps in 215 scans on 2026-09-27).
EARLY_NAME_WAIT_XCHECK = E._speed_flag("CRATE_EARLY_NAME_WAIT_XCHECK", False)


def _prog_set(key, pct, label=None):
    p = _PROG.get(key)
    if p is None or p.get("t", 0) < time.time() - _PROG_TTL:
        p = _PROG[key] = {"pct": 0.0, "label": "", "t": time.time()}
    # monotonic: a later milestone never walks the bar backwards
    p["pct"] = max(float(p.get("pct") or 0), float(pct))
    if label:
        p["label"] = label
    p["t"] = time.time()


def _scan_wait_s(p):
    """FIX 4 round 3 (/progress "sw"): seconds the scan behind this progress entry has been
    waiting for Shazam without an answer, or 0.0. A module function: do_GET imports find_song
    as a local name further down, so the module alias is not visible inside it."""
    try:
        sc = (p or {}).get("_shz")
        return round(_FS.shazam_waiting(sc), 1) if sc is not None else 0.0
    except Exception:
        return 0.0


def _prog_named(key, hit, t0, via=None, speed=None):
    """The engine decided the song before the fingerprint finished (E.SPEED_EARLY_NAME):
    park it where /progress can hand it to the page. Per scan, keyed by the clip, so two
    people scanning at once never see each other's song.
    `via` / `speed` (FAST-NAME 6 only): how it was decided, and the speed label /base will
    show for a name published at the decision. Absent on every other name."""
    p = _PROG.get(key)
    if p is None:
        _prog_set(key, 30)
        p = _PROG.get(key)
    p["named"] = {"title": hit.get("title") or "", "artist": hit.get("artist") or "",
                  "art": hit.get("art") or "", "t": round(time.time() - t0, 3)}
    if via:
        p["named"]["via"] = via
    if speed:
        p["named"]["speed"] = speed
    p["t"] = time.time()
    if via:
        E.tlog("named_early", time.time() - t0, title=(hit.get("title") or "")[:80], via=via)
    else:
        E.tlog("named_early", time.time() - t0, title=(hit.get("title") or "")[:80])


def _prefetch_hunt(src, hit, hints):
    """The song was named early: start the edit hunt's searches now (E.SPEED_PREFETCH),
    built from what find_edit will build them from, as far as phase 1 knows it. A query
    phase 2 builds differently (a later hint, a measured speed word) just runs then."""
    if not E.SPEED_PREFETCH:
        return
    _tally = E.SCAN_TALLY.get()      # FIX 4: these searches count on this scan's call budget

    def _go():
        _tk = E.SCAN_TALLY.set(_tally) if _tally is not None else None
        try:
            hs = [h for h in (hints or []) if h]
            qs = E.build_queries(src.get("credit_title"), src.get("credit_author"),
                                 hit.get("title") or "", hit.get("artist") or "", "",
                                 handle=src.get("handle"), hints=hs, shazam_reliable=True)
            hq = [q for q in (E._clean(h) for h in hs[:2]) if q and len(q) > 3]
            n = E.prefetch_search(hq, 6) + E.prefetch_search(qs, 8)
            if E.FAST_SC_FIRST:
                # SPEEDMAX: the SC-first "<song> tiktok" search too (the speed word is not
                # known yet, so that query runs in the hunt). Same spec, same cache: a
                # title phase 2 builds differently simply misses and searches then.
                n += E.prefetch_specs([E.sc_first_spec(q) for q in
                                       E.sc_first_queries(hit.get("title") or "", "")])
            E.tlog("prefetch_start", 0.0, n=n, nq=len(qs), nh=len(hq))
        except Exception as ex:
            E.tlog("prefetch_failed", 0.0, err=type(ex).__name__)
        finally:
            if _tk is not None:
                E.SCAN_TALLY.reset(_tk)
    threading.Thread(target=_go, name="prefetch-hunt", daemon=True).start()


def _prog_probe(key, ceiling):
    """One finished Shazam probe, converted to progress.

    Asymptotic on purpose. The engine cannot know how many probes a clip needs - an easy
    one answers on probe 1, a slowed clip walks all 14 sweep rates - so a fraction like
    "probes done / probes planned" would be a made-up denominator. Closing a fixed share
    of the remaining gap each time is honest about that: it always moves, it moves most
    at the start when most probes are cheap, and it can never reach a milestone the
    engine has not actually hit.

    The 0.4 floor is there because a pure ratio converges: measured in the browser, the
    bar climbed 8-11-24-36 and then crawled 36 to 37 across the whole back half of the
    sweep, which reads as stalled even though probes were landing. A floor keeps each
    real probe worth a visible step, and the min() still means no number is ever reached
    without the work behind it."""
    p = _PROG.get(key)
    now = float((p or {}).get("pct") or 0)
    _prog_set(key, min(ceiling, now + max(0.4, (ceiling - now) * 0.16)))


# PROGRESS 2026-09-29: THE HUNT'S OWN COUNTS ON /progress (Roham: "the percentage thing, it
# goes from 30 to 100. That's not how it works. It should build up as it actually finds it").
# `pct` above is front-loaded (it passes 90 early and sits at 96), so the page could only
# treat it as "the hunt started". This is what the engine really has, per scan:
#   q  candidates handed to a download batch (fast lane, wave 1, main, family, evidence)
#      plus creator-upload alignments, d downloads finished, c candidates checked
#   b  batches queued
#   k  decide step: 0 find_edit returned, 1 speed measured, 2 crown checked (-1 = not yet)
#   hold  the phase-2 start hold (early_until): its start and the deadline it cannot pass
# Counters only, bumped by the hunt's own threads (E.hunt_hook_set): no timer, no network,
# a dict update under a lock per candidate. /progress turns it into a stage when it is read.
_HUNT_LOCK = threading.Lock()
# HUNT BUDGET: the dial's wrap cue rides the engine flag (CRATE_HUNT_WRAP=0 turns just it off)
HUNT_WRAP = bool(getattr(E, "HUNT_BUDGET", 0)) and E._speed_flag("CRATE_HUNT_WRAP", True)


def _hunt_start(key):
    p = _PROG.get(key)
    if p is not None:
        p["hunt"] = {"q": 0, "d": 0, "c": 0, "b": 0, "k": -1, "hold": None}


def _hunt_ev(key, ev, n=1):
    p = _PROG.get(key)
    h = p.get("hunt") if p else None
    if h is None:
        return
    with _HUNT_LOCK:
        if ev == "q":
            h["q"] += int(n)
            h["b"] += 1
        elif ev == "d":
            h["d"] = min(h["q"], h["d"] + int(n))
        elif ev == "c":
            h["c"] = min(h["d"], h["c"] + int(n))
        elif ev == "k":
            h["k"] = max(h["k"], int(n))
        elif ev == "w":
            h["w"] = 1               # HUNT BUDGET: the hunt stopped early and is wrapping up
    p["t"] = time.time()


# WAIT CARD 1223: the uploads this hunt hands to its downloads, in order: title, uploader, platform and cover, never the
# link (the page may be holding the answer back). The page asks for the ones it doesn't have yet (/progress?lk=<how many>).
LOOKS_MAX = 60


def _look_add(key, rows):
    p = _PROG.get(key)
    if p is None:
        return
    with _HUNT_LOCK:
        L, seen = p.setdefault("looks", []), p.setdefault("_lseen", set())
        for c in rows:
            u = c.get("url") or ""
            if not u or u in seen or len(L) >= LOOKS_MAX:
                continue
            seen.add(u)
            a = _cand_art(c)
            if not a or not c.get("title"):
                continue                 # no cover, nothing to flip to
            L.append({"t": str(c["title"])[:140], "b": str(c.get("uploader") or "")[:80], "a": a,
                      "s": ("youtube" if "youtu" in u else "soundcloud" if "soundcloud" in u
                            else "tiktok" if E._is_tt(u) else "")})


def _hunt_hold(key, t0=None, until=None):
    """The start hold: its start and deadline when it begins, marked ended when it ends. The
    span stays on the view afterwards so the page can size the stage it just watched."""
    p = _PROG.get(key)
    h = p.get("hunt") if p else None
    if h is None:
        return
    if until:
        h["hold"] = [t0, until, False]
    elif h.get("hold"):
        h["hold"][2] = True


def _hunt_view(h):
    """The /progress "hunt" object: counts plus the stage they add up to."""
    out = {"q": h["q"], "d": h["d"], "c": h["c"], "b": h["b"], "k": max(0, h["k"])}
    hold = h.get("hold")
    if hold:
        span = max(0.05, hold[1] - hold[0])
        out["hu"] = round(span, 2)
        out["hw"] = 1.0 if hold[2] else round(min(1.0, max(0.0, (time.time() - hold[0]) / span)), 3)
    # HUNT BUDGET: "wr" = the engine is wrapping up (the budget stopped the hunt, or
    # find_edit has returned), so the page's tracker dial may enter its final stretch
    # instead of creeping at 96-97. Only with the flag on; without it the view is today's.
    if HUNT_WRAP and (h.get("w") or h["k"] >= 0):
        out["wr"] = 1
    if h["k"] >= 0:
        out["st"] = "decide"
    elif hold and not hold[2]:
        out["st"] = "hold"
    elif not h["q"]:
        out["st"] = "search"
    elif h["d"] < h["q"]:
        out["st"] = "fetch"
    elif h["c"] < h["q"]:
        out["st"] = "check"
    else:
        out["st"] = "search"        # between batches: the engine is looking for more
    return out


def _prog_clear(key):
    _PROG.pop(key, None)
    for k, v in list(_PROG.items()):
        if v.get("t", 0) < time.time() - _PROG_TTL:
            _PROG.pop(k, None)


def _peaks(path, n=96):
    """The clip's REAL amplitude envelope for the UI. The page was animating a sine wave
    with random jitter, which is noise pretending to be information - this is the actual
    audio being analysed, so what the user watches is what the engine is listening to."""
    try:
        import numpy as np
        import verify as V
        x = V._decode(path, 40)
        if x.size < n * 4:
            return []
        step = x.size // n
        vals = [float(np.abs(x[i * step:(i + 1) * step]).max()) for i in range(n)]
        top = max(vals) or 1.0
        return [round(min(1.0, v / top), 3) for v in vals]
    except Exception:
        return []


def _wave(path, n=96):
    """Frequency-resolved waveform for the UI: per-bucket amplitude PLUS the low/mid/high
    energy share, so the canvas can COLOR the waveform by frequency content and make bass
    energy visible - a flat amplitude envelope makes every edit look identical. ~85ms
    (vectorised STFT), negligible on the phase-1 budget. The global 'bass boosted' TREATMENT
    is driven by the confirmed edit label + spectral tilt, NOT re-derived here: a clip's raw
    low-band SHARE is content-dependent and confounded by platform loudness-normalisation
    (a plain clip can out-read a boosted one), so these bands are texture/colour, not verdict."""
    try:
        import numpy as np
        import verify as V
        SR = V.SR
        x = V._decode(path, 40)
        if x.size < n * 8:
            return None
        win = 1024
        hop = max(1, (x.size - win) // n)
        idx = np.clip(np.arange(win)[None, :] + (np.arange(n) * hop)[:, None], 0, x.size - 1)
        frames = x[idx] * np.hanning(win)
        mag = np.abs(np.fft.rfft(frames, axis=1))
        f = np.fft.rfftfreq(win, 1.0 / SR)
        lo = mag[:, f < 200].sum(1)
        mid = mag[:, (f >= 200) & (f < 2000)].sum(1)
        hi = mag[:, f >= 2000].sum(1)
        amp = np.abs(frames).max(1)
        tot = lo + mid + hi + 1e-9
        amp = amp / (amp.max() + 1e-9)
        # spectral centroid (brightness) normalised over 0-8kHz: low=warm/dark (slowed),
        # high=bright/cool (sped/nightcore). Biases the whole waveform's warm<->cool tint.
        centroid = float((f[None, :] * mag).sum() / (mag.sum() + 1e-9)) / 8000.0
        try:
            reverb = float(V._reverb_amt(x))     # slowed-edit "smear" cue
        except Exception:
            reverb = 0.0
        r3 = lambda a: [round(float(v), 3) for v in a]
        return {"amp": r3(amp), "lo": r3(lo / tot), "mid": r3(mid / tot), "hi": r3(hi / tot),
                "tilt": round(float(V._tilt_db(x)), 1),
                "centroid": round(min(1.0, centroid), 3), "reverb": round(reverb, 3)}
    except Exception:
        return None


_SONG_LEAD = re.compile(r'^\s*(?:song|track|audio|music|sound)\s*(?:name)?\s*[:\-–]\s*', re.I)

def _parse_named_song(text):
    """"SONG: Luh Germ - Bin Laden P. @truett2x_" -> ("Luh Germ", "Bin Laden P.").

    Captions name tracks in a small number of shapes. Strip the lead-in, drop the
    @credits and hashtags that ride along, then split the first " - " into artist and
    title. Returns (artist_or_None, title_or_None); the caller treats it as a CLAIM, so
    being wrong costs a search, not a wrong answer."""
    t = (text or "").strip()
    if not t:
        return None, None
    t = _SONG_LEAD.sub("", t)
    t = re.sub(r'[@#]\S+', ' ', t)                    # @credits, #tags
    t = re.sub(r'\s{2,}', ' ', t).strip(' -–—.,|')
    if not t:
        return None, None
    m = re.split(r'\s+[-–—]\s+', t, maxsplit=1)
    if len(m) == 2 and m[0].strip() and m[1].strip():
        return m[0].strip(), m[1].strip()
    return None, t


# CRATE_CAPTION_TRACK (house-1224, Thursday 24 December 2026), default OFF. SHAZAM HAS NOTHING AND THE CAPTION SAYS IT.
# House pages post DJ clips of tracks nobody has released, so Shazam is silent at every speed, and the caption reads
# "artist, artist- title (unreleased) @ the festival". comment_song_hints wants a space on both sides of the dash and
# refuses "(Unreleased)", and the bare-caption step stops at 60 characters, so the scan ended at "No song here". On
# the test reel SoundCloud had two uploads of that very audio (fp 0.96 and 0.94, test box). With the flag on, a silent
# scan with no other claim reads one "artist - title" line out of a caption that also carries a music word. It is
# a claim like any other caption's: it seeds the hunt, and verify() still decides every link.
# The same line also takes over from a name that rests on a single off-speed Shazam answer (_lone_answer).
CAPTION_TRACK = (os.environ.get("CRATE_CAPTION_TRACK") or "0").strip().lower() in ("1", "true", "on", "yes")
_CT_MUSIC = re.compile(r"\b(unreleased|remix|bootleg|rework|re-?edit|vip|track ?id|id drop|out now|forthcoming|free (dl|download)|"
                       r"tech ?house|house ?music|deep ?house|afro ?house|ukg|uk ?garage|speed ?garage|dnb|drum ?and ?bass|"
                       r"techno|dj ?set|boiler ?room|rave|new ?music|mashup)\b", re.I)
_CT_LEAD = re.compile(r"^(.*\btrack ?id|\W*(id ?drop|id|song|track|tune|music|now playing|playing|new))\s*(:|//|\||-{2,})\s*", re.I)
# "(Unreleased)", "[FREE DL]", "out now ..." and "@ the venue" are not part of the name
_CT_TAIL = re.compile(r"\s*([\(\[]\s*(unreleased|out now|forthcoming|free (dl|download)|id|live)[^\)\]]*[\)\]]|\b(out now|unreleased|"
                      r"forthcoming|free (dl|download))\b.*$|@\s.*$)", re.I)
_CT_NOT_NAME = {"edit", "edits", "credit", "credits", "audio", "video", "media", "song", "music", "sound", "via", "cc", "dc",
                "ib", "part", "day", "me", "you", "link", "tickets", "follow", "tag", "comment", "pov", "date", "when", "where"}


def _caption_track(desc):
    """CRATE_CAPTION_TRACK: "Artist - Title" from a caption that names its track, or None. Pure."""
    text = desc or ""
    if not _CT_MUSIC.search(text.replace("#", " ")):
        return None
    for ln in text.splitlines():
        t = re.sub(r"https?://\S+|@(?=\w)", " ", ln.split("#")[0])      # tags and shout-outs come after the name
        t = _CT_TAIL.sub("", _CT_LEAD.sub("", t))
        t = "".join(c for c in t if not (0x1F000 <= ord(c) <= 0x1FAFF or 0x2600 <= ord(c) <= 0x27BF or ord(c) in (0xFE0F, 0x200D)))
        m = re.split(r"\s+[-\u2013\u2014]\s*|\s*[-\u2013\u2014]\s+", re.sub(r"\s+", " ", t).strip(" .,|"), maxsplit=1)
        if len(m) != 2:
            continue
        a, b = (x.strip(" .,|\"'") for x in m)
        if not all(re.search(r"[^\W\d_]{2}", x) and len(x) <= 70 and len(x.split()) <= 9 and x.lower() not in _CT_NOT_NAME
                   for x in (a, b)):
            continue
        return "%s - %s" % (a, b)
    return None


# CRATE_LONE_NAME (house-1224, Thursday 24 December 2026), default OFF. ONE ANSWER OUT OF TWENTY IS NOT A NAME. House
# tracks share drum loops and one-shots, so on a bootleg or an unreleased track Shazam is silent and one probe out of 5
# to 26 answers with some other house record, a little off speed. Test box, 6 of 9 such names were wrong: "Flight
# Mode" for Yello's Oh Yeah, "Keep Rocking" for Jump Around, "John Rambo" for Rumble, "Trance Dance Man 1" for
# Dom Dolla's HEAVEN, "666" for Murder on the Dancefloor, whose licensed TikTok credit said so. With the flag on:
#   - the platform's licensed credit takes the name from such an answer;
#   - when the answer's time skew and frequency skew also disagree (a real match moves both alike), or a licensed credit
#     too weak to name the song names another one, the hunt runs on the answer as today, and if no upload proves it
#     the card says it is not sure, as it does for a likely-wrong cover. Not when the caption or a comment says the name:
#     one answer is often another producer's version of the right song.
# Live, 17 to 24 December, scans that ran alone: 13 names rest on such an answer, 7 of them with skews that disagree,
# one of those crowned (it keeps its name). The one voted right has skews that agree.
LONE_NAME = E.LONE_NAME


def _lone_answer(fp, hits, off_key=False):
    """Does the name rest on ONE Shazam answer of the whole scan, at a speed that is not the clip's own? Two answers, or
    one at the clip's exact speed, are left alone: six of the eight live crowns that rest on one answer are exact.
    `off_key`: and its time skew and frequency skew are more than 0.004 apart."""
    tk = E._title_key((fp or {}).get("title"))
    own = {(h.get("off"), h.get("rate")): h for h in hits or []
           if tk and not h.get("kept") and E._title_key(h.get("title")) == tk}
    if len(own) != 1:
        return False
    h = next(iter(own.values()))
    try:
        ts = float(h["ts"])
        fs = float(h["fs"]) if h.get("fs") is not None else None
    except (TypeError, ValueError, KeyError):
        return False
    apart = fs is not None and abs(ts - fs) > 0.004
    return apart if off_key else (apart or abs(ts) > 0.004)


def _lone_backed(rows, base_title):
    """Is a row that names the song this recording on the audio, whatever its speed? Then the lone answer was right."""
    want = set(E._own_words(re.sub(r"[\(\[].*?[\)\]]", " ", base_title or ""))) - E._OWN_PLAIN
    for c in rows or []:
        try:
            if (want and want <= set(E._own_words(c.get("title"))) and float(c.get("core") or 0) >= E.CORE_SAME
                    and float(c.get("fp") or c.get("fp_raw") or 0) >= E.SEEK_FP_OK):
                return True
        except (TypeError, ValueError, AttributeError):
            continue
    return False


def _said(title, texts):
    """Do the reel's own words (caption, tags, comments) carry the song's name? "Water" came from one answer, another
    producer's version of it, under a caption tagged #tylawater: the song is right. A name of short words never counts."""
    want = [w for w in E._own_words(re.sub(r"[\(\[].*?[\)\]]", " ", title or "")) if w not in E._OWN_PLAIN]
    said = "".join("".join(E._own_words(t)) for t in texts or [] if t)
    return sum(map(len, want)) >= 5 and "".join(want) in said


# CRATE_SAID_NAME (house-1224, Thursday 24 December 2026), default OFF. THE FIRST WINDOW NAMES THE CLIP, AND A DJ IS STILL
# MIXING. When the 1.0x windows hear two songs the earliest one takes the name, however many windows the other has. On
# two of the test box's 30 house clips that was the wrong one: "Dirty Hypomania" (2 windows) over PAWSA's "Dirty Cash"
# (3), whose name is in the caption, and "Guapo (Pool Party)" (3, 4.4% fast, going out) over "Stay" by Misdemeanor (3,
# exact), the post's licensed credit. With the flag on, a song heard at 1.0x on two windows or more takes the name when
# the reel's own words (caption, comments, licensed credit) say it and do not say the first one. The hunt then runs on it.
SAID_NAME = (os.environ.get("CRATE_SAID_NAME") or "0").strip().lower() in ("1", "true", "on", "yes")


def _said_pick(fp, hits, src, texts):
    """CRATE_SAID_NAME: `fp` led by the song the reel names, or None. Pure: `fp` is not modified."""
    songs = [h for h in fp.get("songs") or [] if h.get("title")]
    credit = src.get("credit_title") if not src.get("is_original") and src.get("credit_author") else None

    def said(t):
        return bool(credit and _same_words(credit, t) and _same_words(t, credit)) or _said(t, [src.get("desc")] + list(texts or []))

    def windows(t):
        tk = E._title_key(t)
        return len({h.get("off") for h in hits or [] if tk and not h.get("kept") and not h.get("junk")
                    and abs(float(h.get("rate") or 1.0) - 1.0) < 0.001 and E._title_key(h.get("title")) == tk})
    if len(songs) < 2 or said(fp.get("title")):
        return None
    named = [(windows(h["title"]), -i, h) for i, h in enumerate(songs[1:]) if said(h["title"])]
    n, _i, h = max(named, key=lambda x: x[:2], default=(0, 0, None))
    if n < 2:
        return None
    out = dict(fp)
    for k in ("title", "artist", "url", "art", "key", "offset", "at", "timeskew", "freqskew", "offset_in_master", "rate",
              "edit_label", "span"):
        if k in h or k in out:
            out[k] = h.get(k)
    out["songs"] = [h] + [x for x in songs if x is not h]
    return out


def _same_words(claim, title):
    """a caption that says what Shazam said, give or take a word, is no reason to set Shazam's name aside"""
    a, b = (set(E._own_words(x)) - E._OWN_PLAIN for x in (claim, title))
    return bool(b) and len(a & b) * 2 >= len(b)


def _credit_base(src):
    """The song TikTok/IG already told us, when that credit is trustworthy.

    A licensed catalogue sound carries the real title and artist in the post itself
    ("Roar - Katy Perry" under the video). That is a platform attribution against a
    rights-holder's own catalogue, so it beats anything we infer from a caption and it
    costs nothing - it arrives with the fetch, before a single probe fires. Measured
    case: a Bengals clip credited "Roar - Katy Perry" took 216s and came back named
    "They do this everytime", which is the caption.

    Trusted only when all four hold, because each one has its own failure mode:
      - not an "original sound", which is creator-named and means nothing
      - the credit doesn't itself describe an edit ("... slowed"), since then the
        credited name is the EDIT's name, not the base track's
      - both a title and an artist, so it parses as a real catalogue entry
      - the credited sound actually matches the video's audio (get_source already
        measures this); a mismatch means the creator muted it and played something else

    Returns (title, artist) or (None, None). The caller still runs the fingerprint -
    this names the song, it does not measure speed.
    """
    if src.get("is_original") or src.get("sound_mismatch"):
        return None, None
    title = (src.get("credit_title") or "").strip()
    author = (src.get("credit_author") or "").strip()
    if not title or not author:
        return None, None
    if E.names_an_edit(title, author):
        return None, None
    core = src.get("sound_match_core")
    if core is not None and core < 0.95:
        return None, None
    return title, author


# The bracketed / trailing qualifier on a release title - "(HARDSTYLE SLOWED)",
# "- Super Slowed", "[sped up]". Everything outside it is the track's identity.
_QUALIFIER = re.compile(r"[\(\[\{][^\)\]\}]*[\)\]\}]|\s[-–—]\s.*$")


def _title_identity(t):
    """A title stripped to the track it names, so two spellings of the same release can
    be compared. "MEANT TO BE (HARDSTYLE SLOWED)" and "MEANT TO BE (HARDSTYLE ULTRA
    SLOWED)" both reduce to "meant to be"."""
    t = _QUALIFIER.sub(" ", t or "")
    t = E.EDIT_WORDS.sub(" ", t)
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", t.lower()).split())


def _qualifier_tokens(t):
    """The words the identity threw away - what this spelling CLAIMS about the version."""
    ident = set(_title_identity(t).split())
    words = re.sub(r"[^a-z0-9 ]", " ", (t or "").lower()).split()
    return {w for w in words if w not in ident}


def _credit_qualifier(src, base_title):
    """The platform's own title for a sound whose audio we have already matched, when
    Shazam named the SAME track with a DIFFERENT version qualifier.

    v_94f23d, verbatim: *"don't know how you got this wrong when the song is right there
    u idiot"*. Recorded payload (testruns/full45/b_12.json):

        credit            MEANT TO BE (HARDSTYLE SLOWED) - prodArvee & svdst
        base_song         MEANT TO BE (HARDSTYLE ULTRA SLOWED)
        sound_match_core  1.0

    Two real releases exist by those artists and the clip is playing the one TikTok
    names. `_credit_base` above could never fix this: it only fills a base the
    fingerprint left EMPTY, and it refuses any credit that names an edit at all - which
    is exactly the case where the credit is the most specific thing anyone has.

    Deliberately narrow, because a credit is wrong about which sound is in the video
    often enough to have its own gate elsewhere in this file:
      - the credited sound must MEASURE as the clip's audio (sound_match_core >= 0.95,
        the same bar `_credit_base` uses). Not "TikTok said so" - "we checked".
      - both titles must name the SAME track once qualifiers are stripped. A different
        identity is a different problem and this must not touch it.
      - only the QUALIFIER moves. The base identity and the artist are left alone.
      - the credit's qualifier must be a VERSION claim - an EDIT_WORDS hit. A bare credit
        against a Shazam row that names an edit is LESS specific, and taking it would
        throw information away; and a "(feat. Ne-Yo & Akon)" parenthetical is part of who
        is on the track, not which version it is. Measured: without this clause the rule
        rewrote "Play Hard (feat. Ne-Yo & Akon) [New Edit]" down to
        "Play Hard (feat. Ne-Yo & Akon)", deleting the one word that identified the
        release.

    Returns the credit's title, or None. Blast radius on the recorded 45: fires on 1
    clip, n=12, the one it was written for. The only other named credit in the corpus
    (n=5, "88 - slowed" vs "88 (slowed)") has the same qualifier and is left alone.
    """
    if src.get("is_original") or src.get("sound_mismatch"):
        return None
    ct = (src.get("credit_title") or "").strip()
    if not ct or not base_title or not E._is_named_credit(ct):
        return None
    core = src.get("sound_match_core")
    if core is None or core < 0.95:
        return None
    if _title_identity(ct) != _title_identity(base_title):
        return None
    cq, bq = _qualifier_tokens(ct), _qualifier_tokens(base_title)
    if not cq or cq == bq:
        return None
    if not any(E.EDIT_WORDS.search(w) for w in cq):
        return None
    return ct


def _prune_sessions():
    """Drop stale phase-1 contexts (and their temp audio) if /edits never came."""
    now = time.time()
    for k, s in list(SESSIONS.items()):
        if now - s.get("t0", 0) > SESSION_TTL:
            SESSIONS.pop(k, None)
            _cleanup((s.get("src") or {}).get("tmp"))
            E.tlog("session_pruned", now - s.get("t0", now), url=k)


# THE CLIP PLAYS A RENDITION OF THE BASE, AS POSTED (crate_engine RENDITION_AS_POSTED).
# ZSqgEBw8E: the sweep named "I Don't Like (feat. Lil Reese)" slowed ~0.93x by re-pitching
# Keef's hook and overruled a 1.0x read of the clip, which is the Kanye West / Pusha T
# remix as posted (verify arr 0.879 against the official remix at 1.0x). Roham: "you
# missed the Pusha T voice so you just put the original song". Name what
# played; say what it is a version of. `base_title`/`base_artist` stay the SEARCH SEEDS
# and the sweep's label is handed back to res["speed"] for all of phase 2, so the pool,
# every gate and the crown are byte-identical. Only what the user reads moves.
def _name_rendition(res, fp):
    """Phase 1. -> True when the rendition now names the result. Inert without one."""
    rd = (fp or {}).get("rendition")
    if not (rd and rd.get("title") and res.get("base_song")):
        return False
    sk = rd.get("freqskew")
    # Shazam's own pitch reading against the rendition, same 4% deadband phase 1 uses
    sp = ("as posted" if sk is None or abs(sk) < 0.04 else
          "%s ~%.2fx" % ("slowed" if sk < 0 else "sped up", 1.0 + sk))
    res["rendition"] = {"title": rd["title"], "artist": rd.get("artist"),
                        "shazam": rd.get("url"), "windows": rd.get("windows"),
                        "of_song": res.get("base_song"), "of_artist": res.get("base_artist"),
                        "of_shazam": res.get("shazam"),
                        "speed": sp, "speed_vs_source": res.get("speed")}
    res["base_song"], res["base_artist"] = rd["title"], rd.get("artist")
    if rd.get("url"):
        res["shazam"] = rd["url"]
    if rd.get("art"):
        res["art"] = rd["art"]
    res["speed"] = sp
    return True


def _rendition_original_why(c, rd):
    """The rendition credit test as a per-row gate (task A). The clip plays a rendition
    credited to several artists (Shazam named it as posted), and this upload names at most
    one of them, and neither "remix" nor the rendition's own title: it is the plain
    original, not the version playing. Same test `_rendition_final_speed` has applied to the
    crown since #11; running it inside the walk lets the walk step past the original to the
    rendition instead of withholding the crown and leaving the rendition in the list.
    Returns the refusal sentence or None."""
    if not isinstance(rd, dict) or not rd.get("of_song"):
        return None
    credit = {a.strip().lower() for a in re.split(r",|&|\band\b|\bx\b|\bfeat\.?|\bft\.?",
                                                 rd.get("artist") or "")
              if len(a.strip()) >= 3}
    hay = ("%s %s" % (c.get("title") or "", c.get("uploader") or "")).lower()
    named = [a for a in credit if a in hay]
    if (len(credit) >= 2 and len(named) <= 1 and "remix" not in hay
            and (rd.get("title") or "").lower() not in hay):
        return ("this upload is the original %s, not the %s the clip plays"
                % (rd.get("of_song") or "song", rd.get("title")))
    return None


def _rendition_final_speed(res):
    """End of phase 2: the source-relative label becomes `speed_vs_source`, the rendition
    names the result again and the user reads the speed against it, keeping a measured
    bass boost. Inert when phase 2 withdrew the base (shazam_suspect): that answer is
    "uncertain" and its guess stays exactly what it was."""
    rd = res.get("rendition")
    if not isinstance(rd, dict) or not res.get("base_song"):
        return
    rd["speed_vs_source"] = res.get("speed")
    # A NAMED REMIX IS NOT CROWNED WITH THE ORIGINAL. #11 (2026-09-25): Shazam heard "Don't
    # Like.1" (Kanye West, Chief Keef, Pusha T, Big Sean & Jadakiss) as posted in 3 of 3
    # windows, but the hunt ran on the source title and crowned "Chief Keef - I Dont Like Bass
    # Boosted" at a hook-saturated core 1.000, so the card named the remix and presented the
    # original as "the exact version playing". Roham: "you missed the Pusha T voice so you just
    # put the original song". When the rendition is credited to several artists and the crown
    # names at most one of them, and neither "remix" nor the rendition's own title, it is shown
    # as a close upload, not the answer.
    ex = res.get("exact")

    def _names(s):
        return {a.strip().lower() for a in re.split(r",|&|\band\b|\bx\b|\bfeat\.?|\bft\.?", s or "")
                if len(a.strip()) >= 3}
    credit = _names(rd.get("artist"))

    def _is_plain_original(c):
        hay = ("%s %s" % (c.get("title") or "", c.get("uploader") or "")).lower()
        named = [a for a in credit if a in hay]
        return (len(credit) >= 2 and len(named) <= 1 and "remix" not in hay
                and (rd.get("title") or "").lower() not in hay)
    _why_orig = ("this upload is the original %s, not the %s the clip plays"
                 % (rd.get("of_song") or "song", rd.get("title")))
    if isinstance(ex, dict):
        if _is_plain_original(ex):
            res["crown_rejected"] = _why_orig
            res["exact"] = None
            # RANK-PLAN S2: a withheld crown is a held list, not an empty screen. The page
            # renders the held list only on `unsure`, and #11 came back with neither flag,
            # so the Pusha T remix Roham named had nowhere to show.
            res["unsure"] = True
            res["weak_exact"] = round(ex.get("core") or 0, 3)
            E.tlog("rendition_crown_withheld", 0.0, crown=(ex.get("title") or "")[:80])
    # RANK-DESIGN-2: the same test on every row, as a label. On #11 the withheld crown was
    # the only row that carried it, so "Chief Keef - I Don't Like Feat. Lil Reese" (the same
    # original) still printed 82% while the Pusha T remix Roham named printed 70%.
    if res.get("gates_on_rows"):
        for row in (res.get("candidates") or []):
            if (not row.get("gate") and (row.get("core") or 0) >= E.CORE_KEEP
                    and _is_plain_original(row)):
                row["gate"] = {"kind": "rendition", "why": _why_orig}
                row.pop("cut_from", None)
    res["base_song"], res["base_artist"] = rd["title"], rd.get("artist")
    sp = rd.get("speed") or "as posted"
    if res.get("bass_boosted"):
        sp = "bass boosted" if sp == "as posted" else sp + " + bass boosted"
    res["speed"] = sp


def _decided_display(src, fp):
    """FAST-NAME 6: the song exactly as /base will show it, built from the decided fp and the
    SETTLED source by the same functions, in the same order, as _phase1's tail: fp title ->
    the speed label -> _credit_qualifier -> the re-upload speed word -> _name_rendition on
    a scratch copy. None of them reads the comment or sound-page joins. -> {title, artist,
    art, speed}; `name_fp_check` compares it with /base on every scan."""
    base_title = fp.get("title")
    if not base_title:
        return None
    edit_label = fp.get("edit_label") or ""
    sweep_rate = fp.get("rate", 1.0)
    skew = fp.get("freqskew")
    mdir = None
    speed_label = "as posted"
    if sweep_rate != 1.0:
        speed_label = edit_label
        mdir = "slowed" if "slow" in edit_label else ("sped up" if "sped" in edit_label else None)
    elif skew is not None and 0.04 <= abs(skew) <= 0.06:
        sp = 1.0 + skew
        mdir = "slowed" if sp < 1 else "sped up"
        speed_label = "%s ~%.2fx" % (mdir, sp)
    r = {"base_song": fp.get("title"), "base_artist": fp.get("artist"),
         "shazam": fp.get("url"), "art": fp.get("art"), "speed": speed_label}
    _cq = _credit_qualifier(src, base_title)
    if _cq:
        base_title = _cq
        r["base_song"] = _cq
    reup = _reupload_base(base_title) if (REUPLOAD_BASE and base_title) else None
    if reup and REUPLOAD_LABEL != "credit":
        r["speed"] = _reup_expect(reup["dir"], speed_label, mdir)
    _name_rendition(r, fp)
    return {"title": r["base_song"], "artist": r["base_artist"], "art": r.get("art") or "",
            "speed": r.get("speed")}


# FIX 4 (issue #11, 2026-11-01): every busy answer logs the limit it ran into and what was
# running at that moment, so a busy can be explained from the tlog alone. `quiet_try` is the
# page's quiet retry number for this request (?qr=, 0 = the first ask); only the answer to the
# page's last quiet retry is ever shown as the busy card.
_REQ_QR = contextvars.ContextVar("addify_quiet_try", default=None)


def _busy_limit(why):
    if why == "shazam":
        _pn = getattr(_FS, "_pace_n", None)
        return {"shazam_calls": _pn() if callable(_pn) else getattr(_FS, "PACE_N", None),
                "window_s": getattr(_FS, "PACE_WINDOW_S", None),
                "probe_s": getattr(_FS, "PACE_PROBE_S", None)}   # FIX 4 round 3
    return {"queue_full": {"queue_max": SCAN_QUEUE_MAX},
            "queue_wait": {"queue_wait_s": SCAN_QUEUE_WAIT_S, "slots": SCAN_SLOTS},
            "cpu": {"cpu_psi_max": ADMIT_CPU_PSI},
            "draining": {"drain_s": DRAIN_S},
            "starved": {"min_kills": STARVE_MIN_KILLS, "evidence": STARVE_EVIDENCE},
            "joined": {"join_wait_s": HUNT_JOIN_WAIT_S}}.get(why, {})


def _busy_running():
    """What the engine was doing when a busy answer went out: the gate and the Shazam pacer."""
    out = {}
    try:
        if GATE is not None:
            g = GATE.snapshot()
            out["gate"] = {k: g.get(k) for k in ("slots", "running", "reserved", "queue")}
            out["gate"]["held"] = GATE.held_brief()
    except Exception:
        pass
    try:
        p = _FS.pace_stats()
        if p:
            out["pace"] = {k: p.get(k) for k in ("in_window", "limit", "waiting", "hold_s",
                                                 "http429", "memo_hits", "probing", "canaries",
                                                 "last_stall_s", "routes_free")}
    except Exception:
        pass
    return out


def _busy_result(key, why, t0=None, detail=None):
    """The page's existing retryable state ("Try again soon"), never "No match": result
    rate_limited, plus `busy` so the page can say it is Addify, not TikTok. Never cached.
    retry_after: for a Shazam busy, when this server's Shazam pacer next has a slot under what
    Shazam's own 429s taught it (find_song.retry_hint); for a scan that keeps its place in the
    gate's line, a few seconds (it rejoins the line where it was); otherwise BUSY_RETRY_S.
    FIX 4 round 2: `quiet` tells the page whether asking again is making headway, so it keeps
    asking quietly past its first two retries only while it is: a Shazam busy whose ask got NEW
    answers from Shazam (each is kept in the memo, so the next ask starts past it; round 3:
    answers replayed from the memo are not headway, `progress` still reports them), or a scan
    waiting in the gate's line (the line moves as scans finish; `ahead` = scans before it). A
    restart (draining) is not headway."""
    ra = BUSY_RETRY_S
    quiet, extra = False, {}
    if why == "shazam":
        try:
            ra = _FS.retry_hint() or BUSY_RETRY_S
        except Exception:
            ra = BUSY_RETRY_S
        sc = _FS.SCAN.get() if _FS.PACE else None
        if sc is not None:
            extra["progress"] = {"answered": int(sc.get("answered") or 0),
                                 "memo": int(sc.get("memo") or 0)}
            # headway: Shazam gave this ask new answers (round 3: memo replays are not headway)
            quiet = extra["progress"]["answered"] > 0
    elif why in ("queue_full", "queue_wait", "cpu"):
        quiet = True
        try:
            ahead, held = GATE.place_info(key) if GATE is not None else (None, False)
        except Exception:
            ahead, held = None, False
        if held:
            ra = min(BUSY_RETRY_S, PLACE_RETRY_S)
        if ahead is not None:
            extra["ahead"] = ahead
    elif why in ("joined", "phone_scan"):
        quiet = True
    E.tlog("busy", 0.0, url=key, why=why, detail=str(detail or "")[:80],
           limit=_busy_limit(why), retry_after=ra, quiet_try=_REQ_QR.get(), quiet=quiet,
           **dict(extra, **_busy_running()))
    out = {"result": "rate_limited", "busy": why, "retry_after": ra, "url": key,
           "error": "Addify is busy right now. Try again in a minute.",
           "secs": round(time.time() - t0, 1) if t0 else 0.0, "quiet": quiet}
    out.update(extra)
    return out


def _budget_log(key, half, tally=None, scan=None):
    """FIX 4 round 2 (Konnor: "Keep a request budget per scan, and report the number of calls
    per scan"): one scan_budget row per scan half with every outbound call it made, by kind
    (crate_engine budget_call), the Shazam numbers of its own record (sent = calls that went
    out, memo = windows answered from the memo, http429 = refusals), what passed a ceiling, and
    the ceilings. Logging only; the ceilings themselves are crate_engine.BUDGET_CAPS."""
    try:
        calls, over = {}, {}
        if tally is not None:
            snap = tally.snapshot()
            calls = dict(snap.get("calls") or {})
            over = dict(snap.get("over") or {})
        if scan is not None:
            calls.update(shazam=int(scan.get("sent") or 0), shazam_memo=int(scan.get("memo") or 0),
                         shazam_429=int(scan.get("http429") or 0))
        E.tlog("scan_budget", 0.0, url=key, half=half, calls=calls, over=over,
               caps=dict(getattr(E, "BUDGET_CAPS", {}) or {}))
    except Exception:
        pass


_SCAN_RES = {}
_SCAN_RES_LOCK = threading.Lock()
_SCAN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def _scan_id_of(q):
    """?scan=<the page's random id for this scan>, or None (ADDIFY_SCAN_RESULT_S off/bad id)."""
    if SCAN_RESULT_S <= 0:
        return None
    v = ((q.get("scan") or [""])[0] or "").strip()
    return v if _SCAN_ID_RE.match(v) else None


def _scan_result_put(key, sid, res):
    if not sid or SCAN_RESULT_S <= 0 or not isinstance(res, dict):
        return
    now = time.time()
    with _SCAN_RES_LOCK:
        for k in [k for k, v in _SCAN_RES.items() if now - v[0] > SCAN_RESULT_S]:
            _SCAN_RES.pop(k, None)
        if len(_SCAN_RES) < 512:
            _SCAN_RES[(key, sid)] = (now, res)


def _scan_result_get(key, sid):
    with _SCAN_RES_LOCK:
        v = _SCAN_RES.get((key, sid))
    if v is None or time.time() - v[0] > SCAN_RESULT_S:
        return None
    out = dict(v[1])
    out["replayed"] = True
    return out


def _nf_key(t):
    """A title reduced to its words, brackets and case gone: "FLIGHTS (Slowed)" = "flights"."""
    t = re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", (t or "").lower())
    return re.sub(r"[^0-9a-z]+", " ", t).strip()


def _name_fallback(fp, scan, src, hint_texts):
    """ADDIFY_NAME_FALLBACK (NAMING.md 2026-09-30). A throttled scan: may it keep its name?
    -> {"mode": "kept"|"evidence", "agree": n, "hits": n, "answered": n}.
    kept      no answer of this scan (phone or shazamio) named a different song, and fp's song
              was named, in a scan that got at least 5 answers, by windows at two offsets or
              by an as-posted (rate 1.0) probe; or by an answer the platform credit or a
              comment/caption also names. Replayed on 476 recorded scans (101 clips) cut to
              the droplet's 5 answers: 133 kept, 0 named differently from the full scan
              (NAMING.md). The hunt still verifies every version by audio.
    evidence  anything else, rivals above all (mason: "Dougie Freestyle" vs "Teach Me How to
              Dougie" is exactly the wrong crown SERVER-VERIFY-2 B1 caught): fp is dropped and
              the no-Shazam chain names the song or the scan answers busy."""
    rows = []
    for h in ((scan or {}).get("hits") or []):
        if isinstance(h, dict):
            rows.append((_nf_key(h.get("t")), h.get("off"), h.get("rate"), h.get("sk")))
        else:
            rows.append((_nf_key(h), None, None, None))
    hits = [r for r in rows if r[0]]
    out = {"mode": "evidence", "agree": 0, "hits": len(hits), "answered": len(rows)}
    k = _nf_key((fp or {}).get("title"))
    if not k:
        return out
    mine = [r for r in hits if r[0] == k]
    out["agree"] = len(mine)
    if mine and len(mine) != len(hits) and NAME_SPLIT and len(rows) >= 5:
        try:
            split = _nf_split(k, hits)
        except (TypeError, ValueError, ZeroDivisionError):
            split = None                   # a malformed answer row: the old rule decides
        if split is not None:             # a coherent mashup: fp keeps its name and songs
            out["mode"] = "kept"
            out["split"] = split
            return out
    if not mine or len(mine) != len(hits):      # nothing agrees, or a rival song answered
        return out
    offs = set(r[1] for r in mine if r[1] is not None)
    asposted = any(r[2] is not None and abs(float(r[2]) - 1.0) <= 0.021 for r in mine)
    if len(rows) >= 5 and (len(offs) >= 2 or asposted):
        # 5 answers = the droplet's whole Shazam minute. Fewer (a second scan took part of
        # it) is not enough on its own: cut to 3-4 answers the replay named the first song of
        # a two-song clip 9 times ("Set My Heart On Fire" for "Love Me Like You Do")
        out["mode"] = "kept"
        return out
    if len(k) >= 4:
        said = [(src or {}).get("credit_title") or ""] + list(hint_texts or [])
        if any(k in _nf_key(x) for x in said):
            out["mode"] = "kept"
    return out


def _nf_split(k, hits):
    """ADDIFY_NAME_SPLIT: a throttled scan whose answers name more than one song. Keep fp's
    name (k) only when the split reads as a coherent mashup, never as a thin or rival answer.
    hits = [(key, off, rate, sk)], answered rows only; the caller already asked for 5 answers.
    -> the other carried titles ([] = one song plus a stray) or None (evidence, as before).
      - a window is one (off, rate): a memo replay of the same window counts once
      - a title is carried by 2+ windows; a title one window named is a stray (the mashup
        pass's MASHUP_MIN_SUPPORT doctrine); at most one stray answer, 1-3 titles carried
      - fp's title is carried by windows at two offsets or an as-posted probe (the kept rule),
        by strictly more windows than any other title, AND it was heard both as posted and at
        a counter-speed rate at one implied clip speed, (1 + timeskew) / rate within 2%.
        This is what keeps "as posted names a re-upload of the edit, the counter-speed sweep
        names the real song" busy: LV Sandals (DgzaSJUB6gz) was throttled with "LV Sandals"
        at 2 as-posted windows and one counter-speed "Softcore (Sped Up)", and all three full
        scans of that reel named "Softcore (Remix)". Same shape in the replay: Mist /
        Streetlight Serenade, PONTO SUAVE / Trndsttr, Fa$Ter / Find Your Way.
      - no two titles share a word of 4+ letters: "Dougie Freestyle" vs "Teach Me How to
        Dougie" (mason) is two readings of one song, the wrong crown SERVER-VERIFY-2 B1 caught
      - every carried title's answers imply one clip speed (2%) where Shazam gave a timeskew
    Replayed on 796 recorded unthrottled scans (213 clips) cut to every K >= 5 answers, fp taken
    as the most-windowed title: 42 cuts newly kept, 0 naming a base the full scan did not.
    Df7MRMkPfat (12 Dec 2026, 13 answers, 5 refused): "Loved You in the Open Road" at 3 windows
    (as posted at 0 s and 6 s and at rate 1.08, speed 0.964), "My Own X Rj" at 2 (1.206), one
    stray: kept, where it had answered busy."""
    wins = {}
    for key, off, rate, sk in hits:
        wins.setdefault(key, {})[(off, rate)] = sk
    mine = wins.get(k) or {}

    def _posted(r):
        return r is not None and abs(float(r) - 1.0) <= 0.021
    offs = set(o for o, _ in mine if o is not None)
    if len(mine) < 2 or not (len(offs) >= 2 or any(_posted(r) for _, r in mine)):
        return None
    carried = [g for g in wins if len(wins[g]) >= 2]
    strays = sum(len(wins[g]) for g in wins if len(wins[g]) < 2)
    if len(carried) > 3 or strays > 1:
        return None
    if any(len(wins[g]) >= len(mine) for g in carried if g != k):
        return None
    sp_p = [1.0 + float(sk) for (o, r), sk in mine.items() if sk is not None and _posted(r)]
    sp_x = [(1.0 + float(sk)) / float(r) for (o, r), sk in mine.items()
            if sk is not None and r and not _posted(r)]
    if not any(abs(a / b - 1.0) <= 0.02 for a in sp_p for b in sp_x):
        return None
    words = [set(w for w in g.split() if len(w) >= 4) for g in wins]
    for i in range(len(words)):
        for j in range(i + 1, len(words)):
            if words[i] & words[j]:
                return None
    for g in carried:
        sp = [(1.0 + float(sk)) / float(r) for (o, r), sk in wins[g].items()
              if sk is not None and r]
        if len(sp) >= 2 and max(sp) / min(sp) > 1.02:
            return None
    return [g for g in carried if g != k]


def _scan_name_held(s):
    """FIX 4 round 2 (NAME_HOLD_WAIT_S): no early name from a scan Shazam refused or made wait
    that long: it may still end busy, and the page would show the name, then the busy card."""
    return bool(s is not None and (s.get("throttled") or s.get("http429")
                                   or (s.get("waited") or 0.0) >= NAME_HOLD_WAIT_S))


def _is_batch(headers):
    """FIX 4: a background job (X-Addify-Batch: 1, or a User-Agent in ADDIFY_BATCH_UA) never
    takes the gate's last free slot. X-Addify-Batch: 0 is always a user scan."""
    xb = headers.get("X-Addify-Batch")
    if xb == "1":
        return True
    if xb == "0" or not BATCH_UAS:
        return False
    return (headers.get("User-Agent") or "").startswith(BATCH_UAS)


def _name_keepable(scan):
    """FIX 4 round 2: would _name_fallback keep this scan's name right now, by its first rule
    alone? Every answer that named a song named the same one, at least 5 answers in all, from
    windows at two offsets or an as-posted probe. A scan that can keep its name stops at Shazam's
    refusal and answers from what it holds (_wait_for_shazam); one that cannot waits."""
    rows = []
    for h in list((scan or {}).get("hits") or []):
        if isinstance(h, dict):
            rows.append((_nf_key(h.get("t")), h.get("off"), h.get("rate")))
    hits = [r for r in rows if r[0]]
    if len(rows) < 5 or not hits or len(set(r[0] for r in hits)) != 1:
        return False
    offs = set(r[1] for r in hits if r[1] is not None)
    return len(offs) >= 2 or any(r[2] is not None and abs(float(r[2]) - 1.0) <= 0.021
                                 for r in hits)


# FIX 4 round 3 (issue #11): a first ask whose own Shazam answers number fewer than this waits
# through Shazam's refusals for room, inside its ask, instead of stopping at the second one, and
# a throttled scan is never named from the clip's other evidence (credit, caption, comments)
# unless Shazam itself refused or stalled one of its calls AND (on a first ask) it got at least
# this many answers. Round 2 stopped Born To Die before its first call and the evidence chain
# named it "Lana del Ray"; release-next's own scans on the test box stop with 5 to 7 answers.
SHAZAM_MIN_ANSWERS = int(os.environ.get("ADDIFY_SHAZAM_MIN_ANSWERS", "3") or 3)


def _shazam_got(scan):
    return int((scan or {}).get("answered") or 0) + int((scan or {}).get("memo") or 0)


def _wait_for_shazam(scan, quiet_try):
    """FIX 4 round 3 (find_song scan["patient"]): does this scan keep waiting through Shazam's
    refusals? Not when its answers already keep a name (it answers from them now, as fast as
    release-next); always on the page's quiet retry; on a first ask, while it holds fewer than
    SHAZAM_MIN_ANSWERS answers (with that many it stops at the second refusal and the engine
    names what it can, as release-next does)."""
    if NAME_FALLBACK and _name_keepable(scan):
        return False
    if quiet_try:
        return True
    if getattr(_FS, "ZERO_BUSY", False):
        # ZERO SHAZAM BUSY (find_song.ZERO_BUSY): a slower answer beats busy. A scan whose answers
        # do not keep a name waits for Shazam's room inside its own ask, up to its deadline,
        # instead of stopping at the second refusal and hoping the clip's other evidence names it
        return True
    return _shazam_got(scan) < SHAZAM_MIN_ANSWERS


def _evidence_ok(scan, quiet_try):
    """FIX 4 round 3: may a throttled scan whose Shazam answers do not keep a name be named from
    the clip's other evidence? Only when Shazam itself refused or stalled one of its calls (our
    own pacer holding a scan back is never a reason) and, on a first ask, it got at least
    SHAZAM_MIN_ANSWERS answers. Otherwise it answers busy and the page asks again quietly."""
    if scan is None:
        return True
    if not (int(scan.get("refused") or 0) or int(scan.get("timeouts") or 0)):
        return False
    return bool(quiet_try) or _shazam_got(scan) >= SHAZAM_MIN_ANSWERS


def _confirmed_hint_name(hint_texts):
    """The one song the comments/caption name that Apple or Deezer confirms with title AND
    artist agreeing (hint_confirm `paired`). Two different confirmed songs = no answer.
    -> {"title", "artist"} or None. Bounded by hint_confirm's own wall."""
    try:
        import hint_confirm as _HCF
        got = _HCF.confirm_hints(list(hint_texts or []))
    except Exception:
        return None
    recs = [r for r in (got or {}).values()
            if r.get("paired") and r.get("cat_title") and r.get("cat_artist")]
    names = {}
    for r in recs:
        names.setdefault(_nf_key(r["cat_title"]) + "|" + _nf_key(r["cat_artist"]), r)
    if len(names) != 1:
        return None
    r = list(names.values())[0]
    return {"title": r["cat_title"], "artist": r["cat_artist"]}


def _err_res(e):
    """The answer for a scan that raised: {"result": "error", "error": <text, as before>}. An Instagram
    post no route could read (ig.Unreadable, zero-ig 16 Dec 2026) also carries
    "unreadable": {"platform": "instagram", "kind": age | gone | private | photo | busy,
                   "fallback": "listen" | "retry"}
    so the page can pick its card from data instead of matching the text (the text is unchanged)."""
    res = {"result": "error", "error": str(e)[:200]}
    _ig = getattr(E, "ig", None)
    _U = getattr(_ig, "Unreadable", None)
    if _U is not None and isinstance(e, _U) and getattr(e, "kind", None):
        res["unreadable"] = {"platform": "instagram", "kind": e.kind,
                             "fallback": "retry" if e.kind == "busy" else "listen"}
    return res


def _get_source_noted(url, key):
    """E.get_source with ig.get_reel's "still trying" line wired to this scan's /progress step
    (IG PATIENCE 2026-12-13): each new line moves the page's liveness signature, so a scan that
    waits on Instagram is never cut by the page's 30 s no-progress bound."""
    _ig = getattr(E, "ig", None)
    _setn = getattr(_ig, "set_wait_note", None)
    if _setn is not None:
        _setn(lambda m: _prog_set(key, 6, m))
    # PHONE FETCH: this scan's phone read the reel (a /base or /find that carried ?pf=)
    _phone = PF.phone_for(PF.CUR.get())
    try:
        if _phone is not None:
            return E.get_source(url, defer_crosscheck=True, phone=_phone)
        return E.get_source(url, defer_crosscheck=True)
    finally:
        if _setn is not None:
            _setn(None)


def _tt_unreadable_res(e, key, t0):
    """ZERO TT (16 Dec 2026): a TikTok link no route can read (crate_engine.TikTokUnreadable: TikTok's own
    page said deleted / private, or a short link TikTok sent to a page with no video) -> the error answer,
    same text as before plus the `unreadable` block zero-ig's Instagram errors carry:
        {"platform": "tiktok", "kind": "gone" | "private" | "age", "fallback": "listen"}
    so the page shows its rescue card (listen / search) instead of asking again. None for anything else."""
    _TU = getattr(E, "TikTokUnreadable", None)
    if _TU is None or not isinstance(e, _TU):
        return None
    kind = getattr(e, "kind", None) or "private"
    E.tlog("tt_unreadable", time.time() - t0, url=key, kind=kind, status=getattr(e, "status", None),
           confirmed=bool(getattr(e, "confirmed", False)))
    return {"result": "error", "error": str(e)[:200], "platform": "tiktok", "url": key,
            "unreadable": {"platform": "tiktok", "kind": kind,
                           "fallback": "retry" if kind == "busy" else "listen"},
            "secs": round(time.time() - t0, 1)}


def _scans_near(key):
    """CRATE_POSTED_HOLD3: -> a callable counting the other clips' scans running now, or None."""
    return (lambda: GATE.others(key)) if E.POSTED_HOLD3 and GATE is not None else None


def _phase1(url, key, t0):
    """NAME THE SONG - the fast half. Fetch the clip, Shazam it, read the comments.
    Deliberately stops before the SoundCloud/YouTube hunt, which is what actually costs
    30-60s: the user shouldn't wait on the edit search to learn what the song is.
    Returns (res, ctx); ctx is None when there's no edit hunt worth running."""
    E.tlog("request_start", 0.0, url=key)
    E.SCANS_NEAR.set(_scans_near(key))        # set on every scan: request threads are reused
    # server-kit: every Shazam probe of this scan counts into this record (find_song.SCAN).
    _scan = _FS.scan_begin() if _FS.PACE else None
    _qtry = (_REQ_QR.get() or 0) >= 1                  # FIX 4: the page's quiet retry
    if _scan is not None:
        # FIX 4 round 3: whether this scan waits through Shazam's refusals (_wait_for_shazam)
        _scan["patient"] = lambda: _wait_for_shazam(_scan, _qtry)
    _prog_set(key, 6, "Reading the clip")
    (_PROG.get(key) or {}).pop("named", None)    # a rescan names the song afresh
    if _scan is not None:
        (_PROG.get(key) or {})["_shz"] = _scan    # FIX 4 round 3: /progress "sw" reads it
    _p0 = time.time()
    try:
        src = _get_source_noted(url, key)
        E.tlog("get_source", time.time() - _p0)
        _prog_set(key, 18, "Got the audio")
        if (getattr(E, "HEARD_STT", False) and getattr(E, "HEARD_LINE", False)
                and getattr(E, "HEARD_STT_AT", "") == "audio"):
            try:        # CRATE_HEARD_STT_AT=audio: whisper starts with the audio, not with the hunt
                E.heard_stt_start(src.get("audio"))
            except Exception:
                pass
    except RuntimeError as e:
        if str(e) == "tiktok_rate_limited":
            oe = getattr(e, "oembed", {}) or {}
            ct, ca = oe.get("credit_title"), oe.get("credit_author")
            base = {"result": "rate_limited", "platform": "tiktok",
                    "credit": "%s - %s" % (ct, ca),
                    "thumb": oe.get("thumb"), "handle": oe.get("handle"),
                    "desc": (oe.get("desc") or "")[:120], "url": key,
                    "secs": round(time.time() - t0, 1)}
            # if the credit already names a real track (a licensed sound, not an
            # 'original sound'), we don't need the audio - answer from the credit.
            if ct and E._is_named_credit(ct) and not E.names_an_edit(ct, ca):
                base.update(result="found", from_credit=True,
                            base_song=ct, base_artist=ca, edit_certain=False,
                            speed="as posted", decisive=False, exact=None, candidates=[])
                _closest_pick(base, where="credit")     # FIX 7: the song itself, logged
            return base, None
        _ttu = _tt_unreadable_res(e, key, t0)
        if _ttu is not None:
            return _ttu, None
        raise
    res = {
        "result": "pending",
        "platform": src["platform"],
        # a dropped credit must not render as the literal string "None - None": it is
        # dropped precisely when TikTok credited a sound that isn't in the video
        # (see get_source's sound_mismatch), and on Instagram it's simply absent.
        "credit": ("%s - %s" % (src.get("credit_title"), src.get("credit_author"))
                   if src.get("credit_title") or src.get("credit_author")
                   else "original sound"),
        "is_original": src["is_original"],
        "desc": (src.get("desc") or "")[:120],
        "handle": src.get("handle"),
        "thumb": src.get("thumb"),
        "url": key,
        "art": None,
    }
    if src.get("phone_fetched"):
        res["_phone_fetched"] = True     # PHONE FETCH: no shared cache (_phone_unconfirmed)
    # SPEED FIX 1: the video this clip is, so the finished answer can be saved under it and the
    # page can keep its device copy under the same key (the link's own id, else the one
    # get_source resolved; a short link was resolved by _answer_get before this ran)
    try:
        _vk = _vkey_for(url, network=False) or (
            ("tt:%s" % src["video_id"]) if src.get("video_id") else None)
        if _vk:
            res["vkey"] = _vk
    except Exception:
        pass

    # ---- WHO MADE THE SOUND, at zero network cost. The richer block below
    # (_creator_attach / creator_check.py) resolves this from the sound page; these four
    # come straight out of tikwm's canonical "original sound - <handle>" title, which
    # get_source has already fetched for the video mp4. Free, and present on 180 of the
    # 204 recorded TikTok clips, so the app and the review page can show the creator on
    # essentially every scan without waiting on anything.
    for _k in ("sound_creator", "sound_name", "sound_url", "poster", "sound_is_posters"):
        if src.get(_k) is not None:
            res[_k] = src[_k]

    # WHOSE SOUND IS THIS? Started here so its two page fetches overlap the waveform
    # work and the Shazam probes, and joined at the end of phase 1. Costs the request
    # nothing it was not already waiting on.
    _cr = _creator_start(url, src)

    # Comments OVERLAPPED WITH the fingerprint. The crowd routinely names the track
    # outright ("Music : Blu - Arc"), and that is decisive exactly when Shazam is least
    # reliable - so the hints still land BEFORE any consensus decision (fingerprint
    # joins this thread right after its first probe wave, before it votes). But the
    # fetch itself (tikwm comments + the sound-page chase, measured 1-8s) no longer
    # runs back to back with the Shazam scan: comments hit tikwm/tiktok, probes hit
    # Shazam, so the two overlap for free. Same hints, same decisions, earlier probes.
    # THE CAPTION, BOTH PLATFORMS, FIRST. An uploader captioning their own post
    # "SONG: Luh Germ - Bin Laden P." is the single most reliable hint that exists -
    # stronger than any comment, because it is the person who made the video telling you
    # what is in it. This was being thrown away: hints only ever came from TikTok
    # comments, so an Instagram reel whose caption literally named the track came back
    # "No song here" whenever Shazam didn't know the artist. Free (already in hand, no
    # fetch), so it runs on every clip on both platforms.
    caption_hints = []
    try:
        caption_hints = E.comment_song_hints(
            [ln for ln in (src.get("desc") or "").splitlines() if ln.strip()]) or []
    except Exception:
        caption_hints = []
    if caption_hints:
        res["caption_hints"] = caption_hints

    hint_texts = []
    comment_links = []          # audio URLs pasted in the comments, creator-first
    _hints_ex = None
    _hints_fut = None
    _page_fut = None
    # CRATE_SOUNDPAGE_RETRY: set the moment the fingerprint returns. The sound page's extra
    # tries run only while it is unset, so they never hold the scan (E._sound_page_retry).
    _fp_done_ev = threading.Event()
    _page_t0 = [None]                   # CRATE_SOUNDPAGE_GRACE: when the page thread started
    _is_tt = src["platform"] == "tiktok"
    if _is_tt:
        def _fetch_hints():
            got = []
            pool = []
            _t = time.time()
            try:
                # WHO OWNS THE AUDIO, handed to the reader. `url` here is the
                # vt.tiktok.com short link the app is given, which carries no @handle at
                # all, so without this every comment looks like a stranger's and
                # `comment_audio_urls` can never award the creator bonus it is built on.
                pool = E.tiktok_comments(
                    url, poster=[src.get("poster"), src.get("sound_creator")])
                got = E.comment_song_hints(pool) or []
            except Exception:
                got, pool = [], (pool or [])
            E.tlog("comments", time.time() - _t, hints=len(got))
            # ---- AUDIO LINKS PEOPLE PASTED. Read off the SAME comment pool that was
            # already fetched for the hints, so this costs zero extra requests. It is a
            # different KIND of evidence from a hint: a hint is a name to search, a link
            # is the file itself, and the reader that produces the names is blind to URLs
            # by construction (measured: a comment containing only
            # "m.soundcloud.com/fvckaron/obsessed" yields [] from comment_song_hints).
            links = []
            try:
                links = E.comment_audio_urls(pool, with_meta=True) or []
            except Exception:
                links = []
            E.tlog("comment_links", 0.0, n=len(links),
                   creator=sum(1 for l in links if l.get("from_creator")))
            # ---- @HANDLES DROPPED AS THE ANSWER. A third kind of evidence: not a name
            # to search, not the file itself, but WHO MADE IT. Written straight onto res
            # from this worker (res is this lookup's dict, nobody else writes this key)
            # so phase 2 can read it even though the join sites only pass (got, links).
            try:
                hs = E.comment_producer_handles(
                    pool, ignore=[src.get("poster"), src.get("handle"),
                                  src.get("sound_creator")])
                if hs:
                    res["comment_handles"] = hs
                    E.tlog("comment_handles", 0.0, n=len(hs))
            except Exception:
                pass
            return got, links

        # THE SOUND PAGE, ON ITS OWN THREAD. Roham's manual technique, captured as the
        # tiktok-sound-id skill: a sound aggregates every video that used it, and the
        # biggest of those has already been asked "song?" and answered. It stays baked in
        # - it is what found the "north pole behaving cynmix remix" reply and the t.A.T.u.
        # "from tuta" reply that the engine was otherwise blind to.
        #
        # WHAT CHANGED IS ONLY WHEN IT IS WAITED ON. It used to run inside the same future
        # as the clip's own comments, so naming the song blocked on it. Measured on a cold
        # random clip tonight: the song was known at 12.9s, the sound-page chase took
        # 18.9s, and phase 1 did not finish until 54.9s - 18.9 of those seconds bought
        # ZERO hints, and the app sat frozen for all of them.
        #
        # The two sources answer DIFFERENT questions - the clip's own comments name the
        # base song, the sound page names the exact edit family - so the base-song vote
        # only ever needed the first one. This one is joined later, once the sweep has
        # already run and it has almost certainly finished for free.
        def _fetch_page():
            _t = time.time()
            _page_t0[0] = _t                # CRATE_SOUNDPAGE_GRACE: the join's own clock
            page_pool = []
            # CRATE_SOUNDPAGE_RETRY: hints a scan of this same sound got in the last
            # SOUNDPAGE_HINT_TTL s are reused as they are, with no TikTok or tikwm request.
            _spr = bool(getattr(E, "SOUNDPAGE_RETRY", False))
            _sp_mid = (E._TT_MUSIC_ID.get(url) or src.get("sound_id")) if _spr else None
            _sp_hit = E.soundpage_hints_get(_sp_mid) if _sp_mid else None
            if _sp_hit:
                E.tlog("sound_page_comments", time.time() - _t, hints=len(_sp_hit[0]),
                       cached=True, age=round(_sp_hit[2], 1))
                return _sp_hit[0], _sp_hit[1]
            try:
                page_pool = (E.viral_sound_comments(url, stop=_fp_done_ev) if _spr
                             else E.viral_sound_comments(url))
                page = E.strong_song_hints(page_pool) or []
            except Exception:
                page = []
            E.tlog("sound_page_comments", time.time() - _t, hints=len(page))
            links = []
            try:
                links = E.comment_audio_urls(page_pool or [], with_meta=True) or []
            except Exception:
                links = []
            if _spr and page:
                E.soundpage_hints_put(E._TT_MUSIC_ID.get(url) or src.get("sound_id")
                                      or _sp_mid, page, links)
            return page, links

        _hints_ex = ThreadPoolExecutor(max_workers=2)
        _hints_fut = _hints_ex.submit(_fetch_hints)
        _page_fut = _hints_ex.submit(_fetch_page)
    elif src["platform"] == "instagram" and src.get("is_original") and not src.get("credit_is_audio"):
        # IG COMMENT HINTS (ig.ig_comments, 2026-12-05). Only on "Original audio", where Shazam
        # is all the engine had and the catalogue's re-titled phonk copies win the vote; a
        # licensed credit already names the song. Same rows and reader as TikTok's comments,
        # joined by the same _join_hints walls; there is no IG sound page, so _page_fut stays None.
        def _fetch_hints():
            got = []
            pool = []
            _t = time.time()
            try:
                pool = E.ig.ig_comments(url, ask_re=E._C_ASK, thanks_re=E._C_THANKS,
                                        poster=[src.get("handle"), src.get("credit_author")])
                got = E.comment_song_hints(pool) or []
            except Exception:
                got, pool = [], (pool or [])
            E.tlog("comments", time.time() - _t, hints=len(got), ig=True, rows=len(pool))
            links = []
            try:
                links = E.comment_audio_urls(pool, with_meta=True) or []
            except Exception:
                links = []
            return got, links

        _hints_ex = ThreadPoolExecutor(max_workers=1)
        _hints_fut = _hints_ex.submit(_fetch_hints)

    _hints_got = {}

    def _join_hints(wall=8.0):
        """Hint join - idempotent, safe from any thread, and BOUNDED.

        This used to block with no ceiling, and on a slow clip that is the whole lookup:
        measured tonight, tiktok_comments took 21.5s while the song had been named at
        under 10s, so the app sat on a finished answer for eleven seconds waiting on
        evidence it did not need yet.

        A wall does not throw the hints away. concurrent.futures leaves a future readable
        after a timeout, so a later call collects whatever landed in the meantime - and
        one runs after the sweep, before the hints are used to seed the edit search. The
        only thing the wall can cost is a hint arriving too late to join the base-song
        consensus vote, which is the one decision that cannot wait."""
        nonlocal hint_texts, comment_links
        got, links = [], []
        if _hints_fut is not None:
            if _hints_got:
                got, links = _hints_got["got"], _hints_got["links"]
            else:
                try:
                    got, links = _hints_fut.result(timeout=wall)
                    _hints_got["got"], _hints_got["links"] = got, links
                except Exception:
                    got, links = [], []
                    E.tlog("hints_wall_hit", wall or 0)
            if got:
                res["comment_hints"] = got
            if links:
                comment_links = links
                res["comment_links"] = links
        # Caption leads: the uploader outranks the crowd. Deduped, order preserved.
        hint_texts = caption_hints + [g for g in got if g not in caption_hints]
        return hint_texts

    def _page_grace_wall(wall):
        """CRATE_SOUNDPAGE_GRACE (default ON since 2026-09-30): the page join's wall. With the flag off, the
        page thread already finished, or the page already in hand (slow comment reads keep
        today's wall), it is `wall` exactly (today). With it on and the page still missing when
        the fingerprint returned (every try failed so far; the engine is retrying in its grace),
        the join may wait until SOUNDPAGE_GRACE_JOIN s after the thread started, never less
        than `wall`, so a page that lands in the grace still gets its comments read and joined.
        Measured cost and gain: graded/v2 (replay_grace.py, off_grace.jsonl)."""
        if (not getattr(E, "SOUNDPAGE_GRACE", False) or _page_fut is None or _page_fut.done()
                or _page_t0[0] is None):
            return wall
        # only when the PAGE itself has failed so far: a page in hand whose comment reads are
        # slow keeps today's wall (the brief: grace only when the page has failed)
        _gmid = E._TT_MUSIC_ID.get(url) or src.get("sound_id")
        if not _gmid or E.sound_page_peek(_gmid):
            return wall
        if SOUNDPAGE_GRACE_JOIN <= 0:
            # background-only grace: phase 1 does not wait for a thread that is only retrying
            # (today the failed thread returns at the stop and the join is instant); a page it
            # lands later fills the 30 min hint memo for the next scan of this sound
            E.tlog("sound_page_grace_join", 0.0, wall=round(wall, 3), grace_wall=0.0,
                   since_page=round(time.time() - _page_t0[0], 3), background=True)
            return 0.0
        _gw = max(wall, _page_t0[0] + SOUNDPAGE_GRACE_JOIN - time.time())
        E.tlog("sound_page_grace_join", 0.0, wall=round(wall, 3), grace_wall=round(_gw, 3),
               since_page=round(time.time() - _page_t0[0], 3))
        return _gw

    def _join_page(wall):
        """Collect the sound-page chase, having already had the whole sweep to run.

        `wall` is a real ceiling, not a courtesy: by the time this is called the thread
        has had the entire Shazam sweep to finish in, so a hit costs nothing. If it is
        STILL running after that, it is a slow page nobody is waiting on - the base song
        is already named and the edit hunt has its own evidence, so we take what we have
        and move. The thread is left to die with the executor rather than joined."""
        nonlocal hint_texts, comment_links
        if _page_fut is None:
            return
        try:
            page, links = _page_fut.result(timeout=wall)
        except Exception:
            E.tlog("sound_page_dropped", 0.0)
            E.evidence_lost("sound page lane missed its wall")   # server-kit; no-op on the Mac
            return
        fresh = [h for h in (page or []) if h not in hint_texts]
        if fresh:
            res["comment_hints"] = (res.get("comment_hints") or []) + fresh
            res["hints_from_sound_page"] = True
            hint_texts = hint_texts + fresh
        if links:
            have = {l.get("url") for l in (comment_links or [])}
            add = [l for l in links if l.get("url") not in have]
            if add:
                comment_links = list(comment_links or []) + add
                res["comment_links"] = comment_links

    # ---- EARLY PROBES (E.SPEED_EARLY_PROBES). The fingerprint starts HERE, on the
    # credited sound that is already on disk, instead of after the cross-check join below.
    # Nothing it reads comes from that join: the audio path is the same file unless the
    # check swaps it (then it is cancelled and redone on the video audio, exactly today's
    # path), and the hints come from the threads started just above. Skipped when the
    # sound cache already holds this sound, because that path answers without probing.
    #
    # SAME EVIDENCE, SAME DEADLINES. Three background threads feed later decisions and are
    # joined on walls counted from moments that now come EARLIER: the comment hints (the
    # base-song vote, 8 s wall inside the fingerprint; 3 s after it), the sound page (4 s
    # after the fingerprint; its hints seed the hunt and the reliability check) and the
    # creator lookup (phase 2's creator lane). Measured on mason (lab 2026-09-26): with
    # the walls left relative, the sound page missed its join, the "Teach me how to dougie"
    # hint never reached the hunt and the crown moved. So every wall is held to the
    # instant the serial engine would have used: shifted by how long the cross-check made
    # the fingerprint wait, plus what 2-in-flight probing saved (`_serial_shift`). Naming
    # gets faster; no thread gets less time.
    _hints_fn = _join_hints if (_hints_fut is not None or caption_hints) else None
    _early = None
    _early_prev_hook = None
    _fp_t = {"fp_start": None, "settle_end": None, "early": False}
    _fpstats = {}                   # psum/busy from the probes (crate_engine SERIAL-EQUIVALENT)
    _early_settled = threading.Event()

    def _overlap():
        return max(0.0, _fpstats.get("psum", 0.0) - _fpstats.get("busy", 0.0))

    def _anchor():
        # where the serial engine's fingerprint started: after settling
        return _fp_t["settle_end"] if _fp_t["early"] else _fp_t["fp_start"]

    def _serial_shift():
        """How much later the serial engine would be at this same point of the fingerprint:
        the cross-check wait it did not overlap, plus the probe time 2-in-flight saved."""
        a, fs = _anchor(), _fp_t["fp_start"]
        return (max(0.0, a - fs) if (a is not None and fs is not None) else 0.0) + _overlap()

    def _join_hints_serial():
        # the base-song vote's hint join, at the serial engine's instant: T_w after ITS
        # fingerprint start (plus what the overlap saved so far), then its 8 s wall
        t_w = time.time() - _fp_t["fp_start"]
        if _hints_fut is not None and not _hints_fut.done():
            while not _early_settled.wait(0.05):
                if _hints_fut.done():
                    break
            if not _hints_fut.done():
                return _join_hints(wall=max(0.0, _anchor() + t_w + _overlap() + 8.0
                                            - time.time()))
        return _join_hints()

    # ---- FAST-NAME 6 / 11 / owner-call-1 wiring. With every flag off, _on_named is exactly
    # the old lambda (_prog_named, then _prefetch_hunt) and nothing else here runs.
    _dec = {"lock": threading.Lock(), "ready": False, "fp": None, "done": False,
            "early": None}
    _lk_early = {}

    def _links_start(title, artist):
        # FAST-NAME 11: Apple Music at the first published name (see the /base links call)
        if not (LINKS_EARLY and title):
            return
        with _dec["lock"]:
            if _lk_early:
                return
            _lex = ThreadPoolExecutor(max_workers=1)
            _lk_early["key"] = (title, artist)
            _lk_early["fut"] = _lex.submit(L.official_links, title, artist)
            _lex.shutdown(wait=False)
        E.tlog("links_early_start", time.time() - t0)

    def _name_held():
        return _scan_name_held(_scan)       # FIX 4 round 2

    def _publish_decided(fpd):
        try:
            if (_PROG.get(key) or {}).get("named") or _dec.get("early"):
                return                      # an early name already went out: it stands
            if _name_held():
                E.tlog("name_held", time.time() - t0, url=key, via="decided")
                return
            nm = _decided_display(src, fpd)
            if not nm or not nm.get("title"):
                return
            _prog_named(key, nm, t0, via="decided", speed=nm.get("speed"))
            _links_start(nm["title"], nm["artist"])
        except Exception as _ex:
            E.tlog("name_decided_failed", 0.0, err=type(_ex).__name__)

    def _decided_fn(fp):
        # FAST-NAME 6, called by the fingerprint the moment its core returns (before tier 2).
        # Published only once the credit cross-check has settled with no swap and no
        # sound-cache hit (_decided_ready), whichever of the two comes second.
        snap = dict(fp)
        with _dec["lock"]:
            if _dec["done"]:
                return
            if not _dec["ready"]:
                _dec["fp"] = snap
                return
            _dec["done"] = True
        _publish_decided(snap)

    def _decided_ready():
        with _dec["lock"]:
            _dec["ready"] = True
            early, _dec["early"] = _dec["early"], None
            fpd = _dec["fp"]
            if fpd is not None and not _dec["done"]:
                _dec["done"] = True
            else:
                fpd = None
        if early is not None and not _name_held():
            _prog_named(key, early, t0)     # owner-call-1 switch: held until settled
        if fpd is not None:
            _publish_decided(fpd)

    _oref_early = {}

    def _oref_start(h):
        # SPEED FIX 2: the studio-recording check starts at the FIRST name, beside the early
        # Apple lookup, so the hunt rarely waits for it. Only for a name that could still be
        # a plain original (1.0x, steady skew, no edit word: fastorig.early_ok); phase 1's end
        # takes it only when the final song and the clip audio are the ones it measured.
        try:
            # a licensed sound can never go fast (every route to hunting it carries a veto), so
            # the check would be work nobody reads (pre-ship review 2026-10-15)
            if FAST_ORIGINAL == "off" or not src.get("is_original") or not FO.early_ok(h):
                return
            with _dec["lock"]:
                if _oref_early:
                    return
                t_, a_ = h.get("title"), h.get("artist")
                lf = _lk_early.get("fut") if _lk_early.get("key") == (t_, a_) else None
                _ox = ThreadPoolExecutor(max_workers=1)
                _oref_early.update(key=(t_, a_, src.get("audio")),
                                   fut=_ox.submit(_orig_ref, dict(src), None, t_, a_, lf))
                _ox.shutdown(wait=False)
            E.tlog("orig_ref_early", time.time() - t0)
        except Exception:
            pass

    def _on_named(h):
        held = False
        if EARLY_NAME_WAIT_XCHECK:
            with _dec["lock"]:
                if not _dec["ready"]:
                    _dec["early"] = dict(h)
                    held = True
        if not held and _name_held():
            held = True
            E.tlog("name_held", time.time() - t0, url=key, via="early")
        if not held:
            _prog_named(key, h, t0)
        _prefetch_hunt(src, h, hint_texts)
        _links_start(h.get("title"), h.get("artist"))
        _oref_start(h)                         # SPEED FIX 2

    def _hints_ready():
        return _hints_fut is None or _hints_fut.done()

    if (E.SPEED_EARLY_PROBES and not (src.get("sound_id") in SOUND_CACHE
                                       and key not in _NO_SOUND_CACHE)
            and not (key not in _NO_SOUND_CACHE and _gate_has(res.get("vkey")))):
        # (CACHEBUSY 1218: like a known sound, a reel with a gated answer spends no Shazam call
        # before its clip is checked against it below)
        _early_prev_hook = E.PROBE_HOOK
        E.PROBE_HOOK = lambda: _prog_probe(key, 42)
        try:
            _fp_t["fp_start"], _fp_t["early"] = time.time(), True
            _early = E.FingerprintJob(
                src["audio"], hints_fn=(_join_hints_serial if _hints_fn is not None else None),
                stats=_fpstats, named_fn=_on_named, hints_ready=_hints_ready,
                decided_fn=(_decided_fn if NAME_AT_DECIDE else None))
        except Exception:
            _early = None
            _fp_t["early"] = False
            E.PROBE_HOOK = _early_prev_hook


    _t = time.time()
    res["peaks"] = _peaks(src["audio"])      # real waveform for the UI, not an animation
    res["wave"] = _wave(src["audio"])        # frequency-resolved waveform (amp + lo/mid/hi bands)
    E.tlog("peaks_wave", time.time() - _t)
    _prog_set(key, 24, "Building the fingerprint")
    # Length of the audio we actually pulled and are analysing (dl_clip caps the grab),
    # not the length of the source video. The scanning timeline is scaled to this, so it
    # has to describe the same thing the window offsets below are measured against.
    try:
        res["clip_secs"] = round(float(E.duration_of(src["audio"]) or 0), 1)
    except Exception:
        res["clip_secs"] = None

    # ANOTHER CLIP MAY HAVE ALREADY ANSWERED THIS SOUND. Checked here, after the audio
    # exists so sound_match_core can be trusted, and before a single Shazam probe fires.
    # This is the one change that makes the app faster AND broader at once: a hit skips
    # identification and the entire edit hunt, and it works on audio nobody has a name
    # for. The clip-specific fields (waveform, thumbnail, handle) come from THIS scan and
    # are layered over the shared answer.
    # ---------------- THE CREDIT CROSS-CHECK, JOINED HERE ----------------
    # get_source handed the audio back with this still running (crate_engine.settle_source
    # holds the whole decision, unchanged, and the same 12s ceiling measured from the same
    # instant). What changed is what the process does during the wait: measured vid_wait
    # is 0.75-6.23s, median 3.01s, and in that window exactly one thread used to be doing
    # anything. It now covers the creator thread, the clip's comment fetch, the sound-page
    # chase and the waveform, all of which were sitting behind it.
    #
    # EVERYTHING BELOW THIS LINE READS A SETTLED SOURCE. The sound cache keys on
    # sound_match_core, the fingerprint reads src["audio"], and the credit feeds
    # build_queries - so the join goes here, above all three, not later. On the rare
    # mismatch the audio swaps, so the ~0.2s of waveform work above is simply redone
    # against the audio that won.
    try:
        _swapped = E.settle_source(src)
    except Exception:
        _swapped = False
    _fp_t["settle_end"] = time.time()
    _early_settled.set()
    # settle_source can fill the sound owner late (fill_sound_creator); show it too.
    for _k in ("sound_creator", "sound_is_posters"):
        if src.get(_k) is not None and res.get(_k) is None:
            res[_k] = src[_k]
    if _swapped and _early is not None:
        _early.cancel("swap")
        _early = None
        _fp_t["early"] = False
        _fpstats.clear()
        E.PROBE_HOOK = _early_prev_hook
    if _swapped:
        with _dec["lock"]:                  # decided on the credited audio: void
            _dec["fp"] = None
            _dec["early"] = None
    if _swapped:
        _t = time.time()
        res["peaks"] = _peaks(src["audio"])
        res["wave"] = _wave(src["audio"])
        try:
            res["clip_secs"] = round(float(E.duration_of(src["audio"]) or 0), 1)
        except Exception:
            res["clip_secs"] = None
        res["credit"] = ("%s - %s" % (src.get("credit_title"), src.get("credit_author"))
                         if src.get("credit_title") or src.get("credit_author")
                         else "original sound")
        res["is_original"] = src["is_original"]
        E.tlog("peaks_wave_redo", time.time() - _t)

    # how well TikTok's credited sound matches the audio actually in the video. Always
    # carried, not just on a mismatch, so the healthy 1.000 case is visible too.
    if src.get("sound_match_core") is not None:
        res["sound_match_core"] = src.get("sound_match_core")
    if src.get("sound_mismatch"):
        # the answer came from the video's own audio, not the sound TikTok credits -
        # worth carrying so a surprising result is explainable rather than mysterious.
        res["sound_mismatch"] = True
        res["credited_sound"] = "%s - %s" % (src.get("credited_title"),
                                             src.get("credited_author"))

    _forced = key in _NO_SOUND_CACHE
    _NO_SOUND_CACHE.discard(key)
    # CORRECTIONS 2026-09-29 (X-TO-FIX): a clip the owners confirmed wrong. Matched on the
    # link, on the video id get_source resolved, or on the TikTok sound when the sound IS
    # the clip's audio (the sound cache's own guard).
    _corr = None
    try:
        _corr = CORR.match(url, video_id=src.get("video_id"),
                           sound_id=(src.get("sound_id") if _corr_sound_ok(src) else None))
    except Exception:
        _corr = None
    if _corr is not None:
        E.tlog("correction_match", 0.0, right=_corr["right_url"][:120])
    # CACHEBUSY 1218, CRATE_AUDIO_GATE: the answer kept for this reel's audio (a phone-fetched scan
    # built it); this clip must carry the same audio. Checked where the sound cache is, before a
    # Shazam probe fires; a miss costs one chromaprint of the clip and the scan goes on as before.
    _gfp = None
    if AUDIO_GATE and VID_CACHE_ON and res.get("vkey") and not _forced and _corr is None:
        _gh, _gfp = _gate_try(key, res["vkey"], src, res)
        if _gh is not None:
            if _early is not None:
                _early.cancel("gate")
                _early = None
                E.PROBE_HOOK = _early_prev_hook
            _prog_set(key, 44, "Known sound")
            _creator_attach(_gh["full"], _cr, budget=2.0)
            _fp_done_ev.set()
            if _hints_ex is not None:
                _hints_ex.shutdown(wait=False)
            _cleanup(src.get("tmp"))
            return _gate_reply(key, _gh, t0), None
    if AUDIO_GATE and VID_CACHE_ON and src.get("phone_fetched"):
        # this scan's own clip came from the phone: print it, so its answer can be gated
        if _gfp and _gfp[0]:
            _gate_fp_keep(key, _gfp[0], _gfp[1])
        else:
            threading.Thread(target=_gate_fp_note, args=(key, src), daemon=True).start()
    _sc = None if _forced else _sound_cache_get(src)
    if _sc and _corr is not None and \
            (_sc.get("correction") or {}).get("url") != _corr["right_url"]:
        _sc = None       # the sound's cached answer predates the fix: hunt and verify it
    if _sc and _early is not None:
        _early.cancel("sound_cache")
        _early = None
        E.PROBE_HOOK = _early_prev_hook
    if _sc:
        for k in ("clip_secs", "peaks", "wave", "thumb", "handle", "desc"):
            if res.get(k) is not None:
                _sc[k] = res[k]
        _sc["secs"] = round(time.time() - t0, 1)
        _prog_set(key, 44, "Known sound")
        E.tlog("sound_cache_hit", time.time() - t0, sid=src.get("sound_id"))
        # The cached answer belongs to the SOUND; who posted THIS clip does not, so the
        # creator block is re-attached per clip rather than served from the cache.
        _creator_attach(_sc, _cr, budget=2.0)
        # the hint threads now start ABOVE this return, so this path shuts them down
        # itself - the try/finally that used to own that begins further down.
        _fp_done_ev.set()
        if _hints_ex is not None:
            _hints_ex.shutdown(wait=False)
        _cleanup(src.get("tmp"))
        return _sc, None

    # settled, no swap, no sound-cache hit: a decided (or held early) name may go out now
    _decided_ready()

    # CRATE_KNOWN_LIB: beside the fingerprint, which takes far longer; joined when that is back
    _lib_f = None
    if KNOWN is not None and _corr is None and src.get("audio"):
        _lib_ex = ThreadPoolExecutor(max_workers=1, thread_name_prefix="knownlib")
        _lib_f = _lib_ex.submit(KNOWN.find, src["audio"], url, E.tlog)
        _lib_ex.shutdown(wait=False)

    def _lib_join():
        nonlocal _corr, _lib_f
        f, _lib_f = _lib_f, None
        if f is not None:
            try:
                _corr = _corr or f.result(timeout=2.0)
            except Exception:
                pass

    _corr_named = None                 # CRATE_CORR_RESCUE: set only on a Shazam refusal
    loop = asyncio.new_event_loop()
    try:
        _t = time.time()
        # THE SWEEP REPORTS ITSELF. This is the long pole of phase 1 and the stretch the
        # app used to spend frozen at 30%; each finished probe now ticks the bar toward
        # 42, the number "song identified" is worth. Restored in a finally so a second
        # lookup can never inherit this clip's hook.
        _prev_hook = E.PROBE_HOOK if _early is None else _early_prev_hook
        E.PROBE_HOOK = lambda: _prog_probe(key, 42)
        # Always hand the fingerprint a hint source now - caption hints exist on both
        # platforms, so Instagram was previously running the whole sweep blind.
        try:
            if _early is not None:
                fp = _early.result()        # started before the cross-check join
                _fp_end = _early.t_end or time.time()
            else:
                _fp_t["fp_start"] = time.time()
                fp = loop.run_until_complete(E.fingerprint(
                    src["audio"],
                    hints_fn=(_join_hints_serial if _hints_fn is not None else None),
                    stats=_fpstats, named_fn=_on_named, hints_ready=_hints_ready,
                    decided_fn=(_decided_fn if NAME_AT_DECIDE else None)))
                _fp_end = time.time()
        finally:
            E.PROBE_HOOK = _prev_hook
            _fp_done_ev.set()           # CRATE_SOUNDPAGE_RETRY: extra page tries stop here
        # Second pass at both comment threads, now that the sweep has run and given them
        # its whole duration to finish in. Anything that missed the consensus vote still
        # gets to seed the edit search, which is where a crowd hint does most of its work.
        _shift = _serial_shift()
        if _shift > 0.0:
            # the serial engine got here _shift later: same walls, same instants
            _pd = _fp_end + _shift
            _join_hints(max(0.0, _pd + 3.0 - time.time()))
            _join_page(_page_grace_wall(max(0.0, max(time.time(), _pd) + 4.0 - time.time())))
            E.tlog("serial_shift", _shift, overlap=round(_overlap(), 3))
        else:
            _join_hints(3.0)
            _join_page(_page_grace_wall(4.0))
        if _hints_ex is not None:
            _hints_ex.shutdown(wait=False)
        # WHAT THE CONFIRM STEP FOUND, if it ran. Memo read only, no network: the engine
        # fires the catalogue check lazily, at the one moment a tie needs breaking, so
        # this reports what was actually checked rather than provoking a lookup the
        # engine decided not to pay for. An absent entry means "never asked".
        try:
            import hint_confirm as _HCF
            _seen = _HCF.cached(hint_texts)
            if _seen:
                res["hint_confirmations"] = [
                    {"hint": h, "title": r.get("cat_title"), "artist": r.get("cat_artist"),
                     "paired": bool(r.get("paired")), "source": r.get("source"),
                     "url": r.get("url")}
                    for h, r in _seen.items()]
        except Exception:
            pass
        E.tlog("fingerprint", time.time() - _t,
               probes=(fp or {}).get("probes"), rate=(fp or {}).get("rate"))
        if _scan is not None:
            _open_to = _FS.open_timeouts(_scan)      # ZERO_BUSY: stalls no later probe answered
            E.tlog("scan_shazam", 0.0, url=key, sent=_scan["sent"],
                   waited=round(_scan["waited"], 2), throttled=_scan["throttled"],
                   http429=_scan["http429"], timeouts=_scan.get("timeouts", 0),
                   why=_scan["why"], memo=_scan.get("memo", 0),
                   answered=_scan.get("answered", 0), open_to=_open_to)
            if _scan["throttled"] or (_open_to and not fp):
                # A THROTTLED SCAN IS NOT AN ANSWER (server-kit). Some probe never reached
                # Shazam, so whatever the sweep decided was decided on missing evidence:
                # "No match" would be a lie and a crown could be the wrong song. Answer
                # "busy, try again", park nothing, cache nothing, free the audio. Same for
                # a scan that found nothing after a probe timed out (SERVER-VERIFY-1 S5).
                # ADDIFY_NAME_FALLBACK (NAMING.md): unless what the scan already holds names
                # the song. "No match" is still never said here: no name = busy, as before.
                _lib_join()
                _nfb = (_name_fallback(fp, _scan, src, hint_texts) if NAME_FALLBACK
                        else None)
                if _nfb is None and _corr is not None:
                    # CRATE_CORR_RESCUE: the owners' correction, checked on this clip now
                    _corr_named = _corr_rescue(_corr, src, key)
                    if _corr_named is not None:
                        _nfb = {"mode": "correction", "agree": 0, "hits": 0}
                if _nfb is None:
                    _cleanup(src.get("tmp"))
                    return _busy_result(key, "shazam", t0, _scan["why"] or "timeout"), None
                if _nfb["mode"] not in ("kept", "correction") and _corr is not None:
                    # a name from comments / a split vote is weaker than a verified correction
                    _corr_named = _corr_rescue(_corr, src, key)
                    if _corr_named is not None:
                        _nfb = dict(_nfb, mode="correction")
                if _nfb["mode"] not in ("kept", "correction") and not _evidence_ok(_scan, _qtry):
                    # FIX 4 round 3: no name from the clip's comments or caption for a scan
                    # Shazam never refused, or a first ask with too few answers of its own:
                    # busy (the page asks again quietly, and waits for Shazam's room)
                    E.tlog("name_fallback", 0.0, url=key, mode="refused_evidence",
                           agree=_nfb["agree"], hits=_nfb["hits"], why=_scan["why"] or "timeout",
                           got=_shazam_got(_scan), refused=int(_scan.get("refused") or 0))
                    _cleanup(src.get("tmp"))
                    return _busy_result(key, "shazam", t0, _scan["why"] or "timeout"), None
                E.tlog("name_fallback", 0.0, url=key, mode=_nfb["mode"],
                       agree=_nfb["agree"], hits=_nfb["hits"], why=_scan["why"] or "timeout",
                       title=((fp or {}).get("title") or "")[:80], split=_nfb.get("split"))
                res["shazam_partial"] = {"mode": _nfb["mode"], "why": _scan["why"] or "timeout",
                                         "hits": _nfb["hits"], "agree": _nfb["agree"]}
                if _nfb["mode"] != "kept":
                    fp = None          # not decisive: the evidence chain below names it or nothing
        if SAID_NAME and fp and not fp.get("pitch_kept"):
            _sp = _said_pick(fp, _fpstats.get("ohits"), src, hint_texts)
            if _sp:
                E.tlog("said_name", 0.0, title=(_sp.get("title") or "")[:80], over=(fp.get("title") or "")[:80])
                fp = _sp
        _lone = bool((LONE_NAME or CAPTION_TRACK) and fp and _lone_answer(fp, _fpstats.get("ohits")))
        if _lone and LONE_NAME and _credit_base(src)[0] and not _same_words(src.get("credit_title"), fp.get("title")):
            E.tlog("lone_name", 0.0, by="credit", over=(fp.get("title") or "")[:80])
            fp = None                          # the platform's own licensed credit names it below
        if _lone and CAPTION_TRACK and fp:
            _ct = _caption_track(src.get("desc"))
            if _ct and not _same_words(_ct, fp.get("title")):
                E.tlog("caption_track", 0.0, claim=_ct[:120], over=(fp.get("title") or "")[:80])
                fp = None                      # the caption names it below, as on a silent scan
        base_title = base_artist = None
        edit_label = ""
        if fp:
            base_title, base_artist = fp["title"], fp["artist"]
            edit_label = fp["edit_label"]
            res.update(
                base_song=fp["title"], base_artist=fp["artist"],
                shazam=fp.get("url"), art=fp.get("art"),
                edit_label=fp["edit_label"], probes=fp["probes"],
            )
            # WHAT A LATER WINDOW HEARD (crate_engine LATER_WINDOW). A note for the UI,
            # and a seed for the hunt only behind LATER_WINDOW_SEED.
            if fp.get("later_window"):
                res["later_window"] = fp["later_window"]
            if fp.get("second_window"):
                res["second_window"] = True
            if getattr(E, "TEMPO_KEPT", False) and fp.get("pitch_kept"):
                res["pitch_kept"] = True          # CRATE_TEMPO_KEPT: named by a key-kept probe
            # ONE DISSENTING WINDOW IS NOT A SECOND SONG.
            # `multi` is set in _fingerprint_core purely by de-duping the phase-1 scan hits
            # on title, with NO support requirement - one window out of six naming
            # something else is enough to invent a second song, and the earliest window by
            # time becomes the base. That put a phantom second track on The Scientist and
            # on Cheri Cheri Lady, both of which Roham graded "there isn't a second audio
            # clip". `mashup` is the flag that survived tier 2, i.e. the one the audio
            # actually corroborated, and it already gates res["sections"] two lines below.
            # Gate the song list on the same fact so the screen and the evidence agree.
            if fp.get("mashup") and fp.get("multi"):
                res["songs"] = [{"song": h["title"], "artist": h["artist"],
                                 "at": round(h.get("at", 0)), "shazam": h.get("url"),
                                 "art": h.get("art")} for h in fp["songs"]]
            # TWO SONGS, NOT ONE. Carried in phase 1 so the UI can say "A x B" in the
            # fast half - the section hunt in phase 2 only fills in WHICH upload each
            # section came from. `shape` is layered (both songs play at once, so the
            # whole clip is one mashup recording) or sequential (back to back, with a
            # boundary). Nothing here is an answer on its own; verify() still decides.
            if fp.get("mashup"):
                res["mashup"] = fp["mashup"]
                res["sections"] = [dict(s, exact=None, candidates=[]) for s in
                                   (fp.get("sections") or [])]

        named_edit = E.names_an_edit(src.get("credit_title"), src.get("credit_author"))
        # RELIABLE speed only: the counter-speed sweep (Shazam couldn't match
        # straight) or Shazam's frequencyskew (trustworthy within +-5%). We do NOT
        # infer speed by comparing the clip to a random re-pitched re-upload - that
        # faked "slowed" on plain, normal-speed clips.
        sweep_rate = fp.get("rate", 1.0) if fp else 1.0
        skew = fp.get("freqskew") if fp else None
        mdir = None
        speed_label = "as posted" if fp else None
        if fp and sweep_rate != 1.0:
            speed_label = edit_label
            mdir = "slowed" if "slow" in edit_label else ("sped up" if "sped" in edit_label else None)
        elif skew is not None and 0.04 <= abs(skew) <= 0.06:
            # 4-6% only: below 4% is noise (a 2% reading is "as posted", not "sped
            # up 1.02x"); above ~6% frequencyskew aliases and the sweep handles it.
            sp = 1.0 + skew
            mdir = "slowed" if sp < 1 else "sped up"
            speed_label = "%s ~%.2fx" % (mdir, sp)
        res["speed"] = speed_label
        res["edit_certain"] = bool(mdir) or named_edit
        # THE AUDIO IS THE CREDITED TRACK (2026-12-04, Konnor's /p/Dgdy-DmEUGK/). A photo post or
        # carousel has no video: get_source downloads the song Instagram attached, from the
        # music asset that carries the credit ("Welcome To Jamrock - Damian Marley", 212.4 s).
        # Shazam named a sound-system dubplate on the same riddim ("Burn di Ganja - Bullies
        # sound") and read the licensed master as "slowed ~0.88x". Here the credit is not a claim
        # about the audio, it is the audio's own label, so it names the song and the speed is
        # as posted. Only this source sets credit_is_audio; reels and TikTok never reach it.
        if fp and base_title and src.get("credit_is_audio"):
            _at, _aa = _credit_base(src)
            if _at and _title_identity(_at) != _title_identity(base_title):
                res["credit_override"] = {"was": base_title, "now": _at, "why": "asset"}
                E.tlog("credit_asset", 0.0, was=base_title[:80], now=_at[:80])
                base_title, base_artist = _at, _aa
                res["base_song"], res["base_artist"] = _at, _aa
                res["from_credit"] = True
                res["shazam"] = None                    # a link to the dubplate, not this song
                res["art"] = src.get("thumb") or None   # the asset's own cover; links fill a gap
                edit_label, speed_label, mdir = "", "as posted", None
                res["edit_label"], res["speed"] = "", "as posted"
                res["edit_certain"] = named_edit

        # Is the Shazam base trustworthy, or a bogus cover / unverifiable ID? When it's
        # untrustworthy we stop seeding search from its (wrong) name and lean on the
        # credit + comment hints instead (the Where-Have-You-Been / Fade-To-Blue fix).
        shazam_reliable = True
        if fp:
            corpus = [src.get("credit_title")] + hint_texts
            untrust, why = wrong_song.shazam_untrustworthy(
                base_title, base_artist, skew, corpus, None)
            shazam_reliable = not untrust
            if untrust:
                res["shazam_suspect"] = why
            elif LONE_NAME and _lone and not _said(base_title, [src.get("desc")] + hint_texts) and (_lone_answer(fp, _fpstats.get("ohits"), True) or (
                    not src.get("is_original") and src.get("credit_author")
                    and not _same_words(src.get("credit_title"), base_title))):
                res["shazam_suspect"] = res["lone_answer"] = "one Shazam answer, off speed"
                E.tlog("lone_name", 0.0, by="suspect", over=(fp.get("title") or "")[:80])

        # The exact slice the winning probe matched on. The sweep fires short windows
        # across the clip and only one of them answers, so this is a real measurement of
        # where the song was found - the UI highlights it on the waveform.
        if fp and fp.get("offset") is not None:
            _o = float(fp["offset"])
            _s = float(fp.get("span") or 20)
            _end = _o + _s
            if res.get("clip_secs"):
                _end = min(_end, res["clip_secs"])
            res["win"] = [round(_o, 1), round(_end, 1)]

        # SHAZAM NOT KNOWING A SONG IS NOT THE SAME AS THERE BEING NO SONG.
        # Its catalogue is commercial releases; a local rapper's loosie is simply absent
        # from it. When the fingerprint comes back empty but the uploader's own caption
        # names a track, "no_match" is a false negative with the answer sitting in plain
        # text. Take the caption as the claim, mark it unverified, and let the edit hunt
        # go find it - verify() still decides against the real audio, so a wrong caption
        # costs a search, never a wrong crown.
        # THE PLATFORM'S OWN CREDIT COMES FIRST. It outranks every caption guess below:
        # a licensed catalogue attribution is checked against a rights-holder's catalogue,
        # a caption is whatever the uploader typed. Only fills a base the fingerprint
        # didn't already produce - when Shazam answered, the audio beats the label.
        if not base_title:
            _ct, _ca = _credit_base(src)
            if _ct:
                base_title, base_artist = _ct, _ca
                res["base_song"], res["base_artist"] = _ct, _ca
                res["from_credit"] = True
                res["speed"] = None          # nothing measured the speed yet
        else:
            # ...AND IT IS NOT SILENTLY OVERWRITTEN WHEN THE FINGERPRINT ANSWERS EITHER.
            # "When Shazam answered, the audio beats the label" is right about WHICH SONG
            # and wrong about WHICH RELEASE: Shazam matched a real catalogue row for a
            # DIFFERENT version of the same track ("HARDSTYLE ULTRA SLOWED") while the
            # platform was handing over the licensed title of the sound the clip actually
            # plays ("HARDSTYLE SLOWED", sound_match_core 1.0). Only the qualifier moves
            # and only when the identity already agrees - see _credit_qualifier.
            _cq = _credit_qualifier(src, base_title)
            if _cq:
                res["credit_override"] = {"was": base_title, "now": _cq}
                base_title = _cq
                res["base_song"] = _cq
        # THE CREDIT IS A TEMPO COPY, SO THE SWEEP'S LABEL IS RELATIVE TO THE COPY. Keep the
        # credit, say only the direction that survives composing the two ("as posted" on a
        # "(Slowed)" copy is slowed), and let phase 2 put a number on it against the
        # original. The sweep's own reading stays on the payload as speed_vs_credit. See
        # _reupload_base. Inert on any title without a tempo word; ctx["mdir"] is left
        # alone because it seeds find_edit's queries.
        reup = (_reupload_base(base_title) if (REUPLOAD_BASE and fp and base_title)
                else None)
        if reup:
            reup["expect"] = _reup_expect(reup["dir"], speed_label, mdir)
            reup["artist"], reup["via"] = _reup_artist_evidence(reup, base_artist, hint_texts)
            res["reupload"] = {"title": reup["title"], "tag": reup["tag"],
                               "artist": reup["artist"], "via": reup["via"],
                               "speed_vs_credit": speed_label}
            if REUPLOAD_LABEL != "credit":
                res["speed"] = reup["expect"]
        _lib_join()
        if _corr_named is None and not fp and not base_title and (_corr or {}).get("lib"):
            # CRATE_KNOWN_LIB: Shazam knows nothing here and the clip's own print is an upload we know
            _ls, _la = _corr_song(_corr)
            _corr_named = {"song": _ls, "artist": _la} if _ls else None
        if CORR_NOHIT and _corr_named is None and _corr is not None and not _corr.get("lib") and not fp and not base_title:
            _corr_named = _corr_rescue(_corr, src, key)     # Shazam answered and knows nothing: the owners' answer, checked on the clip
        if _corr_named is not None and not fp and not base_title:
            # CRATE_CORR_RESCUE: Shazam refused, the owners' correction verified on the clip
            base_title, base_artist = _corr_named["song"], _corr_named["artist"]
            res["base_song"], res["base_artist"] = base_title, base_artist
            # its own key: "from_correction" means the hunt crowned the correction, which
            # this does not promise (the cache and the page read that key)
            res["named_by_correction"] = True
            res["speed"] = None
        _claim_from = hint_texts
        # THE HASHTAGS CAN NAME THE SONG WHEN NOTHING ELSE DOES (2026-09-25, Konnor's Messi
        # edits ZSbLB6ptR / ZSbLBcfGV). Shazam missed 18 probes at every rate, the only
        # comment was chatter ("You added an extra 1 by accident") which became a lyric seed,
        # and the app said "No song here" while the caption carried #russmillions #gunlean.
        # caption_song accepts only a catalogue row whose artist AND title each equal a
        # different tag, so "#messi" (an artist called Messi) or "#lionelmessi" (four of
        # Deezer's top five are songs titled Lionel Messi) can never fire alone. Replayed on the 40 saved clips that carry
        # hashtags: fires on those two clips only, Russ Millions - Gun Lean on both. It lands
        # as a caption claim, the standing an uploader's "SONG: Artist - Title" line already
        # has, so verify() still decides every crown on the real audio. A hint that already
        # names an artist keeps priority: that is a declaration, this is an inference.
        if (not fp and not base_title
                and not (_claim_from and _parse_named_song(_claim_from[0])[0])):
            _t = time.time()
            _cs = None
            try:
                # NAMING.md: a throttled scan reaches this seconds early, before the creator
                # thread (the TikTok caption) has landed: give it up to 6 s instead of 1 s
                # (droplet 11:51 UTC: Gun Lean's hashtags missed at 5.6 s, busy)
                _cs = _caption_song(src, _cr, budget=(6.0 if res.get("shazam_partial") else 1.0))
            except Exception:
                _cs = None
            E.tlog("caption_song", time.time() - _t, hit=bool(_cs),
                   song=(_cs or {}).get("title"), artist=(_cs or {}).get("artist"))
            if _cs:
                base_title, base_artist = _cs["title"], _cs["artist"]
                res["base_song"], res["base_artist"] = _cs["title"], _cs["artist"]
                res["from_caption"] = True       # named by the uploader, not fingerprinted
                res["unverified_base"] = True
                res["caption_song"] = {"artist": _cs["artist"], "title": _cs["title"],
                                       "tags": _cs.get("tags"), "via": _cs.get("via")}
                res["speed"] = None
        if CAPTION_TRACK and not fp and not base_title and not (_claim_from and _parse_named_song(_claim_from[0])[0]):
            _ct = _caption_track(src.get("desc"))
            if _ct:
                E.tlog("caption_track", 0.0, claim=_ct[:120])
                _claim_from = [_ct]
        if not fp and not base_title and not _claim_from:
            # LAST RESORT: the bare caption. `comment_song_hints` deliberately refuses a
            # plain phrase like "tap out freestyle" - it has no "song is X", no
            # "Artist - Title", no Title Case - and that caution is right when Shazam has
            # already answered, because a loose caption would only add noise. But when the
            # fingerprint found NOTHING, a phrase the uploader wrote is the only lead in
            # the building, and verify() still has to clear CORE_KEEP on real audio, so a
            # wrong guess costs one search and never a wrong crown. Measured case: a reel
            # captioned "tap out freestyle @killingfrancis" returned "No song here" while
            # naming itself in plain text.
            _cap = re.sub(r'[@#]\S+', ' ', (src.get("desc") or ""))
            _cap = re.sub(r'\s{2,}', ' ', _cap).strip(' -–—.,|\n')
            _cap = _cap.split("\n")[0].strip()
            if 3 <= len(_cap) <= 60 and re.search(r'[A-Za-z]{3}', _cap):
                _claim_from = [_cap]
                res["caption_guess"] = _cap
        if not fp and not base_title and _claim_from:
            c_artist, c_title = _parse_named_song(_claim_from[0])
            if c_title:
                base_title, base_artist = c_title, c_artist
                # A CAPTION WITH NO ARTIST IS A LYRIC, NOT A SONG NAME. Measured over the
                # 85-clip corpus: every no-artist caption base was on-screen video text,
                # not a title - "ur LYING" on a #cooking reel, "They do this everytime",
                # "You'll be that! (bat emoji)", "Herbi (it's such a good app!)". Showing
                # those as the song is simply wrong, and one of them ("ur LYING") went on
                # to crown Linkin Park with total confidence.
                #
                # It still makes a fine SEARCH seed - those phrases are usually lyrics, and
                # lyric search is how "y u gotta be like that" and "About You" were found.
                # So the claim stays in `base_title` for build_queries and out of the answer
                # the user reads. A caption that names an artist ("Luh Germ - Bin Laden P")
                # is a real declaration and keeps its old standing.
                if c_artist:
                    res["base_song"] = c_title
                    res["base_artist"] = c_artist
                    res["from_caption"] = True      # named by the uploader, not fingerprinted
                    res["unverified_base"] = True
                else:
                    res["lyric_guess"] = c_title    # search seed only, never the answer
                res["speed"] = None
        if res.get("shazam_partial") and not fp and not res.get("base_song"):
            # NAMING.md, last tier before "busy": a comment or caption hint the Apple/Deezer
            # catalogue confirms with title AND artist agreeing (hint_confirm, links.py's own
            # rule). Only here: with Shazam answering, a hint only ever adds weight.
            _hc = _confirmed_hint_name(hint_texts)
            E.tlog("name_fallback_hint", 0.0, url=key, hit=bool(_hc),
                   title=(_hc or {}).get("title", "")[:80])
            if _hc:
                base_title, base_artist = _hc["title"], _hc["artist"]
                res["base_song"], res["base_artist"] = _hc["title"], _hc["artist"]
                res["from_comments"] = True     # named by the comments, catalogue-checked
                res["unverified_base"] = True
                res["speed"] = None
        if res.get("shazam_partial") and not res.get("base_song"):
            # nothing we hold names it: the honest answer is still "busy, try again", never
            # "No match" (Shazam never heard all of the clip)
            _cleanup(src.get("tmp"))
            return _busy_result(key, "shazam", t0, res["shazam_partial"]["why"]), None

        # REAL DESTINATIONS FOR THE BASE TRACK. Naming a song without a link to it is only
        # half an answer - and offering the official, licensed destination alongside the
        # unofficial edit upload is also the "simple measure" that contributory-liability
        # doctrine turns on (see review/caselaw-corrections.md). Runs on the phase-1
        # budget: two keyless APIs in parallel behind a 6s cap, and a failure is silent
        # because a missing link must never cost the user their answer.
        # (see _name_rendition: the links follow the name on screen, not the search seed)
        _named = _name_rendition(res, fp)
        if _named:
            E.tlog("rendition_named", 0.0, title=res["base_song"], of=base_title,
                   speed=res["speed"])
        if base_title:
            try:
                _la = ((res["base_song"], res["base_artist"]) if _named
                       else (base_title, base_artist))
                _lf = (_lk_early.get("fut") if (LINKS_EARLY and _lk_early.get("key") == _la)
                       else None)
                if _lf is not None:
                    # FAST-NAME 11: the same call on the same key, started at the name.
                    # official_links bounds itself (TIMEOUT + 1), so this wait is too.
                    _lw0 = time.time()
                    _lk = _lf.result(timeout=L.TIMEOUT + 2)
                    E.tlog("official_links_early", time.time() - _lw0)
                else:
                    if LINKS_EARLY and _lk_early.get("key"):
                        E.tlog("official_links_rekey", 0.0)
                    _lk = L.official_links(*_la)
                if _lk.get("links"):
                    res["links"] = _lk["links"]
                if _lk.get("preview"):
                    res["preview_url"] = _lk["preview"]     # 30s official clip
                if _lk.get("art") and not res.get("art"):
                    res["art"] = _lk["art"]
            except Exception:
                pass

        # ---- phase 1 ends here: the song is named, hand it straight to the user ----
        # "found" MUST MEAN THE USER GETS SOMETHING. base_title is an internal search seed
        # and is deliberately set without res["base_song"] when the only lead was a bare
        # caption phrase with no artist - that is a lyric to search, not an answer to show.
        # Calling that "found" rendered a completely blank card: Roham hit it on
        # @at.http/7671401975044476174, a card with a title bar reading "No match" and
        # nothing underneath. Classify on what is actually displayable.
        res["result"] = "found" if res.get("base_song") else "no_match"
        res["exact"] = None
        res["candidates"] = []
        res["decisive"] = False
        res["secs"] = round(time.time() - t0, 1)
        E.tlog("phase1_done", time.time() - t0)
        _nm = (_PROG.get(key) or {}).get("named")
        if _nm:
            # The early name must equal what /base answers. Logged on every scan so the
            # gate can fail on a single mismatch before this ships.
            E.tlog("early_name_check", 0.0, same=(_nm["title"] == (base_title or "")),
                   early=_nm["title"][:80], final=(base_title or "")[:80], t_early=_nm["t"])
            if (NAME_AT_DECIDE or E.FN_EARLY_POSTED_WINS or E.FN_SPEC_CORROB
                    or EARLY_NAME_WAIT_XCHECK):
                # FAST-NAME: the published name against what /base shows. A decided name
                # must match on title AND artist (it is built to); an early name is the
                # raw first hit, so a credit-qualifier or rendition rename is expected.
                E.tlog("name_fp_check", 0.0, via=_nm.get("via") or "early",
                       same=(_nm["title"] == (res.get("base_song") or "")
                             and _nm["artist"] == (res.get("base_artist") or "")),
                       same_title=(_nm["title"] == (res.get("base_song") or "")),
                       pub=_nm["title"][:80], pub_artist=(_nm["artist"] or "")[:60],
                       base=(res.get("base_song") or "")[:80],
                       base_artist=(res.get("base_artist") or "")[:60],
                       pub_speed=_nm.get("speed"), base_speed=res.get("speed"),
                       t_pub=_nm["t"])
        worth = bool((_edit_worthy(src, fp) or res.get("from_caption"))
                     and (base_title or E._is_named_credit(src.get("credit_title"))))
        if _corr is not None and not worth and (
                base_title or E._is_named_credit(src.get("credit_title"))):
            worth = True        # CORRECTIONS: the fix is verified in the hunt, so hunt
        if (worth and _corr is None and src.get("credit_is_audio")
                and E._is_named_credit(src.get("credit_title"))):
            # PHOTO POST = THE ATTACHED TRACK (2026-12-05). With no video the audio IS the licensed
            # asset Instagram attached, so the exact version is that track as posted and there is
            # nothing to hunt. The hunt crowned "MEH Instrumental Bass Boosted - TIKTOK MEME" (fp
            # 0.657, head 20 s = the beat intro) on /p/Dgd2RDBvXTd/, whose asset Shazam matched as
            # Playboi Carti "@ MEH" at rate 1.0 in 5 windows from 30 s to 162 s (the whole track).
            worth = False
            E.tlog("credit_asset_final", 0.0, url=key, title=(src.get("credit_title") or "")[:80])
        res["edits_pending"] = worth
        # ctx always carries src so the caller can free its temp audio, even when
        # there's no hunt to run.
        ctx = {"src": src, "fp": fp, "base_title": base_title, "base_artist": base_artist,
               "edit_label": edit_label, "mdir": mdir, "hint_texts": hint_texts,
               "shazam_reliable": shazam_reliable, "t0": t0, "key": key, "url": url,
               "res": res, "worth": worth, "comment_links": comment_links,
               "reupload": reup}
        ctx["correction"] = _corr          # CORRECTIONS 2026-09-29 (None almost always)
        ctx["forced"] = _forced            # ?nocache=1: _hold_best shows the fresh hunt
        # SPEED FIX 1: what this /base answered, so a replay can answer the same way
        ctx["base_view"] = {k: v for k, v in res.items() if k not in ("peaks", "wave")}
        ctx["probe_hits"] = list(_fpstats.get("ohits") or [])   # SPEED FIX 2: fastorig's input
        if worth and FAST_ORIGINAL != "off":
            # SPEED FIX 2: when only the studio-recording check can decide, start it now, so it
            # runs while /base answers and the page asks for the hunt (it is ready, or nearly,
            # by the time phase 2 needs it; a full hunt never waits on it)
            try:
                _oi = _orig_inputs(ctx)
                if FO.needs_ref(_oi) or (FAST_ORIGINAL == "measure" and not FO.vetoes(_oi)):
                    if _oref_early.get("key") == (base_title, base_artist, src.get("audio")):
                        ctx["oref_fut"] = _oref_early["fut"]    # already running since the name
                        ctx["oref_early"] = True
                    else:
                        _oref_log_unread(_oref_early.get("fut"), key, "other_song")
                        _ox = ThreadPoolExecutor(max_workers=1)
                        ctx["oref_fut"] = _ox.submit(_orig_ref, src, res.get("preview_url"),
                                                     base_title, base_artist)
                        _ox.shutdown(wait=False)
                else:
                    _oref_log_unread(_oref_early.get("fut"), key,
                                     "vetoed " + ",".join(str(v) for v in FO.vetoes(_oi)[:6]))
            except Exception:
                pass
        if getattr(E, "SEEK_MOFF", False):
            # CRATE_SEEK_MOFF: where the clip sits in each song Shazam placed it in, from the
            # probes' own track offsets (plain numbers; the hunt reads it, nothing else does)
            try:
                # CRATE_OWN_READ: a name from the credit or the caption gets the whole-upload reads as well (it had
                # none: every rip of HEAVEN was judged on its first 20 s)
                _sfp = fp or ({"title": base_title, "artist": base_artist or "", "rate": 1.0}
                              if E.OWN_READ and base_title and base_artist else fp)
                ctx["seek_plan"] = E.seek_plan(_sfp, _fpstats.get("seek_hits"), _fpstats.get("ohits"))
            except Exception:
                ctx["seek_plan"] = None
            if ctx["seek_plan"]:
                E.tlog("seek_plan", 0.0, entries=[
                    ((e.get("title") or "")[:40], e["m0"], e["s"], e["n"])
                    for e in ctx["seek_plan"]["entries"]],
                    cut=[(t or "")[:40] for t in ctx["seek_plan"].get("cut") or []],
                    slide=(ctx["seek_plan"].get("slide") or {}).get("title"))
        # Joined last so it never delays the fingerprint. By now it has had the whole
        # Shazam sweep to finish in, so the budget is a backstop, not a wait.
        #
        # EXCEPT THAT IT WAS A WAIT, and it lands on the one number that compares to
        # Shazam: this is the last thing phase 1 does, after res is finished, and the UI
        # calls /base. Measured blocked time between the phase1_done tlog and the next
        # stage: 0.00, 0.00, 0.01, 1.21, 1.36, 6.29s - median 0.61s, mean 1.5s, worst
        # 6.29s. The block is purely additive (see the module header: it writes metadata
        # and touches nothing that ranks or crowns), so when there IS a phase 2 it gets a
        # courtesy budget here and the /edits payload carries it instead. When there is
        # no phase 2 nothing else will ever collect it, so it keeps the full budget.
        _creator_attach(res, _cr, budget=(0.2 if worth else 5.0))
        if worth and not res.get("creator"):
            ctx["creator_h"] = _cr       # phase 2 collects it, for free, 19s from now
        if _shift > 0.0:
            # phase 2 reads the creator lookup and tikwm's late sound credit with ZERO
            # wait at its start; the serial engine reached that start this much later
            ctx["early_until"] = time.time() + _shift
        return res, ctx
    finally:
        loop.close()
        _fp_done_ev.set()
        if _hints_ex is not None:
            _hints_ex.shutdown(wait=False)


# Section-hunt budget. A section hunt is a real search, so it is capped harder than the
# whole-clip one (max_dl 14) and never runs on a single-song clip.
SECTION_MAX_DL = 8
# Let a `later_window` title (crate_engine LATER_WINDOW) seed the version hunt. OFF by
# default: it changes build_queries' hint slots and therefore the candidate pool, which
# is a ranking change that needs the five-clip gate before it ships. With it off the
# later window is evidence on the screen and nothing else.
LATER_WINDOW_SEED = os.environ.get("CRATE_LATER_WINDOW_SEED", "0").strip() == "1"
# speed3: HEAD-check candidate links as they verify, not after the hunt (see _phase2).
# SPEEDMAX ship 2026-09-30: default ON (speedmax/PROVE.md run 3, 49 pairs, no crown lost).
SPEED_DEADLINK_EARLY = E._speed_flag("CRATE_DEADLINK_EARLY", True)
# SPEEDMAX 2026-09-29 (DESIGN-2 A): the @handle lookups run WHILE the fast path searches,
# instead of before find_edit starts. find_edit joins them right after its own search and
# appends the rows in the serial loop's order and dedup.
# SPEEDMAX ship 2026-09-30: default ON (speedmax/PROVE.md run 3).
SPEED_HANDLES_OVERLAP = E._speed_flag("CRATE_HANDLES_OVERLAP", True)
SECTION_MIN_SECS = 5.0   # below this there isn't enough audio to verify anything against


def _cands_of(edit, n=6):
    """The verified candidates of a find_edit result, in the shape the UI already eats."""
    out = []
    for c in [c for c in edit.get("ranked", []) if c.get("editmatch") and not c.get("dedup_back")][:n]:
        # Same unverified-claim note as the whole-clip rows. A per-section answer is
        # still an answer, so a section crown must not be the one place a "reverb" or
        # "bass boosted" title gets to stand unqualified.
        _claim, _kinds = _unverified_claims(
            c.get("title"), c.get("uploader"),
            bass_delta=c.get("bass_delta"),
            bass_confirmed=((c.get("bass_delta") or 0.0) <= -E.BASS_STRIP_GAP
                            and (c.get("slope_delta") or 0.0) <= -SLOPE_BOOST_GAP))
        out.append({"title": c.get("title", ""), "uploader": c.get("uploader", ""),
                    "source": c.get("source", ""), "url": c.get("url", ""),
                    "score": round(c.get("final", c.get("score", 0)), 3),
                    "plays": c.get("plays", 0),
                    "bass": round(c.get("bass_delta", 0.0), 1),
                    "claim": _claim or None, "claimkind": _kinds or None})
    return out


def _hunt_sections(loop, ctx, whole_exact, whole_cands):
    """Hunt EACH section against its OWN audio.

    This is the thing that cracked the Kesha "Blow" clip: whole-clip verification had
    failed outright, and searching the FIRST SECTION alone returned the real hoodtrap
    flip at core 1.000. On a two-song clip a whole-clip verify is comparing against
    audio that is half a different record, so a genuine match for one half scores like a
    near-miss and gets dropped at CORE_KEEP. Cutting the section out removes the
    interference.

    Still a nudge, never a bypass - each section's candidates go through the SAME
    find_edit -> verify() path, and only c["editmatch"] candidates are surfaced."""
    src, fp = ctx["src"], ctx["fp"]
    rows, tmp = [], tempfile.mkdtemp()
    try:
        for s in (fp.get("sections") or []):
            row = dict(s, exact=None, candidates=[])
            if s.get("layered"):
                # Layered means both songs play at once for the whole clip, so the clip
                # IS one continuous mashup recording and the section's own audio is the
                # whole clip - already hunted above, with the paired "A x B mashup"
                # query. Cutting it up would only destroy evidence and pay twice.
                row.update(exact=whole_exact, candidates=whole_cands,
                           hunted="whole clip (layered - one recording)")
                rows.append(row); continue
            a = float(s.get("start") or 0.0)
            b = float(s.get("end") or 0.0)
            if b - a < SECTION_MIN_SECS:
                row["hunted"] = "skipped (%.1fs of audio)" % (b - a)
                rows.append(row); continue
            t = time.time()
            wav = os.path.join(tmp, "sec_%.2f.wav" % a)
            try:
                E.cut(src["audio"], wav, a, 1.0, span=b - a)
                e = loop.run_until_complete(E.find_edit(
                    wav, src.get("credit_title"), src.get("credit_author"),
                    s.get("song"), s.get("artist"), ctx["edit_label"],
                    known_dir=ctx["mdir"], handle=src.get("handle"),
                    max_dl=SECTION_MAX_DL, hints=[s.get("song")] if s.get("song") else None,
                    shazam_reliable=ctx["shazam_reliable"]))
            except Exception as ex:
                row["hunted"] = "failed (%s)" % type(ex).__name__
                rows.append(row); continue
            cands = _cands_of(e)
            row.update(candidates=cands, exact=(cands[0] if cands else None),
                       decisive=bool(e.get("decisive")),
                       hunted="own audio %.1f-%.1fs" % (a, b),
                       secs=round(time.time() - t, 1))
            _cleanup(e.get("tmp"))
            rows.append(row)
    finally:
        _cleanup(tmp)
    return rows


# ---- LYRIC LANE: WHAT THE WORDS SAY, WHEN THE FINGERPRINT HEARD TWO THINGS -------------
# Clip 36 (vt.tiktok.com/ZSq3RMRFh). Roham: "this should be nonstop (if you listened to
# the lyrics x winning song)". Drake's "Nonstop" vocals over Lord Wyse's "Winning" beat.
# Shazam only ever names the beat (windows: Winning x3, Orange Soda x2, Monaco x1): a
# vocal over someone else's instrumental has no fingerprint of its own, and nothing else
# names it (48 of its 73 comments read, empty caption, a sound page of one video).
#
# So read the words. whisper.cpp is already on this Mac (brew whisper-cpp, base.en model in
# ~/.cache/whisper): 0.3-0.6s for the 13s clip, identical output run to run on the same
# file. Two flags are load-bearing, measured on clip 36's own get_source audio: without
# "-nt" base.en returns "[MUSIC]" for the whole clip, and without "-sns" so does "-nt".
# large-v3-turbo hears only "Monaco". TikTok served two different encodes of this clip
# (md5 e392.. and 7106..) and whisper misreads different lines on each, so the lane asks
# only the lines whisper is sure of (mean token p >= LYRIC_MIN_P: the lines Genius matched
# sat at 0.61-0.94, misheard ones at 0.21-0.51) and asks Genius, through the /search
# breaker and budget.
#
# Songs that QUOTE a verse come back from Genius too (a freestyle, a parody, a cover), so
# one window proves nothing. A song is named only when two separate windows, with
# different words, both return it; most windows wins and a tie goes to Genius's order.
# Measured: both encodes -> Drake - Nonstop (runs of 9-11 and 6 words), 3 Genius calls;
# 12 other clips (gated or not) -> nothing named.
#
# DISPLAY ONLY. Runs on its own thread beside the hunt, is joined after every crown
# decision, and only APPENDS a section with role "vocals". It never seeds a query, never
# scores, never renames the base. Gated on the fingerprint having heard two titles
# (fp mashup / mashup_rejected, i.e. mashup tier 2 ran): 6 of the 43 last-batch clips,
# and none of the four regression-gate clips in any logged run.
LYRIC_LANE = os.environ.get("CRATE_LYRIC_LANE", "1").strip() == "1"
_LN_MODE = os.environ.get("CRATE_LYRIC_NOCROWN", "after").strip().lower()
LYRIC_NOCROWN = _LN_MODE in ("1", "after")   # graded #36, gated 2026-09-30 in "after" mode (graded/SHIP.md)
# "after" (graded BUILD v2): also when an upload WAS crowned, if the lane never started. #36 is
# crowned now (the Winning correction, verified 2026-09-30) and "1" only runs with no crown.
LYRIC_AFTER = _LN_MODE == "after"
# CRATE_SOUNDPAGE_GRACE's page join (engine flag, graded BUILD 2026-09-30): seconds after the page
# thread started that phase 1 may wait for it when the thread is still out at the normal wall.
SOUNDPAGE_GRACE_JOIN = float(os.environ.get("CRATE_SOUNDPAGE_GRACE_JOIN", 10.5))
WHISPER_BIN = os.environ.get("CRATE_WHISPER_BIN", "/opt/homebrew/bin/whisper-cli")
WHISPER_MODEL = os.environ.get("CRATE_WHISPER_MODEL",
                               os.path.expanduser("~/.cache/whisper/ggml-base.en.bin"))
LYRIC_SECS = 30          # transcribe at most this much of the clip
LYRIC_MIN_P = 0.5        # whisper's mean token probability for a line worth asking
LYRIC_MAX_Q = 3          # Genius lyric searches per clip, from the optional budget
LYRIC_MIN_RUN = 5        # consecutive words a window must share with Genius's excerpt
LYRIC_VOTES = 2          # separate windows that must name the same song
LYRIC_JOIN = 6.0         # most the finished hunt ever waits on this lane
# CRATE_LYRIC_NOWAIT (wave 2, 2026-12-13): live 12-07..12-13 the lane attached a vocal 0 times in
# 204 runs (178 of them the no-crown "after" lane), while the join held the end of the hunt up to
# LYRIC_JOIN. With this on, the "after" lane is not started, and a mashup lane started with the
# hunt is read only if it has already finished (no wait). The early transcript still runs: it
# fills E.whisper_segs' memo, which the target lane reads.
LYRIC_NOWAIT = os.environ.get("CRATE_LYRIC_NOWAIT", "1").strip().lower() not in ("0", "false", "off", "no")
# LYRIC STT EARLY (speed 2026-12-09, ~/crate-speedlab). In "after" mode the no-crown lane runs on
# nearly every hunt (live tlog 2026-12-03..09: lyric_nocrown on 84 of 95 hunts), and it used to
# START after every crown decision, so the whole whisper pass sat on the end of the scan: live
# lyric_lane wait median 3.38 s, p90 6.00 s (the LYRIC_JOIN cap), stt median 3.3 s on the 4-vCPU
# box (0.3-0.6 s on the Mac, which is why no lab saw it). The transcript depends only on the clip
# audio, so it now starts with the hunt (on Linux at a lower CPU priority, like the recall lane's
# jobs, so it takes what the hunt leaves idle) and the lane at the end reads it. Same audio, same
# whisper command, same lines: the Genius vote and everything after it are unchanged.
LYRIC_STT_EARLY = os.environ.get("CRATE_LYRIC_STT_EARLY", "1").strip() != "0"
LYRIC_STT_NICE = 10


def _lyric_join(fut):
    """The lyric lane's answer at the end of the hunt: waits up to LYRIC_JOIN, or not at all
    under CRATE_LYRIC_NOWAIT (an unfinished lane reads {"none": "not ready"})."""
    try:
        return fut.result(timeout=(0.0 if LYRIC_NOWAIT else LYRIC_JOIN))
    except Exception as ex:
        if LYRIC_NOWAIT and not fut.done():
            return {"none": "not ready"}
        return {"none": type(ex).__name__}


def _lyric_stt_early(audio):
    """-> (lines, stt seconds): _lyric_transcript on its own thread, started with the hunt."""
    if sys.platform.startswith("linux") and LYRIC_STT_NICE > 0:
        try:                     # per thread on Linux; whisper and ffmpeg inherit it
            tid = threading.get_native_id()
            os.setpriority(os.PRIO_PROCESS, tid,
                           min(19, os.getpriority(os.PRIO_PROCESS, tid) + LYRIC_STT_NICE))
        except Exception:
            pass
    t = time.time()
    lines = _lyric_transcript(audio)
    return lines, round(time.time() - t, 2)
_LYRIC_STOP = {"the", "and", "you", "that", "this", "with", "for", "are", "but", "its",
               "was", "she", "her", "him", "his", "they", "them", "what", "dont", "yea",
               "yeah", "have", "from", "all"}
# Genius also hosts TV scripts and its own translations; those are not songs.
_LYRIC_NOT_MUSIC = re.compile(r"^genius\b|\((?:tv|film|movie|podcast)\)", re.I)


def _lyric_lane_on(fp):
    return bool(LYRIC_LANE and fp and (fp.get("mashup") or fp.get("mashup_rejected"))
                and os.path.exists(WHISPER_BIN) and os.path.exists(WHISPER_MODEL))


def _lyric_transcript(audio):
    """-> [(line, confidence)] for the clip's first LYRIC_SECS: whisper's lines (it marks
    sung lines with a note sign) with the mean probability of their tokens, or []."""
    import shutil, subprocess
    # CRATE_TARGET_LANE already transcribed this clip with the same binary, model and flags
    # (E.whisper_segs): reuse its segments instead of a second whisper run
    segs = None
    if (getattr(E, "TARGET_LANE", False) and getattr(E, "TARGET_LYRIC", False)
            and E._TGT_WHISPER_BIN == WHISPER_BIN and E._tgt_whisper_model() == WHISPER_MODEL):
        try:
            segs = E.whisper_segs(audio, LYRIC_SECS)
        except Exception:
            segs = None
    if segs is None:
        tmp = tempfile.mkdtemp()
        try:
            wav = os.path.join(tmp, "stt.wav")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-t", str(LYRIC_SECS),
                            "-i", audio, "-ac", "1", "-ar", "16000", wav],
                           check=True, timeout=20)
            subprocess.run([WHISPER_BIN, "-m", WHISPER_MODEL, "-f", wav, "-nt", "-sns", "-np",
                            "-t", str(getattr(E, "STT_THREADS", 2)), "-ojf", "-of", os.path.join(tmp, "stt")],
                           capture_output=True, timeout=30)
            with open(os.path.join(tmp, "stt.json"), "rb") as f:
                segs = json.loads(f.read().decode("utf-8", "replace")).get("transcription") or []
        finally:
            # Transient, like every other copy. Not _cleanup(): that also empties the speed
            # decode cache, which the hunt running beside this thread is still using.
            shutil.rmtree(tmp, ignore_errors=True)
    out = []
    for seg in segs:
        cur, ps = "", []
        for tk in (seg.get("tokens") or []) + [{"text": u"\u266a"}]:
            t = tk.get("text") or ""
            if t.startswith("[_") or t.startswith("<|"):
                continue                 # whisper's own control tokens
            if re.search(u"[\u266a\u266b\n]", t):
                ln = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", cur).strip(" -.,!?")
                if _s_toks(ln) and ps:
                    out.append((ln, sum(ps) / len(ps)))
                cur, ps = "", []
                continue
            cur += t
            ps.append(float(tk.get("p") or 0.0))
    return out


def _lyric_windows(lines):
    """The Genius queries, best-heard first, from lines at LYRIC_MIN_P or better. A short
    confident line takes the confident line after it ("Give me my respect" + "I just took
    it left"): four words alone match half of Genius. Windows never share a line."""
    wins, cur = [], []
    for ln, p in lines + [("", 0.0)]:
        if cur and (p < LYRIC_MIN_P or len(_s_toks(" ".join(x for x, _ in cur))) >= 6):
            wins.append(cur)
            cur = []
        if p >= LYRIC_MIN_P:
            cur.append((ln, p))
    wins = [(" ".join(x for x, _ in w)[:200], sum(q for _, q in w) / len(w)) for w in wins]
    return [w for w, _ in sorted(wins, key=lambda w: -w[1])
            if len(_s_toks(w)) >= LYRIC_MIN_RUN]


def _lyric_run(a, b):
    """Longest run of consecutive tokens shared by token lists a and b."""
    best, cur = [], {}
    for i in range(len(a)):
        nxt = {}
        for j in range(len(b)):
            if a[i] == b[j]:
                nxt[j] = cur.get(j - 1, 0) + 1
                if nxt[j] > len(best):
                    best = a[i - nxt[j] + 1:i + 1]
        cur = nxt
    return best


def _lyric_same(a, b):
    """Two song-title cores name the same song ("nonstop" / "nonstop freestyle")."""
    return bool(a and b and (" %s " % a in " %s " % b or " %s " % b in " %s " % a))


def _lyric_cands(win, hits):
    """Every song one window could be: [(rank, hit, run)] for the Genius hits sharing
    LYRIC_MIN_RUN+ consecutive words with the window, 3 of them real words."""
    q = _s_toks(win)
    out = []
    for i, h in enumerate(hits or []):
        if _LYRIC_NOT_MUSIC.search(h.get("artist") or ""):
            continue
        r = max([_lyric_run(q, _s_toks(f)) for f in (h.get("frags") or [])] +
                [_lyric_run(q, _s_toks(h.get("highlight")))], key=len)
        if len(r) >= LYRIC_MIN_RUN and len([w for w in r if len(w) >= 3
                                            and w not in _LYRIC_STOP]) >= 3:
            out.append((i + 1, h, r))
    return out


def _lyric_vocals(audio, known, stt_fut=None):
    """-> {"song", "artist", "heard", ...} for a song the clip's WORDS name that is not
    one of `known` (the titles already on screen), or {"none": why}.

    A song counts a window when Genius returns it with a shared run (_lyric_cands). It is
    named only when LYRIC_VOTES windows, with different words, each return it; most
    windows wins, then the lowest summed Genius rank. On clip 36 a freestyle (Jag Gatz)
    and a parody (blaccmass "NonSense") carry the same Nonstop lines, and Genius ranked
    both below Drake in every window measured.

    Votes are kept per SONG (Genius artist + title), never per title family. Review
    2026-09-25: grouping by shared title words let two different songs pool one vote each
    ("You" + "Thinking of You" reached two windows between them) and then named whichever
    member ranked best in ANY window, so a lookalike ("Doodseskader - Nonstop", "Matt 06 -
    Nonstop Want", both in every clip-36 window at #2/#3) would take the row the moment it
    outranked Drake once. And if ANY song two windows agree on is already on screen, the
    words are that song: a quote that outranks it (a freestyle over the same verse) must
    not become a second row."""
    if stt_fut is not None:           # LYRIC STT EARLY: started with the hunt (same lines)
        _lines, stt = stt_fut.result()  # the caller's LYRIC_JOIN cap bounds this wait
        wins = _lyric_windows(_lines)[:LYRIC_MAX_Q]
    else:
        t = time.time()
        wins = _lyric_windows(_lyric_transcript(audio))[:LYRIC_MAX_Q]
        stt = round(time.time() - t, 2)
    if len(wins) < LYRIC_VOTES:
        return {"none": "no words heard" if not wins else "one window only", "stt": stt}
    if not _s_genius_budget(len(wins)):
        return {"none": "Genius budget", "stt": stt}
    known = [k for k in (_s_core(x) for x in known if x) if k]
    songs, asked = {}, 0      # (artist key, title core) -> [best (rank, hit), {window: (rank, run)}]
    for wi, win in enumerate(wins):
        asked += 1
        try:
            cands = _lyric_cands(win, _s_genius("lyric", win, 10))
        except Exception:
            continue
        for rank, h, run in cands:
            sk = (_s_akey(h.get("artist")), _s_core(h.get("title")))
            if not sk[1]:
                continue
            sg = songs.setdefault(sk, [(rank, h), {}])
            if rank < sg[0][0]:
                sg[0] = (rank, h)
            if wi in sg[1] or any(_lyric_same(" ".join(run), " ".join(r))
                                  for r_, r in sg[1].values()):
                continue                # one window, or a repeated chorus line: one vote
            sg[1][wi] = (rank, run)
        n = sorted([len(g[1]) for g in songs.values()], reverse=True) + [0, 0]
        if n[0] >= LYRIC_VOTES and n[1] + len(wins) - asked < n[0]:
            break                        # nothing left to ask could tie it
    def _key(g):
        return -len(g[1]), sum(r for r, _ in g[1].values())
    ranked = sorted([g for g in songs.values() if len(g[1]) >= LYRIC_VOTES], key=_key)
    if not ranked:
        return {"none": "no song in two windows", "stt": stt, "asked": asked,
                "seen": [(g[0][1].get("artist"), g[0][1].get("title"), len(g[1]))
                         for g in songs.values()][:6]}
    same = next((g for g in ranked if any(_lyric_same(_s_core(g[0][1].get("title")), k)
                                          for k in known)), None)
    if same is not None:
        return {"none": "the words are the song already named", "stt": stt, "asked": asked,
                "song": None, "same_as": same[0][1].get("title")}
    if len(ranked) > 1 and _key(ranked[0]) == _key(ranked[1]):
        return {"none": "two songs tie", "stt": stt, "asked": asked}
    (rank, h), ev = ranked[0]
    heard = max(ev.items(), key=lambda kv: len(kv[1][1]))
    return {"song": h.get("title"), "artist": h.get("artist"), "art": h.get("art"),
            "heard": wins[heard[0]], "run": len(heard[1][1]), "lines": len(ev),
            "stt": stt, "asked": asked}


def _lyric_attach(res, lv, base_title, base_artist, exact=None):
    """Append the vocals row to the mix. A clip the mashup pass did not split still
    gets its base as the first row, so the screen reads "A x vocals from B". `exact` is
    the crown: res["exact"] is still phase 1's None when this runs."""
    secs = list(res.get("sections") or [])
    if not secs:
        secs = [{"start": 0.0, "end": res.get("clip_secs"), "layered": True,
                 "song": base_title, "artist": base_artist, "shazam": res.get("shazam"),
                 "exact": exact, "candidates": [], "hunted": "whole clip"}]
    secs.append({"start": None, "end": None, "layered": True, "role": "vocals",
                 "via": "lyrics", "song": lv["song"], "artist": lv["artist"],
                 "art": lv.get("art"), "heard": lv["heard"], "exact": None,
                 "candidates": [],
                 "hunted": "not hunted: named from the lyrics, no fingerprint of its own"})
    res["sections"] = secs
    res["vocals"] = {"song": lv["song"], "artist": lv["artist"], "heard": lv["heard"],
                     "source": "lyrics (Genius)", "lines": lv.get("lines")}


# ---- COVER ART (display only) ---------------------------------------------------------
# Konnor asked for a cover next to every candidate row. It is built from what the pipeline
# ALREADY has, so it adds no request and no second to any phase: a YouTube candidate's
# artwork is pure string work on the URL the row is already carrying, and a SoundCloud
# candidate's artwork rode in on the same flat-playlist search response search_edits was
# making anyway.
#
# THE RULE THAT MATTERS: this is decoration. Nothing here is read by ranking, by the crown
# gates, or by any claim string. A cover beside a row must never imply the row was verified
# any harder than its own core says it was.
#
# Why the DERIVED YouTube URL and not the one in the search metadata: the search hands back
# an hq720 with signed `sqp=` and `rs=` parameters. A signed URL expires, which would rot
# the artwork in every saved library payload. i.ytimg.com/vi/<id>/mqdefault.jpg never
# expires. mqdefault (320x180) over hqdefault (480x360) because hqdefault letterboxes 16:9
# uploads with black bars, and over maxresdefault because maxres 404s on plenty of real
# videos.
_YT_ID = re.compile(r"(?:[?&]v=|youtu\.be/|/shorts/|/embed/|/v/|/live/)([A-Za-z0-9_-]{11})")
_SC_HOST = re.compile(r"^https?://i\d*\.sndcdn\.com/", re.I)
# SoundCloud's own size tokens. `thumbnails.-1` is the LARGEST entry, which on SoundCloud
# is `-original.jpg` at ~53KB; -t200x200 is the same image at ~6.1KB. Across 17 rows that
# rewrite is the difference between ~900KB and ~100KB, so it is required, not a polish.
_SC_SIZE = re.compile(r"-(?:original|large|badge|tiny|small|mini|crop|t\d+x\d+)"
                      r"\.(jpg|jpeg|png)(?=$|\?)", re.I)


def _cand_art(c):
    """A candidate row -> a cover image URL, or None. Pure, no network, never raises."""
    try:
        url = c.get("url") or ""
        src = (c.get("source") or "").lower()
        if src == "youtube" or "youtube.com" in url or "youtu.be" in url:
            m = _YT_ID.search(url)
            # No id parsed -> None on purpose. Falling back to the search thumbnail here
            # would put a signed, expiring URL into a payload we save.
            return ("https://i.ytimg.com/vi/%s/mqdefault.jpg" % m.group(1)) if m else None
        if E._is_tt(url):
            # tt-1229: TikTok signs its cover links for about two days and this row is saved for months, so the row
            # carries our own address and /ttcover sends the phone to the link of the day
            return "%s/ttcover/%s-%s.jpg" % ((SL.BASE,) + E.tt_right_id(url))
        t = c.get("thumb")
        if not isinstance(t, str) or not t.startswith("http"):
            return None
        if _SC_HOST.match(t):
            return _SC_SIZE.sub(lambda m: "-t200x200." + m.group(1), t)
        return t
    except Exception:
        # Art is decoration. It may never be the reason a candidate fails to render.
        return None


def _cand_row(c):
    """One candidate in the shape the UI renders. Extracted so a STREAMED row and a row
    in the final payload are built by the same code and can never disagree about a
    field - the streaming client stacks these up live and then replaces them wholesale
    with the authoritative list, and a shape mismatch there would read as the row
    changing under the user."""
    # WHAT THIS TITLE CLAIMS THAT WE DID NOT MEASURE, decided once here rather than
    # re-derived in JavaScript. The page used to run its own copy of these regexes and
    # had no reverb rule at all, so a reverb-titled upload could be presented as the
    # answer with nothing beside it. The per-row bass verdict uses THIS row's own dual
    # gate - the same two numbers the crown uses - never the family-wide `bass_boosted`
    # flag, which is true whenever any upload anywhere in the pool is bassy.
    _claim, _kinds = _unverified_claims(
        c.get("title"), c.get("uploader"),
        bass_delta=c.get("bass_delta"),
        bass_confirmed=((c.get("bass_delta") or 0.0) <= -E.BASS_STRIP_GAP
                        and (c.get("slope_delta") or 0.0) <= -SLOPE_BOOST_GAP))
    return {"title": c.get("title", ""),
            "uploader": c.get("uploader", ""),
            "source": c.get("source", ""), "url": c.get("url", ""),
            "score": round(c.get("final", c.get("score", 0)), 3),
            # the audio evidence itself - carried so a result can be
            # audited without re-running the hunt
            "core": round(c.get("core"), 3) if c.get("core") is not None else None,
            # CACHE 1217 (CRATE_PHONE_POOL_VOUCH): the row's raw chromaprint overlap against the
            # clip, so a stored answer can show which rows the server itself proved are the same
            # recording (fp above E.FP_FLOOR). A new key, not "fp": vidcache.confirmed and the
            # page read exact.fp, and this change must not wake those checks.
            "fp_raw": (round(float(c["fp"]), 4) if isinstance(c.get("fp"), (int, float))
                       and not isinstance(c.get("fp"), bool) else None),
            "plays": c.get("plays", 0),
            "bass": round(c.get("bass_delta", 0.0), 1),
            # THE TEMPO RATIO, carried because its absence made the crown gates
            # unauditable offline. `vspeed` is the clip's tempo relative to THIS upload and
            # it is what `_crown_tempo_mismatch` decides on, but it was never persisted, so
            # a saved payload could only recover it for the top row by inverting the
            # refusal string ("clip plays 10% slower than this upload") at whole-percent
            # precision. Display ignores this field; it exists so the next simulation over
            # testruns/ does not have to parse English.
            "vspeed": (round(c["vspeed_locked"], 4) if c.get("vspeed_locked") is not None
                       else (round(c["vspeed"], 4) if c.get("vspeed") is not None else None)),
            # PROVENANCE. "found on the sound creator's own channel" is the single most
            # convincing thing we can say about an answer, and until now the payload
            # could not say it at all. `aligned_at` records that the match was found
            # further into a padded upload rather than at its head, so a 1.000 on a
            # 10-minute file is explainable instead of suspicious.
            # `creator_upload`, not `query == "creator"`: when the main search happens to
            # surface the editor's own file first the row keeps its original query tag and
            # only carries the provenance flag - which is exactly what happened on the
            # 917JOSH clip whose crown this field is meant to explain.
            "from_creator": bool(c.get("creator_upload")) or None,
            # PASTED IN THE COMMENTS. `from_comment` = somebody linked this file under the
            # video; `from_creator_link` = the person who MADE the audio linked it, which
            # is the strongest single piece of provenance on the belt and the reason this
            # row can win a tie at equal core. Carried separately from `from_creator`
            # (their own CHANNEL) because they are different facts with different failure
            # modes - a channel match is inferred from a name, a link is stated outright.
            "from_comment": bool(c.get("comment_link")) or None,
            "from_creator_link": bool(c.get("creator_link")) or None,
            "comment_likes": c.get("comment_likes") or None,
            "aligned_at": c.get("aligned_at"),
            # THE SPEED-INVARIANT HALF OF THE BASS MEASUREMENT. `bass` above is the
            # tilt delta, which slowing forges; `slope_delta` is the same reading taken
            # across log-frequency and is the leg that actually separates a real boost
            # from a slow. It was in NO payload, which is exactly why "why does it keep
            # saying bass boosted" could not be checked offline and cost a session of
            # re-downloading candidates. (`vspeed` is carried above for the same reason.)
            "slope": (round(c["slope_delta"], 3)
                      if c.get("slope_delta") is not None else None),
            # TASK A2: verify() read NO tempo for this row (xcorr confidence under 0.10, no
            # lock), so its bare 1.0 is a default, not a reading (a confident lag-0 peak is
            # ALSO exactly 1.0, which is why this needs verify's own confidence). A leg we
            # did not measure is not a leg that agreed: the figure caps it like an EQ miss
            # and never calls it Exact (crate.html vmatch, server _fig_parts). Absent when
            # unknown, so old rows are unchanged.
            "tempo_unmeasured": (True if (c.get("vspeed_locked") is None
                                          and c.get("speed_conf") is not None
                                          and float(c["speed_conf"]) < 0.10) else None),
            "claim": _claim or None,
            "claimkind": _kinds or None,
            # COVER ART. Display only - see _cand_art. Built here, in the one row builder,
            # so the streamed row and the final row can never disagree about it. Old saved
            # payloads have no `art` key and render the coloured placeholder, which is
            # correct rather than a regression.
            "art": _cand_art(c)}


# A title claiming the clip was re-pitched. Kept apart from EDIT_WORDS, which also
# covers remix/mashup/cover - those change the arrangement, so verify()'s core drops on
# its own and no separate guard is needed. These do not: nightcore and daycore are pure
# speed, and core is built to see straight through them.
_SPEED_CLAIM = re.compile(r"\b(slowed|slow(ed)? ?(and|\+|&) ?reverb|sped ?up|speed ?up|"
                          r"nightcore|daycore|super ?slowed|ultra ?slowed)\b", re.I)
# An upload that IS the commercial release, not a version of it. Crowning one as "the
# edit" answers a question nobody asked - the base song already carries official links.
_OFFICIAL = re.compile(r"\b(official (music )?video|music video|official audio|"
                       r"official visualizer|\(audio\)|lyric video)\b", re.I)
# dB of spectral tilt between clip and candidate, and ONLY consultable on a clip that
# measured as-posted. Slowing forges tilt - rank_key's own comment records that a 0.8x
# slow reads as much apparent bass as a real 14 dB boost - so on a pitched clip this
# number is an artefact of the pitch, not evidence about EQ. Checked against the stored
# week: gating on tilt regardless of speed dropped 40 of 83 crowns, most of them
# correct slowed edits that had simply been slowed. Restricted to as-posted clips it
# touches four, which is the size of the real problem.
_TILT_MAX = 9.0
# Titles that assert a bass boost. Checked against the measurement, never trusted on its own.
_BASS_CLAIM = re.compile(r"\b(bass ?boost(ed)?|bassboost|boosted bass|extreme bass)\b", re.I)

# ---- UNMEASURED TRANSFORM CLAIMS ------------------------------------------------------
# An upload's title is its NAME, not a measurement. Three families of transform word turn
# up in edit titles and this engine can only check ONE of them:
#
#   bass boost  - MEASURABLE. The dual gate below (`bass_delta <= -BASS_STRIP_GAP` AND
#                 `slope_delta <= -SLOPE_BOOST_GAP`) is the only thing entitled to say it.
#   reverb      - NOT MEASURABLE HERE, BY CONSTRUCTION. hard-rules, from ground truth:
#                 heavy echo moves verify()'s reverb estimate +0.019 while slowing alone
#                 moves it +0.033. Noise exceeds signal, so `reverb_delta` can never
#                 support a claim and nothing in the pipeline reads it as evidence.
#                 Therefore EVERY reverb word that has ever reached a user was unverified.
#                 Roham has called this twice: "definitely not reverb, i hate when you
#                 call random songs reverb that are not reverb" (verdict v_e4871f) and
#                 "don't know if this is reverbed but" on the crowned "Lil Wayne - Love Me
#                 (slowed + reverb)" (v_71ac98).
#   8D / 432Hz  - spatial and tuning claims. Nothing in the pipeline looks at either. A
#                 crown carried one uncaveated: "Slowdive - When The Sun Hits (8D Audio)".
#
# THE RULE: state a transform only where we measured it; show a title as the upload's
# NAME; and where the name claims something we did not measure, say so on the row that is
# being presented as the answer. This is deliberately generic rather than a second
# bass-shaped special case - the bass overclaim guard existed and reverb still got through
# because the mechanism was one word wide.
_REVERB_CLAIM = re.compile(r"\b(reverb(ed)?|reverd|slowed ?n ?reverb)\b", re.I)
_SPATIAL_CLAIM = re.compile(r"\b(8 ?d ?audio|8d|432 ?hz|440 ?hz)\b", re.I)


def _unverified_claims(title, uploader, bass_delta=None, bass_confirmed=False):
    """One sentence naming every transform this title asserts that we did not measure.

    Returns (sentence, kinds) or ("", []). `kinds` is what the UI counts so it can say
    it once for a shelf instead of repeating it on six rows.

    Reverb and the spatial/tuning words are unconditional: there is no regime in which
    this engine can confirm them, so the answer does not depend on the clip. Bass is the
    opposite - it IS measurable, so it only reads as an overclaim when the measurement
    was taken and came back under the bar.
    """
    # FOLD THE STYLED UNICODE FIRST. Edit uploads are titled in mathematical-bold and
    # fullwidth letters constantly, and a plain regex reads straight past them:
    # "(𝙨𝙡𝙤𝙬𝙚𝙙 + 𝙧𝙚𝙫𝙚𝙧𝙗)" is not "(slowed + reverb)" to `re`. Measured on the 45 saved
    # runs: 2 of 215 candidate titles hide a transform word this way, both of them
    # reverb, and both were sailing through every claim check in the product. NFKC is
    # the normalisation that maps those blocks back to ASCII.
    t = unicodedata.normalize("NFKC", "%s %s" % (title or "", uploader or ""))
    try:
        bass_delta = None if bass_delta is None else float(bass_delta)
    except (TypeError, ValueError):
        bass_delta = None
    parts, kinds = [], []
    if _REVERB_CLAIM.search(t):
        kinds.append("reverb")
        parts.append("titled reverb, which we cannot measure, so that word is the "
                     "uploader's and not ours")
    if _BASS_CLAIM.search(t) and not bass_confirmed:
        kinds.append("bass")
        if bass_delta is None:
            parts.append("titled bass boosted, which we did not confirm")
        else:
            d = abs(float(bass_delta))
            # The old sentence said "which is the same EQ" unconditionally, which is a
            # flat contradiction whenever the number is large: a title can fail the dual
            # gate on the speed-invariant slope leg while still sitting 13 dB off. Branch
            # on the number instead of asserting past it.
            parts.append("titled bass boosted, but it measures %.1f dB off the clip, %s"
                         % (d, "which is the same EQ" if d < E.BASS_STRIP_GAP
                            else "and that gap does not read as a boost"))
    if _SPATIAL_CLAIM.search(t):
        kinds.append("spatial")
        parts.append("titled 8D or retuned, neither of which we measure")
    if not parts:
        return "", []
    # NOT str.capitalize(): it lowercases the rest of the string and would turn "8D" into
    # "8d" and "dB" into "db".
    s = "; ".join(parts)
    return s[:1].upper() + s[1:], kinds


def _url_is_dead(u):
    """True when the crown's page is gone.

    The Bat Signal clip was crowned with `soundcloud.com/bm4aqmamom2g/bat-signal-by-noodah05`,
    which answers "This track was not found. Maybe it has been removed." Roham opened it:
    "bit of an issue gang". The audio verified because the candidate was downloaded and
    scored while it still resolved through the API, but the page a person actually taps is
    dead, so the answer is worthless at the only moment that counts.

    Cheap and fail-open: a HEAD, 6s, and any error means keep the crown. A network hiccup
    must never delete a good answer - only a definite 404/410 does.
    """
    if not u:
        return False
    if E._is_tt(u):
        return E.tt_right_dead(u)          # tt-1229: TikTok HEADs 200 for a post that never was; its page says so
    import urllib.error
    import urllib.request
    try:
        req = urllib.request.Request(u, method="HEAD", headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"})
        urllib.request.urlopen(req, timeout=6).getcode()
        return False
    except urllib.error.HTTPError as e:
        return e.code in (404, 410)
    except Exception:
        return False


def _handle_rows_join(handles, futs, base_links):
    """SPEEDMAX (HANDLES_OVERLAP): the @handle rows the serial loop in _phase2 would have
    appended to the comment links, in the same order and with the same dedup (each handle's
    rows against every link already in the list, the earlier handles' rows included).
    Joins the lookups in handle order. -> the rows to append, never the base links."""
    acc, out = list(base_links), []
    for i, h in enumerate(handles):
        try:
            ht = futs[i].result() if i in futs else []
        except Exception:
            ht = []
        if ht:
            have = {(l.get("url") if isinstance(l, dict) else l) for l in acc}
            add = [t for t in ht if t["url"] not in have]
            acc += add
            out += add
            E.tlog("handle_tracks", 0.0, handle=h, n=len(ht))
    return out


def _seek_of(c):
    """CRATE_SEEK_MOFF: the section a row was scored on, for the null control, or None (the
    first 20 s of both, as always)."""
    c = c or {}
    if c.get("seek_at") is None and c.get("seek_clip_at") is None:
        return None
    return {"cand_at": c.get("seek_at"), "clip_at": c.get("seek_clip_at")}


def _time_reversed_null(clip_audio, cand_url, fwd_core, floor=0.999, seek=None):
    """Manufacture a null control for the crown, out of the crown itself.

    A `core` of 1.000 is supposed to mean "provably the same recording". On low-information
    audio it does not: a heavily slowed #cooking reel scored 1.000 against Linkin Park AND
    1.000 against two songs it has nothing to do with (Forever Young, Sidewalks and
    Skeletons). `arr` was the signal carrying it, and ARR_HI is 0.45 - every candidate on
    that clip landed 0.22-0.48, so true and false pinned to the same perfect score.

    Reversing the candidate in time destroys the recording while preserving its texture,
    spectrum and reverb. A genuine match must collapse; a texture match will not. Measured:

        clip                       forward   reversed
        STRUCT slowed (good)         1.000      0.443
        Omens slowed (good)          1.000      0.676
        ur LYING (wrong crown)       1.000      0.763
        GALE (disputed)              1.000      1.000

    Only the last case is separable without risking a real crown, so the gate is set exactly
    there: reversed >= forward means the score is not reading the recording at all. The
    ur-LYING case sits too close to a good clip to catch this way and needs the
    caption-is-not-a-song fix instead. Deliberately conservative - a wrong abstention costs
    a real answer, and that trade only pays when the evidence is provably empty.

    Returns a reason string to refuse the crown, or None. Any failure returns None: a
    control that cannot be measured must never cost the user their answer.
    """
    # ONLY SECOND-GUESS A CLAIM OF *PROVABLE* SAMENESS.
    # This entry used to fire from CORE_SAME (0.95) up, but all four cases the control was
    # built and calibrated on (STRUCT, Omens, ur LYING, GALE) have a forward core of
    # exactly 1.000. In the 0.95-0.999 band the control is out of calibration and it
    # destroyed a correct crown: Chief Keef "I Dont Like Bass Boosted" at core 0.961,
    # vspeed 0.9997 and 0.2 dB off the clip's tilt cleared every other gate and this one
    # refused it, leaving a shelf whose top rows are a different song entirely.
    # TASK A2: `floor` is lowered to 0 for one caller only, _crown_by_figure, which asks
    # whether a row may TAKE the crown from the engine's pick. There the question is not
    # "refuse this crown" but "does this row show any evidence of the recording at all",
    # and a reversed copy that scores as high as the forward one says it does not. The
    # engine's own walk keeps 0.999.
    if not clip_audio or not cand_url or fwd_core is None or fwd_core < floor:
        return None
    import shutil
    import subprocess
    import verify as _verify
    tmp = tempfile.mkdtemp()
    try:
        # A .wav name, as every other dl_clip caller passes. dl_clip's yt-dlp fallback writes
        # "<dst less .wav>.wav" and then checks dst, so "cand.m4a" came back None whenever the
        # direct fetch failed (a SoundCloud upload with no progressive stream), and the control
        # passed with nothing measured. Fozure's Big League: None for cand.m4a, 3.5 MB for
        # cand.wav (test box, 2026-11-01).
        dst = os.path.join(tmp, "cand.wav")
        # CRATE_SEEK_MOFF: a row scored on a later section is re-measured on THAT section
        # (the candidate's, fetched the same way, or the clip cut where the song starts), so
        # forward and reversed read the same audio the crown was earned on.
        _cat = (seek or {}).get("cand_at")
        _clat = (seek or {}).get("clip_at")
        if _cat is not None:
            dst = os.path.join(tmp, "cand_sec.wav")
            if not E.dl_section(cand_url, dst, float(_cat), seconds=20, timeout=20):
                return None
        elif not E.dl_clip(cand_url, dst, seconds=20, timeout=20):
            return None
        if _clat is not None:
            _cl = os.path.join(tmp, "clip_sec.wav")
            E.cut(clip_audio, _cl, float(_clat), 1.0, span=26)
            clip_audio = _cl
        rev = os.path.join(tmp, "rev.wav")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", dst,
                        "-af", "areverse", "-ac", "1", "-ar", "44100", rev],
                       check=True, timeout=30)
        _rv = _verify.verify(clip_audio, rev, 20)
        rc = _rv.get("core") or 0.0
        if rc >= fwd_core:
            _guard = bool(getattr(E, "NULL_FP_GUARDED", False))
            if (E.NULL_FP or _guard) and fwd_core >= 0.999 and rc >= 0.999:
                # ROOTFIX D (CRATE_NULL_FP). Both cores pinned at 1.000 carry no comparison
                # at all (findings/core-saturation.md), so ask the unsaturated signal: raw
                # chromaprint fp, forward vs reversed, over the SAME downloaded 20 s. The
                # rule is unchanged - refuse when the reversed copy scores at least as
                # high - only the number it reads is. DdrXqlANC_m (Sounder's mashup): core
                # 1.000 vs 1.000, fp 0.971 vs 0.744 (xfix/WRONG-ANSWERS.md D). fp 0.0 is a
                # dead fpcalc, which reads as no evidence and refuses exactly as before.
                _fv = _verify.verify(clip_audio, dst, 20)
                ffp, rfp = float(_fv.get("fp") or 0.0), float(_rv.get("fp") or 0.0)
                # CRATE_NULL_FP_GUARDED: the forward read must beat the reversed copy by
                # NULL_FP_GAP (0.10), not by a hair. Two readings with no recording evidence
                # differ by up to 0.064 (504 wrong matcher pairs); Love Sosa (clip 24) read
                # 0.062 and 0.020 and was crowned by the unguarded rule. D / 07 / 27 read
                # 0.222 / 0.360 / 0.195. Dead fpcalc (0 vs 0) is a gap of 0: refused.
                _gap = round(ffp - rfp, 4)          # 4 dp, as logged: 0.85-0.75 is 0.100
                _pass = (_gap >= E.NULL_FP_GAP) if _guard else (rfp < ffp)
                # CRATE_NULL_ARR: fp is chroma, and a beat on one held chord reads nearly the
                # same reversed, so a real match can sit under the fp gap (Big League 0.068,
                # Thunder 0.022). arr is aligned in time and reversal breaks it. A guarded read
                # that misses on fp passes when arr falls by NULL_ARR_GAP (numbers in crate_engine).
                fa, ra = float(_fv.get("arr") or 0.0), float(_rv.get("arr") or 0.0)
                _agap = round(fa - ra, 4)
                _by_arr = bool(_guard and E.NULL_ARR and not _pass and _agap >= E.NULL_ARR_GAP)
                _pass = _pass or _by_arr
                E.tlog("null_fp", 0.0, url=(cand_url or "")[:120], fwd_fp=round(ffp, 4),
                       rev_fp=round(rfp, 4), fwd_core=round(float(_fv.get("core") or 0), 4),
                       rev_core=round(rc, 4), gap=round(_gap, 4), guarded=_guard,
                       fwd_arr=round(fa, 4), rev_arr=round(ra, 4), arr_gap=_agap,
                       by_arr=_by_arr, refuse=not _pass)
                if _pass:
                    return None
                _atx = ("; arr %.3f vs %.3f, a gap of %.3f, under %.2f" % (ra, fa, _agap, E.NULL_ARR_GAP)
                        if _guard and E.NULL_ARR else "")
                if _guard and rfp < ffp:
                    return ("scores %.3f against a time-reversed copy of itself (raw fp %.3f vs "
                            "%.3f, a gap of %.3f, under the %.2f that recording evidence "
                            "needs%s), so the match is texture, not this recording"
                            % (rc, rfp, ffp, _gap, E.NULL_FP_GAP, _atx))
                return ("scores %.3f against a time-reversed copy of itself (raw fp %.3f vs "
                        "%.3f%s), so the match is texture, not this recording" % (rc, rfp, ffp, _atx))
            return ("scores %.3f against a time-reversed copy of itself, so the match is "
                    "texture, not this recording" % rc)
        return None
    except Exception:
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# How far the crowned upload's tempo may sit from the clip's. The product's whole claim is
# "the exact version you heard", and a same-recording upload playing at a different speed
# is by definition a DIFFERENT edit of it. Measured on the regression crowns, which are
# known-correct: kelthraxx, mason and bouch all land at exactly 1.0000. The ski-slopes
# crown Roham rejected sits at 0.9002. Nothing real was observed between 1.00 and 0.90, so
# 6% is generous and still separates them cleanly.
#
# STILL 0.06 after the 2026-09-24 batch, and here is why it cannot be tightened: two
# crowns landed at the SAME distance and Roham graded them opposite ways. "dj antoine -
# welcome to st. tropez (slowed + reverb)" [infinity], vspeed 1.039, |log2| 0.0552, core
# 1.000: "that one is like too slow ... you said 100% match but it wasn't". "Baby Kia - BK
# Back Slowed Down (BUT BASS GETS LOUDER)", vspeed 0.9625, |log2| 0.0551: "think so,
# pretty close man". No tolerance separates 0.0551 from 0.0552, so the band stays and two
# other things change instead: a crown past _TEMPO_EXACT carries `crown_tempo_off` (the
# card stops saying 100% and says "about 4% slower"), and when the first gate-clean row is
# not exact the walk below prefers the nearest tempo among rows of the same core - on
# St. Tropez that is the [slowed + reverbed] upload at 0.9772 (2.3% off), not the one at
# 3.9%, which sat one row lower only on play count.
_TEMPO_TOL = 0.06          # |log2(vspeed)|, about +-4%
_TEMPO_EXACT = 0.03        # speed_exact's bucket 0 (about 2%); past this the crown says how
                           # far off it is, and a closer same-core row may take its place

# THE SOFT BAND, and Roham's Soap ruling: "0.9 slowed is basically closer to original you
# know". A tempo gap is only proof of "a different edit" when there is a competing reading.
# When the upload is PROVABLY the same recording (core >= CORE_SAME) and its own title
# claims no pitch of its own, there is only one available reading: the upload is the
# source and the clip is that source, re-pitched. Refusing there loses the answer AND the
# measurement, which is exactly what happened on ski slopes - the payload said
# "as posted", the refusal said "clip plays 10% slower than this upload", the upload was
# the plain `ski slopes` at core 1.000 / 1.05M plays, and Roham said "think this clip was
# slowed a bit". The gate had the number and used it only to refuse.
#
# WHY 0.20 AND NOT SOMETHING TIGHTER. Measured across the 8 tempo refusals in the 45 saved
# payloads, the candidates that pass the core+title preconditions sit at |log2 v| = 0.152
# (ski slopes, v 0.90 - the case Roham called) and 0.322 (GDFR, v 0.80, an "[Ableton Live
# Remake]" whose own measured clip speed is 1.0679, i.e. the upload sits at 1.33x of the
# original and is a genuinely different render). 0.20 is 1.3x the first and 0.62x the
# second, so it is not threading a needle. Obsessed (v 1.13, core 1.000) is excluded by
# the TITLE precondition, not by this number - it calls itself "slowed & reverb" and is
# arithmetically a further-slowed re-render (clip 0.9256 of the original, upload 0.819).
# 0.0 = OFF. The soft branch let a plain un-slowed upload be crowned as the version so
# long as the clip could be described as it re-pitched. On ski slopes that crowns Lex
# Amarni's own straight upload at v 0.9002, and Roham graded that clip wrong_edit TODAY -
# he wants the slowed version found, not the original relabelled. The half of the idea
# that IS right is kept below: the ratio is still returned as a speed READING while the
# crown stays refused.
_SOFT_TEMPO_TOL = float(os.environ.get("CRATE_SOFT_TEMPO_TOL", 0.0))
# How closely the pairwise vspeed must match the clip's independently measured speed
# before the candidate is called the SOURCE rather than a different edit. 0.06 in log2 is
# about +-4%, the same window _TEMPO_TOL uses to call two tempos equal.
_SOURCE_AGREE_TOL = float(os.environ.get("CRATE_SOURCE_AGREE_TOL", 0.06))

# THE SOURCE HAS TO BE PLAIN. The source branch below crowns an upload the clip was
# re-pitched FROM, so the upload must be the recording itself, not somebody's edit of
# it. `_SPEED_CLAIM` only covers slowed/sped words, and that let through:
#   - "Ariana Grande-Side To Side ft Nicki Minaj [BASS BOOSTED]" (clip 16), crowned as
#     the source at vspeed 0.8027 while the official "Side To Side" sat one row down at
#     the same ratio and a higher core. Roham: "its not the bass boosted one its the slow
#     and reverb". A bass-boosted rip cannot be the thing the clip was cut from without
#     also claiming the clip is bass boosted, which nothing measured.
#   - "King Von Ft Lil Durk - Crazy Story 2.0 (FAST)" (clip 20) and "Taylor Swift - Blank
#     space (Rock version)" (clip 31): a tempo word and a rendition word, neither in
#     _SPEED_CLAIM, each crowned as the source of a clip Roham heard as the plain song
#     slowed.
# EDIT_WORDS and OTHER_RENDITION are the engine's own definitions of "not the plain
# release"; the tempo words are the ones neither list carries (fast/quick/chopped/
# screwed are speed edits in everything but name). The ski-slopes case this branch was
# built for is untouched: "ski slopes" carries none of these words.
#
# Two things the regexes alone get wrong, both caught in the offline replay:
#   - "plain" is relative to the recording Shazam NAMED. When the base is "Trndsttr
#     [Lucian Remix]" (clip 9), "Best Black Coast - Trndsttr Lucian Remix I" is the plain
#     upload of that recording, and reading "Remix" as an edit word threw away a source
#     crown Roham had graded fine ("yeah maybe a bit slowed"). The base title's own edit
#     words are removed from the candidate before the test.
#   - the regexes are ASCII and uploaders title edits in maths fonts ("BK Back 𝙎𝙡𝙤𝙬𝙚𝙙
#     𝘿𝙤𝙬𝙣", clip 41), which read as carrying no edit word at all. crate_engine has
#     _ascii_fold for exactly this; apply it first.
_TEMPO_WORDS = re.compile(r"\b(fast(er)?|quick|chopped|screwed|pitch(ed)?|tekk)\b", re.I)
_RENDITION_WORDS = re.compile(r"\b(remix|version|mashup|flip|edit)\b", re.I)


def _title_less_base(title, base_title=None):
    """The candidate title, ASCII-folded, with the base song's own RENDITION words removed.

    Only rendition words ("remix", "version", "cover"...), never speed words. A base
    named "Welcome to St. Tropez (... Radio Edit slowed)" [velours] is a slowed copy
    that Shazam happens to hold, so a candidate titled "slowed" is still an edit of the
    song and not the plain source; exempting "slowed" there crowned exactly that (clip
    25, ShazamKit run, in the offline replay)."""
    t = E._ascii_fold(title or "")
    for w in {m.group(0).lower() for m in E.EDIT_WORDS.finditer(E._ascii_fold(base_title or ""))}:
        if _SPEED_CLAIM.search(w) or _TEMPO_WORDS.search(w):
            continue
        t = re.sub(r"\b%s\b" % re.escape(w), " ", t, flags=re.I)
    return t


def _is_plain_upload(title, base_title=None):
    t = _title_less_base(title, base_title)
    return not (_SPEED_CLAIM.search(t) or _TEMPO_WORDS.search(t)
                or E.EDIT_WORDS.search(t) or E.OTHER_RENDITION.search(t))


# ONE REFERENCE IS ONE OPINION. measure_consensus is built to outvote a bad reference:
# every ref votes, the densest cluster wins, a lone off-speed re-upload loses. With ONE
# ref there is no vote, and the reading still came back `confident` (a tight 2-window
# cluster inside a single file is self-agreement, not agreement). On the 2026-09-24
# batch every wrong speed came from exactly this:
#   - clip 20 measured 0.7208 on one ref, the "(FAST)" upload above; the sweep had
#     matched the song at 1.08x (0.93x) and every plain upload sat at 0.899. The lone
#     ref overrode both and then crowned itself.
#   - clip 22 measured 0.5869 on one ref while four bass-boosted rips of the same
#     recording all sat at 0.8286 (0.5869 is 0.8286 / sqrt 2, a half-octave alias in
#     the window lock; the pool had the right number and nothing asked it).
#   - clips 21 and 37 are the same audio and flip between "as posted" and "sped up
#     ~1.18x" depending on whether a single ref turned up.
# So a single-ref reading needs a WITNESS before it may overrule anything, and two are
# already in hand at no cost:
#   - the counter-speed sweep. A hit at rate r puts the clip inside Shazam's window of
#     1/r, and the label only carries a ratio when the sweep actually moved off 1.0.
#     0.12 in log2 (about 8.7%) is outside that window with room to spare: the F2 study
#     bracketed shazamio's window at 6.3-7.9% on the same batch.
#   - the verified pool. Uploads whose titles claim no tempo change (bass boosted is EQ,
#     not tempo) and that verify() measured off the clip at the same ratio. Three of them
#     within 1.4% of each other IS a consensus of three references - the evidence class
#     measure_consensus wants, taken with verify's xcorr instead of the high-pass lock.
#     Fewer than three, or spread out, say nothing. verify() writes vspeed 1.0 exactly
#     when its own confidence is too low to measure, so that value is not a witness.
# A contradicting sweep throws the reading out; a contradicting pool replaces it with
# the pool's own cluster and ref count, so the payload says 4 refs, not 1. A reading no
# witness can speak to stands: an uncontradicted measurement is still the best number
# in hand, and throwing it out cost clip 16 its correct "slowed ~0.78x" in simulation.
#
# Two-ref and better readings are NOT touched. Of the regression clips, kelthraxx and
# mason measure on 2 refs, bouch on none; kyks measures 1.0188 on one ref against a
# sweep that matched at 1.4x (0.71x), which this drops - its crown sits at vspeed 1.0193
# and clears the tempo gate on its own, and its label already comes from the sweep, so
# nothing on its card moves (replayed offline over testruns/lastbatch).
_SINGLE_REF_TOL = float(os.environ.get("CRATE_SINGLE_REF_TOL", 0.12))
_POOL_WITNESS_MIN = 3
_POOL_WITNESS_SPREAD = 0.02       # log2, about 1.4%: the bucket width _edit_sig uses


def _phase1_speed(label):
    """The sweep's own ratio out of its label ("slowed ~0.93x" -> 0.93), or None when
    phase 1 said only "as posted" - a straight hit is not a measurement of 1.0, Shazam
    also matched clip 16 straight at 0.80x of the original."""
    m = re.search(r"~(\d+\.\d+)x", label or "")
    return float(m.group(1)) if m else None


def _pool_speed(verified, base_title=None):
    """Speed the plain-titled, audio-verified pool agrees on: (speed, n) or (None, 0)."""
    vs = []
    for c in verified or []:
        if (c.get("core") or 0) < E.CORE_MERIT:
            continue
        t = _title_less_base("%s %s" % (c.get("title") or "", c.get("uploader") or ""),
                             base_title)
        # BASS BOOST IS THE ONLY EDIT WORD A WITNESS MAY CARRY. It is EQ, not tempo, so a
        # boosted rip of the original still runs at the original's speed. Every other
        # EDIT_WORDS family is a tempo suspect: a "(reverb)"-only title is a slowed rip
        # more often than not, and hoodtrap / mylancore / jersey club run off-tempo by
        # construction (clip 37's hoodtrap remix reads 1.15x of the official). Three such
        # rips agreeing at 1.0 would outvote a plain reference that had the clip right,
        # which is deriving the magnitude from a fellow edit (hard-rules). Strip the bass
        # words, then hold the rest to EDIT_WORDS. No 2026-09-24 batch row moves: the
        # clip 22 rips are titled bass boosted only, and no other pool reached three.
        t = _BASS_CLAIM.sub(" ", t)
        if (_SPEED_CLAIM.search(t) or _TEMPO_WORDS.search(t) or E.EDIT_WORDS.search(t)
                or E.OTHER_RENDITION.search(t) or _RENDITION_WORDS.search(t)):
            continue
        v = c.get("vspeed_locked")
        if v is None:
            v = c.get("vspeed")
        if not v or v <= 0 or float(v) == 1.0:
            continue
        vs.append(math.log2(float(v)))
    if len(vs) < _POOL_WITNESS_MIN:
        return None, 0
    vs.sort()
    med = vs[len(vs) // 2]
    cl = [x for x in vs if abs(x - med) <= _POOL_WITNESS_SPREAD]
    if len(cl) < _POOL_WITNESS_MIN:
        return None, 0
    return 2.0 ** (sum(cl) / len(cl)), len(cl)


def _reconcile_single_ref(measured, phase1_label, verified, base_title=None):
    """(measured, note). Unchanged for 2+ refs or no witness; None when the sweep
    contradicts a lone ref; the pool's own consensus when the pool does."""
    if not measured or not measured.get("confident") or (measured.get("agree") or 0) != 1:
        return measured, None
    m = float(measured.get("speed") or 0)
    if m <= 0:
        return measured, None
    p1 = _phase1_speed(phase1_label)
    if p1 and abs(math.log2(m / p1)) > _SINGLE_REF_TOL:
        return None, ("one reference read %.3fx but the counter-speed sweep matched the "
                      "song at ~%.2fx, so that reference is not at the original's speed"
                      % (m, p1))
    ps, n = _pool_speed(verified, base_title)
    if ps and abs(math.log2(m / ps)) > _SINGLE_REF_TOL:
        # same deadband and wording as measure_consensus, so consumers cannot tell the
        # two apart except by `source`
        if abs(math.log10(ps)) < math.log10(1.045):
            lbl = "as posted"
        else:
            lbl = "%s ~%.2fx" % ("slowed" if ps < 1 else "sped up", ps)
        rep = dict(measured, speed=round(ps, 4), agree=n, label=lbl, source="pool",
                   reason="pool of %d plain uploads outvoted one reference at %.3f" % (n, m))
        return rep, ("one reference read %.3fx; %d plain uploads of the same recording "
                     "agree on %.3fx" % (m, n, ps))
    return measured, None


def _proven_name(fp, src, top, exact):
    """ROOTFIX A/D (see the call in _phase2). -> (song, artist, lane) or None."""
    if not (top and exact) or (top.get("core") or 0) < E.CORE_SAME:
        return None
    _tfp = top.get("fp")
    if _tfp and float(_tfp) <= E.FP_FLOOR:
        return None
    _tv = top.get("vspeed_locked") or top.get("vspeed") or 1.0
    if abs(math.log2(float(_tv))) > _TEMPO_EXACT:
        return None
    ck = set((E._title_key(top.get("title")) or "").split())

    def words(t):
        return {w for w in (E._title_key(t) or "").split() if len(w) >= 3}
    pr = (fp or {}).get("posted_rival") if E.POSTED_LANE else None
    for pr in (pr, pr.get("also")) if pr else ():       # "also": the name CRATE_RIVAL_READ displaced
        if not pr:
            continue
        rk = words(E._vote_title_key(pr.get("title")))
        if rk and rk <= ck:
            core_t = re.sub(r"[\(\[\{].*?[\)\]\}]", " ", pr.get("title") or "").strip()
            m = E._VOTE_DASH_TAIL.search(core_t)
            if m and E._vote_tail_strippable(m.group(1)):
                core_t = core_t[:m.start()].strip()
            parts = [x.strip() for x in re.split(r"\s[-\u2013|]\s", top.get("title") or "")
                     if x.strip()]
            art = top.get("uploader")
            if len(parts) == 2:
                if rk <= words(parts[1]):
                    art = parts[0]
                elif rk <= words(parts[0]):
                    art = parts[1]
            return core_t, art, "posted_rival"
    ct = (src or {}).get("credit_title")
    if E.MASHUP_HALVES and ct:
        halves = E.split_mashup(ct)
        if len(halves) >= 2:
            songs = [E._song_part(h) for h in halves[:2]]
            hw = [words(x) for x in songs]
            if all(hw) and all(h <= ck for h in hw):
                pre = halves[0][:len(halves[0]) - len(songs[0])].strip(" -\u2013\u2014")
                return (" X ".join(songs), pre or (src or {}).get("credit_author"),
                        "mashup_credit")
    return None


# ---- A CORRECTION'S SONG NEVER UNDOES A PROVEN NAME (CARD30, 2026-09-30) -----------------
# Clip #30 (vt.tiktok.com/ZSqnw1xe2) is Aven Krynn's "Set My Heart On Fire" played as posted,
# and that upload is Ellie Goulding's "Love Me Like You Do" at 0.90x. With the correction
# (right_url = the Aven Krynn upload, song "Love Me Like You Do") the crown was right, then
# _proven_name set the base to the crowned title with speed "as posted", and the correction's
# end block put "Love Me Like You Do - Ellie Goulding" back while keeping "as posted". Live
# 53bfc16 served that: the Finds row read "Love Me Like You Do - Ellie Goulding, original"
# and the card showed no Slowed pill, while speed_measured said 0.8993.
# Rule: when the base came from a proven name (base_from_lane) and the entry's song is a
# DIFFERENT song (under half of the shorter name's words shared), the proven name and its "as posted"
# stand, the way Mist, Fa$Ter, Don't Like.1 and XO Tour are named with no correction. An
# entry whose song IS the proven name (Ddzm7FCS-0t, DdrXqlANC_m) still applies its spelling.
# The correction only fixed discovery on #30 (tlog correction moved: false). CRATE_CORR_KEEP_PROVEN=0 undoes it.
CORR_KEEP_PROVEN = os.environ.get("CRATE_CORR_KEEP_PROVEN", "1").strip() == "1"


# CRATE_CORR_RESCUE (wave 2, 2026-12-13). A reel with an owner correction still went busy
# whenever Shazam refused it: live 12-07..12-13, 7 of 17 correction matches ended
# rate_limited, because the busy return sits before the hunt that scores the correction row.
# On that path the correction is now checked against the clip right there (one download, one
# verify, the same bar a crown needs: core >= CORE_EDIT and fp >= the fp floor's right-pair
# line) and, when it passes, its song names the scan and the hunt runs as usual. The hunt then
# scores the row again under every crown gate (CX.verify_pick); this only replaces "busy".
# SoundCloud and Dailymotion rows only: a YouTube row needs the scan's cookie budget.
CORR_RESCUE = os.environ.get("CRATE_CORR_RESCUE", "1").strip().lower() not in ("0", "false", "off", "no")
CORR_RESCUE_FP = 0.638
# CRATE_CORR_NOHIT (2 January 2027), default OFF. A saved answer was only looked at when Shazam REFUSED. When Shazam answers
# and names nothing (a 9 s reel, sped up with its key kept, a chant over a beat), the scan ended at "no song" with the owners'
# answer on file. With the switch on that answer is checked on the clip there too, by the same bars. An entry saved with a
# speed (corrections.py --speed) is also read at that speed with the key kept: the print of a key-kept copy only lines up
# with the upload once the speed is undone (fp 0.618 as it is, 0.822 undone, 0.650 reversed).
CORR_NOHIT = os.environ.get("CRATE_CORR_NOHIT", "0").strip().lower() in ("1", "true", "on", "yes")


def _corr_kept_speed(corr, path, tmp, i):
    """`path` played at the entry's saved speed with its key kept, or None (no speed saved, or ffmpeg failed)."""
    said = CX.stated_speed(corr) if CORR_NOHIT else None
    if said is None or abs(math.log2(said)) <= _TEMPO_EXACT:
        return None
    out = os.path.join(tmp, "k%d.wav" % i)
    try:
        import subprocess
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-threads", "1", "-i", path, "-af",
                        "atempo=%.5f" % said, out], capture_output=True, timeout=20, check=True)
    except Exception:
        return None
    return out if os.path.exists(out) and os.path.getsize(out) > 1000 else None


_CR_TAG = re.compile(r"\b(super |ultra )?(slowed|sped ?up|speed ?up|nightcore|daycore|reverb(ed)?|"
                     r"bass ?boost(ed)?)\b", re.I)


def _corr_song(corr):
    """(song, artist) a rescued scan shows: the entry's own song/artist when it has them (10 of
    39 live entries do), else its right_title with the speed / reverb / bass tags taken out and
    no artist claimed (the entries mix "Artist - Title" and "Title - Artist")."""
    if (corr or {}).get("song"):
        return corr["song"], corr.get("artist") or ""
    t = (corr or {}).get("right_title") or ""
    t = re.sub(r"[\(\[][^\)\]]*[\)\]]",
               lambda m: " " if _CR_TAG.search(m.group(0)) else m.group(0), t)
    t = _CR_TAG.sub(" ", t)
    t = re.sub(r"\s*[+&]\s*(?=$|\s)", " ", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" -|.,+&")
    return (t, "") if len(t) >= 2 else (None, "")


def _corr_rescue(corr, src, key=None):
    """-> {"song", "artist", "core", "fp", "at"} when the correction verifies on the clip, else
    None. Never raises; the temp files go with the call (RETENTION)."""
    t0 = time.time()
    out = {"ok": False}
    try:
        _song, _artist = _corr_song(corr)
        if not (CORR_RESCUE and corr and _song and src and src.get("audio")):
            out["why"] = "no song" if CORR_RESCUE else "off"
            return None
        u = corr.get("right_url") or ""
        if "youtube.com" in u or "youtu.be" in u:
            out["why"] = "youtube"
            return None
        import shutil
        import verify as _verify
        tmp = tempfile.mkdtemp(prefix="cr_", dir=src.get("tmp") or None)
        try:
            tries = [None]
            if corr.get("at") is not None:
                a = float(corr["at"])
                tries = [a, max(0.0, a - 3.0), a + 3.0]
            best = None
            for i, at in enumerate(tries):
                dst = os.path.join(tmp, "r%d.wav" % i)
                got = (E.dl_clip(u, dst, seconds=20, timeout=12) if at is None
                       else E.dl_section(u, dst, at, seconds=20, timeout=12))
                if not got:
                    continue
                v = _verify.verify(src["audio"], got, 20)
                c, f = float(v.get("core") or 0.0), float(v.get("fp") or 0.0)
                if best is None or (c, f) > (best[0], best[1]):
                    best = (c, f, at)
                if c >= E.CORE_EDIT and f >= CORR_RESCUE_FP:
                    break
                kept = _corr_kept_speed(corr, got, tmp, i)          # CRATE_CORR_NOHIT: as it is it missed
                if kept:
                    v = _verify.verify(src["audio"], kept, 20)
                    c, f = float(v.get("core") or 0.0), float(v.get("fp") or 0.0)
                    if c >= E.CORE_EDIT and f >= CORR_PROOF_FP:     # a short clip backwards reads 0.650 here, so not 0.638
                        best, out["kept"] = (c, f, at), True
                        break
            if best is None:
                out["why"] = "no download"
                return None
            out.update(core=round(best[0], 4), fp=round(best[1], 4), at=best[2])
            if best[0] < E.CORE_EDIT or best[1] < CORR_RESCUE_FP:
                out["why"] = "did not verify"
                return None
            out["ok"] = True
            return {"song": _song, "artist": _artist,
                    "core": best[0], "fp": best[1], "at": best[2]}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    except Exception as ex:
        out["why"] = "error %s" % type(ex).__name__
        return None
    finally:
        try:
            E.tlog("corr_rescue", time.time() - t0, url=(key or "")[:120],
                   right=((corr or {}).get("right_url") or "")[:120], **out)
        except Exception:
            pass


# CORRECTION PROOF (tt-1229). A TikTok row carries the title the correction was saved with, not one of its own, so the gates
# that read titles say nothing about it, and a saved speed takes the tempo gate's word away. The test box then crowned
# another post by the same maker on reel16 (core 0.686, fp 0.502, 1.21x against a saved 1.193x). So both need the
# fingerprint: the right post reads fp 0.841 to 0.907 on the three reels, and no wrong pair of 738 on the box passed 0.690.
CORR_PROOF_FP = 0.70


def _corr_unproven(c):
    """Why this correction row is not proven by its audio alone (core at CORE_SAME, raw fp at CORR_PROOF_FP), or None."""
    core, fp = float(c.get("core") or 0.0), float(c.get("fp") or 0.0)
    if core >= E.CORE_SAME and fp >= CORR_PROOF_FP:
        return None
    return "the audio does not prove it is this post (core %.3f, fingerprint %.3f)" % (core, fp)


def _corr_said_speed(corr, c):
    """CORRECTION SPEED (tt-1229, corrections.py --speed): the clip plays the owners' upload at a speed of its own.
    Three reels play @neverbadagain's "heart attack club" at 1.19x: core 1.000, fp 0.841 to 0.907, and the tempo gate
    calls it another edit. -> the saved speed when the audio proves the upload (_corr_unproven) and the engine's own
    reading of this pair says the same speed (2%), else None, and the gate stands. A reading verify() could not make
    (its bare 1.0) is no reading."""
    said = CX.stated_speed(corr)
    if said is None or _corr_unproven(c):
        return None
    v = c.get("vspeed_locked")
    if v is None:
        v = c.get("vspeed")
        if c.get("speed_conf") is not None and float(c["speed_conf"]) < 0.10:
            return None
    if not v or float(v) <= 0 or abs(math.log2(said)) <= _TEMPO_EXACT:
        return None
    return said if abs(math.log2(float(v) / said)) <= _TEMPO_EXACT else None


def _corr_song_links(res, was, most=None):
    """tt-1229: the store links, the preview and the cover were looked up for the song Shazam named (`was`: song,
    artist). When a TikTok correction names another one, they are looked up again for it, or taken off: Shazam called
    reel16 "Heart Attack" by luvletter, the edit is of Demi Lovato's. Never raises."""
    key = lambda s, a: (E._title_key(s or "") or "", E._title_key(a or "") or "")
    try:
        if key(*was) == key(res.get("base_song"), res.get("base_artist")):
            return
        if most is None:
            lk = L.official_links(res.get("base_song"), res.get("base_artist")) or {}
        else:                                   # `most` seconds at most (CRATE_PRODUCER_TRACKS)
            x = ThreadPoolExecutor(max_workers=1)
            f = x.submit(L.official_links, res.get("base_song"), res.get("base_artist"))
            x.shutdown(wait=False)
            lk = f.result(timeout=most) or {}
    except Exception:
        lk = {}
    res["links"], res["preview_url"] = lk.get("links") or [], lk.get("preview")
    res["art"] = lk.get("art") or (res.get("exact") or {}).get("art")
    for k in ("shazam", "appleMusicURL", "apple_music_url"):
        res.pop(k, None)


def _corr_song_keeps_proven(res, song):
    if not (CORR_KEEP_PROVEN and song and (res or {}).get("base_from_lane")):
        return False

    def words(t):
        t = re.sub(r"['\u2019]", "", t or "")
        return {w for w in (E._title_key(t) or "").split() if len(w) >= 3}
    a, b = words(song), words(res.get("base_song"))
    if not (a and b):
        return False
    return len(a & b) < 0.5 * min(len(a), len(b))      # under half shared: another song


# ---- FP FLOOR, ALIGNED (graded regression #41, 2026-09-30) ------------------------------
# The floor below reads the HEAD fp: verify() only ever sees an upload's first 20 s, and its
# chromaprint slides only 20 s against the clip's 24 s. When the clip sits later in the
# upload, the head fp is misaligned and reads at the random level on the RIGHT upload.
# Clip 41 (vt.tiktok.com/ZSqT2xSJy), graded right by Roham ("think so, pretty close man"):
# Phoenixbecrazy's "BK Back Slowed Down" reads head fp 0.604-0.608 (refused since the floor
# shipped 09-29, 3858982), while the clip slid across the whole upload lands at 33.1 s,
# where verify() reads fp 0.874 / core 1.000 at speed 1.000 and the time-reversed window
# reads fp 0.609 (gap 0.265). So before the floor refuses a row, locate the clip in the
# full upload and re-verify that window, with the reversed control on the same window.
# It only lifts a refusal (the row goes back to what the pre-floor code did with it); it
# never touches core/fp/rank fields, so aligned scores are never compared against
# misaligned ones (the CRATE_SEEK_MOFF failure, final/SHIP.md), and the head null control
# still runs in the walk. Mashup / compilation titles are skipped (SEEK clip 32).
# SoundCloud only: its full audio is a byte range; YouTube bot-walls this Mac.
_FA_MODE = os.environ.get("CRATE_FP_FLOOR_ALIGN", "1").strip().lower()   # narrow, gated 2026-09-30 (graded/SHIP.md)
FP_FLOOR_ALIGN = _FA_MODE in ("1", "wide")
# "1" (narrow): lift the refusal only when the aligned window ALSO contradicts the head's own
# speed reading (past _TEMPO_EXACT), i.e. the head verify demonstrably measured a different
# section. On the 45-clip set that is clip 41 alone (head 0.9625, aligned 1.000); every
# other floor-refused row reads the same speed at its aligned window, so the walk is the
# live one there. "wide" drops that condition: it also re-crowns clips 11, 18/29, 21/37,
# 26, 33 and 44/45 (lab scans 2026-09-30, graded/REGRESSIONS.md), which need Roham's ear.
_FA_WIDE = _FA_MODE == "wide"
_FA_MAX_ROWS = int(os.environ.get("CRATE_FP_FLOOR_ALIGN_ROWS", 2))
_FA_SECS = 330                 # how much of the upload to search (covers 0-5.5 min)
_FA_RIGHT = 0.638              # every same-speed right pair reads >= this (rootfix matcher)
_FA_FRAME = 4096.0 / 3.0 / 11025.0      # chromaprint item hop, ~0.1238 s


def _floor_align(clip_audio, cand, tmpdir):
    """-> {"pass", "at", "s", "fp", "core", "speed", "rev_fp", "gap"} or None."""
    import shutil, subprocess
    import numpy as np
    url = cand.get("url") or ""
    if not (clip_audio and tmpdir and "soundcloud.com" in url):
        return None
    t = "%s %s" % (cand.get("title") or "", cand.get("uploader") or "")
    if len(E.split_mashup(cand.get("title") or "")) >= 2 or re.search(
            r"\b(mashup|megamix|compilation|playlist|full album)\b", t, re.I):
        return None
    t0 = time.time()
    fd = tempfile.mkdtemp(prefix="fa_", dir=tmpdir)
    try:
        full = os.path.join(fd, "full.wav")
        # the whole upload (to _FA_SECS), not the 20 s head: _range_to_wav caps at 2 MB
        # and rejects a decode shorter than asked, so pull the byte range here.
        try:
            media, kbps, _dur = E._sc_media_url(track_url=url)
        except E._ScNoProgressive as _np:
            # CRATE_SC_HLS_SECTION: an HLS-only upload (27 of 34 re-reads raised here,
            # live 12-07..12-13) is read off its HLS rendition, 0 to _FA_SECS (or its end)
            if not getattr(E, "SC_HLS_SECTION", False):
                raise
            _d = float((_np.j or {}).get("duration") or 0) / 1000.0
            _n = min(_FA_SECS, _d - 0.5) if _d else _FA_SECS
            E._sc_hls_section(_np, full, 0.0, _n, 12.0, time.time(), mono=True, rate=44100)
            media = None
        if media is not None:
            want = int((kbps or 128) * 1000 / 8 * (_FA_SECS + 4))
            want = max(400_000, min(want, 6_500_000))
            import curl_cffi.requests as creq
            rr = creq.get(media, headers={"Range": "bytes=0-%d" % (want - 1)},
                          impersonate="chrome", timeout=10)
            if rr.status_code not in (200, 206) or len(rr.content) < 20_000:
                return None
            part = full + ".part"
            with open(part, "wb") as f:
                f.write(rr.content)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-t", str(_FA_SECS), "-i", part,
                            "-vn", "-ac", "1", "-ar", "44100", full], capture_output=True,
                           timeout=30, check=False)
            os.remove(part)
        if (E.duration_of(full) or 0) < 25:
            return None
        import verify as V
        cfp = V._fp_raw(clip_audio)
        if cfp is None or not len(cfp):
            return None
        best = None
        sp = [1.0]
        v = cand.get("vspeed")
        if v and abs(math.log2(float(v))) > 0.005:
            sp.append(round(float(v), 4))
        for s in sp:
            if best is not None and best[0] >= 0.70:
                break                   # located at 1.0x already; skip the head-speed pass
            rs = os.path.join(fd, "rs.wav")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", full, "-af",
                            "asetrate=%d,aresample=44100" % int(44100 * s), rs],
                           check=False, timeout=30)
            b = V._fp_raw(rs, length=int(_FA_SECS / s) + 5)
            if b is None or len(b) < len(cfp):
                continue
            la = len(cfp)
            for off in range(0, len(b) - la + 1):
                sc = 1.0 - int(np.unpackbits((cfp ^ b[off:off + la]).view(np.uint8)).sum()) \
                    / (32.0 * la)
                if best is None or sc > best[0]:
                    best = (sc, off, s)
        if best is None:
            return None
        at = best[1] * _FA_FRAME * best[2]
        win = os.path.join(fd, "win.wav")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "%.3f" % at, "-i", full,
                        "-t", "22", win], check=False, timeout=30)
        w = V.verify(clip_audio, win, 20)
        rev = os.path.join(fd, "rev.wav")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", win, "-af", "areverse",
                        rev], check=False, timeout=30)
        r = V.verify(clip_audio, rev, 20)
        wf, rf = float(w.get("fp") or 0), float(r.get("fp") or 0)
        ws = float(w.get("speed") or 1.0)
        out = {"at": round(at, 2), "s": best[2], "slide": round(best[0], 4),
               "fp": round(wf, 4), "core": round(float(w.get("core") or 0), 4),
               "speed": round(ws, 4), "rev_fp": round(rf, 4), "gap": round(wf - rf, 4)}
        if FLOOR_SECT:                  # the section's other readings, for _floor_sect_row
            out.update(arr=w.get("arr"), speed_conf=w.get("speed_conf"), rev_core=r.get("core"),
                       bass_delta=round(float(w.get("bass_delta") or 0.0), 3),
                       slope_delta=w.get("slope_delta"))
        hv = cand.get("vspeed_locked") or cand.get("vspeed") or 1.0
        out["head_speed"] = round(float(hv), 4)
        out["speed_contradicted"] = abs(math.log2(max(ws, 1e-3) / float(hv))) > _TEMPO_EXACT
        out["pass"] = bool(wf >= _FA_RIGHT and out["core"] >= E.CORE_EDIT
                           and wf - rf >= E.NULL_FP_GAP
                           and abs(math.log2(max(ws, 1e-3))) <= _TEMPO_TOL
                           and (_FA_WIDE or out["speed_contradicted"]))
        E.tlog("floor_align", time.time() - t0, url=url[:120], **out)
        return out
    except Exception as ex:
        E.tlog("floor_align", time.time() - t0, url=url[:120], error=type(ex).__name__)
        return None
    finally:
        shutil.rmtree(fd, ignore_errors=True)


# ---- CRATE_FLOOR_SECT (othersong-1221): THE FLOOR'S OWN SECTION READ MAY CROWN -------------
# Kodak Black "Already" (vt.tiktok.com/ZSGgKfkVQ, Konnor's pick, Sun 20 Dec 2026): the picked
# upload "Already - Kodak black bass boosted" read head fp 0.585, the floor refused it, and the
# card said "Different song". _floor_align had already found the clip 23.65 s into that upload at
# fp 0.728, core 1.000, reversed 0.589, and threw the reading away because narrow mode only lifts
# a row whose section also contradicts the head's SPEED. A boosted upload at the clip's own speed
# never contradicts it. With this flag a floor-refused row is adopted on its section (the way a
# CRATE_SEEK_MOFF row is: seek_at, the section's core / fp / speed / EQ, the head's kept beside
# them) and takes the crown when, and only when, nothing else did:
#   - no row passed the gates, and no owner's correction crowned (a crown is never moved);
#   - the section reads fp >= FLOOR_SECT_FP, core >= CORE_SAME, at the clip's own speed
#     (_TEMPO_EXACT), and its raw fp beats the time-reversed section by FLOOR_SECT_GAP;
#   - the adopted row passes every pure gate again, on the section's numbers (the tilt rule reads
#     the section's EQ, not the intro's).
# The first rank_key row within FLOOR_SECT_NEAR fp of the best section takes it: two boosts of one
# master read within 0.01 of each other and fp does not order those. The rows are read at once, so
# two reads cost what one did. Off (default) = the code above, unchanged.
FLOOR_SECT = os.environ.get("CRATE_FLOOR_SECT", "0").strip().lower() not in ("", "0", "false", "off", "no")
FLOOR_SECT_FP = float(os.environ.get("CRATE_FLOOR_SECT_FP", 0.70))
FLOOR_SECT_GAP = float(os.environ.get("CRATE_FLOOR_SECT_GAP", 0.12))
FLOOR_SECT_NEAR = 0.03
FLOOR_SECT_ROWS = int(os.environ.get("CRATE_FLOOR_SECT_ROWS", 4))    # reads a scan, when nothing passed
FLOOR_SECT_WAIT = float(os.environ.get("CRATE_FLOOR_SECT_WAIT", 8.0))


def _floor_sect_row(cand, fa):
    """The row as its section reads it (a copy, seek_at set), or None when the section does not
    prove the recording at the clip's own speed."""
    try:
        fp, core, gap, sp = (float(fa["fp"]), float(fa["core"]), float(fa["gap"]), float(fa["speed"]))
    except (TypeError, KeyError, ValueError):
        return None
    if (fp < FLOOR_SECT_FP or core < E.CORE_SAME or gap < FLOOR_SECT_GAP or sp <= 0
            or abs(math.log2(sp)) > _TEMPO_EXACT):
        return None
    return dict(cand, core=core, fp=fp, arr=fa.get("arr"), vspeed=sp, vspeed_locked=None,
                speed_conf=fa.get("speed_conf"), bass_delta=fa.get("bass_delta") or 0.0,
                slope_delta=fa.get("slope_delta"), seek_at=fa.get("at"), seek_clip_at=None,
                core_head=cand.get("core"), fp_head=cand.get("fp"), floor_sect=True)


def _floor_sect_takes(cand, mash):
    """May CRATE_FLOOR_SECT read this floor-refused row? Split with CRATE_PAIR_READ (mashup-1221):
      - a clip the audio confirmed holds two songs (`mash`, fp["mashup"]) is PAIR_READ's: a section of
        ONE song's upload lining up with the clip's first 20 s says nothing about the other song. This
        rule stays out whether PAIR_READ is on or not, and the walk runs as it does without the flag;
      - any other clip is this rule's, also when PAIR_READ read the row and refused it. PAIR_READ runs on
        fp["multi"] too, which one stray Shazam name can set, and its piece-by-piece read refuses a right
        upload of a looped beat: Kodak "Already" (ZSGgKfkVQ), forward 0.752 against reversed 0.784 a
        piece, where this rule's 20 s section beats its reversed copy by 0.139. A row it adopted carries
        section numbers at fp >= 0.638 and never reaches the floor."""
    return FLOOR_SECT and not mash and (cand.get("core") or 0) >= E.CORE_EDIT


def _floor_reads(src, rows):
    """{pool index: _floor_align's reading} for [(i, cand, sv)], read at once; a read that is not
    back after FLOOR_SECT_WAIT is left out (its thread ends on its own fetch timeouts)."""
    out, ex, t_end = {}, ThreadPoolExecutor(max_workers=max(1, len(rows))), time.time() + FLOOR_SECT_WAIT
    try:
        futs = [(i, ex.submit(_floor_align, src.get("audio"), c, src.get("tmp"))) for i, c, _s in rows]
        for i, f in futs:
            try:
                out[i] = f.result(timeout=max(0.05, t_end - time.time()))
            except Exception:
                out[i] = None
    finally:
        ex.shutdown(wait=False)
    return out


def _floor_sect_pick(rows, gates):
    """rows: [(pool index, cand, fa)] floor-refused rows with their section reads, rank order.
    gates(row) -> refusal or None. -> ((i, cand, adopted row) or None, log rows)."""
    ok, log = [], []
    for i, c, fa in rows:
        r = _floor_sect_row(c, fa) if fa else None
        why = "no read" if not fa else ("section" if r is None else gates(r))
        log.append([(c.get("title") or "")[:50], (c.get("url") or "")[:100], (fa or {}).get("at"),
                    (fa or {}).get("fp"), (fa or {}).get("gap"), (why or "ok")[:60]])
        if not why:
            ok.append((i, c, r))
    if not ok:
        return None, log
    top = max(r["fp"] for _i, _c, r in ok)
    return next(x for x in ok if x[2]["fp"] >= top - FLOOR_SECT_NEAR), log


# ---- GRADED #16: THE APPLE PREVIEW AS A SPEED REFERENCE (label only) ---------------------
# Clip 16 (Side To Side) printed "slowed ~0.78x" on 09-24..09-27 off YouTube references (the
# official video and plain rips, pool 0.8027). Since 09-29 every YouTube fetch here fails
# "Sign in to confirm you're not a bot", so no reference exists and the card falls back to
# phase 1's straight hit, "as posted" (Shazam's own entry for this song is a 4:32 slowed copy
# of the 3:46 master). The Apple preview (res["preview_url"], the official master) confirms
# (confirm_ref True) and measures 0.8012 on the clip. Caveat, measured: the high-pass speed
# lock is a PITCH reading, so a time-reversed preview confirms too - the same holds for any
# reference this block has ever used; the song identity comes from Shazam, not from this.
PREVIEW_SPEED_REF = os.environ.get("CRATE_PREVIEW_SPEED", "1").strip() == "1"   # gated 2026-09-30 (graded/SHIP.md)


def _preview_speed(src, url):
    """-> measure_consensus dict (confident) or None. Audio in src["tmp"], removed here."""
    import subprocess
    t0 = time.time()
    audio, tmp = (src or {}).get("audio"), (src or {}).get("tmp")
    if not (audio and tmp and url and url.startswith("https://audio-ssl.itunes.apple.com/")):
        return None
    pv = os.path.join(tmp, "pv_speed.wav")
    try:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-rw_timeout", "8000000",
                        "-i", url, "-ac", "1", "-ar", "44100", pv],
                       capture_output=True, timeout=12, check=False)
        if not os.path.exists(pv) or os.path.getsize(pv) < 20_000:
            E.tlog("preview_speed", time.time() - t0, ok=False, why="fetch")
            return None
        if not speed_from_master.confirm_ref(audio, pv):
            E.tlog("preview_speed", time.time() - t0, ok=False, why="confirm_ref")
            return None
        r = speed_from_master.measure_consensus(audio, [pv])
        ok = bool(r and r.get("confident"))
        E.tlog("preview_speed", time.time() - t0, ok=ok, speed=(r or {}).get("speed"),
               label=(r or {}).get("label"))
        return r if ok else None
    except Exception as ex:
        E.tlog("preview_speed", time.time() - t0, ok=False, why=type(ex).__name__)
        return None
    finally:
        try:
            os.remove(pv)
        except OSError:
            pass


def _crown_fp_floor(c, source_v=None):
    """ROOTFIX B (CRATE_FP_FLOOR_REFUSE). A crown whose raw chromaprint fp sits at the level
    unrelated songs reach carries no fingerprint evidence of the recording, whatever `core`
    says: core = max(norm(fp), norm(arr)) and arr saturates on low-transient audio
    (findings/core-saturation.md). Reel DcewXUUxQcW crowned "Boom Clap (ASTR Remix)" at core
    0.775 on arr alone with fp 0.597; the owner: "Boom Clap just slowed".

    Threshold E.FP_FLOOR (0.62), derived in rootfix/FIXES.md: verify() on the 576 labelled
    matcher pairs puts every false pair at fp <= 0.613 and every same-speed true pair at
    >= 0.638. Two exemptions, both measured: fp 0.0 is a dead fpcalc (no evidence either
    way, fail open), and a SOURCE crown (the clip re-pitched from a plain upload, source_v
    set) is exempt because the same matcher set puts true pairs 15-30% off-speed at fp
    0.553-0.711. -> reason string or None."""
    if not E.FP_FLOOR_REFUSE or source_v is not None:
        return None
    fp = c.get("fp")
    if fp is None:
        return None
    try:
        fp = float(fp)
    except Exception:
        return None
    if 0.0 < fp <= E.FP_FLOOR:
        return ("its fingerprint match (fp %.3f) is at the level unrelated songs reach, so "
                "nothing proves it is this recording" % fp)
    return None


def _kept_key_verdict(top, res):
    """CRATE_TEMPO_KEPT. The clip was named by a key-kept (atempo) probe, so it plays the song
    at a changed TEMPO in the song's own KEY. verify()'s vspeed is a PITCH ratio
    (findings/pitch-kept-phase2.md), so here it answers "same key or not", never "same tempo":
      - another key: a resample edit of the same song, not the clip's version -> refused;
      - same key, a title in the clip's direction ("slowed" on a slowed clip): may be the
        exact key-kept edit, tempo unmeasured -> admitted (every other gate still runs);
      - same key, any other title: plays at the song's tempo -> refused.
    Returns the refusal sentence or None."""
    v = top.get("vspeed_locked")
    if v is None:
        v = top.get("vspeed")
    try:
        v = float(v) if v else None
    except (TypeError, ValueError):
        v = None
    lbl = res.get("speed") or ""
    m = re.search(r"~\s*([0-9.]+)x", lbl)
    t = float(m.group(1)) if m else None
    slow = "slow" in lbl
    if not v or v <= 0:
        return "the clip keeps the song's key at a changed tempo, and this upload's key could not be read"
    if abs(math.log2(v)) > _TEMPO_TOL:
        return ("this upload is in another key (pitch %.2fx); the clip keeps the song's key at "
                "a changed tempo" % v)
    title = ("%s %s" % (top.get("title") or "", top.get("uploader") or "")).lower()
    if (slow and re.search(r"\bslow", title)) or (
            not slow and re.search(r"\b(sped|speed ?up|fast)", title)):
        return None
    return ("clip plays about %.0f%% %s than this upload, in the same key"
            % (abs(1.0 - (t or 1.0)) * 100.0, "slower" if slow else "faster"))


def _crown_tempo_mismatch(top, measured=None, base_title=None, res=None):
    """The crowned upload is the same recording but not at the speed that played.

    Distinct from `_crown_contradicts`, which reads TITLES. This reads the measurement, so
    it catches the case a title cannot: an upload named plainly ("ski slopes") that is
    simply the un-slowed original of a clip that was slowed.

    Returns (reason_or_None, source_speed_or_None). A non-None second element means "do
    not refuse, but this upload is the SOURCE and the clip is it re-pitched by that
    ratio" - the caller records the ratio as the clip's speed.

    Uses the locked speed where the bass-robust consensus produced one, because a heavily
    boosted or reverbed clip skews the naive reading.
    """
    if res is not None and getattr(E, "TEMPO_KEPT", False) and res.get("pitch_kept"):
        return _kept_key_verdict(top, res), None      # CRATE_TEMPO_KEPT: see there
    v = top.get("vspeed_locked")
    if v is None:
        v = top.get("vspeed")
    if not v or v <= 0:
        return None, None
    v = float(v)
    d = abs(math.log2(v))
    if d <= _TEMPO_TOL:
        return None, None
    title = "%s %s" % (top.get("title") or "", top.get("uploader") or "")
    # THE CLIP'S OWN SPEED READING GETS A VOTE.
    #
    # This gate refuses a candidate whose tempo differs from the clip. On a clip that was
    # INDEPENDENTLY measured as slowed or sped, that difference is the expected finding,
    # not a disqualification: EMOTIONS measured "sped up ~1.11x" and the top candidate sat
    # at vspeed 1.132, so the engine found the original, computed the very ratio it had
    # already put on the card, and threw it away. Roham, on that row: "bruh". Eastside is
    # the same shape at 0.93x measured / 0.900 vspeed.
    #
    # This is NOT the old _SOFT_TEMPO_TOL, which admitted any high-core candidate on the
    # absence of a speed word in its title and re-crowned ski slopes. It requires two
    # measurements that were taken different ways to AGREE: the bass-robust consensus
    # against real reference audio, and this pair's own vspeed. A candidate that is simply
    # a different edit does not corroborate the clip's measured ratio, so it still fails.
    m_speed = (measured or {}).get("speed") if (measured or {}).get("confident") else None
    # `_is_plain_upload`, not `not _SPEED_CLAIM`: see _TEMPO_WORDS. A "[BASS BOOSTED]",
    # "(FAST)" or "(Rock version)" upload is somebody's edit and cannot be the source.
    if m_speed and m_speed > 0 and _is_plain_upload(title, base_title):
        if abs(math.log2(float(v) / float(m_speed))) <= _SOURCE_AGREE_TOL:
            return None, v          # this upload is the SOURCE; clip is it re-pitched
    if (_SOFT_TEMPO_TOL > 0 and d <= _SOFT_TEMPO_TOL
            and (top.get("core") or 0) >= E.CORE_SAME
            and not _SPEED_CLAIM.search(title)):
        return None, v
    # verify()'s `speed` is the CLIP's tempo relative to the candidate, so below 1.0 means
    # the clip is the slower of the two.
    return ("clip plays %.0f%% %s than this upload, so it is a different edit of the "
            "same recording" % (abs(1.0 - v) * 100.0,
                                "faster" if v > 1.0 else "slower")), None


_OTHER_SONG_SKIP = {"the", "and", "feat", "ft", "with", "remix", "slowed", "sped", "up", "reverb",
                    "version", "edit", "mix", "official", "audio", "video", "lyrics", "original",
                    "sound", "prod", "bass", "boosted", "loop", "hoodtrap", "tekk",
                    # GENRE WORDS NAME NO SONG. Clip 7 came back as "Outside Trap (Remix)" and
                    # "Jump Around ( remix ) - House of pain | Warox HipHop Trap" sailed through
                    # on the word "trap" (2026-09-25).
                    "trap", "drill", "phonk", "house", "techno", "edm", "hiphop", "hip", "hop",
                    "rap", "dubstep", "jersey", "club", "funk", "bootleg", "cover", "mashup",
                    "nightcore", "daycore", "tiktok", "instrumental", "beat", "type", "music",
                    "song", "new", "best", "full", "extended", "clean", "explicit"}


_OTHER_SONG_COMMON = {"you", "your", "this", "that", "with", "are", "was", "from", "just", "have",
                      "what", "when", "one", "all", "not", "but", "for", "its", "name", "who",
                      "how", "why", "can", "his", "her", "they", "them", "our", "out", "got",
                      "get", "like", "love", "lol", "bro"}


def _crown_other_song(top, base_title, reup=None, res=None):
    """A crown that NAMES A DIFFERENT SONG and whose audio does not prove the recording.

    Clip 7 (2026-09-24, the "Outside (卡点变速版)" re-upload) crowned "Celo & Abdi -
    FRANZAFORTA DEUX (feat. DJ Rafik) (1.1x Sped up + Reverb)" at core 0.729: another song,
    under CORE_SAME, sharing not one word with Outside. core is built to see through speed and
    EQ and it saturates on hard, low-transient audio (findings/core-saturation.md), so below
    CORE_SAME a title that names nothing of the song is the stronger evidence. Every crown the
    owner graded right shares a word with its song ("believe", "three", "dougie", "blow",
    "bad blood", "popular" inside "mrpopular"); a core >= CORE_SAME row is never touched."""
    # NO SONG IDENTIFIED = NOTHING TO CROWN AGAINST. 2026-09-25, Konnor's Messi edit
    # (ZSbLB6ptR): Shazam named nothing, the hunt ran on hashtags, and "Die Young (LIL TEXAS
    # Hardstyle Remix)" was crowned at core 0.659 while two unrelated songs sat at a saturated
    # 1.000. Without a base the only thing that can name the song is a comment hint, so the
    # crown must match one (kyks: "Three by cult member ultra slowed" -> the Cult Member edit);
    # with no usable hint, nothing is crowned, whatever core says.
    no_base = not (base_title or "").strip()
    if no_base and (top.get("from_creator") or top.get("from_comment") or top.get("from_creator_link")):
        return None                      # the sound's own creator uploaded it, or a comment linked it
    if (top.get("core") or 0) >= E.CORE_SAME and not no_base:
        return None
    names = [base_title or ""]
    if no_base:
        names += [h for h in ([(res or {}).get("lyric_guess")] +
                              list((res or {}).get("comment_hints") or [])) if h]
    if reup and reup.get("title"):
        names.append(reup["title"])
    for sec in ((res or {}).get("sections") or []):
        if isinstance(sec, dict) and sec.get("title"):
            names.append(sec["title"])
    words = set()
    for n in names:
        for w in (E._title_key(n) or "").split():
            if len(w) >= 3 and w not in _OTHER_SONG_SKIP:
                words.add(w)
    # CRATE_NATIVE_NAMES: _title_key drops the native letters of a title that also has Latin ones,
    # so "ICEGERGERT, A-This 52 - \u041d\u0435 \u0412\u0438\u043d\u043e\u0432\u0435\u043d" read as naming another song than its own
    nat = E.nn_words(re.sub(r"[\(\[].*?[\)\]]", " ", base_title or ""))
    words |= nat
    if not words:
        if no_base:
            return "no song was identified in this clip, so no upload can be called the version"
        return None                      # nothing distinctive to judge by
    hay = " ".join([E._title_key(top.get("title") or ""),
                    E._title_key(top.get("uploader") or "")])
    if no_base:
        # WITH NO SONG, A HINT MUST MATCH THE SONG NAME, NOT THE UPLOAD'S TAGS. Konnor's clip
        # ZSbLB6ptR (2026-09-25): the only comment was chatter ("You added an extra 1 by
        # accident") and it matched "Mushkil bada.. Yeh pyaar hai.. [ BASS BOOSTED] | Gupt |
        # ... | extra bass added" on "extra" and "added". Bracketed text and everything after
        # the first " | " describe the upload, not the song, so they are left out here.
        song_part = re.split(r"\s[|｜]\s", top.get("title") or "")[0]
        song_part = re.sub(r"[\(\[\{][^\)\]\}]*[\)\]\}]", " ", song_part)
        hay = E._title_key(song_part) or ""
    if nat:
        hay = " ".join([hay] + sorted(E.nn_words("%s %s" % (top.get("title") or "",
                                                            top.get("uploader") or ""), nat)))
    hay_words = set(hay.split())
    # A short word must match a whole word ("you" is not "young"); a long one may sit inside
    # a run-together title ("popular" inside "mrpopular").
    words = {w for w in words if w not in _OTHER_SONG_COMMON}
    if no_base and not words:
        return "no song was identified in this clip, so no upload can be called the version"
    if not any((w in hay_words) if len(w) < 5 else (w in hay) for w in words):
        if no_base:
            return "no song was identified in this clip, so no upload can be called the version"
        return ("this upload names a different song and its audio match (%d%%) is not strong "
                "enough to prove it is the same recording" % round((top.get("core") or 0) * 100))
    # THE SHARED WORD CAN BE THE OTHER ARTIST'S NAME. Kyks (2026-09-25, base "Three (Slowed)")
    # crowned "Three Days Grace - Time Of Dying {slowed + reverb}" at core 0.78: "three" is in
    # the band, the song half names Time Of Dying. On an "A - B" title, when the song's words
    # sit only on one side and the other side is two or more words that are neither the song
    # nor a known artist (the credit's, or the re-upload's original artist), that other side is
    # a different song. Replayed on 102 saved crowns: refuses this one and clip 7's, nothing else.
    parts = [x for x in re.split(r"\s[-\u2013~|]\s", top.get("title") or "") if x.strip()]
    if len(parts) == 2:
        def _kw(t):
            return {w for w in (E._title_key(t or "") or "").split()
                    if len(w) >= 3 and w not in _OTHER_SONG_SKIP} | E.nn_words(t, nat)
        side_a, side_b = _kw(parts[0]), _kw(parts[1])
        artists = _kw((res or {}).get("base_artist")) | _kw((reup or {}).get("artist"))
        a_hit = any(any(w in x for x in side_a) for w in words)
        b_hit = any(any(w in x for x in side_b) for w in words)
        if a_hit and not b_hit and len(side_b) >= 2 and not side_b <= artists:
            return ("this upload is %s, a different song that only shares an artist-name word "
                    "with this one" % parts[1].strip()[:60])
    return None


_SPEED_UP_WORD = re.compile(r"sped|speed|nightcore", re.I)


def _speed_families(text):
    """The speed directions a title claims: {"up"} for sped up / speed up / nightcore, {"down"}
    for slowed / slow + reverb / super / ultra slowed / daycore, both, or none."""
    return {("up" if _SPEED_UP_WORD.search(m.group(0)) else "down")
            for m in _SPEED_CLAIM.finditer(text or "")}


def _named_speed_ok(cand_title, named):
    """SPEEDCLAIM vs SHAZAM'S OWN ENTRY (2026-12-10). When the catalogue entry Shazam matched at
    1.0x is itself a speed edit ("FOCUS II (Slowed)", "Misery. (sped up)"), the clip playing at
    1.0x against it IS that edit, so an upload whose title claims the same direction is
    consistent with the clip, not a contradiction. Cases: DgrN5i0R4e7 refused all six rows
    including "FOCUS 2 (Slowed)" (fp 0.842, reversed 0.662); Dd1ukvoqw_H refused "pupsies misery
    sped up" (core 1.000, fp 0.959, reversed 0.672). Only the speed-claim rule stands down; the
    tempo gate (measured vspeed), the fp floor and the null control still judge the row."""
    nf = _speed_families(named)
    cf = _speed_families(cand_title)
    return bool(nf and cf and cf <= nf)


# CRATE_TILT_THIN (acc-1217, reel DhBDMZoyB9R). The tilt rule reads a big EQ gap on an as-posted
# clip as "another edit of this recording", which holds when the CLIP carries more bass than the
# upload (a boosted edit exists to be found) and when the upload claims a boost the clip does not
# have. It does not hold the other way round: TXKUMOON's own "Moonlight #jerseyclub" verifies on its
# first 20 s at speed 1.000, fp 0.777 (reversed 0.668 at the best window), and was refused at
# bass_delta -15.0 dB: the football edit's clip has 15 dB LESS low end than the plain upload (a
# commentary mix), and no upload can be less boosted than the plain one. So an as-posted crown is
# no longer refused for tilt when the clip is the thinner side (bass_delta <= -_TILT_MAX), the
# upload's title and uploader claim no bass edit, its raw fp is at least TILT_THIN_FP, well above
# every wrong pair (<= 0.613), and it plays at the clip's own speed (|log2 v| <= 0.03). The speed
# leg is measured: without it the test-box run crowned phonkspeciallist "STRUCT (Slowed + Reverb)"
# at vspeed 1.039 on reel DgxgDx4s7pi, whose exact upload (user-491180053 "STRUCT (Tiktok
# Version)", live refused at tilt 17.1 dB) reads speed 1.000. Every other tilt refusal is
# unchanged. tlog `tilt_thin`.
TILT_THIN = os.environ.get("CRATE_TILT_THIN", "1").strip().lower() not in ("0", "false", "no", "off")
TILT_THIN_FP = 0.70
TILT_THIN_SPEED = 0.03     # rank_key's speed_exact band: the upload plays at the clip's own speed
_BASS_WORD = re.compile(r"\b(bass|boost(ed)?|bassboost(ed)?|808)\b", re.I)


def _tilt_thin(top, title):
    """CRATE_TILT_THIN (see the flag): True when the tilt gap is the clip being thinner than a
    plain upload, which says nothing about another edit."""
    if not TILT_THIN:
        return False
    try:
        bd = float(top.get("bass_delta") or 0.0)
        fp = float(top.get("fp") or 0.0)
        v = top.get("vspeed_locked") if top.get("vspeed_locked") is not None else top.get("vspeed")
        vs = abs(math.log2(float(v))) if v else 9.0
    except (TypeError, ValueError):
        return False
    return (bd <= -_TILT_MAX and fp >= TILT_THIN_FP and vs <= TILT_THIN_SPEED
            and not _BASS_WORD.search(title or ""))


# CRATE_SAME_SOUND (onesong-1221, Monday 21 December 2026), default OFF. TWO TITLE RULES THREW AWAY
# UPLOADS THE AUDIO HAD PROVED. The speed-claim rule and the official-release rule below read words,
# and on 9 of 389 one-song reels between 14 and 21 December the upload they refused was the clip's own
# audio at the clip's own speed: core 1.000, vspeed 1.000 to 1.002, raw fp 0.817 to 0.972. Wrong pairs
# do not get there (738 labelled wrong pairs on the test box: 0.690 at most). Examples:
# "Light Triad - Give Me Everything Tonight (slowed + reverb ...)" 0.931 on DhHGZ0Bhie6, "Baby Hamo
# (Official Video Music)" 0.953 on DhIUgfZou6R, on a clip that plays the plain song. The case the
# speed-claim rule was built on is not this one: "ATM (slowed + reverb)" read vspeed 1.234 (accuracy.md).
# So when NO row passed the gates, a row whose only refusal is one of those two sentences is offered
# again if its own audio clears the bar below, and every other gate then runs on it as on any row: tempo
# (already passed), tilt, other song, rendition, fp floor and the time-reversed null. It never competes
# with a row that passed the gates, so no crown given today can change. tlog `same_sound`.
SAME_SOUND = os.environ.get("CRATE_SAME_SOUND", "0").strip().lower() in ("1", "true", "yes", "on")
SAME_SOUND_FP = 0.80        # raw fp on the head read
SAME_SOUND_CORE = 0.999
SAME_SOUND_SPEED = 0.0145   # |log2 v|: within 1% of the clip's speed
_SAME_SOUND_KINDS = ("speedclaim", "official")


def _same_sound(c, why):
    """True when `c` was refused for its title alone and its own audio says it is this clip at this
    speed (CRATE_SAME_SOUND). A speed nothing measured does not count as the clip's speed: verify()
    writes a bare 1.0 when it could not read one, so that needs its confidence or the lock."""
    if not SAME_SOUND or _gate_kind(why) not in _SAME_SOUND_KINDS:
        return False
    try:
        if float(c.get("fp") or 0.0) < SAME_SOUND_FP or float(c.get("core") or 0.0) < SAME_SOUND_CORE:
            return False
        if c.get("heard_lane") or (c.get("vspeed_locked") is None
                                   and float(c.get("speed_conf") or 0.0) < 0.10):
            return False
        for v in (c.get("vspeed"), c.get("vspeed_locked")):
            if v is not None and (float(v) <= 0 or abs(math.log2(float(v))) > SAME_SOUND_SPEED):
                return False
        return c.get("vspeed") is not None
    except (TypeError, ValueError):
        return False


# CRATE_KEPT_SECTION (onesong-1221, Monday 21 December 2026), default OFF. A PROVEN SECTION WAS THROWN
# AWAY BECAUSE A YOUTUBE ROW COULD NOT BE READ. seek_settle (engine) scores a song's rows on their heads
# as soon as one row whose head matched has no section reading, so that an aligned score never competes
# with a misaligned one (clip 38). On live YouTube sections nearly always fail to fetch, so that row is
# usually a YouTube one: 20 of 535 settles from 14 to 21 December dropped a section this way. On
# DhJ6QZ5AFtF "Who Do You Love (Slowed 37Hz)" had read fp 0.916 / core 1.000 against 0.638 reversed on
# the right 11 seconds, was put back on its head (0.699 / 0.873) and refused, and the scan had no answer.
# So when NO row passed the gates there is nothing left to be unfair to: a verified row whose section was
# dropped is scored on it again if the section clears the bar below, and then meets every gate and the
# reversed copy (on that section) like any row. Refused = put back exactly as it was. No download.
KEPT_SECTION = os.environ.get("CRATE_KEPT_SECTION", "0").strip().lower() in ("1", "true", "yes", "on")
KEPT_SECTION_FP = 0.75      # 738 labelled wrong pairs: 0.690 at most
KEPT_SECTION_CORE = 0.999
KEPT_SECTION_SPEED = 0.0145     # |log2 v|: within 1% of the clip's speed


def _kept_pick(rows, gates):
    """CRATE_KEEP_PROVEN: the first set-aside row (best reading first) that passes every gate.
    `gates`: row -> (why or None, the clip's speed against a source or None). -> (row or None, speed, log)"""
    log = []
    for c in rows or []:
        if (c.get("core") or 0) < E.CORE_EDIT or not c.get("editmatch"):
            continue
        why, sv = gates(c)
        log.append([(c.get("title") or "")[:60], (c.get("url") or "")[:120], c.get("kept_why"),
                    round(float(c.get("fp") or 0.0), 4), c.get("vspeed"), (why or "")[:100]])
        if not why:
            return c, sv, log
    return None, None, log


def _site_over(top, source_v, rows, own=()):
    """CRATE_SITE_RANK: which of the hunt's `rows` may take the crown from `top`. None from an upload that settled the clip (the
    same recording at its own speed, E.recall_settles), an owner's correction or one of `own` (the urls of the clip creator's own
    uploads: a copy ripped from the video can print closer than the original, see _proof_pick); any when `top` is only the source
    the clip was re-pitched from (`source_v`); else those whose print leads by E.FP_LEAD. Every crown gate still runs on them."""
    if top.get("correction") or top.get("url") in own or (
            source_v is None and E.recall_settles(dict(top, path=True, recall_lane=False))):
        return []
    lead = 0.0 if source_v is not None else float(top.get("fp") or 0.0) + E.FP_LEAD
    return [c for c in rows if c.get("kept_why") == "site" and c.get("url") != top.get("url")
            and float(c.get("fp") or 0.0) >= lead]


# CRATE_PROOF_LEAD (proof-1227, Saturday 26 December 2026), default OFF. See crate_engine.PROOF_LEAD: `rows` are the hunt's
# uploads whose own finished reading proves the clip. Asked once, after every rule that can crown today, so with no such
# row the answer is today's. One takes the card when nothing was crowned, or when its raw fp leads the answer's by
# PROOF_OVER, whatever its title or its tier says. Limits: it names the song on the card ("A Heart Remembering" read 0.988
# beside Kodak's "Already" at 0.841, the same beat on sale under another name); one that misses the clip's EQ
# (E.BASS_STRIP_GAP, 6 dB, as on the card) misses it by no more than the answer does (under 6 dB the number says nothing: the
# right upload of reel03 reads 1.4 dB off and the weaker one 0.5, and "TWEAK IT UP" reads 1.3 or 5.1 dB off by the place
# it is read at); one song's upload is never the answer to a clip that plays two (plain "LV Sandals" reads 0.837 on "LV Sandals
# x Softcore", 0.133 over reversed); a section further into an upload beats an answer that was only read on its first 20 s at
# PROOF_FAR or more, because that answer may hold the clip further in as well (reel15: a remix read 0.883 beside "Gunna -
# Speed It Up (Bass Boosted)" at 0.636, and Gunna's own upload reads 0.916 at that second); an answer whose own upload
# read as well stays; and so does the clip creator's own upload (the kelthraxx and bouch cards read 0.658 and 0.668, so a copy
# ripped from the video could lead them). PROOF_TRIES rows and PROOF_SECS at most: past either, today's answer.
PROOF_OVER = 0.08
PROOF_TRIES, PROOF_SECS = 3, 3.0
PROOF_FAR = 0.90            # another version at the clip's speed reads 0.81 to 0.89 at its place, the right upload mostly 0.92 and up
PROOF_COV = 0.6             # song_cov: the share of the song's words its title has to carry (rank_key's _COV)


class _ProofLate(Exception):
    """CRATE_PROOF_LEAD: the time is up, today's answer stays."""


def _proof_pick(top, rows, gates, rev, two=False, own=(), now=time.monotonic, secs=None):
    """CRATE_PROOF_LEAD. `top`: today's answer or None. gates(row, seconds left) -> why it is refused or None. rev(row, seconds
    left) -> the raw fp of the row's window played backwards, or None. Either may raise _ProofLate. `two`: the audio confirmed two
    songs in the clip. `own`: the urls of the clip creator's own uploads. `secs`: what the link checks before it left of PROOF_SECS.
    -> (row or None, log rows).
    Rows within FP_COPY_EPS of the best print are copies of one sound: the most played of them goes first."""
    end, tries = now() + (PROOF_SECS if secs is None else secs), 0
    def fp(c):
        return float(c.get("fp") or 0.0)
    def placed(c):
        return any(c.get(k) is not None for k in ("seek_at", "seek_clip_at", "aligned_at"))
    log = []
    if top is not None and top.get("url") in own:
        return None, ["the clip creator's own upload stays"]
    if top is not None:
        base = max([fp(top)] + [fp(r) for r in rows if r.get("url") == top.get("url")])
        rows = [r for r in rows if fp(r) >= E.PROOF_FP and fp(r) - base >= PROOF_OVER - 1e-9] if fp(top) > 0 else []
    left = list(rows)
    while left:
        near = [r for r in left if fp(r) >= max(map(fp, left)) - E.FP_COPY_EPS]
        c = max(near, key=lambda r: (r.get("plays") or 0, fp(r)))
        left.remove(c)
        why = None
        if (c.get("song_cov") or 0.0) < PROOF_COV:
            why = "names another song"
        elif top is not None and abs(c.get("bass_delta") or 0.0) >= max(E.BASS_STRIP_GAP, abs(top.get("bass_delta") or 0.0)):
            why = "its bass is further off than the answer's"
        elif (two or top is not None and E._seek_is_mix(top)) and not E._seek_is_mix(c):
            why = "one song of two"
        elif E._seek_is_mix(c) and fp(c) < E.MIX_FP:
            why = "another mashup of the song reads as close"
        elif top is not None and fp(c) < PROOF_FAR and placed(c) and not placed(top):
            why = "the answer was only read on its first 20 s"
        rf = None
        if not why:
            tries += 1
            if tries > PROOF_TRIES or now() >= end:
                return None, log + ["stopped after %d rows" % (tries - 1)]
            try:
                why = gates(c, end - now())
                if not why and not c.get("proof_rev"):
                    rf = rev(c, max(0.1, end - now()))
                    why = None if rf is not None and fp(c) - rf >= E.SEEK_REV_GAP else "its reversed copy"
            except _ProofLate:
                return None, log + ["no time left for %s" % (c.get("url") or "")[:120]]
        log.append([(c.get("title") or "")[:60], (c.get("url") or "")[:120], c.get("proof"), round(fp(c), 4), c.get("core"),
                    c.get("vspeed"), round(float(c.get("bass_delta") or 0.0), 1), None if rf is None else round(rf, 4), why,
                    c.get("vspeed_locked")])
        if not why:
            return c, log
    return None, log


# CRATE_PRODUCER_TRACKS (producer-0102), default OFF. See crate_engine.PRODUCER_TRACKS: `lane` reads the other tracks of the producer Shazam named.
# Asked once, after every rule that can crown. What it hands over is proven by its own reading (reversed copy included) and still meets the
# tempo, EQ, rendition and floor gates here. An answer on the card, a clip of two songs or no time left: the lane is stopped, nothing of it used.
PRODUCER_LINK_S, PRODUCER_STORE_S = 1.3, 0.5        # of E.PRODUCER_WAIT: kept for the link check and the store links, and for those alone


def _producer_take(lane, top, two, left, gates, dead, now=time.time):
    """-> (the proven row or None, why not). gates(row) -> why it is refused or None. dead(url, seconds) -> is the page gone, None = no answer.
    `left`: what the scan has left. Never longer than E.PRODUCER_WAIT in all; the lane is through when this returns."""
    end = now() + min(E.PRODUCER_WAIT, left)
    try:
        if top is not None:
            return None, "answered"
        if two:
            return None, "two songs"
        if end - now() <= PRODUCER_LINK_S:
            return None, "no time"
        c = lane.take(end - now() - PRODUCER_LINK_S)
        if c is None:
            return None, lane.why
        why = gates(c)
        if not why:
            d = dead(c.get("url"), max(0.0, end - now() - PRODUCER_STORE_S))
            why = "no answer from its link" if d is None else "the upload is gone" if d else None
        return (None, why) if why else (c, None)
    finally:
        lane.done()


def _producer_card(c, names):
    """(song, artist) the card shows for a crowned track of the producer's: its own title, without his name in front of it."""
    t = (c.get("title") or "").strip()
    by = next((n for n in names if E._producer_key(n) == E._producer_key(re.sub(r"\s+-\s+Topic$", "", c.get("uploader") or ""))), c.get("uploader"))
    m = re.match(r"(.+?)\s+[-\u2013|]\s+(.+)$", t)
    return (m.group(2) if m and E._producer_key(m.group(1)) == E._producer_key(by) else t), by


def _kept_section(c):
    """The section reading of `c` that seek_settle dropped, when it proves this clip at this speed
    (CRATE_KEPT_SECTION), else None."""
    sk = c.get("_seek") if KEPT_SECTION else None
    if not isinstance(sk, dict) or sk.get("state") != "head" or sk.get("mix") or not sk.get("head"):
        return None
    sec = sk.get("sec")
    if not isinstance(sec, dict) or sk.get("meas") != "section" or not isinstance(sec.get("v"), dict):
        return None
    v = sec["v"]
    try:
        if (float(v.get("fp") or 0.0) < KEPT_SECTION_FP or float(v.get("core") or 0.0) < KEPT_SECTION_CORE
                or float(v.get("speed_conf") or 0.0) < 0.10 or float(v.get("speed") or 0.0) <= 0
                or abs(math.log2(float(v["speed"]))) > KEPT_SECTION_SPEED):
            return None
    except (TypeError, ValueError):
        return None
    return sec


def _crown_contradicts(top, speed_label, mdir, measured=None, tilt_readable=True, named=None,
                       title_rules=True):
    """Why this candidate must not be crowned as the exact edit, or None if it may be.

    The two speed rules only fire when the clip was measured to be AT NORMAL SPEED. On a
    clip we proved is slowed or sped up, an edit-titled candidate is expected and welcome
    - that is the product working. The contradiction is specifically: nothing measured a
    shift, and the candidate insists there is one.

    `measured` is the bass-robust consensus reading (or None). THE TWO RULES DELIBERATELY
    DISAGREE ABOUT WHICH SPEED FACT THEY TRUST, and that asymmetry is the whole fix:

    * The SPEED-CLAIM rule asks "is the clip really unmodified?". Answering that from a
      placeholder is cog A - 8 of 8 of this rule's refusals in the 45 saved payloads cite
      an "as posted" that nothing measured, and three of those payloads carry a
      speed_measured of 0.7506 / 0.8424 / 0.8496. So it uses the MEASUREMENT when there is
      one and only falls back to the phase-1 label when there is not.

    * The TILT rule asks a different question - "is bass_delta trustworthy?" - and the
      answer to that must stay conservative, so it keeps reading the phase-1 label
      (`tilt_readable`, decided by the caller). Two alternatives were simulated against
      the saved payloads and both cost more than they bought:
        - keying tilt on tempo-match instead (physically the cleaner rule, since a pitch
          difference between clip and candidate is what forges tilt) REFUSES the kyks
          regression crown, whose bass_delta is -37.4 dB at a matched tempo. That is
          exactly the failure hard-rules.md already records under Reverted for absolute
          tilt thresholds, and "bass and speed NUDGE, never REJECT".
        - standing tilt down whenever ANY reading says pitched crowns a 0.635 remix on
          Get Low, the clip Roham named the theme from ("its just the siong slowed").
      So the ordering fix is scoped to the rule it is actually about.
    """
    title = "%s %s" % (top.get("title") or "", top.get("uploader") or "")
    if title_rules and _OFFICIAL.search(title):
        return "candidate is the official release, not an edit of it"

    # -- RULE 1: the speed claim, judged on the MEASURED view. THIS is cog A.
    # Only a CONFIDENT measurement may overrule the phase-1 label. An unconfident
    # "as posted" reading would otherwise refuse crowns the old code could not touch -
    # reproduced on Love Me, where the old inputs return None and a bare
    # {"label": "as posted"} measurement loses the crown. A measurement we do not trust
    # must not be more powerful than no measurement at all.
    if measured is not None and measured.get("confident"):
        # BOTH READINGS HAVE TO AGREE THE CLIP IS UNMODIFIED, because they are measured
        # against different references and only one of them is anchored to the original
        # recording. `measured` is consensus against the candidate pool, and when the pool
        # IS the edit - every upload of it slowed the same way - the clip measures "as
        # posted" against those uploads while being plainly slowed against the song.
        #
        # kyks is that case exactly, and it is a regression-gate clip. Phase 1's
        # counter-speed sweep matched the song at a shifted rate and labelled the clip
        # "slowed ~0.71x". The correct answer, "cult member - three (super slowed +
        # reverb)", then verified at core 1.000 and vspeed 1.0 - the signature of having
        # found the exact edit - and this rule refused the crown citing "clip measures as
        # posted against the original". The clip is not as posted; the sweep measured that
        # it is not. Requiring agreement keeps cog A fixed (a label that says as-posted
        # over a measurement that says slowed still does not fire) while no longer
        # refusing the crown on a clip two independent methods disagree about.
        speed_as_posted = ((measured.get("label") == "as posted")
                           and (speed_label == "as posted") and not mdir)
        _phrase = "clip measures as posted against the original"
    else:
        speed_as_posted = (speed_label == "as posted") and not mdir
        # NOT "clip measured as posted" - nothing measured it. Saying so was the visible
        # half of cog A: the refusal asserted a finding the engine did not have.
        _phrase = "nothing measured a speed shift on this clip"
    if title_rules and speed_as_posted and _SPEED_CLAIM.search(title):
        # ...and only for an upload that plays at the clip's own speed (rank_key's speed_exact
        # band): the consistency argument is "the clip IS Shazam's speed edit at 1.0x", so an
        # upload of it must measure 1.0x too. Test box 2026-12-09, FOCUS II with the YouTube
        # upload unreachable: "quietshadow - FOCUS (slowed)" at vspeed 0.9625 would have taken
        # the crown on this rule alone.
        try:
            _vs = abs(math.log(max(0.25, float(top.get("vspeed") or 1.0)), 2))
        except (TypeError, ValueError):
            _vs = 1.0
        # CRATE_MASH_POP: "as posted" is the named song's speed, and "(Slowed)" on a mashup says what was done to the
        # other one or to both. DhNpcC5tUL6: "Imitadora X A New Kind of Love (Slowed)" at fp 0.955, core 1.000, 1.01x.
        _pop = (bool(top.get("mash_pop")) and float(top.get("fp") or 0) >= E.MASH_POP_ENOUGH
                and float(top.get("core") or 0) >= E.CORE_SAME)
        if not ((_pop or _named_speed_ok(title, named)) and _vs <= 0.03):
            return "%s, candidate titles itself a speed edit" % _phrase
        try:
            E.tlog("speedclaim_named", 0.0, title=(top.get("title") or "")[:80],
                   named=(named or "")[:80], url=(top.get("url") or "")[:120])
        except Exception:
            pass

    # -- RULE 2: the tilt check, judged on the LABEL view, unchanged from before the fix.
    # Deliberately NOT switched over to the measurement - see the docstring. `tilt_readable`
    # is False when the tempo gate's soft band admitted a candidate at a known-different
    # tempo, because a pitch difference between the two sides forges bass_delta outright.
    label_as_posted = (speed_label == "as posted") and not mdir
    if tilt_readable and label_as_posted:
        tilt = abs(top.get("bass_delta") or 0.0)
        if tilt > _TILT_MAX and _tilt_thin(top, title):
            try:
                E.tlog("tilt_thin", 0.0, title=(top.get("title") or "")[:80],
                       bass_delta=round(float(top.get("bass_delta") or 0.0), 2),
                       fp=round(float(top.get("fp") or 0.0), 4), url=(top.get("url") or "")[:120])
            except Exception:
                pass
        elif tilt > _TILT_MAX:
            # The old wording was "clip measured as posted, candidate tilt is X dB off it",
            # which on Get Low printed "measured as posted" on a payload that also said
            # slowed ~0.85x. State the number that was actually measured and nothing else.
            return "candidate tilt is %.1f dB off the clip's own EQ" % tilt
    return None


def _gate_kind(why):
    """Which of the engine's own rules wrote this refusal. Keyed on the fixed sentences the
    gate functions above return, so the page can pick a short word without parsing English."""
    w = why or ""
    if w.startswith("clip plays "):
        return "tempo"
    if w.startswith("candidate is the official release"):
        return "official"
    if w.endswith("candidate titles itself a speed edit"):
        return "speedclaim"
    if w.startswith("candidate tilt is "):
        return "tilt"
    if "time-reversed copy" in w:
        return "null"
    if w.startswith("this upload is the original "):
        return "rendition"
    return "othersong"


def _gate_rows(candidates, verified, rejects, clean_all, measured, base_title,
               gate_label, mdir, reup, res):
    """EVERY ROW CARRIES THE ENGINE'S OWN VERDICT (RANK-DESIGN-2, 2026-09-26).

    The pure gates already run on the whole pool and the null runs on every row the walk
    tries, but only the crown's verdict ever reached the page. So a row the tempo gate calls
    "a different edit of the same recording" still printed 87% under a 43% crown (clip 16),
    and a row that scored 1.000 against its own time-reversed copy printed 90% (clips 44/45):
    58 refused rows printed 50-90% across 26 of 39 shelves. The page now shows a reason chip
    on these rows instead of a figure, and never ranks one against the answer.

    Display only: it reads the walk's own verdicts and changes no crown. When the walk ran,
    every row at or above CORE_KEEP lands in `rejects` or `clean_all`. When it did not (row
    1 under the bar, so nothing is crowned and the list is held), the unpooled branch runs
    the three pure gates for the label only. The null is NOT run here (it downloads), so a
    row carries a "null" verdict only when the walk, or _crown_by_figure, tried it.

    candidates[i] is _cand_row(verified[i]) (built from verified[:6] after the dead-link
    pass), so rows and pool objects line up by index."""
    try:
        ann, src = {}, {}
        for _why, _c in (rejects or {}).values():
            ann[_c.get("url")] = {"kind": _gate_kind(_why), "why": _why}
        for _i, _c, _sv in (clean_all or []):
            if _sv is not None:
                src[_c.get("url")] = float(_sv)
        pooled = bool(rejects) or bool(clean_all)
        for row, vc in zip(candidates, verified or []):
            url = row.get("url")
            if not pooled and (vc.get("core") or 0) >= E.CORE_KEEP and url not in ann:
                _why, _sv = _crown_tempo_mismatch(vc, measured, base_title, res=res)
                if not _why:
                    _why = _crown_contradicts(vc, gate_label, mdir, measured=measured,
                                              tilt_readable=(_sv is None), named=base_title)
                if not _why:
                    _why = _crown_other_song(vc, base_title, reup, res)
                if _why:
                    ann[url] = {"kind": _gate_kind(_why), "why": _why}
                elif _sv is not None:
                    src[url] = float(_sv)
            if url in ann:
                row["gate"] = ann[url]
            elif url in src:
                row["cut_from"] = round(src[url], 4)
        res["gates_on_rows"] = True
    except Exception:
        # A label that cannot be computed must never cost the user the result. Without the
        # flag the page falls back to its own tempo test for every row.
        res.pop("gates_on_rows", None)


# ------------- THE HIGHEST MATCH IS THE MAIN RESULT (task A, rebased as A2 2026-09-27) -------------
# Konnor, 12:54: "ALWAYS put the highest % of match at the top then the second best highest
# %, etc."; 13:13: "The shit I circled is the highest % match (90%) so that one should be the
# actual audio that it scans and finds". Roham: "if a song matches 90%, then we need it to
# rank higher". So the crown is the row with the HIGHEST figure the page prints, and the
# figure has to be honest for that to be safe: a row the engine's own gates refuse prints
# at most 45 (crate.html vmatch), so it can never out-rank a row that passed them (floor
# 50), and only a gate-clean row is ever offered the crown here.
#
# Measured on the GDFR clip Konnor circled (vt.tiktok.com/ZSbFUUDMj, 15:42): the walk crowned
# "Flo Rida - GDFR (slowed + reverd)", whose bass-robust lock reads 1.0326 (3.3% off the
# clip), over "Flo Rida - Gdfr (ft.Sage the Gemini & Lookas) (Slowed + Reverb)", which
# verify's own speed xcorr reads at lag 0 with confidence 0.864 and the lock at 0.9999, i.e.
# dead on the clip's tempo. The walk skipped it only because its vspeed is the bare 1.0 that
# `_tempo_known` reads as "never measured"; crate_engine documents that a confident lag-0
# peak is ALSO exactly 1.0. Speed beats bass (hard rules), so the 90% row is the closer one.
# (That GDFR scan also needed the fast path's speed references to be plain originals, the
# part of task A held back in A2: with the clip measured "as posted" against slowed uploads,
# the speed-claim gate refuses every slowed + reverb row and the list is held.)
_FIG_PITCH = re.compile(r"slow|sped|speed|nightcore|daycore", re.I)
_FIG_EQ_CAP = 0.90          # one leg missed or not measured: never above 90
_FIG_OFF_DROP = 4.0 / 9.0   # across the tempo zone the 90 cap falls to 50 (0.90 x 5/9)
_FIG_FLOOR, _FIG_REF_CAP = 50, 45


def _js_round(x):
    """Math.round, which rounds .5 up. Python's round() is banker's rounding."""
    return int(math.floor(x + 0.5))


def _fig_parts(row, pitched):
    """(f, exact) for one row, exactly as crate.html vmatch() computes them before the
    floor and the refusal halving; (None, False) under CORE_KEEP, where the page prints a
    word instead of a number. `pitched` is the page's CLIP_PITCHED (res["fig_pitched"])."""
    core = row.get("core")
    if core is None or core < E.CORE_KEEP:
        return None, False
    v, sl, tilt = row.get("vspeed"), row.get("slope"), abs(row.get("bass") or 0.0)
    s = abs(math.log2(v)) if (isinstance(v, (int, float)) and v > 0) else None
    if row.get("tempo_unmeasured"):
        s = None
    sl_ok = isinstance(sl, (int, float))
    f, eq_off = min(1.0, core), False
    if s is None:
        f = min(f, _FIG_EQ_CAP)
    elif s > _TEMPO_EXACT:
        t = min(1.0, (s - _TEMPO_EXACT) / (_TEMPO_TOL - _TEMPO_EXACT))
        f = min(f, _FIG_EQ_CAP) * (1.0 - _FIG_OFF_DROP * t)
    elif tilt >= E.BASS_STRIP_GAP or (sl_ok and abs(sl) >= SLOPE_BOOST_GAP):
        eq_off = True
        if pitched:
            f = min(f, _FIG_EQ_CAP)
        else:
            f = min(f, max(0.70, _FIG_EQ_CAP - 0.01 * (tilt - E.BASS_STRIP_GAP))
                    if tilt >= E.BASS_STRIP_GAP else _FIG_EQ_CAP)
    exact = (core >= E.CORE_SAME and s is not None and s <= _TEMPO_EXACT and sl_ok
             and not eq_off)
    if not exact:
        f = min(f, 0.94)
    return f, exact


def _version_figure(row, pitched):
    """The number crate.html's vmatch() prints for a row that PASSED every gate, from the
    same _cand_row fields the page reads (rounded exactly as the page receives them).
    Returns (pct, exact); pct None under CORE_KEEP (the page prints a word there).
    Keep in step with vmatch: a2work/replay.py runs both on every corpus row.

    TASK A2 (2026-09-27), the tempo leg. Inside the 2% band (|log2 v| <= _TEMPO_EXACT) the
    speed agrees. Between the band and the tempo gate's edge (_TEMPO_TOL, about 4.2%) the
    row is the right recording at a slightly different speed, and the figure falls in a
    straight line from the 90 cap at the band edge to 50 at the gate edge, where the gate
    starts calling it a different edit (a refused row counts half, at most 45). So there is
    no cliff at either edge (kyks' crown reads 1.0193, 0.2% inside the band, and a reading
    of 1.021 now moves it less than a point, not six), and speed beats bass: a row inside
    the band with an EQ miss never prints under 70, a row 4% off the clip prints about 55. The old
    3%-per-1% slope let a 3.75%-off row with a higher first-20s core (clip 21's UK Bassline
    Remix, core 0.877, a weak tempo reading) out-print the at-tempo crown (core 0.711).
    `tempo_unmeasured` (verify's speed confidence under 0.10, no lock) is a leg we did not
    measure, which is not a leg that agreed: capped like an EQ miss, never Exact."""
    f, exact = _fig_parts(row, pitched)
    if f is None:
        return None, False
    return (100 if exact else max(_FIG_FLOOR, _js_round(f * 100))), exact


def _legs_figure(row, pitched):
    """The figure the speed and EQ legs alone allow this row: _version_figure with the
    same-recording leg taken as proven (core 1.0)."""
    return _version_figure(dict(row, core=1.0), pitched)[0]


def _level_with(row, crown, pitched):
    """LEVEL WITH THE ANSWER (task A2). `core` under CORE_SAME is read on the first 20s of
    each upload (hard-rules: "Candidates are scored on their FIRST 20s only"), and two
    uploads of one recording land anywhere from 0.6 to 1.0 depending on where their
    matching section sits: clip 21's crown and its UK Bassline row both reach 1.000 in a
    later window (A-verify-round1). So a row under CORE_SAME whose only lead over the answer
    is that score, with speed and EQ legs no better than the answer's, is not measurably
    closer: it takes the crown from nobody and prints level with it. Measured on clip 08:
    "YG - My Hitta ft. Young Jeezy..." sits at the clip's tempo with its EQ inside both gaps
    (core 0.674), "Mally-My Hitta Remix" at the same tempo is 6.6 off on slope (core 0.736);
    the figure alone would have crowned Mally on 0.06 of first-window score.
    True when `row` prints level with `crown` instead of its own higher figure."""
    if crown is None or row is crown or row.get("url") == crown.get("url"):
        return False
    core = row.get("core")
    if core is None or core >= E.CORE_SAME:
        return False
    rl, cl = _legs_figure(row, pitched), _legs_figure(crown, pitched)
    return rl is not None and cl is not None and rl <= cl


def _row_figure(row, pitched, crown_src=None, crown=None):
    """The figure the page prints for ANY row of a gated payload (crate.html vmatch with
    GATED on): a refused row (row["gate"], any kind) counts half and never above 45; the
    upload the clip was re-pitched from keeps its own figure but is never Exact; a row that
    is only ahead of the crown on a first-window score prints level with it (_level_with).
    Written onto every row as `fig`, so the phone and the engine can be compared number
    for number. None when the page prints a word instead."""
    f, exact = _fig_parts(row, pitched)
    if f is None:
        return None
    if (row.get("gate") or {}).get("kind"):
        return min(_FIG_REF_CAP, _js_round((1.0 if exact else f) * 50))
    if row.get("cut_from") or (crown_src and row.get("url") == crown_src):
        pct = 94 if exact else max(_FIG_FLOOR, _js_round(f * 100))
    else:
        pct = 100 if exact else max(_FIG_FLOOR, _js_round(f * 100))
    if crown is not None and _level_with(row, crown, pitched):
        cf = _row_figure(crown, pitched, crown_src=crown_src)
        if cf is not None and pct > cf:
            pct = cf
    return pct


def _fig_label(res, measured, reup, crown, source_v):
    """The clip's speed label the page will read (famSpeed) if `crown` is crowned: the
    label-writing branches that run after the walk, replayed. The page's EQ leg depends on
    it (on a pitched clip the dB scale is not admissible), so the crown is chosen on the
    same label the page will use. `res["fig_pitched"]` carries the choice to the page."""
    lbl = res.get("speed") or "as posted"
    if reup is not None and measured and measured.get("confident") \
            and measured.get("label") == "as posted":
        lbl = "as posted"
    if crown is not None:
        if measured and measured.get("label") != "as posted":
            lbl = measured["label"]
        elif measured and measured.get("confident"):
            pass
        elif source_v is not None:
            lbl = "%s ~%.2fx" % ("slowed" if source_v < 1.0 else "sped up", source_v)
        else:
            et = (crown.get("title") or "").lower()
            t_slow = bool(re.search(r"\b(slowed|slow|daycore)\b", et))
            t_fast = bool(re.search(r"\b(sped|speed ?up|nightcore)\b", et))
            if (t_slow and "slow" not in lbl) or (t_fast and "sped" not in lbl):
                lbl = "slowed" if t_slow else "sped up"
    elif measured and measured.get("label") != "as posted":
        lbl = measured["label"]
    return lbl


# FIG_FP_HOLD (wave 3, 2026-12-13). The figure must not move a crown off a row whose raw fp
# leads the target by a real margin when both cores are saturated. Two uploads at core 1.000 are
# not separated by core (findings/core-saturation.md), but raw chromaprint fp is not saturated
# (findings/mason-exact-mix.md), while the figure's EQ leg on a pitched clip is the weakest
# reading we take. mason: the walk crowns aaron's mashup (fp 0.8225, core 1.0, accuracy.md's
# expected crown) and the EQ leg (90 vs 100) moved it to "How To Dougie Freestyle" (fp 0.704).
# Every recorded figure move (live 7 days, lab and harness tlogs since 2026-09) with both cores
# saturated led by at most 0.029 fp except mason's 0.1185; the AKAI move the owner's correction
# confirms led by 0.006. 0.08 is FP_LEAD, the lead mason-exact-mix measured as real.
FIG_FP_HOLD = os.environ.get("CRATE_FIG_FP_HOLD", "1") != "0"
FIG_FP_HOLD_LEAD = float(os.environ.get("CRATE_FIG_FP_HOLD_LEAD", "0.08"))
FIG_FP_HOLD_CORE = float(os.environ.get("CRATE_FIG_FP_HOLD_CORE", "0.99"))


def _fig_fp_hold(top, cand):
    """True when `top` keeps the crown against `cand` on raw fp (FIG_FP_HOLD): both cores
    >= FIG_FP_HOLD_CORE and top's fp leads cand's by >= FIG_FP_HOLD_LEAD. Needs both fps."""
    if not FIG_FP_HOLD or top is None or cand is None:
        return False
    try:
        tc, cc = float(top.get("core") or 0.0), float(cand.get("core") or 0.0)
        tf, cf = top.get("fp"), cand.get("fp")
        if tf is None or cf is None:
            return False
        return (tc >= FIG_FP_HOLD_CORE and cc >= FIG_FP_HOLD_CORE
                and float(tf) - float(cf) >= FIG_FP_HOLD_LEAD - 1e-9)
    except (TypeError, ValueError):
        return False


# CRATE_CLOSER_SPEED (onesong-1221, Monday 21 December 2026), default OFF. THE ANSWER WAS 1% TO 2%
# OFF THE CLIP'S SPEED WHILE AN UPLOAD AT THE CLIP'S OWN SPEED PASSED EVERY CHECK. speed_exact's
# bucket 0 and the figure both call anything inside about 2% exact, so between two such uploads the
# order is decided by EQ, plays and the figure's other legs. DhGMUCptjnj crowned "FUNK CONTRA" at
# 1.019 (fp 0.955) over the TikTok version at 1.000 (fp 0.966); on DeiVsAYK9pZ the figure moved the
# crown from fp 0.967 at 1.000 to fp 0.929 at 1.010. With the flag on, a crown clearly off the clip's
# speed (more than CLOSER_OFF) gives way to a gate-clean row that reads the clip's own speed
# with a real speed reading, a saturated core, a fingerprint no unrelated song reaches (the wrong
# pairs top out at 0.690) and at most CLOSER_FP_DROP under the crown's. The row still has to beat
# its own time-reversed copy. CLOSER_OFF was one step of verify()'s speed grid (0.96%) until Dg96p0mIZM6
# (Tuesday 22 December 2026): the upload users had voted for, "VUKEINE - SKORN (Ultra Slowed)", reads
# 1.0096 and lost its crown to a re-upload at 1.000. One step is the grid's own error, so it is no reason
# to move. And an upload by the artist or producer named in its title, or by Shazam's artist, keeps the
# crown up to CLOSER_OWN_OFF. The drop is 0.02 because of Dgdb9D1A5r_: "montagem guerreiro (slowed)
# - edit audio" at 1.000 sat 0.060 under the crown, and read whole it is only 0.046 over its reversed
# copy, so nothing proves it. The other six rivals of the week sit from 0.011 under to 0.085 over.
CLOSER_SPEED = os.environ.get("CRATE_CLOSER_SPEED", "0").strip().lower() in ("1", "true", "yes", "on")
CLOSER_OFF = 0.012          # a crown stays unless its speed is more than this off the clip's
CLOSER_OWN_OFF = 0.02       # ...and more than this when the artist or producer uploaded it
CLOSER_ON = 0.005           # the row that may take its place reads the clip's speed within this
CLOSER_FP = 0.75
CLOSER_FP_DROP = 0.02
CLOSER_CONF = 0.30          # verify() writes 1.0 under 0.10 confidence, so 1.0 alone proves nothing


def _own_upload(c, artist=""):
    """Did somebody the title names, or the artist Shazam named, upload `c`? Reads the uploader and
    the SoundCloud account name. "north" on "Skillet - Monster (slowed & reverb)" did not."""
    n = E._norm_name
    title, url = c.get("title") or "", (c.get("url") or "").split("/")
    up = {n(c.get("uploader")), n(url[3]) if len(url) > 4 and "soundcloud.com" in url[2] else ""}
    up = {u for u in up if len(u) >= 3 and not E.EDIT_WORDS.search(u)}
    who = [artist or ""] + E._extract_prod_handles([title]) + re.findall(r"^(.+?)\s[-\u2013\u2014|]\s", title)
    who = {n(w) for x in who for w in re.split(r",|&|/|\bfeat\.?|\bft\.?|\bx\b|\band\b|\bvs\.?", x, flags=re.I)}
    who = {w for w in who if len(w) >= 3 and not E.EDIT_WORDS.search(w)}
    return any(len(u) >= 4 and u in n(title) for u in up) or any(w in u for w in who for u in up)


def _closer_speed(top, source_v, rows, artist=""):
    """-> the (pool_index, cand, source_v) rows that may replace `top`, best fingerprint first."""
    def d(c):
        v = c.get("vspeed_locked")
        if v is None:
            v = c.get("vspeed")
        return round(abs(float(v) - 1.0), 6) if v and float(v) > 0 else None
    try:
        d0 = d(top) if top is not None and source_v is None else None
        if d0 is None or d0 <= (CLOSER_OWN_OFF if _own_upload(top, artist) else CLOSER_OFF):
            return []
        out = []
        for r in rows or []:
            i, c, sv = r
            if sv is not None or c.get("url") == top.get("url"):
                continue
            d1, fp = d(c), float(c.get("fp") or 0.0)
            if (d1 is None or d1 > CLOSER_ON or float(c.get("speed_conf") or 0.0) < CLOSER_CONF
                    or float(c.get("core") or 0.0) < SAME_SOUND_CORE or fp < CLOSER_FP
                    or fp < float(top.get("fp") or 0.0) - CLOSER_FP_DROP):
                continue
            out.append(r)
        return sorted(out, key=lambda r: (-float(r[1].get("fp") or 0.0), r[0]))
    except (TypeError, ValueError):
        return []


def _crown_by_figure(clean_all, top, source_v, shown_urls, pitched_of, null_of):
    """Move the crown to the gate-clean row with the highest figure.

    clean_all  [(pool_index, cand, source_v)] - every row that passed the pure gates and
               the walk's own null
    top        the walk's pick (None when it crowned nothing)
    pitched_of f(cand, source_v) -> bool, the page's CLIP_PITCHED if that row is crowned
    null_of    f(cand) -> refusal sentence or None: the time-reversed copy of that row
               scores at least as high as the row itself (run at every core here, see
               _time_reversed_null's floor)
    Returns (top, source_v, info). A crown moves only to a STRICTLY higher figure, so every
    tie keeps the engine's pick (rank_key, the fp lead, the tempo-band pick, bass_off,
    plays). Only rows on screen compete: a hidden row cannot sit above the answer. A
    candidate is taken only when it is still the highest under the label its own crowning
    would write, and only when its time-reversed copy scores below it: a row whose match
    survives being played backwards shows no evidence of the recording, so it never
    overrides the engine. It is refused instead (info["null"]), and prints as a refused
    row, so it cannot sit above the answer either."""
    info = {"moved": False, "tried": [], "null": []}
    rows = [(i, c, sv, _cand_row(c)) for i, c, sv in (clean_all or [])
            if c.get("url") in shown_urls]
    if not rows:
        return top, source_v, info

    refused = set()      # rows that failed the time-reversed check in this loop

    def figs(p):
        return {r[1].get("url"): (_version_figure(r[3], p)[0] or -1) for r in rows
                if r[1].get("url") not in refused}

    p0 = pitched_of(top, source_v)
    f0 = figs(p0)
    cur = ((_version_figure(_cand_row(top), p0)[0] or -1) if top is not None else -1)
    info["from"] = {"title": (top or {}).get("title"), "fig": cur, "pitched": p0}
    order = sorted(rows, key=lambda r: (-f0[r[1].get("url")], r[0]))
    for i, c, sv, _row in order:
        if f0[c.get("url")] <= cur:
            break
        if top is not None and c.get("url") == top.get("url"):
            continue
        if _fig_fp_hold(top, c):
            # saturated pair, the pick's raw fp leads by a real margin: the figure's legs
            # do not outweigh the fingerprint (FIG_FP_HOLD)
            info.setdefault("fp_hold", []).append(
                {"title": c.get("title"), "fp": c.get("fp"), "top_fp": top.get("fp")})
            continue
        if top is not None and _level_with(_row, _cand_row(top), p0):
            # ahead only on the first-window score: it prints level with the pick instead
            info.setdefault("level", []).append(c.get("title"))
            continue
        p1 = pitched_of(c, sv)
        f1 = figs(p1)
        mine = f1[c.get("url")]
        # still the highest once crowned: under its own label, and with every other row
        # printed as it would be under this crown (level rows included)
        if any(f > mine for u, f in f1.items()
               if u != c.get("url") and not _level_with(
                   next(r[3] for r in rows if r[1].get("url") == u), _row, p1)):
            info["tried"].append({"title": c.get("title"), "why": "not highest under its own label"})
            continue
        _t = time.time()
        why = null_of(c)
        info.setdefault("null_secs", []).append(round(time.time() - _t, 2))
        if why:
            info["null"].append({"i": i, "title": c.get("title"), "why": why})
            refused.add(c.get("url"))
            continue
        info.update(moved=True, to={"title": c.get("title"), "fig": mine, "pitched": p1})
        return c, sv, info
    return top, source_v, info


def _write_figs(res):
    """TRUTH ON SCREEN (task A2): every row carries the figure the engine ranked it on,
    `fig`, computed by _row_figure from the same fields and the same `fig_pitched` the page
    reads. crate.html computes its own (vmatch) and never reads this, so a sweep can
    compare the two number for number. Display only; any failure leaves the rows as they
    were."""
    try:
        if not res.get("gates_on_rows"):
            return
        ex = res.get("exact") or {}
        src_url = ex.get("url") if res.get("crown_is_source") else None
        _rd = res.get("rendition") or {}
        _fam = (_rd.get("speed_vs_source") if _rd.get("of_song") else res.get("speed")) or ""
        _lbl_pitched = bool(_FIG_PITCH.search(_fam))
        if isinstance(res.get("fig_pitched"), bool):
            pitched = res["fig_pitched"]
            if pitched != _lbl_pitched:
                # the crown was chosen on _fig_label's replay of the label code; say so if
                # the label that was actually written disagrees with it
                E.tlog("fig_pitched_mismatch", 0.0, fig=pitched, label=_fam[:40])
        else:
            pitched = _lbl_pitched      # what the page falls back to without the flag
        rows = list(res.get("candidates") or [])
        if ex and all(r is not ex for r in rows):
            rows.append(ex)
        for r in rows:
            r["fig"] = _row_figure(r, pitched, crown_src=src_url, crown=(ex or None))
    except Exception as _ex:
        E.tlog("write_figs", 0.0, error=type(_ex).__name__)


# ------------- THE CLOSEST VERSION, ON EVERY SCAN THAT NAMES A SONG (FIX 7, issue #13) -------------
# Konnor: "Whenever a song is identified, a closest version card must be shown ... If no candidate
# can be confirmed as the same audio ... show ... the identified song itself (the original
# release) as the closest version we found. Do not promote a different song as if it were the
# same audio." Measured on vt.tiktok.com/ZSgH4vvMH (Lil Peep "nuts"): six uploads came back, five
# of them nuts at 8-20% off the clip's speed (core 0.74-1.00, refused for tempo) and one a
# different mashup (refused, fp 0.596), so nothing was crowned and the page fell back to "Normal
# speed. No upload of this exact version found yet." This names the card for every found answer
# and logs why, display only: it never changes the crown, the rows or their figures.
#   crown   the crowned upload, as today
#   upload  no crown: the row with the highest figure (`fig`, the number the card prints) among
#           rows the audio ties to this recording (_closest_usable); ties go to the smaller speed
#           gap, then core, then plays
#   song    no such row: the identified song itself
# FIX 8 (issue #14): when the crown is the SOURCE (res["crown_is_source"], the plain upload the
# clip was re-pitched from), the page shows it under "The recording this clip was cut from" and
# the pick above runs as if nothing were crowned, over every row but that one. `source` on the
# pick names it, and the log says `source_only` when no other upload could stand.
_CLOSEST_NOT_SAME = ("othersong", "null")


# THE TITLE MUST NAME THE SONG, NOT JUST CONTAIN ITS WORD (re-test 2026-11-04, test box). On kyks
# (Shazam: "Three (Slowed)") the card picked "Animal Ive Become- Three Days Of Grace Slowed" at 25%:
# core 1.000 (super slowed audio saturates core, findings/core-saturation.md), refused only for
# tempo, and the old test passed it because "three" sits inside the band's name. "ACT A DAMN FOOL
# - THREE 6 MAFIA" and "Three Days Grace - Gone Forever" passed too. Now a row stands only when one
# part of its title (split at " - ", "|", "//", " x ", "vs", "+", "&", every bracket on its own) is
# the song's own words and nothing else, once edit tags, a featured or producer credit and the
# artist's name are taken out. Core alone, however high, no longer puts a row on the card. The page
# mirrors this rule (crate.html clStands, CL_SKIP = _CLOSEST_TAGS; test_closest_pick checks both).
_CLOSEST_TAGS = frozenset(_OTHER_SONG_SKIP | {
    "speed", "slow", "perfectly", "super", "reverbed", "boost", "bassboosted", "looped",
    "remastered", "remaster", "acoustic", "live", "lyric", "visualizer", "kbps", "mp3", "yt1s",
    "chopped", "screwed", "ver"})
_CLOSEST_SPLIT = re.compile(r"\s*[-–—|~]+\s+|\s+[-–—|~]+\s*|//|\s(?:x|vs\.?|versus|\+|&)\s")
_CLOSEST_CREDIT = re.compile(r"\b(?:ft|feat|featuring|prod)\b.*$")


def _closest_words(s, song=()):
    """3+ letter words of `s`, apostrophes dropped (wouldn't = wouldn’t = wouldnt), folded to
    ASCII, edit tags out. CRATE_NATIVE_NAMES: plus its words in other alphabets, read only when
    the song's words (`song`) have some too, or when `s` is the song's own name (song=None)."""
    nat = E.nn_words(s, song)
    s = unicodedata.normalize("NFKD", (s or "").replace("'", "").replace("’", "")).lower()
    s = s.encode("ascii", "ignore").decode()
    return {w for w in re.findall(r"[a-z0-9]+", s) if len(w) >= 3 and w not in _CLOSEST_TAGS} | nat


def _closest_song_words(base_song):
    """The identified song's own words: its title without the bracketed parts."""
    return _closest_words(re.sub(r"[\(\[\{].*?[\)\]\}]", " ", base_song or ""), None)


def _closest_names_song(title, song_words, artist_words=()):
    """True when one part of `title` is exactly the song's words (see above)."""
    if not song_words:
        return False
    drop = set(artist_words or ()) - set(song_words)
    # NFKC for a song named in another alphabet: NFKD splits its letters from their marks
    t = unicodedata.normalize("NFKC" if any(E.nn_has(w) for w in song_words) else "NFKD",
                              title or "").lower().replace("×", " x ")
    parts = re.findall(r"[\(\[\{]([^\)\]\}]*)[\)\]\}]", t)
    body = re.sub(r"[\(\[\{][^\)\]\}]*[\)\]\}]", " ", t)
    for chunk in [body] + parts:
        for seg in _CLOSEST_SPLIT.split(" %s " % chunk):
            if (_closest_words(_CLOSEST_CREDIT.sub(" ", seg), song_words) - drop) == song_words:
                return True
    return False


# A SAME-TITLED SONG BY SOMEONE ELSE (re-test 2026-11-04). On Big League (IG DeE4Gy2xjUN, Lil Baby &
# 42 Dugg) the card picked "Big league.     Prosper x Tokyo" (uploader Prosper Thegod) at 17%: core
# 0.622, refused only for tempo. Shazam calls that upload Metizone "Nova Spiral", another song, and
# a third row on the same clip ("Big Baby Tape ... FIZZYBREW", Shazam: PHARAOH "Шипучка") read core
# 0.711. Core between CORE_KEEP and CORE_SAME is not proof of the song on its own, so below
# CORE_SAME the title or uploader must also name the identified artist (every word of one of the
# names in the credit).
_CLOSEST_ARTIST_SPLIT = re.compile(r"\s*(?:,|&|/|\bx\b|\band\b|\bfeat\b\.?|\bft\b\.?|\bwith\b)\s*")


def _closest_artist_names(base_artist, song=()):
    """The credit's names, each as its word set: "Lil Baby & 42 Dugg" -> [{lil, baby}, {dugg}]."""
    t = unicodedata.normalize("NFKC" if any(E.nn_has(w) for w in song) else "NFKD",
                              base_artist or "").lower()
    return [w for w in (_closest_words(p, song) for p in _CLOSEST_ARTIST_SPLIT.split(t)) if w]


def _closest_artist_named(r, artist_names):
    hay = _closest_words("%s %s" % (r.get("title") or "", r.get("uploader") or ""),
                         {w for n in artist_names or () for w in n})
    return any(n <= hay for n in artist_names or ())


def _closest_usable(r, song_words, artist_words=(), artist_names=()):
    """Can this row stand as the closest version? Only an upload tied to the identified recording:
    core at CORE_KEEP or above (the card prints a figure for it, not a word), no engine verdict
    that it is another song or texture only, a title that names the song (_closest_names_song),
    and below CORE_SAME the artist named too (_closest_artist_named). A refusal for tempo, EQ, a
    speed-edit title or an official release still says "this recording, another version", so
    those rows can stand."""
    core = r.get("core")
    if not isinstance(core, (int, float)) or core < E.CORE_KEEP:
        return False
    if ((r.get("gate") or {}).get("kind") or "") in _CLOSEST_NOT_SAME:
        return False
    if not _closest_names_song(r.get("title"), song_words, artist_words):
        return False
    return core >= E.CORE_SAME or _closest_artist_named(r, artist_names)


# ---- CRATE_CLOSEST_PROVEN (othersong-1221): THE CARD NAMES A FINGERPRINT-PROVEN UPLOAD FIRST -------
# "Outside" (ig DgMMsLNuzm1, Konnor X + "none of these", Sun 20 Dec 2026). The reel plays
# "outside (mylancore remix)" at 0.892x: Italo7's copy verified at core 1.000, fp 0.902 (reversed
# 0.603). It ranked 8th, past the 6 rows the page gets, under rows at the clip's speed whose core
# saturated on arr alone, and the card named another song called Outside (core 1.000, fp 0.533).
# Live 16-21 Dec: 23 of 237 uncrowned hunts showed a row at fp <= 0.62, or only the song, over an
# upload at fp >= 0.70. With this flag, on a hunt with no crown:
#   - the best proven row (core >= CORE_SAME, raw fp >= CLOSEST_PROVEN_FP, refused for tempo, EQ or
#     a speed title only, its title naming the song) joins the shown list when it sat past row 6;
#   - _closest_pick chooses among proven rows when there is one, and only while today's pick sits
#     at or under the unrelated-song level (E.FP_FLOOR). Over it the card already names this song,
#     and a proven copy may be further off in speed: ig Dg-cZILPvdb on the test box, card fp 0.6818
#     at 0.842x against a proven copy at 1.332x.
# Never on a clip the audio confirmed holds two songs: there a proven upload of ONE song would push
# the mashup's own upload off the card. Display only: no crown, no rank and no row's figure changes.
# Off by default.
CLOSEST_PROVEN = os.environ.get("CRATE_CLOSEST_PROVEN", "0").strip().lower() not in ("", "0", "false", "off", "no")
CLOSEST_PROVEN_FP = float(os.environ.get("CRATE_CLOSEST_PROVEN_FP", 0.70))
_CLOSEST_PROVEN_KINDS = ("tempo", "tilt", "speedclaim")


def _fp_proven(core, fp):
    return (isinstance(core, (int, float)) and isinstance(fp, (int, float)) and not isinstance(fp, bool)
            and core >= E.CORE_SAME and fp >= CLOSEST_PROVEN_FP)


def _fp_related(fp):
    """The row's raw fp sits over the unrelated-song level, so it may well be this recording."""
    return isinstance(fp, (int, float)) and not isinstance(fp, bool) and fp > E.FP_FLOOR


def _show_proven_row(candidates, rejects, base_song, base_artist):
    """Append the best proven row that sits past the shown rows (see above). -> its url or None."""
    sw, aw = _closest_song_words(base_song), _closest_words(base_artist)
    shown = {r.get("url") for r in candidates}
    best = None
    for _i, (why, c) in (rejects or {}).items():
        if (c.get("url") in shown or _gate_kind(why) not in _CLOSEST_PROVEN_KINDS
                or not _fp_proven(c.get("core"), c.get("fp"))
                or not _closest_names_song(c.get("title"), sw, aw)):
            continue
        if best is None or c["fp"] > best[0]["fp"]:
            best = (c, why)
    if best is None:
        return None
    row = _cand_row(best[0])
    row["gate"] = {"kind": _gate_kind(best[1]), "why": best[1]}
    candidates.append(row)
    return row["url"]


def _closest_key(r):
    fig = r.get("fig")
    v = r.get("vspeed")
    gap = (abs(math.log2(v)) if isinstance(v, (int, float)) and v > 0 and not r.get("tempo_unmeasured")
           else 9.0)
    return (-(fig if isinstance(fig, (int, float)) else -1), round(gap, 4),
            -float(r.get("core") or 0), -int(r.get("plays") or 0))


def _closest_pick(res, where="hunt"):
    """res["closest"] = {kind, url, title, fig, why} for a found answer (see above), and one
    `closest_pick` log row with every row's core, figure, speed, verdict and whether it could
    stand. Never fatal."""
    try:
        if res.get("result") != "found" or not res.get("base_song"):
            return
        ex = res.get("exact") or None
        rows = [r for r in (res.get("candidates") or []) if isinstance(r, dict) and r.get("url")]
        sw = _closest_song_words(res.get("base_song"))
        aw = _closest_words(res.get("base_artist"), sw)
        an = _closest_artist_names(res.get("base_artist"), sw)
        ok = [r for r in rows if _closest_usable(r, sw, aw, an)]
        src = None
        if ex and res.get("crown_is_source") and ex.get("url") and not res.get("crown_is_edit"):
            # FIX 8 (issue #14): a source crown is the recording the clip was cut from, not a
            # version of the edit, so it gets its own card and the closest version card names
            # the best OTHER upload tied to this recording; with none, the song itself.
            src = {"url": ex.get("url"), "title": ex.get("title"), "fig": ex.get("fig")}
            ok = [r for r in ok if r.get("url") != ex.get("url")]
            ex = None
        if CLOSEST_PROVEN and not ex and not res.get("mashup"):
            _pv = [r for r in ok if _fp_proven(r.get("core"), r.get("fp_raw"))]
            if _pv and not _fp_related(sorted(ok, key=_closest_key)[0].get("fp_raw")):
                ok = _pv
        if ex and (ex.get("url") or ex.get("title")):
            pick = {"kind": "crown", "url": ex.get("url"), "title": ex.get("title"),
                    "fig": ex.get("fig"), "why": "the crowned upload"}
        elif ok:
            c = sorted(ok, key=_closest_key)[0]
            gk = (c.get("gate") or {}).get("kind")
            pick = {"kind": "upload", "url": c.get("url"), "title": c.get("title"), "fig": c.get("fig"),
                    "why": "highest figure of %d upload%s tied to this recording%s" % (
                        len(ok), "" if len(ok) == 1 else "s",
                        (", not crowned (%s)" % gk) if gk else "")}
        else:
            pick = {"kind": "song", "url": None, "title": res.get("base_song"), "fig": None,
                    "why": ("none of %d uploads is tied to this recording" % len(rows)) if rows
                           else "no upload came back"}
        if src is not None:
            pick["source"] = src
            pick["why"] += "; the crown is the recording this clip was cut from"
        res["closest"] = pick
        E.tlog("closest_pick", 0.0, where=where, url=res.get("url"), kind=pick["kind"],
               title=(pick.get("title") or "")[:80], chosen=pick.get("url"), fig=pick.get("fig"),
               why=pick["why"], n=len(rows), usable=len(ok),
               source=(src or {}).get("url"), source_only=bool(src is not None and pick["kind"] == "song"),
               rows=[[(r.get("title") or "")[:50], r.get("core"), r.get("fig"), r.get("vspeed"),
                      (r.get("gate") or {}).get("kind"), any(r is o for o in ok)] for r in rows[:12]])
    except Exception as _ex:
        E.tlog("closest_pick", 0.0, where=where, error=type(_ex).__name__)


# ---- CRATE_RESPED_LEAD (play-1218): THE REEL PLAYS A REAL UPLOAD AT ANOTHER SPEED ----
# 9 of the 37 misses voted 10-18 Dec were reels whose creator re-sped (or re-EQ'd) an upload
# themselves, so no upload at the clip's own speed exists (STRUCT DgxKLPYRpaM / DgxpYCrtPI5: every
# "TikTok version" upload reads 0.803x; It Ain't Me DfDH-DYIgnD 0.702x of the official; Cinnamon Girl
# Dgmh3vPoFEE, the "(slowed)" upload at 0.909x, core 1.000 fp 0.739 in the lab; Heroes Tonight
# DhBZUlkgKzC, 8-10 dB more bass than every release; the Herdplatte pick DgoRj7poKPc, the
# voter's own upload at 0.826x, core 1.000 fp 0.762). The card then named the base song with a
# speed guess ("STRUCT (slowed ~0.71x)") and users X'd it. With this flag the card leads with
# that real upload and says how the reel plays it ("This reel plays it at 0.80x").
# A row leads only when:
#   - no upload was crowned (or the crown is only the source recording and this row's raw fp
#     beats it): a crown is never moved;
#   - the engine refused it for tempo or EQ alone (gate kind "tempo" / "tilt"), so the audio says
#     "this recording, another speed or EQ", and the tempo was measured;
#   - core >= CORE_SAME and raw fp >= RESPED_FP (0.70; every wrong pair of 576 read <= 0.613),
#     or >= RESPED_FP_UNTITLED (0.75) when its title does not name the song (the Herdplatte pick
#     "We Like To Party - Slowed Tiktok Version ..." names no "Herdplatte");
#   - for tempo, |log2 v| > 0.03 (another speed, the crown gate's own 2%), and the clip itself
#     measured slowed or sped up (a clip at its own speed is the plain song, not a re-sped upload),
#     and the reel does not undo the upload's own speed word (a "Slowed" upload the reel plays 1.23x
#     faster is another edit: help_urself ZPFS798od, a right-voted song card, play-1218 pass B).
# Highest raw fp wins; a row within 0.03 fp of it at a smaller speed gap is preferred (a creator
# nudges the nearest upload more often than they re-speed a far one). Display only: no crown,
# no rank, no store strength changes (closest.fig stays the row's own figure).
# off (default) | measure (log `resped_lead`, payload unchanged) | on (payload carries it).
RESPED_LEAD = (os.environ.get("CRATE_RESPED_LEAD") or "off").strip().lower()
RESPED_FP = float(os.environ.get("CRATE_RESPED_FP") or 0.70)
RESPED_FP_UNTITLED = float(os.environ.get("CRATE_RESPED_FP_UNTITLED") or 0.75)
RESPED_OFF = 0.03
RESPED_NEAR = 0.03
_RSP_SLOW = re.compile(r"\b(slow(?:ed)?|daycore|super ?slowed|ultra ?slowed)\b", re.I)
_RSP_FAST = re.compile(r"\b(sped ?up|speed ?up|nightcore|faster)\b", re.I)


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _resped_line(rate, bass):
    """The one line the card says (owner's call on the words; see the play-1218 report)."""
    if rate is not None:
        return "This reel plays it at %.2fx" % rate
    return "This reel plays it with %s bass" % ("more" if (bass or 0) > 0 else "less")


def _resped_pick(res):
    """-> (row, info) for the upload the reel plays at another speed or EQ, or (None, why)."""
    if res.get("result") != "found" or not res.get("base_song"):
        return None, "not found"
    ex = res.get("exact") or None
    src_crown = bool(ex and res.get("crown_is_source"))
    if ex and (ex.get("url") or ex.get("title")) and not src_crown:
        return None, "crowned"
    rows = [r for r in (res.get("candidates") or []) if isinstance(r, dict) and r.get("url")]
    sw = _closest_song_words(res.get("base_song"))
    aw = _closest_words(res.get("base_artist"), sw)
    as_edit = bool(re.search(r"slow|sped|speed", res.get("speed") or "", re.I))
    ok = []
    for r in rows:
        if src_crown and r.get("url") == ex.get("url"):
            continue
        kind = (r.get("gate") or {}).get("kind")
        core, fp, v = r.get("core"), r.get("fp_raw"), r.get("vspeed")
        if kind not in ("tempo", "tilt") or not _num(core) or core < E.CORE_SAME or not _num(fp):
            continue
        named = _closest_names_song(r.get("title"), sw, aw)
        if fp < (RESPED_FP if named else RESPED_FP_UNTITLED):
            continue
        if r.get("tempo_unmeasured") or not _num(v) or v <= 0:
            continue
        gap = abs(math.log2(v))
        if kind == "tempo" and gap <= RESPED_OFF:
            continue
        if kind == "tempo" and not as_edit:
            continue        # a clip at its own speed is the plain song: an off-speed upload never leads
        if kind == "tempo":
            _t = unicodedata.normalize("NFKC", r.get("title") or "")
            _sl, _fa = bool(_RSP_SLOW.search(_t)), bool(_RSP_FAST.search(_t))
            if _sl != _fa and ((_sl and v > 1) or (_fa and v < 1)):
                continue    # the reel undoes the upload's own speed word: another edit, not this one re-sped
        ok.append((r, kind, gap, named))
    if not ok:
        return None, "no row (%d rows)" % len(rows)
    top = max(float(x[0]["fp_raw"]) for x in ok)
    near = [x for x in ok if float(x[0]["fp_raw"]) >= top - RESPED_NEAR]
    r, kind, gap, named = sorted(near, key=lambda x: (round(x[2], 4), -float(x[0]["fp_raw"])))[0]
    if src_crown:
        sfp = ex.get("fp_raw")
        if _num(sfp) and sfp >= r["fp_raw"]:
            return None, "source crown fp %.3f >= %.3f" % (sfp, r["fp_raw"])
    rate = round(float(r["vspeed"]), 2) if kind == "tempo" else None
    info = {"url": r.get("url"), "title": r.get("title"), "uploader": r.get("uploader"),
            "source": r.get("source"), "kind": kind, "rate": rate,
            "dir": (None if rate is None else ("slower" if rate < 1 else "faster")),
            "bass": r.get("bass"), "fp": r.get("fp_raw"), "core": r.get("core"),
            "named": bool(named), "line": _resped_line(rate, r.get("bass")),
            "over_source": bool(src_crown)}
    return r, info


def _resped_lead(res, where="hunt"):
    """CRATE_RESPED_LEAD: res["closest"] becomes the re-sped upload with closest["resped"] = the
    line the card leads with (see above). measure: logged only. Never fatal."""
    if RESPED_LEAD not in ("measure", "on"):
        return
    try:
        r, info = _resped_pick(res)
        if r is None:
            if res.get("result") == "found" and info not in ("crowned", "not found"):
                E.tlog("resped_lead", 0.0, mode=RESPED_LEAD, where=where, url=res.get("url"),
                       fired=False, why=info)
            return
        E.tlog("resped_lead", 0.0, mode=RESPED_LEAD, where=where, url=res.get("url"), fired=True,
               chosen=info["url"], title=(info["title"] or "")[:80], kind=info["kind"],
               rate=info["rate"], fp=info["fp"], core=info["core"], named=info["named"],
               over_source=info["over_source"],
               was=(res.get("closest") or {}).get("url"), speed=res.get("speed"))
        if RESPED_LEAD != "on":
            return
        cl = dict(res.get("closest") or {})
        src = cl.get("source")
        res["closest"] = {"kind": "upload", "url": r.get("url"), "title": r.get("title"),
                          "fig": r.get("fig"), "resped": info,
                          "why": "the reel plays this upload %s" % (
                              ("at %.2fx" % info["rate"]) if info["rate"] is not None
                              else "with %s bass" % ("more" if (info.get("bass") or 0) > 0 else "less"))}
        if src:
            res["closest"]["source"] = src
    except Exception as _ex:
        E.tlog("resped_lead", 0.0, where=where, error=type(_ex).__name__)


# ------------- SIMILAR EDITS (CRATE_DIR_ALIGN, closest-only redesign) -------------
# find_edit's lane hands back result["similar_edits"] (crate_engine DIR_ALIGN): uploads whose
# matching SECTION it found later in the upload, on two clip windows at one speed, a few percent
# off the clip (Usher / Ttraamat "Yeah! (Slowed&Reverbed)" runs about 7% faster than the clip).
# They are NEVER crowned and never reach the version list, the gates, the walk, the figure pick,
# corrections, the rows' figures or anything else the crown is computed from: _similar_edits runs
# after the payload is final and only ADDS res["similar_edits"], so a scan without one is
# byte-identical to the scan without the lane. A reading the crown bar would have refused says so
# in `reason`; it does not stop the listing, since nothing is crowned from it.
_SIMILAR_WHY = {
    "rev": "its matching section beat its own reversed audio, though not by enough to prove the "
           "recording",
    "lock": "two speed readings on its matching section disagree",
    "rev+lock": "its matching section beat its own reversed audio, though not by enough to prove "
                "the recording, and two speed readings on it disagree",
}


def _similar_speed(r):
    """The row's tempo against the clip: the bass-robust lock on its section, else the lane's."""
    v = r.get("vspeed_locked")
    if v is None:
        v = r.get("vspeed")
    try:
        v = float(v or 0)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _similar_note(r):
    """'this upload runs about N% faster/slower than the clip' (verify's speed is the CLIP's tempo
    against the upload, so v 0.9353 = the upload runs 1/v = about 7% faster)."""
    v = _similar_speed(r)
    if v is None:
        return None
    if abs(math.log2(v)) <= _TEMPO_EXACT:
        return "this upload runs at the clip's speed"
    return ("this upload runs about %.0f%% %s than the clip"
            % (abs(1.0 - 1.0 / v) * 100.0, "slower" if v > 1.0 else "faster"))


def _similar_tempo_ok(r, m_speed, base_title):
    """TEMPO DIRECTION, the reader's last safety check: the upload's own tempo against the master
    (m_speed / v) has moved off 1.0, by more than _TEMPO_TOL, in the direction its title claims
    (crate_engine._fast_edit_claim, the lane's own words). `m_speed` is the clip's speed against
    the master. A "(Slowed + Reverb)" upload that really plays at the master's tempo, or faster,
    is the original relabelled and is not listed (v 0.94 on a 0.94x clip is an upload at 1.000x).
    Usher / Ttraamat: m 0.84 (phase 1) or 0.7022 (measured), v 0.9342 -> 0.90x / 0.75x, slowed."""
    try:
        v = _similar_speed(r)
        if not m_speed or float(m_speed) <= 0 or v is None:
            return False
        cdir = "slowed" if float(m_speed) < 1.0 else "sped up"
        if not E._fast_edit_claim(r.get("title") or "", cdir, base_title):
            return False
        u = math.log2(float(m_speed) / v)
        return u < -_TEMPO_TOL if cdir == "slowed" else u > _TEMPO_TOL
    except Exception:
        return False


def _similar_edits(res, edit, measured, edit_label, base_title):
    """Attach find_edit's similar edits to a FINISHED payload as res["similar_edits"], a list of
    {title, url, source, uploader, art, figure, note, reason, aligned_at, speed}. Reads `res`
    and writes nothing but that one key. Listed only on a "found" result whose speed is a
    tempo (not CRATE_TEMPO_KEPT's pitch-kept clip), never a url already on screen (the crown or a
    version row), and only when the upload's own tempo moved in its title's direction
    (_similar_tempo_ok, against the confident measurement, else phase 1's own ratio). `figure` is
    the refused-row figure the page prints for a version it ruled out (half, never above 45),
    and always under the crown's own figure. Display only; any failure lists nothing."""
    try:
        rows = (edit or {}).get("similar_edits") or []
        if not rows:
            return
        if res.get("result") != "found" or res.get("pitch_kept"):
            E.tlog("similar_edits", 0.0, n=len(rows), listed=[],
                   skipped="result %s pitch_kept %s" % (res.get("result"), res.get("pitch_kept")))
            return
        m = (measured or {}).get("speed") if (measured or {}).get("confident") else None
        m = m or _phase1_speed(edit_label)
        ex = res.get("exact") or None
        shown = {c.get("url") for c in (res.get("candidates") or [])}
        _rd = res.get("rendition") or {}
        _fam = (_rd.get("speed_vs_source") if _rd.get("of_song") else res.get("speed")) or ""
        pitched = (res["fig_pitched"] if isinstance(res.get("fig_pitched"), bool)
                   else bool(_FIG_PITCH.search(_fam)))
        cap = None
        if ex:
            shown.add(ex.get("url"))
            cap = _row_figure(ex, pitched,
                              crown_src=(ex.get("url") if res.get("crown_is_source") else None))
        out, skipped = [], []
        for r in rows:
            u = r.get("url")
            if not u or u in shown:
                skipped.append([(r.get("title") or "")[:60], "on screen"])
                continue
            if not _similar_tempo_ok(r, m, base_title):
                skipped.append([(r.get("title") or "")[:60], "tempo direction"])
                continue
            row = _cand_row(r)
            fig = _row_figure(dict(row, gate={"kind": "similar"}), pitched)
            if fig is not None and cap is not None:
                fig = min(fig, cap - 1)
            shown.add(u)
            out.append({"title": row.get("title"), "url": u, "source": row.get("source"),
                        "uploader": row.get("uploader"), "art": row.get("art"), "figure": fig,
                        "note": _similar_note(r),
                        "reason": _SIMILAR_WHY.get(r.get("reason") or ""),
                        "aligned_at": r.get("seek_at"), "speed": row.get("vspeed")})
        out = out[:getattr(E, "DIR_ALIGN_MAX", 3)]
        if out:
            res["similar_edits"] = out
        E.tlog("similar_edits", 0.0, n=len(rows), m=m,
               listed=[[o["title"][:60] if o.get("title") else "", o["note"], o["figure"]]
                       for o in out], skipped=skipped)
    except Exception as _e:
        res.pop("similar_edits", None)
        try:
            E.tlog("similar_edits", 0.0, error=type(_e).__name__)
        except Exception:
            pass


def _official_refs(src, base_title, base_artist, prefix="om"):
    """Plain, normal-speed "official audio" uploads of the base song, confirmed by the
    bass-robust high-pass lock as the same recording as the clip.

    Lifted VERBATIM out of the fallback arm of the speed block in _phase2 so it can be
    started before the edit hunt instead of after it. Same two queries, same title
    filter, same 5-row download head, same confirm_ref check, so the ref set it returns
    is the one that arm has always produced.

    A speed measured against a DIFFERENT song is a made-up number, which is why
    confirm_ref and not verify.core is the gate here: on a heavily bass-boosted or
    reverbed clip core collapses on the clean master and would drop every ref.

    Returns a list, or None if it threw. None is NOT the same as []: in the serial
    version this arm sat inside the speed block's own try, so anything raising in here
    abandoned the whole measurement rather than measuring against a short ref set. The
    caller reproduces that, so the number cannot move on a failure either.
    """
    try:
        core_t = re.sub(r"[\(\[].*?[\)\]]", "", base_title).strip() or base_title
        offs = E.search_edits(["%s %s official audio" % (base_artist, core_t),
                               "%s %s audio" % (base_artist, core_t)], 4)
        pick = [c for c in offs
                if core_t.lower() in (c.get("title") or "").lower()
                and not E.EDIT_WORDS.search(c.get("title") or "")
                and not E.OTHER_RENDITION.search(c.get("title") or "")][:5]
        if not pick:
            return []
        with ThreadPoolExecutor(max_workers=5) as ex:
            got = [p for p in ex.map(
                lambda ic: E.dl_clip(ic[1]["url"],
                                     os.path.join(src["tmp"], "%s%d.wav" % (prefix, ic[0]))),
                list(enumerate(pick))) if p]
        if not got:
            return []
        with ThreadPoolExecutor(max_workers=min(5, len(got))) as _cex:
            _ok2 = list(_cex.map(
                lambda p: speed_from_master.confirm_ref(src["audio"], p), got))
        return [p for p, o in zip(got, _ok2) if o]
    except Exception:
        return None


# ---- A SHAZAM CREDIT THAT IS ITSELF A RE-UPLOAD -----------------------------------------
# Shazam's catalogue holds the slowed / sped-up / tekk copies that mills distribute, and on
# a pitched clip it often answers with one of THOSE instead of the recording they copied.
# 7 of 43 clips in the 2026-09-24 batch: "Doubt (Slowed) - Magix" (twenty one pilots),
# "Outside (Sped Up) - skyemane & AIDEN MUSIC" and "Outside (卡点变速版) - 莹酱" (Calvin
# Harris), "Fearless (Slowed) - Riley B" (Lost Sky), "Welcome to St. Tropez (DJ Antoine vs.
# Mad Mark Radio Edit slowed) - velours" (DJ Antoine), "Blank Space (Slowed) - Lethargic
# Sounds & slowed songs" (Taylor Swift), "BOSS BITCH TEKK (Super Slowed) - wharoxmane"
# (Doja Cat) and "BK BACK (feat. Baby Kia) [Slowed] - CRASH OUTS" (Baby Kia). The iTunes
# catalogue lists velours, 42RAIN, wharoxmane and skyemane as accounts that release
# nothing but slowed / sped / tekk copies. Every speed fact was then relative to the COPY:
#   - phase 1 printed the sweep's label, which is the clip against the copy. A straight
#     hit on a slowed copy read "as posted" on a clip that is slowed.
#   - the speed references were searched under the re-upload's name, which finds copies.
#     Clip 25 (ShazamKit run) read "sped up ~1.06x" off one reference at 1.0613, the exact
#     ratio the clip reads against fw.jona913's "Welcome to St tropez slowed", on a clip the
#     blind review puts at ~0.85x slowed (Roham: the crowned slowed upload was "too slow").
#     The shazamio run read 0.8502 off one reference; the same velours query today returns
#     a single pick, DJ Antoine's official video.
#   - _reconcile_single_ref took the sweep's ratio as a witness, so a correct reading
#     against the original would be thrown out for disagreeing with a ratio to the copy.
# The fix leaves the CREDIT alone (the title on clip 2 was graded right) and moves only the
# speed: the label carries a direction and no number until something measured the clip
# against the ORIGINAL, whose references are fetched by the original's title and artist.
#
# WHY THIS LIVES ON HEAVY SLOWS. FINE_SWEEP stops at a 1.50 counter-speed, so a clip slowed
# below ~0.67x of the original can only ever match a copy that is itself slowed. On a
# super / ultra slowed clip a re-upload credit is the expected answer, not an accident.
#
# ONLY THE TITLE TRIGGERS IT. A base title with none of these words is never touched, which
# is what keeps kelthraxx, mason and bouch inert. kyks is NOT inert: Shazam credits it
# "Three (Slowed)" - 42RAIN, so its card loses the copy-relative "~0.71x" and its speed is
# measured against Cult Member's own uploads instead. Remix / tekk / hoodtrap words are NOT
# tempo words: a remix is its own recording, and it stays the reference exactly as
# "Blow (Electro Remix)" is on bouch. "BOSS BITCH TEKK (Super Slowed)" is measured against
# "BOSS BITCH TEKK", not against Doja Cat's master.
REUPLOAD_BASE = (os.environ.get("CRATE_REUPLOAD_BASE", "1").strip().lower()
                 not in ("0", "false", "no", "off"))
# WHAT THE CARD SAYS WHILE NOTHING HAS MEASURED THE CLIP AGAINST THE ORIGINAL. "original"
# (default): the direction that survives composing the copy's tempo word with the sweep,
# or nothing. "credit": the sweep's own label against the credited copy, as before this
# fix. Open question for Roham: he graded clip 2 "perfect" and clip 40 "correct" on cards
# reading "as posted" against the slowed copy, and clip 23 "correct" at the copy-relative
# 0.93x. Either way a measurement against the original replaces it, and the copy's ratio
# is never used as a witness.
REUPLOAD_LABEL = os.environ.get("CRATE_REUPLOAD_LABEL", "original").strip().lower()
_REUP_SLOW = re.compile(r"\b(?:(?:super|ultra|extra|mega)\s*)?slowed(?:\s*down)?\b|"
                        r"\bdaycore\b|降速|慢速", re.I)
_REUP_FAST = re.compile(r"\b(?:(?:super|ultra)\s*)?(?:sped\s*up|spedup|speed\s*up)\b|"
                        r"\bnightcore\b|加速", re.I)
# a tempo word that does not say which way: reverb-only copies are usually slowed but not
# always, and 变速 is just "speed changed" (卡点变速版 = beat-synced speed-change version)
_REUP_NODIR = re.compile(r"\breverb(?:ed)?\b|变速", re.I)
# what is left in a bracket once its tempo words are gone and it still says nothing
_REUP_FILL = re.compile(r"\b(?:tik\s*tok|tiktok|version|ver|and|with|x)\b\.?|[+&/,|\-]|卡点|版",
                        re.I)
_REUP_CAT = {}                   # catalogue term -> [(title, artist)], negatives included
_REUP_CAT_CAP = 256


def _reup_strip(text):
    """`text` with its tempo words removed. A bracket left holding only those words (and
    connectors) goes; any other bracket keeps its content, so "(DJ Antoine vs. Mad Mark
    Radio Edit slowed)" becomes "(DJ Antoine vs. Mad Mark Radio Edit)"."""
    def _drop(s):
        return _REUP_NODIR.sub(" ", _REUP_FAST.sub(" ", _REUP_SLOW.sub(" ", s)))

    def _br(m):
        kept = _drop(m.group(2))
        if not _REUP_FILL.sub(" ", kept).strip():
            return " "
        kept = re.sub(r"\s+", " ", kept).strip(" -+&/,|")
        return "%s%s%s" % (m.group(1), kept, m.group(3))
    t = re.sub(r"([\(\[\{])([^\(\)\[\]\{\}]*)([\)\]\}])", _br, text or "")
    t = re.sub(r"\s+", " ", _drop(t))
    t = re.sub(r"(?:\s*(?:[-\u2013\u2014+&/,|:]|\band\b|\bx\b|\bwith\b))+\s*$", "", t,
               flags=re.I)
    return t.strip(" -\u2013\u2014+&/,|:")


def _reupload_base(base_title):
    """{"title", "tag", "dir"} when the Shazam title names a tempo copy, else None.
    `title` is the ORIGINAL's title, `dir` is which way the copy was pitched ("slowed",
    "sped up", or None when the words do not say). NFKC, not _ascii_fold: the fold
    deletes CJK outright, and it is the CJK that names 莹酱's copy on clip 7."""
    if not base_title:
        return None
    t = unicodedata.normalize("NFKC", base_title)
    tags = [m.group(0).strip() for rx in (_REUP_SLOW, _REUP_FAST, _REUP_NODIR)
            for m in rx.finditer(t)]
    if not tags:
        return None
    slow, fast = bool(_REUP_SLOW.search(t)), bool(_REUP_FAST.search(t))
    orig = _reup_strip(t)
    if len(re.sub(r"\W", "", orig)) < 2:
        return None                 # nothing but tempo words: no title left to look up
    return {"title": orig, "tag": " + ".join(tags).lower(),
            "dir": ("slowed" if slow and not fast else "sped up" if fast and not slow
                    else None)}


def _reup_expect(copy_dir, speed_label, mdir):
    """Which way the clip must run against the ORIGINAL, from the copy's own tempo word and
    the sweep's reading against the copy, or None when that cannot be told. A straight hit
    on a slowed copy is slowed; slowed further still is slowed; slowed against a SPED-UP
    copy (clip 7) could be anything, so it says nothing."""
    if not copy_dir:
        return None
    if not mdir and speed_label == "as posted":
        return copy_dir
    return copy_dir if mdir == copy_dir else None


def _reup_artist_evidence(reup, base_artist, hint_texts):
    """(artist, via) for the ORIGINAL from what phase 1 already holds, else (None, None).
    No network. The comments come first, because under a re-upload the crowd is exactly
    who names the real artist ("Three by cult member ultra slowed", "BK Back- by baby
    kia"); then a "(feat. X)" the re-uploader left in the title. The re-uploader's own name
    never counts as evidence for itself."""
    want = reup["title"]
    core = re.sub(r"[\(\[].*?[\)\]]", "", want).strip() or want
    try:
        import hint_confirm as _HCF
        for h in (hint_texts or [])[:6]:
            for song, artist, _ph in _HCF.probe_shapes(h):
                if not artist:
                    continue
                artist = _reup_strip(artist)
                if len(artist) < 2 or (base_artist and L._close(artist, base_artist)):
                    continue
                if (_HCF._title_ok(song, core, strict=False)
                        or _HCF._title_ok(song, want, strict=False)):
                    return artist, "comments"
    except Exception:
        pass
    m = re.search(r"[\(\[]\s*(?:feat\.?|ft\.?|featuring)\s+([^\)\]]+)[\)\]]", want, re.I)
    if m and not (base_artist and L._close(m.group(1), base_artist)):
        return m.group(1).strip(), "credit"
    return None, None


def _reup_catalogue_rows(term):
    """iTunes song search, (title, artist) rows. Memoised with negatives; a dead endpoint
    is not memoised, because it is not an answer."""
    key = (term or "").strip().lower()
    if not key:
        return []
    hit = _REUP_CAT.get(key)
    if hit is not None:
        return hit
    try:
        d = L._get("https://itunes.apple.com/search?term=%s&entity=song&limit=10"
                   % quote(key))
    except Exception:
        return []
    rows = [(r.get("trackName") or "", r.get("artistName") or "")
            for r in (d.get("results") or [])]
    if len(_REUP_CAT) >= _REUP_CAT_CAP:
        _REUP_CAT.clear()
    _REUP_CAT[key] = rows
    return rows


def _reup_resolve(reup, base_title, base_artist, hint_texts, pool_titles=None):
    """(artist, via) for the original recording, or (None, None).

    A name phase 1 found is kept as found; the catalogue only canonicalises it. That is
    hint_confirm's rule - confirmation adds weight, it never vetoes - and it matters here:
    Baby Kia's "BK Back" is not in iTunes at all.

    Without one, the catalogue PROPOSES and something independent of the re-uploader has
    to SECOND it. These endpoints always answer: the first exact "Outside" is Staind, the
    first "Fearless" is LE SSERAFIM, the first exact "Three" is Lily Allen (all measured
    2026-09-24). So a catalogue artist is taken only when the Shazam title itself names
    them ("... (DJ Antoine vs. Mad Mark Radio Edit slowed)"), a comment does, or after the
    hunt an upload title does ("Calvin Harris - Outside (Slowed Tiktok Remix)")."""
    core = re.sub(r"[\(\[].*?[\)\]]", "", reup["title"]).strip() or reup["title"]
    if reup.get("artist"):
        try:
            hit = L._itunes(core, reup["artist"])
        except Exception:
            hit = None
        if hit and hit.get("artist"):
            return hit["artist"], "%s+catalogue" % reup.get("via")
        return reup["artist"], reup.get("via")
    rows = list(_reup_catalogue_rows(reup["title"]))
    if core.lower() != reup["title"].lower():
        rows += _reup_catalogue_rows(core)
    want = L._norm(core)
    ba = L._norm(base_artist)
    evidence = ([("credit", L._norm(base_title))]
                + [("comments", L._norm(h)) for h in (hint_texts or []) if h]
                + [("uploads", L._norm(t)) for t in (pool_titles or []) if t])
    for title, who in rows:
        if not want or L._norm(title) != want:
            continue
        for part in re.split(r"\s*(?:,|&|\band\b|\bfeat\.?|\bft\.?|\bx\b|\bvs\.?|\bwith\b)\s*",
                             who, flags=re.I):
            p = L._norm(part)
            if len(p) < 3 or (ba and (p == ba or p in ba)):
                continue
            for kind, e in evidence:
                if re.search(r"\b%s\b" % re.escape(p), e):
                    return who, "catalogue+%s" % kind
    return None, None


# Titles that are somebody's re-work of the original, which _official_refs' filter lets
# through because none of them is in EDIT_WORDS. Measured on the 2026-09-24 searches: all
# five picks for "Calvin Harris Outside official audio" were bootlegs or a mashup ("F4LLEN
# Bootleg", "Buried Outside (Logic X Calvin Harris)"), and the Baby Kia head carried
# "Bk Back (Fast)" and "Bk Back (Dirt Mix)". A reference has to be the original at the
# original's speed, so these go - unless the original's own title carries the word, which
# is how "BOSS BITCH TEKK" keeps its tekk references.
_REUP_REF_REJECT_WORDS = ("bootleg", "mix", "mixx", "remixx", "mash", "rework", "reworked",
                          "parody", "preview", "loop", "x", "fast", "faster", "fastt", "quick",
                          "chopped", "screwed", "pitch", "pitched", "tekk", "hardtekk", "slow",
                          "daycore", "8d")


def _reup_ref_reject(orig_title):
    have = set(re.findall(r"[a-z0-9]+", E._ascii_fold(orig_title or "").lower()))
    words = [w for w in _REUP_REF_REJECT_WORDS if w not in have]
    return re.compile(r"\b(?:%s)\b" % "|".join(words), re.I) if words else None


def _reup_official_refs(src, orig_title, artist, prefix="ro"):
    """Confirmed normal-speed references of the ORIGINAL. Same two queries, same 5-row
    download and the same confirm_ref gate as _official_refs; three things differ, and
    each one was measured on the 2026-09-24 searches:
      - EDIT_WORDS the original's OWN title carries are allowed. DJ Antoine's own upload
        "Welcome to St. Tropez (DJ Antoine vs. Mad Mark Radio Edit)" is the original of
        clip 25 and was thrown out for the word "Edit".
      - the re-work filter above.
      - order: uploads naming the original's artist first, then by plays. _official_refs
        keeps search order, which is SoundCloud's 50 rows before YouTube's 4, so the head
        filled with DJ bootlegs while "Calvin Harris - Outside (Official Video)" at 861M
        views sat past it. Title containment is folded (links._norm) so "Welcome To St
        Tropez" without the dot still counts.
    _official_refs itself is untouched: every other clip's references stay byte-identical.
    Returns a list, or None if it threw, like _official_refs."""
    try:
        core_t = re.sub(r"[\(\[].*?[\)\]]", "", orig_title).strip() or orig_title
        want = L._norm(core_t)
        if not want:
            return []
        keep = {m.group(0).lower() for m in E.EDIT_WORDS.finditer(E._ascii_fold(orig_title))}
        reject = _reup_ref_reject(orig_title)
        names = [p for p in (L._norm(x) for x in re.split(
                     r"\s*(?:,|&|\band\b|\bfeat\.?|\bft\.?|\bx\b|\bvs\.?|\bwith\b)\s*",
                     artist or "", flags=re.I)) if len(p) >= 3]
        offs = E.search_edits(["%s %s official audio" % (artist, core_t),
                               "%s %s audio" % (artist, core_t)], 4)
        pick = []
        for c in offs:
            t = c.get("title") or ""
            ft = E._ascii_fold(t)
            if want not in L._norm(t):
                continue
            if any(m.group(0).lower() not in keep for m in E.EDIT_WORDS.finditer(ft)):
                continue
            if E.OTHER_RENDITION.search(ft) or (reject is not None and reject.search(ft)):
                continue
            pick.append(c)
        who = lambda c: L._norm("%s %s" % (c.get("title") or "", c.get("uploader") or ""))
        pick.sort(key=lambda c: (0 if any(n in who(c) for n in names) else 1,
                                 -(c.get("plays") or 0)))
        pick = pick[:5]
        if not pick:
            return []
        with ThreadPoolExecutor(max_workers=5) as ex:
            got = [p for p in ex.map(
                lambda ic: E.dl_clip(ic[1]["url"],
                                     os.path.join(src["tmp"], "%s%d.wav" % (prefix, ic[0]))),
                list(enumerate(pick))) if p]
        if not got:
            return []
        with ThreadPoolExecutor(max_workers=min(5, len(got))) as _cex:
            _ok2 = list(_cex.map(
                lambda p: speed_from_master.confirm_ref(src["audio"], p), got))
        return [p for p, o in zip(got, _ok2) if o]
    except Exception:
        return None


def _reupload_refs(src, reup, base_title, base_artist, hint_texts, pool_titles=None,
                   prefix="ro"):
    """{"artist", "via", "refs"}: the ORIGINAL's confirmed speed references, fetched under
    the original's name by _reup_official_refs. refs is None when it threw, [] when nothing
    confirmed or no artist could be named - never a reference searched under the
    re-uploader."""
    out = {"artist": None, "via": None, "refs": []}
    try:
        out["artist"], out["via"] = _reup_resolve(reup, base_title, base_artist,
                                                  hint_texts, pool_titles)
    except Exception:
        return out
    if out["artist"]:
        out["refs"] = _reup_official_refs(src, reup["title"], out["artist"], prefix)
    return out


def _reup_witness(measured, reup, speed_vs_credit, from_original=False):
    """(measured, note). The copy's own tempo word as a witness against a reading - see
    "THE COPY'S OWN TEMPO WORD IS A WITNESS" in _phase2. None when the reading is on the
    wrong side of 1.0, or too close to 1.0 to have a side; relabelled when it sits inside
    the deadband on the right side.

    When the words cannot say which way the copy was pitched (clip 7: 变速, or slowed
    against a sped-up copy) there is no witness, and then only a reading taken against the
    ORIGINAL's references stands. One taken off the re-uploader's search or the hunt's pool
    is the very reading this fix exists to stop trusting: the ShazamKit run of clip 25
    read 1.0613 off exactly such a reference."""
    if not measured:
        return measured, None
    if not reup.get("expect"):
        if from_original:
            return measured, None
        return None, ("the credit is a re-upload (%s) and the only references were found "
                      "under its name, so a reading of %.3fx cannot be said to be against "
                      "the original" % (reup.get("tag"), float(measured.get("speed") or 0)))
    mv = float(measured.get("speed") or 0)
    side = (mv > 0 and abs(math.log2(mv)) > _TEMPO_EXACT
            and ((mv < 1.0) == (reup["expect"] == "slowed")))
    if not side:
        return None, ("the credit is a %s copy and the sweep matched it at %s, so the clip "
                      "is %s against the original; a reading of %.3fx is not at the "
                      "original's speed" % (reup["dir"], speed_vs_credit, reup["expect"], mv))
    if measured.get("label") == "as posted":
        return dict(measured, label="%s ~%.2fx" % (reup["expect"], mv),
                    reason="inside the deadband, on the side the credited copy's own "
                           "tempo word gives"), None
    return measured, None


def _reupload_speed_refs(src, reup, fut, edit, base_title, base_artist, hint_texts, rec):
    """Confirmed references of the ORIGINAL, or None when there are none. Collects the
    prefetch; when that could not name an artist, the hunt's own upload titles are now in
    hand to second a catalogue proposal, so it runs once more, inline (clips 7 and 39)."""
    got = None
    if fut is not None:
        try:
            got = fut.result(timeout=30)
        except Exception:
            got = None
    if not (got or {}).get("artist"):
        pool = [c.get("title") for c in (edit.get("ranked") or []) if c.get("title")]
        got = _reupload_refs(src, reup, base_title, base_artist, hint_texts, pool, "ro")
    got = got or {}
    rec.update(artist=got.get("artist"), via=got.get("via"),
               refs=len(got.get("refs") or []))
    return got.get("refs") or None


# SPEED LEVER, free, default on. Set CRATE_PREFETCH_REFS=0 to revert to the serial order.
SPEED_PREFETCH_REFS = (os.environ.get("CRATE_PREFETCH_REFS", "1").strip().lower()
                       not in ("0", "false", "no", "off"))


# ------------------------------------------------ SPEED FIX 2: A PLAIN ORIGINAL SKIPS THE HUNT
# Konnor's "Addify Speed Fixes for Roham" (2026-10-06), fix 2. At the head of the hunt, an
# original-confidence score (fastorig.py, 0-100, threshold fastorig.ORIGINAL_FAST_MIN = 80)
# from what phase 1 already measured plus ONE check against the studio recording Shazam named
# (its iTunes preview, the same file _preview_speed reads). At or above the threshold, with no
# edit signal anywhere, the candidate search and the exact-version matching are SKIPPED for
# real: the answer is the named recording with no upload crowned (the not-worth-hunting answer
# a licensed track gets today), and the page's exact-version dial runs to 100 on it. Below the
# threshold, or on any veto, the hunt below runs exactly as before. CRATE_FAST_ORIGINAL=off
# turns it off; =measure logs the score on every hunt and always runs the full hunt.
# REVIEW 2026-10-15 (item 1): the DEFAULT IS measure, not on. The A/B on the test box never
# saw the fast path fire (its Shazam was partial on 26 of 34 decisions), so no fast answer has
# been checked against real traffic, and a gate clip (kelthraxx) was never scored. In measure
# mode the decision runs on its own thread (_orig_measure_start: the hunt never waits for it),
# the full hunt runs as today, and a scan the fast path WOULD have answered logs fast_measure
# (does the full answer match the fast one: agree / why, _fast_disagrees). Turn
# it on (CRATE_FAST_ORIGINAL=on) only after the five-clip gate passes twice in ABAB order on a
# backend whose Shazam is not partial, with at least one real plain original taking the fast
# path and agreeing, and fast_measure reading agree on real traffic.
# Safety net (item 4): CRATE_FAST_SHADOW (0.10) of fast answers run the full hunt in the
# background on a copy of the clip, never shown to that scan, logged as fast_shadow. When it
# finds an edit, its answer replaces the saved fast answer (_fast_replace, logged fast_replace).
import fastorig as FO
import origref as OR
import random as _random
FAST_ORIGINAL = (os.environ.get("CRATE_FAST_ORIGINAL") or "measure").strip().lower()
if FAST_ORIGINAL not in ("on", "measure", "off"):
    FAST_ORIGINAL = "measure"            # an unknown value never turns the fast answer on
FAST_SHADOW_RATE = float(os.environ.get("CRATE_FAST_SHADOW", "0.10") or 0)
# The hunt never waits longer than this for the studio check: past it the scan runs the full
# hunt (a late check is logged, never used). Measured in the lab: the check alone takes 1.4-1.6 s
# on the box, but 0.8-5.3 s beside a running scan; waiting it out cost some full-path scans up to
# 5.3 s, so the full pipeline is held at most this long, and only on a clip with no edit signal.
ORIG_REF_WAIT_S = float(os.environ.get("CRATE_ORIG_REF_WAIT_S", "3.0") or 3.0)


def _tallies_lost(*tallies):
    """Pieces of evidence this scan lost (E.ScanTally.ev_lost), over the distinct tallies given:
    the /base half that parked the hunt and the request's own (the cold /edits and /find path
    runs phase 1 under the request's tally)."""
    seen, n = set(), 0
    for t in tallies:
        if t is None or id(t) in seen:
            continue
        seen.add(id(t))
        try:
            n += int(t.snapshot().get("ev_lost") or 0)
        except Exception:
            pass
    return n


class _TallySum(object):
    """Several E.ScanTally read as one (each distinct tally counted once), for _hunt_starved."""

    def __init__(self, *tallies):
        seen, self.parts = set(), []
        for t in tallies:
            if t is not None and id(t) not in seen:
                seen.add(id(t))
                self.parts.append(t)

    def snapshot(self):
        out = {"dl": 0, "killed": 0, "ev_lost": 0, "ev_why": []}
        for t in self.parts:
            s_ = t.snapshot()
            for k in ("dl", "killed", "ev_lost"):
                out[k] += int(s_.get(k) or 0)
            out["ev_why"] += list(s_.get("ev_why") or [])
        return out


def _orig_inputs(ctx):
    """What phase 1 already knows, in fastorig's terms (no new measurement here)."""
    src, fp, res = ctx.get("src") or {}, ctx.get("fp") or {}, ctx.get("res") or {}
    return {"shazam_reliable": bool(ctx.get("shazam_reliable")),
            # REVIEW 2026-10-07: a scan that lost evidence (a comment page tikwm refused, a
            # sound-page lane that missed its wall) reads "no edit word" where it read nothing;
            # unsure means the full hunt (and the job() starve guard then judges it as today)
            "evidence_lost": _tallies_lost(ctx.get("_scan_tally"), E.SCAN_TALLY.get()),
            "base_uncertain": res.get("base_uncertain"), "shazam_partial": res.get("shazam_partial"),
            "from_caption": res.get("from_caption"), "from_credit": res.get("from_credit"),
            "rendition": res.get("rendition") or fp.get("rendition"),
            "reupload": ctx.get("reupload"), "correction": ctx.get("correction"),
            "pitch_kept": res.get("pitch_kept") or fp.get("pitch_kept"),
            "multi": fp.get("multi"), "mashup": fp.get("mashup"), "sections": fp.get("sections"),
            "rate": fp.get("rate", 1.0), "speed": res.get("speed"),
            "base_title": ctx.get("base_title"), "base_artist": ctx.get("base_artist"),
            "base_sid": fp.get("key"), "edit_words_re": E.EDIT_WORDS,
            "credit_names_edit": (E.names_an_edit(src.get("credit_title"),
                                                  src.get("credit_author"))
                                  or bool(FO.AUDIO_EDIT.search("%s %s" % (
                                      src.get("credit_title") or "",
                                      src.get("credit_author") or "")))),
            "desc": src.get("desc") or res.get("desc") or "",
            "hints": list(ctx.get("hint_texts") or []),
            "later_window": fp.get("later_window"),
            "clip_secs": res.get("clip_secs"),
            "hits": list(ctx.get("probe_hits") or [])}


_NOT_STUDIO = re.compile(r"karaoke|originally performed|in the style of|tribute|made famous",
                         re.I)


def _deezer_studio(song, artist):
    """The studio recording's 30 s preview on Deezer, for a song the iTunes lookup missed
    (measured from the server 2026-10-07: iTunes search returns covers for "Lil Dicky Freaky
    Friday" and nothing for "Lil Peep nuts"; Deezer's first row is the studio track for both).
    Title AND artist must agree (links._close), and any row naming a rendition (live,
    remix, slowed, karaoke, instrumental...) is skipped. -> (preview url, title) or None."""
    if not song:
        return None
    import urllib.request
    q = re.sub(r"\((?:feat|ft|with)[^)]*\)", " ", song)
    try:
        d = json.load(urllib.request.urlopen(urllib.request.Request(
            "https://api.deezer.com/search?limit=10&q=" + quote("%s %s" % (artist or "", q)),
            headers={"User-Agent": "Mozilla/5.0"}), timeout=5))
    except Exception:
        return None
    for r in (d.get("data") or []):
        t = r.get("title") or ""
        who = (r.get("artist") or {}).get("name") or ""
        if E.EDIT_WORDS.search(t) or E.OTHER_RENDITION.search(t) or _NOT_STUDIO.search(
                t + " " + who):
            continue
        if not L._close(t, song) or (artist and not L._close(who, artist)):
            continue
        pv = r.get("preview") or ""
        try:
            _host = urlparse(pv).hostname or ""
        except Exception:
            _host = ""
        if pv.startswith("https://") and _host.endswith(".dzcdn.net"):
            # RESULT LADDER: the release's own cover, so a song card on a Deezer preview never
            # wears the placeholder note. Kept beside the answer (memo), the return shape is unchanged.
            _al = r.get("album") or {}
            _cv = _al.get("cover_xl") or _al.get("cover_big") or _al.get("cover_medium") or ""
            if _cv.startswith("https://"):
                _DZ_COVER[pv] = _cv
                if len(_DZ_COVER) > 500:
                    _DZ_COVER.clear()
            return pv, t
    return None


_DZ_COVER = {}       # Deezer preview url -> its album cover (RESULT LADDER, display only)


# At most CRATE_OREF_MAX studio checks at once, box-wide (pre-ship review 2026-10-15: a burst of
# short scans could stack ~20 children, ~3.4 GB, inside the 6 GB unit limit). A skipped check
# reads as "not clean", so the fast path falls back to the full hunt; measure mode logs it.
_OREF_SLOTS = threading.BoundedSemaphore(max(1, int(os.environ.get("CRATE_OREF_MAX", "2") or 2)))


def _orig_ref_one(audio, tmp, url, label):
    """One studio preview against the clip, measured in a child process (origref.py): inside
    the engine, beside a running scan, the same work took 4-13 s instead of 1.4-1.6 s."""
    if not _OREF_SLOTS.acquire(blocking=False):
        return {"src": label, "why": "oref_busy"}
    try:
        return OR.run(audio, url, tmp, label)
    finally:
        _OREF_SLOTS.release()


def _orig_ref(src, url, song=None, artist=None, links_fut=None):
    """The clip against the studio recording Shazam named: its iTunes preview (phase 1's
    official_links, or the early Apple lookup's future) and its Deezer preview, measured AT ONCE
    (iTunes search from the droplet misses many songs, and the two stores often preview
    different 30 s of a song). The iTunes one wins when the clip is LOCATED in it, then Deezer,
    then whichever was measured. Audio in src["tmp"], removed."""
    audio, tmp = (src or {}).get("audio"), (src or {}).get("tmp")
    if not (audio and tmp):
        return {"why": "no_audio"}

    def _itunes():
        u = url
        if not u and links_fut is not None:
            try:
                u = (links_fut.result(timeout=L.TIMEOUT + 2) or {}).get("preview")
            except Exception:
                u = None
        if not (u and u.startswith("https://audio-ssl.itunes.apple.com/")):
            return None
        return _orig_ref_one(audio, tmp, u, "itunes")

    def _deezer():
        t0 = time.time()
        dz = _deezer_studio(song, artist)
        if not dz:
            return None
        tl = round(time.time() - t0, 2)
        o = _orig_ref_one(audio, tmp, dz[0], "deezer")
        o["title"] = dz[1][:80]
        o["t_lookup"] = tl
        return o
    from concurrent.futures import FIRST_COMPLETED, wait as _fwait
    ex = ThreadPoolExecutor(max_workers=2)
    got = {}
    try:
        futs = {ex.submit(_itunes): "itunes", ex.submit(_deezer): "deezer"}
        pending, t_end = set(futs), time.time() + 30
        while pending and time.time() < t_end:
            done, pending = _fwait(pending, timeout=max(0.05, t_end - time.time()),
                                   return_when=FIRST_COMPLETED)
            for f in done:
                try:
                    got[futs[f]] = f.result()
                except Exception:
                    got[futs[f]] = None
            # the first preview the clip is located in decides; the other is not waited for
            for k in ("itunes", "deezer"):
                o = got.get(k)
                if o and o.get("aligned"):
                    return o
    finally:
        ex.shutdown(wait=False)
    return got.get("itunes") or got.get("deezer") or {"why": "no_preview"}


ORIG_MIN_OVERLAP_S = OR.MIN_OVERLAP_S
_fp_partial = OR.fp_partial          # the measurement itself lives in origref.py
_orig_aligned = OR.aligned


_OREF_LOG_KEYS = ("src", "title", "why", "confirm", "speed", "confident", "aligned", "align_fp",
                  "overlap_s", "at", "fp", "core", "arr", "slope_delta", "bass_delta", "vspeed",
                  "meter", "meter_why", "t_lookup", "t_fetch", "t_speed", "t_total", "t_proc")


def _oref_log_unread(fut, key, why):
    """REVIEW 2026-10-15 (item 1): a studio check that started at the first name but is never
    read (phase 1 vetoed the clip, e.g. shazam_partial, or the final song is not the one it
    measured) still logs its reading when it lands, as orig_ref_unread, so every clip with an
    early check shows what the clean-band numbers said. A callback, no wait; decides nothing."""
    if fut is None:
        return
    t0 = time.time()

    def _cb(f):
        try:
            r = f.result() or {}
        except Exception as e:
            r = {"why": type(e).__name__}
        E.tlog("orig_ref_unread", time.time() - t0, url=key, unread=str(why)[:120],
               ref={k: r.get(k) for k in _OREF_LOG_KEYS if k in r})
    try:
        fut.add_done_callback(_cb)
    except Exception:
        pass


def _orig_decide(ctx, x=None):
    """Score this clip (fastorig.decide), log it, and keep it on ctx for the scan_path row.
    `x` = _orig_inputs(ctx) already read (measure mode reads it before the hunt starts)."""
    t0 = time.time()
    x = _orig_inputs(ctx) if x is None else x
    _f = ctx.pop("oref_fut", None)
    if FO.needs_ref(x) or (FAST_ORIGINAL == "measure" and not FO.vetoes(x)):
        if _f is None:
            _ox = ThreadPoolExecutor(max_workers=1)
            _f = _ox.submit(_orig_ref, ctx.get("src"), (ctx.get("res") or {}).get("preview_url"),
                            ctx.get("base_title"), ctx.get("base_artist"))
            _ox.shutdown(wait=False)
        try:
            x["ref"] = _f.result(timeout=ORIG_REF_WAIT_S)
        except Exception as _fx:
            # late (or failed): the full hunt runs now; the check finishes on its own thread and
            # removes its own files (the clip's temp dir lives until the hunt ends)
            x["ref"] = {"why": "late" if not _f.done() else "error %s" % type(_fx).__name__}
            _k, _tl = ctx.get("key"), time.time()

            def _late(f, _k=_k, _tl=_tl):
                try:
                    r = f.result() or {}
                except Exception as e:
                    r = {"why": type(e).__name__}
                E.tlog("orig_ref_late", time.time() - _tl, url=_k,
                       ref={k: r.get(k) for k in ("src", "aligned", "why", "t_fetch", "t_speed",
                                                  "t_total", "t_lookup")})
            _f.add_done_callback(_late)
        # THE CREATOR EVIDENCE (TikTok) BEFORE THE DECISION. Phase 1 gives the creator lookup
        # only 0.2 s when a hunt follows, so it can still be pending here; the full path would
        # read it (the sound owner's handle seeds the hunt, the owner's edit tags and the
        # caption say "edit"). It is waited for only when the fast answer hangs on it, and only
        # inside what is left of the same ORIG_REF_WAIT_S window (never longer); a clip already
        # headed for the full path reads what has landed and goes (the evidence only adds
        # vetoes, so it cannot make that clip fast). Its executor stays open so phase 2 can
        # still attach it. Still running at the end of the window = creator_pending, a veto:
        # unsure means the full path. A lookup that finished but failed is not pending.
        _ev = (ctx.get("res") or {}).get("creator")
        _ch = ctx.get("creator_h")
        if not _ev and _ch is not None:
            _hangs = FO.decide(x)["fast"]
            _ev = _creator_peek(_ch, max(0.0, t0 + ORIG_REF_WAIT_S - time.time())
                                if _hangs else 0.0)
            if _ev is None and _hangs and not _ch[1].done():
                x["creator_pending"] = True
            elif _ev is None and _hangs and not (x.get("desc") or "").strip():
                # REVIEW 2026-10-07: the lookup finished but failed (embed 503 backoff) on a
                # clip with no caption of its own: no text at all to read, so not "no edit"
                x["creator_failed"] = True
        _ev = _ev or {}
        x["desc"] = " ".join(t for t in (x.get("desc"), _ev.get("caption"),
                                         _ev.get("origin_desc")) if t)
        # the owner's edit tags, plus any raw caption / owner tag the edit-word check names
        # (creator_check's tag set holds only "8d", not "8daudio"; review D2)
        x["owner_edit_tags"] = list(_ev.get("origin_edit_tags") or []) + [
            t for t in list(_ev.get("caption_tags") or []) + list(_ev.get("origin_tags") or [])
            if isinstance(t, str) and FO.AUDIO_EDIT.search("#" + t)]
    else:
        _oref_log_unread(_f, ctx.get("key"),
                         "vetoed " + ",".join(str(v) for v in FO.vetoes(x)[:6]))
    d = FO.decide(x)
    d["secs"] = round(time.time() - t0, 3)
    ctx["oscore"] = d["score"]
    ctx["ovetoes"] = d["vetoes"][:6]
    _r = x.get("ref") or {}
    E.tlog("orig_score", d["secs"], url=ctx.get("key"), score=d["score"], fast=d["fast"],
           mode=FAST_ORIGINAL, vetoes=d["vetoes"][:10], parts=d["parts"],
           covered=d.get("covered"), clean_ref=d.get("clean_ref"), clip_secs=x.get("clip_secs"),
           ref={k: _r.get(k) for k in ("src", "title", "why", "confirm", "speed", "confident",
                                        "aligned", "align_fp", "overlap_s", "at", "fp", "core",
                                        "arr", "slope_delta", "bass_delta", "vspeed", "meter",
                                        "meter_why", "t_lookup", "t_fetch", "t_speed",
                                        "t_total", "t_proc") if k in _r},
           nbase=len(FO.base_hits(x)), slope=FO.align_slope(FO.base_hits(x)),
           early_ref=bool(ctx.get("oref_early")),
           bh=[[h.get("off"), h.get("span"), h.get("moff"), h.get("fs"), h.get("ts")]
               for h in FO.base_hits(x)][:12])
    return d


def _fast_disagrees(full):
    """The safety net's question: is the full hunt's answer a DIFFERENT answer from the fast
    one ("the named recording, normal speed, no upload of this exact version found")?
    -> reason string or None.
    REVIEW 2026-10-15 (item 2): ANY crown disagrees, edit word in its title or not. The fast
    card says no upload of this version was found, so a separate as-posted upload the hunt
    crowns (the gate clip kelthraxx: "Wouldn't Believe flipp (prod.kelthraxx)", or a
    "(Party Edit)") is exactly what the fast answer missed. So does a "not sure" list or a
    withheld crown: the full path would have shown that, not "no upload found"."""
    r = full or {}
    if r.get("result") != "found":
        return "full_%s" % (r.get("result") or "none")
    sp = (r.get("speed") or "as posted").strip().lower()
    if sp != "as posted":
        return "speed %s" % sp
    if r.get("sections") or r.get("mashup"):
        return "mashup"
    ex = r.get("exact") or {}
    if ex:
        if FO.AUDIO_EDIT.search(ex.get("title") or ""):
            return "crown is an edit: %s" % (ex.get("title") or "")[:80]
        try:
            if abs(float(ex.get("vspeed") or 1.0) - 1.0) > FO.REF_SPEED_VETO:
                return "crown at %.3fx" % float(ex.get("vspeed"))
        except (TypeError, ValueError):
            pass
        if ex.get("url") or ex.get("title"):
            return "crowned %s" % (ex.get("title") or ex.get("url"))[:80]
    if r.get("unsure") or r.get("weak_exact") or r.get("crown_rejected"):
        return "not sure: %s" % str(r.get("crown_rejected") or r.get("weak_exact") or "")[:60]
    return None


def _fast_shadow(ctx, snap_res, d):
    """Item 4: for FAST_SHADOW_RATE of fast answers, the full hunt on a copy of the clip, in
    the background. Never shown to the scan that asked, holds a gate slot only when one is free
    with one more to spare, logs fast_shadow. When its answer DIFFERS from the fast one
    (_fast_disagrees), its answer REPLACES the saved fast one (_fast_replace) through the same
    guarded saves a full scan uses; failing, starved or budget-cut hunts change nothing. The
    copy is deleted when it ends (transient, like the clip itself).
    REVIEW 2026-10-15 (items 3, 4): this only PREPARES the net and returns it (or None when
    this answer is not checked). The caller saves the fast answer first, then starts it with
    _fast_shadow_start, so (a) the net can never write before the fast answer is saved, and
    (b) a checked fast answer is never put in the video store up front (a replay from there
    reaches a phone as a confirmed 90-day copy); the net puts it there only when it agrees.
    Everything from the temp dir to the thread start is guarded: on any failure the copy is
    deleted and the slot released (_fast_shadow_abort)."""
    if FAST_SHADOW_RATE <= 0 or _random.random() >= FAST_SHADOW_RATE:
        return None
    key = ctx.get("key")
    tok = None
    if GATE is not None:
        tok = GATE.try_acquire(path="shadow", key=key, headroom=1)
        if tok is None:
            E.tlog("fast_shadow", 0.0, url=key, ran=False, why="no_free_slot")
            return None
    tmp2 = None
    try:
        import copy
        import shutil
        src = ctx.get("src") or {}
        tmp2 = tempfile.mkdtemp(prefix="shadow_")
        a2 = os.path.join(tmp2, "a.wav")
        shutil.copyfile(src["audio"], a2)
        # read HERE, on the request thread: FS.PHONE is a context value the shadow thread does
        # not inherit, so inside it _phone_unconfirmed would always say "not phone-named"
        saveable = not _phone_unconfirmed(snap_res)
        # REVIEW 2026-10-07 D4: the tallies the server's starve guard judges a user's hunt on
        # (the /base half that parked this hunt, and the request's own, which carries phase 1
        # on the cold /edits and /find path). Read here: a new thread does not inherit them.
        base_tallies = (ctx.get("_scan_tally"), E.SCAN_TALLY.get())
        sctx = dict(ctx)
        sctx.update(src=dict(src, audio=a2, tmp=tmp2), res=copy.deepcopy(snap_res),
                    key="%s#shadow" % key, shadow=True, t0=time.time())
        return {"ctx": ctx, "sctx": sctx, "tok": tok, "tmp": tmp2, "d": d, "key": key,
                "saveable": saveable, "base_tallies": base_tallies}
    except Exception as ex:
        _fast_shadow_abort(tok, tmp2, key, "prep %s" % type(ex).__name__)
        return None


def _fast_shadow_abort(tok, tmp2, key, why):
    """A safety net that will not run: its copy of the clip is deleted, its slot released."""
    if tmp2:
        try:
            _cleanup(tmp2)
        except Exception:
            pass
    if tok is not None and GATE is not None:
        try:
            GATE.release(tok)
        except Exception:
            pass
    E.tlog("fast_shadow", 0.0, url=key, ran=False, why=why)


def _fast_shadow_start(sh, res):
    """Start the net _fast_shadow prepared, AFTER the fast answer `res` is saved. -> True when
    its thread runs. Never raises: on any failure (RuntimeError "can't start new thread" when
    threads run out) the copy is deleted, the slot released, it is logged, and False comes
    back, so the caller treats the answer as unchecked."""
    try:
        import copy
        fast_copy = copy.deepcopy(res)    # the fast answer as saved, for the video store later
        threading.Thread(target=_fast_shadow_run, args=(sh, fast_copy, res), daemon=True,
                         name="fast-shadow").start()
        return True
    except Exception as ex:
        _fast_shadow_abort(sh.get("tok"), sh.get("tmp"), sh.get("key"),
                           "start %s" % type(ex).__name__)
        return False


def _fast_shadow_run(sh, fast_copy, url_row):
    ctx, sctx, tok, d = sh["ctx"], sh["sctx"], sh["tok"], sh["d"]
    key, tmp2 = sh["key"], sh["tmp"]
    t0 = time.time()
    own = E.ScanTally()                 # this hunt's own downloads, nobody else's
    ttok = E.SCAN_TALLY.set(own)
    try:
        if tok is not None:
            GATE.hand(tok, threading.current_thread())
        full = _phase2(sctx)
        why = _fast_disagrees(full)
        ex = (full or {}).get("exact") or {}
        starved = _shadow_starved(own, sh["base_tallies"], t0, full)
        healthy = (not starved and (full or {}).get("result") == "found"
                   and not full.get("hunt_budget")
                   and (full.get("correction") or {}).get("ok", True))
        confirmed = None
        # a different answer is acted on; full_no_match / full_error may be a throttled hunt
        # and prove nothing, and a budget-cut hunt, a refused correction, or a hunt the
        # server's starve guards would refuse (downloads killed at the wall, evidence lost, a
        # slow hunt with no crown: D4) is not what a full scan saves either
        if why and sh["saveable"] and healthy:
            _fast_replace(ctx, full)
        elif why is None and sh["saveable"] and healthy:
            confirmed = _fast_confirm(ctx, fast_copy, url_row)
        E.tlog("fast_shadow", time.time() - t0, url=key, ran=True, agree=why is None,
               why=why, score=d.get("score"), speed=(full or {}).get("speed"),
               crown=(ex.get("title") or "")[:80], vspeed=ex.get("vspeed"),
               core=ex.get("core"), fp=ex.get("fp"), starved=starved, confirmed=confirmed)
    except Exception as ex:
        E.tlog("fast_shadow", time.time() - t0, url=key, ran=True, agree=None,
               why="error %s" % str(ex)[:120])
    finally:
        E.SCAN_TALLY.reset(ttok)
        if tok is not None:
            GATE.release(tok)
        _cleanup(tmp2)


def _late_correction(ctx, full):
    """A correction on file NOW for this clip that the hunt did not run with -> True (also on
    a lookup error: unsure means nothing is written). The fast path never runs with one, so it
    was filed while the net's hunt ran."""
    key, src = ctx.get("key"), ctx.get("src") or {}
    sid = src.get("sound_id")
    try:
        late = CORR.match(ctx.get("url") or key, video_id=src.get("video_id"),
                          sound_id=(sid if _corr_sound_ok(src) else None))
    except Exception:
        return True
    return late is not None and ((late.get("right_url") or "") !=
                                 (((full or {}).get("correction") or {}).get("url") or ""))


def _fast_confirm(ctx, fast_copy, url_row):
    """REVIEW 2026-10-15 (item 3): the net's hunt AGREED with a checked fast answer, which so
    far lived only in the URL and sound rows (never the video store: a replay from it reaches a
    phone as a confirmed 90-day copy). Now it goes in the video store, as an unchecked fast
    answer does, but only when nothing newer happened meanwhile: this link's URL row is still
    this very answer (not unstored by the starve guard, dropped by a correction, or replaced by
    a nocache rescan), the video row is still empty, and no correction is on file. -> what
    happened (str), for the fast_shadow row."""
    key = ctx.get("key")
    vk = (fast_copy or {}).get("vkey")
    if not (VID_CACHE_ON and vk):
        return "no_vkey"
    if CACHE.get(key) is not url_row:
        return "url_row_changed"
    if _late_correction(ctx, None):
        return "late_correction"
    with _VID_LOCK:
        if vk in VID_CACHE:
            return "vid_row_newer"
    return "stored" if _vid_put(key, fast_copy, ctx.get("base_view")) else "not_stored"


def _shadow_starved(own, base_tallies, t0, full):
    """The server's guards on a user's hunt (job(): _hunt_starved, then the STARVE_HUNT_S slow
    rule), applied to the safety net's hunt. -> why (str) when its answer must not be saved,
    else None. `own` is the shadow's own tally (its downloads), `base_tallies` the request's
    (phase 1's lost evidence: the shadow runs phase 2 only, so its own tally never sees it)."""
    try:
        starved, why, _facts = _hunt_starved(own, _TallySum(*(base_tallies or ())))
    except Exception as ex:
        return "guard error %s" % type(ex).__name__     # unsure: never replace
    if starved:
        return why or "starved"
    r = full or {}
    if STARVE_HUNT_S > 0 and time.time() - t0 > STARVE_HUNT_S and not r.get("exact"):
        return "slow hunt, no crown"
    return None


def _fast_replace(ctx, full):
    """The safety net's hunt found an EDIT where the fast path said original. The fast answer
    leaves every store that still holds it (this link's URL row and rows a sound hit copied,
    the video row, the sound row), then the hunt's answer goes in through the same guarded
    saves a full scan uses (_cache_put / _sound_cache_put / _vid_put), so the next scan of this
    video, any link to it, or another video on its sound gets the hunt's answer instead of the
    fast one. Only rows still holding a fast answer are dropped: a newer full answer stays. If
    the hunt's answer is not one the video store keeps, the stale video row is still gone.
    A copy a phone already saved (vid_ok) cannot be recalled from here.
    REVIEW 2026-10-07 D3: a store is written only where its row was a fast answer just dropped
    here, or is empty; a row still present is newer (a nocache rescan, a corrected scan) and
    stays. A correction on file now (the fast path never runs with one, so it was filed while
    the hunt ran, and the hunt never saw it) wins outright: nothing is written, and the next
    scan hunts with the correction."""
    key, src = ctx.get("key"), ctx.get("src") or {}
    vk, sid = full.get("vkey"), src.get("sound_id")
    late = _late_correction(ctx, full)        # unsure (a lookup error) counts as late too
    dropped = []
    for ck, r in list(CACHE.items()):
        r = r or {}
        if r.get("fast_original") and (ck == key or (vk and r.get("vkey") == vk)
                                       or (sid and r.get("from_sound_cache") == sid)):
            CACHE.pop(ck, None)
            _FAIL_AT.pop(ck, None)
            _disk_put("url", ck, None)
            dropped.append("url")
    with _VID_LOCK:
        fast_vid = bool(vk and ((VID_CACHE.get(vk) or {}).get("res") or {}).get("fast_original"))
    if fast_vid:
        _vid_drop(vk, "fast_shadow")
        dropped.append("vid")
    if sid and (SOUND_CACHE.get(sid) or {}).get("fast_original"):
        SOUND_CACHE.pop(sid, None)
        _disk_put("sound", sid, None)
        dropped.append("sound")
    put = []
    if not late:
        if key not in CACHE:
            _cache_put(key, full)
            put.append("url")
        if sid and sid not in SOUND_CACHE:
            _sound_cache_put(src, full)
            put.append("sound")
        with _VID_LOCK:
            vid_free = bool(vk) and vk not in VID_CACHE
        if vid_free:
            _vid_put(key, full, ctx.get("base_view"))
            put.append("vid")
    E.tlog("fast_replace", 0.0, url=key, vkey=vk, sound=sid, dropped=dropped, put=put,
           late_corr=late, vid_ok=bool(full.get("vid_ok")))


def _fast_original_finish(ctx, d):
    """The fast path's answer: the named recording, no upload crowned, saved like any answer."""
    import copy
    res, key, t0, src = ctx["res"], ctx["key"], ctx["t0"], ctx["src"]
    # the creator block, as a full answer carries it (phase 2 attaches it after the hunt). It
    # has already landed (a pending lookup vetoes the fast path), so this reads it with no wait
    # and closes its executor. Before the snapshot, so the safety net's hunt has it too.
    if ctx.get("creator_h") is not None and not res.get("creator"):
        _creator_attach(res, ctx.pop("creator_h"), budget=0.0)
    snap = copy.deepcopy(res)             # the phase-1 answer, for the safety net's own hunt
    res["result"] = "found"
    res["exact"] = None
    res["candidates"] = []
    res["decisive"] = False
    res["fast_original"] = {"score": d["score"], "parts": d["parts"]}
    _closest_pick(res, where="fast")      # FIX 7: no rows, so the card is the song itself
    _version_ladder(res, search=False)    # RESULT LADDER: no search on the fast answer (page asks /versions)
    res["edits_pending"] = False
    res["hunted"] = True                  # its replay shows the exact-version step too
    res["secs"] = round(time.time() - t0, 1)
    E.tlog("request_done", time.time() - t0, url=key, outcome="fast")
    E.tlog("scan_path", time.time() - t0, url=key, path="fast", oscore=d["score"],
           total=round(time.time() - t0, 2), ovetoes=[])
    # REVIEW 2026-10-15 (items 3, 4): whether the safety net checks this answer is settled
    # BEFORE it is saved, and the net starts only AFTER the saves (it can never write first).
    try:
        sh = _fast_shadow(ctx, snap, d)
    except Exception:
        sh = None                         # the safety net must never cost the user the answer
    _cache_put(key, res)
    _sound_cache_put(src, res)
    started = _fast_shadow_start(sh, res) if sh is not None else False
    if not started:
        _vid_put(key, res, ctx.get("base_view"))     # an unchecked fast answer: as today
    else:
        # SAME PHONE, SAME ANSWER (b268ff6) and the safety net: the server can replace this
        # answer when its hunt finds a different one (_fast_replace), but a copy on a phone
        # cannot be recalled. So a fast answer the net is checking is kept on no phone: not
        # this one (no confirmed copy: vid_ok False; no soft copy: uncached, which devSoftOK
        # refuses), and not one that opens the same video through another link while the net
        # runs, because it is NOT in the video store (whose replays carry vid_hit, which
        # devPut keeps as confirmed). The net puts it there when it agrees (_fast_confirm).
        res["vid_ok"] = False
        res["uncached"] = True
    return res


# ------------------------------------------------ EARLY ORIGINAL (fastorig-1217, owner 17 Dec 2026)
# "a lot of the scans people did were just normal songs, so the speed might be annoying for those
# guys, but when we say we find exact edits that is our USP." When phase 1 shows strong evidence the
# clip is the plain official recording (earlyorig.py: named at 1.0x in 3+ Shazam windows spanning
# 4+ s, every skew under 0.6 %, offsets advancing 1 s per clip second, no edit word in the title,
# credit, caption, comments or the creator's tags, no second song, no correction, and no bass boost
# if the studio check has already landed), /base answers "Original version" with the official card
# and links at once, and the edit hunt STILL RUNS (the page asks /edits/stream as today): an exact
# edit it finds replaces the early answer on the card, its own answer is what gets saved.
# The early answer is never cached anywhere: it rides only on this /base reply (a copy, never the
# parked answer, never base_view), so no replay, URL / sound / video row or phone copy can carry it.
# Not skipped, because 2 of 30 firing hunts live (11-18 Dec) crowned a 1.0x bass-boosted edit that
# every phase-1 signal passed (Shazam ignores EQ by design): earlyorig.py's docstring has the data.
# CRATE_EARLY_ORIGINAL=off (default): nothing runs. =measure: decide and log (early_orig at /base,
# early_orig_check at the hunt's end: did the hunt agree), the reply is unchanged. =on: the reply
# carries `early_original` too. CRATE_EARLY_ORIG_WAIT_S (default 2.0): only on a clip the rule already
# fires on, how long /base may wait for a studio check (bass veto) or creator lookup (its tags) still
# running; every other clip's /base never waits. 0 = only what has landed. In measure mode the
# decision runs on its own thread, so /base never waits at all.
import earlyorig as EOR
EARLY_ORIGINAL = (os.environ.get("CRATE_EARLY_ORIGINAL") or "off").strip().lower()
if EARLY_ORIGINAL not in ("on", "measure", "off"):
    EARLY_ORIGINAL = "off"               # an unknown value never turns the early answer on
EARLY_ORIG_WAIT_S = max(0.0, float(os.environ.get("CRATE_EARLY_ORIG_WAIT_S", "2.0") or 0))


def _early_inputs(ctx, deadline=None):
    """fastorig's inputs for a parked hunt, plus the studio check and the creator evidence when
    they have landed (by `deadline`, a time.time(); None = only what has landed now). Reads ctx,
    never pops from it: the hunt still collects the same futures. -> (x, pending) where pending
    names what was still running when it was read."""
    def left():
        return 0.0 if deadline is None else max(0.0, deadline - time.time())
    x = _orig_inputs(ctx)
    pending = []
    f = ctx.get("oref_fut")
    if f is not None:
        try:
            x["ref"] = f.result(timeout=left()) or {}
        except Exception:
            x["ref"] = {"why": "pending" if not f.done() else "error"}
            if not f.done():
                pending.append("ref")
    else:
        x["ref"] = {"why": "none"}
    ev = (ctx.get("res") or {}).get("creator")
    ch = ctx.get("creator_h")
    if not ev and ch is not None:
        ev = _creator_peek(ch, left())
        if ev is None and not ch[1].done():
            pending.append("creator")
            x["creator_pending"] = True          # unsure: the creator's own tags may say "edit"
        elif ev is None and not (x.get("desc") or "").strip():
            x["creator_failed"] = True
    ev = ev or {}
    x["desc"] = " ".join(t for t in (x.get("desc"), ev.get("caption"), ev.get("origin_desc")) if t)
    x["owner_edit_tags"] = list(ev.get("origin_edit_tags") or []) + [
        t for t in list(ev.get("caption_tags") or []) + list(ev.get("origin_tags") or [])
        if isinstance(t, str) and FO.AUDIO_EDIT.search("#" + t)]
    return x, pending


def _early_decide(ctx, wait):
    """Two reads. The first takes only what has landed; when it already fires but the studio
    check (a bass veto) or the creator lookup (its tags) is still running, the second waits for
    them, at most `wait` s in all, and decides on what it then has. A clip with any other veto
    never waits. A creator lookup still running at the end stays a veto (creator_pending)."""
    x, pending = _early_inputs(ctx)
    x.pop("creator_pending", None)               # first read: judge the rest, wait below
    d = EOR.decide(x)
    waited = 0.0
    if d["fire"] and pending and wait > 0:
        t = time.time()
        x, pending = _early_inputs(ctx, t + wait)
        waited = round(time.time() - t, 2)
        d = EOR.decide(x)
    elif d["fire"] and "creator" in pending:
        d = EOR.decide(dict(x, creator_pending=True))
    d["waited"], d["pending"] = waited, pending
    return d


def _early_log(ctx, d, t0, card=None):
    at = round(time.time() - (ctx.get("t0") or t0), 2)
    ctx["early_orig"] = {"fire": d["fire"], "at": at, "mode": EARLY_ORIGINAL}
    E.tlog("early_orig", time.time() - t0, url=ctx.get("key"), mode=EARLY_ORIGINAL,
           fire=d["fire"], at=at, waited=d.get("waited"), pending=d.get("pending"),
           vetoes=d["vetoes"][:10], signals=d["signals"], card=bool(card))
    return at


def _early_original(ctx, res):
    """At the end of /base, for a clip whose hunt is parked. -> the `early_original` block for the
    reply (mode on and the rule fired), else None. measure: the same decision on its own thread
    (the reply never waits for it), logged as early_orig. Never fatal, never writes to `res` or
    to any store."""
    if EARLY_ORIGINAL == "off" or not ctx or not ctx.get("worth") or ctx.get("shadow"):
        return None
    t0 = time.time()

    def _measure():
        try:
            _early_log(ctx, _early_decide(ctx, EARLY_ORIG_WAIT_S), t0)
        except Exception as ex:
            E.tlog("early_orig", time.time() - t0, url=ctx.get("key"), mode=EARLY_ORIGINAL,
                   error=str(ex)[:160])
    if EARLY_ORIGINAL == "measure":
        try:
            # this request's context (its scan tally: lost evidence is a veto), as _sse does
            import contextvars as _cv
            threading.Thread(target=_cv.copy_context().run, args=(_measure,), daemon=True,
                             name="early-orig").start()
        except Exception:
            pass
        return None
    try:
        d = _early_decide(ctx, EARLY_ORIG_WAIT_S)
    except Exception as ex:
        E.tlog("early_orig", time.time() - t0, url=ctx.get("key"), mode=EARLY_ORIGINAL,
               error=str(ex)[:160])
        return None
    card = None
    if d["fire"]:
        try:
            card = _ladder_original(res)          # step 3 of the ladder: the release, playable
        except Exception:
            card = None
    at = _early_log(ctx, d, t0, card)
    if not d["fire"]:
        return None
    return {"label": "Original version", "checking": True, "card": card,
            "signals": d["signals"], "at": at}


def _early_orig_check(ctx, full):
    """The hunt's end, for a scan the early rule fired on: does the full answer agree with
    "the original recording, no upload of an edit" (_fast_disagrees)? Logging only."""
    eo = ctx.get("early_orig") or {}
    if not eo.get("fire"):
        return
    try:
        r = full or {}
        why = _fast_disagrees(r)
        ex = r.get("exact") or {}
        E.tlog("early_orig_check", time.time() - (ctx.get("t0") or time.time()), url=ctx.get("key"),
               mode=eo.get("mode"), agree=why is None, why=why, at=eo.get("at"),
               result=r.get("result"), speed=r.get("speed"), crown=(ex.get("title") or "")[:80],
               crown_url=(ex.get("url") or "")[:200], vspeed=ex.get("vspeed"), fp=ex.get("fp"))
    except Exception:
        pass


def _phase2(ctx, on_cand=None):
    """EXPAND - the slow half. Now that the song has a name, go hunt every version of it
    on SoundCloud and YouTube and compare each against the clip's actual audio (same
    recording, speed, bass tilt) to find WHICH upload the clip used.

    `on_cand(row)` is optional. When given, it fires once per verified candidate the
    moment the audio confirms it, so /edits/stream can push it to the page instead of
    the user watching a bar. It cannot affect the outcome: the hunt, the ranking and the
    returned payload are identical whether or not anyone is listening."""
    src, fp = ctx["src"], ctx["fp"]
    res, key, t0, url = ctx["res"], ctx["key"], ctx["t0"], ctx["url"]
    base_title, base_artist = ctx["base_title"], ctx["base_artist"]
    edit_label, mdir = ctx["edit_label"], ctx["mdir"]
    hint_texts, shazam_reliable = ctx["hint_texts"], ctx["shazam_reliable"]
    _corr = ctx.get("correction")          # CORRECTIONS 2026-09-29
    _corr_res = None
    # THE GATES READ THE SWEEP'S LABEL AND THE SOURCE'S NAME, NOT THE RENDITION'S (see
    # _name_rendition). The speed is not the only thing a gate reads off `res`:
    # _crown_other_song builds its known-artist set from res["base_artist"], so the
    # rendition's five credited names would stand down its "A - B" refusal (replayed: "I
    # Don't Like (Remix) - Kanye West ft. Pusha T" at core 0.80, REFUSE live, ok with
    # only the speed handed back). All three go back for the whole hunt;
    # _rendition_final_speed puts the rendition back at the end.
    _rd = res.get("rendition")
    if isinstance(_rd, dict):
        res["speed"] = _rd.get("speed_vs_source")
        res["base_song"], res["base_artist"] = _rd.get("of_song"), _rd.get("of_artist")
    # SPEED FIX 2: a plain original skips the hunt (fastorig.py). Never on the safety net's
    # own hunt, and only when the score clears ORIGINAL_FAST_MIN with no veto.
    if FAST_ORIGINAL == "on" and not ctx.get("shadow"):
        try:
            _od = _orig_decide(ctx)
        except Exception as _ox:
            _od = None
            E.tlog("orig_score", 0.0, url=key, error=str(_ox)[:160])
        if _od is not None and _od["fast"]:
            return _fast_original_finish(ctx, _od)
    elif FAST_ORIGINAL == "measure" and not ctx.get("shadow"):
        # measure (the default, review 2026-10-15 item 1): the same decision, taken on its own
        # thread, so the full hunt below starts NOW and runs exactly as without speed fix 2;
        # the user waits for nothing. _p2 logs how the hunt's answer compares (fast_measure).
        _orig_measure_start(ctx)
    # ---- THE SPEED REFERENCE HUNT STARTS NOW, NOT AFTER THE EDIT HUNT ----
    # The fallback arm of the speed measurement below needs only base_title, base_artist
    # and src["audio"], all of which were settled at phase1_done - yet it did not begin
    # until find_edit had returned, 19.3s later. Measured speed_measure: 4.34, 4.48,
    # 4.51, 4.90 and 5.41s on the five runs that took the fallback, and 0.30s on the one
    # run where edit["ref_paths"] already held two confirmed refs. That ~4.3s hides
    # entirely under find_edit's 19.3s.
    #
    # THE ANSWER CANNOT MOVE. What comes back is used ONLY where the serial version used
    # it: when `len(refs) < 2` is still true after edit["ref_paths"] has been confirmed.
    # Otherwise it is discarded unread. The ref set, the consensus call and the number
    # stay byte-identical, so no clip's speed label and no crown gate moves. It writes
    # its downloads under a distinct prefix so it can never collide with the inline arm.
    _ref_fut = None
    if (SPEED_PREFETCH_REFS and fp and shazam_reliable and base_title and base_artist):
        _ref_ex = ThreadPoolExecutor(max_workers=1)
        _ref_fut = _ref_ex.submit(_official_refs, src, base_title, base_artist, "pre_om")
        _ref_ex.shutdown(wait=False)     # queued work still runs; no idle thread is kept
    # A RE-UPLOAD CREDIT GETS THE ORIGINAL'S REFERENCES TOO, on its own thread so it hides
    # under find_edit like the hunt above. The re-uploader's set above still runs: it is
    # the fallback when the original cannot be named or confirmed, and prefetching it keeps
    # that fallback free. `_reup` is None on every title without a tempo word.
    _reup = ctx.get("reupload")
    _reup_fut = None
    _reup_rec = {}
    if (_reup is not None and SPEED_PREFETCH_REFS and fp and shazam_reliable and base_title):
        _reup_ex = ThreadPoolExecutor(max_workers=1)
        _reup_fut = _reup_ex.submit(_reupload_refs, src, _reup, base_title, base_artist,
                                    hint_texts, None, "pre_ro")
        _reup_ex.shutdown(wait=False)
    # CRATE_HEARD_STT_AT=hunt: the heard line's whisper run starts here, on this (un-niced) thread's
    # own process, before the lyric lane / lyric-early threads below can own it (lyric-early: nice 19)
    if (getattr(E, "HEARD_STT", False) and getattr(E, "HEARD_LINE", False)
            and getattr(E, "HEARD_STT_AT", "") == "hunt" and base_title and src.get("audio")):
        try:
            E.heard_stt_start(src["audio"])
        except Exception:
            pass
    # THE LYRIC LANE hides under the hunt the same way (see _lyric_vocals). Its ffmpeg
    # read of src["audio"] is its first step, long before the temp dir is removed.
    _lyric_fut = None
    if _lyric_lane_on(fp):
        _lyric_known = [base_title] + [s.get("title") or s.get("song") for s in
                                       (fp.get("songs") or []) + (fp.get("sections") or [])]
        _lyric_ex = ThreadPoolExecutor(max_workers=1)
        _lyric_fut = _lyric_ex.submit(_lyric_vocals, src["audio"], _lyric_known)
        _lyric_ex.shutdown(wait=False)
    # LYRIC STT EARLY: the no-crown lane's transcript (its "after" mode runs it on every hunt that
    # names a song), started now so it is ready when the lane asks at the end.
    _lyric_stt = None
    if (_lyric_fut is None and LYRIC_STT_EARLY and LYRIC_NOCROWN and LYRIC_AFTER and fp
            and base_title and src.get("audio") and os.path.exists(src["audio"])
            and os.path.exists(WHISPER_BIN) and os.path.exists(WHISPER_MODEL)):
        try:
            _lyric_stt_ex = ThreadPoolExecutor(max_workers=1)
            _lyric_stt = _lyric_stt_ex.submit(_lyric_stt_early, src["audio"])
            _lyric_stt_ex.shutdown(wait=False)
        except Exception:
            _lyric_stt = None
    # THE EDIT HUNT REPORTS ITSELF TOO. Phase 1 got real milestones; without the same
    # here the bar climbs to the song, then parks in the 60s for the 20-60s the hunt
    # takes and only jumps when a candidate happens to verify. Each candidate CHECKED
    # ticks it toward 96 - the number "hunt finished" is worth - so the movement tracks
    # work done rather than luck.
    _prog_set(key, 60, "Hunting the exact version")
    _hunt_start(key)                                    # PROGRESS 2026-09-29
    E.hunt_hook_set(lambda ev, n=1: _hunt_ev(key, ev, n))
    E.hunt_rows_set((lambda rows: _look_add(key, rows)) if ONBF.wait_on() else None)    # WAIT CARD 1223
    _prev_cand_hook = E.CAND_HOOK
    E.CAND_HOOK = lambda: _prog_probe(key, 96)
    loop = asyncio.new_event_loop()
    edit = None     # APPLYALL 2026-09-29: find_edit's result, so the finally sees its tmp
    _stl = None     # CRATE_SETTLE_SHADOW: this hunt's recorder (settle.py), None when off
    try:
        exact = None
        candidates = []
        res["decisive"] = False
        if True:
            # Shazam's OTHER hits are search signal too. On a multi-song clip the 2nd hit
            # often names the actual edit family ("Dark Horse Hoodtrap Remix") while the
            # 1st is just the plain original - feeding those titles in is what lets
            # find_edit prioritise the hoodtrap family over bass-boosted originals.
            # Kept separate from res["comment_hints"] so the UI still only shows comments.
            search_hints = list(hint_texts)
            for h in (fp.get("songs") or []) if fp else []:
                t = h.get("title")
                if t and t != base_title:
                    search_hints.append(t)
            _lw = (fp or {}).get("later_window") or {}
            if (LATER_WINDOW_SEED and _lw.get("title") and _lw.get("same") is False
                    and _lw["title"] != base_title):
                search_hints.append(_lw["title"])
            mash = fp.get("mashup") if fp else None
            # ---- THE CREATOR LANE. Phase 1 already worked out who OWNS this sound (see
            # creator_check.py); this is where that evidence stops being a label and
            # starts being a search. An editor who posts mashups on TikTok posts the same
            # edits on YouTube and SoundCloud under the same name - a search space of
            # dozens against SoundCloud's millions.
            #
            # NOTE WHAT IS *NOT* DONE HERE, deliberately. The shelved
            # research/creator-check.seed.patch fed the handle into `handle=` and the
            # seeds into `hints=`, and both feed build_queries, which changes the
            # candidate pool for EVERY clip - a ranking change that cannot ship without
            # the five-clip gate, and the gate needs Shazam, which is off-limits while
            # the owner is demoing. This passes the creator down its OWN parameter
            # instead: find_edit runs it as a separate concurrent search, tags the
            # results, and downloads them in ADDITION to the normal head. Existing
            # queries, existing pool and existing scores are all byte-identical, so the
            # only thing that can change is that a new, audio-verified candidate wins.
            #
            # Handle preference: the free one first. get_source parses it out of tikwm's
            # canonical "original sound - <handle>" title at zero network cost and it
            # covers 180 of 204 recorded TikTok clips; creator_check's sound-page
            # resolution is the fallback for the rest.
            # LATE, NOT MISSING (the kelthraxx flake). Both primaries can land after phase 1
            # stopped looking: tikwm's title (re-read here, free) and creator_check (taken
            # only if already finished - zero wait, the hunt is not held for it). When
            # both are still empty find_edit may take a vouched guess (allow_guess below).
            # Wrapped: an exception here would propagate out of _phase2 and cost the user
            # the whole hunt, and both reads are optional evidence.
            # EARLY PROBES: hold this zero-wait read to the instant the serial engine made
            # it (see _phase1's early_until), but only while something it reads is still
            # pending - the creator lookup, or tikwm's sound credit.
            _eu = ctx.pop("early_until", None)
            if _eu:
                _ew0 = time.time()
                _hunt_hold(key, _ew0, _eu)                  # PROGRESS 2026-09-29
                while time.time() < _eu:
                    _ch0 = ctx.get("creator_h")
                    _need_cr = (_ch0 is not None and not res.get("creator")
                                and not _ch0[1].done())
                    # fill_sound_creator reads the first credit tikwm has stored; once one
                    # has landed its answer no longer depends on when it is read
                    _need_sc = (not src.get("sound_creator") and src.get("_cred_keys")
                                and not any(E._TT_SOUND_CREDIT.get(k)
                                            for k in src["_cred_keys"]))
                    if not (_need_cr or _need_sc):
                        break
                    time.sleep(0.05)
                _hunt_hold(key)
                E.tlog("early_hold", time.time() - _ew0, until=round(_eu - _ew0, 3))
            try:
                if E.fill_sound_creator(src, "hunt"):
                    for _k in ("sound_creator", "sound_is_posters"):
                        if src.get(_k) is not None:
                            res[_k] = src[_k]
                _ch = ctx.get("creator_h")
                if _ch is not None and not res.get("creator") and _ch[1].done():
                    _creator_attach(res, ctx.pop("creator_h"), budget=0.0)
                    E.tlog("creator_late", 0.0, ok=bool(res.get("creator")))
            except Exception:
                pass
            _cev = res.get("creator") or {}
            _creator = {"creator": (src.get("sound_creator")
                                    or (_cev.get("sound_owner") if _cev.get("ok") else None)),
                        "nickname": src.get("sound_name") or src.get("credit_author")}
            if not _creator["creator"]:
                # still no handle: let find_edit try its vouched guess (see _cre_guess).
                # A dict with creator None opens no lane unless that guess is taken.
                # TikTok only: Instagram never had a creator lane and this is no place
                # to start one untested.
                _creator["allow_guess"] = src.get("platform") == "tiktok"
            _t = time.time()
            # The engine hands back the raw candidate; the row shape is ours to build.
            # Wrapped so a dead client socket can never propagate into the hunt.
            _emit = None
            if on_cand is not None:
                def _emit(c):
                    try:
                        on_cand(_cand_row(c))
                    except Exception:
                        pass
            # DEAD-LINK HEADS FIRED AS CANDIDATES VERIFY (SPEED_DEADLINK_EARLY). The check
            # after find_edit (below) HEADs the rows it is about to show; each of those
            # has already streamed through this hook the moment it verified, so its HEAD
            # can be in flight - or done - by the time the hunt returns. Same function,
            # same URLs, same fail-open 404/410 rule; the check just reads the answer.
            _dead_pre, _dead_lock, _dead_ex = {}, threading.Lock(), None
            if SPEED_DEADLINK_EARLY:
                _dead_ex = ThreadPoolExecutor(max_workers=4)
                _emit_user = _emit

                def _emit(c):
                    u = c.get("url")
                    if u:
                        with _dead_lock:
                            if u not in _dead_pre:
                                try:
                                    _dead_pre[u] = _dead_ex.submit(_url_is_dead, u)
                                except RuntimeError:
                                    pass
                    if _emit_user is not None:
                        _emit_user(c)

            def _is_dead(u):
                f = _dead_pre.get(u)
                if f is not None:
                    try:
                        return f.result()
                    except Exception:
                        return False
                return _url_is_dead(u)

            _link_left = [PROOF_SECS]

            def _dead_in(u, left=PROOF_SECS):
                """_is_dead, waited on for `left` seconds at most: None = no answer in that time. ALL its callers share one PROOF_SECS a
                scan (a correction nobody could read, CRATE_SITE_RANK's rows, CRATE_PROOF_LEAD): at 3 s each a SoundCloud page that hangs
                cost two site rows 6 s and the proofs 3 s more. With none left only an answer that is in already counts."""
                f, left, _t = _dead_pre.get(u), max(0.0, min(left, _link_left[0])), time.monotonic()
                if f is None and left <= 0:
                    return None
                if f is None:
                    x = ThreadPoolExecutor(max_workers=1)
                    f = x.submit(_url_is_dead, u)
                    x.shutdown(wait=False)
                try:
                    return f.result(timeout=left)
                except _cf_timeout:
                    return None
                except Exception:
                    return False
                finally:
                    _link_left[0] -= time.monotonic() - _t
            # ---- COMMENT LINKS. Phase 1 already read these off the comment pools it
            # fetched for the hints; this is where they stop being a note on the payload
            # and become candidates. They travel on their own parameter for the same
            # reason the creator does: `hints=` feeds build_queries, which would change
            # the pool for every clip, while this only ever APPENDS a URL that still has
            # to clear verify() against the real clip audio.
            _cmlinks = ctx.get("comment_links") or res.get("comment_links") or []
            if _corr is not None:
                # CORRECTIONS 2026-09-29: the owner-confirmed upload joins the pool the way
                # a pasted comment link does - APPENDED, downloaded and verified against the
                # clip like any row. A comment link that already is it just gets the flag.
                _cml, _chit = [], False
                for _l in _cmlinks:
                    _lu = _l.get("url") if isinstance(_l, dict) else _l
                    if CX.norm_audio_url(_lu) == _corr["right_url"]:
                        _l = dict(_l) if isinstance(_l, dict) else {"url": _lu}
                        _l["correction"], _chit = True, True
                        _l["at"] = _corr.get("at")          # SECTION 2026-12-05
                        _l["right_title"] = _corr.get("right_title") or ""   # CRATE_CORR_TITLE
                        _l["by"] = _corr.get("right_by")    # tt-1229 (corrections.py --uploader)
                    _cml.append(_l)
                if not _chit:
                    _cml.append({"url": _corr["right_url"], "likes": 0,
                                 "from_creator": False, "correction": True,
                                 "at": _corr.get("at"),    # SECTION 2026-12-05 (corrections.py --at)
                                 "right_title": _corr.get("right_title") or "",  # CRATE_CORR_TITLE
                                 "by": _corr.get("right_by")})    # tt-1229 (corrections.py --uploader)
                _cmlinks = _cml
            # @HANDLE -> THAT PRODUCER'S SOUNDCLOUD. The comments named the maker but
            # pasted no link, so _cmlinks is empty and the search would run blind while
            # the exact upload sits under the handle (the Manziel clip: creator answered
            # "Song?" with "@kjtheproducer"; kjtheproducer_'s "party in the USA (raq
            # remix)" verifies at core 0.888). Resolve at most two handles here in the
            # hunt phase - never in phase 1, this is ~5s of yt-dlp - and let the tracks
            # ride the comment lane, where verify() still has the only vote that counts.
            # Both handles resolve AT ONCE (E.SPEED_HANDLES_PARALLEL) and are merged in
            # handle order below, so the rows, their order and the dedup are exactly the
            # serial loop's; only the waiting overlaps. Serial it cost 1.12 s with one
            # handle and 2.18 s with two, before find_edit had even started.
            _hl = (res.get("comment_handles") or [])[:2]
            _hfut = {}
            _more_fn = None
            if SPEED_HANDLES_OVERLAP and _hl:
                # SPEEDMAX (HANDLES_OVERLAP): start the lookups now and let find_edit join
                # them after its own fast search. One worker when SPEED_HANDLES_PARALLEL
                # is off (the handles then resolve one after the other, as below).
                _hx = ThreadPoolExecutor(max_workers=(len(_hl) if E.SPEED_HANDLES_PARALLEL
                                                      else 1))
                _hfut = {i: _hx.submit(E.producer_handle_tracks, _h, base_title)
                         for i, _h in enumerate(_hl)}
                _hx.shutdown(wait=False)
                _more_fn = (lambda _a=list(_hl), _b=dict(_hfut), _c=list(_cmlinks):
                            _handle_rows_join(_a, _b, _c))
                _hl = []                    # the serial loop below has nothing left to do
            elif E.SPEED_HANDLES_PARALLEL and len(_hl) > 1:
                _hx = ThreadPoolExecutor(max_workers=len(_hl))
                _hfut = {i: _hx.submit(E.producer_handle_tracks, _h, base_title)
                         for i, _h in enumerate(_hl)}
                _hx.shutdown(wait=False)
            for _hi, _h in enumerate(_hl):
                try:
                    _ht = (_hfut[_hi].result() if _hi in _hfut
                           else E.producer_handle_tracks(_h, base_title))
                except Exception:
                    _ht = []
                if _ht:
                    _have = {(l.get("url") if isinstance(l, dict) else l)
                             for l in _cmlinks}
                    _cmlinks = list(_cmlinks) + [t for t in _ht
                                                 if t["url"] not in _have]
                    E.tlog("handle_tracks", 0.0, handle=_h, n=len(_ht))
            # HUNT BUDGET (CRATE_HUNT_BUDGET, off by default): this find_edit is the scan's
            # hunt, on the clock its tlog row is measured from (_t, huntbudget/MEASURE.md)
            if hasattr(E, "hunt_budget_arm"):
                # CRATE_HUNT_EXTEND: an extended cap still ends inside the scan's deadline
                E.hunt_budget_arm(_t, deadline=(t0 + SCAN_DEADLINE_S
                                                - getattr(E, "HUNT_EXTEND_MARGIN", 10.0)),
                                  near=_scans_near(key))
            if getattr(E, "SEEK_MOFF", False):
                E.seek_plan_arm(ctx.get("seek_plan"))      # CRATE_SEEK_MOFF (flag-gated)
            if getattr(E, "SETTLE_SHADOW", False):
                E.settle_arm(t0, key)                      # CRATE_SETTLE_SHADOW (shadow only)
            edit = loop.run_until_complete(E.find_edit(
                src["audio"], src.get("credit_title"), src.get("credit_author"),
                base_title, base_artist, edit_label, known_dir=mdir,
                handle=src.get("handle"), hints=search_hints,
                shazam_reliable=shazam_reliable, creator=_creator,
                comment_urls=_cmlinks,
                pair=(mash or {}).get("pair"), on_cand=_emit,
                posted_rival=(fp or {}).get("posted_rival"),   # ROOTFIX A (flag-gated)
                heard=(fp or {}).get("heard"),     # CRATE_TARGET_LANE (flag-gated)
                caption=" ".join(t for t in (src.get("desc"), (res.get("creator") or {}).get("caption"))
                                 if isinstance(t, str) and t),   # CRATE_CAPTION_EDIT_Q (play-1218)
                comment_hints=list(res.get("comment_hints") or []),   # CRATE_HINT_PAIR (play-1218)
                # CRATE_IG_PAID_HINTS (play-1218, off): an IG original audio whose comments nothing free
                # could read gets one paid read, and only when no crown is near after wave 1
                paid_hints=((lambda _u=url, _p=[src.get("handle"), src.get("credit_author")]:
                             E.ig.paid_hint_rows(_u, poster=_p))
                            if (getattr(E.ig, "IG_PAID_HINTS", False) and src.get("platform") == "instagram"
                                and src.get("is_original") and not src.get("credit_is_audio")
                                and not res.get("comment_hints")) else None),
                similar_edits=True,    # CRATE_DIR_ALIGN: a separate list, never in the pool
                **({"comment_urls_more": _more_fn} if _more_fn is not None else {})))
            if getattr(E, "SETTLE_SHADOW", False):
                _stl = E.settle_take()
            E.tlog("find_edit", time.time() - _t,
                   fast=bool(edit.get("fast_path")), nranked=len(edit.get("ranked") or []))
            _hunt_ev(key, "k", 0)                           # PROGRESS 2026-09-29: deciding
            if edit.get("hunt_budget"):
                # HUNT BUDGET: the hunt stopped early (no row reached 0.62 by 25 s / 35 s);
                # the answer below is built from the rows it did score, as on any hunt
                res["hunt_budget"] = edit["hunt_budget"]
            # The creator block phase 1 refused to wait on. The hunt has just taken ~19s,
            # so this is free here, and /edits is the payload that carries it.
            if ctx.get("creator_h") is not None and not res.get("creator"):
                _creator_attach(res, ctx.pop("creator_h"), budget=2.0)
            rk = [c for c in edit.get("ranked", []) if c.get("final", c.get("score", -1)) > 0]
            # ONLY surface a candidate that actually VERIFIES as the same recording
            # (editmatch). A plain track then correctly reports no edit instead of a
            # coincidental same-title different song (the seyti / 8ball false positives).
            verified = [c for c in rk if c.get("editmatch") and not c.get("dedup_back")]
            _dd_back = [c for c in rk if c.get("editmatch") and c.get("dedup_back")     # CRATE_DEDUP_FP, see below
                        and (c.get("core") or 0) >= E.CORE_SAME]
            # DROP UPLOADS THAT HAVE BEEN TAKEN DOWN. A candidate is downloaded and scored
            # through the API, which can still serve a track whose public page is gone -
            # so a dead upload verifies perfectly and then hands the user a "track was not
            # found" page. Only the ones we would actually show are checked, and only a
            # definite 404/410 removes anything.
            # ONE WAVE, NOT SIX WAITS. Six independent HEAD requests with a 6s timeout
            # each, on urls that have nothing to do with each other, were run strictly in
            # sequence. Measured as the gap between the find_edit tlog and the start of
            # speed_measure - a stretch that contains nothing else - 2.39, 3.87, 3.99,
            # 4.17, 4.55 and 5.03s, median 4.08s. Run concurrently the wall is the slowest
            # single HEAD, about 0.7s.
            #
            # SAME REQUESTS, SAME DROPS. The wave is sized to exactly what the serial loop
            # would have asked for: it never checks more than it takes to fill the display
            # window, and anything past that window is still appended unchecked. Same six
            # urls, same fail-open rule, same 404/410 test, same set of drops - only the
            # order of the waiting changed.
            _dead = 0
            _live = []
            _i = 0
            while _i < len(verified) and len(_live) < 6:
                _chunk = verified[_i:_i + (6 - len(_live))]
                if len(_chunk) > 1:
                    with ThreadPoolExecutor(max_workers=len(_chunk)) as _hx:
                        _flags = list(_hx.map(lambda c: _is_dead(c.get("url")), _chunk))
                else:
                    _flags = [_is_dead(_chunk[0].get("url"))]
                for c, _bad in zip(_chunk, _flags):
                    if _bad:
                        _dead += 1
                    else:
                        _live.append(c)
                _i += len(_chunk)
            _live.extend(verified[_i:])          # past the display window, no request spent
            if _dead_ex is not None:
                _dead_ex.shutdown(wait=False)
            if _dead:
                res["dead_links_dropped"] = _dead
                verified = _live
            # FIX 3 (retry 2026-11-02): PAST A WEAK ROW 1 (the walk below), EVERY ROW THE WALK
            # CAN CROWN READS ITS EQ ON THE ALIGNED WINDOW (E.eq_reread, no download), before
            # any row, gate, figure or bass label reads it. On such a scan release-next crowns
            # nothing, so no existing crown moves. verify() compares the clip's first 20 s with
            # the upload's first 20 s, whatever part of the song each is. The recall lane's Big
            # League crown showed the cost: the 9.8 s reel sits 16.2 s into Fozure's upload, and
            # that head read (bass -6.83 dB, slope -2.666) put "bass boosted" on the pill and 89
            # on the card; on the aligned 9.8 s it reads +1.79 / +1.700. Recall-lane rows come
            # back from the engine already re-read (crate_engine._RecallLane).
            if (verified and (verified[0].get("core") or 0) < E.CORE_KEEP
                    and hasattr(E, "eq_reread")):
                _eqr, _eqt, _eqx = [], time.time(), None
                for c in verified:
                    if ((c.get("core") or 0) >= E.CORE_KEEP and c.get("eq_window") is None
                            and c.get("path")):
                        if _eqx is None:
                            try:
                                _eqx = E._verify._decode(src.get("audio"), 20)
                            except Exception:
                                _eqx = None
                        _eok = E.eq_reread(c, src.get("audio"), xc=_eqx)
                        _eqr.append([(c.get("title") or "")[:50], _eok, c.get("eq_head"),
                                     c.get("eq_window")])
                if _eqr:
                    E.tlog("eq_reread", time.time() - _eqt, why="past_weak_row1", rows=_eqr)
            for c in verified[:6]:
                candidates.append(_cand_row(c))
            # NEVER CROWN BELOW THE KEEP BAR. verified[] can contain candidates admitted
            # by a rescue rather than earned on audio, and when every candidate is weak
            # the least-bad one was still being displayed as "the exact version playing".
            # Measured on a fresh 15-clip feed run: a Medasin clip crowned a 0.326 match
            # and a Weeknd clip crowned FRANK SINATRA at 0.324 - both far under
            # CORE_KEEP (0.50), i.e. the audio said "no match" and the UI said "found it".
            # A confident wrong answer is worse than an honest miss, so below the bar we
            # report the song and no exact version.
            top = verified[0] if verified else None
            # FIX 3 (issue #12): A ROW RANKED UNDER THE BAR NO LONGER HIDES ONE ABOVE IT.
            # rank_key puts the artist tier above audio merit (the Ark Patrol case), so on the
            # Hymn For The Weekend clip (vt.tiktok.com/ZSgA99P91) three "Coldplay"-titled rows
            # rescued on their "slowed" titles at core 0.000-0.196 rank over the upload that
            # verifies at core 1.000 but has no "Coldplay" in its title, and with row 1 under
            # the bar the walk below was offered nothing. When a verified row does clear the
            # bar, the walk starts there instead, with every gate it runs on any other scan
            # (Ark Patrol's 1.000 at fp 0.554 is refused by the fp floor). The time-reversed
            # null is one of them. Until 2026-11-02 it measured no HLS-only SoundCloud upload
            # (it asked dl_clip for cand.m4a, see _time_reversed_null); now Hymn's upload
            # collapses reversed (core 0.306) and Big League passes on arr (CRATE_NULL_ARR).
            # Row 1 at or above the bar: as before.
            _above = (next((c for c in verified if (c.get("core") or 0) >= E.CORE_KEEP), None)
                      if top and (top.get("core") or 0) < E.CORE_KEEP else None)
            if _above is not None:
                E.tlog("crown_past_weak_row1", 0.0, row1=(top.get("title") or "")[:60],
                       row1_core=round(top.get("core") or 0, 3),
                       to=(_above.get("title") or "")[:60],
                       to_core=round(_above.get("core") or 0, 3))
                top = _above
            if top and (top.get("core") or 0) < E.CORE_KEEP:
                # Below the bar we refuse to CROWN - a confident wrong answer is worse
                # than an honest miss, which is why this gate exists. But throwing the
                # whole list away was overcorrecting: the user is left with nothing when
                # the engine did find near-misses, and on a heavily edited clip one of
                # them is often the right upload. Keep them, flag them, let the UI say
                # "not sure" and let the person decide. Six real results were being
                # discarded this way at 0.484, 0.451, 0.443, 0.438, 0.397 and 0.263.
                res["weak_exact"] = round(top.get("core") or 0, 3)
                res["unsure"] = True
                top = None

            # ================= MEASURE THE SPEED *BEFORE* JUDGING THE CROWN ============
            # THIS BLOCK USED TO SIT BELOW THE GATES AND THAT WAS THE BUG (cog A).
            # `res["speed"]` is set at _phase1 to `"as posted" if fp else None` - a
            # PLACEHOLDER, not a reading. The crown gates read it, refused a candidate for
            # "contradicting" an as-posted clip, and only afterwards did this block
            # overwrite it with the real number. Measured over the 45 saved payloads in
            # testruns/full45: 8 of 8 `_crown_contradicts` refusals cite an "as posted"
            # that nothing had measured, and on n=5 (88), n=25 (Just Can't Get Enough) and
            # n=28 (Get Low) the SAME payload carries speed_measured 0.7506 / 0.8424 /
            # 0.8496. The refusal string was the proof that the refusal was wrong.
            #
            # Nothing here depends on `top`, `exact` or the gates - its inputs (`edit`,
            # `fp`, `shazam_reliable`, `base_title`, `base_artist`, `src`) are all settled
            # by the find_edit call above - so this is a reordering of the DECISION, not of
            # the measurement. Same work, same network calls, same latency.
            #
            # SPEED. Measure the clip's TRUE speed against GENUINE normal-speed originals
            # via the bass-robust high-pass consensus - NEVER derive the magnitude from a
            # fellow edit. On a heavily bass-boosted / reverb'd clip verify()'s core
            # collapses on the clean master (~0.05), so find_edit's ref_paths comes back
            # empty and its `master` can only be a slowed edit; measuring the clip against
            # a slowed upload yields a ratio relative to THAT edit's slow, not the true
            # offset ("drain" by lieu read "slowed ~0.92x" when it is 0.80x of the
            # original). Confirm plain "official audio" originals by high-pass speed lock
            # (speed_from_master.confirm_ref), not by core, then consensus-measure. The
            # deadband still reports "as posted" for a genuinely straight clip, so this
            # never fabricates a slow.
            measured = None
            _tsm = time.time()
            if fp and shazam_reliable and base_title:
                try:
                    # A RE-UPLOAD CREDIT MEASURES AGAINST THE ORIGINAL. When references of
                    # the original confirm, they are the whole set: the pool's plain titles
                    # and the re-uploader's search can be the copy itself, and one copy in
                    # the consensus drags the cluster toward the copy's own slow. When none
                    # confirm, the block below runs exactly as it always has and the reading
                    # it makes is cross-examined further down. None for every other title.
                    _orig_refs = None
                    if _reup is not None:
                        _orig_refs = _reupload_speed_refs(src, _reup, _reup_fut, edit,
                                                          base_title, base_artist,
                                                          hint_texts, _reup_rec)
                    # parallel confirm_ref, order preserved - each call is an
                    # independent pure check and the serial loop paid them in sequence.
                    _rp = list(edit.get("ref_paths") or []) if not _orig_refs else []
                    if _rp:
                        with ThreadPoolExecutor(max_workers=min(5, len(_rp))) as _cex:
                            _ok = list(_cex.map(
                                lambda p: speed_from_master.confirm_ref(src["audio"], p), _rp))
                        refs = [p for p, o in zip(_rp, _ok) if o]
                    else:
                        refs = []
                    if len(refs) < 2 and base_artist and not _orig_refs:
                        # collect the hunt that has been running under find_edit. If it
                        # was never started, or it failed, do exactly what this arm has
                        # always done, inline and under its own prefix.
                        _pre = None
                        if _ref_fut is not None:
                            try:
                                _pre = _ref_fut.result(timeout=30)
                            except Exception:
                                _pre = None
                        if _pre is None:
                            _pre = _official_refs(src, base_title, base_artist, "om")
                        if _pre is None:
                            raise RuntimeError("official_refs_failed")
                        refs += _pre
                    if _orig_refs:
                        refs = list(_orig_refs)
                    if refs:
                        r = speed_from_master.measure_consensus(src["audio"], refs)
                        if r and r.get("confident"):
                            measured = r
                except Exception:
                    measured = None
                # A LONE REFERENCE GETS CROSS-EXAMINED before it can overrule the sweep
                # or crown a source. See _reconcile_single_ref. `res["speed"]` is still
                # the phase-1 label here (nothing below has written it yet), which is the
                # sweep's number when the sweep moved and "as posted" when it did not.
                # (on a re-upload credit it gets the composed direction instead, which
                # carries no ratio: the sweep's ratio is against the copy, not the song)
                measured, _srnote = _reconcile_single_ref(
                    measured, res.get("speed") if _reup is None else _reup.get("expect"),
                    verified, base_title)
                if _srnote:
                    res["speed_disputed"] = _srnote
                # THE COPY'S OWN TEMPO WORD IS A WITNESS. With a re-upload credit the sweep's
                # ratio is against the copy, so _reconcile_single_ref was handed only the
                # composed direction, which carries no ratio. What does survive is the
                # direction: a straight hit on a "(Slowed)" copy is a slowed clip, so a
                # reading of "as posted" or "sped up" against the original means the refs
                # were not the original after all. Clip 25's ShazamKit run is that case,
                # 1.0613 off a lone ref (the clip's ratio to a slowed upload) on a clip the
                # sweep had matched straight to a slowed copy. A contradicted reading is
                # dropped; the label keeps the direction and prints no number.
                #
                # The other side of the same witness: a reading INSIDE the deadband but on
                # the side the copy predicts is corroborated, not contradicted. Clip 41's
                # shazamio run read 0.9663 off Baby Kia's own video; the deadband prints
                # that "as posted", while a straight hit on a "[Slowed]" copy says the clip
                # is slower than the original. Two independent facts agree, so it prints
                # "slowed ~0.97x". Anything within _TEMPO_EXACT (~2%) of 1.0 is too close
                # to call a side, and counts as a contradiction. With no direction to go on
                # (变速, or slowed against a sped-up copy), only a reading taken against the
                # original's own references stands.
                #
                # It runs BEFORE the pool fallback below, so a reading it drops leaves the
                # gap the pool exists to fill, the same as a reading _reconcile_single_ref
                # drops. Run after it, a dropped reading had already skipped the pool and
                # the card went without a number the pool could have given. The pool's
                # own reading is then held to the same witness.
                if measured and _reup is not None:
                    measured, _wnote = _reup_witness(
                        measured, _reup, res.get("reupload", {}).get("speed_vs_credit"),
                        from_original=bool(_reup_rec.get("refs"))
                        and measured.get("source") != "pool")
                    if _wnote:
                        _srnote = _wnote
                        res["speed_disputed"] = _wnote
                if not measured:
                    # NO READING AT ALL, BUT THE POOL AGREES. Clip 16 (Side To Side): the
                    # tightened ref filter rightly stopped measuring against the
                    # "[BASS BOOSTED]" rip, nothing else was confident, and the card fell
                    # back to phase 1's "as posted" on a clip slowed to 0.80x - while the
                    # official "Side To Side" and two boosted rips of the same recording all
                    # sat at vspeed 0.8027. Three or more plain (bass words allowed, EQ is not
                    # tempo) audio-verified uploads agreeing within 1.4% ARE a measurement.
                    # Only ever fills a gap: any confident reading above wins untouched.
                    _ps, _pn = _pool_speed(verified, base_title)
                    if _ps:
                        _lbl = ("as posted" if abs(math.log10(_ps)) < math.log10(1.045) else
                                "%s ~%.2fx" % ("slowed" if _ps < 1 else "sped up", _ps))
                        measured = {"speed": round(_ps, 4), "agree": _pn, "confident": True,
                                    "label": _lbl, "source": "pool",
                                    "reason": "no confident reference; %d plain uploads of the "
                                              "same recording agree" % _pn}
                        if _reup is not None:
                            measured, _wnote = _reup_witness(
                                measured, _reup,
                                res.get("reupload", {}).get("speed_vs_credit"),
                                from_original=False)
                            if _wnote:
                                _srnote = _wnote
                                res["speed_disputed"] = _wnote
                if getattr(E, "TEMPO_KEPT", False) and res.get("pitch_kept"):
                    # CRATE_TEMPO_KEPT: every reading above is a PITCH ratio, and a key-kept
                    # clip's pitch is the song's own (1.0) whatever its tempo. Kept as
                    # pitch_measured; it measures no speed and disputes none.
                    if measured:
                        res["pitch_measured"] = measured.get("speed")
                    measured, _srnote = None, None
                    res.pop("speed_disputed", None)
                if measured and measured.get("source") == "pool":
                    res["speed_source"] = "pool"
                E.tlog("speed_measure", time.time() - _tsm, measured=bool(measured),
                       disputed=bool(_srnote))
                _hunt_ev(key, "k", 1)                       # PROGRESS 2026-09-29

            # "as posted" HAS TO BE SAYABLE AS A FINDING, NOT ONLY AS A DEFAULT.
            # Until now a confident as-posted reading was thrown away (the `pass` branch
            # below), so no consumer - gate, payload, UI or a later analyst - could tell
            # "measured at 1.0x" from "never measured". 19 of the 45 saved payloads are
            # labelled "as posted" and 0 of them carry a speed_measured. Recorded here as a
            # diagnostic only: `speed_confirmed` is NOT consulted by any gate. Wiring it in
            # was simulated (variant SIM-B in research/autopsy-held-back.md) and it crowns
            # the bass outliers on n=24, n=29 and n=30 - and n=30 is a clip Roham graded
            # "good job". One win for three regressions; do not do it.
            if measured:
                res["speed_confirmed"] = True
                if res.get("speed_measured") is None:
                    res["speed_measured"] = measured.get("speed")
                    res["speed_refs"] = measured.get("agree")
            # ===========================================================================

            # THE CROWN MUST NOT CLAIM A TRANSFORM THE CLIP DOESN'T HAVE.
            # `core` is deliberately invariant to speed and EQ - that is what lets it
            # recognise a slowed upload as the same recording. But speed and EQ are
            # exactly what DEFINES an edit, so core saturating at 1.000 says "same song",
            # never "same version". Crowning on core alone put an edit-titled upload on
            # top of four clips that measured as-posted: "ATM (slowed + reverb)" on a
            # normal-speed ATM clip, a jairtheshadow remix 9.6 dB off the clip's tilt, a
            # Linkin Park upload 18.2 dB off, and the official L4P music video presented
            # as "the edit". Roham called all four; the audio agrees.
            #
            # Both readings of a contradiction argue for the same refusal. Either the
            # upload really is slowed and the clip is not, so it isn't what played - or
            # its title is a lie, and repeating that lie as "the exact edit" is the same
            # error one step removed.
            _source_v = None            # set when the crown is the SOURCE, not the edit
            # ONE REFUSAL AT ROW 1 USED TO THROW AWAY THE WHOLE SHELF.
            # The gates below ran against `verified[0]` and nothing else, so when row 1 was
            # refused `top` went None and server fell back to presenting no crown at all -
            # even when row 2 was gate-clean and above the bar. Measured on Roham's grading
            # set: clip 4 (Love Sosa) and clip 20 (Mist) each had a clean row sitting
            # directly under a refused one, and both reported "we did not crown one".
            # A refusal is a statement about THAT upload, not about the shelf, so walk down.
            # The gates themselves are unchanged; only how many rows they are offered is.
            _gate_pool = [c for c in (verified or [])
                          if (c.get("core") or 0) >= E.CORE_KEEP] if top else []
            _rejects = {}          # pool index -> (why, cand); the lowest index is shown
            # TWO PASSES, SAME GATES, SAME COST. The pure gates (tempo, title) run over
            # the whole pool first; the null control, which downloads and verifies, still
            # runs on one row at a time, exactly as the single loop did. What the split
            # buys is the ORDER the clean rows are tried in. Rank order put "dj antoine -
            # welcome to st. tropez (slowed + reverb)" [infinity] at vspeed 1.039 above
            # the [slowed + reverbed] upload at 0.9772 - same recording, same core 1.000,
            # separated only by play count - and the walk stopped at the first clean row,
            # so the crown was the one 3.9% off when one 2.3% off sat directly under it.
            # Roham: "that one is like too slow". So when the first clean row is not exact
            # (past _TEMPO_EXACT), the nearest tempo among clean rows OF THE SAME CORE
            # takes its place; a row that is exact, or whose core is lower, is left where
            # rank_key put it, so core still decides the song and this only picks the
            # family member. A source row (clip re-pitched from it) never outranks a row
            # inside the tempo band.
            #
            # A RE-UPLOAD CREDIT'S GATES READ THE SWEEP'S OWN LABEL. Phase 1 rewrote
            # res["speed"] to the composed direction (see _reupload_base), and handing that
            # to _crown_contradicts moved crowns: on a straight hit "slowed" is not "as
            # posted", so both of its rules stand down. Replayed on the saved payloads,
            # clip 41's ShazamKit run then crowns "Bk Back - Baby Kia (Bass Boosted +
            # Reverbed)" at 24.9 dB off the clip's EQ, which the tilt rule refuses today,
            # and clip 25's shazamio run clears a 13.0 dB row the same way. That is a
            # ranking change and needs the gate, so the gates keep the label they have
            # always read. speed_vs_credit is that label, byte for byte.
            _gate_label = (res.get("speed") if _reup is None
                           else (res.get("reupload") or {}).get("speed_vs_credit"))
            _fp_floor_hits = []            # ROOTFIX B: rows the fp floor refused
            _fa_n = [0]                    # FP_FLOOR_ALIGN rows looked at this scan
            _fs_rows, _fs_read = [], {}    # CRATE_FLOOR_SECT: floor-refused rows, their section reads
            if _stl is not None:           # CRATE_SETTLE_SHADOW: what the gates read (copies, read only)
                _stl.gate_ctx(res=dict(res), measured=measured, gate_label=_gate_label, mdir=mdir,
                              reup=_reup, base_title=base_title, audio=src.get("audio"), corr=_corr,
                              corr_rows=list(edit.get("corr_rows") or []))
            _clean = []
            for _i, _cand in enumerate(_gate_pool or []):
                _why, _sv = _crown_tempo_mismatch(_cand, measured, base_title, res=res)
                if not _why:
                    _why = _crown_contradicts(_cand, _gate_label, mdir,
                                              measured=measured,
                                              tilt_readable=(_sv is None),
                                              named=base_title)
                if not _why:
                    _why = _crown_other_song(_cand, base_title, _reup, res)
                if not _why:
                    # TASK A: the rendition test is a gate on every row now, so the walk
                    # (and the highest-figure pick below) steps past the plain original.
                    _why = _rendition_original_why(_cand, res.get("rendition"))
                if not _why:
                    _why = _crown_fp_floor(_cand, _sv)          # ROOTFIX B, flag-gated
                    if _why and _floor_sect_takes(_cand, mash):
                        # CRATE_FLOOR_SECT: read after the loop, all at once (below)
                        _fs_rows.append((_i, _cand, _sv))
                    elif (_why and FP_FLOOR_ALIGN and _fa_n[0] < _FA_MAX_ROWS and not _cand.get("slot_lane")
                            and (_cand.get("core") or 0) >= E.CORE_EDIT
                            and not (mash and _cand.get("pair_read"))):    # CRATE_PAIR_READ read it whole
                        _fa_n[0] += 1                   # graded #41: head fp misaligned?
                        _fa = _floor_align(src.get("audio"), _cand, src.get("tmp"))
                        if _fa and _fa.get("pass"):
                            _why = None
                    if _why:
                        _fp_floor_hits.append(_cand)
                if _why:
                    _rejects[_i] = (_why, _cand)
                    continue
                _clean.append((_i, _cand, _sv))
            if _fs_rows and FP_FLOOR_ALIGN:
                # CRATE_FLOOR_SECT: the same first _FA_MAX_ROWS reads as today, together, and up to
                # FLOOR_SECT_ROWS when no row passed. A narrow pass goes back to its place in the walk.
                # CRATE_SONG_SLOTS: a slot row is read only in a place the hunt's own rows leave free
                _fs_rows.sort(key=lambda r: bool(r[1].get("slot_lane")))
                _fs_want = _fs_rows[:_FA_MAX_ROWS]
                if not _clean:              # only SoundCloud rows can be read past today's two
                    _fs_want = _fs_want + [r for r in _fs_rows[_FA_MAX_ROWS:]
                                           if "soundcloud.com" in (r[1].get("url") or "")
                                           ][:max(0, FLOOR_SECT_ROWS - _FA_MAX_ROWS)]
                _fs_read = _floor_reads(src, _fs_want)
                for _i, _cand, _sv in _fs_rows[:_FA_MAX_ROWS]:
                    if (_fs_read.get(_i) or {}).get("pass"):
                        _rejects.pop(_i, None)
                        _fp_floor_hits = [c for c in _fp_floor_hits if c is not _cand]
                        _clean.append((_i, _cand, _sv))
                _clean.sort(key=lambda r: r[0])
            if _dd_back and not _clean and top:
                # CRATE_DEDUP_FP: no row of the shelf passed, so a real match the shelf's duplicate rule had
                # dropped behind a row at noise level (or behind a CRATE_SONG_SLOTS row) meets the same gates.
                # It joins the rows only if it passes.
                for _cand in _dd_back:
                    _why, _sv = _crown_tempo_mismatch(_cand, measured, base_title, res=res)
                    if not _why:
                        _why = _crown_contradicts(_cand, _gate_label, mdir, measured=measured,
                                                  tilt_readable=(_sv is None), named=base_title)
                    if not _why:
                        _why = _crown_other_song(_cand, base_title, _reup, res)
                    if not _why:
                        _why = _rendition_original_why(_cand, res.get("rendition"))
                    if not _why:
                        _why = _crown_fp_floor(_cand, _sv)
                    if not _why and _is_dead(_cand.get("url")):
                        _why = "the upload is gone"
                    E.tlog("dedup_back", 0.0, ok=not _why, why=(_why or "")[:100], core=_cand.get("core"),
                           fp=round(float(_cand.get("fp") or 0.0), 4), v=_cand.get("vspeed"),
                           title=(_cand.get("title") or "")[:60], url=(_cand.get("url") or "")[:120])
                    if not _why:
                        _gate_pool.append(_cand)
                        verified.append(_cand)
                        _clean.append((len(_gate_pool) - 1, _cand, _sv))
            if SAME_SOUND and not _clean:
                # CRATE_SAME_SOUND: nothing passed, and a row was refused for its title alone
                # while its audio is this clip's at this clip's speed. Every other gate runs.
                for _i in sorted(_rejects):
                    _w0, _cand = _rejects[_i]
                    if not _same_sound(_cand, _w0):
                        continue
                    _why, _sv = _crown_tempo_mismatch(_cand, measured, base_title, res=res)
                    if not _why:
                        _why = _crown_contradicts(_cand, _gate_label, mdir, measured=measured,
                                                  tilt_readable=(_sv is None), named=base_title,
                                                  title_rules=False)
                    if not _why:
                        _why = _crown_other_song(_cand, base_title, _reup, res)
                    if not _why:
                        _why = _rendition_original_why(_cand, res.get("rendition"))
                    if not _why:
                        _why = _crown_fp_floor(_cand, _sv)
                    E.tlog("same_sound", 0.0, ok=not _why, was=_gate_kind(_w0),
                           why=(_why or "")[:100], fp=round(float(_cand.get("fp") or 0.0), 4),
                           v=_cand.get("vspeed"), bass=_cand.get("bass_delta"),
                           title=(_cand.get("title") or "")[:60], url=(_cand.get("url") or "")[:120])
                    if not _why:
                        _clean.append((_i, _cand, _sv))
                for _i, _cand, _sv in _clean:
                    _rejects.pop(_i, None)
            _kept_was = {}                 # CRATE_KEPT_SECTION: pool index -> the row as it was
            if KEPT_SECTION and not _clean and top:
                # CRATE_KEPT_SECTION: nothing passed, so a section dropped for fairness may speak
                _ks = [(_kept_section(_c), _i, _c) for _i, _c in enumerate(_gate_pool or [])]
                for _sec, _i, _cand in sorted((x for x in _ks if x[0]),
                                              key=lambda x: (-float(x[0]["v"]["fp"]), x[1])):
                    _was = dict(_cand)
                    try:
                        E._seek_apply(_cand, _sec["v"], _sec["path"])
                        _cand.update(_sec.get("row") or {})
                        _cand["vspeed_locked"] = None       # it was locked on the head
                        _why, _sv = _crown_tempo_mismatch(_cand, measured, base_title, res=res)
                        if not _why:
                            _why = _crown_contradicts(_cand, _gate_label, mdir, measured=measured,
                                                      tilt_readable=(_sv is None), named=base_title)
                        if not _why:
                            _why = _crown_other_song(_cand, base_title, _reup, res)
                        if not _why:
                            _why = _rendition_original_why(_cand, res.get("rendition"))
                        if not _why:
                            _why = _crown_fp_floor(_cand, _sv)
                    except Exception as _ke:
                        _why = "kept section: %s" % type(_ke).__name__
                    E.tlog("kept_section", 0.0, ok=not _why, why=(_why or "")[:100],
                           fp=round(float(_sec["v"].get("fp") or 0.0), 4), v=_sec["v"].get("speed"),
                           head_fp=round(float(_was.get("fp") or 0.0), 4),
                           title=(_cand.get("title") or "")[:60], url=(_cand.get("url") or "")[:120])
                    if _why:
                        _cand.clear()
                        _cand.update(_was)
                    else:
                        _kept_was[_i] = _was
                        _clean.append((_i, _cand, _sv))
                        _rejects.pop(_i, None)
            _clean_all = list(_clean)      # the walk below consumes _clean; rows read this

            def _tempo_d(c):
                _v = c.get("vspeed_locked")
                if _v is None:
                    _v = c.get("vspeed")
                return abs(math.log2(float(_v))) if _v and float(_v) > 0 else 0.0

            def _tempo_known(c):
                # verify() writes vspeed 1.0 EXACTLY when its own confidence is too low to
                # measure (verify.py, "unreliable -> don't invent a speed edit"). Real
                # readings come back 0.9991, 1.0001, 1.0006 (the gate crowns), never the
                # bare 1.0. An unmeasured row cannot be "nearer" than anything, so it may
                # keep the crown rank_key gave it but never take one from a measured row.
                return (c.get("vspeed_locked") is not None
                        or (c.get("vspeed") is not None and float(c["vspeed"]) != 1.0))

            top = None
            _source_v = None
            while _clean:
                _i0, _c0, _s0 = _clean[0]
                if _s0 is None and _tempo_d(_c0) <= _TEMPO_EXACT:
                    _pick = _clean[0]
                else:
                    _band = [r for r in _clean
                             if r is _clean[0]
                             or ((r[1].get("core") or 0) >= (_c0.get("core") or 0) - 0.05
                                 and _tempo_known(r[1]))]
                    _pick = min(_band, key=lambda r: (0 if r[2] is None else 1,
                                                       _tempo_d(r[1]), r[0]))
                _why = _time_reversed_null(src.get("audio"), _pick[1].get("url"),
                                           _pick[1].get("core"), seek=_seek_of(_pick[1]))
                if _why:
                    _rejects[_pick[0]] = (_why, _pick[1])
                    _clean.remove(_pick)
                    if _pick[0] in _kept_was:       # CRATE_KEPT_SECTION: back on its head
                        _pick[1].clear()
                        _pick[1].update(_kept_was[_pick[0]])
                    continue
                top, _source_v = _pick[1], _pick[2]
                break
            # TASK A: THE HIGHEST FIGURE IS THE CROWN. The walk above still decides every
            # tie (see _crown_by_figure); a gate-clean row on screen that prints a strictly
            # higher figure than its pick takes the crown, after the same null the walk
            # runs. Any failure keeps the walk's pick: this can never cost the answer.
            try:
                _shown = {c.get("url") for c in candidates}
                _okrows = [r for r in _clean_all if r[0] not in _rejects]

                def _p_of(c, sv):
                    return bool(_FIG_PITCH.search(
                        _fig_label(res, measured, _reup, c, sv) or ""))

                def _n_of(c):
                    return _time_reversed_null(src.get("audio"), c.get("url"),
                                               c.get("core"), floor=0.0, seek=_seek_of(c))
                _walk_top = top
                top, _source_v, _fig_info = _crown_by_figure(
                    _okrows, top, _source_v, _shown, _p_of, _n_of)
                for _nr in _fig_info.get("null") or []:
                    _rejects[_nr["i"]] = (_nr["why"], next(r[1] for r in _okrows
                                                           if r[0] == _nr["i"]))
                res["fig_pitched"] = _p_of(top, _source_v)
                if _fig_info.get("moved"):
                    res["crown_by_figure"] = {
                        "from": (_walk_top or {}).get("title"),
                        "from_fig": (_fig_info.get("from") or {}).get("fig"),
                        "to_fig": (_fig_info.get("to") or {}).get("fig")}
                    res.pop("crown_rejected", None)
                    if _walk_top is None:
                        res.pop("unsure", None)
                        res.pop("weak_exact", None)
                E.tlog("crown_by_figure", 0.0, moved=bool(_fig_info.get("moved")),
                       frm=((_walk_top or {}).get("title") or "")[:60],
                       to=((top or {}).get("title") or "")[:60],
                       from_fig=(_fig_info.get("from") or {}).get("fig"),
                       to_fig=(_fig_info.get("to") or {}).get("fig"),
                       nulls=len(_fig_info.get("null") or []),
                       level=len(_fig_info.get("level") or []),
                       fp_hold=[(h.get("title") or "")[:40] for h in _fig_info.get("fp_hold") or []],
                       null_secs=_fig_info.get("null_secs"),
                       tried=len(_fig_info.get("tried") or []))
            except Exception as _fex:
                E.tlog("crown_by_figure", 0.0, error=type(_fex).__name__)
            if CLOSER_SPEED and top is not None and not mash:
                # CRATE_CLOSER_SPEED: an upload at the clip's own speed over one 1% to 2% off. Not on
                # a clip the audio confirmed holds two songs: the rival may be one song of the pair.
                for _r in _closer_speed(top, _source_v, [r for r in _clean_all if r[0] not in _rejects], base_artist):
                    _why = _time_reversed_null(src.get("audio"), _r[1].get("url"), _r[1].get("core"),
                                               floor=0.0, seek=_seek_of(_r[1]))
                    E.tlog("closer_speed", 0.0, ok=not _why, frm=(top.get("title") or "")[:60],
                           frm_v=top.get("vspeed"), frm_fp=round(float(top.get("fp") or 0.0), 4),
                           to=(_r[1].get("title") or "")[:60], to_v=_r[1].get("vspeed"),
                           to_fp=round(float(_r[1].get("fp") or 0.0), 4), url=(_r[1].get("url") or "")[:120])
                    if not _why:
                        top, _source_v = _r[1], _r[2]
                        res["fig_pitched"] = bool(_FIG_PITCH.search(
                            _fig_label(res, measured, _reup, top, _source_v) or ""))
                        break
            _hunt_ev(key, "k", 2)                           # PROGRESS 2026-09-29
            # CORRECTIONS 2026-09-29 (X-TO-FIX). The owners confirmed the right upload for
            # this clip. It is NEVER crowned blind: it takes the crown only if it passed the
            # engine's own editmatch (verify() against the clip audio), the keep bar, the
            # dead-link check, the same four crown gates every row above ran through, and
            # the time-reversed null control (corrections.verify_pick). If anything refuses
            # it, the reason is logged and the engine's own pick stands.
            _csaid = False                   # tt-1229: crowned at the correction's own speed (corrections.py --speed)
            if _corr is not None:
                _cs_hit = []

                def _cgate(c):
                    if E._is_tt(c.get("url")) and _corr_unproven(c):
                        return _corr_unproven(c), None          # tt-1229: a TikTok's title proves nothing
                    _w, _s = _crown_tempo_mismatch(c, measured, base_title, res=res)
                    if _w or _s is not None:
                        _said = _corr_said_speed(_corr, c)
                        if _said is not None:
                            _w, _s = None, _said
                            _cs_hit.append(_said)
                    if not _w and _corr.get("ear"):
                        # OWNER PICK 1223: an owner heard this upload next to the clip. The measured checks stand
                        # (verify, the keep bar, the speed above, the null control below); the gates that read
                        # titles do not. The case behind it: "(Slowed + Reverb)" at the clip's own speed, core 1.000,
                        # fp 0.92, refused for the word "slowed" because the clip itself measured as posted.
                        return None, _s
                    if not _w:
                        _w = _crown_contradicts(c, _gate_label, mdir, measured=measured,
                                                tilt_readable=(_s is None), named=base_title)
                    if not _w:
                        _w = _crown_other_song(c, _corr.get("song") or base_title, _reup, res)
                    if not _w:
                        _w = _rendition_original_why(c, res.get("rendition"))
                    if not _w and _corr.get("lib") and abs(float(c.get("bass_delta") or 0.0)) > E.BASS_STRIP_GAP:
                        _w = "%.0f dB off the clip's bass" % abs(float(c.get("bass_delta") or 0.0))      # CRATE_KNOWN_LIB
                    return _w, _s
                try:
                    _crow, _csv, _cwhy, _ctr = CX.verify_pick(
                        _corr["right_url"], verified, edit.get("ranked") or [],
                        edit.get("corr_rows") or [], E.CORE_KEEP, _cgate,
                        lambda c: _time_reversed_null(src.get("audio"), c.get("url"),
                                                      c.get("core"), seek=_seek_of(c)),
                        _is_dead, gone=_dead_in)
                except Exception as _cex:
                    _crow, _csv, _cwhy, _ctr = None, None, "check failed: %s" % type(_cex).__name__, True
                _corr_res = {"entry": _corr, "ok": _crow is not None, "why": _cwhy,
                             "transient": _ctr, "core": (_crow or {}).get("core"),
                             "title": (_crow or {}).get("title")}
                E.tlog("correction", 0.0, ok=_crow is not None, why=(_cwhy or "")[:160],
                       right=_corr["right_url"][:120],
                       moved=bool(_crow is not None and _crow is not top),
                       core=(_crow or {}).get("core"))
                _csaid = _crow is not None and bool(_cs_hit)
                if _csaid:                   # its row says "cut from", never "different edit" (_gate_rows)
                    _clean_all.append((len(verified), _crow, _csv))
                if _crow is not None:
                    top, _source_v = _crow, _csv
                    for _k in ("unsure", "weak_exact", "crown_rejected", "crown_by_figure"):
                        res.pop(_k, None)
                    for _ri in [i for i, (_w, _c) in _rejects.items() if _c is _crow]:
                        _rejects.pop(_ri, None)
                    try:
                        res["fig_pitched"] = _csaid or bool(_FIG_PITCH.search(
                            _fig_label(res, measured, _reup, top, _source_v) or ""))
                    except Exception:
                        pass
            if top is None and _fs_read:
                # CRATE_FLOOR_SECT: nothing was crowned, so a floor-refused row whose SECTION proves
                # the recording at the clip's speed takes it (never raises: no crown, as today).
                try:
                    def _fs_gates(c):
                        return (_crown_tempo_mismatch(c, measured, base_title, res=res)[0]
                                or _crown_contradicts(c, _gate_label, mdir, measured=measured, named=base_title)
                                or _crown_other_song(c, base_title, _reup, res)
                                or _rendition_original_why(c, res.get("rendition")))
                    _fs_pick, _fs_log = _floor_sect_pick(
                        [(_i, _c, _fs_read.get(_i)) for _i, _c, _s in _fs_rows if _i in _fs_read], _fs_gates)
                    if _fs_pick is not None:
                        _fi, _fc, _fr = _fs_pick
                        _fc.update(_fr)                 # `verified` holds this dict
                        for _k, _r in enumerate(candidates):
                            if _r.get("url") == _fc.get("url"):
                                candidates[_k] = _cand_row(_fc)
                        _rejects.pop(_fi, None)
                        _fp_floor_hits = [c for c in _fp_floor_hits if c is not _fc]
                        top, _source_v = _fc, None
                        for _k in ("unsure", "weak_exact", "crown_rejected"):
                            res.pop(_k, None)
                        res["fig_pitched"] = bool(_FIG_PITCH.search(
                            _fig_label(res, measured, _reup, top, None) or ""))
                    E.tlog("floor_sect", 0.0, url=key[:120], crowned=(top or {}).get("url"),
                           title=((top or {}).get("title") or "")[:60], rows=_fs_log)
                except Exception as _fsex:
                    E.tlog("floor_sect", 0.0, url=key[:120], error=type(_fsex).__name__)
            _kp_rows, _kp_was = edit.get("kept_proven") or [], top
            if top is not None and _kp_rows:                            # CRATE_SITE_RANK
                _kp_rows = [] if (_corr_res or {}).get("ok") else _site_over(top, _source_v, _kp_rows, edit.get("proof_own") or ())
            if _kp_rows:
                # CRATE_KEEP_PROVEN: nothing was crowned, so a row the hunt proved and then wiped meets
                # every gate the walk has, the time-reversed null included. Never raises: no crown, as today.
                try:
                    def _kp_gates(c):
                        _w, _s = _crown_tempo_mismatch(c, measured, base_title, res=res)
                        _w = (_w or _crown_contradicts(c, _gate_label, mdir, measured=measured,
                                                       tilt_readable=(_s is None), named=base_title)
                              or _crown_other_song(c, base_title, _reup, res)
                              or _rendition_original_why(c, res.get("rendition"))
                              or _crown_fp_floor(c, _s))
                        if not _w and c.get("kept_why") == "site" and mash and float(c.get("fp") or 0.0) < E.MIX_FP:
                            _w = "one song of two reads as close"
                        if not _w and c.get("kept_why") == "site":      # its lane read these 20 s reversed, at a higher bar
                            _d = _dead_in(c.get("url"))
                            _w = "no answer from its link" if _d is None else "the upload is gone" if _d else None
                        elif not _w:
                            _w = "the upload is gone" if _is_dead(c.get("url")) else _time_reversed_null(
                                src.get("audio"), c.get("url"), c.get("core"), floor=0.0, seek=_seek_of(c))
                        return _w, _s
                    _kp_pick, _kp_sv, _kp_log = _kept_pick(_kp_rows, _kp_gates)
                    if _kp_pick is not None:
                        top, _source_v = _kp_pick, _kp_sv
                        for _k, _r in enumerate(candidates):     # its row on the page says what crowned it
                            if _r.get("url") == top.get("url"):
                                candidates[_k] = _cand_row(top)
                        for _i in [i for i, (_w, _c) in _rejects.items() if _c.get("url") == top.get("url")]:
                            _rejects.pop(_i)
                        verified[:] = [top if c.get("url") == top.get("url") else c for c in verified]
                        if not any(c is top for c in verified):
                            verified.append(top)
                        for _k in ("unsure", "weak_exact", "crown_rejected", "crown_by_figure"):
                            res.pop(_k, None)
                        res["fig_pitched"] = bool(_FIG_PITCH.search(
                            _fig_label(res, measured, _reup, top, _source_v) or ""))
                    E.tlog("kept_crown", 0.0, url=key[:120], crowned=(top or {}).get("url"),
                           title=((top or {}).get("title") or "")[:60], rows=_kp_log, was=(_kp_was or {}).get("url"))
                except Exception as _kpex:
                    E.tlog("kept_crown", 0.0, url=key[:120], error=type(_kpex).__name__)
            if getattr(E, "PROOF_LEAD", False) and edit.get("proofs") and not (_corr_res or {}).get("ok"):
                # CRATE_PROOF_LEAD: every rule above has spoken. Never raises: any failure is today's answer.
                try:
                    def _pl_dead(u, left):
                        d = _dead_in(u, left)
                        if d is None:
                            raise _ProofLate()
                        return d

                    def _pl_gates(c, left):
                        _w, _s = _crown_tempo_mismatch(c, measured, base_title, res=res)
                        if not _w and not E.proof_speed(c, src.get("audio")):
                            _w = "another speed on the finer reading"
                        return (_w or _crown_contradicts(c, _gate_label, mdir, measured=measured, tilt_readable=(_s is None),
                                                         named=base_title, title_rules=False)
                                or _crown_other_song(c, base_title, _reup, res)
                                or _rendition_original_why(c, res.get("rendition"))
                                or _crown_fp_floor(c, _s)
                                or ("the upload is gone" if _pl_dead(c.get("url"), left) else None))
                    _pl_t = time.time()
                    _pl_was = [(top or {}).get("title"), (top or {}).get("url"), (top or {}).get("fp"), (top or {}).get("vspeed"),
                               (top or {}).get("bass_delta")]
                    _pl, _pl_log = _proof_pick(top, edit["proofs"], _pl_gates,
                                               lambda c, left: E.proof_reversed(c, src.get("audio"), src.get("tmp"), left),
                                               bool(mash), edit.get("proof_own") or (), secs=_link_left[0])
                    if _pl is not None:
                        _pl_row = _cand_row(_pl)                 # its row on the page says what crowned it
                        _pl_fig = bool(_FIG_PITCH.search(_fig_label(res, measured, _reup, _pl, None) or ""))
                        top, _source_v, res["fig_pitched"] = _pl, None, _pl_fig
                        candidates[:] = [_pl_row if _r.get("url") == top.get("url") else _r for _r in candidates]
                        verified[:] = [top if c.get("url") == top.get("url") else c for c in verified]      # in place: _gate_rows zips the two
                        if not any(c is top for c in verified):
                            verified.append(top)
                        for _i in [i for i, (_w, _c) in _rejects.items() if _c.get("url") == top.get("url")]:
                            _rejects.pop(_i)
                        for _k in ("unsure", "weak_exact", "crown_rejected", "crown_by_figure"):
                            res.pop(_k, None)
                    E.tlog("proof_lead", time.time() - _pl_t, url=key[:120], moved=_pl is not None, was=_pl_was,
                           crowned=(top or {}).get("url"), rows=_pl_log)
                except Exception as _plex:
                    E.tlog("proof_lead", 0.0, url=key[:120], error=type(_plex).__name__)
            _pt = edit.get("producer_lane")
            if _pt is not None:
                # CRATE_PRODUCER_TRACKS: the last rule. Never raises: any failure is today's answer.
                _pt_t, _pt_row, _pt_why = time.time(), None, None
                try:
                    def _pt_gates(c):
                        _w, _s = _crown_tempo_mismatch(c, measured, base_title, res=res)
                        return (_w or ("another speed" if _s is not None else None)
                                or _crown_contradicts(c, _gate_label, mdir, measured=measured, named=base_title, title_rules=False)
                                or _crown_other_song(c, base_title, _reup, res)
                                or _rendition_original_why(c, res.get("rendition"))
                                or _crown_fp_floor(c, None))
                    _pt_row, _pt_why = _producer_take(_pt, top, bool(mash), t0 + SCAN_DEADLINE_S - 10.0 - time.time(), _pt_gates, _dead_in)
                    if _pt_row is not None:
                        _pt_fig = bool(_FIG_PITCH.search(_fig_label(res, measured, _reup, _pt_row, None) or ""))
                        _pt_cand = _cand_row(_pt_row)
                        top, _source_v, res["fig_pitched"] = _pt_row, None, _pt_fig
                        candidates[:] = [_pt_cand if _r.get("url") == top.get("url") else _r for _r in candidates]
                        verified[:] = [top if c.get("url") == top.get("url") else c for c in verified]      # in place: _gate_rows zips the two
                        if not any(c is top for c in verified):
                            verified.append(top)
                        for _i in [i for i, (_w, _c) in _rejects.items() if _c.get("url") == top.get("url")]:
                            _rejects.pop(_i)
                        for _k in ("unsure", "weak_exact", "crown_rejected", "crown_by_figure"):
                            res.pop(_k, None)
                except Exception as _ptex:
                    _pt.done()
                    _pt_why = "error " + type(_ptex).__name__
                if _pt_why != "answered" or _pt.launched:
                    E.tlog("producer_tracks", time.time() - _pt_t, url=key[:120], crowned=(_pt_row or {}).get("url"),
                           **dict(_pt.log(), why=_pt_why))
            if top is None:
                # every row above the bar was refused - report the FIRST refusal, which is
                # the one about the strongest candidate and the one worth showing.
                if _rejects:
                    _first_reject = _rejects[min(_rejects)]
                    res["crown_rejected"] = _first_reject[0]
                    res["weak_exact"] = round(_first_reject[1].get("core") or 0, 3)
                    res["unsure"] = True
                # ROOTFIX B: nothing crowned because the fp floor refused the nearest
                # remix. When phase 1 measured a clean resample of the base song (2+
                # agreeing, skew-corrected hits of one track), the honest answer is that
                # song at that speed, not the nearest upload. Display data only.
                _sae = (fp or {}).get("speed_eff") or {}
                if (_fp_floor_hits and base_title and _sae.get("n", 0) >= 2
                        and (_sae.get("spread") or 1.0) <= 0.01):
                    res["source_at_speed"] = {
                        "title": base_title, "artist": base_artist,
                        "speed": (fp or {}).get("edit_label"), "x": _sae.get("x"),
                        "n": _sae.get("n"),
                        "why": ("no upload at this tempo and key passed; the original, "
                                "with its tempo changed and its key kept")
                        if res.get("pitch_kept") else
                        "no upload at this speed passed; the original, re-pitched"}
                    E.tlog("source_at_speed", 0.0, title=(base_title or "")[:60],
                           speed=(fp or {}).get("edit_label"), n=_sae.get("n"))
            try:
                # ROOTFIX (observational, writes only under CRATE_TIMING): the raw evidence
                # behind the crown and the pool, so fp can be read per scan.
                def _ev(c):
                    return [round(float(c.get("fp") or 0.0), 4), round(float(c.get("core") or 0.0), 4),
                            round(float(c.get("arr") or 0.0), 4), c.get("vspeed"),
                            (c.get("title") or "")[:60], (c.get("url") or "")[:120]]
                E.tlog("crown_evidence", 0.0, crown=_ev(top) if top else None,
                       pool=[_ev(c) for c in (verified or [])[:10]],
                       rejected=[[(w or "")[:70]] + _ev(c) for w, c in list(_rejects.values())[:10]])
            except Exception:
                pass
            if _stl is not None:           # CRATE_SETTLE_SHADOW: the real crown (read only)
                _stl.crown_final(top, verified, _dead_pre)
            if getattr(E, "HEARD_LINE", False):
                try:        # CRATE_HEARD_LINE: did a heard-line (or lone-pair) row take the crown?
                    E.tlog("heard_crown", 0.0, crowned=bool(top is not None and top.get("heard_lane")),
                           crown_why=(top or {}).get("recall_why"), crown=((top or {}).get("title") or "")[:60],
                           crown_url=((top or {}).get("url") or "")[:120],
                           heard_rows=[[(c.get("title") or "")[:50], c.get("recall_why"), c.get("core"),
                                        c.get("fp"), c.get("vspeed")]
                                       for c in (candidates or []) if c.get("heard_lane")][:8])
                except Exception:
                    pass
            _gate_rows(candidates, verified, _rejects, _clean_all, measured, base_title,
                       _gate_label, mdir, _reup, res)
            if CLOSEST_PROVEN and top is None and not mash:
                try:
                    _pv = _show_proven_row(candidates, _rejects, base_title, base_artist)
                    if _pv:
                        E.tlog("closest_proven", 0.0, url=key[:120], shown=_pv[:120])
                except Exception as _pex:
                    E.tlog("closest_proven", 0.0, url=key[:120], error=type(_pex).__name__)
            # NULL CONTROL on the survivor. Runs last and only on a core >= CORE_SAME
            # claim, so it costs one download plus one verify on the single candidate we
            # are about to present as proven.
            if top:
                # THE ROW THE GATES APPROVED, not always row 1. With the fall-through
                # loop above, `top` can be verified[1] or lower; candidates[] is the
                # display list built from the same `verified` order, so match by url
                # rather than assuming index 0.
                exact = next((c for c in candidates
                              if c.get("url") == top.get("url")), None)
                if exact is None:
                    # The walk's pick sat past the 6 display rows. Showing candidates[0]
                    # in its place (the old fallback) put a row the engine did not pick,
                    # often one its gates refused, under "the exact version playing". The
                    # pick joins the list instead, so the phone shows what the engine
                    # found (task A2).
                    exact = _cand_row(top)
                    candidates.append(exact)
                res["decisive"] = bool(edit.get("decisive"))
                if _source_v is not None:
                    # Say what this crown IS. Not "the exact edit" - the SOURCE, with the
                    # clip running off its tempo. Presentation can then stop short of the
                    # "exact version" claim on a row we have not earned it on.
                    res["crown_is_source"] = True
                    if _csaid:
                        res["crown_is_edit"] = True      # tt-1229: somebody's edit the reel re-sped, not the plain song
                        # one speed on the card: the saved one, which the engine's own coarser reading agreed with
                        exact["vspeed_read"], exact["vspeed"] = exact.get("vspeed"), round(float(_source_v), 4)
                else:
                    # INSIDE THE GATE BUT NOT DEAD ON. _TEMPO_TOL admits a crown up to
                    # about 3.5% off the clip; speed_exact's own "exact" bucket is 2%.
                    # A crown in between is the right family at not quite the right
                    # tempo, and the card was calling it a 100% match (clip 25: 3.9%
                    # slower, "you said 100% match but it wasn't"). Say the number.
                    _tv = top.get("vspeed_locked")
                    if _tv is None:
                        _tv = top.get("vspeed")
                    if _tv and float(_tv) > 0 and abs(math.log2(float(_tv))) > _TEMPO_EXACT:
                        # vspeed is the clip's tempo over the upload's, so v > 1 means the
                        # upload is the slower of the two.
                        res["crown_tempo_off"] = ("this upload runs about %.0f%% %s than the "
                                                  "clip" % (abs(1.0 - 1.0 / float(_tv)) * 100.0,
                                                            "slower" if float(_tv) > 1.0
                                                            else "faster"))
            else:
                _source_v = None

            # PER-SECTION HUNT. Only ever runs on a clip the mashup pass proved holds
            # two songs, so a single-song lookup pays nothing for this.
            if mash:
                _t = time.time()
                res["sections"] = _hunt_sections(loop, ctx, exact, candidates)
                E.tlog("hunt_sections", time.time() - _t)

            # (the speed measurement used to live HERE, below the gates. It is now above
            #  them - see "MEASURE THE SPEED *BEFORE* JUDGING THE CROWN". `measured` is
            #  already populated by the time we reach this line.)

            # A re-upload credit's phase-1 label is direction-only, None, or (with
            # CRATE_REUPLOAD_LABEL=credit) relative to the copy, so a confident "as posted"
            # against the ORIGINAL is a finding the branches below would keep as silence.
            # Say it. Written after the gates, which read the sweep's label (_gate_label),
            # so no gate sees a label it did not see before. `measured` itself is new on
            # this path, and the gates do read that.
            if _reup is not None:
                if (measured and measured.get("confident")
                        and measured.get("label") == "as posted"):
                    res["speed"] = "as posted"
                if isinstance(res.get("reupload"), dict):
                    res["reupload"].update({k: v for k, v in _reup_rec.items()
                                            if v is not None})

            if top:
                # the winning upload NAMES its own transform ("slowed"/"sped") - a strong
                # prior for DIRECTION - but the MAGNITUDE must be measured vs the original,
                # never invented. A confident measurement is authoritative for both;
                # otherwise report the title's direction with NO fabricated ratio (doctrine:
                # don't invent a speed you can't verify).
                et = (top.get("title") or "").lower()
                t_slow = bool(re.search(r"\b(slowed|slow|daycore)\b", et))
                t_fast = bool(re.search(r"\b(sped|speed ?up|nightcore)\b", et))
                if measured and measured.get("label") != "as posted" and not _csaid:
                    res["speed"] = measured["label"]
                    res["speed_measured"] = measured.get("speed")
                    res["speed_refs"] = measured.get("agree")
                elif measured and measured.get("confident") and not _csaid:
                    # A CONFIDENT "as posted" is real evidence, not silence - the crowned
                    # upload's own title must never override it into a fabricated slow/
                    # sped claim. ("Safe and Sound (hardtekk)": the bass-robust consensus
                    # measured the clip dead-on the plain original's speed (deadband) while
                    # the crowned candidate's title said "slowed" - keeping the title's
                    # word here reported "Slowed" on a clip that measurably wasn't.) Only
                    # fall through to the title-direction prior when we have NO confident
                    # reading either way.
                    pass
                elif _source_v is not None:
                    # THE REFUSAL STRING WAS THE MEASUREMENT. The soft band only admits an
                    # upload that is provably the same recording (core >= CORE_SAME) and
                    # claims no pitch of its own, so `vspeed` against it is a legitimate
                    # clip-vs-original ratio, not the forbidden "magnitude derived from a
                    # fellow edit". ski slopes: payload said "as posted", the gate had
                    # computed 0.90 and printed it inside a refusal, and Roham said "think
                    # this clip was slowed a bit". Tagged so it can never be confused with
                    # the bass-robust consensus.
                    res["speed"] = "%s ~%.2fx" % (
                        "slowed" if _source_v < 1.0 else "sped up", _source_v)
                    res["speed_measured"] = round(_source_v, 4)
                    res["speed_source"] = "crown_tempo"
                else:
                    cur = res.get("speed") or "as posted"
                    cur_slow, cur_fast = "slow" in cur, "sped" in cur
                    if (t_slow and not cur_slow) or (t_fast and not cur_fast):
                        res["speed"] = "slowed" if t_slow else "sped up"
                # bass boost is part of the edit's identity - surface it, only when the
                # CROWNED candidate itself measures meaningfully bassier than the clip.
                # `edit["bass_boosted"]` (bassy) is a FAMILY-WIDE flag: True whenever ANY
                # editmatch candidate anywhere in the whole search pool is >BASS_STRIP_GAP
                # dB bassier than the clip - even a candidate that ISN'T the one that won.
                # A hugely popular song (Blueface "Respect My Cryppin'") always has a
                # handful of generic "<song> BASS BOOSTED" YouTube spam re-uploads
                # (cand_tilt up to +25dB) that exist for nearly any viral track regardless
                # of what the TikTok clip actually used; those alone pulled bassy=True
                # even though the CROWNED upload's own bass_delta was only -4.1dB (clip
                # 13.9dB vs cand_tilt 18.0dB) - mild, nowhere near the same BASS_STRIP_GAP
                # (6dB) bar the ranking itself requires to call a family "boosted". The old
                # code slapped "+ bass boosted" onto the badge from the global flag alone,
                # so a clip Roham confirmed by ear is "not even bass boosted, just slowed"
                # still got the bass-boosted label. Check the WINNER's own bass_delta
                # instead (bass_delta = clip_tilt - cand_tilt; negative = candidate has
                # more bass than the clip).
                #
                # Also require `decisive`: on "Respect My Cryppin'" several near-tied
                # same-recording candidates (finals within 0.01-0.02 of each other) cluster
                # right around the family's bass ceiling purely because that's a hugely
                # popular song with many independent re-uploads at slightly different bass
                # levels - none of them decisively THE edit (find_edit's own margin check
                # already says so). Confidently tacking "+ bass boosted" onto a coin-flip
                # pick overstates certainty the audio evidence doesn't have; when the pick
                # itself isn't decisive, report the (still trustworthy) base+speed and leave
                # the extra bass claim off rather than assert it from a toss-up.
                #
                # FINAL GATE, and the one that actually settles it: bass_delta is built
                # on _tilt_db, which compares two FIXED frequency bands and is therefore
                # NOT speed-invariant. Slowing a clip pitch-shifts the music out of those
                # bands, so slowing ALONE forges bass. Measured on synthetic ground truth
                # (testruns/gt, a real track processed by ffmpeg): a 0.8x slow with NO
                # bass change reads bass_delta -1.52 while a genuine 14 dB bass shelf
                # reads only +3.80 - barely 2.5:1, which is why slowed clips kept getting
                # labelled "bass boosted". verify() now also returns `slope_delta`, the
                # same measurement taken as a slope across log-frequency: a pitch shift
                # only translates a log-spectrum sideways and translating a line leaves
                # its slope alone, so the same slow-only case reads -0.225 against +0.734
                # for the real boost. Require BOTH, so a claim needs agreement from a
                # speed-contaminated measure AND a speed-invariant one.
                # Deliberately conservative: a boost ON a slowed clip reads only +0.138
                # (the shelf moves with the pitch shift), so it falls under this bar and
                # goes unlabelled. Missing a real boost is the acceptable failure here -
                # asserting one that isn't there is the bug Roham reported.
                cand_delta = top.get("bass_delta", 0.0) or 0.0
                slope_delta = top.get("slope_delta", 0.0) or 0.0
                if (edit.get("bass_boosted") and edit.get("decisive")
                        and cand_delta <= -E.BASS_STRIP_GAP
                        and slope_delta <= -SLOPE_BOOST_GAP):
                    base = res.get("speed") or "as posted"
                    res["speed"] = ("bass boosted" if base in (None, "as posted")
                                    else base + " + bass boosted")
                    res["bass_boosted"] = True
                # THE UPLOAD'S TITLE IS NOT A MEASUREMENT. Edit uploads are named by
                # whoever posted them and routinely overclaim: "SoIcyBoyz 3 (Best Bass
                # boosted)" measured 0.14 dB off the clip, i.e. identical EQ, and "Close To
                # Me [Bass Boosted]" measured -2.92 dB, under the gate. Both were shown to
                # Roham as the version, because a title was being read as a finding. Say
                # plainly when the name and the audio disagree instead of repeating a
                # claim we just failed to confirm.
                #
                # This used to cover the word "bass" and nothing else, which is why the
                # reverb complaint kept coming back: the crown "Lil Wayne - Love Me
                # (slowed + reverb)" carries an unmeasurable claim in the biggest text on
                # the screen and there was no rule that could touch it. `title_overclaims`
                # is now the general "your title says more than we checked" note, and the
                # bass leg keeps the same measured wording it had.
                _oc, _ockind = _unverified_claims(
                    top.get("title"), top.get("uploader"),
                    bass_delta=cand_delta,
                    bass_confirmed=bool(res.get("bass_boosted")))
                if _oc:
                    res["title_overclaims"] = _oc
                    res["title_overclaims_kind"] = _ockind
            elif measured and measured.get("label") != "as posted":
                # no crowned edit, but the clip still measures off-speed vs the original
                # (Dark Horse: Shazam matched it "straight"). Report the measured label.
                res["speed"] = measured["label"]
                res["speed_measured"] = measured.get("speed")
                res["speed_refs"] = measured.get("agree")
            elif (PREVIEW_SPEED_REF and not measured and _reup is None
                  and res.get("preview_url") and res.get("speed") == "as posted"
                  and res.get("speed_measured") is None):
                # GRADED #16: no crown, nothing measured, and phase 1's straight hit printed
                # "as posted". Every reference used to be a YouTube "official audio" upload,
                # and YouTube bot-walls this Mac, so the refs come back empty. The Apple
                # preview of the named song is the official master; measure against it with
                # the same confirm_ref + measure_consensus the speed block uses. LABEL ONLY:
                # it runs after every crown decision and feeds no gate.
                _pv = _preview_speed(src, res["preview_url"])
                if _pv and _pv.get("label") != "as posted":
                    res["speed"] = _pv["label"]
                    res["speed_measured"] = _pv.get("speed")
                    res["speed_refs"] = _pv.get("agree")
                    res["speed_source"] = "apple_preview"

            # THE CROWD ALREADY CALLED IT. Only when NO upload was crowned: the comments
            # (or caption, or the sound page) named the base song together with its
            # edit family, and the measured speed does not contradict it. Carried as
            # `crowd_version` so the screen leads with "the comments call it X, and the
            # audio agrees" instead of "under our bar, best match 17%". Ranking, the
            # gates above and `unsure` are untouched - see E.crowd_version_claim for the
            # clip this was measured on (ZSqGqdJuD) and the rules.
            # Sits BELOW the speed rewrite above on purpose: until that `elif measured`
            # branch runs, res["speed"] is still the phase-1 sweep label, and the
            # bass-robust consensus can rewrite it to the other direction (the same
            # staleness `_crown_contradicts` had, see the "MEASURE THE SPEED *BEFORE*"
            # note). Asked here, `agrees` is judged against the label the badge shows.
            if top is None and res.get("unsure") and base_title:
                try:
                    _cv = E.crowd_version_claim(base_title, hint_texts, res.get("speed"))
                except Exception:
                    _cv = None
                if _cv:
                    res["crowd_version"] = _cv
                    E.tlog("crowd_version", 0.0, agrees=_cv.get("agrees"),
                           family=",".join(_cv.get("family") or []))

            # ROOTFIX A/D: THE BASE FOLLOWS A PROVEN NAME. The vote named one song, but a lane
            # searched a DIFFERENT name the evidence carried and found an upload the audio
            # PROVES (core >= CORE_SAME, raw fp above the random floor) at the clip's own
            # tempo, whose title carries that name. Then that name is the song:
            #   A  CRATE_POSTED_LANE   the as-posted 1.0x title the counter-speed vote overruled
            #      (Ddzm7FCS-0t: xundr's track is the Welcome To My Crib beat under the "Your
            #      next opponent is you" vocal, so the vote named the beat at the beat's speed)
            #   D  CRATE_MASHUP_HALVES the reel's own "A X B" credit (DdrXqlANC_m: "Sounder- She
            #      Doesn't Mind X Danza Kuduro"; the vote named "Reggae She Doesnt Mind" 0.82x)
            # The card then names that song, as posted, instead of the vote's pick.
            try:
                _named = _proven_name(fp, src, top, exact)
                if _named is None and top is not None and top.get("producer_lane"):     # CRATE_PRODUCER_TRACKS
                    _named = _producer_card(top, _pt.plan["names"]) + ("producer_tracks",)
                if _named:
                    res["base_from_lane"] = {"was": res.get("base_song"),
                                             "was_artist": res.get("base_artist"),
                                             "was_speed": res.get("speed"), "lane": _named[2]}
                    res["base_song"], res["base_artist"] = _named[0], _named[1]
                    res["speed"] = "as posted"
                    E.tlog("base_from_lane", 0.0, lane=_named[2], base=(_named[0] or "")[:60],
                           artist=(_named[1] or "")[:40],
                           was=(res["base_from_lane"]["was"] or "")[:60])
                    if _named[2] == "producer_tracks":      # the store links, the cover and the preview were the other song's
                        _corr_song_links(res, (res["base_from_lane"]["was"], res["base_from_lane"]["was_artist"]),
                                         most=max(0.3, _pt_t + E.PRODUCER_WAIT - time.time()))
            except Exception as _bex:
                E.tlog("base_from_lane", 0.0, error=type(_bex).__name__)

            _cleanup(edit.get("tmp"))

        # If Shazam's ID is a likely-wrong cover AND nothing recovered the real song,
        # don't present the bogus name as the answer - say so honestly instead of
        # showing "Fade To Blue (Cover)" as if it were right (the Where-Have-You-Been case).
        # SUSPECT RESCUE (2026-12-09, ig:DeJFtm8h_cB, Roham: "This can't be happening"). Shazam
        # split between "lilith (instrumental)" by Regona (a cover, so suspect) and "Lilith" by
        # Saint Avangeline. The hunt then found "lilith - saint evangeline _ best part looped"
        # at core 1.000 / arr 0.55 (every other row under 0.6 core), withheld only because the
        # clip plays 5% faster. The card still said "No match". When an audio-proven row
        # (core >= CORE_SAME, arr >= 0.4) carries the base's own song word AND names another
        # song Shazam heard in this clip, that song is the answer and the rows stay on screen.
        if res.get("shazam_suspect") and not exact and SUSPECT_RESCUE:
            try:
                _rows = list(locals().get("verified") or [])
                _rows += [c for _w, c in (locals().get("_rejects") or {}).values()]
                _rows += list(candidates or [])
                _rs = _suspect_rescue(fp, base_title, _rows)
            except Exception as _rex:
                _rs = None
                E.tlog("suspect_rescue", 0.0, error=type(_rex).__name__)
            if _rs:
                res["base_rescued"] = {"was": res.get("base_song"), "was_artist": res.get("base_artist"),
                                       "by": (_rs[2].get("title") or "")[:120]}
                res["base_song"], res["base_artist"] = _rs[0], _rs[1]
                res.pop("shazam_suspect", None)
        if res.get("lone_answer") and not exact and _lone_backed(
                list(locals().get("verified") or []) + [c for _w, c in (locals().get("_rejects") or {}).values()], base_title):
            res.pop("shazam_suspect", None)         # an upload of that song is this recording at another speed
        if res.get("shazam_suspect") and not exact:
            res["base_uncertain"] = True
            res["base_song_guess"] = res.get("base_song")
            res["base_artist_guess"] = res.get("base_artist")
            res["base_song"] = None
            res["base_artist"] = None
            res["speed"] = None
            res["note"] = ("Couldn't confidently ID this one. Shazam matched a likely-wrong "
                           "cover, and nothing in the caption or comments named the real track.")
            if res.get("lone_answer"):
                res["note"] = "Couldn't confidently ID this one. Shazam heard a song only once, and no upload of it matches."

        # GRADED #36 (CRATE_LYRIC_NOCROWN, default "after" since 2026-09-30). The lane's own gate needs mashup
        # tier 2, which only runs when the two 12 s windows name different songs. On clip
        # 36 (Drake "Nonstop" vocals over Lord Wyse "Winning") shazamio has named "Orange
        # Soda" on BOTH windows in every scan on disk since 09-29 (10 of 10), so the lane
        # that names Nonstop (2 of 2 offline on today's audio) never starts. When no upload
        # was crowned, run it now, after every crown decision: display only, same 2-window
        # Genius vote, same LYRIC_JOIN cap below.
        if (_lyric_fut is None and LYRIC_NOCROWN and not LYRIC_NOWAIT
                and (not exact or LYRIC_AFTER) and fp and base_title
                and not res.get("base_uncertain") and src.get("audio")
                and os.path.exists(src["audio"]) and os.path.exists(WHISPER_BIN)
                and os.path.exists(WHISPER_MODEL)):
            _lyric_known = [base_title] + [s.get("title") or s.get("song") for s in
                                           (fp.get("songs") or []) + (fp.get("sections") or [])]
            if exact and exact.get("title"):
                _lyric_known.append(exact["title"])      # "after": the crown's own song is known
            _lyric_ex = ThreadPoolExecutor(max_workers=1)
            _lyric_fut = _lyric_ex.submit(_lyric_vocals, src["audio"], _lyric_known, _lyric_stt)
            _lyric_ex.shutdown(wait=False)
            E.tlog("lyric_nocrown", 0.0, early=_lyric_stt is not None)

        # VOCALS FROM THE LYRICS, collected only now: every crown decision above is final,
        # so this can add a row to the mix and nothing else. A crown whose own title
        # already names the song (an "A x B" mashup upload) needs no extra row.
        if _lyric_fut is not None:
            _t = time.time()
            _lv = _lyric_join(_lyric_fut)
            try:                         # display only: it can never fail the request
                _named = bool(_lv.get("song") and not res.get("base_uncertain") and not (
                    exact and _lyric_same(_s_core(_lv["song"]), _s_core(exact.get("title")))))
                if _named:
                    _lyric_attach(res, _lv, base_title, base_artist, exact)
            except Exception as _ex:
                _named, _lv = False, dict(_lv, none="attach %s" % type(_ex).__name__)
            E.tlog("lyric_lane", time.time() - _t, stt=_lv.get("stt"), song=_lv.get("song"),
                   run=_lv.get("run"), lines=_lv.get("lines"), why=_lv.get("none"),
                   attached=bool(_named))

        if exact or (fp and not res.get("base_uncertain")):
            res["result"] = "found"
            res["exact"] = exact
            res["candidates"] = candidates
        elif res.get("base_uncertain"):
            res["result"] = "uncertain"
        else:
            res["result"] = "no_match"
        _rendition_final_speed(res)
        if (getattr(E, "TEMPO_KEPT", False) and res.get("pitch_kept") and res.get("speed")
                and "pitch kept" not in res["speed"]):
            res["speed"] = res["speed"] + ", pitch kept"       # CRATE_TEMPO_KEPT: display
        _write_figs(res)
        _closest_pick(res)               # FIX 7: names the closest version card, display only
        _resped_lead(res)                # CRATE_RESPED_LEAD (play-1218): off by default
        # RESULT LADDER: the version card on every found answer, from the rows the hunt found
        # (measured or not) and the reel's own audio label, display only
        _version_ladder(res, pool=(edit or {}).get("pool_unmeasured"),
                        label=_ladder_label(src.get("credit_title")))
        _similar_edits(res, edit, measured, edit_label, base_title)    # CRATE_DIR_ALIGN, adds only
        res["edits_pending"] = False
        res["hunted"] = True             # SPEED FIX 1: a replay of this answer shows the hunt step
        res["secs"] = round(time.time() - t0, 1)
        _shadow = bool(ctx.get("shadow"))   # SPEED FIX 2: the safety net's own hunt
        E.tlog("request_done", time.time() - t0, url=key,                 # APPLYALL 2026-09-29
               outcome="shadow" if _shadow else "hunt")
        E.tlog("scan_path", time.time() - t0, url=key, path="shadow" if _shadow else "full",
               oscore=ctx.get("oscore"), total=round(time.time() - t0, 2),
               ovetoes=ctx.get("ovetoes"))
        if _corr_res is not None:
            # CORRECTIONS 2026-09-29: the answer says it came from a correction; a refused
            # one says why. last_check goes back onto the entry (corrections.py list shows
            # it, /fixes stops announcing a fix that fails), and the TikTok sound is learned
            # when this clip's sound is its audio, so every video on that sound gets the fix.
            _ce = _corr_res["entry"]
            _islib = bool(_ce.get("lib"))         # CRATE_KNOWN_LIB: nobody corrected this reel; a refusal says nothing
            if not _islib:
                res["correction"] = {"url": _ce["right_url"],
                                     "title": ((_corr_res["title"] if _corr_res["ok"] else None)
                                               or _ce.get("right_title") or ""),
                                     "ok": _corr_res["ok"]}
            if _corr_res["ok"]:
                res["from_correction"] = True
                if _ce.get("song") and _corr_song_keeps_proven(res, _ce["song"]):
                    # CARD30: the base already follows the crowned upload's own title
                    # (ROOTFIX A/D, speed "as posted" for THAT title), so the entry's song
                    # would pair a different song with a speed measured for this one.
                    E.tlog("correction_song", 0.0, kept=(res.get("base_song") or "")[:60],
                           entry=(_ce["song"] or "")[:60],
                           lane=(res.get("base_from_lane") or {}).get("lane"))
                elif _ce.get("song"):
                    _was = (res.get("base_song"), res.get("base_artist"))
                    res["base_song"] = _ce["song"]
                    res["base_artist"] = _ce.get("artist") or res.get("base_artist")
                    if E._is_tt(_ce["right_url"]):
                        _corr_song_links(res, _was)
            elif _corr_res["why"] and not _islib:
                res["correction"]["why"] = _corr_res["why"]
            if _islib:
                E.tlog("known_lib_end", 0.0, url=key[:120], ok=_corr_res["ok"], why=(_corr_res["why"] or "")[:160], right=_ce["right_url"][:120], fp=_ce.get("lib_fp"))
                _corr_res = None
            elif not _corr_res["transient"]:
                _csid = (src.get("sound_id") if (_corr_res["ok"] and _corr_sound_ok(src)
                                                  and not _phone_unconfirmed(res)) else None)
                try:
                    CORR.note_check(_ce, _corr_res["ok"], _corr_res["why"], _corr_res["core"],
                                    _csid, _corr_res["title"])
                except Exception:
                    pass
        if ctx.get("shadow"):
            return res                   # SPEED FIX 2: the safety net never caches or counts
        _held = _hold_best(ctx, res)     # ONE REEL, ONE BEST ANSWER: never downgrade
        if _held is not None:
            return _held
        if (_corr_res is None or not _corr_res["transient"]) and not res.get("hunt_budget"):
            # (a correction that was never even downloaded is retried on the next scan)
            # HUNT BUDGET: nor is a hunt the budget cut short cached (it ends early only when
            # the downloader is degraded; the next scan of this clip does the real work)
            _cache_put(key, res)
            _sound_cache_put(src, res)       # answer the SOUND, not just this clip
            _vid_put(key, res, ctx.get("base_view"))     # SPEED FIX 1: and the VIDEO
        else:
            _hunt_cut_store(key, res, ctx, _corr_res is None)
        return res
    finally:
        E.CAND_HOOK = _prev_cand_hook
        if _stl is not None:               # CRATE_SETTLE_SHADOW: decide the probes after the answer
            try:
                _stl.finish_async(sys.modules[__name__], E._SETTLE.raw_tlog(E),
                                  {"hunt_budget": bool((edit or {}).get("hunt_budget")),
                                   "shadow_hunt": bool(ctx.get("shadow"))})
            except Exception:
                pass
        E.hunt_hook_set(None)                               # PROGRESS 2026-09-29
        E.hunt_rows_set(None)                               # WAIT CARD 1223
        if isinstance(edit, dict) and edit.get("producer_lane") is not None:
            edit["producer_lane"].done()                    # CRATE_PRODUCER_TRACKS: on every path, before its folder goes
        # COLLECT THE REFERENCE HUNT BEFORE THE TEMP DIR IT WRITES INTO IS REMOVED.
        # This is a RETENTION guard, not tidiness: it downloads audio into src["tmp"],
        # and audio that lands there after _cleanup has run is audio this server kept.
        # Transient processing is a materially different legal posture from a retained
        # audio cache (see legal.md), so a file surviving the request is not acceptable.
        #
        # By here the edit hunt has run, so on every measured path the thread finished
        # long ago and this costs nothing. The short ceiling keeps a hung yt-dlp from
        # holding the request open, and if it IS still running the dir is swept again
        # the moment it stops, on a daemon thread nobody waits for.
        # APPLYALL 2026-09-29 (review finding 5): the re-upload prefetch (_reup_fut) writes
        # pre_ro*.wav into the same dir and was joined only inside the speed block, so it
        # gets the same sweep-later treatment. It is never waited on here (timeout 0), so
        # the answer goes out exactly as fast as before.
        for _pf in (_ref_fut, _reup_fut):
            if _pf is None:
                continue
            try:
                _pf.result(timeout=5 if _pf is _ref_fut else 0)
            except Exception:
                pass
            if not _pf.done():
                _td = src.get("tmp")
                def _sweep_later(_f=_pf, _d=_td):
                    try:
                        _f.result(timeout=180)
                    except Exception:
                        pass
                    _cleanup(_d)
                threading.Thread(target=_sweep_later, daemon=True).start()
        loop.close()
        # APPLYALL 2026-09-29: the candidate WAVs. Removed on the success path above, and
        # here on every other path (an exception after find_edit returned left them).
        if isinstance(edit, dict):
            _cleanup(edit.get("tmp"))
        _cleanup(src.get("tmp"))


# APPLYALL 2026-09-29 (review finding 12): REQUEST_DONE ON EVERY PATH THAT ENDS A SCAN.
# request_start is logged by every _phase1, request_done only at the end of phase 2, so a
# sound-cache hit, a TikTok rate limit, a named-no-hunt answer or an exception left an open
# start that run_batch_helpers.live_busy() read as a live user scan for 180 s. `outcome`
# keeps speed analyses able to filter to full hunts ("hunt", logged in _phase2). A /base
# that PARKS its session logs nothing: its hunt is still to come.
def _log_done(key, t0, outcome, **extra):
    E.tlog("request_done", time.time() - t0, url=key, outcome=outcome, **extra)
    # SPEED FIX 2: every scan logs its path and total; these never reached a hunt
    E.tlog("scan_path", time.time() - t0, url=key, path=outcome, oscore=None,
           total=round(time.time() - t0, 2))


def _p1(url, key, forced=False):
    """_phase1, plus request_done when no phase 2 will follow. -> (res, ctx).
    `forced` (?nocache=1): this scan's Shazam probes skip the answer memo (find_song)."""
    t0 = time.time()
    _ftok = _FS.FORCED.set(bool(forced))
    try:
        res, ctx = _phase1(url, key, t0)
    except Exception as e:
        # the exception text, so an "error" in the tlog says why (server job B: an IG
        # "error" in 0.26 s left nothing but the outcome to go on). Never a token: these
        # are the engine's own RuntimeError sentences (ig.py, get_source).
        _err = ("%s: %s" % (type(e).__name__, e))[:200]
        _log_done(key, t0, "error", err=_err)
        print("scan error after %.2fs: %s" % (time.time() - t0, _err), flush=True)
        raise
    finally:
        _FS.FORCED.reset(_ftok)
    if not (ctx and ctx.get("worth")):
        r = res or {}
        # RESULT LADDER on the named path (no hunt): the original release when it plays, no
        # search here so naming is never slower; a card with nothing to play has the page ask
        # /versions, with the card's loading state in its place
        if not r.get("version_card") and not r.get("gate_hit"):   # (a gated replay keeps its own)
            _version_ladder(r, label=_ladder_label(((ctx or {}).get("src") or {}).get("credit_title")),
                            search=False)
        _log_done(key, t0, "sound_cache" if r.get("from_sound_cache") else
                  "gate" if r.get("gate_hit") else
                  r.get("result") if r.get("result") in
                  ("rate_limited", "no_match", "uncertain", "error") else "named")
    return res, ctx


def _p2(ctx, on_cand=None):
    """_phase2, plus request_done when it raises (its own success path logs "hunt")."""
    try:
        r = _phase2(ctx, on_cand=on_cand)
    except Exception:
        _log_done(ctx.get("key"), ctx.get("t0") or time.time(), "error")
        raise
    _fast_measure_log(ctx, r)
    if EARLY_ORIGINAL != "off":
        _early_orig_check(ctx, r)          # EARLY ORIGINAL: did the hunt agree (log only)
    _song_preview_fill(r)
    return r


def _song_preview_fill(r):
    """A PLAYABLE SONG CARD (Konnor 2026-12-09, TikTok: "shows closest version and can't play
    it"). When the hunt crowns nothing and Apple Music gave no 30 s preview (KTE by EFFXCT,
    North Pole by prodbyCyn: no preview_url), the song card had no play button. Deezer's
    studio preview (_deezer_studio: title and artist must agree, renditions skipped) fills it.
    Runs after the hunt, so naming the song is never slower."""
    try:
        if (isinstance(r, dict) and r.get("base_song") and not r.get("preview_url")
                and not r.get("exact")):
            _dz = _deezer_studio(r.get("base_song"), r.get("base_artist"))
            _via = "studio" if _dz else None
            if not _dz:
                # SHAZAM NAMED A RE-UPLOADER (2026-12-09, ig:DgrkakjgETt: "Danza Kuduro" by
                # "Montana Skils", on no catalog at all: Apple 0, Deezer 0, YouTube 0). The real
                # recording's artist is confirmed by an audio-kept row on this answer ("don omar -
                # danza kuduro [slowed + reverb]"), so that artist's studio preview plays the song.
                for c in (r.get("candidates") or []):
                    if (c.get("core") or 0) < E.CORE_KEEP:
                        continue
                    who = (c.get("uploader") or "") + " " + (c.get("title") or "")
                    for part in re.split(r"\s+[-|]\s+|,", c.get("title") or ""):
                        part = part.strip()
                        if part and not L._close(part, r.get("base_song")) and len(part) <= 40:
                            _dz = _deezer_studio(r.get("base_song"), part)
                            if _dz:
                                _via = "row:" + part[:30]
                                break
                    if _dz:
                        break
            E.tlog("song_preview_fill", 0.0, ok=bool(_dz), via=_via)
            if _dz:
                r["preview_url"] = _dz[0]
    except Exception:
        pass


# ------------- THE RESULT LADDER (Konnor's fix brief 2026-12-09, problems 1 and 2) -------------
# "Whatever the app identifies, it must also hand the person something they can open and play."
# Every found answer ends on one version card, decided here in this order, first step that gives
# a playable result wins:
#   1 version   the hunt crowned an upload, or an upload the audio ties to the recording stands as
#               the closest version (_closest_pick "crown" / "upload"). The page draws it exactly
#               as before (Clarity best part - slowed is this step and is untouched).
#   2 title     no such upload: the best SoundCloud / YouTube upload that NAMES the song and its
#               artist (or the reel's own named audio label), from the rows the hunt found but
#               could not measure (crate_engine.pool_unmeasured: encrypted label uploads, the
#               YouTube wall), the rows it measured below CORE_KEEP, then a fresh title search.
#               Ranked: label hit, the clip's speed family (a plain clip wants the plain title,
#               a slowed clip a slowed one), Shazam's full title, measured core, the artist's own
#               upload, SoundCloud, plays. Shown by name, never with a match figure.
#   3 original  nothing by name either: the original release with its 30 s Apple Music or
#               Deezer preview, or an exact SoundCloud / YouTube link of it.
#   4 none      nothing playable anywhere: "No playable version found", with SoundCloud and
#               YouTube searches typed in.
# Display only: no crown, row, figure or speed changes here. res["version_card"] carries it.
LADDER = os.environ.get("CRATE_RESULT_LADDER", "1") != "0"
LADDER_SEARCH_S = float(os.environ.get("CRATE_LADDER_SEARCH_S", "4.5") or 4.5)
LADDER_OTHERS = 8
_LADDER_JOIN = re.compile(r"\s(?:x|vs\.?|versus)\s|\bmashup\b|\s[×]\s", re.I)
_LADDER_SLOW = re.compile(r"\bslow|\bdaycore\b|\bscrewed\b", re.I)
_LADDER_SPED = re.compile(r"\bsped\b|\bspeed ?up\b|\bnightcore\b|\bfast(er)?\b", re.I)
_LADDER_YT = re.compile(r"^https://(?:www\.|m\.)?(?:youtube\.com/watch\?v=|youtu\.be/)([A-Za-z0-9_-]{11})")
_LADDER_SC = re.compile(r"^https://(?:m\.)?soundcloud\.com/[^/?#\s]+/(?!sets/|tracks$|albums$)[^/?#\s]+$")


def _ladder_fam(speed):
    """The clip's speed family from the payload's speed label, None when it was not measured."""
    s = (speed or "").lower()
    if not s:
        return None
    if "slow" in s:
        return "slow"
    if "sped" in s or "speed" in s or "nightcore" in s:
        return "sped"
    if "as posted" in s or "normal" in s:
        return "plain"
    return None


_LADDER_PLAINTAG = re.compile(r"\b(?:radio (?:edit|version|mix)|single (?:edit|version)|original mix|"
                              r"album version|explicit|clean|official (?:audio|video|music video)|"
                              r"lyrics?(?: video)?|visuali[sz]er|remaster(?:ed)?(?: \d{4})?)\b", re.I)


def _ladder_row_fam(title):
    t = _LADDER_PLAINTAG.sub(" ", title or "")   # a radio edit or an official upload is the plain release
    if _LADDER_SLOW.search(t):
        return "slow"
    if _LADDER_SPED.search(t):
        return "sped"
    if E.EDIT_WORDS.search(t) or E.OTHER_RENDITION.search(t) or _LADDER_JOIN.search(t):
        return "edit"
    return "plain"


def _ladder_words(s):
    s = unicodedata.normalize("NFKD", (s or "").replace("'", "").replace("’", "")).lower()
    return set(re.findall(r"[a-z0-9]+", s.encode("ascii", "ignore").decode()))


def _ladder_playable(url):
    u = url or ""
    return bool(_LADDER_SC.match(u) or _LADDER_YT.match(u))


def _ladder_label(credit_title):
    """The reel's or sound's own audio label, only when it names something ("Thunder slowed
    imagine dragons"), never a bare "Original audio" / "original sound - handle"."""
    t = (credit_title or "").strip()
    if not t or not E._is_named_credit(t):
        return ""
    t = re.sub(r"^(?:original (?:audio|sound)|son original|sonido original)\s*[-:]\s*", "", t, flags=re.I)
    return t[:80] if len(_closest_words(t)) >= 1 else ""


def _ladder_pick(res, rows, label=""):
    """-> (pick, others): the step-2 card row and the rest, from `rows` (pool + measured + search)."""
    song, artist = res.get("base_song") or "", res.get("base_artist") or ""
    sw = _closest_song_words(song)
    aw, an = _closest_words(artist, sw), _closest_artist_names(artist, sw)
    lw = _closest_words(label, sw) if label else set()
    # the label counts only when it names the identified song itself ("Thunder slowed imagine
    # dragons" for "Thunder"); a reel credited to another track (ig:DfAR-YTunyI: "TELL US WHAT YOU
    # WANT TO DO" over a Kiss It Better clip) is a different song and never promotes a row
    if not (sw and sw <= lw):
        lw = set()
    fam = _ladder_fam(res.get("speed"))
    full = _ladder_words(song)
    seen, ok = set(), []
    for r in rows:
        u = (r or {}).get("url") or ""
        if not u or u in seen or not _ladder_playable(u):
            continue
        if ((r.get("gate") or {}).get("kind") or "") in _CLOSEST_NOT_SAME:
            continue
        core = r.get("core")
        if isinstance(core, (int, float)) and core < 0.15:      # the page's SHELF_FLOOR: audio said no
            continue
        hay = "%s %s" % (r.get("title") or "", r.get("uploader") or "")
        lab = bool(lw and len(lw) >= 2 and lw <= _closest_words(hay, lw)
                   and sw <= _closest_words(r.get("title"), sw))
        if not (lab or (_closest_names_song(r.get("title"), sw, aw) and _closest_artist_named(r, an))):
            continue
        seen.add(u)
        up = _closest_words(r.get("uploader"), aw)
        own = any(n and n <= up for n in an) or bool(aw and aw <= up)
        key = (1 if lab else 0,
               1 if (fam and _ladder_row_fam(r.get("title")) == fam) else 0,
               1 if (full and full <= _ladder_words(r.get("title"))) else 0,
               round(float(core), 3) if isinstance(core, (int, float)) else -1.0,
               1 if own else 0,
               1 if (r.get("source") or "") == "soundcloud" else 0,
               int(r.get("plays") or 0))
        ok.append((key, r))
    ok.sort(key=lambda x: x[0], reverse=True)
    if not ok:
        return None, []
    return ok[0][1], [r for _, r in ok[1:]]


def _ladder_row(r, res):
    art = r.get("art") or r.get("thumb") or None
    if art and "sndcdn.com/" in art:
        art = re.sub(r"-(?:large|t\d+x\d+)\.(jpg|png)$", r"-t500x500.\1", art)   # 100 px -> 500 px
    out = {"url": r.get("url"), "title": r.get("title") or "", "uploader": r.get("uploader") or "",
           "source": (r.get("source") or ("soundcloud" if "soundcloud.com" in (r.get("url") or "")
                                          else "youtube")),
           "plays": int(r.get("plays") or 0), "art": art}
    if isinstance(r.get("core"), (int, float)):
        out["core"] = r.get("core")
    return out


def _ladder_search(res, label="", budget=None):
    """Step 2's own search: the label, "artist title" and the clip's edit word, SoundCloud's API
    and YouTube's search at once, `budget` seconds at most. -> pool-shaped rows."""
    song, artist = res.get("base_song") or "", res.get("base_artist") or ""
    if not song:
        return []
    main = re.split(r"\s*[,&]\s*|\s+(?:feat\.?|ft\.?|x)\s+", artist or "")[0].strip()
    core_song = re.sub(r"\s*[\(\[].*?[\)\]]", "", song).strip() or song
    fam = _ladder_fam(res.get("speed"))
    qs = []
    for q in ([label] if label else []) + ["%s %s" % (main, core_song),
                                           ("%s %s %s" % (main, core_song, "slowed" if fam == "slow" else "sped up"))
                                           if fam in ("slow", "sped") else ""]:
        q = (q or "").strip()
        if q and q.lower() not in [x.lower() for x in qs]:
            qs.append(q)
    jobs = [("sc", q) for q in qs] + [("yt", qs[1] if len(qs) > 1 and label else qs[0])]
    got, t0 = [], time.time()
    budget = LADDER_SEARCH_S if budget is None else budget

    def _one(job):
        kind, q = job
        if kind == "sc":
            return E._sc_api_search(q, limit=20, timeout=max(1.0, budget))
        return E._run_search_raw(("ytsearch6:", "youtube", q))
    ex = ThreadPoolExecutor(max_workers=len(jobs))
    try:
        futs = [ex.submit(_one, j) for j in jobs]
        for f in futs:
            try:
                got.extend(f.result(timeout=max(0.1, budget - (time.time() - t0))) or [])
            except Exception:
                pass
    finally:
        ex.shutdown(wait=False)        # hard-rules: a deadline must not re-block on its thread
    E.tlog("ladder_search", time.time() - t0, queries=qs, rows=len(got))
    return [dict(r, art=r.get("thumb")) for r in got]


def _ladder_original(res):
    """Step 3: the original release, playable. -> card or None."""
    song, artist = res.get("base_song") or "", res.get("base_artist") or ""
    for l in (res.get("links") or []):
        u = (l or {}).get("url") or ""
        if l.get("exact") and l.get("kind") in ("soundcloud", "youtube") and _ladder_playable(u):
            return {"step": 3, "kind": "original", "title": song, "artist": artist,
                    "source": l.get("kind"), "url": u, "art": res.get("art")}
    pv = res.get("preview_url") or ""
    if pv.startswith("https://audio-ssl.itunes.apple.com/") or (
            pv.startswith("https://") and (urlparse(pv).hostname or "").endswith(".dzcdn.net")):
        src = "apple" if "itunes.apple.com" in pv else "deezer"
        ap = ""
        for l in (res.get("links") or []):
            if (l or {}).get("kind") == "apple" and l.get("exact"):
                ap = l.get("url") or ""
        return {"step": 3, "kind": "original", "title": song, "artist": artist, "source": src,
                "url": ap or None, "preview": pv, "art": res.get("art") or _DZ_COVER.get(pv)}
    return None


def _version_ladder(res, pool=None, label="", search=True):
    """res["version_card"] for a found answer (see above). Never fatal, never touches a crown."""
    if not LADDER or not isinstance(res, dict):
        return
    try:
        if res.get("result") != "found" or not res.get("base_song"):
            return
        ex = res.get("exact") or None
        cl = res.get("closest") or {}
        if (ex and (ex.get("url") or ex.get("title"))) or cl.get("kind") in ("crown", "upload"):
            res["version_card"] = {"step": 1, "kind": "version"}
            return
        measured = [c for c in (res.get("candidates") or []) if isinstance(c, dict)]
        rows = list(pool or []) + measured
        pick, others = _ladder_pick(res, rows, label)
        searched = False
        if not pick and search:
            rows += _ladder_search(res, label)
            searched = True
            pick, others = _ladder_pick(res, rows, label)
        if pick:
            cand_urls = {c.get("url") for c in measured}
            card = {"step": 2, "kind": "title", "row": _ladder_row(pick, res),
                    "others": [_ladder_row(r, res) for r in others
                               if r.get("url") not in cand_urls][:LADDER_OTHERS],
                    "label": label or None, "searched": searched}
            if not card["row"].get("art") and res.get("art"):
                card["row"]["art"] = res.get("art")
        else:
            if search:
                _song_preview_fill(res)          # step 3 needs the studio preview when Apple gave none
            card = _ladder_original(res)
            if card is None:
                q = " ".join(x for x in (re.split(r"\s*[,&]\s*", res.get("base_artist") or "")[0],
                                         res.get("base_song")) if x).strip()
                card = {"step": 4, "kind": "none", "q": q,
                        "search": {"soundcloud": "https://soundcloud.com/search?q=" + quote(q),
                                   "youtube": "https://www.youtube.com/results?search_query=" + quote(q)}}
            card["searched"] = searched
        if not res.get("art"):
            res["art"] = ((card.get("row") or {}).get("art") or card.get("art")) or res.get("art")
        res["version_card"] = card
        E.tlog("version_ladder", 0.0, url=res.get("url"), step=card["step"], kind=card["kind"],
               searched=searched, label=(label or "")[:60], pool=len(pool or []),
               pick=((card.get("row") or {}).get("url") or card.get("url") or card.get("preview") or "")[:160],
               others=len(card.get("others") or []))
    except Exception as _ex:
        E.tlog("version_ladder", 0.0, url=res.get("url"), error="%s: %s" % (type(_ex).__name__, str(_ex)[:120]))


def ladder_versions(q):
    """GET /versions: the ladder for a payload that has no card yet (the named path, an answer
    saved before the ladder). Text search only: no Shazam, no audio download, no slot."""
    g = lambda k: ((q.get(k) or [""])[0] or "").strip()[:200]
    res = {"result": "found", "base_song": g("song"), "base_artist": g("artist"),
           "speed": g("speed") or None, "art": g("art") or None, "candidates": [],
           "links": [], "preview_url": None}
    if not res["base_song"]:
        return 400, {"ok": False, "error": "pass ?song=<title>&artist=<artist>"}
    pv = g("preview")
    if pv:
        res["preview_url"] = pv
    else:
        try:
            _dz = _deezer_studio(res["base_song"], res["base_artist"])
            if _dz:
                res["preview_url"] = _dz[0]
        except Exception:
            pass
    _version_ladder(res, label=_ladder_label(g("label")), search=True)
    card = res.get("version_card") or {}
    if card.get("kind") == "original" and not card.get("art"):
        card["art"] = res.get("art")
    return 200, {"ok": True, "version_card": card, "art": res.get("art")}


def _orig_measure_start(ctx):
    """CRATE_FAST_ORIGINAL=measure: the fast decision "on" would take (same inputs, same
    ORIG_REF_WAIT_S window for the studio check and the creator lookup), on its own thread.
    Its inputs are read HERE, before the hunt touches anything (and while this thread still
    holds the scan's tallies); the waiting happens off the user's path. The future goes on
    ctx for _p2 (_fast_measure_log)."""
    try:
        x = _orig_inputs(ctx)
        ex = ThreadPoolExecutor(max_workers=1)
        try:
            ctx["_fast_measure_fut"] = ex.submit(_orig_decide, ctx, x)
        finally:
            ex.shutdown(wait=False)       # its one job still runs; no idle thread is kept
    except Exception as _ox:
        E.tlog("orig_score", 0.0, url=ctx.get("key"), error=str(_ox)[:160])


def _fast_measure_log(ctx, full):
    """CRATE_FAST_ORIGINAL=measure (review 2026-10-15 item 1): when this scan's fast decision
    said "fast", the full hunt ran anyway, and this row says whether the full answer is the
    one the fast path would have given (agree), or why not (_fast_disagrees: a crown, a speed,
    a mashup, a not-sure list, a failed hunt). It is the real-traffic check the fast path has
    never had. A callback on the decision (no wait: a decision still running logs when it
    lands). Logging only: the answer the user gets is the full hunt's, untouched."""
    f = ctx.pop("_fast_measure_fut", None)
    if f is None:
        return
    key, t0 = ctx.get("key"), ctx.get("t0") or time.time()

    def _cb(fut):
        try:
            d = fut.result()
            if not d or not d.get("fast"):
                return
            r = full or {}
            why = _fast_disagrees(r)
            ex = r.get("exact") or {}
            E.tlog("fast_measure", time.time() - t0, url=key, agree=why is None, why=why,
                   score=d.get("score"), result=r.get("result"), speed=r.get("speed"),
                   base=(r.get("base_song") or "")[:80], crown=(ex.get("title") or "")[:80],
                   crown_url=(ex.get("url") or "")[:200], vspeed=ex.get("vspeed"),
                   core=ex.get("core"), fp=ex.get("fp"), unsure=bool(r.get("unsure")),
                   hunt_budget=bool(r.get("hunt_budget")), decide_s=d.get("secs"))
        except Exception:
            pass
    try:
        f.add_done_callback(_cb)
    except Exception:
        pass


def identify_base(url):
    """/base - name the song as fast as possible and park the rest."""
    _prune_sessions()
    key = url.split("?")[0]
    forced = bool(_NOCACHE.pop(key, None))
    if forced:
        _cache_drop(key)
        _c = None                        # nocache: redo the work, no layer is skipped
    else:
        _c = _answer_get(key, url, "base")      # SPEED FIX 1 (the URL cache first, as before)
    if _c is not None:
        return _c
    old = SESSIONS.pop(key, None)
    if old:
        _cleanup((old.get("src") or {}).get("tmp"))
    _btok = _IN_BASE.set(True)           # CACHEBUSY 1218: a gated hit answers as a /base does
    try:
        res, ctx = _p1(url, key, forced)   # APPLYALL 2026-09-29
    finally:
        _IN_BASE.reset(_btok)
    if ctx and ctx.get("worth"):
        SESSIONS[key] = ctx              # /edits will finish it and free the audio
        # EARLY ORIGINAL (off by default): a copy of the reply carries it, the parked answer never
        eo = _early_original(ctx, res) if EARLY_ORIGINAL != "off" else None
        if eo is not None:
            return dict(res, early_original=eo)
    elif ctx:
        _cache_put(key, res)             # nothing more to find - this IS the answer
        _sound_cache_put(ctx.get("src") or {}, res)
        _vid_put(key, res)               # SPEED FIX 1
        _cleanup((ctx.get("src") or {}).get("tmp"))
    return res


def identify_edits(url):
    """/edits - finish the job for a clip /base already named."""
    _prune_sessions()
    key = url.split("?")[0]
    if _NOCACHE.pop(key, None):
        _cache_drop(key)
        _c = None
    else:
        _c = _answer_get(key, url, "edits")     # SPEED FIX 1
    if _c is not None:
        return _c
    ctx = SESSIONS.pop(key, None)
    if not ctx:                      # no live session (expired / called cold) - do it all
        nh = _name_hit_take(key)
        if nh is not None:           # CACHE 1217 B: a name hit's hunt keeps its routes and its name
            return _name_hunt(url, key, False, nh)
        return identify(url)
    try:
        return _p2(ctx)   # APPLYALL 2026-09-29
    finally:
        _cleanup((ctx.get("src") or {}).get("tmp"))


def _edits_job(url, on_cand):
    """The body of /edits, with a per-candidate callback. Same decisions, same order,
    same cache writes as identify_edits/identify - the ONLY difference is that verified
    candidates are announced as they land instead of only at the end. Kept as one
    function so the streaming path can never diverge from the blocking one."""
    _prune_sessions()
    key = url.split("?")[0]
    forced = bool(_NOCACHE.pop(key, None))
    if forced:
        _cache_drop(key)
        _c = None
    else:
        _c = _answer_get(key, url, "edits")     # SPEED FIX 1
    if _c is not None:
        return _c
    ctx = SESSIONS.pop(key, None)
    if not ctx:
        nh = None if forced else _name_hit_take(key)
        if nh is not None:           # CACHE 1217 B: a name hit's hunt keeps its routes and its name
            return _name_hunt(url, key, forced, nh, on_cand=on_cand)
        # No live session: either /base was never called or the server restarted under
        # the page (every .py edit does that). Do the whole job rather than answering
        # with an empty hunt - the same recovery identify_edits already performs.
        res, ctx = _p1(url, key, forced)   # APPLYALL 2026-09-29
        if not ctx:                       # rate-limited: no audio was ever fetched
            return res
        if not ctx.get("worth"):          # named it, nothing left to hunt for
            _cache_put(key, res)
            _sound_cache_put(ctx.get("src") or {}, res)
            _vid_put(key, res)            # SPEED FIX 1
            _cleanup((ctx.get("src") or {}).get("tmp"))
            return res
    try:
        return _p2(ctx, on_cand=on_cand)   # APPLYALL 2026-09-29
    finally:
        _cleanup((ctx.get("src") or {}).get("tmp"))


# ---------------------------------------------------------------- CRATE_CLIP_LEDGER
# The comment-clue-song-id and adify-clip-harvester skills both end the same way: append one
# JSON line per clip to `data/clip-ledger.jsonl` - the result, its status, the CLUES the crowd
# gave and the LAYERS found (background / vocal / mashup) - "so the engine can learn from
# both hits and misses", failures included, because "an unresolved clip is a case the engine
# should learn to crack". The engine never wrote it; the skills did, by hand.
# Off unless CRATE_CLIP_LEDGER names a file, the CRATE_TIMING pattern: a hosted server writes
# nothing it was not told to. JSON only, no audio (hard-rules: Retention), no user or device
# id, so a row is a fact about a public clip, not about a person.
CLIP_LEDGER = os.environ.get("CRATE_CLIP_LEDGER") or ""
_CLIP_LEDGER_LOCK = threading.Lock()


def _ledger_row(url, res):
    """-> the skills' ledger row for one finished scan, or None for an answer nothing was
    learned from (a cache hit, a busy refusal)."""
    res = res or {}
    if res.get("cached") or res.get("result") in (None, "busy"):
        return None
    ex = res.get("exact") or {}
    base = " - ".join(x for x in (res.get("base_song"), res.get("base_artist")) if x)
    crown = ex.get("title") or ""
    if res.get("result") in ("rate_limited",):
        status = "blocked"
    elif res.get("result") == "found" and crown:
        status = "confirmed"          # a crown cleared verify() against the clip audio
    elif res.get("result") == "found" and base:
        status = "candidate"          # the song is named, no upload of the version proven
    else:
        status = "unresolved"
    core, fp = ex.get("core"), ex.get("fp")
    if status == "confirmed" and ((fp or 0) >= 0.75 or (core or 0) >= 0.95):
        conf = "high"
    elif status == "confirmed":
        conf = "medium"
    else:
        conf = "low"
    layers = {}
    if base:
        layers["background"] = base
    voc = res.get("vocals") or {}
    if voc.get("song"):
        layers["vocal"] = " - ".join(x for x in (voc.get("song"), voc.get("artist")) if x)
    songs = res.get("songs") or []
    if res.get("mashup") or len(songs) >= 2:
        layers["mashup"] = crown or " x ".join(s.get("song") or "" for s in songs[:2])
    m = re.search(r"/video/(\d+)", url or "") or re.search(r"/reels?/([\w-]+)", url or "")
    vid = m.group(1) if m else None
    sid = res.get("sound_id") or (E._TT_MUSIC_ID.get(url) if hasattr(E, "_TT_MUSIC_ID") else None)
    return {
        "date": time.strftime("%Y-%m-%d"), "t": round(time.time(), 1),
        "video_url": url, "video_id": vid, "sound_id": sid,
        "sound_url": res.get("sound_url"), "platform": ("instagram" if "instagram." in (url or "")
                                                        else "tiktok" if "tiktok." in (url or "")
                                                        else None),
        "result": (crown + (" (%s)" % ex.get("speed_label") if ex.get("speed_label") else ""))
                  if crown else base,
        "crown_url": ex.get("url"), "core": core, "fp": fp,
        "status": status, "confidence": conf, "layers": layers,
        "clues": {"caption": res.get("caption_hints") or [],
                  "comments": res.get("comment_hints") or [],
                  "from_sound_page": bool(res.get("hints_from_sound_page")),
                  "comment_links": [l.get("url") for l in (res.get("comment_links") or [])
                                    if isinstance(l, dict)][:6]},
        "secs": res.get("secs"), "notes": (res.get("hunted") or res.get("note") or "")[:200],
    }


def _clip_ledger(url, res):
    """Append the skills' ledger row. Never raises, never blocks an answer on a disk error."""
    if not CLIP_LEDGER:
        return
    try:
        row = _ledger_row((url or "").split("?")[0], res)
        if row is None:
            return
        with _CLIP_LEDGER_LOCK:
            with open(CLIP_LEDGER, "a") as f:
                f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    except Exception:
        pass


def identify(url):
    """/find - the whole thing in one shot. Kept for callers that want one response."""
    _prune_sessions()
    key = url.split("?")[0]
    forced = bool(_NOCACHE.pop(key, None))
    if forced:
        _cache_drop(key)
        _c = None
    else:
        _c = _answer_get(key, url, "find")      # SPEED FIX 1
    if _c is not None:
        return _c
    res, ctx = _p1(url, key, forced)   # APPLYALL 2026-09-29
    if not ctx:                          # rate-limited: no audio was ever fetched
        return res
    if not ctx.get("worth"):             # named it, nothing left to hunt for
        _cache_put(key, res)
        _sound_cache_put(ctx.get("src") or {}, res)
        _vid_put(key, res)               # SPEED FIX 1
        _cleanup((ctx.get("src") or {}).get("tmp"))
        return res
    try:
        return _p2(ctx)   # APPLYALL 2026-09-29
    finally:
        _cleanup((ctx.get("src") or {}).get("tmp"))


def _cleanup(d):
    # The decode cache exists to stop one lookup re-decoding the same clip 5-15 times.
    # It is scoped to the lookup on purpose: this runs wherever the temp audio is
    # deleted, so the decoded copy in RAM dies with the file it came from. A long-lived
    # server must not keep audio around after the request that fetched it - transient
    # processing is a materially different posture from a retained audio cache, and the
    # speed win is entirely intra-request anyway.
    try:
        speed_from_master._DEC_CACHE.clear()
    except Exception:
        pass
    if not d or not os.path.isdir(d) or E.dir_held(d):      # CRATE_READ_DIR_HOLD: its last read deletes it
        return
    for root, _, files in os.walk(d, topdown=False):
        for f in files:
            try: os.remove(os.path.join(root, f))
            except Exception: pass
        try: os.rmdir(root)
        except Exception: pass


LISTEN_BUDGET = float(os.environ.get("CRATE_LISTEN_BUDGET", "30"))

def _listen_in(raw, kind, mode, owner):
    """One line per recording: length and loudness, never the sound. An OWNER's own recording is also kept (last 6), to hear
    what an iPhone really sends (Listen found 10 songs in 104 iPhone tries, 12 to 28 Dec 2026). Never fails a listen."""
    try:
        import shutil, subprocess
        r = subprocess.run(["ffmpeg", "-hide_banner", "-i", raw, "-af", "volumedetect", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=6).stderr
        g = lambda p: (re.findall(p, r) or [None])[-1]
        E.tlog("listen_in", 0.0, kb=os.path.getsize(raw) // 1000, kind=kind, m=mode, at=g(r"time=([\d:.]+)"),
               mean=g(r"mean_volume: (-?[\d.]+|-inf)"), peak=g(r"max_volume: (-?[\d.]+|-inf)"), owner=bool(owner))
        if owner:
            d = os.path.join(os.environ.get("CRATE_DATA_DIR") or tempfile.gettempdir(), "listen_owner")
            os.makedirs(d, mode=0o700, exist_ok=True)
            shutil.copy(raw, os.path.join(d, "%d-%s.%s" % (time.time(), re.sub(r"[^a-z]", "", mode or "")[:4], kind)))
            for f in sorted(os.listdir(d))[:-6]:
                os.unlink(os.path.join(d, f))
    except Exception:
        pass


def identify_mic(blob, kind, mode="", owner=None):
    """/listen - name whatever the mic heard. No link, no comments, no edit hunt:
    the answer is the base song plus the measured speed, Shazam-style. The blob is
    whatever MediaRecorder produced (webm/ogg/mp4) - ffmpeg reads all of them, and
    everything downstream of the engine already goes through ffmpeg's cut()."""
    t0 = time.time()
    tmp = tempfile.mkdtemp(prefix="listen_")
    raw = os.path.join(tmp, "mic." + kind)
    try:
        with open(raw, "wb") as f:
            f.write(blob)
        _listen_in(raw, kind, mode, owner)
        _scan = _FS.scan_begin() if _FS.PACE else None      # server-kit, see _phase1
        if _scan is not None:
            # FIX 4 round 3, see _phase1 (a recording has no comments to name it from)
            _lq = (_REQ_QR.get() or 0) >= 1
            _scan["patient"] = lambda: _wait_for_shazam(_scan, _lq)
        loop = asyncio.new_event_loop()
        _late = False
        try:
            # 2026-12-07: a quiet-room recording ran ~19 Shazam probes for ~50 s with 0 hits, and the
            # phone hung up at 58% before the answer came back. A listen now gets LISTEN_BUDGET seconds,
            # then answers no_match so the page shows Try again instead of a frozen dial.
            fp = loop.run_until_complete(asyncio.wait_for(E.fingerprint(raw), LISTEN_BUDGET))
        except asyncio.TimeoutError:
            fp, _late = None, True
        finally:
            loop.close()
        if _late:
            return {"result": "no_match", "listen": True, "timeout": True,
                    "secs": round(time.time() - t0, 1)}
        # 2026-11-04 sim: a quiet room sends ~19 probes, and at the measured 6.7% timeout rate one
        # stray timeout made 3 listens in 4 answer "Addify is busy" on an idle server. Busy now
        # needs real throttling, or timeouts on at least as many probes as answered.
        _to = _FS.open_timeouts(_scan) if _scan is not None else 0   # ZERO_BUSY: unanswered stalls
        _ok = int(_scan.get("answered") or 0) if _scan is not None else 0
        if _scan is not None and (_scan["throttled"] or (_to and not fp and _to >= _ok)):
            out = _busy_result("listen", "shazam", t0, _scan["why"] or "timeout")
            out["listen"] = True
            return out
        if not fp:
            return {"result": "no_match", "listen": True,
                    "secs": round(time.time() - t0, 1)}
        res = {"result": "found", "listen": True, "platform": "mic",
               "base_song": fp["title"], "base_artist": fp["artist"],
               "shazam": fp.get("url"), "art": fp.get("art"),
               "exact": None, "candidates": [], "decisive": False,
               "edits_pending": False, "secs": round(time.time() - t0, 1)}
        # same speed rules as /base: the counter-speed sweep, or frequencyskew in the
        # trustworthy 4-6% band. Below that is noise, above it the sweep catches it.
        rate = fp.get("rate", 1.0)
        skew = fp.get("freqskew")
        if rate != 1.0:
            res["speed"] = fp.get("edit_label")
        elif skew is not None and 0.04 <= abs(skew) <= 0.06:
            sp = 1.0 + skew
            res["speed"] = "%s ~%.2fx" % ("slowed" if sp < 1 else "sped up", sp)
        else:
            res["speed"] = "as posted"
        res["peaks"] = _peaks(raw)
        res["wave"] = _wave(raw)
        return res
    finally:
        _cleanup(tmp)


_TREND = {"ts": 0, "rows": []}

def trending_sounds():
    """/trending - REAL TikTok trending songs: tokchart's live TikTok song charts (the
    user's country, the other English-language charts, then global; see trending_tiktok),
    topped up from the Apple Music "TikTok Songs" playlist only when those run short. TikTok killed its own
    Creative Center music chart (endpoint answers "deprecated" even with valid signing -
    see trending_tiktok_NOTES.md), so this is the closest real feed that exists.
    Cached 6h; falls back to the last good pull on error."""
    if time.time() - _TREND["ts"] < 6 * 3600 and _TREND["rows"]:
        return {"rows": _TREND["rows"], "cached": True}
    import trending_tiktok
    rows = []
    for r in trending_tiktok.fetch(limit=24):     # 4 spare: resolve_rows can drop an unnamed row
        rows.append({"title": r.get("title") or "",
                     "by": r.get("by") or "",
                     "uses": r.get("plays_or_uses"),      # videos made with the sound
                     "url": r.get("url") or "",
                     "art": r.get("art") or "",
                     "kind": r.get("kind") or "",
                     "src": r.get("src") or "",
                     # song-chart rows: resolve_rows swaps the TikTok search for the Apple
                     # track page, then drops this key
                     "need_url": bool(r.get("need_url"))})
    rows = [r for r in rows if r["title"]]
    # Name the song or drop the row (Konnor, 2026-09-23). See resolve_rows for why a
    # title-only catalogue hit is not enough. A resolver failure keeps the raw rows
    # rather than blanking the chart: an unresolved chart is worse, an empty one is worse still.
    try:
        rows = trending_tiktok.resolve_rows(rows)
    except Exception:
        pass
    rows = rows[:20]
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    if rows:
        _TREND["ts"], _TREND["rows"] = time.time(), rows
    return {"rows": rows or _TREND["rows"]}


# CRATE_DATA_DIR (server-kit): where feedback and review notes are written, so they live
# outside the code checkout. Unset = next to server.py, as before.
DATA_DIR = os.environ.get("CRATE_DATA_DIR") or HERE
FEEDBACK = os.path.join(DATA_DIR, "feedback.jsonl")

FEEDBACK_FIELDS = ("url", "guess_song", "guess_artist", "verdict",
                   # VERDICT 2026-09-29: the result card's check / X ("right version?")
                   # records what the engine answered, so a "wrong" names the upload to fix
                   "kind", "crown_title", "crown_url",
                   # VERDICT v2 2026-09-29: after an X, "Which one was it?" sends kind
                   # "correction", verdict "pick" (naming the upload that was right) or
                   # "none" (not in the list)
                   "pick_title", "pick_url")

def record_review_note(obj):
    """One line of Roham's feedback -> eval/inbox.jsonl, tied to the clip URL.

    `url` may be null: that is the global box for notes about the app rather than one
    clip. Nothing here grades anything by itself - a session harvests the inbox, turns
    each note into a verdict in the eval store, and marks it processed. Same boundary as
    harvest.py: a machine wrote it down, a human's words stay verbatim."""
    text = (obj.get("text") or "").strip()
    verdict = (obj.get("verdict") or "").strip() or None
    if not text and not verdict:
        return {"ok": False, "error": "empty"}
    url = (obj.get("url") or "").strip() or None
    note = {"url": url,
            "id": url.rstrip("/").split("/")[-1] if url else None,
            "verdict": verdict,
            "text": text[:2000],
            # what the engine claimed at the moment it was judged. A verdict months later
            # is worthless if the answer it refers to has since changed, so the claim is
            # frozen into the record rather than looked up again.
            "judged": {k: obj.get(k) for k in ("song", "artist", "edit", "edit_url")
                       if obj.get(k)},
            "when": time.strftime("%b %d %H:%M"),
            "ts": round(time.time(), 1),
            "by": "roham", "channel": "review_page", "state": "new"}
    # WHICH CANDIDATE HE PICKED, when the review page's "the right one is #3" was used.
    # The correction is the most valuable thing in the whole inbox - it names the upload
    # the crown should have been - so it is kept as structured fields rather than only as
    # prose. The page also writes the same thing into `text`, so a note is complete even
    # when this server predates the field.
    pick = obj.get("pick")
    if isinstance(pick, dict) and pick.get("url"):
        note["pick"] = {k: pick.get(k) for k in
                        ("n", "title", "url", "core", "source", "uploader")
                        if pick.get(k) is not None}
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eval", "inbox.jsonl")
    if os.environ.get("CRATE_DATA_DIR"):
        os.makedirs(os.path.join(DATA_DIR, "eval"), exist_ok=True)
        path = os.path.join(DATA_DIR, "eval", "inbox.jsonl")
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(note) + "\n")
    return {"ok": True, "note": note}


# ROUND 5E (BAD-NETWORK-B-R5-02): THE PHONE MAKES THE ROW ID. A /feedback answer that reached the phone after its
# own cut-off left a stored row the phone had no id for, so Delete account could not erase it, and every retry stored
# the body again (one vote, three rows, three fix-queue rows, three DMs). The page now sends its own id (32 hex, the
# shape uuid4().hex has) with every try of one body: the row is stored under it once, and a retry of a stored row
# adds nothing. An id erased by /feedback/erase is remembered for this process, so a retry that arrives after
# Delete account is not stored again. A body with no id, or any other id (an older page), gets a server id as before.
_FB_ID = re.compile(r"[0-9a-f]{32}")
_FB_LOCK = threading.Lock()
_FB_GONE, _FB_GONE_MAX = {}, 5000


def _fb_stored(row_id):
    """True when the feedback log already holds a row with this id."""
    if not os.path.exists(FEEDBACK):
        return False
    with open(FEEDBACK) as f:
        for line in f:
            if row_id in line:
                try:
                    if json.loads(line).get("id") == row_id:
                        return True
                except Exception:
                    pass
    return False


def record_feedback(obj, owner=None):
    """/feedback - the no-match screen's "Yes - it's an edit" / "Not it" taps. This is
    training data for the edit database: every confirm links a clip to its base song.

    Written with an explicit field allowlist (never the raw posted body) and a per-row
    id, so a single row can be located and erased on request. A pure append-only log
    with no row identity cannot satisfy a GDPR Art. 17 erasure request or PIPEDA
    retention limits, which is why the id is not optional."""
    row = {k: obj.get(k) for k in FEEDBACK_FIELDS if obj.get(k) is not None}
    if not row.get("verdict"):
        return {"ok": False, "error": "verdict required"}
    cid = obj.get("id")
    cid = cid if isinstance(cid, str) and _FB_ID.fullmatch(cid) else None
    row["id"] = cid or uuid.uuid4().hex
    row["ts"] = int(time.time())
    with _FB_LOCK:
        if cid and (cid in _FB_GONE or _fb_stored(cid)):
            return {"ok": True, "id": cid}      # a retry of a row already stored (or erased): nothing new
        with open(FEEDBACK, "a") as f:
            f.write(json.dumps(row) + "\n")
    # X-TO-FIX 2026-09-29: an X on a result (or the "Which one was it?" pick after it) also
    # lands in fixqueue.jsonl, same id so erasure reaches it, and DMs Roham from a daemon
    # thread (XALERT never blocks or fails this request).
    try:
        _x_drop(obj, owner)              # ONE REEL, ONE BEST ANSWER: an X'd stored crown goes,
        _check_lock(obj, owner)          # and an owner's check mark locks the answer that user saw
    except Exception:
        pass
    try:
        if owner and _owner_on():        # OWNER PICK 1223: an owner's pick is the answer from now on
            _u = obj.get("url") if isinstance(obj.get("url"), str) else ""
            _op = CX.owner_pick(obj, owner, _vkey_for(_u, network=False) if _u else None, CORR.path)
            if _op:
                E.tlog("owner_pick", 0.0, url=_u.split("?")[0], did=_op, owner=owner,
                       pick=(obj.get("pick_url") or "")[:120])
    except Exception as _oe:
        E.tlog("owner_pick", 0.0, error=type(_oe).__name__)
    try:
        _fx = CX.fix_row(obj, row["id"], row["ts"])
        if _fx is not None:
            CX.fixq_append(_fx)
            XALERT.feedback(_fx)
    except Exception:
        pass
    return {"ok": True, "id": row["id"]}


def erase_feedback(row_id):
    """Erasure by row id - rewrite the log without that row."""
    kept, gone = [], 0
    with _FB_LOCK:                       # ROUND 5E: never mid-append, and the id is remembered (_FB_GONE)
        if isinstance(row_id, str) and _FB_ID.fullmatch(row_id):
            _FB_GONE[row_id] = 1
            while len(_FB_GONE) > _FB_GONE_MAX:
                del _FB_GONE[next(iter(_FB_GONE))]
        if not row_id or not os.path.exists(FEEDBACK):
            return {"ok": True, "erased": 0}
        with open(FEEDBACK) as f:
            for line in f:
                try:
                    if json.loads(line).get("id") == row_id:
                        gone += 1
                        continue
                except Exception:
                    pass
                kept.append(line)
        if gone:
            with open(FEEDBACK, "w") as f:
                f.writelines(kept)
    try:
        CX.fixq_erase(row_id)            # X-TO-FIX: the fix-queue copy of the same row
    except Exception:
        pass
    return {"ok": True, "erased": gone}


# ---------------------------------------------------------------- free-text search
# NEW 2026-09-24. The Search tab from Konnor's spec (KONNOR-SPEC-2026-09-23.md section 3):
# "for when the reel is gone and all they remember is a lyric or a vibe". Three modes,
# taught by example rows in the UI: lyric ("mmm whatcha say"), vibe ("slowed, female
# vocal, gym reel") and creator ("edits by @fastmusic954").
#
# THESE ARE GUESSES, NOT MATCHES. Every other answer in Addify is audio compared to audio
# and can say how sure it is. Here there is no clip, so there is nothing to score, and a
# percentage would be invented. Each row carries a confidence chip instead, and "strong"
# is only ever set on a concrete, stated reason from two independent sources (a lyric
# phrase hit on Genius, or Genius naming a song whose title is or sits inside the typed
# words, AND an upload with the same title and artist coming up for the user's words; or
# the words being the song title with YouTube and SoundCloud agreeing on the artist).
# A song that shares its title with a far more played song in the same results is never
# strong (the KIDZ BOP "Shake It Off" crown). When the typed words ARE a title that two or
# more artists have, nothing is strong, and neither is a song whose stated reason holds for
# another artist's same-title song too (the lyric found under both). Everything else is
# "possible". Vibe results are always "possible".
#
# WHAT THIS NEVER DOES: call Shazam or anything behind its semaphore, download audio, or
# write anything but JSON to memory. Sources are text only: Genius's public web search
# (keyless, measured 0.6-1.1s; or its official API when GENIUS_ACCESS_TOKEN is set, see
# README-search.md), YouTube's own web search endpoint read directly (the
# same youtubei/v1/search call yt-dlp's ytsearch makes, measured 0.7s and ~5ms to parse,
# with yt-dlp as the fallback), and yt-dlp's flat scsearch for SoundCloud. `plays` is the
# platform's own play or view count from that search, or null. There is no "used in N
# reels" number anywhere, because we have no source for one.
#
# LOAD (tester, 2026-09-24): 12 uncached lyric searches at once returned 5 x 502. Each
# request was starting 2-10 yt-dlp python processes (~0.5s CPU each), so a burst of 12
# was ~70 processes on 10 cores. Now YouTube is one in-process HTTPS call, SoundCloud is
# the only subprocess (one per query), all of them share one 6-wide semaphore, identical
# lookups in flight are coalesced, and every sub-lookup is cached as JSON for 15 minutes.
import concurrent.futures as _cf
import difflib
import urllib.request as _ureq
from urllib.parse import quote as _quote, unquote as _unquote

SEARCH_MAX_Q = 200          # characters. A lyric, a vibe or a handle is never longer.
SEARCH_MAX_ROWS = 6
SEARCH_DEADLINE = 7.2       # whole-request budget; the UI contract is ~8s even if a source hangs
SEARCH_STAGE1 = 4.5         # first fan-out (Genius + upload search) gets at most this
SEARCH_TTL = 900.0          # JSON-only result cache, seconds
_SEARCH_CACHE = {}          # (mode, q.lower()) -> (stored_at, results)
_SEARCH_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")

_S_SUB_TTL = 900.0          # per-lookup JSON cache (one Genius / YouTube / SoundCloud call)
_S_SUB_CACHE = {}           # (kind, ..., query.lower(), n) -> (stored_at, rows)
_S_SUB_LOCK = threading.Lock()
_S_INFLIGHT = {}            # same key -> threading.Event while the first caller runs it
_S_PROC_SEM = threading.BoundedSemaphore(6)   # yt-dlp subprocesses started by /search
_S_YT_URL = "https://www.youtube.com/youtubei/v1/search?prettyPrint=false"
_S_YT_CLIENT = "2.20250925.01.00"
_S_YT_VIDEOS = "EgIQAQ%3D%3D"   # the "Type: Video" search filter

# Only URLs the UI can hand to the platform's own embed player.
_S_YT_OK = re.compile(r"^https?://(?:www\.|m\.)?youtube\.com/(?:watch\?(?:.*&)?v=|shorts/)"
                      r"[A-Za-z0-9_-]{11}|^https?://youtu\.be/[A-Za-z0-9_-]{11}")
_S_SC_OK = re.compile(r"^https?://(?:www\.|m\.)?soundcloud\.com/([^/?#\s]+)/([^/?#\s]+)/?$")
_S_SC_NOT_TRACK = {"sets", "likes", "tracks", "reposts", "albums", "popular-tracks",
                   "followers", "following", "comments"}
_S_BRACKETS = re.compile(u"[\\(\\[\\{\u3010][^\\)\\]\\}\u3011]*[\\)\\]\\}\u3011]")
_S_FEAT = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)(?:\s+.*)?$", re.I)
_S_PROD = re.compile(r"\s+\(?(?:prod\.?|produced)\s*(?:by)?\s*\S.*$", re.I)
# " - " between artist and title; also "Future- My conscience" (a dash glued to the left
# word only), never "Jay-Z" or "Pt.2-3".
_S_DASH = re.compile(u"\\s+[-\u2013\u2014~]+\\s+|(?<=[^\\s\\d\\-])[-\u2013\u2014]\\s+(?=\\S)")
# Title segment separators uploaders use between "Song - Artist" and the tag soup:
# | and its full-width / box-drawing lookalikes (U+2503 "┃" in the phonk titles), and "•".
_S_SEGS = re.compile(u"\\s*[|\uff5c\u2502\u2503\u2506\u2507\u250a\u250b\u2551\u2758\u2759"
                     u"\u275a\u00a6\u01c0\u2223\u2022]\\s*")
_S_JUNK = re.compile(r"\b(official\s+(?:music\s+|lyric\s+)?(?:video|audio|visualizer)|"
                     r"music\s+video|lyrics?(?:\s+video)?|visualizer|audio|hd|hq|4k|mv|"
                     r"explicit|clean)\b", re.I)

# Spelling folds applied to BOTH sides of every text comparison, so "y u gotta b" and
# "why you gotta be" compare equal. Letter runs are squeezed too ("mmmm" == "mmm").
_S_SLANG = {"u": "you", "yu": "you", "y": "why", "ur": "your", "r": "are", "b": "be",
            "luv": "love", "cuz": "because", "coz": "because", "tho": "though",
            "thru": "through", "wat": "what", "watcha": "whatcha", "whatchu": "whatcha",
            "cause": "because", "cos": "because", "em": "them", "til": "until",
            "till": "until"}
# Contractions spelled out on both sides: typed "i must have called" vs Adele's "I must've
# called", typed "show them" vs Katy Perry's "show 'em" (the slang map above).
_S_EXPAND = {"mustve": "must have", "couldve": "could have", "shouldve": "should have",
             "wouldve": "would have", "mightve": "might have", "ive": "i have",
             "youve": "you have", "weve": "we have", "theyve": "they have", "im": "i am",
             "youre": "you are", "theyre": "they are", "gotta": "got to"}

# (pattern, label) read off an upload TITLE. This is the uploader's word, not a
# measurement - the UI shows it as the upload's name, the same rule _unverified_claims
# enforces on scan results.
_S_VERSION_ANY = [
    (r"\b(?:super|ultra)\s?slowed\b", "super slowed"),
    (r"\bslowed\b|\bs l o w e d\b", "slowed"),
    (r"\b(?:sped|speed)\s?up\b|\bspedup\b", "sped up"),
    (r"\bnightcore\b", "nightcore"),
    (r"\bdaycore\b", "daycore"),
    (r"\breverb(?:ed)?\b|\br e v e r b\b", "reverb"),
    (r"\bbass\s?boost(?:ed)?\b", "bass boosted"),
    (r"\b8d(?:\s+audio)?\b", "8d"),
    (r"\bhoodtrap\b", "hoodtrap"),
    (r"\bjersey\s?club\b", "jersey club"),
    (r"\bmashup\b", "mashup"),
    (r"\b(?:remix|rmx)\b", "remix"),
    (r"\bcover\b", "cover"),
    (r"\bacoustic\b", "acoustic"),
    (r"\binstrumental\b", "instrumental"),
]
# Words that only mean a version when they sit in a bracketed qualifier: "(FAST)" is
# fastmusic954's sped-up tag, while "Fast Car" is a song title.
_S_VERSION_QUAL = [
    (r"\bfast(?:er)?\b", "fast"),
    (r"\bslow(?:er)?\b", "slow"),
    (r"\bphonk\b", "phonk"),
    (r"\bhardstyle\b", "hardstyle"),
    (r"\blive\b", "live"),
    (r"\btik\s?tok\s+(?:version|edit)\b", "tiktok edit"),
    (r"\bedit\b", "edit"),
]

_S_VIBE_STOP = {"reel", "reels", "tiktok", "tik", "tok", "instagram", "ig", "insta",
                "song", "songs", "sound", "sounds", "audio", "music", "track", "from",
                "a", "an", "the", "that", "this", "with", "and", "in", "on", "of", "for",
                "my", "some", "one", "like", "kind", "type", "vibe", "vibes", "video",
                "clip", "it", "was", "is", "used", "use", "those", "these", "edit", "edits"}

# AUTO MODE. Routing on "any vibe word anywhere" sent lyrics to vibe ("all about that
# bass" -> vibe) and "music from <word>" anywhere sent lyrics to creator ("i can hear the
# music from the radio" -> creator, handle "the"). Creator needs an @handle, or a query
# that STARTS "edits/songs/... by|from <handle>". Vibe (tester round 1: "sad piano, rain,
# late night", "hard bass drill, dark", "chill vibes", "rainy day jazz" and styled
# "𝓈𝓁𝑜𝓌𝑒𝒹 𝓇𝑒𝓋𝑒𝓇𝒷" all went to lyric): the query is NFKC-folded first, then needs one
# STRONG vibe word (an edit word, a genre, a mood, an instrument, or "vibe"/"aesthetic")
# and most of its meaningful words to be vibe words (edit, genre, mood, instrument or
# setting words), with no first/second-person lyric word (3/4 of them and two strong words
# if there is one: "speed up my heart" is a lyric). A comma-separated list of short
# descriptors ("summer vibes, beach, upbeat") needs only half. Setting words alone
# ("midnight rain", a song) never make a vibe unless there are 3+ of them and nothing
# else ("late night drive"). Everything else is a lyric.
_S_VIBE_PRIMARY = re.compile(
    r"\b(?:(?:super|ultra)\s?slowed|slowed|sped\s?up|speed\s?up|spedup|sped|phonk|"
    r"reverb(?:ed)?|nightcore|daycore|bass\s?boost(?:ed)?|bassboosted|boosted|8d|lo-?fi|"
    r"instrumental|vocals?|acapella|gym|workout|hardstyle|jersey\s?club|hoodtrap|mashup|"
    r"hip\s?hop|drum\s+(?:and|n)\s+bass|r\s?(?:and|n)\s?b|late\s+night|road\s+trip|"
    # tester round 2: vibes that went to lyric
    r"night\s+drive|slow\s+jams?|(?:rain|ocean|nature|forest|thunder)\s+sounds|"
    r"(?:white|brown|pink)\s+noise|(?:edm|bass|beat)\s+drops?|classic\s+rock|"
    r"(?:tech|afro|deep|progressive|future|acid|tropical|melodic)\s+house|future\s+bass|"
    r"(?:uk|ny|chicago|brooklyn)\s+drill|boom\s+bap|(?:piano|acoustic|guitar)\s+covers?)\b",
    re.I)
# Decades are vibes: "90s rnb", "80s synth", "2000s pop".
_S_DECADE = re.compile(r"^(?:19|20)?\d0s$")
# Vibe words too weak to make a vibe on their own, because lyrics and titles use them all
# the time ("beat it", "deep in the night", "heavy is the head"): they count toward the
# vibe share, never as the strong word a vibe needs.
_S_VIBE_WEAK = {"deep", "heavy", "hard", "soft", "smooth", "beat", "beats"}
_S_VIBE_GENRE = {"phonk", "drill", "trap", "lofi", "jazz", "jazzy", "house", "techno", "edm",
                 "dubstep", "dnb", "jungle", "garage", "ukg", "rnb", "rap", "hiphop", "pop",
                 "kpop", "jpop", "rock", "metal", "punk", "emo", "indie", "soul", "funk",
                 "disco", "gospel", "country", "classical", "orchestral", "ambient",
                 "synthwave", "vaporwave", "hyperpop", "grunge", "reggae", "reggaeton",
                 "dancehall", "afrobeats", "afrobeat", "amapiano", "baile", "brazilian",
                 "latin", "cumbia", "bachata", "salsa", "blues", "bossa", "trance",
                 "hardstyle", "hardcore", "breakcore", "chillhop", "chillwave", "shoegaze",
                 "anime", "sigma", "villain", "rage", "plugg", "pluggnb", "nightcore",
                 "daycore", "hoodtrap", "slowed", "reverb", "sped", "remix", "mashup", "8d"}
_S_VIBE_MOOD = {"sad", "happy", "chill", "chilled", "calm", "relaxing", "relaxed", "peaceful",
                "dark", "hype", "hyped", "upbeat", "energetic", "aggressive", "angry",
                "emotional", "melancholic", "melancholy", "dreamy", "nostalgic", "romantic",
                "moody", "groovy", "funky", "uplifting", "eerie", "creepy", "spooky",
                "cinematic", "epic", "aesthetic", "motivational", "motivation", "hard",
                "heavy", "deep", "soft", "mellow", "smooth", "gloomy", "depressing", "vibe",
                "vibes", "vibey", "atmospheric", "ethereal", "haunting", "intense", "sexy",
                "sensual", "cozy", "dramatic", "triumphant", "suspenseful", "mysterious",
                "lonely", "heartbreak", "heartbroken", "hypnotic", "sigma", "badass"}
_S_VIBE_INSTR = {"piano", "guitar", "violin", "bass", "808", "808s", "drums", "drum",
                 "synth", "synths", "sax", "saxophone", "flute", "cello", "strings", "choir",
                 "bells", "trumpet", "harp", "organ", "vocal", "vocals", "acapella",
                 "whistle", "beat", "beats", "instrumental", "acoustic", "orchestra",
                 "humming"}
_S_VIBE_SETTING = {"rain", "rainy", "night", "late", "midnight", "summer", "winter", "autumn",
                   "beach", "sunset", "sunrise", "morning", "drive", "driving", "car", "road",
                   "trip", "gym", "workout", "study", "studying", "sleep", "sleeping",
                   "party", "club", "wedding", "christmas", "halloween", "coffee", "cafe",
                   "city", "ocean", "forest", "running", "training", "cardio", "montage",
                   "background", "bgm", "female", "male", "fast", "slow", "loud", "quiet",
                   "playlist", "mix", "version", "boosted", "super", "ultra", "classic",
                   "tech", "afro", "drop", "drops", "jam", "jams", "cover", "covers",
                   "remixes", "throwback", "noise"}
_S_VIBE_STRONG = _S_VIBE_GENRE | _S_VIBE_MOOD | _S_VIBE_INSTR
_S_VIBE_ALL = _S_VIBE_STRONG | _S_VIBE_SETTING
# Words that say nothing about lyric vs vibe ("rainy DAY jazz", "a SONG for the gym").
_S_MODE_STOP = {"a", "an", "the", "of", "in", "on", "at", "to", "for", "with", "and", "or",
                "from", "by", "that", "this", "those", "these", "it", "is", "was", "be",
                "some", "one", "like", "kind", "type", "song", "songs", "sound", "sounds",
                "audio", "music", "track", "tracks", "reel", "reels", "tiktok", "tik", "tok",
                "instagram", "ig", "insta", "video", "videos", "clip", "clips", "used",
                "use", "edit", "edits", "day", "days", "time", "n", "s"}
_S_LYRIC_MARKS = {"i", "im", "you", "your", "youre", "me", "my", "we", "our", "us", "she",
                  "he", "they", "baby", "love", "gonna", "wanna", "gotta", "don", "dont",
                  "ain", "aint", "oh", "ooh", "yeah", "na", "la", "never", "know", "cant",
                  "wont"}
_S_CREATOR_LEAD = re.compile(
    r"^(?:(?:the|some|all|any|those|more|his|her|their)\s+)?(?:edits?|songs?|sounds?|"
    r"audios?|remix(?:es)?|mashups?|uploads?|music|reels?|videos?|tracks?)\s+(?:by|from)"
    r"\s+@?([a-z0-9_.]{2,30})((?:\s+\S+)*)\s*$", re.I)
_S_HANDLE_STOP = {"the", "a", "an", "my", "your", "his", "her", "their", "our", "this",
                  "that", "me", "you", "him", "them", "us", "it", "somebody", "someone"}


def _s_toks(s, exact=False):
    """Comparison tokens: styled unicode folded, lowercase, apostrophes dropped, slang
    folded, letter runs squeezed. Used on both sides of every comparison.

    exact=True squeezes only runs of 3+ letters, to 2 ("mmmm" == "mmm", but "too" !=
    "to" and "good" != "god"). Tester round 2: with every run squeezed to one letter,
    typed "to god" was "the song title" of "Too Good" and "i fel god" of "I Feel Good".
    Word-for-word title claims use this form; loose comparisons keep the full squeeze."""
    s = re.sub(u"['\u2019`]", "", unicodedata.normalize("NFKC", s or "")).replace("&", " and ")
    # Punctuation to spaces BEFORE the ASCII fold: fold_name drops non-ASCII symbols
    # outright, so "that\u3010slowed" would otherwise glue into one token "thatslowed".
    s = E.fold_name(re.sub(r"[^\w\s]", " ", s)).lower()
    out = []
    for t in re.findall(r"[a-z0-9]+", s):
        t = _S_SLANG.get(t, t)
        for x in _S_EXPAND.get(t, t).split():
            out.append(re.sub(r"(.)\1{2,}", r"\1\1", x) if exact else re.sub(r"(.)\1+", r"\1", x))
    return out


def _s_core(title, exact=False):
    """A title reduced to the song it names: brackets, feat and prod credits dropped."""
    t = _S_BRACKETS.sub(" ", unicodedata.normalize("NFKC", title or ""))
    t = _S_PROD.sub("", _S_FEAT.sub("", t))
    return " ".join(_s_toks(t, exact))


def _s_xkey(text):
    """Word-for-word key of a title or of the typed words (see _s_toks exact=True)."""
    return "".join(_s_toks(text, True))


def _s_akey(artist):
    """Artist comparison key: first credited name, no spaces ("The Lonely Island" and
    the channel "thelonelyisland" meet here)."""
    a = re.split(r"\s+(?:feat\.?|ft\.?|featuring|x|with)\s+|\s*[,&]\s*",
                 artist or "", flags=re.I)[0]
    return "".join(_s_toks(a))


def _s_close(a, b, bar=0.9):
    if not a or not b:
        return False
    if a == b:
        return True
    return len(a) >= 4 and difflib.SequenceMatcher(None, a, b).ratio() >= bar


def _s_informative(ptoks):
    """Enough words to test a lyric excerpt against. A single word ("yeah"), or "a" x 200
    (letter runs squeeze it to "a"), occurs in nearly every excerpt Genius returns, so an
    "exact" hit on it proves nothing (tester: "a"*200 -> Despacito "lyric found on
    Genius"). Those queries skip the lyric lane and are matched on titles only."""
    return len(set(ptoks)) >= 2 and sum(len(t) for t in ptoks) >= 6


def _s_title_in_phrase(core, ptoks):
    """True when a song title (2+ words, 6+ letters) sits inside the typed words as a
    contiguous run: "shake it off" in "shake it off shake it off"."""
    ct = (core or "").split()
    n = len(ct)
    if n < 2 or len("".join(ct)) < 6 or n > len(ptoks):
        return False
    if n < 3 and float(n) / len(ptoks) < 0.3:
        return False
    return any(ptoks[i:i + n] == ct for i in range(len(ptoks) - n + 1))


def _s_phrase_hit(ptoks, text, frags=None):
    """-> "exact" when the typed words occur contiguously in `text` (after the spelling
    folds), "close" for a near spelling of them, else None.

    `frags` are Genius's highlight windows, which are cut at fixed widths and so often
    start or end mid-phrase: Meghan Trainor's reads "about that bass, 'bout that bass, no
    treble" for "all about that bass bout that bass no treble". Word for word, with the
    missing words sitting exactly where the window was cut (at most 2, of a 4+ word
    phrase), is still "exact"."""
    if not ptoks:
        return None
    tt = _s_toks(text)
    n = len(ptoks)
    for i in range(0, len(tt) - n + 1):
        if tt[i:i + n] == ptoks:
            return "exact"
    if n >= 4:
        for fr in frags or []:
            ft = _s_toks(fr)
            for cut in (1, 2):
                k = n - cut
                if k < 3 or k > len(ft):
                    continue
                if ft[:k] == ptoks[cut:] or ft[-k:] == ptoks[:k]:
                    return "exact"
    if n < 3:
        return None
    p = " ".join(ptoks)
    for w in (n - 1, n, n + 1):
        for i in range(0, max(1, len(tt) - w + 1)):
            if difflib.SequenceMatcher(None, p, " ".join(tt[i:i + w])).ratio() >= 0.88:
                return "close"
    return None


def _s_version(title):
    t = unicodedata.normalize("NFKC", title or "")
    t = re.sub(u"[\u3010\u3016\uff08\uff3b]", "(", re.sub(u"[\u3011\u3017\uff09\uff3d]", ")", t))
    folded = E.fold_name(re.sub(r"[^\w\s()\[\]{}+&-]", " ", t)).lower()
    quals = " ".join(_S_BRACKETS.findall(folded))
    found = []
    for rx, label in _S_VERSION_ANY:
        if re.search(rx, folded) and label not in found:
            found.append(label)
    for rx, label in _S_VERSION_QUAL:
        if re.search(rx, quals) and label not in found:
            found.append(label)
    if _S_FAST_TAIL.search(t) and "fast" not in found:
        found.append("fast")
    if "super slowed" in found and "slowed" in found:
        found.remove("slowed")
    if "tiktok edit" in found and "edit" in found:
        found.remove("edit")
    return " + ".join(found[:2]) or None


def _s_strip_version_words(t):
    for rx, _ in _S_VERSION_ANY:
        t = re.sub(rx, " ", t, flags=re.I)
    return t


def _s_unvis(s):
    """NFKC, invisible format characters removed (a SoundCloud uploader named U+200E,
    the left-to-right mark, rendered as a blank artist), whitespace collapsed."""
    s = unicodedata.normalize("NFKC", s or "")
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Cf")
    return re.sub(r"\s+", " ", s).strip()


def _s_edge_junk(ch):
    return (unicodedata.category(ch) in ("So", "Sm", "Sk", "Cf", "Zs", "Pd")
            or ch in u" -~|/\\*_.,:;+\"'\u201c\u201d\u2022\u00b7\u2027\u2219\u22c6")


def _s_tidy(t):
    """Display tidy: empty brackets and doubled spaces gone, decorative symbols and
    separators trimmed off both ends ("katy perry /" after "sped up / nightcore" is
    stripped, "BLAH! \u2503" and "\u2570\u2022\u2605\u2605 X \u2605\u2605\u2022\u256f")."""
    t = re.sub(r"[\(\[\{]\s*[\)\]\}]", " ", _s_unvis(t))
    t = re.sub(r"\s*/\s*(?:/\s*)+", " / ", t)
    t = re.sub(r"\s{2,}", " ", t)
    i, j = 0, len(t)
    while i < j and _s_edge_junk(t[i]):
        i += 1
    while j > i and _s_edge_junk(t[j - 1]):
        j -= 1
    if j < len(t) and t[j] == "." and re.search(r"(?:^|[\s(])(?:\w\.)+\w$", t[i:j]):
        j += 1                             # "T.I." keeps its last dot
    return t[i:j]


def _s_named(s):
    """A usable name: has at least one letter or digit ("\u2726" and U+200E are not)."""
    s = _s_tidy(s)
    return s if re.search(r"\w", s) else ""


def _s_playable(url):
    """-> (canonical url, "youtube"|"soundcloud") or (None, None)."""
    u = (url or "").strip()
    if _S_YT_OK.match(u):
        m = _YT_ID.search(u)
        if not m:
            return None, None
        if "/shorts/" in u:
            return "https://www.youtube.com/shorts/%s" % m.group(1), "youtube"
        return "https://www.youtube.com/watch?v=%s" % m.group(1), "youtube"
    u = u.split("?")[0].split("#")[0]
    m = _S_SC_OK.match(u)
    if m and m.group(2).lower() not in _S_SC_NOT_TRACK:
        return "https://soundcloud.com/%s/%s" % (m.group(1), m.group(2)), "soundcloud"
    return None, None


# LIVE / EVENT TAILS (tester round 1: "we will we will rock you" showed title "QUEEN ROCK
# MONTREAL 1981" by "WE WILL ROCK YOU", and "We Will Rock You - Queen / Rockin'1000 at Stade
# De France" showed the venue as the song). Where and when a performance happened is never
# the song title and never the artist's name. A side that carries a venue ("at Stade De
# France"), a "live in/at ..." tail, or a year next to other words is the PERFORMER side,
# and the tail is cut off it. "The 1975" keeps its name (a year with only an article).
_S_VENUE_WORDS = (r"stadium|stade|stadion|estadio|arena|wembley|hall|theat(?:re|er)|festival|"
                  r"fest|garden|bowl|castle|cent(?:er|re)|dome|forum|palace|"
                  r"amphitheat(?:re|er)|colosseum|coliseum|o2|glastonbury|coachella|"
                  r"lollapalooza|tomorrowland|rock\s+in\s+rio|tiny\s+desk|bbc|live\s+lounge")
_S_VENUE_RX = re.compile(r"\b(?:%s)\b" % _S_VENUE_WORDS, re.I)
_S_VENUE_TAIL = re.compile(r"\s+(?:live\s+)?(?:at|@)\s+(?:the\s+)?(?:\S+\s+){0,4}?(?:%s)\b.*$"
                           % _S_VENUE_WORDS, re.I)
_S_LIVE_TAIL = re.compile(u"(\\s*[-\u2013\u2014~|\u2022/,:]\\s*|\\s+)\\b(?:live|en vivo|ao vivo|"
                          u"en directo)\\s+(at|in|from|on|@|en|no|na|desde)\\s+(\\S.*)$", re.I)
_S_YEAR = re.compile(r"(?<!\d)(?:19[5-9]\d|20[0-3]\d)(?!\d)")
_S_ARTICLES = {"the", "a", "an"}
# A second "|" segment that is tag soup, not the other half of "Artist | Title".
_S_TAGSEG = re.compile(r"#|\b(?:lyrics?|letra|lirik|terjemahan|tradu[c\u00e7][a\u00e3]o|traducci[o\u00f3]n|"
                       r"sub(?:s|titulado|titles)?|karaoke|full|documentary|tik\s?tok|reels?|"
                       r"trend(?:ing)?|playlist|mix|edit|audio|version|prod|official|video|"
                       r"visualizer|cover|remix|hd|4k|mv|free\s+dl|download|type\s+beat)\b", re.I)
# fastmusic954-style trailing tags: "I Can't Sleep FAST*", "TP FAST*", "News (FAST)"
_S_FAST_TAIL = re.compile(r"\s+(?:FAST|[Ff]ast\*)\**\s*$")


def _s_live_cut(side):
    """"We Will Rock You - Live in Montreal 1981" -> ("We Will Rock You", True). Needs a
    separator before "live", or "live at", or a year or venue in the tail, so "I Live in
    Fear" and "Live Your Life" keep their names."""
    s = side or ""
    m = _S_LIVE_TAIL.search(s)
    if m and m.start() > 0 and (m.group(1).strip() or m.group(2).lower() in ("at", "@")
                                or _S_YEAR.search(m.group(3)) or _S_VENUE_RX.search(m.group(3))):
        return s[:m.start()].strip(u" -~|\u2022/,:"), True
    return s, False


def _s_venue_cut(side):
    """"Queen / Rockin'1000 at Stade De France" -> ("Queen / Rockin'1000", True)."""
    s = side or ""
    m = _S_VENUE_TAIL.search(s)
    if m and m.start() > 0:
        return s[:m.start()].strip(u" -~|\u2022/,:"), True
    return s, False


def _s_strip_event(side):
    """-> (side without its live/venue tail, had_one)."""
    s, a = _s_live_cut(side)
    s, b = _s_venue_cut(s)
    return s, a or b


def _s_strip_year(side):
    """An artist slot never carries a year: "QUEEN ROCK MONTREAL 1981" -> "QUEEN ROCK
    MONTREAL". "The 1975" is left alone (the year is the name)."""
    words = (side or "").split()
    yrs = {i for i, w in enumerate(words) if _S_YEAR.fullmatch(w.strip(u"()[]{},.*'\"!"))}
    if not yrs:
        return side, False
    if not [w for i, w in enumerate(words)
            if i not in yrs and w.lower().strip("().,*") not in _S_ARTICLES]:
        return side, False
    return " ".join(w for i, w in enumerate(words) if i not in yrs), True


def _s_marked(side):
    """This side is a PERFORMER at a venue ("Queen / Rockin'1000 at Stade De France"). A
    "- Live in X" tail can follow a song title, and a year can be part of one ("Party Like
    It's 1999"), so neither decides which side is the artist here; a year only decides it
    in _s_orient, next to an artist this batch or process already knows."""
    return _s_venue_cut(_s_live_cut(side)[0])[1]


def _s_clean_side(s):
    return _s_tidy(_S_JUNK.sub(" ", _s_strip_version_words(_S_FEAT.sub("", s or ""))))


def _s_typed_side(ptoks, side):
    """This side of an upload title is what the user typed: the words are in it, it is
    (close to) the words, or it is a song title sitting inside them ("We Will Rock You"
    inside "we will we will rock you")."""
    if not ptoks:
        return False
    core = _s_core(side)
    return bool(_s_phrase_hit(ptoks, side) or _s_close(core, " ".join(ptoks))
                or _s_title_in_phrase(core, ptoks))


def _s_cover_by(side):
    """"Kodaline cover by Alexandra Porat" -> "Alexandra Porat" (the performer)."""
    m = re.search(r"\b(?:cover(?:ed)?|version)\s+by\s+(\S.*)$", side or "", re.I)
    return m.group(1) if m and _s_named(m.group(1)) else side


# DASH SEGMENTS (tester round 2, item 9). Upload titles often carry more than "Artist -
# Title": "Rock in Rio 2015 - Queen + Adam Lambert - Bohemian Rhapsody", "Love nwantiti
# (ah ah ah) - Ckay - TikTok (Sped Up) - F4ST Remix", "All i want is #Jerseyclub - Slowed".
# Splitting on the first dash only put the event in the artist slot and the tag soup in
# the title. Now every dash segment is read: a segment of nothing but tags or version words
# ("Slowed", "TikTok") is dropped anywhere; with 3+ segments, a where-or-when segment at
# either end ("Live Aid 1985", "Glastonbury 2016") and a remixer credit at the end ("F4ST
# Remix") are dropped too; the first two segments left are the artist and the title.
_S_FEST_RX = re.compile(r"\b(?:glastonbury|coachella|lollapalooza|tomorrowland|woodstock|"
                        r"rock\s+in\s+rio|live\s+aid|tiny\s+desk|live\s+lounge|"
                        r"ultra\s+music\s+festival)\b", re.I)
_S_REMIXER_SEG = re.compile(r"\b(?:remix|rmx|edit|flip|bootleg|vip|mashup|refix|rework|"
                            r"cover)\s*$", re.I)
_S_HASHTAG = re.compile(r"#[^\W\d_]\w*")
# First/second-person words and lyric contractions. Names rarely carry two of them, song
# titles often do ("all i want is you", "Say You Won't Let Go", "Love Me Like You Do").
_S_PRONOUNS = {"i", "im", "ive", "id", "you", "your", "youre", "me", "my", "mine", "we",
               "our", "us", "it", "its", "she", "her", "he", "him", "his", "they", "them",
               "their", "dont", "cant", "wont", "aint"}


def _s_titleish(side):
    """How many first/second-person words or lyric contractions a side carries."""
    s = re.sub(u"['’`]", "", E.fold_name(unicodedata.normalize("NFKC", side or "")).lower())
    return sum(1 for t in re.findall(r"[a-z]+", s) if t in _S_PRONOUNS)


def _s_years(side):
    """-> (year tokens, other words that are not articles) of one side."""
    words = (side or "").split()
    yrs = [w for w in words if _S_YEAR.fullmatch(w.strip(u"()[]{},.*'\"!"))]
    rest = [w for w in words if w not in yrs and w.lower().strip("().,*") not in _S_ARTICLES]
    return yrs, rest


def _s_event_seg(seg):
    """A dash segment that only says where or when a performance happened: "Rock in Rio
    2015", "Live Aid 1985", "Glastonbury 2016", "Live in Montreal 1981", "1995". "The
    1975" is a name, and "Hall & Oates" is not a venue (a venue word alone never counts)."""
    s = _s_tidy(seg)
    if not s:
        return False
    if _S_FEST_RX.search(s):
        return True
    if re.match(r"^live\s+(?:at|in|from|on|@)\b", s, re.I):
        return True
    yrs, rest = _s_years(s)
    if not yrs:
        return False
    if not rest:
        return not any(w.lower() in _S_ARTICLES for w in s.split())   # "1995", not "The 1975"
    if _S_VENUE_RX.search(s) or re.search(r"\blive\b", s, re.I):
        return True
    return len(rest) <= 2 and _s_titleish(s) == 0


def _s_tag_seg(seg):
    """A segment with nothing left once tags, version words and junk words go: "Slowed",
    "TikTok", "Lyrics", "Official Video". "Little Mix" keeps "Little", so it stays."""
    x = _S_TAGSEG.sub(" ", _S_HASHTAG.sub(" ", seg or ""))
    return not _s_named(_s_clean_side(x))


def _s_dash_segments(t):
    """Title text (brackets already out) -> (segments to pair, an event segment was cut)."""
    segs = _S_DASH.split(t)
    # "Bad - Meets - Evil - Fast - Lane - Ft. - Eminem": dashes used as spaces
    if len(segs) >= 4 and sum(1 for s in segs if len(s.split()) <= 1) >= 0.75 * len(segs):
        return [" ".join(s.strip() for s in segs)], False
    if len(segs) >= 2 and re.match(r"^\s*\d{1,3}\.?\s*$", segs[0]):
        segs = segs[1:]                               # "11 - Got My Mind Set on You"
    segs = [s for s in segs if _s_named(s) and not _s_tag_seg(s)]
    n, keep, event = len(segs), [], False
    for i, s in enumerate(segs):
        if n >= 3 and i in (0, n - 1) and _s_event_seg(s):
            event = True
            continue
        if n >= 3 and i == n - 1 and len(s.split()) <= 4 and _S_REMIXER_SEG.search(s):
            continue
        keep.append(s)
    return keep, event


def _s_left_subtitle(disp):
    """"Love nwantiti (ah ah ah) - Ckay", "4 Morant (Better Luck Next Time)- Doja Cat": a
    bracketed subtitle right before the first dash marks the LEFT side as the song title.
    Brackets that are credits, versions or junk ("(feat. X)", "(Live)", "(Official)") don't."""
    m = re.match(u"^\\s*[^\\(\\[\\-–—|]+?\\s*[\\(\\[]([^\\)\\]]{2,60})[\\)\\]]\\s*"
                 u"[-–—]+\\s", disp or "")
    if not m:
        return False
    c = m.group(1)
    return not (_s_version(c) or re.search(r"\b(?:feat|ft|featuring|prod|produced|with|x)\b",
                                           c, re.I)
                or _S_JUNK.search(c) or _S_TAGSEG.search(c) or _S_YEAR.search(c))


def _s_soft_flip(artist, title, left_is_title=False):
    """"Artist - Title" is the default reading. With nothing firmer to go on (no typed
    words on one side, no channel match, no venue), these flip it, in order:
      * a year on one side only: the short side with the year is a performer and a date
        ("WE WILL ROCK YOU - QUEEN 1981"); a long side with the year is a song title that
        has a year in it ("Party Like It's 1999 - Prince"), and the year stays in it;
      * a bracketed subtitle before the dash ("Love nwantiti (ah ah ah) - Ckay");
      * two or more first/second-person words on the left and none on the right ("all i
        want is you - rebzyyx"). Tester round 2: these came back swapped."""
    ya, ra = _s_years(artist)
    yt, rt = _s_years(title)
    if ya and not yt:
        return len(ra) >= 3 and 1 <= len(rt) <= 2
    if yt and not ya:
        return 1 <= len(rt) <= 2 and len(ra) >= 3
    if left_is_title:
        return True
    return _s_titleish(artist) >= 2 and _s_titleish(title) == 0


def _s_parse(raw, uploader, ptoks=None):
    """Upload title -> (artist, title, artist_named, info). info = {"live": a live/venue
    tail was cut, "event": the artist slot had a venue or year cut (so a known artist may
    still be peeled off it, see _s_peel), "pipe": (left, right) of an undecided "A | B"}.

    Shapes: "Artist - Title" (the common one), "Title - Artist" (swapped when the typed
    words sit on the left, the uploader's channel is the right side, or the right side is
    the performer side of a live upload), "Artist | Title" / "Title \u2022 Artist" (oriented by
    the uploader, the typed words, a remembered artist or a live tail; left for _s_orient
    otherwise), "Uploader: Song" on its own channel or a remembered artist's name before
    a colon. No separator: the title is the whole name and the artist is the uploader,
    which is what the platform itself shows. A dash whose left side is only a track
    number ("11 - Got My Mind Set on You") is not an artist."""
    disp = _s_unvis(raw)
    topic = bool(re.search(r"\s-\s*topic$", _s_unvis(uploader), re.I))
    up = re.sub(r"\s*-\s*topic$|vevo$", "", _s_unvis(uploader), flags=re.I).strip()
    up = re.sub(r"\s+(?:official(?:\s+(?:channel|music|page|artist|youtube|account))?|oficial|"
                r"officiel)$", "", up, flags=re.I).strip() or up
    upk = _s_akey(up)
    # topic: a YouTube "Artist - Topic" channel (auto-made for the artist, so its uploads
    # name the artist even with no dash in the title). lr: the dash sides in the order the
    # uploader wrote them, for _s_batch_orient.
    info = {"live": False, "event": False, "pipe": None, "decided": False, "topic": topic,
            "lr": None}
    pipe_decided = False
    left_sub = _s_left_subtitle(disp)
    t = _S_BRACKETS.sub(" ", disp)
    t = re.sub(r"\s*[\(\[\{\u3010][^\)\]\}\u3011]*$", "", t) or t   # unclosed "[4K HDR Blu-Ray"
    segs = [s for s in _S_SEGS.split(t) if _s_named(s)]
    pipe = None
    if segs:
        dseg = next((s for s in segs if _S_DASH.search(" %s " % s.strip(" -~"))), None)
        t = dseg if dseg is not None else segs[0]
        if (dseg is None and len(segs) >= 2 and not _S_TAGSEG.search(segs[1])
                and not _s_version(segs[1]) and len(segs[1]) <= 60):
            pipe = (segs[0], segs[1])
    t = _S_PROD.sub("", t)
    t = re.sub(u"[\"\u201c\u201d]", "", t).strip().lstrip(u"-~\u2013\u2014 ")
    t = re.sub(r"^\d{1,3}[.)]\s+", "", t)
    t = re.sub(r"\s{2,}", " ", _S_HASHTAG.sub(" ", t)).strip() or t   # "#Jerseyclub" is a tag
    segs, seg_event = _s_dash_segments(t)
    dash = len(segs) >= 2
    if dash:
        parts = segs[:2]
    elif segs:
        t = segs[0]
    info["live"] = seg_event
    flip = False                  # the artist side is the one the uploader wrote second
    if not dash and pipe:
        a, b = (_S_PROD.sub("", re.sub(u"[\"\u201c\u201d]", "", x)).strip() for x in pipe)
        side = None                                  # index of the ARTIST side
        if upk and _s_akey(a) == upk and _s_akey(b) != upk:
            side = 0
        elif upk and _s_akey(b) == upk and _s_akey(a) != upk:
            side = 1
        if side is None and ptoks:
            ha, hb = _s_typed_side(ptoks, a), _s_typed_side(ptoks, b)
            side = 1 if (ha and not hb) else (0 if (hb and not ha) else None)
        if side is None:
            ka, kb = _s_akey(a) in _S_KNOWN_ARTISTS, _s_akey(b) in _S_KNOWN_ARTISTS
            side = 0 if (ka and not kb) else (1 if (kb and not ka) else None)
        if side is None:
            ma, mb = _s_marked(a), _s_marked(b)
            side = 0 if (ma and not mb) else (1 if (mb and not ma) else None)
        if side is not None:
            parts, dash = ([a, b] if side == 0 else [b, a]), True
            pipe_decided, flip = True, side == 1
        else:
            info["pipe"] = (_s_clean_side(a), _s_clean_side(b))
    if dash:
        artist, title = parts[0], parts[1]
        decided = False

        def swap():
            return title, artist, not flip
        if ptoks:
            l_hit, r_hit = _s_typed_side(ptoks, artist), _s_typed_side(ptoks, title)
            if l_hit and not r_hit:
                artist, title, flip = swap()
                decided = True
            elif r_hit and not l_hit:
                decided = True
        if upk and _s_akey(title) == upk and _s_akey(artist) != upk:
            artist, title, flip = swap()
            decided = True
        elif upk and _s_akey(artist) == upk:
            decided = True
        if not decided and _s_marked(title) and not _s_marked(artist):
            artist, title, flip = swap()           # the performer side carries the venue
            decided = True
        if not decided and _s_cover_by(title) != title and _s_cover_by(artist) == artist:
            artist, title, flip = swap()           # "... - Kodaline cover by Alexandra Porat"
            decided = True
        info["decided"] = decided or pipe_decided
        if not info["decided"] and _s_soft_flip(artist, title, left_sub and not flip):
            artist, title, flip = swap()
        title, t_ev = _s_strip_event(title)
        artist, a_ev = _s_strip_event(_s_cover_by(artist))
        artist, a_yr = _s_strip_year(artist)
        info["live"] = seg_event or t_ev or a_ev
        info["event"] = a_ev or a_yr
    else:
        artist, title = up, t
        title, t_ev = _s_strip_event(title)
        info["live"] = seg_event or t_ev
        cp = re.split(r"\s*:\s+", title, maxsplit=1)   # "Uploader Name: Song" on its own channel
        if (len(cp) == 2 and _s_akey(cp[0]) and _s_named(cp[1])
                and (_s_akey(cp[0]) == upk or _s_akey(cp[0]) in _S_KNOWN_ARTISTS)):
            artist, title = cp[0], cp[1]
    if _S_FAST_TAIL.search(title or "") and _s_named(_S_FAST_TAIL.sub("", title)):
        title = _S_FAST_TAIL.sub("", title)
    title, artist = _s_clean_side(title), _s_named(_s_clean_side(artist))
    if not _s_named(title):
        title = _s_tidy(disp)
    if dash:
        info["lr"] = (title, artist) if flip else (artist, title)
    return (artist or _s_named(up) or None), title, dash, info


def _s_prep(rows, ptoks=None, xq=None):
    """search rows -> playable, parsed upload records with per-platform rank. xq is the
    typed words' word-for-word key (_s_xkey), for title_exact."""
    out, seen, rank = [], set(), {"youtube": 0, "soundcloud": 0}
    one_word = ptoks is not None and len(set(ptoks)) < 2
    for r in rows or []:
        url, src = _s_playable(r.get("url"))
        if not url or url in seen:
            continue
        if E._is_compilation(r):
            continue
        seen.add(url)
        artist, title, dash, info = _s_parse(r.get("title"), r.get("uploader"), ptoks)
        if not _s_field(_s_named(title)):
            continue                          # no usable title ("\u202e\u202e\u202e"): not a row
        if not artist and src == "soundcloud":
            artist = url.split("/")[3]        # the uploader's permalink, never blank
        core = _s_core(title)
        version = _s_version(r.get("title"))
        if info["live"] and "live" not in (version or "").split(" + "):
            version = "%s + live" % version if version else "live"
        rec = {"url": url, "src": src, "raw": r.get("title") or "",
               "uploader": _s_unvis(r.get("uploader")), "chan": _s_unvis(r.get("chan")),
               "artist": artist, "title": title,
               "dash": dash, "core": core, "akey": _s_akey(artist),
               "event": info["event"], "pipe": info["pipe"], "decided": info["decided"],
               "topic": info["topic"],
               "lr": info["lr"] and (_s_akey(info["lr"][0]), _s_akey(info["lr"][1])),
               "version": version,
               "plays": int(r.get("plays") or 0) or None,
               "art": _s_art(_cand_art({"url": url, "source": src, "thumb": r.get("thumb")})),
               "rank": rank[src]}
        rank[src] += 1
        if ptoks:
            p = " ".join(ptoks)
            # exact after the spelling folds, spaces ignored ("mmm whatcha say" is NOT
            # "Whatcha Say": that is only close, and the why has to say so)
            # word for word: runs of 3+ letters squeezed to 2 only, so "to god" is not
            # "Too Good" (see _s_toks exact=True)
            rec["title_exact"] = bool(core) and (
                _s_core(title, True).replace(" ", "") == xq if xq is not None
                else core.replace(" ", "") == p.replace(" ", ""))
            rec["title_is_phrase"] = _s_close(core, p)
            rec["title_in_phrase"] = (not rec["title_is_phrase"] and not one_word
                                      and _s_title_in_phrase(core, ptoks))
            # "exact" | "close" | None: the why says which ("is this real life?" is only
            # close to typed "is this the real life")
            rec["phrase_in_title"] = _s_phrase_hit(ptoks, r.get("title") or "")
        out.append(rec)
    n = {"youtube": rank["youtube"] or 1, "soundcloud": rank["soundcloud"] or 1}
    for rec in out:
        rec["n_src"] = n[rec["src"]]
    return out


# Artist keys this process has seen CONFIRMED: an upload whose channel is its own dash-left
# side (the official upload), or a Genius primary artist. Lets a lone "i kissed a girl -
# katy perry" flip the right way even while Genius is cooling off. Names only, capped.
_S_KNOWN_ARTISTS = set()


def _s_know(akey):
    if akey and len(akey) >= 4:
        if len(_S_KNOWN_ARTISTS) > 20000:
            _S_KNOWN_ARTISTS.clear()
        _S_KNOWN_ARTISTS.add(akey)


def _s_swap(u):
    u["artist"], u["title"] = u["title"], u["artist"]
    u["core"], u["akey"] = _s_core(u["title"]), _s_akey(u["artist"])
    u["swapped"] = not u.get("swapped")


_S_JOINERS = {"/", "&", "x", ",", "and", "feat", "feat.", "ft", "ft.", "with", "vs", "vs.", "+"}


def _s_known_prefix(side, cands):
    """The leading words of `side` that name an artist in `cands`, or None."""
    words = (side or "").split()
    for j in range(len(words), 0, -1):
        k = _s_akey(" ".join(words[:j]))
        if len(k) >= 3 and k in cands:
            return " ".join(words[:j]), words[j:]
    return None


def _s_cands(u, ups, core):
    """Artist keys that can name `u`'s performer: remembered artists, plus the artists
    other uploads in this batch give for the same song."""
    return _S_KNOWN_ARTISTS | {o["akey"] for o in ups
                               if o is not u and o["dash"] and o["akey"] and o["core"] == core}


def _s_set_sides(u, artist, title):
    u["artist"], u["title"] = _s_named(artist) or u["artist"], _s_tidy(title) or u["title"]
    u["core"], u["akey"] = _s_core(u["title"]), _s_akey(u["artist"])


def _s_batch_orient(ups):
    """Creator and vibe results carry no typed song words to orient by. A name that pairs
    with several different songs in this batch, while each of those songs pairs only with
    it, is the artist: "Kodak Black - Closure", "Kodak Black - Rocketman" ... make
    "Kodak Black \u2022 really loved you" read the same way round (tester round 1 showed it as
    the song "Kodak Black" by the uploader 561FastMusic).

    A SONG pairs with several names too, when several people upload it ("Jason Derulo -
    Whatcha Say (Macon RMX)", "fakemutin - whatcha say", "WHATCHA SAY - JASON DERULO").
    Tester round 2: that song was voted the artist and "Jason Derulo - Whatcha Say" came
    back as the song "Jason Derulo" by "Whatcha Say". So the name must also sit on the LEFT
    of the dash (where uploaders put the artist) in more of its uploads than on the right,
    and none of its partners may be an artist this process already knows."""
    def sides(u):
        if u["dash"]:
            return u["artist"], u["title"]
        return u.get("pipe")
    pairs, left, right = {}, {}, {}
    for u in ups:
        sd = sides(u)
        if not sd:
            continue
        ka, kb = _s_akey(sd[0]), _s_akey(sd[1])
        if len(ka) >= 3 and len(kb) >= 3 and ka != kb:
            pairs.setdefault(ka, set()).add(kb)
            pairs.setdefault(kb, set()).add(ka)
        if u["dash"] and u.get("lr"):
            left[u["lr"][0]] = left.get(u["lr"][0], 0) + 1
            right[u["lr"][1]] = right.get(u["lr"][1], 0) + 1
    artists = {k for k, ps in pairs.items()
               if len(ps) >= 2 and all(len(pairs.get(p, ())) == 1 for p in ps)
               and left.get(k, 0) > right.get(k, 0) and not (ps & _S_KNOWN_ARTISTS)}
    for u in ups:
        sd = sides(u)
        if not sd or u.get("decided") or u.get("oriented"):
            continue
        ka, kb = _s_akey(sd[0]), _s_akey(sd[1])
        if kb in artists and ka not in artists:
            _s_set_sides(u, sd[1], sd[0])
        elif ka in artists and kb not in artists:
            _s_set_sides(u, sd[0], sd[1])
        else:
            continue
        u["dash"] = u["oriented"] = True


def _s_orient(ups, typed=None):
    """Uploads that name the same song in either order ("Adele - Hello" and "Hello -
    Adele (Karaoke)") are one song. Each such cluster takes ONE orientation: the side an
    uploader's channel name matches is the artist (the official upload), else the side
    most of the uploads put on the left, weighted by plays. Fixes rows like "Adele" by
    "Hello" and lets the uploads count as agreement for each other.

    Before that: a year beside a known artist marks the performer side ("WE WILL ROCK YOU
    - QUEEN ROCK MONTREAL 1981" is Queen), a known artist is peeled off an artist slot that
    had a venue or year cut ("QUEEN ROCK MONTREAL" -> "QUEEN", but "Queen / Rockin'1000"
    stays whole), and with no typed words (creator, vibe) _s_batch_orient runs."""
    clusters = {}
    for u in ups:
        if u["dash"] and len(u["akey"]) >= 4 and u["akey"] in "".join(_s_toks(u["uploader"])):
            _s_know(u["akey"])
    for u in ups:
        if not u["dash"] or u.get("decided") or not _s_strip_year(u["title"])[1]:
            continue
        cands = _s_cands(u, ups, _s_core(u["artist"]))
        if _s_known_prefix(u["title"], cands) and not _s_known_prefix(u["artist"], cands):
            _s_set_sides(u, _s_strip_year(u["title"])[0], u["artist"])
            u["event"] = u["decided"] = True
    for u in ups:
        if u["dash"] and u.get("event"):
            hit = _s_known_prefix(u["artist"], _s_cands(u, ups, u["core"]))
            if hit and hit[1] and hit[1][0].lower() not in _S_JOINERS:
                _s_set_sides(u, hit[0], u["title"])
    # A side that other uploads in this batch settle as a SONG TITLE (their own channel or
    # the typed words decided it) is a title here too: "We Will Rock You - GMV" is the
    # song "We Will Rock You" by GMV, not the reverse.
    settled = {"".join(u["core"].split()) for u in ups if u["dash"] and u.get("decided")}
    settled |= {"".join(u["core"].split()) for u in ups
                if u["dash"] and len(u["akey"]) >= 3 and u["akey"] in "".join(_s_toks(u["uploader"]))}
    settled.discard("")
    for u in ups:
        if not u["dash"] or u.get("decided") or "".join(u["core"].split()) in settled:
            continue
        first = re.split(r"\s*[,*]\s*", u["artist"])[0]      # "We Will Rock You, *ALL STARS*"
        if "".join(_s_core(u["artist"]).split()) in settled:
            _s_swap(u)
            u["decided"] = True
        elif (len(_s_core(first).split()) >= 2
              and "".join(_s_core(first).split()) in settled):
            _s_set_sides(u, u["title"], first)
            u["decided"] = True
    if typed is None:
        _s_batch_orient(ups)
    for u in ups:
        if not u["dash"]:
            continue
        a, t = u["akey"], "".join(u["core"].split())
        if a and t and a != t:
            clusters.setdefault(tuple(sorted((a, t))), []).append(u)
    for us in clusters.values():
        if len(us) < 2:
            continue
        votes = {}
        for u in us:
            upk = "".join(_s_toks(u["uploader"]))
            official = len(u["akey"]) >= 3 and u["akey"] in upk
            other = "".join(u["core"].split())
            if len(other) >= 3 and other in upk and not official:
                votes[other] = votes.get(other, 0.0) + 5.0
            w = 1.0 + _s_logplays(u["plays"]) + (5.0 if official else 0.0)
            votes[u["akey"]] = votes.get(u["akey"], 0.0) + w
        best = max(votes, key=lambda k: votes[k])
        for u in us:
            if u["akey"] != best:
                _s_swap(u)
            u["oriented"] = True
    for u in ups:
        if u["dash"] and not u.get("oriented"):
            tk = _s_akey(u["title"])
            if tk in _S_KNOWN_ARTISTS and u["akey"] not in _S_KNOWN_ARTISTS:
                _s_swap(u)
                u["oriented"] = True
            elif u["akey"] in _S_KNOWN_ARTISTS and tk not in _S_KNOWN_ARTISTS:
                u["oriented"] = True
        elif not u["dash"] and u.get("pipe"):
            a, b = u["pipe"]
            ka, kb = _s_akey(a) in _S_KNOWN_ARTISTS, _s_akey(b) in _S_KNOWN_ARTISTS
            if ka != kb:
                _s_set_sides(u, a if ka else b, b if ka else a)
                u["dash"] = u["oriented"] = True
    return ups


def _s_title_agree(core, u):
    if not core:
        return False
    if _s_close(core, u["core"]):
        return True
    if u["dash"] and _s_close(core, _s_core(u["artist"])):
        return True                        # the upload put the title on the left
    raw = " %s " % " ".join(_s_toks(u["raw"]))
    return (len(core) >= 6 and " " in core) and (" %s " % core) in raw


def _s_artist_agree(artist, u):
    """The artist is named in the upload title or is the uploader. A 2+ word tail of the
    name also counts ("Scott Bradlee's Postmodern Jukebox" uploads as "Postmodern
    Jukebox"), never a single leftover word."""
    text = "".join(_s_toks(u["raw"] + " " + u["uploader"]))
    a = _s_akey(artist)
    if len(a) >= 3 and a in text:
        return True
    toks = _s_toks(re.split(r"\s+(?:feat\.?|ft\.?|featuring|x|with)\s+|\s*[,&]\s*",
                            artist or "", flags=re.I)[0])
    for i in range(1, len(toks) - 1):
        tail = "".join(toks[i:])
        if len(toks) - i >= 2 and len(tail) >= 8 and tail in text:
            return True
    return False


def _s_fut(f):
    """A finished future's value, or None if it failed or is still running."""
    if f is None or not f.done():
        return None
    try:
        return f.result()
    except Exception:
        return None


def _s_logplays(p):
    return min(math.log10((p or 0) + 1), 9.0) / 9.0


# Every string that leaves /search goes through _s_field: control and format characters
# (C0/C1 controls, bidi overrides, zero-width marks) out, whitespace collapsed, and a length
# cap, so an uploader string can neither break a row nor bloat the payload (tester round
# 1, item 12). The UI escapes too; this is the server keeping its own output sane.
_S_FIELD_MAX = 200
_S_WHY_MAX = 300


def _s_field(s, cap=_S_FIELD_MAX):
    if s is None:
        return None
    s = "".join(ch for ch in unicodedata.normalize("NFC", u"%s" % s)
                if unicodedata.category(ch) not in ("Cc", "Cf", "Cs", "Co"))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:cap].rstrip() or None


def _s_art(url):
    """Cover art or None. SoundCloud's grey default avatar (default_avatar_large.png) and
    Genius's default cover are placeholders, not art for this song."""
    if not isinstance(url, str) or not url.startswith("https://") or len(url) > 600:
        return None
    if re.search(r"default_avatar|default_cover|/images/default", url):
        return None
    return url


def _s_why(why):
    """One clause per reason: a clause or list item said twice ("shake, off, shake, off")
    is said once."""
    out = []
    for part in re.split(r",\s+", why or ""):
        if part and part.lower() not in [o.lower() for o in out]:
            out.append(part)
    return _s_field(", ".join(out), _S_WHY_MAX)


def _s_row(title, artist, u, confidence, why, art=None):
    return {"title": _s_field(title or u["title"]), "artist": _s_field(artist or u["artist"]),
            "version": _s_field(u["version"]), "url": u["url"], "src": u["src"],
            "art": u["art"] or _s_art(art), "plays": u["plays"],
            "confidence": confidence, "why": _s_why(why)}


def _s_srcs_txt(srcs):
    names = [n for k, n in (("youtube", "YouTube"), ("soundcloud", "SoundCloud"))
             if k in srcs]
    return " and ".join(names)


class _SLookupFailed(OSError):
    """A coalesced lookup failed for its owner; every waiter gets this instead of running it."""


_S_NEG_TTL = 30.0           # a failed or empty lookup is remembered this long
_S_NEG_CACHE = {}           # key -> (stored_at, error text or None for "answered, empty")


def _s_cached(key, fn, wait=8.0):
    """Run one lookup through the 15-minute JSON cache. A second caller asking for the
    same lookup while the first is still running waits for it instead of starting its own
    (a burst of the same query costs one lookup), and SHARES ITS OUTCOME, failure
    included. Tester round 1: a waiter whose owner failed used to run fn() itself, so 8
    concurrent requests against black-holed sources kept spawning yt-dlp for 30-40s after
    they had all returned 502. Now a failure or an empty answer is remembered for 30s
    (_S_NEG_TTL) and a waiter that outlives its wait gives up rather than re-running.
    Only non-empty results go in the 15-minute cache."""
    now = time.time()
    with _S_SUB_LOCK:
        hit = _S_SUB_CACHE.get(key)
        if hit and now - hit[0] < _S_SUB_TTL:
            return hit[1]
        neg = _S_NEG_CACHE.get(key)
        if neg and now - neg[0] < _S_NEG_TTL:
            if neg[1] is None:
                return []
            raise _SLookupFailed("failed %ds ago: %s" % (now - neg[0], neg[1]))
        slot = _S_INFLIGHT.get(key)
        owner = slot is None
        if owner:
            slot = _S_INFLIGHT[key] = {"ev": threading.Event(), "rows": None, "err": None}
    if not owner:
        if not slot["ev"].wait(wait):
            raise _SLookupFailed("the same lookup is still running")
        if slot["err"] is not None:
            raise _SLookupFailed(slot["err"])
        return slot["rows"] or []
    try:
        rows = fn()
    except BaseException as e:
        slot["err"] = ("%s: %s" % (type(e).__name__, e))[:160]
        with _S_SUB_LOCK:
            if len(_S_NEG_CACHE) > 3000:
                _S_NEG_CACHE.clear()
            _S_NEG_CACHE[key] = (time.time(), slot["err"])
        raise
    else:
        slot["rows"] = rows
        with _S_SUB_LOCK:
            if rows:
                if len(_S_SUB_CACHE) > 3000:
                    _S_SUB_CACHE.clear()
                _S_SUB_CACHE[key] = (time.time(), rows)
            else:
                _S_NEG_CACHE[key] = (time.time(), None)
        return rows
    finally:
        with _S_SUB_LOCK:
            _S_INFLIGHT.pop(key, None)
        slot["ev"].set()


# GENIUS SOURCES. Default: Genius's public web search (genius.com/api/search/<kind>, no
# key), whose hits carry the matched lyric excerpt. If GENIUS_ACCESS_TOKEN is set, the
# OFFICIAL API is used instead (api.genius.com/search, "Authorization: Bearer <token>",
# a free client access token from genius.com/api-clients): documented and keyed, so it is
# not subject to the web endpoint's bot challenge, but its hits carry no lyric excerpt, so
# a lyric can't be checked word for word and lyric mode leans on title matches. Both go
# through the same breaker below. ADDIFY_GENIUS=off switches Genius off entirely (lyric
# mode then runs on the upload lanes and its why says the lyric check is unavailable).
# See README-search.md.
_S_G_WEB = "https://genius.com/api/search/%s?q=%s&per_page=%d"
_S_G_API = "https://api.genius.com/search?q=%s&per_page=%d"


def _s_genius_mode():
    """-> "off" | "api" | "web"."""
    if os.environ.get("ADDIFY_GENIUS", "").strip().lower() in ("off", "0", "no", "false"):
        return "off"
    return "api" if os.environ.get("GENIUS_ACCESS_TOKEN", "").strip() else "web"


class _SGeniusBadBody(ValueError):
    """Genius answered 200 with a body that is not its JSON (a Cloudflare "Just a moment..."
    page is the known case). The breaker treats it as a challenge (tester round 2: it used
    to count as a plain failure, so 8 concurrent searches sent 16 calls and never backed off)."""
    code = 200


def _genius(kind, q, per_page, timeout=4.0, mode=None):
    """One Genius search. kind = "lyric" | "song" on the web endpoint; the official API has
    one search for both. Each web hit carries the matched lyric excerpt in `highlight`,
    which is what makes a lyric hit checkable instead of a black box: we test the typed
    words against it ourselves. Raises on any HTTP error (urllib's HTTPError, with .code
    and .headers), so the breaker can see a 429."""
    mode = mode or _s_genius_mode()
    if mode == "api":
        url = _S_G_API % (_quote(q), per_page)
        headers = {"Authorization": "Bearer %s" % os.environ.get("GENIUS_ACCESS_TOKEN", "").strip(),
                   "User-Agent": "Addify/1.0", "Accept": "application/json"}
    else:
        url = _S_G_WEB % (kind, _quote(q), per_page)
        headers = {"User-Agent": _SEARCH_UA, "Accept": "application/json"}
    req = _ureq.Request(url, headers=headers)
    with _ureq.urlopen(req, timeout=timeout) as r:
        body = r.read()
    try:
        j = json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        j = None
    if not isinstance(j, dict):
        raise _SGeniusBadBody("Genius sent a non-JSON 200 (%r)" % body[:40])
    resp = j.get("response") or {}
    lists = [sec.get("hits") or [] for sec in (resp.get("sections") or [])]   # web shape
    if isinstance(resp.get("hits"), list):
        lists.append(resp["hits"])                                              # API shape
    hits = []
    for lst in lists:
        for h in lst:
            if h.get("type") != "song":
                continue
            res = h.get("result") or {}
            hl = h.get("highlights") or []
            hits.append({
                "title": _s_unvis(res.get("title")),
                "artist": _s_unvis((res.get("primary_artist") or {}).get("name")
                                   or res.get("primary_artist_names")
                                   or res.get("artist_names") or ""),
                "highlight": " / ".join((x.get("value") or "") for x in hl),
                "frags": [x.get("value") or "" for x in hl],
                "art": _s_art(res.get("song_art_image_thumbnail_url"))})
    return hits


# GENIUS BREAKER (measured 2026-09-24): ~30 searches in about a minute, each making 2-8
# Genius calls, got this machine's IP a Cloudflare challenge (HTTP 429, header
# "cf-mitigated: challenge") that was still in place hours later. We never try to get past
# a challenge. Rules, all enforced INSIDE the 4-wide semaphore so a call that queued behind
# the one that tripped the breaker never goes out (tester round 1, item 3):
#   * a 429/403/401 trips the breaker: 2 min doubling to 15 for a plain 429, 10 min
#     doubling to 30 when Cloudflare says "challenge". ONE trip per window: calls that were
#     already in flight when it tripped fail without doubling it again (item 3), and the
#     trip is logged with tlog's own secs argument (item 2: passing secs twice raised
#     TypeError on every 429).
#   * until a call has succeeded (at start-up, and after every window) Genius is
#     half-open: exactly ONE probe call goes out, the others wait for its answer, so a
#     blocked machine sends one request per window, never a burst.
#   * never more than _S_G_RATE calls a minute in all (30 web, 120 official API), and the
#     optional name check only spends from its own smaller budget.
_S_G_LOCK = threading.Lock()
_S_G_COND = threading.Condition(_S_G_LOCK)
_S_G_SEM = threading.BoundedSemaphore(4)
_S_G_STATE = {"off_until": 0.0, "backoff": 0.0, "tripped_at": 0.0, "healthy": False,
              "probing": False, "code": None, "calls": []}
_S_G_NAME_BUDGET = 30       # name-check calls per rolling minute, across all requests
_S_G_QUEUE_WAIT = 4.5       # longest a call waits for a slot or for the probe's answer
# Hard ceiling on ALL Genius calls per rolling minute. The challenge came at roughly
# 60-240 web calls a minute; past the ceiling a call is skipped (lyric mode says the check
# is unavailable) instead of being sent. The keyed official API gets more room.
_S_G_RATE = {"web": 30, "api": 120}


def _s_genius_open():
    """Genius may be called now (switched on, not cooling off, no probe in flight)."""
    st = _S_G_STATE
    return (_s_genius_mode() != "off" and time.time() >= st["off_until"]
            and (st["healthy"] or not st["probing"]))


def _s_genius_trip(code, challenge, started):
    """Called with _S_G_COND held. -> backoff seconds if this call tripped the breaker,
    None if it tripped already while this call was in flight (same window)."""
    st = _S_G_STATE
    if st["tripped_at"] >= started:
        return None
    lo, hi = (600.0, 1800.0) if challenge else (120.0, 900.0)
    b = min(hi, max(lo, st["backoff"] * 2))
    now = time.time()
    st.update(backoff=b, off_until=now + b, tripped_at=now, healthy=False, code=code)
    return b


def _s_genius_raw(kind, q, per_page):
    mode = _s_genius_mode()
    if mode == "off":
        raise OSError("Genius is switched off (ADDIFY_GENIUS=off)")
    if not _S_G_SEM.acquire(timeout=_S_G_QUEUE_WAIT):
        raise OSError("Genius is busy")
    probe = False
    try:
        with _S_G_COND:
            give_up = time.time() + _S_G_QUEUE_WAIT
            while True:
                now = time.time()
                if now < _S_G_STATE["off_until"]:
                    raise OSError("Genius cooling off after a %s" % _S_G_STATE["code"])
                if _S_G_STATE["healthy"]:
                    break
                if not _S_G_STATE["probing"]:
                    _S_G_STATE["probing"] = probe = True
                    break
                if now >= give_up:
                    raise OSError("Genius probe still running")
                _S_G_COND.wait(give_up - now)
            recent = [t for t in _S_G_STATE["calls"] if now - t < 60]
            if len(recent) >= _S_G_RATE.get(mode, 30):
                raise OSError("Genius rate ceiling reached (%d calls in the last minute)"
                              % len(recent))
            _S_G_STATE["calls"] = recent + [now]
            started = now
        try:
            out = _genius(kind, q, per_page, mode=mode)
        except Exception as e:
            code = getattr(e, "code", None)
            bad_body = isinstance(e, _SGeniusBadBody)
            if code in (401, 403, 429) or bad_body:
                hdrs = getattr(e, "headers", None)
                challenge = bad_body or bool(hdrs is not None and
                                             (hdrs.get("cf-mitigated") or "").lower() == "challenge")
                if bad_body:
                    code = "non-JSON 200"
                with _S_G_COND:
                    b = _s_genius_trip(code, challenge, started)
                if b is not None:
                    E.tlog("search_genius_backoff", 0, code=code, backoff_s=b,
                           challenge=challenge, via=mode)
            raise
        with _S_G_COND:
            _S_G_STATE["healthy"], _S_G_STATE["backoff"] = True, 0.0
        return out
    finally:
        if probe:
            with _S_G_COND:
                _S_G_STATE["probing"] = False
                _S_G_COND.notify_all()
        _S_G_SEM.release()


def _s_genius(kind, q, per_page, lyrics=False):
    if _s_genius_mode() == "api":
        # one official search serves both kinds (it has no separate lyric search)
        hits = _s_cached(("genius", "api", q.lower()), lambda: _s_genius_raw("song", q, 20))
        hits = (hits or [])[:per_page]
        if lyrics and hits:
            hits = _s_lrc_fill(hits)
    else:
        hits = _s_cached(("genius", kind, q.lower(), per_page),
                         lambda: _s_genius_raw(kind, q, per_page))
    for h in hits or []:
        if not h["artist"].startswith("Genius "):
            _s_know(_s_akey(h["artist"]))
    return hits


# LRCLIB (2026-11-17). The web endpoint 403s the live server, so it runs on the official
# API (GENIUS_ACCESS_TOKEN), whose hits carry no lyric excerpt: lyric search could never
# check the typed words and every row stayed "lyric not confirmed". For the top few API
# hits of a LYRIC SEARCH only, the song's plain lyrics come from LRCLIB (lrclib.net, free,
# no key) and stand in as the excerpt, so _s_phrase_hit checks the typed words against the
# song's real words. Only the hit's title and artist are sent, never the user's words.
# The scan path's lyric step (_lyric_cands) is untouched.
_S_LRC_GET = "https://lrclib.net/api/get?track_name=%s&artist_name=%s"
_S_LRC_FIND = "https://lrclib.net/api/search?track_name=%s&artist_name=%s"
_S_LRC_TOP = 4
_S_LRC_TTL, _S_LRC_NEG_TTL = 7 * 86400, 3600
_S_LRC_CACHE = {}
_S_LRC_LOCK = threading.Lock()


def _s_lrc_json(url, timeout):
    req = _ureq.Request(url, headers={"User-Agent": "Addify/1.0 (https://addify.app)",
                                      "Accept": "application/json"})
    try:
        with _ureq.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return None


def _s_lrclib(title, artist, timeout=1.6):
    """-> the song's plain lyrics from LRCLIB, or "" (not found, instrumental, or down)."""
    key = ((title or "").strip().lower(), (artist or "").strip().lower())
    if not key[0] or not key[1]:
        return ""
    now = time.time()
    with _S_LRC_LOCK:
        hit = _S_LRC_CACHE.get(key)
        if hit and now - hit[0] < (_S_LRC_TTL if hit[1] else _S_LRC_NEG_TTL):
            return hit[1]
    t, a = _quote(title.strip()), _quote(artist.strip())
    d = _s_lrc_json(_S_LRC_GET % (t, a), timeout)
    text = (d or {}).get("plainLyrics") if isinstance(d, dict) else None
    if not text:
        found = _s_lrc_json(_S_LRC_FIND % (t, a), timeout)
        ak = _s_akey(artist)
        for x in (found if isinstance(found, list) else [])[:5]:
            if (isinstance(x, dict) and x.get("plainLyrics") and ak
                    and _s_akey(x.get("artistName") or "") == ak
                    and _s_core(x.get("trackName") or "") == _s_core(title)):
                text = x["plainLyrics"]
                break
    text = text or ""
    with _S_LRC_LOCK:
        if len(_S_LRC_CACHE) > 4000:
            _S_LRC_CACHE.clear()
        _S_LRC_CACHE[key] = (now, text)
    return text


def _s_lrc_fill(hits):
    """A copy of `hits` whose top _S_LRC_TOP entries with no excerpt carry the song's
    LRCLIB lyrics as `highlight` (frags left empty: the whole text is checked)."""
    want = [i for i, h in enumerate(hits[:_S_LRC_TOP])
            if not (h.get("highlight") or "").strip() and h.get("title") and h.get("artist")]
    if not want:
        return hits
    out = list(hits)
    ex = ThreadPoolExecutor(max_workers=len(want))
    try:
        futs = {i: ex.submit(_s_lrclib, hits[i]["title"], hits[i]["artist"]) for i in want}
        _cf.wait(list(futs.values()), timeout=2.0)
        for i, f in futs.items():
            text = f.result() if f.done() and not f.exception() else ""
            if text:
                out[i] = dict(hits[i], highlight=text, frags=[])
    finally:
        ex.shutdown(wait=False)
    return out


def _s_genius_budget(n):
    """True when n more OPTIONAL Genius calls fit this minute's name-check budget."""
    with _S_G_LOCK:
        now = time.time()
        recent = sum(1 for t in _S_G_STATE["calls"] if now - t < 60)
    return _s_genius_open() and recent + n <= _S_G_NAME_BUDGET


def _s_text(o):
    if not isinstance(o, dict):
        return ""
    return o.get("simpleText") or "".join(r.get("text", "") for r in o.get("runs") or [])


def _s_yt_walk(o, out, depth=0):
    if depth > 40:
        return
    if isinstance(o, dict):
        v = o.get("videoRenderer")
        if isinstance(v, dict):
            out.append(v)
        for k, x in o.items():
            if k != "videoRenderer" and isinstance(x, (dict, list)):
                _s_yt_walk(x, out, depth + 1)
    elif isinstance(o, list):
        for x in o:
            _s_yt_walk(x, out, depth + 1)


def _s_yt_handle(v):
    """The channel's own handle ("/@FastMusic954" -> "FastMusic954") from a videoRenderer,
    or "". Creator mode matches a typed @handle against it exactly."""
    for k in ("ownerText", "longBylineText", "shortBylineText"):
        for r in ((v.get(k) or {}).get("runs") or []):
            try:
                base = r["navigationEndpoint"]["browseEndpoint"].get("canonicalBaseUrl") or ""
            except (KeyError, TypeError, AttributeError):
                continue
            m = re.match(r"^/(?:@|c/|user/)([^/?#]+)", base)
            if m:
                return _unquote(m.group(1))
    return ""


def _s_yt_direct(q, n, timeout=3.5):
    """YouTube's own search endpoint (the call ytsearch makes), in-process: one HTTPS
    request instead of a python subprocess. Same row shape as crate_engine._run_search.
    Live streams and premieres (no length) are skipped: they are not song uploads."""
    body = {"context": {"client": {"clientName": "WEB", "clientVersion": _S_YT_CLIENT,
                                   "hl": "en", "gl": "US"}},
            "query": q, "params": _S_YT_VIDEOS}
    req = _ureq.Request(_S_YT_URL, data=json.dumps(body).encode(), headers={
        "Content-Type": "application/json", "User-Agent": _SEARCH_UA,
        "Origin": "https://www.youtube.com", "X-YouTube-Client-Name": "1",
        "X-YouTube-Client-Version": _S_YT_CLIENT})
    with _ureq.urlopen(req, timeout=timeout) as r:
        j = json.loads(r.read().decode("utf-8", "replace"))
    vids = []
    _s_yt_walk(j, vids)
    if not vids:
        raise ValueError("no videoRenderer in the YouTube search response")
    rows = []
    for v in vids:
        vid = v.get("videoId") or ""
        if not re.match(r"^[A-Za-z0-9_-]{11}$", vid):
            continue
        secs = 0
        for part in _s_text(v.get("lengthText")).strip().split(":"):
            secs = secs * 60 + int(part) if part.isdigit() else 0
        if not secs:
            continue
        vt = _s_text(v.get("viewCountText"))
        views = int(re.sub(r"\D", "", vt) or 0) if "view" in vt.lower() else 0
        owner = (_s_text(v.get("ownerText")) or _s_text(v.get("longBylineText"))
                 or _s_text(v.get("shortBylineText")))
        rows.append({"title": _s_text(v.get("title")), "uploader": owner,
                     "url": "https://www.youtube.com/watch?v=%s" % vid, "source": "youtube",
                     "duration": str(secs), "plays": views, "likes": 0, "query": q,
                     "thumb": None, "chan": _s_yt_handle(v)})
        if len(rows) >= n:
            break
    return rows


def _s_flat(prefix, src, q, timeout=8.0):
    """crate_engine._run_search's yt-dlp flat search (same command, same row shape) with
    an 8s ceiling instead of 25s, so a hung search frees its slot in the shared 6-wide
    semaphore quickly. Raises on failure, so a dead source reads as dead, not empty."""
    import subprocess
    # E.ytdlp_for, not E.YTDLP: Homebrew's yt-dlp takes 5-23s on a SoundCloud flat search
    # (module: ~1.2-1.8s, same rows), so under this 8s ceiling the Search tab's SoundCloud
    # lane would time out and read as a dead source. See crate_engine.YTDLP_SC.
    out = E._run_ytdlp(E.ytdlp_for(prefix) + [prefix + q, "--flat-playlist",
                                              "--print", E._SEARCH_FMT],
                       capture_output=True, text=True, timeout=timeout).stdout
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 3 or not parts[2].startswith("http"):
            continue
        rows.append({"title": parts[0], "uploader": parts[1], "url": parts[2],
                     "source": src, "duration": parts[3] if len(parts) > 3 else "",
                     "plays": E._num(parts[4]) if len(parts) > 4 else 0,
                     "likes": E._num(parts[5]) if len(parts) > 5 else 0, "query": q,
                     "thumb": E._thumb(parts[6]) if len(parts) > 6 else None})
    return rows


def _s_yt(q, n):
    def run():
        try:
            return _s_yt_direct(q, n)
        except Exception as e:
            E.tlog("search_yt_direct_fail", 0, err=str(e)[:120])
        with _S_PROC_SEM:
            return _s_flat("ytsearch%d:" % n, "youtube", q)
    return _s_cached(("yt", q.lower(), n), run)


def _s_sc(q, n):
    def run():
        with _S_PROC_SEM:
            return _s_flat("scsearch%d:" % n, "soundcloud", q)
    return _s_cached(("sc", q.lower(), n), run)


def _s_uploads(specs, deadline):
    """[(query, yt_n, sc_n)] -> (rows, answered). All lookups concurrent; rows keep query
    order (YouTube then SoundCloud per query) so per-platform rank means something."""
    ex = ThreadPoolExecutor(max_workers=max(1, 2 * len(specs)))
    try:
        futs = []
        for q, yn, sn in specs:
            if yn:
                futs.append(ex.submit(_s_yt, q, yn))
            if sn:
                futs.append(ex.submit(_s_sc, q, sn))
        _cf.wait(futs, timeout=max(0.3, min(SEARCH_STAGE1, deadline - time.time() - 1.0)))
        res = [_s_fut(f) for f in futs]
    finally:
        ex.shutdown(wait=False)
    rows, seen = [], set()
    for r in res:
        for x in r or []:
            if x["url"] not in seen:
                seen.add(x["url"])
                rows.append(x)
    return rows, any(r is not None for r in res)


def _s_sides(u):
    """The two halves of an upload title that could be artist and song: the dash split,
    else an "Artist: Title" colon split ("Gym Class Heroes: Stereo Hearts" on a label
    channel), else None."""
    if u["dash"]:
        return u["artist"], u["title"]
    parts = re.split(r"\s*:\s+", u["title"], maxsplit=1)
    if len(parts) == 2 and _s_named(parts[0]) and _s_named(parts[1]) and len(parts[0]) <= 40:
        return _s_tidy(parts[0]), _s_tidy(parts[1])
    return None


def _s_akey_in(ha, side):
    """Genius's artist key names this side: equal, the side starts with it, or the
    side's first 2+ words sit at the end of it ("Postmodern Jukebox European Tour Version"
    vs "Scott Bradlee's Postmodern Jukebox")."""
    k = "".join(_s_toks(side))
    if not ha or not k:
        return False
    if ha == _s_akey(side) or (len(ha) >= 4 and k.startswith(ha)):
        return True
    st = _s_toks(side)
    return any(len("".join(st[:j])) >= 8 and ha.endswith("".join(st[:j]))
               for j in range(2, len(st) + 1))


def _s_genius_names(rows, ups_by_url, deadline):
    """Rows built from an upload title alone ("i kissed a girl - katy perry sped up /
    nightcore") can have the sides the wrong way round. Ask Genius, once per row, for
    "<left> <right>": when its song has one side as the title AND the other as the
    artist, use that orientation and Genius's own spelling. Anything less leaves the row
    as the uploader wrote it. Never changes which upload is linked."""
    left = deadline - time.time() - 0.25
    todo = []
    for r in rows:
        u = ups_by_url.get(r["url"])
        sd = u and _s_sides(u)
        if not sd:
            continue
        upk = "".join(_s_toks(u["uploader"]))
        if u.get("oriented") or (u["dash"] and len(u["akey"]) >= 3 and u["akey"] in upk):
            continue                       # the cluster or the artist's own channel settled it
        todo.append((r, sd))
    todo = todo[:3]
    if left < 0.6 or not todo or not _s_genius_budget(len(todo)):
        return
    ex = ThreadPoolExecutor(max_workers=len(todo))
    try:
        futs = [(r, sd, ex.submit(_s_genius, "song", "%s %s" % sd, 3)) for r, sd in todo]
        _cf.wait([f for _, _, f in futs], timeout=min(1.6, left))
        for r, (a_side, t_side), f in futs:
            for h in (_s_fut(f) or [])[:3]:
                hc, ha = _s_core(h["title"]), _s_akey(h["artist"])
                if not hc or not ha or h["artist"].startswith("Genius "):
                    continue
                straight = _s_close(hc, _s_core(t_side)) and _s_akey_in(ha, a_side)
                flipped = _s_close(hc, _s_core(a_side)) and _s_akey_in(ha, t_side)
                if straight or flipped:
                    r["title"] = _s_field(_s_tidy(_S_FEAT.sub("", _S_BRACKETS.sub(" ", h["title"]))))
                    r["artist"] = _s_field(h["artist"])
                    r["why"] = r["why"].replace(" (no artist named, uploader shown)", "")
                    break
    finally:
        ex.shutdown(wait=False)


# A different PERFORMANCE, not an edit of the recording, so never offered as "the same
# song, other version".
_S_NOT_EDIT = {"cover", "acoustic", "live", "instrumental"}


def _s_pick(ups, used, want_version=False, artist=None, edits_only=False):
    """Representative upload. The artist's own channel first: offering the official
    destination where one exists is the "simple measure" in legal.md, and it is the
    real recording. Then the plain version (the song, not an edit of it), then the
    most-played. With want_version, the most-played labelled edit instead; edits_only
    leaves out covers and live takes."""
    pool = [u for u in ups if u["url"] not in used and bool(u["version"]) == want_version]
    if edits_only:
        pool = [u for u in pool
                if not (set((u["version"] or "").split(" + ")) & _S_NOT_EDIT)]
    if not pool:
        return None
    ak = _s_akey(artist or "")

    def official(u):
        return len(ak) >= 3 and ak in "".join(_s_toks(u["uploader"]))
    return max(pool, key=lambda u: (official(u), u["plays"] or 0, -u["rank"]))


def _s_grp_artist(grp):
    if grp.get("g"):
        return grp["g"]["artist"]
    dashed = [u["artist"] for u in grp["ups"] if u["dash"]]
    return dashed[0] if dashed else None


def _search_lyric(q, deadline):
    ptoks = _s_toks(q)
    phrase = " ".join(ptoks)
    if sum(len(t) for t in ptoks) < 3:
        return [], True               # "a" x 200, "?!": nothing to match on
    info = _s_informative(ptoks)
    one_word = len(set(ptoks)) < 2
    xq = _s_xkey(q)
    # strong needs a phrase specific enough that a hit on it means something
    strong_ok = not one_word and (len(set(ptoks)) >= 3 or len(phrase) >= 12)
    ex = ThreadPoolExecutor(max_workers=4)
    try:
        f_gl = ex.submit(_s_genius, "lyric", q, 20, True) if info else None
        f_gs = ex.submit(_s_genius, "song", q, 5)
        f_yt = ex.submit(_s_yt, q, 10)
        f_sc = ex.submit(_s_sc, q, 15)
        _cf.wait([f for f in (f_gl, f_gs, f_yt, f_sc) if f],
                 timeout=max(0.3, min(SEARCH_STAGE1, deadline - time.time() - 1.0)))
        gl, gs, yt, sc = (_s_fut(f) for f in (f_gl, f_gs, f_yt, f_sc))
    finally:
        ex.shutdown(wait=False)
    g_dead = gs is None and (gl is None or not info)
    # Without the upload lane nothing is playable, so "no rows" would be a lie about the
    # music rather than a statement about our sources. Stage 2 can still revive it.
    alive = yt is not None or sc is not None
    ups = _s_orient(_s_prep((yt or []) + (sc or []), ptoks, xq), ptoks)

    # Genius candidates. A lyric hit counts when the typed words are really in the
    # excerpt Genius matched on; also when Genius lists the song in its top 3 for the
    # words and the title IS (or sits inside) the words, because Genius's excerpt is
    # often fragmentary ("never gonna give, never gonna give (give you up)"). A song-search
    # hit counts only when its title is or sits inside the typed words.
    gc, seen = [], {}

    def gkey(h):
        if h["artist"].startswith("Genius ") or re.search(r"\btrack\s?list\b", h["title"], re.I):
            return None                    # translation pages and tracklists, not songs
        k = (_s_core(h["title"]), _s_akey(h["artist"]))
        return k if k[0] and k[1] else None

    def tmatch(core):
        teq = _s_close(core, phrase)
        return teq, (not teq) and (not one_word) and _s_title_in_phrase(core, ptoks)

    def texact(title):
        # word for word (see _s_toks exact=True): "to god" is not "Too Good"
        x = _s_core(title, True).replace(" ", "")
        return bool(x) and x == xq

    for i, h in enumerate(gl or []):
        k = gkey(h)
        if not k:
            continue
        hit = _s_phrase_hit(ptoks, h["highlight"], h.get("frags"))
        if k in seen:
            if hit == "exact" or (hit and not seen[k]["lyric"]):
                seen[k]["lyric"] = hit
            continue
        teq, tin = tmatch(k[0])
        if not hit and not ((teq or tin) and i < 3):
            continue
        seen[k] = dict(h, core=k[0], lyric=hit, lrank=i, srank=None, teq=teq, tin=tin,
                       texact=texact(h["title"]))
        gc.append(seen[k])
    for i, h in enumerate(gs or []):
        k = gkey(h)
        if not k:
            continue
        teq, tin = tmatch(k[0])
        if not (teq or tin):
            continue
        if k in seen:
            if seen[k]["srank"] is None:
                seen[k]["srank"] = i
            continue
        seen[k] = dict(h, core=k[0], lyric=None, lrank=None, srank=i, teq=teq, tin=tin,
                       texact=texact(h["title"]))
        gc.append(seen[k])

    groups = []
    # lyric hits in Genius's order (capped), then EVERY song-search title hit. Cutting the
    # combined list by position dropped Taylor Swift's "Shake It Off" (song search #1,
    # appended after 17 lyric hits) and let KIDZ BOP take the crown.
    for g in [x for x in gc if x["lrank"] is not None][:10] + \
            [x for x in gc if x["lrank"] is None]:
        m = [u for u in ups if _s_title_agree(g["core"], u) and _s_artist_agree(g["artist"], u)]
        groups.append({"g": g, "ups": m, "resolved": []})
    # Two Genius entries for one song ("Hide and Seek 2", "Hide & Seek (bootleg)") that
    # land on the same upload are one guess, not two.
    merged = []
    for grp in groups:
        urls = {u["url"] for u in grp["ups"]}
        host = next((o for o in merged if urls and _s_akey(o["g"]["artist"]) ==
                     _s_akey(grp["g"]["artist"]) and urls & {u["url"] for u in o["ups"]}), None)
        if host:
            hg, gg = host["g"], grp["g"]
            host["ups"] += [u for u in grp["ups"] if u not in host["ups"]]
            if gg["lyric"] == "exact" or (gg["lyric"] and not hg["lyric"]):
                hg["lyric"], hg["lrank"] = gg["lyric"], gg["lrank"]
            elif hg["lrank"] is None:
                hg["lrank"] = gg["lrank"]
            if gg["srank"] is not None and (hg["srank"] is None or gg["srank"] < hg["srank"]):
                hg["srank"] = gg["srank"]
            hg["teq"], hg["tin"] = hg["teq"] or gg["teq"], hg["tin"] or gg["tin"]
            hg["texact"] = hg["texact"] or gg["texact"]
        else:
            merged.append(grp)
    groups = merged
    claimed = {u["url"] for grp in groups for u in grp["ups"]}
    for u in ups:
        if u["url"] in claimed:
            continue
        host = next((o for o in groups if o["g"] is None and o["core"] == u["core"]
                     and o["akey"] == u["akey"]), None)
        if host:
            host["ups"].append(u)
        else:
            groups.append({"g": None, "ups": [u], "resolved": [], "core": u["core"],
                           "akey": u["akey"]})

    def pool(grp):
        return grp["ups"] or grp["resolved"]

    def maxplays(grp):
        return max([u["plays"] or 0 for u in pool(grp)] or [0])

    def score(grp):
        g, us = grp["g"], grp["ups"]
        s = 0.0
        if g:
            if g["lyric"] == "exact":
                s += 3.0 - 0.06 * g["lrank"]
            elif g["lyric"] == "close":
                s += 2.0 - 0.06 * g["lrank"]
            elif g["lrank"] is not None:
                s += 1.0 - 0.2 * g["lrank"]        # listed top 3 for the words, excerpt fragmentary
            if g["srank"] is not None:
                s += 1.0 - 0.15 * g["srank"]
            s += 2.5 if g["teq"] else (1.5 if g["tin"] else 0.0)
        elif any(u.get("title_is_phrase") for u in us):
            s += 2.0
        elif any(u.get("title_in_phrase") for u in us):
            s += 1.5
        elif any(u.get("phrase_in_title") for u in us):
            s += 1.0
        if us:
            s += max((1.5 if u["src"] == "youtube" else 1.0) *
                     (1.0 - float(u["rank"]) / u["n_src"]) for u in us)
            s += 0.4 * min(len(us) - 1, 4)         # several uploads name this song
            if len({u["src"] for u in us}) == 2:
                s += 0.5
        s += 2.0 * _s_logplays(maxplays(grp))
        if grp.get("echo"):
            s += 2.0
        if grp.get("shadow"):
            s -= 3.0
        return s

    # Stage 2: a Genius hit that no upload search surfaced still needs something the UI
    # can play. Only the ones that could make the six rows, at most 3, YouTube only (a
    # Genius song's own upload is on YouTube), one narrow "artist title" search each.
    prov = sorted(groups, key=score, reverse=True)[:SEARCH_MAX_ROWS]
    todo = [grp for grp in prov if grp["g"] and not grp["ups"]][:3]
    if todo and deadline - time.time() > 1.1:
        specs = {id(grp): "%s %s" % (grp["g"]["artist"],
                                     _s_tidy(_S_BRACKETS.sub(" ", grp["g"]["title"])))
                 for grp in todo}
        ex = ThreadPoolExecutor(max_workers=len(todo))
        try:
            futs = [(grp, ex.submit(_s_yt, specs[id(grp)], 5)) for grp in todo]
            _cf.wait([f for _, f in futs], timeout=max(0.3, deadline - time.time() - 0.6))
            for grp, f in futs:
                g = grp["g"]
                res = _s_fut(f)
                alive = alive or res is not None
                got = _s_prep(res)
                grp["resolved"] = [u for u in got if _s_title_agree(g["core"], u)
                                   and _s_artist_agree(g["artist"], u)]
        finally:
            ex.shutdown(wait=False)

    # Same title, different artist, 10x+ fewer plays than a song whose evidence is at
    # least as good: a cover or a lesser namesake. Never strong, ranked down, and the why
    # says so. KIDZ BOP "Shake It Off" (lyric on Genius, 53K plays) vs Taylor Swift
    # "Shake It Off" (title in the words, 3.7B views) is the case that made this.
    def tkey(grp):
        return "".join((grp["g"]["core"] if grp["g"] else grp["core"]).split())

    def akey(grp):
        return _s_akey(grp["g"]["artist"]) if grp["g"] else grp["akey"]

    def same_title(a, b):
        # "I Got My Mind Set On You" / "Got My Mind Set On You" are one title
        return _s_close(tkey(a), tkey(b), 0.88)

    def title_word(a, b):
        # what a why may call two titles that same_title() put together: "Mmm Whatcha
        # Say" and "Whatcha Say" are only similar (tester round 2, item 6)
        return "same" if tkey(a) == tkey(b) else "similar"

    def ev(grp):
        g, us = grp["g"], grp["ups"]
        if g:
            return 2 if (g["lyric"] == "exact" or g["teq"] or g["tin"]) else (1 if g["lyric"] else 0)
        if any(u.get("title_is_phrase") or u.get("title_in_phrase") for u in us):
            return 2
        if grp.get("echo"):
            return ev(grp["echo"])
        return 1 if any(u.get("phrase_in_title") for u in us) else 0

    # The reverse case: Genius has the words only under a cover or namesake ("Don't Stop
    # Believin'" by Glee Cast and Anthem Lights, no Journey page in its top 20), while the
    # same title by another artist is 10x+ more played right here (Journey, 389M). That
    # upload inherits the lyric for RANKING and its why says exactly that. It stays
    # "possible": Genius never showed the words on that artist's own page.
    for G in groups:
        if G["g"] or not tkey(G):
            continue
        gp = maxplays(G)
        for H in groups:
            if (H["g"] and H["g"]["lyric"] and same_title(H, G) and akey(H) != akey(G)
                    and gp >= 1e6 and gp >= 10 * max(maxplays(H), 1)):
                G["echo"] = H
                break

    for G in groups:
        for H in groups:
            if H is G or not tkey(G) or not same_title(H, G) or akey(H) == akey(G):
                continue
            hp = maxplays(H)
            if (hp >= 1e6 and hp >= 10 * max(maxplays(G), 1) and ev(H) >= max(1, ev(G))
                    and (not G.get("shadow") or hp > maxplays(G["shadow"]))):
                G["shadow"] = H
    for G in groups:
        if G.get("shadow"):
            G.pop("echo", None)            # outranked by the far more played song: no bonus

    # SEVERAL SONGS SHARE THIS TITLE (tester round 1: "all i want" crowned Kodaline strong
    # while Olivia Rodrigo's "All I Want", more played, sat below it as possible). When the
    # typed words ARE a song title, word for word, and two or more different artists have
    # a song by exactly that title, the words cannot say which one was meant. Nothing is
    # strong, those songs lead ordered by plays, and each why says so.
    # Tester round 2: (a) a far less played namesake ("shadow") still counts: the words
    # name it as much as the big one, so the big one is not strong either; it just keeps
    # its own "far more played" why and its place. (b) An upload names its artist with a
    # dash, OR from a YouTube "Artist - Topic" channel, OR from a channel this process
    # knows as an artist: Olivia Rodrigo's "All I Want" arrives as the title alone on
    # "Olivia Rodrigo - Topic". A labelled edit, cover or live take is a version of a
    # song, not a different song by that name, so it never counts.
    def named_up(u):
        return u["dash"] or u.get("topic") or (len(u["akey"]) >= 4 and u["akey"] in _S_KNOWN_ARTISTS)

    def title_exact_grp(grp):
        if grp["g"]:
            return grp["g"]["texact"]
        return any(u.get("title_exact") and named_up(u) and not u["version"]
                   for u in grp["ups"])
    amb_all = [G for G in groups if title_exact_grp(G)]
    ambiguous = len({akey(G) for G in amb_all if akey(G)}) >= 2
    amb_ids = {id(G) for G in amb_all if not G.get("shadow")} if ambiguous else set()
    ok = strong_ok and not ambiguous

    def shown_artist(grp):
        return grp["g"]["artist"] if grp["g"] else (_s_grp_artist(grp) or "another artist")

    def rival(grp, kind):
        """Another artist's song with the same (or a similar) title and the SAME evidence
        on Genius, so that evidence can't single this one out (tester round 2: Genius had
        the "I Will Always Love You" lyric under Whitney Houston AND Dolly Parton, and
        Whitney was strong on "lyric found on Genius")."""
        for H in groups:
            hg = H["g"]
            if (H is grp or not hg or not akey(H) or akey(H) == akey(grp)
                    or not same_title(H, grp)):
                continue
            if kind == "lyric" and hg["lyric"] == "exact":
                return H
            if kind == "title" and (hg["tin"] or hg["teq"]):
                return H
        return None

    def verdict(grp, pick=None):
        """-> (confidence, why). `pick` is the upload the row links: a why that talks
        about "this upload" is checked against that upload, not against any upload of the
        song (tester round 2: the official video was linked with "upload title contains
        your words", which only a SoundCloud upload's title did)."""
        g, ups_ = grp["g"], grp["ups"]
        srcs = {u["src"] for u in ups_}
        where = _s_srcs_txt(srcs)
        sh = grp.get("shadow")
        if id(grp) in amb_ids:
            found = _s_srcs_txt({u["src"] for u in pool(grp)})
            return "possible", ("several songs share this title, ranked by plays" +
                                (", found on %s" % found if found else ""))
        note = None
        if g and srcs and not sh and ok:
            if g["lyric"] == "exact":
                r = rival(grp, "lyric")
                if r is None:
                    return "strong", "lyric found on Genius, title and artist agree on %s" % where
                note = ("Genius has these words under a song with %s title by %s too"
                        % ("the same" if title_word(r, grp) == "same" else "a similar",
                           shown_artist(r)))
            elif g["texact"]:
                return "strong", ("your words are the song title on Genius, title and "
                                  "artist agree on %s" % where)
            elif g["tin"] and g["srank"] is not None and g["srank"] <= 1:
                r = rival(grp, "title")
                if r is None:
                    return "strong", ("your words include the song title on Genius, title "
                                      "and artist agree on %s" % where)
                note = ("Genius has a song with %s title by %s too"
                        % ("the same" if title_word(r, grp) == "same" else "a similar",
                           shown_artist(r)))
        tip = any(u.get("title_is_phrase") for u in ups_)
        tipx = any(u.get("title_exact") for u in ups_)
        yt = {u["akey"] for u in ups_ if u["src"] == "youtube" and u["dash"] and u["akey"]}
        sc = {u["akey"] for u in ups_ if u["src"] == "soundcloud" and u["dash"] and u["akey"]}
        if not g and tipx and yt & sc and not sh and ok:
            return "strong", ("your words are the song title, and YouTube and SoundCloud "
                              "uploads agree on the artist")
        why = base_why(grp, srcs, where, tip, tipx, pick)
        if note:
            why = "%s, %s" % (why, note)
        if sh:
            why = "%s a far more played song by %s, %s" % (
                "same title as" if title_word(grp, sh) == "same" else "similar title to",
                shown_artist(sh), why)
        return "possible", why

    def base_why(grp, srcs, where, tip, tipx, pick=None):
        g, ups_ = grp["g"], grp["ups"]
        if g and g["lyric"] and srcs:
            return ("lyric found on Genius, title and artist agree on %s" % where
                    if g["lyric"] == "exact" else
                    "close lyric match on Genius (not word for word), title and artist "
                    "agree on %s" % where)
        if g and g["lyric"]:
            return ("lyric found on Genius, linked to an upload with the same title and "
                    "artist" if g["lyric"] == "exact" else
                    "close lyric match on Genius (not word for word), linked by title and "
                    "artist")
        if g and (g["teq"] or g["tin"]):
            # say what matched: "mmm whatcha say" is close to "Whatcha Say", it is not it
            what = ("Genius has a song with your words as its title" if g["texact"] else
                    "your words are close to a song title on Genius" if g["teq"] else
                    "your words include a song title on Genius")
            return what + (", found on %s" % where if where else
                           ", linked to an upload with the same title and artist")
        anon = "" if any(u["dash"] for u in ups_) else " (no artist named, uploader shown)"
        if grp.get("echo"):
            return ("Genius has your words in a %s-title song by %s, and this one is far "
                    "more played" % (title_word(grp, grp["echo"]), shown_artist(grp["echo"])))
        if tip:
            return "your words %s this upload's title on %s%s" % (
                "are" if tipx else "are close to", where, anon)
        if any(u.get("title_in_phrase") for u in ups_):
            return "your words include this upload's title on %s%s" % (where, anon)
        hits = [u for u in ups_ if u.get("phrase_in_title")]
        if hits:
            if pick is not None and pick.get("phrase_in_title"):
                hit = pick["phrase_in_title"]
            elif pick is None:
                hit = "exact" if any(u["phrase_in_title"] == "exact" for u in hits) else "close"
            else:
                hit = None
            if hit == "exact":
                return "upload title contains your words" + anon
            if hit == "close":
                return "upload title is close to your words (not word for word)" + anon
            exact = [u for u in hits if u["phrase_in_title"] == "exact"]
            if exact:
                return ("another upload of this song, on %s, has your words in its title%s"
                        % (_s_srcs_txt({u["src"] for u in exact}), anon))
            return ("another upload of this song, on %s, has words close to yours in its "
                    "title%s" % (_s_srcs_txt({u["src"] for u in hits}), anon))
        return "came up on %s for your words, %s%s" % (
            where, "lyric check unavailable right now" if g_dead else "lyric not confirmed",
            anon)

    ordered = sorted(groups, key=lambda G: (id(G) in amb_ids,
                                            maxplays(G) if id(G) in amb_ids else 0,
                                            score(G)), reverse=True)
    rows, used, plain = [], set(), set()

    def emit(grp, u, conf):
        g = grp["g"]
        why = verdict(grp, u)[1]
        if grp.get("disp"):
            # a second row for the same song keeps the first row's names; only the
            # version and the link differ
            rows.append(_s_row(grp["disp"][0], grp["disp"][1], u, conf, why,
                               art=g.get("art") if g else None))
        elif g:
            rows.append(_s_row(_s_tidy(_S_FEAT.sub("", _S_BRACKETS.sub(" ", g["title"]))),
                               g["artist"], u, conf, why, art=g.get("art")))
        else:
            rows.append(_s_row(None, None, u, conf, why))
            plain.add(id(rows[-1]))
        grp["disp"] = (rows[-1]["title"], rows[-1]["artist"])
        used.add(u["url"])

    verdicts = {id(grp): verdict(grp) for grp in ordered}
    # pass 1: every strong guess, one row each
    for grp in ordered:
        conf = verdicts[id(grp)][0]
        if conf != "strong":
            continue
        a = _s_grp_artist(grp)
        u = _s_pick(grp["ups"], used, artist=a) or _s_pick(grp["ups"], used, True, artist=a)
        if u:
            emit(grp, u, conf)
    # the top strong song's most-played labelled edit, since this app is about versions
    if rows and ordered:
        top = next((grp for grp in ordered if verdicts[id(grp)][0] == "strong"), None)
        u = top and _s_pick(top["ups"], used, True, artist=_s_grp_artist(top),
                            edits_only=True)
        if u and len(rows) < SEARCH_MAX_ROWS:
            emit(top, u, verdicts[id(top)][0])
    # pass 2: possible guesses
    for grp in ordered:
        if len(rows) >= SEARCH_MAX_ROWS:
            break
        conf = verdicts[id(grp)][0]
        if conf == "strong":
            continue
        a = _s_grp_artist(grp)
        u = _s_pick(pool(grp), used, artist=a) or _s_pick(pool(grp), used, True, artist=a)
        if u:
            emit(grp, u, conf)
    # pass 3: fill with more versions of the guesses already shown
    for grp in ordered:
        if len(rows) >= SEARCH_MAX_ROWS:
            break
        u = _s_pick(pool(grp), used, True, artist=_s_grp_artist(grp), edits_only=True)
        if u:
            emit(grp, u, verdicts[id(grp)][0])
    rows = rows[:SEARCH_MAX_ROWS]
    # rows named from an upload title alone: let Genius settle which side is the artist
    _s_genius_names([r for r in rows if id(r) in plain], {u["url"]: u for u in ups}, deadline)
    return rows, alive


def _search_vibe(q, deadline):
    """Keyword search over upload titles. Edit uploads literally carry their vibe in the
    title ("slowed + reverb", "female vocal", "phonk"), so this is a real first version,
    but it only ever proves the words are in the title. Every row is "possible".

    The words are NFKC- and ASCII-folded first, the same fold auto mode routes on (tester
    round 2: "slowed reverb" typed in a styled or fullwidth alphabet was routed here and
    then matched no word, so the search returned nothing without asking any source)."""
    chunks = []
    for c in re.split(r"[,;/\n]+", unicodedata.normalize("NFKC", q or "")):
        words = [w for w in re.findall(r"[a-z0-9][a-z0-9'+-]*", E.fold_name(c).lower())
                 if w not in _S_VIBE_STOP]
        if words:
            chunks.append(words)
    words = list(dict.fromkeys(w for c in chunks for w in c))   # "shake off" once, not twice
    if not words:
        return [], True
    queries = [" ".join(words)]
    if len(chunks) >= 2:
        queries.append(" ".join(w for c in chunks[:-1] for w in c))
        if len(chunks) >= 3:
            queries.append(" ".join(chunks[-1] + chunks[0]))
    elif len(words) >= 3:
        queries.append(" ".join(words[:-1]))
    queries = list(dict.fromkeys(queries))[:3]
    found, answered = _s_uploads([(x, 8, 15) for x in queries], deadline)
    if not answered:
        return [], False
    ups = _s_orient(_s_prep(found))

    def hits(u):
        t = " %s " % E.fold_name(unicodedata.normalize("NFKC", u["raw"])).lower()
        t = re.sub(r"[^a-z0-9]+", " ", t)
        got = []
        for w in words:
            stem = w[:5] if len(w) > 5 else w
            if re.search(r"\b%s" % re.escape(stem), t):
                got.append(w)
        return got

    scored = []
    for u in ups:
        got = hits(u)
        if not got:
            continue
        s = 3.0 * len(got) / len(words) + 1.5 * _s_logplays(u["plays"]) \
            + 0.3 * (1.0 - float(u["rank"]) / u["n_src"])
        scored.append((s, got, u))
    scored.sort(key=lambda x: -x[0])
    rows, keys, per_up = [], set(), {}
    for s, got, u in scored:
        k = (u["core"], u["akey"])
        up = u["uploader"].lower()
        if k in keys or per_up.get(up, 0) >= 2:
            continue
        keys.add(k)
        per_up[up] = per_up.get(up, 0) + 1
        rows.append(_s_row(None, None, u, "possible",
                           "upload title has: %s%s" % (", ".join(got), "" if u["dash"]
                                                       else " (no artist named, uploader shown)")))
        if len(rows) >= SEARCH_MAX_ROWS:
            break
    _s_genius_names(rows, {u["url"]: u for u in ups}, deadline)
    return rows, True


def _s_handle(q):
    m = re.search(r"@([A-Za-z0-9_.]{2,30})", q)
    if m:
        return m.group(1).rstrip(".")
    for m in re.finditer(r"\b(?:by|from)\s+@?([A-Za-z0-9_.]{2,30})", q, re.I):
        h = m.group(1).rstrip(".")
        if h.lower() not in _S_HANDLE_STOP:
            return h
    return q if re.match(r"^[A-Za-z0-9_.]{2,30}$", q) else None


def _s_hkey(s):
    """Handle comparison key: styled unicode folded, lowercase, letters and digits only
    ("@fast.music_954" == "FastMusic954" == soundcloud.com/fastmusic954)."""
    return re.sub(r"[^a-z0-9]", "", E.fold_name(unicodedata.normalize("NFKC", s or "")).lower())


def _s_credits(handle, raw):
    """The upload title credits the handle itself: "@fastmusic954" written out, or "edit by
    / prod by / by fastmusic954". A bare word that happens to equal a short handle ("FAST"
    as the sped-up tag, for @fast) is not a credit."""
    h = re.escape(handle)
    return bool(re.search(r"(?<![\w.])@%s(?![\w])" % h, raw or "", re.I) or re.search(
        r"(?:\b(?:edit(?:ed)?|remix(?:ed)?|mashup|flip(?:ped)?|prod(?:uced)?\.?|made|mixed)"
        r"\s*(?:by|:)|\bby)\s+@?%s(?![\w])" % h, raw or "", re.I))


def _search_creator(q, deadline):
    q = unicodedata.normalize("NFKC", q or "")      # a handle typed in a styled alphabet
    handle = _s_handle(q)
    if not handle:
        return None, True
    rest = re.sub(r"@?(?<![\w.])" + re.escape(handle) + r"(?![\w])", " ", q, flags=re.I)
    rest = re.sub(r"\b(?:edits?|songs?|sounds?|audios?|remix(?:es)?|mashups?|uploads?|"
                  r"music|by|from)\b", " ", rest, flags=re.I)
    extra = [w for w in re.findall(r"[a-z0-9']+", rest.lower()) if w not in _S_VIBE_STOP]
    # the same queries the hunt's creator lane uses (verbatim handle first, then the
    # handle with the words, then the de-dotted handle); SoundCloud deep on the first,
    # where an editor's own catalogue lives
    qs = E.creator_queries(handle, None, " ".join(extra) or None)[:3] or [handle]
    found, answered = _s_uploads([(x, 6, 50 if i == 0 else 20) for i, x in enumerate(qs)],
                                 deadline)
    if not answered:
        return [], False
    ups = _s_orient(_s_prep(found))
    # EXACT HANDLE ONLY FOR STRONG (tester round 1: "@fast kodak black" gave 6/6 strong
    # from six different uploaders, FastMusic954 #2, Dineros Fast Funkz P3, Rawhh Fast
    # Music II ..., because "fast" sat inside every name). "By @handle" now means the
    # uploader's display name, SoundCloud permalink or YouTube channel handle IS the handle
    # once both are folded to letters and digits. A name that only CONTAINS it is a partial
    # match: possible at best, and the why says so.
    # THE HANDLE DECIDES WHEN IT IS KNOWN (tester round 2): a YouTube channel handle
    # (/@fastbeatz_official) or a SoundCloud permalink (soundcloud.com/fastbeatz2021) is the
    # account's real handle, so when one is known the display name ("FAST") can't make it
    # "@fast". The display name decides only when no handle is known (yt-dlp rows carry no
    # channel handle, and a "user-123456" permalink is SoundCloud's placeholder, not a name).
    hkey = _s_hkey(handle)
    etoks = _s_toks(" ".join(extra))
    scored = []
    for u in ups:
        handles = [u.get("chan") or ""]
        acct = ("the channel handle is @%s" % u["chan"]) if u.get("chan") else None
        if u["src"] == "soundcloud":
            perm = u["url"].split("/")[3]
            if not re.match(r"^user-?\d+(?:-\d+)?$", perm):
                handles.append(perm)
                acct = "the account is soundcloud.com/%s" % perm
        hkeys = {_s_hkey(n) for n in handles if n}
        dkeys = {_s_hkey(u["uploader"])} - {""}
        if hkeys:
            exact = hkey in hkeys
            name_only = not exact and hkey in dkeys   # display name matches, handle does not
        else:
            exact, name_only = hkey in dkeys, False
        partial = (not exact and not name_only and len(hkey) >= 3
                   and any(hkey in k for k in hkeys | dkeys))
        credit = _s_credits(handle, u["raw"])
        ehit = bool(etoks) and all(t in _s_toks(u["raw"]) for t in etoks)
        s = (3.0 * exact + 1.2 * (partial or name_only) + 1.5 * credit + 2.0 * ehit
             + 1.5 * _s_logplays(u["plays"]))
        scored.append((s, exact, partial, name_only, acct, credit, ehit, u))
    scored.sort(key=lambda x: -x[0])
    matched = [x for x in scored if x[1] or x[2] or x[3] or x[5]]
    pool = matched if len(matched) >= 3 else scored
    rows, keys = [], set()
    for s, exact, partial, name_only, acct, credit, ehit, u in pool:
        k = (u["core"], u["akey"])
        if k in keys:
            continue
        keys.add(k)
        where = "YouTube" if u["src"] == "youtube" else "SoundCloud"
        who = u["uploader"] or u["url"].split("/")[3]
        if exact:
            why = "uploaded by %s on %s" % (who, where)
        elif name_only:
            why = "uploaded by %s on %s, but %s, not @%s" % (who, where, acct, handle)
        elif partial:
            why = "uploaded by %s on %s, a partial match for @%s, not the same handle" % (
                who, where, handle)
        elif credit:
            why = "title credits @%s, on %s" % (handle, where)
        else:
            why = "came up for @%s on %s, uploader name differs" % (handle, where)
        conf = "possible"
        if ehit:
            why += ", and the title has your words"
            if exact:
                conf = "strong"
        rows.append(_s_row(None, None, u, conf, why))
        if len(rows) >= SEARCH_MAX_ROWS:
            break
    _s_genius_names(rows, {u["url"]: u for u in ups}, deadline)
    return rows, True


def _search_mode(q):
    """auto -> "creator" | "vibe" | "lyric". See the AUTO MODE note above the patterns."""
    if q.startswith("@") or re.search(r"(^|\s)@[A-Za-z0-9_.]{2,}", q):
        return "creator"
    m = _S_CREATOR_LEAD.match(q.strip())
    if (m and m.group(1).lower() not in _S_HANDLE_STOP
            and len((m.group(2) or "").split()) <= 4):
        return "creator"
    # NFKC first: "𝓈𝓁𝑜𝓌𝑒𝒹 𝓇𝑒𝓋𝑒𝓇𝒷" is "slowed reverb" to a person
    ql = E.fold_name(re.sub(r"[^\w\s,;/+|]", " ",
                            unicodedata.normalize("NFKC", q).replace("'", ""))).lower()
    toks = re.findall(r"[a-z0-9]+", ql)
    content = [t for t in toks if t not in _S_MODE_STOP]
    if not content:
        return "lyric"
    phrase_cov, phrases = set(), 0
    for mm in _S_VIBE_PRIMARY.finditer(ql):
        ws = re.findall(r"[a-z0-9]+", mm.group(0))
        phrase_cov.update(ws)
        # a vibe phrase counts as one strong word even when its words are only setting
        # words ("night drive", "slow jams", "rain sounds"); its weak words don't make it
        if len(ws) >= 2 or ws[0] not in _S_VIBE_WEAK:
            phrases += 1

    def is_strong(t):
        return (t in _S_VIBE_STRONG and t not in _S_VIBE_WEAK) and t not in phrase_cov

    def is_vibe(t):
        return t in _S_VIBE_ALL or t in phrase_cov or bool(_S_DECADE.match(t))
    strong = sum(1 for t in content if is_strong(t)) + phrases
    share = sum(1 for t in content if is_vibe(t)) / float(len(content))
    lyr = sum(1 for t in toks if t in _S_LYRIC_MARKS)
    chunks = [re.findall(r"[a-z0-9]+", c) for c in re.split(r"[,;/+|\n]+", ql)]
    chunks = [c for c in chunks if c]
    listy = len(chunks) >= 2 and all(len(c) <= 4 for c in chunks)
    if not strong:
        if lyr == 0 and share == 1.0 and (len(content) >= 3 or (listy and len(content) >= 2)
                                          or re.search(r"\b(?:music|songs|playlist)\b", ql)):
            return "vibe"                  # "late night drive", "beach, sunset", "study music"
        return "lyric"
    # 3/4 of the words (was 0.6: "party rock anthem" and "heavy metal lover" are songs)
    if lyr == 0 and (share >= 0.75 or (listy and share >= 0.5)):
        return "vibe"
    if lyr == 1 and share >= 0.75 and strong >= 2:
        return "vibe"
    return "lyric"


# A pasted clip link is not a search (tester round 1: a TikTok URL went to lyric mode and
# came back with non-music rows). Any q that is or contains a TikTok, Instagram, YouTube or
# SoundCloud link is refused with code "link" so the UI can send it to Home, where links
# are scanned. The UI already intercepts this; the server must not depend on that.
# Tester round 2: the check reads the text NFKC-folded (fullwidth letters and dots), with
# percent-encoding undone, and a bare "tiktok.com" counts. It is also BOUNDED: the old
# pattern "(?:[a-z0-9-]+\.)*" backtracked quadratically on a run of "-", and Python's re
# holds the GIL while it runs, so q="-"*60000 froze every thread in the process for 15s
# (tester: /health took 13.5s during it). Host labels are capped at 63 characters and 8
# levels, and only the first _S_LINK_SCAN characters are read (anything longer is refused
# as too long anyway).
_S_LINK_HOST = (r"(?:[a-z0-9-]{1,63}\.){0,8}(?:tiktok\.com|instagram\.com|instagr\.am|"
                r"youtube\.com|youtu\.be|youtube-nocookie\.com|soundcloud\.com|snd\.sc)")
_S_LINK = re.compile(r"https?://%s|(?<![\w.@-])%s(?![\w-])" % (_S_LINK_HOST, _S_LINK_HOST), re.I)
_S_LINK_SCAN = 2048


def _s_link_text(q):
    """The text the link check reads: NFKC (fullwidth "tiktok.com" -> "tiktok.com"), ideographic
    full stops as dots, percent-encoding undone (twice at most), format characters out."""
    s = unicodedata.normalize("NFKC", q[:_S_LINK_SCAN]).replace(u"\u3002", ".")
    for _ in range(2):
        if "%" not in s:
            break
        s = _unquote(s)
    return "".join(ch for ch in s if unicodedata.category(ch) not in ("Cc", "Cf", "Cs"))


def search_text(text, mode="auto"):
    """GET /search -> (http_code, body). See the contract in the section header."""
    t0 = time.time()
    q = re.sub(r"\s+", " ", text or "")
    q = "".join(ch for ch in q if unicodedata.category(ch) not in ("Cc", "Cf", "Cs")).strip()
    if not q:
        return 400, {"ok": False, "code": "empty",
                     "error": "Type a lyric, a vibe, or a creator's @handle."}
    if _S_LINK.search(_s_link_text(q)):
        return 400, {"ok": False, "code": "link",
                     "error": "That is a clip link. Paste it on Home to scan it."}
    # Everything below reads the NFKC form: a styled or fullwidth alphabet is the same
    # words to a person (a styled "slowed" is "slowed", a styled "@fast" is "@fast"). The reply
    # echoes what was typed.
    qn = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", q)).strip()
    if len(q) > SEARCH_MAX_Q or len(qn) > SEARCH_MAX_Q:
        return 400, {"ok": False, "code": "too_long",
                     "error": "That search is too long. Keep it to %d characters or fewer."
                              % SEARCH_MAX_Q}
    mode = (mode or "auto").strip().lower()
    if mode not in ("auto", "lyric", "vibe", "creator"):
        return 400, {"ok": False, "code": "mode",
                     "error": "Mode must be lyric, vibe, creator or auto."}
    resolved = _search_mode(qn) if mode == "auto" else mode
    key = (resolved, qn.lower())
    hit = _SEARCH_CACHE.get(key)
    if hit and time.time() - hit[0] < SEARCH_TTL:
        return 200, {"ok": True, "q": q, "mode": resolved, "results": hit[1],
                     "elapsed_ms": int((time.time() - t0) * 1000)}
    fn = {"lyric": _search_lyric, "vibe": _search_vibe, "creator": _search_creator}[resolved]
    try:
        rows, alive = fn(qn, t0 + SEARCH_DEADLINE)
    except Exception as e:
        return 502, {"ok": False, "code": "internal",
                     "error": _s_field("Search failed on our side. Try again. (%s)"
                                       % str(e)[:80])}
    if rows is None:
        return 400, {"ok": False, "code": "handle",
                     "error": "Add the creator's handle, like \"edits by @fastmusic954\"."}
    if not alive:
        return 502, {"ok": False, "code": "sources",
                     "error": "The search sources did not answer in time. "
                              "Try again in a moment."}
    rows = [r for r in rows if r.get("title")][:SEARCH_MAX_ROWS]   # never a row with no title
    if rows:
        if len(_SEARCH_CACHE) > 2000:
            _SEARCH_CACHE.clear()
        _SEARCH_CACHE[key] = (time.time(), rows)
    E.tlog("search", time.time() - t0, mode=resolved, n=len(rows))
    return 200, {"ok": True, "q": q, "mode": resolved, "results": rows,
                 "elapsed_ms": int((time.time() - t0) * 1000)}


def _probe_state(kit):
    """APPLYALL 2026-09-29. For ratelimit.probe_ok: None (no phone session), "open", "closed"."""
    s = P.session(kit, create=False)
    return None if s is None else ("closed" if s.closed else "open")


# ---------------------------------------------------------------- SCAN GATE + DRAIN (server-kit)
# ThreadingHTTPServer starts a thread per request with no cap, so a burst of scans made every
# scan slow at once. With ADDIFY_SCAN_SLOTS set, at most that many heavy halves run together.
# /edits/stream is the heavy half the app actually spends its time in, so it counts: a /base
# that parks a hunt hands its slot to that clip, and the clip's /edits/stream claims it
# (ADDIFY_EDITS_RESERVE_S, then the slot goes back). New scans wait up to
# ADDIFY_SCAN_QUEUE_WAIT_S in a queue of at most ADDIFY_SCAN_QUEUE_MAX; a hunt whose slot
# lapsed waits up to ADDIFY_EDITS_WAIT_S, ahead of new scans. Past that: the busy answer
# (_busy_result), never a thinner scan. A cache hit costs nothing. SIGTERM (systemd stop or
# restart) stops new scans and waits for running ones, then deletes their temp audio.
#
# A SLOT IS A TOKEN HELD BY A LIVE THREAD, NOT A COUNTER (SERVER-VERIFY-1 B1). The first gate
# counted busy up and down; one early return that skipped release() lost a slot for good
# (busy 1 with nothing running for 112 s, and every restart then waited out the full drain).
# Now busy is derived: the tokens held + the reservations. Each token names the thread doing
# the work (a hunt's token moves to its worker thread), and a token whose thread has ended
# is taken back on the next look (served["reaped"], tlog gate_reaped), so no path can wedge.
def _cpu_psi():
    """Linux CPU pressure, "some avg10" (percent of the last 10 s some task waited for a
    CPU). 0.0 where there is no /proc/pressure (the Mac, old kernels)."""
    try:
        with open("/proc/pressure/cpu") as f:
            for line in f:
                if line.startswith("some"):
                    return float(line.split("avg10=")[1].split()[0])
    except Exception:
        pass
    return 0.0


def _proc_facts(proc="/proc"):
    """CAPACITY 2026-10-08: this process's own load facts for /health (server only), so
    addify-health.sh can alert on them instead of someone finding them by hand: the FD leak
    (623 CLOSE-WAIT after 78 min, fixed in 7125e63) was found that way. Linux /proc only;
    a fact that cannot be read is None. Never names a peer, a path or a URL."""
    out = {"rss_mb": None, "fds": None, "close_wait": None,
           "threads": threading.active_count(), "cache": len(CACHE),
           "sessions": len(SESSIONS), "vid_cache": len(VID_CACHE),
           "sound_cache": len(SOUND_CACHE)}
    try:
        with open(proc + "/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    out["rss_mb"] = round(int(line.split()[1]) / 1024.0, 1)
                    break
    except Exception:
        pass
    socks = set()
    try:
        names = os.listdir(proc + "/self/fd")
        out["fds"] = len(names)
        for n in names:
            try:
                t = os.readlink(proc + "/self/fd/" + n)
            except OSError:
                continue
            if t.startswith("socket:["):
                socks.add(t[8:-1])
    except Exception:
        return out
    cw = 0
    for tab in (proc + "/net/tcp", proc + "/net/tcp6"):
        try:
            with open(tab) as f:
                next(f, None)
                for line in f:
                    p = line.split()
                    if len(p) > 9 and p[3] == "08" and p[9] in socks:   # 08 = CLOSE_WAIT
                        cw += 1
        except Exception:
            continue
    out["close_wait"] = cw
    return out


class _ScanGate(object):
    def __init__(self, slots):
        self.slots = slots
        self.cv = threading.Condition()
        self.holders = {}           # token -> [thread doing the work, path, clip key, since]
        self.reserved = {}          # clip key -> time the reservation lapses
        self.q = []                 # waiting tickets, (class, seq): hunts (0) before scans (1)
        self.seq = 0
        self.tok = 0
        self.draining = False
        self.served = {"admitted": 0, "claimed": 0, "refused": 0, "lapsed": 0, "reaped": 0,
                       "cpu_held": 0, "stuck": 0, "placed": 0}
        self.stuck = []             # [thread, freed at, path, key]: slots the watchdog took back
        self.places = {}            # FIX 4 round 2: clip key -> [its seq in line, kept until]

    def _place_get(self, key):
        p = self.places.get(key)
        if p is None:
            return None
        if p[1] < time.time():
            del self.places[key]
            return None
        return p[0]

    def _place_keep(self, key, seq=None):
        """Keep `key`'s place in line (QUEUE_PLACE_S): `seq` it held, or a new one at the back."""
        if QUEUE_PLACE_S <= 0 or not key:
            return
        now = time.time()
        if len(self.places) >= 256:
            for k in [k for k, v in self.places.items() if v[1] < now]:
                del self.places[k]
            if len(self.places) >= 512:
                return
        if seq is None:
            self.seq += 1
            seq = self.seq
        self.places[key] = [seq, now + QUEUE_PLACE_S]

    def place_info(self, key):
        """-> (scans before `key`'s kept place: holding a slot or ahead in line, True), or
        (None, False) when it keeps no place."""
        with self.cv:
            seq = self._place_get(key)
            if seq is None:
                return None, False
            return self.busy() + sum(1 for x in self.q if x < (1, seq)), True

    def busy(self):
        return len(self.holders) + len(self.reserved)

    def others(self, key):
        """CRATE_POSTED_HOLD3: how many other clips have a scan running or a hunt parked."""
        with self.cv:
            self._reap()
            return len(({h[2] for h in self.holders.values()} | set(self.reserved)) - {key})

    def _reap(self):
        now = time.time()
        for k, until in list(self.reserved.items()):
            if until < now:
                del self.reserved[k]
                self.served["lapsed"] += 1
                # a /base answered and parked a hunt, and no /edits came for it (2026-12-13:
                # these were the "scans with no request_done", silent until now)
                E.tlog("gate_lapsed", 0.0, url=k)
                self.cv.notify_all()
        for t, h in list(self.holders.items()):
            if not h[0].is_alive():
                del self.holders[t]
                self.served["reaped"] += 1
                E.tlog("gate_reaped", now - h[3], path=h[1], url=h[2])
                self.cv.notify_all()
            elif SLOT_MAX_S > 0 and now - h[3] > SLOT_MAX_S:
                # SLOT WATCHDOG (SERVER-VERIFY-2 S6). A hunt that hangs (a stuck socket, a
                # child that never returns) is alive, so the reaper above never frees it, and
                # its slot was gone for good. Past the ceiling the slot comes back; the thread
                # is logged and watched, and /health calls it hung if it is still alive one
                # more ceiling later (addify-health.sh then restarts the engine).
                del self.holders[t]
                self.served["stuck"] += 1
                self.stuck.append([h[0], now, h[1], h[2]])
                E.tlog("gate_stuck_freed", now - h[3], path=h[1], url=h[2], thread=h[0].name)
                self.cv.notify_all()
        if self.stuck:
            self.stuck = [x for x in self.stuck if x[0].is_alive()]

    def hung(self):
        """Threads the watchdog freed that are still alive a full SLOT_MAX_S later."""
        now = time.time()
        return sum(1 for x in self.stuck if now - x[1] > SLOT_MAX_S)

    def held_brief(self):
        """FIX 4 busy log: each held slot as [path, seconds held, background job?], oldest
        first, plus one ["reserved", s] per slot kept for a hunt. No URLs."""
        with self.cv:
            now = time.time()
            out = sorted(([h[1], round(now - h[3], 1), bool(h[4:5] and h[4])]
                          for h in self.holders.values()), key=lambda x: -x[1])
            out += [["reserved", round(max(0.0, u - now), 1)] for u in self.reserved.values()]
            return out[:8]

    def _new(self, path, key, batch=False):
        self.tok += 1
        self.holders[self.tok] = [threading.current_thread(), path, key, time.time(), bool(batch)]
        self.served["admitted"] += 1
        return self.tok

    def _room(self, noted, batch=False):
        b = self.busy()
        if b >= self.slots:
            return False
        if batch and self.slots > 1 and b + 1 >= self.slots:
            # FIX 4 (issue #11): a background job (prewarm, a test or benchmark script that
            # says so) never takes the last free slot, so one person's scan always has one.
            return False
        if b > 0 and ADMIT_CPU_PSI > 0 and _cpu_psi() >= ADMIT_CPU_PSI:
            if not noted[0]:
                noted[0] = True
                self.served["cpu_held"] += 1
            return False
        return True

    def acquire(self, hunt=False, path="", key="", batch=False):
        """-> (token, None) with a slot held by this thread, or (None, why). A `batch`
        request (a background job) queues behind every user scan and hunt, in its own class.
        FIX 4 round 2: a user scan the line turns away keeps its place (QUEUE_PLACE_S), and
        its next ask rejoins the line there, past the SCAN_QUEUE_MAX cap."""
        noted = [False]
        with self.cv:
            self._reap()
            if self.draining:
                self.served["refused"] += 1
                return None, "draining"
            placed = bool(QUEUE_PLACE_S > 0 and key and not hunt and not batch
                          and key != "listen")
            held = self._place_get(key) if placed else None
            if not self.q and self._room(noted, batch):
                if held is not None:
                    self.places.pop(key, None)
                return self._new(path, key, batch), None
            cls = 2 if batch else (0 if hunt else 1)
            if held is None and cls != 0 and sum(1 for c, _ in self.q if c == cls) >= SCAN_QUEUE_MAX:
                self.served["refused"] += 1
                if placed:
                    self._place_keep(key)
                    self.served["placed"] += 1
                return None, "queue_full"
            if held is None:
                self.seq += 1
                held = self.seq
            me = (cls, held)
            self.q.append(me)
            self.q.sort()
            deadline = time.time() + (EDITS_WAIT_S if hunt else SCAN_QUEUE_WAIT_S)
            try:
                while True:
                    self._reap()
                    if self.draining:
                        self.served["refused"] += 1
                        return None, "draining"
                    if self.q[0] == me and self._room(noted, batch):
                        self.q.pop(0)
                        self.cv.notify_all()
                        if placed:
                            self.places.pop(key, None)
                        return self._new(path, key, batch), None
                    left = deadline - time.time()
                    if left <= 0:
                        self.served["refused"] += 1
                        if placed:
                            self._place_keep(key, me[1])
                            self.served["placed"] += 1
                        return None, ("cpu" if noted[0] and self.busy() < self.slots
                                      else "queue_wait")
                    self.cv.wait(min(left, 1.0))
            finally:
                if me in self.q:
                    self.q.remove(me)
                    self.cv.notify_all()

    def try_acquire(self, path="", key="", headroom=1):
        """SPEED FIX 2's safety net: a token only when a slot is free RIGHT NOW with `headroom`
        more left over and nobody queued, else None. Never waits, never queues."""
        with self.cv:
            self._reap()
            if self.draining or self.q or self.busy() + 1 + max(0, headroom) > self.slots:
                return None
            if self.busy() > 0 and ADMIT_CPU_PSI > 0 and _cpu_psi() >= ADMIT_CPU_PSI:
                return None
            return self._new(path, key)

    def release(self, token):
        with self.cv:
            if self.holders.pop(token, None) is not None:
                self.cv.notify_all()

    def hand(self, token, thread):
        """The work behind `token` now runs on `thread` (a hunt's worker)."""
        with self.cv:
            h = self.holders.get(token)
            if h is not None:
                h[0] = thread

    def reserve(self, token, key):
        """The slot `token` holds now belongs to `key`'s coming /edits/stream. Never two
        slots for one clip: a second reservation for the same clip just frees this one."""
        with self.cv:
            self.holders.pop(token, None)
            self.reserved[key] = time.time() + EDITS_RESERVE_S
            self.cv.notify_all()

    def claim(self, key, path=""):
        """-> a token for the slot `key`'s /base kept, or None."""
        with self.cv:
            if self.reserved.pop(key, None) is None:
                return None
            self.served["claimed"] += 1
            self.served["admitted"] -= 1          # _new counts admissions; this is a claim
            return self._new(path, key)

    def drop(self, key):
        with self.cv:
            if self.reserved.pop(key, None) is not None:
                self.cv.notify_all()

    def snapshot(self):
        with self.cv:
            self._reap()
            now = time.time()
            return {"slots": self.slots, "busy": self.busy(), "running": len(self.holders),
                    "reserved": len(self.reserved), "queue": len(self.q),
                    "draining": self.draining, "served": dict(self.served),
                    "oldest_s": round(max([now - h[3] for h in self.holders.values()] or [0]), 1),
                    "slot_max_s": SLOT_MAX_S, "stuck_alive": len(self.stuck),
                    "hung": self.hung(),
                    "cpu_psi": _cpu_psi() if ADMIT_CPU_PSI > 0 else None}


GATE = (_ScanGate(SCAN_SLOTS if SCAN_SLOTS > 0 else 10 ** 6)
        if (SCAN_SLOTS > 0 or DRAIN_S > 0) else None)


class _Slot(object):
    """One held gate slot for a request. Released exactly once, whoever gets there first
    (the request thread, the hunt worker, or an early return), and hand() moves it to the
    thread that actually does the work so the reaper judges the right thread."""

    def __init__(self, token, on_release=None):
        self.token = token
        self.on_release = on_release
        self._lock = threading.Lock()
        self._done = False

    def hand(self, thread=None):
        GATE.hand(self.token, thread or threading.current_thread())

    def __call__(self):
        with self._lock:
            if self._done:
                return
            self._done = True
        GATE.release(self.token)
        if self.on_release is not None:
            try:
                self.on_release()
            except Exception:
                pass


# ONE SCAN PER CLIP AT A TIME (SERVER-VERIFY-1 S1). Nothing deduped in-flight scans, so three
# people on the same new clip ran three full scans: 30 Shazam probes for one clip, the song
# named at 8.7 / 56.3 / 60.0 s and three different crowns. Now a /base for a clip whose /base
# is already running waits for that one and gets its answer; a /base for a clip whose hunt is
# parked or running gets the /base answer that hunt came from; an /edits(/stream) for a clip
# whose hunt is running waits for it (its verified rows are passed on as they land). Joining
# costs no slot and no Shazam call. Only the gated (server) path uses this.
class _Flight(object):
    def __init__(self, kind, key):
        self.kind, self.key = kind, key
        self.ev = threading.Event()
        self.res = None
        self.base = None              # hunts: the /base answer this hunt came from
        self.cands = []
        self.joined = 0
        self.phone_named = False      # its answer was named by one user's phone (see below)


_FLIGHTS = {}
_FLIGHTS_LOCK = threading.Lock()
_PARKED_BASE = {}                     # clip key -> (time, the /base answer that parked a hunt)


def _flight_open(kind, key):
    """-> (flight, True) when this request owns the work, (running flight, False) to join."""
    with _FLIGHTS_LOCK:
        f = _FLIGHTS.get((kind, key))
        if f is not None:
            f.joined += 1
            return f, False
        f = _FLIGHTS[(kind, key)] = _Flight(kind, key)
        return f, True


def _flight_close(f, res=None):
    with _FLIGHTS_LOCK:
        if res is not None and f.res is None:
            f.res = res
        if _FLIGHTS.get((f.kind, f.key)) is f:
            del _FLIGHTS[(f.kind, f.key)]
        first = not f.ev.is_set()
    f.ev.set()
    if first and f.joined:
        E.tlog("flight_joined", 0.0, kind=f.kind, url=f.key, joined=f.joined,
               result=(f.res or {}).get("result"))


def _phone_named(res):
    return bool(isinstance(res, dict) and res.get("_phone_named"))


# PHONE JOIN 2026-10-01 (Roham: "every time I go for a scan it says Addify is busy"): the app can
# send the same scan twice (share sheet + page, a retry), and the phone-named lock answered the
# owner's own second request "busy". With CRATE_PHONE_JOIN on (default), a second request for a
# clip whose scan is running joins it like any other scan. Off restores the old lock.
PHONE_JOIN = os.environ.get("CRATE_PHONE_JOIN", "1") not in ("0", "false", "no")


# A PHONE-NAMED ANSWER STAYS WITH ITS OWN SCAN (0d57a5e's _phone_unconfirmed, carried into the
# gated path). Its title, artist, link and artwork came from one user's phone, which is client
# input, so it never enters a shared cache; a join is a share too. Another user on the same
# clip gets "busy, try again" while that scan runs, and a scan of their own after it.
def _flight_wait(f, timeout, key):
    f.ev.wait(timeout)
    if f.res is None:
        return _busy_result(key, "joined")
    if (f.phone_named or _phone_named(f.res)) and not PHONE_JOIN:
        return _busy_result(key, "phone_scan")
    out = dict(f.res)
    out["joined"] = True
    return out


HUNT_JOIN_WAIT_S = 280.0               # a joined stream gives up just before SSE_MAX (300 s)


def _join_job(f, key):
    """The stream job for a request that joins a running hunt: pass on its verified rows as
    they land, then its final answer."""
    def job(on_cand):
        sent, t0 = 0, time.time()
        while not f.ev.wait(0.5):
            while sent < len(f.cands):
                on_cand(f.cands[sent])
                sent += 1
            if time.time() - t0 > HUNT_JOIN_WAIT_S:
                return _busy_result(key, "joined")
        while sent < len(f.cands):
            on_cand(f.cands[sent])
            sent += 1
        return _flight_wait(f, 0, key)
    return job


def _parked_base(key):
    pb = _PARKED_BASE.get(key)
    if pb is None:
        return None
    if time.time() - pb[0] > EDITS_RESERVE_S or key not in SESSIONS:
        _PARKED_BASE.pop(key, None)
        return None
    if (pb[1] or {}).get("result") != "found":
        # SPEED FIX 1 (Konnor item 4, measured in the lab 2026-10-07): a /base that answered
        # no_match while parking a hunt (a caption seed, no song) was handed to every rescan of
        # the clip for EDITS_RESERVE_S as a "joined" answer - a remembered failure. The page
        # never runs that hunt, so a rescan starts fresh (_base_owner drops the old slot).
        return None
    return pb[1]


def _phone_mark(res, ph, key):
    """The Mac path's marking (do_GET, 0d57a5e) for the gated path: when this scan's phone
    named the song, the answer and its parked session carry _phone_named, so no cache and no
    joiner ever gets them. Returns what the owner itself is sent (with the phone's numbers)."""
    if ph is None or not isinstance(res, dict):
        return res
    if (ph.n.get("matched") or 0) > 0:
        res["_phone_named"] = True
        _sess = SESSIONS.get(key)
        if _sess and isinstance(_sess.get("res"), dict):
            _sess["res"]["_phone_named"] = True
    return dict(res, phone=ph.report())


def _prog_cand(key, row):
    p = _PROG.get(key)
    if p is None or not isinstance(row, dict):
        return
    cs = p.setdefault("cands", [])
    if len(cs) < 12 and not any(c.get("url") == row.get("url") for c in cs):
        cs.append(row)


def _hunt_starved(hunt, base=None):
    """(starved, why, facts) for one scan, judged ONLY on its own tallies (E.ScanTally):
    `hunt` from its edit hunt, `base` from the /base half that parked it (None for a hunt
    that had to redo the naming). SERVER-VERIFY-2 B1 replaced the box-wide count.

    Thresholds, from SERVER-VERIFY-2's rows (1 vCPU box, the only measurements there are):
    right crowns survived 10 of 19 (kelthraxx alone), 11 of 15 (#26 alone) and 25 of 36
    (kelthraxx, 3 at once) killed, and the one wrong crown (mason, 3 at once) had only 5 of
    22 killed. So a kill count cannot tell a wrong crown from a right one; the kill guard is a
    backstop for a hunt that compared almost nothing (>= STARVE_MIN_KILLS and >= STARVE_FRAC
    of its downloads killed), and the wrong crown is caught by the evidence it lost."""
    h = hunt.snapshot() if hunt is not None else {"dl": 0, "killed": 0, "ev_lost": 0, "ev_why": []}
    b = base.snapshot() if base is not None else {"dl": 0, "killed": 0, "ev_lost": 0, "ev_why": []}
    n, k = h["dl"] + b["dl"], h["killed"] + b["killed"]
    ev = h["ev_lost"] + b["ev_lost"]
    facts = {"downloads": n, "killed": k, "evidence_lost": ev,
             "evidence": (b["ev_why"] + h["ev_why"])[:6]}
    if STARVE_MIN_KILLS > 0 and n > 0 and k >= STARVE_MIN_KILLS and k >= STARVE_FRAC * n:
        return True, "%d of %d downloads killed" % (k, n), facts
    if STARVE_EVIDENCE > 0 and ev >= STARVE_EVIDENCE:
        return True, "evidence lost: %s" % "; ".join(facts["evidence"][:2]), facts
    return False, None, facts


def _unstore(key, res, sid=None):
    """Take a finished answer back out of every cache (a starved hunt is not an answer)."""
    CACHE.pop(key, None)
    _FAIL_AT.pop(key, None)
    _disk_put("url", key, None)
    _vk = (res or {}).get("vkey")                  # SPEED FIX 1: and out of the video store
    _ve = VID_CACHE.get(_vk) if _vk else None
    # ONE REEL, ONE BEST ANSWER: only the row this answer wrote; a stored answer from an
    # earlier scan (or the one _hold_best served) is not this hunt's to take back
    if _ve is not None and not (PROVEN_ON and ((res or {}).get("held")
                                               or not _same_answer(_ve.get("res"), res))):
        _vid_drop(_vk, "unstore")
    if _vk and not (res or {}).get("held"):
        _name_drop(_vk, "unstore")               # CACHE 1217: a starved hunt keeps no name row
    if isinstance(res, dict):
        res["vid_ok"] = False
        res["uncached"] = True     # SAME PHONE, SAME ANSWER: the phone keeps no soft copy either
    ex = ((res or {}).get("exact") or {}).get("url")
    for s_, v in list(SOUND_CACHE.items()):
        if s_ == sid or (v.get("base_song") == (res or {}).get("base_song")
                         and ((v.get("exact") or {}).get("url") == ex)):
            SOUND_CACHE.pop(s_, None)
            _disk_put("sound", s_, None)


def _sweep_tmp():
    """After a drain: the parked hunts' audio, then (ADDIFY_TMP_SWEEP) everything left in
    this engine's own TMPDIR. systemd's ExecStopPost sweeps again once the children are gone."""
    E.READ_DIR_HOLD = False         # the process ends right after this, so no read would come back for its folder
    for k, ctx in list(SESSIONS.items()):
        SESSIONS.pop(k, None)
        _cleanup((ctx.get("src") or {}).get("tmp"))
    d = tempfile.gettempdir()
    if TMP_SWEEP and d not in ("/tmp", "/var/tmp") and os.path.isdir(d):
        for name in os.listdir(d):
            pth = os.path.join(d, name)
            if os.path.isdir(pth):
                _cleanup(pth)
            else:
                try:
                    os.remove(pth)
                except OSError:
                    pass


def _on_sigterm(signum, frame):
    if GATE is None or GATE.draining:
        return
    with GATE.cv:
        GATE.draining = True
        GATE.cv.notify_all()
    E.tlog("drain_start", 0.0, busy=GATE.busy(), reserved=len(GATE.reserved))

    def _drain():
        t0 = time.time()
        while time.time() - t0 < DRAIN_S:
            with GATE.cv:
                GATE._reap()
                if GATE.busy() <= 0:
                    break
            time.sleep(0.5)
        E.tlog("drain_end", time.time() - t0, busy=GATE.busy())
        try:
            _sweep_tmp()
        finally:
            try:
                import sys as _sys
                _sys.stdout.flush()
            except Exception:
                pass
            os._exit(0)
    threading.Thread(target=_drain, name="drain", daemon=True).start()


class _HeadSink(object):
    """wfile for a HEAD request: the status line and headers pass through, and once the headers
    are flushed (H.end_headers sets drop) every body byte is discarded."""

    def __init__(self, real):
        self.real = real
        self.drop = False

    def write(self, b):
        if self.drop:
            return len(b)
        return self.real.write(b)

    def flush(self):
        return self.real.flush()

    def __getattr__(self, name):
        return getattr(self.real, name)


class H(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        self._sent_obj = obj if isinstance(obj, dict) else None   # ZERO ERRORS: what the limiter settles on
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        if isinstance(obj, dict) and obj.get("result") == "rate_limited" and obj.get("busy"):
            # FIX 4: a busy answer that comes back through here (a Shazam busy from /base or
            # /listen) carries the same Retry-After as a gate refusal (_send_busy)
            self.send_header("Retry-After", str(int(obj.get("retry_after") or BUSY_RETRY_S)))
            self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b)))
        try:
            self.end_headers()
            self.wfile.write(b)
        except (BrokenPipeError, ConnectionResetError):
            # CLIENT GONE (2026-12-13): 63 BrokenPipe tracebacks in a week, every one a write to a
            # page that had already left (/probes/next long-polls, /base after the page's 30 s
            # bound, busy replies). One tlog row instead; the caller carries on as before.
            E.tlog("client_gone", 0.0, path=urlparse(self.path or "").path[:40], code=code)

    def _owner_activate(self, code):
        """OWNER LOCK (owners.py): an owner typed their code into Search. A right code sets the
        addify_o cookie on this phone's web view and says so in the search box's own words; a
        wrong one says only that it is not a code. The code itself is never logged."""
        who = OWN.name_of(code)
        E.tlog("owner_activate", 0.0, ok=bool(who), **({"owner": who} if who else {}))
        if not who:
            return self._send(200, {"ok": False, "error": "That code doesn't work."})
        b = json.dumps({"ok": False, "owner": True, "error":
                        "Owner mode is on for this phone. Your check marks now save answers "
                        "for good."}).encode()
        xfp = (self.headers.get("X-Forwarded-Proto") or "").strip().lower()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Set-Cookie", OWN.set_cookie(code, secure=(xfp == "https")))
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def parse_request(self):
        """STATS 1217: every request, before any route. A request with a valid owner cookie writes
        an owner_seen row (owners.seen, at most one per owner and network every 5 min) so
        addify.app/stats can leave the owners' phones out and count every other phone."""
        ok = super().parse_request()
        if ok:
            OWN.seen(self, E.tlog)
        return ok

    # APPLYALL 2026-09-29: the limiter's answers (only reached with ADDIFY_RATE_LIMIT on)
    def _send_ra(self, code, obj, retry_after):
        """A limiter answer: JSON with Retry-After, never cached by anything in between."""
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Retry-After", str(int(retry_after)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _limited(self, path, key, refusal):
        """A scan the limiter refused. HTTP 200 in-band like every scan answer, so the page
        renders it as rate_limited; /edits/stream gets it as one `done` event."""
        body = RL.limited_body(key, refusal)
        if path == "/edits/stream":
            try:
                self.wfile.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream; charset=utf-8\r\n"
                    b"Cache-Control: no-store\r\nConnection: close\r\n"
                    b"Access-Control-Allow-Origin: *\r\n"
                    + ("Retry-After: %d\r\n\r\nretry: 3600000\n\n" % body["retry_after"]).encode()
                    + ("event: done\ndata: %s\n\n" % json.dumps(body)).encode())
            except Exception:
                pass
            self.close_connection = True
            return
        return self._send_ra(200, body, body["retry_after"])

    # ---- Server-Sent Events -------------------------------------------------------
    # WHY SSE AND NOT POLLING: this is a ThreadingHTTPServer, so a long-lived response
    # already gets its own thread and costs no new dependency, no new state to expire,
    # and no client timer. The alternative (stash partials in SESSION, poll /progress)
    # needs a second lifetime to manage on a dict that already loses everything on the
    # restart that every .py edit causes - more moving parts for a worse failure mode.
    #
    # Framing: send_response() would emit HTTP/1.0 (the class default) and this server's
    # other endpoints all rely on that plus Content-Length, so rather than change
    # protocol_version globally - which would put every other response one missing
    # Content-Length away from a hung browser - the stream writes its own status line.
    # HTTP/1.1 + "Connection: close" + no Content-Length is the unambiguous "body ends
    # when the socket does" framing, and it is what EventSource wants.
    SSE_PING = 5.0        # a comment line often enough that nothing calls the socket dead
    SSE_MAX = 300.0       # hard ceiling; the slowest measured hunt is well under a minute

    def _sse(self, link, tk=None, release=None, job=None):
        q = queue.Queue()
        # server-kit (`release`: the gate slot, `job`: the gated hunt or a join of one).
        # Unset (the Mac): exactly the old stream.
        gated = release is not None or job is not None
        _sid = getattr(self, "_scan_id", None)   # NAMING.md: ADDIFY_SCAN_RESULT_S
        _pn = getattr(self, "_push_id", None)    # PUSH: this hunt's notification slot, or None

        def worker():
            if release is not None and hasattr(release, "hand"):
                release.hand()           # server-kit: this thread now holds the slot, not the request's
            _r = None
            try:
                _r = (job or (lambda oc: _edits_job(link, oc)))(
                    lambda row: q.put(("cand", row)))
                if job is None:
                    _clip_ledger(link, _r)        # CRATE_CLIP_LEDGER; a gated job writes its own
                _scan_result_put(link.split("?")[0], _sid, _r)   # before done: a fallback racing it finds it
                q.put(("done", _r))
            except Exception as e:
                _r = _err_res(e)
                q.put(("fail", _r))
            finally:
                if _pn:
                    try:
                        # PUSH: the hunt ended (any outcome). One notification if the user left
                        # and armed it, sent on its own thread; the slot keeps the answer for the tap.
                        PUSH.finished(_pn, _r)
                    except Exception:
                        pass
                try:
                    # APPLYALL 2026-09-29: the in-flight slot frees when the WORK ends
                    RL.settle(tk, _r)
                finally:
                    # server-kit: the hunt holds its gate slot until the WORK ends, even when
                    # the page stopped listening (the job still finishes and caches).
                    if release is not None:
                        release()

        if gated:
            # server-kit: START THE WORK BEFORE TOUCHING THE CLIENT (SERVER-VERIFY-1 B1). The
            # stream used to write its headers first and return on a dead socket before the
            # worker (whose finally frees the slot) ever started, so a client that left while
            # queued leaked its slot forever. Now the worker owns the slot from here on; if
            # the client is gone the hunt still finishes and caches, as a mid-stream
            # disconnect always did, and the page's /edits fallback joins it.
            try:
                # NAMING.md: the worker runs in THIS request's context, so a phone bound to a
                # hunt (CRATE_PHONE_HUNT) answers the probes it makes (a new thread starts with
                # an empty context and would read FS.PHONE as unset)
                import contextvars as _cv
                threading.Thread(target=_cv.copy_context().run, args=(worker,),
                                 daemon=True).start()
            except Exception:
                if release is not None:
                    release()
                return
        try:
            self.wfile.write(
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: text/event-stream; charset=utf-8\r\n"
                b"Cache-Control: no-store, no-cache, must-revalidate, max-age=0\r\n"
                b"Connection: close\r\n"
                b"X-Accel-Buffering: no\r\n"
                b"Access-Control-Allow-Origin: *\r\n"
                b"Access-Control-Allow-Private-Network: true\r\n"
                b"\r\n"
                # NEVER auto-reconnect. EventSource retries on its own when a stream
                # ends, and a silent retry here would re-run a 20-40s hunt because a
                # socket blipped. The client closes the stream on done/fail; this is
                # only the belt to that braces.
                b"retry: 3600000\n\n")
        except Exception:
            RL.settle(tk, None)          # APPLYALL 2026-09-29: no worker, free its slot
            return
        self.close_connection = True
        if not gated:
            threading.Thread(target=worker, daemon=True).start()
        t0, n = time.time(), 0
        while True:
            try:
                ev, data = q.get(timeout=self.SSE_PING)
            except queue.Empty:
                if time.time() - t0 > self.SSE_MAX:
                    ev, data = "fail", {"result": "error", "error": "stream timed out"}
                else:
                    try:
                        self.wfile.write(b": ping\n\n")
                    except Exception:
                        return
                    continue
            if ev == "cand":
                n += 1
                # `n` is a REAL milestone count - one verified candidate each - so the
                # page can move its bar on evidence instead of on a timer.
                body = {"cand": data, "n": n}
            else:
                body = data
            try:
                self.wfile.write(
                    ("event: %s\ndata: %s\n\n" % (ev, json.dumps(body))).encode())
            except Exception:
                # The page navigated away or reloaded. Let the worker finish anyway: it
                # writes CACHE[url] on completion, so the reload (or the /edits
                # fallback) gets the finished answer for free instead of re-hunting.
                return
            if ev in ("done", "fail"):
                return

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.end_headers()

    # APP REVIEW 1.5 (rejection 2026-10-30, "Support URL ... not functional"): BaseHTTP answered
    # HEAD with 501 Not Implemented, and link checkers send HEAD. HEAD is now GET without the body,
    # for the pages only. Any other path gets 405 + Allow, so a HEAD can never start a scan.
    HEAD_OK = ("/", "/index.html", "/crate.html", "/share", "/health", "/manifest.webmanifest",
               "/icon.svg", "/privacy", "/privacy.html", "/support", "/support.html", "/terms",
               "/terms.html")

    def do_HEAD(self):
        if urlparse(self.path).path not in self.HEAD_OK:
            self.send_response(405)
            self.send_header("Allow", "GET, POST, OPTIONS")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        real = self.wfile
        self.wfile = _HeadSink(real)
        try:
            self.do_GET()
        finally:
            self.wfile = real

    def end_headers(self):
        super().end_headers()
        if isinstance(self.wfile, _HeadSink):
            self.wfile.drop = True        # the body that follows a HEAD's headers is thrown away

    def _send_page(self):
        try:
            with open(PAGE, "rb") as f:
                b = f.read()
        except FileNotFoundError:
            return self._send(404, {"error": "crate.html not next to server.py"})
        # STAMP THE PAGE WITH ITS OWN BUILD. no-store below stops an ordinary browser from
        # caching this file, but it does nothing for an installed home-screen web app,
        # which keeps the shell it was installed with. Konnor's "it stops at 33% again"
        # was a fixed bug still running on his phone. The page compares this stamp to
        # /health's `build` before every scan and reloads itself when they differ, so a
        # stale shell can never run a scan on old code.
        if ELECTRIC.on(OWN.who(self) if ELECTRIC.MODE == "owners" else None):   # ELECTRIC 1230: the page in the new icon's purples, off byte for byte
            b = ELECTRIC.dress(b)
        # TRIAL FIRST 1229: a phone the switch is on for knows it from its first line, so a brand new one can wait for /onb/flags
        # before its first scan. Off: nothing is added.
        b = b.replace(b"<script>", ('<script>window.ADDIFY_BUILD="%s";%s</script><script>'
                                    % (_page_build(), "window.ADDIFY_TF=1;" if ONBF.trial_first(OWN.who(self), self.headers.get("User-Agent")) else "")).encode(), 1)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if ELECTRIC.MODE == "owners":
            self.send_header("Vary", "Cookie")
        self.send_header("Access-Control-Allow-Origin", "*")
        # NEVER let a browser cache the app. The whole UI is this one file, it changes
        # constantly during development, and a stale copy is indistinguishable from a
        # broken engine from the user's side - a fixed bug appears unfixed because the
        # old JS is still running. An ordinary reload must always fetch current code.
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _send_review(self):
        """The review page: every scanned clip, the engine's answer, and a text box per
        clip. Exists because feedback used to arrive as screenshots of the results table
        pasted into chat, which loses the link, the timestamp and half the context.
        Every note lands in eval/inbox.jsonl tied to the clip's URL, so a complaint and
        the exact run it complains about can never be separated again.

        Feed and notes are injected server-side into the static page - one request, no
        API surface for the page to version-skew against."""
        base = os.path.dirname(os.path.abspath(__file__))
        try:
            html = open(os.path.join(base, "review.html"), encoding="utf-8").read()
        except FileNotFoundError:
            return self._send(404, {"error": "review.html not next to server.py"})
        try:
            feed = open(os.path.join(base, "eval", "review_feed.json"),
                        encoding="utf-8").read()
        except FileNotFoundError:
            feed = '{"rows":[]}'
        notes = []
        try:
            with open(os.path.join(base, "eval", "inbox.jsonl"), encoding="utf-8") as f:
                notes = [json.loads(l) for l in f if l.strip()]
        except FileNotFoundError:
            pass
        html = html.replace("/*__DATA__*/{rows:[]}", feed, 1)
        html = html.replace("/*__NOTES__*/[]", json.dumps(notes), 1)
        b = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")   # same rule as the app page
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _send_static_page(self, name):
        """One of STATIC_PAGES, by name. The name is matched against that fixed tuple
        before it ever touches a path, so this branch cannot be steered at anything
        else under engine/ (feedback.jsonl sits one directory up from these files).
        no-store like the app page: the policy text has to be current the moment it is
        edited, and a home-screen web app would otherwise keep an old copy."""
        if name not in STATIC_PAGES:
            return self._send(404, {"error": "not found"})
        try:
            with open(os.path.join(PAGES, name + ".html"), "rb") as f:
                b = f.read()
        except FileNotFoundError:
            return self._send(404, {"error": "pages/%s.html not next to server.py" % name})
        return self._send_raw(b, "text/html; charset=utf-8")

    def _send_raw(self, body, ctype):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _probes_next(self, u):
        """GET /probes/next - the phone's long-poll for its next Shazam probe. The body is
        raw 16 kHz mono s16le PCM (phone_probes.http_next); 204 = nothing yet, ask again;
        410 = this scan is over; 404 = the feature is off."""
        code, hdrs, body = P.http_next(parse_qs(u.query))
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Expose-Headers", "X-Probe-Id, X-Probe-Sr, X-Probe-Secs")
            self.send_header("Cache-Control", "no-store")
            for k, v in hdrs:
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)
        except Exception:
            pass                        # the page went away; the probe falls back on its own

    def do_GET(self):
        u = urlparse(self.path)
        _ra = RL.over_any(self)        # APPLYALL 2026-09-29: 0 unless enforce and over
        if _ra:
            return self._send_ra(429, RL.limited_body("", {"limit": "any", "retry_after": _ra}),
                                 _ra)
        # serve the app itself, so page + engine share one origin (no CORS/PNA)
        # /share is the landing point for EVERY share path - the Android Web Share
        # Target, an iOS Shortcut, or a native Share Extension all just need somewhere to
        # hand a url to. Same page; the client reads ?url=/?text= and scans immediately.
        if u.path in ("/", "/index.html", "/crate.html", "/share"):
            return self._send_page()
        if u.path == "/manifest.webmanifest":
            return self._send_raw(json.dumps({
                "name": "Addify", "short_name": "Addify",
                "description": "Find the exact song. Save it.",
                "start_url": "/", "scope": "/", "display": "standalone",
                "background_color": "#1B1140", "theme_color": "#150E33",
                "icons": [{"src": "/icon.svg", "sizes": "any",
                           "type": "image/svg+xml", "purpose": "any maskable"}],
                # Android/Chrome: puts Addify IN the system share sheet. iOS Safari does
                # not implement this yet, which is why the Shortcut and the native Share
                # Extension exist - see SHARE-SHEET.md.
                "share_target": {"action": "/share", "method": "GET",
                                 "params": {"title": "title", "text": "text", "url": "url"}},
            }), "application/manifest+json")
        # iOS Safari ignores an SVG apple-touch-icon and falls back to a screenshot of the
        # page, so Add to Home Screen got a thumbnail of the UI instead of the icon. A real
        # 180px PNG (rendered from the same waveGlyph path as the app icon) fixes that.
        if u.path == "/apple-touch-icon.png":
            try:
                with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "apple-touch-icon.png"), "rb") as fh:
                    data = fh.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
                self.wfile.write(data)
            except OSError:
                self.send_response(404); self.end_headers()
            return
        if u.path == "/icon.svg":
            if ELECTRIC.MODE in ("1", "all") and ELECTRIC.ICON_SVG:      # ELECTRIC 1230: the browser tab's and the installed web app's icon
                return self._send_raw(ELECTRIC.ICON_SVG, "image/svg+xml")
            return self._send_raw(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">'
                '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
                '<stop offset="0" stop-color="#8C82F0"/><stop offset="1" stop-color="#6B5FE0"/>'
                '</linearGradient></defs><rect width="512" height="512" rx="112" fill="url(#g)"/>'
                '<path d="M96 256c34-96 62-96 96 0s62 96 96 0 62-96 96 0" fill="none" '
                'stroke="#fff" stroke-width="46" stroke-linecap="round"/></svg>',
                "image/svg+xml")
        if u.path == "/review":
            if not RL.internal_ok(self):      # APPLYALL 2026-09-29: ADDIFY_CLOSE_INTERNAL
                return self._send(404, {"error": "not found"})
            return self._send_review()
        # /privacy, /support, /terms - the .html suffix is accepted too, so the same link
        # works whether it points at the engine or at a static copy of the page.
        name = u.path.strip("/")
        if name.endswith(".html"):
            name = name[:-5]
        if name == "backend-map" and not RL.internal_ok(self):   # APPLYALL 2026-09-29
            return self._send(404, {"error": "not found"})
        if name in STATIC_PAGES:
            return self._send_static_page(name)
        if u.path.startswith("/s/"):
            # SEND TO A FRIEND (Konnor 2026-12-15): the page a shared link opens
            _sh = SL.get(u.path[3:].strip("/"))
            if not _sh:
                return self._send(404, {"error": "not found"})
            b = SL.page(_sh).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "public, max-age=300")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return
        if u.path.startswith("/ttcover/"):
            # tt-1229: a TikTok correction's cover. Only a post a correction names, and only TikTok's own image host
            # (tt_right_cover), so it is no open redirect; what TikTok says is kept for hours, so no request storm.
            _m = re.match(r"^/ttcover/(video|music)-(\d{15,25})\.jpg$", u.path)
            _ru = next((e["right_url"] for e in CORR.entries if _m and E._is_tt(e["right_url"])
                        and E.tt_right_id(e["right_url"]) == _m.groups()), None)
            _cu = E.tt_right_cover(_ru) if _ru else ""
            self.send_response(302 if _cu else 404)
            if _cu:
                self.send_header("Location", _cu)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "public, max-age=%d" % (3600 if _cu else 60))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if u.path == "/progress":
            # What the engine is doing on THIS clip, right now. Polled by the page while
            # it waits on /base, which is one long awaited call with no events of its own.
            k = (parse_qs(u.query).get("url") or [""])[0].strip().split("?")[0]
            p = _PROG.get(k) or {}
            out = {"pct": round(float(p.get("pct") or 0), 1), "label": p.get("label") or ""}
            _sw = _scan_wait_s(p)        # FIX 4 round 3: waiting for Shazam's room right now
            if _sw > 0:
                out["sw"] = _sw
            if p.get("named"):
                out["named"] = p["named"]
            if p.get("hunt"):
                out["hunt"] = _hunt_view(p["hunt"])     # PROGRESS 2026-09-29
            if p.get("looks") and "lk=" in u.query:         # WAIT CARD 1223: only a page that shows them asks
                try:
                    _ln = max(0, int((parse_qs(u.query).get("lk") or ["0"])[0]))
                except ValueError:
                    _ln = 0
                _lk = list(p["looks"])
                out["ln"] = len(_lk)
                if _ln < len(_lk):
                    out["looks"] = _lk[_ln:]
            if p.get("cands"):
                # server-kit only (nothing else writes it): the hunt's verified rows, for a
                # page behind a tunnel that holds the event stream back (SERVER-VERIFY-1 S4)
                out["cands"] = p["cands"]
            return self._send(200, out)
        if u.path == "/health":
            # "service" STAYS "crate engine" until every installed build is gone: the iOS
            # app's EngineConfig.healthCheck accepts ONLY that exact string, so renaming it
            # here would make every TestFlight build already on a phone read the engine as
            # "not the Addify engine" and refuse to scan. The iOS side now accepts both
            # names (next build); flip this to "addify engine" once that build is the only
            # one installed. "name" carries the real product name from today.
            try:
                import find_song as _FS
                _shz = {"backend": _FS.SHAZAM_BACKEND,
                        "from": getattr(_FS, "SHAZAM_BACKEND_FROM", "env-or-default"),
                        # the throttle-valve fallback, when this find_song has it
                        "kit_fallback": bool(getattr(_FS, "SHAZAMKIT_FALLBACK", False)
                                             and os.path.exists(_FS.SHAZAMKIT_BRIDGE))}
            except Exception:
                _shz = None
            _hb = {"ok": True, "service": "crate engine",
                   "name": "Addify engine",
                   "build": _page_build(),
                   "shazam": _shz,
                   # the page reads this before it offers a scan to the
                   # phone's ShazamKit (docs/SHAZAMKIT-ON-DEVICE.md)
                   "phone_probes": P.health(),
                   "does": ["tiktok", "instagram", "soundcloud", "youtube"]}
            if PF.ON:
                # PHONE FETCH: only with CRATE_PHONE_FETCH on, so /health is unchanged when off.
                # The page asks an app build with ADDIFY_NATIVE.igfetch to read the reel first.
                _hb["phone_fetch"] = PF.health()
            if PUSH.ON:
                # PUSH: only with CRATE_PUSH on. The page offers "Go back to scrolling" on a long
                # hunt only in an app build with ADDIFY_NATIVE.push and this platform's sender set.
                _hb["push"] = PUSH.health()
            if not VID_CACHE_ON:
                # SPEED FIX 1 kill switch reaches the phones too: the page stops answering from
                # its device copies (only sent when OFF, so /health is unchanged by default)
                _hb["vid_cache"] = False
            # FAST-NAME 9 / 10: page behaviour, only when one is on
            if PAGE_FAST_POLL or PAGE_LIVE_ROWS:
                _hb["features"] = {"fast_poll": PAGE_FAST_POLL, "live_rows": PAGE_LIVE_ROWS}
            # YOUTUBE COOKIE FILE (crate_engine YT_CKF_*): only when CRATE_YT_COOKIES_FILE is set
            # (the server). State, caps, counts and times; never a cookie value.
            if E.YT_CKF_PATH:
                try:
                    _hb["yt_cookies"] = E.yt_cookie_health()
                except Exception as _e:
                    _hb["yt_cookies"] = {"state": "error", "err": type(_e).__name__}
            # CRATE_YTDLP_WORKER (ytworker-1218): the download worker pools, only with the flag on
            if getattr(E, "YTDLP_WORKER", False):
                try:
                    _hb["ytw"] = E.ytw_health()
                except Exception as _e:
                    _hb["ytw"] = {"state": "error", "err": type(_e).__name__}
            # APPLYALL 2026-09-29: THIS caller's tier and scans left, only with the limiter on.
            # Installed builds decode only {ok, service, build}, so an extra key is safe.
            if RL.MODE != "off":
                _hb["limits"] = RL.health(self)
            if GATE is not None or _FS.PACE:
                # server-kit: load facts for check.sh. Old keys above stay exactly as they
                # are: installed builds decode {ok, service, build} (EngineConfig.swift).
                _hb["server"] = {"gate": GATE.snapshot() if GATE is not None else None,
                                 "pace": _FS.pace_stats(),
                                 "sessions": len(SESSIONS)}
                if RL.is_local(self):    # CAPACITY 2026-10-08: additive, see _proc_facts. Box-only
                    try:                 # (addify-health.sh asks on 127.0.0.1): the public /health
                        _hb["server"]["proc"] = _proc_facts()   # never shows load or answer counts
                    except Exception:
                        pass
            return self._send(200, _hb)
        if u.path == "/probes/next":
            if RL.MODE != "off" and not RL.probe_ok(
                    self, (parse_qs(u.query).get("kit") or [""])[0].strip(),
                    _probe_state, P.drop):
                # APPLYALL 2026-09-29: over this caller's open-session cap. The "feature
                # off" answer, so the page stops polling and the scan runs on the server.
                self.send_response(404)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self._probes_next(u)
        if u.path == "/trending":
            try:
                return self._send(200, trending_sounds())
            except Exception as e:
                return self._send(200, {"rows": [], "error": str(e)[:120]})
        if u.path == "/search":
            # Free-text search (lyric / vibe / creator). Text sources only: never Shazam,
            # never an audio download. See search_text().
            sq = parse_qs(u.query, keep_blank_values=True)
            _ra = RL.take(self, "search")         # APPLYALL 2026-09-29: 0 unless over
            if _ra:
                return self._send_ra(429, {"ok": False, "retry_after": _ra, "error":
                                           "Searching too fast. Try again in a few seconds."},
                                     _ra)
            _oq = (sq.get("q") or [""])[0]
            if OWN.looks_like_code(_oq):
                return self._owner_activate(_oq)  # OWNER LOCK: never searched, never logged
            try:
                code, body = search_text((sq.get("q") or [""])[0],
                                         (sq.get("mode") or ["auto"])[0])
            except Exception as e:
                code, body = 502, {"ok": False, "error": "Search failed on our side. (%s)"
                                                         % str(e)[:80]}
            return self._send(code, body)
        if u.path == "/versions":
            # RESULT LADDER: the version card for an answer that has none yet (the named path, an
            # answer saved before the ladder). Text search only, the /search rate bucket.
            _ra = RL.take(self, "search")
            if _ra:
                return self._send_ra(429, {"ok": False, "retry_after": _ra, "error":
                                           "Searching too fast. Try again in a few seconds."}, _ra)
            try:
                code, body = ladder_versions(parse_qs(u.query, keep_blank_values=True))
            except Exception as e:
                code, body = 502, {"ok": False, "error": "Version search failed (%s)" % type(e).__name__}
            return self._send(code, body)
        if u.path == "/vkey":
            # SPEED FIX 1, item 5: the video key of a link, for the page's device copy. One
            # Location hop the first time a short link is seen, then a dict lookup. No scan,
            # no Shazam, no audio, no slot.
            _vq = parse_qs(u.query)
            _vl, _ = RL.scan_link((_vq.get("url") or [""])[0])
            if not _vl:
                return self._send(400, {"error": "pass ?url=<a tiktok or instagram link>"})
            try:
                return self._send(200, {"vkey": _vkey_for(_vl)})
            except Exception:
                return self._send(200, {"vkey": None})
        if u.path in ("/admin/cache", "/admin/cache/delete"):
            # SPEED FIX 1, item 7 (local or admin key only; otherwise an unknown path)
            if not _admin_ok(self):
                return self._send(404, {"error": "not found"})
            _aq = parse_qs(u.query)
            if u.path == "/admin/cache/delete":
                return self._send(200, _admin_delete((_aq.get("key") or [""])[0]))
            return self._send(200, _admin_cache(_aq))
        if u.path in ("/free", "/free/spent"):
            # FREE GUARD (2026-12-05, Konnor: "people can download our app, use the free 5 scans and then
            # delete the app and then reinstall and get 5 scans again"). Build 34 cannot keep anything past
            # a delete (the Keychain needs native code, staged for the next build), so the server counts,
            # per network, how many installs used up their free scans: /free/spent once per install, /free
            # on a fresh install's first launch. From FREE_GUARD_MAX such installs on one network within
            # FREE_GUARD_DAYS, a fresh install starts with none (2 = a household on one Wi-Fi is never hit).
            # The network is ratelimit's salted hash (salt in memory, IPv6 by /64), the count is in memory
            # only: the privacy policy's "abuse limits" line. No install or device identifier is sent or kept.
            return self._send(200, _free_guard(u.path, RL.client_ip(self)[0]))
        if u.path == "/ev":
            # ONBOARDING v5 2026-12-12 (Konnor): a step name only (onb_open, onb_s1, onb_s2, onb_skip, onb_start,
            # first_scan), so the stats page can show where new installs drop. Nothing is kept here: the step is
            # read off the access log's path. No install, device or person identifier is sent.
            _e = ((parse_qs(u.query).get("e") or [""])[0])[:24]
            return self._send(200, {"ok": bool(re.fullmatch(r"[a-z0-9_]+", _e))})
        if u.path == "/onb/flags":
            # ONBOARDING 1214: which onboarding this phone gets (onbflags.py). Off by default; CRATE_ONB_TRYIT=owners
            # gives the new flow only to a phone holding an owner cookie. Read-only, nothing kept.
            _oq = parse_qs(u.query)     # PAYWALL D 1226: ?pwd= is the paywall example this phone already holds
            return self._send(200, ONBF.flags(OWN.who(self), ex="1" in _oq.get("ex", []), have=(_oq.get("pwd") or [""])[0], ua=self.headers.get("User-Agent")))
        if u.path == "/onb/ny":
            # NEW YEAR OFFER 1229: the page asks right before it shows the offer; this server's clock and price list decide.
            _nq = parse_qs(u.query)
            return self._send(200, ONBF.ny(OWN.who(self), (_nq.get("p") or [""])[0], (_nq.get("a") or [""])[0], ua=self.headers.get("User-Agent")))
        if u.path.startswith("/onb/ex/"):
            # ONBOARDING EXAMPLES 1222: the short clips behind slide 1's three reels (onbflags.clip). Byte ranges, because
            # an iPhone's player asks for bytes=0-1 first and won't play a video that answers without them.
            _cc, _ch, _cb = ONBF.clip(u.path, self.headers.get("Range"))
            try:
                self.send_response(_cc)
                for _k, _v in _ch:
                    self.send_header(_k, _v)
                self.send_header("Content-Length", str(len(_cb)))
                self.end_headers()
                self.wfile.write(_cb)
            except (BrokenPipeError, ConnectionResetError):
                pass                    # the player closes early between ranges
            return
        if u.path == "/cfg/meta":
            # META KEYS 1214: the Meta App ID + Client Token the 1.1 apps start the Meta SDK with (metacfg.py). {} until
            # CRATE_META_APP_ID and CRATE_META_CLIENT_TOKEN are set, and with {} the apps never start the SDK. Read-only.
            return self._send(200, METACFG.answer())
        if u.path == "/fixes":
            # X-TO-FIX 2026-09-29: which of these clips now have a correction. The page asks
            # on open with the links the user X'd, to say "we found the exact version".
            # A dict lookup per link: no scan, no fetch, no cache write.
            _fq = parse_qs(u.query)
            _fl = [x.strip() for v in (_fq.get("urls") or []) for x in v.split(",")
                   if x.strip()][:20]
            try:
                return self._send(200, {"fixes": CORR.fixes_for(_fl)})
            except Exception:
                return self._send(200, {"fixes": []})
        if u.path == "/push/result":
            # PUSH: the finished answer a notification points at (404 unless CRATE_PUSH=1)
            return self._send(*PUSH.http_get(parse_qs(u.query)))
        if u.path not in ("/find", "/base", "/edits", "/edits/stream"):
            return self._send(404, {"error": "not found"})
        q = parse_qs(u.query)
        # APPLYALL 2026-09-29 (review finding 7). ADDIFY_STRICT_LINKS off: today's substring
        # test, unchanged. On: https/http, no userinfo, default port, a parsed tiktok.com /
        # instagram.com host and a real path shape, so a crafted link never points the
        # engine at another host. Look-alikes (tiktok.com.evil.io) fail the host parse.
        link, _why = RL.scan_link((q.get("url") or [""])[0])
        if not link:
            return self._send(400, {"error": "pass ?url=<a tiktok or instagram link>"})
        forced = (q.get("nocache") or [""])[0] in ("1", "true", "yes")
        # FIX 4 (issue #11): ?qr= is the page's quiet retry number, logged on a busy answer
        # (set on every scan request, so a kept-alive connection never carries an old one).
        # A background job (prewarm.py, or any script sending X-Addify-Batch: 1) is `batch`:
        # it never takes the scan gate's last free slot.
        _qr = (q.get("qr") or [""])[0]
        _REQ_QR.set(int(_qr) if _qr.isdigit() and len(_qr) < 3 else None)
        # PHONE FETCH: ?pf= is the page's id for this scan's phone read of an Instagram reel.
        # Set on every scan request (None unless a /base or /find carried one and the flag is
        # on), so a kept-alive connection never carries an old one.
        # ZERO TT: a TikTok link too when CRATE_TT_PHONE is on (the page's tikwm read from the phone).
        PF.CUR.set(PF.bind((q.get("pf") or [""])[0])
                   if u.path in ("/base", "/find") and ("instagram.com" in link or
                                                         (PF.TT_ON and "tiktok.com" in link)) else None)
        # PUSH: ?pn= is the page's id for this hunt's one notification. Bound only for a stream
        # (the worker in _sse reports the end of the hunt to it); None when CRATE_PUSH is off.
        self._push_id = (PUSH.bind((q.get("pn") or [""])[0], link.split("?")[0])
                         if u.path == "/edits/stream" else None)
        self._batch = _is_batch(self.headers)
        # ADDIFY_SCAN_RESULT_S (NAMING.md): the page's /edits fallback for a hunt it streamed
        # with ?scan=<id> gets that hunt's finished answer, not a second whole scan.
        self._scan_id = _scan_id_of(q)
        if u.path == "/edits" and self._scan_id and not forced:
            _rs = _scan_result_get(link.split("?")[0], self._scan_id)
            if _rs is not None:
                E.tlog("scan_result_reused", 0.0, url=link.split("?")[0])
                return self._send(200, _rs)
        _tk = None
        if RL.MODE != "off":
            # APPLYALL 2026-09-29: THE LIMITER (off by default). Charged when new work is
            # ADMITTED, before any of it starts; a cache hit or a parked hunt costs nothing.
            _key = link.split("?")[0]
            if not RL.origin_ok(self, u.path):
                return self._send(403, {"error": "origin not allowed"})
            if forced and not RL.forced_ok(self):
                forced = False               # nocache evicts everyone's answer: testers only
            if not forced and _answer_peek(_key, link, u.path):    # SPEED FIX 1: the video store too
                _paid = "cache"
            elif u.path in ("/edits", "/edits/stream") and _key in SESSIONS:
                _paid = "session"
            else:
                _paid = None
            _tk, _refusal = RL.admit_scan(self, u.path, _paid)
            if _refusal:
                return self._limited(u.path, _key, _refusal)
        if GATE is not None:
            # server-kit, see _ScanGate. On-device ShazamKit binds exactly as on the Mac path
            # below: /base and /find with ?kit= get this scan's phone for the whole call.
            # The limiter above may have refused ?nocache (testers only); the gate reads q.
            if not forced and "nocache" in q:
                q = dict(q)
                q.pop("nocache", None)
            _ph = (P.bind((q.get("kit") or [""])[0]) if (u.path in ("/base", "/find") or (
                P.HUNT and u.path in ("/edits", "/edits/stream"))) else None)
            _tok = FS.PHONE.set(_ph) if _ph is not None else None
            self._sent_obj = None           # ZERO ERRORS: a kept-alive connection's last answer is not this one
            try:
                return self._scan_gated(u.path, link, q, _ph)
            finally:
                if _ph is not None:
                    FS.PHONE.reset(_tok)
                    P.release(_ph)          # waiting polls get 410 and the page stops asking
                # APPLYALL 2026-09-29: no-op unless the limiter admitted it. ZERO ERRORS 2026-12-16: settled on the
                # answer this request sent (it was None, so the gated path never refunded a join, a busy or an error)
                RL.settle(_tk, getattr(self, "_sent_obj", None))
        # /edits/stream is /edits with the answers pushed out as they verify. /edits
        # itself is untouched and stays the fallback for any client that can't stream.
        if u.path == "/edits/stream":
            return self._sse(link, _tk)
        if forced:
            _NOCACHE[link.split("?")[0]] = True
        fn = {"/base": identify_base, "/edits": identify_edits}.get(u.path, identify)
        # ON-DEVICE SHAZAMKIT. ?kit= is the page's scan id when the phone offered to run the
        # Shazam probes. Bound for exactly this call: every probe the fingerprint makes in
        # it goes to the phone (find_song.PHONE, phone_probes.PhoneSession). None when the
        # flag is off or the page did not ask, and then this is the old call, unchanged.
        _ph = P.bind((q.get("kit") or [""])[0]) if u.path in ("/base", "/find") else None
        if _ph is not None:
            RL.probe_bound(_ph.kit)      # APPLYALL 2026-09-29: a real scan, never dropped idle
        _tok = FS.PHONE.set(_ph) if _ph is not None else None
        res = None
        try:
            res = fn(link)
            if u.path in ("/find", "/edits"):
                _clip_ledger(link, res)           # CRATE_CLIP_LEDGER (skills' ledger), no-op unset
            if _ph is not None and isinstance(res, dict) and (_ph.n.get("matched") or 0) > 0:
                # the phone named the song: mark the parked session and the answer so the
                # shared caches wait for the server's audio check (_phone_unconfirmed)
                res["_phone_named"] = True
                _sess = SESSIONS.get(link.split("?")[0])
                if _sess and isinstance(_sess.get("res"), dict):
                    _sess["res"]["_phone_named"] = True
            if _ph is not None and isinstance(res, dict) and (_ph.n.get("no_match") or 0) > 0:
                # APPLYALL 2026-09-29 (review finding 2): a phone said no_match. Mark the
                # parked session so phase 2 keeps a failure out of the shared URL cache
                # too (_phone_nomatch). Phase 1 already read it off FS.PHONE.
                _sess = SESSIONS.get(link.split("?")[0])
                if _sess and isinstance(_sess.get("res"), dict):
                    _sess["res"]["_phone_nomatch"] = True
            if _ph is not None and isinstance(res, dict):
                # a copy: `res` may be the cached answer, and these numbers are this scan's
                res = dict(res, phone=_ph.report())
            self._send(200, res)
        except Exception as e:
            self._send(200, _err_res(e))
        finally:
            RL.settle(_tk, res)          # APPLYALL 2026-09-29: no-op unless admitted
            if _ph is not None:
                FS.PHONE.reset(_tok)
                P.release(_ph)          # waiting polls get 410 and the page stops asking

    def _send_busy(self, path, key, why, body=None):
        body = body if body is not None else _busy_result(key, why)   # one busy row per answer
        self._sent_obj = body if isinstance(body, dict) else None       # ZERO ERRORS: the limiter refunds a busy
        if path == "/edits/stream":
            # the page resolves a stream on its `done` event and renders what it carries
            try:
                self.wfile.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream; charset=utf-8\r\n"
                    b"Cache-Control: no-store\r\nConnection: close\r\n"
                    b"Access-Control-Allow-Origin: *\r\n\r\nretry: 3600000\n\n"
                    + ("event: done\ndata: %s\n\n" % json.dumps(body)).encode())
            except Exception:
                pass
            self.close_connection = True
            return
        b = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Retry-After", str(body.get("retry_after") or BUSY_RETRY_S))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _scan_gated(self, path, link, q, ph=None):
        key = link.split("?")[0]
        t_arr = time.time()
        forced = (q.get("nocache") or [""])[0] in ("1", "true", "yes")
        edits = path in ("/edits", "/edits/stream")
        if not forced:
            # a cache hit costs no slot and joins nothing. SPEED FIX 1: the URL cache, then the
            # video store; a /base hit answers like a real /base and its /edits half follows
            try:
                _hit = _answer_get(key, link, "base" if path == "/base" else
                                   ("find" if path == "/find" else "edits"))
            except Exception:
                _hit = None
            if _hit is not None:
                if path == "/edits/stream":
                    return self._sse(link, job=lambda oc, _h=_hit: _h)
                return self._send(200, _hit)
        if path == "/base":
            with _FLIGHTS_LOCK:
                hf = _FLIGHTS.get(("hunt", key))
            if hf is not None and hf.base is not None:
                if (hf.phone_named or _phone_named(hf.base)) and not PHONE_JOIN:
                    return self._send_busy("/base", key, "phone_scan")
                hf.joined += 1                    # its hunt is running: the stream joins it
                out = dict(hf.base)
                out["joined"] = True
                return self._send(200, out)
            pb = _parked_base(key)
            if pb is not None and _phone_named(pb) and not PHONE_JOIN:
                return self._send_busy("/base", key, "phone_scan")
            if pb is not None:                    # its hunt is parked: same /base answer
                out = dict(pb)
                out["joined"] = True
                E.tlog("flight_joined", 0.0, kind="parked", url=key, joined=1)
                return self._send(200, out)
            f, own = _flight_open("base", key)
            if not own:
                return self._send(200, _flight_wait(
                    f, SCAN_QUEUE_WAIT_S + SCAN_DEADLINE_S + 15, key))
            return self._base_owner(f, link, key, t_arr, forced, ph)
        if edits:
            f, own = _flight_open("hunt", key)
            if not own:
                if path == "/edits/stream":
                    return self._sse(link, job=_join_job(f, key))
                return self._send(200, _flight_wait(f, HUNT_JOIN_WAIT_S, key))
            return self._hunt_owner(f, path, link, key, forced)
        # /find: one whole scan in one call, gated, never joined
        tok, why = GATE.acquire(path=path, key=key, batch=getattr(self, "_batch", False))
        if tok is None:
            return self._send_busy(path, key, why)
        if forced:
            _NOCACHE[key] = True
        res = None
        _ftally = E.ScanTally()
        _FS.SCAN.set(None)                        # FIX 4: a kept-alive thread's last scan is not this one
        ttok = E.SCAN_TALLY.set(_ftally)
        try:
            try:
                res = identify(link)
            except Exception as e:
                res = _err_res(e)
            _clip_ledger(link, res)               # CRATE_CLIP_LEDGER (skills' ledger), no-op unset
        finally:
            E.SCAN_TALLY.reset(ttok)
            _budget_log(key, "find", _ftally, _FS.SCAN.get() if _FS.PACE else None)
            GATE.release(tok)
        self._send(200, _phone_mark(res, ph, key))

    def _base_owner(self, f, link, key, t_arr, forced, ph=None):
        res = None
        try:
            # SERVER-VERIFY-1 M2: /progress kept an earlier scan's song for this clip while
            # this one waited in the queue ("named" at 0.0 s, then busy). Start it clean.
            _PROG.pop(key, None)
            _prog_set(key, 2, "Waiting for a free slot")
            GATE.drop(key)                        # a rescan frees the old hunt's slot
            tok, why = GATE.acquire(path="/base", key=key, batch=getattr(self, "_batch", False))
            if tok is None:
                _PROG.pop(key, None)
                res = _busy_result(key, why)
                return self._send_busy("/base", key, why, res)
            if forced:
                _NOCACHE[key] = True
            dtok = _FS.DEADLINE.set(t_arr + SCAN_DEADLINE_S)
            _FS.SCAN.set(None)                    # FIX 4: a kept-alive thread's last scan is not this one
            tally = E.ScanTally()                 # this scan's own downloads and lost evidence
            ttok = E.SCAN_TALLY.set(tally)
            out = None
            try:
                try:
                    res = identify_base(link)
                except Exception as e:
                    res = _err_res(e)
                out = _phone_mark(res, ph, key)   # before parking: joiners see the mark
            finally:
                E.SCAN_TALLY.reset(ttok)
                _FS.DEADLINE.reset(dtok)
                _budget_log(key, "base", tally, _FS.SCAN.get() if _FS.PACE else None)
                if key in SESSIONS and (res or {}).get("edits_pending"):
                    # the hunt judges its crown on this half's lost evidence too
                    SESSIONS[key]["_scan_tally"] = tally
                    _PARKED_BASE[key] = (time.time(), res)
                    GATE.reserve(tok, key)
                else:
                    GATE.release(tok)
        finally:
            _flight_close(f, res)
        self._send(200, out if out is not None else res)

    def _hunt_owner(self, f, path, link, key, forced):
        pb = _PARKED_BASE.pop(key, None)
        f.base = pb[1] if pb else None
        tok = GATE.claim(key, path)               # the slot its /base kept for it
        why = None
        if tok is None:
            tok, why = GATE.acquire(hunt=(key in SESSIONS), path=path, key=key,
                                    batch=getattr(self, "_batch", False))
        if tok is None:
            _nh = None if forced else _name_hit_take(key)
            if _nh is not None:
                # CACHE 1217 B: no slot for a name hit's hunt: the user keeps the name, no busy card
                _nr = _name_rescue(_nh, key, "busy: %s" % (why or ""))
                _flight_close(f, _nr)
                if path == "/edits/stream":
                    return self._sse(link, job=lambda oc, _r=_nr: _r)
                return self._send(200, _nr)
            _bz = _busy_result(key, why)
            _flight_close(f, _bz)
            return self._send_busy(path, key, why, _bz)
        if forced and path == "/edits":
            _NOCACHE[key] = True
        _ctx = SESSIONS.get(key) or {}
        sid = (_ctx.get("src") or {}).get("sound_id")
        base_tally = _ctx.get("_scan_tally")      # the /base half's own tally, if it parked this
        f.phone_named = _phone_named(_ctx.get("res")) or _phone_named(f.base)
        slot = _Slot(tok, on_release=lambda: _flight_close(f))

        def job(on_cand):
            t_h0 = time.time()
            res = None
            tally = E.ScanTally()                 # this hunt's own downloads, nobody else's
            ttok = E.SCAN_TALLY.set(tally)
            try:
                def oc(row):
                    f.cands.append(row)
                    _prog_cand(key, row)
                    if on_cand is not None:
                        on_cand(row)
                res = _edits_job(link, oc) if path == "/edits/stream" else identify_edits(link)
                starved, why, facts = _hunt_starved(tally, base_tally)
                if (res or {}).get("held") or (res or {}).get("name_rescue"):
                    starved = False      # ONE REEL, ONE BEST ANSWER: the stored answer, not this hunt's
                                         # (CACHE 1217 B: nor a kept name, which is no hunt's answer)
                found = (res or {}).get("result") == "found"
                crown = ((res or {}).get("exact") or {}).get("title") or ""
                if starved and found and crown:
                    # Not an answer: its downloads died at the wall, or it lost evidence (a
                    # refused comment page, a late sound-page lane), so the upload it crowned
                    # may not be the best one (SERVER-VERIFY-2 B1, mason at core 1.0).
                    # Nothing cached, "busy, try again".
                    E.tlog("hunt_starved", time.time() - t_h0, url=key, why=why,
                           crown=crown[:80], **facts)
                    _unstore(key, res, sid)
                    res = _busy_result(key, "starved", t_h0, why)
                elif starved and found:
                    # no crown, and evidence was missing: shown, but not kept
                    E.tlog("hunt_starved_uncached", time.time() - t_h0, url=key, why=why, **facts)
                    _unstore(key, res, sid)
                elif (STARVE_HUNT_S > 0 and time.time() - t_h0 > STARVE_HUNT_S
                      and found and not res.get("exact") and not res.get("held")
                      and not res.get("name_rescue")):
                    # A hunt this slow was short of CPU or memory (kyks on the 1 GB test box:
                    # find_edit 167 s, no crown; alone it crowned in 23 s). Its "no crown" is
                    # not a finding, so it is not kept: the next scan of the clip hunts again.
                    E.tlog("hunt_slow_uncached", time.time() - t_h0, url=key,
                           downloads=facts["downloads"], killed=facts["killed"])
                    _unstore(key, res, sid)
                _nh = _NAME_HUNTS.get(key)
                if _nh is not None and _name_hunt_failed(res):
                    # CACHE 1217 B: a name hit's hunt the starve guard refused keeps the name
                    res = _name_rescue(_nh, key, "starved")
                _clip_ledger(link, res)           # CRATE_CLIP_LEDGER (skills' ledger), no-op unset
                return res
            except Exception as e:
                res = _err_res(e)
                _nh = _NAME_HUNTS.get(key)
                if _nh is not None:
                    res = _name_rescue(_nh, key, "error: %s" % type(e).__name__)
                    return res
                raise
            finally:
                _NAME_HUNTS.pop(key, None)
                E.SCAN_TALLY.reset(ttok)
                _budget_log(key, "hunt", tally)
                (_PROG.get(key) or {}).pop("cands", None)
                _flight_close(f, res)

        if path == "/edits/stream":
            return self._sse(link, release=slot, job=job)
        res = None
        try:
            try:
                res = job(None)
            except Exception as e:
                res = _err_res(e)
        finally:
            slot()
        self._send(200, res)

    def do_POST(self):
        u = urlparse(self.path)
        _ra = RL.over_any(self)        # APPLYALL 2026-09-29: 0 unless enforce and over
        if _ra:
            return self._send_ra(429, RL.limited_body("", {"limit": "any", "retry_after": _ra}),
                                 _ra)
        if u.path == "/review/note" and not RL.internal_ok(self):   # APPLYALL 2026-09-29
            return self._send(404, {"error": "not found"})
        if u.path == "/admin/cache/delete":
            # SPEED FIX 1, item 7: the delete, as a POST too ({"key": "<vkey or link>"})
            if not _admin_ok(self):
                return self._send(404, {"error": "not found"})
            try:
                _n = int(self.headers.get("Content-Length") or 0)
                _b = json.loads(self.rfile.read(_n).decode() or "{}") if 0 < _n < 65536 else {}
            except Exception:
                _b = {}
            return self._send(200, _admin_delete((_b or {}).get("key") or
                                                 (parse_qs(u.query).get("key") or [""])[0]))
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 32 * 1024 * 1024:
            return self._send(400, {"error": "bad body size"})
        body = self.rfile.read(n)
        if u.path == "/sharelink":
            # SEND TO A FRIEND (Konnor 2026-12-15): one short link per shared find
            if RL.MODE != "off":
                _ra = RL.take(self, "write")
                if _ra:
                    return self._send_ra(200, {"ok": False, "error":
                                               "Too many at once. Try again in a minute."}, _ra)
            try:
                _sb = json.loads(body.decode() or "{}") if n < 16384 else {}
            except Exception:
                _sb = {}
            try:
                return self._send(200, SL.create(_sb))
            except Exception:
                return self._send(200, {"ok": False, "error": "try again"})
        if u.path in ("/review/note", "/feedback", "/feedback/erase") and RL.MODE != "off":
            # APPLYALL 2026-09-29: stored writes get a small bucket, capped strings and
            # capped files (erase is never refused for a full file)
            _ra = RL.take(self, "write")
            _full = RL.file_full(os.path.join(HERE, "eval", "inbox.jsonl")
                                 if u.path == "/review/note" else FEEDBACK)
            if _ra or (_full and u.path != "/feedback/erase"):
                return self._send_ra(200, {"ok": False, "error":
                                           "Too many at once. Try again in a minute."},
                                     _ra or 60)
        try:
            if u.path == "/listen":
                ct = (self.headers.get("Content-Type") or "").lower()
                kind = ("mp4" if "mp4" in ct else "ogg" if "ogg" in ct else "webm")
                _lqr = (parse_qs(u.query).get("qr") or [""])[0]     # FIX 4: the page's quiet retry
                _REQ_QR.set(int(_lqr) if _lqr.isdigit() and len(_lqr) < 3 else None)
                # APPLYALL 2026-09-29: a mic scan is new work like /base (limiter on only)
                _tk, _refusal = RL.admit_scan(self, "/listen", None)
                if _refusal:
                    return self._limited("/listen", "listen", _refusal)
                _res = None
                _gtok = None
                try:
                    if GATE is not None:
                        _gtok, _why = GATE.acquire(path="/listen", key="listen")   # server-kit
                        if _gtok is None:
                            _res = {"busy": _why}
                            return self._send_busy("/listen", "listen", _why)
                    _FS.SCAN.set(None)          # FIX 4: a kept-alive thread's last scan is not this one
                    _res = identify_mic(body, kind, (parse_qs(u.query).get("m") or [""])[0][:4], OWN.who(self))
                    return self._send(200, _res)
                finally:
                    if _gtok is not None:
                        GATE.release(_gtok)
                        _budget_log("listen", "listen", None, _FS.SCAN.get() if _FS.PACE else None)
                    RL.settle(_tk, _res)
            if u.path == "/review/note":
                return self._send(200, record_review_note(RL.cap_body(json.loads(body.decode()))))
            if u.path == "/probes/result":
                return self._send(*P.http_result(parse_qs(u.query), body))
            if u.path == "/phonefetch":
                return self._send(*PF.http_post(parse_qs(u.query), body))
            if u.path in ("/push/arm", "/push/forget"):
                return self._send(*PUSH.http_post(u.path, body))
            if u.path == "/feedback":
                return self._send(200, record_feedback(RL.cap_body(json.loads(body.decode())),
                                                       owner=OWN.who(self)))
            if u.path == "/feedback/erase":
                return self._send(200, erase_feedback(
                    (RL.cap_body(json.loads(body.decode())) or {}).get("id")))
            return self._send(404, {"error": "not found"})
        except Exception as e:
            return self._send(200, _err_res(e))

    def log_message(self, *a):
        pass


# CRATE_SETTLE_SHADOW: the expensive checks the crown chain makes are recorded (never changed) so the
# shadow's probes can look them up instead of repeating a download (settle.py). Off: untouched.
if getattr(E, "SETTLE_SHADOW", False):
    _time_reversed_null = E._SETTLE.wrap_null(_time_reversed_null)
    _url_is_dead = E._SETTLE.wrap_dead(_url_is_dead)
    _floor_align = E._SETTLE.wrap_align(_floor_align)


if __name__ == "__main__":
    print("addify engine on http://%s:%d  (tiktok + instagram + soundcloud + youtube)" % (os.environ.get("BIND","127.0.0.1"), PORT))
    print("  GET /find?url=<tiktok or instagram link>")
    # BIND defaults to loopback. Set BIND=0.0.0.0 to reach it from another device on
    # the same wifi (phone, TV) at http://<this-mac-LAN-IP>:PORT. Only do that on a
    # network you trust: there is no auth on this server.
    HOST = os.environ.get("BIND", "127.0.0.1")
    E.prewarm()          # warm shazamio / yt-dlp / SC client_id / the Google worker
    _pu, _ps = _disk_load()
    if _pu or _ps:
        print("restored %d url + %d sound answers from the per-port store" % (_pu, _ps))
    CORR.poll(force=True)   # first load; its sync drops restored answers it disagrees with
    print("corrections: %d loaded; X alerts %s" % (len(CORR.entries), XALERT.why))
    if DRAIN_S > 0 and GATE is not None:
        import signal as _signal
        _signal.signal(_signal.SIGTERM, _on_sigterm)      # server-kit: drain, then exit

        class _Srv(ThreadingHTTPServer):
            daemon_threads = True
            request_queue_size = 64                      # the stdlib default is 5
        _Srv((HOST, PORT), H).serve_forever()
    ThreadingHTTPServer((HOST, PORT), H).serve_forever()
