# 运维介入权限设计（提案，未实施）

> 状态：**设计稿**。Phase 1.1 只提交本文件，不新增 Action、不开放任何额外权限。
> 关联：`docs/security.md`（授权模型）、`AGENTS.md` 红线 1/5/9、Workspace Phase 1/1.1 改动。

## 1. 为什么需要单独的运维权限

Phase 1/1.1 之后，个人工作区的写与执行只认**该工作区上的直接绑定**
（`AuthorizationService._can_modify_workspace` + `WORKSPACE_WRITE_ACTIONS`），
管理员角色不再能靠继承或可见性代授写权。这是正确的收紧，但它留下一个真实缺口：

| 运维诉求 | 当前谁能做 | 缺口 |
|---|---|---|
| 取消卡死/失控的 Run | 只有该 workspace 的直接成员（`Action.CANCEL_RUN`，MIN_ROLE=developer） | 用户失联、worker 崩溃后无人可停 |
| 回收过期 `platform_resource_leases` | 只有 worker 自身的 fencing 路径与自动对账 | 见 §2，自动路径有意保守，不覆盖"观测不到"的情况 |
| 恢复异常执行状态 | 无 HTTP 入口 | 状态滞留在 `uncertain` / `held` 无人收尾 |
| 故障处理留痕 | 只有授权审计 | 没有"谁在何时以何理由动了别人的资源"的专用视图 |

**明确不采用的解法**：恢复 `PROJECT_ADMIN` 对他人 workspace 的普遍写权限。
那会让 Phase 1 的 R3/R4（shared ≠ 写、≠ 执行）与 P0（成员不可自授权）同时失效——
"能改草稿"和"能停一个卡住的 Run"被同一道门放行，代价是源码可被任意管理员改写。

## 2. 现状事实（本设计的依据，均来自代码）

- `app/api/v3/execution.py`：`jobs.cancel(..., allow_any=_may_cancel_anyone(...))`。
  `_may_cancel_anyone` 只在**已通过 workspace 写门禁之后**放宽"只能取消自己的作业"，
  它不是旁路：`Action.CANCEL_RUN` 已进 `WORKSPACE_WRITE_ACTIONS`。
- `app/sandbox/unified_recovery.py`：`UnifiedSandboxRecovery.scan` 只处理
  *已撤权*（`attempt_leases.revoked_at IS NOT NULL`）且仍占用容量的租约，
  并且**必须**观测到容器真的停了才归还容量；缺执行记录或记录重复只报告不推断。
- `app/verification/execution_store.py`：`release_lease` 以 fencing_token 拒绝
  "替别人放手"；`expire_leases` 只把过期仍 `held` 的租约判为 `expired`。
- 状态机：`ExecutionState.UNCERTAIN` 是唯一可回到进行中的非终态；
  `SUCCEEDED/FAILED/CANCELLED/LOST` 为终态，`EXECUTION_TRANSITIONS` 不允许回退。
- `platform_resource_leases.released_by VARCHAR(64)` 已经在承载系统级标签
  （现值 `unified_container_recovery`），人工介入可直接复用该列。
- **无任何 `/api/v3/.../leases` HTTP 端点**（已确认 `app/api/` 内无 lease 路由）。

## 3. 设计原则

1. **最小介入**：运维动作只对"异常态资源"生效；资源处于正常态时直接 409，
   不给管理员一个通用的写通道。
2. **不改证据**：运维动作只能把状态推向 `canceling/cancelled/interrupted/lost/expired`
   这类**收敛态**，永远不得写出 `PASSED/SUCCEEDED`（红线 1、9）。
3. **双层显式**：既需要角色门槛，也需要部署侧显式开关（默认关闭）。
   角色到位但开关没开 → `NOT_CONFIGURED`，不是静默拒绝。
4. **理由必填且落审计**：每条运维请求必须带 `reason`，与操作者、目标、动作、
   介入前后状态一起写入 `platform_audit`。
5. **与普通成员授权物理分离**：运维权不从 `POST /api/v3/memberships` 流出，
   也不产生 workspace 级成员绑定。
6. **归属不变**：运维动作不得改变 `platform_workspaces.owner_subject`，
   不得修改测试文件、Reference Model 或 Revision 账本（红线 4）。

## 4. 权限模型

### 4.1 新增动作（三个，不复用写动作）

| Action | 语义 | MIN_ROLE | 可绑定层级 |
|---|---|---|---|
| `OPERATE_RUN` | 强制取消 / 收敛一个异常 Run | `TENANT_ADMIN` | tenant、project |
| `OPERATE_LEASE` | 归还过期或泄漏的租约容量 | `TENANT_ADMIN` | tenant、project |
| `OPERATE_EXECUTION` | 对 `uncertain` 执行做收尾（`lost`/`cancelled`） | `TENANT_ADMIN` | tenant、project |

