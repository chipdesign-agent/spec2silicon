"""受管容器中的固定 Verilator 静态检查入口。"""

from __future__ import annotations

from pathlib import Path

from app.errors import ChipDesignError
from app.models.enums import ToolStatus
from app.models.rtl_bundle import BundleTextInput, text_bundle_digest
from app.runtime.process import ProcessExecutor, observe_tool_calls
from app.runtime.workspace import RunWorkspace, scratch_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.rtl_bundle import store_bundle
from app.tools.eda.tool_trace import TOOL_TRACE_FILENAME, ObservedToolCall, ToolTrace, redact_execution
from app.tools.eda.verilator import LINT_NATIVE_FILENAME, VerilatorAdapter, lint_diagnostic_counts, lint_report

LINT_UNAVAILABLE = {
    64: ToolStatus.NOT_INSTALLED,
    65: ToolStatus.LICENSE_UNAVAILABLE,
    66: ToolStatus.UNSUPPORTED,
}


def run_registered_lint() -> int:
    output = scratch_root()
    source = BundleTextInput.model_validate_json(Path("/src/design/bundle.json").read_bytes())
    store = ArtifactStore(output / "artifacts")
    bundle = store_bundle(store, "enterprise-lint", source)
    adapter = VerilatorAdapter(ProcessExecutor())
    calls: list[ObservedToolCall] = []
    with observe_tool_calls(lambda start, end, result: calls.append(
        ObservedToolCall(started_at=start, finished_at=end, execution=redact_execution(result)),
    )):
        probe = adapter.probe()
        if not probe.status.is_usable:
            print(probe.status.value)
            return next((code for code, status in LINT_UNAVAILABLE.items() if status == probe.status), 2)
        with RunWorkspace.create("lint", parent_run_id="enterprise-lint").active() as workspace:
            main = redact_execution(adapter.execute_bundle_lint(store=store, bundle=bundle, workspace=workspace.path))
    trace = ToolTrace(calls=tuple(calls))
    for name, data in (
        (LINT_NATIVE_FILENAME, lint_report(main)),
        ("execution.json", main.model_dump_json().encode("utf-8")),
        (TOOL_TRACE_FILENAME, trace.model_dump_json().encode("utf-8")),
        ("snapshot_input.sha256", text_bundle_digest(source.model_dump(mode="json")).encode("ascii")),
    ):
        with (output / name).open("xb") as handle:
            handle.write(data)
    errors, _ = lint_diagnostic_counts(main.combined_output)
    return 0 if main.ok and errors == 0 else 1


def main() -> int:
    try:
        return run_registered_lint()
    except (ChipDesignError, OSError, ValueError) as exc:
        print(getattr(exc, "code", "lint_input_invalid"))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())