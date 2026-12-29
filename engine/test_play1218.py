"""Offline tests for play-1218: CRATE_RESPED_LEAD (server _resped_pick / _resped_lead and the page's
rspRow / closestRow / vfPick) and the playbook rules in crate_engine (CRATE_LYRIC_PLUS, CRATE_HINT_PAIR,
CRATE_CAPTION_EDIT_Q). Rows are shaped like the lab payloads of 18 Dec 2026 (Cinnamon Girl
Dgmh3vPoFEE, the Herdplatte pick DgoRj7poKPc from live's closest_pick row). No HTTP server, no scan,
no network. run: /usr/bin/python3 test_play1218.py"""
import atexit
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="play1218.")
atexit.register(shutil.rmtree, TMP, True)
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "CRATE_PERSIST_DIR": os.path.join(TMP, "store"), "PORT": "8994",
                   "ADDIFY_X_ALERT": "0", "CRATE_TIMING": os.path.join(TMP, "tlog.jsonl")})
os.environ.pop("CRATE_RESPED_LEAD", None)
sys.path.insert(0, HERE)
import server as S          # noqa: E402
import crate_engine as E    # noqa: E402


def row(title, url, core, fp, v, gate=None, bass=0.0, fig=25, uploader="u"):
    r = {"title": title, "url": url, "core": core, "fp_raw": fp, "vspeed": v, "bass": bass, "fig": fig,
         "uploader": uploader, "source": "soundcloud"}
    if gate:
        r["gate"] = {"kind": gate, "why": "x"}
    return r


def cinnamon(exact=None, source=False):
    rows = [row("Darlana Cinnemon Baby - KURDAYETI", "https://sc/darl", 1.0, 0.5574, 1.0096, "othersong"),
            row("Cinnamon girl - lana del Rey (slowed)", "https://sc/slowed", 1.0, 0.7388, 0.9089, "tempo", 9.0),
            row("violet, blue, green, red to keep me out, I win [cinnamon girl]", "https://sc/violet", 1.0, 0.7542,
                0.7365, "tempo", 8.8),
            row("Cinnamon girl - Lana Delray X H2R (Slowed & Reverb )", "https://sc/h2r", 0.875, 0.6987, 1.0,
                "othersong")]
    res = {"result": "found", "base_song": "Cinnamon Girl", "base_artist": "Lana Del Rey", "speed": "slowed ~0.84x",
           "candidates": rows, "exact": exact, "url": "https://www.instagram.com/reel/Dgmh3vPoFEE/"}
    if source:
        res["crown_is_source"] = True
    S._closest_pick(res)
    return res


def last_log(stage):
    out = None
    for line in open(os.environ["CRATE_TIMING"]):
        r = json.loads(line)
        if r.get("stage") == stage:
            out = r
    return out


