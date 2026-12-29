"""Offline tests for scthumb-1218 (CRATE_SC_THUMB_SKIP): SoundCloud search without yt-dlp's per-row
"Checking thumbnail extension" HEAD.

1. Flag off (the default): nothing is patched and the search extractor keeps yt-dlp's own method.
2. Flag on against a fake extractor shaped like yt-dlp 2026.12.12: the SEARCH class builds the same
   thumbnail list minus the HEAD-checked "original" entry, with no request, so the last entry is
   -t500x500.jpg; the single-track class keeps the HEAD and "original"; an error inside the
   replacement falls back to yt-dlp's method; a yt-dlp without the method, with a renamed one, with
   a new signature or one that stops calling it is left untouched with one stderr line and one
   tlog row; installing twice wraps once; uninstall puts yt-dlp's method back.
3. The installed yt-dlp itself, whichever it is: on 2026.x (the venv the live box matches) the real
   SoundcloudSearchIE sends 0 HEADs with the flag on and 1 per row off, every sized entry matches, and
   the real SoundcloudIE still HEADs; on 2025.10.14 (the Mac's py3.9 module, which has no such
   method) the install reports "absent" and our list equals the module's own sized entries.
4. _run_search_raw writes one `sc_search` tlog row per SoundCloud spec with the patch state.
No network: every HEAD is a fake. The timing log goes to a temp dir removed at exit.
run: /usr/bin/python3 test_sc_thumb.py   (and with a yt-dlp 2026.x python for section 3's on path)"""
import io
import json
import os
import re
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="scthumb.")
import atexit                # noqa: E402
import shutil                # noqa: E402
atexit.register(shutil.rmtree, TMP, True)
TLOG = os.path.join(TMP, "tlog.jsonl")
os.environ.pop("CRATE_SC_THUMB_SKIP", None)
os.environ.update({"CRATE_TIMING": TLOG})
sys.path.insert(0, HERE)
import crate_engine as E    # noqa: E402
import yt_dlp               # noqa: E402
import yt_dlp.extractor     # noqa: E402
from yt_dlp.extractor import soundcloud as SCM   # noqa: E402

ARTWORK_MAP = {"mini": 16, "tiny": 20, "small": 32, "badge": 47, "t67x67": 67, "large": 100,
               "t300x300": 300, "crop": 400, "t500x500": 500, "original": 0}
HAS_METHOD = callable(getattr(SCM.SoundcloudBaseIE, "_extract_thumbnails", None))


def sized(lst):
    """A yt-dlp thumbnail list without its "original" entry (what the flag-on search returns)."""
    return [t for t in lst if t.get("id") != "original"] if lst else lst


def tlog_rows(stage):
    try:
        with open(TLOG) as f:
            return [r for r in map(json.loads, f) if r.get("stage") == stage]
    except FileNotFoundError:
        return []


def item(art="https://i1.sndcdn.com/artworks-xyz-large.png",
         avatar="https://i1.sndcdn.com/avatars-abc-large.jpg"):
    d = {"id": 123, "title": "t", "permalink_url": "https://soundcloud.com/u/t", "duration": 1000,
         "user": {"username": "u", "avatar_url": avatar}}
    if art is not None:
        d["artwork_url"] = art
    return d


