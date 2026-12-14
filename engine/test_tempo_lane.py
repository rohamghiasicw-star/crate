"""Offline tests for CRATE_TEMPO_LANE (wave 3, 2026-12-13): tempo_lane_plan decides when the pool
would end "closest upload, not crowned (tempo)" and what to search; tempo_rows picks the downloads.
Rows shaped like the live ISC06 scan (reel Dg5V6EoIgvx, 2026-12-13 closest_pick). No network.
run: /usr/bin/python3 test_tempo_lane.py"""
import unittest

import crate_engine as E


def c(title, core, fp, v, uploader="u", url=None, scored=True, dur=60):
    r = {"title": title, "core": core, "fp": fp, "vspeed": v, "uploader": uploader,
         "source": "soundcloud", "duration": str(dur),
         "url": url or "https://soundcloud.com/x/" + str(abs(hash(title)))}
    if scored:
        r["_done"] = True
        r["path"] = "/tmp/x.wav"
    return r


ISC = [c("ISC06 - YOUTHISENDING(Slowed + reverb)", 1.0, 0.71, 0.8817, uploader="vizzikv tvinkk"),
       c("ISC06 (slowed) - YOUTHISENDING", 1.0, 0.69, 0.8706),
       c("Subaru x ISC06 (YOUTHISENDING)", 1.0, 0.62, 0.8743)]


class Plan(unittest.TestCase):
    def test_isc06_fires_super_slowed(self):
        p = E.tempo_lane_plan(ISC, "ISC06 (Slowed)", "YOUTHISENDING", "slowed")
        self.assertIsNotNone(p)
        self.assertEqual(p["dir"], "super slowed")
        self.assertEqual(p["words"], ["reverb"])
        self.assertEqual(p["queries"][0], "ISC06 reverb super slowed")
        self.assertEqual(p["queries"][1], "vizzikv tvinkk ISC06 super slowed")
        self.assertEqual(p["queries"][2], "ISC06 super slowed")
        self.assertEqual(p["tied"]["fp"], 0.71)

    def test_a_row_inside_the_gate_means_no_lane(self):
        pool = ISC + [c("ISC06 super slowed", 0.97, 0.66, 1.03)]
        self.assertIsNone(E.tempo_lane_plan(pool, "ISC06 (Slowed)", "YOUTHISENDING"))

    def test_close_enough_means_no_lane(self):
        self.assertIsNone(E.tempo_lane_plan([c("ISC06 slowed", 1.0, 0.8, 0.965)], "ISC06"))

    def test_low_fp_is_tied_but_other_songs_are_not(self):
        # lab 2026-12-14: Devil eyes' tied row read core 1.000 fp 0.552 at 0.90x; off-tempo fp is low
        p = E.tempo_lane_plan([c("Devil eyes (speed up + bass boosted)", 1.0, 0.552, 0.8972)], "Devil Eyes")
        self.assertIsNotNone(p)
        self.assertIsNone(E.tempo_lane_plan([c("other song slowed", 1.0, 0.9, 0.88)], "ISC06"))

    def test_an_in_gate_row_under_the_fp_floor_does_not_block(self):
        # lab 2026-12-14, Montagem: "MONTAGEM - ORQUESTRA SINFONICA 2" core 0.711 fp 0.510 at 1.000,
        # refused as another song; the tied Ultra Slowed row core 0.986 at 0.883
        pool = [c("Montagem Fim Proximo 2 (Ultra Slowed)", 0.986, 0.6427, 0.8832),
                c("MONTAGEM - ORQUESTRA SINFONICA 2", 0.7107, 0.51, 1.0)]
        p = E.tempo_lane_plan(pool, "Montagem Fim Proximo 2")
        self.assertIsNotNone(p)
        self.assertEqual(p["dir"], "super slowed")
        pool[1]["fp"] = 0.70
        self.assertIsNone(E.tempo_lane_plan(pool, "Montagem Fim Proximo 2"))

    def test_under_core_same_needs_the_artist(self):
        r = c("Paparazzi slowed", 0.80, 0.6, 0.88)
        self.assertIsNone(E.tempo_lane_plan([r], "Paparazzi", "Kim Dracula"))
        r["title"] = "Paparazzi - Kim Dracula {Slowed}"
        self.assertIsNotNone(E.tempo_lane_plan([r], "Paparazzi", "Kim Dracula"))

    def test_unscored_rows_do_not_count(self):
        self.assertIsNone(E.tempo_lane_plan([c("ISC06 slowed", 1.0, 0.9, 0.88, scored=False)],
                                            "ISC06"))

    def test_plain_upload_faster_than_clip_says_sped_up(self):
        p = E.tempo_lane_plan([c("Misery - pupsies", 1.0, 0.9, 1.12, uploader="pups")], "Misery")
        self.assertEqual(p["dir"], "sped up")
        self.assertEqual(p["queries"][0], "Misery pupsies sped up")

    def test_slowed_upload_clip_faster_uses_the_clip_direction(self):
        p = E.tempo_lane_plan([c("Misery slowed", 1.0, 0.9, 1.12)], "Misery", known_dir="slowed")
        self.assertEqual(p["dir"], "slowed")

    def test_locked_speed_wins(self):
        r = c("ISC06 slowed", 1.0, 0.9, 0.88)
        r["vspeed_locked"] = 1.01
        self.assertIsNone(E.tempo_lane_plan([r], "ISC06"))


