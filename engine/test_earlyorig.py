"""Offline tests for EARLY ORIGINAL's rule (earlyorig.py). No engine import, no network.
Fixtures are real orig_score rows from the live tlog (11-18 Dec 2026), trimmed.
run: /usr/bin/python3 test_earlyorig.py"""
import re
import unittest

import earlyorig as EO
import fastorig as FO

EDIT_WORDS = re.compile(   # crate_engine.EDIT_WORDS, as the engine passes it in
    r"\b(sped ?up|speed ?up|slowed|reverb|nightcore|bass ?boost(ed)?|remix|hoodtrap|"
    r"instrumental|acoustic|cover|live|remaster(ed)?|edit|version|mashup|flip|"
    r"super ?slowed|daycore|phonk|8d|mylancore|jersey ?club|hardstyle)\b", re.I)

# --- live rows (tlog orig_score: fastorig vetoes, base hits [off, span, moff, fs, ts], studio check)
POCKETFUL = {   # vt.tiktok.com/ZSGh7p29m, hunt: no upload tied, normal speed; vote "right"
    "vetoes": [], "nbase": 4,
    "bh": [[0.0, 12, 111.136, 0.0, 2.3365e-05], [6.0, 12, 117.136, -0.00012082, 1.645e-05],
           [18.0, 12, 129.138, -0.00012082, -0.001517], [12.0, 12, 123.138, -8.0526e-05, -7.534e-05]],
    "ref": {"src": "itunes", "confirm": True, "speed": 0.9999, "confident": True, "aligned": False}}
AS_IT_WAS = {   # instagram DeXagCbtScT, hunt: normal speed, nothing crowned; vote "right" on a rescan
    "vetoes": ["ref_eq", "ref_reverb", "ref_8d"], "nbase": 4,
    "bh": [[0.0, 12, 121.698, -8.0526e-05, -7.4446e-05], [6.0, 12, 127.695, 0.0, 5.3525e-05],
           [18.0, 12, 139.698, -0.00012082, 6.7592e-05], [12.0, 12, 133.693, -8.0526e-05, 0.00029731]],
    "ref": {"src": "deezer", "confirm": True, "speed": 0.9992, "confident": True, "aligned": True,
            "fp": 0.7294, "slope_delta": 1.609, "bass_delta": 0.5, "vspeed": 1.0,
            "meter": {"eq_low": 0.61, "eq_hi": 0.32, "tail": 1.136, "mod": 1.9}}}
HEARTBEAT = {   # instagram DfxRK8nh59G, hunt crowned "Heartbeat edit audio (childish gambino)"
    "vetoes": ["ref_eq", "ref_bass", "ref_reverb", "ref_8d"], "nbase": 5,
    "bh": [[6.0, 12, 113.453, -8.0526e-05, 5.9485e-05], [0.0, 12, 107.448, -4.0293e-05, -6.2943e-05],
           [12.0, 12, 119.455, -8.0526e-05, 6.175e-05], [18.0, 12, 125.451, -8.0526e-05, 0.00024855],
           [24.0, 12, 131.451, -8.0526e-05, 0.001135]],
    "ref": {"src": "itunes", "confirm": True, "speed": 0.9988, "confident": True, "aligned": True,
            "fp": 0.6821, "slope_delta": 6.834, "bass_delta": -2.44, "vspeed": 1.0,
            "meter": {"eq_low": -9.01, "eq_hi": -5.28, "tail": 2.973, "mod": 3.16}}}
BAD_NEWS = {    # instagram Dg6AnTePKFb, hunt crowned "@Boohavinn - BAD NEWS (BASS BOOSTED)" at 1.0x
    "vetoes": [], "nbase": 2, "ref": {"why": "late"},
    "bh": [[0.0, 12, 1.2429, -4.0293e-05, 0.00020039], [6.0, 12, 7.249, 0.0, -0.00042892]]}
