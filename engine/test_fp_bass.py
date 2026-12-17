"""Offline tests for CRATE_FP_BASS (crown-ebro-1216): a saturated row in a lower bass_off tier whose
raw fp leads the crown by FP_LEAD, read the same way, and that sits nearer the clip's own EQ goes
first. Rows carry the numbers of Konnor's Everyday Bro scan (vt.tiktok.com/ZSGu8G6fu, live tlog
16 Dec 2026 and its replay on the test box lab, rank_key tuples logged by a diag build of 24876ae).
Imports crate_engine as a module: no server, no scan, no network.
run: /usr/bin/python3 test_fp_bass.py"""
import ast
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.pop("CRATE_TIMING", None)
sys.path.insert(0, HERE)
import crate_engine as E    # noqa: E402

BASS_I = 8
CLIP_TILT = 14.64


def row(title, fp, tilt, bass_off, plays, seek=5.69, core=1.0, speed=0, comp=0, orig=0, fq=-0.9):
    k = (0, 1, 0, 0, 1, 0, 0, speed, bass_off, comp, orig, fq, -plays)
    return {"title": title, "fp": fp, "cand_tilt": tilt, "core": core, "seek_at": seek, "_k": k,
            "plays": plays}


def pool():
    # the replayed scan's ranked list, in rank_key order (rank_dbg, lab-ebro-diag 04:20 UTC)
    return [
        row("Jake Paul - It's Everyday Bro (Bass Boosted Remix)", 0.8403, 29.83, 0, 33002, fq=-1.0),
        row("Jake Paul - It's Everyday Bro Feat.Team 10 (LIGHTLY BASS BOOSTED)", 0.8728, 28.46, 0, 1093, fq=-1.0),
        row("Jake Paul - It's Everyday Bro (Song) Feat. Team 10 (Bass Boosted)", 0.8181, 30.28, 0, 541, fq=-1.0),
        row("Jake Paul Feat. Team 10 - It's Everyday Bro (Ultra Bass Booster Version)", 0.6306, 26.14, 1,
            1985, seek=None, fq=-0.95),
        row("Its Everyday Bro Bass Boosted", 0.8608, 22.54, 2, 2563, fq=-0.95),
        row("Jake Paul - Its Everyday Bro Feat. Team 10 (Explicit)", 0.8879, 17.49, 3, 8134421),
        row("It's Everyday Bro ft. Team 10 (Song) - Explicit", 0.6301, 15.49, 4, 2155444, seek=None),
        row("It's Everyday Bro Remix (Bass Boosted And Distorted)", 0.9397, 15.56, 4, 6196, seek=5.81),
        row("it's everyday bro (extreme bass boosted)", 0.9429, 14.37, 4, 473, seek=5.81),
        row("Its everyday bro bass boosted", 0.6272, 13.31, 4, 162, seek=None),
    ]


def pick(rows, **kw):
    return E.fp_bass_pick(rows, lambda c: c["_k"], CLIP_TILT, BASS_I, **kw)