class RespedPick(unittest.TestCase):
    def test_cinnamon_leads_the_nearest_speed_inside_the_fp_band(self):
        # violet reads the top fp (0.7542) but 0.74x; the "(slowed)" upload is 0.015 behind at 0.91x
        r, info = S._resped_pick(cinnamon())
        self.assertEqual(r["url"], "https://sc/slowed")
        self.assertEqual(info["rate"], 0.91)
        self.assertEqual(info["line"], "This reel plays it at 0.91x")
        self.assertEqual(info["dir"], "slower")

    def test_a_crown_is_never_touched(self):
        ex = row("Cinnamon girl exact", "https://sc/exact", 1.0, 0.80, 1.0)
        r, why = S._resped_pick(cinnamon(exact=ex))
        self.assertIsNone(r)
        self.assertEqual(why, "crowned")

    def test_a_source_crown_with_the_stronger_fp_stays(self):
        ex = row("Lana Del Rey - Cinnamon Girl (Official)", "https://sc/official", 1.0, 0.90, 0.84)
        r, why = S._resped_pick(cinnamon(exact=ex, source=True))
        self.assertIsNone(r)
        self.assertTrue(why.startswith("source crown fp"))

    def test_a_weaker_source_crown_gives_way(self):
        ex = row("Lana Del Rey - Cinnamon Girl (Official)", "https://sc/official", 1.0, 0.65, 0.84)
        r, info = S._resped_pick(cinnamon(exact=ex, source=True))
        self.assertEqual(r["url"], "https://sc/slowed")
        self.assertTrue(info["over_source"])

    def test_untitled_row_needs_the_higher_fp(self):
        base = {"result": "found", "base_song": "'Die Herdplatte' - 100° (2013 Remastered Version)",
                "base_artist": "Timo Maas & Gary D.", "speed": "slowed ~0.93x"}
        pick = row("We Like To Party - Slowed Tiktok Version Instrumental Best Part Loop", "https://yt/pick", 1.0,
                   0.762, 0.826, "tempo")
        r, info = S._resped_pick(dict(base, candidates=[pick]))
        self.assertEqual(r["url"], "https://yt/pick")
        self.assertFalse(info["named"])
        self.assertEqual(info["line"], "This reel plays it at 0.83x")
        weak = dict(pick, fp_raw=0.72)
        r, why = S._resped_pick(dict(base, candidates=[weak]))
        self.assertIsNone(r)

    def test_rows_that_are_not_tempo_or_eq_refusals_never_lead(self):
        for gate in (None, "othersong", "null", "official", "speedclaim", "rendition"):
            res = {"result": "found", "base_song": "Cinnamon Girl", "base_artist": "Lana Del Rey",
                   "candidates": [row("Cinnamon girl (slowed)", "https://sc/a", 1.0, 0.9, 0.9, gate)]}
            self.assertIsNone(S._resped_pick(res)[0], gate)

    def test_core_below_same_or_unmeasured_tempo_never_leads(self):
        res = {"result": "found", "base_song": "Cinnamon Girl", "base_artist": "Lana Del Rey",
               "candidates": [row("Cinnamon girl (slowed)", "https://sc/a", 0.94, 0.9, 0.9, "tempo")]}
        self.assertIsNone(S._resped_pick(res)[0])
        r2 = row("Cinnamon girl (slowed)", "https://sc/a", 1.0, 0.9, 0.9, "tempo")
        r2["tempo_unmeasured"] = True
        self.assertIsNone(S._resped_pick(dict(res, candidates=[r2]))[0])

    def test_tempo_row_inside_two_percent_is_not_another_speed(self):
        res = {"result": "found", "base_song": "Cinnamon Girl", "base_artist": "Lana Del Rey",
               "candidates": [row("Cinnamon girl (slowed)", "https://sc/a", 1.0, 0.9, 1.015, "tempo")]}
        self.assertIsNone(S._resped_pick(res)[0])

    def test_a_clip_at_its_own_speed_never_leads_with_an_off_speed_upload(self):
        res = cinnamon()
        res["speed"] = "as posted"
        r, why = S._resped_pick(res)
        self.assertIsNone(r)

    def test_the_reel_undoing_the_uploads_speed_word_never_leads(self):
        # help_urself ZPFS798od (right-voted song card): a "Slowed" upload the reel plays 1.23x faster
        res = {"result": "found", "base_song": "help_urself", "base_artist": "Ezekiel", "speed": "sped up ~1.10x",
               "candidates": [row("Ezekiel - help_urself (Slowed + Reverb + Bass Boosted)", "https://yt/a", 1.0, 0.85,
                                  1.2346, "tempo")]}
        self.assertIsNone(S._resped_pick(res)[0])
        res["candidates"][0]["vspeed"] = 0.85            # the same word, same direction: it can lead
        res["speed"] = "slowed ~0.80x"
        self.assertIsNotNone(S._resped_pick(res)[0])

    def test_tilt_row_says_the_bass(self):
        res = {"result": "found", "base_song": "Heroes Tonight", "base_artist": "Janji & Johnning",
               "candidates": [row("Janji - Heroes Tonight (slowed)", "https://sc/a", 1.0, 0.8, 1.0, "tilt", 9.5)]}
        r, info = S._resped_pick(res)
        self.assertIsNone(info["rate"])
        self.assertEqual(info["line"], "This reel plays it with more bass")
        res["candidates"][0]["bass"] = -9.5
        self.assertEqual(S._resped_pick(res)[1]["line"], "This reel plays it with less bass")

    def test_flag_modes(self):
        old = S.RESPED_LEAD
        try:
            S.RESPED_LEAD = "off"
            res = cinnamon()
            before = json.dumps(res, sort_keys=True)
            S._resped_lead(res)
            self.assertEqual(json.dumps(res, sort_keys=True), before)
            S.RESPED_LEAD = "measure"
            S._resped_lead(res)
            self.assertEqual(json.dumps(res, sort_keys=True), before)
            lg = last_log("resped_lead")
            self.assertTrue(lg["fired"])
            self.assertEqual(lg["chosen"], "https://sc/slowed")
            S.RESPED_LEAD = "on"
            S._resped_lead(res)
            cl = res["closest"]
            self.assertEqual((cl["kind"], cl["url"]), ("upload", "https://sc/slowed"))
            self.assertEqual(cl["resped"]["line"], "This reel plays it at 0.91x")
            self.assertIsNone(res.get("exact"))         # display only: nothing is crowned
        finally:
            S.RESPED_LEAD = old

    def test_default_is_off(self):
        self.assertEqual(S.RESPED_LEAD, "off")


