"""tw —— Relingo code mode：在终端 / Agent 回复里标出生词并给释义。

  cmd | tw                  逐行透传，有生词的行下方加一行释义
  tw --list < file          只输出去重后的生词表
  tw screen [--scrollback]  读当前 Ghostty 终端的屏幕 / scrollback 并列出生词
  tw clip                   对剪贴板内容列出生词
  tw lookup WORD...         查词
  tw agent [--name N]       给 Agent 回复用：去掉代码块后列生词，并记入历史
  tw history [-f]           查看 / 跟随 Agent 回复的生词历史（适合放在分屏里）
  tw codex-hook             Codex Stop hook 入口
  tw auth login [--apple|--email A]  浏览器授权登录 Relingo（token 存 macOS 钥匙串）
  tw config init|show|path  配置文件 ~/.config/termwise/config.toml
  tw cache clear            清空 Relingo 结果缓存
  tw known|star|forget W..  个人词库（本地，登录后同步到 Relingo 账号）
  tw import-relingo F.csv   导入 Relingo 导出的 CSV
  tw build-db ecdict.csv    构建本地词库
"""

import argparse
import contextlib
import json
import os
import re
import select
import subprocess
import sys
import time

from . import annotate as A
from . import config as C
from .lexicon import EcdictLexicon, build_db
from .store import UserStore, data_dir, db_path
from .textproc import strip_ansi

COMMANDS = {"annotate", "screen", "clip", "lookup", "agent", "history", "codex-hook", "auth",
            "config", "cache", "known", "star", "forget", "import-relingo", "build-db"}

FENCE_OPEN_RE = re.compile(r"^([ \t]*)(`{3,}|~{3,})(.*)$")
FENCE_CLOSE_RE = re.compile(r"^([ \t]*)(`{3,}|~{3,})[ \t]*$")


def _add_view_opts(p: argparse.ArgumentParser):
    p.add_argument("-l", "--level", default=None,
                   help="难度 basic|intermediate|advanced|expert（默认取配置，缺省 intermediate）；"
                        "本地模式下也可写词频排名阈值")
    p.add_argument("-s", "--source", choices=["relingo", "local"], default=None,
                   help="词库来源（默认取配置，缺省 relingo）")
    p.add_argument("-a", "--all", action="store_true", help="同一个词每次出现都注释（默认只注释首次）")
    p.add_argument("-p", "--phonetic", action="store_true", help="显示音标")
    p.add_argument("--color", choices=["auto", "always", "never"], default="auto")


def _color(args) -> bool:
    if args.color == "auto":
        return sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    return args.color == "always"


def _local_lexicon():
    return EcdictLexicon(db_path()) if os.path.exists(db_path()) else None


def _lexicon(cfg: dict, source: str, level: str):
    # -s 有 choices 校验，TW_SOURCE / config.toml 也要同样拒绝非法值，
    # 否则拼写错误会被静默当成 local，绕过 Relingo 判定
    if source not in ("relingo", "local"):
        raise ValueError(f"无效的来源 {source!r}，可选 relingo|local")
    local = _local_lexicon()
    if source == "relingo":
        from .relingo import RelingoLexicon, get_token
        if level not in C.RELINGO_LEVELS:
            raise ValueError(f"Relingo 模式下难度只能是 {'|'.join(C.RELINGO_LEVELS)}")
        return RelingoLexicon(cfg["relingo"], C.RELINGO_LEVELS[level], data_dir(), local, get_token())
    if not local:
        raise FileNotFoundError(f"找不到词库 {db_path()}，先运行 scripts/fetch-ecdict.sh 构建")
    return local


def _annotator(args) -> A.Annotator:
    cfg = C.load()
    source = getattr(args, "source", None) or os.environ.get("TW_SOURCE") or cfg["source"]
    level = getattr(args, "level", None) or os.environ.get("TW_LEVEL") or cfg["level"]
    lex = _lexicon(cfg, source, level)
    return A.Annotator(lex, UserStore(devwords=cfg["devwords"]), A.parse_level(level),
                       once=not getattr(args, "all", False))


