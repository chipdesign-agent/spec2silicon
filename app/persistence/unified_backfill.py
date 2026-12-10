"""启动统一账本前的离线数据回填；从不改写旧记录。"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.design.binding import BindingStore, RunBindingService
from app.design.file_index import index_rows
from app.design.ledger import _LEDGER_COLUMNS, HEAD_TABLE, LEDGER_CHECKPOINT, REVISION_TABLE, _add_row
from app.design.service import DesignService
from app.design.store import _REVISION_COLUMNS, DesignStore, _row_revision, _row_scope, insert_design_file_rows
from app.errors import ArtifactIntegrityError, ArtifactNotFoundError, ConfigurationError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef
from app.models.design_snapshot import artifact_identity
from app.models.run_record import TERMINAL_STATUSES
from app.persistence.artifact_index import MySQLArtifactIndex
from app.persistence.platform_db import PlatformDatabase
from app.persistence.schema import applied_migrations
from app.persistence.unified_backup import _encode, _rows, _validate_target, _verified_archive
from app.security.scope import ResourceScope, scoped_run_id
from app.storage.artifact_store import ArtifactStore, sha256_of
from app.storage.minio_backend import MinioArtifactBackend
from app.storage.scoped import ScopedArtifactRef


def _body(value: Any) -> str:
    return _encode(value).decode()


def _verified_ref(store: ArtifactStore, raw: Any) -> ArtifactRef:
    ref = ArtifactRef.model_validate(raw)
    index = store.index
    indexed = None if index is None else index.get(ref.run_id, ref.name, ref.version)
    if indexed is None or artifact_identity(indexed) != artifact_identity(ref):
        raise ArtifactIntegrityError("历史对象引用与权威索引不一致")
    data = store.read_authoritative_bytes(ref)
    if len(data) != ref.size_bytes:
        raise ArtifactIntegrityError("历史对象体积不符")
    return ref


def _history(
    db: PlatformDatabase, conn: Any, artifacts: ArtifactStore, designs: DesignService,
    revision_scopes: dict[str, ResourceScope],
) -> None:
    bindings = BindingStore(db)
    verifier = RunBindingService(designs=designs, bindings=bindings)
    mapped = {row["legacy_run_id"]: row for row in _rows(conn, "platform_legacy_runs")}
    bound = {row["run_id"]: row for row in _rows(conn, "platform_run_design_bindings")}
    grouped: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for table, label in (("platform_attempts", "attempts"),
                         ("platform_executions", "containers"),
                         ("platform_simulation_results", "simulation_results")):
        for row in _rows(conn, table):
            grouped[row["job_id"]][label].append(row)
    for table, source, id_key in (("platform_runs", "v2_mysql", "run_id"),
                                  ("platform_jobs", "enterprise_job", "job_id")):
        for row in _rows(conn, table):
            legacy_id = row[id_key]
            enterprise = source == "enterprise_job"
            mapping = row if enterprise else mapped.get(legacy_id)
            scope = _history_scope(mapping)
            invalid_scope = bool(enterprise and (scope is None or scope.scope_key != row["scope_key"]))
            if invalid_scope:
                scope = None
            terminal = row["state"] == "FINISHED" if enterprise else row["status"] in TERMINAL_STATUSES
            status = (row["outcome"] or row["state"]) if enterprise else row["status"]
            binding_row = bound.get(legacy_id)
            rev_id = None if binding_row is None else binding_row["design_revision_id"]
            snapshot = None if binding_row is None else binding_row["snapshot_hash"]
            refs = grouped.get(legacy_id, {}) if enterprise else {}
            report_json = None if enterprise else row["report_ref_json"]
            classification = "legacy/unbound" if binding_row is None else "verified_bound"
            if scope is None and binding_row is not None:
                classification = "unverified_scope"
            bad_evidence = invalid_scope
            try:
                if binding_row is not None:
                    identity_scope = revision_scopes.get(rev_id)
                    if identity_scope is None or (scope and scope.scope_key != identity_scope.scope_key):
                        raise ArtifactIntegrityError("历史绑定无法关联已验证的 Revision 作用域")
                    binding = bindings.get(run_id=legacy_id, scope=identity_scope)
                    if binding is None:
                        raise ArtifactIntegrityError("历史绑定作用域不一致")
                    verifier.verify(run_id=legacy_id, scope=identity_scope, reference=binding.reference())
                if report_json is not None and _verified_ref(artifacts, json.loads(report_json)).run_id != legacy_id:
                    raise ArtifactIntegrityError("旧报告与 Run ID 不一致")
                if enterprise and scope is not None:
                    _verify_job_evidence(artifacts, scope, legacy_id, refs)
                elif status == "PASSED" and report_json is None:
                    raise ArtifactIntegrityError("历史通过记录缺少原报告")
            except (
                ArtifactIntegrityError, ArtifactNotFoundError, ResourceNotFoundError, ValueError, KeyError, TypeError,
            ):
                bad_evidence = True
            if bad_evidence:
                classification = "bad_evidence"
            if not terminal:
                classification = "active_archive"
            evidence = {
                "binding_present": binding_row is not None,
                "evidence_invalid": bad_evidence,
                "attempt_ids": [record["attempt_id"] for record in refs.get("attempts", ())],
                "container_execution_ids": [record["execution_id"] for record in refs.get("containers", ())],
                "simulation_evidence_ids": [record["execution_id"] for record in refs.get("simulation_results", ())],
            }
            proof = None if scope is None else _body({
                "source": "platform_jobs" if enterprise else "platform_legacy_runs",
                "scope": scope.model_dump(mode="json"),
                "mapped_by": None if enterprise else mapping["mapped_by"],
            })
            db.execute(conn, "INSERT INTO platform_unified_history "
                       "(source,legacy_id,scope_key,scope_evidence_json,classification,legacy_state,"
                       "design_revision_id,snapshot_hash,report_ref_json,evidence_json,source_sha256) "
                       "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                       (source, legacy_id, None if scope is None else scope.scope_key, proof,
                        classification, status, rev_id, snapshot, report_json, _body(evidence),
                        sha256_of(_encode([row, binding_row, refs, proof]))))


def _verify_job_evidence(
    artifacts: ArtifactStore, scope: ResourceScope, job_id: str, refs: dict[str, list[dict[str, Any]]],
) -> None:
    attempts = {(entry["attempt"], entry["fencing_token"]) for entry in refs.get("attempts", ())}
    containers = {entry["execution_id"]: entry for entry in refs.get("containers", ())}
    for entry in (*containers.values(), *refs.get("simulation_results", ())):
        if entry["scope_key"] != scope.scope_key or (entry["attempt"], entry["fencing_token"]) not in attempts:
            raise ArtifactIntegrityError("历史作业证据与作用域或 Attempt 不一致")
    for sim in refs.get("simulation_results", ()):
        container = containers.get(sim["execution_id"])
        if container is None or (container["attempt"], container["fencing_token"]) != (
            sim["attempt"], sim["fencing_token"],
        ):
            raise ArtifactIntegrityError("历史仿真证据没有匹配的容器记录")
        payload = json.loads(sim["evidence_json"])
        if not isinstance(payload, dict):
            raise ArtifactIntegrityError("历史仿真记录格式不合法")
        namespace = scoped_run_id(scope, job_id, attempt=sim["attempt"])
        for key in ("results_xml", "tool_execution"):
            raw = payload.get(key)
            if raw is None:
                continue
            if isinstance(raw, dict) and "inner" in raw:
                wrapped = ScopedArtifactRef.model_validate(raw)
                if wrapped.scope != scope or wrapped.attempt != sim["attempt"]:
                    raise ArtifactIntegrityError("历史仿真对象作用域或 Attempt 不一致")
                raw = wrapped.inner
            if _verified_ref(artifacts, raw).run_id != namespace:
                raise ArtifactIntegrityError("历史仿真对象不属于该 Attempt")
        if sim["outcome"] == "PASSED" and payload.get("results_xml") is None:
            raise ArtifactIntegrityError("历史仿真通过记录缺少 XML")


def _history_scope(row: dict[str, Any] | None) -> ResourceScope | None:
    if row is None or not all(row.get(k) for k in ("tenant_id", "project_id", "workspace_id", "owner_subject")):
        return None
    try:
        return _row_scope(row)
    except ValueError:
        return None


def prepare_unified_inventory(
    db: PlatformDatabase, index: MySQLArtifactIndex, remote: MinioArtifactBackend,
    directory: Path, expected: str, *, artifacts: ArtifactStore,
) -> tuple[str, ...]:
    """仅将完全对账的旧库存副本升级到统一表；原表始终保留。"""
    _validate_target(db, index, remote, restore=True)
    if artifacts.backend is not remote or artifacts.index is not index:
        raise ConfigurationError("回填必须从配对的 scratch 对象桶和索引验字节")
    archive = _verified_archive(directory, expected)
    if archive.index_table != index.settings.table or any(name.startswith("unified_") for name in archive.migrations):
        raise ConfigurationError("准备统一账本需要切换前的备份检查点")
    with db.connection() as conn, conn.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        installed = applied_migrations(conn)
        if any(installed.get(name) != digest for name, digest in archive.migrations.items()):
            raise ConfigurationError("目标库和备份基线的迁移标记不一致")
        live = {table: _rows(conn, table) for table in archive.tables}
        if _encode(live) != _encode(archive.tables):
            raise ArtifactIntegrityError("目标旧库存与切换前备份不一致")
    if set(dict(remote.list_prefix(""))) != archive.objects.keys():
        raise ArtifactIntegrityError("目标对象集合与切换前备份不一致")
    for key, digest in archive.objects.items():
        if sha256_of(remote.get(key)) != f"sha256:{digest}":
            raise ArtifactIntegrityError("目标对象与切换前备份不一致", key=key)
    performed = db.apply_unified_schema()
    _backfill(db, artifacts, expected)
    return performed


def _backfill(db: PlatformDatabase, artifacts: ArtifactStore, expected: str) -> None:
    db.ensure_unified_schema()
    service = DesignService(DesignStore(db), artifacts.authoritative_view())
    with db.transaction() as conn, conn.cursor() as cursor:
        cursor.execute("SELECT GET_LOCK(%s,0) AS acquired", (f"unified-copy:{db.settings.database}",))
        if cursor.fetchone()["acquired"] != 1:
            raise ConfigurationError("已有统一账本回填正在进行")
        receipt = db.fetch_one(conn, "SELECT inventory_sha256 FROM platform_unified_checkpoints "
                               "WHERE checkpoint=%s", (LEDGER_CHECKPOINT,))
        if receipt is not None:
            if receipt["inventory_sha256"] != expected:
                raise ConfigurationError("账本已绑定另外的切换前备份")
            return
        by_design: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for rev in db.fetch_all(conn, f"SELECT {_REVISION_COLUMNS} FROM platform_design_revisions "
                                "ORDER BY design_id,seq", ()):
            by_design[rev["design_id"]].append(rev)
        scopes = {}
        for design in _rows(conn, "platform_designs"):
            design_id = design["design_id"]
            scope = _row_scope(design)
            previous = None
            sequence = 0
            for row in by_design.pop(design_id, ()):
                sequence += 1
                if (row["scope_key"] != scope.scope_key or row["parent_revision_id"] != previous
                        or row["seq"] != sequence):
                    raise ArtifactIntegrityError("旧 Revision 的作用域或父链不一致", design_id=design_id)
                revision = _row_revision(row, scope)
                source = service.verify_revision_record(revision)
                if source.manifest.get("design_key") != design["design_key"]:
                    raise ArtifactIntegrityError("旧 Revision 的设计标识不一致", design_id=design_id)
                _add_row(db, conn, {**row, "restored_from": None, "operation_kind": "commit",
                                    "operation_key": row["snapshot_hash"], "operation_checksum": row["snapshot_hash"],
                                    "manifest_identity_required": False})
                observed = db.fetch_one(conn, f"SELECT {_LEDGER_COLUMNS} FROM {REVISION_TABLE} "
                                        "WHERE design_revision_id=%s", (revision.design_revision_id,))
                if observed is None or any(observed[k] != v for k, v in row.items()):
                    raise ArtifactIntegrityError("回填后的历史 Revision 未逐列保真")
                insert_design_file_rows(conn, scope=scope, revision=revision,
                                        rows=index_rows(revision, source.manifest), unified=True)
                previous = revision.design_revision_id
                scopes[previous] = scope
            if design["head_revision_id"] != previous or design["head_seq"] != sequence:
                raise ArtifactIntegrityError("旧 head 未指向最后一个已验证 Revision", design_id=design_id)
            if previous is not None:
                db.execute(conn, f"INSERT INTO {HEAD_TABLE} (design_id,scope_key,head_revision_id,head_seq) "
                           "VALUES (%s,%s,%s,%s)", (design_id, scope.scope_key, previous, sequence))
        if by_design:
            raise ArtifactIntegrityError("旧账本存在无设计归属的 Revision")
        _history(db, conn, artifacts, service, scopes)
        db.execute(conn, "INSERT INTO platform_unified_checkpoints "
                   "(checkpoint,inventory_sha256,completed_at) VALUES (%s,%s,%s)",
                   (LEDGER_CHECKPOINT, expected, datetime.now(UTC).replace(tzinfo=None)))
