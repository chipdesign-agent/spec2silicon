"""cocotb 仿真运行器（Phase 2；阶段 E 起底层仿真器由 SimulatorProfile 决定）。

职责边界：
* 只通过白名单命令 ``make.run`` 启动仿真，argv 为数组、``shell=False``（红线 5）；
* 运行前删除上一次的 ``results.xml``，避免把旧证据当成本次结论；
* 运行后**必须**解析到本次真实生成的 ``results.xml``，否则抛
  :class:`~app.errors.SimulationResultError`（红线 1：退出码 0 不算 PASS）；
* ``results.xml`` 与合并日志各自落成带 version + checksum 的 Artifact；
* ``waves=True`` 时额外要求真实波形文件（文件名与类型由 profile 声明），
  拿不到就抛 :class:`~app.errors.WaveformError`——不得“假装已抓波形”。
"""

from __future__ import annotations

import hashlib
import json
import re
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from app.errors import ChipDesignError, SimulationResultError, WaveformError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult
from app.models.results import SimulationCounts, SimulationSummary
from app.models.rtl_bundle import RTLBundle
from app.models.workflow_contracts import content_digest
from app.observability.logging import get_logger
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import RunWorkspace, repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.build import RECIPE, build_key
from app.tools.eda.profiles import (
    SimulatorProfile,
    ensure_capabilities,
    profile_for_simulator,
    render_profile_mk,
)
from app.tools.eda.results_xml import assess_results_xml, parse_results_xml, validate_test_inventory
from app.tools.eda.rtl_bundle import MaterializedBundle, compile_arguments, materialize_bundle
from app.verification.packages.catalog import select_parameters

logger = get_logger("tools.eda.cocotb")

#: artifact 名字上限（``ArtifactRef.name`` 是 128，这里留点余地）
ARTIFACT_NAME_LIMIT = 120

#: ``ArtifactRef.name`` 只接受 `[A-Za-z0-9._-]` 且不得以符号开头；
#: 这里的输入来自磁盘（RTL 文件名 / 目录名），必须先净化再拼名字。
#: 不净化时：一个带空格或中文的样本目录会让 ``ArtifactRef`` 直接抛校验错，
#: 整次 run 以 exit=1 死掉、连 JSON 摘要都写不出来（看起来像模型崩了）。
_UNSAFE_NAME_CHARS = re.compile(r"[^0-9A-Za-z._-]+")


def testbench_visibility(testbench: str | Path | None) -> Literal["visible", "hidden"]:
    """按测试台路径推导可见性；隐藏套件目录只在这里出现一次，其余模块复用。"""
    if testbench is not None and "verification_hidden" in Path(testbench).parts:
        return "hidden"
    return "visible"


#: 允许出现在归档 evidence 里的仿真入口：本地 make 配方 + 外部后端（阶段 E4）。
#: ``mcp.simulate`` 由 :mod:`app.tools.eda.mcp_backend` 登记，同样只靠 results.xml 判定。
ARCHIVED_SIMULATION_ENTRIES = frozenset({"make.run", "make.bundle_sim", "mcp.simulate"})


def validate_archived_simulation(*, store: ArtifactStore, results_xml: ArtifactRef,
                                 execution_ref: ArtifactRef, expected_counts: tuple[int, int, int],
                                 expected_tests: int, exit_code: int, timed_out: bool,
                                 suite: str | None = None, expected_ids: tuple[str, ...] = (),
                                 configuration_ref: ArtifactRef | None = None,
                                 expected_configuration: dict[str, object] | None = None,
                                 require_bound_configuration: bool = False,
                                 ) -> tuple[SimulationCounts, ExecutionResult, dict[str, object]]:
    """只复核已归档原生证据；解析或存储异常统一为安全的契约错误。"""
    try:
        return _validate_archived_simulation(store=store, results_xml=results_xml,
            execution_ref=execution_ref, expected_counts=expected_counts, expected_tests=expected_tests,
            exit_code=exit_code, timed_out=timed_out, suite=suite, expected_ids=expected_ids,
            configuration_ref=configuration_ref, expected_configuration=expected_configuration,
            require_bound_configuration=require_bound_configuration)
    except ChipDesignError:
        raise
    except (ValueError, TypeError, OSError) as exc:
        # 不复制解析错误原文，避免隐藏诊断经API或Debug提示外泄。
        raise SimulationResultError("归档仿真产物无法解析或读取") from exc


