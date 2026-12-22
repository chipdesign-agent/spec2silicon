"""ORFS Runner 与白名单单元测试。

覆盖：
- ``orfs.flow`` 白名单登记与位置参数约束（拒绝任意 target / 目录外路径）
- ``render_config_mk`` / ``render_constraint_sdc`` 内容与入参校验
- ``resolve_orfs_root`` / ``orfs_tool_paths``
- ``OrfsRunner`` 端到端：工具缺失 → NOT_INSTALLED；阶段失败 → UNSUPPORTED；
  全阶段成功 → 归档产物 + 解析 PPA + require_complete
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.errors import CommandNotAllowedError, ConfigurationError
from app.models.execution import ExecutionResult
from app.runtime.whitelist import DEFAULT_COMMANDS, CommandRegistry
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.orfs import (
    DEFAULT_ORFS_ROOT,
    FINAL_ARTIFACTS,
    ORFS_TARGETS,
    OrfsRunner,
    orfs_tool_paths,
    render_config_mk,
    render_constraint_sdc,
    resolve_orfs_root,
)

# ---------------------------------------------------------------------------
# 白名单
# ---------------------------------------------------------------------------


def _orfs_spec():
    return next(spec for spec in DEFAULT_COMMANDS if spec.key == "orfs.flow")


class TestOrfsWhitelistSpec:
    def test_registered(self) -> None:
        spec = _orfs_spec()
        assert spec.executable == "make"

    def test_allows_dash_c_flag(self) -> None:
        assert "-C" in _orfs_spec().allowed_flags

    def test_allows_tool_env(self) -> None:
        """ORFS 工具不在 PATH，必须允许显式传入可执行路径。"""
        assert {"OPENROAD_EXE", "YOSYS_EXE"} <= set(_orfs_spec().allow_env)

    def test_max_four_positionals(self) -> None:
        # <flow_dir> DESIGN_CONFIG=... WORK_HOME=... <target>
        assert _orfs_spec().max_positionals == 4


class TestOrfsWhitelistAccepts:
    def setup_method(self) -> None:
        self.registry = CommandRegistry()

    def _build(self, positionals):
        return self.registry.build("orfs.flow", flags=("-C",), positionals=positionals)

    def test_accepts_real_invocation(self) -> None:
        argv = self._build((
            "/OpenROAD-flow-scripts/flow",
            "DESIGN_CONFIG=/tmp/x/design/config.mk",
            "WORK_HOME=/tmp/x",
            "finish",
        ))
        assert argv[0] == "make"
        assert argv[1] == "-C"
        assert argv[-1] == "finish"

    def test_accepts_every_target(self) -> None:
        for target in ORFS_TARGETS:
            self._build((
                "/OpenROAD-flow-scripts/flow",
                "DESIGN_CONFIG=/a/config.mk",
                "WORK_HOME=/a",
                target,
            ))


class TestOrfsWhitelistRejects:
    def setup_method(self) -> None:
        self.registry = CommandRegistry()

    def _build(self, positionals):
        return self.registry.build("orfs.flow", flags=("-C",), positionals=positionals)

    def test_rejects_arbitrary_target(self) -> None:
        with pytest.raises(CommandNotAllowedError):
            self._build((
                "/OpenROAD-flow-scripts/flow",
                "DESIGN_CONFIG=/a/config.mk",
                "WORK_HOME=/a",
                "clean-all",
            ))

    def test_rejects_arbitrary_make_variable(self) -> None:
        with pytest.raises(CommandNotAllowedError):
            self._build((
                "/OpenROAD-flow-scripts/flow",
                "SOMETHING_ELSE=/a",
                "WORK_HOME=/a",
                "finish",
            ))

    def test_rejects_dir_outside_orfs_root(self) -> None:
        with pytest.raises(CommandNotAllowedError):
            self._build((
                "/etc",
                "DESIGN_CONFIG=/a/config.mk",
                "WORK_HOME=/a",
                "finish",
            ))

    def test_rejects_path_traversal(self) -> None:
        with pytest.raises(CommandNotAllowedError):
            self._build((
                "/OpenROAD-flow-scripts/../../etc",
                "DESIGN_CONFIG=/a/config.mk",
                "WORK_HOME=/a",
                "finish",
            ))

    def test_rejects_unknown_flag(self) -> None:
        with pytest.raises(CommandNotAllowedError):
            self.registry.build("orfs.flow", flags=("-j",), positionals=(
                "/OpenROAD-flow-scripts/flow",
                "DESIGN_CONFIG=/a/config.mk",
                "WORK_HOME=/a",
                "finish",
            ))

    def test_rejects_unknown_env(self) -> None:
        with pytest.raises(CommandNotAllowedError):
            self.registry.build(
                "orfs.flow", flags=("-C",),
                positionals=(
                    "/OpenROAD-flow-scripts/flow",
                    "DESIGN_CONFIG=/a/config.mk",
                    "WORK_HOME=/a",
                    "finish",
                ),
                env={"PATH": "/tmp"},
            )

    def test_rejects_too_many_positionals(self) -> None:
        with pytest.raises(CommandNotAllowedError):
            self._build((
                "/OpenROAD-flow-scripts/flow",
                "DESIGN_CONFIG=/a/config.mk",
                "WORK_HOME=/a",
                "finish",
                "extra",
            ))


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------


class TestRenderConfigMk:
    def test_fixed_macro_libraries(self) -> None:
        from app.tools.eda.orfs import macro_libraries

        rtl = b'multiply_add_64x64 /* hard IP */ u_mac(.clk(clk));'
        config = macro_libraries('sky130hd', rtl)
        assert len(config.splitlines()) == 3
        for suffix in ('lef', 'lib', 'gds.gz'):
            assert f'/microwatt/{suffix.split(".")[0]}/multiply_add_64x64.{suffix}\n' in config
        assert not macro_libraries('sky130hs', rtl)
        assert not macro_libraries('sky130hd', b'//' + rtl)
        assert not macro_libraries('sky130hd', b'"' + rtl + b'"')
        assert not macro_libraries('sky130hd', b'unknown_module u_mac();')

    def test_contains_required_vars(self) -> None:
        text = render_config_mk(
            top="fifo", platform="sky130hd",
            design_dir=Path("/w/design"), core_utilization=40,
        )
        assert "export DESIGN_NAME = fifo" in text
        assert "export PLATFORM = sky130hd" in text
        assert "/w/design/src/fifo.sv" in text
        assert "export CORE_UTILIZATION = 40" in text

    def test_rejects_utilization_out_of_range(self) -> None:
        with pytest.raises(ConfigurationError, match="core 利用率"):
            render_config_mk(
                top="fifo", platform="sky130hd",
                design_dir=Path("/w/design"), core_utilization=96,
            )
        with pytest.raises(ConfigurationError, match="core 利用率"):
            render_config_mk(
                top="fifo", platform="sky130hd",
                design_dir=Path("/w/design"), core_utilization=0,
            )


class TestRenderConstraintSdc:
    def test_contains_clock(self) -> None:
        text = render_constraint_sdc(clock_port="clk", clock_period_ns=10.0)
        assert "create_clock" in text
        assert "set clk_period 10.0" in text

    def test_rejects_bad_period(self) -> None:
        with pytest.raises(ConfigurationError, match="时钟周期"):
            render_constraint_sdc(clock_port="clk", clock_period_ns=0)
        with pytest.raises(ConfigurationError, match="时钟周期"):
            render_constraint_sdc(clock_port="clk", clock_period_ns=float("inf"))


class TestResolveOrfsRoot:
    def test_explicit_wins(self, tmp_path: Path) -> None:
        assert resolve_orfs_root(tmp_path) == tmp_path.resolve()

    def test_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("ORFS_ROOT", raising=False)
        assert resolve_orfs_root() == Path(DEFAULT_ORFS_ROOT)

    def test_env_override(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setenv("ORFS_ROOT", str(tmp_path))
        assert resolve_orfs_root() == tmp_path.resolve()


class TestOrfsToolPaths:
    def test_layout(self, tmp_path: Path) -> None:
        tools = orfs_tool_paths(tmp_path)
        assert tools["openroad"] == tmp_path / "tools/install/OpenROAD/bin/openroad"
        assert tools["yosys"] == tmp_path / "tools/install/yosys/bin/yosys"


# ---------------------------------------------------------------------------
# Runner（假执行器 + 假 ORFS 布局）
# ---------------------------------------------------------------------------


def _make_fake_orfs_root(root: Path, *, with_tools: bool = True) -> Path:
    """构造 ORFS 安装布局骨架。"""
    (root / "flow").mkdir(parents=True, exist_ok=True)
    if with_tools:
        for path in orfs_tool_paths(root).values():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            path.chmod(0o755)
    return root


class FakeExecutor:
    """记录调用并按阶段写出 ORFS 产物的执行器替身。"""

    sandboxed = False
    sandbox_image = ""

    def __init__(self, *, fail_at: str | None = None, produce: bool = True) -> None:
        self.calls: list[dict] = []
        self._fail_at = fail_at
        self._produce = produce

    def for_workspace(self, path: Path) -> FakeExecutor:
        return self

    def run(self, key: str, *, flags=(), positionals=(), env=None,
            cwd=None, timeout_s=None) -> ExecutionResult:
        self.calls.append({
            "key": key, "flags": tuple(flags), "positionals": tuple(positionals),
            "env": dict(env or {}), "cwd": cwd, "timeout_s": timeout_s,
        })
        target = positionals[-1]
        exit_code = 1 if target == self._fail_at else 0
        if exit_code == 0 and self._produce and target == "finish":
            self._write_outputs(positionals)
        return ExecutionResult(
            command_key=key, argv=(key, *flags, *positionals),
            exit_code=exit_code, stdout="", stderr="",
            duration_s=0.0,
        )

    def _write_outputs(self, positionals) -> None:
        work_home = Path(next(p.split("=", 1)[1] for p in positionals if p.startswith("WORK_HOME=")))
        # 从 DESIGN_CONFIG 推断 design_dir，再推导平台/设计名。
        design_cfg = Path(next(
            p.split("=", 1)[1] for p in positionals if p.startswith("DESIGN_CONFIG=")
        ))
        text = design_cfg.read_text(encoding="utf-8")
        top = next(
            line.split("=", 1)[1].strip()
            for line in text.splitlines() if line.startswith("export DESIGN_NAME")
        )
        platform = next(
            line.split("=", 1)[1].strip()
            for line in text.splitlines() if line.startswith("export PLATFORM")
        )
        base = work_home / "results" / platform / top / "base"
        base.mkdir(parents=True, exist_ok=True)
        for name in FINAL_ARTIFACTS:
            (base / name).write_bytes(b"x" * 128)

        logs = work_home / "logs" / platform / top / "base"
        logs.mkdir(parents=True, exist_ok=True)
        (logs / "6_report.json").write_text(json.dumps({
            "finish__design__instance__area": 6795.27,
            "finish__design__instance__count__stdcell": 582,
            "finish__timing__setup__ws": 6.10935,
            "finish__timing__setup__tns": 0,
            "finish__timing__hold__ws": 0.543765,
            "finish__timing__fmax": 257027000.0,
            "finish__power__total": 0.00134123,
            "finish__timing__drv__setup_violation_count": 0,
            "finish__timing__drv__hold_violation_count": 0,
            "finish__flow__errors__count": 0,
        }), encoding="utf-8")

        reports = work_home / "reports" / platform / top / "base"
        reports.mkdir(parents=True, exist_ok=True)
        (reports / "5_route_drc.rpt").write_text("", encoding="utf-8")
        (reports / "6_finish.rpt").write_bytes(b"Startpoint: reg_a\n")
        (reports / "congestion.rpt").write_text("", encoding="utf-8")


@pytest.fixture()
def store(tmp_path: Path) -> ArtifactStore:
    return ArtifactStore(tmp_path / "artifacts")


class TestOrfsRunnerGuards:
    def test_rejects_bad_top(self, tmp_path: Path, store: ArtifactStore) -> None:
        executor = FakeExecutor()
        runner = OrfsRunner(executor, store)
        with pytest.raises(ConfigurationError, match="顶层模块名"):
            runner.run(
                rtl_source=b"module x; endmodule", top="bad-name",
                untrusted=False, orfs_root=tmp_path,
            )

    def test_rejects_bad_platform(self, tmp_path: Path, store: ArtifactStore) -> None:
        executor = FakeExecutor()
        runner = OrfsRunner(executor, store)
        with pytest.raises(ConfigurationError, match="平台名"):
            runner.run(
                rtl_source=b"module x; endmodule", top="fifo", platform="Sky130-HD",
                untrusted=False, orfs_root=tmp_path,
            )

    def test_rejects_empty_rtl(self, tmp_path: Path, store: ArtifactStore) -> None:
        executor = FakeExecutor()
        runner = OrfsRunner(executor, store)
        with pytest.raises(ConfigurationError, match="RTL 源文件为空"):
            runner.run(
                rtl_source=b"", top="fifo",
                untrusted=False, orfs_root=tmp_path,
            )

    def test_tools_missing_reports_not_installed(
        self, tmp_path: Path, store: ArtifactStore,
    ) -> None:
        root = _make_fake_orfs_root(tmp_path / "orfs", with_tools=False)
        runner = OrfsRunner(FakeExecutor(), store)
        report = runner.run(
            rtl_source=b"module fifo; endmodule", top="fifo",
            untrusted=False, orfs_root=root,
        )
        assert report.status == "NOT_INSTALLED"
        assert "工具缺失" in report.reason
        assert report.ppa is None

    def test_stage_failure_stops_flow(self, tmp_path: Path, store: ArtifactStore) -> None:
        root = _make_fake_orfs_root(tmp_path / "orfs")
        executor = FakeExecutor(fail_at="place")
        runner = OrfsRunner(executor, store)
        report = runner.run(
            rtl_source=b"module fifo; endmodule", top="fifo",
            untrusted=False, orfs_root=root,
        )
        assert report.status == "UNSUPPORTED"
        assert "place" in report.reason
        # place 失败后不应继续 cts/route/finish。
        driven = [c["positionals"][-1] for c in executor.calls]
        assert driven == ["synth", "floorplan", "place"]


class TestOrfsRunnerSuccess:
    def test_full_flow_ok(self, tmp_path: Path, store: ArtifactStore) -> None:
        root = _make_fake_orfs_root(tmp_path / "orfs")
        executor = FakeExecutor()
        runner = OrfsRunner(executor, store)
        report = runner.run(
            rtl_source=b"module fifo; endmodule", top="fifo", platform="sky130hd",
            untrusted=False, orfs_root=root,
        )
        assert report.status == "OK", report.reason
        assert report.signoff is False
        assert report.simulation_pass is False
        assert report.ppa is not None
        assert report.ppa.instance_area_um2 == pytest.approx(6795.27)
        assert report.ppa.stdcell_count == 582
        assert report.ppa.setup_ws_ns == pytest.approx(6.10935)

    def test_drives_all_targets_in_order(
        self, tmp_path: Path, store: ArtifactStore,
    ) -> None:
        root = _make_fake_orfs_root(tmp_path / "orfs")
        executor = FakeExecutor()
        runner = OrfsRunner(executor, store)
        runner.run(
            rtl_source=b"module fifo; endmodule", top="fifo",
            untrusted=False, orfs_root=root,
        )
        assert [c["positionals"][-1] for c in executor.calls] == list(ORFS_TARGETS)

    def test_passes_tool_env(self, tmp_path: Path, store: ArtifactStore) -> None:
        root = _make_fake_orfs_root(tmp_path / "orfs")
        executor = FakeExecutor()
        runner = OrfsRunner(executor, store)
        runner.run(
            rtl_source=b"module fifo; endmodule", top="fifo",
            untrusted=False, orfs_root=root,
        )
        env = executor.calls[0]["env"]
        assert env["OPENROAD_EXE"].endswith("openroad")
        assert env["YOSYS_EXE"].endswith("yosys")

    def test_archives_final_artifacts(
        self, tmp_path: Path, store: ArtifactStore,
    ) -> None:
        root = _make_fake_orfs_root(tmp_path / "orfs")
        runner = OrfsRunner(FakeExecutor(), store)
        report = runner.run(
            rtl_source=b"module fifo; endmodule", top="fifo",
            untrusted=False, orfs_root=root,
        )
        for name in FINAL_ARTIFACTS:
            assert name in report.artifacts, name
        assert "6_report.json" in report.artifacts
        assert store.read_bytes(report.artifacts["6_finish.rpt"]) == b"Startpoint: reg_a\n"
        assert "congestion.rpt" not in report.artifacts

    def test_empty_drc_report_records_zero_not_archived(
        self, tmp_path: Path, store: ArtifactStore,
    ) -> None:
        """空 5_route_drc.rpt 是 OpenROAD 的 0 违规约定：记入报告字段，不归档空文件。

        artifact_file 拒绝空文件；若强行归档会把成功流程误判为 UNSUPPORTED。
        """
        root = _make_fake_orfs_root(tmp_path / "orfs")
        runner = OrfsRunner(FakeExecutor(), store)
        report = runner.run(
            rtl_source=b"module fifo; endmodule", top="fifo",
            untrusted=False, orfs_root=root,
        )
        assert report.status == "OK", report.reason
        assert report.route_drc_violations == 0
        assert "5_route_drc.rpt" not in report.artifacts

    def test_artifacts_have_checksum(self, tmp_path: Path, store: ArtifactStore) -> None:
        root = _make_fake_orfs_root(tmp_path / "orfs")
        runner = OrfsRunner(FakeExecutor(), store)
        report = runner.run(
            rtl_source=b"module fifo; endmodule", top="fifo",
            untrusted=False, orfs_root=root,
        )
        gds = report.artifacts["6_final.gds"]
        assert gds.checksum.startswith("sha256:")
        assert gds.size_bytes > 0

    def test_missing_gds_is_error(self, tmp_path: Path, store: ArtifactStore) -> None:
        """指标齐全但无 GDS：链路未走到 GDS，必须报错而非 OK。"""
        root = _make_fake_orfs_root(tmp_path / "orfs")
        executor = FakeExecutor(produce=False)
        runner = OrfsRunner(executor, store)
        report = runner.run(
            rtl_source=b"module fifo; endmodule", top="fifo",
            untrusted=False, orfs_root=root,
        )
        assert report.status == "ERROR"
        assert report.ppa is None

    def test_report_scopes_declared(self, tmp_path: Path, store: ArtifactStore) -> None:
        root = _make_fake_orfs_root(tmp_path / "orfs")
        runner = OrfsRunner(FakeExecutor(), store)
        report = runner.run(
            rtl_source=b"module fifo; endmodule", top="fifo",
            untrusted=False, orfs_root=root,
        )
        assert report.timing_scope == "single_corner_orfs_finish"
        assert report.drc_scope == "detailed_router_only"


# ---------------------------------------------------------------------------
# 沙箱模式：工具核对必须发生在容器内，宿主侧看不到 ORFS
# ---------------------------------------------------------------------------

#: ORFS 镜像内的安装根；宿主上不存在该目录。
CONTAINER_ORFS_ROOT = Path("/OpenROAD-flow-scripts")


class SandboxedFakeExecutor(FakeExecutor):
    """沙箱形态替身：``orfs.tool_probe`` 代表容器内的 ``test`` 结论。"""

    sandboxed = True
    sandbox_image = "openroad/orfs:latest"

    def __init__(self, *, absent: frozenset[str] = frozenset(), **kwargs) -> None:
        super().__init__(**kwargs)
        self._absent = absent

    def run(self, key: str, *, flags=(), positionals=(), env=None,
            cwd=None, timeout_s=None) -> ExecutionResult:
        if key != "orfs.tool_probe":
            return super().run(key, flags=flags, positionals=positionals,
                               env=env, cwd=cwd, timeout_s=timeout_s)
        self.calls.append({
            "key": key, "flags": tuple(flags), "positionals": tuple(positionals),
            "env": dict(env or {}), "cwd": cwd, "timeout_s": timeout_s,
        })
        target = positionals[0]
        if target.endswith("/openroad"):
            name = "openroad"
        elif target.endswith("/yosys"):
            name = "yosys"
        else:
            name = "flow"
        return ExecutionResult(
            command_key=key, argv=(key, *flags, *positionals),
            exit_code=1 if name in self._absent else 0,
            stdout="", stderr="", duration_s=0.0,
        )


class TestOrfsSandboxedProbe:
    def test_probe_hits_container_not_host(
        self, tmp_path: Path, store: ArtifactStore,
    ) -> None:
        """宿主上没有 ORFS 目录；容器内探测全通过 → 流程必须能跑完。

        若仍用宿主侧 ``is_file()``，这里会得到假 ``NOT_INSTALLED``。
        """
        assert not CONTAINER_ORFS_ROOT.exists()
        executor = SandboxedFakeExecutor()
        runner = OrfsRunner(executor, store)
        report = runner.run(
            rtl_source=b"module fifo; endmodule", top="fifo",
            untrusted=True, orfs_root=CONTAINER_ORFS_ROOT,
        )
        assert report.status == "OK", report.reason
        assert report.isolation == "docker"
        probes = [c for c in executor.calls if c["key"] == "orfs.tool_probe"]
        assert len(probes) == 3  # openroad / yosys / flow
        assert {c["flags"][0] for c in probes} == {"-f", "-d"}

    def test_probe_reports_missing_tool_without_driving(
        self, tmp_path: Path, store: ArtifactStore,
    ) -> None:
        executor = SandboxedFakeExecutor(absent=frozenset({"openroad"}))
        runner = OrfsRunner(executor, store)
        report = runner.run(
            rtl_source=b"module fifo; endmodule", top="fifo",
            untrusted=True, orfs_root=CONTAINER_ORFS_ROOT,
        )
        assert report.status == "NOT_INSTALLED"
        assert "openroad" in report.reason
        # 探测失败后不得驱动任何 ORFS 阶段。
        assert not [c for c in executor.calls if c["key"] == "orfs.flow"]

    def test_probe_reports_missing_flow_dir(
        self, tmp_path: Path, store: ArtifactStore,
    ) -> None:
        executor = SandboxedFakeExecutor(absent=frozenset({"flow"}))
        runner = OrfsRunner(executor, store)
        report = runner.run(
            rtl_source=b"module fifo; endmodule", top="fifo",
            untrusted=True, orfs_root=CONTAINER_ORFS_ROOT,
        )
        assert report.status == "NOT_INSTALLED"
        assert "flow 目录不存在" in report.reason
        assert not [c for c in executor.calls if c["key"] == "orfs.flow"]


class TestOrfsToolProbeWhitelist:
    def setup_method(self) -> None:
        self.registry = CommandRegistry()

    def test_registered_as_test(self) -> None:
        spec = self.registry.get("orfs.tool_probe")
        assert spec.executable == "test"
        assert {"-f", "-d"} <= set(spec.allowed_flags)

    def test_accepts_tool_path(self) -> None:
        argv = self.registry.build(
            "orfs.tool_probe", flags=("-f",),
            positionals=("/OpenROAD-flow-scripts/tools/install/OpenROAD/bin/openroad",),
        )
        assert argv == ["test", "-f",
                        "/OpenROAD-flow-scripts/tools/install/OpenROAD/bin/openroad"]

    def test_accepts_flow_dir(self) -> None:
        self.registry.build(
            "orfs.tool_probe", flags=("-d",),
            positionals=("/OpenROAD-flow-scripts/flow",),
        )

    def test_rejects_path_outside_orfs_root(self) -> None:
        with pytest.raises(CommandNotAllowedError):
            self.registry.build(
                "orfs.tool_probe", flags=("-f",), positionals=("/etc/passwd",),
            )

    def test_rejects_path_traversal(self) -> None:
        with pytest.raises(CommandNotAllowedError):
            self.registry.build(
                "orfs.tool_probe", flags=("-f",),
                positionals=("/OpenROAD-flow-scripts/../../etc/passwd",),
            )

    def test_rejects_unknown_flag(self) -> None:
        with pytest.raises(CommandNotAllowedError):
            self.registry.build(
                "orfs.tool_probe", flags=("-e",),
                positionals=("/OpenROAD-flow-scripts/flow",),
            )

    def test_rejects_multiple_positionals(self) -> None:
        with pytest.raises(CommandNotAllowedError):
            self.registry.build(
                "orfs.tool_probe", flags=("-f",),
                positionals=("/OpenROAD-flow-scripts/flow", "/OpenROAD-flow-scripts"),
            )
