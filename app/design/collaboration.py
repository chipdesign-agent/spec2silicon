"""Design-scoped checkouts and evidence-bound review history."""
from __future__ import annotations

import json
from contextvars import ContextVar
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.errors import AccessDeniedError, ConflictError, InvalidRequestError, ResourceNotFoundError
from app.persistence.identity_store import MySQLDirectory
from app.security.authorization import Action, AuditEvent, AuditOutcome, AuthorizationService
from app.security.identity import Principal, PrincipalKind
from app.security.scope import ResourceScope, Role
from app.tools.eda.physical_changes import Box

checkout_header: ContextVar[str] = ContextVar("checkout_header", default="")


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    op: Literal["acquire", "renew", "release", "force", "open", "comment", "start",
                "submit", "approve", "block", "retest", "waive", "reopen"]
    issue_id: str | None = Field(None, pattern=r"^[a-f0-9]{32}$")
    version: int | None = Field(None, ge=1)
    text: str = Field("", max_length=2000)
    run_id: str | None = Field(None, pattern=r"^[a-f0-9]{32}$")
    artifact: Literal["6_final.def", "6_final.gds"] = "6_final.def"
    checksum: str | None = Field(None, pattern=r"^sha256:[a-f0-9]{64}$")
    bbox_dbu: Box | None = None
    net: str | None = Field(None, max_length=256)
    instance: str | None = Field(None, max_length=256)
    violation: str | None = Field(None, max_length=256)


TRANSITIONS = {
    "start": ({"open"}, "in_progress", "pending"),
    "submit": ({"in_progress"}, "pending_verify", "pending"),
    "approve": ({"pending_verify"}, "closed", "approved"),
    "block": ({"pending_verify"}, "in_progress", "blocked"),
    "retest": ({"pending_verify"}, "in_progress", "retest"),
    "waive": ({"pending_verify"}, "waived", "waived"),
    "reopen": ({"closed", "waived"}, "open", "pending"),
}


def lease_row(db: Any, conn: Any, key: tuple[str, str]) -> dict | None:
    return db.fetch_one(conn, "SELECT holder,lease_id,fence,GREATEST(0,TIMESTAMPDIFF(MICROSECOND,"
                        "UTC_TIMESTAMP(6),expires_at)) AS remaining FROM design_checkouts "
                        "WHERE scope_key=%s AND design_id=%s FOR UPDATE", key)


def owns(row: dict | None, actor: str) -> bool:
    return bool(row and row["holder"] == actor and (row["remaining"] or 0) > 0
                and checkout_header.get() == row["lease_id"])


def require_checkout(db: Any, conn: Any, scope: ResourceScope, design_id: str, actor: str) -> None:
    # Caller already holds the platform_designs row. First checkout opts the design in.
    row = lease_row(db, conn, (scope.scope_key, design_id))
    if row and not owns(row, actor):
        raise ConflictError("请先获取当前设计的编辑锁", reason="CHECKOUT_REQUIRED")


def permissions(principal: Principal, scope: ResourceScope) -> dict[str, bool]:
    direct = principal.role_bound_at(scope)
    user = principal.kind == PrincipalKind.USER
    owner = user and scope.owner == principal.subject
    admin = user and principal.has_role(scope, Role.PROJECT_ADMIN)
    edit = owner or direct == Role.DEVELOPER
    return dict(edit=edit, review=user and (edit or direct == Role.AUDITOR or admin),
                decide=owner or admin or (user and direct == Role.AUDITOR), force=owner or admin)


