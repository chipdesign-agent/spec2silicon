#!/usr/bin/env bash
# Stage B: static check + existing regression touchpoints for the evidence split.
set -u
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent || exit 1
PY=/home/aw/.venvs/cda/bin/python

echo "===== A. ruff ====="
/home/aw/.local/bin/uvx ruff@0.17.5 check app 2>&1 | tail -20

echo
echo "===== B. import smoke ====="
$PY - <<'PYEOF'
from app.tools.eda.cycle_trace import CycleTrace, CycleRecord, load_cycle_trace
from app.workflow.v2.context import CycleWindowSample, DebugContextV2
from app.agent.context.debug_context import DebugContext, build_debug_context
from app.workflow.v2.schemas import SimulationEvidenceV2
from app.tools.eda.cocotb_runner import SimulationRun
import inspect
print("CycleTrace fields:", list(CycleTrace.model_fields))
print("CycleRecord fields:", list(CycleRecord.model_fields))
print("DebugContextV2 has cycle_trace:", "cycle_trace" in DebugContextV2.model_fields)
print("DebugContext has cycle_records:", "cycle_records" in DebugContext.model_fields)
print("SimulationRun has cycle_trace:", "cycle_trace" in SimulationRun.__dataclass_fields__)
print("build_debug_context params:", list(inspect.signature(build_debug_context).parameters))
PYEOF

echo
echo "===== C. round-trip contract check ====="
$PY - <<'PYEOF'
import json, tempfile
from pathlib import Path
from app.tools.eda.cycle_trace import CycleTrace, CycleRecord, load_cycle_trace

trace = CycleTrace(schema_version=2, source="cycle_bench", visibility="visible",
    cycles=(CycleRecord(cycle=0, inputs={"rst": 1}, observed={"dout": 0}),
            CycleRecord(cycle=0, inputs={"rst": 0}, observed={"dout": 1}),
            CycleRecord(cycle=1, inputs={"rst": 0}, observed={"dout": 1})),
    failure_cycle=1)
dumped = trace.model_dump_json()
back = CycleTrace.model_validate_json(dumped)
assert back == trace, "json round-trip mismatch"
payload = json.loads(dumped)
assert payload["schema_version"] == 2 and payload["source"] == "cycle_bench"
assert all("inputs" in c and "observed" in c for c in payload["cycles"])
with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "cycle_trace.json"
    p.write_text(dumped, encoding="utf-8")
    assert load_cycle_trace(p) == trace
print("round-trip OK; repeated cycle tolerated; inputs/observed kept split")
print("payload keys:", sorted(payload))
print("record keys:", sorted(payload["cycles"][0]))
PYEOF

echo
echo "===== D. strict rejection check ====="
$PY - <<'PYEOF'
import json, tempfile
from pathlib import Path
from pydantic import ValidationError
from app.tools.eda.cycle_trace import CycleTrace

base = {"schema_version": 2, "source": "cycle_bench", "visibility": "visible",
        "cycles": [{"cycle": 0, "inputs": {"a": 1}, "observed": {"b": 0}}],
        "failure_cycle": 0}
bad = {
    "schema_version_1": {**base, "schema_version": 1},
    "schema_version_missing": {k: v for k, v in base.items() if k != "schema_version"},
    "source_missing": {k: v for k, v in base.items() if k != "source"},
    "source_wrong": {**base, "source": "test_recorder"},
    "merged_signals": {"schema_version": 2, "source": "cycle_bench", "visibility": "visible",
        "cycles": [{"cycle": 0, "signals": {"a": 1}}], "failure_cycle": 0},
    "failure_cycle_mismatch": {**base, "failure_cycle": 7},
    "descending": {"schema_version": 2, "source": "cycle_bench", "visibility": "visible",
        "cycles": [{"cycle": 3, "inputs": {"a": 1}, "observed": {"b": 0}},
                   {"cycle": 1, "inputs": {"a": 1}, "observed": {"b": 0}}], "failure_cycle": 1},
    "empty_cycles": {**base, "cycles": []},
    "extra_field": {**base, "notes": ["x"]},
}
for name, doc in bad.items():
    try:
        CycleTrace.model_validate(doc)
    except ValidationError as exc:
        print(f"REJECTED {name}: {exc.errors()[0]['type']}")
    else:
        print(f"!!! ACCEPTED (BUG) {name}")
PYEOF

echo
echo "===== E. existing unit suites touched by the split ====="
$PY -m pytest -q tests/unit/test_cocotb_runner.py 2>&1 | tail -15
