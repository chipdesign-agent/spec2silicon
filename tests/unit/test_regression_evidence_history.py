"""TD-02：历史回归批次的证据状态**只读补算**。

要点：
* 全程只读——补算前后数据库字节不变（不写回、不迁移）；
* 判读不了的一律 ``unknown``（Artifact 被清理 / 引用非法 / 未提供存储），绝不伪造；
* ``provided`` 只在能从该行的调试上下文里**正面确认**被消费时才给出。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from app.errors import ConfigurationError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.persistence.regression_store import RegressionStore
from app.regression.evidence_history import recompute_evidence_status, summarize
from app.storage.artifact_store import ArtifactStore

RUN_ID = "history-run"
BATCH_ID = "batch-1"


@pytest.fixture()
def store(tmp_path: Path) -> ArtifactStore:
    return ArtifactStore(tmp_path / "artifacts")


def _window_payload() -> dict[str, Any]:
    return {
        "schema_version": 1, "visibility": "visible", "source": "test_recorder",
        "failure_kind": "SIMULATION_MISMATCH", "failure_cycle": 1,
        "samples": [{"cycle": 0, "domain": "main", "signals": {"dout": 0}},
                    {"cycle": 1, "domain": "main", "signals": {"dout": 1}}],
    }


def _trace_payload() -> dict[str, Any]:
    return {
        "schema_version": 2, "source": "cycle_bench", "visibility": "visible",
        "cycles": [{"cycle": 1, "inputs": {"wr_en": 1}, "observed": {"full": 0}}],
        "failure_cycle": 1,
    }


def _database(tmp_path: Path, store: ArtifactStore) -> Path:
    path = tmp_path / "regression.db"
    RegressionStore(path, store)  # 建表并写 user_version=1
    return path


def _insert(path: Path, rows: list[dict[str, Any]]) -> None:
    with sqlite3.connect(path) as database:
        database.execute(
            "INSERT INTO batch(batch_id,manifest,repeats,ts) VALUES(?,?,?,?)",
            (BATCH_ID, "[]", 3, "2026-01-01T00:00:00+00:00"),
        )
        for index, row in enumerate(rows):
            database.execute(
                "INSERT INTO run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    row["run_id"], BATCH_ID, row.get("design", "fifo"),
                    row.get("test_id", "visible"), row.get("seed", 1),
                    row.get("repetition", index),
                    "test-checksum", "rtl-checksum", row.get("tests"), row.get("failures"),
                    row.get("skipped"), row.get("status", "FAIL"), None, None, "signature",
                    json.dumps(row["artifacts"]), "2026-01-01T00:00:00+00:00",
                ),
            )


def _ref(store: ArtifactStore, name: str, payload: Any, filename: str) -> dict[str, Any]:
    return store.put_json(
        run_id=RUN_ID, name=name, payload=payload, kind=ArtifactKind.REPORT, filename=filename,
    ).model_dump(mode="json")


def _missing(ref: dict[str, Any]) -> dict[str, Any]:
    """把版本号改成一个不存在的值：路径取不回 → 必须记 unknown。"""
    payload = dict(ref)
    payload["version"] = 99
    return payload


def test_absent_when_no_reference(tmp_path: Path, store: ArtifactStore) -> None:
    path = _database(tmp_path, store)
    _insert(path, [{"run_id": "run-absent", "artifacts": {"rtl": {}, "test": {}}}])

    (status,) = recompute_evidence_status(database_path=path, store=store)

    assert status.failure_window == "absent"
    assert status.cycle_trace == "absent"
    assert status.recorded_evidence_status is False


def test_unknown_when_artifact_is_not_retrievable(tmp_path: Path, store: ArtifactStore) -> None:
    path = _database(tmp_path, store)
    window = _ref(store, "window", _window_payload(), "failure_context.json")
    trace = _ref(store, "trace", _trace_payload(), "cycle_trace.json")
    _insert(path, [{
        "run_id": "run-unknown",
        "artifacts": {"failure_window": _missing(window), "cycle_trace": _missing(trace)},
    }])

    (status,) = recompute_evidence_status(database_path=path, store=store)

    assert status.failure_window == "unknown"
    assert status.cycle_trace == "unknown"
    assert status.failure_window_error == "ARTIFACT_NOT_RETRIEVABLE"


def test_unknown_when_store_is_not_provided(tmp_path: Path, store: ArtifactStore) -> None:
    path = _database(tmp_path, store)
    window = _ref(store, "window", _window_payload(), "failure_context.json")
    _insert(path, [{"run_id": "run-no-store", "artifacts": {"failure_window": window}}])

    (status,) = recompute_evidence_status(database_path=path, store=None)

    assert status.failure_window == "unknown"
    assert status.failure_window_error == "ARTIFACT_STORE_UNAVAILABLE"


def test_invalid_when_content_is_unparsable(tmp_path: Path, store: ArtifactStore) -> None:
    path = _database(tmp_path, store)
    broken = _ref(store, "broken", {"schema_version": 9}, "failure_context.json")
    _insert(path, [{"run_id": "run-invalid", "artifacts": {"failure_window": broken}}])

    (status,) = recompute_evidence_status(database_path=path, store=store)

    assert status.failure_window == "invalid"
    assert status.failure_window_error is not None


def test_archived_when_parsable_but_not_consumed(tmp_path: Path, store: ArtifactStore) -> None:
    path = _database(tmp_path, store)
    window = _ref(store, "window", _window_payload(), "failure_context.json")
    trace = _ref(store, "trace", _trace_payload(), "cycle_trace.json")
    _insert(path, [{
        "run_id": "run-archived",
        "artifacts": {"failure_window": window, "cycle_trace": trace},
    }])

    (status,) = recompute_evidence_status(database_path=path, store=store)

    assert status.failure_window == "archived"
    assert status.cycle_trace == "archived"
    assert status.notes == ()


def test_provided_only_when_debug_context_confirms_consumption(
    tmp_path: Path, store: ArtifactStore
) -> None:
    path = _database(tmp_path, store)
    window = _ref(store, "window", _window_payload(), "failure_context.json")
    trace = _ref(store, "trace", _trace_payload(), "cycle_trace.json")
    consumed = _ref(store, "debug", {"failure_window": [{"cycle": 1}], "cycle_records": []},
                    "debug_context.json")
    _insert(path, [{
        "run_id": "run-provided",
        "artifacts": {
            "failure_window": window, "cycle_trace": trace, "debug_context": consumed,
        },
    }])

    (status,) = recompute_evidence_status(database_path=path, store=store)

    assert status.failure_window == "provided"
    # 轨迹没有被调试上下文消费：只能确认到 archived，不得凭“同一行有上下文”就升格。
    assert status.cycle_trace == "archived"


def test_unreadable_debug_context_is_not_guessed(tmp_path: Path, store: ArtifactStore) -> None:
    path = _database(tmp_path, store)
    window = _ref(store, "window", _window_payload(), "failure_context.json")
    context = _ref(store, "debug", {"failure_window": []}, "debug_context.json")
    _insert(path, [{
        "run_id": "run-blind",
        "artifacts": {"failure_window": window, "debug_context": _missing(context)},
    }])

    (status,) = recompute_evidence_status(database_path=path, store=store)

    assert status.failure_window == "archived"
    assert status.notes and "无法确认是否被消费" in status.notes[0]


def test_recompute_does_not_modify_the_database(tmp_path: Path, store: ArtifactStore) -> None:
    path = _database(tmp_path, store)
    window = _ref(store, "window", _window_payload(), "failure_context.json")
    _insert(path, [{"run_id": "run-readonly", "artifacts": {"failure_window": window}}])
    before = hashlib.sha256(path.read_bytes()).hexdigest()

    recompute_evidence_status(database_path=path, store=store)

    assert hashlib.sha256(path.read_bytes()).hexdigest() == before


def test_unsupported_schema_is_rejected_without_migration(tmp_path: Path) -> None:
    path = tmp_path / "foreign.db"
    with sqlite3.connect(path) as database:
        database.execute("CREATE TABLE run (run_id TEXT)")
        database.execute("PRAGMA user_version=7")

    with pytest.raises(ConfigurationError):
        recompute_evidence_status(database_path=path, store=None)


def test_missing_database_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError):
        recompute_evidence_status(database_path=tmp_path / "nope.db", store=None)


def test_summary_counts_every_state(tmp_path: Path, store: ArtifactStore) -> None:
    path = _database(tmp_path, store)
    window = _ref(store, "window", _window_payload(), "failure_context.json")
    _insert(path, [
        {"run_id": "run-1", "artifacts": {"failure_window": window}},
        {"run_id": "run-2", "artifacts": {}},
        {"run_id": "run-3", "artifacts": {"failure_window": _missing(window)}},
    ])

    summary = summarize(recompute_evidence_status(database_path=path, store=store))

    assert summary["runs"] == 3
    assert summary["failure_window"] == {"absent": 1, "archived": 1, "unknown": 1}
    assert summary["cycle_trace"] == {"absent": 3}
    assert summary["recorded_evidence_status"] == 0


def test_ref_payload_is_validated_not_trusted(tmp_path: Path, store: ArtifactStore) -> None:
    path = _database(tmp_path, store)
    _insert(path, [{"run_id": "run-bad-ref", "artifacts": {"failure_window": {"name": "x"}}}])

    (status,) = recompute_evidence_status(database_path=path, store=store)

    assert status.failure_window == "unknown"
    assert status.failure_window_error == "ARTIFACT_REF_INVALID"
    assert isinstance(ArtifactRef.model_fields, dict)  # 引用模型仍是权威校验入口