def transition(doc: dict, cmd: Command, actor: str, rights: dict, evidence: dict | None) -> None:
    if not rights["review"]:
        raise AccessDeniedError("无评审权限")
    if cmd.op == "comment":
        if not cmd.text:
            raise InvalidRequestError("请输入留言")
        return
    if cmd.op not in TRANSITIONS or doc["state"] not in TRANSITIONS[cmd.op][0]:
        raise ConflictError("工单状态不允许此操作")
    if cmd.op == "submit":
        if not rights["edit"]:
            raise AccessDeniedError("需要设计修改权限")
        if not evidence or evidence["run_id"] == doc["anchor"]["run_id"]:
            raise InvalidRequestError("请选择不同的候选运行")
        doc.update(candidate=evidence, submitted_by=actor)
    elif cmd.op == "start":
        doc["assignee"] = actor
    else:
        if not rights["decide"]:
            raise AccessDeniedError("需要评审决策权限")
        if cmd.op in {"approve", "waive"} and actor in {doc["submitted_by"], doc["candidate"]["requested_by"]}:
            raise AccessDeniedError("不能审批自己提交或执行的修改")
        if cmd.op in {"waive", "block", "retest", "reopen"} and not cmd.text:
            raise InvalidRequestError("请填写原因")
    _, doc["state"], doc["gate"] = TRANSITIONS[cmd.op]


