"""code mode 文本处理：去 ANSI 转义、跳过代码噪音、拆标识符。"""

import re
from dataclasses import dataclass

# CSI（颜色、光标）、OSC（标题、超链接、shell integration 标记）、DCS/APC/PM/SOS 字符串（ESC P…、ESC _… 等），
# 以及其他 ESC 序列：带中间字节的（ESC ( B）和两字节的（ESC c、ESC 7、ESC = 等）
ANSI_RE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b[PX^_][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b[ -/]*[0-~]"
    r"|[\x0e\x0f]"
)

# 整段跳过、不参与查词的片段。
# URL、邮箱、相对路径、文件名的开头字符类能吞下很长一段，所以用负向后顾把起点限制在 token 左边界：
# 否则长 token（base64、压缩成一行的输出）里每个字符都会重新扫到末尾再回溯，耗时随长度平方增长。
SKIP_RE = re.compile(
    r"""
      (?<![a-zA-Z0-9+.-])[0-9+.-]*           # URL：scheme 前紧贴的符号和数字一并跳过（diff 里的 +https://）
          [a-zA-Z][a-zA-Z0-9+.-]*://\S+
    | (?<![\w.+-])[\w.+-]+@[\w-]+\.[\w.-]+(?:[:/][\w.@~/-]*)?  # 邮箱；紧跟的 :owner/repo、/path 一并跳过（#48 review）
    | (?<![\w.-])(?:~|\.{1,2})?/[\w.@~/-]*              # 路径 /a/b ./x ~/y；左边界排除 word/word 里的内部斜杠（#47）
    | (?<![\w.-])@[\w.-]+(?:/[\w.@-]+)+     # npm scope @angular/animations（纯字母 scope 也要整体掩）
    | (?<![\w.-])(?=[\w.-]*(?:/[\w.@-]*){2,}|[\w.-]*[._\d-]|[\w.-]*/[\w-]*(?:[@\d_]|\.\w))[\w.-]+(?:/[\w.@-]+)+  # 相对路径 src/foo.ts；纯字母单斜杠的 word/word 是正文并列（#47）；句末句号不算扩展名（#48 review）
    | (?<![\w-])(?!--?[a-zA-Z])-*            # 文件名 / 域名 foo.py；开头像 flag 的（-o.txt）留给下一条
          \b(?:[\w-]+\.(?:[a-z]{1,4})\b)+    # 后面紧跟的段接着跳过：pool.sks-keyservers.net
    | (?<![\w-])--?[a-zA-Z][\w-]*            # 命令行 flag
    | \b0x[0-9a-fA-F]+\b                     # 十六进制
    | \b(?=[a-f]*\d)[0-9a-f]{7,}\b           # commit hash 等：至少含一位数字，纯 a–f 单词（defaced）不掩（#47）
    | \bv?\d+(?:\.\d+)+\S*                   # 版本号
    | \$\{?\w+\}?                            # 变量 $HOME ${FOO}
          (?:(?<=\w)(?: [\w.+-]+@[\w-]+\.[\w.-]+    # 变量名后面紧跟的邮箱、路径、文件名不在左边界上，
                      | /[\w.@~/-]*                 # 在这里接着跳过：$HOME/latency  $dir-old/x  $name-v2.txt
                      | [\w.-]+(?:/[\w.@-]+)+
                      | (?:[\w-]+\.(?:[a-z]{1,4})\b)+ ))?
    | `[^`]*`                                # 行内代码
    | (?<!\w)'(?![A-Za-z]+(?:-[A-Za-z]+)*')[^'\s]{1,40}'  # 单引号包住的数据 'utf-8' 'a1b2c3d' 'user_id'；纯字母/连字符术语 'fire-and-forget' 交给词库
    | (?<=\w)(?:n't|'(?:t|s|ll|re|ve|d|m))\b # 缩写只掩后缀：heuristic's → heuristic，don't → do
    """,
    re.VERBOSE,
)

# 中日韩文字、全角标点，以及中文里常用的 — … “ ”。它们和英文之间通常不留空格，但 \S 会吞掉它们，
# \w 和 \b 又把汉字当成单词字符，所以掩码前先等长换成空格，让 SKIP_RE 的每条规则都在这里断开。
# group(1) 是例外，原样保留：汉字本来就属于这段噪音，或者换掉后反而会误判。
_CJK = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff"
CJK_RE = re.compile(
    rf"""
      ( (?<!\w)'[^'\s]{{1,40}}'                    # 单引号数据 '缓存latency'
      | /[{_CJK}]+(?=[/._-]\w)                    # 路径段 docs/设计/latency.md
      | (?<![{_CJK}])[{_CJK}]+                    # 文件名 latency报告.md  latency报告-v2.md
          (?=(?:-[A-Za-z0-9_-]{{1,64}})?\.[a-z]{{1,4}}\b)
      | [{_CJK}](?=-[A-Za-z]) )                   # 构词连字符 非-ephemeral，不是 flag
    | [{_CJK}]'                                   # 汉字后的开引号一并换掉，保持'ephemeral'状态 不算数据
    | [\u2014\u2026\u201c\u201d\u3000-\u303f\uff00-\uffef{_CJK}]
    """,
    re.VERBOSE,
)

TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_'-]*")
# 拆 camelCase / PascalCase / HTTPServer
CAMEL_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+")


@dataclass
class Word:
    text: str      # 原文中的片段（用于定位高亮）
    norm: str      # 小写，用于查词
    start: int     # 在去 ANSI 后文本中的偏移
    end: int


def strip_ansi(s: str) -> str:
    return ANSI_RE.sub("", s)


def _mask(text: str) -> str:
    text = CJK_RE.sub(lambda m: m.group(1) or " " * len(m.group()), text)
    return SKIP_RE.sub(lambda m: " " * len(m.group()), text)


def extract_words(text: str, min_len: int = 3) -> list[Word]:
    """从一行（已去 ANSI）文本里取出待查的英文词，含拆分后的标识符子词。"""
    # 弯引号 ’ 归一为 '（等长替换，偏移不变），让 don’t、heuristic’s 与直引号走同一套规则；
    # 左弯引号 ‘ 不归一，否则 ‘ephemeral状态’ 这类弯引号内容会被当成单引号数据整段掩掉
    masked = _mask(text.replace("\u2019", "'"))
    out: list[Word] = []
    for m in TOKEN_RE.finditer(masked):
        tok = m.group().strip("'-")
        if not tok:
            continue
        base = m.start() + m.group().index(tok)
        is_ident = "_" in tok or "-" in tok or bool(re.search(r"[a-z][A-Z]|[A-Z]{2}[a-z]", tok)) or any(c.isdigit() for c in tok)
        if not is_ident:
            # 全大写短词基本是缩写（HTTP、EOF、TODO），跳过
            if tok.isupper() and len(tok) <= 5:
                continue
            if len(tok) >= min_len:
                out.append(Word(text[base:base + len(tok)], tok.lower(), base, base + len(tok)))
            continue
        for pm in re.finditer(r"[A-Za-z]+", tok):
            for sub in CAMEL_RE.finditer(pm.group()):
                s = sub.group()
                if len(s) < min_len or (s.isupper() and len(s) <= 5):
                    continue
                st = base + pm.start() + sub.start()
                out.append(Word(text[st:st + len(s)], s.lower(), st, st + len(s)))
    return out
