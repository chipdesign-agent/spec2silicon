"""Phase 8b：在 cda-eda 沙箱（docker 隔离）内抽检突变体，验证"检出/未检出"判定与宿主一致。

为什么单独一个入口而不是重跑全量：
* 容器内每次 Verilator 构建都要重编译 C++，全量 250 个突变体成本过高；
* 抽样覆盖四类结论（可见检出 / 仅隐藏检出 / 等价突变 / 编译失败），足以验证
  判定链路在两种环境下等价，且容器内构建落在 ``sim_build/docker/<tag>`` 不影响宿主产物。

隔离参数完全复用生产链路（``app/runtime/isolation.py``）：镜像来自 ``EDA_DOCKER_IMAGE``，
``--network=none``、``--cap-drop=ALL``、``--security-opt=no-new-privileges``、仓库根只读 +
``examples/<design>/{sim_build,out}`` 可写；容器内 Python 与 EDA 环境为 ``/opt/eda/env``。

用法
----
    EDA_DOCKER_IMAGE=cda-eda:6.8 python -m bench.mutants.docker_sample --samples 12
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

from app.models.enums import IsolationMode
from app.runtime.env import with_eda_on_path
from app.runtime.isolation import (
    ensure_writable_mounts,
    resolve_sandbox,
    sandbox_mount_plan,
)
from app.runtime.process import ProcessExecutor
from bench.mutants import campaign
from bench.mutants.mutate import DESIGNS, REPO_ROOT, generate, load_source

OUT_PATH = Path(__file__).resolve().parent / "docker_sample.json"
CONTAINER_PYTHON = "/opt/eda/env/bin/python"
CONTAINER_EDA_ENV = "/opt/eda/env"

VERDICT_ORDER = ("killed_visible", "killed_hidden", "equivalent", "compile_failed", "other")


def _select(outcomes: list[dict[str, object]], per_verdict: int) -> list[dict[str, object]]:
    """按结论分层抽样，保证每类结论都有代表（不可用时跳过该类）。"""
    buckets: dict[str, list[dict[str, object]]] = {}
    for outcome in outcomes:
        buckets.setdefault(str(outcome["verdict"]), []).append(outcome)
    selected: list[dict[str, object]] = []
    for verdict in VERDICT_ORDER:
        items = sorted(buckets.get(verdict, []), key=lambda item: str(item["mutant_id"]))
        selected.extend(items[:per_verdict])
    return selected


def _docker_engine() -> dict[str, str]:
    result = subprocess.run(
        ["docker", "info", "--format", "{{.ServerVersion}}"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    return {"exit_code": result.returncode, "server_version": (result.stdout or "").strip()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 8b 沙箱抽检")
    parser.add_argument("--samples", type=int, default=12, help="每类结论最多抽几个")
    parser.add_argument("--image", default=os.environ.get("EDA_DOCKER_IMAGE", "cda-eda:6.8"))
    parser.add_argument("--timeout", type=float, default=600.0)
    args = parser.parse_args(argv)

    os.environ.setdefault("EDA_DOCKER_IMAGE", args.image)
    engine = _docker_engine()
    if engine["exit_code"] != 0:
        print(json.dumps({"error": "docker info 失败，按规则停止", **engine}, ensure_ascii=False))
        return 3

    report = json.loads(campaign.REPORT_PATH.read_text(encoding="utf-8"))
    seed = int(report["seed"])
    candidates = {
        candidate.mutant_id: candidate
        for name in DESIGNS
        for candidate in generate(load_source(name), design=name, seed=seed)
    }
    selected = _select(report["outcomes"], args.samples)
    if not selected:
        print("没有可抽检的突变体（先跑 python -m bench.mutants.campaign）")
        return 2

    executor = ProcessExecutor(base_env=with_eda_on_path(os.environ), default_cwd=REPO_ROOT)
    plan = resolve_sandbox(executor, requested=IsolationMode.DOCKER, require=True)
    if not plan.sandboxed:
        print(
            json.dumps({"error": "沙箱不可用，按规则停止", **plan.describe()}, ensure_ascii=False)
        )
        return 3

    # 容器内必须用容器自己的解释器与 EDA 环境变量。
    os.environ["CDA_PYTHON"] = CONTAINER_PYTHON
    os.environ["EDA_ENV"] = CONTAINER_EDA_ENV
    os.environ["EDA_DOCKER_IMAGE"] = args.image

    records: list[dict[str, object]] = []
    consistent = 0
    for outcome in selected:
        mutant_id = str(outcome["mutant_id"])
        design = str(outcome["design"])
        spec = DESIGNS[design]
        design_plan = sandbox_mount_plan(
            plan, repo_root=REPO_ROOT, example_dir=spec.example_dir, read_only=True
        )
        ensure_writable_mounts(design_plan)
        campaign.ARGV_WRAPPER = (
            lambda inner, cwd, timeout_s, _plan=design_plan: _plan.wrap(
                inner, cwd=cwd, timeout_s=timeout_s
            )
        )
        result = campaign._classify(
            candidates[mutant_id],
            campaign.WORK_DIR / design / f"{mutant_id}.sv",
            timeout=args.timeout,
            log_dir=campaign.WORK_DIR / design / "docker",
        )
        host_verdict = str(outcome["verdict"])
        ok = result.verdict == host_verdict
        consistent += int(ok)
        sim_build = spec.example_dir / "sim_build" / "docker" / mutant_id
        records.append(
            {
                "mutant_id": mutant_id,
                "design": design,
                "operator": outcome["operator"],
                "bug_line": outcome["bug_line"],
                "host_verdict": host_verdict,
                "docker_verdict": result.verdict,
                "consistent": ok,
                "detail": result.detail,
                "seconds": result.seconds,
                "docker_sim_build": str(sim_build.relative_to(REPO_ROOT)),
                "docker_sim_build_exists": sim_build.is_dir(),
            }
        )
        print(
            f"{mutant_id}: host={host_verdict} docker={result.verdict} "
            f"{'OK' if ok else 'MISMATCH'} ({result.seconds}s)",
            flush=True,
        )

    payload = {
        "schema_version": 1,
        "image": args.image,
        "docker_server_version": engine["server_version"],
        "isolation": plan.describe(),
        "seed": seed,
        "sampled": len(records),
        "consistent": consistent,
        "consistent_rate": round(consistent / len(records), 4) if records else 0.0,
        "samples": records,
    }
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "sampled": len(records),
                "consistent": consistent,
                "report": str(OUT_PATH.relative_to(REPO_ROOT)),
            },
            ensure_ascii=False,
        )
    )
    return 0 if consistent == len(records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
