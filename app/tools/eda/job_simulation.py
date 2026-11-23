"""受管容器内的固定仿真入口；复用原 CocotbRunner，不连接数据库或读取 .env。"""

from __future__ import annotations

import argparse

from app.errors import ChipDesignError
from app.observability.logging import bind_run_id, configure_logging
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import repository_root, scratch_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cocotb_runner import CocotbRunner
from app.workflow.v2.registry import get_design_profile, supported_designs


def run_registered_simulation(design: str) -> int:
    """只运行已登记 golden/可见测试；输出原生 XML 与 make 执行报告。"""
    root = repository_root()
    output = scratch_root()
    profile = get_design_profile(design, root=root)
    runner = CocotbRunner(
        ProcessExecutor(default_cwd=root),
        ArtifactStore(output / "artifacts"),
        example_dir=(root / profile.example_makefile).parent,
        design=design,
    )
    with bind_run_id(f"enterprise-{design}"):
        run = runner.run(
            run_id=f"enterprise-{design}",
            rtl=str(root / profile.golden_rtl),
            testbench=str(root / profile.visible.path),
            expected_tests=profile.visible.expected_tests,
            timeout_s=3600,
        )
    # 工作区每次独占；使用 x 模式，不覆盖历史或已有用户文件。
    for name, data in (
        ("results.xml", run.results_path.read_bytes()),
        ("execution.json", run.execution.model_dump_json().encode("utf-8")),
    ):
        with (output / name).open("xb") as handle:
            handle.write(data)
    return 0 if run.summary.passed and run.execution.ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="运行企业登记仿真")
    parser.add_argument("--design", required=True, choices=supported_designs())
    args = parser.parse_args(argv)
    configure_logging()
    try:
        return run_registered_simulation(args.design)
    except ChipDesignError as exc:
        print(f"{exc.code}: {exc.message}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
