"""Agent Debug / RTL Patch / 子 Run 谱系的追加迁移（unified_17）。

Plan §4 第 94 行要求 ``unified_17_debug_lineage`` 落三张表：
``rtl_patch_proposals``（提案及其 base/protected 摘要）、``rtl_patch_decisions``
（审批决定，CAS + 幂等）、``run_lineage``（父 Run → 子 Run 的唯一绑定）。

沿用 :mod:`app.persistence.execution_schema` 的口径：声明式 ``TableLayout``、
外键显式前缀索引、列类型限定、形状漂移 fail-closed。

不复制既有真相（红线 6）：

* 补丁正文与 Agent 轨迹**不入 MySQL**，只存 ``ArtifactRef`` 摘要（正文在 MinIO，
  ``*_ref_json`` 是有界清单而非文件内容）；
* Run/Stage/Attempt 的状态、Manifest、证据仍由 ``platform_unified_*`` 承担，本模块
  只回答「谁基于哪份输入提出改什么、谁批的、批准后生成了哪个子 Run」；
* 历史 Run（本迁移之前）没有提案与谱系行，读回为「无提案 / 无子 Run」，绝不补写；
* 测试与 Reference Model 的 protected digest 由服务层在**登记时**从真实文件摘要算出，
  批准时再复验一次：两个值不等意味着验证包被改过，该提案直接失效而不是被覆盖。

写死在库里的四条一致性：

1. ``UNIQUE(proposal_id, action, request_digest)``：同一次审批请求重放不会新增第二行；
2. ``platform_run_lineage.child_run_id`` 唯一：一个子 Run 只能属于一条谱系边；
3. ``UNIQUE(parent_run_id, proposal_id, reverify_operation)``：Plan §3.4 的
   「同一提案重复点 Re-verify 只能拿到同一个子 Run」由库保证，不靠应用层记得查；
4. 提案的 ``base_pin_sha256`` / ``protected_digest`` 是 ``char(71)``（``sha256:<64>``）
   定长摘要，不允许 NULL：没有基准的提案无从判定「改没改过」。
"""

from app.persistence.schema import Migration
from app.persistence.table_layout import Column as C
from app.persistence.table_layout import ForeignKey as FK
from app.persistence.table_layout import Index as I
from app.persistence.table_layout import TableLayout

_STABLE = "char(32)"
_SCOPE = C("scope_key", "varchar(191)")
_ACTOR = "varchar(191)"
_DIGEST = "char(71)"

PATCH_PROPOSALS = TableLayout(
    "platform_rtl_patch_proposals",
    (
        C("proposal_id", _STABLE),
        _SCOPE,
        C("run_id", _STABLE),
        C("stage_id", "varchar(64)"),
        # 提案必须挂在一次真实的失败证据上；手工发起（无 attempt）留 NULL 并在
        # reason_json 里写机器码，不允许编造一个 attempt 身份。
        C("attempt_id", _STABLE, True),
        C("design_id", _STABLE),
        C("base_revision_id", _STABLE),
        C("base_pin_sha256", _DIGEST),
        C("protected_digest", _DIGEST),
        C("schema_version", "int"),
        C("state", "varchar(16)"),
        C("decision_version", "bigint"),
        C("generation", "int"),
        C("llm_calls", "int"),
        C("agent_config_digest", _DIGEST),
        C("trace_ref_json", "text"),
        C("patch_ref_json", "text"),
        C("files_json", "mediumtext"),
        C("reason_json", "text"),
        C("checksum", _DIGEST),
        C("created_by", _ACTOR),
        C("created_at", "datetime(6)"),
        C("closed_at", "datetime(6)", True),
    ),
    (
        I("PRIMARY", ("proposal_id",)),
        I("patch_proposal_run", ("run_id", "stage_id", "proposal_id")),
        I("patch_proposal_scope", ("scope_key", "run_id", "created_at", "proposal_id")),
        I("patch_proposal_design", ("scope_key", "design_id", "base_revision_id", "proposal_id")),
        I("patch_proposal_state", ("state", "closed_at", "proposal_id")),
        # 每条外键都要有以该列为最左前缀的显式索引，否则 InnoDB 自己补隐式索引，
        # ``verify()`` 的索引全等比较当场落不平（与 input_pin_schema 同一口径）。
        I("patch_proposal_revision", ("base_revision_id",)),
        I("patch_proposal_base", ("base_pin_sha256",)),
    ),
    (
        FK("patch_proposal_run", ("run_id",), "platform_unified_runs", ("run_id",)),
        FK("patch_proposal_revision", ("base_revision_id",), "platform_unified_revisions",
           ("design_revision_id",)),
    ),
)

