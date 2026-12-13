"""Offline tests for wave 2 fix 1 (2026-12-13): CRATE_SC_HLS_SECTION reads a SoundCloud section off
its HLS rendition, and CRATE_SEEK_FREE_FAILED gives a failed section fetch its slot back.
No network, no Shazam. run: cd <engine dir> && /usr/bin/python3 test_wave2_sections.py [-v]"""
import os
import sys
import tempfile
import threading
import unittest
from concurrent.futures import Future

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import crate_engine as E  # noqa: E402

PL = "\n".join(["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-TARGETDURATION:10",
                '#EXT-X-MAP:URI="init.mp4?x=1"'] +
               sum([["#EXTINF:10.0,", "data%03d.m4s" % i] for i in range(12)], []) +
               ["#EXT-X-ENDLIST"])


class PickSegments(unittest.TestCase):
    def test_middle_section(self):
        segs, first, init, total = E._hls_pick_segments(PL, 64.0, 20)
        self.assertEqual(segs, ["data006.m4s", "data007.m4s", "data008.m4s"])
        self.assertEqual(first, 60.0)
        self.assertEqual(init, "init.mp4?x=1")
        self.assertEqual(total, 120.0)

    def test_head(self):
        segs, first, _, _ = E._hls_pick_segments(PL, 0.0, 20)
        self.assertEqual(segs[:2], ["data000.m4s", "data001.m4s"])
        self.assertEqual(first, 0.0)

    def test_on_a_boundary(self):
        segs, first, _, _ = E._hls_pick_segments(PL, 30.0, 20)
        self.assertEqual(first, 30.0)
        self.assertEqual(segs[0], "data003.m4s")

    def test_past_the_end(self):
        segs, first, _, total = E._hls_pick_segments(PL, 130.0, 20)
        self.assertEqual(segs, [])
        self.assertIsNone(first)
        self.assertEqual(total, 120.0)


class _NP(E._ScNoProgressive):
    def __init__(self, presets, dur_ms=200000, snipped=False):
        j = {"duration": dur_ms, "track_authorization": "ta",
             "media": {"transcodings": [
                 {"preset": p, "url": "https://api/%s" % p, "snipped": snipped,
                  "format": {"protocol": "hls"}} for p in presets]}}
        E._ScNoProgressive.__init__(self, j, "cid")


class SectionDispatch(unittest.TestCase):
    def setUp(self):
        self._old = (E._sc_media_url, E._sc_hls_section, E.SC_HLS_SECTION)
        self.calls = []

        def media(track_url, timeout=12):
            raise _NP(["aac_96k", "abr_sq"])

        def hls(e, dst, start, seconds, budget, t0, mono=True, rate=None):
            self.calls.append((start, seconds, mono))
            return dst
        E._sc_media_url, E._sc_hls_section = media, hls

    def tearDown(self):
        E._sc_media_url, E._sc_hls_section, E.SC_HLS_SECTION = self._old

    def test_hls_only_upload_reads_the_section(self):
        d = os.path.join(tempfile.mkdtemp(), "s.wav")
        got = E._dl_direct_section("https://soundcloud.com/a/b", d, 64.0, 20, 6)
        self.assertEqual(got, d)
        self.assertEqual(self.calls, [(64.0, 20, True)])

    def test_flag_off_raises_as_before(self):
        E.SC_HLS_SECTION = False
        with self.assertRaises(E._ScNoProgressive):
            E._dl_direct_section("https://soundcloud.com/a/b", "/tmp/x.wav", 64.0, 20, 6)
        self.assertEqual(self.calls, [])


class SectionHelper(unittest.TestCase):
    def test_no_aac_hls_raises(self):
        with self.assertRaises(RuntimeError):
            E._sc_hls_section(_NP(["abr_sq"]), "/tmp/x.wav", 10.0, 20, 6, E.time.time())

    def test_past_duration_is_past_end(self):
        with self.assertRaises(E._SectionPastEnd):
            E._sc_hls_section(_NP(["aac_96k"], dur_ms=30000), "/tmp/x.wav", 40.0, 20, 6,
                              E.time.time())

    def test_picks_160k_before_96k(self):
        seen = []

        def get(url, timeout=12):
            seen.append(url)
            raise RuntimeError("stop here")
        old = E._cffi_get
        E._cffi_get = get
        try:
            with self.assertRaises(RuntimeError):
                E._sc_hls_section(_NP(["aac_96k", "aac_160k"]), "/tmp/x.wav", 10.0, 20, 6,
                                  E.time.time())
        finally:
            E._cffi_get = old
        self.assertTrue(seen[0].startswith("https://api/aac_160k"))


