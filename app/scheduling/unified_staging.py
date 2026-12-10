"""登记当前 Attempt 已上传的隔离对象；登记不授予产品读取或发布权限。"""

from __future__ import annotations

from typing import Any

from app.errors import ArtifactIntegrityError, ConflictError, InvalidRequestError
from app.persistence.platform_db import PlatformDatabase
from app.scheduling.models import ClaimResult, JobState
from app.scheduling.unified_attempts import UnifiedAttemptStore
from app.scheduling.unified_sessions import WorkerSession
from app.storage.unified_artifacts import AttemptNamespace, StagedArtifact, UnifiedArtifactBytes


def attempt_namespace(run_id: str, claim: ClaimResult) -> AttemptNamespace:
    return AttemptNamespace(
        scope=claim.job.scope, run_id=run_id, job_id=claim.job.job_id,
        attempt_id=claim.attempt.attempt_id, fence=claim.attempt.fencing_token,
    )


class AttemptStaging:
    def __init__(
        self, database: PlatformDatabase, *, attempts: UnifiedAttemptStore, objects: UnifiedArtifactBytes,
    ) -> None:
        self._db = database
        self._attempts = attempts
        self._objects = objects

    def register(
        self, *, session: WorkerSession, run_id: str, claim: ClaimResult, refs: tuple[StagedArtifact, ...],
    ) -> None:
        """先从 MinIO 验字节，再加锁验权、幂等登记。对象不可被本操作覆盖。"""
        expected = attempt_namespace(run_id, claim)
        if (not 1 <= len(refs) <= 64 or len({ref.name for ref in refs}) != len(refs)
                or expected.scope != session.scope or any(ref.attempt != expected for ref in refs)):
            raise InvalidRequestError("暂存文件必须是同一 Attempt 下的唯一命名对象")
        for ref in refs:
            self._objects.read_verified(ref)
        with self._db.transaction() as conn:
            _, job = self._attempts.require_authority_in_transaction(conn, session=session, run_id=run_id, claim=claim)
            if job["state"] != JobState.RUNNING:
                raise ConflictError("只有执行中的 Attempt 可以登记暂存证据")
            for ref in sorted(refs, key=lambda item: item.name):
                self._insert(conn, ref)

    def _insert(self, conn: Any, ref: StagedArtifact) -> None:
        attempt = ref.attempt
        row = self._db.fetch_one(
            conn, "SELECT * FROM platform_unified_staged_artifacts WHERE attempt_id=%s AND name=%s FOR UPDATE",
            (attempt.attempt_id, ref.name),
        )
        if row is not None:
            if StagedArtifact.from_inventory(row) != ref:
                raise ConflictError("当前 Attempt 的暂存名称已登记其他内容")
            return
        self._db.execute(
            conn, "INSERT INTO platform_unified_staged_artifacts "
            "(attempt_id,name,scope_key,run_id,job_id,fencing_token,object_key,ref_json,registered_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,UTC_TIMESTAMP(6))",
            (attempt.attempt_id, ref.name, attempt.scope.scope_key, attempt.run_id, attempt.job_id,
             attempt.fence, ref.object_key, ref.model_dump_json()),
        )

    def require_registered_in_transaction(self, conn: Any, ref: StagedArtifact) -> None:
        """调用方先锁定并核对当前 Attempt；暂存身份必须与候选完全一致。"""
        row = self._db.fetch_one(
            conn, "SELECT * FROM platform_unified_staged_artifacts WHERE attempt_id=%s AND name=%s",
            (ref.attempt.attempt_id, ref.name),
        )
        if row is None or StagedArtifact.from_inventory(row) != ref:
            raise ArtifactIntegrityError("取证发布候选没有匹配的暂存登记")
