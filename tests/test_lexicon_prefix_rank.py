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
    # #50：完整 ECDICT 扫描出的「伪前缀」词，借词根词频后会漏掉生词
    ("chief", "1283", "1283", "gk cet4 ky toefl ielts", ""),
    ("mischief", "9589", "9589", "cet6 ky ielts", ""),
    ("valuable", "2236", "2236", "gk cet4 cet6 ky", ""),
    ("invaluable", "6383", "6383", "cet6 ky toefl ielts", ""),
    ("famous", "1461", "1461", "zk gk ielts", ""),
    ("infamous", "7661", "7661", "cet4 toefl", ""),
    ("difference", "496", "496", "", ""),
    ("indifference", "7765", "7765", "toefl", ""),
    ("different", "400", "400", "zk gk", ""),
    ("differently", "3133", "3133", "cet4", ""),
    ("indifferent", "7000", "7000", "toefl", ""),
    ("indifferently", "24432", "24432", "", ""),
    ("partially", "4379", "4379", "cet4 cet6 toefl", ""),
    ("impartially", "21833", "21833", "toefl", ""),
    ("member", "182", "182", "zk gk", ""),
    ("dismember", "19532", "19532", "toefl", ""),
    ("fusion", "5165", "5165", "", ""),
    ("infusion", "9307", "9307", "cet6 toefl", ""),
    ("position", "345", "345", "", ""),
    ("imposition", "7215", "7215", "", ""),
    ("solution", "1058", "1058", "", ""),
    ("dissolution", "6684", "6684", "", ""),
    ("former", "442", "442", "", ""),
    ("reformer", "6701", "6701", "toefl", ""),
    ("press", "961", "961", "", ""),
    ("repress", "13023", "13023", "ky toefl", ""),
    ("fund", "754", "754", "", ""),
    ("refund", "10901", "10901", "ky toefl ielts", ""),
    ("insurer", "6062", "6062", "", ""),
    # #52 评审第二轮：refine/incorporation/miscarriage/inward/invocation/impertinent
    ("fine", "660", "660", "cet4", ""),
    ("refine", "6600", "6600", "cet4 cet6 ky toefl ielts", "d:refined/p:refined/i:refining"),
    ("corporation", "2025", "2025", "cet4 cet6 ky", ""),
    ("incorporation", "9153", "9153", "toefl", ""),
    ("carriage", "3104", "3104", "cet4 cet6", ""),
    ("miscarriage", "11700", "11700", "ielts", ""),
    ("ward", "2949", "2949", "cet4 cet6", ""),
    ("inward", "7924", "7924", "cet4 cet6 ky", ""),
    ("inwards", "11274", "11274", "cet4 cet6 ky", ""),
    ("vocation", "9913", "9913", "toefl", ""),
    ("invocation", "15173", "15173", "toefl", ""),
    ("pertinent", "9804", "9804", "toefl", ""),
    ("impertinent", "21868", "21868", "toefl", ""),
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
            # #50：下表词自身 rank 高于阈值时必须按自身 rank 判定
            ("mischief", 9589, "intermediate"),
            ("mischief", 9589, "advanced"),
            ("invaluable", 6383, "intermediate"),
            ("infamous", 7661, "intermediate"),
            ("indifference", 7765, "intermediate"),
            ("indifferent", 7000, "intermediate"),
            # #52 评审：indifferently 不能借 differently 的 rank 3133
            ("indifferently", 24432, "intermediate"),
            ("indifferently", 24432, "advanced"),
            ("impartially", 21833, "intermediate"),
            ("impartially", 21833, "advanced"),
            ("impartially", 21833, "expert"),
            ("dismember", 19532, "intermediate"),
            ("infusion", 9307, "intermediate"),
            ("imposition", 7215, "intermediate"),
            ("dissolution", 6684, "intermediate"),
            ("reformer", 6701, "intermediate"),
            ("repress", 13023, "advanced"),
            ("refund", 10901, "advanced"),
            # 词族形式：insure 在名单里，insurer 不能再拆成 in + surer 借 sure 的 rank
            ("insurer", 6062, "intermediate"),
            # #52 评审第二轮：这些常见词也必须按自身 rank 判定
            ("refine", 6600, "basic"),
            ("refine", 6600, "intermediate"),
            ("refined", 6600, "basic"),
            ("refining", 6600, "intermediate"),
            ("incorporation", 9153, "intermediate"),
            ("miscarriage", 11700, "advanced"),
            ("inward", 7924, "basic"),
            ("inward", 7924, "intermediate"),
            ("inwards", 11274, "advanced"),
            ("invocation", 15173, "advanced"),
            ("impertinent", 21868, "expert"),
        )
        for word, own_rank, level in cases:
            with self.subTest(word=word, level=level):
                self.assertEqual(self.lex.lookup([word])[word].rank, own_rank)
                expected = own_rank > LEVELS[level]
                self.assertEqual(self.is_hard(word, level), expected)

    def test_listed_stem_family_covers_suffix_forms(self):
        # e-drop 与直接后缀两条分支都要覆盖
        from termwise.lexicon import _in_non_compositional_family

        for word in ("insurer", "insured", "insuring", "insurance", "insures"):
            self.assertTrue(_in_non_compositional_family(word), word)
        for word in ("represses", "repression", "indifferently"):
            self.assertTrue(_in_non_compositional_family(word), word)
        for word in ("refined", "refining", "incorporations", "miscarriages",
                     "inwards", "invocations", "impertinently"):
            self.assertTrue(_in_non_compositional_family(word), word)
        # 同形开头但后缀不在白名单 / 并非词族的词不能被误伤
        for word in ("ins", "insuree", "refundable-not-a-word"):
            self.assertFalse(_in_non_compositional_family(word), word)


if __name__ == "__main__":
    unittest.main()
