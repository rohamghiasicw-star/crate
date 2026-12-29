"""CACHEBUSY 1218: a repeat of a reel comes back at once, and a busy answer stays rare.
Offline: no HTTP server, no scan, no Shazam, no network. Fake answers go straight into server.py's
stores (the test_cache_1217.py way); the audio-gate prints are real fpcalc runs on audio this file
synthesises (skipped when fpcalc or ffmpeg is missing).

Live tlog 11-18 Dec 2026 (findings/cache-busy-2026-12-18.md): 97 repeats of 54 reels, 25 back in
12 s or less; 88 of 126 Instagram scans since phone fetch went on (16 Dec) read the reel through
the phone and nothing built on them was shared; all 4 owner/user check marks that found nothing
to lock were on hunt-budget answers; 26 scans ended rate_limited, none since 15 Dec 16:48 UTC.

Proves:
  CRATE_BEST_SO_FAR    off: the soft hold exactly as before (RAM, 30 min, unsure only). On: unsure /
                       crowned budget answers held 12 h for every user, on disk (a deploy keeps
                       them), replayed as soft_hit (never vid_hit), never downgraded, replaced by a
                       stored answer, dropped by any X / admin / correction / its ttl, capped.
                       A no-crown budget answer only with CRATE_BSF_BARE_TTL_S. An owner's check
                       mark after a restart still locks the held answer, and the lock is not soft.
  CRATE_AUDIO_GATE     off: a phone-fetched answer is shared nowhere, as before. On: kept beside
                       its clip's print, never served before the clip is checked, replayed only to
                       the same audio (a planted answer never reaches the real reel), display
                       fields from the matching read, phone-named answers still need the vouch,
                       a server read promotes it, X / admin / correction drop it, a planted row
                       never holds the slot, a deploy keeps it.
  CRATE_RECENT_BUDGET  an owner's check mark on a hunt-budget answer locks it (it found nothing).
  ZERO_BUSY replay     the 7 "busy: shazam timeout" asks of 11-15 Dec, replayed through
                       find_song's open-stall rule (live since 17 Dec 01:23 UTC): 6 have no open
                       stall left, so they could not answer busy today.
run: /usr/bin/python3 test_cachebusy_1218.py"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="cachebusy1218.")
import atexit                # noqa: E402
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "ADDIFY_FEEDBACK": os.path.join(TMP, "feedback.jsonl"),
                   "CRATE_DATA_DIR": TMP,
                   "CRATE_PERSIST_CACHE": "1", "CRATE_PERSIST_DIR": os.path.join(TMP, "store"),
                   "PORT": "8993", "ADDIFY_X_ALERT": "0",
                   "CRATE_TIMING": os.path.join(TMP, "tlog.jsonl")})
for _k in ("CRATE_BEST_SO_FAR", "CRATE_AUDIO_GATE", "CRATE_RECENT_BUDGET", "CRATE_BSF_TTL_S",
           "CRATE_BSF_BARE_TTL_S", "CRATE_BSF_MAX", "CRATE_PHONE_POOL_VOUCH", "CRATE_NAME_CACHE",
           "CRATE_CHECK_TRUSTED_ONLY", "ADDIFY_OWNER_KEYS", "CRATE_SOFT_CACHE", "CRATE_SOFT_TTL_S"):
    os.environ.pop(_k, None)
sys.path.insert(0, HERE)
import corrections as CX   # noqa: E402
import find_song as FS     # noqa: E402
import owners as OWN       # noqa: E402
import server as S          # noqa: E402
import vidcache as VC       # noqa: E402

S.CORR.poll_s = 0
REEL = "https://www.instagram.com/reel/DhBDMZoyB9R/"
VK = "ig:DhBDMZoyB9R"
OTHER_KEY = "https://www.instagram.com/reel/DhBDMZoyB9R/?igsh=b3RoZXI"   # another user's share
SC = "https://soundcloud.com/someone/song-slowed"
SC2 = "https://soundcloud.com/other/song-sped-up"
CODE_R = "addify-owner-" + "R" * 43           # test code only; live ones are random
OWNER_ENV = {"ADDIFY_OWNER_KEYS": "roham:%s" % hashlib.sha256(CODE_R.encode()).hexdigest()}
HAVE_FP = bool(shutil.which("fpcalc")) and bool(shutil.which("ffmpeg"))


def crown(url=SC, title="onimanxd - Struggle (Slowed)", fig=90, core=1.0, fp=0.83):
    return {"url": url, "title": title, "uploader": "someone", "core": core, "fp": fp,
            "fp_raw": fp, "fig": fig, "source": "soundcloud"}


def answer(ex=None, rows=(), song="Struggle (Slowed)", artist="onimanxd", **kw):
    r = {"result": "found", "url": REEL, "vkey": VK, "base_song": song, "base_artist": artist,
         "speed": "slowed ~0.85x", "edits_pending": False, "hunted": True, "secs": 44.0,
         "exact": ex, "candidates": list(rows) + ([ex] if ex else []),
         "closest": {"fig": (ex or {}).get("fig", 25), "url": (ex or {}).get("url")},
         "thumb": "https://scontent.cdninstagram.com/first-read.jpg", "handle": "first_reader",
         "desc": "caption from the first read", "credit": "original sound",
         "peaks": [0.1, 0.2], "clip_secs": 31.9}
    r.update(kw)
    return r


BASE = {"result": "found", "base_song": "Struggle (Slowed)", "base_artist": "onimanxd", "speed": "slowed ~0.85x",
        "edits_pending": True, "exact": None, "candidates": [], "peaks": [0.1, 0.2],
        "version_card": {"step": 1}, "thumb": "https://scontent.cdninstagram.com/first-read.jpg",
        "handle": "first_reader", "desc": "caption from the first read"}


def tlog(stage):
    out = []
    try:
        with open(os.environ["CRATE_TIMING"]) as f:
            for ln in f:
                d = json.loads(ln)
                if d.get("stage") == stage:
                    out.append(d)
    except OSError:
        pass
    return out


def disk(kind):
    with S._DISK_LOCK:
        return [r[0] for r in S._disk_open().execute("SELECT k FROM kv WHERE kind=?", (kind,))]


class Base(unittest.TestCase):
    FLAGS = {}

    def setUp(self):
        for d in (S.CACHE, S._FAIL_AT, S.SOUND_CACHE, S.VID_CACHE, S.SHORT_MAP, S._REPLAY,
                  S._RECENT, S.SESSIONS, S.NAMES, S.GATE_STORE, S._GATE_FP):
            d.clear()
        with S._DISK_LOCK:
            db = S._disk_open()
            db.execute("DELETE FROM kv")
            db.commit()
        if os.path.exists(CX.PATH):
            os.remove(CX.PATH)
        S.CORR.poll(force=True)
        self._names = ("BEST_SO_FAR", "AUDIO_GATE", "RECENT_BUDGET", "BSF_TTL_S", "BSF_BARE_TTL_S",
                       "BSF_MAX", "CHECK_TRUSTED_ONLY", "POOL_VOUCH")
        self._saved = {n: getattr(S, n) for n in self._names}
        self._saved_net = (S.E._fast_full, S._source_is_dead)
        S.E._fast_full = self._no_net
        S._source_is_dead = lambda u: False
        for n, v in self.FLAGS.items():
            setattr(S, n, v)

    def tearDown(self):
        for n, v in self._saved.items():
            setattr(S, n, v)
        S.E._fast_full, S._source_is_dead = self._saved_net
        S._IN_BASE.set(False)

    @staticmethod
    def _no_net(u):
        raise AssertionError("network used for %s" % u)

    def deploy(self):
        """A deploy: new code md5, RAM emptied, the store reloaded from disk."""
        real = S._disk_epoch
        try:
            S._disk_epoch = lambda: "a-new-build-%f" % time.time()
            with S._DISK_LOCK:
                if S._DISK["db"] is not None:
                    S._DISK["db"].close()
                S._DISK["db"] = None
            for d in (S.CACHE, S.VID_CACHE, S.SHORT_MAP, S._RECENT, S.NAMES, S.GATE_STORE):
                d.clear()
            S._disk_load()
        finally:
            S._disk_epoch = real
            with S._DISK_LOCK:
                S._DISK["db"].close()
                S._DISK["db"] = None


BSF_ON = {"BEST_SO_FAR": True, "BSF_TTL_S": 43200.0, "BSF_BARE_TTL_S": 0.0, "BSF_MAX": 5000}


# ------------------------------------------------------------------ flags off: nothing moves
class FlagsOff(Base):
    def test_defaults_are_off(self):
        for n in ("BEST_SO_FAR", "AUDIO_GATE", "RECENT_BUDGET"):
            self.assertFalse(self._saved[n], n)

    def test_unsure_answer_keeps_the_old_ram_only_soft_hold(self):
        r = answer(None, unsure=True)
        self.assertFalse(S._vid_put(REEL, r, dict(BASE)))
        e = S.VID_CACHE[VK]
        self.assertTrue(e.get("soft"))
        self.assertNotIn("ttl", e)
        self.assertEqual(disk("soft"), [])                    # RAM only, as before
        hit = S._answer_get(OTHER_KEY, OTHER_KEY, "find")
        self.assertTrue(hit.get("vid_hit"))                   # the old replay marking
        self.assertNotIn("soft_hit", hit)

    def test_crowned_budget_answer_is_not_held(self):
        r = answer(crown(fig=100), hunt_budget=True)
        S._hunt_cut_store(REEL, r, {"base_view": dict(BASE)}, True)
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertNotIn(VK, S._RECENT)                       # the not_seen bug, flag off

    def test_phone_fetched_confirmed_answer_is_shared_nowhere(self):
        S._gate_fp_keep(REEL, [1, 2, 3] * 60, 31.9)
        r = answer(crown(fig=100), _phone_fetched=True)
        self.assertFalse(S._vid_put(REEL, r, dict(BASE)))
        self.assertEqual(S.GATE_STORE, {})
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertEqual((tlog("vid_skip")[-1]["why"], tlog("vid_skip")[-1].get("phone_why")),
                         ("phone_named", "phone_fetched"))


# ------------------------------------------------------------------ CRATE_BEST_SO_FAR
class BestSoFar(Base):
    FLAGS = BSF_ON

    def test_unsure_answer_is_held_12h_for_everyone_and_survives_a_deploy(self):
        r = answer(None, unsure=True)
        S._vid_put(REEL, r, dict(BASE))
        e = S.VID_CACHE[VK]
        self.assertEqual((e["soft"], e["ttl"], e["bsf"]), (True, 43200.0, "unsure"))
        self.assertEqual(disk("soft"), [VK])
        self.deploy()
        self.assertIn(VK, S.VID_CACHE)
        hit = S._answer_get(OTHER_KEY, OTHER_KEY, "find")
        self.assertTrue(hit.get("soft_hit") and hit.get("replay"))
        self.assertNotIn("vid_hit", hit)                      # no 90-day copy on the phone
        self.assertEqual(tlog("scan_path")[-1]["via"], "soft")
        self.assertTrue(tlog("persist_cache_load")[-1]["soft"] >= 1)

    def test_base_replay_parks_the_whole_answer_for_edits(self):
        S._vid_put(REEL, answer(None, unsure=True), dict(BASE))
        b = S._answer_get(OTHER_KEY, OTHER_KEY, "base")
        self.assertTrue(b["edits_pending"] and b.get("soft_hit"))
        full = S._answer_get(OTHER_KEY, OTHER_KEY, "edits")
        self.assertTrue(full.get("unsure") and full.get("soft_hit"))

    def test_crowned_budget_answer_is_held_uncrowned_is_not(self):
        S._hunt_cut_store(REEL, answer(crown(fig=90), hunt_budget=True), {"base_view": dict(BASE)}, True)
        self.assertEqual(S.VID_CACHE[VK]["bsf"], "hunt_budget")
        self.assertIsNotNone(S._vid_get(VK))
        S.VID_CACHE.clear()
        S._hunt_cut_store(REEL, answer(crown(fig=60), hunt_budget=True), {"base_view": dict(BASE)}, True)
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertEqual(tlog("vid_soft_skip")[-1]["why"], "hunt_budget_uncrowned")
        S._hunt_cut_store(REEL, answer(None, hunt_budget=True), {"base_view": dict(BASE)}, True)
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertIn(VK, S.NAMES)                            # the CACHE 1217 name row still

    def test_bare_budget_answer_only_with_its_own_ttl(self):
        S.BSF_BARE_TTL_S = 600.0
        S._hunt_cut_store(REEL, answer(None, hunt_budget=True), {"base_view": dict(BASE)}, True)
        e = S.VID_CACHE[VK]
        self.assertEqual((e["bsf"], e["ttl"]), ("hunt_budget_bare", 600.0))

    def test_forced_or_corrected_budget_scan_is_not_held(self):
        S._hunt_cut_store(REEL, answer(crown(fig=100), hunt_budget=True),
                          {"base_view": dict(BASE), "forced": True}, True)
        self.assertNotIn(VK, S.VID_CACHE)
        S._hunt_cut_store(REEL, answer(crown(fig=100), hunt_budget=True), {"base_view": dict(BASE)}, False)
        self.assertNotIn(VK, S.VID_CACHE)

    def test_cut_short_or_partial_answers_are_never_held(self):
        for k in ("hunt_starved", "shazam_partial", "busy", "edits_pending", "base_uncertain",
                  "listen", "uncached", "from_credit", "from_caption"):
            S._vid_put(REEL, answer(None, unsure=True, **{k: True}), dict(BASE))
            self.assertNotIn(VK, S.VID_CACHE, k)

    def test_a_weaker_answer_never_replaces_a_held_one_inside_its_window(self):
        S._hunt_cut_store(REEL, answer(crown(fig=100), hunt_budget=True), {"base_view": dict(BASE)}, True)
        S._vid_put(REEL, answer(None, unsure=True, closest={"fig": 25}), dict(BASE))
        self.assertEqual(S.VID_CACHE[VK]["bsf"], "hunt_budget")
        self.assertEqual(tlog("vid_soft_skip")[-1]["why"], "stronger_held")

    def test_a_stored_answer_replaces_the_held_one_on_disk_too(self):
        S._vid_put(REEL, answer(None, unsure=True), dict(BASE))
        self.assertTrue(S._vid_put(REEL, answer(crown(fig=90)), dict(BASE)))
        self.assertFalse(S.VID_CACHE[VK].get("soft"))
        self.assertEqual(disk("soft"), [])
        self.assertEqual(disk("vid"), [VK])

    def test_any_x_admin_or_correction_drops_it(self):
        S._vid_put(REEL, answer(None, unsure=True), dict(BASE))
        S._x_drop({"kind": "result", "verdict": "wrong", "url": OTHER_KEY, "crown_url": ""})
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertEqual(disk("soft"), [])
        S._vid_put(REEL, answer(None, unsure=True), dict(BASE))
        S._admin_delete(VK)
        self.assertNotIn(VK, S.VID_CACHE)
        S._vid_put(REEL, answer(None, unsure=True), dict(BASE))
        CX._write_entries([{"url": REEL, "right_url": SC2, "added_at": time.time()}], CX.PATH)
        S.CORR.poll(force=True)
        self.assertNotIn(VK, S.VID_CACHE)

    def test_it_expires(self):
        S._vid_put(REEL, answer(None, unsure=True), dict(BASE))
        S.VID_CACHE[VK]["t"] -= 43201
        self.assertIsNone(S._answer_get(OTHER_KEY, OTHER_KEY, "find"))
        self.assertNotIn(VK, S.VID_CACHE)

    def test_cap_drops_the_oldest_held_rows_never_a_stored_one(self):
        S.BSF_MAX = 2
        S._vid_put("https://www.instagram.com/reel/Stored1x/",
                   answer(crown(fig=90), vkey="ig:Stored1x", url="https://www.instagram.com/reel/Stored1x/"))
        for i in range(3):
            code = "Held%dx" % i
            S._vid_put("https://www.instagram.com/reel/%s/" % code,
                       answer(None, unsure=True, vkey="ig:" + code), dict(BASE))
            S.VID_CACHE["ig:" + code]["t"] -= (10 - i)
        self.assertNotIn("ig:Held0x", S.VID_CACHE)
        self.assertIn("ig:Held2x", S.VID_CACHE)
        self.assertIn("ig:Stored1x", S.VID_CACHE)
        self.assertNotIn("ig:Held0x", disk("soft"))

    def test_unvouched_phone_name_is_not_held(self):
        S._vid_put(REEL, answer(None, unsure=True, _phone_named=True), dict(BASE))
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertTrue(tlog("vid_soft_skip")[-1]["why"].startswith("phone_"))

    def test_owner_check_after_a_restart_locks_the_held_answer_for_good(self):
        S.CHECK_TRUSTED_ONLY = True
        S._vid_put(REEL, answer(None, unsure=True), dict(BASE))
        self.deploy()                                          # _RECENT is gone, the row is not
        old = os.environ.get("ADDIFY_OWNER_KEYS")
        os.environ.update(OWNER_ENV)
        try:
            why = S._check_lock({"kind": "result", "verdict": "right", "url": OTHER_KEY,
                                 "crown_url": "", "guess_song": "Struggle (Slowed)"}, owner="roham")
        finally:
            os.environ.pop("ADDIFY_OWNER_KEYS", None)
            if old is not None:
                os.environ["ADDIFY_OWNER_KEYS"] = old
        self.assertEqual(why, "owner_locked_recent")
        e = S.VID_CACHE[VK]
        self.assertFalse(e.get("soft"))
        self.assertTrue(e["res"].get("owner_locked"))
        self.assertNotIn("soft_cache", e["res"])              # else anything could replace it
        self.assertFalse(S._may_replace(e["res"], answer(crown(fig=100))))
        # a stranger's mark stays feedback only
        S._vid_put(REEL, answer(None, unsure=True, vkey="ig:Other1x"), dict(BASE))
        self.assertEqual(S._check_lock({"kind": "result", "verdict": "right",
                                        "url": "https://www.instagram.com/reel/Other1x/",
                                        "crown_url": "", "guess_song": "Struggle (Slowed)"}), "feedback_only")


# ------------------------------------------------------------------ CRATE_RECENT_BUDGET
class RecentBudget(Base):
    FLAGS = {"RECENT_BUDGET": True}

    def test_owner_check_on_a_budget_answer_finds_it(self):
        S.CHECK_TRUSTED_ONLY = True
        r = answer(crown(fig=71), hunt_budget=True)
        S._hunt_cut_store(REEL, r, {"base_view": dict(BASE)}, True)
        self.assertIn(VK, S._RECENT)
        why = S._check_lock({"kind": "result", "verdict": "right", "url": REEL,
                             "crown_url": SC, "guess_song": "Struggle (Slowed)"}, owner="roham")
        self.assertEqual(why, "owner_locked_recent")
        self.assertTrue(S.VID_CACHE[VK]["res"]["owner_locked"])
        self.assertIsNotNone(S._vid_get(VK))                  # served, though hunt_budget


# ------------------------------------------------------------------ CRATE_AUDIO_GATE
FP_A = [(i * 2654435761) & 0xFFFFFFFF for i in range(170)]
FP_B = [(i * 40503 + 977) & 0xFFFFFFFF for i in range(170)]


class Gate(Base):
    FLAGS = dict(BSF_ON, AUDIO_GATE=True)

    def scan1(self, ex=None, fp=FP_A, secs=31.9, **kw):
        """A phone-fetched scan of the reel finishes (its clip print was taken in phase 1)."""
        S._gate_fp_keep(REEL, list(fp), secs)
        r = answer(ex if ex is not None else crown(fig=100), _phone_fetched=True, **kw)
        S._vid_put(REEL, r, dict(BASE))
        return r

    def src(self, phone=True):
        return {"phone_fetched": phone, "audio": None}

    def gate(self, fp, secs=31.9, phone=True, res=None):
        real = S._clip_print
        S._clip_print = lambda src: (list(fp), secs)
        try:
            cur = res or {"thumb": "https://scontent.cdninstagram.com/second-read.jpg",
                          "handle": "second_reader", "desc": "caption from this read",
                          "credit": "original sound", "peaks": [0.3], "clip_secs": secs}
            return S._gate_try(OTHER_KEY, VK, self.src(phone), cur)
        finally:
            S._clip_print = real

    def test_confirmed_answer_is_gated_not_shared_before_the_audio_check(self):
        self.scan1()
        g = S.GATE_STORE[VK]
        self.assertEqual((g["kind"], g["ttl"]), ("vid", VC.VID_TTL_S))
        for k in ("thumb", "handle", "desc", "credit", "peaks", "clip_secs", "_phone_fetched"):
            self.assertNotIn(k, g["res"], k)                  # the first read's display fields
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertIsNone(S._answer_get(OTHER_KEY, OTHER_KEY, "base"))   # no early replay
        self.assertEqual(disk("gate"), [VK])
        self.assertEqual(tlog("gate_store")[-1]["kind"], "vid")

    def test_same_audio_replays_with_this_reads_display_fields(self):
        self.scan1()
        hit, _ = self.gate(FP_A)
        full = hit["full"]
        self.assertTrue(full["gate_hit"] and full["vid_hit"] and full["replay"])
        self.assertEqual(full["handle"], "second_reader")
        self.assertEqual(full["desc"], "caption from this read")
        self.assertEqual(full["exact"]["url"], SC)
        self.assertTrue(full.get("_phone_fetched"))           # this read was the phone's too
        self.assertIn(VK, S._RECENT)                          # a check mark can lock it
        self.assertTrue(tlog("gate_check")[-1]["ok"])

    def test_planted_audio_never_reaches_the_real_reel(self):
        self.scan1(fp=FP_B)                                    # built on another reel's video
        hit, pr = self.gate(FP_A)                              # the real reel's audio
        self.assertIsNone(hit)
        self.assertEqual(pr[0], FP_A)                          # its print is reused, not redone
        self.assertFalse(tlog("gate_check")[-1]["ok"])
        # and the next real answer replaces the planted row (different audio)
        self.scan1(crown(url=SC2, fig=90), fp=FP_A)
        self.assertEqual(S.GATE_STORE[VK]["res"]["exact"]["url"], SC2)

    def test_same_audio_weaker_answer_never_downgrades(self):
        self.scan1(crown(fig=100))
        self.scan1(crown(url=SC2, fig=90))
        self.assertEqual(S.GATE_STORE[VK]["res"]["exact"]["url"], SC)
        self.assertEqual(tlog("gate_skip")[-1]["why"], "stored_stands")

    def test_length_mismatch_fails_closed(self):
        self.scan1()
        self.assertIsNone(self.gate(FP_A, secs=40.0)[0])
        self.assertIsNone(self.gate(FP_A, secs=None)[0])

    def test_a_server_read_that_matches_promotes_it(self):
        self.scan1()
        hit, _ = self.gate(FP_A, phone=False)
        self.assertIsNotNone(hit)
        self.assertNotIn(VK, S.GATE_STORE)
        e = S.VID_CACHE[VK]
        self.assertTrue(e["res"]["audio_proven"])
        self.assertEqual(disk("gate"), [])
        nxt = S._answer_get(OTHER_KEY, OTHER_KEY, "find")      # now at once, no fetch
        self.assertTrue(nxt.get("vid_hit"))

    def test_base_reply_shapes_like_a_real_base(self):
        self.scan1()
        hit, _ = self.gate(FP_A)
        tok = S._IN_BASE.set(True)
        try:
            bv = S._gate_reply(OTHER_KEY, hit, time.time() - 2.0)
        finally:
            S._IN_BASE.reset(tok)
        self.assertTrue(bv["edits_pending"] and bv["gate_hit"])
        self.assertIsNone(bv.get("exact"))
        self.assertEqual(bv["handle"], "second_reader")
        full = S._answer_get(OTHER_KEY, OTHER_KEY, "edits")
        self.assertEqual(full["exact"]["url"], SC)
        # outside a /base the whole answer comes back
        hit2, _ = self.gate(FP_A)
        self.assertEqual(S._gate_reply(OTHER_KEY, hit2, time.time())["exact"]["url"], SC)

    def test_owner_check_on_a_gated_replay_locks_it(self):
        S.CHECK_TRUSTED_ONLY = True
        self.scan1()
        self.gate(FP_A)
        why = S._check_lock({"kind": "result", "verdict": "right", "url": OTHER_KEY,
                             "crown_url": SC, "guess_song": "Struggle (Slowed)"}, owner="roham")
        self.assertEqual(why, "owner_locked_recent")
        self.assertTrue(S.VID_CACHE[VK]["res"]["owner_locked"])
        self.assertNotIn("soft_cache", S.VID_CACHE[VK]["res"])

    def test_phone_named_still_needs_the_servers_vouch(self):
        weak = crown(url=SC2, title="sad edit audio 2024", fig=60, core=0.97, fp=0.71)
        self.scan1(weak, _phone_named=True)
        self.assertNotIn(VK, S.GATE_STORE)
        self.assertTrue(tlog("gate_skip")[-1]["why"].startswith("phone_"))
        vouch = crown(url=SC, title="onimanxd - Struggle - Slowed", fig=90, fp=0.8349)
        self.scan1(weak, rows=[vouch], _phone_named=True, art="https://evil.example.net/a.jpg")
        g = S.GATE_STORE[VK]["res"]
        self.assertEqual(g["phone_vouch"], "pool")
        self.assertIsNone(g.get("art"))                        # phone art scrubbed

    def test_unsure_phone_fetched_answer_is_gated_soft_with_best_so_far_only(self):
        self.scan1(None, unsure=True)
        self.assertEqual(S.GATE_STORE[VK]["kind"], "soft")
        self.assertEqual(S.GATE_STORE[VK]["ttl"], 43200.0)
        hit, _ = self.gate(FP_A)
        self.assertTrue(hit["full"]["soft_hit"])
        self.assertNotIn("vid_hit", hit["full"])
        S.GATE_STORE.clear()
        S.BEST_SO_FAR = False
        self.scan1(None, unsure=True)
        self.assertNotIn(VK, S.GATE_STORE)

    def test_no_print_no_gate(self):
        r = answer(crown(fig=100), _phone_fetched=True)
        S._vid_put(REEL, r, dict(BASE))
        self.assertNotIn(VK, S.GATE_STORE)
        self.assertEqual(tlog("gate_skip")[-1]["why"], "no_print")

    def test_x_admin_correction_and_expiry_drop_it(self):
        self.scan1()
        S._x_drop({"kind": "result", "verdict": "wrong", "url": OTHER_KEY, "crown_url": "x"})
        self.assertNotIn(VK, S.GATE_STORE)                    # any X on the reel
        self.assertEqual(disk("gate"), [])
        self.scan1()
        S._admin_delete(VK)
        self.assertNotIn(VK, S.GATE_STORE)
        self.scan1()
        CX._write_entries([{"url": REEL, "right_url": SC2, "added_at": time.time()}], CX.PATH)
        S.CORR.poll(force=True)
        self.assertNotIn(VK, S.GATE_STORE)
        os.remove(CX.PATH)
        S.CORR.poll(force=True)
        self.scan1()
        S.GATE_STORE[VK]["t"] -= VC.VID_TTL_S + 1
        self.assertFalse(S._gate_has(VK))
        self.assertIsNone(self.gate(FP_A)[0])
        self.assertNotIn(VK, S.GATE_STORE)

    def test_a_deploy_keeps_it(self):
        self.scan1()
        self.deploy()
        self.assertIn(VK, S.GATE_STORE)
        self.assertIsNotNone(self.gate(FP_A)[0])
        self.assertEqual(tlog("persist_cache_load")[-1]["gate"], 1)

    def test_a_server_read_answer_replaces_the_gated_one(self):
        self.scan1()
        self.assertTrue(S._vid_put(REEL, answer(crown(fig=90)), dict(BASE)))
        self.assertNotIn(VK, S.GATE_STORE)


# ------------------------------------------------------------------ the gate on real audio
SR = 22050


def _song(seed, secs=30.0):
    import numpy as np
    rng = np.random.RandomState(seed)
    n = int(secs * SR)
    x = np.zeros(n)
    t = 0.0
    while t < secs:
        root = 45 + int(rng.choice([0, 2, 3, 5, 7, 8, 10])) + 12 * int(rng.randint(0, 2))
        dur = 0.5 * int(rng.choice([1, 2]))
        i0, i1 = int(t * SR), min(n, int((t + dur) * SR))
        tt = np.arange(i1 - i0) / float(SR)
        env = np.exp(-tt * 2.5)
        for m in (root, root + 3 + int(rng.randint(0, 2)), root + 7, root + 12):
            f = 440.0 * 2 ** ((m - 69) / 12.0)
            x[i0:i1] += 0.2 * env * np.sin(2 * np.pi * f * tt)
        t += dur
    k = 0.0
    while k < secs:
        i0 = int(k * SR)
        L = min(n - i0, int(0.12 * SR))
        tt = np.arange(L) / float(SR)
        x[i0:i0 + L] += 0.5 * np.exp(-tt * 30) * np.sin(2 * np.pi * (60 + 80 * np.exp(-tt * 40)) * tt)
        k += 0.5
    return x / (np.max(np.abs(x)) + 1e-9) * 0.8


def _wav(path, x):
    import numpy as np
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


@unittest.skipUnless(HAVE_FP, "fpcalc / ffmpeg not installed")
class GateOnAudio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp(dir=TMP)
        a = os.path.join(cls.d, "a.wav")
        _wav(a, _song(1))
        _wav(os.path.join(cls.d, "b.wav"), _song(2))

        def ff(out, *args):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", a] + list(args) + [out], check=True)
        ff(os.path.join(cls.d, "a.m4a"), "-c:a", "aac", "-b:a", "64k")
        ff(os.path.join(cls.d, "a_late.wav"), "-af", "adelay=120")
        ff(os.path.join(cls.d, "a_bass.wav"), "-af", "bass=g=12")
        ff(os.path.join(cls.d, "a_slow.wav"), "-af", "atempo=0.85")

    def p(self, name):
        return S._clip_print({"audio": os.path.join(self.d, name)})

    def test_same_audio_matches_another_edit_does_not(self):
        fa, sa = self.p("a.wav")
        self.assertTrue(fa and sa)
        for name, want in (("a.m4a", True), ("a_late.wav", True), ("a_bass.wav", False),
                           ("a_slow.wav", False), ("b.wav", False)):
            fb, sb = self.p(name)
            ok, sc = VC.gate_match(fa, sa, fb, sb, S.GATE_MIN, S.GATE_DSECS)
            self.assertEqual(ok, want, "%s scored %.3f" % (name, sc))


@unittest.skipUnless(HAVE_FP, "fpcalc / ffmpeg not installed")
class GatePhase1(Base):
    """The real /base path (identify_base -> _p1 -> _phase1) with get_source stubbed to a local
    clip: a gated hit answers before any Shazam probe, and its /edits comes from the replay slot."""
    FLAGS = dict(BSF_ON, AUDIO_GATE=True)

    def setUp(self):
        super().setUp()
        self.d = tempfile.mkdtemp(dir=TMP)
        self.wav = os.path.join(self.d, "clip.wav")
        _wav(self.wav, _song(3))
        self._real = (S._get_source_noted, S.E.settle_source, S.E.FingerprintJob, S.E.fingerprint,
                      S._FS._shazam_server, S.E.shazam)

        def boom(*a, **k):
            raise AssertionError("a Shazam probe was started")
        S.E.FingerprintJob = boom            # the early sweep
        S.E.fingerprint = boom               # the sweep itself (raises before any call is made)
        S._FS._shazam_server = boom          # and every probe, should anything reach one
        S.E.shazam = boom
        S.E.settle_source = lambda src: False
        import socket
        self._sock = (socket.socket.connect, socket.create_connection)

        def no_net(*a, **k):
            raise AssertionError("network used")
        socket.socket.connect = no_net       # nothing in this class may leave the machine
        socket.create_connection = no_net

    def tearDown(self):
        import socket
        socket.socket.connect, socket.create_connection = self._sock
        (S._get_source_noted, S.E.settle_source, S.E.FingerprintJob, S.E.fingerprint,
         S._FS._shazam_server, S.E.shazam) = self._real
        super().tearDown()

    def stub_source(self, phone=True):
        tmp = tempfile.mkdtemp(dir=self.d)
        shutil.copy(self.wav, os.path.join(tmp, "a.wav"))
        src = {"platform": "instagram", "audio": os.path.join(tmp, "a.wav"), "tmp": tmp,
               "is_original": True, "credit_is_audio": True, "desc": "caption from this read",
               "handle": "second_reader", "thumb": "https://scontent.cdninstagram.com/2.jpg",
               "credit_title": None, "credit_author": None, "phone_fetched": phone}
        S._get_source_noted = lambda url, key: dict(src)
        return src

    def test_gated_hit_on_the_real_base_path_spends_no_shazam_call(self):
        fp, secs = S._clip_print({"audio": self.wav})
        S._gate_fp_keep(REEL, fp, secs)
        S._vid_put(REEL, answer(crown(fig=100), _phone_fetched=True), dict(BASE))
        self.assertIn(VK, S.GATE_STORE)
        self.stub_source(phone=True)
        t0 = time.time()
        b = S.identify_base(OTHER_KEY)
        took = time.time() - t0
        self.assertTrue(b.get("gate_hit") and b.get("edits_pending") and b.get("replay"), b)
        self.assertEqual(b.get("handle"), "second_reader")
        self.assertIsNone(b.get("exact"))
        full = S.identify_edits(OTHER_KEY)
        self.assertEqual(full["exact"]["url"], SC)
        self.assertEqual(tlog("scan_path")[-1]["path"], "gate")
        self.assertLess(took, 5.0)
        print("\n  gated /base on the Mac: %.2f s (print, compare, replay; get_source stubbed)" % took)

    def test_different_audio_falls_through_to_a_normal_scan(self):
        S._gate_fp_keep(REEL, list(FP_B), 30.0)
        S._vid_put(REEL, answer(crown(fig=100), _phone_fetched=True), dict(BASE))
        self.stub_source(phone=True)
        with self.assertRaises(AssertionError):            # it went on to Shazam: the stub fired
            S.identify_base(OTHER_KEY)
        self.assertFalse(tlog("gate_check")[-1]["ok"])


# ------------------------------------------------------------------ vidcache helpers
class Helpers(unittest.TestCase):
    def test_expired_honours_an_entry_ttl(self):
        now = time.time()
        self.assertFalse(VC.expired({"t": now - 100, "ttl": 200}, now))
        self.assertTrue(VC.expired({"t": now - 300, "ttl": 200}, now))
        self.assertTrue(VC.expired({"t": now - VC.SOFT_TTL_S - 1, "soft": True}, now))
        self.assertFalse(VC.expired({"t": now - 100, "ttl": True}, now))   # a bool is no ttl

    def test_overlap_is_symmetric_and_finds_a_shift(self):
        a = FP_A
        b = [0x0F0F0F0F] * 3 + FP_A[:-3]
        self.assertEqual(VC.gate_overlap(a, a), 1.0)
        self.assertAlmostEqual(VC.gate_overlap(a, b), VC.gate_overlap(b, a))
        self.assertEqual(VC.gate_overlap(a, b), 1.0)
        self.assertLess(VC.gate_overlap(a, b, shift=0), 0.9)
        self.assertEqual(VC.gate_overlap([], a), 0.0)
        self.assertEqual(VC.gate_overlap(["x"], a), 0.0)


# ------------------------------------------------------------------ (b) ZERO_BUSY on the week's busy asks
class BusyReplay(unittest.TestCase):
    def test_six_of_seven_timeout_busy_asks_have_no_open_stall_under_zero_busy(self):
        self.assertTrue(FS.ZERO_BUSY)
        with open(os.path.join(HERE, "testdata", "cachebusy", "busy_timeouts_1211_1215.json")) as f:
            cases = json.load(f)
        self.assertEqual(len(cases), 7)
        opened = {}
        for c in cases:
            sc = {"timeouts": 0}
            for kind, off, rate, _hit in c["events"]:
                if kind == "to":
                    sc["timeouts"] += 1
                    FS._window_stalled(sc, (off, rate))
                else:
                    FS._window_answered(sc, (off, rate))
            self.assertGreater(sc["timeouts"], 0)              # each one stalled (the old rule)
            self.assertFalse(any(e[3] for e in c["events"]))   # and Shazam named nothing
            opened[c["at"]] = FS.open_timeouts(sc)
        self.assertEqual(sum(1 for v in opened.values() if v == 0), 6, opened)
        self.assertEqual(opened["2026-12-15 05:34:44 UTC"], 1)     # its quiet retry: 0


if __name__ == "__main__":
    unittest.main(verbosity=1)
