"""Offline tests for CRATE_W1_SRC_QUOTA (slot-1218): at most W1_YT_MAX YouTube rows in a main
download head (wave 1, the early batch, dl_main's parity head), the freed slots going to the next
non-YouTube rows in priority order; flag off = _sc_quota exactly; the YouTube rows the cap kept
out of dl_main's head ride dl_main appended only while the scan's cookie budget has a slot.
No network, no Shazam.
run: /usr/bin/python3 test_w1_src_quota.py"""
import inspect
import random
import unittest

import crate_engine as E


def yt(i, **kw):
    d = {"title": "yt %d" % i, "url": "https://www.youtube.com/watch?v=y%d" % i,
         "source": "youtube", "plays": 10 ** 6 - i}
    d.update(kw)
    return d


def sc(i, **kw):
    d = {"title": "sc %d" % i, "url": "https://soundcloud.com/u/s%d" % i,
         "source": "soundcloud", "plays": 10 ** 4 - i}
    d.update(kw)
    return d


def mixed():
    """A live-shaped head: 8 YouTube + 6 SoundCloud in the first 14 (the shape 62 of 232 live
    hunts had, 13-19 Dec), then more of both."""
    order = [yt(0), sc(10), yt(1), yt(2), sc(11), yt(3), yt(4), sc(12), yt(5), sc(13), yt(6),
             sc(14), yt(7), sc(15), yt(8), yt(9)]
    return order + [sc(i) for i in range(16, 30)]


def animals_rc2_new():
    """The wave-1 order of Animals (ig_DgspvoFKhDQ) on the flag-on lane, rc2 of last night's
    recheck (box tlog hunt_pool, i 0-13 + the SoundCloud rows after them): 8 YouTube rows in the
    first 14, so the 6-SoundCloud floor never bit and the right upload (the 9th SoundCloud row,
    'Animals (slowed + Reverb) - Maroon 5', user-347083200) sat outside the head."""
    rows = [yt(0, title="Animals Slerb"), sc(1, title="Animals Slerb"),
            yt(2, title="Animals slerb - Jincheng Zhang"), yt(3, title="Animals x Starboy"),
            yt(4, title="Animals - Maroon 5 (slowed + reverb)"),
            yt(5, title="maroon 5 - animals (slowed + reverb)"),
            yt(6, title="Maroon 5 - Animals (speed up)"), sc(7, title="Glass Animals - Take A Slice"),
            yt(8, title="Martin Garrix - Animals (Slowed + Reverb)"),
            sc(9, title="Martin Garrix - Animals Original"), sc(10, title="Maroon 5 - Animals ( slowed )"),
            sc(11, title="glass animals - heat waves"), yt(12, title="maroon 5 - animals (slowed tiktok)"),
            sc(13, title="[slowed & reverb] Saint-Saens"), sc(14, title="The Animals - House of the Rising Sun"),
            sc(15, title="Animals (Bass Boosted)"),
            sc(16, title="Animals (slowed + Reverb) - Maroon 5",
               url="https://soundcloud.com/user-347083200/animals-slowed-reverb-maroon-5"),
            sc(17), sc(18), yt(19), yt(20), sc(21)]
    return rows