def _print_list(hits: list[A.Hit], color: bool, phonetic: bool):
    if not hits:
        print("（没有生词）")
        return
    width = max(A.display_width(h.entry.word) for h in hits)
    for h in hits:
        e = h.entry
        star = "★" if h.starred else " "
        head = e.word.ljust(width)
        ph = f"/{e.phonetic}/ " if phonetic and e.phonetic else ""
        if color:
            print(f"{star}{A.CYAN}{head}{A.RESET}  {A.DIM}{ph}{A.RESET}{e.translation}")
        else:
            print(f"{star}{head}  {ph}{e.translation}")


def _fence_line(line: str, fence: tuple[str, int] | None) -> tuple[bool, tuple[str, int] | None]:
    """Return whether this line belongs to a fence and the fence state after it."""
    line = line.rstrip("\r")
    if fence is None:
        m = FENCE_OPEN_RE.match(line)
        if m is None:
            return False, None
        indent, mark, rest = m.groups()
        if mark[0] == "`" and "`" in rest:
            return False, None
        return True, (mark, len(indent.expandtabs(4)))
    mark, open_indent = fence
    m = FENCE_CLOSE_RE.match(line)
    if m:
        indent, close = m.groups()
        # List-contained fences may be indented. A deeper run can be part of their code.
        if len(indent.expandtabs(4)) <= max(3, open_indent) and close[0] == mark[0] and len(close) >= len(mark):
            return True, None
    return True, fence


def _collect(ann: A.Annotator, text: str) -> list[A.Hit]:
    ann.once = True
    lines = []
    fence = None
    for raw in text.splitlines():
        plain = strip_ansi(raw)
        is_code, fence = _fence_line(plain, fence)
        lines.append(" " * len(plain) if is_code else plain)
    ann.prefetch(lines)
    return [h for l in lines for h in ann.hits(l)]


def _list_text(text: str, args):
    _print_list(_collect(_annotator(args), text), _color(args), args.phonetic)


class _Partial(str):
    """stdin 上还没等到换行的一段（提示符、\r 进度条）。先原样写出，行补齐时再抽词注释。"""


MAX_PENDING = 4096  # 未完成行用于抽词的前缀最多保留这么多字符


def _visible_start(text: str) -> int:
    """最后一个 \r 之后才是终端上留下的内容，之前的已被覆盖；返回它的起点。
    末尾的 \r 不算（可能是 \r\n 的一半，或 CRLF 行去掉 \n 后剩下的）。"""
    return text.rfind("\r", 0, len(text) - 1) + 1


def _pending_tail(text: str) -> str:
    """未完成行里留作抽词的部分：\r 之前的内容已被终端覆盖，丢掉（末尾的 \r 可能是 \r\n 的一半，保留）；
    过长时只留末尾，并从空白处截断，免得留下半个词。"""
    text = text[_visible_start(text):]
    if len(text) > MAX_PENDING:
        text = text[-MAX_PENDING:]
        cut = re.search(r"\s", text)
        text = text[cut.end():] if cut else ""
    return text


