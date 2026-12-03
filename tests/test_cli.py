import argparse
import csv
import io
import os
import select
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from termwise import cli
from termwise.lexicon import build_db

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TW = os.path.join(ROOT, "bin", "tw")


class SourceValidationTest(unittest.TestCase):
    def test_lexicon_rejects_unknown_source(self):
        for source in ("relinog", "locale", "", "LOCAL"):
            with self.subTest(source=source):
                with self.assertRaisesRegex(ValueError, "无效的来源"):
                    cli._lexicon({"relingo": {}}, source, "intermediate")

    def test_annotator_rejects_bad_env_source(self):
        # TW_SOURCE 拼写错误不能静默降级成 local，必须与 -s 一样报错
        cfg = {"source": "relingo", "level": "intermediate", "devwords": False, "relingo": {}}
        args = argparse.Namespace(source=None, level=None, all=False)
        with mock.patch.object(cli.C, "load", return_value=cfg), \
                mock.patch.dict(os.environ, {"TW_SOURCE": "relinog"}):
            with self.assertRaisesRegex(ValueError, "无效的来源"):
                cli._annotator(args)

    def test_annotator_rejects_bad_config_source(self):
        cfg = {"source": "relinog", "level": "intermediate", "devwords": False, "relingo": {}}
        args = argparse.Namespace(source=None, level=None, all=False)
        with mock.patch.object(cli.C, "load", return_value=cfg), \
                mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "无效的来源"):
                cli._annotator(args)


class StreamTrailingNewlineTest(unittest.TestCase):
    """#25：末行无换行时，注脚行仍须独占一行，多文件之间不能粘连。"""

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

    def _write(self, name, text):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def _tw(self, *files, stdin=None):
        r = subprocess.run([TW, "-s", "local", "--color", "never", *files],
                           input=stdin, capture_output=True, text=True, env=self.env, check=True)
        return r.stdout

    def test_multi_files_without_trailing_newline(self):
        a = self._write("a.md", "ephemeral")
        b = self._write("b.md", "serendipity")
        self.assertEqual(self._tw(a, b),
                         "ephemeral\n  ↳ ephemeral adj. 短暂\n"
                         "serendipity\n  ↳ serendipity n. 机缘巧合\n")

    def test_stdin_without_trailing_newline(self):
        self.assertEqual(self._tw(stdin="ephemeral"), "ephemeral\n  ↳ ephemeral adj. 短暂\n")

    def test_plain_last_line_kept_as_is(self):
        self.assertEqual(self._tw(stdin="plain a"), "plain a")

    def test_plain_file_followed_by_another_file(self):
        a = self._write("p.md", "plain a")
        b = self._write("s.md", "serendipity")
        self.assertEqual(self._tw(a, b), "plain a\nserendipity\n  ↳ serendipity n. 机缘巧合\n")


