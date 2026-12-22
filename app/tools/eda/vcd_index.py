"""服务端 VCD 索引与窗口采样。

只读**已发布且已复验摘要**的波形字节：本模块不打开工作区文件、不访问对象存储，
调用方必须传入 :meth:`app.storage.unified_artifacts.UnifiedArtifactBytes.read_verified`
的结果（或 ``RunManifestStore.read_stage_artifact`` 返回的同一份字节）。

支持的写法：Verilator ``VerilatedVcd`` 实际产出的子集——``$version`` /
``$timescale`` / ``$scope`` / ``$upscope`` / ``$var`` / ``$enddefinitions`` 头部，
位宽与初始值随行声明；数据段为 ``#`` 时间戳 + 单比特无空格写法（``1"``）+
向量与实数的空格写法（``b00000000 &``、``r1.5 :``）。``$dumpvars`` / ``$dumpall``
/ ``$dumpports`` 历史块在本项目的真实产物里从未出现，遇到即报错，不猜测其时间归属。

时间口径（不得放宽）：

* 所有 ``time`` 都是 VCD 原始时间单位，直接来自 ``#`` 行；
* ``$timescale`` 只按文件声明换算成飞秒，缺失或写法不认识时保持 ``None``，
  绝不假设 ``1ns``，也不按采样周期反推；
* 不提供 cycle → 时间的锚点：仿真失败 cycle 与波形时间的对应关系在本项目
  尚未经工具侧验证，因此只暴露原始时间轴；
* 窗口起点状态只取原始流里严格早于 ``start_time`` 的最后一次跳变，
  没有就报 ``unknown``，不补 ``0``、不补 ``x``。
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Literal

from app.errors import WaveformError
from app.tools.eda.job_simulation import WAVEFORM_LIMIT

#: 单次索引/采样的输入上限；与登记仿真发布波形的上限一致。
MAX_INDEX_BYTES = WAVEFORM_LIMIT
#: 信号、层级与窗口点的硬预算；超限只标注截断，不静默丢点。
MAX_SIGNALS = 4096
MAX_SCOPES = 256
MAX_SCOPE_DEPTH = 32
MAX_PATH_CHARS = 512
MAX_NAME_CHARS = 256
MAX_POINTS = 200_000

Radix = Literal["single", "binary", "real"]
_SINGLE = frozenset("01xXzZ")
_BINARY = frozenset("01xXzZ")
_REAL = re.compile(r"^[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$")
_SYMBOL = re.compile(r"^[!-~]+$")
#: Verilator 头部会出现 ``$rootio`` 这类以 ``$`` 开头的名字，因此名字字符集与
#: ``$`` 关键字要区分开：关键字必须是下面枚举的那些。
_KEYWORDS = frozenset(
    {
        "$date",
        "$comment",
        "$version",
        "$timescale",
        "$scope",
        "$upscope",
        "$var",
        "$enddefinitions",
        "$dumpvars",
        "$dumpall",
        "$dumplite",
        "$dumpports",
        "$dumpoff",
        "$dumpon",
        "$end",
    }
)
_SIZED_KINDS = frozenset({"wire", "reg", "tri", "triand", "trior", "trireg", "vectored", "extension", "event"})
_UNSIZED_KINDS = frozenset({"real", "realtime", "parameter", "string", "supervar"})
_VAR_KINDS = _SIZED_KINDS | _UNSIZED_KINDS
_BLOCK_KINDS = frozenset({"$date", "$comment", "$version"})
_UNIT_FS = {"fs": 1, "ps": 10**3, "ns": 10**6, "us": 10**9, "ms": 10**12, "s": 10**15}
_TIMESCALE = re.compile(r"^([1-9][0-9]*)\s*(fs|ps|ns|us|ms|s)$")


@dataclass(frozen=True)
class VcdSignal:
    """``$var`` 声明出的一个可观测信号；``changes`` 由索引阶段回填。"""

    symbol: str
    name: str
    path: str
    kind: str
    width: int | None
    array_range: str | None
    initial: str | None
    changes: int = 0


@dataclass(frozen=True)
class VcdHeader:
    timescale: str | None
    time_unit: str | None
    time_unit_fs: int | None
    signals: tuple[VcdSignal, ...]
    scopes: int


@dataclass(frozen=True)
class VcdChange:
    time: int
    symbol: str
    value: str
    radix: Radix


@dataclass(frozen=True)
class VcdIndex:
    header: VcdHeader
    change_count: int
    first_time: int | None
    last_time: int | None
    signals_truncated: bool
    never_changed: tuple[str, ...]


@dataclass(frozen=True)
class VcdSample:
    """窗口起点处该信号的状态。

    ``source``：``stream`` 表示来自严格早于 ``start_time`` 的真实跳变，``header``
    表示来自 ``$var`` 声明随行的初始值，``unknown`` 表示原始字节里没有该信号的任何值。
    """

    symbol: str
    value: str | None
    radix: Radix | None
    last_time: int | None
    source: Literal["stream", "header", "unknown"]


@dataclass(frozen=True)
class VcdWindow:
    start_time: int
    end_time: int
    points: tuple[VcdChange, ...]
    total_points: int
    starts: tuple[VcdSample, ...]
    truncated: bool


def index_waveform(data: bytes) -> VcdIndex:
    """扫描一遍波形，给出信号清单、精确跳变数与真实时间范围。"""
    header, body = _split(data)
    parsed = _parse_header(header)
    counts = {signal.symbol: 0 for signal in parsed.signals}
    total = 0
    first_time: int | None = None
    last_time: int | None = None
    for change in _iter_changes(body, set(counts)):
        counts[change.symbol] += 1
        total += 1
        first_time = change.time if first_time is None else min(first_time, change.time)
        last_time = change.time if last_time is None else max(last_time, change.time)
    signals = tuple(replace(signal, changes=counts[signal.symbol]) for signal in parsed.signals)
    return VcdIndex(
        header=replace(parsed, signals=signals),
        change_count=total,
        first_time=first_time,
        last_time=last_time,
        signals_truncated=len(parsed.signals) >= MAX_SIGNALS,
        never_changed=tuple(signal.symbol for signal in signals if not signal.changes),
    )


def sample_waveform(
    data: bytes,
    *,
    start_time: int,
    end_time: int,
    symbols: tuple[str, ...] | None = None,
    max_points: int = MAX_POINTS,
) -> VcdWindow:
    """按原始时间窗取样，并给出窗口起点的已知状态。

    ``total_points`` 是窗口内的**精确**跳变数；超过 ``max_points`` 时
    ``truncated`` 为真且只保留前 ``max_points`` 个点——不抽稀、不补点，
    由调用方收窄窗口后重新请求。
    """
    if not 0 <= start_time <= end_time:
        raise WaveformError("采样窗口时间区间非法", start_time=start_time, end_time=end_time)
    if not 1 <= max_points <= MAX_POINTS:
        raise WaveformError("采样点数预算非法", max_points=max_points, limit=MAX_POINTS)
    header, body = _split(data)
    parsed = _parse_header(header)
    declared = {signal.symbol for signal in parsed.signals}
    if symbols is None:
        selected = tuple(signal.symbol for signal in parsed.signals)
    else:
        if len(set(symbols)) != len(symbols):
            raise WaveformError("请求的波形标识符重复")
        if unknown := sorted(set(symbols) - declared):
            raise WaveformError("请求的波形标识符未在 $var 段声明", symbols=unknown[:8])
        selected = symbols
    wanted = set(selected)
    initial = {signal.symbol: signal.initial for signal in parsed.signals}
    latest: dict[str, VcdChange] = {}
    points: list[VcdChange] = []
    total = 0
    for change in _iter_changes(body, declared):
        if change.symbol not in wanted:
            continue
        if change.time < start_time:
            latest[change.symbol] = change
            continue
        if change.time > end_time:
            break
        total += 1
        if len(points) < max_points:
            points.append(change)
    starts = []
    for symbol in selected:
        last = latest.get(symbol)
        if last is not None:
            starts.append(VcdSample(symbol, last.value, last.radix, last.time, "stream"))
            continue
        declared_initial = initial.get(symbol)
        if declared_initial is not None:
            starts.append(VcdSample(symbol, declared_initial, _initial_radix(declared_initial), None, "header"))
            continue
        starts.append(VcdSample(symbol, None, None, None, "unknown"))
    return VcdWindow(
        start_time=start_time,
        end_time=end_time,
        points=tuple(points),
        total_points=total,
        starts=tuple(starts),
        truncated=total > len(points),
    )


def _initial_radix(value: str) -> Radix:
    if value.startswith(("b", "B")):
        return "binary"
    if value.startswith(("r", "R")) and _REAL.match(value[1:]):
        return "real"
    return "single" if len(value) == 1 and value in _SINGLE else "binary"


def _split(data: bytes) -> tuple[str, str]:
    """切出 ``$enddefinitions`` 前后的两段，并守住字节预算。"""
    if not 0 < len(data) <= MAX_INDEX_BYTES:
        raise WaveformError("波形字节缺失或超过索引预算", size_bytes=len(data), limit=MAX_INDEX_BYTES)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise WaveformError("波形不是 UTF-8 文本，拒绝按字节猜测") from exc
    if "\x00" in text:
        raise WaveformError("波形包含空字节")
    head, found, tail = text.partition("$enddefinitions")
    if not found:
        raise WaveformError("波形缺少 $enddefinitions")
    close, found, body = tail.partition("$end")
    if not found or close.strip():
        raise WaveformError("$enddefinitions 未以 $end 结束")
    if "$enddefinitions" in body:
        raise WaveformError("波形出现多个 $enddefinitions")
    return head, body


def _parse_header(header: str) -> VcdHeader:
    tokens = header.split()
    index = 0
    stack: list[str] = []
    timescale: str | None = None
    signals: list[VcdSignal] = []
    seen: dict[str, tuple[str, int | None]] = {}
    seen_paths: set[str] = set()
    scopes = 0

    def expect_end() -> None:
        nonlocal index
        if index >= len(tokens) or tokens[index] != "$end":
            raise WaveformError("波形头部块缺少 $end")
        index += 1

    def take_block() -> str:
        """跳过 ``$date`` / ``$comment`` / ``$version`` 正文，只吃掉到 ``$end`` 的 token。"""
        nonlocal index
        pieces = []
        while index < len(tokens) and tokens[index] != "$end":
            pieces.append(tokens[index])
            index += 1
        expect_end()
        return " ".join(pieces)

    while index < len(tokens):
        keyword = tokens[index]
        index += 1
        if keyword in _BLOCK_KINDS:
            take_block()
            continue
        if keyword == "$timescale":
            if timescale is not None:
                raise WaveformError("波形声明了多个 $timescale")
            values = []
            while index < len(tokens) and tokens[index] != "$end":
                values.append(tokens[index])
                index += 1
            expect_end()
            if not 1 <= len(values) <= 2:
                raise WaveformError("$timescale 写法无法识别", value=" ".join(values))
            timescale = " ".join(values)
            continue
        if keyword == "$scope":
            if index + 1 >= len(tokens) or tokens[index] != "module":
                raise WaveformError("只支持 module 作用域")
            name = tokens[index + 1]
            index += 2
            expect_end()
            if len(stack) >= MAX_SCOPE_DEPTH:
                raise WaveformError("波形层级过深", depth=len(stack))
            if not name or len(name) > MAX_NAME_CHARS:
                raise WaveformError("作用域名缺失或过长")
            stack.append(name)
            scopes += 1
            if scopes > MAX_SCOPES:
                raise WaveformError("波形作用域数量超过预算", limit=MAX_SCOPES)
            continue
        if keyword == "$upscope":
            expect_end()
            if not stack:
                raise WaveformError("$upscope 没有配对的 $scope")
            stack.pop()
            continue
        if keyword != "$var":
            raise WaveformError("波形头部出现未知关键字", keyword=keyword)
        if index + 3 >= len(tokens):
            raise WaveformError("$var 声明不完整")
        kind, size, symbol, name = tokens[index], tokens[index + 1], tokens[index + 2], tokens[index + 3]
        index += 4
        if kind not in _VAR_KINDS:
            raise WaveformError("不支持的 $var 类型", kind=kind)
        if not _SYMBOL.fullmatch(symbol) or symbol in _KEYWORDS:
            raise WaveformError("波形标识符非法")
        if len(signals) >= MAX_SIGNALS:
            raise WaveformError("波形信号数量超过索引预算", limit=MAX_SIGNALS)
        if not name or len(name) > MAX_NAME_CHARS or name in _KEYWORDS:
            raise WaveformError("波形信号名缺失、过长或与关键字冲突")
        trail: list[str] = []
        while index < len(tokens) and tokens[index] != "$end":
            trail.append(tokens[index])
            index += 1
        expect_end()
        array = "".join(item for item in trail if item.startswith("[") or item.endswith("]"))
        initial = next(
            (item for item in reversed(trail) if not item.startswith("[") and not item.endswith("]")),
            None,
        )
        if any(item in _KEYWORDS for item in trail):
            raise WaveformError("$var 声明混入未闭合块")
        if initial is not None and not _is_value(initial):
            raise WaveformError("$var 声明的初始值写法无法识别", value=initial[:24])
        width = _width(kind, size)
        path = ".".join((*stack, name))
        if len(path) > MAX_PATH_CHARS:
            raise WaveformError("波形信号层级路径过长", length=len(path))
        if path in seen_paths:
            raise WaveformError("波形层级路径重复", path=path)
        category = "vector" if kind in _SIZED_KINDS else ("real" if kind in {"real", "realtime"} else kind)
        signature = (category, width)
        previous = seen.get(symbol)
        if previous is not None and previous != signature:
            raise WaveformError(
                "共享标识符的波形别名声明不一致",
                symbol=symbol,
                first_category=previous[0],
                first_width=previous[1],
                category=category,
                width=width,
            )
        seen.setdefault(symbol, signature)
        seen_paths.add(path)
        signals.append(
            VcdSignal(
                symbol=symbol,
                name=name,
                path=path,
                kind=kind,
                width=width,
                array_range=array or None,
                initial=initial,
            )
        )
    if stack:
        raise WaveformError("$scope 没有配对的 $upscope")
    if not signals:
        raise WaveformError("波形没有声明任何 $var")
    unit = _TIMESCALE.fullmatch(timescale.replace(" ", "")) if timescale else None
    return VcdHeader(
        timescale=timescale,
        time_unit=None if unit is None else unit.group(2),
        time_unit_fs=None if unit is None else int(unit.group(1)) * _UNIT_FS[unit.group(2)],
        signals=tuple(signals),
        scopes=scopes,
    )


def _is_value(token: str) -> bool:
    if len(token) == 1 and token in _SINGLE:
        return True
    if token[:1] in {"b", "B"}:
        return bool(token[1:]) and all(char in _BINARY for char in token[1:])
    return bool(token[:1] in {"r", "R"} and _REAL.match(token[1:]))


def _width(kind: str, size: str) -> int | None:
    """``#``/``-`` 是“无固定位宽”（parameter、real），不是 0 位。"""
    if size in {"#", "-"}:
        if kind in _SIZED_KINDS:
            raise WaveformError("定宽信号缺少位宽", kind=kind, size=size)
        return None
    if not size.isdigit():
        raise WaveformError("波形位宽不是整数", size=size)
    width = int(size)
    if width <= 0:
        raise WaveformError("波形位宽为零", size=size)
    return width