def _batches(stream, idle: float = 0.15, max_wait: float = 1.0, max_lines: int = 200):
    """把输入切成小批：攒到停顿 idle 秒、或最多 max_wait 秒 / max_lines 行就交出一批。
    这样 Relingo 模式下一批只发一次请求，同时 tail -f 之类的流仍然接近实时。
    stdin 上没有换行的一段（`[y/N] ` 提示、\r 进度条）在停顿时、或最多 max_wait 秒后
    作为 _Partial 交出，不会一直攒在缓冲里。"""
    if stream is not sys.stdin:
        batch = []
        for raw in iter(stream.readline, ""):
            batch.append(raw)
            if len(batch) >= max_lines:
                yield batch
                batch = []
        if batch:
            yield batch
        return
    fd, buf, batch, first, partial_at = stream.fileno(), b"", [], None, 0.0
    while True:
        if batch:
            timeout = max(0.0, min(idle, first + max_wait - time.time()))
        elif buf:  # 只剩未完成行：同样按停顿 / max_wait 交出
            timeout = max(0.0, min(idle, partial_at + max_wait - time.time()))
        else:
            timeout = None
        ready, _, _ = select.select([fd], [], [], timeout)
        partial_due = False
        if ready:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            had_partial = bool(buf)
            buf += chunk
            *lines, buf = buf.split(b"\n")
            if lines or not had_partial:
                partial_at = time.time()
            for l in lines:
                batch.append(l.decode("utf-8", "surrogateescape") + "\n")
            if batch and first is None:
                first = time.time()
            # 持续有数据但一直不换行（\r 进度条）：最多 max_wait 秒交出一次
            partial_due = bool(buf) and not batch and time.time() - partial_at >= max_wait
            if not partial_due and len(batch) < max_lines and (first is None or time.time() - first < max_wait):
                continue
        if buf and (not ready or partial_due):
            batch.append(_Partial(buf.decode("utf-8", "surrogateescape")))
            buf = b""
        if batch:
            yield batch
            batch, first = [], None
    if buf:
        batch.append(buf.decode("utf-8", "surrogateescape"))
    if batch:
        yield batch


def _read_all(files) -> str:
    """--list 把多个输入拼成一段文本。文件末尾没有换行时补一个，
    否则前一个文件的末词会和下一个文件的首词合并成一个不存在的词。"""
    parts = []
    for f in files:
        if f == "-":
            if hasattr(sys.stdin, "reconfigure"):
                sys.stdin.reconfigure(errors="surrogateescape")
            t = sys.stdin.read()
        else:
            with open(f, encoding="utf-8", errors="surrogateescape") as fp:
                t = fp.read()
        if t and not t.endswith("\n"):
            t += "\n"
        parts.append(t)
    return "".join(parts)


