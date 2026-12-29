"""META KEYS FROM THE SERVER: /cfg/meta (metacfg.py). Offline, stdlib only. Usage: /usr/bin/python3 test_metacfg.py"""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import metacfg as M

ID, TOK = "123456789012345", "0123456789abcdef0123456789abcdef"     # test values, not a real Meta app


class MetaCfg(unittest.TestCase):
    def tearDown(self):
        M.reload({})

    def test_unset_is_empty(self):
        self.assertEqual(M.reload({}), {}); self.assertEqual(M.answer(), {})

    def test_both_set(self):
        M.reload({"CRATE_META_APP_ID": ID, "CRATE_META_CLIENT_TOKEN": TOK})
        self.assertEqual(M.answer(), {"appId": ID, "clientToken": TOK})

    def test_whitespace_trimmed(self):
        M.reload({"CRATE_META_APP_ID": " %s\n" % ID, "CRATE_META_CLIENT_TOKEN": " %s " % TOK})
        self.assertEqual(M.answer(), {"appId": ID, "clientToken": TOK})

    def test_one_missing_is_empty(self):
        self.assertEqual(M.reload({"CRATE_META_APP_ID": ID}), {})
        self.assertEqual(M.reload({"CRATE_META_CLIENT_TOKEN": TOK}), {})
        self.assertEqual(M.reload({"CRATE_META_APP_ID": "", "CRATE_META_CLIENT_TOKEN": TOK}), {})

    def test_malformed_is_empty(self):
        self.assertEqual(M.reload({"CRATE_META_APP_ID": "fb" + ID, "CRATE_META_CLIENT_TOKEN": TOK}), {})
        self.assertEqual(M.reload({"CRATE_META_APP_ID": ID, "CRATE_META_CLIENT_TOKEN": "not-a-token"}), {})
        self.assertEqual(M.reload({"CRATE_META_APP_ID": "12", "CRATE_META_CLIENT_TOKEN": TOK}), {})

    def test_answer_is_a_copy(self):
        M.reload({"CRATE_META_APP_ID": ID, "CRATE_META_CLIENT_TOKEN": TOK})
        M.answer()["appId"] = "x"
        self.assertEqual(M.answer()["appId"], ID)


if __name__ == "__main__":
    unittest.main(verbosity=1)
