"""Phase 11 §11.2-1 / §11.3-6 正向取证：真实采集波形并登记 WaveformRef，
再用同一份真实证据分别构造 waveform unavailable / available 的调试视图。

FST 在锁定镜像 cda-eda:6.9 里不可用（缺 lz4.h，见 scratch/tools/p11_lz4_probe.sh 输出），
因此这里走 runner 已接通的 VCD 配方；不假装 FST 成功。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.agent.context.debug_context import build_debug_context  # noqa: E402
from app.agent.spec_source import load_spec_yaml  # noqa: E402
from app.models.enums import ArtifactKind  # noqa: E402
from app.runtime.isolation import eda_executor  # noqa: E402
from app.runtime.workspace import repository_root  # noqa: E402
from app.storage.artifact_store import ArtifactStore  # noqa: E402
from app.tools.eda.cocotb_runner import CocotbRunner  # noqa: E402
from app.tools.eda.failure_window import load_failure_window  # noqa: E402
from app.tools.eda.waveform import WaveformRef  # noqa: E402

DESIGN = "fifo"
RTL = "bugs/bug_full_off_by_one.sv"
store = ArtifactStore(ROOT / "artifacts")
executor, isolation = eda_executor(trusted=False)
print(f"isolation={isolation.describe()}")

example = repository_root() / "examples" / DESIGN
runner = CocotbRunner(executor, store, example_dir=example, design=DESIGN)
run = runner.run(
    run_id="p11-wave-evidence",
    rtl=str(example / RTL),
    seed=20261112,
    testbench=str(example / "verification" / "fifo_test.py"),
    expected_tests=7,
    waves=True,
)
counts = run.summary.counts
print(f"exit_code={run.execution.exit_code} timed_out={run.execution.timed_out}")
print(f"tests={counts.tests} failures={counts.failures} skipped={counts.skipped} "
      f"verdict={run.summary.verdict.value} simulator={run.summary.simulator}")
print(f"results_xml={run.summary.results_xml.uri} {run.summary.results_xml.checksum}")
print(f"waveform_path={run.waveform_path} size={run.waveform_path.stat().st_size if run.waveform_path else 'NONE'}")

wave_ref = run.summary.waveform
if wave_ref is None:
    print("WAVEFORM_ARTIFACT_MISSING")
    raise SystemExit(2)
store.verify(wave_ref)
path = store.path_of(wave_ref)
head = path.read_bytes()[:16].decode("latin-1").strip()
print(f"waveform artifact kind={wave_ref.kind.value} checksum={wave_ref.checksum} "
      f"size={path.stat().st_size} head={head!r}")

spec = load_spec_yaml(example / "spec.yaml")
waves = WaveformRef(artifact=wave_ref, format="vcd",
                    top_signals=tuple(port.name for port in spec.ports))
print(f"WaveformRef OK format={waves.format} top_signals={list(waves.top_signals)} "
      f"time_range=({waves.start_time_fs},{waves.end_time_fs})")

rtl_ref = store.put_file(run_id="p11-wave-evidence", name="rtl",
                         source=example / RTL, kind=ArtifactKind.RTL)
window = None
if run.failure_window is not None:
    window = load_failure_window(store.path_of(run.failure_window))
    names = sorted({name for s in window.samples for name in s.signals})
    cycles = [s.cycle for s in window.samples]
    print(f"failure_window v{window.schema_version} visibility={window.visibility} "
          f"kind={window.failure_kind} failure_cycle={window.failure_cycle} "
          f"samples={len(cycles)} span=[{cycles[0]}..{cycles[-1]}]")
    print(f"window_signals={names}")

for available in (False, True):
    context = build_debug_context(design=DESIGN, rtl_ref=rtl_ref, store=store,
        visibility="visible", window=window, waveform_available=available)
    print(f"waveform_available={available} -> waveform={context.waveform!r} "
          f"failure_kind={context.failure_kind!r} "
          f"window_samples={len(context.failure_window)} "
          f"cycle_records={len(context.cycle_records)}")

print(f"execution_argv={run.execution.argv[:8]}")
print(f"summary_json_keys={sorted(json.loads(run.summary.model_dump_json()).keys())}")
