"""Offline tests for othersong-1221: CRATE_FLOOR_SECT (a floor-refused row whose own section read
proves the recording takes an empty crown) and CRATE_CLOSEST_PROVEN (the closest card names a
fingerprint-proven upload first). Readings are the live tlog's (16-21 Dec 2026): Konnor's Kodak
Black pick, the ZEZE Aero remix that must stay refused, and the "Outside" mylancore remix.
Imports server.py as a module: no HTTP server, no scan, no network.
run: /usr/bin/python3 test_othersong1221.py"""
import atexit
import os
import re
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="othersong.")
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "CRATE_PERSIST_DIR": os.path.join(TMP, "store"), "PORT": "8991",
                   "ADDIFY_X_ALERT": "0", "CRATE_TIMING": os.path.join(TMP, "tlog.jsonl")})
for k in ("CRATE_FLOOR_SECT", "CRATE_CLOSEST_PROVEN"):
    os.environ.pop(k, None)
sys.path.insert(0, HERE)
import server as S          # noqa: E402


def cand(title, url, core, fp, vspeed=1.0, **kw):
    return dict({"title": title, "url": url, "core": core, "fp": fp, "vspeed": vspeed, "uploader": "u",
                 "source": "soundcloud", "bass_delta": 0.0, "slope_delta": 0.0}, **kw)


def fa(fp, core, gap, speed=1.0, at=23.65, bass=1.0, slope=0.1):
    return {"fp": fp, "core": core, "gap": gap, "speed": speed, "at": at, "arr": 0.6, "speed_conf": 0.8,
            "bass_delta": bass, "slope_delta": slope, "pass": False}


KSEN = cand("Already - Kodak black bass boosted", "https://soundcloud.com/dont-ksen/already-kodak-black-bass-1", 0.8244, 0.5853, 0.999)
NASH = cand("kodak black super bass boosted already", "https://soundcloud.com/nash-long/kodak-black-super-bass-boosted", 0.7577, 0.5846, 0.999)
ok = lambda c: None


