"""按聚合代次发布逻辑 Run 的不可变证据清单。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.errors import ArtifactIntegrityError, ResourceNotFoundError
from app.events.store import EventStore
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.models import JobOutcome, JobState
from app.scheduling.stage_scheduler import read_workflow
from app.scheduling.unified_attempts import has_unreleased_leases
from app.security.scope import ResourceScope
from app.storage.artifact_store import sha256_of
from app.storage.unified_artifacts import (
    MANIFEST_FILENAME,
    MANIFEST_NAME,
    RunManifestObject,
    StagedArtifact,
    UnifiedArtifactBytes,
)
from app.workflow.unified.evidence import StagePublication, read_current_publications
from app.workflow.unified.models import LaunchSpec, LogicalRun, RunState, StageState
from app.workflow.unified.runs import _run
from app.workflow.unified.state import TERMINAL_RUNS, TERMINAL_STAGES, StageDecision, advance


@dataclass(frozen=True)
class Candidate:
    run: LogicalRun
    state: RunState
    manifest: RunManifestObject
    data: bytes
    refs: tuple[StagedArtifact, ...]


@dataclass(frozen=True)
class ManifestStageDoc:
    """清单里的一个阶段条目；``publication`` 为 None 表示该阶段没有原生证据。"""

    stage_id: str
    state: StageState
    reason: str | None
    publication: StagePublication | None


@dataclass(frozen=True)
class ManifestDocument:
    """已复验字节 + 已登记版本双重证明后的清单投影，报告侧唯一的清单读入口。"""

    ref: ArtifactRef
    scope: ResourceScope
    run_id: str
    generation: int
    state: RunState
    design_id: str
    design_revision_id: str
    snapshot_hash: str
    binding_checksum: str
    workflow_sha256: str
    spec: LaunchSpec
    stages: tuple[ManifestStageDoc, ...]

    def stage(self, stage_id: str) -> ManifestStageDoc | None:
        return next((entry for entry in self.stages if entry.stage_id == stage_id), None)

    def published(self) -> tuple[ManifestStageDoc, ...]:
        return tuple(entry for entry in self.stages if entry.publication is not None)


class RunManifestStore:
    def __init__(self, database: PlatformDatabase, *, objects: UnifiedArtifactBytes) -> None:
        self._db = database
        self._objects = objects
        self._events = EventStore(database)

    def reconcile(self, *, scope: ResourceScope, limit: int = 16) -> int:
        if not scope.executable or not 1 <= limit <= 64:
            raise ValueError("Run Manifest 扫描范围无效")
        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn, "SELECT r.run_id FROM platform_unified_runs r WHERE r.scope_key=%s "
                "AND r.state IN ('RUNNING','FAILED','BLOCKED','TIMEOUT','CANCELED') "
                "AND r.manifest_ref_json IS NULL "
                "AND NOT EXISTS (SELECT 1 FROM platform_unified_stages s WHERE s.run_id=r.run_id "
                "AND s.state NOT IN ('PASSED','FAILED','BLOCKED','TIMEOUT','CANCELED','SKIPPED_DEPENDENCY')) "
                "AND NOT EXISTS (SELECT 1 FROM platform_unified_stage_jobs j "
                "JOIN platform_resource_leases l ON l.job_id=j.job_id "
                "WHERE j.run_id=r.run_id AND l.scope_key=r.scope_key AND l.released_at IS NULL) "
                "ORDER BY r.created_at,r.run_id LIMIT %s", (scope.scope_key, limit),
            )
        return sum(self.finalize(scope=scope, run_id=row["run_id"]) for row in rows)

    def finalize(self, *, scope: ResourceScope, run_id: str) -> bool:
        with self._db.transaction() as conn:
            candidate = self._candidate(conn, scope, run_id)
        if candidate is None:
            return False
        for ref in candidate.refs:
            self._objects.read_verified(ref)
        self._objects.stage_manifest(candidate.manifest, candidate.data)
        self._objects.read_verified(candidate.manifest)
        with self._db.transaction() as conn:
            if self._candidate(conn, scope, run_id) != candidate:
                # 已取消或聚合代次已变：本次上传留在隔离区，不登记指针。
                return False
            ref = candidate.manifest.ref
            encoded = ref.model_dump_json()
            self._db.execute(
                conn, "INSERT INTO platform_unified_run_manifests (run_id,generation,scope_key,state,ref_json,"
                "published_at) VALUES (%s,%s,%s,%s,%s,UTC_TIMESTAMP(6))",
                (run_id, ref.version, scope.scope_key, candidate.state, encoded),
            )
            self._db.execute(
                conn, "UPDATE platform_unified_runs SET state=%s,manifest_ref_json=%s,"
                "finished_at=COALESCE(finished_at,UTC_TIMESTAMP(6)),generation=%s WHERE run_id=%s AND scope_key=%s",
                (candidate.state, encoded, ref.version, run_id, scope.scope_key),
            )
            self._events.append(conn, scope=scope, run_id=run_id, kind="run_manifest_published",
                                payload={"version": ref.version, "state": candidate.state})
        return True

    def read(self, *, scope: ResourceScope, run_id: str, ref: ArtifactRef) -> bytes:
        actual = self._reference(scope=scope, run_id=run_id, version=ref.version)
        if actual != ref:
            raise ResourceNotFoundError("指定版本的 Run Manifest 不存在")
        return self._objects.read_verified(RunManifestObject(scope=scope, ref=actual))

    def read_version(self, *, scope: ResourceScope, run_id: str, version: int) -> tuple[ArtifactRef, bytes]:
        """版本只从数据库账本定位，客户端不提供对象引用或键。"""
        ref = self._reference(scope=scope, run_id=run_id, version=version)
        return ref, self._objects.read_verified(RunManifestObject(scope=scope, ref=ref))

    def read_document(self, *, scope: ResourceScope, run_id: str, version: int) -> ManifestDocument:
        """把已登记版本的清单字节投影为结构化文档；身份不符即拒，不回落到当前 Run。"""
        ref, data = self.read_version(scope=scope, run_id=run_id, version=version)
        try:
            value = json.loads(data)
        except (TypeError, ValueError) as exc:
            raise ArtifactIntegrityError("Run Manifest 不是可读的 JSON") from exc
        if not isinstance(value, dict) or value.get("schema_version") != 2:
            raise ResourceNotFoundError("该版本不支持按阶段下载")
        try:
            identity = value["run"]
            if (ResourceScope.model_validate(identity["scope"]) != scope
                    or identity["run_id"] != run_id or value["generation"] != version):
                raise ValueError("Manifest 身份与权威引用不一致")
            entries = value["stages"]
            if not isinstance(entries, list):
                raise ValueError("Manifest 阶段列表不合法")
            stages = []
            for row in entries:
                stage_id = row["stage_id"]
                if any(entry.stage_id == stage_id for entry in stages):
                    raise ValueError("Manifest 阶段重复")
                payload = row["publication"]
                publication = None if payload is None else StagePublication.model_validate(payload)
                if publication is not None and (
                    publication.attempt.scope != scope or publication.attempt.run_id != run_id
                    or publication.snapshot_hash != identity["snapshot_hash"]
                    or publication.stage_id != stage_id
                ):
                    raise ValueError("阶段发布身份与 Manifest 不一致")
                stages.append(ManifestStageDoc(
                    stage_id=stage_id, state=StageState(row["state"]), reason=row["reason"],
                    publication=publication,
                ))
            state = RunState(value["state"])
            if not stages:
                raise ValueError("Manifest 阶段集合为空")
        except (KeyError, TypeError, ValueError) as exc:
            raise ArtifactIntegrityError("Run Manifest 的阶段证据不合法") from exc
        return ManifestDocument(
            ref=ref, scope=scope, run_id=run_id, generation=value["generation"], state=state,
            design_id=identity["design_id"], design_revision_id=identity["design_revision_id"],
            snapshot_hash=identity["snapshot_hash"], binding_checksum=identity["binding_checksum"],
            workflow_sha256=identity["workflow_sha256"], spec=LaunchSpec.model_validate(identity["spec"]),
            stages=tuple(stages),
        )

    def read_stage_artifact(
        self, *, scope: ResourceScope, run_id: str, version: int, stage_id: str, name: str,
    ) -> tuple[StagedArtifact, bytes]:
        entry = self.read_document(scope=scope, run_id=run_id, version=version).stage(stage_id)
        publication = None if entry is None else entry.publication
        if publication is not None:
            for artifact in publication.artifacts():
                if artifact.name == name:
                    return artifact, self._objects.read_verified(artifact)
        raise ResourceNotFoundError("指定阶段产物不存在")

    def _reference(self, *, scope: ResourceScope, run_id: str, version: int) -> ArtifactRef:
        with self._db.transaction() as conn:
            run = self._get(conn, scope, run_id, lock=True)
            row = self._db.fetch_one(
                conn, "SELECT state,ref_json FROM platform_unified_run_manifests "
                "WHERE run_id=%s AND generation=%s AND scope_key=%s",
                (run_id, version, scope.scope_key),
            )
        if row is None:
            # 追加历史账本前的成功清单只保留原指针和原字节。
            if (run.state is RunState.PASSED and run.finished_at is not None
                    and run.generation == version and run.manifest is not None):
                recorded = run.manifest
            else:
                raise ResourceNotFoundError("指定版本的 Run Manifest 不存在")
        else:
            if (row["state"] not in TERMINAL_RUNS or version > run.generation
                    or (version == run.generation and (
                        row["state"] != run.state or run.manifest is None or run.finished_at is None))
                    or (version < run.generation and row["state"] in {RunState.PASSED, RunState.CANCELED})):
                raise ArtifactIntegrityError("Run Manifest 账本与当前代次不一致")
            recorded = ArtifactRef.model_validate_json(row["ref_json"])
            if version == run.generation and recorded != run.manifest:
                raise ArtifactIntegrityError("Run Manifest 账本与当前指针不一致")
        if (recorded.run_id, recorded.version) != (run_id, version):
            raise ArtifactIntegrityError("Run Manifest 引用身份与权威记录不一致")
        return recorded

    def _get(self, conn: Any, scope: ResourceScope, run_id: str, *, lock: bool) -> LogicalRun:
        row = self._db.fetch_one(conn, "SELECT * FROM platform_unified_runs WHERE run_id=%s AND scope_key=%s"
                                 + (" FOR UPDATE" if lock else ""), (run_id, scope.scope_key))
        if row is None or (run := _run(row)).scope != scope:
            raise ResourceNotFoundError("统一 Run 不存在")
        return run

    def _candidate(self, conn: Any, scope: ResourceScope, run_id: str) -> Candidate | None:
        run = self._get(conn, scope, run_id, lock=True)
        if (run.state not in TERMINAL_RUNS | {RunState.RUNNING}
                or run.state is RunState.PASSED or run.manifest is not None):
            return None
        rows = self._db.fetch_all(
            conn, "SELECT s.stage_id,s.state,s.reason,sj.job_id,j.state AS job_state,j.outcome AS job_outcome,"
            "j.attempt AS job_round,a.attempt_id,a.state AS attempt_state,a.outcome AS attempt_outcome,"
            "a.fencing_token FROM platform_unified_stages s "
            "LEFT JOIN platform_unified_stage_jobs sj ON sj.run_id=s.run_id AND sj.stage_id=s.stage_id "
            "LEFT JOIN platform_jobs j ON j.job_id=sj.job_id AND j.scope_key=%s "
            "LEFT JOIN platform_attempts a ON a.job_id=j.job_id AND a.attempt=j.attempt "
            "AND a.fencing_token=j.fencing_token WHERE s.run_id=%s ORDER BY s.position",
            (scope.scope_key, run_id),
        )
        stages = {row["stage_id"]: StageDecision(StageState(row["state"]), row["reason"]) for row in rows}
        if any(stage.state not in TERMINAL_STAGES for stage in stages.values()) or has_unreleased_leases(
            self._db, conn, run,
        ):
            return None
        workflow = read_workflow(self._db, conn, run)
        publications = read_current_publications(self._db, conn, run)
        passed = {key for key, stage in stages.items() if stage.state is StageState.PASSED}
        if not passed <= publications.keys():
            raise ArtifactIntegrityError("Run Manifest 找不到通过阶段的权威证据")
        outputs = {key: frozenset(item.ref.name for item in publications[key].outputs) for key in passed}
        if any({port.name: port.artifact_type for port in spec.outputs}
               != {item.ref.name: item.artifact_type for item in publications[spec.stage_id].outputs}
               for spec in workflow.stages if spec.stage_id in passed):
            raise ArtifactIntegrityError("阶段正式输出与固定 Workflow 不一致")
        decision = advance(workflow, stages, verified_outputs=outputs,
                           cancel_requested=run.cancel_requested_at is not None, manifest_published=True)
        expected = RunState.PASSED if run.state is RunState.RUNNING else run.state
        if (decision.state != expected or decision.stages != stages
                or (run.finished_at is not None) != (run.state in TERMINAL_RUNS)):
            raise ArtifactIntegrityError("Run 不符合终态 Manifest 的聚合合同")
        refs = tuple(dict.fromkeys(ref for entry in publications.values()
                                   for ref in (*entry.artifacts(), *entry.inputs.values())))
        value = {
            "schema_version": 2, "generation": run.generation + 1,
            "run": run.model_dump(mode="json", exclude={"manifest", "finished_at", "generation", "state"}),
            "state": decision.state, "stages": [
                {"stage_id": row["stage_id"], "state": row["state"], "reason": row["reason"],
                 "job": _terminal_job(row),
                 "publication": entry.model_dump(mode="json") if (
                     entry := publications.get(row["stage_id"])) else None}
                for row in rows
            ],
        }
        data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ref = ArtifactRef(run_id=run_id, name=MANIFEST_NAME, version=run.generation + 1, filename=MANIFEST_FILENAME,
                          kind=ArtifactKind.REPORT, media_type="application/json", checksum=sha256_of(data),
                          size_bytes=len(data), created_at=run.created_at)
        return Candidate(run, decision.state, RunManifestObject(scope=scope, ref=ref), data, refs)


def _terminal_job(row: dict[str, Any]) -> dict[str, Any] | None:
    if row["job_id"] is None:
        if row["state"] not in {StageState.SKIPPED_DEPENDENCY, StageState.CANCELED}:
            raise ArtifactIntegrityError("已执行阶段缺少 Job")
        return None
    outcome = row["job_outcome"]
    if row["job_state"] != JobState.FINISHED or outcome not in {entry.value for entry in JobOutcome}:
        raise ArtifactIntegrityError("终态阶段缺少已结束的同作用域 Job")
    attempt = None
    if row["attempt_id"] is not None:
        if row["attempt_state"] != JobState.FINISHED or row["attempt_outcome"] != outcome:
            raise ArtifactIntegrityError("终态 Job 与当前 Attempt 不一致")
        attempt = {"attempt_id": row["attempt_id"], "fence": row["fencing_token"]}
    elif outcome not in {JobOutcome.TIMEOUT, JobOutcome.CANCELED}:
        raise ArtifactIntegrityError("领取后结束的 Job 缺少当前 Attempt")
    return {"job_id": row["job_id"], "round": row["job_round"], "outcome": outcome, "attempt": attempt}
