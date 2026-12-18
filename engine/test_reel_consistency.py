"""ONE REEL, ONE BEST ANSWER (2026-12-10). Offline tests: no HTTP server, no scan, no Shazam,
no network. Fake payloads go straight into server.py's stores.

The case: ig:Dgt_4yINZ5f (UdieNnx - AKAI super slowed) crowned SoundCloud arala1320 at figure
100 at 23:18 UTC 12-09 and YouTube Y9PFExaF1xY at figure 90 at 00:06 UTC 12-10. Both live scans
logged vid_skip why=phone_named, so the first answer was never stored anywhere.

Proves: a proven crown (phone-named too) survives a deploy; never downgrade; a stronger answer
replaces; a correction wins; an X clears; ?nocache=1 bypasses the hold; a user's check mark
locks the answer that user saw (and an X clears that lock).

OWNER LOCK (2026-12-11): only a check mark from an owner (Roham, Konnor: owners.py, the addify_o
cookie) locks an answer, for good: it never expires, survives deploys and an epoch bump, holds
even for an unsure or phone-named answer the store would not keep (ig:DfU5PIKCL-K, vid_skip
why=phone_named phone_why=not_proven, ran the full 45 s on every repeat scan), and only an
owner's X, a correction or an admin delete clears it. Anyone else's check mark is a vote: normal
TTL, a stronger answer replaces it, any X clears it. CRATE_OWNER_LOCK=0 is the 12-10 behaviour.
run: /usr/bin/python3 test_reel_consistency.py"""
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="reelcons.")
import atexit                # noqa: E402
import shutil                # noqa: E402
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "CRATE_DATA_DIR": TMP,
                   "CRATE_PERSIST_CACHE": "1", "CRATE_PERSIST_DIR": os.path.join(TMP, "store"),
                   "PORT": "8991", "ADDIFY_X_ALERT": "0",
                   "CRATE_TIMING": os.path.join(TMP, "tlog.jsonl")})
sys.path.insert(0, HERE)
import corrections as CX   # noqa: E402
import server as S          # noqa: E402

S.CORR.poll_s = 0
REEL = "https://www.instagram.com/reel/Dgt_4yINZ5f/"
REEL_TRACKED = "https://www.instagram.com/reel/Dgt_4yINZ5f/?igsh=MWx4c3RyYWNr&utm_source=ig_web"
VK = "ig:Dgt_4yINZ5f"
SC = "https://soundcloud.com/arala1320/udiennx-akai-super-slowed"
YT = "https://www.youtube.com/watch?v=Y9PFExaF1xY"
TITLE = "UdieNnx - AKAI (Super Slowed + Reverb)"


def answer(url=SC, fig=100, phone=False, secs=41.2, **kw):
    r = {"result": "found", "url": REEL, "vkey": VK, "base_song": "AKAI",
         "base_artist": "UdieNnx", "speed": "slowed ~0.80x", "edits_pending": False,
         "exact": {"url": url, "title": TITLE, "core": 1.0, "fp": 0.88, "fig": fig},
         "candidates": [{"url": url, "title": TITLE, "fig": fig}], "hunted": True,
         "secs": secs, "art": "https://is1-ssl.mzstatic.com/image/thumb/akai.jpg",
         "shazam": "https://www.shazam.com/track/123/akai"}
    if phone:
        r["_phone_named"] = True
    r.update(kw)
    return r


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


def stored():
    return ((S.VID_CACHE.get(VK) or {}).get("res") or {})


def crown_of(r):
    return ((r or {}).get("exact") or {}).get("url")


def fb(verdict, crown, url=REEL_TRACKED, kind="result", song="AKAI", owner=None):
    return S.record_feedback({"kind": kind, "url": url, "verdict": verdict,
                              "guess_song": song, "guess_artist": "UdieNnx",
                              "crown_title": TITLE, "crown_url": crown}, owner=owner)