def cmd_annotate(args):
    ann = _annotator(args)
    color = _color(args)
    files = args.files or ["-"]
    if args.list:
        hits = []
        for f in files:
            hits.extend(_collect(ann, _read_all([f])))
        return _print_list(hits, color, args.phonetic)
    sys.stdout.reconfigure(line_buffering=True, errors="surrogateescape")
    dangling = False  # 上一次输出是否停在行中（原行末尾无换行且没有注脚）
    for f in files:
        fence = None  # 流式输入里仍打开的围栏，跨 batch 保留（#8）；文件之间是独立文档
        if dangling:  # 前一个文件末行无换行时补一个，免得和下一个文件首行粘连
            sys.stdout.write("\n")
            dangling = False
        with (contextlib.nullcontext(sys.stdin) if f == "-"
              else open(f, encoding="utf-8", errors="surrogateescape", newline="")) as stream:
            pending = None  # 已原样写出、还在等换行的行前缀（只用于抽词）
            for batch in _batches(stream):
                rows = []  # (原文, 要写出的部分, 用于抽词的纯文本或 None, body 中被覆盖的前缀长度或 None, 是否代码块)
                for raw in batch:
                    body = raw.rstrip("\n")
                    full = body if pending is None else pending + body
                    if isinstance(raw, _Partial):
                        rows.append((raw, body, None, None, False))
                        pending = _pending_tail(full)
                    else:  # 完成行只按终端上最后留下的一段（最后一个 \r 之后）抽词
                        cut = _visible_start(full)
                        plain = strip_ansi(full[cut:])
                        is_code, fence = _fence_line(plain, fence)
                        rows.append((raw, body, plain, cut if pending is None else None, is_code))
                        pending = None
                # 围栏行与块内行原样透传、不加注脚；预取也用等长空白，免得把代码里的词发给 Relingo。
                ann.prefetch([p if not is_code else " " * len(p)
                              for _, _, p, _, is_code in rows if p is not None])
                for raw, body, plain, cut, is_code in rows:  # cut：body 中被覆盖部分的长度；None 表示行首已写出过
                    if plain is None:  # 未完成行：原样立即写出，换行到了再注释
                        if not args.json:
                            sys.stdout.write(body)
                            sys.stdout.flush()
                            dangling = dangling or bool(body)
                        continue
                    hits = [] if is_code else ann.hits(plain)
                    if args.json:
                        for h in hits:
                            print(A.hit_json(h))
                        continue
                    # 有注脚时注脚行总以换行结尾；只有原样透传的行才保留"原行无换行就不补"
                    end = "\n" if hits or raw.endswith("\n") else ""
                    if cut is None:  # 行首已经写出过：只补剩下的部分，注脚照常
                        out = body + ("\n" + A.render_notes(hits, color, args.phonetic) if hits else "")
                    else:  # 被覆盖的前缀原样写出，下划线只加在最后一段上
                        out = body[:cut] + A.render_line(body[cut:], hits, color, args.phonetic)
                    sys.stdout.write(out + end)
                    dangling = not end and bool(out or (cut is None and dangling))
            if pending is not None:  # 流结束时最后一行没有换行：按整行补注脚
                plain = strip_ansi(pending)
                is_code, fence = _fence_line(plain, fence)
                hits = [] if is_code else ann.hits(plain)
                if args.json:
                    for h in hits:
                        print(A.hit_json(h))
                elif hits:
                    sys.stdout.write("\n" + A.render_notes(hits, color, args.phonetic) + "\n")
                    dangling = False


def cmd_screen(args):
    from .ghostty import capture
    target = "scrollback" if args.scrollback else "selection" if args.selection else "screen"
    _list_text(capture(target), args)


def cmd_clip(args):
    _list_text(subprocess.run(["pbpaste"], capture_output=True, text=True).stdout, args)


def cmd_lookup(args):
    local = _local_lexicon()
    ann = _annotator(args)
    store = ann.store
    for w in args.words:
        n = w.lower()
        e = local.lookup([n]).get(n) if local else None
        is_remote = not isinstance(ann.lex, EcdictLexicon)
        remote = ann.lex.lookup([n]).get(n) if is_remote else None
        negative = bool(getattr(ann.lex, "was_negative", lambda _: False)(n)) if is_remote else False
        unknown = bool(getattr(ann.lex, "was_unknown", lambda _: False)(n)) if is_remote else False
        if not e and not remote and not negative:
            if unknown:
                print(f"{w}  Relingo：状态未知（本次请求失败）")
            else:
                print(f"{w}: 未收录")
            continue
        base = remote or e
        if base is None:
            print(f"{w}  Relingo：不是生词（低于级别或已掌握）")
            continue
        state = "★生词本" if store.is_star(n, base.word) else "已掌握" if store.is_known(n, base.word) else ""
        if is_remote:
            if negative and remote is None:
                src = "Relingo：不是生词（低于级别或已掌握）"
            elif remote is None:
                src = "Relingo：状态未知（没有返回判定）"
            elif remote.source != "relingo":
                # 本地兜底来自请求失败（hard=None），术语补充来自 Relingo 的成功负判定（hard=True）。
                src = ("Relingo：状态未知（本次请求失败，已用本地词库）" if remote.hard is None
                       else "Relingo：未收录（本地术语补充）")
            elif remote.hard:
                src = f"Relingo：{'★' if remote.starred else ''}生词 {remote.translation}"
            else:
                src = "Relingo：不是生词（低于级别或已掌握）"
            print(f"{base.word} /{base.phonetic}/  {src} {state}".rstrip())
        if e:
            rank = e.rank or "未收录"
            print(f"  本地：{e.translation}  [词频 {rank}] {e.tags}".rstrip())


