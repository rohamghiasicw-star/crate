"""Offline tests for the two switches that add YouTube logins to a scan, together: CRATE_CORR_CK_FIRST (an owner's saved answer gets a slot past
the scan's own when those are gone) and CRATE_PRODUCER_TRACKS (the lane has PRODUCER_YT logins on a count of its own). Every login is spent
through _ytckf_take, where the scan's cap, the cap an account has in one scan and the account's hour all apply. The accounts are made up: no
cookie file, no network.
run: /usr/bin/python3 test_login_slots.py"""
import os
import shutil
import tempfile
import time
import unittest

import crate_engine as E


def yt(i, **kw):
    return dict({"url": "https://www.youtube.com/watch?v=%011d" % i, "source": "youtube", "title": "LAKE TEKK %d (Slowed)" % i,
                 "uploader": "kvarnmane", "duration": 120}, **kw)


class Slots(unittest.TestCase):
    NAMES = ("CORR_CK_FIRST", "YT_CKF_PER_SCAN", "YT_CKF_SCAN_TOTAL", "YT_CKF_PER_HOUR", "YT_CKF_PATH", "_ytckf_live", "_ytckf_paths",
             "_ytckf_state", "_ytckf_acct", "_dl_yt_ckf_go", "YT_WHOLE", "producer_search")

    def setUp(self):
        self.keep = {n: getattr(E, n) for n in self.NAMES}
        self.accounts(1)
        E.CORR_CK_FIRST, E.YT_WHOLE = True, "on"
        E.YT_CKF_PER_SCAN, E.YT_CKF_SCAN_TOTAL, E.YT_CKF_PER_HOUR = 6, 6, 150       # the server's
        E.YT_CKF_PATH, E._ytckf_live = "made-up", lambda: True
        E._ytckf_state = lambda now, p: (sorted(E._YTCKF_USABLE)[0], "sig", None)
        E._ytckf_acct = lambda p: self.acct[p]
        self.tmp = tempfile.mkdtemp(prefix="slots.")

    def tearDown(self):
        for n, v in self.keep.items():
            setattr(E, n, v)
        shutil.rmtree(self.tmp, True)

    def accounts(self, n):
        self.acct = {"a%d" % i: {"hour": [], "last_try": 0, "counts": {}} for i in range(n)}
        E._ytckf_paths = lambda: list(self.acct)

    def spent(self):
        return sum(len(a["hour"]) for a in self.acct.values())

    def scan_with_a_late_saved_answer(self):
        """Six YouTube rows take the scan's slots, then the saved answer comes in a later wave."""
        s = E._ytckf_arm()
        first = [yt(i) for i in range(6)]
        s.reserve(first)
        s.reserve([yt(7), yt(99, correction=True)])
        return s, first

    def test_the_saved_answers_extra_slot_can_be_spent_on_one_account_or_two(self):
        for n in (1, 2):
            self.accounts(n)
            s, first = self.scan_with_a_late_saved_answer()
            self.assertEqual(s.cap, 7)
            self.assertTrue(all(E._ytckf_take(s, c["url"]) for c in first))
            self.assertIsNone(E._ytckf_take(s, yt(7)["url"]), n)                # an ordinary seventh row still gets none
            self.assertIsNotNone(E._ytckf_take(s, yt(99)["url"]), n)
            self.assertEqual((s.n, self.spent()), (7, 7))

    def test_two_saved_answers_both_get_theirs_and_no_third(self):
        s, first = self.scan_with_a_late_saved_answer()
        s.reserve([yt(98, correction=True), yt(97, correction=True)])
        got = [E._ytckf_take(s, c["url"]) for c in first + [yt(99), yt(98), yt(97)]]
        self.assertEqual([bool(g) for g in got], [True] * 8 + [False])
        self.assertEqual((s.cap, s.n, self.spent()), (8, 8, 8))

    def test_an_ordinary_row_never_goes_past_the_accounts_own_cap(self):
        s, _first = self.scan_with_a_late_saved_answer()
        s.per = {"a0": 6}
        self.assertIsNone(E._ytckf_take(s, yt(0)["url"]))

    def test_without_the_switch_nothing_goes_past_six(self):
        E.CORR_CK_FIRST = False
        s, first = self.scan_with_a_late_saved_answer()
        got = [E._ytckf_take(s, c["url"]) for c in first + [yt(7), yt(99)]]
        self.assertEqual((s.cap, s.n, [bool(g) for g in got]), (6, 6, [True] * 6 + [False] * 2))

    def lane(self, found, pool):
        """The producer lane over `found` with every download failing at the login it was given."""
        E.producer_search = lambda q, wait=0: ([(c, i) for i, c in enumerate(found)], [len(found)])
        E._dl_yt_ckf_go = lambda url, dst, secs, abort, scan: (self.asked.append((url, bool(E._ytckf_take(scan, url)))), None)[1]
        self.asked, l = [], E._ProducerLane("clip.wav", {}, self.tmp, E.producer_plan("HOLD ME TEKK (Slowed)", "kvarnmane"), pool)
        l.take(3.0)
        l.done()
        return l

    def test_a_scan_where_both_happen(self):
        """6 of the scan's own, 1 for the saved answer, 3 for the lane: 10 on the account, each count right, none taken from another."""
        s, first = self.scan_with_a_late_saved_answer()
        for c in first + [yt(99)]:
            self.assertIsNotNone(E._ytckf_take(s, c["url"]))
        failed = dict(_done=True, core=0.0, fp=0.0, spectral=-1.0)
        pool = [dict(c, **failed) for c in first] + [dict(yt(99, correction=True), **failed)]
        l = self.lane([yt(99)] + [yt(i) for i in range(20, 30)], pool)
        self.assertEqual((s.cap, s.n), (7, 7))
        self.assertEqual((l.ck.cap, l.ck.n, l.ck.own), (E.PRODUCER_YT, E.PRODUCER_YT, 0))
        self.assertEqual([ok for _u, ok in self.asked], [True] * E.PRODUCER_YT)
        self.assertIn(yt(99)["url"], [u for u, _ok in self.asked])      # the saved answer's download had failed: the lane asks once more
        self.assertEqual(self.spent(), 7 + E.PRODUCER_YT)

    def test_a_saved_answer_the_hunt_read_is_not_asked_again_by_the_lane(self):
        read = dict(yt(99, correction=True), _done=True, path="x.wav", core=0.3, fp=0.55)
        self.lane([yt(99)] + [yt(i) for i in range(20, 24)], [read])
        self.assertNotIn(yt(99)["url"], [u for u, _ok in self.asked])

    def test_the_accounts_hour_stops_both(self):
        E.YT_CKF_PER_HOUR = 8
        s, first = self.scan_with_a_late_saved_answer()
        for c in first + [yt(99)]:
            E._ytckf_take(s, c["url"])
        l = self.lane([yt(i) for i in range(20, 30)], [])
        self.assertEqual((s.n, l.ck.n, self.spent()), (7, 1, 8))
        self.acct["a0"]["hour"] = [time.time()] * 8
        s2, _f = self.scan_with_a_late_saved_answer()
        self.assertIsNone(E._ytckf_take(s2, yt(99)["url"]))

    def test_a_slot_the_lane_holds_leaves_the_scans_count_alone(self):
        s = E._ytckf_arm()
        self.lane([yt(i) for i in range(20, 30)], [])
        self.assertEqual((s.n, s.cap, s.picked, s.per), (0, 6, [], {}))


if __name__ == "__main__":
    unittest.main(verbosity=0)
