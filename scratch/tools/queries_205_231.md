

===== [203] line=3304 Thursday, December 10, 2026 len=8 =====
还有什么需要完成


===== [204] line=3306 Thursday, December 10, 2026 len=12 =====
把需要改进但非阻塞的改进


===== [205] line=3311 Thursday, December 10, 2026 len=13 =====
我想看看网页跑起来是什么样


===== [206] line=3313 Thursday, December 10, 2026 len=49 =====
把前端后端都在docker里部署，然后跑起来我看看，顺便记录下docker里只存一个前后端运行实例


===== [207] line=3323 Thursday, December 10, 2026 len=162 =====
Project metadata is not enabled
The current workspace or deployment does not expose this v3 capability. No legacy fallback was used.

HTTP_ERROR (404)  为什么功能都显示这个


===== [208] line=3332 Thursday, December 10, 2026 len=105 =====
后端需要完整的 revision 账本回填，配置链太深。改用更务实的方式：让 `main` profile 后端跑起来，前端对 IDE 端点不可用做优雅降级。  这个是不是ai在回避问题，不要回避架构问题，去改


===== [209] line=3348 Thursday, December 10, 2026 len=774 =====
Unified runs is not enabled
The current workspace or deployment does not expose this v3 capability. No legacy fallback was used.

HTTP_ERROR (404) Published reports is not enabled
The current workspace or deployment does not expose this v3 capability. No legacy fallback was used.

HTTP_ERROR (404) Verification workflow profiles is not enabled
The current workspace or deployment does not expose this v3 capability. No legacy fallback was used.

HTTP_ERROR (404) Simulator profiles is not enabled
The current workspace or deployment does not expose this v3 capability. No legacy fallback was used.

HTTP_ERROR (404)Execution Providers is not enabled
The current workspace or deployment does not expose this v3 capability. No legacy fallback was used.

HTTP_ERROR (404) 怎么回事


===== [210] line=3357 Thursday, December 10, 2026 len=15 =====
这个工作区设计，是不是多余了？


===== [211] line=3360 Thursday, December 10, 2026 len=879 =====
针对 Workspace 架构，请不要直接删除或重构现有 Workspace 实体。

先进行一次领域模型审计，回答以下问题：

1. Workspace 是否具有独立于 owner_subject 的生命周期？
2. 一个 Project 下，同一个用户是否允许存在多个 Workspace？
3. Workspace 是否支持独立归档、删除、迁移、配额和资源策略？
4. visibility=private/shared 是否已经有完整的授权语义？
5. Workspace 是否可以作为独立的团队协作边界？
6. ResourceScope.executable 为什么必须限定在 Workspace 级？这是领域约束还是当前实现选择？
7. Design、Revision、Task、Run、ResourceLease、Artifacts 分别应该归属 Workspace 还是 Project？
8. Workspace 与 Sandbox、ResourceLease 是否存在概念混淆？
9. 当前 dev 和 local 两个 Workspace 是否属于必要数据，还是历史种子数据？

请分别设计并比较：

A. Tenant → Project → Workspace → Resource

B. Tenant → Project → Resource(owner_subject)

C. Tenant → Project → Workspace → Sandbox → Run（执行环境与资源归属分离）

比较三种架构在以下方面的差异：

- 数据隔离
- 执行权限
- 多人协作
- 版本管理
- 沙箱调度
- 资源租赁
- 数据库复杂度
- API 复杂度
- 前端状态管理
- 未来扩展性

最后给出推荐方案和迁移成本。

特别要求：不要因为当前只有两个 Workspace，就推断 Workspace 没有价值。也不要因为现有代码已经有 642 处引用，就认为必须保留当前全部设计。

以领域语义和未来业务约束作为判断依据。


===== [212] line=3364 Thursday, December 10, 2026 len=1290 =====
# Workspace 架构审计后的实施任务

本次审计结论确认：

1. 保留 Tenant → Project → Workspace 三级资源归属。
2. 不实施 Project + owner_subject 两级重构。
3. 暂不引入一等 Sandbox 实体。
4. Project 是团队协作边界，Workspace 是项目内个人资源隔离边界。
5. Sandbox 是执行环境，ResourceLease 是资源占用机制，必须保持概念分离。

请按照以下顺序实施。

## Phase 1：修复 shared workspace 数据可见性不一致

检查 list_designs、WorkspaceOverview 及其他聚合查询。

统一 private/shared 的读取语义。

要求：
- private：只有 owner 或明确授权的 break-glass 访问者可以读取。
- shared：符合项目访问权限的成员可以读取。
- shared 不意味着获得写权限。
- shared 不意味着获得执行权限。
- 管理员权限不能自动突破 private 隔离。

增加至少两个用户、两个 workspace 的集成测试。

## Phase 2：清理重复 Sandbox 抽象

先进行生产引用检查，再决定是否删除 app/sandbox 下未接线的实现。

不得删除实际运行路径依赖的 ExecutionEnvironment、execution_infra_store 或 scheduling 组件。