class owner_lock_off(object):
    """CRATE_OWNER_LOCK=0 for the block: every user's check mark locks (2026-12-10)."""
    def __enter__(self):
        S.OWNER_LOCK_ON = False

    def __exit__(self, *a):
        S.OWNER_LOCK_ON = True


class Base(unittest.TestCase):
    def setUp(self):
        # OWNERS ONLY (2026-12-17): this suite covers the 2026-12-11 vote, which now runs only with
        # CRATE_CHECK_TRUSTED_ONLY=0; the default (a stranger's tick is feedback only) is in
        # test_cache_1217.py
        self._trusted = S.CHECK_TRUSTED_ONLY
        S.CHECK_TRUSTED_ONLY = False
        for d in (S.CACHE, S._FAIL_AT, S.SOUND_CACHE, S.VID_CACHE, S.SHORT_MAP, S._REPLAY,
                  S._RECENT, S.SESSIONS):
            d.clear()
        if os.path.exists(CX.PATH):
            os.remove(CX.PATH)
        S.CORR.poll(force=True)
        self._ff, self._dead = S.E._fast_full, S._source_is_dead
        S.E._fast_full = self._no_net
        S._source_is_dead = lambda u: False

    def tearDown(self):
        S.E._fast_full, S._source_is_dead = self._ff, self._dead
        S.CHECK_TRUSTED_ONLY = self._trusted

    @staticmethod
    def _no_net(u):
        raise AssertionError("network used for %s" % u)

    def deploy(self):
        """A deploy: new code md5 (url rows go), RAM emptied, the store reloaded from disk."""
        real = S._disk_epoch
        try:
            S._disk_epoch = lambda: "a-new-build-%f" % time.time()
            with S._DISK_LOCK:
                if S._DISK["db"] is not None:
                    S._DISK["db"].close()
                S._DISK["db"] = None
            for d in (S.CACHE, S.VID_CACHE, S.SHORT_MAP, S._RECENT):
                d.clear()
            S._disk_load()
        finally:
            S._disk_epoch = real
            with S._DISK_LOCK:
                S._DISK["db"].close()
                S._DISK["db"] = None


class Proven(Base):
    def test_reel_key_ignores_tracking(self):
        self.assertEqual(S.VC.vkey_of(REEL_TRACKED), VK)
        self.assertEqual(S.VC.vkey_of("https://instagram.com/reels/Dgt_4yINZ5f"), VK)

    def test_proven_means_figure_100(self):
        self.assertTrue(S._proven(answer()))
        self.assertFalse(S._proven(answer(YT, fig=90)))
        self.assertFalse(S._proven(answer(crown_is_source=True)))
        self.assertFalse(S._proven(answer(unsure=True)))

    def test_phone_named_proven_crown_is_now_stored(self):
        r = answer(phone=True)
        self.assertTrue(S._vid_put(REEL, r, {"art": "https://evil.example/x.png",
                                             "shazam": "https://evil.example/"}))
        self.assertEqual(tlog("vid_store")[-1]["why"], "phone_proven")
        self.assertTrue(stored()["phone_proven"])
        self.assertEqual(crown_of(stored()), SC)
        self.assertIsNone(S.VID_CACHE[VK]["base"]["art"])        # scrubbed
        self.assertIsNone(S.VID_CACHE[VK]["base"]["shazam"])

    def test_phone_named_weaker_answer_still_not_stored(self):
        # wave 2 (CRATE_PHONE_FIG90): a figure-90 crown whose title vouches is kept, scrubbed and
        # unlocked; below figure 90 a phone-named answer still stays on the phone
        self.assertFalse(S._vid_put(REEL, answer(YT, fig=80, phone=True)))
        self.assertEqual(tlog("vid_skip")[-1]["why"], "phone_named")
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertTrue(S._vid_put(REEL, answer(YT, fig=90, phone=True)))
        self.assertEqual(tlog("vid_store")[-1]["why"], "phone_fig90")
        self.assertFalse(S._locked(stored()))

    def test_phone_named_crown_must_name_the_song(self):
        r = answer(phone=True, base_song="Some Other Song")
        self.assertFalse(S._vid_put(REEL, r))
        self.assertEqual(tlog("vid_skip")[-1]["phone_why"], "crown_not_song")
        r = answer(phone=True, base_artist="Somebody Else")
        self.assertFalse(S._vid_put(REEL, r))
        self.assertEqual(tlog("vid_skip")[-1]["phone_why"], "crown_not_artist")

    def test_phone_scrubs_links_off_trusted_hosts(self):
        r = answer(phone=True, art="https://evil.example/a.png", shazam="javascript:alert(1)")
        self.assertTrue(S._vid_put(REEL, r))
        self.assertIsNone(stored()["art"])
        self.assertIsNone(stored()["shazam"])
        self.assertNotIn("_phone_named", stored())

    def test_survives_a_deploy(self):
        S._vid_put(REEL, answer(phone=True))
        S._cache_put(REEL, answer())          # (url rows: these go on a deploy)
        self.deploy()
        self.assertNotIn(REEL, S.CACHE)
        self.assertIn(VK, S.VID_CACHE)
        for link in (REEL, REEL_TRACKED):
            got = S._answer_get(link.split("?")[0], link, "find")
            self.assertEqual(crown_of(got), SC)
            self.assertEqual(got["exact"]["fig"], 100)