class Flag(unittest.TestCase):
    def setUp(self):
        self._old = (E.W1_SRC_QUOTA, E.W1_YT_MAX, E.tlog)
        self.logs = []
        E.tlog = lambda stage, secs, **kw: self.logs.append((stage, kw))

    def tearDown(self):
        E.W1_SRC_QUOTA, E.W1_YT_MAX, E.tlog = self._old

    def test_off_is_sc_quota_exactly(self):
        E.W1_SRC_QUOTA = False
        rnd = random.Random(1218)
        for n in range(300):
            pool = [yt(i) if rnd.random() < 0.6 else sc(i) for i in range(rnd.randint(0, 40))]
            md = rnd.choice([6, 14, 16])
            self.assertEqual([id(c) for c in E._head_quota(pool, md)],
                             [id(c) for c in E._sc_quota(pool, md)])
        self.assertEqual(self.logs, [])

    def test_default_off_and_cap_default(self):
        src = inspect.getsource(E)
        self.assertIn('W1_SRC_QUOTA = _speed_flag("CRATE_W1_SRC_QUOTA", False)', src)
        self.assertIn('int(os.environ.get("CRATE_W1_YT_MAX") or 5)', src)

    def test_cap_and_fill_order(self):
        E.W1_SRC_QUOTA, E.W1_YT_MAX = True, 5
        pool = mixed()
        base = E._sc_quota(pool, 14)
        self.assertEqual(sum(1 for c in base if E._is_yt_row(c)), 8)
        head = E._head_quota(pool, 14, "wave1")
        self.assertEqual(len(head), 14)
        self.assertEqual([c["url"] for c in head if E._is_yt_row(c)],
                         [yt(i)["url"] for i in range(5)])                  # the best 5 YouTube
        self.assertEqual([c["url"] for c in head if c["source"] == "soundcloud"],
                         [sc(i)["url"] for i in range(10, 19)])             # next SoundCloud, in order
        self.assertEqual([c["url"] for c in head[:11]],
                         [c["url"] for c in base if not c["url"].endswith(("y5", "y6", "y7"))])
        self.assertEqual(len({id(c) for c in head}), 14)
        row = [kw for st, kw in self.logs if st == "w1_src_quota"]
        self.assertEqual(len(row), 1)
        self.assertEqual((row[0]["where"], row[0]["yt_before"], row[0]["yt_after"], row[0]["cut"],
                          row[0]["sc_before"], row[0]["sc_after"]), ("wave1", 8, 5, 3, 6, 9))

    def test_base_floor_quirk_youtube_first(self):
        # _sc_quota swaps the head's TAIL for SoundCloud extras, and when the tail is already
        # SoundCloud it gains nothing: 10 YouTube rows first keep 10 slots on base. The cap holds.
        E.W1_SRC_QUOTA, E.W1_YT_MAX = True, 5
        pool = [yt(i) for i in range(10)] + [sc(i) for i in range(10, 30)]
        self.assertEqual(sum(1 for c in E._sc_quota(pool, 14) if E._is_yt_row(c)), 10)
        head = E._head_quota(pool, 14)
        self.assertEqual(sum(1 for c in head if E._is_yt_row(c)), 5)
        self.assertEqual(sorted(c["url"] for c in head if c["source"] == "soundcloud"),
                         sorted(sc(i)["url"] for i in range(10, 19)))

    def test_under_cap_untouched(self):
        E.W1_SRC_QUOTA, E.W1_YT_MAX = True, 5
        pool = [sc(0), yt(1), sc(2), yt(3), sc(4)] + [sc(i) for i in range(5, 20)]
        self.assertEqual([id(c) for c in E._head_quota(pool, 14)],
                         [id(c) for c in E._sc_quota(pool, 14)])
        self.assertEqual(self.logs, [])

    def test_too_few_other_rows_keeps_slots_full(self):
        E.W1_SRC_QUOTA, E.W1_YT_MAX = True, 5
        pool = [yt(i) for i in range(12)] + [sc(20), sc(21)]
        head = E._head_quota(pool, 14)
        self.assertEqual(len(head), 14)                     # 12 YouTube + 2 SoundCloud = all rows
        self.assertEqual({id(c) for c in head}, {id(c) for c in pool})
        pool = [yt(i) for i in range(16)] + [sc(20)]
        head = E._head_quota(pool, 14)
        self.assertEqual(len(head), 14)
        self.assertEqual(sum(1 for c in head if c["source"] == "soundcloud"), 1)
        self.assertEqual([c["url"] for c in head if E._is_yt_row(c)],
                         [c["url"] for c in pool[:13]])     # the best 13 of 16, never a worse one

    def test_short_pool(self):
        E.W1_SRC_QUOTA, E.W1_YT_MAX = True, 5
        for pool in ([], [yt(0)], [yt(i) for i in range(3)], [sc(0), yt(1)]):
            self.assertEqual([id(c) for c in E._head_quota(pool, 14)],
                             [id(c) for c in E._sc_quota(pool, 14)])

    def test_youtube_by_url_counts(self):
        E.W1_SRC_QUOTA, E.W1_YT_MAX = True, 2
        pool = [{"title": "w", "url": "https://youtu.be/abc", "source": "web", "plays": 9},
                yt(1), yt(2)] + [sc(i) for i in range(3, 20)]
        head = E._head_quota(pool, 6)
        self.assertEqual(sum(1 for c in head if E._is_yt_row(c)), 2)

    def test_cap_zero(self):
        E.W1_SRC_QUOTA, E.W1_YT_MAX = True, 0
        pool = [yt(i) for i in range(5)] + [sc(i) for i in range(5, 30)]
        head = E._head_quota(pool, 14)
        self.assertEqual(sum(1 for c in head if E._is_yt_row(c)), 0)
        self.assertEqual(len(head), 14)

    def test_error_is_never_fatal(self):
        E.W1_SRC_QUOTA, E.W1_YT_MAX = True, 5
        old = E._yt_cap
        E._yt_cap = lambda *a: 1 / 0
        try:
            pool = [yt(i) for i in range(10)] + [sc(i) for i in range(10, 30)]
            self.assertEqual([id(c) for c in E._head_quota(pool, 14)],
                             [id(c) for c in E._sc_quota(pool, 14)])
        finally:
            E._yt_cap = old
        self.assertEqual([kw.get("error") for st, kw in self.logs], ["ZeroDivisionError"])

    def test_animals_right_upload_enters_the_head(self):
        truth = "https://soundcloud.com/user-347083200/animals-slowed-reverb-maroon-5"
        pool = animals_rc2_new()
        E.W1_SRC_QUOTA = False
        off = E._head_quota(pool, 14)
        self.assertNotIn(truth, [c["url"] for c in off])
        self.assertEqual(sum(1 for c in off if E._is_yt_row(c)), 8)
        E.W1_SRC_QUOTA, E.W1_YT_MAX = True, 5
        on = E._head_quota(pool, 14)
        self.assertIn(truth, [c["url"] for c in on])
        self.assertEqual(sum(1 for c in on if E._is_yt_row(c)), 5)
        # with a cap of 6 it still misses: the reason the default is 5
        E.W1_YT_MAX = 6
        self.assertNotIn(truth, [c["url"] for c in E._head_quota(pool, 14)])

    def test_early_batch_uses_the_same_head(self):
        E.W1_SRC_QUOTA, E.W1_YT_MAX = True, 5
        pool = [dict(c, title_hits=1) for c in animals_rc2_new()]
        key = lambda c: pool.index(c)
        got = E.early_w1_pick(pool, key, n=20, max_dl=14)
        self.assertIn("user-347083200", " ".join(c["url"] for c in got))


