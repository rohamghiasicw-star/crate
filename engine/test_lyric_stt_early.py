"""LYRIC STT EARLY (speed 2026-12-09): the transcript started with the hunt gives the no-crown
lane the same answer the late start gave. Offline: whisper and Genius are stubbed."""
import os, sys, time, unittest
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server as S


LINES = [("I just took it left and I never looked back", 0.82),
         ("give me my respect and I just took it left", 0.77),
         ("mumbled bit", 0.2), ("we go nonstop all night long baby", 0.71)]
HITS = [{"title": "Nonstop", "artist": "Drake", "art": None,
         "frags": ["I just took it left and I never looked back", "give me my respect and I just took it left",
                   "we go nonstop all night long baby"], "highlight": ""}]


class T(unittest.TestCase):
    def setUp(self):
        self._tr, self._g, self._b = S._lyric_transcript, S._s_genius, S._s_genius_budget
        self.calls = []

        def tr(audio):
            self.calls.append(audio)
            time.sleep(0.3)
            return list(LINES)
        S._lyric_transcript = tr
        S._s_genius = lambda kind, q, n: HITS
        S._s_genius_budget = lambda n: True

    def tearDown(self):
        S._lyric_transcript, S._s_genius, S._s_genius_budget = self._tr, self._g, self._b

    def _strip(self, d):
        return {k: v for k, v in d.items() if k != "stt"}

    def test_same_answer_early_or_late(self):
        late = S._lyric_vocals("clip.wav", ["Winning"])
        ex = ThreadPoolExecutor(max_workers=1)
        fut = ex.submit(S._lyric_stt_early, "clip.wav")
        ex.shutdown(wait=False)
        early = S._lyric_vocals("clip.wav", ["Winning"], fut)
        self.assertEqual(self._strip(late), self._strip(early))
        self.assertEqual(late.get("song"), "Nonstop")
        self.assertGreaterEqual(early["stt"], 0.3)
        self.assertEqual(self.calls, ["clip.wav", "clip.wav"])   # one whisper pass each, same audio

    def test_early_transcript_is_not_waited_for_twice(self):
        ex = ThreadPoolExecutor(max_workers=1)
        fut = ex.submit(S._lyric_stt_early, "clip.wav")
        ex.shutdown(wait=False)
        time.sleep(0.4)                       # the hunt ran meanwhile
        t = time.time()
        S._lyric_vocals("clip.wav", ["Winning"], fut)
        self.assertLess(time.time() - t, 0.2)

    def test_whisper_failure_surfaces_like_before(self):
        def boom(audio):
            raise RuntimeError("whisper")
        S._lyric_transcript = boom
        ex = ThreadPoolExecutor(max_workers=1)
        fut = ex.submit(S._lyric_stt_early, "clip.wav")
        ex.shutdown(wait=False)
        with self.assertRaises(RuntimeError):
            S._lyric_vocals("clip.wav", [], fut)
        with self.assertRaises(RuntimeError):
            S._lyric_vocals("clip.wav", [])

    def test_flag(self):
        self.assertTrue(S.LYRIC_STT_EARLY)


if __name__ == "__main__":
    unittest.main()
