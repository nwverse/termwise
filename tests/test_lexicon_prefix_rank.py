import csv
import os
import tempfile
import unittest

from termwise.annotate import LEVELS, Annotator
from termwise.lexicon import EcdictLexicon, build_db
from termwise.store import UserStore
from termwise.textproc import Word

FIELDS = ["word", "phonetic", "translation", "bnc", "frq", "tag", "exchange"]

ROWS = [
    ("toward", "384", "384", "zk gk cet4", ""),
    ("miss", "833", "833", "zk gk", ""),
    ("prove", "671", "671", "gk cet4", ""),
    ("abuse", "1540", "1540", "cet4", ""),
    ("use", "87", "87", "zk gk", "d:used/p:used"),
    ("valid", "2100", "2100", "cet4", ""),
    ("untoward", "18475", "18475", "gre", ""),
    ("remiss", "24156", "24156", "gre", ""),
    ("reprove", "21465", "21465", "gre", ""),
    ("disabuse", "28116", "28116", "gre", ""),
    ("unused", "8412", "8412", "cet6", ""),
    ("invalid", "3211", "3211", "cet6", ""),
    ("collect", "1222", "1222", "cet4", ""),
    ("recollect", "14189", "14189", "cet4 cet6", ""),
    ("very", "80", "80", "zk gk", ""),
    ("revery", "43745", "43745", "", ""),
    ("cite", "1932", "1932", "cet6 ky toefl ielts gre", ""),
    ("recite", "6397", "6397", "zk gk cet4 cet6 ky ielts", ""),
    ("fancy", "3859", "3859", "gk cet4 cet6 ky toefl ielts", ""),
    ("infancy", "9866", "9866", "cet6 ky toefl", ""),
    ("version", "953", "953", "gk cet4 cet6 ky toefl ielts", ""),
    ("inversion", "10722", "10722", "", ""),
    ("able", "295", "295", "zk gk", ""),
    ("disable", "11005", "11005", "cet4 cet6 ky toefl", ""),
    ("correct", "1580", "1580", "gk cet4 cet6", ""),
    ("incorrect", "7053", "7053", "gk cet4 cet6", ""),
    ("current", "755", "652", "cet4 cet6 ky toefl ielts", "s:currents"),
    ("recurrent", "7228", "11386", "ky", ""),
    ("sure", "386", "347", "zk gk", "t:surest/r:surer"),
    ("insure", "5378", "6180", "gk cet4 cet6 ky ielts",
     "d:insured/p:insured/i:insuring/3:insures/s:insures"),
    ("die", "443", "403", "zk gk", "p:died/d:died/i:dying/3:dies/s:dies"),
    ("indies", "6196", "0", "", "s:indies/0:indies/1:s"),
    ("appoint", "1272", "1272", "gk cet4 cet6 ky", ""),
    ("disappoint", "8204", "8204", "gk cet4 cet6 ky", ""),
    ("justice", "1287", "1287", "gk cet4 cet6 ky toefl ielts", ""),
    ("injustice", "6053", "6053", "toefl", ""),
    ("name", "271", "271", "zk gk", ""),
    ("rename", "8668", "8668", "", ""),
    ("load", "2212", "2212", "gk cet4 cet6 ky toefl", ""),
    ("reload", "16397", "16397", "", ""),
    ("support", "481", "481", "gk cet4 cet6 ky ielts", "d:supported/p:supported"),
    ("unsupported", "19008", "19008", "", ""),
    ("connect", "1636", "1636", "zk gk cet4 cet6 ky toefl", ""),
    ("disconnect", "8173", "8173", "toefl", ""),
]


class PrefixRankTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        csv_path = os.path.join(cls.tmp.name, "ecdict.csv")
        with open(csv_path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(FIELDS)
            for word, bnc, frq, tag, exchange in ROWS:
                w.writerow([word, "", f"a. {word} 的释义", bnc, frq, tag, exchange])
        db_path = os.path.join(cls.tmp.name, "db", "ecdict.db")
        build_db(csv_path, db_path)
        cls.lex = EcdictLexicon(db_path)
        store = UserStore(root=cls.tmp.name, devwords=False)
        cls.ann = Annotator(cls.lex, store, LEVELS["intermediate"])

    @classmethod
    def tearDownClass(cls):
        cls.lex.db.close()
        cls.tmp.cleanup()

    def is_hard(self, word, level="intermediate"):
        entry = self.lex.lookup([word])[word]
        ann = self.ann if level == "intermediate" else Annotator(
            self.lex, self.ann.store, LEVELS[level])
        return ann.is_hard(Word(word, word, 0, len(word)), entry)[0]

    def test_compositional_derivations_use_root_rank(self):
        cases = (
            ("unused", 87),
            ("invalid", 2100),
            ("disable", 295),
            ("incorrect", 1580),
            ("injustice", 1287),
            ("rename", 271),
            ("reload", 2212),
            ("unsupported", 481),
            ("disconnect", 1636),
        )
        for word, expected_rank in cases:
            with self.subTest(word=word):
                self.assertEqual(self.lex.lookup([word])[word].rank, expected_rank)
                self.assertFalse(self.is_hard(word))

    def test_non_compositional_prefix_words_keep_own_rank(self):
        cases = (
            ("recollect", 14189, "intermediate"),
            ("recollect", 14189, "advanced"),
            ("revery", 43745, "expert"),
            ("recite", 6397, "intermediate"),
            ("infancy", 9866, "intermediate"),
            ("inversion", 10722, "advanced"),
            ("recurrent", 7228, "intermediate"),
            ("insure", 5378, "basic"),
            ("indies", 6196, "intermediate"),
            ("disappoint", 8204, "basic"),
        )
        for word, own_rank, level in cases:
            with self.subTest(word=word, level=level):
                self.assertEqual(self.lex.lookup([word])[word].rank, own_rank)
                expected = own_rank > LEVELS[level]
                self.assertEqual(self.is_hard(word, level), expected)


if __name__ == "__main__":
    unittest.main()
