import time
import unittest

from termwise.textproc import extract_words, strip_ansi


def norms(s):
    return [w.norm for w in extract_words(s)]


class TextprocTest(unittest.TestCase):
    def test_strip_ansi(self):
        self.assertEqual(strip_ansi("\x1b[31merror\x1b[0m \x1b]8;;http://x\x07link\x1b]8;;\x07"), "error link")

    def test_skip_code_noise(self):
        s = "see https://example.com/ephemeral src/latency.rs --verbose 0xdeadbeef 1a2b3c4d v1.2.3 `mitigate` 'abc' isn't"
        self.assertEqual(norms(s), ["see"])

    def test_split_identifiers(self):
        self.assertEqual(norms("ConnectionPoolManager retry_count is-idempotent HTTPServer"),
                         ["connection", "pool", "manager", "retry", "count", "idempotent", "server"])

    def test_skip_short_acronyms(self):
        self.assertEqual(norms("HTTP EOF TODO WARNING"), ["warning"])

    def test_offsets_point_at_original(self):
        s = "the latency regression"
        for w in extract_words(s):
            self.assertEqual(s[w.start:w.end].lower(), w.norm)

    def test_skips_start_at_the_token_edge(self):
        # 左边界只限制起点：紧贴符号、数字或引号的 URL、邮箱、路径、文件名仍整段跳过。
        for s in ("+https://example.com/ephemeral", "(https://example.com/ephemeral)",
                  "git+https://example.com/ephemeral.git", "...https://example.com/ephemeral",
                  "<first.last+tag@example.com>", "'src/latency.rs'", "a/docker-compose.override.yml",
                  "\"latency-report.md\"", "$HOME/latency.d/ephemeral.conf",
                  "\"$report-latency.txt\"", "$report-latency/ephemeral", "\"-20261106-latency.pdf\"",
                  # 文件名 / 域名匹配停在连字符前时，后面的段接着跳过，不从 token 中间漏出来。
                  "pool.sks-keyservers.net", "docs.my-latency.co.uk", "queue.tail-queue.head",
                  "\"$report-v2.my-latency.json\""):
            self.assertEqual(norms(f"see {s} done"), ["see", "done"], s)

    def test_long_tokens_stay_linear(self):
        # 每种片段只该从左边界试一次；在 token 内逐位置重试时 32 KB 要 1～8 CPU 秒（#11）。
        for unit in ("a.", "a+", "a-", "a_", "Aa", "ab.c-", "a.b@", "a--", "a.ab-", "$a.ab-"):
            line = unit * (32000 // len(unit))
            start = time.process_time()
            extract_words(line)
            self.assertLess(time.process_time() - start, 0.5, unit)

    def test_contraction_masks_only_the_suffix(self):
        # T5：缩写只掩后缀，词干照常抽取；弯引号与直引号一致
        self.assertEqual(norms("heuristic's value"), ["heuristic", "value"])
        self.assertEqual(norms("heuristic\u2019s value"), ["heuristic", "value"])
        self.assertEqual(norms("they've she'd shouldn't"), ["they", "she", "should"])

    def test_negation_does_not_leave_fragments(self):
        # don't / don’t 不能产出 don；isn't 只剩 is（短于 3 被丢弃）
        for s in ("don't", "don\u2019t", "isn't", "can\u2019t"):
            with self.subTest(s=s):
                self.assertEqual(norms(s), [])

    def test_name_with_apostrophe_stays_one_word(self):
        words = extract_words("ask O\u2019Reilly's editor")
        self.assertEqual([w.norm for w in words], ["ask", "o'reilly", "editor"])
        # Word.text 保留原文（弯引号不被改写），偏移仍指向原文
        self.assertEqual(words[1].text, "O\u2019Reilly")


    # #47: 斜杠并列的普通英文词（word/word）不是相对路径，两边的词都要能被标注。
    def test_slash_juxtaposition_prose_words_are_kept(self):
        # min_len=3 会丢掉 is/or/A/B 这类短词；关键是斜杠两侧的长词不再被掩。
        self.assertEqual(norms("The design is idempotent/stateless and ubiquitous."),
                         ["the", "design", "idempotent", "stateless", "and", "ubiquitous"])
        self.assertEqual(norms("Use synchronous/asynchronous calls; and/or retries."),
                         ["use", "synchronous", "asynchronous", "calls", "and", "retries"])
        self.assertEqual(norms("client/server and read/write, A/B testing"),
                         ["client", "server", "and", "read", "write", "testing"])
        # A sentence-final period is the commonest case and must not be read as a dotted path extension (#48 review).
        self.assertEqual(norms("The design is idempotent/stateless."),
                         ["the", "design", "idempotent", "stateless"])
        self.assertEqual(norms("Prefer synchronous/asynchronous."),
                         ["prefer", "synchronous", "asynchronous"])

    # #47: 带代码形态（扩展名、数字、下划线/点、多段斜杠）的路径仍整段跳过。
    def test_relative_path_still_masked_when_it_looks_like_code(self):
        for s in ("src/foo.ts", "a/b/c", "v2/api", "./x",
                  "a/docker-compose.override.yml", "$report-latency/ephemeral",
                  "'src/latency.rs'", "pool.sks-keyservers.net"):
            self.assertEqual(norms(f"see {s} done"), ["see", "done"], s)

    # #47: 两段纯字母单斜杠的 src/server 按 issue 约定拆开查词（这些词在基础/devwords 里不会出注脚），
    # 但不再被静默整段掩掉。
    def test_plain_two_segment_letter_path_is_split(self):
        self.assertEqual(norms("see src/server done"), ["see", "src", "server", "done"])

    # #48 review: letters-only npm scoped packages must stay masked as one code token.
    def test_npm_scoped_package_is_masked(self):
        for s in ("@angular/animations", "@emotion/styled", "@prisma/client",
                  "@types/node", "@radix-ui/react-dialog"):
            self.assertEqual(norms(f"add {s} now"), ["add", "now"], s)
        # An e-mail must not be swallowed by the scope rule: both words stay prose here. The TS
        # hook skips the @-glued `host` (as for @mentions on main) and glosses only `contact`.
        self.assertEqual(norms("mail user@host/contact now"),
                         ["mail", "user", "host", "contact", "now"])

    # #47: 只由 a–f 组成、长度 >=7 的真实单词不是 commit hash；含数字的十六进制 hash 仍跳过。
    def test_pure_letter_hash_shaped_words_are_kept(self):
        self.assertEqual(norms("The page was defaced and effaced; the request acceded."),
                         ["the", "page", "was", "defaced", "and", "effaced", "the", "request", "acceded"])

    def test_commit_hashes_with_digits_still_masked(self):
        for s in ("deadbe1", "abcdef0", "1a2b3c4d", "01234567"):
            self.assertNotIn(s, norms(s))
        # 纯字母的 7 位 hex 形态按普通词处理（真实全字母 hash 概率约 0.1%，与 mod 入口一致）
        self.assertIn("deadbeef", norms("the word deadbeef appears"))


if __name__ == "__main__":
    unittest.main()