# ---------- Agent 集成（Claude Code mod / Codex hook 共用） ----------

def history_path() -> str:
    return os.path.join(data_dir(), "agent-words.jsonl")


def _append_history(rec: dict):
    line = json.dumps(rec, ensure_ascii=False).encode("utf-8") + b"\n"
    os.makedirs(data_dir(), exist_ok=True)
    with open(history_path(), "a+b") as f:
        # 手工编辑过的文件末行可能没有换行：先另起一行，免得这条记录和上一条接成一行、两条都读不出来
        if f.seek(0, os.SEEK_END):
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                line = b"\n" + line
        f.write(line)


def agent_words(text: str, agent: str, args) -> list[dict]:
    """去掉 fenced 代码块后取生词，并把结果追加到历史文件。"""
    hits = _collect(_annotator(args), text)
    words = [json.loads(A.hit_json(h)) for h in hits]
    if words:
        _append_history({"ts": time.time(), "agent": agent, "words": words})
    return words


def _one_line(words: list[dict], limit: int = 12) -> str:
    parts = [f"{'★' if w['starred'] else ''}{w['lemma']} {w['translation']}" for w in words[:limit]]
    more = f" …另有 {len(words) - limit} 个" if len(words) > limit else ""
    return "生词：" + " · ".join(parts) + more


def cmd_agent(args):
    words = agent_words(sys.stdin.read(), args.name, args)
    if args.format == "json":
        print(json.dumps({"words": words}, ensure_ascii=False))
    elif words:
        print(_one_line(words, limit=10_000))


def cmd_codex_hook(args):
    """Codex Stop hook：stdin 是 hook JSON，stdout 必须是 JSON 或空。任何错误都静默，不打断 Codex。"""
    try:
        payload = json.load(sys.stdin)
        text = payload.get("last_assistant_message") or ""
        words = agent_words(text, "codex", args) if text.strip() else []
        if words:
            print(json.dumps({"systemMessage": _one_line(words)}, ensure_ascii=False))
    except Exception as e:  # noqa: BLE001
        print(f"tw codex-hook: {e}", file=sys.stderr)


def _history_records(raw: bytes):
    """一行里的记录。正常是一条；末行没有换行的文件被旧版本追加过时，两条会接在同一行。"""
    text = raw.decode("utf-8").strip()
    decoder = json.JSONDecoder()
    while text:
        rec, end = decoder.raw_decode(text)
        if not isinstance(rec, dict):
            raise ValueError("不是一条记录")
        yield rec
        text = text[end:].lstrip()


def _whole_records(raw: bytes) -> bool:
    try:
        return bool(list(_history_records(raw)))
    except Exception:  # noqa: BLE001
        return False


