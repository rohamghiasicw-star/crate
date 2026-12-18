"""CACHE 1217: a scan done once comes back for EVERY user, not just the phone that scanned it.
Offline tests: no HTTP server, no scan, no Shazam, no network. Fake payloads go straight into
server.py's stores, the same way test_reel_consistency.py does.

Live 11-18 Dec (tlog): of 320 finished scans 47 were stored. 89 were phone-named and refused
(vid_skip why=phone_named), 76 were cut by the hunt budget (never stored), 98 ended unsure (75 of
them phone-named, so the 30 min soft hold refused them too).

Proves:
  CRATE_PHONE_POOL_VOUCH  a phone-named answer is shared only when rows the SERVER downloaded and
                          scored against the clip it fetched name the song (raw fp above the 0.62
                          floor, core >= 0.62, the title is the song, every credited artist
                          named). One phone alone never plants an answer: no vouch, no store, no
                          soft hold, no name row; a phone-fetched clip never vouches.
  CRATE_NAME_CACHE        a budget-cut or unsure answer leaves only its NAME: the next /base names
                          the song at once and the /edits that follows hunts in full (never a
                          replay of the cut answer). X, correction, admin, starved hunt, a full
                          store and the TTL all drop it; it survives a deploy.
  NAME HIT HUNT           the /edits after a name hit keeps the first scan's routes (the phone's
                          ?pf= read is carried over from the /base) and never ends in an error or
                          busy card: an unreadable reel, a refusal or no song keeps the name.
  CRATE_CHECK_TRUSTED_ONLY only an owner's check mark saves or locks an answer; anyone else's is
                          feedback only (owners' decision, Thu 17 Dec 2026).
run: /usr/bin/python3 test_cache_1217.py"""
import hashlib
import io
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="cache1217.")
import atexit                # noqa: E402
import shutil                # noqa: E402
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "ADDIFY_FEEDBACK": os.path.join(TMP, "feedback.jsonl"),
                   "CRATE_DATA_DIR": TMP,
                   "CRATE_PERSIST_CACHE": "1", "CRATE_PERSIST_DIR": os.path.join(TMP, "store"),
                   "PORT": "8992", "ADDIFY_X_ALERT": "0",
                   "CRATE_TIMING": os.path.join(TMP, "tlog.jsonl")})
for _k in ("CRATE_PHONE_POOL_VOUCH", "CRATE_NAME_CACHE", "CRATE_NAME_TTL_DAYS",
           "CRATE_CHECK_TRUSTED_ONLY", "ADDIFY_OWNER_KEYS",
           "CRATE_BEST_SO_FAR", "CRATE_AUDIO_GATE", "CRATE_RECENT_BUDGET"):   # (CACHEBUSY 1218: defaults)
    os.environ.pop(_k, None)
sys.path.insert(0, HERE)
import corrections as CX   # noqa: E402
import owners as OWN       # noqa: E402
import onbflags as ONBF    # noqa: E402
import server as S          # noqa: E402

S.CORR.poll_s = 0
# Konnor's reel (ig:Dg_l0atyrti, "Clarity!", 50 s then 57 s, both hunt_budget, both phone-named)
REEL = "https://www.instagram.com/reel/Dg_l0atyrti/"
REEL_TRACKED = REEL + "?igsh=MWx4c3RyYWNr&utm_source=ig_web"
VK = "ig:Dg_l0atyrti"
SC = "https://soundcloud.com/someone/struggle-slowed"
SC2 = "https://soundcloud.com/other/struggle-slowed-reverb"
YT = "https://www.youtube.com/watch?v=AAAAAAAAAAA"
CODE_R = "addify-owner-" + "R" * 43           # test codes only; live ones are random
OWNER_ENV = {"ADDIFY_OWNER_KEYS": "roham:%s" % hashlib.sha256(CODE_R.encode()).hexdigest()}


def row(url, title, core=1.0, fp=0.83, fig=90, uploader="", gate=None):
    r = {"url": url, "title": title, "uploader": uploader, "core": core, "fp_raw": fp,
         "fig": fig, "source": "soundcloud"}
    if gate:
        r["gate"] = {"kind": gate}
    return r