同时审计 Lease 命名：
- ResourceLease：资源配额占用。
- AttemptFencing：执行尝试的写入权。
- WorkerRegistration：Worker 注册与心跳。

本阶段不改变数据库业务语义。

## Phase 3：补齐 Workspace 生命周期与配额管理

先提交设计，不直接实施。

明确：
- Workspace 归档和恢复语义。
- 活跃 Job 的处理方式。
- 历史 Design、Revision、Run 的可读性。
- Workspace 配额的管理员授权范围。
- 配额调整的审计与并发控制。

输出 API、数据库 Migration、UI 和测试设计。

## 全局约束

所有修改必须保留：

Design → Revision → Task → Run → Evidence

的可追溯关系。

Workspace 归属不得因为 visibility 变化而改变。

历史 Run 不得因为 Design 更新而改变其 Revision 绑定。

不允许通过 Mock、跳过权限检查、删除断言或降低测试覆盖率完成任务。

每个 Phase 单独提交：
1. 修改前审计。
2. 修改方案。
3. 实际代码变更。
4. 数据库影响。
5. 集成测试。
6. 回归测试。
7. 未解决问题。

先执行 Phase 1，完成并报告后等待确认，不要自动进入 Phase 2。


===== [213] line=3395 Thursday, December 10, 2026 len=1313 =====
# Phase 1.1：安全与验收收尾

Phase 1 的主体实现方向通过审查，但暂不批准进入 Phase 2。

请只处理以下问题，不扩大重构范围。

## P0：修复 Workspace Membership 自授权问题

审计 app/api/v3/app.py 中 grant_membership 及所有相关成员授权入口。

重点检查：

1. PROJECT_ADMIN 能否给自己授予 Workspace DEVELOPER。
2. 是否存在通过批量授权、角色更新等其他方式实现等价权限提升的路径。
3. Tenant Admin 是否可以绕过 Workspace Owner 的私人空间保护。
4. 授权变更是否完整记录操作者、目标用户、原角色、新角色和资源归属。

要求：
- 普通管理员不得通过普通成员授权接口给自己提升 Workspace 权限。
- Workspace Owner 可以按既定策略管理空间成员。
- 管理员运维授权必须与普通成员授权分离。
- 增加真实 MySQL 集成测试，验证权限提升路径被拒绝。

## P1：验证 Action 门禁完整性

审计 WORKSPACE_WRITE_ACTIONS。

要求：
- 遍历全部 Action 枚举。
- 找出所有 workspace 级写操作、执行操作和管理操作。
- 验证这些动作均进入统一 Workspace 授权门禁。
- 增加自动化测试，防止未来新增 Action 时遗漏权限分类。
- 暂不要求重构 Action Registry。

## P1：明确管理员运维权限

设计独立的运维操作权限，不恢复 PROJECT_ADMIN 对他人 Workspace 的普遍写权限。

重点考虑：
- 取消异常 Run。
- 回收过期 ResourceLease。
- 恢复异常执行状态。
- 故障处理审计。

本轮只提交设计，不直接开放额外权限。

## P2：前端浏览器验收

验证：
- Shared Workspace 对项目成员可发现。
- Shared Workspace 可读取。
- 未直接授权的成员无法修改 Design。
- 未直接授权的成员无法创建 Task 或提交 Run。
- 403 被正确显示为权限不足。
- 403 不被误判为 IDE 不可用或服务能力缺失。
- Project Role 与 Workspace Access Level 不产生误导性展示。

## P2：整理回归测试报告

明确区分：
- 失败测试文件数量。
- 失败测试用例数量。
- 跨批次重复失败数量。
- HEAD 基线失败数量。
- 本次修改新增失败数量。

提供可以复现的完整测试名称和结果。

## 完成标准

1. P0 全部通过。
2. Action 门禁覆盖有自动化保障。
3. 运维权限设计提交。
4. 浏览器验收完成。
5. 回归测试数字一致。
6. 不修改数据库 Schema。
7. 不进入 Phase 2。
8. 不自动创建 Git Commit。

完成后提交 Phase 1.1 报告，等待确认。


===== [214] line=3435 Thursday, December 10, 2026 len=9189 =====
# Phase 1.2 — Workspace 资源发现、授权一致性与 API 幂等性收敛

## 一、任务背景

当前项目已经完成 Phase 1 和 Phase 1.1。

Phase 1 已完成 Workspace Shared/Private 权限边界收敛、写操作统一授权门禁等工作。

Phase 1.1 已完成：

- Workspace membership 自授权漏洞修复。
- Action 分类与防遗漏自动化测试。
- 管理员运维权限设计文档，但没有开放任何运维权限。
- Shared Workspace 浏览器验收。
- Project Role 与 Workspace Access Level 前端语义修正。
- 回归测试基线对照。

当前 HEAD 为 `4c868d4`，不得假设工作区干净。开始工作前必须检查实际 Git 状态。

本阶段只处理三个已经实测确认的问题：

