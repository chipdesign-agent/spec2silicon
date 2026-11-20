"""RTL 设计器契约。

两个实现，契约相同，因此图与节点无需改动：

* :class:`ExistingRTLDesigner`（Phase 3）—— 把 ``examples/<design>/rtl/*.sv`` 中的真实文件
  登记为设计产物（真实文件 + 真实 checksum，不伪造"模型生成"）；
* :class:`LLMDesigner`（Phase 4）—— 调用模型生成 RTL，落盘到 ``<example>/generated/``。
  文件名带规格 digest 与 debug 轮次，**已存在就另起后缀，绝不覆盖历史版本**（红线 6）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.agent.llm import StructuredLLM
from app.agent.prompts import build_rtl_prompt
from app.errors import DesignGenerationError
from app.models.specification import DesignSpec


@dataclass(frozen=True)
class DesignProposal:
    """一次设计的产出：只是"哪个文件"，不带文件内容（内容进 Artifact Store）。"""

    rtl_relpath: str
    source: str
    rationale: str = ""


class RTLDesigner(Protocol):
    """设计器契约：给定规格与 debug 轮次，返回一个可仿真的 RTL 相对路径。"""

    def design(self, *, spec: DesignSpec, debug_round: int) -> DesignProposal: ...


class ExistingRTLDesigner:
    """使用示例目录中已存在的 RTL 文件（Phase 3 的确定性设计器）。"""

    def __init__(self, example_dir: Path | str, rtl_relpath: str, *, rationale: str = "") -> None:
        self._example_dir = Path(example_dir).expanduser().resolve()
        self._rtl_relpath = rtl_relpath
        self._rationale = rationale or f"复用示例目录中的既有 RTL：{rtl_relpath}"

    @property
    def rtl_relpath(self) -> str:
        return self._rtl_relpath

    def design(self, *, spec: DesignSpec, debug_round: int) -> DesignProposal:
        candidate = (self._example_dir / self._rtl_relpath).resolve()
        if not candidate.is_relative_to(self._example_dir):
            raise DesignGenerationError(
                "RTL 路径越出示例目录",
                design=spec.design,
                rtl_relpath=self._rtl_relpath,
            )
        if not candidate.is_file():
            raise DesignGenerationError(
                "RTL 文件不存在",
                design=spec.design,
                rtl_relpath=self._rtl_relpath,
                path=str(candidate),
            )
        return DesignProposal(
            rtl_relpath=self._rtl_relpath,
            source="existing-file",
            rationale=f"{self._rationale}（debug_round={debug_round}）",
        )


# --------------------------------------------------------------------------- LLM 设计器

_SV_BLOCK = re.compile(
    r"```[ \t]*(?:systemverilog|sv|verilog)?[ \t]*\r?\n(.*?)```",
    re.DOTALL | re.IGNORECASE,
)
_PLACEHOLDER = re.compile(r"\b(TODO|FIXME|TBD)\b")


def extract_systemverilog(raw: str, *, design: str = "") -> str:
    """从模型输出里取出唯一的 SystemVerilog 代码块。

    宁严不宽：没有代码块、多个代码块、占位符、缺少 module/endmodule 都直接报错——
    把解释文字当 RTL 存下来，后面只会得到莫名其妙的编译错误。
    """
    blocks = [match.group(1) for match in _SV_BLOCK.finditer(raw or "")]
    if not blocks:
        raise DesignGenerationError(
            "模型输出里没有代码块（拒绝把解释文字当作 RTL）", chars=len(raw or "")
        )
    if len(blocks) > 1:
        raise DesignGenerationError(
            "模型输出了多个代码块，无法判断哪一个是最终 RTL", blocks=len(blocks)
        )
    code = blocks[0].strip()
    if not code:
        raise DesignGenerationError("代码块为空")
    placeholder = _PLACEHOLDER.search(code)
    if placeholder is not None:
        raise DesignGenerationError(
            "RTL 里出现占位符，拒绝入库（红线 3）", marker=placeholder.group(0)
        )
    if "endmodule" not in code or not re.search(r"\bmodule\b", code):
        raise DesignGenerationError("代码块不是完整模块（缺 module/endmodule）")
    if design and not re.search(rf"\bmodule\s+{re.escape(design)}\b", code):
        raise DesignGenerationError("模块名与规格不一致", design=design)
    return code + "\n"


def write_once_versioned(directory: Path, filename: str, text: str) -> Path:
    """独占创建：同名文件已存在就换 ``_v2``、``_v3``……绝不覆盖（红线 6）。

    设计和 Debug 两条链路共用这一处实现，保证“历史版本只增不改”。
    """
    stem, suffix = Path(filename).stem, Path(filename).suffix
    for attempt in range(1, 100):
        name = filename if attempt == 1 else f"{stem}_v{attempt}{suffix}"
        candidate = directory / name
        try:
            with candidate.open("x", encoding="utf-8") as handle:
                handle.write(text)
        except FileExistsError:
            continue
        return candidate
    raise DesignGenerationError("同名 RTL 版本过多，拒绝继续写入", filename=filename)


class LLMDesigner:
    """调用模型产出 RTL；写入 ``<example_dir>/generated/``，write-once。"""

    def __init__(
        self,
        example_dir: Path | str,
        llm: StructuredLLM,
        *,
        subdir: str = "generated",
    ) -> None:
        self._example_dir = Path(example_dir).expanduser().resolve()
        self._llm = llm
        self._subdir = subdir

    def design(self, *, spec: DesignSpec, debug_round: int) -> DesignProposal:
        rendered = build_rtl_prompt(spec)
        raw = self._llm.generate(prompt=rendered.text, hint="")
        code = extract_systemverilog(raw, design=spec.design)

        out_dir = (self._example_dir / self._subdir).resolve()
        if not out_dir.is_relative_to(self._example_dir):
            raise DesignGenerationError("生成目录越出示例目录", subdir=self._subdir)
        out_dir.mkdir(parents=True, exist_ok=True)
        digest = spec.digest().split(":", 1)[-1][:12]
        path = self._write_once(out_dir, f"{spec.design}_{digest}_r{debug_round}.sv", code)
        return DesignProposal(
            rtl_relpath=path.relative_to(self._example_dir).as_posix(),
            source=f"llm:{getattr(self._llm, 'name', 'unknown')}",
            rationale=(
                f"模型生成（debug_round={debug_round}，{len(code)} 字符；"
                f"{rendered.finding_summary()}）"
            ),
        )

    @staticmethod
    def _write_once(directory: Path, filename: str, code: str) -> Path:
        """兼容旧调用点；实际逻辑在 :func:`write_once_versioned`。"""
        return write_once_versioned(directory, filename, code)