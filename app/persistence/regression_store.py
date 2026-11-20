"""SQLite 回归历史与不可变基线版本；只接收真实执行的 Artifact 证据。"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.errors import ConfigurationError, SimulationResultError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.runtime.workspace import file_lease
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.results_xml import parse_results_xml

SCHEMA = """
CREATE TABLE IF NOT EXISTS batch (
 batch_id TEXT PRIMARY KEY, manifest TEXT NOT NULL, repeats INTEGER NOT NULL,
 completed INTEGER NOT NULL DEFAULT 0, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS run (
 run_id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES batch(batch_id),
 design TEXT NOT NULL, test_id TEXT NOT NULL, seed INTEGER NOT NULL,
 repetition INTEGER NOT NULL, checksum_test TEXT NOT NULL, checksum_rtl TEXT NOT NULL,
 tests INTEGER, failures INTEGER, skipped INTEGER, status TEXT NOT NULL,
 coverage_line REAL, coverage_toggle REAL, signature TEXT NOT NULL,
 artifacts TEXT NOT NULL, ts TEXT NOT NULL,
 UNIQUE(batch_id, design, test_id, seed, repetition));
CREATE TABLE IF NOT EXISTS baseline (
 version INTEGER PRIMARY KEY AUTOINCREMENT, batch_id TEXT NOT NULL UNIQUE,
 payload TEXT NOT NULL, ts TEXT NOT NULL);
"""


def timestamp() -> str:
    return datetime.now(UTC).isoformat()


def case_key(design: str, test_id: str, seed: int) -> str:
    return json.dumps([design, test_id, seed], separators=(",", ":"))


class RegressionStore:
    def __init__(self, path: Path, artifacts: ArtifactStore) -> None:
        self.path = path.resolve()
        self.artifacts = artifacts
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in {0, 1}:
                raise ConfigurationError("未知回归库 schema，拒绝隐式迁移")
            tables = {
                row[0]
                for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if version == 0 and tables:
                raise ConfigurationError("已有未版本化数据库，拒绝覆盖")
            db.executescript(SCHEMA)
            db.execute("PRAGMA user_version=1")

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def begin(self, batch_id: str, manifest: list[dict[str, Any]], repeats: int) -> None:
        if not manifest or repeats < 3:
            raise ConfigurationError("回归清单不能为空，稳定性重复次数至少为 3")
        keys = [case_key(item["design"], item["test_id"], item["seed"]) for item in manifest]
        if len(set(keys)) != len(keys):
            raise ConfigurationError("回归清单重复")
        with self.connection() as db:
            db.execute("INSERT INTO batch(batch_id,manifest,repeats,ts) VALUES(?,?,?,?)",
                       (batch_id, json.dumps(manifest, sort_keys=True), repeats, timestamp()))

    def record(self, *, batch_id: str, run_id: str, design: str, test_id: str, seed: int,
               repetition: int, refs: dict[str, ArtifactRef]) -> None:
        for ref in refs.values():
            self.artifacts.verify(ref)
        for name, kind in (("rtl", ArtifactKind.RTL), ("test", ArtifactKind.TESTBENCH),
                           ("execution", ArtifactKind.LOG)):
            if name not in refs or refs[name].kind != kind:
                raise ConfigurationError("回归缺少类型正确的输入与执行证据", field=name)
        execution = json.loads(self.artifacts.read_text(refs["execution"]))
        counts = None
        line = toggle = None
        coverage_keys = ("coverage_line", "coverage_toggle", "coverage_summary")
        if any(key in refs for key in coverage_keys):
            if not all(
                key in refs and refs[key].kind == ArtifactKind.COVERAGE for key in coverage_keys
            ):
                raise ConfigurationError("覆盖率证据不完整")
            from app.tools.eda.coverage import parse_coverage
            paths = [self.artifacts.path_of(refs[key]) for key in coverage_keys]
            coverage = parse_coverage(*paths)
            line, toggle = coverage.line.percent, coverage.toggle.percent
        outcomes: list[tuple[str, str, str]] = []
        status = "TIMEOUT" if execution["timed_out"] else "ERROR"
        if "results" in refs:
            if refs["results"].kind != ArtifactKind.RESULTS_XML:
                raise ConfigurationError("回归结果不是 XML Artifact")
            xml = self.artifacts.path_of(refs["results"])
            raw_xml = xml.read_bytes()
            if len(raw_xml) > 8 * 1024 * 1024 or b"<!" in raw_xml or b"\x00" in raw_xml:
                raise ConfigurationError("回归 XML 超限或包含禁用声明")
            try:
                counts = parse_results_xml(xml)
            except SimulationResultError:
                counts = None
            if counts is not None:
                for case in ET.fromstring(raw_xml).iter("testcase"):
                    tags = {child.tag for child in case}
                    if tags & {"failure", "error"}:
                        outcome = "FAIL"
                    elif "skipped" in tags:
                        outcome = "SKIP"
                    else:
                        outcome = "PASS"
                    outcomes.append((case.get("classname", ""), case.get("name", ""), outcome))
        with self.connection() as db:
            batch = db.execute("SELECT * FROM batch WHERE batch_id=?", (batch_id,)).fetchone()
            if batch is None or batch["completed"]:
                raise ConfigurationError("回归批次不存在或已封存")
            manifest = {case_key(item["design"], item["test_id"], item["seed"]): item
                        for item in json.loads(batch["manifest"])}
            item = manifest.get(case_key(design, test_id, seed))
            if item is None or not 0 <= repetition < batch["repeats"]:
                raise ConfigurationError("回归结果不属于计划清单")
            if (
                refs["test"].checksum != item["checksum_test"]
                or refs["rtl"].checksum != item["checksum_rtl"]
            ):
                raise ConfigurationError("回归中输入 checksum 发生变化")
            if counts is not None and not execution["timed_out"]:
                passed = (
                    execution["exit_code"] == 0
                    and counts.tests == item["expected_tests"]
                    and counts.failures == 0
                    and counts.skipped == 0
                )
                status = "PASS" if passed else "FAIL"
            if "adapter_error" in refs and status == "PASS":
                status = "ERROR"
            payload = json.dumps([status, sorted(outcomes)], sort_keys=True).encode()
            signature = hashlib.sha256(payload).hexdigest()
            db.execute("""INSERT INTO run VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                run_id, batch_id, design, test_id, seed, repetition, refs["test"].checksum,
                refs["rtl"].checksum, counts.tests if counts else None,
                counts.failures if counts else None, counts.skipped if counts else None,
                status, line, toggle, signature,
                json.dumps({key: ref.model_dump(mode="json") for key, ref in refs.items()}),
                timestamp(),
            ))

    def finish(self, batch_id: str) -> None:
        with self.connection() as db:
            batch = db.execute("SELECT * FROM batch WHERE batch_id=?", (batch_id,)).fetchone()
            if batch is None:
                raise ConfigurationError("回归批次不存在")
            row = db.execute("SELECT count(*) FROM run WHERE batch_id=?", (batch_id,)).fetchone()
            count = row[0]
            if count != len(json.loads(batch["manifest"])) * batch["repeats"]:
                raise ConfigurationError("回归批次不完整，不能封存")
            db.execute("UPDATE batch SET completed=1 WHERE batch_id=?", (batch_id,))

    def snapshot(self, batch_id: str) -> dict[str, Any]:
        with self.connection() as db:
            batch = db.execute("SELECT * FROM batch WHERE batch_id=?", (batch_id,)).fetchone()
            if batch is None or not batch["completed"]:
                raise ConfigurationError("批次不存在或尚未完整结束")
            rows = db.execute(
                "SELECT * FROM run WHERE batch_id=? ORDER BY repetition", (batch_id,)
            ).fetchall()
        cases: dict[str, Any] = {}
        for row in rows:
            key = case_key(row["design"], row["test_id"], row["seed"])
            entry = cases.setdefault(key, {"checksum_test": row["checksum_test"],
                "checksum_rtl": row["checksum_rtl"], "signatures": [], "statuses": [], "runs": []})
            entry["signatures"].append(row["signature"])
            entry["statuses"].append(row["status"])
            artifacts = json.loads(row["artifacts"])
            entry["runs"].append({"run_id": row["run_id"], "artifacts": artifacts})
        for entry in cases.values():
            entry["flaky"] = len(set(entry["signatures"])) > 1
            entry["status"] = "PASS" if set(entry["statuses"]) == {"PASS"} else "FAIL"
        return {"batch_id": batch_id, "repeats": batch["repeats"], "cases": cases}

    def latest_baseline(self) -> dict[str, Any] | None:
        with self.connection() as db:
            row = db.execute(
                "SELECT payload FROM baseline ORDER BY version DESC LIMIT 1"
            ).fetchone()
        return json.loads(row[0]) if row else None

    def compare(self, batch_id: str, previous: dict[str, Any] | None = None) -> dict[str, Any]:
        current = self.snapshot(batch_id)
        previous = previous if previous is not None else self.latest_baseline()
        old = previous["cases"] if previous else {}
        result: dict[str, Any] = {key: [] for key in
            ("new_failures", "fixed", "still_failing", "flaky", "incomparable", "missing")}
        for key, entry in current["cases"].items():
            before = old.get(key)
            if entry["flaky"]:
                result["flaky"].append(key)
            elif before and before["checksum_test"] != entry["checksum_test"]:
                result["incomparable"].append(key)
            elif entry["status"] != "PASS":
                bucket = (
                    "still_failing" if before and before["status"] != "PASS" else "new_failures"
                )
                result[bucket].append(key)
            elif before and before["status"] != "PASS":
                result["fixed"].append(key)
        result["missing"] = sorted(set(old) - set(current["cases"]))
        result["blocked"] = any(result[key] for key in
            ("new_failures", "still_failing", "flaky", "incomparable", "missing"))
        return result

    def promote(self, batch_id: str) -> dict[str, Any]:
        """全绿、完整、同范围、同测试定义才可更新；旧基线永久留在 SQLite。"""
        with file_lease(self.path.parent / ".baseline.lock"):
            snapshot = self.snapshot(batch_id)
            previous = self.latest_baseline()
            if self.compare(batch_id)["blocked"] or any(
                entry["flaky"] or entry["status"] != "PASS" for entry in snapshot["cases"].values()
            ):
                raise ConfigurationError("存在失败、不稳定或不可比较项，拒绝更新基线")
            if previous and set(previous["cases"]) != set(snapshot["cases"]):
                raise ConfigurationError("禁止用子集或不同范围替代已有基线")
            for entry in snapshot["cases"].values():
                for run in entry["runs"]:
                    for value in run["artifacts"].values():
                        self.artifacts.verify(ArtifactRef.model_validate(value))
            payload = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, indent=2)
            with self.connection() as db:
                db.execute("INSERT INTO baseline(batch_id,payload,ts) VALUES(?,?,?)",
                           (batch_id, payload, timestamp()))
            # SQLite 为权威来源；文件仅是可重建的当前指针，历史不覆写。
            temporary = self.path.parent / f"baseline-{uuid.uuid4().hex}.json"
            with temporary.open("x", encoding="utf-8") as stream:
                stream.write(payload + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path.parent / "baseline.json")
            return snapshot