def fake_module(head_ok=True, with_method=True, calls_it=True, signature_ok=True):
    """A stand-in for yt_dlp.extractor.soundcloud shaped like 2026.12.12 (method copied in spirit:
    same list, one HEAD for the "original" entry, ext flipped when that HEAD fails)."""
    heads = []

    class Base(object):
        _IMAGE_REPL_RE = r"-[0-9a-z]+\.(?P<ext>jpg|png)"
        _ARTWORK_MAP = dict(ARTWORK_MAP)

        def _extract_info_dict(self, info, extract_flat=False):
            return {"thumbnails": self._extract_thumbnails(info)}

    def _info_dict_elsewhere(self, info, extract_flat=False):
        return {"thumbnails": self._thumbnails_v2(info)}

    if not calls_it:
        Base._extract_info_dict = _info_dict_elsewhere

    def _extract_thumbnails(self, info):
        a = info.get("artwork_url")
        u = a or (info.get("user") or {}).get("avatar_url")
        if not u:
            return None
        m = re.search(self._IMAGE_REPL_RE, u)
        if not m:
            return [{"url": u}]
        out = []
        for image_id, size in self._ARTWORK_MAP.items():
            ext = m.group("ext") if image_id == "original" else "jpg"
            t = {"id": image_id, "url": re.sub(self._IMAGE_REPL_RE, "-%s.%s" % (image_id, ext), u)}
            if image_id == "tiny" and not a:
                size = 18
            elif image_id == "original":
                t["preference"] = 10
                heads.append((type(self).__name__, t["url"]))
                if not head_ok:
                    ext = "jpg" if ext == "png" else "png"
                    t["url"] = re.sub(self._IMAGE_REPL_RE, "-%s.%s" % (image_id, ext), u)
            if size:
                t.update({"width": size, "height": size})
            out.append(t)
        return out

    def _renamed(self, info, extra):
        return _extract_thumbnails(self, info)

    if with_method:
        Base._extract_thumbnails = _extract_thumbnails if signature_ok else _renamed

    class SoundcloudIE(Base):
        pass

    class SoundcloudSearchIE(Base):
        pass

    m = types.ModuleType("yt_dlp.extractor.soundcloud")
    m.SoundcloudBaseIE, m.SoundcloudIE, m.SoundcloudSearchIE = Base, SoundcloudIE, SoundcloudSearchIE
    return m, heads


class _FakeCase(unittest.TestCase):
    def setUp(self):
        E._SC_THUMB_FALLBACKS[0] = 0
        self._state = E._SC_THUMB_STATE
        open(TLOG, "w").close()

    def tearDown(self):
        E._SC_THUMB_STATE = self._state

    def use(self, mod):
        """Make `from yt_dlp.extractor import soundcloud` return `mod` inside the test."""
        p1 = mock.patch.dict(sys.modules, {"yt_dlp.extractor.soundcloud": mod})
        p2 = mock.patch.object(yt_dlp.extractor, "soundcloud", mod, create=True)
        p1.start(); p2.start()
        self.addCleanup(p2.stop); self.addCleanup(p1.stop)


class FlagOff(_FakeCase):
    def test_default_is_off(self):
        self.assertFalse(E._speed_flag("CRATE_SC_THUMB_SKIP", False))
        self.assertFalse(E.SC_THUMB_SKIP)          # the env var is unset for this run
        self.assertEqual(self._state, "off")
        self.assertNotIn("_extract_thumbnails", vars(SCM.SoundcloudSearchIE))

    def test_off_touches_nothing(self):
        mod, heads = fake_module()
        self.use(mod)
        self.assertEqual(E._sc_thumb_install(on=False), "off")
        self.assertNotIn("_extract_thumbnails", vars(mod.SoundcloudSearchIE))
        mod.SoundcloudSearchIE()._extract_info_dict(item())
        self.assertEqual(len(heads), 1)            # yt-dlp's own HEAD still runs
        self.assertEqual(tlog_rows("sc_thumb_skip"), [])

    def test_flag_values(self):
        for v, want in (("1", True), ("on", True), ("0", False), ("off", False), ("", False)):
            with mock.patch.dict(os.environ, {"CRATE_SC_THUMB_SKIP": v}):
                self.assertEqual(E._speed_flag("CRATE_SC_THUMB_SKIP", False), want, v)