class _LocalDictMixin:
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
            w.writerow(["progress", "", "n. 进展", "99999", "99999", "", ""])
        build_db(csv_path, os.path.join(d, "ecdict.db"))
        cls.env = dict(os.environ, TW_DATA=d, TW_CONFIG=os.path.join(d, "none.toml"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class StreamPartialLineTest(_LocalDictMixin, unittest.TestCase):
    """T1：stdin 上没有换行的提示 / 进度条要及时透传，行补齐后照常注释。"""

    def setUp(self):
        self.p = subprocess.Popen([TW, "-s", "local", "--color", "never"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env)
        self.addCleanup(self._close)
        self.out = b""

    def _close(self):
        if self.p.poll() is None:
            self.p.kill()
        self.p.wait()
        for s in (self.p.stdin, self.p.stdout, self.p.stderr):
            s.close()

    def _send(self, data: bytes):
        self.p.stdin.write(data)
        self.p.stdin.flush()

    def _read_until(self, want: bytes, timeout: float) -> float:
        """读到 want 出现为止，返回用时；超时则失败。"""
        start = time.monotonic()
        fd = self.p.stdout.fileno()
        while want not in self.out:
            left = start + timeout - time.monotonic()
            if left <= 0:
                self.fail(f"{timeout}s 内没有看到 {want!r}，已输出 {self.out!r}")
            ready, _, _ = select.select([fd], [], [], left)
            if ready:
                chunk = os.read(fd, 65536)
                if not chunk:
                    self.fail(f"tw 提前退出，已输出 {self.out!r}")
                self.out += chunk
        return time.monotonic() - start

    def test_prompt_without_newline_is_visible_within_a_second(self):
        self._send(b"ready\n")
        self._read_until(b"ready\n", 10)  # 等 tw 启动完成，之后才计时
        self._send(b"Overwrite the ephem")
        self.assertLess(self._read_until(b"Overwrite the ephem", 1.0), 1.0)
        # 行补齐：只写出剩余部分，用 前缀+剩余 抽词，注脚照常
        self._send(b"eral file? [y/N] ")
        self._read_until(b"[y/N] ", 1.0)
        self._send(b"y\n")
        self._read_until("短暂\n".encode(), 2.0)
        self.assertEqual(self.out.decode(),
                         "ready\nOverwrite the ephemeral file? [y/N] y\n  ↳ ephemeral adj. 短暂\n")

    def test_carriage_return_progress_is_not_buffered_forever(self):
        self._send(b"ready\n")
        self._read_until(b"ready\n", 10)
        # 持续刷新、一直不换行的进度条，不能等到换行才输出
        deadline = time.monotonic() + 1.5
        i = 0
        while time.monotonic() < deadline:
            self._send(f"\rprogress {i}%".encode())
            i += 1
            time.sleep(0.05)
        self._read_until(b"\rprogress", 0.5)
        # \r 之前被覆盖的内容（progress 在词典里）不参与抽词：完成行只按最后一段注释
        self._send(b"\rserendipity done\n")
        self._read_until("机缘巧合\n".encode(), 2.0)
        self.assertTrue(self.out.endswith("serendipity done\n  ↳ serendipity n. 机缘巧合\n".encode()), self.out)

    def test_overwritten_segments_of_a_whole_line_are_not_noted(self):
        # 一次到达的整行里，最后一个 \r 之前的内容同样已被覆盖；行尾的 \r（CRLF）不算覆盖
        self._send(b"ready\n")
        self._read_until(b"ready\n", 10)
        self._send(b"\rprogress 1%\rprogress 2%\rserendipity done\n")
        self._read_until("机缘巧合\n".encode(), 2.0)
        self.assertTrue(self.out.endswith(
            "\rprogress 1%\rprogress 2%\rserendipity done\n  ↳ serendipity n. 机缘巧合\n".encode()), self.out)
        self._send(b"progress\r\n")
        self._read_until("进展\n".encode(), 2.0)
        self.assertTrue(self.out.endswith("progress\r\n  ↳ progress n. 进展\n".encode()), self.out)

    def test_partial_line_at_eof_still_gets_notes(self):
        self._send(b"ready\n")
        self._read_until(b"ready\n", 10)
        self._send(b"an ephemeral")
        self._read_until(b"an ephemeral", 1.0)
        self.p.stdin.close()
        out, _ = self.p.communicate(timeout=10)
        self.assertEqual((self.out + out).decode(), "ready\nan ephemeral\n  ↳ ephemeral adj. 短暂\n")

    def test_pending_tail_is_bounded(self):
        self.assertEqual(cli._pending_tail("10%\r20%\rserendipity"), "serendipity")
        self.assertEqual(cli._pending_tail("line\r"), "line\r")  # 可能是 \r\n 的前一半
        tail = cli._pending_tail("word " * 2000 + "ephemeral")
        self.assertLessEqual(len(tail), cli.MAX_PENDING)
        self.assertTrue(tail.startswith("word "))
        self.assertTrue(tail.endswith("ephemeral"))


class ListSkipsFencedCodeTest(_LocalDictMixin, unittest.TestCase):
    """T2：--list / clip / screen 读的是 markdown，抽词前去掉成对闭合的代码围栏。"""

    TEXT = "Prose with serendipity.\n\n```sh\necho ephemeral\n```\n\n~~~\nephemeral again\n~~~\n"

    def _list(self, text):
        r = subprocess.run([TW, "--list", "-s", "local", "--color", "never"],
                           input=text, capture_output=True, text=True, env=self.env, check=True)
        return r.stdout

    def test_list_skips_fenced_code(self):
        out = self._list(self.TEXT)
        self.assertIn("serendipity", out)
        self.assertNotIn("ephemeral", out)

    def test_unclosed_fence_keeps_prose(self):
        out = self._list("```\nserendipity and ephemeral prose\n")
        self.assertIn("serendipity", out)
        self.assertIn("ephemeral", out)

    def test_clip_skips_fenced_code(self):
        args = argparse.Namespace(source="local", level=None, all=False, color="never", phonetic=False)
        pasted = subprocess.CompletedProcess(["pbpaste"], 0, stdout=self.TEXT, stderr="")
        with mock.patch.dict(os.environ, self.env), \
                mock.patch.object(cli.subprocess, "run", return_value=pasted), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            cli.cmd_clip(args)
        self.assertIn("serendipity", out.getvalue())
        self.assertNotIn("ephemeral", out.getvalue())

    def test_pipe_annotation_still_sees_fenced_lines(self):
        # 流式管道不去围栏：逐行透传的语义不变
        r = subprocess.run([TW, "-s", "local", "--color", "never"], input="```\nephemeral\n```\n",
                           capture_output=True, text=True, env=self.env, check=True)
        self.assertIn("↳ ephemeral", r.stdout)


if __name__ == "__main__":
    unittest.main()