CRADLES = {     # vt.tiktok.com/ZSGmDVD1p, hunt crowned "Sub Urban - Cradles (10D AUDIO NOT 9D) [BASS BOOSTED]"
    "vetoes": [], "nbase": 3,
    "bh": [[0.0, 12, 174.039, -8.0526e-05, 6.4492e-05], [6.0, 12, 180.043, -0.00024164, -5.96e-07],
           [12.0, 12, 186.043, 4.0293e-05, 0.00021446]],
    "ref": {"src": "itunes", "confirm": True, "speed": 0.9933, "confident": True, "aligned": False}}
EBRO_ALIGNED_REF = {   # vt.tiktok.com/ZSGu8G6fu's studio check on another scan (Deezer, located)
    "src": "deezer", "confirm": True, "speed": 0.9993, "confident": True, "aligned": True,
    "fp": 0.7932, "slope_delta": -3.25, "bass_delta": -5.35, "vspeed": 1.0,
    "meter": {"eq_low": -2.89, "tail": 2.607, "mod": 2.6}}
EBRO = {        # the same clip with the studio check late: Shazam's side cannot see the bass boost
    "vetoes": [], "nbase": 3, "ref": {"why": "late"},
    "bh": [[0.0, 12, None, -8.0526e-05, 0.00044751], [6.0, 12, None, -8.0526e-05, 1.4186e-05],
           [12.0, 12, None, -0.00032216, 0.00030458]]}


class Logged(unittest.TestCase):
    def test_plain_original_fires(self):
        d = EO.judge_logged(POCKETFUL)
        self.assertTrue(d["fire"], d)
        self.assertEqual(d["signals"]["hits"], 4)
        self.assertEqual(d["signals"]["span"], 18.0)

    def test_studio_meter_reverb_and_8d_readings_do_not_veto(self):
        # every located plain clip live reads tail 0.3-4.2 and mod 1.1-3.3: those are not used
        d = EO.judge_logged(AS_IT_WAS)
        self.assertTrue(d["fire"], d)
        self.assertEqual(d["signals"]["ref"], "deezer")

    def test_a_located_bass_boost_vetoes(self):
        d = EO.judge_logged(HEARTBEAT)
        self.assertFalse(d["fire"])
        self.assertEqual(d["vetoes"], ["bass_boost"])

    def test_two_windows_are_not_enough(self):
        d = EO.judge_logged(BAD_NEWS)
        self.assertFalse(d["fire"])
        self.assertIn("few_hits", d["vetoes"])

    def test_known_limit_a_bass_edit_with_no_located_check_fires(self):
        # documented, not wanted: why the hunt keeps running behind the early answer
        self.assertTrue(EO.judge_logged(CRADLES)["fire"])
        self.assertTrue(EO.judge_logged(EBRO)["fire"])

    def test_the_same_bass_edit_with_its_studio_check_located_is_vetoed(self):
        row = dict(EBRO, ref=EBRO_ALIGNED_REF)
        d = EO.judge_logged(row)
        self.assertFalse(d["fire"])
        self.assertIn("bass_boost", d["vetoes"])

    def test_bass_delta_alone_vetoes_when_the_meter_is_missing(self):
        ref = dict(EBRO_ALIGNED_REF, meter={})
        self.assertIn("bass_boost", EO.judge_logged(dict(EBRO, ref=ref))["vetoes"])

    def test_every_fastorig_edit_veto_still_vetoes(self):
        for v in ("title_names_edit", "credit_names_edit", "caption_names_edit", "comments_name_edit",
                  "owner_tags_edit", "reupload", "correction", "second_song", "mashup", "multi",
                  "named_at_rate", "speed_label", "skew", "alignment_drift", "ref_speed", "ref_vspeed",
                  "creator_pending", "creator_failed", "evidence_lost", "shazam_partial"):
            d = EO.judge_logged(dict(POCKETFUL, vetoes=[v]))
            self.assertFalse(d["fire"], v)
            self.assertIn(v, d["vetoes"])

    def test_skew_bar_is_tighter_than_fastorig_veto(self):
        row = dict(POCKETFUL, bh=[list(h) for h in POCKETFUL["bh"]])
        row["bh"][2][4] = 0.009              # under fastorig's 0.02 veto, over 0.006
        d = EO.judge_logged(row)
        self.assertIn("skew_early", d["vetoes"])

    def test_windows_must_span_four_seconds(self):
        row = dict(POCKETFUL, bh=[[0.0, 12, 1.0, 0.0, 0.0001]] * 3)
        self.assertIn("one_window", EO.judge_logged(row)["vetoes"])

    def test_hits_with_no_skew_reading_do_not_fire(self):
        row = dict(POCKETFUL, bh=[[o, 12, 1.0 + o, None, None] for o in (0.0, 6.0, 12.0)])
        self.assertIn("no_skew", EO.judge_logged(row)["vetoes"])


