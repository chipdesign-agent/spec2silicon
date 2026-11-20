"""Specification 的来源与 golden 语义守卫。

两条路径：
1. **文件路径**（Phase 3 默认）：从 ``examples/<design>/spec.yaml`` 读取，真实、可审计；
2. **LLM 生成**（Phase 4 起）：由结构化输出校验后得到 ``DesignSpec``。

无论哪条路径，FIFO 的 golden 语义都必须与 ``AGENTS.md`` 一致：
FR-001..FR-009 与 CC-001..CC-010 必须齐全，参数固定 DATA_WIDTH=8 / DEPTH=16。
缺条目即拒绝，不允许 Agent 自行改写规格。
"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import ValidationError

from app.errors import ChipDesignError, SpecValidationError
from app.models.specification import DesignSpec

FIFO_REQUIREMENT_IDS: tuple[str, ...] = tuple(f"FR-{i:03d}" for i in range(1, 10))
FIFO_CORNER_IDS: tuple[str, ...] = tuple(f"CC-{i:03d}" for i in range(1, 11))
FIFO_GOLDEN_PARAMETERS: dict[str, int] = {"DATA_WIDTH": 8, "DEPTH": 16}


def load_spec_yaml(path: Path | str) -> DesignSpec:
    """读取并校验 ``spec.yaml``。解析/校验失败一律抛 ``SpecValidationError``。"""
    spec_path = Path(path).expanduser()
    if not spec_path.is_file():
        raise SpecValidationError("spec 文件不存在", path=str(spec_path))
    try:
        payload = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise SpecValidationError(
            "spec.yaml 解析失败", path=str(spec_path), error=str(exc)
        ) from exc
    if not isinstance(payload, dict):
        raise SpecValidationError("spec.yaml 顶层必须是映射", path=str(spec_path))
    try:
        return DesignSpec.model_validate(payload)
    except ValidationError as exc:
        raise SpecValidationError(
            "spec 未通过结构化校验", path=str(spec_path), errors=exc.error_count()
        ) from exc


def design_label(example_dir: Path | str, spec_path: Path | str | None) -> str:
    """产物命名用的设计名：优先 ``spec.design``，取不到用样本目录名。

    只有一个来源：命令行（``scripts/run_workflow.py``）与 API worker 都用它，
    否则非 FIFO 样本的 artifact 名字会带错误的 ``fifo_`` 前缀（历史上 worker 恒传
    ``design="fifo"``），既误导审计又白占名字长度。

    ``load_spec_yaml`` 的任何失败路径都抛 ``SpecValidationError``（``ChipDesignError``
    子类），所以必须按 ``ChipDesignError`` 捕获：只捕 ``OSError/ValueError`` 会让
    回退分支变成死代码，一个坏 spec 就把整次 run 打死在命名阶段。
    名字里的非法字符由 ``cocotb_runner.artifact_name`` 统一净化，这里不改写。
    """
    if spec_path is not None:
        try:
            return str(load_spec_yaml(spec_path).design)
        except ChipDesignError:
            pass
    return Path(example_dir).name or "design"


def validate_fifo_golden(spec: DesignSpec) -> None:
    """校验 FIFO golden 语义完整性（只对 ``design == 'fifo'`` 生效）。"""
    if spec.design != "fifo":
        return

    missing_requirements = [
        rid
        for rid in FIFO_REQUIREMENT_IDS
        if rid not in {r.id for r in spec.functional_requirements}
    ]
    missing_corners = [
        cid for cid in FIFO_CORNER_IDS if cid not in {c.id for c in spec.corner_cases}
    ]
    wrong_parameters = {
        key: value
        for key, value in FIFO_GOLDEN_PARAMETERS.items()
        if spec.parameters.get(key) != value
    }
    if missing_requirements or missing_corners or wrong_parameters:
        raise SpecValidationError(
            "FIFO golden 语义不完整（不得由 Agent 自行改写）",
            design=spec.design,
            missing_requirements=missing_requirements,
            missing_corners=missing_corners,
            wrong_parameters=wrong_parameters,
        )