import contextlib
import csv
import os
import sqlite3
import tempfile
import unittest

from termwise.annotate import LEVELS, Annotator
from termwise.lexicon import EcdictLexicon, build_db
from termwise.store import UserStore
from termwise.textproc import Word

FIELDS = ["word", "phonetic", "translation", "bnc", "frq", "tag", "exchange"]

# (word, translation, bnc, frq, tag, exchange)
ROWS = [
    ("toward", "a. toward 的释义", "384", "384", "zk gk cet4", ""),
    ("miss", "a. miss 的释义", "833", "833", "zk gk", ""),
    ("prove", "a. prove 的释义", "671", "671", "gk cet4", ""),
    ("abuse", "a. abuse 的释义", "1540", "1540", "cet4", ""),
    ("use", "a. use 的释义", "87", "87", "zk gk", "d:used/p:used"),
    ("valid", "a. valid 的释义", "2100", "2100", "cet4", ""),
    ("untoward", "a. untoward 的释义", "18475", "18475", "gre", ""),
    ("remiss", "a. remiss 的释义", "24156", "24156", "gre", ""),
    ("reprove", "a. reprove 的释义", "21465", "21465", "gre", ""),
    ("disabuse", "a. disabuse 的释义", "28116", "28116", "gre", ""),
    ("unused", "a. unused 的释义", "8412", "8412", "cet6", ""),
    ("invalid", "a. invalid 的释义", "3211", "3211", "cet6", ""),
    (
        "ax",
        "n. 斧头\\nvt. 用斧削或砍, 削减",
        "28327",
        "11322",
        "cet4",
        "i:axing/s:axes/3:axes/p:axed/d:axed",
    ),
    ("axes", "pl. 斧头, 轴, 轴线\\n[计] 坐标轴", "0", "0", "", "0:ax/1:s3"),
    ("amp", "n. 安培", "6320", "6320", "", "s:amps"),
    ("amps", "[计] 高级移动电话业务", "0", "0", "", "0:amp"),
    ("portal", "n. 入口, 大门\\na. 肝门的", "9282", "9221", "", "s:portals"),
    (
        "portals",
        "n. [计]门户网站；入口；大门（portal的复数）",
        "0",
        "0",
        "",
        "0:portal/1:s",
    ),
    (
        "assist",
        "n. 帮助, 协助\\nvt. 帮助, 促进\\nvi. 协助, 参加",
        "2162",
        "2475",
        "gk cet4 cet6 ky toefl",
        "d:assisted/i:assisting/p:assisted/3:assists",
    ),
    (
        "assisted",
        "a. [计]辅助的\\n"
        "v. 帮助, 促进( assist的过去式和过去分词 ); 为…的助手; 为…当帮手; 辅助",
        "16664",
        "13132",
        "",
        "0:assist/1:dp/d:assisted/p:assisted",
    ),
    ("eat", "v. 吃, 腐蚀", "543", "543", "zk gk", "p:ate"),
    ("node", "n. 节, 结节, 瘤\\n[计] 节点; 结点", "4000", "4000", "", "s:nodes"),
    (
        "ate",
        "eat的过去式\\n[计] 自动测试设备, 自动测试执行程序",
        "0",
        "0",
        "",
        "0:eat",
    ),
]


class EcdictLexiconTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        csv_path = os.path.join(cls.tmp.name, "ecdict.csv")
        with open(csv_path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(FIELDS)
            for word, translation, bnc, frq, tag, exchange in ROWS:
                w.writerow([word, "", translation, bnc, frq, tag, exchange])
        db_path = os.path.join(cls.tmp.name, "db", "ecdict.db")
        build_db(csv_path, db_path)
        cls.lex = EcdictLexicon(db_path)
        store = UserStore(root=cls.tmp.name, devwords=False)
        cls.ann = Annotator(cls.lex, store, LEVELS["intermediate"])

    @classmethod
    def tearDownClass(cls):
        cls.lex.db.close()
        cls.tmp.cleanup()

    def is_hard(self, word):
        e = self.lex.lookup([word])[word]
        return self.ann.is_hard(Word(word, word, 0, len(word)), e)[0]

    def test_gre_words_keep_own_rank(self):
        # issue #2：自身带 gre 标签的前缀词不借词根词频
        for word in ("untoward", "remiss", "reprove", "disabuse"):
            with self.subTest(word=word):
                self.assertTrue(self.is_hard(word))

    def test_prefixed_common_words_use_root_rank(self):
        for word, expected_rank in (("unused", 87), ("invalid", 2100)):
            with self.subTest(word=word):
                self.assertEqual(self.lex.lookup([word])[word].rank, expected_rank)
                self.assertFalse(self.is_hard(word))

    def test_inflected_form_keeps_missing_computer_sense(self):
        # issue #14：axes 自己词条里的 [计] 义项不能因归并到 ax 而丢失
        axes = self.lex.lookup(["axes"])["axes"]
        self.assertEqual(axes.word, "ax")
        self.assertEqual(axes.rank, 11322)
        self.assertIn("斧头", axes.translation)
        self.assertIn("[计] 坐标轴", axes.translation)

        # 普通变形仍完全沿用原形词条，不因上面的合并逻辑改变
        axing = self.lex.lookup(["axing"])["axing"]
        self.assertEqual(axing.word, "ax")
        self.assertEqual(axing.rank, 11322)
        self.assertNotIn("[计]", axing.translation)

    def test_unrelated_form_homographs_do_not_add_computer_senses(self):
        for form, lemma, general in (("amps", "amp", "安培"), ("ate", "eat", "吃")):
            with self.subTest(form=form):
                entry = self.lex.lookup([form])[form]
                self.assertEqual(entry.word, lemma)
                self.assertIn(general, entry.translation)
                self.assertNotIn("[计]", entry.translation)

    def test_embedded_form_only_computer_senses(self):
        for form, lemma, term in (
            ("portals", "portal", "[计]门户网站"),
            ("assisted", "assist", "[计]辅助的"),
        ):
            with self.subTest(form=form):
                entry = self.lex.lookup([form])[form]
                self.assertEqual(entry.word, lemma)
                self.assertEqual(entry.translation.split("｜")[-1], term)

    def test_dedicated_computer_line_keeps_two_meanings(self):
        entries = self.lex.lookup(["node", "nodes"])
        for form in ("node", "nodes"):
            with self.subTest(form=form):
                entry = entries[form]
                self.assertEqual(entry.word, "node")
                self.assertTrue(entry.translation.endswith("[计] 节点，结点"), entry.translation)

    def test_all_annotates_every_occurrence_on_one_line(self):
        # --all：同一行重复出现的生词也要逐个标注，不再按 lemma 逐行去重
        line = "untoward untoward untoward"
        every = Annotator(self.lex, self.ann.store, LEVELS["intermediate"], once=False)
        hits = every.hits(line)
        self.assertEqual([h.word.text for h in hits], ["untoward"] * 3)
        self.assertEqual([h.word.start for h in hits], [0, 9, 18])
        # 默认 once=True 仍只标首次
        first = Annotator(self.lex, self.ann.store, LEVELS["intermediate"])
        self.assertEqual(len(first.hits(line)), 1)
        self.assertEqual(first.hits(line), [])


# issue #30: directory name -> where SQLite would land if the path were parsed as a URI
PATH_CASES = {
    "data": None,
    "data#one": "data",                       # '#' starts a URI fragment
    "data?one": "data",                       # '?' starts the URI query
    "data%2Fone": "data/one/ecdict.db",       # '%2F' decodes to '/'
}


class EcdictLexiconPathTest(unittest.TestCase):
    """issue #30: open exactly the given file, read-only, whatever characters the path has."""

    def make_db(self, root, rel, word):
        csv_path = os.path.join(root, f"{word}.csv")
        with open(csv_path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(FIELDS)
            w.writerow([word, "", f"a. {word} 的释义", "99999", "99999", "", ""])
        build_db(csv_path, os.path.join(root, rel))
        os.remove(csv_path)

    def files(self, root):
        return {os.path.relpath(os.path.join(d, n), root)
                for d, _, names in os.walk(root) for n in names}

    def each_case(self, check, decoy):
        """Run check(root, path) for every case, with an absolute and a relative path.

        Each run gets a fresh directory holding the real database and, if decoy
        is set, another database at the location a URI parser would open.
        """
        for name, misread in PATH_CASES.items():
            for relative in (False, True):
                with self.subTest(name=name, relative=relative), \
                        tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
                    rel = os.path.join(name, "ecdict.db")
                    self.make_db(root, rel, "ephemeral")
                    if decoy and misread:
                        self.make_db(root, misread, "decoy")
                    check(root, rel if relative else os.path.join(root, rel))

    def test_reads_the_database_at_the_given_path(self):
        def check(root, path):
            lex = EcdictLexicon(path)
            with contextlib.closing(lex.db):
                opened = lex.db.execute("PRAGMA database_list").fetchone()[2]
                self.assertEqual(os.path.realpath(opened), os.path.realpath(path))
                self.assertIn("ephemeral", lex.lookup(["ephemeral"]))
                self.assertEqual(lex.lookup(["decoy"]), {})
        self.each_case(check, decoy=True)

    def test_connection_is_read_only(self):
        def check(root, path):
            before = self.files(root)
            lex = EcdictLexicon(path)
            with contextlib.closing(lex.db):
                with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
                    lex.db.execute("INSERT INTO words VALUES ('extra', '', '', 0, '')")
            self.assertEqual(self.files(root), before)
        self.each_case(check, decoy=True)

    def test_opening_creates_no_files(self):
        # Without decoys a misparsed path creates an empty database at the
        # truncated location, or fails to open at all
        def check(root, path):
            before = self.files(root)
            lex = EcdictLexicon(path)
            with contextlib.closing(lex.db):
                self.assertEqual(self.files(root), before)
                self.assertIn("ephemeral", lex.lookup(["ephemeral"]))
            self.assertEqual(self.files(root), before)
        self.each_case(check, decoy=False)

    def test_missing_database_creates_no_files(self):
        def check(root, path):
            os.remove(path)
            before = self.files(root)
            with self.assertRaises(FileNotFoundError):
                EcdictLexicon(path)
            self.assertEqual(self.files(root), before)
        self.each_case(check, decoy=False)


if __name__ == "__main__":
    unittest.main()