class Collaboration:
    def __init__(self, db: Any, manager: Any):
        self.db = db
        self.manager = manager

    def evidence(self, scope: ResourceScope, design: str, cmd: Command) -> dict:
        if not self.manager or not cmd.run_id:
            raise InvalidRequestError("需要 ORFS 运行")
        run = self.manager.get_run(scope=scope, run_id=cmd.run_id)
        if not run or run.design_id != design or not run.report:
            raise ResourceNotFoundError("未找到此设计的版图报告")
        ref = run.report.artifacts.get(cmd.artifact)
        if not ref or (cmd.op == "open" and ref.checksum != cmd.checksum):
            raise ConflictError("归档版图缺失或摘要不匹配")
        if cmd.op == "submit" and run.status != "succeeded":
            raise ConflictError("候选运行尚未成功")
        return dict(run_id=run.run_id, revision_id=run.revision_id, checksum=ref.checksum,
                    artifact=cmd.artifact, artifact_version=ref.version, requested_by=run.requested_by)

    def apply(self, scope: ResourceScope, design: str, principal: Principal, cmd: Command | None,
              request_id: str) -> dict:
        db, actor, key = self.db, principal.subject, (scope.scope_key, design)
        evidence = self.evidence(scope, design, cmd) if cmd and cmd.op in {"open", "submit"} else None
        with db.transaction() as conn:
            directory = MySQLDirectory(db, connection=conn)
            if principal.kind == PrincipalKind.USER:
                db.fetch_all(conn, "SELECT role FROM platform_memberships WHERE subject=%s FOR UPDATE", (actor,))
                principal = principal.model_copy(update={"bindings": directory.bindings_for(actor)})
            auth = AuthorizationService(directory)
            auth.authorize(principal, scope, Action.VIEW_DESIGN)
            rights = permissions(principal, scope)
            if not db.fetch_one(conn, "SELECT design_id FROM platform_designs WHERE scope_key=%s "
                                "AND design_id=%s AND status='active' FOR UPDATE", key):
                raise ResourceNotFoundError("设计不可用")
            row = lease_row(db, conn, key)
            previous_holder = row["holder"] if row else None
            if cmd:
                if cmd.op in {"acquire", "renew", "release", "force"}:
                    if cmd.op != "force":
                        auth.authorize(principal, scope, Action.EDIT_DESIGN)
                    self.checkout(conn, key, actor, cmd, row, rights)
                    row = lease_row(db, conn, key)
                    detail = {"fence": row["fence"], "previous_holder": previous_holder,
                              "reason": cmd.text if cmd.op == "force" else ""}
                else:
                    if not rights["review"]:
                        raise AccessDeniedError("无评审权限")
                    detail = self.issue(conn, key, actor, cmd, rights, evidence)
                directory.record_audit(AuditEvent(subject=actor, scope=scope, action=Action.COLLABORATE,
                    outcome=AuditOutcome.ALLOWED, target_type="design", target_id=design,
                    request_id=request_id, reason=cmd.op, context={"operation": cmd.op, **detail}))
            active = bool(row and (row["remaining"] or 0) > 0)
            mine = owns(row, actor) or bool(cmd and cmd.op == "acquire")
            issues = db.fetch_all(conn, "SELECT document_json FROM design_review_issues WHERE scope_key=%s "
                                  "AND design_id=%s ORDER BY updated_at DESC LIMIT 100", key)
            return dict(rights=rights, managed=row is not None, generation=row["fence"] if row else 0, holder=row["holder"] if active else None,
                        seconds=int(row["remaining"] / 1000000) if active else 0,
                        fence=row["lease_id"] if mine and row else None,
                        issues=[json.loads(item["document_json"]) for item in issues])

    def checkout(self, conn: Any, key: tuple, actor: str, cmd: Command, row: dict | None, rights: dict) -> None:
        if cmd.op == "acquire":
            if row and (row["remaining"] or 0) > 0:
                raise ConflictError("已有编辑者")
            self.db.execute(conn, "INSERT INTO design_checkouts VALUES (%s,%s,%s,1,UTC_TIMESTAMP(6)+INTERVAL 15 MINUTE,%s) "
                            "ON DUPLICATE KEY UPDATE holder=%s,lease_id=VALUES(lease_id),fence=fence+1,"
                            "expires_at=UTC_TIMESTAMP(6)+INTERVAL 15 MINUTE", (*key, actor, uuid4().hex, actor))
            return
        if cmd.op == "force":
            if not rights["force"] or not cmd.text:
                raise AccessDeniedError("强制解锁需要管理权限和原因")
            if not row or not row["holder"] or cmd.version != row["fence"]:
                raise ConflictError("锁已变化")
        elif not owns(row, actor):
            raise ConflictError("编辑锁已失效")
        update = ("expires_at=UTC_TIMESTAMP(6)+INTERVAL 15 MINUTE" if cmd.op == "renew"
                  else "holder=NULL,expires_at=NULL,fence=fence+1")
        self.db.execute(conn, f"UPDATE design_checkouts SET {update} WHERE scope_key=%s AND design_id=%s", key)

    def issue(self, conn: Any, key: tuple, actor: str, cmd: Command, rights: dict, evidence: dict | None) -> dict:
        issue = uuid4().hex if cmd.op == "open" else cmd.issue_id
        if cmd.op == "open":
            if not cmd.text or not cmd.bbox_dbu or not evidence:
                raise InvalidRequestError("请框选区域并填写工单")
            doc = dict(id=issue, title=cmd.text, creator=actor, state="open", gate="pending",
                       source="human", anchor={**evidence, "bbox_dbu": cmd.bbox_dbu.model_dump(),
                       "net": cmd.net, "instance": cmd.instance, "violation": cmd.violation}, comments=[], version=1)
        else:
            row = self.db.fetch_one(conn, "SELECT document_json,version FROM design_review_issues WHERE scope_key=%s "
                                    "AND design_id=%s AND issue_id=%s FOR UPDATE", (*key, issue))
            if not row or row["version"] != cmd.version:
                raise ConflictError("工单已变化，请刷新")
            doc = json.loads(row["document_json"])
            transition(doc, cmd, actor, rights, evidence)
            doc["version"] += 1
        if cmd.text and cmd.op != "open":
            doc["comments"] = [*doc["comments"][-9:], {"actor": actor, "text": cmd.text}]
        event = dict(op=cmd.op, text=cmd.text, state=doc["state"], gate=doc["gate"], evidence=evidence)
        self.db.execute(conn, "INSERT INTO design_review_events VALUES (%s,%s,%s,%s,UTC_TIMESTAMP(6))",
                        (issue, doc["version"], actor, json.dumps(event)))
        self.db.execute(conn, "INSERT INTO design_review_issues VALUES (%s,%s,%s,%s,%s,UTC_TIMESTAMP(6)) "
                        "ON DUPLICATE KEY UPDATE version=VALUES(version),document_json=VALUES(document_json),"
                        "updated_at=UTC_TIMESTAMP(6)", (*key, issue, doc["version"], json.dumps(doc)))
        return dict(issue_id=issue, version=doc["version"], anchor=doc["anchor"], candidate=doc.get("candidate"),
                    gate=doc["gate"])
