"""受管容器内的固定 Formal、Synthesis 和 Netlist 入口。"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Literal, cast

from app.errors import ChipDesignError, ConfigurationError, ToolNotInstalledError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind, Verdict
from app.models.execution import ExecutionResult
from app.models.rtl_bundle import MAX_BUNDLE_BYTES, BundleTextInput, text_bundle_digest
from app.runtime.process import ProcessExecutor, observe_tool_calls
from app.runtime.workspace import repository_root, scratch_root
from app.security.redaction import redact_text
from app.storage.artifact_store import ArtifactStore, sha256_of
from app.tools.eda.native_file import read_native_file
from app.tools.eda.probe import EDAEnvironment, group_status, probe_tool
from app.tools.eda.rtl_bundle import store_bundle
from app.tools.eda.sby import SbyRunner, verify_assertion_inventory, verify_assertion_locations, verify_native_status
from app.tools.eda.schematic import NETLIST_MAX_BYTES, export_schematic, measure_netlist, validate_svg
from app.tools.eda.tool_trace import TOOL_TRACE_FILENAME, ObservedToolCall, ToolTrace, redact_execution
from app.tools.eda.yosys import YosysRunner, verify_synthesis_outputs

AdvancedKind = Literal["formal", "synthesis", "netlist"]
KINDS = ("formal", "synthesis", "netlist")
FORMAL_TASK = "fifo_bmc"
FORMAL_PROBES = ("yosys", "slang", "sby", "z3")
NOT_INSTALLED = 64
UNSUPPORTED = 66
TIMEOUT = 67
TOO_LARGE = 68
INVALID_OUTPUT = 69
UNAVAILABLE = MappingProxyType({
    NOT_INSTALLED: "NOT_INSTALLED", UNSUPPORTED: "UNSUPPORTED", TOO_LARGE: "TOO_LARGE",
    INVALID_OUTPUT: "NATIVE_EDA_OUTPUT_INVALID",
})
_OUTCOMES = {status: code for code, status in UNAVAILABLE.items()} | {"TIMEOUT": TIMEOUT}
_INPUT_ROOT = Path("/src/design")
_FORMAL_LIMIT = 16 * 1024**2
# Matches the unified Run artifact store. netlistsvg has a separate preview budget.
SYNTHESIS_NETLIST_MAX_BYTES = 64 * 1024**2
MAX_NETLIST_CELLS = 500
MAX_NETLIST_BITS = 20_000
_EXPECTED_COMMANDS = MappingProxyType({
    "formal": (("yosys.version", "yosys.slang", "sby.version", "z3.version", "sby.task"), ("checked.sby",)),
    "synthesis": (("yosys.version", "yosys.synth"), ("-Q", "-T", "-l", "yosys.log", "-s", "synth.ys")),
    "netlist": (("netlistsvg.version", "netlistsvg.render"), ("-o", "schematic.svg", "netlist.json")),
})

# 固定文件名、产物类型和字节上限也是宿主暂存的边界。
ARTIFACTS = MappingProxyType({
    "formal": (
        ("formal_status", "status", ArtifactKind.FORMAL, 4096),
        ("formal_engine", "logfile.txt", ArtifactKind.LOG, _FORMAL_LIMIT),
        ("formal_inventory", "assertion_inventory.il", ArtifactKind.FORMAL, _FORMAL_LIMIT),
    ),
    "synthesis": (
        ("synthesis_stat", "stat.rpt", ArtifactKind.BACKEND, 1024**2),
        ("netlist_json", "netlist.json", ArtifactKind.BACKEND, SYNTHESIS_NETLIST_MAX_BYTES),
        ("netlist_verilog", "netlist.v", ArtifactKind.BACKEND, _FORMAL_LIMIT),
        ("synthesis_log", "yosys.log", ArtifactKind.LOG, _FORMAL_LIMIT),
    ),
    "netlist": (("netlist_svg", "schematic.svg", ArtifactKind.BACKEND, _FORMAL_LIMIT),),
})


def assess_advanced(
    kind: AdvancedKind, *, top: str, raw: Mapping[str, bytes], trace: ToolTrace, execution: ExecutionResult,
    upstream_netlist: bytes | None = None,
) -> tuple[Verdict, dict]:
    """由发布者与历史复验共用，计数只读取校验后的原生报告。"""
    keys, argv = _EXPECTED_COMMANDS[kind]
    calls = trace.calls
    if (tuple(call.execution.command_key for call in calls) != keys or calls[-1].execution != execution
            or execution.argv[1:] != argv or execution.timed_out or any(
                a.finished_at > b.started_at for a, b in zip(calls[:-1], calls[1:], strict=True)
            ) or any(not probe.execution.ok or probe.execution.stdout_truncated or probe.execution.stderr_truncated
                     or not probe.execution.combined_output.strip() for probe in calls[:-1])):
        raise ValueError("原生阶段工具轨迹、版本探测或固定命令不符")
    if set(raw) != {name for name, _, _, _ in ARTIFACTS[kind]} or any(
        not 0 < len(raw[name]) <= limit for name, _, _, limit in ARTIFACTS[kind]
    ):
        raise ValueError("原生产物缺失、超限或超出登记合同")
    if kind == "formal":
        if top != "fifo":
            raise ValueError("形式任务 Top 不在登记范围")
        sva = (repository_root() / "examples/fifo/formal/fifo_sva.sv").read_text("utf-8")
        inventory = raw["formal_inventory"].decode("utf-8")
        counts = verify_assertion_inventory(sva, inventory)
        verify_assertion_locations(top, counts, inventory)
        status = verify_native_status(raw["formal_status"].decode("utf-8"), raw["formal_engine"].decode("utf-8"),
                                      "bmc", expected_covers=counts["covers"])
        if (status, execution.exit_code) not in {("PASS", 0), ("FAIL", 2)}:
            raise ValueError("SBY BMC 原生结论与工具状态不符")
        return Verdict(status), {"assertions": counts["assertions"], "covers": counts["covers"]}
    if not execution.ok:
        raise ValueError("工具未正常结束，不发布成功产物")
    if kind == "synthesis":
        metrics = verify_synthesis_outputs(raw["synthesis_stat"].decode("utf-8"), raw["netlist_json"], top=top)
        measure_netlist(raw["netlist_json"], max_bytes=SYNTHESIS_NETLIST_MAX_BYTES)
        return Verdict.PASS, {"cells": metrics["cells"], "cell_types": metrics["cell_types"]}
    if upstream_netlist is None:
        raise ValueError("网表预览缺少已发布的综合输入")
    cells, bits = measure_netlist(upstream_netlist)
    if cells > MAX_NETLIST_CELLS or bits > MAX_NETLIST_BITS:
        raise ValueError("网表超过登记渲染范围")
    validate_svg(raw["netlist_svg"])
    return Verdict.PASS, {"cells": cells, "connection_bits": bits}


def _formal_environment(executor: ProcessExecutor) -> EDAEnvironment:
    items = {name: probe_tool(executor, name) for name in FORMAL_PROBES}
    status = group_status(list(items.values()))
    return EDAEnvironment(captured_at=datetime.now(UTC), isolation="none", items=items,
                          formal_status=status, backend_status="UNSUPPORTED", solver="z3" if status == "OK" else None)


def _native_refs(
    kind: AdvancedKind, executor: ProcessExecutor, store: ArtifactStore,
) -> tuple[int, str, dict[str, ArtifactRef]]:
    if kind == "netlist":
        raw = read_native_file(_INPUT_ROOT, "netlist.json", limit=SYNTHESIS_NETLIST_MAX_BYTES)
        if len(raw) > NETLIST_MAX_BYTES:
            _print_size_limit(kind, "netlist.json", len(raw), NETLIST_MAX_BYTES)
            return TOO_LARGE, "", {}
        ref = store.put_bytes(run_id="managed-netlist", name="netlist_json", filename="netlist.json",
                              kind=ArtifactKind.BACKEND, data=raw)
        probe = probe_tool(executor, "netlistsvg")
        if probe.status != "OK":
            return _OUTCOMES[probe.status], sha256_of(raw), {}
        report = export_schematic(executor, store, netlist=ref, max_cells=MAX_NETLIST_CELLS,
                                  max_bits=MAX_NETLIST_BITS, untrusted=False)
        refs = {"netlist_svg": report.artifacts["svg"]} if report.status == "OK" else {}
        return 0 if refs else _OUTCOMES.get(report.status, 2), sha256_of(raw), refs

    source = BundleTextInput.model_validate_json(read_native_file(
        _INPUT_ROOT, "bundle.json", limit=6 * MAX_BUNDLE_BYTES + 128 * 1024,
    ))
    receipt = text_bundle_digest(source.model_dump(mode="json"))
    if kind == "formal" and source.top != "fifo":
        raise ConfigurationError("受管形式任务仅接受登记 FIFO Top")
    bundle = store_bundle(store, "managed-" + kind, source)
    # 上层已启动受管容器；工具子进程不再嵌套 Docker。
    if kind == "synthesis":
        report = YosysRunner(executor, store).run(top=bundle.top, bundle=bundle, untrusted=False)
        refs = {name: report.artifacts[filename] for name, filename, _, _ in ARTIFACTS[kind]} if (
            report.status == "OK"
        ) else {}
        return 0 if refs else _OUTCOMES.get(report.status, 2), receipt, refs

    proof = SbyRunner(executor, store).run(FORMAL_TASK, bundle=bundle, untrusted=False,
                                           environment=_formal_environment(executor))
    if proof.status not in {"PASS", "FAIL"}:
        return _OUTCOMES.get(proof.tool_status.value, UNSUPPORTED), receipt, {}
    status, check = proof.status_artifact, proof.assertion_check_artifact
    if status is None or check is None or len(proof.engine_log_artifacts) != 1:
        raise ConfigurationError("登记 BMC 缺少原生状态、引擎日志或优化前属性库存")
    inventory = ArtifactRef.model_validate(json.loads(store.read_bytes(check))["inventory"])
    return int(proof.status == "FAIL"), receipt, {
        "formal_status": status, "formal_engine": proof.engine_log_artifacts[0], "formal_inventory": inventory,
    }


def _print_size_limit(kind: AdvancedKind, filename: str, size: int, limit: int) -> None:
    print(f"{kind}: TOO_LARGE {filename} ({size} bytes, limit {limit} bytes)", file=sys.stderr)


def run_registered_advanced(kind: AdvancedKind) -> int:
    output = scratch_root()
    store = ArtifactStore(output / "artifacts")
    calls: list[ObservedToolCall] = []
    with observe_tool_calls(lambda start, end, result: calls.append(
        ObservedToolCall(started_at=start, finished_at=end, execution=redact_execution(result)),
    )):
        code, receipt, refs = _native_refs(kind, ProcessExecutor(), store)
    if not refs:
        return code
    native = []
    for name, filename, artifact_kind, limit in ARTIFACTS[kind]:
        ref = refs[name]
        if ref.kind is not artifact_kind and (name, ref.kind) != ("synthesis_log", ArtifactKind.BACKEND):
            raise ConfigurationError("受管原生产物类型不符", name=name)
        if ref.filename != filename or ref.size_bytes <= 0:
            raise ConfigurationError(f"受管原生产物文件名不符或文件为空 ({filename})")
        if ref.size_bytes > limit:
            _print_size_limit(kind, filename, ref.size_bytes, limit)
            return TOO_LARGE
        native.append((filename, store.read_bytes(ref)))
    trace = ToolTrace(calls=tuple(calls))
    metadata = (
        ("execution.json", trace.calls[-1].execution.model_dump_json().encode("utf-8")),
        (TOOL_TRACE_FILENAME, trace.model_dump_json().encode("utf-8")),
        ("snapshot_input.sha256", receipt.encode("ascii")),
    )
    for filename, data in (*native, *metadata):
        with (output / filename).open("xb") as handle:
            handle.write(data)
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", required=True, choices=KINDS)
    kind = cast(AdvancedKind, parser.parse_args(argv).stage)
    try:
        return run_registered_advanced(kind)
    except ToolNotInstalledError:
        return NOT_INSTALLED
    except ChipDesignError as exc:
        print(f"{kind}: {exc.code} {redact_text(exc.message)[:512]}", file=sys.stderr)
        return INVALID_OUTPUT
    except (OSError, ValueError, KeyError) as exc:
        print(f"{kind}: NATIVE_EDA_OUTPUT_INVALID ({type(exc).__name__})", file=sys.stderr)
        return INVALID_OUTPUT


if __name__ == "__main__":
    raise SystemExit(main())