1. `set_workspace_visibility()` 同值更新时错误返回 404。
2. `list_spaces()` 返回非所有者的 Private Workspace，导致空间可发现但所有读取请求均返回 404。
3. `CapabilityNotice.tsx` 将 HTTP 404 直接解释为部署未暴露某项能力。

本阶段目标不是重构 Workspace 架构，而是统一资源发现、授权和 API 响应语义。

---

# 二、最高优先级约束

以下约束必须严格遵守：

1. 不修改数据库 Schema。
2. 不新增数据库 Migration。
3. 不重构 Action Registry。
4. 不改变现有 Workspace 所有权模型。
5. 不将 Project Admin 恢复为其他 Workspace 的普遍写权限。
6. 不开放管理员运维权限。
7. 不修改 Sandbox、ResourceLease、ExecutionLease、WorkerLease 的领域模型。
8. 不修改 Design → Revision → Task → Run 核心业务生命周期。
9. 不删除、不跳过、不弱化既有测试断言。
10. 不通过 Mock 代替本阶段要求的真实 MySQL 集成验证。
11. 不通过放宽权限、扩大可见范围、吞掉异常或把 404 改成 200 来制造测试通过。
12. 不自动执行 Phase 2。
13. 不创建 Git Commit。
14. 不覆盖或清理与本轮无关的用户修改。
15. 不允许一次性大范围重构。

如果发现必须突破以上约束才能修复，停止实施，先提交分析和方案，等待批准。

---

# 三、执行方式：严格分四个阶段

不要一次性完成所有修改。

## Stage A：只读审计

先审计代码，不允许修改任何文件。

### A1. Workspace 发现路径

检查：

- `space_store.py:list_spaces()`
- 所有调用 `list_spaces()` 的 API。
- Workspace membership 查询。
- Workspace owner 查询。
- Shared Workspace discover 查询。
- `AuthorizationService._visibility()`
- `resolve_workspace()` 或实际负责解析 Workspace scope 的函数。
- Workspace 列表前端 API 和空间切换器。

输出完整调用链：

```text
Frontend
  → API
  → list_spaces()
  → membership / ownership / shared 查询
  → Workspace DTO
  → resolve_workspace()
  → AuthorizationService._visibility()
  → resource API
```

明确回答：

1. Private Workspace 是否允许非所有者发现？
2. Private Workspace 是否允许非所有者读取？
3. Shared Workspace 的哪些身份能够发现？
4. Shared Workspace 的哪些身份能够读取？
5. Workspace Owner 是否始终能够发现和读取？
6. Break-glass 的实际发现和读取语义是什么？
7. Project Admin 是否可能因为项目级权限而获得 Workspace 读取权限？
8. 直接绑定的 viewer/developer 与项目级角色是否存在语义混淆？

必须以实际代码为依据，不允许仅根据函数名称或注释推断。

### A2. Visibility 更新路径

检查：

- `set_workspace_visibility()`
- 对应 API endpoint。
- SQL UPDATE。
- MySQL affected rows / changed rows 的处理。
- 前端 visibility toggle。
- 对应测试。

明确区分：

```text
Workspace 不存在
Workspace 不属于当前所有者
Workspace 存在且目标值与当前值相同
Workspace 存在且目标值发生变化
```

这四种情况的当前行为和正确行为。

### A3. 前端 404 语义

检查：

- `CapabilityNotice.tsx`
- 所有调用它的页面。
- API 错误响应的数据结构。
- HTTP 状态码与业务错误码的映射。
- 404、403、501、503 的实际展示路径。

特别检查：

HTTP 404 是否被不加区分地解释为：

`This deployment does not expose this capability`

必须区分：

- RESOURCE_NOT_FOUND
- RESOURCE_NOT_VISIBLE
- ROUTE_NOT_FOUND
- CAPABILITY_NOT_AVAILABLE

如果


===== [215] line=3443 Thursday, December 10, 2026 len=3123 =====
# Phase 1.2 — Stage A 审计裁决及 Stage B/C/D 实施授权

Stage A 只读审计报告已审阅。现在正式批准进入 Stage B、C、D。

## 一、裁决结果

### 1. Stage B：批准 B-1 + B-2

批准：

- `space_store.py` 的 membership 查询增加 Workspace visibility 过滤。
- `_spaces()` 不再从 `principal.bindings` 凭空补入 Workspace 级条目。
- Tenant / Project 级 binding 的原有合并行为必须保留。
- Shared discovery、Owner discovery 和现有角色合并逻辑必须保留。

不批准：

- B-3 shared_sql 的 INNER JOIN → LEFT JOIN 修改，本阶段暂不实施。

理由：B-3 不是本次已证实缺陷的必要修复。避免在修复发现与授权不一致时额外扩大 SQL 变更范围。

额外要求：

1. 不得修改 `bindings_for()` 的全局返回语义。
2. 不得改变 `role_in()`、`role_bound_at()` 的授权行为。
3. 不得让 Project Developer 自动获得 Workspace Developer。
4. 不得让 Project Admin 获得他人 Workspace 的普遍读写权。
5. 不得改变 break-glass 的既有语义。
6. 不得让 Workspace viewer 在列表中显示为 developer。
7. 必须验证同一 scope_key 多来源合并时不会意外降级角色。
8. 孤儿 Workspace membership 不再出现在空间列表中，属于本阶段接受的行为变化，必须增加测试并在报告中明确说明。

