"""只回收已结算的执行实例；撤权、停止与释放租约仍归 Worker。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.persistence.platform_db import PlatformDatabase
from app.sandbox.limits import keep_containers, resolve_reap_grace_s
from app.sandbox.models import ContainerRef
from app.sandbox.runtime_adapter import RuntimeAdapter
from app.security.scope import ResourceScope
from app.models.enums import ArtifactKind
from app.storage.artifact_store import ArtifactStore
from app.storage.scoped import ScopedArtifactStore
from app.storage.unified_artifacts import StagedArtifact, UnifiedArtifactBytes


@dataclass(frozen=True)
class ExecutionGate:
    database: PlatformDatabase
    host_id: str
    log_root: Path
    scope: ResourceScope | None = None

    artifacts: ArtifactStore | None = None

    def eligible(self, ref: ContainerRef, *, archive: bool = True) -> bool:
        labels = ref.labels
        if (not self.host_id or labels.get('cda.managed') != '1'
                or any(k.startswith('com.docker.compose.') for k in labels)):
            return False
        with self.database.connection() as conn:
            rows = self.database.fetch_all(
                conn, 'SELECT e.*,l.host_id,l.released_at,l.subject AS lease_subject '
                'FROM platform_executions e LEFT JOIN platform_resource_leases l '
                'ON l.job_id=e.job_id AND l.attempt=e.attempt AND l.scope_key=e.scope_key '
                'AND l.fencing_token=e.fencing_token WHERE e.container_id=%s LIMIT 2',
                (ref.container_id,),
            )
        if len(rows) != 1:
            return False
        row = rows[0]
        if self.scope and (row['scope_key'] != self.scope.scope_key or row['owner_subject'] != self.scope.owner):
            return False
        expected = {
            'cda.job': row['job_id'], 'cda.attempt': str(row['attempt']),
            'cda.fencing': str(row['fencing_token']), 'cda.owner': row['owner_subject'],
            'cda.subject': row['subject'], 'cda.tenant': row['tenant_id'],
            'cda.scope': '/'.join((row['tenant_id'], row['project_id'], row['workspace_id'])),
        }
        if (any(labels.get(k) != v for k, v in expected.items())
                or row['container_id'] != ref.container_id or row['container_name'] != ref.name
                or row['host_id'] != self.host_id or row['lease_subject'] != row['subject']
                or not row['released_at'] or not row['finished_at']
                or row['state'] not in ('exited', 'dead') or not row['log_ref']):
            return False
        root = self.log_root.resolve()
        log = (root / row['log_ref']).resolve()
        if not log.is_relative_to(root) or not log.is_file():
            return False
        if self.artifacts is None:
            return True
        scope = ResourceScope.workspace_scope(row['tenant_id'], row['project_id'], row['workspace_id'], row['owner_subject'])
        if scope.scope_key != row['scope_key']:
            return False
        store = ScopedArtifactStore(self.artifacts, scope=scope, base_run_id=row['job_id'], attempt=row['attempt'])
        name = f"execution_log_f{row['fencing_token']}"
        data = log.read_bytes()
        existing = store.latest(name)
        if existing is None:
            if not archive:
                return False
            existing = store.put_bytes(name=name, data=data, kind=ArtifactKind.LOG, filename='execution.log')
        if store.read_authoritative_bytes(existing) != data:
            return False
        with self.database.connection() as conn:
            staged = self.database.fetch_all(conn,
                'SELECT * FROM platform_unified_staged_artifacts WHERE scope_key=%s AND job_id=%s AND fencing_token=%s',
                (scope.scope_key, row['job_id'], row['fencing_token']))
        for item in staged:
            artifact = StagedArtifact.from_inventory(item)
            if artifact.attempt.scope != scope:
                return False
            UnifiedArtifactBytes(self.artifacts).read_verified(artifact)
        return True


@dataclass(frozen=True)
class RuntimeGC:
    runtime: RuntimeAdapter
    gate: ExecutionGate

    def _reason(self, ref: ContainerRef, *, archive: bool = False) -> str:
        if keep_containers():
            return 'debug_retention'
        state = self.runtime.inspect(ref)
        if state.container_id != ref.container_id or state.labels != ref.labels:
            return 'identity_changed'
        if state.state not in ('exited', 'dead'):
            return 'not_terminal'
        if not state.finished_at or state.finished_at.tzinfo is None:
            return 'missing_timestamp'
        if (datetime.now(UTC) - state.finished_at).total_seconds() < resolve_reap_grace_s():
            return 'grace_period'
        if isinstance(self.gate, ExecutionGate):
            return 'eligible' if self.gate.eligible(ref, archive=archive) else 'unverified'
        return 'eligible' if self.gate.eligible(ref) else 'unverified'

    def scan(self, *, apply: bool = False) -> list[dict[str, str]]:
        results = []
        for ref in self.runtime.list_managed():
            try:
                reason = self._reason(ref, archive=apply)
                if apply and reason == 'eligible':
                    reason = self._reason(ref)
                    if reason == 'eligible':
                        self.runtime.remove(ref)
                        reason = 'removed'
            except Exception as exc:
                # 仅记录异常类型，避免 SDK 异常泄露凭据；下轮从运行时重新发现。
                reason = 'unconfirmed:' + type(exc).__name__
            results.append({'id': ref.container_id, 'result': reason})
        return results
