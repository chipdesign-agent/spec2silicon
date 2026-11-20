"""行级补丁（search/replace）的解析、确定性应用与校验（Phase 5.5）。

为什么要这一层：Phase 5 让模型"输出修复后的完整模块"，于是 4 个缺陷样本全部被
按规格整模块重写——测试能过，但无法证明模型定位到了根因，也违背"最小 Patch"。
这里把修复收成**可校验的补丁**：

* 模型只输出 ``<<<<<<< SEARCH`` / ``=======`` / ``>>>>>>> REPLACE`` 块；
* ``search`` 必须在**当前文件**里唯一匹配，否则整轮失败（不做模糊匹配、不做猜测）；
* 只允许改 RTL：``*** FILE:`` 指向测试台 / Reference Model，或补丁正文提到这些文件，
  一律拒绝；
* 应用前后端口名/方向/位宽/参数必须与 ``interface_contract`` 一致，否则拒绝。

契约分两层（Phase E1.7，见 ``docs/contract_v2.md``）：

* **硬约束**：白名单、禁改测试/Reference Model、SEARCH 唯一、接口不变、非空改动。
  违反即拒绝，永不放宽。
* **软指标**：``edit_ratio``、块数只记录不拒绝；唯一尺寸闸门是
  ``changed_lines > max_abs_changed_lines`` 或 ``edit_ratio >= rewrite_ratio``
  → ``REWRITE_SUSPECTED``（防整体重写）。

``CONTRACT_MODE=strict`` 恢复 v1 口径（30% 占比 + ≤6 块），仅供消融/回退。

被拒绝的轮次由调用方计入 retry，并把 :attr:`PatchRejected.code` 与
:attr:`PatchRejected.detail` 反馈给下一轮提示词——拒绝原因本身就是证据。

本模块是纯函数式的：不读写文件、不调用模型、不依赖运行期状态。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

SEARCH_MARKER = "<<<<<<< SEARCH"
DIVIDER_MARKER = "======="
REPLACE_MARKER = ">>>>>>> REPLACE"
FILE_MARKER = "*** FILE:"

ContractMode = Literal["strict", "soft"]

#: 契约口径：``soft`` = E1.7 新口径（默认）；``strict`` = v1 旧口径（消融/回退用）
DEFAULT_CONTRACT_MODE: ContractMode = "soft"
CONTRACT_MODES: tuple[ContractMode, ...] = ("strict", "soft")
CONTRACT_VERSION_SOFT = "2.0"
CONTRACT_VERSION_STRICT = "1.0"

#: strict（v1）口径：改动占比上限（超过即判定为整模块重写）
DEFAULT_MAX_EDIT_RATIO = 0.30
#: strict（v1）口径：一次修复允许的最大补丁块数
DEFAULT_MAX_HUNKS = 6

#: soft 口径：单补丁（所有块合计、双向计行）改动行数的绝对上限。
#: 取值依据见 ``docs/contract_v2.md`` §3.3（existing 12 + CirFix 19 真值最大 35 行）。
DEFAULT_MAX_ABS_CHANGED_LINES = 40
#: soft 口径：改动行数 ÷ 文件行数 达到该比例即判定为疑似整体重写。
#: 取值依据见 ``docs/contract_v2.md`` §3.4。
DEFAULT_REWRITE_RATIO = 0.9

#: 尺寸类拒绝反馈里的计行口径说明（避免模型把 changed_lines 读成"行数差"）
CHARGING_NOTE = "SEARCH 与 REPLACE 双向计行（改写 1 行 = changed_lines +2）"

#: 补丁正文里出现这些字样，说明它在试图改测试台或 Reference Model（红线 4）
FORBIDDEN_TARGETS: tuple[str, ...] = (
    "fifo_test.py",
    "fifo_hidden_test.py",
    "fifo_model.py",
    "conftest.py",
    "verification/",
)

RejectionCode = Literal[
    "NO_PATCH",
    "MALFORMED_PATCH",
    "FILE_NOT_ALLOWED",
    "SEARCH_NOT_FOUND",
    "SEARCH_NOT_UNIQUE",
    "TOO_MANY_HUNKS",
    "EDIT_RATIO_EXCEEDED",
    "REWRITE_SUSPECTED",
    "INTERFACE_CHANGED",
    "UNCHANGED",
]

#: 尺寸类拒绝：``as_feedback`` 会输出结构化多行说明（仍然不含任何隐藏答案）
SIZE_REJECTION_CODES: tuple[RejectionCode, ...] = ("EDIT_RATIO_EXCEEDED", "REWRITE_SUSPECTED")


class PatchRejected(Exception):
    """补丁被确定性校验拒绝：该轮失败，原因要反馈给下一轮。"""

    def __init__(
        self,
        code: RejectionCode,
        message: str,
        *,
        detail: str = "",
        allowed_changed: int | None = None,
        allowed_ratio: float | None = None,
        baseline_lines: int | None = None,
        changed_lines: int | None = None,
        edit_ratio: float | None = None,
        charging: str = "",
        contract_mode: str = DEFAULT_CONTRACT_MODE,
    ) -> None:
        super().__init__(message)
        self.code: RejectionCode = code
        self.message = message
        self.detail = detail
        # --- E1.7 纯加法字段：只用于反馈与日志，不参与判定 ---------------------
        self.allowed_changed = allowed_changed
        self.allowed_ratio = allowed_ratio
        self.baseline_lines = baseline_lines
        self.changed_lines = changed_lines
        self.edit_ratio = edit_ratio
        self.charging = charging
        #: 产生这次拒绝的契约口径：strict 必须保持 v1 的单行反馈（旧录制依赖它）
        self.contract_mode = contract_mode

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "message": self.message,
            "detail": self.detail,
            "allowed_changed": self.allowed_changed,
            "allowed_ratio": self.allowed_ratio,
            "baseline_lines": self.baseline_lines,
            "changed_lines": self.changed_lines,
            "edit_ratio": None if self.edit_ratio is None else round(self.edit_ratio, 4),
            "charging": self.charging,
            "contract_mode": self.contract_mode,
        }

    def as_feedback(self) -> str:
        """给下一轮提示词看的说明（不含任何隐藏答案：无 bug 名 / truth 行号 / 隐藏测试）。

        尺寸类拒绝（``EDIT_RATIO_EXCEEDED`` / ``REWRITE_SUSPECTED``）输出结构化多行：
        拒绝码、实际值、触发的上限、允许范围、计行口径、下一步指引。
        其它拒绝码保持 v1 的单行格式。
        """
        if (
            self.code in SIZE_REJECTION_CODES
            and self.baseline_lines
            and self.contract_mode != "strict"
        ):
            return self._size_feedback()
        suffix = f"：{self.detail}" if self.detail else ""
        return f"{self.code} — {self.message}{suffix}"

    def _size_feedback(self) -> str:
        baseline = self.baseline_lines or 0
        ratio = self.edit_ratio if self.edit_ratio is not None else 0.0
        changed = self.changed_lines if self.changed_lines is not None else 0
        allowed = self.allowed_changed
        limits: list[str] = []
        if allowed is not None:
            limits.append(f"changed_lines <= {allowed}")
        if self.allowed_ratio is not None:
            limits.append(f"edit_ratio < {self.allowed_ratio:.2f}")
        allowed_text = " 且 ".join(limits) if limits else "（见触发上限）"
        lines = [
            f"PATCH_REJECTED: {self.code}",
            f"- 实际改动：changed_lines={changed} / baseline_lines={baseline}，"
            f"edit_ratio={ratio:.3f}",
            f"- 触发上限：{self.message}",
            f"- 允许范围：{allowed_text}",
            f"- 计行口径：{self.charging or CHARGING_NOTE}",
            "- 指引：只修改真正出错的最小连续片段；SEARCH 段落必须在文件中唯一出现"
            "（含缩进与空行逐字匹配），不要整段搬移或重排格式",
        ]
        if self.detail:
            lines.insert(3, f"- 细节：{self.detail}")
        return "\n".join(lines)


@dataclass(frozen=True)
class Hunk:
    """一个 search/replace 块（两者都是原始文本，保留缩进）。"""

    search: str
    replace: str


@dataclass(frozen=True)
class ParsedPatch:
    hunks: tuple[Hunk, ...]
    file_hint: str | None = None
    ignored_notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class PatchApplication:
    """一次成功应用的证据（足以计算 edit_ratio / locate_hit）。"""

    text: str
    hunks: int
    touched: tuple[tuple[int, int], ...]
    changed_lines: int
    total_lines: int
    edit_ratio: float
    # --- E1.7 纯加法字段：记录本次判定所用的契约口径与软指标 -------------------
    contract_mode: str = DEFAULT_CONTRACT_MODE
    contract_version: str = CONTRACT_VERSION_SOFT
    max_abs_changed_lines: int | None = DEFAULT_MAX_ABS_CHANGED_LINES
    rewrite_ratio: float | None = DEFAULT_REWRITE_RATIO
    soft_over_30pct: bool = False
    soft_over_6hunks: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "hunks": self.hunks,
            "touched": [list(item) for item in self.touched],
            "changed_lines": self.changed_lines,
            "total_lines": self.total_lines,
            "edit_ratio": round(self.edit_ratio, 4),
            "contract_mode": self.contract_mode,
            "contract_version": self.contract_version,
            "max_abs_changed_lines": self.max_abs_changed_lines,
            "rewrite_ratio": self.rewrite_ratio,
            "soft_over_30pct": self.soft_over_30pct,
            "soft_over_6hunks": self.soft_over_6hunks,
        }


@dataclass(frozen=True)
class ContractSettings:
    """一次会话使用的契约口径与尺寸上限（由环境变量解析后传入，本模块不读 env）。"""

    mode: ContractMode = DEFAULT_CONTRACT_MODE
    max_edit_ratio: float = DEFAULT_MAX_EDIT_RATIO
    max_hunks: int | None = DEFAULT_MAX_HUNKS
    max_abs_changed_lines: int = DEFAULT_MAX_ABS_CHANGED_LINES
    rewrite_ratio: float = DEFAULT_REWRITE_RATIO

    @property
    def version(self) -> str:
        return CONTRACT_VERSION_STRICT if self.mode == "strict" else CONTRACT_VERSION_SOFT

    def to_dict(self) -> dict[str, object]:
        return {
            "contract_mode": self.mode,
            "contract_version": self.version,
            "max_edit_ratio": self.max_edit_ratio,
            "max_hunks": self.max_hunks,
            "max_abs_changed_lines": self.max_abs_changed_lines,
            "rewrite_ratio": self.rewrite_ratio,
        }


def normalize_contract_mode(value: str | None) -> ContractMode:
    """把 ``CONTRACT_MODE`` 的原始字符串收敛成合法值；非法值直接报错，不静默降级。"""
    mode = (value or DEFAULT_CONTRACT_MODE).strip().lower()
    if mode not in CONTRACT_MODES:
        raise ValueError(
            f"CONTRACT_MODE 只能是 {' / '.join(CONTRACT_MODES)}，收到 {value!r}"
        )
    return mode  # type: ignore[return-value]


# --------------------------------------------------------------------------- 解析


def _strip_fences(lines: list[str]) -> list[str]:
    """去掉 ``` / ```diff 之类的围栏行：围栏不是补丁内容，但会破坏行匹配。"""
    kept: list[str] = []
    for line in lines:
        if re.fullmatch(r"\s*```[A-Za-z0-9_+-]*\s*", line):
            continue
        kept.append(line)
    return kept


def parse_patch(response: str, *, max_hunks: int | None = DEFAULT_MAX_HUNKS) -> ParsedPatch:
    """把模型输出解析成补丁块；格式不合规直接拒绝。

    ``max_hunks=None`` 表示不限块数（soft 契约：块数只记录不拒绝）。
    """
    lines = _strip_fences((response or "").splitlines())
    hunks: list[Hunk] = []
    file_hint: str | None = None
    notes: list[str] = []

    index = 0
    total = len(lines)
    while index < total:
        stripped = lines[index].strip()
        if stripped.startswith(FILE_MARKER):
            candidate = stripped[len(FILE_MARKER) :].strip().strip("`").strip()
            if candidate:
                file_hint = candidate
            index += 1
            continue
        if stripped != SEARCH_MARKER:
            if stripped:
                notes.append(stripped[:120])
            index += 1
            continue

        index += 1
        search_lines: list[str] = []
        while index < total and lines[index].strip() != DIVIDER_MARKER:
            if lines[index].strip() in (SEARCH_MARKER, REPLACE_MARKER):
                raise PatchRejected(
                    "MALFORMED_PATCH",
                    "补丁块缺少 `=======` 分隔行",
                    detail=f"第 {index + 1} 行出现意外的标记",
                )
            search_lines.append(lines[index])
            index += 1
        if index >= total:
            raise PatchRejected("MALFORMED_PATCH", "补丁块缺少 `=======` 分隔行")

        index += 1
        replace_lines: list[str] = []
        while index < total and lines[index].strip() != REPLACE_MARKER:
            if lines[index].strip() == SEARCH_MARKER:
                raise PatchRejected(
                    "MALFORMED_PATCH",
                    "补丁块缺少 `>>>>>>> REPLACE` 结束行",
                    detail=f"第 {index + 1} 行开始了新的 SEARCH",
                )
            replace_lines.append(lines[index])
            index += 1
        if index >= total:
            raise PatchRejected("MALFORMED_PATCH", "补丁块缺少 `>>>>>>> REPLACE` 结束行")
        index += 1

        if not search_lines:
            raise PatchRejected(
                "MALFORMED_PATCH",
                "SEARCH 段为空：空 search 在文件里处处匹配，无法保证唯一性",
            )
        hunks.append(Hunk(search="\n".join(search_lines), replace="\n".join(replace_lines)))
        if max_hunks is not None and len(hunks) > max_hunks:
            raise PatchRejected(
                "TOO_MANY_HUNKS",
                f"补丁块数超过上限 {max_hunks}（这不叫最小 Patch）",
                detail=f"已出现 {len(hunks)} 块",
            )

    if not hunks:
        raise PatchRejected(
            "NO_PATCH",
            "输出里没有任何 search/replace 补丁块",
            detail="（期望 <<<<<<< SEARCH / ======= / >>>>>>> REPLACE 三段式）",
        )
    return ParsedPatch(hunks=tuple(hunks), file_hint=file_hint, ignored_notes=tuple(notes))


# --------------------------------------------------------------------------- 白名单


def _basename(text: str) -> str:
    return text.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


def check_target_allowed(
    parsed: ParsedPatch, *, rtl_name: str, forbidden: tuple[str, ...] = FORBIDDEN_TARGETS
) -> None:
    """只允许改 RTL 文件；指向测试台/Reference Model 的补丁直接拒绝。"""
    if parsed.file_hint is not None:
        hint = parsed.file_hint.strip()
        if _basename(hint) != rtl_name:
            raise PatchRejected(
                "FILE_NOT_ALLOWED",
                "补丁声明要修改的文件不是本次待修复的 RTL",
                detail=f"FILE={hint}；只允许 {rtl_name}",
            )
    blob = "\n".join(hunk.search + "\n" + hunk.replace for hunk in parsed.hunks)
    hits = [token for token in forbidden if token in blob]
    if hits:
        raise PatchRejected(
            "FILE_NOT_ALLOWED",
            "补丁正文提到测试台或 Reference Model（红线 4：只能改 RTL）",
            detail="命中：" + "、".join(hits),
        )


# --------------------------------------------------------------------------- 接口契约


@dataclass(frozen=True)
class PortSpec:
    name: str
    direction: str
    width: str


@dataclass(frozen=True)
class ModuleInterface:
    """RTL 的对外接口（模块名 + 参数默认值 + 端口列表，ANSI 与非 ANSI 统一成同一形式）。"""

    name: str
    parameters: tuple[tuple[str, str], ...]
    ports: tuple[PortSpec, ...]

    def describe(self) -> str:
        params = ", ".join(f"{key}={value}" for key, value in self.parameters) or "（无）"
        ports = ", ".join(f"{port.direction} {port.width} {port.name}" for port in self.ports)
        return f"module {self.name} params=[{params}] ports=[{ports}]"


_COMMENT_RE = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)
_PARAM_RE = re.compile(r"^(?P<kw>parameter|localparam)\s+(?P<body>.+)$", re.DOTALL)
_DIRECTIONS = ("input", "output", "inout")
_WIDTH_RE = re.compile(r"\[[^\]]*\]")
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
#: 非 ANSI（Verilog-95）端口声明里跳过的类型词，避免被当成端口名
_PORT_TYPE_WORDS = frozenset({"reg", "wire", "logic", "bit", "signed", "unsigned", "var"})
#: 参数声明里跳过的类型词（``parameter int A = 1, B = 2`` 的两项都可能带类型）
_PARAM_TYPE_WORDS = _PORT_TYPE_WORDS | frozenset(
    {"int", "integer", "time", "real", "shortint", "longint", "byte"}
)
#: 非 ANSI 端口声明：模块体内的 ``input/output/inout ... ;``（可跨行、可一次声明多个名字）
_NON_ANSI_DECL_RE = re.compile(r"\b(input|output|inout)\b([^;]*);", re.DOTALL)
_WIDTH_EXPR_RE = re.compile(
    r"^(?:(?P<ident>[A-Za-z_][A-Za-z0-9_]*)|(?P<num>\d+))?(?:\s*-\s*(?P<offset>\d+))?$"
)


def _eval_bound(text: str, parameters: dict[str, str]) -> int | None:
    match = _WIDTH_EXPR_RE.match(text.strip())
    if not match:
        return None
    base: int | None
    if match.group("num") is not None:
        base = int(match.group("num"))
    elif match.group("ident") is not None:
        raw = parameters.get(match.group("ident"))
        if raw is None or not raw.isdigit():
            return None
        base = int(raw)
    else:
        return None
    offset = match.group("offset")
    return base - int(offset) if offset is not None else base


def resolve_width_bits(width: str, parameters: dict[str, str]) -> int | None:
    """把 ``[DATA_WIDTH-1:0]`` / ``[7:0]`` 之类解析成位宽；解析不出来返回 ``None``（不猜）。"""
    text = _normalize(width)
    if text == "1":
        return 1
    if not (text.startswith("[") and text.endswith("]")):
        return None
    body = text[1:-1]
    if ":" not in body:
        return None
    msb_text, lsb_text = body.split(":", 1)
    msb = _eval_bound(msb_text, parameters)
    lsb = _eval_bound(lsb_text, parameters)
    if msb is None or lsb is None:
        return None
    return abs(msb - lsb) + 1


def _split_top_level(text: str, separator: str = ",") -> list[str]:
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for char in text:
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        if char == separator and depth == 0:
            parts.append("".join(current))
            current = []
            continue
        current.append(char)
    tail = "".join(current)
    if tail.strip():
        parts.append(tail)
    return [part.strip() for part in parts if part.strip()]


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _extract_header(source: str) -> tuple[str, str, str]:
    """返回 ``(module_name, params_text, ports_text)``；解析不出来就抛拒绝。"""
    clean = _COMMENT_RE.sub(" ", source)
    match = re.search(r"\bmodule\s+([A-Za-z_][A-Za-z0-9_]*)", clean)
    if not match:
        raise PatchRejected("INTERFACE_CHANGED", "无法解析模块头（找不到 module 声明）")
    name = match.group(1)
    rest = clean[match.end() :]
    params_text = ""
    stripped = rest.lstrip()
    if stripped.startswith("#"):
        open_at = rest.find("(")
        if open_at < 0:
            raise PatchRejected("INTERFACE_CHANGED", "模块参数表缺少左括号")
        depth = 0
        for offset in range(open_at, len(rest)):
            if rest[offset] == "(":
                depth += 1
            elif rest[offset] == ")":
                depth -= 1
                if depth == 0:
                    params_text = rest[open_at + 1 : offset]
                    rest = rest[offset + 1 :]
                    break
        else:
            raise PatchRejected("INTERFACE_CHANGED", "模块参数表括号不闭合")
    open_at = rest.find("(")
    if open_at < 0:
        raise PatchRejected("INTERFACE_CHANGED", "模块端口表缺少左括号")
    depth = 0
    for offset in range(open_at, len(rest)):
        if rest[offset] == "(":
            depth += 1
        elif rest[offset] == ")":
            depth -= 1
            if depth == 0:
                return name, params_text, rest[open_at + 1 : offset]
    raise PatchRejected("INTERFACE_CHANGED", "模块端口表括号不闭合")


def _direction_of(item: str) -> str | None:
    """端口项里的方向词；没有则返回 ``None``（这是非 ANSI 写法的特征）。"""
    return next((word for word in item.split() if word in _DIRECTIONS), None)


def _port_name(item: str) -> str | None:
    """取端口项里最后一个标识符作为端口名（跳过方向词与类型词）。"""
    identifiers = [
        token
        for token in _IDENT_RE.findall(item)
        if token not in _DIRECTIONS and token not in _PORT_TYPE_WORDS
    ]
    return identifiers[-1] if identifiers else None


def _skip_parens(text: str, open_at: int) -> int:
    """返回 ``text[open_at]`` 处 ``(`` 匹配的 ``)`` 之后的位置；不闭合返回 ``-1``。"""
    if open_at < 0:
        return -1
    depth = 0
    for offset in range(open_at, len(text)):
        if text[offset] == "(":
            depth += 1
        elif text[offset] == ")":
            depth -= 1
            if depth == 0:
                return offset + 1
    return -1


def _module_body(clean: str) -> str:
    """返回模块头（参数表 + 端口表）之后到 ``endmodule`` 之前的正文。"""
    match = re.search(r"\bmodule\s+[A-Za-z_][A-Za-z0-9_]*", clean)
    if not match:
        return ""
    rest = clean[match.end() :]
    position = len(rest) - len(rest.lstrip())
    if rest[position:].startswith("#"):
        position = _skip_parens(rest, rest.find("(", position))
        if position < 0:
            return ""
    position = _skip_parens(rest, rest.find("(", position))
    if position < 0:
        return ""
    body = rest[position:]
    end = body.find("endmodule")
    return body[:end] if end >= 0 else body


def _extract_non_ansi_ports(clean: str, header_items: list[str]) -> list[PortSpec]:
    """Verilog-95 风格的端口表：名字在模块头，方向/位宽在模块体内声明。

    CirFix 数据集里的真实历史 RTL 大量使用这种写法（``module m(Y7, ...);`` +
    ``output Y7, ...;``）。只支持 ANSI 会让这类文件**每个端口**都报"缺少方向"，
    从而把模型给出的正确补丁一律拒掉——这是解析缺陷，不是模型问题。

    端口顺序以模块头为准；声明里找不到方向的端口仍然 fail-closed。
    同一端口被声明两次（``input/then output`` 或同名重复）同样 fail-closed：
    两种写法哪一个才是生效的取决于仿真器，猜错就会把方向/位宽的篡改放过去。
    """
    declared: dict[str, PortSpec] = {}
    for match in _NON_ANSI_DECL_RE.finditer(_module_body(clean)):
        direction = match.group(1)
        head = match.group(2)
        decl_width = _WIDTH_RE.search(head)
        width = _normalize(decl_width.group(0)) if decl_width else "1"
        for item in _split_top_level(head):
            name = _port_name(item)
            if name is None:
                continue
            if name in declared:
                raise PatchRejected(
                    "INTERFACE_CHANGED",
                    "端口被重复声明（方向/位宽有歧义）",
                    detail=name,
                )
            item_width = _WIDTH_RE.search(item)
            declared[name] = PortSpec(
                name=name,
                direction=direction,
                width=_normalize(item_width.group(0)) if item_width else width,
            )

    ports: list[PortSpec] = []
    for item in header_items:
        name = _port_name(item)
        if name is None or name not in declared:
            raise PatchRejected(
                "INTERFACE_CHANGED",
                "端口缺少方向（input/output/inout）",
                detail=_normalize(item),
            )
        ports.append(declared[name])
    return ports


def extract_interface(source: str) -> ModuleInterface:
    """解析模块头端口：ANSI（``output logic q``）与非 ANSI/Verilog-95（body 内声明）两种。"""
    name, params_text, ports_text = _extract_header(source)

    parameters: list[tuple[str, str]] = []
    for item in _split_top_level(params_text):
        text = _normalize(item)
        if not text:
            continue
        match = _PARAM_RE.match(text)
        if match is not None:
            body = _normalize(match.group("body"))
            if "=" not in body:
                raise PatchRejected(
                    "INTERFACE_CHANGED", "模块参数缺少默认值，无法校验接口契约", detail=item
                )
            left, right = body.split("=", 1)
            key = _IDENT_RE.findall(left)[-1]
            parameters.append((key, _normalize(right)))
            continue
        # SV 允许 ``#(parameter int DATA_WIDTH=8, DEPTH=16)``：后续项省略关键字，
        # 只写 ``[类型] 名字 = 默认值``。首项就没有关键字、名字不唯一或带位宽表达式
        # 都说明写法有歧义，直接拒绝而不是猜。
        head, _, value = text.partition("=")
        names = [token for token in _IDENT_RE.findall(head) if token not in _PARAM_TYPE_WORDS]
        if (
            not parameters
            or "=" not in text
            or "[" in text
            or len(names) != 1
            or _IDENT_RE.sub("", head).strip()
        ):
            raise PatchRejected(
                "INTERFACE_CHANGED", "模块参数声明缺少关键字或含义歧义", detail=text
            )
        parameters.append((names[0], _normalize(value)))

    items = _split_top_level(ports_text)
    if not any(_direction_of(item) for item in items):
        # 头部只有端口名、没有方向词 → Verilog-95 写法，方向/位宽在模块体内
        return ModuleInterface(
            name=name,
            parameters=tuple(parameters),
            ports=tuple(_extract_non_ansi_ports(_COMMENT_RE.sub(" ", source), items)),
        )

    ports: list[PortSpec] = []
    previous: PortSpec | None = None
    for item in items:
        text = _normalize(item)
        direction = _direction_of(text)
        if direction is None:
            # SV 允许 ``input logic clk, rst``：后续项省略方向与类型，沿用上一项。
            # 只接受裸端口名；带宽度/类型却无方向的写法含义歧义，仍 fail-closed。
            identifiers = _IDENT_RE.findall(text)
            if (
                previous is None
                or len(identifiers) != 1
                or "[" in text
                or identifiers[0] != text
            ):
                raise PatchRejected(
                    "INTERFACE_CHANGED", "端口缺少方向（input/output/inout）", detail=text
                )
            ports.append(
                PortSpec(name=identifiers[0], direction=previous.direction, width=previous.width)
            )
            previous = ports[-1]
            continue
        width_match = _WIDTH_RE.search(text)
        width = _normalize(width_match.group(0)) if width_match else "1"
        identifiers = [
            token
            for token in _IDENT_RE.findall(text)
            if token not in _DIRECTIONS and token not in _PORT_TYPE_WORDS
        ]
        if not identifiers:
            raise PatchRejected("INTERFACE_CHANGED", "端口缺少名字", detail=text)
        ports.append(PortSpec(name=identifiers[-1], direction=direction, width=width))
        previous = ports[-1]

    # 头部已给出方向时，模块体里再声明同名端口属于混合写法（头/体各一套），
    # 哪种生效取决于仿真器；不猜，直接 fail-closed。
    body_ports = {
        name
        for match in _NON_ANSI_DECL_RE.finditer(_module_body(_COMMENT_RE.sub(" ", source)))
        for item in _split_top_level(match.group(2))
        if (name := _port_name(item)) is not None
    }
    duplicated = [port.name for port in ports if port.name in body_ports]
    if duplicated:
        raise PatchRejected(
            "INTERFACE_CHANGED", "端口在模块头与模块体重复声明（方向有歧义）", detail=duplicated[0]
        )

    return ModuleInterface(name=name, parameters=tuple(parameters), ports=tuple(ports))


def check_interface_unchanged(before: ModuleInterface, after: ModuleInterface) -> None:
    """补丁前后的端口名/方向/位宽/参数必须逐项一致。"""
    if before.name != after.name:
        raise PatchRejected(
            "INTERFACE_CHANGED",
            "补丁改动了模块名",
            detail=f"{before.name} → {after.name}",
        )
    if before.parameters != after.parameters:
        raise PatchRejected(
            "INTERFACE_CHANGED",
            "补丁改动了模块参数（名字或默认值）",
            detail=f"{list(before.parameters)} → {list(after.parameters)}",
        )
    if before.ports != after.ports:
        raise PatchRejected(
            "INTERFACE_CHANGED",
            "补丁改动了端口集合（名字/方向/位宽/顺序）",
            detail=f"{[p.name for p in before.ports]} → {[p.name for p in after.ports]}",
        )


@dataclass(frozen=True)
class InterfaceContract:
    """来自 Specification 的接口契约（端口名/方向/位宽 + 参数值）。"""

    design: str
    ports: tuple[PortSpec, ...]
    parameter_values: tuple[tuple[str, int], ...]

    def check(self, interface: ModuleInterface, *, require_design_name: bool = True) -> None:
        """逐项核对接口契约。

        ``require_design_name=False`` 用于**修复已有 RTL** 的场景：此时 ``spec.design``
        是设计标识（例：CirFix 样本目录名 ``cirfix_decoder_3_to_8_buggy_var``），不一定是
        SV 的 module 名（``decoder_3to8``）；模块名是否被补丁改动已由
        :func:`check_interface_unchanged` 逐字比对保证。
        """
        if require_design_name and interface.name != self.design:
            raise PatchRejected(
                "INTERFACE_CHANGED",
                "模块名与规格不一致",
                detail=f"{interface.name} != {self.design}",
            )
        expected_params = dict(self.parameter_values)
        actual_params: dict[str, int | None] = {}
        for key, raw in interface.parameters:
            actual_params[key] = int(raw) if raw.isdigit() else None
        for key, value in expected_params.items():
            if key not in actual_params:
                raise PatchRejected(
                    "INTERFACE_CHANGED", "规格要求的参数缺失", detail=f"缺少 {key}"
                )
            if actual_params[key] is not None and actual_params[key] != value:
                raise PatchRejected(
                    "INTERFACE_CHANGED",
                    "参数默认值与规格不一致",
                    detail=f"{key}={actual_params[key]} != {value}",
                )
        actual_ports = {port.name: port for port in interface.ports}
        expected_names = [port.name for port in self.ports]
        missing = [name for name in expected_names if name not in actual_ports]
        extra = [name for name in actual_ports if name not in expected_names]
        if missing or extra:
            raise PatchRejected(
                "INTERFACE_CHANGED",
                "端口集合与规格不一致",
                detail=f"缺少 {missing}，多出 {extra}",
            )
        params_view = {key: raw for key, raw in interface.parameters}
        for expected in self.ports:
            actual = actual_ports[expected.name]
            if actual.direction != expected.direction:
                raise PatchRejected(
                    "INTERFACE_CHANGED",
                    "端口方向与规格不一致",
                    detail=f"{expected.name}: {actual.direction} != {expected.direction}",
                )
            actual_bits = resolve_width_bits(actual.width, params_view)
            expected_bits = expected.width
            if (
                actual_bits is not None
                and expected_bits.isdigit()
                and actual_bits != int(expected_bits)
            ):
                raise PatchRejected(
                    "INTERFACE_CHANGED",
                    "端口位宽与规格不一致",
                    detail=f"{expected.name}: {actual_bits} != {expected_bits}",
                )


def contract_from_spec(spec: object) -> InterfaceContract:
    """由 :class:`~app.models.specification.DesignSpec` 生成接口契约。"""
    ports = tuple(
        PortSpec(name=port.name, direction=port.direction, width=str(port.width))
        for port in spec.ports  # type: ignore[attr-defined]
    )
    parameter_values = tuple(
        sorted((str(key), int(value)) for key, value in spec.parameters.items())  # type: ignore[attr-defined]
    )
    return InterfaceContract(
        design=str(spec.design),  # type: ignore[attr-defined]
        ports=ports,
        parameter_values=parameter_values,
    )


# --------------------------------------------------------------------------- 应用


def _find_unique(lines: list[str], search_lines: list[str]) -> int:
    span = len(search_lines)
    hits = [
        index
        for index in range(0, len(lines) - span + 1)
        if lines[index : index + span] == search_lines
    ]
    if not hits:
        raise PatchRejected(
            "SEARCH_NOT_FOUND",
            "SEARCH 段在当前文件里找不到完全一致的内容",
            detail=f"首行：{search_lines[0][:80]!r}",
        )
    if len(hits) > 1:
        raise PatchRejected(
            "SEARCH_NOT_UNIQUE",
            "SEARCH 段在文件里出现多次，无法唯一确定要改哪一处",
            detail=f"命中 {len(hits)} 次（行 {[hit + 1 for hit in hits]}）",
        )
    return hits[0]


def apply_hunks(
    source: str,
    hunks: tuple[Hunk, ...],
    *,
    max_edit_ratio: float = DEFAULT_MAX_EDIT_RATIO,
    total_lines: int | None = None,
    line_map: tuple[int, ...] | None = None,
    contract_mode: str = DEFAULT_CONTRACT_MODE,
    max_abs_changed_lines: int = DEFAULT_MAX_ABS_CHANGED_LINES,
    rewrite_ratio: float = DEFAULT_REWRITE_RATIO,
) -> PatchApplication:
    """按顺序应用补丁块，并按契约口径做尺寸闸门。

    * ``contract_mode="strict"``（v1）：``edit_ratio > max_edit_ratio`` → ``EDIT_RATIO_EXCEEDED``。
    * ``contract_mode="soft"``（E1.7 默认）：``changed_lines > max_abs_changed_lines`` 或
      ``edit_ratio >= rewrite_ratio`` → ``REWRITE_SUSPECTED``；``edit_ratio``/``hunks``
      本身只记录不拒绝。

    ``line_map`` 用于"补丁打在去过提示注释的文本上，但落点要按原文件行号报告"的场景
    （见 :func:`app.agent.debug_policy.strip_bug_hints_with_map`）。
    """
    if not 0 < max_edit_ratio <= 1:
        raise ValueError("max_edit_ratio 必须在 (0, 1] 区间")
    mode = normalize_contract_mode(contract_mode)
    if max_abs_changed_lines <= 0:
        raise ValueError("max_abs_changed_lines 必须为正整数")
    if not 0 < rewrite_ratio <= 2:
        raise ValueError("rewrite_ratio 必须在 (0, 2] 区间")

    lines = source.splitlines()
    if line_map is not None:
        if len(line_map) != len(lines):
            raise ValueError("line_map 与 source 行数不一致，无法安全映射行号")
        origin: list[int | None] = list(line_map)
    else:
        origin = list(range(1, len(lines) + 1))
    baseline_lines = total_lines if total_lines is not None else len(lines)
    if baseline_lines <= 0:
        raise PatchRejected("UNCHANGED", "待修复 RTL 是空文件")

    touched: list[tuple[int, int]] = []
    changed = 0
    for hunk in hunks:
        search_lines = hunk.search.splitlines()
        replace_lines = hunk.replace.splitlines()
        start = _find_unique(lines, search_lines)
        end = start + len(search_lines) - 1
        mapped = [origin[index] for index in range(start, end + 1) if origin[index] is not None]
        if mapped:
            touched.append((min(mapped), max(mapped)))
        elif start < len(origin) and origin[start] is not None:
            touched.append((origin[start], origin[start]))
        changed += len(search_lines) + len(replace_lines)
        lines[start : end + 1] = replace_lines
        origin[start : end + 1] = [None] * len(replace_lines)

    text = "\n".join(lines)
    if source.endswith("\n"):
        text += "\n"
    if text == source:
        raise PatchRejected("UNCHANGED", "补丁应用后文件内容没有变化")
    ratio = changed / baseline_lines
    soft_over_30pct = ratio > DEFAULT_MAX_EDIT_RATIO
    soft_over_6hunks = len(hunks) > DEFAULT_MAX_HUNKS
    if mode == "strict":
        if ratio > max_edit_ratio:
            raise PatchRejected(
                "EDIT_RATIO_EXCEEDED",
                f"改动占比 {ratio:.0%} 超过阈值 {max_edit_ratio:.0%}，判定为整模块重写",
                detail=f"改动 {changed} 行 / 共 {baseline_lines} 行；请只改真正出错的那几行",
                allowed_changed=int(max_edit_ratio * baseline_lines),
                baseline_lines=baseline_lines,
                changed_lines=changed,
                edit_ratio=ratio,
                charging=CHARGING_NOTE,
                contract_mode=mode,
            )
    else:
        over_abs = changed > max_abs_changed_lines
        over_ratio = ratio >= rewrite_ratio
        if over_abs or over_ratio:
            triggers: list[str] = []
            if over_ratio:
                triggers.append(f"edit_ratio >= REWRITE_RATIO({rewrite_ratio:.2f})")
            if over_abs:
                triggers.append(
                    f"changed_lines > MAX_ABS_CHANGED_LINES({max_abs_changed_lines})"
                )
            raise PatchRejected(
                "REWRITE_SUSPECTED",
                "疑似整体重写：" + "；".join(triggers),
                detail=f"改动 {changed} 行 / 共 {baseline_lines} 行",
                allowed_changed=max_abs_changed_lines,
                allowed_ratio=rewrite_ratio,
                baseline_lines=baseline_lines,
                changed_lines=changed,
                edit_ratio=ratio,
                charging=CHARGING_NOTE,
                contract_mode=mode,
            )
    return PatchApplication(
        text=text,
        hunks=len(hunks),
        touched=tuple(touched),
        changed_lines=changed,
        total_lines=baseline_lines,
        edit_ratio=ratio,
        contract_mode=mode,
        contract_version=CONTRACT_VERSION_STRICT if mode == "strict" else CONTRACT_VERSION_SOFT,
        max_abs_changed_lines=max_abs_changed_lines if mode == "soft" else None,
        rewrite_ratio=rewrite_ratio if mode == "soft" else None,
        soft_over_30pct=soft_over_30pct,
        soft_over_6hunks=soft_over_6hunks,
    )


def apply_model_patch(
    *,
    source: str,
    response: str,
    spec: object,
    rtl_name: str,
    max_edit_ratio: float = DEFAULT_MAX_EDIT_RATIO,
    max_hunks: int | None = DEFAULT_MAX_HUNKS,
    total_lines: int | None = None,
    line_map: tuple[int, ...] | None = None,
    contract_mode: str = DEFAULT_CONTRACT_MODE,
    max_abs_changed_lines: int = DEFAULT_MAX_ABS_CHANGED_LINES,
    rewrite_ratio: float = DEFAULT_REWRITE_RATIO,
) -> PatchApplication:
    """完整流水线：解析 → 白名单 → 唯一匹配 → 尺寸闸门 → 接口契约。

    soft 模式下 ``max_hunks`` 不生效（块数只记录）；strict 模式沿用 v1 的 ``≤ max_hunks``。
    """
    mode = normalize_contract_mode(contract_mode)
    effective_max_hunks = max_hunks if mode == "strict" else None
    parsed = parse_patch(response, max_hunks=effective_max_hunks)
    check_target_allowed(parsed, rtl_name=rtl_name)
    application = apply_hunks(
        source,
        parsed.hunks,
        max_edit_ratio=max_edit_ratio,
        total_lines=total_lines,
        line_map=line_map,
        contract_mode=mode,
        max_abs_changed_lines=max_abs_changed_lines,
        rewrite_ratio=rewrite_ratio,
    )
    before = extract_interface(source)
    after = extract_interface(application.text)
    check_interface_unchanged(before, after)
    # 模块名不变已由上面的逐字比对保证；这里只核对端口/参数，不要求 spec.design 等于 module 名
    contract_from_spec(spec).check(after, require_design_name=False)
    return application
