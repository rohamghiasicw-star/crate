"""CRATE_SETTLE_PROVEN: a section reading that proves the clip's own audio is used even when another upload of the song
could not be read (settle-1225, Friday 25 December 2026). No network.   python3 test_settle_proven.py"""
import copy
import unittest

import crate_engine as E
import test_keep_proven as TK

seek_row = TK.seek_row


class Run(object):
    mashup = False

    def __init__(self):
        self.settle = {}


def yt(fp, speed=1.0, **kw):
    """a YouTube upload that matched on its first 20 s and was never read"""
    c = seek_row("yt", "https://www.youtube.com/watch?v=x", (fp, 1.0, speed), meas="unmeasured", **kw)
    c["_seek"]["head_ok"] = True
    return c


def sc(head, sec, url="https://soundcloud.com/a/b", **kw):
    return seek_row("sc", url, head, sec, **kw)


class Settle(unittest.TestCase):
    def setUp(self):
        self.old = (E.SETTLE_PROVEN, E._seek_run, E._spec_of)
        self.run_ = Run()
        E.SETTLE_PROVEN, E._seek_run, E._spec_of = True, lambda: self.run_, lambda p: None

    def tearDown(self):
        E.SETTLE_PROVEN, E._seek_run, E._spec_of = self.old

    def states(self, rows):
        rows = copy.deepcopy(rows)
        E.seek_settle(rows, "rank")
        again = copy.deepcopy(rows)
        self.assertEqual(E.seek_settle(again, "rank"), 0)               # running it again changes nothing
        return [(c["_seek"]["state"], c["fp"]) for c in rows]

    def test_solace(self):
        rows = [sc((.652, .599), (.972, 1.0)), yt(.6555, .9353)]
        self.assertEqual(self.states(rows)[0], ("section", .972))
        E.SETTLE_PROVEN = False
        self.assertEqual(self.states(rows)[0], ("head", .652))

    def test_only_the_clip_s_own_audio(self):
        for sec in ((.79, 1.0), (.95, .94), (.95, 1.0, .90), (.95, 1.0, 1.03)):
            self.assertEqual(self.states([sc((.65, .6), sec), yt(.66)])[0], ("head", .65), sec)

    def test_an_unread_upload_at_the_same_speed_has_to_be_clearly_worse(self):
        self.assertEqual(self.states([sc((.65, .6), (.90, 1.0)), yt(.86)])[0][0], "head")
        self.assertEqual(self.states([sc((.65, .6), (.92, 1.0)), yt(.86)])[0][0], "section")
        self.assertEqual(self.states([sc((.65, .6), (.90, 1.0)), yt(.92, .8182)])[0][0], "section")     # at another speed
        self.assertEqual(self.states([sc((.65, .6), (.92, 1.0)), yt(.70), yt(.90)])[0][0], "head")      # the best of them

    def test_the_other_rows_of_the_song_keep_the_rule(self):
        rows = [sc((.65, .6), (.93, 1.0)), sc((.66, .6), (.78, 1.0), url="u2"), yt(.70)]
        self.assertEqual([s for s, _f in self.states(rows)], ["section", "head", "head"])

    def test_a_mashup_s_section_stays_out(self):
        self.run_.mashup = True
        self.assertEqual(self.states([sc((.65, .6), (.95, 1.0), mix=True), yt(.70)])[0][0], "head")

    def test_a_song_with_nothing_unread_is_as_before(self):
        rows = [sc((.65, .6), (.75, 1.0)), sc((.80, 1.0), None, url="u2", meas="head")]
        on = self.states(rows)
        E.SETTLE_PROVEN = False
        self.assertEqual(on, self.states(rows))


class SameRules(TK.Base):
    """a set-aside row (CRATE_KEEP_PROVEN) still follows seek_settle's rules, 20,000 random groups, with the flag on"""

    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, E, "SETTLE_PROVEN", E.SETTLE_PROVEN)
        E.SETTLE_PROVEN = True

    test_the_same_rules_as_seek_settle = TK.Rule.test_the_same_rules_as_seek_settle


if __name__ == "__main__":
    unittest.main()