class _HistoryTail:
    """增量读历史文件：每次 poll() 交出上次之后新增的记录行（原始字节，不含空行）。

    历史文件没有清理命令，用户只能手动 rm 或 `: >`，所以文件被删除、重建或清空后要从头读，
    不能拿旧偏移去读新文件。"""

    HEAD_BYTES = 64  # 第一条记录的时间戳在这段里：清空后新写的文件，开头不会和原来一样
    ATTEMPTS = 3     # 读的时候文件正被改写，就重读；一直在改写就留到下一轮

    def __init__(self, path: str):
        self.path = path
        self._forget()

    def _forget(self, file_id=None):
        self.file_id = file_id  # (st_dev, st_ino)
        self.pos = 0            # 已交出的字节数，之后的内容还没处理
        self.head = b""         # 文件开头的 min(pos, HEAD_BYTES) 个字节，来自交出去的内容本身

    @staticmethod
    def _still(f, size: int, head: bytes) -> bool:
        """文件至少还有 size 个字节，开头也还是 head。"""
        f.seek(0)
        return os.fstat(f.fileno()).st_size >= size and f.read(len(head)) == head

    def poll(self) -> list[bytes]:
        try:
            f = open(self.path, "rb", buffering=0)  # 不缓冲：下面每次核对看到的都是文件当前的内容
        except FileNotFoundError:
            self._forget()
            return []
        with f:
            st = os.fstat(f.fileno())
            file_id = (st.st_dev, st.st_ino)
            if file_id != self.file_id:
                self._forget(file_id)
            for _ in range(self.ATTEMPTS):
                # 被截断，或者原地清空后又长回 pos 以上（inode 和大小都看不出来，只有开头变了）：从头读
                if not self._still(f, self.pos, self.head):
                    self._forget(file_id)
                f.seek(self.pos)
                data = f.read()
                # 只处理到最后一个换行：写到一半的记录留到下一轮。
                # 末尾没有换行但本身是完整记录的（手工编辑过的文件）不用等。
                end = data.rfind(b"\n") + 1
                if data[end:].strip() and _whole_records(data[end:]):
                    end = len(data)
                # 核对完开头之后文件才被原地改写的话，data 是从新内容中间读出来的。
                # 读完再核对一遍：开头没变、也没变短，才交出去；否则丢掉重读。
                if self._still(f, self.pos + len(data), (self.head + data)[:self.HEAD_BYTES]):
                    self.head = (self.head + data[:end])[:self.HEAD_BYTES]
                    self.pos += end
                    return [l for l in data[:end].split(b"\n") if l.strip()]
                self._forget(file_id)
        return []


def _history_count(value: str) -> int:
    try:
        n = int(value)
    except ValueError:
        n = -1
    if n < 0:
        raise argparse.ArgumentTypeError(f"要非负整数，得到 {value!r}")
    return n


def _history_block(rec: dict, color: bool) -> str:
    t = time.strftime("%H:%M", time.localtime(rec["ts"]))
    head = f"── {t} {rec['agent']} ({len(rec['words'])})"
    out = [f"{A.DIM}{head}{A.RESET}" if color else head]
    for w in rec["words"]:
        star = "★" if w["starred"] else " "
        out.append(f"{star}{A.CYAN}{w['lemma']}{A.RESET}  {w['translation']}" if color
                   else f"{star}{w['lemma']}  {w['translation']}")
    return "\n".join(out)


def cmd_history(args):
    tail = _HistoryTail(history_path())
    color = _color(args)
    warned = False
    if hasattr(sys.stdout, "reconfigure"):
        # 终端编不出来的字符（比如记录里转义写成的半个代理对）显示成 \uXXXX，而不是输出到一半报错退出
        sys.stdout.reconfigure(errors="backslashreplace")

    def blocks(raw: bytes) -> list[str]:
        """一行里每条记录要显示的文本。不管记录坏成什么样都只是跳过：它不该让长期开着的 -f 退出。"""
        nonlocal warned
        out = []
        try:
            for rec in _history_records(raw):
                out.append(_history_block(rec, color))
        except Exception:  # noqa: BLE001
            if not warned:
                warned = True
                print("tw: 历史文件里有无法解析的记录，已跳过", file=sys.stderr)
        return out

    recent: list[str] = []  # 最新的在前
    for raw in reversed(tail.poll()):  # 从后往前凑够 n 条读得出来的记录
        if len(recent) >= args.n:
            break
        recent.extend(reversed(blocks(raw)))
    for block in reversed(recent[:args.n]):
        print(block)
    if not args.follow:
        return
    sys.stdout.reconfigure(line_buffering=True)
    while True:
        time.sleep(0.5)
        for raw in tail.poll():
            for block in blocks(raw):
                print(block)


# ---------- 账号 / 配置 / 缓存 ----------