### 2. Stage C：批准 SELECT FOR UPDATE 幂等方案

批准：

在 `set_workspace_visibility()` 中采用：

同一事务：
- SELECT ... FOR UPDATE
- 确认 Workspace 存在且 owner_subject 匹配
- 当前 visibility 与目标值相同则直接成功返回
- 不同则执行原 UPDATE

不批准：

- 全局启用 CLIENT.FOUND_ROWS。
- 修改 PlatformDatabase 全局 rowcount 语义。
- 修改 visibility API 路由。
- 修改 require_owner() 与 authorize() 的原有顺序。
- 将所有 0 affected rows 统一视为成功。

必须确保 SELECT 与 UPDATE 使用同一个数据库连接和同一个事务。

必须保留 UPDATE 中的 owner_subject 条件作为纵深防御。

### 3. Stage D：批准 D-彻底

批准完整修复 CapabilityNotice.tsx 的错误语义。

要求：

- 404 不再直接解释为能力缺失。
- 503 不再直接解释为能力缺失。
- RESOURCE_NOT_FOUND 使用中性提示。
- HTTP_ERROR / HTTP_404 使用中性接口错误提示。
- 403 保持权限不足语义。
- 401 保持认证失效语义。
- 409 / 422 等保持通用业务错误语义。
- 只有明确的工具不可用错误码才显示对应的工具不可用信息。
- 501 / CAPABILITY_NOT_AVAILABLE 仅保留为前端预留语义，必须注明后端当前没有实际产出。
- 不得凭空新增后端错误码。
- 不得修改后端现有 404 反探测语义。
- 保留 Retry 行为和 code (status) 技术细节。

允许修改相关既有测试中的错误文案断言，但必须保留原测试的验证目的。

不得删除、跳过或弱化测试。

对于 NOT_INSTALLED、UNSUPPORTED、LICENSE_UNAVAILABLE，展示具体的工具或许可不可用原因，不要统一说成整个 v3 能力未部署。

## 二、明确不处理的风险

以下问题本轮只记录，不修改：

- R5：ProductShell、EnterprisePage、WorkspaceFlow 的 session.spaces 是三个独立实例。本轮不重构 Provider 树，不引入全局状态管理。
- R7：require_owner() 先于 visibility 判定所产生的存在性 oracle。本轮不改变已有 403/404 语义。
- B-3：shared_sql JOIN 调整。

R2 孤儿 Workspace membership 不再被发现，接受此行为变化，必须通过测试锁定。

## 三、实施顺序

严格按以下顺序：

### Stage B
1. 修改 membership_sql。
2. 修改 _spaces() 合并逻辑。
3. 增加真实 MySQL 集成测试。
4. 执行 Workspace / Authorization 相关回归。
5. 输出 B 阶段报告。

### Stage C
1. 修改 set_workspace_visibility()。
2. 增加真实 MySQL 幂等测试。
3. 增加并发测试。
4. 验证审计行为。
5. 执行相关回归。
6. 输出 C 阶段报告。

### Stage D
1. 修改 CapabilityNotice.tsx。
2. 修改受影响的既有测试断言。
3. 增加 CapabilityNotice 专项测试。
4. 执行完整前端测试和 typecheck。
5. 输出 D 阶段报告。

每阶段完成后先报告测试结果和 diff，再进入下一阶段。如果发现授权语义冲突、测试结果与预期不符或需要突破已批准范围，立即停止并报告。

## 四、额外安全要求

重点防止以下回归：

- Shared 转 Private 后，直接绑定成员仍能从 session.spaces 发现该空间。
-


===== [216] line=3532 Thursday, December 10, 2026 len=4735 =====
基于当前代码库的实际实现，这个项目的后端架构和前端设计在多轮演进（v1 → v2 → v3 → 统一执行链 → 双画布 IDE）后积累了显著的结构性债务，主要问题如下：

一、后端架构存在的问题

多代架构并行与双重实现未收敛（复杂度与维护成本高）

三代 API 与工作流栈并存：仓库中同时保留了 v1（app/api/app.py、app/graph/main.py）、已声明退役但源码仍在的 v2（app/api/v2/app.py、app/workflow/v2/）以及混合了旧 v3、统一执行链与 IDE v1 契约的 app/api/v3/。
Design / Draft / Revision 双轨存储与口径分裂：app/design/store.py（读写 platform_designs 单草稿）与 app/design/asset_store.py（读写 platform_design_metadata、platform_design_draft_heads、platform_structure_drafts、platform_unified_revisions）并行，靠 draft_authority（legacy / assets）隔离。由于统一模式下 platform_designs.head_seq 不再推进，读视图必须额外 JOIN platform_unified_design_heads（见 asset_store.py），新旧表间一致性高度依赖手工约束。
两套 Provider 体系概念重叠：租户级 LLM Provider（app/api/v3/providers.py）与项目级 Remote EDA Provider（app/api/v3/ide_providers.py）独立实现路由、DTO 与存储。