def answer(crown=None, rows=(), phone=False, song="Struggle (Slowed)", artist="onimanxd", **kw):
    """A finished answer. crown=None: no crown (the closest-version card only)."""
    r = {"result": "found", "url": REEL, "vkey": VK, "base_song": song, "base_artist": artist,
         "speed": "slowed ~0.85x", "edits_pending": False, "hunted": True, "secs": 41.0,
         "exact": crown, "candidates": list(rows) + ([crown] if crown else []),
         "art": "https://evil.example.net/art.jpg",
         "shazam": "https://evil.example.net/track/1"}
    if phone:
        r["_phone_named"] = True
    r.update(kw)
    return r


BASE_VIEW = {"result": "found", "base_song": "Struggle (Slowed)", "base_artist": "onimanxd",
             "speed": "slowed ~0.85x", "edits_pending": True, "exact": None, "candidates": [],
             "art": "https://evil.example.net/art.jpg", "shazam": "https://evil.example.net/t/1",
             "_phone_named": True, "peaks": [0.1, 0.2]}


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


class Base(unittest.TestCase):
    def setUp(self):
        for d in (S.CACHE, S._FAIL_AT, S.SOUND_CACHE, S.VID_CACHE, S.SHORT_MAP, S._REPLAY,
                  S._RECENT, S.SESSIONS, S.NAMES):
            d.clear()
        with S._DISK_LOCK:                     # each test starts with an empty disk store too
            db = S._disk_open()
            db.execute("DELETE FROM kv")
            db.commit()
        if os.path.exists(CX.PATH):
            os.remove(CX.PATH)
        S.CORR.poll(force=True)
        self._saved = (S.E._fast_full, S._source_is_dead, S.POOL_VOUCH, S.NAME_CACHE,
                       S.NAME_TTL_S, S.CHECK_TRUSTED_ONLY)
        S.E._fast_full = self._no_net
        S._source_is_dead = lambda u: False

    def tearDown(self):
        (S.E._fast_full, S._source_is_dead, S.POOL_VOUCH, S.NAME_CACHE, S.NAME_TTL_S,
         S.CHECK_TRUSTED_ONLY) = self._saved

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
            for d in (S.CACHE, S.VID_CACHE, S.SHORT_MAP, S._RECENT, S.NAMES):
                d.clear()
            S._disk_load()
        finally:
            S._disk_epoch = real
            with S._DISK_LOCK:
                S._DISK["db"].close()
                S._DISK["db"] = None


# a crown at figure 60 whose own title names another word set: not proven, not fig90, not vouching
WEAK_CROWN = row(YT, "sad edit audio 2024", core=0.97, fp=0.71, fig=60)
VOUCH = row(SC, "onimanxd - Struggle - Slowed", core=1.0, fp=0.8349, fig=90)