class NeverDowngrade(Base):
    def test_weaker_put_does_not_replace(self):
        S._vid_put(REEL, answer(phone=True))
        r = answer(YT, fig=90, secs=50.0)
        self.assertFalse(S._vid_put(REEL, r))
        self.assertEqual(tlog("vid_skip")[-1]["why"], "stored_stands")
        self.assertFalse(r["vid_ok"])
        self.assertEqual(crown_of(stored()), SC)

    def test_equal_proven_keeps_the_first(self):
        S._vid_put(REEL, answer())
        other = "https://soundcloud.com/someone-else/akai-super-slowed"
        self.assertFalse(S._vid_put(REEL, answer(other, secs=33.0)))
        self.assertEqual(crown_of(stored()), SC)

    def test_weaker_hunt_is_answered_with_the_stored_one(self):
        S._vid_put(REEL, answer(phone=True))
        fresh = answer(YT, fig=90, secs=50.0)
        held = S._hold_best({"key": REEL, "correction": None, "forced": False}, fresh)
        self.assertIsNotNone(held)
        self.assertEqual(crown_of(held), SC)
        self.assertTrue(held["held"] and held["vid_hit"])
        self.assertEqual(tlog("proven_hold")[-1]["new"], YT)
        # the held answer is a replay: saving it again changes nothing
        self.assertFalse(S._vid_put(REEL, held))

    def test_weaker_url_row_yields_to_the_store(self):
        S._vid_put(REEL, answer(phone=True))
        S.CACHE[REEL] = answer(YT, fig=90)         # e.g. a tester's nocache rescan
        got = S._answer_get(REEL, REEL, "find")
        self.assertEqual(crown_of(got), SC)
        self.assertEqual(tlog("cache_skip")[-1]["why"], "weaker_than_vid")

    def test_unstore_of_a_weaker_hunt_keeps_the_stored_row(self):
        S._vid_put(REEL, answer())
        S._unstore(REEL, answer(YT, fig=90, secs=50.0))
        self.assertEqual(crown_of(stored()), SC)
        S._unstore(REEL, S._hold_best({"key": REEL}, answer(YT, fig=90)))
        self.assertEqual(crown_of(stored()), SC)

    def test_stronger_replaces(self):
        r90 = answer(YT, fig=90, secs=50.0)
        self.assertTrue(S._vid_put(REEL, r90))
        self.assertEqual(crown_of(stored()), YT)
        self.assertIsNone(S._hold_best({"key": REEL}, answer()))   # stronger: not held
        self.assertTrue(S._vid_put(REEL, answer()))
        self.assertEqual(crown_of(stored()), SC)

    def test_flag_off_restores_old_behaviour(self):
        S._vid_put(REEL, answer())
        S.PROVEN_ON = False
        try:
            self.assertIsNone(S._hold_best({"key": REEL}, answer(YT, fig=90)))
            self.assertTrue(S._vid_put(REEL, answer(YT, fig=90, secs=50.0)))
            self.assertFalse(S._vid_put(REEL, answer(phone=True, secs=2.0)))
        finally:
            S.PROVEN_ON = True
        self.assertEqual(crown_of(stored()), YT)


