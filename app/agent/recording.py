"""record / replay：把一次模型调用变成可审计的录制文件（Phase 4）。

为什么必须落盘：``replay`` 的产物与 ``live`` 长得一模一样，只有录制文件里的
"prompt 指纹 + 模型名 + 时间"能证明它出自哪一次真实调用（见
:mod:`app.agent.provenance`）。

三条硬规则：

1. **指纹只由输入决定**：``prompt`` + ``hint`` 的 sha256。文件名就是指纹，
   因此同一输入只能对应一份录制，不存在"回放串味"。
2. **write-once**：已存在的录制绝不覆盖（红线 6）。同一输入再次录制时直接复用
   既有响应并计数，保证 ``record`` 可重复执行、不会因模型抖动改写历史。
3. **回放不猜**：录制缺失、内容被改动、模型名与当前配置不符，一律抛
   :class:`~app.errors.LLMUnavailableError`，绝不退回 live 或返回空串。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from app.agent.llm import StructuredLLM
from app.agent.usage import account_usage, empty_usage
from app.errors import ChipDesignError, LLMUnavailableError
from app.observability.logging import get_logger

logger = get_logger("agent.recording")

RECORD_VERSION = 1
#: 单个录制文件的大小上限：超过说明模型输出了异常内容，拒绝读入
MAX_RECORD_BYTES = 2 * 1024 * 1024


def sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def call_fingerprint(*, prompt: str, hint: str = "") -> str:
    """输入指纹：只覆盖 prompt 与 hint（模型名单独记录、单独校验）。"""
    payload = json.dumps(
        {"prompt": prompt or "", "hint": hint or ""}, ensure_ascii=False, sort_keys=True
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Recording:
    """一份录制的全部审计字段。"""

    fingerprint: str
    prompt_sha256: str
    hint_sha256: str
    response: str
    model: str = ""
    transport: str = ""
    recorded_at: str = ""
    version: int = RECORD_VERSION
    usage: dict[str, object] = field(default_factory=dict)
    #: 本次调用实际使用的输出上限（旧录制没有该字段，记为 None，不猜）
    max_tokens: int | None = None
    #: 本次调用的 HTTP 读超时（秒；旧录制没有该字段，记为 None，不猜）
    timeout_s: float | None = None
    #: 本次调用的实际耗时（秒，墙钟；旧录制没有该字段，记为 None，不猜）。
    #: 不参与指纹：``call_fingerprint`` 只覆盖 prompt + hint，加字段不改变历史文件名。
    elapsed_s: float | None = None
    #: 端点返回的 finish_reason（stop/length/…）；旧录制没有则为空串
    finish_reason: str = ""

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> Recording:
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMUnavailableError("录制文件不是合法 JSON（疑似被改动）") from exc
        if not isinstance(payload, dict):
            raise LLMUnavailableError("录制文件顶层必须是对象")
        required = ("fingerprint", "prompt_sha256", "response")
        missing = [key for key in required if not isinstance(payload.get(key), str)]
        if missing:
            raise LLMUnavailableError(
                "录制文件缺少必需字段（疑似被改动）", missing=missing
            )
        usage = payload.get("usage")
        raw_max = payload.get("max_tokens")
        raw_timeout = payload.get("timeout_s")
        raw_elapsed = payload.get("elapsed_s")
        return cls(
            fingerprint=payload["fingerprint"],
            prompt_sha256=payload["prompt_sha256"],
            hint_sha256=str(payload.get("hint_sha256", "")),
            response=payload["response"],
            model=str(payload.get("model", "")),
            transport=str(payload.get("transport", "")),
            recorded_at=str(payload.get("recorded_at", "")),
            version=int(payload.get("version", RECORD_VERSION)),
            usage=usage if isinstance(usage, dict) else {},
            max_tokens=(
                raw_max if isinstance(raw_max, int) and not isinstance(raw_max, bool) else None
            ),
            timeout_s=(
                float(raw_timeout)
                if isinstance(raw_timeout, (int, float)) and not isinstance(raw_timeout, bool)
                else None
            ),
            elapsed_s=(
                float(raw_elapsed)
                if isinstance(raw_elapsed, (int, float)) and not isinstance(raw_elapsed, bool)
                else None
            ),
            finish_reason=str(payload.get("finish_reason", "")),
        )


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _as_seconds(value: object) -> float | None:
    """把录制/内层客户端里的耗时统一成秒；缺失或非法即 None（不猜）。"""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _read(path: Path) -> Recording:
    size = path.stat().st_size
    if size > MAX_RECORD_BYTES:
        raise LLMUnavailableError(
            "录制文件过大，拒绝读入", path=path.name, bytes=size, limit=MAX_RECORD_BYTES
        )
    return Recording.from_json(path.read_text(encoding="utf-8"))


class RecordingClient:
    """``LLM_MODE=record``：真实调用一次，并把响应写进录制目录。"""

    name = "record"

    def __init__(
        self,
        inner: StructuredLLM,
        record_dir: Path | str,
        *,
        model: str = "",
        transport: str = "http",
    ) -> None:
        self._inner = inner
        self._dir = Path(record_dir).expanduser()
        self._dir.mkdir(parents=True, exist_ok=True)
        self._model = model
        self._transport = transport
        #: 真实调用模型写下的新录制数
        self.recorded = 0
        #: 命中既有录制、未重复调用模型的次数（record 可重复执行）
        self.reused = 0
        #: 累计用量：record 下是真实调用；命中录制时按录制里的 usage 计入
        self.total_usage: dict[str, int] = empty_usage()
        #: 累计模型调用耗时（秒）：真实调用取内层 last_elapsed_s，命中录制取录制里的值
        self.elapsed_total_s: float = 0.0
        #: 缺耗时字段的调用次数（旧录制）；>0 时 :attr:`elapsed_s` 报 None，不猜
        self.elapsed_unknown = 0

    @property
    def record_dir(self) -> Path:
        return self._dir

    @property
    def max_tokens(self) -> int | None:
        """本次真实调用使用的输出上限（来自内层 HTTP 客户端）。"""
        value = getattr(self._inner, "max_tokens", None)
        return value if isinstance(value, int) else None

    @property
    def timeout_s(self) -> float | None:
        """本次真实调用使用的 HTTP 读超时（秒；来自内层 HTTP 客户端）。"""
        value = getattr(self._inner, "timeout_s", None)
        return float(value) if isinstance(value, (int, float)) else None

    @property
    def elapsed_s(self) -> float | None:
        """累计模型调用耗时（秒）；任何一次缺字段就返回 None（旧录制按未知处理）。"""
        if self.elapsed_unknown:
            return None
        return round(self.elapsed_total_s, 3)

    def _note_elapsed(self, value: object) -> float | None:
        seconds = _as_seconds(value)
        if seconds is None:
            self.elapsed_unknown += 1
        else:
            self.elapsed_total_s += seconds
        return seconds

    def path_for(self, *, prompt: str, hint: str = "") -> Path:
        return self._dir / f"{call_fingerprint(prompt=prompt, hint=hint)}.json"

    def generate(self, *, prompt: str, hint: str = "") -> str:
        path = self.path_for(prompt=prompt, hint=hint)
        if path.is_file():
            existing = _read(path)
            if existing.prompt_sha256 != sha256_text(prompt):
                raise LLMUnavailableError(
                    "既有录制与本次 prompt 不一致（疑似被改动），拒绝复用",
                    path=path.name,
                )
            if existing.model and self._model and existing.model != self._model:
                raise LLMUnavailableError(
                    "既有录制来自另一个模型，record 不得混用",
                    path=path.name,
                    recorded_model=existing.model,
                    current_model=self._model,
                )
            self.reused += 1
            account_usage(self.total_usage, existing.usage)
            # 命中录制：这一轮没有真实调用，耗时取录制里记录的那次（缺字段则记未知）
            self._note_elapsed(existing.elapsed_s)
            logger.info(
                "recording reused",
                extra={"fingerprint": existing.fingerprint[:16], "model": existing.model},
            )
            return existing.response

        try:
            response = self._inner.generate(prompt=prompt, hint=hint)
        except ChipDesignError:
            # E1.7：端点已经计费但本次没有可用响应（如 finish_reason=length）。
            # token 必须进累计用量（批次预算按真实开销算），但不算 "calls"：
            # 录制层也不写文件（失败响应没有可回放的内容）。
            usage = getattr(self._inner, "last_usage", {}) or {}
            account_usage(self.total_usage, usage, failed=True)
            raise
        usage = getattr(self._inner, "last_usage", {}) or {}
        account_usage(self.total_usage, usage)
        elapsed = self._note_elapsed(getattr(self._inner, "last_elapsed_s", None))
        recording = Recording(
            fingerprint=path.stem,
            prompt_sha256=sha256_text(prompt),
            hint_sha256=sha256_text(hint),
            response=response,
            model=self._model,
            transport=self._transport,
            recorded_at=_now(),
            usage=usage,
            max_tokens=getattr(self._inner, "max_tokens", None),
            timeout_s=getattr(self._inner, "timeout_s", None),
            elapsed_s=elapsed,
            finish_reason=str(getattr(self._inner, "last_finish_reason", "") or ""),
        )
        try:
            with path.open("x", encoding="utf-8") as handle:
                handle.write(recording.to_json() + "\n")
        except FileExistsError:  # pragma: no cover - 并发下才会命中
            existing = _read(path)
            self.reused += 1
            return existing.response
        self.recorded += 1
        logger.info(
            "recording written",
            extra={
                "fingerprint": recording.fingerprint[:16],
                "model": recording.model,
                "chars": len(response),
            },
        )
        return response

    def describe(self) -> str:
        return (
            f"record：新写 {self.recorded} 份、复用 {self.reused} 份录制"
            f"（目录 {self._dir}）"
        )


class ReplayClient:
    """``LLM_MODE=replay``：只读录制，永不联网。"""

    name = "replay"

    def __init__(self, record_dir: Path | str, *, model: str = "") -> None:
        self._dir = Path(record_dir).expanduser()
        if not self._dir.is_dir():
            raise LLMUnavailableError(
                "replay 录制目录不存在（没有录制就没有可回放的推理）", record_dir=str(self._dir)
            )
        self._model = model
        self._available = {path.stem for path in self._dir.glob("*.json")}
        self._used: list[str] = []
        #: 回放次数（每次 generate 都 +1，含同一录制的重复回放）；与 record 的 ``reused`` 对齐，
        #: 报告里用它证明"这次运行没有联网、每个响应都来自录制"。
        self.reused = 0
        #: 回放时的用量来自录制文件（不是本次真实调用，报告里必须注明来源）
        self.total_usage: dict[str, int] = empty_usage()
        #: 录制里记录的输出上限：全部一致才上报，否则返回 None（不猜）
        self._max_tokens_seen: set[int] = set()
        self._max_tokens_unknown = 0
        #: 录制里记录的 HTTP 读超时：全部一致才上报，否则返回 None（不猜）
        self._timeout_seen: set[float] = set()
        self._timeout_unknown = 0
        #: 录制里记录的调用耗时：累计上报；任一条缺字段就整个报 None（旧录制不猜）
        self.elapsed_total_s: float = 0.0
        self.elapsed_unknown = 0

    @property
    def max_tokens(self) -> int | None:
        """录制里记录的输出上限；旧录制缺失或混用多个预算时返回 None。"""
        if self._max_tokens_unknown or len(self._max_tokens_seen) != 1:
            return None
        return next(iter(self._max_tokens_seen))

    @property
    def timeout_s(self) -> float | None:
        """录制里记录的 HTTP 读超时；旧录制缺失或混用多个值时返回 None。"""
        if self._timeout_unknown or len(self._timeout_seen) != 1:
            return None
        return next(iter(self._timeout_seen))

    @property
    def elapsed_s(self) -> float | None:
        """录制里记录的调用耗时合计（秒）；任一条缺字段就返回 None（旧录制按未知处理）。"""
        if self.elapsed_unknown:
            return None
        return round(self.elapsed_total_s, 3)

    @property
    def record_dir(self) -> Path:
        return self._dir

    @property
    def consumed(self) -> int:
        return len(self._used)

    @property
    def available(self) -> int:
        return len(self._available)

    def unused(self) -> tuple[str, ...]:
        """没被用到的录制：说明本次输入与录制不一致，报告里必须能看见。"""
        return tuple(sorted(self._available - set(self._used)))

    def generate(self, *, prompt: str, hint: str = "") -> str:
        fingerprint = call_fingerprint(prompt=prompt, hint=hint)
        path = self._dir / f"{fingerprint}.json"
        if not path.is_file():
            raise LLMUnavailableError(
                "录制中没有这次调用的响应（replay 不联网、也不降级为 live）",
                fingerprint=fingerprint[:16],
                record_dir=str(self._dir),
                available=len(self._available),
            )
        recording = _read(path)
        if recording.prompt_sha256 != sha256_text(prompt):
            raise LLMUnavailableError(
                "录制内容与当前 prompt 不一致（疑似被改动）", path=path.name
            )
        if self._model and recording.model and recording.model != self._model:
            raise LLMUnavailableError(
                "录制来自另一个模型，回放不得冒充当前模型",
                recorded_model=recording.model,
                current_model=self._model,
            )
        if fingerprint not in self._used:
            self._used.append(fingerprint)
        if recording.max_tokens is None:
            self._max_tokens_unknown += 1
        else:
            self._max_tokens_seen.add(recording.max_tokens)
        if recording.timeout_s is None:
            self._timeout_unknown += 1
        else:
            self._timeout_seen.add(recording.timeout_s)
        seconds = _as_seconds(recording.elapsed_s)
        if seconds is None:
            self.elapsed_unknown += 1
        else:
            self.elapsed_total_s += seconds
        self.reused += 1
        account_usage(self.total_usage, recording.usage)
        logger.info(
            "recording replayed",
            extra={"fingerprint": fingerprint[:16], "model": recording.model},
        )
        return recording.response

    def describe(self) -> str:
        return (
            f"replay：已回放 {self.consumed} 次、未使用录制 {len(self.unused())} 个"
            f"（目录 {self._dir}）"
        )
