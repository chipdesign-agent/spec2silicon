"""IDE 操作的持久化幂等回执；必须与业务写入共用事务，不存正文或凭据。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pymysql.err import IntegrityError

from app.errors import ArtifactIntegrityError, ConflictError, InvalidRequestError
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import PlatformDatabase

MAX_RECEIPT_BYTES = 16 * 1024


@dataclass(frozen=True)
class IdeOperation:
    scope_key: str
    actor: str
    operation: str
    key_digest: str
    request_checksum: str

    @classmethod
    def bind(cls, *, scope_key: str, actor: str, operation: str, resource: str,
             key: str, request: dict) -> IdeOperation:
        if not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", key):
            raise InvalidRequestError("需要合法的 Idempotency-Key")
        if not (0 < len(scope_key) <= 191 and 0 < len(actor) <= 191
                and re.fullmatch(r"[a-z_]{1,64}", operation) and 0 < len(resource) <= 240):
            raise InvalidRequestError("操作必须绑定 scope、actor、类型和资源")
        context = {"schema": 1, "scope": scope_key, "actor": actor, "operation": operation, "resource": resource}
        return cls(scope_key, actor, operation, text_bundle_digest({**context, "key": key}),
                   text_bundle_digest({**context, "request": request}))

    def lookup_values(self) -> tuple[str, ...]:
        return self.scope_key, self.actor, self.operation, self.key_digest


class IdeOperationStore:
    """调用方先锁定对应业务资源，再 lookup/insert；不在此处开启嵌套事务。"""

    def __init__(self, database: PlatformDatabase) -> None:
        self.database = database

    def read(self, operation: IdeOperation) -> dict | None:
        with self.database.connection() as conn:
            return self.lookup(conn, operation)

    def lookup(self, conn: Any, operation: IdeOperation) -> dict | None:
        row = self.database.fetch_one(
            conn, "SELECT request_checksum,result_json,result_checksum FROM platform_ide_operations "
            "WHERE scope_key=%s AND actor=%s AND operation=%s AND key_digest=%s", operation.lookup_values(),
        )
        if row is None:
            return None
        if row["request_checksum"] != operation.request_checksum:
            raise ConflictError("幂等键已用于不同请求")
        try:
            raw = row["result_json"]
            if len(raw.encode("utf-8")) > MAX_RECEIPT_BYTES:
                raise ValueError("回执超过安全上限")
            result = json.loads(raw)
            if not isinstance(result, dict) or text_bundle_digest(result) != row["result_checksum"]:
                raise ValueError("回执摘要不匹配")
        except (ValueError, TypeError, AttributeError) as exc:
            raise ArtifactIntegrityError("操作回执完整性校验失败") from exc
        return result

    def insert(self, conn: Any, operation: IdeOperation, result: dict, now: datetime) -> None:
        raw = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        if len(raw.encode("utf-8")) > MAX_RECEIPT_BYTES:
            raise InvalidRequestError("操作回执只能保存有界身份与版本摘要")
        self.database.execute(
            conn, "INSERT INTO platform_ide_operations "
            "(scope_key,actor,operation,key_digest,request_checksum,result_json,result_checksum,created_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (*operation.lookup_values(), operation.request_checksum, raw, text_bundle_digest(result),
             now.replace(tzinfo=None)),
        )

    def insert_once(self, operation: IdeOperation, result: dict, now: datetime) -> bool:
        """无外层业务锁的回执写入：同键并发时丢弃本批结果并返回 False（先到者为准）。

        仅吞主键冲突；其余完整性错误原样上抛。业务操作本身必须可重入。
        """

        try:
            with self.database.transaction() as conn:
                self.insert(conn, operation, result, now)
        except IntegrityError as exc:
            if not exc.args or exc.args[0] != 1062:
                raise
            return False
        return True