class Corrections(Base):
    def test_correction_result_replaces_a_proven_row(self):
        S._vid_put(REEL, answer())
        c = answer(YT, fig=90, from_correction=True, correction={"url": YT, "ok": True})
        self.assertIsNone(S._hold_best({"key": REEL, "correction": {"right_url": YT}}, c))
        self.assertTrue(S._vid_put(REEL, c))
        self.assertEqual(crown_of(stored()), YT)
        # and a later uncorrected proven scan cannot take it back
        self.assertFalse(S._vid_put(REEL, answer(secs=9.0)))
        self.assertEqual(crown_of(stored()), YT)

    def test_new_correction_drops_the_stored_proven_row(self):
        S._vid_put(REEL, answer())
        CX._write_entries([{"url": REEL, "right_url": YT, "added_at": time.time()}], CX.PATH)
        S.CORR.poll(force=True)
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertIsNone(S._answer_get(REEL, REEL, "find"))


class XMark(Base):
    def test_x_on_the_stored_crown_clears_it(self):
        S._vid_put(REEL, answer(phone=True))
        S._cache_put(REEL, answer())
        fb("wrong", SC)
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertNotIn(REEL, S.CACHE)
        self.assertEqual(tlog("x_drop")[-1]["vid"], 1)
        self.assertIsNone(S._answer_get(REEL, REEL, "find"))

    def test_x_on_another_answer_keeps_the_stored_crown(self):
        S._vid_put(REEL, answer())
        fb("wrong", YT)
        self.assertEqual(crown_of(stored()), SC)

    def test_x_cleared_row_can_be_replaced(self):
        S._vid_put(REEL, answer())
        fb("wrong", SC)
        self.assertTrue(S._vid_put(REEL, answer(YT, fig=90, secs=50.0)))
        self.assertEqual(crown_of(stored()), YT)


class NoCache(Base):
    def test_nocache_hunt_is_shown_fresh_but_never_downgrades_the_store(self):
        S._vid_put(REEL, answer())
        fresh = answer(YT, fig=90, secs=50.0)
        self.assertIsNone(S._hold_best({"key": REEL, "forced": True}, fresh))
        self.assertFalse(S._vid_put(REEL, fresh))
        self.assertEqual(crown_of(stored()), SC)

    def test_nocache_drop_still_skips_the_url_and_sound_layers(self):
        S._cache_put(REEL, answer())
        S._cache_drop(REEL)
        self.assertNotIn(REEL, S.CACHE)
        self.assertIn(REEL, S._NO_SOUND_CACHE)
        S._NO_SOUND_CACHE.discard(REEL)