def cmd_auth(args):
    from . import relingo as R
    if args.action == "logout":
        print("已删除 Relingo token" if R.delete_token() else "没有保存过 token")
        return
    cfg = C.load()
    lex = R.RelingoLexicon(cfg["relingo"], C.RELINGO_LEVELS["intermediate"], data_dir(), None, None)
    if args.action == "login":
        if args.paste:
            token = subprocess.run(["pbpaste"], capture_output=True, text=True).stdout.strip()
            subprocess.run(["pbcopy"], input="", text=True)  # 清掉剪贴板里的 token
            if not 16 <= len(token) <= 4096:
                raise RuntimeError("剪贴板里没有像 token 的内容")
        else:
            if args.email:
                account = R.passcode_login(cfg["relingo"], args.email, lex.db)
            else:
                account = R.oauth_login(cfg["relingo"], "apple" if args.apple else "google", lex.db,
                                        open_browser=not args.no_browser)
            token = account.get("token") or ""
            if not token:
                raise RuntimeError("登录成功但返回里没有 token 字段")
        where = R.save_token(token, insecure_storage=args.insecure_storage)
        print(f"已登录，token 存在{where}")
    token = R.get_token()
    if not token:
        print("未登录：按 Relingo 级别匿名判词，不含你的已掌握 / 生词本。运行 tw auth login 登录")
        return
    lex.client.token = token
    try:
        info = lex.user_info()
    except R.RelingoError as e:
        raise RuntimeError(f"token 校验失败：{e}" + ("（token 无效或过期，重新运行 tw auth login）" if e.auth else "")) from None
    email = str(info.get("email") or "")
    masked = re.sub(r"(^.).*(@.*$)", r"\1***\2", email) if email else "（无邮箱字段）"
    print(f"Relingo 账号：{masked}（token 存在{R.token_storage()}）")


def cmd_config(args):
    if args.action == "init":
        print(f"配置文件：{C.init()}")
    elif args.action == "path":
        print(C.config_path())
    else:
        print(json.dumps(C.load(), ensure_ascii=False, indent=2))


def cmd_cache(args):
    from .relingo import RelingoLexicon
    cfg = C.load()
    lex = RelingoLexicon(cfg["relingo"], "", data_dir(), None, None)
    print(f"已清空 {lex.clear_cache()} 条缓存，退避状态已重置")


def cmd_mark(args):
    from . import relingo as R
    words = [w.strip().lower() for w in args.words if w.strip()]
    UserStore().mark(words, args.cmd)
    token = R.get_token()
    if not token:
        print(f"{args.cmd}: {' '.join(words)}（本地词库；未登录 Relingo，没有同步）")
        return
    cfg = C.load()
    lex = R.RelingoLexicon(cfg["relingo"], "", data_dir(), None, None)
    lex.client.token = token
    try:
        lex.sync_mark(words, args.cmd)
    except R.RelingoError as e:
        print(f"{args.cmd}: {' '.join(words)}（本地词库；Relingo 同步失败：{e}）")
        sys.exit(3)
    print(f"{args.cmd}: {' '.join(words)}（本地词库，已同步 Relingo）")


def cmd_import(args):
    k, s = UserStore().import_relingo_csv(args.csv, default=args.rest)
    print(f"导入完成：已掌握 {k} 个，生词本 {s} 个")