class FreeFailed(unittest.TestCase):
    def _run(self):
        r = E._SeekRun({"entries": []})
        return r

    def test_failed_prefetch_gives_its_slot_back(self):
        r = self._run()
        self.assertTrue(r._take_fetch(pre=True))
        self.assertEqual(r.fetches, 1)
        f = Future()
        f.add_done_callback(r._free_if_failed)
        f.set_result(None)
        self.assertEqual(r.fetches, 0)
        self.assertEqual(r.fetch_failed, 1)

    def test_raised_prefetch_gives_its_slot_back(self):
        r = self._run()
        r._take_fetch(pre=True)
        f = Future()
        f.add_done_callback(r._free_if_failed)
        f.set_exception(RuntimeError("x"))
        self.assertEqual(r.fetches, 0)

    def test_landed_prefetch_keeps_its_slot(self):
        r = self._run()
        r._take_fetch(pre=True)
        f = Future()
        f.add_done_callback(r._free_if_failed)
        f.set_result("/tmp/sk1.wav")
        self.assertEqual(r.fetches, 1)
        self.assertEqual(r.fetch_failed, 0)

    def test_cap_reopens_after_failures(self):
        r = self._run()
        n = 0
        while r._take_fetch(pre=True):
            n += 1
        self.assertEqual(n, E.SEEK_MAX_FETCH - E.SEEK_RESERVE)
        r._give_back()
        self.assertTrue(r._take_fetch(pre=True))



class CorrTitle(unittest.TestCase):
    YT = "https://www.youtube.com/watch?v=F9xb3lLw0dA"

    def setUp(self):
        self.old = (E.CORR_TITLE, E._meta, E.yt_oembed)
        self.oe = []
        E._meta = lambda u: (0, "", "", None)          # bot-walled
        E.yt_oembed = lambda u, timeout=4.0: (self.oe.append(u) or ("hot girl bummer (tiktok remix)",
                                                                      "insanestxr"))

    def tearDown(self):
        E.CORR_TITLE, E._meta, E.yt_oembed = self.old

    def test_right_title_names_a_youtube_correction_row(self):
        c = E.comment_candidates([{"url": self.YT, "correction": True,
                                   "right_title": "hot girl bummer x hot girl bummer"}])[0]
        self.assertEqual(c["title"], "hot girl bummer x hot girl bummer")
        E._comment_meta([c])
        self.assertEqual(self.oe, [])                  # a title already: no oEmbed
        self.assertEqual(c["title"], "hot girl bummer x hot girl bummer")

    def test_oembed_when_no_title_at_all(self):
        c = E.comment_candidates([{"url": self.YT, "correction": True}])[0]
        self.assertEqual(c["title"], "")
        E._comment_meta([c])
        self.assertEqual(c["title"], "hot girl bummer (tiktok remix)")
        self.assertEqual(c["uploader"], "insanestxr")
        self.assertTrue(c["link_alive"])

    def test_soundcloud_keeps_its_slug(self):
        c = E.comment_candidates([{"url": "https://soundcloud.com/a/my-song", "correction": True,
                                   "right_title": "Given"}])[0]
        self.assertEqual(c["title"], "my song")

    def test_plain_comment_link_is_untouched(self):
        c = E.comment_candidates([{"url": self.YT, "right_title": "x"}])[0]
        self.assertEqual(c["title"], "")
        E._comment_meta([c])
        self.assertEqual(c["title"], "")
        self.assertEqual(self.oe, [])

    def test_flag_off(self):
        E.CORR_TITLE = False
        c = E.comment_candidates([{"url": self.YT, "correction": True, "right_title": "x"}])[0]
        self.assertEqual(c["title"], "")
        E._comment_meta([c])
        self.assertEqual(c["title"], "")


class CorrectionsAdd(unittest.TestCase):
    def test_oembed_title_only_for_youtube(self):
        import corrections as CX
        self.assertEqual(CX._oembed_title("https://soundcloud.com/a/b"), "")


if __name__ == "__main__":
    unittest.main()