class Rows(unittest.TestCase):
    def test_picks(self):
        want = {"isc06"}
        found = [(c("ISC06 slowed + reverb", None, None, None, scored=False,
                    url="https://soundcloud.com/a/1"), 0, 2),
                 (c("ISC06 super slowed + reverb", None, None, None, scored=False,
                    url="https://soundcloud.com/a/2"), 1, 5),
                 (c("Other thing super slowed", None, None, None, scored=False,
                    url="https://soundcloud.com/a/3"), 0, 1),
                 (c("ISC06 super slowed full mix compilation", None, None, None, scored=False,
                    url="https://soundcloud.com/a/4", dur=3600), 0, 3),
                 (c("ISC06 super slowed short", None, None, None, scored=False,
                    url="https://soundcloud.com/a/5", dur=5), 0, 4),
                 (ISC[0], 0, 0)]
        rows = E.tempo_rows(found, ISC, want, "super slowed")
        urls = [r["url"] for r in rows]
        self.assertEqual(urls, ["https://soundcloud.com/a/2", "https://soundcloud.com/a/1"])
        self.assertTrue(all(r["tempo_new"] and r["recall_why"] == "tempo" for r in rows))

    def test_mashups_go_after_unless_the_tied_one_is(self):
        found = [(c("awhh poor angstrommm x ISC06 (SUPER SLOWED)", None, None, None, scored=False,
                    url="https://soundcloud.com/m/1"), 0, 1),
                 (c("ISC06 (Super slowed Reverb)", None, None, None, scored=False,
                    url="https://soundcloud.com/m/2"), 0, 2)]
        rows = E.tempo_rows(found, [], {"isc06"}, "super slowed", tied_title="ISC06 (slowed)")
        self.assertEqual([r["url"] for r in rows][0], "https://soundcloud.com/m/2")
        rows = E.tempo_rows(found, [], {"isc06"}, "super slowed", tied_title="Subaru x ISC06")
        self.assertEqual([r["url"] for r in rows][0], "https://soundcloud.com/m/1")

    def test_soundcloud_only_and_the_pool_title_counts(self):
        yt = c("ISC06 super slowed", None, None, None, scored=False, url="https://www.youtube.com/watch?v=x")
        yt["source"] = "youtube"
        pooled = c("LIGHTS", None, None, None, scored=False, url="https://soundcloud.com/p/lights")
        found = [(yt, 0, 1), (dict(pooled, title="ISC06 super slowed"), 0, 2)]
        self.assertEqual(E.tempo_rows(found, [pooled], {"isc06"}, "super slowed"), [])

    def test_cap(self):
        found = [(c("ISC06 slowed %d" % i, None, None, None, scored=False,
                    url="https://soundcloud.com/b/%d" % i), 0, i) for i in range(9)]
        self.assertEqual(len(E.tempo_rows(found, [], {"isc06"}, "slowed")), E.TEMPO_LANE_DL)


if __name__ == "__main__":
    unittest.main()