# ------------------------------------------------------------------ CRATE_PHONE_POOL_VOUCH
class PoolVouch(Base):
    def test_poisoning_one_phone_without_a_server_vouch_is_never_shared(self):
        # the phone names a song; nothing the server scored names it: kept on that phone only
        r = answer(WEAK_CROWN, rows=[row(SC2, "different track - slowed", fp=0.9)], phone=True)
        self.assertFalse(S._vid_put(REEL, r, dict(BASE_VIEW)))
        self.assertEqual(stored(), {})
        self.assertNotIn(VK, S.NAMES)
        last = tlog("vid_skip")[-1]
        self.assertEqual((last["why"], last["phone_why"]), ("phone_named", "not_proven"))
        # (r["vid_ok"] stays True: that is the phone's OWN device copy, as before)

    def test_poisoning_unvouched_phone_name_gets_no_soft_hold_and_no_name_row(self):
        r = answer(None, rows=[], phone=True, unsure=True)
        S._vid_put(REEL, r, dict(BASE_VIEW))
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertNotIn(VK, S.NAMES)
        self.assertTrue(tlog("name_skip")[-1]["why"].startswith("phone_"))

    def test_poisoning_budget_cut_phone_name_without_rows_is_not_kept(self):
        # Konnor's Clarity!: phone-named, every download failed, no row came back
        r = answer(None, rows=[], phone=True, hunt_budget=True, song="Clarity!", artist="b4rn")
        self.assertFalse(S._name_put(REEL, r, dict(BASE_VIEW), "hunt_budget"))
        self.assertNotIn(VK, S.NAMES)
        self.assertIsNone(S._answer_get(REEL, REEL, "base"))

    def test_server_scored_row_that_names_the_song_shares_the_answer(self):
        r = answer(WEAK_CROWN, rows=[VOUCH], phone=True)
        self.assertTrue(S._vid_put(REEL, r, dict(BASE_VIEW)))
        st = stored()
        self.assertEqual(st.get("phone_vouch"), "pool")
        self.assertTrue(st.get("phone_proven"))
        self.assertIsNone(st.get("art"))          # phone art off the trusted hosts: scrubbed
        self.assertIsNone(st.get("shazam"))
        self.assertNotIn("_phone_named", st)
        self.assertEqual(tlog("vid_store")[-1]["why"], "phone_pool")
        # never LOCKED: a stronger answer still replaces it
        self.assertFalse(S._locked(st))
        # any other device's scan now answers from the store
        hit = S._answer_get(REEL_TRACKED.split("?")[0] + "x", REEL_TRACKED, "find")
        self.assertTrue(hit and hit.get("vid_hit"))

    def test_crown_not_artist_is_rescued_by_a_row_naming_the_artist(self):
        crown = row(YT, "Struggle (Slowed)", core=1.0, fp=0.97, fig=100)   # no artist anywhere
        r = answer(crown, rows=[VOUCH], phone=True)
        self.assertTrue(S._vid_put(REEL, r))
        self.assertEqual(tlog("vid_store")[-1]["why"], "phone_pool")

    def test_phone_fetched_clip_never_vouches(self):
        r = answer(WEAK_CROWN, rows=[VOUCH], phone=True, _phone_fetched=True)
        self.assertFalse(S._vid_put(REEL, r))
        self.assertEqual(tlog("vid_skip")[-1]["phone_why"], "phone_fetched")
        self.assertEqual(S._pool_vouch(r), (False, "phone_fetched"))
        self.assertFalse(S._name_put(REEL, dict(r, hunt_budget=True), None, "hunt_budget"))

    def test_fp_at_the_floor_or_low_core_does_not_vouch(self):
        for bad in (row(SC, "onimanxd - Struggle - Slowed", fp=S.E.FP_FLOOR),
                    row(SC, "onimanxd - Struggle - Slowed", fp=0.55),
                    row(SC, "onimanxd - Struggle - Slowed", core=0.6, fp=0.9),
                    row(SC, "onimanxd - Struggle - Slowed", fp=None),
                    row(SC, "onimanxd - Struggle - Slowed", gate="othersong"),
                    row(SC, "onimanxd - Struggle - Slowed", gate="null")):
            r = answer(WEAK_CROWN, rows=[bad], phone=True)
            self.assertFalse(S._pool_vouch(r)[0], bad)

    def test_tempo_refused_row_of_the_same_recording_still_vouches_the_name(self):
        r = answer(WEAK_CROWN, rows=[row(SC, "onimanxd - Struggle (Slowed + Reverb)", fig=25,
                                         fp=0.70, gate="tempo")], phone=True)
        self.assertEqual(S._pool_vouch(r), (True, "pool"))

    def test_title_must_be_the_song_not_contain_it(self):
        r = answer(WEAK_CROWN, rows=[row(SC, "onimanxd - Struggle Love Story", fp=0.9)],
                   phone=True)
        self.assertFalse(S._pool_vouch(r)[0])

    def test_every_credited_artist_must_be_named(self):
        r = answer(WEAK_CROWN, rows=[row(SC, "Lil Baby - Drip Too Hard", core=0.9, fp=0.8)],
                   phone=True, song="Drip Too Hard", artist="Lil Baby & Spammer")
        self.assertEqual(S._pool_vouch(r), (False, "artist_unnamed"))
        r2 = answer(WEAK_CROWN, rows=[row(SC, "Lil Baby x Gunna - Drip Too Hard", core=0.9,
                                          fp=0.8)], phone=True, song="Drip Too Hard",
                    artist="Lil Baby & Gunna")
        self.assertEqual(S._pool_vouch(r2), (True, "pool"))

    def test_a_link_in_the_phones_text_never_rides_a_vouch(self):
        r = answer(WEAK_CROWN, rows=[VOUCH], phone=True,
                   artist="onimanxd https://spam.example.com")
        self.assertEqual(S._pool_vouch(r), (False, "phone_text"))
        self.assertFalse(S._vid_put(REEL, r))

    def test_mashup_stays_out(self):
        r = answer(WEAK_CROWN, rows=[VOUCH], phone=True, songs=[{"t": "a"}, {"t": "b"}])
        self.assertFalse(S._vid_put(REEL, r))
        self.assertEqual(S._pool_vouch(r), (False, "mashup"))

    def test_switch_off_is_the_old_rule(self):
        S.POOL_VOUCH = False
        r = answer(WEAK_CROWN, rows=[VOUCH], phone=True)
        self.assertFalse(S._vid_put(REEL, r))
        self.assertEqual(tlog("vid_skip")[-1]["why"], "phone_named")

    def test_vouched_unsure_phone_answer_gets_the_soft_hold_scrubbed(self):
        r = answer(None, rows=[VOUCH], phone=True, unsure=True)
        S._vid_put(REEL, r, dict(BASE_VIEW))
        e = S.VID_CACHE.get(VK)
        self.assertTrue(e and e.get("soft"))
        self.assertIsNone(e["res"].get("art"))
        self.assertNotIn("_phone_named", e["res"])
        self.assertNotIn("_phone_named", e["base"])
        self.assertEqual(tlog("vid_soft")[-1].get("phone_vouch"), "pool")

    def test_payload_rows_carry_raw_fp_under_a_new_key(self):
        c = {"title": "t", "url": SC, "core": 0.99, "fp": 0.8123456, "final": 0.9}
        rr = S._cand_row(c)
        self.assertEqual(rr["fp_raw"], 0.8123)
        self.assertNotIn("fp", rr)              # confirmed()/the page's exact.fp checks stay asleep
        self.assertIsNone(S._cand_row({"title": "t", "url": SC})["fp_raw"])