class Append(unittest.TestCase):
    def setUp(self):
        self._old = E.W1_SRC_QUOTA
        E.W1_SRC_QUOTA = True

    def tearDown(self):
        E.W1_SRC_QUOTA = self._old

    def _ck(self, cap, picked):
        ck = E._YtCkfScan(cap)
        ck.picked = list(picked)
        return ck

    def test_room_left(self):
        pool = mixed()
        uncapped = E._sc_quota(pool, 14)
        head = E._yt_cap(uncapped, pool, 5)[0]
        got = E._w1_yt_append(uncapped, head, self._ck(6, [yt(i)["url"] for i in range(5)]))
        self.assertEqual([c["url"] for c in got], [yt(5)["url"]])             # the 6th, only
        got = E._w1_yt_append(uncapped, head, self._ck(6, []))
        self.assertEqual([c["url"] for c in got], [yt(i)["url"] for i in (5, 6, 7)])
        # never a YouTube row the uncapped head would not have downloaded (y8, y9)
        got = E._w1_yt_append(uncapped, head, self._ck(12, []))
        self.assertEqual([c["url"] for c in got], [yt(i)["url"] for i in (5, 6, 7)])

    def test_no_room_no_budget_flag_off(self):
        pool = mixed()
        uncapped = E._sc_quota(pool, 14)
        head = E._yt_cap(uncapped, pool, 5)[0]
        self.assertEqual(E._w1_yt_append(uncapped, head, self._ck(6, ["a"] * 6)), [])
        self.assertEqual(E._w1_yt_append(uncapped, head, None), [])
        E.W1_SRC_QUOTA = False
        self.assertEqual(E._w1_yt_append(uncapped, head, self._ck(6, [])), [])

    def test_done_rows_skipped(self):
        pool = mixed()
        pool[8]["_done"] = True                     # yt 5
        uncapped = E._sc_quota(pool, 14)
        head = E._yt_cap(uncapped, pool, 5)[0]
        got = E._w1_yt_append(uncapped, head, self._ck(6, []))
        self.assertEqual([c["url"] for c in got], [yt(6)["url"], yt(7)["url"]])


class Wiring(unittest.TestCase):
    def test_find_edit_heads(self):
        src = inspect.getsource(E._find_edit_body) if hasattr(E, "_find_edit_body") else inspect.getsource(E)
        self.assertIn('wave1 = _head_quota(sorted([c for c in cands if not c.get("fast_carry")],', src)
        self.assertIn('head = _producer_quota(_web_quota(_head_quota(_main_pool, max_dl, "dl_main"), max_dl), max_dl)', src)
        self.assertIn("+ _rx_extra + _hm_extra + _style_x + _xl_extra + _w1_yt_x):", src)
        # the family wave keeps its own small quota, no cap
        self.assertIn("more = _sc_quota(ordered, FAMILY_DL, min_sc=2)[:FAMILY_DL]", src)
        # the early batch and wave 1 read the same head rule
        self.assertIn('head = _head_quota(sorted(pool, key=key), max_dl, "early_w1")[:max_dl]',
                      inspect.getsource(E.early_w1_pick))

    def test_parity_strip_sees_appended_rows(self):
        src = inspect.getsource(E._find_edit_body) if hasattr(E, "_find_edit_body") else inspect.getsource(E)
        i_app = src.index("+ _rx_extra + _hm_extra + _style_x + _xl_extra + _w1_yt_x):")
        i_head = src.index("head = head + _appended", i_app)
        i_ids = src.index("head_ids = {id(c) for c in head}", i_head)
        self.assertLess(i_app, i_head)
        self.assertLess(i_head, i_ids)


if __name__ == "__main__":
    unittest.main(verbosity=1)
