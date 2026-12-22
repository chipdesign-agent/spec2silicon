"""Stage B experiment: drive the real enhanced-v1 chain with a mismatching RTL.

Not a deliverable test; used to pick bug samples that actually produce a
CycleTrace through the production runner + debug context chain.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

REPO = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent")
sys.path.insert(0, str(REPO))

from app.models.enums import ArtifactKind  # noqa: E402
from app.models.rtl_bundle import BundleTextInput, SourceText  # noqa: E402
from app.runtime.env import with_eda_on_path  # noqa: E402
from app.runtime.process import ProcessExecutor  # noqa: E402
from app.storage.artifact_store import ArtifactStore  # noqa: E402
from app.tools.eda.cocotb_runner import CocotbRunner  # noqa: E402
from app.tools.eda.rtl_bundle import store_bundle  # noqa: E402
from app.verification.registry import get_design_profile, load_registered_spec  # noqa: E402
from app.workflow.v2.context import build_debug_context, render_debug_context  # noqa: E402
from app.workflow.v2.dependencies import capture_dependencies  # noqa: E402
from app.workflow.v2.schemas import WorkflowOptionsV2  # noqa: E402
from app.workflow.v2.simulation import CocotbSimulation  # noqa: E402

STORE = REPO / "scratch" / "fw-evidence-store"
DESIGN = sys.argv[1] if len(sys.argv) > 1 else "fifo"
BUG = Path(sys.argv[2]) if len(sys.argv) > 2 else REPO / "examples/fifo/bugs/bug_full_off_by_one.sv"
# 第 3 个参数：把全部输出写进文件。PowerShell 的重定向会改编码，这里由 Python 自己落盘。
if len(sys.argv) > 3:
    sys.stdout = open(sys.argv[3], "w", encoding="utf-8", newline="\n")

shutil.rmtree(STORE, ignore_errors=True)
store = ArtifactStore(STORE)
run_id = f"fwexp-{DESIGN}"
executor = ProcessExecutor(base_env=with_eda_on_path(os.environ), default_cwd=REPO)
profile = get_design_profile(DESIGN, root=REPO, verification_package="enhanced-v1")
bundle = store_bundle(store, run_id, BundleTextInput(
    top=profile.top, entry_file=f"{DESIGN}.sv",
    files=(SourceText(path=f"{DESIGN}.sv", text=BUG.read_text(encoding="utf-8")),),
    include_dirs=(".",), parameters=profile.parameter_values,
))
specification = store.put_json(
    run_id=run_id, name="spec", kind=ArtifactKind.SPEC,
    payload=load_registered_spec(profile, root=REPO).model_dump(mode="json"),
)
manifest = capture_dependencies(
    profile=profile, specification=specification, rtl=bundle.entry,
    rtl_bundle=bundle, options=WorkflowOptionsV2(), store=store, root=REPO,
)
runner = CocotbRunner(executor, store, example_dir=REPO / "examples" / DESIGN, design=DESIGN)
sim = CocotbSimulation(runner, store, root=REPO, example_dir=REPO / "examples" / DESIGN,
                       profile=profile, options=WorkflowOptionsV2())
outcome = sim.run(
    run_id=run_id, rtl_path=store.path_of(bundle.entry), visibility="visible", attempt=0,
    bundle=bundle, verification_files=tuple(REPO / item.path for item in manifest.files),
    verification_digest=manifest.verification_digest,
)
evidence = outcome.evidence
print("verdict counts:", evidence.tests, evidence.failures, evidence.skipped)
print("failure_window:", None if evidence.failure_window is None else evidence.failure_window.name)
print("cycle_trace     :", None if evidence.cycle_trace is None else evidence.cycle_trace.name)
print("cycle_trace artifact filenames:",
      [ref.filename for ref in outcome.artifacts if "cycle" in ref.name or "window" in ref.name])

from app.tools.eda.cycle_trace import load_cycle_trace  # noqa: E402
from app.tools.eda.failure_window import FailureWindow  # noqa: E402

if evidence.cycle_trace is not None:
    trace = load_cycle_trace(store.path_of(evidence.cycle_trace))
    print("trace payload keys:", sorted(json.loads(store.read_bytes(evidence.cycle_trace))))
    print("trace records:", len(trace.cycles), "failure_cycle:", trace.failure_cycle)
    print("first record:", trace.cycles[0].model_dump(mode="json"))
try:
    from app.tools.eda.results_xml import parse_failed_testcases
    failed = parse_failed_testcases(store.path_of(evidence.results_xml))
except Exception as exc:  # noqa: BLE001
    failed = []
    print("failed parse skipped:", exc)
context = build_debug_context(
    profile=profile, store=store, evidence=evidence, visibility="visible",
    attempt=0, rtl_checksum=bundle.entry.checksum, failed_tests=failed,
)
print("context.cycle_trace:", None if context.cycle_trace is None else context.cycle_trace.name)
print("context.cycle_window rows:", len(context.cycle_window))
print("context.signal_window rows:", len(context.signal_window))
print("context.notes:", context.notes)
print("---- rendered ----")
print(render_debug_context(context))
sys.stdout.flush()