# ------------------------------------------------------------------ CRATE_NAME_CACHE
class NameRows(Base):
    def budget(self, **kw):
        r = answer(None, rows=[], hunt_budget=True, **kw)   # server-named, hunt cut short
        return r

    def test_budget_cut_name_answers_the_next_base_and_the_hunt_still_runs(self):
        self.assertTrue(S._name_put(REEL, self.budget(), dict(BASE_VIEW, _phone_named=False),
                                    "hunt_budget"))
        b = S._answer_get(REEL, REEL_TRACKED, "base")
        self.assertEqual(b["base_song"], "Struggle (Slowed)")
        self.assertTrue(b["edits_pending"])
        self.assertTrue(b["name_hit"])
        self.assertIsNone(b["exact"])
        self.assertEqual(b["candidates"], [])
        for k in ("replay", "vid_hit", "cached", "hunted", "_phone_named"):
            self.assertNotIn(k, b)
        self.assertEqual(b["peaks"], [0.1, 0.2])        # the page still draws the clip's wave
        # /edits and /find never read a name row: the page's hunt runs in full (cold path)
        self.assertIsNone(S._answer_get(REEL, REEL_TRACKED, "edits"))
        self.assertIsNone(S._answer_get(REEL, REEL_TRACKED, "find"))
        self.assertEqual((tlog("scan_path")[-1]["path"], tlog("scan_path")[-1]["via"]),
                         ("name", "name"))
        # the limiter: /base costs nothing, its /edits is the charged work
        self.assertTrue(S._answer_peek(REEL, REEL, "/base"))
        self.assertFalse(S._answer_peek(REEL, REEL, "/edits"))

    def test_the_budget_cut_answer_itself_is_never_replayed(self):
        S._name_put(REEL, self.budget(), None, "hunt_budget")
        self.assertNotIn(VK, S.VID_CACHE)
        self.assertNotIn(VK, S.CACHE)

    def test_server_named_unsure_keeps_soft_hold_and_a_name_row(self):
        r = answer(None, rows=[], unsure=True)
        S._vid_put(REEL, r, dict(BASE_VIEW, _phone_named=False))
        self.assertTrue(S.VID_CACHE[VK].get("soft"))
        self.assertIn(VK, S.NAMES)
        # inside 30 min the soft hold answers (whole), after it the name row
        S.VID_CACHE[VK]["t"] = time.time() - S.VC.SOFT_TTL_S - 5
        b = S._answer_get(REEL, REEL, "base")
        self.assertTrue(b["name_hit"])

    def test_vouched_phone_name_gets_a_scrubbed_name_row(self):
        r = answer(None, rows=[VOUCH], phone=True, hunt_budget=True)
        self.assertTrue(S._name_put(REEL, r, dict(BASE_VIEW), "hunt_budget"))
        b = S._answer_get(REEL, REEL, "base")
        self.assertIsNone(b.get("art"))
        self.assertIsNone(b.get("shazam"))
        self.assertTrue(tlog("name_store")[-1]["phone"])

    def test_names_that_are_not_sure_are_never_kept(self):
        for k in ("shazam_partial", "from_credit", "from_caption", "busy", "base_uncertain",
                  "listen", "from_correction"):
            self.assertFalse(S._name_put(REEL, self.budget(**{k: True}), None, "hunt_budget"), k)
        self.assertFalse(S._name_put(REEL, self.budget(result="no_match"), None, "hunt_budget"))
        self.assertFalse(S._name_put(REEL, self.budget(), None, "phone_named"))   # not a name cause
        self.assertEqual(S.NAMES, {})

    def test_any_x_on_the_reel_drops_the_name(self):
        S._name_put(REEL, self.budget(), None, "hunt_budget")
        S.record_feedback({"kind": "result", "url": REEL_TRACKED, "verdict": "wrong",
                           "guess_song": "Struggle (Slowed)"})
        self.assertNotIn(VK, S.NAMES)
        self.assertIsNone(S._answer_get(REEL, REEL, "base"))

    def test_a_full_answer_replaces_the_name_row(self):
        S._name_put(REEL, self.budget(), None, "hunt_budget")
        self.assertTrue(S._vid_put(REEL, answer(VOUCH, rows=[])))
        self.assertNotIn(VK, S.NAMES)
        self.assertTrue(S._answer_get(REEL, REEL, "base").get("vid_hit"))

    def test_starved_hunt_admin_delete_and_correction_drop_it(self):
        S._name_put(REEL, self.budget(), None, "hunt_budget")
        S._unstore(REEL, self.budget())
        self.assertNotIn(VK, S.NAMES)
        S._name_put(REEL, self.budget(), None, "hunt_budget")
        S._admin_delete(VK)
        self.assertNotIn(VK, S.NAMES)
        S._name_put(REEL, self.budget(), None, "hunt_budget")
        CX._write_entries([{"url": REEL, "right_url": SC, "added_at": time.time()}], CX.PATH)
        S.CORR.poll(force=True)
        self.assertNotIn(VK, S.NAMES)
        self.assertEqual(tlog("name_drop")[-1]["why"], "correction")

    def test_name_row_survives_a_deploy_and_expires(self):
        S._name_put(REEL, self.budget(), dict(BASE_VIEW, _phone_named=False), "hunt_budget")
        self.deploy()
        self.assertIn(VK, S.NAMES)
        self.assertTrue(S._answer_get(REEL, REEL, "base")["name_hit"])
        S.NAMES[VK]["t"] = time.time() - S.NAME_TTL_S - 1
        self.assertIsNone(S._answer_get(REEL, REEL, "base"))
        self.assertNotIn(VK, S.NAMES)
        self.deploy()                              # the expired row is gone from disk too
        self.assertNotIn(VK, S.NAMES)

    def test_switch_off(self):
        S.NAME_CACHE = False
        self.assertFalse(S._name_put(REEL, self.budget(), None, "hunt_budget"))
        S.NAME_CACHE = True
        S._name_put(REEL, self.budget(), None, "hunt_budget")
        S.NAME_CACHE = False
        self.assertIsNone(S._answer_get(REEL, REEL, "base"))

    def test_replayed_answers_never_write_a_name(self):
        self.assertFalse(S._name_put(REEL, self.budget(vid_hit=True), None, "hunt_budget"))


