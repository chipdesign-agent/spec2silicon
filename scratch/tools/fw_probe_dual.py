"""Probe: run the dual-recorder fixture through the real CocotbRunner."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

REPO = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent")
sys.path.insert(0, str(REPO))

from app.runtime.env import with_eda_on_path  # noqa: E402
from app.runtime.process import ProcessExecutor  # noqa: E402
from app.storage.artifact_store import ArtifactStore  # noqa: E402
from app.tools.eda.cocotb_runner import CocotbRunner  # noqa: E402

STORE = REPO / "scratch" / "fw-dual-probe"
shutil.rmtree(STORE, ignore_errors=True)
store = ArtifactStore(STORE)
executor = ProcessExecutor(base_env=with_eda_on_path(os.environ), default_cwd=REPO)
runner = CocotbRunner(executor, store, example_dir=REPO / "examples" / "fifo", design="fifo")
bench = "../../tests/fixtures/evidence_dual/evidence_dual_bench.py"
run = runner.run(run_id="dualprobe", rtl="rtl/fifo.sv", seed=20261112,
                 expected_tests=2, testbench=bench, timeout_s=1800)

work = run.results_path.parent
print("counts:", run.summary.counts)
print("verdict:", run.summary.verdict)
print("workspace:", work)
for name in ("failure_context.json", "cycle_trace.json"):
    path = work / name
    print(f"{name}: exists={path.is_file()} bytes={path.stat().st_size if path.is_file() else 0}")
    if path.is_file():
        payload = json.loads(path.read_text(encoding="utf-8"))
        print("   keys:", sorted(payload))
        print("   schema_version:", payload.get("schema_version"), "source:", payload.get("source"))
print("failure_window ref:", None if run.failure_window is None else run.failure_window.name)
print("failure_window_error:", run.failure_window_error)
print("cycle_trace ref   :", None if run.cycle_trace is None else run.cycle_trace.name)
print("cycle_trace_error :", run.cycle_trace_error)
print("retained names:", sorted(ref.name for ref in run.retained_artifacts))

from app.tools.eda.cycle_trace import load_cycle_trace  # noqa: E402
from app.tools.eda.failure_window import load_failure_window  # noqa: E402

window = load_failure_window(work / "failure_context.json")
trace = load_cycle_trace(work / "cycle_trace.json")
print("window samples:", len(window.samples), "failure_cycle:", window.failure_cycle,
      "visibility:", window.visibility, "kind:", window.failure_kind)
print("trace records:", len(trace.cycles), "failure_cycle:", trace.failure_cycle,
      "visibility:", trace.visibility, "source:", trace.source)
print("trace first record:", trace.cycles[0].model_dump(mode="json"))
print("trace last record :", trace.cycles[-1].model_dump(mode="json"))

# Phase 11 public debug view gets both, independently.
from app.agent.context.debug_context import build_debug_context  # noqa: E402
from app.models.enums import ArtifactKind  # noqa: E402

rtl_ref = store.put_file(run_id="dualprobe", name="fifo_probe_rtl",
                         source=REPO / "examples" / "fifo" / "rtl" / "fifo.sv",
                         kind=ArtifactKind.RTL)
context = build_debug_context(design="fifo", rtl_ref=rtl_ref, store=store,
                              visibility="visible", window=window, trace=trace)
print("DebugContext.failure_window rows:", len(context.failure_window))
print("DebugContext.cycle_records rows:", len(context.cycle_records))
print("cycle_records[0]:", context.cycle_records[0].model_dump(mode="json") if context.cycle_records else None)