同 URL 的 Accept 头内容协商与路由 Monkey-Patching

app/api/v3/ide_routing.py 通过遍历 app.router.routes 查找同路径同方法的旧 APIRoute，将 legacy.app 替换为 _dispatch(...) 来按 Accept: application/vnd.chipdesign.ide.v1+json 分流，并运行时改写 app.openapi 与注入路径正则全扫描的 contract_headers 中间件。
这种做法对路由挂载顺序强耦合（新路由若被旧路由路径通配抢占，还需像 WORKSPACE_DESIGN_TEMPLATES 那样绕道避让，见 ide_designs.py）；同时在 app/api/v3/app.py 中，若未配置 CDA_IDE_CURSOR_KEY，整组 register_ide_design_routes（含单设计详情、双草稿、文件读写、ZIP 导入、生成预览等非分页端点）都会跳过注册，把“缺少分页游标密钥”放大成整个 IDE 设计能力不可用。

超级组装函数、巨型文件与裸 SQL 散落

app/api/v3/app.py（1,244 行）中的 create_v3_app 承担了环境校验、十余个 Store/Service 手工装配、条件路由开关（且 if ledger is not None: 存在分段重复判断）、中间件与核心空间/认证控制器。
app/api/v3/schemas.py 膨胀至 2,840 行，app/persistence/platform_db.py 达 1,249 行。各持久化 Store 大量手写动态 SQL 拼接，且新旧迁移策略不一致（早期 LEGACY_PLATFORM_MIGRATIONS 未纳入新增表使用的逐语句可重入检查点机制，见 PROGRESS.md）。

MySQL 无连接池，且存在 async def 路由直接阻塞事件循环

PlatformDatabase 每次 connection() / transaction() 都直接调用 pymysql.connect(...) 建立新 TCP 连接并在退出时 conn.close()，没有任何连接池复用。单次请求内的认证、授权、审计、业务查询各自开关连接，高并发下连接握手与 max_connections 压力大。
import_preview 声明为 async def，在异步流式读取请求体后直接同步调用 imports.preview(...)（含 ZIP 解包、MinIO 上传与 PyMySQL 阻塞 IO），会阻塞 Uvicorn/FastAPI 的 asyncio 事件循环，影响同进程 SSE 等异步连接。

Web API 进程内嵌后台 Worker / 线程池，破坏无状态扩展

install_debug_worker 通过覆写 app.router.lifespan_context，在 API 进程内直接启动后台轮询线程 DebugWorker（debug_worker.py）并用 ThreadPoolExecutor 执行 LLM Debug；ide_providers.py 也内置了 BoundedProbeDispatcher 线程池。
这使 API 服务从无状态 HTTP 网关变成有状态后台调度宿主，多 worker / 多实例部署时存在进程内资源与关闭生命周期耦合（DebugWorker.close() 阻塞等待线程池）。

查询接口能力缺口与内部模型契约分裂

app/api/v3/unified_runs.py 的 GET .../runs 仅支持 limit（上限 100），不支持按 design_id、state 过滤或游标分页，迫使前端自行截断过滤。
失败现场 failure_window 的 schema 尚未收敛：CycleBench.check 产出旧结构而 FailureRecorder 产出 FailureWindow 契约结构，双方都标称 schema_version: 1，导致增强验证套件的失败现场被归档但无法解析（见 PROGRESS.md）。
二、前端设计存在的问题

新旧两套工作区与路由外壳并存（UX 与状态语义割


===== [217] line=3550 Thursday, December 10, 2026 len=3279 =====
# Failure Evidence Contract Repair — Stage B
## 批准方案①：FailureWindow 与 CycleTrace 分文件双契约

### 一、授权范围

批准采用方案①。

本次任务解决 CycleBench 与 FailureRecorder 共用 `CDA_FAILURE_CONTEXT` 导致的契约冲突、文件覆盖竞态，以及 CycleTrace 无法进入 Debug 输入链的问题。

本次不是架构全面重构，不得扩大为其他 EDA Runner 或 Workflow 的整体改造。

基线提交：

`ff774d4`

所有本次修改必须建立在当前工作树和该基线之上。不得重置、清理或覆盖历史工作。

### 二、目标契约

保留现有 FailureWindow：

- `CDA_FAILURE_CONTEXT`
- `schema_version: 1`
- 现有 FailureWindow 模型和解析逻辑
- FailureRecorder 原有行为

新增独立 CycleTrace：

- `CDA_CYCLE_TRACE`
- `schema_version: 2`
- `source: "cycle_bench"`
- 独立 CycleTrace 模型
- 新增 `load_cycle_trace()`

CycleTrace 必须保留 CycleBench 当前记录的所有有效信息，特别是：

1. cycle 序号。
2. 每个周期的输入信息。
3. 每个周期的观测信息。
4. 输入与观测之间的原始语义关系。