# ------------------------------------------------------------------ CACHE 1217 B: the hunt after a name hit
class FakeSlot(object):
    """A phone_fetch slot (phone_fetch._Slot): the phone's read of the reel, posted to /phonefetch."""
    def __init__(self):
        self.asked = []

    def reel(self, code, timeout=None):
        self.asked.append((code, timeout))
        return None, "timeout"


class NameHunt(Base):
    """The /edits after a name hit runs the whole scan (no parked session). It keeps every route the
    first scan had (the phone's own read via ?pf=, carried from the /base; relays, patience and the
    paid route live inside ig.get_reel) and never ends in an error card: when it cannot read the
    reel, is refused or names nothing, the user keeps the name as a finished answer, stored nowhere."""

    def setUp(self):
        Base.setUp(self)
        self._p1, self._p2, self._gs = S._p1, S._p2, S.E.get_source
        self.slot = FakeSlot()
        S._NAME_HITS.clear()
        S._name_put(REEL, answer(None, rows=[], hunt_budget=True),
                    dict(BASE_VIEW, _phone_named=False), "hunt_budget")

    def tearDown(self):
        S._p1, S._p2, S.E.get_source = self._p1, self._p2, self._gs
        Base.tearDown(self)

    def name_hit(self, slot="default"):
        """The page's /base, answered by the name row, with this scan's ?pf= slot bound."""
        tok = S.PF.CUR.set(self.slot if slot == "default" else slot)
        try:
            b = S._answer_get(REEL, REEL, "base")
        finally:
            S.PF.CUR.reset(tok)
        self.assertTrue(b["name_hit"])
        return b

    def assert_kept_name(self, r, why_start):
        self.assertEqual(r["result"], "found")
        self.assertEqual(r["base_song"], "Struggle (Slowed)")
        self.assertFalse(r["edits_pending"])
        self.assertIsNone(r["exact"])
        self.assertTrue(r["name_rescue"].startswith(why_start), r["name_rescue"])
        self.assertTrue(r["uncached"])
        self.assertFalse(r["vid_ok"])
        for k in ("error", "busy", "name_hit", "replay"):
            self.assertFalse(r.get(k), k)
        # stored nowhere, and the name row is still there for the next scan
        self.assertEqual((S.CACHE, S.VID_CACHE, S.SOUND_CACHE), ({}, {}, {}))
        self.assertIn(VK, S.NAMES)
        self.assertEqual(tlog("name_rescue")[-1]["vkey"], VK)

    def test_unreadable_reel_keeps_the_name_and_the_phone_route_was_asked(self):
        seen = {}

        def get_source(url, defer_crosscheck=False, phone=None):
            seen["phone"] = phone
            if phone is not None:
                phone("Dg_l0atyrti", 5.0)          # ig.get_reel asks the phone first
            raise RuntimeError("instagram did not answer")

        def p1(url, key, forced=False):
            S._get_source_noted(url, key)          # the real route wiring (?pf= slot -> ig.get_reel)
            raise AssertionError("not reached")

        S.E.get_source, S._p1 = get_source, p1
        self.name_hit()
        r = S._edits_job(REEL, None)
        self.assertIsNotNone(seen["phone"])          # the /base's phone read reached the hunt
        self.assertEqual(self.slot.asked, [("Dg_l0atyrti", 5.0)])
        self.assert_kept_name(r, "error: RuntimeError")
        self.assertIsNone(S.PF.CUR.get())            # and the slot does not leak past the hunt

    def test_identify_edits_path_too(self):
        def p1(url, key, forced=False):
            self.assertIs(S.PF.CUR.get(), self.slot)
            raise RuntimeError("instagram photo post: Instagram only shows the song on photo posts")
        S._p1 = p1
        self.name_hit()
        self.assert_kept_name(S.identify_edits(REEL), "error")

    def test_busy_rate_limited_and_songless_answers_keep_the_name(self):
        outs = [({"result": "rate_limited", "busy": "shazam"}, None),
                ({"result": "error", "error": "x"}, {"src": {}}),
                ({"result": "no_match"}, {"src": {}, "worth": False})]
        for out in outs:
            S._NAME_HITS.clear()
            S._p1 = lambda url, key, forced=False, _o=out: (dict(_o[0]), _o[1])
            self.name_hit()
            self.assert_kept_name(S._edits_job(REEL, None), out[0]["result"])

    def test_a_hunt_that_ends_with_nothing_keeps_the_name(self):
        S._p1 = lambda url, key, forced=False: ({"result": "found", "base_song": "Struggle"},
                                                {"src": {}, "worth": True})
        S._p2 = lambda ctx, on_cand=None: {"result": "error", "error": "hunt died"}
        self.name_hit()
        self.assert_kept_name(S._edits_job(REEL, None), "error")

    def test_a_real_hunt_answer_stands(self):
        S._p1 = lambda url, key, forced=False: ({"result": "found", "base_song": "Struggle"},
                                                {"src": {}, "worth": True})
        full = answer(VOUCH, rows=[])
        S._p2 = lambda ctx, on_cand=None: full
        self.name_hit()
        n0 = len(tlog("name_rescue"))
        self.assertIs(S._edits_job(REEL, None), full)
        self.assertEqual(len(tlog("name_rescue")), n0)

    def test_the_engines_own_retraction_still_stands(self):
        S._p1 = lambda url, key, forced=False: ({"result": "uncertain", "base_uncertain": True},
                                                {"src": {}, "worth": False})
        self.name_hit()
        self.assertEqual(S._edits_job(REEL, None)["result"], "uncertain")

    def test_no_name_hit_no_rescue(self):
        # a cold /edits that no name row answered (a restart under the page) is unchanged
        def p1(url, key, forced=False):
            raise RuntimeError("instagram did not answer")
        S._p1 = p1
        with self.assertRaises(RuntimeError):
            S._edits_job(REEL, None)

    def test_gate_refuses_the_hunt_slot_the_user_keeps_the_name(self):
        class Gate(object):
            def claim(self, key, path):
                return None

            def acquire(self, **kw):
                return None, "slots"
        real = S.GATE
        S.GATE = Gate()
        try:
            self.name_hit()
            h = FakeH()
            f, own = S._flight_open("hunt", REEL)
            S.H._hunt_owner(h, f, "/edits", REEL, REEL, False)
        finally:
            S.GATE = real
        body = json.loads(h.out.getvalue().decode())
        self.assertTrue(body["name_rescue"].startswith("busy"))
        self.assertFalse(body.get("busy"))
        self.assertEqual(body["base_song"], "Struggle (Slowed)")


