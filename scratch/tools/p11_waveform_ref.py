"""Phase 11 §11.2-1 取证：把真实采集到的 dump.fst 登记为 WAVEFORM Artifact 并构造 WaveformRef。

top_signals 取自 fifo spec.yaml 的端口清单；时间范围保持 None——
本流程不解析波形内容，没有真实时间就不填，不从采样周期伪造（waveform.py 的口径）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.agent.spec_source import load_spec_yaml  # noqa: E402
from app.models.enums import ArtifactKind  # noqa: E402
from app.storage.artifact_store import ArtifactStore  # noqa: E402
from app.tools.eda.waveform import WaveformRef  # noqa: E402

path = Path(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] else None
if path is None or not path.is_file():
    print("WAVEFORM_MISSING: 没有真实 FST 产物，无法登记")
    raise SystemExit(2)

store = ArtifactStore(ROOT / "artifacts")
ref = store.put_file(run_id="p11-waveform-probe", name="dump_fst", source=path,
                     kind=ArtifactKind.WAVEFORM)
store.verify(ref)
spec = load_spec_yaml(ROOT / "examples" / "fifo" / "spec.yaml")
waves = WaveformRef(artifact=ref, format="fst",
                    top_signals=tuple(port.name for port in spec.ports))
print(f"fst_size_bytes={path.stat().st_size}")
print(f"artifact kind={ref.kind.value} version={ref.version} checksum={ref.checksum}")
print(f"format={waves.format} time_range=({waves.start_time_fs},{waves.end_time_fs})")
print(f"top_signals={list(waves.top_signals)} count={len(waves.top_signals)}")
print("WAVEFORM_REF_OK")