PATCH_DECISIONS = TableLayout(
    "platform_rtl_patch_decisions",
    (
        C("decision_id", _STABLE),
        _SCOPE,
        C("proposal_id", _STABLE),
        C("run_id", _STABLE),
        C("action", "varchar(16)"),
        # 审批方声称的当前 CAS 版本与库内实际版本：不匹配就 412，写进决策行才能事后复盘。
        C("expected_version", "bigint"),
        C("applied_version", "bigint"),
        C("request_digest", _DIGEST),
        C("verified_pin_sha256", _DIGEST),
        C("verified_protected_digest", _DIGEST),
        C("outcome", "varchar(16)"),
        C("reason_code", "varchar(48)"),
        C("comment", "varchar(500)"),
        C("actor", _ACTOR),
        C("occurred_at", "datetime(6)"),
    ),
    (
        I("PRIMARY", ("decision_id",)),
        # 同一次请求重放不产生第二行；换正文（action/comment）就是另一个摘要，允许留痕。
        I("patch_decision_idempotency", ("proposal_id", "action", "request_digest"), True),
        I("patch_decision_proposal", ("proposal_id", "occurred_at", "decision_id")),
        I("patch_decision_run", ("run_id",)),
        I("patch_decision_scope", ("scope_key", "run_id", "occurred_at", "decision_id")),
    ),
    (
        FK("patch_decision_proposal", ("proposal_id",), PATCH_PROPOSALS.name, ("proposal_id",)),
        FK("patch_decision_run", ("run_id",), "platform_unified_runs", ("run_id",)),
    ),
)

RUN_LINEAGE = TableLayout(
    "platform_run_lineage",
    (
        C("lineage_id", _STABLE),
        _SCOPE,
        C("parent_run_id", _STABLE),
        C("child_run_id", _STABLE),
        C("proposal_id", _STABLE),
        C("decision_id", _STABLE),
        C("reverify_operation", _STABLE),
        C("design_id", _STABLE),
        C("parent_revision_id", _STABLE),
        C("new_revision_id", _STABLE),
        C("plan_version_id", _STABLE),
        C("generation", "int"),
        C("created_by", _ACTOR),
        C("created_at", "datetime(6)"),
    ),
    (
        I("PRIMARY", ("lineage_id",)),
        I("run_lineage_child", ("child_run_id",), True),
        I("run_lineage_operation", ("parent_run_id", "proposal_id", "reverify_operation"), True),
        # 父 Run 是本表的主要读路径（「这个 Run 有哪些子 Run」），而 parent_run_id 又是
        # 外键列，因此该索引以 parent_run_id 开头并保留 scope 作为第二列做租户过滤。
        I("run_lineage_parent", ("parent_run_id", "scope_key", "created_at", "lineage_id")),
        I("run_lineage_parent_revision", ("parent_revision_id",)),
        I("run_lineage_proposal", ("proposal_id",)),
        I("run_lineage_decision", ("decision_id",), True),
        I("run_lineage_revision", ("new_revision_id",)),
        I("run_lineage_plan", ("plan_version_id",)),
    ),
    (
        FK("run_lineage_parent", ("parent_run_id",), "platform_unified_runs", ("run_id",)),
        # 唯一索引与外键同名会让 information_schema 的约束视图多出一行裸记录，
        # 因此需要唯一语义的外键列改用不同的约束名（与非唯一索引复用同名的既有写法区分）。
        FK("run_lineage_child_run", ("child_run_id",), "platform_unified_runs", ("run_id",)),
        FK("run_lineage_parent_revision", ("parent_revision_id",), "platform_unified_revisions",
           ("design_revision_id",)),
        FK("run_lineage_proposal", ("proposal_id",), PATCH_PROPOSALS.name, ("proposal_id",)),
        FK("run_lineage_decision_row", ("decision_id",), PATCH_DECISIONS.name, ("decision_id",)),
        FK("run_lineage_new_revision", ("new_revision_id",), "platform_unified_revisions",
           ("design_revision_id",)),
        FK("run_lineage_plan", ("plan_version_id",), "platform_verification_plan_versions",
           ("plan_version_id",)),
    ),
)

_LAYOUTS = (PATCH_PROPOSALS, PATCH_DECISIONS, RUN_LINEAGE)

DEBUG_LINEAGE_MIGRATIONS = (
    Migration("unified_17_debug_lineage", tuple(t.ddl for t in _LAYOUTS), layouts=_LAYOUTS),
)

__all__ = [
    "DEBUG_LINEAGE_MIGRATIONS",
    "PATCH_DECISIONS",
    "PATCH_PROPOSALS",
    "RUN_LINEAGE",
]
