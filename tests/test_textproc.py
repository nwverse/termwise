import time
import unittest

from termwise.textproc import extract_words, strip_ansi


def norms(s):
    return [w.norm for w in extract_words(s)]


class TextprocTest(unittest.TestCase):
    def test_strip_ansi(self):
        self.assertEqual(strip_ansi("\x1b[31merror\x1b[0m \x1b]8;;http://x\x07link\x1b]8;;\x07"), "error link")
        # tput sgr0 在 xterm 下输出 ESC ( B（带中间字节的序列），不能和后面的词粘在一起（#56）
        self.assertEqual(strip_ansi("\x1b[1mNote:\x1b(B\x1b[mlatency is ephemeral"), "Note:latency is ephemeral")
        self.assertEqual(strip_ansi("\x1b)0stale"), "stale")
        self.assertEqual(norms(strip_ansi("\x1b(Bstale lock")), ["stale", "lock"])
        # 其他常见 ESC 序列：ESC c（tput rs1）、APC（kitty 图片协议应答）、DCS、两字节 ESC 7/8/=/ >（tput sc/rc/smkx/rmkx）
        self.assertEqual(norms(strip_ansi("\x1bcstale lock")), ["stale", "lock"])
        self.assertEqual(norms(strip_ansi("\x1b_Gi=1;OK\x1b\\stale lock")), ["stale", "lock"])
        self.assertEqual(norms(strip_ansi("\x1bP1$r0m\x1b\\stale lock")), ["stale", "lock"])
        self.assertEqual(strip_ansi("\x1b7stale\x1b8 \x1b=lock\x1b>"), "stale lock")

    def test_charset_shifts_do_not_split_words(self):
        self.assertEqual(norms(strip_ansi("\x1b[1mcon\x1b[m\x0ftention")), ["contention"])
        self.assertEqual(strip_ansi("sta\x0ele\x0f\tlock"), "stale\tlock")

    def test_skip_code_noise(self):
        s = "see https://example.com/ephemeral src/latency.rs --verbose 0xdeadbeef 1a2b3c4d v1.2.3 `mitigate` 'utf-8' isn't"
        self.assertEqual(norms(s), ["see"])

    def test_single_quoted_plain_word_is_kept(self):
        # A single quoted plain word is emphasis, not data: it must still reach the lexicon (#49).
        self.assertEqual(norms("Keep the handler 'idempotent' across retries."),
                         ["keep", "the", "handler", "idempotent", "across", "retries"])
        self.assertEqual(norms("Keep the handler ‘idempotent’ across retries."),
                         ["keep", "the", "handler", "idempotent", "across", "retries"])
        # Quoted data shapes stay masked.
        self.assertEqual(norms("KeyError: 'user_id' raised"), ["key", "error", "raised"])
        # Hyphenated pure-letter terms are emphasis too, even though the mask's
        # old "contains a non-letter" lookahead treated '-' as data (#49 follow-up).
        self.assertEqual(norms("call it 'fire-and-forget' style"),
                         ["call", "fire", "and", "forget", "style"])
        self.assertEqual(norms("known as 'back-pressure' approach"),
                         ["known", "back", "pressure", "approach"])
        # Curly quotes with punctuation or CJK inside must not be masked as single-quoted data.
        self.assertEqual(norms("‘ephemeral状态’会丢"), ["ephemeral"])
        self.assertEqual(norms("这叫做：‘采用ephemeral存储’"), ["ephemeral"])
        self.assertEqual(norms("called ‘ephemeral,’ and ‘idempotent.’"),
                         ["called", "ephemeral", "and", "idempotent"])
        # 'utf-8' stays masked because 8 breaks the letter-segment shape.
        self.assertEqual(norms("encoding='utf-8' ephemeral"), ["encoding", "ephemeral"])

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

    # #48 review: paths glued to shell variables or e-mail hosts stay masked as one noise span, like main.
    def test_variable_and_email_glued_paths_are_masked(self):
        for s in ("$HOME/latency", "git@github.com:latency/mitigate", "me@example.com/latency"):
            self.assertEqual(norms(f"see {s} done"), ["see", "done"], s)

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
