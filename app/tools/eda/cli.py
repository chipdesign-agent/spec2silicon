"""正式 EDA 命令装配；所有工具仅在显式 main 调用后执行。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import ValidationError

from app.errors import ChipDesignError
from app.models.enums import ArtifactKind
from app.runtime.isolation import eda_executor
from app.runtime.process import ProcessExecutor
from app.runtime.workspace import RunWorkspace, repository_root
from app.storage.artifact_store import ArtifactStore
from app.storage.factory import StorageSettings
from app.tools.eda.evidence import exclusive_text
from app.tools.eda.openroad import OpenROADRunner, PDKConfig, pdk_inputs
from app.tools.eda.probe import EDAEnvironment, probe_environment, render_compat_sections
from app.tools.eda.sby import TASKS, SbyRunner
from app.tools.eda.schematic import export_schematic
from app.tools.eda.yosys import SynthReport, YosysRunner


def collect_environment(executor: ProcessExecutor, store: ArtifactStore) -> EDAEnvironment:
    workspace = RunWorkspace.create("probe")
    with workspace.active():
        report = probe_environment(executor.for_workspace(workspace.path))
        exclusive_text(workspace.path / "environment.json", report.model_dump_json(indent=2))
        store.put_json(
            run_id=workspace.run_id, name="environment", payload=report.model_dump(mode="json"),
            kind=ArtifactKind.ENVIRONMENT,
        )
    return report


def parser_for_eda() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="演示级 EDA：显式探测、综合、形式及后端，不纳入 verify"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    probe = sub.add_parser("probe")
    probe.add_argument("--compat", action="store_true", help="仅把 COMPAT 小节文本输出到 stdout")
    probe.add_argument("--template", action="store_true", help="仅打印未探测模板，不执行任何工具")
    formal = sub.add_parser("formal")
    formal.add_argument("task", choices=(*TASKS, "fifo_all"))
    group = formal.add_mutually_exclusive_group()
    group.add_argument("--probe-first", action="store_true", help="本次先显式探测再运行任务")
    group.add_argument(
        "--environment", type=Path, help="先前探测的 environment.json，须匹配隔离模式及镜像"
    )
    synth = sub.add_parser("synth")
    synth.add_argument("--liberty", type=Path)
    synth.add_argument("--svg", action="store_true")
    backend = sub.add_parser("backend")
    backend.add_argument("--pdk-config", type=Path, required=True)
    backend.add_argument("--synth-report", type=Path)
    backend.add_argument("--clock", default="clk")
    backend.add_argument("--period-ns", type=float, default=10.0)
    backend.add_argument("--utilization", type=float, default=30.0)
    backend.add_argument("--core-space", type=float, default=5.0)
    schematic = sub.add_parser("schematic")
    schematic.add_argument("--synth-report", type=Path, required=True)
    schematic.add_argument("--max-cells", type=int, default=500)
    schematic.add_argument("--max-bits", type=int, default=20000)
    for item in (synth, backend):
        item.add_argument("--top", default="fifo")
        item.add_argument("--rtl", type=Path, action="append")
        item.add_argument("--tool", choices=("yosys", "yowasp"), default="yosys")
    for item in (probe, formal, synth, backend, schematic):
        item.add_argument(
            "--trusted", action="store_true", help="显式声明所有输入可信，允许配置 none"
        )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = parser_for_eda().parse_args(argv)
    if args.command == "probe" and args.template:
        print(render_compat_sections())
        return 0
    try:
        executor, isolation = eda_executor(trusted=args.trusted)
        store = StorageSettings.from_env().build_store(repository_root() / "artifacts")
        if args.command == "probe":
            environment = collect_environment(executor, store)
            print(
                render_compat_sections(environment) if args.compat
                else environment.model_dump_json(indent=2)
            )
            return 0 if environment.formal_status == environment.backend_status == "OK" else 2
        if args.command == "formal":
            environment = (collect_environment(executor, store) if args.probe_first else
                           EDAEnvironment.model_validate_json(args.environment.read_text("utf-8"))
                           if args.environment else None)
            tasks = (
                ("fifo_bmc", "fifo_prove", "fifo_cover") if args.task == "fifo_all"
                else (args.task,)
            )
            reports = []
            for task in tasks:
                report = SbyRunner(executor, store).run(
                    task, environment=environment, untrusted=not args.trusted
                )
                reports.append(report)
                store.put_json(
                    run_id=Path(report.workspace).name, name="isolation",
                    payload=isolation.describe(),
                )
                if report.tool_status.value != "OK":
                    break
            print(json.dumps(
                [report.model_dump(mode="json") for report in reports],
                ensure_ascii=False, indent=2,
            ))
            all_pass = len(reports) == len(tasks) and all(
                report.status == "PASS" for report in reports
            )
            return 0 if all_pass else 1
        if args.command == "schematic":
            synthesis = SynthReport.model_validate_json(args.synth_report.read_text("utf-8"))
            report = export_schematic(executor, store, netlist=synthesis.artifacts["netlist.json"],
                max_cells=args.max_cells, max_bits=args.max_bits, untrusted=not args.trusted)
        else:
            pdk = (
                PDKConfig.model_validate_json(args.pdk_config.read_text("utf-8"))
                if args.command == "backend" else None
            )
            if args.command == "backend" and args.synth_report:
                synthesis = SynthReport.model_validate_json(args.synth_report.read_text("utf-8"))
            else:
                rtl = args.rtl or [
                    repository_root() / "examples" / args.top / "rtl" / f"{args.top}.sv"
                ]
                library = pdk_inputs(pdk)["cells.lib"] if pdk else args.liberty
                synthesis = YosysRunner(executor, store).run(
                    top=args.top, rtl=rtl, liberty=library,
                    tool=args.tool, untrusted=not args.trusted,
                )
                store.put_json(
                    run_id=synthesis.run_id, name="isolation", payload=isolation.describe()
                )
            report = synthesis
            if synthesis.status == "OK":
                if args.command == "backend":
                    report = OpenROADRunner(executor, store).run(synthesis=synthesis, pdk=pdk,
                        clock=args.clock, period_ns=args.period_ns, utilization=args.utilization,
                        core_space=args.core_space, untrusted=not args.trusted)
                elif args.svg:
                    svg = export_schematic(
                        executor, store, netlist=synthesis.artifacts["netlist.json"],
                        untrusted=not args.trusted,
                    )
                    print(json.dumps({
                        "synthesis": synthesis.model_dump(mode="json"),
                        "schematic": svg.model_dump(mode="json"),
                    }, ensure_ascii=False, indent=2))
                    return 0 if svg.status == "OK" else 1
        if report.run_id:
            store.put_json(run_id=report.run_id, name="isolation", payload=isolation.describe())
        print(report.model_dump_json(indent=2))
        return 0 if report.status == "OK" else 1
    except ChipDesignError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False), file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, ValidationError) as exc:
        print(
            json.dumps({"code": "CONFIGURATION_ERROR", "message": str(exc)}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2