class FlagOnFake(_FakeCase):
    def test_search_skips_head_same_list(self):
        mod, heads = fake_module(head_ok=True)
        ref = mod.SoundcloudSearchIE()._extract_info_dict(item())["thumbnails"]
        del heads[:]
        self.use(mod)
        self.assertEqual(E._sc_thumb_install(on=True), "on")
        got = mod.SoundcloudSearchIE()._extract_info_dict(item())["thumbnails"]
        self.assertEqual(heads, [])
        self.assertEqual(got, sized(ref))
        self.assertEqual(len(got), len(ref) - 1)
        self.assertEqual(got[-1], {"id": "t500x500", "url": "https://i1.sndcdn.com/artworks-xyz-t500x500.jpg",
                                   "width": 500, "height": 500})
        self.assertEqual(tlog_rows("sc_thumb_skip")[-1]["state"], "on")

    def test_single_track_keeps_head(self):
        mod, heads = fake_module()
        self.use(mod)
        E._sc_thumb_install(on=True)
        mod.SoundcloudIE()._extract_info_dict(item())
        self.assertEqual(heads, [("SoundcloudIE", "https://i1.sndcdn.com/artworks-xyz-original.png")])
        self.assertNotIn("_extract_thumbnails", vars(mod.SoundcloudIE))
        self.assertFalse(getattr(vars(mod.SoundcloudBaseIE)["_extract_thumbnails"], "_crate_nohead", False))

    def test_failed_head_case_same_sized_entries(self):
        # Where yt-dlp's HEAD fails it flips "original" to the other ext. Flag on never guesses that
        # entry; every sized entry is identical either way.
        mod, heads = fake_module(head_ok=False)
        ref = mod.SoundcloudSearchIE()._extract_info_dict(item())["thumbnails"]
        self.use(mod)
        E._sc_thumb_install(on=True)
        got = mod.SoundcloudSearchIE()._extract_info_dict(item())["thumbnails"]
        self.assertTrue(ref[-1]["url"].endswith("-original.jpg"))
        self.assertEqual(got, ref[:-1])

    def test_avatar_plain_and_none(self):
        mod, heads = fake_module()
        self.use(mod)
        ie = mod.SoundcloudSearchIE()
        refs = [Base_list(ie, i) for i in (item(art=None), item(art="https://x.example/a.jpg"),
                                            item(art=None, avatar=None))]
        E._sc_thumb_install(on=True)
        got = [ie._extract_info_dict(i)["thumbnails"]
               for i in (item(art=None), item(art="https://x.example/a.jpg"),
                         item(art=None, avatar=None))]
        self.assertEqual(got, [sized(r) for r in refs])
        self.assertEqual(got[0][1], {"id": "tiny", "url": "https://i1.sndcdn.com/avatars-abc-tiny.jpg",
                                     "width": 18, "height": 18})
        self.assertEqual(got[1], [{"url": "https://x.example/a.jpg"}])
        self.assertIsNone(got[2])

    def test_error_falls_back_to_ytdlp(self):
        mod, heads = fake_module()
        self.use(mod)
        E._sc_thumb_install(on=True)
        with mock.patch.object(E, "_sc_thumbs_nohead", side_effect=KeyError("x")):
            a = mod.SoundcloudSearchIE()._extract_info_dict(item())["thumbnails"]
            b = mod.SoundcloudSearchIE()._extract_info_dict(item())["thumbnails"]
        self.assertEqual(len(heads), 2)            # yt-dlp's method ran, HEAD and all
        self.assertEqual(a, b)
        self.assertEqual(E._SC_THUMB_FALLBACKS[0], 2)
        rows = [r for r in tlog_rows("sc_thumb_skip") if r["state"] == "fallback"]
        self.assertEqual(len(rows), 1)             # logged once, not per row
        self.assertEqual(rows[0]["err"], "KeyError")

    def test_install_twice_wraps_once(self):
        mod, heads = fake_module()
        self.use(mod)
        self.assertEqual(E._sc_thumb_install(on=True), "on")
        first = vars(mod.SoundcloudSearchIE)["_extract_thumbnails"]
        self.assertEqual(E._sc_thumb_install(on=True), "on")
        self.assertIs(vars(mod.SoundcloudSearchIE)["_extract_thumbnails"], first)

    def test_uninstall(self):
        mod, heads = fake_module()
        self.use(mod)
        E._sc_thumb_install(on=True)
        E._sc_thumb_uninstall()
        self.assertNotIn("_extract_thumbnails", vars(mod.SoundcloudSearchIE))
        self.assertEqual(E._SC_THUMB_STATE, "off")
        mod.SoundcloudSearchIE()._extract_info_dict(item())
        self.assertEqual(len(heads), 1)


