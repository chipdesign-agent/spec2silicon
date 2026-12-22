"""受管容器内的固定仿真入口；复用原 CocotbRunner，不连接数据库或读取 .env。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.errors import ChipDesignError, InvalidRequestError, SimulationResultError
from app.models.execution import ExecutionResult
from app.models.rtl_bundle import BundleTextInput
from app.models.rtl_bundle import text_bundle_digest as bundle_metadata_digest
from app.observability.logging import bind_run_id, configure_logging
from app.runtime.process import ProcessExecutor, observe_tool_calls
from app.runtime.workspace import repository_root, scratch_root
from app.security.redaction import redact_text
from app.storage.artifact_store import ArtifactStore, sha256_of
from app.tools.eda.cocotb_runner import CocotbRunner
from app.tools.eda.results_xml import require_cocotb_seed
from app.tools.eda.rtl_bundle import store_bundle
from app.tools.eda.tool_trace import TOOL_TRACE_FILENAME, ObservedToolCall, ToolTrace
from app.verification.registry import managed_simulation_designs, managed_visible_suite

WAVEFORM_NAME = "waveform"
WAVEFORM_FILENAME = "dump.vcd"
WAVEFORM_LIMIT = 16 * 1024 * 1024
FROZEN_SEED = 20261112
FROZEN_FIFO_FILENAME = "frozen_fifo_inputs.json"
FROZEN_FIFO_COMMAND = ("python", "-B", "-m", "app.tools.eda.job_simulation", "--design", "fifo", "--frozen-fifo")
_FROZEN_PACKAGE = (
    "examples/fifo/spec.yaml", "examples/fifo/verification/fifo_test.py", "app/models/reference/fifo_model.py",
)
_FROZEN_EXAMPLE_MAKEFILE = "examples/fifo/Makefile"
_FROZEN_RECIPE = (
    "app/tools/eda/job_simulation.py", "app/tools/eda/cocotb_runner.py", "app/tools/eda/simulation.mk",
    "app/tools/eda/profiles.py", "app/tools/eda/build.py", "app/tools/eda/rtl_bundle.py",
    "app/tools/eda/results_xml.py", "app/tools/eda/failure_window.py",
    "app/runtime/process.py", "app/runtime/whitelist.py", "app/workflow/v2/registry.py",
)


class FrozenFifoInputs(BaseModel):
    """由只读镜像内的入口记录实际读取的可见测试、参考模型与执行配方。"""

    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: Literal[1] = 1
    package_digest: str = Field(pattern=r"^sha256:[a-f0-9]{64}$")
    recipe_digest: str = Field(pattern=r"^sha256:[a-f0-9]{64}$")
    seed: Literal[20261112] = FROZEN_SEED

    @classmethod
    def from_image(cls, root: Path) -> FrozenFifoInputs:
        def digest(paths: tuple[str, ...]) -> str:
            files = {}
            for path in paths:
                file = root / path
                if (not file.is_file() or file.resolve() != file or not 0 < file.stat().st_size <= 1024 * 1024):
                    raise InvalidRequestError("固定镜像配方或可见测试文件缺失、越界或越限", path=path)
                files[path] = sha256_of(file.read_bytes())
            return bundle_metadata_digest(files)

        recipe = {path.relative_to(root).as_posix() for path in (root / "app").rglob("*")
                  if path.suffix in {".py", ".mk"}}.difference(_FROZEN_PACKAGE)
        recipe.add(_FROZEN_EXAMPLE_MAKEFILE)
        if len(recipe) > 128 or not set(_FROZEN_RECIPE) <= recipe:
            raise InvalidRequestError("冻结镜像源码清单越限或缺失登记配方")
        return cls(package_digest=digest(_FROZEN_PACKAGE), recipe_digest=digest(tuple(sorted(recipe))))

    def verify_execution(self, trace: ToolTrace, xml: bytes) -> None:
        argv = trace.calls[-1].execution.argv
        for key, expected in {
            "FIFO_SEED": str(self.seed), "COCOTB_RANDOM_SEED": str(self.seed), "TEST_MODULE": "fifo_test",
            "VERIF_DIR": "/src/examples/fifo/verification", "REPO_ROOT": "/src",
        }.items():
            if [word for word in argv if word.startswith(f"{key}=")] != [f"{key}={expected}"]:
                raise ValueError("逐工具回执与固定验证配方不一致")
        if argv[1:3] != ("-f", "/src/app/tools/eda/simulation.mk"):
            raise ValueError("逐工具回执未使用镜像内配方")
        require_cocotb_seed(xml, self.seed)


def verify_waveform(raw: bytes, argv: tuple[str, ...]) -> None:
    header, marker, data = raw.partition(b"$enddefinitions")
    if (not 0 < len(raw) <= WAVEFORM_LIMIT or argv.count("WAVES=1") != 1
            or not marker or b"$timescale" not in header or b"$var " not in header
            or not data.lstrip().startswith(b"$end") or b"\n#" not in data):
        raise ValueError("受管仿真缺少有效的原生 VCD 波形")


def _print_simulation_output(execution: ExecutionResult) -> None:
    """Route bounded diagnostics to the managed execution log, even without a verdict."""
    limit = 6000
    for name, output, capture_truncated in (
        ("stdout", execution.stdout, execution.stdout_truncated),
        ("stderr", execution.stderr, execution.stderr_truncated),
    ):
        safe = redact_text(output).strip()
        if not safe:
            continue
        if len(safe) > limit:
            safe = f"{safe[:limit // 2]}\n… output excerpt …\n{safe[-limit // 2:]}"
        note = " (capture truncated)" if capture_truncated else ""
        print(f"--- {name}{note} ---\n{safe}", file=sys.stderr)
    status = "timeout" if execution.timed_out else f"exit {execution.exit_code}"
    print(f"{execution.command_key} · {status}", file=sys.stderr, flush=True)


def run_registered_simulation(design: str, *, frozen_fifo: bool = False, waves: bool = False) -> int:
    """只运行绑定快照与登记可见测试；没有仓库 golden RTL 回退。"""
    root = repository_root()
    output = scratch_root()
    if frozen_fifo and (design != "fifo" or root != Path("/src") or waves):
        raise InvalidRequestError("冻结验证合同当前仅登记镜像内的 FIFO 可见套件")
    makefile, suite = managed_visible_suite(design, root=root)
    frozen = FrozenFifoInputs.from_image(root) if frozen_fifo else None
    source = BundleTextInput.model_validate_json(Path("/src/design/bundle.json").read_bytes())
    if source.top != design:
        raise InvalidRequestError("绑定工程 top 与登记命令不一致")
    store = ArtifactStore(output / "artifacts")
    bundle = store_bundle(store, f"enterprise-{design}", source)
    runner = CocotbRunner(
        ProcessExecutor(default_cwd=root),
        store,
        example_dir=(root / makefile).parent,
        design=design,
    )
    calls: list[ObservedToolCall] = []
    with bind_run_id(f"enterprise-{design}"), observe_tool_calls(
        lambda start, end, result: calls.append(ObservedToolCall(started_at=start, finished_at=end, execution=result)),
    ):
        try:
            run = runner.run(
                run_id=f"enterprise-{design}",
                bundle=bundle,
                testbench=str(root / suite.path),
                expected_tests=suite.expected_tests,
                timeout_s=3600,
                seed=frozen.seed if frozen else None,
                cocotb_seed=frozen.seed if frozen else None,
                verification_digest=frozen.package_digest if frozen else None,
                waves=waves,
            )
        except SimulationResultError:
            if calls and calls[-1].execution.command_key == "make.bundle_sim":
                _print_simulation_output(calls[-1].execution)
            raise
    if not run.summary.passed or not run.execution.ok:
        _print_simulation_output(run.execution)
    xml = run.results_path.read_bytes()
    trace = ToolTrace(calls=tuple(calls))
    if frozen is not None:
        frozen.verify_execution(trace, xml)
    # 工作区每次独占；使用 x 模式，不覆盖历史或已有用户文件。
    outputs = {
        "results.xml": xml,
        "execution.json": run.execution.model_dump_json().encode("utf-8"),
        TOOL_TRACE_FILENAME: trace.model_dump_json().encode("utf-8"),
        "snapshot_input.sha256": bundle_metadata_digest(source.model_dump(mode="json")).encode("ascii"),
    }
    if waves:
        wave = run.summary.waveform
        if wave is None or not 0 < wave.size_bytes <= WAVEFORM_LIMIT:
            raise ValueError("受管仿真缺少有效的原生 VCD 波形")
        vcd = store.read_bytes(wave)
        verify_waveform(vcd, run.execution.argv)
        outputs[WAVEFORM_FILENAME] = vcd
    if frozen is not None:
        outputs[FROZEN_FIFO_FILENAME] = frozen.model_dump_json().encode("utf-8")
    for name, data in outputs.items():
        with (output / name).open("xb") as handle:
            handle.write(data)
    return 0 if run.summary.passed and run.execution.ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="运行企业登记仿真")
    parser.add_argument("--design", required=True, choices=managed_simulation_designs())
    parser.add_argument("--frozen-fifo", action="store_true")
    parser.add_argument("--waves", action="store_true")
    args = parser.parse_args(argv)
    configure_logging()
    try:
        return run_registered_simulation(args.design, frozen_fifo=args.frozen_fifo, waves=args.waves)
    except ChipDesignError as exc:
        print(f"{exc.code}: {exc.message}")
        return 1
    except ValueError:
        print("INVALID_NATIVE_WAVEFORM_OR_INPUT")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
