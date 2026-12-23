#!/usr/bin/env python3
"""Offline tests for MUTED REEL (crate_engine._ig_unmuted, 2026-12-23, reel DhSrmM3SnK3): Instagram
serves a video-only mp4 where a song's licence was pulled. Real ffmpeg on made-up clips, no network,
no Shazam. Run: /usr/bin/python3 engine/test_ig_silent.py"""
import os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="igsilent.")
os.environ.update({"ADDIFY_CORRECTIONS": os.path.join(TMP, "corrections.json"),
                   "ADDIFY_FIXQUEUE": os.path.join(TMP, "fixqueue.jsonl"),
                   "CRATE_PERSIST_CACHE": "0", "PORT": "8991", "ADDIFY_X_ALERT": "0",
                   "CRATE_TIMING": os.path.join(TMP, "tlog.jsonl")})
sys.path.insert(0, HERE)
import crate_engine as E       # noqa: E402
import phone_fetch as PF       # noqa: E402
import server as S             # noqa: E402

URL = "https://www.instagram.com/reel/DhSrmM3SnK3/"


def clip(name, sound):
    p = os.path.join(TMP, name)
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=1"]
    if sound:
        cmd += ["-f", "lavfi", "-i", "sine=f=440:d=1", "-c:a", "aac"]
    subprocess.run(cmd + ["-c:v", "mpeg4", p], check=True)
    return open(p, "rb").read()


SILENT, LOUD = clip("silent.mp4", False), clip("loud.mp4", True)


class Muted(unittest.TestCase):
    def setUp(self):
        self.saved = (E.ig.get_reel, E.fetch, PF.download, E.tlog)
        self.reads, self.rows = [], []
        E.tlog = lambda stage, secs, **kw: self.rows.append(dict(kw, stage=stage))

    def tearDown(self):
        E.ig.get_reel, E.fetch, PF.download, E.tlog = self.saved

    def scan(self, server, phone=None):
        def get_reel(url, phone=None):
            self.reads.append("phone" if phone else "server")
            return dict({"code": "DhSrmM3SnK3", "video_url": "https://x.cdninstagram.com/v.mp4", "music": {}},
                        **({"phone": True} if phone else {}))

        def download(link, path, timeout=90):
            with open(path, "wb") as f:
                f.write(phone)
        E.ig.get_reel, PF.download = get_reel, download
        E.fetch = lambda url, binary=False, timeout=30: server
        return E._get_source_impl(URL, False, tempfile.mkdtemp(dir=TMP), (lambda c: None) if phone else None)

    def test_phone_silent_server_loud_uses_the_server_copy(self):
        src = self.scan(LOUD, phone=SILENT)
        self.assertEqual(self.reads, ["phone", "server"])
        self.assertGreater(os.path.getsize(src["audio"]), 40000)
        self.assertNotIn("phone_fetched", src)

    def test_silent_everywhere_is_a_definite_answer(self):
        with self.assertRaises(E.ig.Unreadable) as c:
            self.scan(SILENT, phone=SILENT)
        self.assertEqual(c.exception.kind, "silent")
        res = S._err_res(c.exception)
        self.assertEqual(res["result"], "error")
        self.assertEqual(res["unreadable"], {"platform": "instagram", "kind": "silent", "fallback": "listen"})
        self.assertEqual([x["ok"] for x in self.rows if x["stage"] == "ig_silent"], [False])

    def test_no_phone_silent_reads_once(self):
        with self.assertRaises(E.ig.Unreadable):
            self.scan(SILENT)
        self.assertEqual(self.reads, ["server"])

    def test_loud_reels_never_enter_the_new_path(self):
        self.assertTrue(self.scan(SILENT, phone=LOUD)["phone_fetched"])
        self.scan(LOUD)
        self.assertEqual(self.reads, ["phone", "server"])
        self.assertFalse([x for x in self.rows if x["stage"] == "ig_silent"])

    def test_a_broken_file_is_still_the_old_error(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.scan(b"not a video" * 50)


if __name__ == "__main__":
    unittest.main()
