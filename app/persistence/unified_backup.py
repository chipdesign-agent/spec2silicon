"""统一执行迁移的开发库存快照，不读取身份密钥表，也不覆写源数据。"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from ipaddress import ip_address
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pymysql

from app.errors import (
    ArtifactIntegrityError,
    ArtifactNotFoundError,
    ConfigurationError,
    SimulationResultError,
    StorageBackendError,
)
from app.models.artifacts import ArtifactRef
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.artifact_index import MySQLArtifactIndex, artifacts_migration
from app.persistence.asset_schema import STEP_LAYOUT
from app.persistence.db_profiles import (
    MySQLTarget,
    require_disposable_name,
    require_same_mysql_target,
    require_unified_scratch_name,
)
from app.persistence.identity_schema import IDENTITY_MIGRATIONS
from app.persistence.model_connection_schema import MODEL_MIGRATIONS
from app.persistence.platform_db import LEGACY_PLATFORM_MIGRATIONS, PlatformDatabase
from app.persistence.provision_schema import PROVISION_MIGRATIONS
from app.persistence.schema import applied_migrations, verify_migration_checkpoint
from app.persistence.unified_schema import UNIFIED_MIGRATIONS
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore
from app.storage.factory import StorageSettings
from app.storage.minio_backend import MinioArtifactBackend, MinioSettings
from app.storage.unified_artifacts import RunManifestObject, StagedArtifact
from app.tools.eda.remote_adapter import AdapterStatus
from app.tools.eda.results_xml import assess_results_bytes
from app.tools.eda.tool_trace import ObservedToolCall, ToolTrace
from app.verification.execution_models import ExecutionState, RemoteProviderReceipt, receipt_row_digest
from app.workflow.unified.evidence import RemoteSimulationEvidence, StagePublication
from app.workflow.unified.models import RunState
from app.workflow.unified.state import TERMINAL_RUNS

# 只导出执行与设计有关的数据，不导出 sessions、service tokens、设置或 LLM 配置。
_TABLES = (
    "platform_tenants", "platform_projects", "platform_workspaces", "platform_legacy_runs",
    "platform_designs", "platform_design_revisions", "platform_design_files",
    "platform_runs", "platform_run_design_bindings",
    "platform_jobs", "platform_attempts", "platform_executions", "platform_simulation_results",
    "platform_resource_leases", "platform_worker_leases", "platform_scheduler_leases",
    "platform_quotas", "platform_hosts", "platform_tenant_rotation", "platform_run_events",
    "platform_run_cursors",
    "platform_metrics_samples", "platform_canvas_proposals",
)
# Registry 审批账本不属于 ``_TABLES``（那是 legacy 设计账本，摘要已冻结进 LEDGER_CHECKPOINT），
# 但 unified_15 的 ``platform_eda_provider_versions`` 以 ``(tenant_id, provider_id)`` 外键绑定它，
# 不带进库存清单的话，只要备份里出现过 Provider 版本行，恢复就必然撞外键失败；
# 而「哪个 adapter/parser 被谁批准」正是方案 §5.4 要求的证据。这里只有 ``secret_ref`` 指针，
# 不含凭据物料，与「不导出身份密钥表」的约定一致。
_PROVIDER_SUPPORT_TABLES = ("platform_registry_entries", "platform_registry_revisions")
# ``platform_schema_steps`` 是迁移逐语句簿记，不是执行证据：目标库必须按自己的检查点重写它，
# 把源库的行当作待恢复数据只会让恢复演练在「已完成迁移」的库上自相矛盾。
_INVENTORY_EXCLUSIONS = frozenset({STEP_LAYOUT.name})
_HEX = re.compile(r"[0-9a-f]{64}")
_IDENTIFIER = re.compile(r"[A-Za-z0-9_]+")


@dataclass(frozen=True)
class BackupSummary:
    manifest_sha256: str
    counts: dict[str, int]
    object_count: int


@dataclass(frozen=True)
class _Archive:
    summary: BackupSummary
    index_table: str
    migrations: dict[str, str]
    tables: dict[str, list[dict[str, Any]]]
    objects: dict[str, str]


def _sql(name: str) -> str:
    if not _IDENTIFIER.fullmatch(name):
        raise ConfigurationError("备份包含不受支持的 SQL 标识符")
    return f"`{name}`"


def _table_set(index_table: str, applied: dict[str, str]) -> set[str]:
    _sql(index_table)
    if index_table.casefold().startswith("platform_"):
        raise ConfigurationError("Artifact 索引表不能与平台表重名")
    identity_steps = (*IDENTITY_MIGRATIONS, *MODEL_MIGRATIONS, *PROVISION_MIGRATIONS)
    identity_names = {step.name for step in identity_steps}
    # 身份域检查点独立校验摘要与连续性；只识别标记，不导出其密钥或会话表。
    verify_migration_checkpoint({name: value for name, value in applied.items() if name in identity_names},
                                required=(), optional=identity_steps)
    ready = verify_migration_checkpoint(
        {name: value for name, value in applied.items() if name not in identity_names},
        required=(*LEGACY_PLATFORM_MIGRATIONS, artifacts_migration(index_table)), optional=UNIFIED_MIGRATIONS,
    )
    unified = {migration.name for migration in UNIFIED_MIGRATIONS}
    # 不能只盯着 ``platform_unified_`` 前缀：unified_14/15/16b 引入的验证与执行证据表
    # （platform_verification_*、platform_simulator_*、platform_eda_provider_*、
    # platform_run_input_pins、platform_remote_executions/receipts/leases）都不带该前缀，
    # 漏进清单会让恢复演练看不见 Run 的冻结输入与执行回执（方案 §7.3）。
    # 只取统一执行迁移：legacy 迁移还建立了 sessions、service tokens、LLM 配置与网关端点，
    # 那些不属于执行证据面（文件头注释），不能因为「已应用的迁移」就一并导出。
    added = {table for m in ready if m.name in unified for table in m.tables} - _INVENTORY_EXCLUSIONS
    return {*_TABLES, *added, *_PROVIDER_SUPPORT_TABLES, index_table}


def _json_default(value: object) -> str:
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"不支持的库存列类型：{type(value).__name__}")


def _encode(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=_json_default,
        allow_nan=False,
    ).encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _save(path: Path, data: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(data)


def _rows(conn: Any, table: str) -> list[dict[str, Any]]:
    ident = _sql(table)
    with conn.cursor() as cursor:
        cursor.execute(f"SHOW INDEX FROM {ident} WHERE Key_name='PRIMARY'")
        columns = sorted(cursor.fetchall(), key=lambda item: item["Seq_in_index"])
        if not columns:
            raise ConfigurationError("库存表缺少主键，不能稳定对账", table=table)
        keys = ",".join(_sql(column["Column_name"]) for column in columns)
        cursor.execute(f"SELECT * FROM {ident} ORDER BY {keys}")
        return list(cursor.fetchall())


def _loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return host is not None and ip_address(host).is_loopback
    except ValueError:
        return False


def _validate_settings(
    platform: MySQLTarget, index: MySQLTarget, remote: MinioSettings, *, restore: bool,
) -> None:
    profile = platform.profile
    require_same_mysql_target(platform, index, mode="统一执行备份")
    if remote.profile is not profile:
        raise ConfigurationError("统一执行备份的数据库与对象存储 profile 不一致")
    require_disposable_name(platform.database, profile=profile)
    require_disposable_name(remote.bucket, profile=profile, kind="MinIO 桶")
    endpoint = urlsplit(f"//{remote.endpoint}")
    if not _loopback(platform.host) or not _loopback(endpoint.hostname) or endpoint.username:
        raise ConfigurationError("统一执行备份只接受本机 loopback MySQL 与 MinIO")
    if restore:
        item = require_unified_scratch_name(platform.database, profile=profile)
        if remote.bucket != f"cda-unified-scratch-{item}":
            raise ConfigurationError("恢复仅允许同一随机编号的专用 scratch 库和桶")


def _validate_target(
    db: PlatformDatabase, index: MySQLArtifactIndex, remote: MinioArtifactBackend,
    *, restore: bool,
) -> None:
    _validate_settings(db.settings, index.settings, remote.settings, restore=restore)


def require_unified_scratch_configuration(platform: MySQLTarget, storage: StorageSettings) -> None:
    """在构建 Store 或检查 schema 前拒绝非隔离配置。"""
    if not storage.remote or storage.mysql is None or storage.minio is None:
        raise ConfigurationError("统一执行演练需要隔离 MySQL 索引和 MinIO 桶")
    _validate_settings(platform, storage.mysql, storage.minio, restore=True)


def require_unified_scratch_storage(db: PlatformDatabase, artifacts: ArtifactStore) -> None:
    """统一 API 演练使用与恢复相同的库／桶匹配及本机限制。"""
    index, remote = artifacts.index, artifacts.backend
    if index is None or not isinstance(remote, MinioArtifactBackend):
        raise ConfigurationError("统一 API 演练需要隔离 MySQL 索引和 MinIO 桶")
    _validate_target(db, index, remote, restore=True)


def _check_schema(conn: Any, index_table: str) -> tuple[dict[str, str], set[str]]:
    migrations = applied_migrations(conn)
    selected = _table_set(index_table, migrations)
    with conn.cursor() as cursor:
        cursor.execute("SELECT TABLE_NAME, ENGINE FROM information_schema.TABLES "
                       "WHERE TABLE_SCHEMA=DATABASE()")
        engines = {row["TABLE_NAME"]: row["ENGINE"] for row in cursor.fetchall()}
        cursor.execute("SHOW COLUMNS FROM platform_runs LIKE 'environment_json'")
        if cursor.fetchone() is None:
            raise ConfigurationError("缺少 phase5 已标记的运行环境列")
    if missing := {table for table in selected if engines.get(table) != "InnoDB"}:
        raise ConfigurationError("库存表缺失或不支持事务快照", tables=sorted(missing))
    if partial := {t for t in engines if t.startswith("platform_unified_")} - selected:
        raise ConfigurationError("存在未登记的统一执行 DDL", tables=sorted(partial))
    return migrations, selected


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _object_entries(rows: list[dict[str, Any]]) -> dict[str, ArtifactRef]:
    entries: dict[str, ArtifactRef] = {}
    for row in rows:
        key = row["object_key"]
        try:
            ref = ArtifactRef.from_manifest({k: v for k, v in row.items() if k != "object_key"})
        except (ValueError, KeyError, TypeError) as exc:
            raise ArtifactIntegrityError("Artifact 索引中的对象身份无效", key=key) from exc
        if (key != ref.relative_path or row["checksum"] != ref.checksum
                or ref.filename == "meta.json" or key in entries or len(key.split("/")) != 4):
            raise ArtifactIntegrityError("Artifact 索引中的对象身份无效", key=key)
        entries[key] = ref
    return entries


def _validate_references(tables: dict[str, Any], entries: dict[str, ArtifactRef]) -> None:
    def check(table: str, value: dict[str, Any]) -> None:
        try:
            ref = ArtifactRef.model_validate(value)
        except ValueError as exc:
            raise ArtifactIntegrityError("库存中的对象引用不合法", table=table) from exc
        indexed = entries.get(ref.relative_path)
        if indexed is None or indexed.checksum != ref.checksum or indexed.size_bytes != ref.size_bytes:
            raise ArtifactIntegrityError("库存锚定的对象缺少匹配的索引记录", table=table,
                                         key=ref.relative_path)

    for table, field in (
        ("platform_design_revisions", "manifest_ref_json"),
        ("platform_design_files", "artifact_json"),
        ("platform_unified_revisions", "manifest_ref_json"),
        ("platform_unified_design_files", "artifact_json"),
        ("platform_run_design_bindings", "manifest_ref_json"),
        ("platform_runs", "report_ref_json"),
        ("platform_canvas_proposals", "patch_ref_json"),
        ("platform_design_region_proposals", "proposal_ref_json"),
    ):
        for row in tables.get(table, ()):
            if row[field] is not None:
                check(table, json.loads(row[field]))
    for row in tables["platform_run_design_bindings"]:
        for item in json.loads(row["inputs_json"]):
            check("platform_run_design_bindings", item["artifact"])


def _staged_entries(tables: dict[str, Any]) -> dict[str, StagedArtifact]:
    rows = tables.get("platform_unified_staged_artifacts", ())
    publications = tables.get("platform_unified_stage_publications", ())
    tool_rows = tables.get("platform_unified_tool_executions", ())
    if not rows and not publications and not tool_rows:
        return {}
    leases = {row["attempt_id"]: row for row in tables["platform_unified_attempt_leases"]}
    runs = {row["run_id"]: row for row in tables["platform_unified_runs"]}
    entries: dict[str, StagedArtifact] = {}
    for row in rows:
        ref = StagedArtifact.from_inventory(row)
        attempt = ref.attempt
        lease = leases.get(attempt.attempt_id)
        run = runs.get(attempt.run_id)
        lease_fields = ("scope_key", "run_id", "job_id", "fencing_token")
        if (lease is None or any(row[key] != lease[key] for key in lease_fields)
                or run is None or run["scope_key"] != attempt.scope.scope_key
                or ResourceScope.model_validate_json(run["scope_json"]) != attempt.scope
                or ref.object_key in entries):
            raise ArtifactIntegrityError("暂存对象没有唯一匹配的 Run 和 Attempt Lease")
        entries[ref.object_key] = ref
    containers = {row["execution_id"]: row for row in tables.get("platform_executions", ())}
    remote_executions = {row["execution_id"]: row
                         for row in tables.get("platform_remote_executions", ())}
    remote_receipts: dict[tuple[str, int], dict[str, Any]] = {}
    for row in tables.get("platform_execution_receipts", ()):
        key = (row["execution_id"], int(row["seq"]))
        if key in remote_receipts:
            raise ArtifactIntegrityError("远程执行回执序号重复")
        remote_receipts[key] = row
    remote_leases = {row["execution_id"]: row
                     for row in tables.get("platform_execution_leases", ())}
    links = {(row["run_id"], row["stage_id"], row["job_id"])
             for row in tables.get("platform_unified_stage_jobs", ())}
    attempts = {row["attempt_id"]: row for row in tables.get("platform_attempts", ())}
    tool_calls: dict[str, list[dict[str, Any]]] = {}
    for row in tool_rows:
        tool_calls.setdefault(row["attempt_id"], []).append(row)
    for row in publications:
        evidence = StagePublication.from_row(row)
        a = evidence.attempt
        lease, run = leases.get(a.attempt_id), runs.get(a.run_id)
        execution = containers.get(evidence.container_execution_id)
        attempt = attempts.get(a.attempt_id)
        identity = (a.scope.scope_key, a.job_id, a.fence)
        refs = (*evidence.artifacts(), *evidence.inputs.values())
        if (run is None or run["snapshot_hash"] != evidence.snapshot_hash or lease is None
                or lease["session_id"] != evidence.session_id or lease["revoked_at"] is None
                or (a.run_id, evidence.stage_id, a.job_id) not in links
                or attempt is None or (attempt["job_id"], attempt["fencing_token"], attempt["outcome"])
                != (a.job_id, a.fence, evidence.outcome) or attempt["finished_at"] is None
                or any(entries.get(ref.object_key) != ref for ref in refs)):
            raise ArtifactIntegrityError("阶段发布记录未能和库存证据对账")
        calls = tool_calls.pop(a.attempt_id, [])
        if evidence.remote_execution_id is not None:
            remote = remote_executions.get(evidence.remote_execution_id)
            _verify_remote_inventory(evidence, attempt, remote, remote_leases.get(evidence.remote_execution_id),
                                     remote_receipts)
            if calls:
                raise ArtifactIntegrityError("远程阶段不能携带本地容器工具台账")
        else:
            if (execution is None or (execution["scope_key"], execution["job_id"], execution["fencing_token"])
                    != identity or execution["finished_at"] is None or execution["stage"] != evidence.kind):
                raise ArtifactIntegrityError("本地阶段发布未关联已停止容器")
            _verify_tool_inventory(evidence, attempt, execution, calls)
    if tool_calls:
        raise ArtifactIntegrityError("存在缺少对应阶段发布的逐工具记录")
    return entries


def _verify_remote_inventory(
    publication: StagePublication, attempt: dict[str, Any], execution: dict[str, Any] | None,
    lease: dict[str, Any] | None, receipts: dict[tuple[str, int], dict[str, Any]],
) -> None:
    evidence = publication.simulation
    if (not isinstance(evidence, RemoteSimulationEvidence) or execution is None or lease is None
            or publication.remote_execution_id is None):
        raise ArtifactIntegrityError("远程阶段发布缺少执行账本、租约或原生证据")
    namespace = publication.attempt
    identity = remote_simulation_attempt_identity(
        scope_key=namespace.scope.scope_key, run_id=namespace.run_id, stage_id=publication.stage_id,
        attempt_id=namespace.attempt_id, job_id=namespace.job_id, fence=namespace.fence,
        snapshot_hash=publication.snapshot_hash,
    )
    expected_result_digest = text_bundle_digest({
        "files": [{"name": "results.xml", "checksum": evidence.result.checksum}],
    })
    fields = ("scope_key", "run_id", "stage_id", "attempt_id", "provider_version_id", "transport", "state",
              "input_digest", "attempt_identity", "fencing_token", "outcome_code", "result_digest")
    expected = (namespace.scope.scope_key, namespace.run_id, publication.stage_id, namespace.attempt_id,
                evidence.provider_version_id, "remote_provider", ExecutionState.SUCCEEDED.value,
                evidence.input_digest, identity, namespace.fence, AdapterStatus.OK.value, expected_result_digest)
    if tuple(execution.get(key) for key in fields) != expected or execution.get("finished_at") is None:
        raise ArtifactIntegrityError("远程阶段发布与远程执行账本不一致")
    if execution.get("remote_job_id") is None:
        raise ArtifactIntegrityError("远程阶段发布缺少远端作业身份")
    lease_fields = ("scope_key", "run_id", "stage_id", "attempt_id", "fencing_token")
    expected_lease = (namespace.scope.scope_key, namespace.run_id, publication.stage_id, namespace.attempt_id,
                      namespace.fence)
    lease_state = lease.get("state")
    if (tuple(lease.get(key) for key in lease_fields) != expected_lease
            or lease_state not in {"held", "released", "expired"}
            or (lease_state == "held" and (lease.get("worker_id") != attempt["worker_id"]
                                            or lease.get("session_id") != publication.session_id))):
        raise ArtifactIntegrityError("远程执行租约未归属发布会话")
    receipt_row = receipts.get((publication.remote_execution_id, evidence.collect_receipt_seq))
    if receipt_row is None:
        raise ArtifactIntegrityError("远程阶段发布找不到对应 collect 回执")
    payload = json.loads(receipt_row["payload_json"])
    if receipt_row["payload_checksum"] != receipt_row_digest(payload):
        raise ArtifactIntegrityError("远程 collect 回执摘要不符")
    receipt = RemoteProviderReceipt.model_validate({key: value for key, value in payload.items() if key != "schema"})
    receipt_fields = ("scope_key", "run_id", "stage_id", "kind", "transport", "outcome", "seq")
    expected_receipt = (namespace.scope.scope_key, namespace.run_id, publication.stage_id,
                        "collect", "remote_provider", AdapterStatus.OK.value, evidence.collect_receipt_seq)
    if (tuple(receipt_row.get(key) for key in receipt_fields) != expected_receipt
            or receipt.execution_id != publication.remote_execution_id
            or receipt.provider_version_id != evidence.provider_version_id
            or receipt.remote_job_id != execution["remote_job_id"]
            or receipt.input_digest != evidence.input_digest
            or receipt.attempt_identity != identity
            or receipt.evidence_ref != "results.xml"
            or receipt.evidence_digest != evidence.result.checksum
            or receipt_row.get("actor") != attempt["worker_id"]
            or receipt.tool is None or receipt.tool.adapter != "cocotb"
            or receipt.tool.parser != "results-xml"):
        raise ArtifactIntegrityError("远程 collect 回执未证明本次 results.xml")


def remote_simulation_attempt_identity(*, scope_key: str, run_id: str, stage_id: str,
                                       attempt_id: str, job_id: str, fence: int,
                                       snapshot_hash: str) -> str:
    return text_bundle_digest({
        "scope_key": scope_key, "run_id": run_id, "stage_id": stage_id,
        "attempt_id": attempt_id, "job_id": job_id, "fence": fence,
        "snapshot_hash": snapshot_hash,
    })


def _verify_tool_inventory(
    publication: StagePublication, attempt: dict[str, Any], container: dict[str, Any],
    rows: list[dict[str, Any]],
) -> None:
    ref = publication.native.tool_trace
    if ref is None and not rows:
        return  # 只读保留新增逐工具表之前的旧证据。
    if ref is None or not rows:
        raise ArtifactIntegrityError("逐工具库存与阶段发布缺少对应关系")
    namespace = publication.attempt
    keys = ("scope_key", "run_id", "job_id", "fencing_token", "session_id", "worker_id",
            "container_execution_id", "image_id", "trace_sha256")
    identity = (namespace.scope.scope_key, namespace.run_id, namespace.job_id, namespace.fence,
                publication.session_id, attempt["worker_id"], publication.container_execution_id,
                container["image_id"], ref.checksum)
    calls = []
    for ordinal, row in enumerate(sorted(rows, key=lambda row: row["ordinal"]), start=1):
        call = ObservedToolCall.model_validate_json(row["call_json"])
        if (tuple(row[key] for key in keys) != identity or row["ordinal"] != ordinal
                or row["command_key"] != call.execution.command_key):
            raise ArtifactIntegrityError("逐工具记录的身份或序号不匹配")
        calls.append(call)
    trace = ToolTrace(calls=tuple(calls))
    digest = hashlib.sha256(trace.model_dump_json().encode("utf-8")).hexdigest()
    if ref.checksum != f"sha256:{digest}":
        raise ArtifactIntegrityError("逐工具记录内容与发布轨迹摘要不一致")


def _isolated_entries(tables: dict[str, Any]) -> dict[str, StagedArtifact | RunManifestObject]:
    entries: dict[str, StagedArtifact | RunManifestObject] = {**_staged_entries(tables)}
    runs = {row["run_id"]: row for row in tables.get("platform_unified_runs", ())}
    ledger: dict[tuple[str, int], ArtifactRef] = {}
    try:
        for item in tables.get("platform_unified_run_manifests", ()):
            key = (item["run_id"], item["generation"])
            run = runs[key[0]]
            scope = ResourceScope.model_validate_json(run["scope_json"])
            ref = ArtifactRef.model_validate_json(item["ref_json"])
            state = RunState(item["state"])
            manifest = RunManifestObject(scope=scope, ref=ref)
            if ((ref.run_id, ref.version) != key or scope.scope_key != item["scope_key"]
                    or scope.scope_key != run["scope_key"] or state not in TERMINAL_RUNS or key in ledger
                    or item["published_at"] is None or ref.version > run["generation"]
                    or (ref.version < run["generation"] and state in {RunState.PASSED, RunState.CANCELED})
                    or (ref.version == run["generation"] and (state != run["state"]
                        or not run["manifest_ref_json"] or run["finished_at"] is None))):
                raise ValueError("Run Manifest 账本中的代次或作用域不符")
            ledger[key] = ref
            entries[manifest.object_key] = manifest
        for row in runs.values():
            if row["manifest_ref_json"] is None:
                continue
            scope = ResourceScope.model_validate_json(row["scope_json"])
            ref = ArtifactRef.model_validate_json(row["manifest_ref_json"])
            manifest = RunManifestObject(scope=scope, ref=ref)
            recorded = ledger.get((ref.run_id, ref.version))
            if (scope.scope_key != row["scope_key"] or ref.run_id != row["run_id"]
                    or ref.version != row["generation"] or row["state"] not in TERMINAL_RUNS
                    or row["finished_at"] is None or (recorded is None and row["state"] != RunState.PASSED)
                    or (recorded is not None and recorded != ref)):
                raise ValueError("Run Manifest 与 Run 的发布代次不符")
            entries[manifest.object_key] = manifest
    except (KeyError, ValueError, TypeError) as exc:
        raise ArtifactIntegrityError("库存中的 Run Manifest 关联损坏") from exc
    return entries


def _remote_result_expectations(tables: dict[str, Any]) -> dict[str, tuple[int, Any]]:
    expected: dict[str, tuple[int, Any]] = {}
    for row in tables.get("platform_unified_stage_publications", ()):
        publication = StagePublication.from_row(row)
        evidence = publication.simulation
        if isinstance(evidence, RemoteSimulationEvidence):
            key = evidence.result.object_key
            if key in expected:
                raise ArtifactIntegrityError("远程 results.xml 被多个阶段发布重复引用")
            expected[key] = (evidence.expected_tests, evidence.counts)
    return expected


def _verify_remote_results_bytes(raw: bytes, *, expected_tests: int, counts: Any) -> None:
    try:
        assessment = assess_results_bytes(raw, expected_tests=expected_tests)
    except (ValueError, OSError, SimulationResultError) as exc:
        raise ArtifactIntegrityError("远程 results.xml 在备份链路中无法重新解析") from exc
    if assessment.counts != counts:
        raise ArtifactIntegrityError("远程 results.xml 计数与阶段发布不一致")


def _meta_key(key: str) -> str:
    return f"{key.rsplit('/', 1)[0]}/meta.json"


def _check_sidecar(raw: bytes, indexed: ArtifactRef) -> None:
    key = indexed.relative_path
    try:
        payload = json.loads(raw)
        ref = ArtifactRef.from_manifest(payload)
        if payload.get("uri") != indexed.uri or "created_at" not in payload:
            raise ValueError("sidecar 缺少版本身份")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ArtifactIntegrityError("对象 sidecar 不合法", key=key) from exc
    if ref.model_copy(update={"created_at": _utc(ref.created_at)}) != indexed.model_copy(
        update={"created_at": _utc(indexed.created_at)},
    ):
        raise ArtifactIntegrityError("对象 sidecar 与索引不符", key=key)


def _source_get(remote: MinioArtifactBackend, key: str) -> bytes:
    try:
        return remote.get(key)
    except ArtifactNotFoundError as exc:
        raise ArtifactIntegrityError("库存索引引用的源对象缺失", key=key) from exc


def _snapshot(db: PlatformDatabase, index_table: str) -> tuple[dict[str, str], dict[str, Any]]:
    with db.connection() as conn, conn.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
        migrations, selected = _check_schema(conn, index_table)
        tables = {table: _rows(conn, table) for table in sorted(selected)}
    return migrations, tables


def backup(
    db: PlatformDatabase, index: MySQLArtifactIndex, remote: MinioArtifactBackend, output: Path,
) -> BackupSummary:
    """读取一致性数据库快照与权威对象；只有完整成功才写 manifest。"""
    _validate_target(db, index, remote, restore=False)
    index_table = index.settings.table
    try:
        migrations, tables = _snapshot(db, index_table)
    except pymysql.MySQLError as exc:
        raise StorageBackendError("无法读取一致性库存快照") from exc
    entries = _object_entries(tables[index_table])
    try:
        _validate_references(tables, entries)
        staged = _isolated_entries(tables)
    except (ValueError, KeyError, TypeError) as exc:
        raise ArtifactIntegrityError("库存中的对象引用损坏") from exc
    remote.require_bucket()
    output.mkdir(mode=0o700, exist_ok=False)
    blobs = output / "blobs"
    blobs.mkdir(mode=0o700)
    objects: dict[str, str] = {}
    remote_results = _remote_result_expectations(tables)
    for key, ref in entries.items():
        raw = _source_get(remote, key)
        if len(raw) != ref.size_bytes or f"sha256:{_sha(raw)}" != ref.checksum:
            raise ArtifactIntegrityError("源对象与索引摘要不符", key=key)
        sidecar = _source_get(remote, _meta_key(key))
        _check_sidecar(sidecar, ref)
        for object_key, payload in ((key, raw), (_meta_key(key), sidecar)):
            checksum = _sha(payload)
            objects[object_key] = checksum
            blob = blobs / checksum
            if not blob.exists():
                _save(blob, payload)
    for key, ref in staged.items():
        raw = _source_get(remote, key)
        digest = _sha(raw)
        if len(raw) != ref.size_bytes or f"sha256:{digest}" != ref.checksum:
            raise ArtifactIntegrityError("暂存对象与库存摘要不符", key=key)
        if key in remote_results:
            expected_tests, counts = remote_results[key]
            _verify_remote_results_bytes(raw, expected_tests=expected_tests, counts=counts)
        objects[key] = digest
        blob = blobs / digest
        if not blob.exists():
            _save(blob, raw)
    rows = _encode(tables)
    _save(output / "tables.json", rows)
    counts = {table: len(values) for table, values in tables.items()}
    manifest = _encode({
        "schema": 1, "index_table": index_table, "migrations": migrations, "counts": counts,
        "tables_sha256": _sha(rows), "objects": objects,
    })
    _save(output / "manifest.json", manifest)
    return BackupSummary(_sha(manifest), counts, len(objects))


def _blob(directory: Path, digest: str) -> bytes:
    if not isinstance(digest, str) or not _HEX.fullmatch(digest):
        raise ArtifactIntegrityError("备份对象摘要不合法")
    data = (directory / "blobs" / digest).read_bytes()
    if _sha(data) != digest:
        raise ArtifactIntegrityError("备份文件摘要不符", checksum=digest)
    return data


def _read_archive(directory: Path, expected: str) -> _Archive:
    manifest = (directory / "manifest.json").read_bytes()
    if _sha(manifest) != expected:
        raise ArtifactIntegrityError("备份 manifest 摘要不符")
    payload = json.loads(manifest)
    if payload["schema"] != 1:
        raise ConfigurationError("不支持该库存备份版本")
    raw_rows = (directory / "tables.json").read_bytes()
    if _sha(raw_rows) != payload["tables_sha256"]:
        raise ArtifactIntegrityError("库存行摘要不符")
    tables = json.loads(raw_rows)
    index_table = payload["index_table"]
    migrations = payload["migrations"]
    if set(tables) != _table_set(index_table, migrations):
        raise ArtifactIntegrityError("归档表与迁移检查点不一致")
    if any(not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows)
           for rows in tables.values()):
        raise ArtifactIntegrityError("归档库存行格式不正确")
    counts = {table: len(rows) for table, rows in tables.items()}
    objects = payload["objects"]
    entries = _object_entries(tables[index_table])
    _validate_references(tables, entries)
    staged = _isolated_entries(tables)
    remote_results = _remote_result_expectations(tables)
    if counts != payload["counts"] or set(objects) != set(entries) | {_meta_key(k) for k in entries} | staged.keys():
        raise ArtifactIntegrityError("备份计数或对象清单不一致")
    for key, ref in entries.items():
        digest = ref.checksum.removeprefix("sha256:")
        if objects[key] != digest or len(_blob(directory, digest)) != ref.size_bytes:
            raise ArtifactIntegrityError("备份对象与索引不一致", key=key)
        _check_sidecar(_blob(directory, objects[_meta_key(key)]), ref)
    for key, ref in staged.items():
        digest = ref.checksum.removeprefix("sha256:")
        raw = _blob(directory, digest)
        if objects[key] != digest or len(raw) != ref.size_bytes:
            raise ArtifactIntegrityError("备份对象与暂存引用不符", key=key)
        if key in remote_results:
            expected_tests, counts = remote_results[key]
            _verify_remote_results_bytes(raw, expected_tests=expected_tests, counts=counts)
    return _Archive(BackupSummary(expected, counts, len(objects)), index_table,
                    migrations, tables, objects)


def _verified_archive(directory: Path, expected: str) -> _Archive:
    try:
        return _read_archive(directory, expected)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ArtifactIntegrityError("备份文件损坏或不完整") from exc


def verify_backup(directory: Path, expected: str) -> BackupSummary:
    return _verified_archive(directory, expected).summary


@contextmanager
def _restore_lock(conn: Any, database: str) -> Iterator[None]:
    name = f"restore:{database}"
    with conn.cursor() as cursor:
        cursor.execute("SELECT GET_LOCK(%s, 0) AS acquired", (name,))
        if cursor.fetchone()["acquired"] != 1:
            raise ConfigurationError("已有恢复操作占用目标库")
    # 锁持有到外层连接完成 commit/rollback 并关闭。
    yield


_REGRESSION_RESTORE_ORDER = tuple(f"platform_unified_regression_{suffix}" for suffix in (
    "suites", "cases", "batches", "members", "results", "baselines", "comparisons",
))


def _declared_dependencies() -> dict[str, frozenset[str]]:
    """把声明式布局里的外键翻成「谁必须先写」。

    ``platform_remote_executions`` / ``platform_execution_receipts`` / ``platform_run_input_pins`` /
    ``platform_eda_provider_versions`` 的名字都按字典序排在各自主表（
    ``platform_unified_runs``、``platform_registry_entries``）之前，
    靠字母序恢复一旦有数据就是外键失败；unified_09 的回归表用内联 SQL 建，没有布局元数据，
    沿用手工链补齐。
    """
    deps: dict[str, set[str]] = {}
    for migration in UNIFIED_MIGRATIONS:
        for layout in migration.layouts or ():
            deps.setdefault(layout.name, set()).update(fk.target for fk in layout.foreign_keys)
    previous: str | None = None
    for table in _REGRESSION_RESTORE_ORDER:
        if previous is not None:
            deps.setdefault(table, set()).add(previous)
        previous = table
    return {name: frozenset(targets) for name, targets in deps.items()}


_DEPENDENCIES = _declared_dependencies()


def _restore_order(tables: Iterable[str]) -> list[str]:
    """按外键方向分层定序；同一层内保持字典序，使恢复演练可复现。"""
    names = set(tables)
    pending = {name: {dep for dep in _DEPENDENCIES.get(name, ()) if dep in names and dep != name}
               for name in names}
    ordered: list[str] = []
    while pending:
        ready = sorted(name for name, deps in pending.items() if not deps)
        if not ready:
            raise ConfigurationError("库存表外键依赖无法定序", tables=sorted(pending))
        ordered.extend(ready)
        for name in ready:
            pending.pop(name)
        for deps in pending.values():
            deps.difference_update(ready)
    return ordered


def _restore_rows(conn: Any, tables: dict[str, list[dict[str, Any]]]) -> None:
    # 归档仍按稳定键排序；写入必须按外键方向：先主表再引用方。旧归档不含这些表时退化为字母序。
    for table in _restore_order(tables):
        rows = tables[table]
        existing = _rows(conn, table)
        if existing and _encode(existing) != _encode(rows):
            raise ArtifactIntegrityError("目标库存在与备份不同的数据，拒绝覆写", table=table)
        if existing or not rows:
            continue
        columns = tuple(rows[0])
        with conn.cursor() as cursor:
            cursor.execute(f"SHOW COLUMNS FROM {_sql(table)}")
            if set(columns) != {field["Field"] for field in cursor.fetchall()}:
                raise ConfigurationError("备份列与目标 schema 不一致", table=table)
            names = ",".join(map(_sql, columns))
            values = ",".join(["%s"] * len(columns))
            cursor.executemany(f"INSERT INTO {_sql(table)} ({names}) VALUES ({values})",
                               [tuple(row[column] for column in columns) for row in rows])
        if _encode(_rows(conn, table)) != _encode(rows):
            raise ArtifactIntegrityError("数据库写后对账失败", table=table)


def restore_backup(
    db: PlatformDatabase, index: MySQLArtifactIndex, remote: MinioArtifactBackend,
    directory: Path, expected: str,
) -> BackupSummary:
    """只追加到专用 scratch；失败事务回滚，已上传同摘要对象允许幂等重放。"""
    _validate_target(db, index, remote, restore=True)
    archive = _verified_archive(directory, expected)
    if archive.index_table != index.settings.table:
        raise ConfigurationError("源索引表与恢复索引表不一致")
    entries = _object_entries(archive.tables[archive.index_table])
    staged = _isolated_entries(archive.tables)
    try:
        with db.connection() as conn, _restore_lock(conn, db.settings.database):
            migrations, selected = _check_schema(conn, archive.index_table)
            if migrations != archive.migrations or selected != archive.tables.keys():
                raise ConfigurationError("恢复目标必须与备份处于同一迁移检查点")
            existing = set(dict(remote.list_prefix("")))
            if existing - archive.objects.keys():
                raise ArtifactIntegrityError("恢复目标桶含不属于本备份的对象")
            for key in existing:
                if _sha(remote.get(key)) != archive.objects[key]:
                    raise ArtifactIntegrityError("恢复目标对象摘要不符，拒绝覆写", key=key)
            _restore_rows(conn, archive.tables)
            for key, digest in archive.objects.items():
                if key not in existing:
                    if ref := staged.get(key):
                        remote.put_if_absent(key, _blob(directory, digest), media_type=ref.media_type)
                    elif not remote.exists(key):
                        media = entries[key].media_type if key in entries else "application/json"
                        remote.put(key, _blob(directory, digest), media_type=media)
                if _sha(remote.get(key)) != digest:
                    raise ArtifactIntegrityError("恢复目标对象摘要不符，拒绝覆写", key=key)
    except pymysql.MySQLError as exc:
        raise StorageBackendError("恢复库存的数据库事务失败", mysql_error=exc.args[0]) from exc
    return archive.summary