class RespedPage(unittest.TestCase):
    """The page's own functions in node: rspRow / rspLine / closestRow / vfPick."""

    def run_js(self, payloads):
        node = shutil.which("node") or shutil.which("nodejs")
        if not node:
            self.skipTest("no node")
        html = open(os.path.join(HERE, "crate.html"), encoding="utf-8").read()
        js = []
        for name in ("CL_NOT_SAME", "CL_SKIP", "CL_SPLIT", "CL_ASPLIT"):
            js.append(re.search(r"^var %s=.*$" % name, html, re.M).group(0))
        for fn in ("clWords", "clNamesSong", "clArtistNamed", "clStands", "rspRow", "rspLine", "closestRow",
                   "ncCrowned", "ncSpeed", "ncSaid", "vfPick"):
            m = re.search(r"^function %s\(.*?(?=^function |^var |^/\*)" % fn, html, re.M | re.S)
            self.assertIsNotNone(m, fn)
            js.append(m.group(0))
        prog = ("var CORE_KEEP=0.5, CORE_SAME=0.95;\nfunction vfig(m){return m;}\nfunction vmatch(c){return c.fig||0;}\n"
                "function byMatch(c){return c;}\n%s\nvar P=%s;\nconsole.log(JSON.stringify(P.map(function(d){"
                "var cr=closestRow(d,d.candidates||[]); var pk=vfPick(d);"
                "return [rspRow(d)&&rspRow(d).url, rspLine(d), cr&&cr.url, pk&&pk.title, pk&&pk.url];})));"
                % ("\n".join(js), json.dumps(payloads)))
        f = os.path.join(TMP, "rsp.js")
        open(f, "w", encoding="utf-8").write(prog)
        return json.loads(subprocess.run([node, f], capture_output=True, text=True, check=True).stdout)

    def test_page_leads_with_the_server_pick_and_votes_on_it(self):
        old = S.RESPED_LEAD
        try:
            S.RESPED_LEAD = "on"
            on = cinnamon()
            S._resped_lead(on)
        finally:
            S.RESPED_LEAD = old
        off = cinnamon()
        herd = {"result": "found", "base_song": "'Die Herdplatte' - 100°", "base_artist": "Timo Maas & Gary D.",
                "speed": "slowed ~0.93x",
                "candidates": [row("We Like To Party - Slowed Tiktok Version", "https://yt/pick", 1.0, 0.762, 0.826,
                                   "tempo")]}
        herd["closest"] = {"kind": "upload", "url": "https://yt/pick", "title": "x",
                           "resped": {"line": "This reel plays it at 0.83x"}}
        got = self.run_js([on, off, herd])
        self.assertEqual(got[0], ["https://sc/slowed", "This reel plays it at 0.91x", "https://sc/slowed",
                                  "Cinnamon girl - lana del Rey (slowed)", "https://sc/slowed"])
        # flag off: the closest card keeps the server's own pick, the vote keeps the song at its speed
        self.assertEqual(got[1][:2], [None, ""])
        self.assertEqual(got[1][3:], ["Cinnamon Girl (slowed ~0.84x)", ""])
        # a title that does not name the song still leads when the server vouched for it by fp
        self.assertEqual(got[2], ["https://yt/pick", "This reel plays it at 0.83x", "https://yt/pick",
                                  "We Like To Party - Slowed Tiktok Version", "https://yt/pick"])