禁止为了复用 FailureWindow 而丢弃或合并 inputs / observed。

### 三、实施步骤

#### Step 1：确认所有生产者和消费者

先检查：

- CycleBench 的写入位置。
- FailureRecorder 的写入位置。
- `simulation.mk`。
- `cocotb_runner.py`。
- `regression/service.py`。
- Evidence 数据模型。
- `workflow/v2/context.py`。
- 所有 Debug Context 构造和消费路径。

确认完整调用链后再修改。

#### Step 2：分离写入路径

CycleBench 改用 `CDA_CYCLE_TRACE`。

FailureRecorder 继续使用 `CDA_FAILURE_CONTEXT`。

确保同一次仿真中两个 Recorder 可以并存，互不覆盖。

不得仅修改 Python 文件而遗漏仿真 Makefile、Runner 环境变量和测试配置。

#### Step 3：建立独立契约

新增 CycleTrace 模型和 `load_cycle_trace()`。

要求：

- 严格验证 schema_version。
- 严格验证 source。
- 验证必要字段和数据类型。
- 非法数据必须明确报出契约错误。
- 不允许静默降级为成功解析。
- 不改变 FailureWindow v1 的 Schema。

#### Step 4：完成独立 Artifact 归档

Runner 必须分别处理两份证据：

- FailureWindow Artifact。
- CycleTrace Artifact。

两份 Artifact 必须使用不同的名称和引用。

CycleTrace 归档失败、解析失败与 FailureWindow 失败必须分别记录，不得互相覆盖状态。

保留原有原则：格式错误不能否决已经完成的真实仿真执行，也不能把失败证据伪装成不存在。

#### Step 5：接入 Debug Context

这是本次强制验收项。

沿现有 Evidence → Debug Context 链路，使 Debug 阶段能够获得 CycleTrace。

不能只完成文件写入和 Artifact 登记，就声称 Debug 已经能够使用周期级信息。

如果现有 Evidence DTO 无法表达两种独立引用，可以增加最小必要字段，但不得把 CycleTrace 冒充 FailureWindow。

明确区分：

- 未生成 CycleTrace。
- CycleTrace 文件存在但解析失败。
- CycleTrace 已成功归档。
- CycleTrace 已成功提供给 Debug。

原有 FailureWindow 消费行为必须继续有效。

#### Step 6：错误语义修正

当 FailureWindow 不存在时，可以报告没有可用的 FailureWindow。

当 CycleTrace 存在但 FailureWindow 不存在时，不得继续将整个失败现场描述为测试侧没有写出信号采样。

必须准确区分证据类型和实际状态。

### 四、明确禁止事项

1. 不统一 FailureWindow 与 CycleTrace。
2. 不修改现有 FailureWindow v1 契约。
3. 不把 cycle 序号映射为 VCD 时间戳。
4. 不声称实现波形精确定位。
5. 不修改历史 Run 的 Artifact。
6. 不修改 Run 状态机。
7. 不修改 Design / Revision 权威关系。
8. 不修改 Sandbox、Lease、Worker 生命周期。
9. 不扩大到全套 EDA Runner 重构。
10. 不修改无关文件。
11. 不自动进入下一项架构债务。
12. 不自动执行 Git Commit。

如果必须修改数据库 Schema、历史数据或其他已批准范围之外的接口，立即停止并报告原因及最小变更方案。

### 五、测试要求

至少覆盖：

1. CycleBench 独立生成 schema_version 2。
2. CycleTrace 可以被 `load_cycle_trace()` 正确解析。
3. FailureWindow v1 仍然正常解析。
4. 两个 Recorder 同时运行时不会互相覆盖。



===== [218] line=3575 Friday, December 11, 2026 len=2 =====
继续


===== [219] line=3579 Friday, December 11, 2026 len=983 =====
# Stage B 遗留事项登记与提交前检查

本任务只处理 Stage B 报告中列出的七项遗留事项。

不得扩大 Stage B 的业务代码修改范围。

## 1. 后续架构债务登记

将以下事项登记到债务清单：

- Multi-Suite Evidence Aggregation：当前 Debug Context 只消费 evidences[0]，additional_suites 的 CycleTrace 尚未进入统一 Debug 输入。
- 历史 regression.db 记录不包含 evidence_status：保持历史数据不迁移。
- CycleTrace 与 FailureWindow 使用独立计数器：属于设计约束，不是 Bug。
- pytest 证据根目录并发隔离：已实施 PID 隔离，需要独立并发验证。

每项注明当前状态、影响范围、是否阻塞 Stage B。

## 2. 基线副本检查

检查：
- scratch/head-baseline/ 是否被 Git 跟踪。
- scratch/tools/head_baseline.tar 是否被 Git 跟踪。
- 是否存在 `.env` 或其他敏感配置残留。
- 是否被意外纳入 Stage B 暂存内容。

不得删除这些文件。

## 3. Git 环境兼容问题登记

