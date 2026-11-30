import csv
import json
import os
import subprocess
import tempfile
import unittest

from termwise.lexicon import build_db

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TW = os.path.join(ROOT, "bin", "tw")


class FencedCodeTest(unittest.TestCase):
    """#8：普通 tw / --list 不能查或标注围栏代码块里的词，原文仍要透传。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = cls.tmp.name
        csv_path = os.path.join(d, "ecdict.csv")
        with open(csv_path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["word", "phonetic", "translation", "bnc", "frq", "tag", "exchange"])
            w.writerow(["ephemeral", "", "adj. 短暂", "99999", "99999", "", ""])
            w.writerow(["serendipity", "", "n. 机缘巧合", "99999", "99999", "", ""])
        build_db(csv_path, os.path.join(d, "ecdict.db"))
        cls.env = dict(os.environ, TW_DATA=d, TW_CONFIG=os.path.join(d, "none.toml"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _tw(self, *args, stdin=None):
        r = subprocess.run([TW, "-s", "local", "--color", "never", *args],
                           input=stdin, capture_output=True, text=True, env=self.env, check=True)
        return r.stdout

    def _agent(self, text):
        r = subprocess.run(
            [TW, "agent", "--format", "json", "--name", "test",
             "-s", "local", "--color", "never"],
            input=text, capture_output=True, text=True, env=self.env, check=True)
        return [w["lemma"] for w in json.loads(r.stdout)["words"]]

    def test_list_skips_fenced_code(self):
        text = ("ephemeral outside\n```python\nserendipity inside\n```\n"
                "~~~text\nserendipity tilde\n~~~\n")
        out = self._tw("--list", stdin=text)
        self.assertIn("ephemeral", out)
        self.assertNotIn("serendipity", out)

    def test_pipe_passes_code_through_without_footnote(self):
        text = "ephemeral outside\n```python\nserendipity inside\n```\n"
        out = self._tw(stdin=text)
        self.assertIn("serendipity inside", out)
        self.assertNotIn("↳ serendipity", out)
        self.assertIn("↳ ephemeral", out)

    def test_fence_state_crosses_a_batch(self):
        # 200 行一批：围栏恰好开在第一批末尾，块内词落在第二批，状态必须跨 batch 保留。
        text = "zzzz\n" * 198 + "```\nserendipity inside\n```\nephemeral after\n"
        path = os.path.join(self.tmp.name, "long.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        out = self._tw(path)
        self.assertNotIn("↳ serendipity", out)
        self.assertIn("↳ ephemeral", out)

    def test_fence_does_not_cross_a_file_boundary(self):
        a = os.path.join(self.tmp.name, "unclosed.md")
        b = os.path.join(self.tmp.name, "outside.md")
        with open(a, "w", encoding="utf-8") as f:
            f.write("```\nserendipity inside\n")
        with open(b, "w", encoding="utf-8") as f:
            f.write("ephemeral outside\n")
        out = self._tw(a, b)
        self.assertNotIn("↳ serendipity", out)
        self.assertIn("↳ ephemeral", out)
        listed = self._tw("--list", a, b)
        self.assertNotIn("serendipity", listed)
        self.assertIn("ephemeral", listed)

    def test_list_honors_the_opening_fence_width(self):
        text = ("ephemeral outside\n````markdown\n```python\n"
                "serendipity inside\n```\n````\n")
        out = self._tw("--list", stdin=text)
        self.assertIn("ephemeral", out)
        self.assertNotIn("serendipity", out)

    def test_one_line_backtick_span_does_not_open_a_fence(self):
        text = "plain\n```ephemeral```\nserendipity in prose\n"
        out = self._tw(stdin=text)
        self.assertIn("↳ serendipity", out)

    def test_agent_skips_a_nested_fence(self):
        text = ("ephemeral outside\n````markdown\n```python\n"
                "serendipity inside\n```\n````\n")
        self.assertEqual(self._agent(text), ["ephemeral"])

    def test_agent_does_not_close_on_a_backtick_info_line(self):
        text = "ephemeral outside\n```\n```python\nserendipity inside\n```\n"
        self.assertEqual(self._agent(text), ["ephemeral"])

    def test_agent_hides_an_unclosed_fence(self):
        text = "ephemeral outside\n```\nserendipity inside\n"
        self.assertEqual(self._agent(text), ["ephemeral"])

    def test_agent_returns_prose_after_the_fence(self):
        text = "````\n```\nserendipity inside\n```\n````\nephemeral outside\n"
        self.assertEqual(self._agent(text), ["ephemeral"])

    def test_all_cli_paths_skip_fences_indented_inside_lists(self):
        for indent in ("    ", "        ", "\t"):
            with self.subTest(indent=indent):
                text = (f"- Item\n{indent}```python\n{indent}    ```\n\n"
                        f"{indent}serendipity inside\n{indent}```\nephemeral outside\n")
                self.assertEqual(self._agent(text), ["ephemeral"])
                listed = self._tw("--list", stdin=text)
                self.assertNotIn("serendipity", listed)
                self.assertIn("ephemeral", listed)
                piped = self._tw(stdin=text)
                self.assertIn(f"{indent}serendipity inside", piped)
                self.assertNotIn("↳ serendipity", piped)
                self.assertIn("↳ ephemeral", piped)


if __name__ == "__main__":
    unittest.main()