def _validate_archived_simulation(*, store: ArtifactStore, results_xml: ArtifactRef,
                                  execution_ref: ArtifactRef, expected_counts: tuple[int, int, int],
                                  expected_tests: int, exit_code: int, timed_out: bool,
                                  suite: str | None, expected_ids: tuple[str, ...],
                                  configuration_ref: ArtifactRef | None,
                                  expected_configuration: dict[str, object] | None,
                                  require_bound_configuration: bool,
                                  ) -> tuple[SimulationCounts, ExecutionResult, dict[str, object]]:
    if results_xml.kind != ArtifactKind.RESULTS_XML or execution_ref.kind != ArtifactKind.REPORT:
        raise SimulationResultError("归档仿真引用类型不正确")
    if results_xml.run_id != execution_ref.run_id:
        raise SimulationResultError("XML与执行报告不属于同一来源命名空间")
    xml_bytes = store.read_bytes(results_xml)
    if (
        not 0 < len(xml_bytes) <= 16 * 1024 * 1024
        or b"<!DOCTYPE" in xml_bytes.upper()
        or b"<!ENTITY" in xml_bytes.upper()
    ):
        raise SimulationResultError("归档XML超限或包含外部声明")
    execution = ExecutionResult.model_validate_json(store.read_bytes(execution_ref))
    if execution.command_key not in ARCHIVED_SIMULATION_ENTRIES or not execution.argv:
        raise SimulationResultError("归档执行不是登记仿真入口")
    if (execution.exit_code, execution.timed_out) != (exit_code, timed_out):
        raise SimulationResultError("归档执行状态与报告不同")
    path = store.path_of(results_xml)
    counts = parse_results_xml(path)
    if (counts.tests, counts.failures, counts.skipped) != expected_counts or counts.tests != expected_tests:
        raise SimulationResultError("归档XML计数与报告或登记suite不同")
    if expected_ids:
        if suite is None:
            raise SimulationResultError("登记测试库存缺少suite")
        validate_test_inventory(path, suite=suite, expected_ids=expected_ids)
    configuration: dict[str, object] = {}
    if configuration_ref is not None:
        if configuration_ref.kind != ArtifactKind.REPORT or configuration_ref.run_id != results_xml.run_id:
            raise SimulationResultError("执行配置来源不同")
        configuration = json.loads(store.read_bytes(configuration_ref))
        if not isinstance(configuration, dict):
            raise SimulationResultError("执行配置不是对象")
        if any(configuration.get(key) != value for key, value in (expected_configuration or {}).items()):
            raise SimulationResultError("实际配置与所复用的仿真条件不同")
    if require_bound_configuration and (
            configuration.get("schema_version") != 2
            or configuration.get("results_checksum") != results_xml.checksum
            or configuration.get("execution_checksum") != execution_ref.checksum):
        raise SimulationResultError("旧证据缺少原生XML/执行绑定，不允许复用新工程门禁")
    return counts, execution, configuration


def _sanitize_name(text: str) -> str:
    """把一段自由文本压成 artifact 名字的合法字符集，并保证不以符号开头。

    整段都非法（例如全是中文或标点）时不能统统退化成同一个占位字符，否则
    两个不同样本会拼出同名 artifact、互相覆盖版本；此时带上原文哈希保证唯一。
    """
    cleaned = _UNSAFE_NAME_CHARS.sub("_", text).strip("_.-")
    if cleaned:
        return cleaned
    return "x" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


