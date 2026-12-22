"""远程执行、回执与租约的持久化（unified_16b 三张表的唯一写入口）。

只做 SQL：不提交作业、不发网络、不解析工具输出、不读凭据。编排放在
``app.verification.execution_service``。

不得越过的边界：

* **本地容器回执不落这三张表**。``platform_execution_receipts.execution_id`` 是
  NOT NULL 外键指向 ``platform_remote_executions``，而后者 ``provider_version_id``
  又是 NOT NULL 外键指向 provider 版本 —— 一次本地容器执行没有 provider 版本，硬塞
  进去只能靠假 id，正是方案 §5.4 第 165 行要堵死的洞。因此
  :class:`~app.verification.execution_models.LocalContainerReceipt` 只作为领域对象
  从既有容器台账（:mod:`app.scheduling.unified_publication`）构造，本模块遇到就拒；
* **一条 attempt 只有一条远程执行**：``UNIQUE(attempt_id)``。提交超时后
  :meth:`RemoteExecutionStore.begin` 读回原行而不是插入第二行——「没收到回复」
  不等于「没有创建作业」；
* **fence 单调**：``attach_job`` / ``advance`` / ``release_lease`` 都要求传入的
  ``fencing_token`` 与行上一致；租约被他人接管时 fence 递增，于是旧 Worker 的迟到
  写入必然撞墙，而不是覆盖掉别人的结论；
* **终态不可回退**：迟到结论只能作为新回执追加，状态列不再变化；
* 读回一律过 :mod:`app.verification.execution_models` 的契约校验：枚举取值、
  ``terminal ⇔ finished_at``、幂等键摘要与正文对账、回执 ``payload_checksum`` 重算。
  列与正文互相打脸时抛 :class:`ArtifactIntegrityError`，不猜哪边是对的。
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pymysql
from pydantic import ValidationError

from app.errors import (
    ArtifactIntegrityError,
    ConflictError,
    InvalidRequestError,
    ResourceNotFoundError,
    StorageBackendError,
)
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import PlatformDatabase
from app.security.scope import ResourceScope
from app.tools.eda.remote_adapter import AdapterStatus
from app.verification.execution_models import (
    RECEIPT_KINDS,
    REQUIRED_PAYLOAD_KEYS,
    TERMINAL_STATES,
    ExecutionLease,
    ExecutionReceipt,
    ExecutionReceiptRow,
    ExecutionState,
    LeaseState,
    ReconcileHint,
    RemoteExecutionRecord,
    RemoteProviderReceipt,
    SubmitIdentity,
    coerce_transport,
    container_execution_id,
    digest_idempotency_key,
    execution_payload_digest,
    json_object,
    lease_state_value,
    outcome_value,
    outcomes_for,
    parse_receipt,
    receipt_payload,
    receipt_row_digest,
    state_allows,
    state_value,
)

#: 执行表列名；写侧的 INSERT 与读侧的 SELECT 同源，避免两处各写一份漏列。
_EXECUTION_FIELDS: tuple[str, ...] = (
    "execution_id", "scope_key", "run_id", "stage_id", "attempt_id", "provider_version_id",
    "transport", "state", "remote_job_id", "idempotency_key_sha256", "input_digest",
    "attempt_identity", "fencing_token", "outcome_code", "result_digest", "payload_json",
    "submitted_at", "updated_at", "finished_at",
)
_EXECUTION_COLUMNS = ",".join(_EXECUTION_FIELDS)
_RECEIPT_COLUMNS = (
    "receipt_id,scope_key,execution_id,run_id,stage_id,kind,transport,seq,request_digest,"
    "response_digest,outcome,remote_job_id,payload_json,payload_checksum,actor,occurred_at"
)
_LEASE_COLUMNS = (
    "execution_id,scope_key,run_id,stage_id,attempt_id,worker_id,session_id,fencing_token,"
    "state,heartbeat_at,expires_at,released_at"
)

#: 需要恢复扫描的状态：终态不需要 Worker 再碰。
OPEN_STATES: tuple[ExecutionState, ...] = (
    ExecutionState.SUBMITTED, ExecutionState.RUNNING,
    ExecutionState.COLLECTING, ExecutionState.UNCERTAIN,
)

#: 租约默认寿命：够一次 submit→collect，又不至于 Worker 崩了以后长期占着远程作业。
DEFAULT_LEASE_TTL_S = 900

_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
#: ``open_executions`` 里 JOIN 带出来的辅助列不属于执行行，喂给 ``_execution`` 前剔掉。
_LEASE_PROJECTION = ("lease_session", "lease_state", "lease_expiry")


def _naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None)


def _aware(value: datetime | None) -> datetime:
    if value is None:
        raise ArtifactIntegrityError("执行行时间字段缺失")
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _text(value: object) -> str | None:
    return None if value is None else str(value)


def _digest_or_none(value: object) -> str | None:
    raw = _text(value)
    if raw in (None, ""):
        return None
    if not _DIGEST_RE.match(raw):
        raise ArtifactIntegrityError("执行行的摘要列形状非法")
    return raw


def _require_digest(value: str, *, label: str) -> str:
    if not _DIGEST_RE.match(value):
        raise InvalidRequestError(f"{label} 必须是 sha256 摘要")
    return value


def _require_ident(value: str, *, label: str, limit: int) -> str:
    cleaned = value.strip()
    if not cleaned or len(cleaned) > limit:
        raise InvalidRequestError(f"{label} 长度必须在 1..{limit}")
    if label == "session_id" and not re.fullmatch(r"[0-9a-f]{1,32}", cleaned):
        raise InvalidRequestError("session_id 必须是十六进制会话标识")
    return cleaned


def _is_duplicate(exc: BaseException) -> bool:
    """唯一键冲突；``PlatformDatabase.execute()`` 把原始错误包在 ``__cause__`` 链上。"""

    current: BaseException | None = exc
    while current is not None:
        if (isinstance(current, pymysql.err.IntegrityError) and current.args
                and int(current.args[0]) == 1062):
            return True
        current = current.__cause__
    return False


def _dump(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _execution(row: dict[str, Any], scope: ResourceScope) -> RemoteExecutionRecord:
    """列 → 记录，并在返回前把列与正文互相核对一遍。"""

    raw = json_object(row["payload_json"], label="远程执行提交正文")
    if REQUIRED_PAYLOAD_KEYS - set(raw):
        raise ArtifactIntegrityError("提交正文缺少必需键")
    try:
        identity = SubmitIdentity.model_validate(raw)
    except ValidationError as exc:
        raise ArtifactIntegrityError("提交正文与执行行契约不符") from exc
    key_sha = str(row["idempotency_key_sha256"])
    if key_sha != digest_idempotency_key(identity.idempotency_key):
        raise ArtifactIntegrityError("幂等键摘要与提交正文不一致")
    if execution_payload_digest(identity) != text_bundle_digest(raw):
        raise ArtifactIntegrityError("提交正文与执行行的摘要无法对账")
    input_digest = _digest_or_none(row["input_digest"])
    attempt_identity = _digest_or_none(row["attempt_identity"])
    if input_digest is None or attempt_identity is None:
        raise ArtifactIntegrityError("执行行缺少输入或 attempt 身份摘要")
    record = RemoteExecutionRecord(
        execution_id=str(row["execution_id"]),
        scope=scope,
        run_id=str(row["run_id"]),
        stage_id=str(row["stage_id"]),
        attempt_id=str(row["attempt_id"]),
        provider_version_id=str(row["provider_version_id"]),
        state=state_value(str(row["state"])),
        identity=identity,
        transport=coerce_transport(str(row["transport"])),
        remote_job_id=_text(row["remote_job_id"]),
        idempotency_key_sha256=key_sha,
        input_digest=input_digest,
        attempt_identity=attempt_identity,
        fencing_token=int(row["fencing_token"]),
        outcome_code=outcome_value(row["outcome_code"]),
        result_digest=_digest_or_none(row["result_digest"]),
        submitted_at=_aware(row["submitted_at"]),
        updated_at=_aware(row["updated_at"]),
        finished_at=None if row["finished_at"] is None else _aware(row["finished_at"]),
    )
    _check_shape(record)
    return record


def _check_shape(record: RemoteExecutionRecord) -> None:
    """数据库表达不了的约束，读回时逐条补验。"""

    if record.terminal != (record.finished_at is not None):
        raise ArtifactIntegrityError("执行终态与 finished_at 不一致")
    if record.transport != "remote_provider":
        raise ArtifactIntegrityError("执行行的通道不是远程 provider，本表不接受")
    if record.fencing_token < 1:
        raise ArtifactIntegrityError("执行行的 fence 必须为正")
    outcome = record.outcome_code
    if outcome is not None and outcome not in outcomes_for(record.state):
        raise ArtifactIntegrityError("执行结论归类与状态不符")
    if record.state is ExecutionState.SUCCEEDED and (
        record.remote_job_id is None or record.result_digest is None
        or outcome is not AdapterStatus.OK
    ):
        raise ArtifactIntegrityError("声称成功的远程执行缺少作业身份或结果摘要")


def _receipt(row: dict[str, Any], scope: ResourceScope) -> ExecutionReceiptRow:
    payload = json_object(row["payload_json"], label="执行回执正文")
    checksum = str(row["payload_checksum"])
    if checksum != receipt_row_digest(payload):
        raise ArtifactIntegrityError("执行回执正文与 payload_checksum 不一致")
    receipt = parse_receipt(payload)
    kind = str(row["kind"])
    if kind not in RECEIPT_KINDS or kind != receipt.kind:
        raise ArtifactIntegrityError("执行回执的动作与正文不一致")
    if coerce_transport(str(row["transport"])) != receipt.transport:
        raise ArtifactIntegrityError("执行回执的通道列与正文不一致")
    if outcome_value(row["outcome"]) is not receipt.outcome:
        raise ArtifactIntegrityError("执行回执的结论列与正文不一致")
    if _digest_or_none(row["request_digest"]) is None or (
        _digest_or_none(row["response_digest"]) is None
    ):
        raise ArtifactIntegrityError("执行回执缺少请求或响应摘要")
    return ExecutionReceiptRow(
        receipt_id=str(row["receipt_id"]),
        execution_id=str(row["execution_id"]),
        run_id=str(row["run_id"]),
        stage_id=str(row["stage_id"]),
        seq=int(row["seq"]),
        scope=scope,
        receipt=receipt,
        request_digest=str(row["request_digest"]),
        response_digest=str(row["response_digest"]),
        actor=str(row["actor"]),
        payload_checksum=checksum,
    )


def _lease(row: dict[str, Any], scope: ResourceScope) -> ExecutionLease:
    return ExecutionLease(
        execution_id=str(row["execution_id"]),
        scope=scope,
        run_id=str(row["run_id"]),
        stage_id=str(row["stage_id"]),
        attempt_id=str(row["attempt_id"]),
        worker_id=str(row["worker_id"]),
        session_id=str(row["session_id"]),
        fencing_token=int(row["fencing_token"]),
        state=lease_state_value(str(row["state"])),
        heartbeat_at=_aware(row["heartbeat_at"]),
        expires_at=_aware(row["expires_at"]),
        released_at=None if row["released_at"] is None else _aware(row["released_at"]),
    )


class RemoteExecutionStore:
    def __init__(self, database: PlatformDatabase) -> None:
        self._db = database
        self._db.ensure_unified_schema()

    # ---------------------------------------------------------------- 读取

    def get(
        self, *, scope: ResourceScope, execution_id: str
    ) -> RemoteExecutionRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_EXECUTION_COLUMNS} FROM platform_remote_executions "
                "WHERE execution_id=%s AND scope_key=%s",
                (execution_id, scope.scope_key),
            )
        return None if row is None else _execution(row, scope)

    def require(self, *, scope: ResourceScope, execution_id: str) -> RemoteExecutionRecord:
        record = self.get(scope=scope, execution_id=execution_id)
        if record is None:
            raise ResourceNotFoundError("远程执行不存在", execution_id=execution_id)
        return record

    def find_by_attempt(
        self, *, scope: ResourceScope, attempt_id: str
    ) -> RemoteExecutionRecord | None:
        """恢复路径的主查询：Worker 只知道 attempt，靠唯一键拿回原执行。"""

        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_EXECUTION_COLUMNS} FROM platform_remote_executions "
                "WHERE attempt_id=%s AND scope_key=%s",
                (attempt_id, scope.scope_key),
            )
        return None if row is None else _execution(row, scope)

    def find_by_job(
        self, *, scope: ResourceScope, provider_version_id: str, remote_job_id: str
    ) -> RemoteExecutionRecord | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_EXECUTION_COLUMNS} FROM platform_remote_executions "
                "WHERE provider_version_id=%s AND remote_job_id=%s AND scope_key=%s",
                (provider_version_id, remote_job_id, scope.scope_key),
            )
        return None if row is None else _execution(row, scope)

    def list_for_run(
        self,
        *,
        scope: ResourceScope,
        run_id: str,
        stage_id: str | None = None,
        limit: int = 50,
    ) -> tuple[RemoteExecutionRecord, ...]:
        if not 1 <= limit <= 200:
            raise InvalidRequestError("limit 必须在 1..200")
        sql = [
            f"SELECT {_EXECUTION_COLUMNS} FROM platform_remote_executions",
            "WHERE scope_key=%s AND run_id=%s",
        ]
        params: list[object] = [scope.scope_key, run_id]
        if stage_id is not None:
            sql.append("AND stage_id=%s")
            params.append(stage_id)
        sql.append("ORDER BY submitted_at DESC, execution_id DESC LIMIT %s")
        params.append(limit)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, " ".join(sql), tuple(params))
        return tuple(_execution(row, scope) for row in rows)

    def open_executions(
        self,
        *,
        scope: ResourceScope,
        now: datetime,
        older_than_s: int = 0,
        exclude_session: str | None = None,
        limit: int = 50,
    ) -> tuple[ReconcileHint, ...]:
        """恢复扫描：把没跑完的执行连同「下一步该做什么」一起交给调用方。

        判据只来自落库事实，不猜远程状态：

        * 还没有 ``remote_job_id`` —— 连桥侧是否收下都不知道，必须先按幂等键
          ``reconcile``，绝不能直接二次提交；
        * 已有作业且处于 ``collecting`` —— 证据已在上路，继续 ``collect``；
        * 其余进行中状态 —— 先 ``query``；
        * 租约还攥在**别人**手里且没过期 —— ``stop``，避免两个 Worker 收尾同一作业。
        """

        if older_than_s < 0:
            raise InvalidRequestError("older_than_s 不能为负")
        if not 1 <= limit <= 200:
            raise InvalidRequestError("limit 必须在 1..200")
        moment = _aware(now)
        projection = ",".join(f"e.{name}" for name in _EXECUTION_FIELDS)
        placeholders = ",".join(["%s"] * len(OPEN_STATES))
        sql = " ".join([
            f"SELECT {projection}, l.session_id AS lease_session, l.state AS lease_state, "
            "l.expires_at AS lease_expiry "
            "FROM platform_remote_executions e "
            "LEFT JOIN platform_execution_leases l ON l.execution_id = e.execution_id",
            f"WHERE e.scope_key=%s AND e.state IN ({placeholders}) AND e.updated_at <= %s",
            "ORDER BY e.updated_at ASC, e.execution_id ASC LIMIT %s",
        ])
        params: list[object] = [
            scope.scope_key, *[state.value for state in OPEN_STATES],
            _naive(moment - timedelta(seconds=older_than_s)), limit,
        ]
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, sql, tuple(params))
        hints: list[ReconcileHint] = []
        for row in rows:
            base = {name: value for name, value in row.items() if name not in _LEASE_PROJECTION}
            execution = _execution(base, scope)
            session = _text(row.get("lease_session"))
            expiry = row.get("lease_expiry")
            held = (_text(row.get("lease_state")) == LeaseState.HELD.value
                    and expiry is not None and _aware(expiry) > moment)
            if held and session is not None and session != exclude_session:
                hints.append(ReconcileHint(execution=execution, action="stop",
                                           reason=f"租约仍由会话 {session} 持有"))
                continue
            hints.append(_hint_for(execution))
        return tuple(hints)

    def list_receipts(
        self,
        *,
        scope: ResourceScope,
        execution_id: str,
        kind: str | None = None,
        limit: int = 50,
    ) -> tuple[ExecutionReceiptRow, ...]:
        if not 1 <= limit <= 200:
            raise InvalidRequestError("limit 必须在 1..200")
        sql = [
            f"SELECT {_RECEIPT_COLUMNS} FROM platform_execution_receipts",
            "WHERE scope_key=%s AND execution_id=%s",
        ]
        params: list[object] = [scope.scope_key, execution_id]
        if kind is not None:
            if kind not in RECEIPT_KINDS:
                raise InvalidRequestError("回执动作不在允许列表")
            sql.append("AND kind=%s")
            params.append(kind)
        sql.append("ORDER BY seq DESC LIMIT %s")
        params.append(limit)
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, " ".join(sql), tuple(params))
        return tuple(_receipt(row, scope) for row in rows)

    def find_receipt(
        self, *, scope: ResourceScope, execution_id: str, seq: int
    ) -> ExecutionReceiptRow | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_RECEIPT_COLUMNS} FROM platform_execution_receipts "
                "WHERE scope_key=%s AND execution_id=%s AND seq=%s",
                (scope.scope_key, execution_id, seq),
            )
        return None if row is None else _receipt(row, scope)

    def container_ledger(
        self, *, scope: ResourceScope, attempt_id: str
    ) -> tuple[dict[str, Any], ...]:
        """读回一次 attempt 的真实容器台账（本地回执的唯一身份来源）。

        台账由统一调度在每次工具调用落库时写入（``unified_07_tool_execution``）。
        本方法**只读不写**：本地回执的 ``container_execution_id`` / ``image_id`` /
        ``command_key`` / ``trace_sha256`` 一律取自这里，调用方不能手工填一个 id 来
        冒充真实执行过（方案 §5.4 第 165 行）。台账为空说明这个 attempt 根本没跑过
        容器，返回空元组让上层明确拒绝，而不是编一个身份。
        """

        with self._db.connection() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT ordinal,job_id,fencing_token,session_id,worker_id,"
                "container_execution_id,command_key,image_id,trace_sha256 "
                "FROM platform_unified_tool_executions "
                "WHERE scope_key=%s AND attempt_id=%s ORDER BY ordinal ASC",
                (scope.scope_key, attempt_id),
            )
        return tuple(rows)

    def get_lease(self, *, scope: ResourceScope, execution_id: str) -> ExecutionLease | None:
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_LEASE_COLUMNS} FROM platform_execution_leases "
                "WHERE execution_id=%s AND scope_key=%s",
                (execution_id, scope.scope_key),
            )
        return None if row is None else _lease(row, scope)

    # ---------------------------------------------------------------- 写入

    def begin(
        self,
        *,
        scope: ResourceScope,
        run_id: str,
        stage_id: str,
        attempt_id: str,
        provider_version_id: str,
        identity: SubmitIdentity,
        input_digest: str,
        attempt_identity: str,
        fencing_token: int,
        now: datetime,
    ) -> tuple[RemoteExecutionRecord, bool]:
        """登记一次远程提交意图；同 attempt 重放读回原行，绝不插第二个作业。"""

        if fencing_token < 1:
            raise InvalidRequestError("fencing_token 必须为正")
        for name, value in (("input_digest", input_digest), ("attempt_identity", attempt_identity)):
            _require_digest(value, label=name)
        for name, value in (("run_id", run_id), ("attempt_id", attempt_id),
                            ("provider_version_id", provider_version_id)):
            _require_ident(value, label=name, limit=32)
        stage = _require_ident(stage_id, label="stage_id", limit=64)
        moment = _aware(now)
        execution_id = uuid4().hex
        try:
            with self._db.transaction() as conn:
                self._require_active_unified_attempt(
                    conn, scope=scope, run_id=run_id, attempt_id=attempt_id,
                    fencing_token=fencing_token,
                )
                self._db.execute(
                    conn,
                    "INSERT INTO platform_remote_executions "
                    "(execution_id,scope_key,run_id,stage_id,attempt_id,provider_version_id,"
                    "transport,state,remote_job_id,idempotency_key_sha256,input_digest,"
                    "attempt_identity,fencing_token,outcome_code,result_digest,payload_json,"
                    "submitted_at,updated_at,finished_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s,'remote_provider','submitted',NULL,%s,%s,%s,%s,"
                    "NULL,NULL,%s,%s,%s,NULL)",
                    (execution_id, scope.scope_key, run_id, stage, attempt_id,
                     provider_version_id, digest_idempotency_key(identity.idempotency_key),
                     input_digest, attempt_identity, fencing_token,
                     _dump(identity.payload()), _naive(moment), _naive(moment)),
                )
        except (pymysql.err.IntegrityError, StorageBackendError) as exc:
            if _is_duplicate(exc):
                return self._replay_attempt(
                    scope=scope, attempt_id=attempt_id,
                    provider_version_id=provider_version_id, input_digest=input_digest,
                    attempt_identity=attempt_identity, fencing_token=fencing_token,
                )
            if isinstance(exc, StorageBackendError):
                raise
            raise StorageBackendError("登记远程执行失败", error=str(exc)) from exc
        return self.require(scope=scope, execution_id=execution_id), True

    def _require_active_unified_attempt(
        self, conn: Any, *, scope: ResourceScope, run_id: str,
        attempt_id: str, fencing_token: int,
    ) -> None:
        """Serialize remote submission with stale-attempt lease recovery.

        Legacy callers without a unified Attempt remain supported. When a unified
        Attempt exists, its exact fence, active worker session, and unreleased
        resource lease are mandatory before writing the durable remote marker.
        Recovery locks this same Attempt first, so it cannot release a pre-submit
        lease while a late provider request is being committed.
        """
        attempt = self._db.fetch_one(
            conn,
            "SELECT run_id,job_id,scope_key,session_id,fencing_token,revoked_at,"
            "(expires_at>UTC_TIMESTAMP(6)) AS attempt_active "
            "FROM platform_unified_attempt_leases WHERE attempt_id=%s FOR UPDATE",
            (attempt_id,),
        )
        if attempt is None:
            return
        if (attempt["run_id"] != run_id or attempt["scope_key"] != scope.scope_key
                or int(attempt["fencing_token"]) != fencing_token
                or attempt["revoked_at"] is not None or attempt["attempt_active"] not in (1, True)):
            raise ConflictError("remote submission requires the current unified Attempt authority",
                                run_id=run_id, attempt_id=attempt_id, fencing_token=fencing_token)
        session = self._db.fetch_one(
            conn,
            "SELECT session_id FROM platform_unified_worker_sessions "
            "WHERE scope_key=%s AND session_id=%s AND expires_at>UTC_TIMESTAMP(6)",
            (scope.scope_key, attempt["session_id"]),
        )
        if session is None:
            raise ConflictError("remote submission worker session is no longer active",
                                run_id=run_id, attempt_id=attempt_id)
        job_attempt = self._db.fetch_one(
            conn,
            "SELECT attempt,state FROM platform_attempts WHERE attempt_id=%s AND job_id=%s "
            "AND fencing_token=%s FOR UPDATE",
            (attempt_id, attempt["job_id"], fencing_token),
        )
        if job_attempt is None or job_attempt["state"] != "RUNNING":
            raise ConflictError("remote submission requires a running unified Attempt",
                                run_id=run_id, attempt_id=attempt_id)
        resource = self._db.fetch_one(
            conn,
            "SELECT released_at FROM platform_resource_leases WHERE scope_key=%s AND job_id=%s "
            "AND attempt=%s AND fencing_token=%s FOR UPDATE",
            (scope.scope_key, attempt["job_id"], job_attempt["attempt"], fencing_token),
        )
        if resource is None or resource["released_at"] is not None:
            raise ConflictError("remote submission resource lease is no longer active",
                                run_id=run_id, attempt_id=attempt_id)

    def _replay_attempt(
        self,
        *,
        scope: ResourceScope,
        attempt_id: str,
        provider_version_id: str,
        input_digest: str,
        attempt_identity: str,
        fencing_token: int,
    ) -> tuple[RemoteExecutionRecord, bool]:
        """唯一键撞车后的读回：身份相同才算重放，不同就是有人冒充这次 attempt。"""

        existing = self.find_by_attempt(scope=scope, attempt_id=attempt_id)
        if existing is None:
            raise ConflictError("该 attempt 的远程执行登记在别的作用域下", attempt_id=attempt_id)
        if existing.provider_version_id != provider_version_id:
            raise ConflictError(
                "该 attempt 已绑定到别的 provider 版本，不能改投",
                attempt_id=attempt_id, provider_version_id=existing.provider_version_id,
            )
        if existing.input_digest != input_digest or existing.attempt_identity != attempt_identity:
            raise ArtifactIntegrityError(
                "该 attempt 的输入或身份与已登记执行不一致", attempt_id=attempt_id
            )
        if existing.fencing_token != fencing_token:
            raise ConflictError(
                "该 attempt 已由当前 fence 登记，传入的 fence 已过期",
                attempt_id=attempt_id, fencing_token=existing.fencing_token,
            )
        return existing, False

    def attach_job(
        self,
        *,
        scope: ResourceScope,
        execution_id: str,
        remote_job_id: str,
        fencing_token: int,
        now: datetime,
    ) -> RemoteExecutionRecord:
        """回写 ``remote_job_id``：只写一次；同值幂等，异值冲突。"""

        job = _require_ident(remote_job_id, label="remote_job_id", limit=191)
        moment = _aware(now)
        with self._db.transaction() as conn:
            row = self._fetch_execution_for_update(conn, scope=scope, execution_id=execution_id)
            current = _execution(row, scope)
            if current.fencing_token != fencing_token:
                raise ConflictError("fence 已失效，拒绝回写作业身份",
                                    fencing_token=current.fencing_token)
            if current.terminal:
                raise ConflictError("执行已终结，不再改写作业身份", state=current.state.value)
            held = current.remote_job_id
            if held is not None:
                if held != job:
                    raise ConflictError("该执行已绑定别的远程作业", remote_job_id=held)
                return current
            changed = self._db.execute(
                conn,
                "UPDATE platform_remote_executions SET remote_job_id=%s,updated_at=%s "
                "WHERE execution_id=%s AND scope_key=%s AND fencing_token=%s "
                "AND remote_job_id IS NULL",
                (job, _naive(moment), execution_id, scope.scope_key, fencing_token),
            )
            if not changed:
                raise ConflictError("回写作业身份失败，执行行已被并发修改",
                                    execution_id=execution_id)
        return self.require(scope=scope, execution_id=execution_id)

    def advance(
        self,
        *,
        scope: ResourceScope,
        execution_id: str,
        state: ExecutionState,
        fencing_token: int,
        outcome: AdapterStatus | None = None,
        result_digest: str | None = None,
        now: datetime,
    ) -> RemoteExecutionRecord:
        """推进状态机；进入终态时一次性写入并释放租约。"""

        digest = None if result_digest is None else _require_digest(result_digest,
                                                                    label="result_digest")
        moment = _aware(now)
        with self._db.transaction() as conn:
            row = self._fetch_execution_for_update(conn, scope=scope, execution_id=execution_id)
            current = _execution(row, scope)
            if current.fencing_token != fencing_token:
                raise ConflictError("fence 已失效，迟到的 Worker 不能改写执行状态",
                                    fencing_token=current.fencing_token)
            if current.state is state and current.outcome_code is outcome \
                    and current.result_digest == digest:
                return current
            if current.terminal:
                raise ConflictError(
                    "执行已进入终态，迟到结论只能另开回执",
                    state=current.state.value, target=state.value,
                )
            if not state_allows(current.state, state):
                raise ConflictError("不允许的状态迁移", source=current.state.value,
                                    target=state.value)
            if state is ExecutionState.SUCCEEDED:
                if current.remote_job_id is None:
                    raise InvalidRequestError("没有远程作业身份，不能声称执行成功")
                if digest is None or outcome is not AdapterStatus.OK:
                    raise InvalidRequestError("成功必须带结果摘要且结论为 ok")
            self._db.execute(
                conn,
                "UPDATE platform_remote_executions SET state=%s,outcome_code=%s,"
                "result_digest=%s,updated_at=%s,finished_at=%s "
                "WHERE execution_id=%s AND scope_key=%s AND fencing_token=%s",
                (state.value, None if outcome is None else outcome.value, digest,
                 _naive(moment), _naive(moment) if state in TERMINAL_STATES else None,
                 execution_id, scope.scope_key, fencing_token),
            )
            if state in TERMINAL_STATES:
                # 收尾即释放：让原持有者的下一次心跳自然失败，而不是干等超时。
                self._db.execute(
                    conn,
                    "UPDATE platform_execution_leases SET state=%s,released_at=%s "
                    "WHERE execution_id=%s AND scope_key=%s AND state=%s",
                    (LeaseState.RELEASED.value, _naive(moment), execution_id, scope.scope_key,
                     LeaseState.HELD.value),
                )
        return self.require(scope=scope, execution_id=execution_id)

    def append_receipt(
        self,
        *,
        scope: ResourceScope,
        execution_id: str,
        receipt: ExecutionReceipt,
        request_digest: str,
        response_digest: str,
        actor: str,
    ) -> ExecutionReceiptRow:
        """追加一条不可变回执；``seq`` 在锁住父行后取 max+1。"""

        if container_execution_id(receipt) is not None:
            raise InvalidRequestError("本地容器回执不落远程执行表，请走容器台账")
        if not isinstance(receipt, RemoteProviderReceipt):
            raise InvalidRequestError("不受支持的执行回执形状")
        for name, value in (("request_digest", request_digest),
                            ("response_digest", response_digest)):
            _require_digest(value, label=name)
        payload = receipt_payload(receipt)
        checksum = receipt_row_digest(payload)
        receipt_id = uuid4().hex
        seq = 0
        try:
            with self._db.transaction() as conn:
                row = self._fetch_execution_for_update(conn, scope=scope,
                                                       execution_id=execution_id)
                parent = _execution(row, scope)
                self._guard_parent(parent, receipt)
                counter = self._db.fetch_one(
                    conn,
                    "SELECT COALESCE(MAX(seq), 0) AS last_seq FROM platform_execution_receipts "
                    "WHERE execution_id=%s",
                    (execution_id,),
                )
                seq = 1 + int((counter or {}).get("last_seq") or 0)
                self._db.execute(
                    conn,
                    "INSERT INTO platform_execution_receipts "
                    "(receipt_id,scope_key,execution_id,run_id,stage_id,kind,transport,seq,"
                    "request_digest,response_digest,outcome,remote_job_id,payload_json,"
                    "payload_checksum,actor,occurred_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (receipt_id, scope.scope_key, execution_id, parent.run_id, parent.stage_id,
                     receipt.kind, receipt.transport, seq, request_digest, response_digest,
                     receipt.outcome.value, receipt.remote_job_id, _dump(payload), checksum,
                     actor or "system", _aware(receipt.occurred_at)),
                )
        except (pymysql.err.IntegrityError, StorageBackendError) as exc:
            if _is_duplicate(exc):
                raise ConflictError("回执序号冲突，请重试", execution_id=execution_id) from exc
            if isinstance(exc, StorageBackendError):
                raise
            raise StorageBackendError("追加执行回执失败", error=str(exc)) from exc
        created = self.find_receipt(scope=scope, execution_id=execution_id, seq=seq)
        if created is None:  # pragma: no cover - 同事务写入必然可见
            raise ArtifactIntegrityError("执行回执写入后不可见")
        return created

    def _guard_parent(self, parent: RemoteExecutionRecord, receipt: RemoteProviderReceipt) -> None:
        """回执必须挂在自己那条执行上：跨执行、跨作业、跨输入的引用一律拒绝。"""

        if receipt.execution_id != parent.execution_id:
            raise InvalidRequestError("回执引用的执行与父行不符")
        if receipt.provider_version_id != parent.provider_version_id:
            raise ArtifactIntegrityError("回执的 provider 版本与执行行不一致")
        if receipt.input_digest != parent.input_digest:
            raise ArtifactIntegrityError("回执的输入摘要与执行行不一致")
        if parent.remote_job_id is not None and receipt.remote_job_id != parent.remote_job_id:
            raise ConflictError("回执指向别的远程作业", remote_job_id=parent.remote_job_id)
        if parent.remote_job_id is None and receipt.kind not in {"submit", "recover"}:
            raise ConflictError(
                "执行还没拿到远程作业身份，只能先登记 submit/recover 回执",
                kind=receipt.kind,
            )

    # ---------------------------------------------------------------- 租约

    def acquire_lease(
        self,
        *,
        scope: ResourceScope,
        execution_id: str,
        worker_id: str,
        session_id: str,
        expected_fence: int | None = None,
        ttl_s: int = DEFAULT_LEASE_TTL_S,
        now: datetime,
    ) -> ExecutionLease:
        """拿到「谁来收尾这个远程作业」的排他权。

        规则：无租约 → 直接持有；同一会话 → 原地续期不涨 fence；他人持有且未过期 →
        冲突；他人已过期或已释放 → 接管并把执行行的 fence 加一，旧持有者随后的
        ``advance`` / ``heartbeat`` 全部失败。
        """

        if ttl_s < 1:
            raise InvalidRequestError("ttl_s 必须为正")
        worker = _require_ident(worker_id, label="worker_id", limit=191)
        session = _require_ident(session_id, label="session_id", limit=32)
        moment = _aware(now)
        with self._db.transaction() as conn:
            row = self._fetch_execution_for_update(conn, scope=scope, execution_id=execution_id)
            current = _execution(row, scope)
            if current.terminal:
                raise ConflictError("执行已终结，无需租约", state=current.state.value)
            if expected_fence is not None and expected_fence != current.fencing_token:
                raise ConflictError("观察到的 fence 已过期",
                                    fencing_token=current.fencing_token)
            lease = self._fetch_lease_for_update(conn, scope=scope, execution_id=execution_id)
            fencing = current.fencing_token
            if lease is not None and lease.session_id != session:
                if lease.state is LeaseState.HELD and lease.expires_at > moment:
                    raise ConflictError("该远程执行正由其他会话收尾", worker_id=lease.worker_id)
                fencing = current.fencing_token + 1
                self._bump_fence(conn, scope=scope, execution_id=execution_id,
                                 fencing_token=current.fencing_token, next_token=fencing,
                                 now=moment)
            self._upsert_lease(conn, scope=scope, record=current, worker_id=worker,
                               session_id=session, fencing=fencing, now=moment, ttl_s=ttl_s)
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn,
                f"SELECT {_EXECUTION_COLUMNS} FROM platform_remote_executions "
                "WHERE execution_id=%s AND scope_key=%s",
                (execution_id, scope.scope_key),
            )
        record = None if row is None else _execution(row, scope)
        leased = self.get_lease(scope=scope, execution_id=execution_id)
        if leased is None or record is None:  # pragma: no cover - 同事务写入必然可见
            raise ArtifactIntegrityError("执行租约写入后不可见")
        if leased.fencing_token != record.fencing_token:  # pragma: no cover - 只可能被并发插队
            raise ConflictError("fence 在本次接管期间又被推进", fencing_token=record.fencing_token)
        return leased

    def heartbeat_lease(
        self,
        *,
        scope: ResourceScope,
        execution_id: str,
        session_id: str,
        fencing_token: int,
        ttl_s: int = DEFAULT_LEASE_TTL_S,
        now: datetime,
    ) -> ExecutionLease:
        """续约；会话或 fence 已不是当前持有者时明确失败，不静默续命。"""

        if ttl_s < 1:
            raise InvalidRequestError("ttl_s 必须为正")
        moment = _aware(now)
        with self._db.transaction() as conn:
            changed = self._db.execute(
                conn,
                "UPDATE platform_execution_leases SET state=%s,heartbeat_at=%s,expires_at=%s "
                "WHERE execution_id=%s AND scope_key=%s AND session_id=%s AND fencing_token=%s "
                "AND state=%s",
                (LeaseState.HELD.value, _naive(moment),
                 _naive(moment + timedelta(seconds=ttl_s)), execution_id, scope.scope_key,
                 session_id, fencing_token, LeaseState.HELD.value),
            )
            if not changed:
                raise ConflictError("租约已不属于该会话", execution_id=execution_id,
                                    session_id=session_id)
        lease = self.get_lease(scope=scope, execution_id=execution_id)
        if lease is None:  # pragma: no cover
            raise ArtifactIntegrityError("执行租约不存在")
        return lease

    def release_lease(
        self,
        *,
        scope: ResourceScope,
        execution_id: str,
        session_id: str,
        fencing_token: int,
        state: LeaseState = LeaseState.RELEASED,
        now: datetime,
    ) -> ExecutionLease:
        """主动放手；同一会话重复释放幂等，替别人放手一律拒绝。"""

        if state not in {LeaseState.RELEASED, LeaseState.EXPIRED}:
            raise InvalidRequestError("释放租约只能落到 released/expired")
        moment = _aware(now)
        with self._db.transaction() as conn:
            row = self._fetch_execution_for_update(conn, scope=scope, execution_id=execution_id)
            current = _execution(row, scope)
            if current.fencing_token != fencing_token:
                raise ConflictError("fence 已失效，不能替别人释放租约",
                                    fencing_token=current.fencing_token)
            changed = self._db.execute(
                conn,
                "UPDATE platform_execution_leases SET state=%s,released_at=%s "
                "WHERE execution_id=%s AND scope_key=%s AND session_id=%s AND state=%s",
                (state.value, _naive(moment), execution_id, scope.scope_key, session_id,
                 LeaseState.HELD.value),
            )
            if not changed:
                existing = self._fetch_lease_for_update(conn, scope=scope,
                                                        execution_id=execution_id)
                if existing is None or existing.session_id != session_id \
                        or existing.state is LeaseState.HELD:
                    raise ConflictError("租约不在此会话手中", execution_id=execution_id)
                return existing
        lease = self.get_lease(scope=scope, execution_id=execution_id)
        if lease is None:  # pragma: no cover
            raise ArtifactIntegrityError("执行租约不存在")
        return lease

    def expire_leases(self, *, scope: ResourceScope, now: datetime) -> int:
        """把过期仍标记 held 的租约判为 expired；返回条数。"""

        moment = _aware(now)
        with self._db.transaction() as conn:
            rows = self._db.fetch_all(
                conn,
                "SELECT execution_id FROM platform_execution_leases "
                "WHERE scope_key=%s AND state=%s AND expires_at <= %s",
                (scope.scope_key, LeaseState.HELD.value, _naive(moment)),
            )
            for row in rows:
                self._db.execute(
                    conn,
                    "UPDATE platform_execution_leases SET state=%s WHERE execution_id=%s "
                    "AND state=%s",
                    (LeaseState.EXPIRED.value, row["execution_id"], LeaseState.HELD.value),
                )
        return len(rows)

    # ---------------------------------------------------------------- 内部

    def _fetch_execution_for_update(
        self, conn: Any, *, scope: ResourceScope, execution_id: str
    ) -> dict[str, Any]:
        row = self._db.fetch_one(
            conn,
            f"SELECT {_EXECUTION_COLUMNS} FROM platform_remote_executions "
            "WHERE execution_id=%s AND scope_key=%s FOR UPDATE",
            (execution_id, scope.scope_key),
        )
        if row is None:
            raise ResourceNotFoundError("远程执行不存在", execution_id=execution_id)
        return row

    def _fetch_lease_for_update(
        self, conn: Any, *, scope: ResourceScope, execution_id: str
    ) -> ExecutionLease | None:
        row = self._db.fetch_one(
            conn,
            f"SELECT {_LEASE_COLUMNS} FROM platform_execution_leases "
            "WHERE execution_id=%s AND scope_key=%s FOR UPDATE",
            (execution_id, scope.scope_key),
        )
        return None if row is None else _lease(row, scope)

    def _bump_fence(
        self, conn: Any, *, scope: ResourceScope, execution_id: str, fencing_token: int,
        next_token: int, now: datetime,
    ) -> None:
        changed = self._db.execute(
            conn,
            "UPDATE platform_remote_executions SET fencing_token=%s,updated_at=%s "
            "WHERE execution_id=%s AND scope_key=%s AND fencing_token=%s",
            (next_token, _naive(now), execution_id, scope.scope_key, fencing_token),
        )
        if not changed:  # pragma: no cover - 行已 FOR UPDATE，不该被别人改
            raise ConflictError("接管时 fence 已被并发推进", execution_id=execution_id)

    def _upsert_lease(
        self, conn: Any, *, scope: ResourceScope, record: RemoteExecutionRecord,
        worker_id: str, session_id: str, fencing: int, now: datetime, ttl_s: int,
    ) -> None:
        self._db.execute(
            conn,
            "INSERT INTO platform_execution_leases "
            "(execution_id,scope_key,run_id,stage_id,attempt_id,worker_id,session_id,"
            "fencing_token,state,heartbeat_at,expires_at,released_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'held',%s,%s,NULL) "
            "ON DUPLICATE KEY UPDATE worker_id=VALUES(worker_id),session_id=VALUES(session_id),"
            "fencing_token=VALUES(fencing_token),state='held',heartbeat_at=VALUES(heartbeat_at),"
            "expires_at=VALUES(expires_at),released_at=NULL",
            (record.execution_id, scope.scope_key, record.run_id, record.stage_id,
             record.attempt_id, worker_id, session_id, fencing, _naive(now),
             _naive(now + timedelta(seconds=ttl_s))),
        )


def _hint_for(record: RemoteExecutionRecord) -> ReconcileHint:
    if record.remote_job_id is None:
        return ReconcileHint(
            execution=record, action="reconcile",
            reason="尚无远程作业身份，必须按幂等键回查后再决定是否提交",
        )
    if record.state is ExecutionState.COLLECTING:
        return ReconcileHint(execution=record, action="collect",
                             reason="已进入收集阶段，继续取回证据")
    return ReconcileHint(execution=record, action="query", reason="先查作业当前状态")


__all__ = ["DEFAULT_LEASE_TTL_S", "OPEN_STATES", "RemoteExecutionStore"]
