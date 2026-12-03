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
