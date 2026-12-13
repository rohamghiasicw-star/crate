"""Offline tests for FIG_FP_HOLD (wave 3, 2026-12-13): _crown_by_figure must not move the crown
off a saturated row whose raw fp leads the target by >= 0.08. Rows carry the numbers of the real
mason gate scans (lab-w2base / lab-w2new tlog, 2026-12-13) and the AKAI live move (2026-12-12).
Imports server.py as a module: no HTTP server, no scan, no network.
run: /usr/bin/python3 test_fig_fp_hold.py"""
import os
import sys
import tempfile
import unittest
import atexit
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="figfp.")
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "CRATE_PERSIST_DIR": os.path.join(TMP, "store"), "PORT": "8993",
                   "ADDIFY_X_ALERT": "0", "CRATE_TIMING": os.path.join(TMP, "tlog.jsonl")})
sys.path.insert(0, HERE)
import server as S          # noqa: E402


def cand(title, url, core, fp, vspeed=1.0, slope=0.05, bass=0.0):
    return {"title": title, "url": url, "core": core, "fp": fp, "vspeed": vspeed,
            "slope_delta": slope, "bass_delta": bass, "uploader": "u", "source": "soundcloud"}


AARON = cand("Teach Me How to Dougie x Only Time - Cali Swag District x Enya (Mashup)",
             "https://soundcloud.com/aaron/teach-me-how-to-dougie-x-only", 1.0, 0.8225, slope=0.9)
GUAPP = cand("How To Dougie Freestyle", "https://soundcloud.com/guapp/how-to-dougie-freestyle", 1.0, 0.704)


def run(rows, top):
    clean = [(i, c, None) for i, c in enumerate(rows)]
    shown = {c["url"] for c in rows}
    return S._crown_by_figure(clean, top, None, shown, lambda c, sv: True, lambda c: None)


class FigFpHold(unittest.TestCase):
    def setUp(self):
        self._saved = S.FIG_FP_HOLD

    def tearDown(self):
        S.FIG_FP_HOLD = self._saved

    def test_figures_are_what_the_gate_logged(self):
        self.assertEqual(S._version_figure(S._cand_row(AARON), True)[0], 90)
        self.assertEqual(S._version_figure(S._cand_row(GUAPP), True)[0], 100)

    def test_mason_keeps_aaron(self):
        top, _sv, info = run([AARON, GUAPP], AARON)
        self.assertIs(top, AARON)
        self.assertFalse(info["moved"])
        self.assertEqual(info["fp_hold"][0]["title"], GUAPP["title"])

    def test_flag_off_is_the_old_move(self):
        S.FIG_FP_HOLD = False
        top, _sv, info = run([AARON, GUAPP], AARON)
        self.assertIs(top, GUAPP)
        self.assertTrue(info["moved"])

    def test_akai_small_lead_still_moves(self):
        # live 2026-12-12: walk pick YouTube Y9P fp 0.6771 (fig 90), moved to arala fp 0.671
        # (fig 100); the owner's correction names arala. A 0.006 lead must not hold.
        y9p = cand("UdieNnx - AKAI (Super Slowed + Reverb)", "https://www.youtube.com/watch?v=Y9P",
                   1.0, 0.6771, slope=0.9)
        arala = cand("UdieNnx - AKAI (Super Slowed + Reverb)",
                     "https://soundcloud.com/arala1320/udiennx-akai-super-slowed", 1.0, 0.671)
        top, _sv, info = run([y9p, arala], y9p)
        self.assertIs(top, arala)
        self.assertTrue(info["moved"])

    def test_unsaturated_target_is_not_held(self):
        # I Don't Like (graded lab): top core 1.0 leads a core 0.709 row by 0.118 fp; the hold
        # is only for two saturated rows, the core already separates these
        low = dict(GUAPP, core=0.98)
        self.assertFalse(S._fig_fp_hold(AARON, low))

    def test_edges(self):
        self.assertTrue(S._fig_fp_hold(AARON, dict(GUAPP, fp=0.8225 - 0.08)))
        self.assertFalse(S._fig_fp_hold(AARON, dict(GUAPP, fp=0.8225 - 0.079)))
        self.assertFalse(S._fig_fp_hold(AARON, dict(GUAPP, fp=None)))
        self.assertFalse(S._fig_fp_hold(None, GUAPP))

    def test_hold_skips_only_the_held_row(self):
        # a third saturated row with fp above the pick still takes the crown on its figure
        better = cand("aaron reup", "https://soundcloud.com/x/aaron-reup", 1.0, 0.85)
        top, _sv, info = run([AARON, GUAPP, better], AARON)
        self.assertIs(top, better)


if __name__ == "__main__":
    unittest.main()
