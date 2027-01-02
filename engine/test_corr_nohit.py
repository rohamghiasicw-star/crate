"""CRATE_CORR_NOHIT: a saved answer is checked when Shazam names nothing, and an entry saved with a speed is read with that speed undone."""
import os, sys, tempfile, types, unittest, wave
os.environ.setdefault("CRATE_DATA_DIR", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server as S


def wav(p, secs=3.0):
    with wave.open(p, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\x10\x00" * int(16000 * secs))
    return p


class Rescue(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(); self.src = {"audio": wav(os.path.join(self.tmp, "a.wav")), "tmp": self.tmp}
        self.keep = (S.CORR_NOHIT, S.E.dl_section, S.E.dl_clip, sys.modules.get("verify"))
        S.E.dl_section = lambda u, dst, at, **k: wav(dst, 20.0)
        S.E.dl_clip = lambda u, dst, **k: wav(dst, 20.0)
        self.seen = []
        self.reads = {"as it is": (1.0, 0.6175), "undone": (1.0, 0.82)}

        def verify(a, b, ctx):
            k = "undone" if os.path.basename(b).startswith("k") else "as it is"
            with wave.open(b) as w:
                self.seen.append((k, round(w.getnframes() / float(w.getframerate()), 1)))
            return dict(zip(("core", "fp"), self.reads[k]))
        sys.modules["verify"] = types.SimpleNamespace(verify=verify)

    def tearDown(self):
        S.CORR_NOHIT, S.E.dl_section, S.E.dl_clip, v = self.keep
        if v is None:
            sys.modules.pop("verify", None)
        else:
            sys.modules["verify"] = v

    def entry(self, **k):
        return dict({"url": "https://www.instagram.com/reel/AAAAAAAAAAA/", "right_url": "https://soundcloud.com/a/b", "song": "X", "artist": "Y",
                     "at": 0.0, "speed": 1.1}, **k)

    def test_speed_undone_proves_it(self):
        S.CORR_NOHIT = True
        r = S._corr_rescue(self.entry(), self.src)
        self.assertEqual((r["song"], r["artist"], r["fp"]), ("X", "Y", 0.82))
        self.assertEqual([k for k, _s in self.seen], ["as it is", "undone"])
        self.assertAlmostEqual(self.seen[1][1], 20.0 / 1.1, delta=0.3)

    def test_off_is_todays_answer(self):
        S.CORR_NOHIT = False
        self.assertIsNone(S._corr_rescue(self.entry(), self.src))
        self.assertEqual({k for k, _s in self.seen}, {"as it is"})

    def test_a_clip_backwards_is_refused(self):
        S.CORR_NOHIT = True
        self.reads["undone"] = (1.0, 0.65)
        self.assertIsNone(S._corr_rescue(self.entry(), self.src))

    def test_no_speed_saved_or_normal_speed_no_second_read(self):
        S.CORR_NOHIT = True
        for sp in (None, 1.0, 1.01, 9.0, "x"):
            self.seen = []
            self.assertIsNone(S._corr_rescue(self.entry(speed=sp), self.src))
            self.assertEqual({k for k, _s in self.seen}, {"as it is"})

    def test_plain_proof_needs_no_second_read(self):
        S.CORR_NOHIT = True
        self.reads["as it is"] = (1.0, 0.9)
        self.assertEqual(S._corr_rescue(self.entry(), self.src)["fp"], 0.9)
        self.assertEqual(len(self.seen), 1)


def source():
    with open(os.path.join(os.path.dirname(os.path.abspath(S.__file__)), "server.py"), encoding="utf-8") as f:
        return f.read()


class Wiring(unittest.TestCase):
    def test_only_asked_when_nothing_is_named_and_an_owner_saved_it(self):
        self.assertEqual(source().count('if CORR_NOHIT and _corr_named is None and _corr is not None and not _corr.get("lib") and not fp and not base_title:'), 1)

    def test_off_by_default(self):
        self.assertIn('os.environ.get("CRATE_CORR_NOHIT", "0")', source())


if __name__ == "__main__":
    unittest.main()
