"""Offline tests for CRATE_NATIVE_NAMES (onesong-1221): a song named in Cyrillic, Japanese or another
non-Latin alphabet keeps its name in the searches and in every title check; every other song comes
out byte for byte the same. Names from live's log, 14-21 Dec 2026. No server, no scan, no network.
run: /usr/bin/python3 test_native_names.py"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.pop("CRATE_TIMING", None)
sys.path.insert(0, HERE)
import crate_engine as E    # noqa: E402
import server as S          # noqa: E402

NV, ICE = "Не виновен", "Icegergert & A THIS 52"
DORA = "ドラえもんのうた"
LATIN = [("Glory", "25 Smoke"), ("Déjà Vu", "Beyoncé"), ("Señorita", "José Ñandú"), ("Über Alles", "Müller"),
         ("OH QUÉ SERÁ?", "deyty"), ("ФРУКТОВЫЙ"[:0] + "Fearless pt.II (Slowed)", "Lost Sky"),
         ("Moonlight", "Иван"), ("Three (Slowed)", "42RAIN"), ("𝓓𝓸𝓷 𝓣𝓸𝓵𝓲𝓿𝓮𝓻", "ᴀᴛᴍ"), ("7 Tearz 7 Doves", ""),
         ("RELAX (Ultra Slowed)", "x"), ("MONTAGEM LOST MEDIA", "DJ ZENITE")]
LABELS = ("as posted", "slowed ~0.85x", "sped up ~1.2x")


def queries(t, a, lab, handle="some.handle"):
    d = "slowed" if "slow" in lab else ("sped up" if "sped" in lab else None)
    row = [{"title": "%s (slowed) hoodtrap" % t, "core": .99, "vspeed": .9, "fp": .7}]
    return [E.build_queries("original sound", "nick", t, a, lab, handle=handle, hints=None, with_rescue=True),
            E.build_queries("original sound", "", t, a, lab, hints=["Song by X", t]),
            E.mashup_queries(t), E.mashup_queries(t, pair=[t, "Other Song"]),
            E.family_queries(t, a, lab, d, None, "original sound", "", row)[0],
            E.family_queries(t, a, lab, d, None, "x hoodtrap", "", [])[0],
            E.creator_queries(handle, "nick", t), E.sc_first_queries(t, lab)]


def count(x):
    return sum(len(i) for i in x) if isinstance(x, tuple) else len(x)


class Base(unittest.TestCase):
    def setUp(self):
        self._f = E.NATIVE_NAMES
        E.NATIVE_NAMES = True

    def tearDown(self):
        E.NATIVE_NAMES = self._f

    def off(self, fn, *a, **k):
        E.NATIVE_NAMES = False
        try:
            return fn(*a, **k)
        finally:
            E.NATIVE_NAMES = True


class TestFlag(Base):
    def test_default_is_off(self):
        if not os.environ.get("CRATE_NATIVE_NAMES"):
            self.assertFalse(self._f)

    def test_off_is_the_old_code(self):
        for s in (NV, DORA, "ФРУКТОВЫЙ 1.0", "Beyoncé"):
            self.assertEqual(self.off(E.nn_clean, s), E._clean(s))
            self.assertEqual(self.off(E.nn_fold, s), E._ascii_fold(s))
            self.assertEqual(self.off(E.nn_words, s), set())
        self.assertNotIn(NV, " ".join(self.off(E.build_queries, "", "", NV, ICE, "slowed")))


class TestLatinUnchanged(Base):
    def test_queries(self):
        for t, a in LATIN:
            for lab in LABELS:
                self.assertEqual(self.off(queries, t, a, lab), queries(t, a, lab), (t, lab))

    def test_title_checks_against_native_uploads(self):
        ups = ["Monster слоу Skillet", "Glory - Глория (slowed)", "Déjà Vu ремикс", "デジャヴ Moonlight (Slowed)",
               "Moonlight - Иван", "𝙂𝙡𝙤𝙧𝙮 (𝙨𝙡𝙤𝙬𝙚𝙙)", "Glory x Не виновен"]

        def checks(t, a):
            terms = {w for w in E._clean(t).lower().split() if len(w) >= 3}
            sw = S._closest_song_words(t)
            aw, an = S._closest_words(a, sw), S._closest_artist_names(a, sw)
            out = [sw, aw, an]
            for u in ups:
                c = {"title": u, "uploader": "Влад", "core": .7}
                out.append((E._fold_cov(c, terms), E._title_is_song(c, terms), E.mashup_kind(u, terms),
                            E._tgt_has(u, terms), E._style_title_ok(u, t),
                            E._seek_words(u, strip_tags=False, want=E._seek_words(t)),
                            S._closest_names_song(u, sw, aw), S._closest_artist_named(c, an),
                            S._crown_other_song(c, t, res={"base_artist": a})))
            return out
        for t, a in LATIN:
            self.assertEqual(self.off(checks, t, a), checks(t, a), t)


class TestQueries(Base):
    def test_the_name_is_in_every_main_search_but_none_is_added(self):
        for t, a in ((NV, ICE), (DORA, "Kumiko Osugi CV"), ("Ты лети", "BUINAGOLOVUSHKA"),
                     ("ФРУКТОВЫЙ 1.0", "replica & soit pas jaloux"), ("это называется любовь <3", "5mewmet"),
                     ("%s//привет/slowed+reverb" % NV, ICE)):
            for lab in LABELS:
                for h in ("some.handle", "plain", None):
                    off, on = self.off(queries, t, a, lab, h), queries(t, a, lab, h)
                    for x, y in zip(off, on):
                        self.assertLessEqual(count(y), count(x), (t, lab, h, x, y))
                    q, r = E.build_queries("original sound", "", t, a, lab, handle=h, with_rescue=True)
                    w = E.nn_words(t)
                    self.assertTrue(all(w <= E.nn_words(x) for x in q + r), q + r)

    def test_mixed_title(self):
        q = E.build_queries("", "", "ФРУКТОВЫЙ 1.0", "replica", "slowed ~0.84x")
        self.assertEqual(q[0], "ФРУКТОВЫЙ 1 0")
        self.assertIn("replica ФРУКТОВЫЙ 1 0 slowed reverb", q)

    def test_treatments_outlive_the_scene_tags(self):
        q = E.build_queries("", "", NV, ICE, "slowed ~0.82x")
        self.assertTrue(any(x.endswith("slowed reverb") for x in q))
        self.assertTrue(any(x.endswith("bass boosted") for x in q))
        self.assertFalse(any(x.endswith("kryd") for x in q))

    def test_marks_stay_on_their_letters(self):
        self.assertEqual(E.nn_clean("हैप्पी बर्थडे (slowed)"), "हैप्पी बर्थडे slowed")
        self.assertEqual(E.nn_clean("Мой и\u0306од"), "Мой йод")          # a decomposed letter comes out whole


class TestTitles(Base):
    UPS = ["ICEGERGERT & A-THIS 52 — НЕ ВИНОВЕН ( Slowed ) ", "ICEGERGERT, A-This 52 - Не Виновен (slowed & reverb)",
           "icegergert a - this 52 — не виновен [ULTRA SLOWED]", "Не виновен (slowed)"]
    OTHER = ["Genetica - Icegergert, KNIGGHT, A-THIS (slowed + Reverb)", "A–THIS 52 – Qarat Ticket (slowed + reverb)",
             "Цезарь group - ICEGERGERT, A-THIS 52 (slowed + reverb)"]

    def test_the_song_is_named(self):
        sw = S._closest_song_words(NV)
        aw, an = S._closest_words(ICE, sw), S._closest_artist_names(ICE, sw)
        for u in self.UPS:
            self.assertTrue(S._closest_names_song(u, sw, aw), u)
            self.assertTrue(S._closest_usable({"core": .8, "title": u, "uploader": "icegergert"}, sw, aw, an), u)
            self.assertIsNone(S._crown_other_song({"title": u, "core": .7}, NV, res={"base_artist": ICE}), u)
            self.assertEqual(E._fold_cov({"title": u}, sw), 1.0)
            self.assertEqual(E._tgt_has(u, sw), sw)
            self.assertTrue(E._title_is_song({"title": u}, sw) or "ICE" in u.upper())
        self.assertFalse(self.off(lambda: S._closest_names_song(self.UPS[0], S._closest_song_words(NV))))
        self.assertIsNotNone(self.off(S._crown_other_song, {"title": self.UPS[0], "core": .7}, NV))

    def test_another_song_is_still_refused(self):
        sw = S._closest_song_words(NV)
        aw = S._closest_words(ICE, sw)
        for u in self.OTHER:
            self.assertFalse(S._closest_names_song(u, sw, aw), u)
            self.assertIsNotNone(S._crown_other_song({"title": u, "core": .7}, NV, res={"base_artist": ICE}), u)
            self.assertLess(E._fold_cov({"title": u}, sw), 1.0)
        self.assertIsNotNone(S._crown_other_song({"title": "Slowed 1.0 (reverb)", "core": .7}, "ФРУКТОВЫЙ 1.0"))

    def test_scripts_without_spaces(self):
        sw = S._closest_song_words(DORA)
        self.assertEqual(sw, {DORA})
        self.assertEqual(E._tgt_has("【%s歌詞付き】" % DORA, sw), sw)
        self.assertEqual(E._tgt_has("Kumiko Osugi - Doraemon no Uta", sw), set())

    def test_section_reads_know_the_song(self):
        self.assertEqual(E._seek_words(NV), {"виновен"})
        self.assertIn("виновен", E._seek_words(self.UPS[1], strip_tags=False, want=E._seek_words(NV)))
        self.assertEqual(self.off(E._seek_words, NV), set())

    def test_mashup_title(self):
        w = E.nn_words(NV)
        self.assertEqual(E.mashup_kind("%s x Snd" % NV, w), "pair")
        self.assertIsNone(E.mashup_kind("Сжигая x Snd", w))


if __name__ == "__main__":
    unittest.main(verbosity=1)
