"""环境探测入口（Phase 1）。

用法（WSL 内）：
    ~/.venvs/cda/bin/python scripts/probe_env.py --json artifacts/_env/environment.json

结论全部来自真实命令输出：工具缺失时输出 ``NOT_INSTALLED``，不会推测版本。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.observability.logging import configure_logging  # noqa: E402
from app.runtime.env import with_eda_on_path  # noqa: E402
from app.runtime.process import ProcessExecutor  # noqa: E402
from app.runtime.whitelist import CommandRegistry  # noqa: E402
from app.tools.eda.registry import default_adapters, probe_environment  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="探测本机 EDA 工具链可用性")
    parser.add_argument("--json", type=Path, default=None, help="把结果写入指定 JSON 文件")
    parser.add_argument("--repo", type=Path, default=REPO_ROOT, help="工作目录（默认仓库根）")
    args = parser.parse_args(argv)

    configure_logging()
    # 把 ~/.local/eda/bin（CHIPDESIGN_EDA_PREFIX 可覆盖）前置到 PATH，
    # 这样探测结果反映的是仿真实际会用到的工具链。
    executor = ProcessExecutor(
        CommandRegistry(), base_env=with_eda_on_path(os.environ), default_cwd=args.repo
    )
    report = probe_environment(executor, adapters=default_adapters(executor))

    print(f"# 环境探测 host={report.host}")
    print(report.markdown_table())

    unusable = [probe.tool for probe in report.probes if not probe.usable]
    if unusable:
        print(f"\n不可用工具：{', '.join(unusable)}（不构成 Phase 2 的仿真证据）")

    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            report.model_dump_json(indent=2),
            encoding="utf-8",
        )
        print(f"\n已写入 {args.json}")

    # 探测本身是信息性的：工具缺失不返回非 0，避免把"环境不完整"误报成"探测失败"。
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