class CheckMark(Base):
    def test_check_locks_the_stored_answer(self):
        with owner_lock_off():                       # 2026-12-10: anyone's check mark locks
            S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
            fb("right", YT)
            self.assertTrue(stored()["user_locked"])
            self.assertEqual(tlog("check_lock")[-1]["why"], "locked_stored")
            # a proven crown found later does NOT replace an answer a user confirmed
            self.assertFalse(S._vid_put(REEL, answer()))
            self.assertIsNotNone(S._hold_best({"key": REEL}, answer()))
            self.assertEqual(crown_of(stored()), YT)

    def test_a_users_vote_keeps_the_answer_but_a_stronger_one_replaces_it(self):
        S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
        fb("right", YT)                              # not an owner
        self.assertTrue(stored()["user_locked"])
        self.assertNotIn("owner_locked", stored())
        self.assertEqual(tlog("check_lock")[-1]["why"], "locked_stored")
        # an equal answer does not replace a voted one, a stronger (proven) one does
        self.assertFalse(S._vid_put(REEL, answer(YT, fig=90, secs=7.0)))
        self.assertIsNone(S._hold_best({"key": REEL}, answer()))
        self.assertTrue(S._vid_put(REEL, answer()))
        self.assertEqual(crown_of(stored()), SC)

    def test_check_lock_survives_a_deploy_and_an_unsure_flag(self):
        with owner_lock_off():
            S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
            fb("right", YT)
            stored()["unsure"] = True                # would be dropped on read if not locked
            S._vid_disk(VK, S.VID_CACHE[VK])
            self.deploy()
            got = S._answer_get(REEL, REEL, "find")
            self.assertEqual(crown_of(got), YT)
            self.assertTrue(got["user_locked"])

    def test_a_users_vote_never_keeps_an_unsure_answer(self):
        S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
        fb("right", YT)
        stored()["unsure"] = True
        S._vid_disk(VK, S.VID_CACHE[VK])
        self.deploy()
        self.assertIsNone(S._answer_get(REEL, REEL, "find"))
        self.assertNotIn(VK, S.VID_CACHE)

    def test_check_on_an_unstored_phone_answer_stores_it_locked(self):
        r = answer(YT, fig=80, phone=True, art="https://evil.example/a.png")
        self.assertFalse(S._vid_put(REEL, r))           # phone-named, under figure 90: not stored
        self.assertNotIn(VK, S.VID_CACHE)
        fb("right", YT)
        self.assertEqual(tlog("check_lock")[-1]["why"], "locked_recent")
        self.assertEqual(crown_of(stored()), YT)
        self.assertTrue(stored()["user_locked"] and stored()["phone_proven"])
        self.assertIsNone(stored()["art"])

    def test_check_on_a_phone_answer_whose_crown_does_not_vouch_is_refused(self):
        S._vid_put(REEL, answer(YT, fig=90, phone=True, base_song="Not Akai At All"))
        fb("right", YT, song="Not Akai At All")
        self.assertTrue(tlog("check_lock")[-1]["why"].startswith("phone_"))
        self.assertNotIn(VK, S.VID_CACHE)

    def test_check_without_a_crown_locks_the_song_answer(self):
        r = answer(exact=None, candidates=[], secs=12.0)
        S._vid_put(REEL, r)
        fb("right", "")
        self.assertTrue(stored()["user_locked"])

    def test_check_never_unlocks_a_different_locked_row(self):
        S._vid_put(REEL, answer())                       # proven SC
        S._recent_put(VK, answer(YT, fig=90, secs=50.0))  # someone saw YT (a nocache rescan)
        fb("right", YT)
        self.assertEqual(tlog("check_lock")[-1]["why"], "other_locked_stands")
        self.assertEqual(crown_of(stored()), SC)

    def test_check_names_only_an_answer_this_server_gave(self):
        fb("right", "https://soundcloud.com/attacker/anything")
        self.assertEqual(tlog("check_lock")[-1]["why"], "not_seen")
        self.assertNotIn(VK, S.VID_CACHE)

    def test_x_from_any_user_clears_a_check_lock(self):
        S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
        fb("right", YT)
        fb("wrong", YT)
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertTrue(S._vid_put(REEL, answer()))
        self.assertEqual(crown_of(stored()), SC)


# ------------------------------------------------------------------ OWNER LOCK (2026-12-11)
import hashlib              # noqa: E402
import io                   # noqa: E402
import owners as OWN        # noqa: E402

CODE_R = "addify-owner-" + "R" * 43           # test codes only; live ones are random
CODE_K = "addify-owner-" + "k" * 43
OWNER_ENV = {"ADDIFY_OWNER_KEYS": "roham:%s,konnor:%s" % (
    hashlib.sha256(CODE_R.encode()).hexdigest(), hashlib.sha256(CODE_K.encode()).hexdigest())}