def _iter_changes(body: str, declared: set[str]) -> Iterator[VcdChange]:
    """逐行产出跳变；``declared`` 是 ``$var`` 声明过的标识符集合。"""
    time: int | None = None
    for line in body.splitlines():
        row = line.strip()
        if not row:
            continue
        if row.startswith("#"):
            digits = row[1:].strip()
            if not digits.isdigit():
                raise WaveformError("时间戳不是非负整数", value=digits[:16])
            moment = int(digits)
            if time is not None and moment < time:
                raise WaveformError("波形时间回退", previous=time, current=moment)
            time = moment
            continue
        if row.startswith("$"):
            keyword = row.split(None, 1)[0]
            raise WaveformError("波形数据段出现本项目未支持的块，拒绝猜测其时间归属", keyword=keyword[:24])
        if time is None:
            raise WaveformError("跳变出现在第一个 # 时间戳之前")
        change = _parse_change(row, time, declared)
        if change is not None:
            yield change


def _parse_change(row: str, time: int, declared: set[str]) -> VcdChange | None:
    """单比特是 ``1"`` 无空格写法；向量与实数是 ``b0000 &`` 空格写法。"""
    head = row[0]
    if head in _SINGLE:
        symbol = row[1:]
        if not symbol or " " in symbol:
            raise WaveformError("单比特跳进行格式无法识别", line=row[:80])
        if symbol not in declared:
            raise WaveformError("波形跳变引用未声明的标识符", symbol=symbol)
        return VcdChange(time=time, symbol=symbol, value=head, radix="single")
    if head not in {"b", "B", "r", "R"}:
        raise WaveformError("不支持的波形值写法", value=row[:24])
    token, _, rest = row.partition(" ")
    parts = rest.split()
    if len(parts) != 1:
        raise WaveformError("向量跳进行格式无法识别", line=row[:80])
    symbol = parts[0]
    if symbol not in declared:
        raise WaveformError("波形跳变引用未声明的标识符", symbol=symbol)
    payload = token[1:]
    if head in {"b", "B"}:
        if not payload or any(char not in _BINARY for char in payload):
            raise WaveformError("向量跳变包含非法字符", value=token[:24])
        return VcdChange(time=time, symbol=symbol, value=payload, radix="binary")
    if not _REAL.match(payload):
        raise WaveformError("实数跳变写法无法识别", value=token[:24])
    return VcdChange(time=time, symbol=symbol, value=payload, radix="real")