class FpBass(unittest.TestCase):
    def test_everyday_bro_crowns_docspicyweed(self):
        p, info = pick(pool())
        self.assertIsNotNone(p)
        self.assertEqual(p["title"], "It's Everyday Bro Remix (Bass Boosted And Distorted)")
        self.assertAlmostEqual(info["lead"], 0.1026, places=4)
        self.assertEqual(info["best"], "it's everyday bro (extreme bass boosted)")

    def test_copies_fall_to_rank_order(self):
        # safeguarded's copy reads 0.0032 higher; rank order (plays) picks between copies
        rows = pool()
        p, _ = pick(rows)
        self.assertEqual(p["plays"], 6196)
        p, info = pick(rows, eps=0.001)
        self.assertEqual(p["plays"], 473)

    def test_lead_under_fp_lead_stays(self):
        rows = pool()
        rows[0]["fp"] = 0.87           # 0.0729 behind the best: not a lead
        p, info = pick(rows)
        self.assertIsNone(p)
        self.assertEqual(info["why"], "lead")

    def test_crown_tier_holding_a_copy_stays(self):
        rows = pool()
        rows[1]["fp"] = 0.93           # a crown-tier row within FP_COPY_EPS of the best
        p, info = pick(rows)
        self.assertIsNone(p)
        self.assertEqual(info["why"], "crown tier has a copy")

    def test_mover_must_be_nearer_the_clip_eq(self):
        rows = pool()
        for c in rows[7:9]:
            c["cand_tilt"] = 45.0      # further from the clip than the crown: bass_off stands
        p, info = pick(rows)
        self.assertIsNone(p)
        self.assertEqual(info["why"], "not nearer the clip's eq")

    def test_head_reads_never_move_anything(self):
        rows = pool()
        rows[0]["seek_at"] = None      # crown read on its head: no aligned fp to compare
        p, info = pick(rows)
        self.assertIsNone(p)
        rows = pool()
        for c in rows[7:9]:
            c["seek_at"] = None        # movers read on their heads only
        p, info = pick(rows)
        self.assertIsNone(p)
        # every row a head read (live bouch 13 Dec shape: head fp 0.775 over the crown's 0.668)
        rows = pool()
        for c in rows:
            c["seek_at"] = None
        self.assertIsNone(pick(rows)[0])

    def test_clip_side_section_counts_as_a_section_read(self):
        rows = pool()
        for c in rows:
            if c["seek_at"] is not None:
                c["seek_clip_at"], c["seek_at"] = 3.0, None
        p, _ = pick(rows)
        self.assertEqual(p["plays"], 6196)

    def test_other_speed_tier_never_moves(self):
        rows = pool()
        for c in rows[7:9]:
            c["_k"] = c["_k"][:7] + (1,) + c["_k"][8:]
        p, info = pick(rows)
        # what is left below is the Explicit row, 0.0476 ahead of the crown: nothing moves
        self.assertIsNone(p)
        self.assertEqual(info["best"], "Jake Paul - Its Everyday Bro Feat. Team 10 (Explicit)")
        self.assertEqual(info["why"], "lead")

    def test_compilation_or_demoted_original_never_jumps(self):
        rows = pool()
        for c in rows[7:9]:
            c["_k"] = c["_k"][:9] + (1,) + c["_k"][10:]
        p, _ = pick(rows)
        self.assertIsNone(p)
        rows = pool()
        for c in rows[7:9]:
            c["_k"] = c["_k"][:10] + (1,) + c["_k"][11:]
        p, _ = pick(rows)
        self.assertIsNone(p)

    def test_unsaturated_crown_or_mover_stays(self):
        rows = pool()
        rows[0]["core"] = 0.94
        self.assertIsNone(pick(rows)[0])
        rows = pool()
        for c in rows[7:9]:
            c["core"] = 0.9
        self.assertIsNone(pick(rows)[0])

    def test_rank_key_bass_off_index(self):
        """_RK_BASS must name bass_off in rank_key's returned tuple."""
        with open(os.path.join(HERE, "crate_engine.py")) as f:
            tree = ast.parse(f.read())
        fe = next(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and n.name == "_find_edit_body")
        rk = next(n for n in ast.walk(fe) if isinstance(n, ast.FunctionDef) and n.name == "rank_key")
        ret = [n for n in ast.walk(rk) if isinstance(n, ast.Return) and isinstance(n.value, ast.Tuple)][-1]
        elt = ret.value.elts[BASS_I]
        self.assertIsInstance(elt, ast.Name)
        self.assertEqual(elt.id, "bass_off")
        assigns = [n for n in ast.walk(fe) if isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == "_RK_BASS" for t in n.targets)]
        self.assertEqual(len(assigns), 1)
        self.assertEqual(assigns[0].value.value, BASS_I)

    def test_flag_default_on(self):
        self.assertTrue(E.FP_BASS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
