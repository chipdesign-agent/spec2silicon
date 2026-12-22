"""CycleTraceRecorder 与 source 放宽的契约单测（不需要仿真器）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.tools.eda.cycle_trace import (
    CYCLE_TRACE_FILENAME,
    CycleRecord,
    CycleTrace,
    load_cycle_trace,
)
from app.verification.cycle_recorder import CycleTraceRecorder


def _recorder(cycles: int = 3) -> CycleTraceRecorder:
    recorder = CycleTraceRecorder()
    for index in range(cycles):
        recorder.record({"wr_en": 1, "din": index}, {"dout": index, "full": 0})
    return recorder


def test_capture_writes_schema2_with_real_source(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CDA_CYCLE_TRACE", str(tmp_path / CYCLE_TRACE_FILENAME))
    monkeypatch.setenv("CDA_TEST_VISIBILITY", "visible")

    _recorder().capture()

    payload = json.loads((tmp_path / CYCLE_TRACE_FILENAME).read_text(encoding="utf-8"))
    assert payload["schema_version"] == 2
    assert payload["source"] == "cycle_driver"
    assert payload["visibility"] == "visible"
    assert [record["cycle"] for record in payload["cycles"]] == [0, 1, 2]
    assert payload["failure_cycle"] == 2
    assert payload["cycles"][-1]["inputs"] == {"wr_en": 1, "din": 2}
    # 写完即可被严格解析器读回：落盘前后的契约一致。
    assert load_cycle_trace(tmp_path / CYCLE_TRACE_FILENAME).source == "cycle_driver"


def test_capture_without_records_writes_nothing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    CycleTraceRecorder().capture()
    assert not (tmp_path / CYCLE_TRACE_FILENAME).exists()


def test_capture_keeps_first_failure(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    first = _recorder(cycles=2)
    first.capture()
    original = (tmp_path / CYCLE_TRACE_FILENAME).read_text(encoding="utf-8")

    _recorder(cycles=5).capture()

    assert (tmp_path / CYCLE_TRACE_FILENAME).read_text(encoding="utf-8") == original


def test_capture_rejects_path_outside_run_directory(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CDA_CYCLE_TRACE", str(tmp_path / "nested" / CYCLE_TRACE_FILENAME))
    with pytest.raises(ValueError, match="当前运行目录"):
        _recorder().capture()


def test_capture_rejects_foreign_filename(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CDA_CYCLE_TRACE", str(tmp_path / "other.json"))
    with pytest.raises(ValueError, match="当前运行目录"):
        _recorder().capture()


def test_history_is_capped_at_32_records(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    _recorder(cycles=40).capture()

    trace = load_cycle_trace(tmp_path / CYCLE_TRACE_FILENAME)
    assert len(trace.cycles) == 32
    # 只保留最近 32 条，末条仍是失败周期。
    assert trace.cycles[0].cycle == 8
    assert trace.failure_cycle == 39


def test_source_literal_accepts_both_producers_and_rejects_others() -> None:
    record = CycleRecord(cycle=0, inputs={"a": 1}, observed={"b": 2})
    for source in ("cycle_bench", "cycle_driver"):
        trace = CycleTrace(schema_version=2, source=source, visibility="hidden",
                           cycles=(record,), failure_cycle=0)
        assert trace.source == source
    with pytest.raises(Exception, match="source"):
        CycleTrace(schema_version=2, source="something_else", visibility="hidden",
                   cycles=(record,), failure_cycle=0)