门槛定为 `TENANT_ADMIN` 而不是 `PROJECT_ADMIN` 的理由：现有
`ALLOWED_ROLES` 在 workspace 层只允许 viewer/developer，项目管理员是"团队内事务"
的角色，而这三类动作都是**平台容量与证据完整性**事务；把它定在 tenant 层，
可以在审计视图里用一条 `scope_level='tenant'` 的绑定解释全部介入权限来源。

### 4.2 集合归属（与 P1 的自动化保障对接）

新增第四个集合，与既有三集合并列、互斥：

```python
WORKSPACE_OPS_ACTIONS: frozenset[Action] = frozenset({
    Action.OPERATE_RUN, Action.OPERATE_LEASE, Action.OPERATE_EXECUTION,
})
```

- 这三个动作**不进** `WORKSPACE_WRITE_ACTIONS`：走 ops 判定，不走成员判定。
- 全部进 `AUDITED_ACTIONS`（否则 `tests/unit/test_workspace_action_gating.py`
  的覆盖断言会失败——这是有意的：新动作必须先归类再落地）。
- `tests/unit/test_workspace_action_gating.py::test_every_action_is_explicitly_classified`
  必须同步扩到四集合；漏分类会在 CI 直接失败。

### 4.3 判定流程（伪代码，实施时落在 `AuthorizationService`）

```
require_ops_intervention(principal, scope, action, *, reason, observed, request_id):
    1. authorize(principal, ResourceScope.tenant_scope(scope.tenant), action)
       # 角色门槛在 tenant 层判定；不可见/无绑定 → 404/403（沿用既有语义）
    2. settings.ops_intervention_enabled 为假 → NotConfiguredError（503 + 明确 code）
    3. reason 校验：10..200 字符、去敏后入库；不合规 → 422
    4. observed in ANOMALY_STATES[action] 否则 → ConflictError
    5. 若 scope.owner == principal.subject → 走普通成员路径即可，不必用 ops
       （避免 ops 变成"管理员更顺手"的日常通道）
    6. 审计 ops_requested（含 before 状态摘要）；动作成功后再审计 ops_applied（含 after）
    7. 全程不读写 workspace 内容；只操作 run/lease/execution 的平台元数据行
```

`observed` 由服务端从库里读，**不接受客户端传入的状态作为依据**，
否则等于让调用方自己声明"这是异常态"。

### 4.4 异常态判据（实施时逐条写死，不得放宽）

| 动作 | 允许介入的条件 | 拒绝条件 |
|---|---|---|
| `OPERATE_RUN` | `RunState.RUNNING/CANCELING` 且所属 job 无活跃 attempt（worker 租约已过期或 revoked） | 尚有活跃 attempt 在跑（应先走正常取消）；run 已终态 |
| `OPERATE_LEASE` | `released_at IS NULL` 且（所属 job 已终态 **或** attempt 已 revoked **且** 容器观测不到） | 见 §5 的"未观测不得归还"约束 |
| `OPERATE_EXECUTION` | `ExecutionState.UNCERTAIN` 且回查已确认目标不存在/不可达 | 终态（`EXECUTION_TRANSITIONS` 禁止）；`SUBMITTED/RUNNING/COLLECTING` 尚有会话持有 |

## 5. 与既有安全机制的关系

- **不恢复普遍写权**：ops 动作不携带 `EDIT_DESIGN`/`CREATE_RUN` 语义；
  通过 ops 判定后仅允许 UPDATE 状态列与租约释放列。
- **私有隔离仍然成立**：ops 判定读的是平台元数据（状态、时间、fencing），
  不返回草稿内容、日志正文或 Artifact 字节；需要读证据仍是 `READ` + break-glass 开关。
- **fencing 语义保留**：人工回收租约不得推进 fencing_token 的持有者身份，
  只做"容量归还"；未观测到容器停止时**不归还物理容量**（沿用 `unified_recovery` 的结论）。
- **红线 9**：ops 收敛产生的状态（`cancelled`/`lost`/`interrupted`）是**失败/中断类**
  结论，绝不等同于 `PASSED`；归档仍要求真实 `results.xml`。

## 6. API 形状（独立前缀，不复用成员接口）

```
POST /api/v3/ops/runs/{tenant}/{project}/{workspace}/{run_id}:cancel      {reason}
POST /api/v3/ops/leases/{tenant}/{project}/{workspace}/{lease_id}:reclaim {reason}
POST /api/v3/ops/executions/{tenant}/{project}/{workspace}/{execution_id}:settle
                                                                          {reason, target}
GET  /api/v3/ops/interventions?tenant=&since=&limit=
```

- `Idempotency-Key` 必填（与批量迁移端点同一约定），重放返回原回执并标记 `replayed`。
- 全部动作只回状态迁移结果，不回内容字段；`Accept` 仍受 IDE 契约头约束。
- `:cancel/:reclaim/:settle` 的动词分离是刻意的：便于按路由做审计与后续限流。

## 7. 授予入口（与普通成员授权分离）

1. 运维权通过**独立的授予端点**下发，例如
   `POST /api/v3/ops/grants`（仅现有 `TENANT_ADMIN` 可发起，且必须留 `reason`）。