class Playbook(unittest.TestCase):
    def test_caption_edit_words(self):
        self.assertEqual(E.caption_edit_words("song? slowed + bass boosted #fyp"), ["slowed", "bass boosted"])
        self.assertEqual(E.caption_edit_words("bass boosted, sped up, bass boost"), ["bass boosted", "sped up"])
        self.assertEqual(E.caption_edit_words("Super Slowed and Reverb (TikTok Version)"),
                         ["super slowed", "reverb", "tiktok version"])
        self.assertEqual(E.caption_edit_words("McLaren F1 #viral #fyp #dreamcar"), [])
        self.assertEqual(E.caption_edit_words(None), [])

    def test_caption_query_is_one_search(self):
        plan = E.target_plan("Cinnamon Girl", caption_words=["slowed", "bass boosted"])
        self.assertIn(("Cinnamon Girl slowed bass boosted", "style", ("bass", "boosted", "slowed")), plan)
        self.assertEqual(E.target_plan("Cinnamon Girl", caption_words=[]), [])

    def test_hint_pairs_only_for_another_song(self):
        self.assertEqual(E.hint_pairs(["Chunk up da deuce - Lil Keke"], "Diamonds in My Mouth"),
                         ["Chunk up da deuce", "Lil Keke"])
        # shares a word with the base: HINT_MASH's case, not a second song
        self.assertEqual(E.hint_pairs(["teach me how to dougie"], "Dougie Freestyle"), [])
        # a treatment or a link is not a song
        self.assertEqual(E.hint_pairs(["slowed reverb version", "https://soundcloud.com/x/y"], "Diamonds"), [])
        plan = E.target_plan("Diamonds in My Mouth", pair=E.hint_pairs(["Chunk up da deuce - Lil Keke"],
                                                                       "Diamonds in My Mouth"))
        qs = [q for q, k, n in plan if k == "pair"]
        self.assertIn("Diamonds in My Mouth x Chunk up da deuce", qs)
        self.assertIn("Lil Keke x Diamonds in My Mouth", qs)

    def test_lyric_plan_carries_the_direction_word(self):
        self.assertFalse(E.LYRIC_PLUS)                    # default off since the play-1218 bench
        E.LYRIC_PLUS = True
        self.addCleanup(setattr, E, "LYRIC_PLUS", False)
        plan = E.lyric_plan("STRUCT", ["mclaren", "f1", "gordon"], "slowed")
        qs = [q for q, _k, _n in plan]
        self.assertEqual(qs[:2], ["mclaren STRUCT", "mclaren f1 STRUCT"])
        self.assertIn("mclaren STRUCT slowed", qs)
        self.assertIn("f1 STRUCT slowed", qs)
        self.assertIn("gordon STRUCT", qs)
        old = E.LYRIC_PLUS
        try:
            E.LYRIC_PLUS = False
            self.assertEqual([q for q, _k, _n in E.lyric_plan("STRUCT", ["mclaren", "f1", "gordon"], "slowed")],
                             ["mclaren STRUCT", "mclaren f1 STRUCT"])
        finally:
            E.LYRIC_PLUS = old

    def test_lyric_keywords_three(self):
        kw = E.lyric_keywords("designed by Gordon Murray, the McLaren F1 is the fastest", n=3)
        self.assertEqual(len(kw), 3)
        self.assertIn("mclaren", kw)


