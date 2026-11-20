"""v2 模型装配：独立的录制命名空间，绝不与旧 FIFO 录制混用。

为什么必须隔离：录制按"输入提示词指纹"索引，而 v2 的提示词模板与旧模板不同；
把两者写进同一个目录，replay 会读到语义不匹配的响应，或者旧流程复用 v2 的录制。
因此 record / replay 一律落在 ``<base>/v2``，且 replay 目录缺失时显式失败——
不联网、不回退到旧录制、也不偷偷用实时推理兜底。
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from app.agent.llm_factory import LLMSelection, build_llm
from app.agent.provenance import ENV_MODE, ENV_RECORD_DIR, probe_llm_configuration
from app.errors import ConfigurationError, LLMUnavailableError
from app.models.enums import LLMMode

#: v2 录制子目录名；与本模块同名的常量是唯一来源
V2_RECORD_NAMESPACE = "v2"


def resolve_v2_record_dir(base: Path | str) -> Path:
    """把用户给的录制根目录映射到 v2 命名空间（不创建目录）。"""
    text = str(base).strip()
    if not text or text in {".", "./"}:
        raise ConfigurationError("v2 录制目录不能为空（LLM_RECORD_DIR 或 record_dir）")
    return Path(text).expanduser() / V2_RECORD_NAMESPACE


def build_v2_llm(
    env: Mapping[str, str],
    *,
    record_dir: Path | str | None = None,
    opener: object | None = None,
) -> LLMSelection:
    """按 ``LLM_MODE`` 装配 v2 客户端；replay 只认 ``<base>/v2``。"""
    raw_mode = (env.get(ENV_MODE) or "").strip().lower()
    if raw_mode not in {mode.value for mode in LLMMode}:
        probe = probe_llm_configuration(env, record_dir=record_dir)
        raise LLMUnavailableError(
            probe.describe(),
            status=probe.status.value,
            missing=list(probe.missing),
            detail=probe.detail,
        )
    mode = LLMMode(raw_mode)
    if mode is LLMMode.LIVE:
        return build_llm(env, opener=opener)

    base = record_dir if record_dir is not None else (env.get(ENV_RECORD_DIR) or "")
    if not str(base).strip():
        raise LLMUnavailableError(
            "record / replay 必须指明录制根目录（LLM_RECORD_DIR 或 record_dir）",
            missing=[ENV_RECORD_DIR],
        )
    namespaced = resolve_v2_record_dir(base)
    if mode is LLMMode.REPLAY and not namespaced.is_dir():
        raise LLMUnavailableError(
            "v2 replay 的录制命名空间不存在；不联网、也不回退到旧 FIFO 录制",
            record_dir=str(namespaced),
        )
    return build_llm(env, record_dir=namespaced, opener=opener)