REEL2 = "https://www.instagram.com/reel/DfU5PIKCL-K/"
VK2 = "ig:DfU5PIKCL-K"


def answer2(**kw):
    """ig:DfU5PIKCL-K as live logged it: phone-named, closest version at figure 90, its crown's
    title does not name the phone's song (phone_why=not_proven, never stored)."""
    r = answer(YT, fig=90, phone=True, vkey=VK2, secs=45.3,
               base_song="Paper Planes", base_artist="M.I.A.")
    r["url"] = REEL2
    r.update(kw)
    return r


def answer_for(reel, vk, crown=SC, **kw):
    r = answer(crown, vkey=vk, **kw)
    r["url"] = reel
    return r


def stored2():
    return ((S.VID_CACHE.get(VK2) or {}).get("res") or {})


class FakeH(object):
    """Just enough of a request handler for owners.who and H._owner_activate."""
    _send = S.H._send
    def __init__(self, cookie="", xfp="https"):
        self.headers = {"Cookie": cookie, "X-Forwarded-Proto": xfp}
        self.out = io.BytesIO()
        self.sent = []

    def send_response(self, code):
        self.sent.append(("status", code))

    def send_header(self, k, v):
        self.sent.append((k, v))

    def end_headers(self):
        pass

    @property
    def wfile(self):
        return self.out


