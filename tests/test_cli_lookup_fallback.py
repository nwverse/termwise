import contextlib
import csv
import io
import os
import tempfile
import unittest
from unittest import mock

from termwise import cli
from termwise import relingo as R
from termwise.lexicon import build_db


class LookupFallbackTest(unittest.TestCase):
    """#18：Relingo 请求失败时不能把本地兜底当成「不是生词」。"""

    def _run(self, d, response, word="ephemeral"):
        csv_path = os.path.join(d, "ecdict.csv")
        with open(csv_path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["word", "phonetic", "translation", "bnc", "frq", "tag", "exchange"])
            w.writerow(["ephemeral", "ih-fem-er-uhl", "adj. 短暂", "12000", "12000", "gre", ""])
            w.writerow(["idempotent", "", "[计] 幂等的", "0", "0", "", ""])
        data = os.path.join(d, "data")
        build_db(csv_path, os.path.join(data, "ecdict.db"))
        env = {"TW_DATA": data, "TW_CONFIG": os.path.join(d, "missing.toml")}
        out, err = io.StringIO(), io.StringIO()
        call = (mock.patch.object(R.Client, "call", side_effect=response) if isinstance(response, Exception)
                else mock.patch.object(R.Client, "call", return_value=response))
        with mock.patch.object(R, "get_token", return_value=None), \
             mock.patch.object(R.Client, "available", return_value=(True, "")), \
             call, \
             mock.patch.dict(os.environ, env, clear=False), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(["lookup", "-s", "relingo", "--color", "never", word])
        return rc, out.getvalue(), err.getvalue()

    def test_failed_request_reports_unknown_not_not_a_word(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out, err = self._run(d, R.RelingoError("mock offline", transient=True))
        self.assertEqual(rc, 0)
        self.assertIn("请求失败", err)
        self.assertNotIn("Relingo：不是生词", out)
        self.assertIn("状态未知", out)
        self.assertIn("本地：adj. 短暂", out)

    def test_successful_negative_still_says_not_a_word(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out, _ = self._run(d, {"words": [{"word": "ephemeral", "mastered": True}]})
        self.assertEqual(rc, 0)
        self.assertIn("Relingo：不是生词", out)

    def test_empty_words_is_a_successful_negative(self):
        with tempfile.TemporaryDirectory() as d:
            rc, out, err = self._run(d, {"words": []})
        self.assertEqual(rc, 0)
        self.assertNotIn("请求失败", err)
        self.assertNotIn("状态未知", err)
        self.assertIn("Relingo：不是生词", out)
        self.assertNotIn("状态未知", out)

    def test_cached_empty_words_remains_a_successful_negative(self):
        with tempfile.TemporaryDirectory() as d:
            first = self._run(d, {"words": []})
            second = self._run(d, AssertionError("cache miss"))
        for rc, out in (first[:2], second[:2]):
            self.assertEqual(rc, 0)
            self.assertIn("Relingo：不是生词", out)
            self.assertNotIn("状态未知", out)

    def test_failed_request_without_local_dictionary_reports_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            data = os.path.join(d, "data")
            config = os.path.join(d, "config.toml")
            with open(config, "w", encoding="utf-8") as f:
                f.write("[relingo]\nonly_dictionary_words = false\n")
            env = {"TW_DATA": data, "TW_CONFIG": config}
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(R, "get_token", return_value=None), \
                 mock.patch.object(R.Client, "available", return_value=(True, "")), \
                 mock.patch.object(
                     R.Client, "call",
                     side_effect=R.RelingoError("mock offline", transient=True),
                 ), \
                 mock.patch.dict(os.environ, env, clear=False), \
                 contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = cli.main(["lookup", "-s", "relingo", "--color", "never", "ephemeral"])
        self.assertEqual(rc, 0)
        self.assertIn("请求失败", err.getvalue())
        self.assertIn("Relingo：状态未知（本次请求失败）", out.getvalue())
        self.assertNotIn("未收录", out.getvalue())
        self.assertNotIn("Relingo：不是生词", out.getvalue())

    def test_local_jargon_reports_a_successful_relingo_negative(self):
        with tempfile.TemporaryDirectory() as d:
            first = self._run(d, {"words": []}, word="idempotent")
            cached = self._run(d, AssertionError("cache miss"), word="idempotent")
        for rc, out, _ in (first, cached):
            self.assertEqual(rc, 0)
            self.assertIn("Relingo：未收录（本地术语补充）", out)
            self.assertIn("本地：[计] 幂等的", out)


if __name__ == "__main__":
    unittest.main()
