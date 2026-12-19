import time
import unittest

from termwise.textproc import extract_words, strip_ansi


def norms(s):
    return [w.norm for w in extract_words(s)]


class TextprocTest(unittest.TestCase):
    def test_strip_ansi(self):
        self.assertEqual(strip_ansi("\x1b[31merror\x1b[0m \x1b]8;;http://x\x07link\x1b]8;;\x07"), "error link")

    def test_skip_code_noise(self):
        s = "see https://example.com/ephemeral src/latency.rs --verbose 0xdeadbeef 1a2b3c4d v1.2.3 `mitigate` 'utf-8' isn't"
        self.assertEqual(norms(s), ["see"])

    def test_single_quoted_plain_words_are_kept(self):
        expected = ["idempotent", "and", "ephemeral"]
        self.assertEqual(norms("It is 'idempotent' and 'ephemeral'."), expected)
        self.assertEqual(norms("It is ‘idempotent’ and ‘ephemeral’."), expected)
        self.assertEqual(norms("call it 'fire-and-forget' style"),
                         ["call", "fire", "and", "forget", "style"])
        self.assertEqual(norms("Choose 'idempotent' or don't choose 'ephemeral'."),
                         ["choose", "idempotent", "choose", "ephemeral"])
        self.assertEqual(norms("Compare 'idempotent' with heuristic's 'ephemeral'."),
                         ["compare", "idempotent", "with", "heuristic", "ephemeral"])
        expected_with_possessive = ["use", "idempotent", "for", "users", "data"]
        self.assertEqual(norms("Use 'idempotent' for users' data."), expected_with_possessive)
        self.assertEqual(norms("Use ‘idempotent’ for users’ data."), expected_with_possessive)
        expected_s_word = ["use", "class", "for", "users", "data"]
        self.assertEqual(norms("Use 'class' for users' data."), expected_s_word)
        self.assertEqual(norms("Use ‘class’ for users’ data."), expected_s_word)
        self.assertEqual(norms("Use 'status' for users' data."),
                         ["use", "status", "for", "users", "data"])

    def test_single_quoted_data_and_multi_word_strings_stay_masked(self):
        self.assertEqual(norms("KeyError: 'user_id' raised"), ["key", "error", "raised"])
        self.assertEqual(norms("encoding='utf-8' ephemeral"), ["encoding", "ephemeral"])
        self.assertEqual(norms("commit 'a1b2c3d' ephemeral"), ["commit", "ephemeral"])
        self.assertEqual(
            norms("keep 'eventual consistency' and 'some multi word code' here"),
            ["keep", "and", "here"],
        )
        self.assertEqual(norms("keep ‘eventual consistency’ here"), ["keep", "here"])
        self.assertEqual(norms("keep 'user's data' here"), ["keep", "here"])
        self.assertEqual(norms("keep 'don't panic' here"), ["keep", "here"])
        self.assertEqual(norms("keep ‘user’s data’ here"), ["keep", "here"])
        self.assertEqual(norms("keep ‘don’t panic’ here"), ["keep", "here"])
        self.assertEqual(norms("keep 'src/latency.rs' here"), ["keep", "here"])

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


if __name__ == "__main__":
    unittest.main()