class PaidHints(unittest.TestCase):
    """CRATE_IG_PAID_HINTS: the reader (HikerAPI mocked, no network) and the lane's plan."""

    def test_crown_near(self):
        self.assertIsNone(E.crown_near([{"core": 1.0, "fp": 0.70, "vspeed": 0.80}]))     # off speed
        self.assertIsNone(E.crown_near([{"core": 1.0, "fp": 0.60, "vspeed": 1.0}]))      # under the floor
        self.assertIsNotNone(E.crown_near([{"core": 0.9, "fp": 0.70, "vspeed": 1.03}]))

    def test_plan_names_and_direction(self):
        plan = E.paid_lane_plan(["Chunk up da deuce"], ["Lil Keke - Chunk Up Da Deuce"], "Diamonds", "slowed ~0.84x")
        qs = [q for q, _n in plan]
        self.assertEqual(qs[0], "Lil Keke Chunk Up Da Deuce")
        self.assertIn("Chunk up da deuce slowed", qs)
        self.assertEqual(E.paid_lane_plan(["https://soundcloud.com/x"], [], "Diamonds"), [])

    def test_reader_off_by_default_and_reads_the_viral_reel(self):
        import ig as IG
        self.assertFalse(IG.IG_PAID_HINTS)
        rows, info = IG.paid_hint_rows("https://www.instagram.com/reel/DhBDMZoyB9R/")
        self.assertEqual((rows, info["why"]), ([], "off"))
        mid = str(IG.shortcode_to_mediaid("DhBDMZoyB9R"))
        calls = []

        class R(object):
            def __init__(self, j):
                self.status_code, self._j = 200, j

            def json(self):
                return self._j

        def fake_get(url, params=None, headers=None, impersonate=None, timeout=None):
            calls.append((url.split(".com")[1], dict(params)))
            self.assertEqual(headers["x-access-key"], "k")
            if url.endswith("/v2/media/info/by/code"):
                return R({"media_or_ad": {"clips_metadata": {"original_sound_info": {
                    "audio_asset_id": 29169183682784075, "original_media_id": int(mid), "audio_parts": []}}}})
            if url.endswith("/v2/track/by/id"):
                return R({"response": {"items": [
                    {"media": {"pk": int(mid), "code": "DhBDMZoyB9R", "play_count": 100, "comment_count": 5}},
                    {"media": {"pk": 777, "code": "VIRAL", "play_count": 5000000, "comment_count": 900}}]}})
            return R({"response": {"comments": [{"text": "song is Moonlight by TXKUMOON", "comment_like_count": 40,
                                                 "user": {"username": "a"}}]}})
        old = (IG.IG_PAID_HINTS, IG.IG_PAID_KEY, IG._cr.get)
        try:
            IG.IG_PAID_HINTS, IG.IG_PAID_KEY, IG._cr.get = True, "k", fake_get
            rows, info = IG.paid_hint_rows("https://www.instagram.com/reel/DhBDMZoyB9R/")
        finally:
            IG.IG_PAID_HINTS, IG.IG_PAID_KEY, IG._cr.get = old
        self.assertEqual([c[0] for c in calls], ["/v2/media/info/by/code", "/v2/track/by/id", "/v2/media/comments"])
        self.assertEqual(calls[2][1], {"id": "777"})                 # the audio page's most viral reel
        self.assertEqual(info["calls"], 3)
        self.assertEqual(info["top"]["code"], "VIRAL")
        self.assertEqual(rows[0][0], "song is Moonlight by TXKUMOON")
        log = [json.loads(l) for l in open(os.environ["CRATE_TIMING"]) if '"ig_hiker"' in l]
        self.assertEqual(len(log), 3)
        self.assertFalse(any("k" == v for r in log for v in r.values()))   # the key is never logged


if __name__ == "__main__":
    unittest.main()