def cmd_build(args):
    n = build_db(args.csv, db_path())
    print(f"词库已构建：{db_path()}（{n} 个词条）")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or (argv[0] not in COMMANDS and argv[0] not in ("-h", "--help")):
        argv.insert(0, "annotate")

    ap = argparse.ArgumentParser(prog="tw", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("annotate", help="标注 stdin / 文件（默认命令）")
    p.add_argument("files", nargs="*")
    p.add_argument("--list", action="store_true", help="只输出去重后的生词表")
    p.add_argument("--json", action="store_true", help="每个生词输出一行 JSON（给其他工具集成）")
    _add_view_opts(p)
    p.set_defaults(fn=cmd_annotate)

    p = sub.add_parser("screen", help="列出当前 Ghostty 终端屏幕上的生词")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--scrollback", action="store_true")
    g.add_argument("--selection", action="store_true")
    _add_view_opts(p)
    p.set_defaults(fn=cmd_screen)

    p = sub.add_parser("clip", help="列出剪贴板文本里的生词")
    _add_view_opts(p)
    p.set_defaults(fn=cmd_clip)

    p = sub.add_parser("lookup", help="查词")
    p.add_argument("words", nargs="+")
    _add_view_opts(p)
    p.set_defaults(fn=cmd_lookup)

    p = sub.add_parser("agent", help="列出 Agent 回复（stdin）里的生词并记入历史")
    p.add_argument("--name", default="agent", help="记录在历史里的 Agent 名")
    p.add_argument("--format", choices=["json", "text"], default="text")
    _add_view_opts(p)
    p.set_defaults(fn=cmd_agent)

    p = sub.add_parser("codex-hook", help="Codex Stop hook 入口（stdin 为 hook JSON）")
    _add_view_opts(p)
    p.set_defaults(fn=cmd_codex_hook)

    p = sub.add_parser("history", help="Agent 回复生词历史")
    p.add_argument("-f", "--follow", action="store_true", help="持续显示新记录")
    p.add_argument("-n", type=_history_count, default=5, help="先显示最近 n 条（默认 5，0 表示不显示）")
    p.add_argument("--color", choices=["auto", "always", "never"], default="auto")
    p.set_defaults(fn=cmd_history)

    p = sub.add_parser("auth", help="登录 Relingo（默认浏览器里用 Google 授权）")
    p.add_argument("action", choices=["login", "status", "logout"])
    g = p.add_mutually_exclusive_group()
    g.add_argument("--apple", action="store_true", help="用 Apple 账号授权")
    g.add_argument("--email", metavar="ADDR", help="用邮箱验证码登录")
    g.add_argument("--paste", action="store_true", help="从剪贴板读取从扩展复制出的 token")
    p.add_argument("--no-browser", action="store_true", help="只打印授权链接，不自动打开浏览器")
    p.add_argument("--insecure-storage", action="store_true",
                   help="钥匙串不可用时把 token 存到 ~/.config/termwise/credentials（权限 600）")
    p.set_defaults(fn=cmd_auth)

    p = sub.add_parser("config", help="配置文件")
    p.add_argument("action", choices=["init", "show", "path"])
    p.set_defaults(fn=cmd_config)

    p = sub.add_parser("cache", help="Relingo 结果缓存")
    p.add_argument("action", choices=["clear"])
    p.set_defaults(fn=cmd_cache)

    for name, h in (("known", "标记为已掌握"), ("star", "加入生词本（总是高亮）"), ("forget", "从个人词库移除")):
        p = sub.add_parser(name, help=h + "（本地词库，登录后同步到 Relingo 账号）")
        p.add_argument("words", nargs="+")
        p.set_defaults(fn=cmd_mark)

    p = sub.add_parser("import-relingo", help="导入 Relingo 导出的 CSV（word,translation,phonetic,mastered,sentences）")
    p.add_argument("csv")
    p.add_argument("--rest", choices=["star", "known", "ignore"], default="star",
                   help="未标 mastered 的词放哪：star 生词本（默认，适合导出的是生词本）/ known / ignore（级别词书用这个）")
    p.set_defaults(fn=cmd_import)

    p = sub.add_parser("build-db", help="由 ECDICT CSV 构建本地词库")
    p.add_argument("csv")
    p.set_defaults(fn=cmd_build)

    args = ap.parse_args(argv)
    try:
        args.fn(args)
    except (FileNotFoundError, RuntimeError, ValueError) as e:
        print(f"tw: {e}", file=sys.stderr)
        return 1
    except (BrokenPipeError, KeyboardInterrupt):
        return 0
    return 0