def Base_list(ie, i):
    return type(ie).__mro__[1]._extract_thumbnails(ie, i)


class FailSafe(_FakeCase):
    def _absent(self, mod, why):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(E._sc_thumb_install(on=True), "absent")
        self.assertNotIn("_extract_thumbnails", vars(mod.SoundcloudSearchIE))
        self.assertEqual(err.getvalue().count("\n"), 1)
        self.assertIn("keeps its thumbnail HEAD", err.getvalue())
        row = tlog_rows("sc_thumb_skip")[-1]
        self.assertEqual(row["state"], "absent")
        self.assertIn(why, row["why"])

    def test_no_method(self):              # yt-dlp 2025.10.14's shape
        mod, _ = fake_module(with_method=False)
        self.use(mod)
        self._absent(mod, "_extract_thumbnails")

    def test_signature_changed(self):
        mod, _ = fake_module(signature_ok=False)
        self.use(mod)
        self._absent(mod, "_extract_thumbnails")

    def test_not_called_any_more(self):
        mod, _ = fake_module(calls_it=False)
        self.use(mod)
        self._absent(mod, "does not call it")

    def test_no_search_class(self):
        mod, _ = fake_module()
        del mod.SoundcloudSearchIE
        self.use(mod)
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(E._sc_thumb_install(on=True), "absent")
        self.assertIn("no SoundcloudSearchIE", tlog_rows("sc_thumb_skip")[-1]["why"])

    def test_import_error(self):
        p1 = mock.patch.dict(sys.modules, {"yt_dlp.extractor.soundcloud": None})
        p1.start()
        self.addCleanup(p1.stop)
        had = yt_dlp.extractor.__dict__.pop("soundcloud", None)
        if had is not None:
            self.addCleanup(setattr, yt_dlp.extractor, "soundcloud", had)
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(E._sc_thumb_install(on=True), "error")
        self.assertEqual(E._SC_THUMB_STATE, "error")
        self.assertEqual(tlog_rows("sc_thumb_skip")[-1]["state"], "error")