def artifact_name(*parts: str, limit: int = ARTIFACT_NAME_LIMIT) -> str:
    """拼 artifact 名字；净化非法字符，超长时截断并带上内容哈希后缀。

    ``ArtifactRef.name`` 有 128 字符上限，超长会让 pydantic 直接抛
    ``ValidationError``——整个 run 带着 exit=1 死掉，连 JSON 摘要都不会写，
    在基准里就变成一条 UNKNOWN（E1 基线踩过一个两轮修复后名字爆长的样本）。
    截断只能发生在**名字**上；artifact 的 version/checksum 仍按内容算。

    净化只动分隔符层面（空格/中文/斜杠 → ``_``），不丢设计名或源文件名中的
    字母数字，所以 ``<design>_<source>_<kind>`` 的可读性保持不变；原本就合法的
    名字逐字不变（历史 artifact 名字不会漂移）。
    """
    name = "_".join(_sanitize_name(str(part)) for part in parts if part)
    if len(name) <= limit:
        return name
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]
    head = name[: limit - len(digest) - 1].rstrip("_.-")
    return f"{head}_{digest}"


#: 默认波形文件名（verilator profile）；实际取值来自 profile 声明。
WAVEFORM_FILENAME = "dump.vcd"

#: 默认可见测试模块名的**回退值**（example 的 Makefile 未声明 ``DEFAULT_TEST_MODULE`` 时使用）
DEFAULT_TESTBENCH_MODULE = "fifo_test"

#: example 的 Makefile 里声明"默认测试模块"的变量名。``examples/common.mk`` 用它
#: 与 ``TEST_MODULE`` 比较来决定 ``RESULTS_TAG`` 是否追加测试模块名。
DEFAULT_TEST_MODULE_VAR = "DEFAULT_TEST_MODULE"


def archive_simulation_outputs(store: ArtifactStore, *, run_id: str, directory: Path,
                               name_prefix: str) -> tuple[ArtifactRef, ...]:
    """仅归档实际生成的仿真及覆盖率原文件，不调用工具或推断指标。"""
    refs: list[ArtifactRef] = []
    for filename, kind in (
        ("coverage.dat", ArtifactKind.COVERAGE), ("coverage.info", ArtifactKind.COVERAGE),
        ("toggle.info", ArtifactKind.COVERAGE), ("summary.txt", ArtifactKind.REPORT),
        ("tool-version.txt", ArtifactKind.REPORT), ("results.xml", ArtifactKind.RESULTS_XML),
        ("execution.json", ArtifactKind.REPORT), ("simulation.exit", ArtifactKind.REPORT),
        ("simulation.log", ArtifactKind.LOG), ("export-line.json", ArtifactKind.REPORT),
        ("export-toggle.json", ArtifactKind.REPORT), ("export-summary.json", ArtifactKind.REPORT),
        ("coverage-conversion-error.json", ArtifactKind.REPORT),
    ):
        path = directory / filename
        if not path.is_file() or path.is_symlink() or not 0 < path.stat().st_size <= 16 * 1024**2:
            continue
        refs.append(store.put_file(run_id=run_id, name=artifact_name(name_prefix, filename.replace(".", "_")),
                                   source=path, kind=kind, filename=filename))
    return tuple(refs)


@dataclass(frozen=True)
class SimulationRun:
    """一次真实仿真的完整证据。"""

    execution: ExecutionResult
    summary: SimulationSummary
    results_path: Path
    trace_path: Path | None = None
    waveform_path: Path | None = None
    workspace_path: Path | None = None
    failure_window: ArtifactRef | None = None
    #: CycleBench 写出的周期轨迹（与失败现场是两份独立证据、两个独立 Artifact）。
    cycle_trace: ArtifactRef | None = None
    bundle_digest: str | None = None
    run_configuration: ArtifactRef | None = None
    functional_coverage: ArtifactRef | None = None
    coverage_artifacts: tuple[ArtifactRef, ...] = ()
    coverage_error: str | None = None
    failure_window_error: str | None = None
    #: 周期轨迹的判读失败码；与 ``failure_window_error`` 互不覆盖。
    cycle_trace_error: str | None = None
    retained_artifacts: tuple[ArtifactRef, ...] = ()


class SimulationRunner(Protocol):
    """仿真入口的结构化契约（图节点只依赖它，不关心具体仿真器）。

    任何一个实现都必须保证：返回的 ``SimulationSummary`` 来自真实
    ``results.xml``；拿不到结果文件时抛 :class:`~app.errors.SimulationResultError`。
    """

    def run(
        self,
        *,
        run_id: str,
        rtl: str,
        seed: int | None = None,
        expected_tests: int | None = None,
        timeout_s: float | None = None,
        waves: bool = False,
        testbench: str | None = None,
    ) -> SimulationRun: ...


