"""Offline tests for CRATE_CORR_CK_FIRST (2 January 2027): a saved answer on YouTube always gets a login download.
run: /usr/bin/python3 test_corr_ck_first.py"""
import unittest
import crate_engine as E


def yt(i, corr=False):
    c = {"url": "https://www.youtube.com/watch?v=%011d" % i, "source": "youtube"}
    if corr:
        c.update(correction=True, corr_at=73.7)
    return c


def sc(i, corr=False):
    c = {"url": "https://soundcloud.com/a/t%d" % i, "source": "soundcloud"}
    if corr:
        c["correction"] = True
    return c


class T(unittest.TestCase):
    def setUp(self):
        self.was = E.CORR_CK_FIRST
        E.CORR_CK_FIRST = True

    def tearDown(self):
        E.CORR_CK_FIRST = self.was

    def test_off_by_default(self):
        self.assertFalse(self.was)

    def test_off_is_todays_order(self):
        E.CORR_CK_FIRST = False
        s = E._YtCkfScan(6)
        rows = [yt(i) for i in range(6)] + [yt(9, True)]
        self.assertEqual(s.reserve(rows), [r["url"] for r in rows[:6]])
        self.assertEqual(s.cap, 6)

    def test_seventh_in_line_goes_first(self):
        s = E._YtCkfScan(6)
        rows = [yt(i) for i in range(6)] + [yt(9, True)]
        got = s.reserve(rows)
        self.assertEqual(got[0], rows[6]["url"])
        self.assertEqual((len(got), s.cap), (6, 6))

    def test_slots_already_gone(self):
        s = E._YtCkfScan(6)
        s.reserve([yt(i) for i in range(6)])
        self.assertEqual(s.reserve([yt(20), yt(9, True), yt(21)]), [yt(9)["url"]])
        self.assertEqual((s.cap, len(s.picked)), (7, 7))

    def test_same_answer_in_two_waves_holds_one_slot(self):
        s = E._YtCkfScan(6)
        s.reserve([yt(9, True)] + [yt(i) for i in range(6)])
        self.assertEqual(s.reserve([yt(9, True)]), [])
        self.assertEqual(s.cap, 6)

    def test_at_most_two_extra(self):
        s = E._YtCkfScan(6)
        s.reserve([yt(i) for i in range(6)])
        s.reserve([yt(30 + i, True) for i in range(5)])
        self.assertEqual((s.cap, s.own), (8, 2))

    def test_soundcloud_answer_takes_no_slot(self):
        s = E._YtCkfScan(6)
        rows = [sc(1, True)] + [yt(i) for i in range(7)]
        self.assertEqual(s.reserve(rows), [r["url"] for r in rows[1:7]])
        self.assertEqual(s.own, 0)

    def test_no_saved_answer_is_unchanged(self):
        rows = [sc(1), yt(1), yt(2), sc(2), yt(3), yt(1), yt(4), yt(5), yt(6), yt(7)]
        a = E._YtCkfScan(6)
        on = a.reserve(rows) + a.reserve([yt(50)])
        E.CORR_CK_FIRST = False
        b = E._YtCkfScan(6)
        self.assertEqual(on, b.reserve(rows) + b.reserve([yt(50)]))
        self.assertEqual((a.cap, a.picked), (b.cap, b.picked))


if __name__ == "__main__":
    unittest.main(verbosity=1)