class FloorSect(unittest.TestCase):
    def test_both_flags_are_off_by_default(self):
        self.assertFalse(S.FLOOR_SECT)
        self.assertFalse(S.CLOSEST_PROVEN)

    def test_kodak_black_row_is_adopted_on_its_section(self):
        r = S._floor_sect_row(KSEN, fa(0.7275, 1.0, 0.1389))
        self.assertEqual((r["core"], r["fp"], r["seek_at"], r["core_head"], r["fp_head"]), (1.0, 0.7275, 23.65, 0.8244, 0.5853))
        self.assertEqual(KSEN["fp"], 0.5853)                     # a copy: the pool row is untouched
        self.assertIsNone(S._crown_fp_floor(r))
        self.assertEqual(S._seek_of(r)["cand_at"], 23.65)

    def test_the_pick_keeps_rank_order_between_two_boosts_of_one_master(self):
        p, log = S._floor_sect_pick([(0, KSEN, fa(0.7275, 1.0, 0.1389)), (1, NASH, fa(0.7346, 1.0, 0.1464))], ok)
        self.assertEqual(p[0], 0)
        self.assertEqual([x[5] for x in log], ["ok", "ok"])

    def test_a_clearly_better_section_wins_over_rank(self):
        p, _ = S._floor_sect_pick([(0, KSEN, fa(0.7275, 1.0, 0.1389)), (1, NASH, fa(0.90, 1.0, 0.30))], ok)
        self.assertEqual(p[0], 1)

    def test_zeze_aero_and_other_live_refusals_stay_refused(self):
        for r in (fa(0.6377, 0.5161, 0.0526),                    # ZEZE Aero Chord remix
                  fa(0.6663, 0.6841, 0.0261),                    # Billie Jean
                  fa(0.6498, 1.0, 0.0787), fa(0.6423, 1.0, 0.081),
                  fa(0.648, 0.6262, 0.1193)):                    # "stan ... cover"
            self.assertIsNone(S._floor_sect_row(KSEN, r))

    def test_another_speed_a_thin_gap_or_no_read_never_lifts(self):
        self.assertIsNone(S._floor_sect_row(KSEN, fa(0.90, 1.0, 0.30, speed=0.9625)))
        self.assertIsNone(S._floor_sect_row(KSEN, fa(0.90, 1.0, 0.11)))
        self.assertIsNone(S._floor_sect_row(KSEN, {"error": "x"}))
        p, log = S._floor_sect_pick([(0, KSEN, None)], ok)
        self.assertIsNone(p)
        self.assertEqual(log[0][5], "no read")

    def test_the_gates_run_again_on_the_section_numbers(self):
        def gates(c):
            return S._crown_contradicts(c, "as posted", None)
        p, log = S._floor_sect_pick([(0, KSEN, fa(0.80, 1.0, 0.2, bass=14.0))], gates)
        self.assertIsNone(p)
        self.assertIn("tilt", log[0][5])

    def test_reads_run_at_once_and_a_failed_read_is_none(self):
        real = S._floor_align

        def slow(audio, c, tmp):
            time.sleep(0.4)
            if c is NASH:
                raise RuntimeError("x")
            return fa(0.7275, 1.0, 0.1389)
        S._floor_align = slow
        try:
            t = time.time()
            got = S._floor_reads({"audio": "a", "tmp": TMP}, [(0, KSEN, None), (3, NASH, None)])
            self.assertLess(time.time() - t, 0.75)
            self.assertEqual(sorted(got), [0, 3])
            self.assertIsNone(got[3])
        finally:
            S._floor_align = real

    def test_flag_off_keeps_the_inline_read(self):
        with open(os.path.join(HERE, "server.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertRegex(src, r"if _why and _floor_sect_takes\(_cand, mash\):\n(?:.*\n){2}\s+elif \(_why and FP_FLOOR_ALIGN")
        self.assertEqual(len(re.findall(r"if top is None and _fs_read:", src)), 1)


class WithPairRead(unittest.TestCase):
    """The split agreed with CRATE_PAIR_READ (mashup-1221)."""

    def setUp(self):
        S.FLOOR_SECT = True

    def tearDown(self):
        S.FLOOR_SECT = False
        S.CLOSEST_PROVEN = False

    def test_a_one_song_clip_is_ours(self):
        self.assertTrue(S._floor_sect_takes(KSEN, None))

    def test_a_confirmed_two_song_clip_is_never_ours(self):
        self.assertFalse(S._floor_sect_takes(KSEN, {"shape": "sequential", "pair": ["a", "b"]}))

    def test_pair_reads_refusal_does_not_cost_a_one_song_clip_its_read(self):
        # Already (ZSGgKfkVQ) with a stray second Shazam name: PAIR_READ refuses dont-ksen's upload
        self.assertTrue(S._floor_sect_takes(dict(KSEN, pair_read="refused"), None))

    def test_pair_reads_refusal_stands_on_a_two_song_clip(self):
        self.assertFalse(S._floor_sect_takes(dict(KSEN, pair_read="refused"), {"pair": ["a", "b"]}))

    def test_a_row_pair_read_adopted_never_reaches_the_floor(self):
        self.assertIsNone(S._crown_fp_floor(dict(KSEN, fp=0.7275, core=1.0, seek_at=23.65, pair_read="adopted")))

    def test_the_three_mashup_reels_are_not_ours_on_their_live_heads(self):
        # ZSGVYM3NY, live 21 Dec: core 0.0912 never reaches the crown walk's floor
        self.assertFalse(S._floor_sect_takes(cand("Wildest dreams x could be us (slowed and reverbed)",
                                                  "https://soundcloud.com/user-201199217/wildest-dreams-x-could-be-us", 0.0912, 0.4987), None))

    def test_flag_off_takes_nothing(self):
        S.FLOOR_SECT = False
        self.assertFalse(S._floor_sect_takes(KSEN, None))

    def test_the_card_keeps_todays_pick_on_a_two_song_clip(self):
        S.CLOSEST_PROVEN = True
        rows = [shown(ONEHEART, TILT, 45), shown(ITALO, TEMPO, 25)]
        r = {"result": "found", "base_song": "Outside", "url": "https://x/r", "exact": None, "base_artist": "x",
             "candidates": rows, "mashup": {"pair": ["a", "b"]}}
        S._closest_pick(r)
        self.assertEqual(r["closest"]["url"], ONEHEART["url"])


ITALO = cand("outside (mylancore remix) - hoodtrap (youtube).mp3", "https://soundcloud.com/italo/outside-mylancore-remix", 1.0, 0.902, 0.8917)
ONEHEART = cand("\u00f8neheart - outside (slowed + reverb)", "https://soundcloud.com/vezal/oneheart", 1.0, 0.533, 0.9905)
TEMPO = "clip plays 11% slower than this upload, so it is a different edit of the same recording"
TILT = "candidate tilt is 23.7 dB off the clip's own EQ"


def shown(c, why, fig):
    r = S._cand_row(c)
    r["gate"], r["fig"] = {"kind": S._gate_kind(why), "why": why}, fig
    return r


class ClosestProven(unittest.TestCase):
    def setUp(self):
        S.CLOSEST_PROVEN = True

    def tearDown(self):
        S.CLOSEST_PROVEN = False

    def res(self, rows, **kw):
        return dict({"result": "found", "base_song": "Outside (Slowed + Reverb)", "url": "https://x/r", "exact": None,
                     "base_artist": "skyemane & AIDEN MUSIC", "candidates": rows}, **kw)

    def test_outside_names_the_mylancore_remix(self):
        rows = [shown(ONEHEART, TILT, 45)]
        got = S._show_proven_row(rows, {2: (TILT, ONEHEART), 7: (TEMPO, ITALO)}, "Outside (Slowed + Reverb)", "skyemane & AIDEN MUSIC")
        self.assertEqual(got, ITALO["url"])
        rows[-1]["fig"] = 25
        r = self.res(rows)
        S._closest_pick(r)
        self.assertEqual((r["closest"]["kind"], r["closest"]["url"]), ("upload", ITALO["url"]))

    def test_flag_off_is_todays_card(self):
        S.CLOSEST_PROVEN = False
        r = self.res([shown(ONEHEART, TILT, 45), shown(ITALO, TEMPO, 25)])
        S._closest_pick(r)
        self.assertEqual(r["closest"]["url"], ONEHEART["url"])

    def test_no_proven_row_is_todays_card(self):
        r = self.res([shown(ONEHEART, TILT, 45)])
        S._closest_pick(r)
        self.assertEqual(r["closest"]["url"], ONEHEART["url"])

    def test_other_songs_and_shown_rows_are_not_added(self):
        other = cand("some other tune", "https://sc/o", 1.0, 0.95, 0.9)
        null = cand("outside", "https://sc/n", 1.0, 0.95, 0.9)
        rows = [shown(ITALO, TEMPO, 25)]
        self.assertIsNone(S._show_proven_row(rows, {1: (TEMPO, other), 2: ("scores 1.0 against a time-reversed copy of itself", null),
                                                    3: (TEMPO, ITALO)}, "Outside", "x"))
        self.assertEqual(len(rows), 1)

    def test_a_card_already_over_the_unrelated_level_stays(self):
        """ig Dg-cZILPvdb, bench hold two: the card's own upload read fp 0.6818 at 0.842x, and a
        proven copy sat further off at 1.332x. Both are the song, so today's card stands."""
        mine = cand("Dopebwoy - Hans Kazan (Sped Up)", "https://sc/sped", 0.9177, 0.6818, 0.842)
        far = cand("Hans Kazan ( slowed reverb )", "https://sc/slow", 1.0, 0.8688, 1.332)
        r = self.res([shown(mine, TEMPO, 25), shown(far, TEMPO, 25)], base_song="Hans Kazan", base_artist="Dopebwoy")
        S._closest_pick(r)
        self.assertEqual(r["closest"]["url"], mine["url"])

    def test_a_crown_is_never_changed(self):
        ex = shown(ONEHEART, TILT, 90)
        r = self.res([ex, shown(ITALO, TEMPO, 25)], exact=ex)
        S._closest_pick(r)
        self.assertEqual(r["closest"]["kind"], "crown")


if __name__ == "__main__":
    unittest.main(verbosity=0)