2. 落库形态（**不改 Schema**）：写 `platform_memberships`，
   `scope_level IN ('tenant','project')`，`source` 用新增常量
   `MEMBERSHIP_SOURCE_OPS = 'ops'`（列已是 VARCHAR(16)，无需 DDL）。
3. 强约束：ops 绑定**禁止**出现在 workspace 层，也禁止 `source='ops'` 的行被
   `POST /api/v3/memberships` 读改删（该接口只接受 `source='manual'`）。
   这样"普通成员授权"与"运维授权"在数据上同表但在入口、来源标记、可绑定层级上完全隔离。
4. 若后续引入 `Role.OPS_ADMIN` 独立角色（推荐方向），必须同时更新
   `ALLOWED_ROLES`，把 ops 角色从 workspace/project 层排除，只留 tenant 层。

## 8. 审计契约（复用现有列，不改进 Schema）

| 需求要素 | 落点 |
|---|---|
| 操作者 | `platform_audit.subject` |
| 目标资源 | `target_type`（`run` / `resource_lease` / `execution`）+ `target_id` |
| 资源归属 | `owner_subject`（scope.owner）+ `workspace_id` |
| 理由 | `reason`（截断 200，与现有一致） |
| 介入前后状态 | `context_json`：`{operation, before_state, after_state, observed_by, lease_id?, fencing_token?}` |
| 关联请求 | `request_id` |

两条成对写入（`ops_requested` / `ops_applied`）使得"申请了但没做成"也可追溯。
运维主体自身的绑定变更复用 Phase 1.1 已落地的 `manage_members` 上下文审计。

## 9. 明确排除在本设计之外（需要 Schema 变更，另立 Phase）

- **限时授予**：`platform_memberships` 无 `expires_at`，当前无法表达
  "2 小时后运维权自动失效"。本轮不做，提案为新增列或新表 `platform_ops_grants`
  （含 `expires_at`、`approved_by`、`ticket_ref`）。
- **双人复核**：需要 `approval_ref` 之类的第二签字段。
- **通知所有者**：需要事件/outbox 承载，目前只在 `platform_run_events` 里做 run 事件。

在没有以上能力前，实施版必须写一句免责：运维授权是**长期有效直到显式撤销**的，
因此默认开关关闭 + 全量审计是唯一可用的补偿控制。

## 10. 分期实施计划

| 步骤 | 内容 | 门槛 |
|---|---|---|
| O1 | 三个 Action + `WORKSPACE_OPS_ACTIONS` + `require_ops_intervention()` + 单测分类断言 | 单元门禁全绿后才接 HTTP |
| O2 | `OPERATE_RUN` 一条端点（最急需、副作用最小）+ 真 MySQL 集成测试 | 异常态判据先评审 |
| O3 | `OPERATE_LEASE` / `OPERATE_EXECUTION` + `released_by='ops:<subject>'` | 复用现有 fencing 冲突语义 |
| O4 | 授予入口 + `source='ops'` 隔离 + `/ops/interventions` 审计视图 | 先确认 §9 的限时缺口可接受 |
| O5 | 前端运维面板与告警接线 | 演示级仍须 `signoff: false` 不受影响 |

## 11. 验收标准草案（实施轮必须逐条取证）

1. 无 ops 绑定的 `TENANT_ADMIN` 调 `:cancel` → 403；仅有 workspace 直接 developer 绑定的成员走普通取消路径成功。
2. 有 ops 绑定但 `ops_intervention_enabled=false` → 503/`NOT_CONFIGURED`，且库中状态不变。
3. 目标处于正常态（有活跃 attempt 的 RUNNING run）→ 409，run 状态列未变。
4. 目标处于异常态 → 200，`platform_audit` 出现成对两行，`context_json` 含 before/after 与 reason。
5. 运维动作**不能**产生 `PASSED/SUCCEEDED`：断言 ops 端点无法接受该目标值（422）。
6. `source='ops'` 的绑定不出现在 `GET /api/v3/workspaces/.../members`，也不能被 `POST/DELETE /api/v3/memberships` 改动。
7. 运维主体不获得任何内容读权：ops 绑定后 `GET .../draft` 仍 404（私有）/只读（shared）。
8. 未观测到容器停止时 `reclaim` 不归还容量：`platform_resource_leases.released_at` 保持 NULL 并返回冲突。
9. 全流程不修改 `platform_*` 的 DDL（`schema-verify` 通过）。

## 12. 开放问题（实施前需产品/安全确认）

- 运维是否应能看到"为什么异常"的最小诊断（退出码、failure_class）而不含日志正文？
  倾向：允许，但需新审计动作 `READ_OPS_DIAGNOSTIC` 并同样受开关约束。
- `OPERATE_*` 是否允许服务令牌（`service:` 主体）持有？倾向：**不允许**，运维介入必须是人。
- 所有者失联时的 run 收敛是否应首先尝试自动重放（`unified_recovery`）再允许人工？
  倾向：是，人工入口在自动路径报告 `unresolved` 之后才开放。
