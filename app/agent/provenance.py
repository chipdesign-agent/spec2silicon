"""LLM 产物来源的诚实标注（Phase 3.5 E3，Phase 4 前置）。

为什么要单独一个模块：``replay`` 回放出来的 Spec / RTL / Debug 建议与 ``live``
实时生成的结果**长得一模一样**。如果报告不写来源，"回放"就会被当成"模型实时推理"，
这是继"伪造仿真结果"之后的第二种伪造。

本模块只做两件事，不含任何 LLM 业务逻辑：

* :func:`probe_llm_configuration` —— 从环境变量读出模式与凭据是否齐备；
  缺什么就报 ``NOT_CONFIGURED``（不猜、不降级、不把回放说成 live）。凭据只报
  "有没有"，**从不读取、回显或记录其值**（红线 7）。
* :class:`LLMProvenance` —— 单次调用的来源标签，写进报告 / 日志 / CLI；
  :meth:`LLMProvenance.require_live` 把"只有 live 才能声称 live"变成代码约束。

注意：本模块只做判定与标注，不发起任何网络请求；真正的客户端在 Phase 4。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from app.errors import LLMUnavailableError
from app.models.enums import LLMConfigStatus, LLMMode

#: 模式开关：live / record / replay
ENV_MODE = "LLM_MODE"
#: 凭据与端点（只读存在性，不读值）
ENV_API_KEY = "LLM_API_KEY"
ENV_BASE_URL = "LLM_BASE_URL"
ENV_MODEL = "LLM_MODEL"
#: replay 的录制目录（回放必须有来源，否则无法审计）
ENV_RECORD_DIR = "LLM_RECORD_DIR"

MODE_LABELS: dict[LLMMode, str] = {
    LLMMode.LIVE: "LLM_MODE=live（实时调用模型）",
    LLMMode.RECORD: "LLM_MODE=record（实时调用并把响应落盘录制）",
    LLMMode.REPLAY: "LLM_MODE=replay（回放录制结果，非实时推理）",
}


def _text(env: Mapping[str, str], key: str) -> str:
    return (env.get(key) or "").strip()


def _present(env: Mapping[str, str], key: str) -> bool:
    """只判断"非空"，绝不把值带出去。"""
    return bool(_text(env, key))


@dataclass(frozen=True)
class LLMProvenance:
    """一次模型调用的来源标签（不可变，随产物一起存档）。"""

    mode: LLMMode
    client: str
    model: str | None = None
    recording: str | None = None
    """replay 模式下指向录制来源（文件/目录），用于审计"这是谁的输出"。"""
    source: str | None = None
    revision: int | None = None

    def __post_init__(self) -> None:
        if not self.client:
            raise ValueError("LLMProvenance.client 不能为空")
        if self.mode is LLMMode.REPLAY and not self.recording:
            raise ValueError("replay 产物必须标注录制来源，否则与 live 结果无法区分")

    @property
    def is_live(self) -> bool:
        return self.mode is LLMMode.LIVE

    @property
    def is_replay(self) -> bool:
        return self.mode is LLMMode.REPLAY

    def label(self) -> str:
        """一句话标签，报告与 CLI 直接用这一份措辞。"""
        base = MODE_LABELS[self.mode]
        if self.is_replay:
            return f"{base}；录制来源：{self.recording}"
        if self.mode is LLMMode.RECORD and self.recording:
            return f"{base}；录制目录：{self.recording}"
        if self.source and self.revision is not None:
            return f"{base} · {self.source} · {self.client} · {self.model} · rev {self.revision}"
        return base

    def render(self) -> str:
        """Markdown 行（写进 ACCEPTANCE/运行报告）。"""
        client = f"client={self.client}"
        if self.model:
            client += f", model={self.model}"
        return f"- 模型来源：{self.label()}（{client}）"

    def as_dict(self) -> dict[str, str]:
        payload = {
            "llm_mode": self.mode.value,
            "llm_client": self.client,
            "llm_label": self.label(),
        }
        if self.model:
            payload["llm_model"] = self.model
        if self.recording:
            payload["llm_recording"] = self.recording
        return payload

    def require_live(self, *, purpose: str) -> None:
        """声称"模型实时生成了 X"之前必须先过这一关。"""
        if self.is_live:
            return
        raise LLMUnavailableError(
            f"{purpose} 需要 LLM_MODE=live；当前为 {self.mode.value}，"
            "录制/回放结果不得当作实时推理结论",
            llm_mode=self.mode.value,
            recording=self.recording,
        )


@dataclass(frozen=True)
class LLMConfigProbe:
    """一次配置探测的结论（用于启动自检、CLI 冒烟、报告首页）。"""

    status: LLMConfigStatus
    mode: LLMMode | None
    missing: tuple[str, ...]
    detail: str
    provenance: LLMProvenance | None = None

    @property
    def usable(self) -> bool:
        return self.status is LLMConfigStatus.OK

    def describe(self) -> str:
        if self.usable and self.provenance is not None:
            return f"{self.status.value}：{self.provenance.label()}"
        missing = "、".join(self.missing) if self.missing else "（无缺失变量，问题见说明）"
        return f"{self.status.value}：{self.detail}｜缺失：{missing}"

    def as_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "status": self.status.value,
            "mode": self.mode.value if self.mode else None,
            "missing": list(self.missing),
            "detail": self.detail,
        }
        if self.provenance is not None:
            payload["provenance"] = self.provenance.as_dict()
        return payload


def _not_configured(
    detail: str,
    *,
    mode: LLMMode | None = None,
    missing: tuple[str, ...] = (),
) -> LLMConfigProbe:
    return LLMConfigProbe(
        status=LLMConfigStatus.NOT_CONFIGURED, mode=mode, missing=missing, detail=detail
    )


def probe_llm_configuration(
    env: Mapping[str, str], *, record_dir: Path | str | None = None
) -> LLMConfigProbe:
    """读取环境变量并给出可用性结论；任何不确定都返回 ``NOT_CONFIGURED``。

    ``record_dir`` 可覆盖 ``LLM_RECORD_DIR``（测试用），只用于检查回放来源是否存在。
    """
    raw_mode = _text(env, ENV_MODE).lower()
    if not raw_mode:
        return _not_configured(
            "未声明 LLM_MODE；本模块不提供默认值，避免把回放结果当成实时推理",
            missing=(ENV_MODE,),
        )
    try:
        mode = LLMMode(raw_mode)
    except ValueError:
        return _not_configured(
            f"LLM_MODE={raw_mode!r} 非法：只允许 live / record / replay（区分大小写之外不做容错）"
        )

    if mode in (LLMMode.LIVE, LLMMode.RECORD):
        missing = tuple(
            key for key in (ENV_API_KEY, ENV_MODEL) if not _present(env, key)
        )
        if missing:
            return _not_configured(
                f"{mode.value} 模式需要真实凭据与模型名；缺失时不得自动降级为 replay",
                mode=mode,
                missing=missing,
            )
        client = (
            "openai-compatible" if _present(env, ENV_BASE_URL) else "openai-compatible:默认端点"
        )
        return LLMConfigProbe(
            status=LLMConfigStatus.OK,
            mode=mode,
            missing=(),
            detail=f"{mode.value} 所需配置齐备（凭据只检查存在性，不读取其值）",
            provenance=LLMProvenance(mode=mode, client=client, model=_text(env, ENV_MODEL)),
        )

    raw_dir = str(record_dir) if record_dir is not None else _text(env, ENV_RECORD_DIR)
    if not raw_dir:
        return _not_configured(
            "replay 必须指明录制来源（LLM_RECORD_DIR），否则无法审计回放内容出自哪次录制",
            mode=mode,
            missing=(ENV_RECORD_DIR,),
        )
    if not Path(raw_dir).expanduser().is_dir():
        return _not_configured(
            f"replay 录制目录不存在：{raw_dir}",
            mode=mode,
            missing=(ENV_RECORD_DIR,),
        )
    return LLMConfigProbe(
        status=LLMConfigStatus.OK,
        mode=mode,
        missing=(),
        detail="replay 录制来源存在（本模块不解析录制内容，Phase 4 负责对齐输入指纹）",
        provenance=LLMProvenance(
            mode=mode, client="recorded", model=_text(env, ENV_MODEL) or None, recording=raw_dir
        ),
    )