记录：
- Windows Git 2.55。
- WSL Git 2.43。
- WSL 读取 MIDX v2 时发生 Segmentation fault。
- 当前统一使用 Windows Git 进行 Git 操作。

本轮不升级 Git、不删除缓存、不执行对象库维护。

## 4. 最终提交前检查

重新检查：
- HEAD 仍为 ff774d4。
- Stage B 变更范围没有扩大。
- 七项遗留事项均有明确处置结论。
- 没有敏感文件或基线副本进入暂存区。

## 5. 提交授权

以上检查通过后，按照我之前的授权，将 Stage B 变更作为一个独立 Commit 提交。

不得 Push，不得进入 Stage C。

提交完成后输出：
- Commit Hash
- Parent Hash
- 文件变更清单
- 遗留事项登记结果
- 工作树状态

然后停止等待人工验收。


===== [220] line=3582 Friday, December 11, 2026 len=9 =====
进入stage c


===== [221] line=3585 Friday, December 11, 2026 len=1324 =====
# Stage C-0：Backend Runtime Governance 范围确认

## 一、当前基线

- HEAD：e6e297e53a520308ec7711de9a0b64189d0aeb0a
- Parent：ff774d4
- Branch：feat/platform-overhaul
- Stage B：已提交
- 工作树：干净
- Git：所有 Git 操作必须使用 Windows Git
- 债务清单：docs/tech-debt.md
- 债务编号：TD-01 ~ TD-04、ENV-01

## 二、任务性质

本阶段仅进行只读审计和 Stage C 范围规划。

不修改任何业务代码，不修改数据库，不修改配置，不执行 Git Commit。

## 三、审计任务

### 1. 阅读债务清单

完整读取 docs/tech-debt.md。

逐条输出 TD-01、TD-02、TD-03、TD-04、ENV-01 的：

- 问题定义
- 当前代码位置
- 根因
- 影响范围
- 依赖关系
- 风险等级
- 是否需要 Schema / Migration
- 是否涉及 API 契约兼容
- 是否涉及部署拓扑或运行时生命周期

不得仅凭编号推测债务内容。

### 2. 核对当前代码现状

对照债务清单检查实际代码，确认：

- 问题是否仍然存在。
- 是否已经被其他提交部分解决。
- 是否存在新的调用链或依赖。
- 原债务描述是否已经过时。
- 是否有多个债务实际上属于同一根因。

所有结论必须提供文件路径、函数和调用链。

### 3. 确定治理顺序

分析 TD-01 ~ TD-04 的依赖关系。

重点区分：

- 数据权威和领域模型问题。
- API 路由与契约问题。
- 数据库连接和异步阻塞问题。
- Worker 生命周期和执行隔离问题。
- 查询性能和分页问题。

不要将多个独立领域强行合并成一个重构任务。

### 4. 提出 Stage C 实施候选方案

最多提出三个候选工作包。

每个候选工作包必须包括：

1. 解决的债务编号。
2. 允许修改的模块和文件。
3. 不允许修改的模块。
4. 前置依赖。
5. 实施风险。
6. 测试策略。
7. 回滚方案。
8. 是否需要数据库 Schema / Migration。
9. 是否影响现有 API。
10. 预计交付物。

给出一个优先推荐方案及其理由。

## 四、严格禁止

- 不修改任何文件。
- 不生成 Migration。
- 不修改 API。
- 不修改数据库。
- 不运行自动格式化或批量重构。
- 不清理 scratch。
- 不删除基线材料。
- 不执行 Git Commit / Push。
- 不进入任何实施阶段。

## 五、交付要求

输出：

1. TD-01 ~ TD-04、ENV-01 完整债务映射表。
2. 当前代码事实核对。
3. 债务依赖关系图。
4. Stage C 候选工作包。
5. 推荐的第一个实施工作包。
6. 明确的授权边界和风险。

完成后停止，等待人工批准。


===== [222] line=3588 Friday, December 11, 2026 len=4934 =====
# Stage C-WP-A：Multi-Suite Evidence Aggregation

## 一、任务目标

解决 TD-01：

当前 Debug Gate 从主 Suite 和 additional_suites 中选择第一个失败的 Suite，DebugContext 只接收该 Suite 的证据。

当多个 Suite 同时失败，或不同 Suite 分别持有 FailureWindow / CycleTrace 时，其他 Suite 的失败证据无法进入 LLM Debug 输入。

本阶段将 DebugContext 从单 Suite 证据模型扩展为多 Suite 证据模型。

核心目标：

**一次 Debug 调用必须能够看到所有失败 Suite 的独立失败摘要和可用证据，同时遵守 Token Budget，保留每份证据的来源和语义。**

## 二、当前基线

- HEAD：e6e297e53a520308ec7711de9a0b64189d0aeb0a
- Parent：ff774d4
- Branch：feat/platform-overhaul
- Stage B：已提交
- 工作树：基线状态干净；scratch/tools 未跟踪材料继续保留
- 债务清单：docs/tech-debt.md
- 本轮解决：TD-01
- TD-03：作为硬性设计约束
- Git 操作：必须使用 Windows Git

