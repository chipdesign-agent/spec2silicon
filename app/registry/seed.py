"""开源工具链的**声明式**首登记（D 批）。

重要边界：

* 这里只登记"应该具备什么能力"，不探测、不安装、不宣称可用：所有条目的健康
  一律从未探测的 ``UNKNOWN`` 开始；
* ``schema_digest`` 是本地声明的规范化指纹，不代表已与远端 Schema 核对；
* ``command_name`` 必须同时在部署的 ``CDA_JOB_COMMANDS`` 中登记才能真正执行，
  否则执行入口按 ``NOT_INSTALLED`` 阻塞（fail closed）；
* ``seed_defaults`` 只补齐缺失条目，不改已登记的 revision、状态或健康。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from datetime import datetime

from app.registry.models import (
    Ecosystem,
    EntryKind,
    FormalMode,
    FormalTaskRef,
    ParamKind,
    ParamSpec,
    RegistryCandidate,
    RegistryEntry,
    RegistryRevision,
    SourceKind,
    Stage,
    ToolCapability,
    Transport,
    utcnow,
)
from app.registry.store import RegistryStore
from app.security.scope import ResourceScope

#: 与 ``examples/fifo`` 增强包登记的 Formal task 对齐（登记不是证明结论）。
FIFO_FORMAL_TASKS = (
    FormalTaskRef(task_id="fifo_enhanced_safety", mode=FormalMode.PROVE),
    FormalTaskRef(task_id="fifo_enhanced_integrity", mode=FormalMode.BMC),
    FormalTaskRef(task_id="fifo_enhanced_reachability", mode=FormalMode.COVER),
)


def _digest(payload: dict[str, object]) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _revision(
    *,
    adapter: str,
    parser: str,
    command_name: str,
    capabilities: Sequence[ToolCapability],
    params: Sequence[ParamSpec] = (),
    note: str,
    created_by: str,
    now: datetime,
) -> RegistryRevision:
    payload = {
        "adapter": adapter,
        "parser": parser,
        "capabilities": [item.model_dump(mode="json") for item in capabilities],
        "params": [item.model_dump(mode="json") for item in params],
    }
    return RegistryRevision(
        revision=1,
        adapter=adapter,
        parser=parser,
        schema_digest=_digest(payload),
        command_name=command_name,
        capabilities=tuple(capabilities),
        params=tuple(params),
        note=note,
        created_by=created_by,
        created_at=now,
    )


def default_entries(
    *,
    tenant: str,
    project: str | None = None,
    created_by: str = "system:seed",
    now: datetime | None = None,
) -> tuple[tuple[RegistryEntry, RegistryRevision], ...]:
    """返回默认开源工具链的 entry+revision 声明（不触碰数据库）。"""

    moment = now or utcnow()
    scope = (
        ResourceScope.tenant_scope(tenant)
        if project is None
        else ResourceScope.project_scope(tenant, project)
    )

    def entry(
        entry_id: str,
        ecosystem: Ecosystem,
        display_name: str,
        description: str,
        priority: int = 100,
    ) -> RegistryEntry:
        return RegistryEntry(
            entry_id=entry_id,
            kind=EntryKind.TOOL,
            source_kind=SourceKind.OPEN_SOURCE,
            ecosystem=ecosystem,
            transport=Transport.DOCKER,
            scope=scope,
            display_name=display_name,
            description=description,
            priority=priority,
            created_by=created_by,
            created_at=moment,
            updated_at=moment,
        )

    verilator = entry(
        "verilator.lint",
        Ecosystem.VERILATOR,
        "Verilator lint",
        "声明：Verilator lint 能力；未探测，能否执行取决于镜像与命令登记",
    )
    verilator_rev = _revision(
        adapter="verilator",
        parser="lint-text",
        command_name="verilator_lint",
        capabilities=(
            ToolCapability(
                stage=Stage.LINT,
                native_report="verilator-lint.log",
                equivalence_class="lint-text",
            ),
        ),
        params=(
            ParamSpec(name="top", required=True, max_length=64),
        ),
        note="静态声明；未运行探测",
        created_by=created_by,
        now=moment,
    )

    cocotb = entry(
        "cocotb.sim",
        Ecosystem.COCOTB,
        "Cocotb simulation",
        "声明：Cocotb + 仿真器执行 results.xml；PASS 仍以 results.xml 计数为准",
    )
    cocotb_rev = _revision(
        adapter="cocotb",
        parser="results-xml",
        command_name="cocotb_sim",
        capabilities=(
            ToolCapability(
                stage=Stage.SIM,
                native_report="results.xml",
                equivalence_class="sim-results-xml",
            ),
        ),
        params=(
            ParamSpec(name="test_module", required=True, max_length=64),
            ParamSpec(name="seed", kind=ParamKind.INTEGER, minimum=0, maximum=999_999),
        ),
        note="静态声明；未运行探测",
        created_by=created_by,
        now=moment,
    )

    yosys = entry(
        "yosys.synth",
        Ecosystem.YOSYS,
        "Yosys synthesis (demo)",
        "声明：Yosys 前端综合演示链路；不提供签核结论（signoff=false）",
    )
    yosys_rev = _revision(
        adapter="yosys",
        parser="stat-json",
        command_name="yosys_synth",
        capabilities=(
            ToolCapability(
                stage=Stage.SYNTH,
                native_report="yosys-stat.json",
                equivalence_class="synth-stat-json",
                signoff=False,
            ),
        ),
        params=(
            ParamSpec(name="top", required=True, max_length=64),
        ),
        note="演示级综合声明；未运行探测",
        created_by=created_by,
        now=moment,
    )

    sby = entry(
        "sby.formal",
        Ecosystem.SBY,
        "SymbiYosys formal",
        "声明：只接受登记的 Formal task；mode/depth 由批准 manifest 决定",
    )
    sby_rev = _revision(
        adapter="sby",
        parser="status-file",
        command_name="sby_formal",
        capabilities=(
            ToolCapability(
                stage=Stage.FORMAL,
                native_report="status",
                equivalence_class="formal-status",
                formal_tasks=FIFO_FORMAL_TASKS,
            ),
        ),
        note="静态声明；未运行探测；形式结论不替代仿真 PASS",
        created_by=created_by,
        now=moment,
    )

    coverage = entry(
        "coverage.dat",
        Ecosystem.COVERAGE,
        "Coverage report",
        "声明：读取覆盖工具原生报告；不修改排除项，不伪造覆盖数字",
    )
    coverage_rev = _revision(
        adapter="coverage",
        parser="dat-report",
        command_name="coverage_report",
        capabilities=(
            ToolCapability(
                stage=Stage.COV,
                native_report="coverage.dat",
                equivalence_class="cov-dat",
            ),
        ),
        note="静态声明；未运行探测",
        created_by=created_by,
        now=moment,
    )

    return (
        (verilator, verilator_rev),
        (cocotb, cocotb_rev),
        (yosys, yosys_rev),
        (sby, sby_rev),
        (coverage, coverage_rev),
    )


def seed_defaults(
    store: RegistryStore,
    *,
    tenant: str,
    project: str | None = None,
    created_by: str = "system:seed",
    now: datetime | None = None,
) -> tuple[RegistryCandidate, ...]:
    """幂等补齐默认条目；已存在的条目原样保留（不覆盖、不重置健康）。"""

    created: list[RegistryCandidate] = []
    for entry, revision in default_entries(
        tenant=tenant, project=project, created_by=created_by, now=now
    ):
        if store.get(tenant=entry.tenant, entry_id=entry.entry_id) is not None:
            continue
        created.append(store.create(entry=entry, revision=revision))
    return tuple(created)


__all__ = ["FIFO_FORMAL_TASKS", "default_entries", "seed_defaults"]
