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

    def test_noise_stops_at_adjacent_cjk_text(self):
        # #54：中文里 URL、版本号、路径等后面直接跟全角标点或汉字，不能把后文的生词一起掩掉
        for s in ("见 https://example.com/a，其中ephemeral状态会丢",
                  "（详见 https://example.com/a）这里ephemeral是关键",
                  "见 https://example.com/a——ephemeral状态会丢",
                  "升级到 v2.0.1后ephemeral卷会被回收",
                  "升级到 2.0.1，ephemeral 卷会被回收",
                  "改动在 src/foo.ts里ephemeral状态会丢",
                  "见 /etc/hosts里的ephemeral配置",
                  "用户user@example.com的ephemeral状态",
                  "把 $HOME下的ephemeral目录删掉"):
            self.assertEqual(norms(s), ["ephemeral"], s)

    def test_noise_starts_after_adjacent_cjk_text(self):
        # 反方向：噪音片段前面紧贴汉字时照样整段跳过
        for s in ("打开config.yaml后ephemeral卷会回收", "见README.md中ephemeral说明",
                  "使用--force参数会ephemeral", "提交abc1234之后ephemeral",
                  "升级到v2.0.1-rc.1后ephemeral", "见https://example.com/latency?x=1。ephemeral"):
            self.assertEqual(norms(s), ["ephemeral"], s)

    def test_cjk_boundary_keeps_urls_versions_and_offsets(self):
        for s in ("https://example.com/latency?mitigate=1#regression", "v2.0.1-latency.1", "2.0.1+latency",
                  "https://example.com/caf\u00e9-latency", "donn\u00e9es-latency.yaml",
                  # 路径段本身是汉字时，整条路径 / URL 仍是一段
                  "docs/设计/latency.md", "src/模块/文档/latency.md",
                  "https://example.com/wiki/缓存_latency", "https://例子.com/latency"):
            self.assertEqual(norms(f"see {s} done"), ["see", "done"], s)
        self.assertEqual(norms("see https://example.com/a, ephemeral"), ["see", "ephemeral"])
        # 汉字紧贴的单引号单词仍然抽取，与改动前一致
        self.assertEqual(norms("保持'ephemeral'状态"), ["ephemeral"])
        s = "见 https://example.com/a，其中Ephemeral状态"
        w, = extract_words(s)
        self.assertEqual((w.text, s[w.start:w.end]), ("Ephemeral", "Ephemeral"))

    def test_cjk_boundary_does_not_undo_what_main_got_right(self):
        # 汉字后的单个连字符是构词，不是 flag
        self.assertEqual(norms("非-ephemeral卷"), ["ephemeral"])
        # 文件名里混有汉字、单引号数据里混有汉字：整段仍是噪音
        for s in ("latency报告.md", "latency_报告.md", "latency报告-v2.md", "设计-latency.yaml",
                  "'缓存latency'", "'latency缓存'"):
            self.assertEqual(norms(f"see {s} done"), ["see", "done"], s)

    def test_noise_stops_before_cjk_text_with_a_quoted_word(self):
        for s in ("https://a.com的'ephemeral'", "v2.0.1的'ephemeral'状态", "见 src/foo.ts里的'ephemeral'"):
            self.assertEqual(norms(s), ["ephemeral"], s)

    def test_long_cjk_lines_stay_linear(self):
        for unit in ("设", "设.", "设-", "中a-", "设a.md", "'设", "/设", "缓存latency状态ephemeral", "https://a.com/缓存/x"):
            line = unit * (32000 // len(unit))
            start = time.process_time()
            extract_words(line)
            self.assertLess(time.process_time() - start, 0.5, unit)


if __name__ == "__main__":
    unittest.main()
