"""确定性构建身份；只在显式运行时获取实际执行环境的工具版本。"""
from __future__ import annotations

from pathlib import Path

from app.errors import UnsupportedToolError
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import BuildKey, file_digest

RECIPE = Path(__file__).with_name("simulation.mk")


def build_key(
    executor: ProcessExecutor,
    *,
    rtl: Path,
    testbench: Path,
    trace: str = "none",
    coverage: bool = False,
    extra_sources: tuple[Path, ...] = (),
) -> BuildKey:
    versions = []
    for name in ("verilator", "cocotb", "make", "cxx"):
        result = executor.run(f"{name}.version", timeout_s=30)
        if result.exit_code != 0 or result.timed_out or not result.combined_output.strip():
            raise UnsupportedToolError("无法取得构建工具版本", tool=name)
        versions.append((name, result.combined_output.strip()))
    return BuildKey(
        trace=trace, coverage=coverage,
        isolation="docker" if executor.sandboxed else "none",
        tool_versions=tuple(versions),
        source_digest=file_digest(rtl, testbench, *extra_sources),
        recipe_digest=file_digest(RECIPE), image=executor.sandbox_image,
    )