class RealYtDlp(_FakeCase):
    """The yt-dlp this interpreter has. Offline: _request_webpage is a counter."""

    def _run(self, cls, i, ok=True):
        ie = cls(yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}))
        ie._CLIENT_ID = "x"
        calls = []

        def fake_req(req, *a, **k):
            calls.append(getattr(req, "url", req))
            return object() if ok else False
        ie._request_webpage = fake_req
        return ie._extract_info_dict(i, extract_flat=True)["thumbnails"], calls

    def tearDown(self):
        E._sc_thumb_uninstall()
        super(RealYtDlp, self).tearDown()

    @unittest.skipUnless(HAS_METHOD, "this yt-dlp has no _extract_thumbnails (2025.10.14)")
    def test_2026_search_no_head(self):
        for art in ("https://i1.sndcdn.com/artworks-xyz-large.png",
                    "https://i1.sndcdn.com/artworks-xyz-large.jpg", None):
            off, c_off = self._run(SCM.SoundcloudSearchIE, item(art=art))
            self.assertEqual(len(c_off), 1)
            self.assertEqual(E._sc_thumb_install(on=True), "on")
            on, c_on = self._run(SCM.SoundcloudSearchIE, item(art=art))
            self.assertEqual(c_on, [])
            self.assertEqual(on, sized(off))
            if off and len(off) > 1:
                self.assertEqual(off[-1]["id"], "original")
                self.assertEqual(on[-1]["url"], off[-2]["url"])     # -t500x500.jpg
            trk, c_trk = self._run(SCM.SoundcloudIE, item(art=art))
            self.assertEqual(len(c_trk), 1)        # single-track resolve keeps the HEAD
            self.assertEqual(trk, off)
            E._sc_thumb_uninstall()
            again, c_again = self._run(SCM.SoundcloudSearchIE, item(art=art))
            self.assertEqual(len(c_again), 1)

    @unittest.skipUnless(HAS_METHOD, "this yt-dlp has no _extract_thumbnails (2025.10.14)")
    def test_2026_failed_head(self):
        off, _ = self._run(SCM.SoundcloudSearchIE, item(), ok=False)
        E._sc_thumb_install(on=True)
        on, calls = self._run(SCM.SoundcloudSearchIE, item(), ok=False)
        self.assertEqual(calls, [])
        self.assertTrue(off[-1]["url"].endswith("-original.jpg"))
        self.assertEqual(on, off[:-1])

    @unittest.skipUnless(HAS_METHOD, "this yt-dlp has no _extract_thumbnails (2025.10.14)")
    def test_2026_real_search_class_patched_in_place(self):
        self.assertEqual(E._sc_thumb_install(on=True), "on")
        ie = yt_dlp.YoutubeDL({"quiet": True}).get_info_extractor("SoundcloudSearch")
        self.assertTrue(getattr(type(ie)._extract_thumbnails, "_crate_nohead", False))

    @unittest.skipIf(HAS_METHOD, "only for a yt-dlp without the method")
    def test_2025_absent_and_same_list(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(E._sc_thumb_install(on=True), "absent")
        self.assertNotIn("_extract_thumbnails", vars(SCM.SoundcloudSearchIE))
        from yt_dlp.utils import url_or_none
        for i in (item(), item(art="https://i1.sndcdn.com/artworks-xyz-large.jpg"), item(art=None),
                  item(art="https://x.example/a.jpg")):
            mine = E._sc_thumbs_nohead(SCM.SoundcloudSearchIE, i, url_or_none)
            theirs, calls = self._run(SCM.SoundcloudSearchIE, i)
            self.assertEqual(calls, [])
            self.assertEqual(mine, sized(theirs))


class SearchRow(unittest.TestCase):
    def setUp(self):
        self.real = E._run_search_once
        open(TLOG, "w").close()

    def tearDown(self):
        E._run_search_once = self.real

    def test_one_row_per_soundcloud_spec(self):
        E._run_search_once = lambda spec: ([{"url": "https://soundcloud.com/a/b"}] * 3, None)
        for st in ("off", "on"):
            with mock.patch.object(E, "_SC_THUMB_STATE", st):
                E._run_search_raw(("scsearch50:", "soundcloud", "q one"))
        E._run_search_raw(("ytsearch8:", "youtube", "q one"))
        rows = tlog_rows("sc_search")
        self.assertEqual([r["skip"] for r in rows], ["off", "on"])
        self.assertEqual({r["depth"] for r in rows}, {50})
        self.assertEqual({r["rows"] for r in rows}, {3})
        self.assertNotIn("err", rows[0])
        self.assertNotIn("q", rows[0])

    def test_error_and_subprocess_marked(self):
        E._run_search_once = lambda spec: ([], "timeout")
        with mock.patch.object(E, "SPEED_INPROC_SEARCH", False):
            E._run_search_raw(("scsearch5:", "soundcloud", "q"))
        r = tlog_rows("sc_search")[-1]
        self.assertEqual((r["skip"], r["err"], r["depth"], r["rows"]), ("subprocess", "timeout", 5, 0))


if __name__ == "__main__":
    unittest.main(verbosity=1)