开始前重新检查 HEAD 和工作树。

如果 HEAD 已变化，或出现无法解释的已跟踪文件变更，停止并报告。

## 三、设计裁决

### 1. 多 Suite 选择策略

不得继续只选第一个失败 Suite。

应当收集所有满足以下条件的 Suite：

- failures > 0
- not timed_out

主 Suite 与 additional_suites 一视同仁，按照真实 Suite 身份和原始顺序保留来源信息。

不得因为某个 Suite 的证据缺失，就跳过该 Suite 的失败摘要。

通过的 Suite 默认不进入详细 Debug Evidence，但可以保留必要的总体测试统计。

### 2. DebugContext 数据结构

将当前单 Suite 证据结构扩展为 per-suite 结构。

每个 Suite 至少能够表达：

- suite identity
- failure count
- timeout / execution status
- FailureWindow 独立状态及内容
- CycleTrace 独立状态及内容
- failure_cycle
- cycle_failure_cycle
- 证据 Artifact 引用
- 是否因为上下文预算发生截断

具体字段命名可以依据现有 Pydantic 模型确定，但必须满足：

1. 不同 Suite 的证据不能合并。
2. 不同 Suite 的 Artifact 引用不能混淆。
3. FailureWindow 和 CycleTrace 仍然独立。
4. 缺少一种证据不能被描述成另一种证据缺失。
5. 每个 Suite 的原始失败摘要必须保留。
6. 新增字段必须有兼容默认值，旧版 DebugContext Artifact 必须能够读取。

不得将两套 cycle 计数器合并。

### 3. Token Budget

保留：

DEFAULT_CONTEXT_CHARS = 6000

不得简单扩大默认预算来掩盖问题。

采用确定性的分层预算：

第一层：所有失败 Suite 的身份、失败摘要、证据状态必须保留。

第二层：在剩余预算内分配详细 FailureWindow 和 CycleTrace。

第三层：每个 Suite 的 CycleTrace 默认最多渲染 16 条记录。

第四层：发生截断时明确显示：
- 原始记录数量。
- 实际提供的记录数量。
- 被省略的记录数量。
- 完整 Artifact 引用。

预算不足时：
- 不得静默删除某个失败 Suite。
- 可以缩减详细记录。
- 不得修改原始 Artifact。
- 不得将截断后的上下文声称为完整证据。

预算分配必须确定性，重复输入应产生相同的选择结果。

### 4. CycleTrace 与 FailureWindow 约束

严格遵守 TD-03：

- FailureWindow 的 failure_cycle 独立保留。
- CycleTrace 的 cycle_failure_cycle 独立保留。
- 不得合并两个计数器。
- 不得推导两者之间的时间对应关系。
- 不得将 CycleTrace cycle 序号映射为 VCD timestamp。
- 不得宣称 CycleTrace 已经实现精确波形定位。

保留 Stage B 的两个文件契约：

- FailureWindow v1
- CycleTrace v2

不修改生产者，不修改 loader，不修改原始 Artifact。

## 四、授权修改范围

允许修改：

1. app/workflow/v2/context.py
   - 多 Suite DebugContext 构造。
   - per-suite 证据读取。
   - 分层渲染。
   - 确定性预算控制。

2. app/workflow/v2/nodes.py
   - Debug Gate 选择逻辑。
   - 多 Suite 失败证据传递。
   - DebugContext 构造调用链。

3. app/workflow/v2/schemas.py
   - 仅在必要时增加可选字段。
   - 所有新增字段必须兼容旧报告。

4. app/models/workflow_report_v2.py
   - 仅在写侧新增字段时同步读侧模型。
   - 保持 extra="forbid"。
   - 保证旧报告仍可读取。

5. tests/unit/test_failure_evidence_states.py

6. tests/in


===== [223] line=3592 Friday, December 11, 2026 len=70 =====
超时 Suite 为什么被排除，SuiteEvidence 是否真正保留了所有失败信息，position 是否足以保证 Suite 身份稳定


===== [224] line=3594 Friday, December 11, 2026 len=52 =====
五项全部授权，有一个关键修正：第 1 项应该保护的是锚点 Suite，还要补一个遗漏问题：用例缺失型失败


===== [225] line=3597 Friday, December 11, 2026 len=8 =====
进行到下一阶段。


===== [226] line=3601 Friday, December 11, 2026 len=6 =====
进入下一任务


===== [227] line=3607 Friday, December 11, 2026 len=8 =====
还有什么内容没做


===== [228] line=3609 Friday, December 11, 2026 len=12 =====
你自主判断，然后去处理吧


===== [229] line=3613 Friday, December 11, 2026 len=20 =====
现在可以进入 Commit 授权决策阶段


===== [230] line=3630 Friday, December 11, 2026 len=50 =====
现在应该结束 Stage C，而不是为了追求形式上的完全收尾，再制造新的 Commit 和维护工作。


===== [231] line=3632 Friday, December 11, 2026 len=20 =====
我在要求精简代码之前，提的任务要求是什么