class OwnerLock(Base):
    def setUp(self):
        Base.setUp(self)
        OWN.reload(OWNER_ENV)

    def tearDown(self):
        OWN.reload({})
        Base.tearDown(self)

    # --- who is an owner
    def test_owner_is_known_by_the_cookie_only(self):
        self.assertEqual(OWN.who(FakeH("addify_o=" + CODE_R)), "roham")
        self.assertEqual(OWN.who(FakeH("a=1; addify_o=" + CODE_K + "; b=2")), "konnor")
        self.assertIsNone(OWN.who(FakeH("addify_o=addify-owner-" + "x" * 43)))
        self.assertIsNone(OWN.who(FakeH("")))
        OWN.reload({})                                # no keys on the box: nobody is
        self.assertIsNone(OWN.who(FakeH("addify_o=" + CODE_R)))

    def test_search_box_code_sets_the_cookie_and_is_never_logged(self):
        h = FakeH()
        S.H._owner_activate(h, CODE_R)
        hdr = dict(h.sent)
        self.assertIn("addify_o=" + CODE_R, hdr["Set-Cookie"])
        for part in ("HttpOnly", "SameSite=Strict", "Secure", "Max-Age=315360000"):
            self.assertIn(part, hdr["Set-Cookie"])
        body = json.loads(h.out.getvalue())
        self.assertTrue(body["owner"])
        self.assertEqual(tlog("owner_activate")[-1]["owner"], "roham")
        with open(os.environ["CRATE_TIMING"]) as f:
            self.assertNotIn(CODE_R[13:], f.read())
        bad = FakeH()
        S.H._owner_activate(bad, "addify-owner-" + "z" * 43)
        self.assertNotIn("Set-Cookie", dict(bad.sent))
        self.assertNotIn("owner", json.loads(bad.out.getvalue()))
        self.assertTrue(OWN.looks_like_code(CODE_R))
        self.assertFalse(OWN.looks_like_code("addify owner songs"))

    # --- an owner's check mark
    def test_owner_check_on_an_unstored_phone_answer_locks_it(self):
        r = answer2(art="https://evil.example/a.png")
        self.assertFalse(S._vid_put(REEL2, r))        # live: vid_skip why=phone_named
        self.assertEqual(tlog("vid_skip")[-1]["why"], "phone_named")
        # wave 2: a figure-90 crown is asked to vouch, and this one's title does not name the song
        self.assertEqual(tlog("vid_skip")[-1]["phone_why"], "crown_not_song")
        fb("right", YT, url=REEL2, song="Paper Planes")          # a user: refused
        self.assertTrue(tlog("check_lock")[-1]["why"].startswith("phone_"))
        self.assertNotIn(VK2, S.VID_CACHE)
        fb("right", YT, url=REEL2, song="Paper Planes", owner="konnor")
        self.assertEqual(tlog("check_lock")[-1]["why"], "owner_locked_recent")
        self.assertEqual(tlog("check_lock")[-1]["owner"], "konnor")
        self.assertTrue(stored2()["owner_locked"])
        self.assertEqual(stored2()["owner_by"], "konnor")
        self.assertIsNone(stored2()["art"])                       # scrubbed like a proven one
        # the repeat scan answers from the store, no network, no hunt
        t0 = time.time()
        got = S._answer_get(REEL2, REEL2, "find")
        self.assertLess(time.time() - t0, 0.5)
        self.assertEqual(crown_of(got), YT)
        self.assertTrue(got["vid_hit"])

    def test_owner_check_keeps_an_unsure_answer(self):
        r = answer(YT, fig=90, secs=50.0, unsure=True)
        self.assertFalse(S._vid_put(REEL, r))         # unsure: the store refuses it
        fb("right", YT)
        self.assertTrue(tlog("check_lock")[-1]["why"].startswith("vote_unconfirmed_unsure"))
        # wave 2 (CRATE_SOFT_CACHE): only the 30-min RAM copy, never a stored or locked row
        self.assertTrue(S.VID_CACHE[VK].get("soft"))
        self.assertFalse(stored().get("user_locked"))
        fb("right", YT, owner="roham")
        self.assertEqual(tlog("check_lock")[-1]["why"], "owner_locked_recent")
        got = S._answer_get(REEL, REEL, "find")
        self.assertEqual(crown_of(got), YT)
        self.assertTrue(got["unsure"] and got["owner_locked"])

    def test_owner_lock_beats_a_proven_crown_and_a_users_vote(self):
        S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
        fb("right", YT, owner="roham")
        self.assertEqual(tlog("check_lock")[-1]["why"], "owner_locked_stored")
        self.assertFalse(S._vid_put(REEL, answer()))  # a proven crown found later
        self.assertIsNotNone(S._hold_best({"key": REEL}, answer()))
        S._recent_put(VK, answer(secs=3.0))           # another user saw SC and ticks it
        fb("right", SC)
        self.assertEqual(tlog("check_lock")[-1]["why"], "other_locked_stands")
        self.assertEqual(crown_of(stored()), YT)
        S.CACHE[REEL] = answer()                      # a URL row never beats it either
        self.assertEqual(crown_of(S._answer_get(REEL, REEL, "find")), YT)

    def test_owner_check_replaces_a_users_vote_and_a_proven_row(self):
        S._vid_put(REEL, answer())                    # proven SC, voted by a user
        fb("right", SC)
        S._recent_put(VK, answer(YT, fig=90, secs=50.0))   # the owner's nocache rescan saw YT
        fb("right", YT, owner="roham")
        self.assertEqual(tlog("check_lock")[-1]["why"], "owner_locked_recent")
        self.assertEqual(crown_of(stored()), YT)

    def test_first_owner_lock_stands_until_an_owner_x(self):
        S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
        fb("right", YT, owner="roham")
        S._recent_put(VK, answer(secs=3.0))
        fb("right", SC, owner="konnor")
        self.assertEqual(tlog("check_lock")[-1]["why"], "other_locked_stands")
        self.assertEqual(crown_of(stored()), YT)

    # --- X marks
    def test_a_users_x_never_clears_an_owner_lock(self):
        S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
        fb("right", YT, owner="roham")
        fb("wrong", YT)
        fb("pick", YT, kind="correction")
        self.assertEqual(crown_of(stored()), YT)
        self.assertEqual(tlog("x_drop")[-1]["vid"], 0)
        self.assertEqual(tlog("vid_drop")[-1]["kept"], "owner_lock")

    def test_an_owners_x_clears_an_owner_lock(self):
        S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
        fb("right", YT, owner="roham")
        fb("wrong", YT, owner="konnor")
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertEqual(tlog("x_drop")[-1]["owner"], "konnor")
        self.assertTrue(S._vid_put(REEL, answer()))
        self.deploy()
        self.assertEqual(crown_of(stored()), SC)       # gone from disk too

    def test_correction_and_admin_delete_clear_an_owner_lock(self):
        S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
        fb("right", YT, owner="roham")
        S._admin_delete(VK)
        self.assertNotIn(VK, S.VID_CACHE)
        S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
        fb("right", YT, owner="roham")
        CX._write_entries([{"url": REEL, "right_url": SC, "added_at": time.time()}], CX.PATH)
        S.CORR.poll(force=True)
        self.assertNotIn(VK, S.VID_CACHE)

    # --- forever
    def test_owner_lock_never_expires_a_users_vote_does(self):
        S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
        fb("right", YT, owner="roham")
        S._vid_put(REEL2, answer_for(REEL2, VK2))
        fb("right", SC, url=REEL2)                     # a user's vote
        old = time.time() - S.VC.VID_TTL_S - 86400
        for k in (VK, VK2):
            S.VID_CACHE[k]["t"] = old
            S._vid_disk(k, S.VID_CACHE[k])
        self.assertFalse(S.VC.expired(S.VID_CACHE[VK]))
        self.assertTrue(S.VC.expired(S.VID_CACHE[VK2]))
        self.deploy()                                  # the startup purge runs by age
        self.assertIn(VK, S.VID_CACHE)
        self.assertNotIn(VK2, S.VID_CACHE)
        self.assertEqual(crown_of(S._answer_get(REEL, REEL, "find")), YT)

    def test_owner_lock_survives_a_restart_and_an_epoch_bump(self):
        S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
        fb("right", YT, owner="roham")
        S._vid_put(REEL2, answer_for(REEL2, VK2))
        was = S.VC.VID_EPOCH
        try:
            S.VC.VID_EPOCH = "vid2"                    # "drop every saved answer at once"
            self.deploy()
        finally:
            S.VC.VID_EPOCH = was
        self.assertNotIn(VK2, S.VID_CACHE)
        got = S._answer_get(REEL, REEL, "find")
        self.assertEqual(crown_of(got), YT)
        self.assertTrue(got["owner_locked"])

    def test_owner_lock_outlives_dead_page_unstore_shadow_and_eviction(self):
        S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
        fb("right", YT, owner="roham")
        calls = []
        S._source_is_dead = lambda u: calls.append(u) or True
        S.VID_CACHE[VK]["td"] = 0
        self.assertEqual(crown_of(S._answer_get(REEL, REEL, "find")), YT)
        self.assertEqual(calls, [])                    # no dead check on the replay path
        S._unstore(REEL, dict(stored()))
        self.assertFalse(S._vid_drop(VK, "fast_shadow"))
        self.assertIn(VK, S.VID_CACHE)
        was = S.VID_MAX
        try:
            S.VID_MAX = 1
            S.VID_CACHE[VK]["t"] = 1.0                 # the oldest row in RAM
            S._vid_put(REEL2, answer_for(REEL2, VK2))
            S._vid_put("https://www.instagram.com/reel/Zz9/",
                       answer_for("https://www.instagram.com/reel/Zz9/", "ig:Zz9"))
        finally:
            S.VID_MAX = was
        self.assertIn(VK, S.VID_CACHE)

    # --- kill switch
    def test_kill_switch_makes_an_owner_tick_an_ordinary_lock(self):
        with owner_lock_off():
            S._vid_put(REEL, answer(YT, fig=90, secs=50.0))
            fb("right", YT, owner="roham")
            self.assertTrue(stored()["user_locked"])
            self.assertNotIn("owner_locked", stored())
            fb("wrong", YT)                            # anyone's X clears it, as on 12-10
            self.assertNotIn(VK, S.VID_CACHE)
            self.assertIsNone(S._answer_get(REEL, REEL, "find"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
