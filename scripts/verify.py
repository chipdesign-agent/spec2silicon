#!/usr/bin/env python3
"""``make verify`` 的统一入口：ruff 静态检查 → 严格测试 → FIFO 真实仿真 → Phase 5.5 门禁。

为什么不直接在 Makefile 里串四条命令：

* make 遇到非零退出码只报 ``Error 1``，无法区分"断言失败"和"基础设施坏了"；
* 本脚本识别 ``INFRA_FAULT``（pytest 侧用专用退出码 69 表达），给出明确提示，
  并且**最多自动重试一次**——基础设施抖动重试一次是合理的，无限重试会把真问题埋掉；
* 每个阶段都打印真实 argv、退出码与耗时，便于直接抄进 PROGRESS / 证据文件。

ruff 放在第一阶段：风格问题十几秒就能发现，不该等到跑完 docker 仿真才报。
命令可通过 ``CDA_VERIFY_RUFF`` 覆盖（默认 ``uv tool run --offline ruff``），
未装 ruff 时以非零退出码失败而不是静默跳过。

退出码：全部通过 → 0；任一阶段断言失败 → 该阶段的退出码；基础设施故障 → 69。
"""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

#: 与 tests/support/infra_fault.py 保持一致（本脚本刻意不 import tests，避免测试路径污染）
INFRA_FAULT_EXIT_CODE = 69
INFRA_FAULT_PREFIX = "INFRA_FAULT"

#: 自动重试上限：只对 INFRA_FAULT 生效，且不超过 1 次
MAX_INFRA_RETRIES = 1

#: ruff 命令覆盖点：默认值与 Makefile 的 RUFF 一致（uv 工具缓存，不进项目 venv）
RUFF_ENV = "CDA_VERIFY_RUFF"
DEFAULT_RUFF = "uv tool run --offline ruff"
LINT_PATHS = ("app", "tests")


def _ruff_argv() -> list[str]:
    """构造 lint 阶段 argv；uv 解析成绝对路径，避免非登录 shell 里 PATH 缺失。"""

    parts = shlex.split(os.environ.get(RUFF_ENV) or DEFAULT_RUFF)
    if parts and parts[0] == "uv":
        parts[0] = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv")
    return [*parts, "check", *LINT_PATHS]


@dataclass(frozen=True)
class Stage:
    name: str
    argv: list[str]
    env: dict[str, str]
    hint: str


def _python() -> str:
    return sys.executable


def _stages(python: str, record_dir: Path) -> list[Stage]:
    strict_env = {"CDA_STRICT_CI": "1"}
    # Phase E1.7：门禁 replay 必须锚定录制时的补丁契约口径（v1 = strict），否则 v2 提示词
    # 会让整批录制指纹失配、门禁退化成 exit=2。**只注入 p55-gate 阶段**：pytest 阶段里
    # 有"默认口径是 soft"的断言，全局设置 CONTRACT_MODE 会让这些单元测试假失败。
    gate_env = {**strict_env, "CONTRACT_MODE": os.environ.get("P55_CONTRACT_MODE", "strict")}
    return [
        Stage(
            name="lint",
            argv=_ruff_argv(),
            env={},
            hint=f"ruff 静态检查（{', '.join(LINT_PATHS)}；{RUFF_ENV} 可覆盖命令）",
        ),
        Stage(
            name="strict",
            argv=[python, "-m", "pytest", "tests", "-q", "-W", "error", "-p", "no:cacheprovider"],
            env=strict_env,
            hint="单元/集成测试（docker_stress 默认不跑）",
        ),
        Stage(
            name="fifo-verify",
            argv=[python, "scripts/run_fifo_sim.py", "--expected-tests", "7"],
            env={},
            hint="FIFO 真实仿真（结论来自 results.xml 计数）",
        ),
        Stage(
            name="p55-gate",
            argv=[
                python,
                "scripts/p55_gate.py",
                "--record-dir",
                str(record_dir),
            ],
            env=gate_env,
            hint="Phase 5.5 门禁（确定性校验 + replay 基准）",
        ),
    ]


def _run(stage: Stage) -> tuple[int, float]:
    env = dict(os.environ)
    env.update(stage.env)
    print(f"\n==> [{stage.name}] {stage.hint}", flush=True)
    print(f"$ {' '.join(stage.argv)}", flush=True)
    started = time.monotonic()
    try:
        completed = subprocess.run(stage.argv, cwd=str(REPO_ROOT), env=env, check=False)
    except FileNotFoundError as exc:
        elapsed = time.monotonic() - started
        print(f"<== [{stage.name}] 无法启动：{exc}（{elapsed:.1f}s）", flush=True)
        return INFRA_FAULT_EXIT_CODE, elapsed
    elapsed = time.monotonic() - started
    print(f"<== [{stage.name}] 退出码 {completed.returncode}（{elapsed:.1f}s）", flush=True)
    return completed.returncode, elapsed


def _infra_banner(stage: Stage, attempt: int) -> None:
    print(
        "\n"
        f"{INFRA_FAULT_PREFIX}：基础设施不可用（阶段 {stage.name}）——"
        "这不是断言失败，也不是代码缺陷。\n"
        "  排查：Docker daemon、MySQL test 库或 MinIO test 桶是否已启动并完成显式初始化。\n"
        "  说明：压测类用例（docker_stress）默认不参与 make verify，请单独用 make docker-stress。",
        flush=True,
    )
    if attempt <= MAX_INFRA_RETRIES:
        print(f"  处理：自动重试该阶段（{attempt}/{MAX_INFRA_RETRIES}）。", flush=True)
    else:
        print(
            f"  处理：已重试 {MAX_INFRA_RETRIES} 次仍为 INFRA_FAULT，停止自动重试；"
            f"本轮以退出码 {INFRA_FAULT_EXIT_CODE} 结束，请修复环境后手动重跑。",
            flush=True,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="统一 verify 入口（识别 INFRA_FAULT 并最多重试一次）")
    parser.add_argument("--python", default=_python(), help="跑 pytest / 门禁的解释器")
    parser.add_argument(
        "--record-dir",
        default=str(REPO_ROOT / "out" / "records-p55-live"),
        help="Phase 5.5 replay 基准的录制目录",
    )
    parser.add_argument(
        "--only",
        action="append",
        default=None,
        choices=[stage.name for stage in _stages(_python(), REPO_ROOT)],
        help="只跑指定阶段（可重复）",
    )
    args = parser.parse_args(argv)

    if shutil.which("docker") is None:
        print("提示：PATH 中没有 docker CLI，docker 相关用例会报 INFRA_FAULT。", flush=True)

    stages = _stages(args.python, Path(args.record_dir))
    if args.only:
        stages = [stage for stage in stages if stage.name in set(args.only)]

    for stage in stages:
        attempt = 1
        while True:
            code, _ = _run(stage)
            if code == 0:
                break
            if code != INFRA_FAULT_EXIT_CODE:
                print(f"\nverify: 阶段 {stage.name} 失败（退出码 {code}），后续阶段不再执行。")
                return code
            _infra_banner(stage, attempt)
            if attempt > MAX_INFRA_RETRIES:
                return INFRA_FAULT_EXIT_CODE
            attempt += 1

    print(
        "\nverify: ruff、严格测试、FIFO 真实仿真与 Phase 5.5 门禁均通过"
        "（仿真结论见上方 results.xml 计数）。"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI 入口
    raise SystemExit(main())
