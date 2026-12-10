"""MySQL 统一回归账本：固定计划、成员、已发布结果与显式基线版本。"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Annotated, Any, Self
from uuid import uuid4

from pydantic import Field, TypeAdapter, model_validator

from app.errors import ArtifactIntegrityError, ConflictError, InvalidRequestError, ResourceNotFoundError
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import PlatformDatabase
from app.regression.unified_evidence import RegressionSample
from app.scheduling.models import ResourceRequest
from app.security.scope import SUBJECT_PATTERN, ResourceScope
from app.storage.artifact_store import sha256_of
from app.workflow.unified.models import Checksum, Contract, LogicalRun, Name, StableId
from app.workflow.unified.profiles import DEFAULT_RESOURCES, MANAGED_WORKFLOWS

Version = Annotated[int, Field(strict=True, ge=1, le=2**31 - 1)]
Generation = Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
_PREFIX = "platform_unified_regression_"
_KEY = re.compile(r"[A-Za-z0-9._:-]{1,128}")


class RegressionCase(Contract):
    case_id: Name
    design_id: StableId
    revision_id: StableId
    profile: Name
    profile_version: Version
    resources: ResourceRequest = DEFAULT_RESOURCES
    accept_clamp: bool = False

    @model_validator(mode="after")
    def registered(self) -> Self:
        if (self.profile, self.profile_version) not in MANAGED_WORKFLOWS:
            raise ValueError("回归用例必须指定已登记的工作流版本")
        return self

    def matches(self, run: LogicalRun) -> bool:
        workflow = MANAGED_WORKFLOWS[(self.profile, self.profile_version)]
        return (run.design_id, run.design_revision_id, run.workflow_id, run.workflow_version,
                run.workflow_sha256, run.spec.runtime_profile, run.spec.runtime_profile_version,
                run.spec.requested_resources) == (
            self.design_id, self.revision_id, self.profile, self.profile_version, workflow.checksum,
            self.profile, self.profile_version, self.resources,
        ) and (self.accept_clamp or run.spec.approved_resources == self.resources)


class SuiteKey(Contract):
    suite_id: Name
    version: Version


class RegressionSuite(SuiteKey):
    cases: tuple[RegressionCase, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def unique_cases(self) -> Self:
        ids = [case.case_id for case in self.cases]
        if len(set(ids)) != len(ids):
            raise ValueError("回归用例标识重复")
        return self

    @property
    def checksum(self) -> str:
        plan = self.model_dump(mode="json")
        plan["cases"].sort(key=lambda case: case["case_id"])
        return text_bundle_digest(plan)


class RegressionBatch(Contract):
    batch_id: StableId
    suite: SuiteKey
    suite_sha256: Checksum
    actor: str
    runs: dict[Name, StableId]


class ResultPin(Contract):
    run_id: StableId
    manifest_version: Generation
    manifest_sha256: Checksum
    evidence_sha256: Checksum

    @classmethod
    def of(cls, sample: RegressionSample) -> Self:
        return cls(run_id=sample.run_id, manifest_version=sample.manifest_version,
                   manifest_sha256=sample.manifest_sha256, evidence_sha256=sample.checksum)


class BaselineKey(Contract):
    baseline_id: Name
    version: Version


class RegressionBaseline(BaselineKey):
    batch_id: StableId
    results: dict[Name, ResultPin]

    @property
    def checksum(self) -> str:
        return text_bundle_digest(self.model_dump(mode="json"))


_PINS = TypeAdapter(dict[Name, ResultPin])


def _scope(scope: ResourceScope, actor: str | None = None) -> tuple[str, str]:
    if not scope.executable or scope.owner is None or (actor is not None and not SUBJECT_PATTERN.fullmatch(actor)):
        raise InvalidRequestError("统一回归须指定完整工作区与有效主体")
    return scope.scope_key, scope.owner


class RegressionLedger:
    def __init__(self, database: PlatformDatabase) -> None:
        database.ensure_unified_schema()
        self._db = database

    def put_suite(self, *, scope: ResourceScope, actor: str, suite: RegressionSuite) -> RegressionSuite:
        key = (*_scope(scope, actor), suite.suite_id, suite.version)
        with self._db.transaction() as conn:
            self._db.execute(
                conn, f"INSERT INTO {_PREFIX}suites (scope_key,owner_subject,suite_id,version,suite_sha256,"
                "created_by,created_at) VALUES (%s,%s,%s,%s,%s,%s,UTC_TIMESTAMP(6)) "
                "ON DUPLICATE KEY UPDATE suite_id=suite_id",
                (*key, suite.checksum, actor),
            )
            row = self._db.fetch_one(conn, f"SELECT suite_sha256 FROM {_PREFIX}suites WHERE scope_key=%s "
                                     "AND owner_subject=%s AND suite_id=%s AND version=%s FOR UPDATE", key)
            if row != {"suite_sha256": suite.checksum}:
                raise ConflictError("指定的回归 Suite 版本已经登记不同计划")
            cases = self._db.fetch_all(conn, f"SELECT case_json FROM {_PREFIX}cases WHERE scope_key=%s "
                                       "AND owner_subject=%s AND suite_id=%s AND suite_version=%s", key)
            if not cases:
                for case in suite.cases:
                    self._db.execute(
                        conn, f"INSERT INTO {_PREFIX}cases (scope_key,owner_subject,suite_id,suite_version,"
                        "case_id,case_json) VALUES (%s,%s,%s,%s,%s,%s)", (*key, case.case_id, case.model_dump_json()),
                    )
            return self._suite(conn, scope, suite)

    def get_suite(self, *, scope: ResourceScope, suite: SuiteKey) -> RegressionSuite:
        with self._db.connection() as conn:
            return self._suite(conn, scope, suite)

    def _suite(self, conn: Any, scope: ResourceScope, suite: SuiteKey) -> RegressionSuite:
        key = (*_scope(scope), suite.suite_id, suite.version)
        row = self._db.fetch_one(conn, f"SELECT suite_sha256 FROM {_PREFIX}suites WHERE scope_key=%s "
                                 "AND owner_subject=%s AND suite_id=%s AND version=%s", key)
        if row is None:
            raise ResourceNotFoundError("指定版本的回归 Suite 不存在")
        cases = self._db.fetch_all(conn, f"SELECT case_id,case_json FROM {_PREFIX}cases WHERE scope_key=%s "
                                   "AND owner_subject=%s AND suite_id=%s AND suite_version=%s ORDER BY case_id", key)
        try:
            stored = RegressionSuite(suite_id=suite.suite_id, version=suite.version,
                                     cases=tuple(RegressionCase.model_validate_json(x["case_json"]) for x in cases))
            if (stored.checksum != row["suite_sha256"]
                    or [c.case_id for c in stored.cases] != [x["case_id"] for x in cases]):
                raise ValueError("回归 Suite 摘要或用例标识不符")
        except ValueError as exc:
            raise ArtifactIntegrityError("回归 Suite 账本无效") from exc
        return stored

    def open_batch(self, *, scope: ResourceScope, actor: str, suite: SuiteKey,
                   idempotency_key: str) -> RegressionBatch:
        scope_key = _scope(scope, actor)
        if not _KEY.fullmatch(idempotency_key):
            raise InvalidRequestError("无效的回归 Batch 幂等键")
        digest = sha256_of(idempotency_key.encode("ascii"))
        with self._db.transaction() as conn:
            plan = self._suite(conn, scope, suite)
            self._db.execute(
                conn, f"INSERT INTO {_PREFIX}batches (batch_id,scope_key,owner_subject,suite_id,suite_version,"
                "suite_sha256,actor,idempotency_sha256,created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,UTC_TIMESTAMP(6)) "
                "ON DUPLICATE KEY UPDATE batch_id=batch_id",
                (uuid4().hex, *scope_key, plan.suite_id, plan.version, plan.checksum, actor, digest),
            )
            row = self._db.fetch_one(
                conn, f"SELECT batch_id FROM {_PREFIX}batches WHERE scope_key=%s AND owner_subject=%s "
                "AND actor=%s AND idempotency_sha256=%s FOR UPDATE", (*scope_key, actor, digest),
            )
            if row is None:
                raise ArtifactIntegrityError("未能定位已登记的回归 Batch")
            batch = self._batch(conn, scope, row["batch_id"])
            if (batch.suite.suite_id, batch.suite.version, batch.suite_sha256) != (
                plan.suite_id, plan.version, plan.checksum,
            ):
                raise ConflictError("回归 Batch 幂等键已用于不同 Suite 版本")
            return batch

    def get_batch(self, *, scope: ResourceScope, batch_id: str) -> RegressionBatch:
        with self._db.connection() as conn:
            return self._batch(conn, scope, batch_id)

    def list_batches(self, *, scope: ResourceScope, limit: int = 20) -> tuple[RegressionBatch, ...]:
        if not 1 <= limit <= 50:
            raise InvalidRequestError("回归 Batch 列表超过预算")
        with self._db.connection() as conn:
            rows = self._db.fetch_all(conn, f"SELECT batch_id FROM {_PREFIX}batches WHERE scope_key=%s "
                                      "AND owner_subject=%s ORDER BY created_at DESC,batch_id DESC LIMIT %s",
                                      (*_scope(scope), limit))
            return tuple(self._batch(conn, scope, row["batch_id"]) for row in rows)

    def _batch(self, conn: Any, scope: ResourceScope, batch_id: str, *, lock: bool = False) -> RegressionBatch:
        row = self._db.fetch_one(conn, f"SELECT * FROM {_PREFIX}batches WHERE scope_key=%s AND owner_subject=%s "
                                 "AND batch_id=%s" + (" FOR UPDATE" if lock else ""), (*_scope(scope), batch_id))
        if row is None:
            raise ResourceNotFoundError("回归 Batch 不存在")
        members = self._db.fetch_all(conn, f"SELECT case_id,run_id FROM {_PREFIX}members WHERE batch_id=%s "
                                     "ORDER BY case_id", (batch_id,))
        batch = RegressionBatch(batch_id=batch_id, actor=row["actor"], suite_sha256=row["suite_sha256"],
                                suite=SuiteKey(suite_id=row["suite_id"], version=row["suite_version"]),
                                runs={item["case_id"]: item["run_id"] for item in members})
        plan = self._suite(conn, scope, batch.suite)
        if plan.checksum != batch.suite_sha256 or set(batch.runs) - {c.case_id for c in plan.cases}:
            raise ArtifactIntegrityError("回归 Batch 成员与固定 Suite 不一致")
        return batch

    def bind_member(self, *, scope: ResourceScope, batch_id: str, case_id: str, run: LogicalRun) -> None:
        with self._db.transaction() as conn:
            batch = self._batch(conn, scope, batch_id, lock=True)
            plan = self._suite(conn, scope, batch.suite)
            case = next((c for c in plan.cases if c.case_id == case_id), None)
            if case is None or run.actor != batch.actor or run.scope != scope or not case.matches(run):
                raise ArtifactIntegrityError("Run 身份与 Batch 用例计划不一致")
            previous = batch.runs.get(case_id)
            if previous is None:
                self._db.execute(conn, f"INSERT INTO {_PREFIX}members (batch_id,case_id,run_id) "
                                 "VALUES (%s,%s,%s)", (batch_id, case_id, run.run_id))
            elif previous != run.run_id:
                raise ConflictError("回归用例已持久关联其他 Run")

    def put_result(self, *, scope: ResourceScope, batch_id: str, case_id: str,
                   sample: RegressionSample) -> ResultPin:
        pin = ResultPin.of(sample)
        with self._db.transaction() as conn:
            batch = self._batch(conn, scope, batch_id, lock=True)
            if batch.runs.get(case_id) != sample.run_id:
                raise ResourceNotFoundError("指定用例没有此 Run")
            manifest = self._db.fetch_one(
                conn, "SELECT JSON_UNQUOTE(JSON_EXTRACT(ref_json,'$.checksum')) AS digest,state "
                "FROM platform_unified_run_manifests WHERE scope_key=%s AND run_id=%s AND generation=%s",
                (scope.scope_key, sample.run_id, sample.manifest_version),
            )
            if manifest != {"digest": sample.manifest_sha256, "state": sample.state}:
                raise ArtifactIntegrityError("回归结果未关联固定的正式 Manifest")
            self._db.execute(
                conn, f"INSERT INTO {_PREFIX}results (batch_id,case_id,run_id,manifest_version,manifest_sha256,"
                "evidence_sha256,evidence_json,recorded_at) VALUES (%s,%s,%s,%s,%s,%s,%s,UTC_TIMESTAMP(6)) "
                "ON DUPLICATE KEY UPDATE case_id=case_id",
                (batch_id, case_id, pin.run_id, pin.manifest_version, pin.manifest_sha256, pin.evidence_sha256,
                 sample.model_dump_json()),
            )
            if ResultPin.of(self._result(conn, batch, case_id, pin.manifest_version)) != pin:
                raise ConflictError("该 Manifest 版本已保存不同回归证据")
        return pin

    def get_result(self, *, scope: ResourceScope, batch_id: str, case_id: str, version: int) -> RegressionSample:
        with self._db.connection() as conn:
            return self._result(conn, self._batch(conn, scope, batch_id), case_id, version)

    def _result(self, conn: Any, batch: RegressionBatch, case_id: str, version: int) -> RegressionSample:
        row = self._db.fetch_one(conn, f"SELECT * FROM {_PREFIX}results WHERE batch_id=%s AND case_id=%s "
                                 "AND manifest_version=%s", (batch.batch_id, case_id, version))
        if row is None:
            raise ResourceNotFoundError("指定版本的回归结果未登记")
        try:
            sample = RegressionSample.model_validate_json(row["evidence_json"])
            if (sample.run_id, sample.manifest_version, sample.manifest_sha256, sample.checksum) != (
                batch.runs.get(case_id), version, row["manifest_sha256"], row["evidence_sha256"],
            ) or sample.run_id != row["run_id"]:
                raise ValueError("回归证据摘要、身份或版本不符")
        except ValueError as exc:
            raise ArtifactIntegrityError("回归结果账本无效") from exc
        return sample

    def put_baseline(self, *, scope: ResourceScope, actor: str, key: BaselineKey,
                     batch_id: str, versions: Mapping[str, int]) -> RegressionBaseline:
        identity = (*_scope(scope, actor), key.baseline_id, key.version)
        with self._db.transaction() as conn:
            batch = self._batch(conn, scope, batch_id, lock=True)
            suite = self._suite(conn, scope, batch.suite)
            if set(versions) != {c.case_id for c in suite.cases} or versions.keys() != batch.runs.keys():
                raise ConflictError("基线必须显式固定批次全部用例的结果版本")
            pins = {case: ResultPin.of(self._result(conn, batch, case, versions[case])) for case in sorted(versions)}
            baseline = RegressionBaseline(**key.model_dump(), batch_id=batch_id, results=pins)
            self._db.execute(
                conn, f"INSERT INTO {_PREFIX}baselines (scope_key,owner_subject,baseline_id,version,batch_id,"
                "selection_json,selection_sha256,created_by,created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,"
                "UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE baseline_id=baseline_id",
                (*identity, batch_id, _PINS.dump_json(pins).decode("utf-8"), baseline.checksum, actor),
            )
            stored = self._baseline(conn, scope, key)
            if stored != baseline:
                raise ConflictError("该基线版本已固定其他 Manifest 或证据")
            return stored

    def get_baseline(self, *, scope: ResourceScope, key: BaselineKey) -> RegressionBaseline:
        with self._db.connection() as conn:
            return self._baseline(conn, scope, key)

    def _baseline(self, conn: Any, scope: ResourceScope, key: BaselineKey) -> RegressionBaseline:
        row = self._db.fetch_one(conn, f"SELECT * FROM {_PREFIX}baselines WHERE scope_key=%s AND owner_subject=%s "
                                 "AND baseline_id=%s AND version=%s", (*_scope(scope), key.baseline_id, key.version))
        if row is None:
            raise ResourceNotFoundError("指定回归基线版本不存在")
        try:
            baseline = RegressionBaseline(**key.model_dump(), batch_id=row["batch_id"],
                                          results=_PINS.validate_json(row["selection_json"]))
            if not baseline.results or baseline.checksum != row["selection_sha256"]:
                raise ValueError("基线缺证据或摘要不一致")
        except ValueError as exc:
            raise ArtifactIntegrityError("回归基线账本无效") from exc
        return baseline

    def record_comparison(self, *, scope: ResourceScope, actor: str, baseline: BaselineKey,
                          batch_id: str, case_id: str, version: int, decision: dict[str, Any]) -> str:
        scope_key = _scope(scope, actor)
        identity = {"baseline": baseline.model_dump(mode="json"), "batch_id": batch_id,
                    "case_id": case_id, "version": version, "decision": decision, "actor": actor}
        digest = text_bundle_digest(identity)
        encoded = json.dumps(decision, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        with self._db.transaction() as conn:
            self._batch(conn, scope, batch_id)
            self._db.execute(
                conn, f"INSERT INTO {_PREFIX}comparisons (scope_key,owner_subject,comparison_sha256,baseline_id,"
                "baseline_version,batch_id,case_id,manifest_version,decision_json,actor,recorded_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,UTC_TIMESTAMP(6)) "
                "ON DUPLICATE KEY UPDATE comparison_sha256=comparison_sha256",
                (*scope_key, digest, baseline.baseline_id, baseline.version, batch_id, case_id,
                 version, encoded, actor),
            )
            saved = self._db.fetch_one(conn, f"SELECT decision_json FROM {_PREFIX}comparisons WHERE scope_key=%s "
                                       "AND owner_subject=%s AND comparison_sha256=%s", (*scope_key, digest))
            if saved != {"decision_json": encoded}:
                raise ArtifactIntegrityError("持久比较记录与重新验字节的判定不同")
        return digest