def _tail(text: str, limit: int = 2000) -> str:
    return text if len(text) <= limit else "…" + text[-limit:]


def read_default_test_module(makefile: Path, fallback: str = DEFAULT_TESTBENCH_MODULE) -> str:
    """从 example 的 Makefile 读 ``DEFAULT_TEST_MODULE``，读不到就用 ``fallback``。

    runner 用它决定 ``run()`` 不带 ``testbench`` 时加载哪个可见测试台
    （``verification/<模块>.py``）；只按固定格式匹配声明行，不求值 Make 表达式
    （声明写法在 ``examples/`` 下是统一的）。``examples/fifo/Makefile`` 没有这个
    变量，因此回退到 FIFO 的默认值，行为不变。
    """
    try:
        text = makefile.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return fallback
    prefixes = tuple(
        f"{DEFAULT_TEST_MODULE_VAR}{sep}" for sep in (" := ", " ?= ", " = ")
    )
    for line in text.splitlines():
        stripped = line.strip()
        for prefix in prefixes:
            if stripped.startswith(prefix):
                value = stripped[len(prefix) :].strip()
                return value or fallback
    return fallback


class CocotbRunner:
    """把 ``examples/<design>`` 的 Makefile 跑起来并产出 :class:`SimulationSummary`。"""

    def __init__(
        self,
        executor: ProcessExecutor,
        store: ArtifactStore,
        *,
        example_dir: Path | str,
        design: str = "fifo",
        simulator: str = "verilator",
        profile: SimulatorProfile | None = None,
    ) -> None:
        self._executor = executor
        self._store = store
        self._example_dir = Path(example_dir).expanduser().resolve()
        self._design = design
        self._profile = profile or profile_for_simulator(simulator)
        self._simulator = self._profile.simulator
        self._build_isolation = "docker" if executor.sandboxed else "none"
        self._location: ContextVar[tuple[Path, Path] | None] = ContextVar(
            "simulation_location", default=None
        )
        if not (self._example_dir / "Makefile").is_file():
            raise SimulationResultError("仿真目录缺少 Makefile", example_dir=str(self._example_dir))
        self._default_testbench = read_default_test_module(self._example_dir / "Makefile")
        make_text = (self._example_dir / "Makefile").read_text(encoding="utf-8-sig")
        top = re.search(
            r"^\s*COCOTB_TOPLEVEL\s*[:?]?=\s*([A-Za-z_][A-Za-z0-9_]*)\s*$", make_text, re.M
        )
        self._top = top.group(1) if top else design

    # ------------------------------------------------------------------ 路径

    def results_path(self, rtl: str = "rtl/fifo.sv", testbench: str | None = None) -> Path:
        location = self._location.get()
        if location is None:
            raise SimulationResultError("尚未分配运行工作区")
        return location[0] / "results.xml"

    def sim_build_dir(self, rtl: str = "rtl/fifo.sv", testbench: str | None = None) -> Path:
        location = self._location.get()
        if location is None:
            raise SimulationResultError("尚未分配构建工作区")
        return location[1]

    # ------------------------------------------------------------------ 执行

    def waveform_path(self, rtl: str = "rtl/fifo.sv", testbench: str | None = None) -> Path:
        """本次仿真波形应存放的位置（文件名由 profile 声明）。"""
        return self.results_path(rtl, testbench).parent / self._profile.waveform_filename

    def clean(self, rtl: str = "rtl/fifo.sv", testbench: str | None = None) -> None:
        """已禁用：每次运行分配新的 scratch 工作区，历史证据不再被删改。"""
        raise SimulationResultError("自动清理已禁用；每次运行分配新 scratch 工作区")

    def _collect_waveform(self, rtl: str, testbench: str | None = None) -> Path:
        """返回本次工作区中的 ``dump.vcd``；没有就报错（绝不拿旧文件顶替）。"""
        already = self.waveform_path(rtl, testbench)
        if not already.is_file():
            raise WaveformError(
                "要求抓波形但仿真未生成 dump.vcd（不能当作已抓波形）",
                rtl=rtl,
                example_dir=str(self._example_dir),
            )
        if already.stat().st_size == 0:
            raise WaveformError("波形文件为空，不能作为证据", rtl=rtl, path=str(already))
        return already

    def run(
        self, *, run_id: str, rtl: str = "rtl/fifo.sv", seed: int | None = None,
        expected_tests: int | None = None, timeout_s: float | None = None,
        waves: bool = False, testbench: str | None = None, coverage: bool = False,
        assertions: Path | None = None, bundle: RTLBundle | None = None,
        verification_package: str = "legacy", verification_files: tuple[Path, ...] = (),
        verification_digest: str | None = None, cocotb_seed: int | None = None,
    ) -> SimulationRun:
        ensure_capabilities(
            self._profile, trace_format="vcd" if waves else "none", coverage=coverage
        )
        if bundle is not None:
            if bundle.top != self._design:
                raise SimulationResultError("工程top与design不一致")
            select_parameters(self._design, verification_package, bundle.parameters)
        workspace = RunWorkspace.create(
            "coverage" if coverage else "simulation", parent_run_id=run_id
        )
        with workspace.active():
            executor = self._executor.for_workspace(workspace.path)
            profile_mk = workspace.path / "profile.mk"
            profile_mk.write_text(render_profile_mk(self._profile), encoding="utf-8")
            materialized = (materialize_bundle(self._store, workspace.path / "rtl", bundle)
                            if bundle is not None else None)
            rtl_path = (materialized.entry if materialized is not None else
                        (self._example_dir / rtl).resolve())
            bench_path = (
                self._example_dir / (testbench or f"verification/{self._default_testbench}.py")
            ).resolve()
            if not rtl_path.is_file() or not bench_path.is_file():
                raise SimulationResultError("RTL 或测试文件缺失")
            outside = (
                not rtl_path.is_relative_to(repository_root())
                or not bench_path.is_relative_to(repository_root())
            )
            if outside:
                raise SimulationResultError("输入超出仓库挂载范围")
            extra = () if assertions is None else (assertions.resolve(),)
            if any(not path.resolve().is_relative_to(repository_root()) or not path.is_file()
                   for path in (*extra, *verification_files)):
                raise SimulationResultError("验证依赖缺失或超出仓库挂载范围")
            configuration = None
            if materialized is not None:
                compile_arguments(materialized)
                extra = (*extra, *(materialized.root / item.path for item in bundle.files))
                configuration = {
                    "schema_version": 1, "design": self._design, "top": bundle.top,
                    "bundle_digest": bundle.digest,
                    "verification_package": verification_package,
                    "parameters": bundle.parameters,
                    "verification_digest": verification_digest,
                    "suite": bench_path.stem,
                    "visibility": testbench_visibility(bench_path),
                    "seed": seed if seed is not None else 20261112,
                    "coverage": coverage, "trace": "vcd" if waves else "none",
                    "timeout_s": timeout_s,
                    "assertions": assertions is not None,
                    "assertions_checksum": None if assertions is None else content_digest(assertions.read_bytes()),
                }
                with (workspace.path / "run_configuration.json").open("x", encoding="utf-8") as handle:
                    json.dump(configuration, handle, ensure_ascii=False, sort_keys=True)
            key = build_key(
                executor, rtl=rtl_path, testbench=bench_path,
                trace="vcd" if waves else "none", coverage=coverage, extra_sources=extra,
                bundle=bundle, verification_files=verification_files,
                execution_configuration=configuration, profile=self._profile,
            )
            if configuration is not None:
                configuration["actual_build_environment"] = {
                    "isolation": key.isolation, "image": key.image,
                    "tools": dict(key.tool_versions),
                }
                (workspace.path / "run_configuration.json").write_text(
                    json.dumps(configuration, ensure_ascii=False, sort_keys=True), encoding="utf-8")
            self._location.set((workspace.path, workspace.build_dir(key)))
            return self._run_isolated(run_id=run_id, rtl=str(rtl_path), seed=seed,
                                      expected_tests=expected_tests, timeout_s=timeout_s,
                                      waves=waves, testbench=str(bench_path), executor=executor,
                                      coverage=coverage, assertions=assertions,
                                      bundle=materialized, profile_mk=profile_mk, cocotb_seed=cocotb_seed)

    def _run_isolated(
        self,
        *,
        executor: ProcessExecutor,
        coverage: bool,
        assertions: Path | None,
        run_id: str,
        rtl: str = "rtl/fifo.sv",
        seed: int | None = None,
        expected_tests: int | None = None,
        timeout_s: float | None = None,
        waves: bool = False,
        testbench: str | None = None,
        bundle: MaterializedBundle | None = None,
        profile_mk: Path | None = None,
        cocotb_seed: int | None = None,
    ) -> SimulationRun:
        """跑一次真实仿真。

        ``testbench`` 为空时用 Makefile 默认的可见测试集；给定时按"该文件所在目录 +
        文件名去扩展名"覆盖 ``TEST_MODULE`` / ``VERIF_DIR``（Phase 5.5：隐藏测试集与
        负例自带的错误测试台）。结论仍然只来自本次 ``results.xml``。
        """
        hidden = testbench_visibility(testbench) == "hidden"
        positionals = [
            str(RECIPE), f"RTL={rtl}", f"COCOTB_TOPLEVEL={self._top}",
            f"REPO_ROOT={repository_root()}", f"SIM_BUILD={self.sim_build_dir(rtl, testbench)}",
            f"TRACE_FORMAT={'vcd' if waves else 'none'}", f"CDA_COVERAGE={int(coverage)}",
            f"CDA_TEST_VISIBILITY={'hidden' if hidden else 'visible'}",
        ]
        if assertions is not None:
            positionals.append(f"ASSERTIONS={assertions.resolve()}")
        if seed is not None:
            positionals.append(f"FIFO_SEED={int(seed)}")
        if cocotb_seed is not None:
            if bundle is None or not 0 <= cocotb_seed <= 2**31 - 1:
                raise SimulationResultError("Cocotb 显式种子仅用于已绑定工程，且必须在有效范围内")
            positionals.append(f"COCOTB_RANDOM_SEED={cocotb_seed}")
        if waves:
            positionals.append("WAVES=1")
        if testbench:
            bench_path = (self._example_dir / testbench).resolve()
            if not bench_path.is_file():
                raise SimulationResultError(
                    "指定的测试台不存在", testbench=testbench, path=str(bench_path)
                )
            positionals.append(f"TEST_MODULE={bench_path.stem}")
            positionals.append(f"VERIF_DIR={bench_path.parent}")

        if bundle is not None:
            positionals.extend(f"CDA_SOURCE_{index}={path}"
                               for index, path in enumerate(bundle.sources))
            positionals.extend(f"CDA_INCLUDE_{index}={path}"
                               for index, path in enumerate(bundle.include_dirs))
            positionals.extend(f"CDA_PARAM_{key}={value}"
                               for key, value in sorted(bundle.bundle.parameters.items()))
            positionals.append(f"CDA_RUN_CONFIG={self.results_path(rtl, testbench).parent / 'run_configuration.json'}")
        if bundle is not None:
            if profile_mk is None:
                raise SimulationResultError("缺少 profile.mk，拒绝按默认配方运行")
            positionals.append(f"CDA_PROFILE_MK={profile_mk}")
        execution = executor.run(
            "make.bundle_sim" if bundle is not None else "make.run",
            flags=() if bundle is not None else ("-f",),
            positionals=tuple(positionals),
            env=None if bundle is not None else {"SIM": self._profile.simulator},
            timeout_s=timeout_s,
        )

        results_path = self.results_path(rtl, testbench)
        execution_path = results_path.parent / "execution.json"
        execution_path.write_text(execution.model_dump_json(indent=2), encoding="utf-8")
        coverage_refs: tuple[ArtifactRef, ...] = ()
        coverage_error = None
        if coverage:
            from app.tools.eda.coverage import export_coverage
            try:
                export_coverage(executor, results_path.parent, execution, self.sim_build_dir(rtl, testbench))
            except (ChipDesignError, OSError, ValueError, KeyError) as exc:
                coverage_error = exc.code if isinstance(exc, ChipDesignError) else "COVERAGE_CONVERSION_ERROR"
                (results_path.parent / "coverage-conversion-error.json").write_text(
                    json.dumps({"schema_version": 1, "reason_code": coverage_error}, sort_keys=True),
                    encoding="utf-8",
                )
            coverage_refs = archive_simulation_outputs(
                self._store, run_id=run_id, directory=results_path.parent,
                name_prefix=artifact_name(self._design, Path(testbench or rtl).stem, "coverage"),
            )
        log_ref = self._store.put_text(
            run_id=run_id,
            name=artifact_name(self._design, Path(rtl).stem, "cocotb_log"),
            text=(
                f"# command: {' '.join(execution.argv)}\n"
                f"# cwd: {execution.cwd}\n"
                f"# exit_code: {execution.exit_code} timed_out: {execution.timed_out}\n"
                f"# stdout_truncated: {execution.stdout_truncated} "
                f"stderr_truncated: {execution.stderr_truncated}\n"
                f"===== stdout =====\n{execution.stdout}\n"
                f"===== stderr =====\n{execution.stderr}\n"
            ),
            kind=ArtifactKind.LOG,
            filename="cocotb.log",
        )
        retained_refs = list(coverage_refs)
        if bundle is not None:
            retained_refs.extend(archive_simulation_outputs(
                self._store, run_id=run_id, directory=results_path.parent,
                name_prefix=artifact_name(self._design, Path(testbench or rtl).stem, "raw"),
            ))
            configuration_path = results_path.parent / "run_configuration.json"
            if configuration_path.is_file() and not configuration_path.is_symlink():
                retained_refs.append(self._store.put_file(
                    run_id=run_id, name=artifact_name(self._design, "raw_configuration"),
                    source=configuration_path, kind=ArtifactKind.REPORT,
                    filename="run_configuration.json",
                ))
        retained_refs.append(log_ref)
        if not results_path.is_file():
            raise SimulationResultError(
                "仿真未生成 results.xml（不能判定为通过）",
                design=self._design,
                rtl=rtl,
                exit_code=execution.exit_code,
                timed_out=execution.timed_out,
                artifacts=[ref.model_dump(mode="json") for ref in retained_refs],
                stdout_tail=_tail(execution.stdout),
                stderr_tail=_tail(execution.stderr),
            )

        window_ref = None
        window_error = None
        window_path = results_path.parent / "failure_context.json"
        if window_path.is_file():
            from app.tools.eda.failure_window import load_failure_window
            raw_window = self._store.put_file(
                run_id=run_id, name=artifact_name(self._design, "signal_window"),
                source=window_path, kind=ArtifactKind.REPORT,
            )
            retained_refs.append(raw_window)
            try:
                load_failure_window(window_path)
            except (ChipDesignError, OSError, ValueError) as exc:
                # 失败现场只是辅助诊断产物：判读不了就退回"仅保留原始证据"，结论继续由
                # results.xml 决定。窗口格式问题不得否决一次真实执行，否则失败运行的
                # 定罪证据会整体丢失，只能记成 adapter_error。
                window_error = exc.code if isinstance(exc, ChipDesignError) else "FAILURE_WINDOW_INVALID"
                logger.warning(
                    "failure window not interpretable; verdict taken from results.xml",
                    extra={"design": self._design, "run_id": run_id,
                           "reason_code": window_error},
                )
            else:
                window_ref = raw_window
        trace_ref = None
        trace_error = None
        trace_file = results_path.parent / "cycle_trace.json"
        if trace_file.is_file():
            from app.tools.eda.cycle_trace import load_cycle_trace
            raw_trace = self._store.put_file(
                run_id=run_id, name=artifact_name(self._design, "cycle_trace"),
                source=trace_file, kind=ArtifactKind.REPORT,
            )
            retained_refs.append(raw_trace)
            try:
                load_cycle_trace(trace_file)
            except (ChipDesignError, OSError, ValueError) as exc:
                # 同上：轨迹只是辅助诊断产物，判读不了就退回“仅保留原始证据”，
                # 它的状态不得回写、覆盖失败现场那边的结果。
                trace_error = exc.code if isinstance(exc, ChipDesignError) else "CYCLE_TRACE_INVALID"
                logger.warning(
                    "cycle trace not interpretable; verdict taken from results.xml",
                    extra={"design": self._design, "run_id": run_id,
                           "reason_code": trace_error},
                )
            else:
                trace_ref = raw_trace
        try:
            counts = assess_results_xml(results_path, expected_tests=expected_tests).counts
        except SimulationResultError as exc:
            raise SimulationResultError(
                "本次 XML 无法判读",
                artifacts=[ref.model_dump(mode="json") for ref in retained_refs],
                                        timed_out=execution.timed_out) from exc

        results_ref = self._store.put_bytes(
            run_id=run_id,
            name=artifact_name(self._design, Path(rtl).stem, "results"),
            data=results_path.read_bytes(),
            kind=ArtifactKind.RESULTS_XML,
            media_type="application/xml",
            filename="results.xml",
        )

        waveform_path = self._collect_waveform(rtl, testbench) if waves else None
        waveform_ref = (
            self._store.put_bytes(
                run_id=run_id,
                name=artifact_name(self._design, Path(rtl).stem, "waveform"),
                data=waveform_path.read_bytes(),
                kind=ArtifactKind.WAVEFORM,
                media_type=self._profile.waveform_media_type,
                filename=self._profile.waveform_filename,
            )
            if waveform_path is not None
            else None
        )

        summary = SimulationSummary.from_counts(
            run_id=run_id,
            design=self._design,
            simulator=self._simulator,  # type: ignore[arg-type]
            results_xml=results_ref,
            log=log_ref,
            waveform=waveform_ref,
            counts=counts,
            expected_tests=expected_tests,
            seed=seed,
            duration_s=execution.duration_s,
        )
        logger.info(
            "simulation finished",
            extra={
                "design": self._design,
                "rtl": rtl,
                "tests": counts.tests,
                "failures": counts.failures,
                "verdict": summary.verdict.value,
                "exit_code": execution.exit_code,
                "waves": waves,
            },
        )

        configuration_ref = None
        functional_ref = None
        if bundle is not None:
            configuration = json.loads((results_path.parent / "run_configuration.json").read_bytes())
            configuration.update({"schema_version": 2, "results_checksum": results_ref.checksum,
                                  "execution_checksum": content_digest(execution_path.read_bytes())})
            configuration_ref = self._store.put_json(
                run_id=run_id, name=artifact_name(self._design, Path(testbench).stem, "run_configuration"),
                payload=configuration, kind=ArtifactKind.REPORT, filename="run_configuration.json",
            )
            functional_path = results_path.parent / "functional_coverage.json"
            if functional_path.is_file():
                functional_ref = self._store.put_file(
                    run_id=run_id, name=artifact_name(self._design, Path(testbench).stem, "functional_coverage"),
                    source=functional_path, kind=ArtifactKind.REPORT,
                )
        trace_path = self.sim_build_dir(rtl, testbench) / "op_trace.log"
        return SimulationRun(
            execution=execution,
            summary=summary,
            results_path=results_path,
            trace_path=trace_path if trace_path.is_file() else None,
            waveform_path=waveform_path,
            workspace_path=results_path.parent,
            failure_window=window_ref,
            cycle_trace=trace_ref,
            bundle_digest=bundle.bundle.digest if bundle is not None else None,
            run_configuration=configuration_ref,
            functional_coverage=functional_ref,
            coverage_artifacts=coverage_refs,
            coverage_error=coverage_error, failure_window_error=window_error,
            cycle_trace_error=trace_error,
            retained_artifacts=tuple(retained_refs),
        )

    def store_artifact(
        self, *, run_id: str, path: Path, name: str, kind: ArtifactKind,
        filename: str | None = None,
    ) -> ArtifactRef:
        """把任意文件登记为 Artifact（RTL / trace 等），统一 version + checksum。"""
        return self._store.put_bytes(
            run_id=run_id,
            name=name,
            data=path.read_bytes(),
            kind=kind,
            filename=filename or path.name,
        )
