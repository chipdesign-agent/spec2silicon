"""历史回归批次的证据状态**只读补算**（TD-02）。

历史 ``regression.db`` 记录里没有 Stage B 的 ``evidence_status`` Artifact；本模块按已归档
Artifact 重新判读，**不写回任何状态、不建 Migration、不改历史库、不碰 API**。

判读不了的一律记 ``unknown``（Artifact 现在取不回 / 校验不过 / 引用本身非法），
**绝不伪造**：历史数据被清理是常态，补算必须能如实说“不知道”。

状态语义：

* ``absent``   —— 该行没有这份证据的引用（当时未归档）；
* ``unknown``  —— 有引用，但现在取不回或校验不过；
* ``invalid``  —— 有引用、可取回，但内容不符合契约；
* ``archived`` —— 有引用、可取回、可解析，但无法确认它进入过调试输入；
* ``provided`` —— 有引用、可取回、可解析，且能从该行的调试上下文里确认它确实被消费。
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from app.errors import ChipDesignError, ConfigurationError
from app.models.artifacts import ArtifactRef
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cycle_trace import load_cycle_trace
from app.tools.eda.failure_window import load_failure_window

#: 历史补算状态：比运行期四态多一个 ``unknown``（历史 Artifact 可能已被清理）。
HistoricalState = Literal["absent", "unknown", "invalid", "archived", "provided"]

#: 单次补算的行数上限；超出即拒绝，不做无界扫描。
MAX_ROWS = 100_000

_REQUIRED_TABLES = frozenset({"batch", "run", "baseline"})


@dataclass(frozen=True)
class HistoricalEvidenceStatus:
    """一条历史 run 的两份证据各自处于哪一态（只读补算结果）。"""

    run_id: str
    batch_id: str
    design: str
    test_id: str
    seed: int
    repetition: int
    failure_window: str
    cycle_trace: str
    failure_window_error: str | None = None
    cycle_trace_error: str | None = None
    #: 该行是否已经带 Stage B 的 ``evidence_status`` Artifact（新批次才有）。
    recorded_evidence_status: bool = False
    notes: tuple[str, ...] = field(default=())

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "batch_id": self.batch_id,
            "design": self.design,
            "test_id": self.test_id,
            "seed": self.seed,
            "repetition": self.repetition,
            "failure_window": self.failure_window,
            "cycle_trace": self.cycle_trace,
            "failure_window_error": self.failure_window_error,
            "cycle_trace_error": self.cycle_trace_error,
            "recorded_evidence_status": self.recorded_evidence_status,
            "notes": list(self.notes),
        }


def _read_rows(path: Path) -> list[sqlite3.Row]:
    """以只读连接读取 run 行；不建表、不迁移、不写日志。"""
    if not path.is_file():
        raise ConfigurationError("回归库不存在，无法补算", path=str(path))
    uri = f"{path.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as database:
        database.row_factory = sqlite3.Row
        database.execute("PRAGMA query_only=ON")
        version = database.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in database.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if version != 1 or not _REQUIRED_TABLES.issubset(tables):
            raise ConfigurationError(
                "回归库 schema 不受支持，拒绝补算（不做隐式迁移）",
                path=str(path), user_version=version,
            )
        return list(
            database.execute(
                "SELECT run_id,batch_id,design,test_id,seed,repetition,artifacts "
                "FROM run ORDER BY batch_id,run_id LIMIT ?",
                (MAX_ROWS,),
            )
        )


def _debug_context_flags(
    store: ArtifactStore | None, payload: object
) -> tuple[bool | None, bool | None, str | None]:
    """从该行的调试上下文里确认两份证据是否真的被消费。

    返回 ``(窗口是否被消费, 轨迹是否被消费, 备注)``；上下文缺失时两者都是 ``False``，
    上下文存在但读不出来时返回 ``(None, None, 原因)``——无法确认就不猜。
    """
    if payload is None:
        return False, False, None
    if store is None:
        return None, None, "未提供 Artifact 存储，无法确认是否被调试上下文消费"
    try:
        ref = ArtifactRef.model_validate(payload)
        document = json.loads(store.read_bytes(ref))
    except (ValidationError, ChipDesignError, OSError, ValueError) as exc:
        return None, None, f"调试上下文不可读，无法确认是否被消费（{getattr(exc, 'code', 'DEBUG_CONTEXT_INVALID')}）"
    if not isinstance(document, dict):
        return None, None, "调试上下文不是对象，无法确认是否被消费"
    window = document.get("failure_window")
    records = document.get("cycle_records")
    return bool(window), bool(records), None


def _classify(
    payload: object,
    *,
    store: ArtifactStore | None,
    loader,
    consumed: bool | None,
) -> tuple[str, str | None]:
    """单个证据的状态与判读失败码；取不回一律 ``unknown``。"""
    if payload is None:
        return "absent", None
    try:
        ref = ArtifactRef.model_validate(payload)
    except ValidationError:
        return "unknown", "ARTIFACT_REF_INVALID"
    if store is None:
        return "unknown", "ARTIFACT_STORE_UNAVAILABLE"
    try:
        path = store.path_of(ref)
    except (ChipDesignError, OSError):
        return "unknown", "ARTIFACT_NOT_RETRIEVABLE"
    try:
        loader(path)
    except (ChipDesignError, OSError, ValueError) as exc:
        return "invalid", getattr(exc, "code", "EVIDENCE_INVALID")
    if consumed is True:
        return "provided", None
    return "archived", None


def recompute_evidence_status(
    *, database_path: Path, store: ArtifactStore | None = None
) -> tuple[HistoricalEvidenceStatus, ...]:
    """按已归档 Artifact 重新判读历史批次的证据状态；全程只读。"""
    rows = _read_rows(database_path)
    results: list[HistoricalEvidenceStatus] = []
    for row in rows:
        try:
            artifacts = json.loads(row["artifacts"])
        except (TypeError, ValueError):
            artifacts = {}
        if not isinstance(artifacts, dict):
            artifacts = {}
        notes: list[str] = []
        window_used, trace_used, note = _debug_context_flags(
            store, artifacts.get("debug_context")
        )
        if note:
            notes.append(note)
        window_state, window_error = _classify(
            artifacts.get("failure_window"),
            store=store, loader=load_failure_window, consumed=window_used,
        )
        trace_state, trace_error = _classify(
            artifacts.get("cycle_trace"),
            store=store, loader=load_cycle_trace, consumed=trace_used,
        )
        results.append(
            HistoricalEvidenceStatus(
                run_id=str(row["run_id"]),
                batch_id=str(row["batch_id"]),
                design=str(row["design"]),
                test_id=str(row["test_id"]),
                seed=int(row["seed"]),
                repetition=int(row["repetition"]),
                failure_window=window_state,
                cycle_trace=trace_state,
                failure_window_error=window_error,
                cycle_trace_error=trace_error,
                recorded_evidence_status="evidence_status" in artifacts,
                notes=tuple(notes),
            )
        )
    return tuple(results)


def summarize(statuses: Sequence[HistoricalEvidenceStatus]) -> dict[str, Any]:
    """按状态计数，便于 CLI 直接打印；不改变任何状态。"""
    counts: dict[str, dict[str, int]] = {
        "failure_window": {}, "cycle_trace": {},
    }
    for item in statuses:
        counts["failure_window"][item.failure_window] = (
            counts["failure_window"].get(item.failure_window, 0) + 1
        )
        counts["cycle_trace"][item.cycle_trace] = (
            counts["cycle_trace"].get(item.cycle_trace, 0) + 1
        )
    return {
        "runs": len(statuses),
        "recorded_evidence_status": sum(1 for item in statuses if item.recorded_evidence_status),
        "failure_window": dict(sorted(counts["failure_window"].items())),
        "cycle_trace": dict(sorted(counts["cycle_trace"].items())),
    }
