"""Phase 8b 确定性突变注入器（纯 Python，不调用 LLM，不触发网络）。

设计原则
--------
1. **确定性**：同一份 RTL + 同一 seed，永远产出同一批突变体、同一顺序。
   语料排序键是 ``sha256("<seed>|<design>|<operator>|<line>|<fragment>")``，
   不依赖文件系统顺序、集合遍历顺序或时间。
2. **可审计**：每个突变体都记录 bug 行号、算子、被改写的原文片段、改写后片段；
   落盘时按整行替换，应用前逐字符校验原文，绝不"猜"位置。
3. **只改 RTL**：算子只作用于 ``examples/<design>/rtl/<top>.sv`` 的代码区
   （``//`` 之后是注释，不参与改写），测试 / 隐藏测试 / 补丁契约一律不动。

算子清单
--------
``op_replace``            运算符替换：``==``/``!=``、``&&``/``||``、``+``/``-``、
                          ``<<``/``>>``、一元归约 ``|x``→``&x``、逻辑非 ``!x``→``x``
``boundary_pm1``          带位宽字面量（``8'd1`` / ``8'hFF`` / ``4'b0001``）边界 ±1，按位宽回绕
``reset_value``           复位块 ``if (rst) begin ... end`` 内的字面量 +1
``cond_negate``           ``if (expr)`` → ``if (!(expr))``
``width_truncate``        值域截断：同宽标识符赋值 ``lhs <= rhs`` → ``lhs <= {1'b0, rhs[N-2:0]}``
``blocking_nonblocking``  ``always_ff`` 内 ``x <= y`` → ``x = y``，块头降级为 ``always``
``sensitivity_omit``      ``always_comb`` → ``always @(<单个读信号>)``（取首/末两个读信号各一版）

用法
----
    python -m bench.mutants.mutate --list                    # 打印各设计候选数量
    python -m bench.mutants.mutate --design counter --json   # 输出 counter 的全部候选
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_SEED = 20261112

OPERATORS: tuple[str, ...] = (
    "op_replace",
    "boundary_pm1",
    "reset_value",
    "cond_negate",
    "width_truncate",
    "blocking_nonblocking",
    "sensitivity_omit",
)

# 同一处（同一行同一片段）只保留一个算子产生的突变：优先级高的先占位。
OPERATOR_PRIORITY: dict[str, int] = {
    "reset_value": 0,
    "boundary_pm1": 1,
    "op_replace": 2,
    "cond_negate": 3,
    "width_truncate": 4,
    "blocking_nonblocking": 5,
    "sensitivity_omit": 6,
}


class MutateError(RuntimeError):
    """源码与突变体契约不一致（行内容漂移、片段找不到等）。"""


@dataclass(frozen=True)
class DesignSpec:
    """一个被测设计的构建契约（与 examples/<design>/Makefile 保持一致）。"""

    name: str
    rtl: str
    top: str
    visible_module: str
    hidden_module: str
    visible_tests: int
    hidden_tests: int

    @property
    def rtl_path(self) -> Path:
        return REPO_ROOT / self.rtl

    @property
    def example_dir(self) -> Path:
        return self.rtl_path.parents[1]


DESIGNS: dict[str, DesignSpec] = {
    spec.name: spec
    for spec in (
        DesignSpec(
            name="counter",
            rtl="examples/counter/rtl/counter.sv",
            top="counter",
            visible_module="counter_test",
            hidden_module="counter_hidden_test",
            visible_tests=7,
            hidden_tests=5,
        ),
        DesignSpec(
            name="traffic_fsm",
            rtl="examples/traffic_fsm/rtl/traffic_fsm.sv",
            top="traffic_fsm",
            visible_module="traffic_fsm_test",
            hidden_module="traffic_fsm_hidden_test",
            visible_tests=7,
            hidden_tests=4,
        ),
        DesignSpec(
            name="rr_arbiter",
            rtl="examples/rr_arbiter/rtl/rr_arbiter.sv",
            top="rr_arbiter",
            visible_module="rr_arbiter_test",
            hidden_module="rr_arbiter_hidden_test",
            visible_tests=7,
            hidden_tests=4,
        ),
        DesignSpec(
            name="shiftreg",
            rtl="examples/shiftreg/rtl/shiftreg.sv",
            top="shiftreg",
            visible_module="shiftreg_test",
            hidden_module="shiftreg_hidden_test",
            visible_tests=6,
            hidden_tests=4,
        ),
        DesignSpec(
            name="handshake_pipe",
            rtl="examples/handshake_pipe/rtl/handshake_pipe.sv",
            top="handshake_pipe",
            visible_module="handshake_pipe_test",
            hidden_module="handshake_pipe_hidden_test",
            visible_tests=7,
            hidden_tests=4,
        ),
    )
}


@dataclass(frozen=True)
class Edit:
    """一处整行替换：line 是 1 基行号，old_line/new_line 是整行文本。"""

    line: int
    old_line: str
    new_line: str
    fragment_old: str
    fragment_new: str


@dataclass(frozen=True)
class Candidate:
    """一个突变体（可能包含多处 edit，如 blocking_nonblocking 的块头 + 赋值行）。"""

    design: str
    operator: str
    line: int
    edits: tuple[Edit, ...]
    mutant_id: str
    order_key: str

    def as_dict(self) -> dict[str, object]:
        return {
            "mutant_id": self.mutant_id,
            "design": self.design,
            "operator": self.operator,
            "bug_line": self.line,
            "edits": [
                {
                    "line": edit.line,
                    "fragment_old": edit.fragment_old,
                    "fragment_new": edit.fragment_new,
                    "old_line": edit.old_line,
                    "new_line": edit.new_line,
                }
                for edit in self.edits
            ],
        }


# ---------------------------------------------------------------------------
# 源码扫描工具
# ---------------------------------------------------------------------------

_LITERAL_RE = re.compile(
    r"(?P<width>\d+)'(?P<base>[sS]?[dDhHbBoO])(?P<digits>[0-9a-fA-F_]+)"
)
_IDENT_RE = re.compile(r"[A-Za-z_]\w*")
_LHS_RE = re.compile(r"^\s*([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s*(?:=|<)")
_BEGIN_END_RE = re.compile(r"\b(begin|end)\b")
_DECL_RANGE_RE = re.compile(
    r"^\s*(?:input|output|inout|logic|reg|wire)\b[^;]*?\[(?P<msb>\d+):0\]\s*"
    r"(?P<names>[^;,]+?)\s*[,;]"
)
_IDENT_ASSIGN_RE = re.compile(
    r"^\s*(?P<lhs>[A-Za-z_]\w*)(?P<op>\s*(?:<=|=))\s*(?P<rhs>[A-Za-z_]\w*)\s*;"
)
_IF_RE = re.compile(
    r"^(?P<indent>\s*)(?P<head>(?:end\s+)?(?:else\s+)?if\s*)"
    r"\((?P<expr>.+)\)(?P<tail>\s*(?:begin)?\s*)$"
)

KEYWORDS = frozenset(
    (
        "always",
        "always_comb",
        "always_ff",
        "and",
        "assign",
        "begin",
        "case",
        "default",
        "else",
        "end",
        "endcase",
        "endmodule",
        "if",
        "input",
        "localparam",
        "logic",
        "module",
        "negedge",
        "not",
        "or",
        "output",
        "posedge",
        "reg",
        "wire",
    )
)

# 运算符替换表：按"最长匹配优先"排列，避免 `==` 被 `=` 抢先匹配。
OP_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("<<", ">>"),
    (">>", "<<"),
    ("==", "!="),
    ("!=", "=="),
    ("&&", "||"),
    ("||", "&&"),
    ("+", "-"),
)


def _split_comment(line: str) -> tuple[str, str]:
    """把一行拆成 (代码, 注释)，注释里出现的写法不参与突变。"""
    marker = line.find("//")
    if marker < 0:
        return line, ""
    return line[:marker], line[marker:]


def _is_commented_out(code: str) -> bool:
    return not code.strip()


def _scan_blocks(lines: list[str]) -> list[tuple[str, int, int]]:
    """找出 ``always_comb`` / ``always_ff`` 块，返回 (kind, start, end)（0 基闭区间）。"""
    blocks: list[tuple[str, int, int]] = []
    index = 0
    while index < len(lines):
        code, _ = _split_comment(lines[index])
        stripped = code.strip()
        if stripped.startswith("always_comb"):
            kind = "comb"
        elif stripped.startswith("always_ff"):
            kind = "ff"
        else:
            index += 1
            continue

        depth = 0
        end = index
        for cursor in range(index, len(lines)):
            code_c, _ = _split_comment(lines[cursor])
            tokens = _BEGIN_END_RE.findall(code_c)
            for token in tokens:
                depth += 1 if token == "begin" else -1
            if cursor == index and not tokens:
                end = index
                break
            if depth <= 0 and cursor > index:
                end = cursor
                break
        blocks.append((kind, index, end))
        index = end + 1
    return blocks


def _reset_block_ranges(lines: list[str]) -> list[tuple[int, int]]:
    """找出 ``if (rst) begin ... end`` 覆盖的行区间（0 基闭区间）。"""
    ranges: list[tuple[int, int]] = []
    for index, line in enumerate(lines):
        code, _ = _split_comment(line)
        if not re.search(r"\bif\s*\(\s*rst\s*\)", code):
            continue
        if "begin" not in code:
            ranges.append((index, index))
            continue
        depth = 0
        for cursor in range(index, len(lines)):
            code_c, _ = _split_comment(lines[cursor])
            for token in _BEGIN_END_RE.findall(code_c):
                depth += 1 if token == "begin" else -1
            if depth <= 0 and cursor > index:
                ranges.append((index, cursor))
                break
    return ranges


def _literal_value(match: re.Match[str]) -> tuple[int, str, int] | None:
    """解析带位宽字面量，返回 (数值, 进制字母小写, 位宽)；含 x/z/_ 则放弃。"""
    digits = match.group("digits")
    if any(ch in digits for ch in "_xXzZ"):
        return None
    base = match.group("base").lower().lstrip("s")
    width = int(match.group("width"))
    try:
        value = int(digits, {"d": 10, "h": 16, "b": 2, "o": 8}[base])
    except ValueError:
        return None
    if value >= (1 << width):
        return None
    return value, base, width


def _format_literal(value: int, base: str, width: int) -> str:
    if base == "d":
        body = str(value)
    elif base == "h":
        body = f"{value:0{(width + 3) // 4}x}"
    elif base == "b":
        body = f"{value:0{width}b}"
    else:
        body = f"{value:0{(width + 2) // 3}o}"
    return f"{width}'{base}{body}"


def _block_read_signals(lines: list[str], start: int, end: int) -> list[str]:
    """收集组合块读取的信号（按首次出现顺序，排除块内被赋值的左值与关键字）。"""
    targets: set[str] = set()
    ordered: list[str] = []
    seen: set[str] = set()
    for cursor in range(start + 1, end + 1):
        code, _ = _split_comment(lines[cursor])
        if not code.strip():
            continue
        lhs = _LHS_RE.match(code)
        if lhs:
            targets.add(lhs.group(1))
        cleaned = _LITERAL_RE.sub(" ", code)
        cleaned = re.sub(r"\b\d+\b", " ", cleaned)
        for ident in _IDENT_RE.findall(cleaned):
            if ident in KEYWORDS or ident in seen:
                continue
            seen.add(ident)
            ordered.append(ident)
    return [name for name in ordered if name not in targets]


# ---------------------------------------------------------------------------
# 各算子：把源码变成"候选突变"列表
# ---------------------------------------------------------------------------


def _raw_candidate(
    operator: str, line_no: int, old_line: str, new_line: str, frag_old: str, frag_new: str
) -> tuple[str, tuple[Edit, ...], int, str]:
    edit = Edit(
        line=line_no,
        old_line=old_line,
        new_line=new_line,
        fragment_old=frag_old,
        fragment_new=frag_new,
    )
    return operator, (edit,), line_no, frag_old


def _op_replace(lines: list[str]) -> list[tuple[str, tuple[Edit, ...], int, str]]:
    found: list[tuple[str, tuple[Edit, ...], int, str]] = []
    for index, line in enumerate(lines):
        code, comment = _split_comment(line)
        if _is_commented_out(code):
            continue
        consumed: list[tuple[int, int]] = []
        for need, replacement in OP_REPLACEMENTS:
            start = 0
            while True:
                pos = code.find(need, start)
                if pos < 0:
                    break
                start = pos + len(need)
                span = (pos, pos + len(need))
                if any(not (span[1] <= used[0] or span[0] >= used[1]) for used in consumed):
                    continue
                if need == "+" and (code[pos - 1 : pos] == "+" or code[pos + 1 : pos + 2] == "+"):
                    continue
                consumed.append(span)
                new_code = code[:pos] + replacement + code[pos + len(need) :]
                found.append(
                    _raw_candidate(
                        "op_replace",
                        index + 1,
                        line,
                        new_code + comment,
                        need,
                        replacement,
                    )
                )
        # 一元归约 |x -> &x（只认赋值号右侧，避免把二元或误判）
        for match in re.finditer(r"=\s*\|(?=[A-Za-z_])", code):
            span = (match.start(), match.end())
            if any(not (span[1] <= used[0] or span[0] >= used[1]) for used in consumed):
                continue
            consumed.append(span)
            new_code = code[: match.start()] + "= &" + code[match.end() :]
            found.append(
                _raw_candidate(
                    "op_replace",
                    index + 1,
                    line,
                    new_code + comment,
                    code[match.start() : match.end()],
                    "= &",
                )
            )
        # 逻辑非删除 !x -> x
        for match in re.finditer(r"!(?!=)(?=[A-Za-z_(])", code):
            span = (match.start(), match.end())
            if any(not (span[1] <= used[0] or span[0] >= used[1]) for used in consumed):
                continue
            consumed.append(span)
            new_code = code[: match.start()] + code[match.end() :]
            found.append(
                _raw_candidate("op_replace", index + 1, line, new_code + comment, "!", "")
            )
    return found


def _boundary_pm1(
    lines: list[str], reset_ranges: list[tuple[int, int]]
) -> list[tuple[str, tuple[Edit, ...], int, str]]:
    found: list[tuple[str, tuple[Edit, ...], int, str]] = []
    for index, line in enumerate(lines):
        code, comment = _split_comment(line)
        if _is_commented_out(code):
            continue
        for match in _LITERAL_RE.finditer(code):
            parsed = _literal_value(match)
            if parsed is None:
                continue
            value, base, width = parsed
            modulus = 1 << width
            for delta in (1, -1):
                new_value = (value + delta) % modulus
                if new_value == value:
                    continue
                literal_new = _format_literal(new_value, base, width)
                new_code = code[: match.start()] + literal_new + code[match.end() :]
                found.append(
                    _raw_candidate(
                        "boundary_pm1",
                        index + 1,
                        line,
                        new_code + comment,
                        match.group(0),
                        literal_new,
                    )
                )
    return found


def _reset_value(
    lines: list[str], reset_ranges: list[tuple[int, int]]
) -> list[tuple[str, tuple[Edit, ...], int, str]]:
    found: list[tuple[str, tuple[Edit, ...], int, str]] = []
    for start, end in reset_ranges:
        for index in range(start, end + 1):
            code, comment = _split_comment(lines[index])
            if _is_commented_out(code):
                continue
            for match in _LITERAL_RE.finditer(code):
                parsed = _literal_value(match)
                if parsed is None:
                    continue
                value, base, width = parsed
                new_value = (value + 1) % (1 << width)
                literal_new = _format_literal(new_value, base, width)
                new_code = code[: match.start()] + literal_new + code[match.end() :]
                found.append(
                    _raw_candidate(
                        "reset_value",
                        index + 1,
                        lines[index],
                        new_code + comment,
                        match.group(0),
                        literal_new,
                    )
                )
    return found


def _cond_negate(lines: list[str]) -> list[tuple[str, tuple[Edit, ...], int, str]]:
    found: list[tuple[str, tuple[Edit, ...], int, str]] = []
    for index, line in enumerate(lines):
        code, comment = _split_comment(line)
        if _is_commented_out(code):
            continue
        match = _IF_RE.match(code)
        if not match:
            continue
        expr = match.group("expr").strip()
        new_code = (
            f"{match.group('indent')}{match.group('head')}(!({expr})){match.group('tail')}"
        )
        found.append(
            _raw_candidate(
                "cond_negate", index + 1, line, new_code + comment, expr, f"!({expr})"
            )
        )
    return found


def _signal_widths(lines: list[str]) -> dict[str, int]:
    """收集 ``[N:0]`` 声明的信号位宽（同宽标识符赋值才有值域截断的意义）。"""
    widths: dict[str, int] = {}
    for line in lines:
        code, _ = _split_comment(line)
        match = _DECL_RANGE_RE.match(code)
        if not match:
            continue
        width = int(match["msb"]) + 1
        for name in match["names"].split(","):
            name = name.strip()
            if re.fullmatch(r"[A-Za-z_]\w*", name):
                widths.setdefault(name, width)
    return widths


def _width_truncate(lines: list[str]) -> list[tuple[str, tuple[Edit, ...], int, str]]:
    """值域截断：``lhs <= rhs;`` → ``lhs <= {1'b0, rhs[N-2:0]};``（左右同为 N 位）。

    声明收窄（``[N:0]``→``[N-1:0]``）在 cocotb + Verilator 工具链下会触发
    WIDTHTRUNC/WIDTHEXPAND 警告并被当成错误，实测 26/26 编译失败（Phase 8b 证据），
    因此改成保持声明位宽、只清零右值高位的写法，语义仍是丢一条高位。
    """
    widths = _signal_widths(lines)
    found: list[tuple[str, tuple[Edit, ...], int, str]] = []
    for index, line in enumerate(lines):
        code, comment = _split_comment(line)
        if _is_commented_out(code):
            continue
        match = _IDENT_ASSIGN_RE.match(code)
        if not match:
            continue
        lhs, rhs = match["lhs"], match["rhs"]
        width = widths.get(lhs)
        if width is None or width < 2 or widths.get(rhs) != width:
            continue
        operator = match["op"].strip()
        spacing = match["op"][: len(match["op"]) - len(match["op"].lstrip())]
        replacement = f"{operator} {{1'b0, {rhs}[{width - 2}:0]}};"
        new_code = code[: match.start("op")] + spacing + replacement + code[match.end() :]
        found.append(
            _raw_candidate(
                "width_truncate",
                index + 1,
                line,
                new_code + comment,
                f"{operator} {rhs};",
                replacement,
            )
        )
    return found


def _blocking_nonblocking(
    lines: list[str], blocks: list[tuple[str, int, int]]
) -> list[tuple[str, tuple[Edit, ...], int, str]]:
    found: list[tuple[str, tuple[Edit, ...], int, str]] = []
    for kind, start, end in blocks:
        if kind != "ff":
            continue
        header_code, header_comment = _split_comment(lines[start])
        if "always_ff" not in header_code:
            continue
        header_new = header_code.replace("always_ff", "always", 1)
        for index in range(start + 1, end + 1):
            code, comment = _split_comment(lines[index])
            if "<=" not in code:
                continue
            pos = code.find("<=")
            new_code = code[:pos] + "=" + code[pos + 2 :]
            edits = (
                Edit(
                    line=start + 1,
                    old_line=lines[start],
                    new_line=header_new + header_comment,
                    fragment_old="always_ff",
                    fragment_new="always",
                ),
                Edit(
                    line=index + 1,
                    old_line=lines[index],
                    new_line=new_code + comment,
                    fragment_old="<=",
                    fragment_new="=",
                ),
            )
            found.append(("blocking_nonblocking", edits, index + 1, "<="))
    return found


def _sensitivity_omit(
    lines: list[str], blocks: list[tuple[str, int, int]]
) -> list[tuple[str, tuple[Edit, ...], int, str]]:
    found: list[tuple[str, tuple[Edit, ...], int, str]] = []
    for kind, start, end in blocks:
        if kind != "comb":
            continue
        reads = _block_read_signals(lines, start, end)
        if not reads:
            continue
        header_code, header_comment = _split_comment(lines[start])
        candidates = [reads[0]] if len(reads) == 1 else [reads[0], reads[-1]]
        for signal in candidates:
            header_new = header_code.replace("always_comb", f"always @({signal})", 1)
            if header_new == header_code:
                continue
            edit = Edit(
                line=start + 1,
                old_line=lines[start],
                new_line=header_new + header_comment,
                fragment_old="always_comb",
                fragment_new=f"always @({signal})",
            )
            found.append(("sensitivity_omit", (edit,), start + 1, f"always_comb>{signal}"))
    return found


# ---------------------------------------------------------------------------
# 生成 / 应用
# ---------------------------------------------------------------------------


def _order_key(seed: int, design: str, operator: str, line: int, fragment: str) -> str:
    payload = f"{seed}|{design}|{operator}|{line}|{fragment}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def generate(
    source: str,
    *,
    design: str,
    seed: int = DEFAULT_SEED,
    limit: int | None = None,
    operators: tuple[str, ...] = OPERATORS,
) -> list[Candidate]:
    """从源码生成确定性突变体列表（已去重、已排序、已编号）。"""
    if design not in DESIGNS:
        raise MutateError(f"未知设计: {design!r}（可选: {sorted(DESIGNS)}）")
    lines = source.splitlines()
    blocks = _scan_blocks(lines)
    reset_ranges = _reset_block_ranges(lines)

    producers = {
        "op_replace": lambda: _op_replace(lines),
        "boundary_pm1": lambda: _boundary_pm1(lines, reset_ranges),
        "reset_value": lambda: _reset_value(lines, reset_ranges),
        "cond_negate": lambda: _cond_negate(lines),
        "width_truncate": lambda: _width_truncate(lines),
        "blocking_nonblocking": lambda: _blocking_nonblocking(lines, blocks),
        "sensitivity_omit": lambda: _sensitivity_omit(lines, blocks),
    }

    raw: list[tuple[str, tuple[Edit, ...], int, str]] = []
    for operator in OPERATORS:
        if operator not in operators:
            continue
        raw.extend(producers[operator]())

    # 去重：同一行、同一片段、同一替换结果视为同一个突变（不同算子可能撞名，
    # 例如复位块里的 ``8'h00`` → ``8'h01`` 既可能是 reset_value 也可能是 boundary_pm1）；
    # 优先级高的算子先占位，胜出的那个记录算子名。
    claimed: set[tuple[int, str, str]] = set()
    kept: list[tuple[str, tuple[Edit, ...], int, str]] = []
    for operator, edits, line, fragment in sorted(
        raw, key=lambda item: (OPERATOR_PRIORITY[item[0]], item[2], item[3])
    ):
        key = (line, edits[0].fragment_old, edits[-1].fragment_new)
        if key in claimed:
            continue
        claimed.add(key)
        kept.append((operator, edits, line, fragment))

    kept.sort(
        key=lambda item: (
            _order_key(seed, design, item[0], item[2], item[3]),
            item[0],
            item[2],
            item[3],
        )
    )
    if limit is not None:
        if limit <= 0:
            raise MutateError("limit 必须为正整数")
        kept = kept[:limit]

    counters: dict[tuple[str, int], int] = {}
    candidates: list[Candidate] = []
    for operator, edits, line, fragment in kept:
        counters[(operator, line)] = counters.get((operator, line), 0) + 1
        ordinal = counters[(operator, line)]
        mutant_id = f"{design}__{operator}__L{line:03d}_{ordinal:02d}"
        candidates.append(
            Candidate(
                design=design,
                operator=operator,
                line=line,
                edits=edits,
                mutant_id=mutant_id,
                order_key=_order_key(seed, design, operator, line, fragment),
            )
        )
    return candidates


def apply(source: str, candidate: Candidate) -> str:
    """把突变体落到源码上（按整行替换，逐字符校验原文）。"""
    lines = source.splitlines()
    mutated = list(lines)
    for edit in candidate.edits:
        index = edit.line - 1
        if index < 0 or index >= len(lines):
            raise MutateError(
                f"{candidate.mutant_id}: 行号越界 {edit.line}（共 {len(lines)} 行）"
            )
        if lines[index] != edit.old_line:
            raise MutateError(
                f"{candidate.mutant_id}: 第 {edit.line} 行原文与突变体契约不一致\n"
                f"  期望: {edit.old_line!r}\n  实际: {lines[index]!r}"
            )
        mutated[index] = edit.new_line
    tail = "\n" if source.endswith("\n") else ""
    return "\n".join(mutated) + tail


def load_source(design: str) -> str:
    spec = DESIGNS[design]
    return spec.rtl_path.read_text(encoding="utf-8")


def iter_candidates(
    *, seed: int = DEFAULT_SEED, limit_per_design: int | None = None
) -> list[Candidate]:
    """按设计名顺序生成全部设计的突变体。"""
    out: list[Candidate] = []
    for name in DESIGNS:
        out.extend(
            generate(load_source(name), design=name, seed=seed, limit=limit_per_design)
        )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 8b 确定性突变注入器")
    parser.add_argument("--design", choices=sorted(DESIGNS), help="只处理某个设计")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--limit", type=int, default=None, help="每个设计最多取多少个突变体")
    parser.add_argument("--list", action="store_true", help="只打印候选数量")
    parser.add_argument("--json", action="store_true", help="输出候选 JSON")
    args = parser.parse_args(argv)

    names = [args.design] if args.design else list(DESIGNS)
    if args.list:
        total = 0
        for name in names:
            candidates = generate(
                load_source(name), design=name, seed=args.seed, limit=args.limit
            )
            per_operator: dict[str, int] = {}
            for candidate in candidates:
                per_operator[candidate.operator] = per_operator.get(candidate.operator, 0) + 1
            print(
                f"{name}: total={len(candidates)} "
                + " ".join(f"{key}={value}" for key, value in sorted(per_operator.items()))
            )
            total += len(candidates)
        print(f"TOTAL={total}")
        return 0

    payload = [
        candidate.as_dict()
        for name in names
        for candidate in generate(
            load_source(name), design=name, seed=args.seed, limit=args.limit
        )
    ]
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