# ------------------------------------------------------------------ CRATE_CHECK_TRUSTED_ONLY
class FakeH(object):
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


def fb(verdict, crown, owner=None):
    return S.record_feedback({"kind": "result", "url": REEL_TRACKED, "verdict": verdict,
                              "guess_song": "Struggle (Slowed)", "guess_artist": "onimanxd",
                              "crown_url": crown}, owner=owner)


class OwnersOnly(Base):
    def setUp(self):
        Base.setUp(self)
        OWN.reload(OWNER_ENV)

    def tearDown(self):
        OWN.reload({})
        Base.tearDown(self)

    def seen(self, **kw):
        """An answer the server finished for the reel but did not store (phone-named, no vouch)."""
        r = answer(dict(WEAK_CROWN), rows=[], phone=True, **kw)
        S._vid_put(REEL, r)
        self.assertEqual(stored(), {})

    def test_a_strangers_check_never_saves_an_answer(self):
        self.seen()
        fb("right", YT)
        self.assertEqual(stored(), {})
        self.assertEqual(tlog("check_lock")[-1]["why"], "feedback_only")
        with open(os.environ["ADDIFY_FEEDBACK"]) as f:          # still kept as feedback
            self.assertEqual(json.loads(f.readlines()[-1])["verdict"], "right")

    def test_a_strangers_check_never_marks_a_stored_answer(self):
        self.assertTrue(S._vid_put(REEL, answer(VOUCH, rows=[])))
        fb("right", SC)
        self.assertNotIn("user_locked", stored())
        self.assertEqual(tlog("check_lock")[-1]["why"], "feedback_only")

    def test_owner_check_is_unchanged(self):
        self.seen()
        fb("right", YT, owner="roham")
        self.assertTrue(stored().get("owner_locked"))
        self.assertEqual(stored().get("owner_by"), "roham")
        self.assertEqual(tlog("check_lock")[-1]["why"], "owner_locked_recent")

    def test_owner_check_via_the_cookie(self):
        self.seen()
        h = FakeH("addify_o=" + CODE_R)
        self.assertEqual(OWN.who(h), "roham")
        fb("right", YT, owner=OWN.who(h))
        self.assertTrue(stored().get("owner_locked"))
        self.assertIsNone(OWN.who(FakeH("addify_o=addify-owner-" + "x" * 43)))
        self.assertEqual(ONBF.flags(None), ONBF.flags(OWN.who(FakeH(""))))

    def test_switch_off_is_the_12_11_vote(self):
        S.CHECK_TRUSTED_ONLY = False
        self.assertTrue(S._vid_put(REEL, answer(VOUCH, rows=[])))
        fb("right", SC)
        self.assertTrue(stored().get("user_locked"))
        self.assertEqual(tlog("check_lock")[-1]["why"], "locked_stored")


if __name__ == "__main__":
    unittest.main(verbosity=1)
