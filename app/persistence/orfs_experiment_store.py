"""Transactional ORFS campaign ledger. Run execution remains in OrfsRunStore."""

from __future__ import annotations

from datetime import UTC
from typing import TYPE_CHECKING

from app.errors import ConflictError, ResourceNotFoundError
from app.security.scope import ResourceScope
from app.tools.eda.orfs_experiments import OrfsExperiment, OrfsPolicy, PromotionDecision

if TYPE_CHECKING:
    from app.persistence.platform_db import PlatformDatabase


class OrfsExperimentStore:
    def __init__(self, database: PlatformDatabase) -> None:
        self.db = database

    def champion(self, scope: ResourceScope, cohort: str) -> OrfsPolicy:
        with self.db.connection() as conn:
            row = self.db.fetch_one(conn, """
                SELECT p.document_json FROM platform_orfs_policy_heads h
                JOIN platform_orfs_policy_versions p ON p.scope_key=h.scope_key AND p.policy_id=h.policy_id
                WHERE h.scope_key=%s AND h.cohort_id=%s
            """, (scope.scope_key, cohort.removeprefix("sha256:")))
        return OrfsPolicy.model_validate_json(row["document_json"]) if row else OrfsPolicy(generator="fixed-neighbors")

    def create(self, plan: OrfsExperiment) -> None:
        key = (plan.scope.scope_key, plan.cohort_digest.removeprefix("sha256:"))
        with self.db.transaction() as conn:
            for policy in (plan.control_policy, plan.challenger_policy):
                self.db.execute(conn, """
                    INSERT INTO platform_orfs_policy_versions (scope_key,policy_id,document_json)
                    VALUES (%s,%s,%s) ON DUPLICATE KEY UPDATE policy_id=policy_id
                """, (key[0], policy.policy_id, policy.model_dump_json()))
            self.db.execute(conn, """
                INSERT INTO platform_orfs_policy_heads (scope_key,cohort_id,policy_id,active_experiment_id)
                VALUES (%s,%s,%s,NULL) ON DUPLICATE KEY UPDATE cohort_id=cohort_id
            """, (*key, plan.control_policy.policy_id))
            acquired = self.db.execute(conn, """
                UPDATE platform_orfs_policy_heads SET active_experiment_id=%s
                WHERE scope_key=%s AND cohort_id=%s AND policy_id=%s AND active_experiment_id IS NULL
            """, (plan.experiment_id, *key, plan.control_policy.policy_id))
            if acquired != 1:
                raise ConflictError("该比较范围已有活动试验，或现行策略已变更")
            previous = self.db.fetch_all(conn, """
                SELECT plan_json FROM platform_orfs_policy_experiments
                WHERE scope_key=%s AND cohort_id=%s
            """, key)
            history = (OrfsExperiment.model_validate_json(row["plan_json"]) for row in previous)
            if any(set((*old.control, *old.challenger)).intersection((*plan.control, *plan.challenger))
                   for old in history):
                raise ConflictError("前一轮试验已占用这些参数")
            self.db.execute(conn, """
                INSERT INTO platform_orfs_policy_experiments
                    (experiment_id,scope_key,cohort_id,state,plan_json,created_at)
                VALUES (%s,%s,%s,'active',%s,%s)
            """, (plan.experiment_id, *key, plan.model_dump_json(),
                  plan.created_at.astimezone(UTC).replace(tzinfo=None)))

    def reserved_utilizations(self, scope: ResourceScope, cohort: str) -> frozenset[int]:
        with self.db.connection() as conn:
            rows = self.db.fetch_all(conn, """
                SELECT plan_json FROM platform_orfs_policy_experiments
                WHERE scope_key=%s AND cohort_id=%s
            """, (scope.scope_key, cohort.removeprefix("sha256:")))
        plans = (OrfsExperiment.model_validate_json(row["plan_json"]) for row in rows)
        return frozenset(value for plan in plans for value in (*plan.control, *plan.challenger))

    def get(self, scope: ResourceScope, experiment_id: str) -> tuple[OrfsExperiment, PromotionDecision | None]:
        with self.db.connection() as conn:
            row = self.db.fetch_one(conn, """
                SELECT plan_json,decision_json FROM platform_orfs_policy_experiments
                WHERE scope_key=%s AND experiment_id=%s
            """, (scope.scope_key, experiment_id))
        if row is None:
            raise ResourceNotFoundError("ORFS 配对试验不存在")
        plan = OrfsExperiment.model_validate_json(row["plan_json"])
        decision = PromotionDecision.model_validate_json(row["decision_json"]) if row["decision_json"] else None
        return plan, decision

    def recent_for_design(self, scope: ResourceScope, design_id: str) -> list[dict]:
        with self.db.connection() as conn:
            return self.db.fetch_all(conn, """
                SELECT experiment_id, state,
                    JSON_UNQUOTE(JSON_EXTRACT(plan_json, '$.revision_id')) AS revision_id,
                    JSON_UNQUOTE(JSON_EXTRACT(plan_json, '$.created_at')) AS created_at
                FROM platform_orfs_policy_experiments
                WHERE scope_key=%s AND JSON_UNQUOTE(JSON_EXTRACT(plan_json, '$.design_id'))=%s
                ORDER BY (state='active') DESC, created_at DESC, experiment_id DESC LIMIT 30
            """, (scope.scope_key, design_id))

    def active(self) -> tuple[OrfsExperiment, ...]:
        with self.db.connection() as conn:
            rows = self.db.fetch_all(conn, """
                SELECT plan_json FROM platform_orfs_policy_experiments
                WHERE state='active' ORDER BY created_at,experiment_id LIMIT 16
            """)
        return tuple(OrfsExperiment.model_validate_json(row["plan_json"]) for row in rows)

    def finish(self, plan: OrfsExperiment, decision: PromotionDecision) -> bool:
        """The decision and compare-and-swap of the default policy commit together."""
        scope = plan.scope.scope_key
        selected = plan.challenger_policy if decision.outcome == "promoted" else plan.control_policy
        with self.db.transaction() as conn:
            updated = self.db.execute(conn, """
                UPDATE platform_orfs_policy_heads SET policy_id=%s,active_experiment_id=NULL
                WHERE scope_key=%s AND cohort_id=%s AND policy_id=%s AND active_experiment_id=%s
            """, (selected.policy_id, scope, plan.cohort_digest.removeprefix("sha256:"),
                  plan.control_policy.policy_id, plan.experiment_id))
            if updated != 1:
                return False
            closed = self.db.execute(conn, """
                UPDATE platform_orfs_policy_experiments SET state='terminal',decision_json=%s
                WHERE scope_key=%s AND experiment_id=%s AND state='active'
            """, (decision.model_dump_json(), scope, plan.experiment_id))
            if closed != 1:
                raise ConflictError("试验状态变化，策略未切换")
            return True