def hit(off, moff, fs=0.0004, ts=0.0006, title="Pocketful of Sunshine", sid="1", rate=1.0, **kw):
    h = {"title": title, "sid": sid, "off": off, "rate": rate, "span": 12, "fs": fs, "ts": ts,
         "moff": moff, "kept": False, "junk": False}
    h.update(kw)
    return h


def clean():
    return {"shazam_reliable": True, "rate": 1.0, "speed": "as posted",
            "base_title": "Pocketful of Sunshine", "base_artist": "Natasha Bedingfield",
            "base_sid": "1", "edit_words_re": EDIT_WORDS, "credit_names_edit": False, "desc": "",
            "hints": [], "later_window": {"same": True},
            "hits": [hit(0.0, 111.1), hit(6.0, 117.1), hit(12.0, 123.1), hit(18.0, 129.1)],
            "ref": {"why": "pending"}}


class Live(unittest.TestCase):
    """decide(x) on server._orig_inputs-shaped input: the same judge as the replay."""

    def test_clean_input_fires_without_any_studio_check(self):
        d = EO.decide(clean())
        self.assertTrue(d["fire"], d)

    def test_caption_with_an_edit_word(self):
        x = clean()
        x["desc"] = "pocketful of sunshine #slowedandreverb"
        self.assertIn("caption_names_edit", EO.decide(x)["vetoes"])

    def test_comment_hint_names_an_edit(self):
        x = clean()
        x["hints"] = ["this the sped up version?"]
        self.assertIn("comments_name_edit", EO.decide(x)["vetoes"])

    def test_owner_tags(self):
        x = clean()
        x["owner_edit_tags"] = ["bassboosted"]
        self.assertFalse(EO.decide(x)["fire"])

    def test_a_second_song_at_one_x(self):
        x = clean()
        x["hits"].append(hit(24.0, 3.0, title="Something Else", sid="2"))
        self.assertIn("second_song", EO.decide(x)["vetoes"])

    def test_counter_speed_hits_do_not_count_as_base_hits(self):
        x = clean()
        x["hits"] = [hit(0.0, 111.1), hit(6.0, 117.1),
                     hit(12.0, 50.0, rate=0.85), hit(18.0, 60.0, rate=0.85)]
        self.assertIn("few_hits", EO.decide(x)["vetoes"])

    def test_offsets_that_do_not_advance_with_the_clip(self):
        x = clean()
        x["hits"] = [hit(0.0, 111.1), hit(6.0, 140.0), hit(12.0, 90.0), hit(18.0, 129.1)]
        self.assertIn("alignment_drift", EO.decide(x)["vetoes"])

    def test_title_names_an_edit(self):
        x = clean()
        x["base_title"] = "Pocketful of Sunshine (Sped Up)"
        for h in x["hits"]:
            h["title"] = x["base_title"]
        self.assertFalse(EO.decide(x)["fire"])

    def test_meter_vetoes_kept_out_are_exactly_the_four(self):
        self.assertEqual(EO.METER_VETOES, frozenset(("ref_eq", "ref_bass", "ref_reverb", "ref_8d")))
        # the bass one is replaced, not dropped: fastorig's ref_bass bar (|1 dB|) is judged here at
        # the live-calibrated -2 dB instead
        x = clean()
        x["ref"] = {"aligned": True, "bass_delta": 0.4, "meter": {"eq_low": -1.5, "tail": 2.0, "mod": 2.0}}
        self.assertIn("ref_bass", FO.vetoes(x))
        self.assertTrue(EO.decide(x)["fire"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
