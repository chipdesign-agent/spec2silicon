"""按环境变量装配 LLM 客户端，并给出与之一致的来源标签（Phase 4）。

装配只有三条路，没有第四条：

* ``live``   → :class:`~app.agent.llm_transport.HttpChatClient`
* ``record`` → 上面的客户端 + :class:`~app.agent.recording.RecordingClient`（必须给录制目录）
* ``replay`` → :class:`~app.agent.recording.ReplayClient`（绝不联网）

配置不齐一律抛 :class:`~app.errors.LLMUnavailableError`（携带 ``NOT_CONFIGURED`` 结论），
**不做任何降级**：把回放结果当实时推理，与伪造仿真结果是同一性质的问题。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from app.agent.llm import StructuredLLM
from app.agent.llm_transport import (
    DEFAULT_BASE_URL,
    DEFAULT_MAX_TOKENS,
    ENV_MAX_TOKENS,
    Endpoint,
    HttpChatClient,
    resolve_timeout_s,
)
from app.agent.provenance import (
    ENV_API_KEY,
    ENV_BASE_URL,
    ENV_MODEL,
    ENV_RECORD_DIR,
    LLMConfigProbe,
    LLMProvenance,
    probe_llm_configuration,
)
from app.agent.recording import RecordingClient, ReplayClient
from app.errors import ConfigurationError, LLMUnavailableError
from app.models.enums import LLMConfigStatus, LLMMode
from app.security.llm_endpoint import EndpointPolicy


def _text(env: Mapping[str, str], key: str) -> str:
    return (env.get(key) or "").strip()


def _max_tokens(env: Mapping[str, str]) -> int:
    """解析输出上限；未设置用默认值，非法值直接报配置错误（不猜）。"""
    raw = _text(env, ENV_MAX_TOKENS)
    if not raw:
        return DEFAULT_MAX_TOKENS
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(
            f"{ENV_MAX_TOKENS} 必须是正整数", value=raw
        ) from exc
    if value < 1:
        raise ConfigurationError(f"{ENV_MAX_TOKENS} 必须 >= 1", value=value)
    return value


@dataclass(frozen=True)
class LLMSelection:
    """一次装配的产物：客户端 + 来源标签 + 配置探测结论。"""

    client: StructuredLLM
    provenance: LLMProvenance
    probe: LLMConfigProbe

    @property
    def mode(self) -> LLMMode:
        return self.provenance.mode

    @property
    def max_tokens(self) -> int | None:
        """实际使用的输出上限：live/record 为本次预算，replay 为录制里记录的值。"""
        value = getattr(self.client, "max_tokens", None)
        return value if isinstance(value, int) else None

    @property
    def timeout_s(self) -> float | None:
        """实际使用的 HTTP 读超时（秒）：live/record 为本次值，replay 为录制里记录的值。"""
        value = getattr(self.client, "timeout_s", None)
        return float(value) if isinstance(value, (int, float)) else None

    @property
    def elapsed_s(self) -> float | None:
        """本次装配内累计的模型调用耗时（秒）：live/record 为真实墙钟，replay 为录制值。

        任一次调用缺字段（旧录制）就返回 None：不让未知耗时被当成 0。
        """
        value = getattr(self.client, "elapsed_s", None)
        return float(value) if isinstance(value, (int, float)) else None

    def describe(self) -> str:
        return self.provenance.label()


def selected_llm(client: StructuredLLM, *, source: str | None = None, revision: int | None = None) -> LLMSelection:
    """将已被工作区授权的模型装配为既有工作流契约，不接触凭据。"""
    metadata = getattr(client, "source", {})
    provenance = LLMProvenance(LLMMode.LIVE, client.name, model=client.model,
                               source=source or metadata.get("source"), revision=revision or metadata.get("revision"))
    return LLMSelection(client, provenance, LLMConfigProbe(LLMConfigStatus.OK, LLMMode.LIVE, (),
                                                          "approved workspace model", provenance))


def _http_client(env: Mapping[str, str], model: str, opener: object | None) -> HttpChatClient:
    endpoint = Endpoint(
        base_url=_text(env, ENV_BASE_URL) or DEFAULT_BASE_URL,
        api_key=_text(env, ENV_API_KEY),
        model=model,
        timeout_s=resolve_timeout_s(env),
        policy=EndpointPolicy.from_env(env),
    )
    return HttpChatClient(endpoint, max_tokens=_max_tokens(env), opener=opener)


def build_llm(
    env: Mapping[str, str],
    *,
    record_dir: Path | str | None = None,
    opener: object | None = None,
) -> LLMSelection:
    """装配客户端。``record_dir`` 覆盖 ``LLM_RECORD_DIR``（CLI 参数优先）。"""
    probe = probe_llm_configuration(env, record_dir=record_dir)
    if not probe.usable or probe.mode is None or probe.provenance is None:
        raise LLMUnavailableError(
            probe.describe(),
            status=probe.status.value,
            missing=list(probe.missing),
            detail=probe.detail,
        )

    mode = probe.mode
    model = _text(env, ENV_MODEL)
    raw_dir = record_dir if record_dir is not None else _text(env, ENV_RECORD_DIR)
    provenance = probe.provenance

    if mode is LLMMode.LIVE:
        client: StructuredLLM = _http_client(env, model, opener)
    elif mode is LLMMode.RECORD:
        if not str(raw_dir).strip():
            raise LLMUnavailableError(
                "record 模式必须指定录制目录（LLM_RECORD_DIR 或 --record-dir），"
                "否则实时调用的结果无法审计",
                missing=[ENV_RECORD_DIR],
            )
        client = RecordingClient(
            _http_client(env, model, opener), Path(str(raw_dir)), model=model
        )
        provenance = LLMProvenance(
            mode=mode, client=client.name, model=model, recording=str(raw_dir)
        )
    else:
        client = ReplayClient(Path(str(raw_dir)), model=model)
        provenance = LLMProvenance(
            mode=mode, client="recorded", model=model or None, recording=str(raw_dir)
        )

    return LLMSelection(client=client, provenance=provenance, probe=probe)
