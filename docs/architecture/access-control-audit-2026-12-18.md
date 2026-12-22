# ChipDesign 访问控制审计与最小改造建议

2026-12-18 · 分支 `feat/platform-overhaul` · 基线 `fbaffea` · 审计对象为当前工作树，包含未提交文件

**结论**　保留现有三级作用域、成员表和服务端授权器。先修复成员变更、服务凭据和异步执行的校验差异，再补项目成员清单及操作权限展示，最后按项目启用显式访问策略。工作区所有者不应仅凭拥有一个工作区，就取得同项目或其他项目的管理权。

[附录 · 286 处 HTTP 路由声明及依赖](./access-control-audit-2026-12-18-routes.md)

## 1. 范围与决策

本次是静态审计。读取了前端、API 装配及处理函数、授权服务、数据访问层、MySQL 建表和迁移定义、后台执行、CLI 和现有测试。通过 Python AST 统计路由，沿关键入口追踪到权限判断和存储查询。未连接实例、查询现网数据库、读取实际成员或令牌、执行服务、请求受限数据、运行测试或变更配置。只新增本报告和路由附录。源码中的条件分支不能证明部署时的开关、历史数据或并发行为。

### 1.1 先统一产品术语

| 业务问题 | 当前实现 | 对方案的影响 |
|---|---|---|
| 谁包含多个项目 | `Tenant` 组织多个 `Project`，一个 `Project` 下可有多个 `Workspace` | 若业务“工作空间”指整组项目，产品上可称“团队空间”，保留现有 Tenant ID |
| 谁拥有设计空间 | `platform_workspaces.owner_subject` 属于具体的三段作用域 | 仅管理该空间的共享和成员，不能由此推导上级权限 |
| 项目页的 Owner 表示什么 | `platform_project_metadata.owner_subject` 可空，首次写项目资料时可取当次操作者 | 这是资料字段。成员变更看角色，不能把该字段回填成项目管理员 |
| 跨多个项目委托管理 | 可以分别在单个项目绑定 `project_admin`。租户级绑定会向所有项目继承 | 优先逐项目委托。现有管理员角色同时能改项目和注册表，若只允许管成员，需单独收窄授权 |

依据为 [`app/security/scope.py:36-65`](../../app/security/scope.py#L36-L65)、[`app/security/scope.py:123-188`](../../app/security/scope.py#L123-L188)、[`app/design/asset_project.py:27-90`](../../app/design/asset_project.py#L27-L90)、[`app/api/v3/ide_projects.py:36-72`](../../app/api/v3/ide_projects.py#L36-L72)、[`app/security/authorization.py:466-500`](../../app/security/authorization.py#L466-L500)。

**建议采用的产品含义**　组织多人、多项目的容器使用“团队空间”，项目内运行设计的隔离单元使用“设计工作区”。在团队空间中选择一到多个获委托项目，逐项目管理成员。这里的命名是建议，未更改已有菜单或数据。如果一个业务空间必须只包含同租户内的一部分项目，可先按已获授权的项目汇总展示。若还要求独立所有权、持久的分组和组级继承，当前层级无法原样表达，应单独评估该需求，不能将已有工作区抬升为项目的父级。

### 1.2 六个关键问题

| 问题 | 静态结论 |
|---|---|
| 能否访问别人拥有的工作区 | 可以，有条件。共享空间允许同范围的直接成员和上级角色读取。其他人的私有空间默认不可读，直接成员也不例外。可选的租户管理员应急读取会留审计，不能据此写入。 |
| 能否进入没有授权的项目 | 没有任何覆盖绑定时，标准项目接口拒绝。没有**直接**项目绑定仍可能有租户继承权。只有子工作区授权的人可以进入获准的共享工作区，项目详情仍可能拒绝。 |
| 是否存在跨空间或跨项目风险 | 常规设计、运行、报告按完整作用域查询。另有服务主体的空间清单、成员管理、项目共享资源、历史映射和汇总元数据等边界，详见第 5 节。未证实跨域读取了实际 RTL 或产物。 |
| 所有 API 都做服务端授权了吗 | 不能作此保证。核心资源有服务端校验，部分目录和环境信息在路由层公开，部分路径使用单独的鉴权或主体判断。路由登记与运行验证分开计算。 |
| 撤销能否影响现有会话和 Token | 普通会话下次请求重新加载成员。已打开的事件流有周期复核。其他继承、独立子授权、OIDC 映射、独立服务凭据和已排队任务各有生命周期，移除一行成员不能保证全部失效。 |
| 是否存在多个判断入口 | 有。实例管理员、工程角色、凭据认证和委托复核各有合理职责。成员写入来源、不同执行器、取消权限、列表投影和前端按钮已存在具体差异。 |

## 2. 现有系统架构

### 2.1 身份与授权链

1. **应用装配**　[`app/api/v3/app.py:246-287`](../../app/api/v3/app.py#L246-L287)、[`app/api/v3/app.py:311-343`](../../app/api/v3/app.py#L311-L343) 将数据库目录、会话、服务凭据和 `AuthorizationService` 装入上下文。[`app/api/v3/app.py:721-732`](../../app/api/v3/app.py#L721-L732) 的 HTTP 中间件设置响应头，业务权限由依赖项和处理函数调用授权器。启动时有条件注册不同版本的路由。
2. **用户身份**　[`app/api/v3/deps.py:119-240`](../../app/api/v3/deps.py#L119-L240) 区分 `none`、`local_token`、`local`、`oidc`。前两者是回环开发模式，`none` 使用隐式身份，`local_token` 支持本地开发令牌、服务令牌或开发者会话。[`app/security/local_access.py:47-83`](../../app/security/local_access.py#L47-L83) 会在启动时为开发主体确保默认高权限绑定，不能用这种模式验证普通成员隔离。
3. **企业会话**　常规 Local/OIDC 检查不透明 Cookie、空闲超时、用户启停、凭据版本、登录策略版本和签发来源。初始密码和恢复会话有额外限制。每次构造 Principal 从当前目录重新加载绑定。Cookie 变更请求由 `require_csrf` 校验，Bearer 走自身凭据链。见 [`app/security/identity_service.py:122-155`](../../app/security/identity_service.py#L122-L155)、[`app/security/identity_service.py:277-301`](../../app/security/identity_service.py#L277-L301)、[`app/persistence/identity_store.py:98-149`](../../app/persistence/identity_store.py#L98-L149)。
4. **实例治理**　用户、会话、登录策略和实例级凭据管理走 `InstanceAuthorizationService`，敏感变更要求近期重新认证。实例管理员不会自动获得工程角色。实例管理员配置的 OIDC 组映射能在正式登录后间接产生工程授权，属于另一条需要治理的授权来源。见 [`app/api/v3/identity_admin.py:61-89`](../../app/api/v3/identity_admin.py#L61-L89)、[`app/api/v3/identity_admin.py:163-256`](../../app/api/v3/identity_admin.py#L163-L256)、[`app/security/identity_service.py:93-110`](../../app/security/identity_service.py#L93-L110)、[`app/security/identity_config_service.py:112-150`](../../app/security/identity_config_service.py#L112-L150)。
5. **工程授权**　先从库中解析工作区和 owner，再检查存在性、可见性、最高适用角色、写入所需的精确绑定，以及部分操作的目标所有权。`require_executable_workspace` 另外强制叶子作用域。关键实现见 [`app/api/v3/app.py:1215-1240`](../../app/api/v3/app.py#L1215-L1240)、[`app/security/identity.py:79-106`](../../app/security/identity.py#L79-L106)、[`app/security/authorization.py:285-389`](../../app/security/authorization.py#L285-L389)、[`app/security/authorization.py:502-546`](../../app/security/authorization.py#L502-L546)。
6. **证据和审计**　`platform_audit` 记录工程决策，包含主体、作用域、目标、结果、请求 ID 和上下文。`platform_auth_events` 记录身份管理事件。团队审计读取要求 `tenant_admin`，实例事件由实例管理员查看。见 [`app/security/authorization.py:106-133`](../../app/security/authorization.py#L106-L133)、[`app/security/authorization.py:548-573`](../../app/security/authorization.py#L548-L573)、[`app/api/v3/app.py:989-1007`](../../app/api/v3/app.py#L989-L1007)、[`app/security/identity_service.py:77-82`](../../app/security/identity_service.py#L77-L82)、[`app/api/v3/identity_admin.py:258-262`](../../app/api/v3/identity_admin.py#L258-L262)。

### 2.2 角色、继承与实际操作

| 角色 | 可绑定范围 | 代表性权限与限制 |
|---|---|---|
| `viewer` | 团队、项目、工作区 | 读取设计与执行信息，也包括下载产物和导出。当前没有“可看但不可下载”的独立角色 |
| `developer` | 团队、项目、工作区 | 达到编辑、提交版本、验证任务、仿真配置、发起运行的最低门槛。在项目上可建工作区。对别人的共享工作区写入还需该处直接 developer |
| `project_admin` | 团队、项目 | 管项目资料、成员、注册表等。绑定在团队时覆盖多个项目，且通用成员动作也用于团队层。仍受工作区私有和写入约束 |
| `tenant_admin` | 仅团队 | 创建项目、管理团队设置和读取团队审计。默认不能读别人的私有工作区 |
| 工作区所有者 | 工作区属性 | 可管成员、决定共享。一般读写仍需满足动作最低角色。建空间时会另授 developer |

[`app/security/authorization.py:72-190`](../../app/security/authorization.py#L72-L190) 定义动作最低角色和工作区写操作集合。上级角色按最高值合并，没有负授权和就近覆盖。工作区写入另看所有者或共享空间的精确绑定。高于 developer 的操作还需要上级管理员角色。工作区成员管理专门走 `require_can_grant`，允许所有者管理和非所有者在可见时自助退出或降级，并限制自升。详见 [`app/security/authorization.py:391-449`](../../app/security/authorization.py#L391-L449)。

**同一个用户的例子**　用户在项目 A 为 developer，在同团队项目 B 无绑定，也没有团队绑定。A 下他人的共享空间可读、可下载，不能编辑。给该空间直接授 developer 后才可编辑。撤销此处 developer 后仍能通过 A 读取。若仅撤销 A 而保留该空间的 developer，当前规则仍能访问此共享空间。若 A 中另有他人的私有空间，两种绑定都不直接开放该私有空间。项目 B 不因这些授权开放。

### 2.3 前端入口与可复用组件

| 位置 | 已有能力 | 主要差距 |
|---|---|---|
| [`web/src/App.tsx:46-65`](../../web/src/App.tsx#L46-L65)、[`web/src/pages/AccessPage.tsx:6-11`](../../web/src/pages/AccessPage.tsx#L6-L11) | `/settings/access` 下分项目访问、用户与会话。`/enterprise` 重定向，另有项目列表、项目详情和三段工作区路由 | 管理入口的标签仍可能让用户混淆实例与工程范围 |
| [`web/src/pages/EnterprisePage.tsx:31-68`](../../web/src/pages/EnterprisePage.tsx#L31-L68)、[`web/src/pages/EnterprisePage.tsx:143-208`](../../web/src/pages/EnterprisePage.tsx#L143-L208) | 工作区选择、令牌、历史映射、创建、审计、会话，支持指定选中空间 | 成员操作依赖先选出一个工作区。空项目和仅有项目权限的管理员缺直接入口 |
| [`web/src/components/enterprise/SpaceGovernance.tsx:39-125`](../../web/src/components/enterprise/SpaceGovernance.tsx#L39-L125)、[`web/src/components/enterprise/SpaceGovernance.tsx:172-216`](../../web/src/components/enterprise/SpaceGovernance.tsx#L172-L216) | 可选团队、项目和工作区授权，可重提同一 subject 修改角色，按来源限制删除 | 只查工作区直接成员，撤销固定带工作区。成员需手填主体，撤销只刷新成员表 |
| [`web/src/components/enterprise/SpaceGovernance.tsx:466-556`](../../web/src/components/enterprise/SpaceGovernance.tsx#L466-L556)、[`web/src/components/enterprise/IdentityUsersPanel.tsx:8-59`](../../web/src/components/enterprise/IdentityUsersPanel.tsx#L8-L59) | 签发、复制、隐藏密钥和按 ID 撤销。实例管理员可维护用户、会话、凭据启停 | 工作区管理员缺本范围凭据清单。实例列表 API 有分页，[`web/src/api/identity.ts:69-99`](../../web/src/api/identity.ts#L69-L99) 的令牌接口没有暴露下一页 |
| [`web/src/pages/ProjectsPage.tsx:64-105`](../../web/src/pages/ProjectsPage.tsx#L64-L105)、[`web/src/pages/ProjectsPage.tsx:116-158`](../../web/src/pages/ProjectsPage.tsx#L116-L158) | 按租户与项目归组，从空间投影形成项目列表，新建项目后再建同名工作区 | 项目行角色取首次分组值。两步可部分成功。没有列出所有可管项目的独立查询 |
| [`web/src/pages/ProjectDetailPage.tsx:45-69`](../../web/src/pages/ProjectDetailPage.tsx#L45-L69)、[`web/src/pages/ProjectDetailPage.tsx:139-178`](../../web/src/pages/ProjectDetailPage.tsx#L139-L178) | 元数据、活动、可见工作区、设计汇总及 ETag 更新 | 成员链接跳到通用设置，未携带当前项目，建议原地增加成员页签 |
| [`web/src/components/WorkspaceSwitcher.tsx:48-51`](../../web/src/components/WorkspaceSwitcher.tsx#L48-L51)、[`web/src/pages/WorkspaceFlow.tsx:99-119`](../../web/src/pages/WorkspaceFlow.tsx#L99-L119) | 从会话的 spaces 做导航，窗口聚焦时刷新，按三段地址匹配 | `role !== "viewer"` 只适合粗略展示，不能表达委托、管理与运行等差异 |
| [`web/src/api/enterprise.ts:1379-1402`](../../web/src/api/enterprise.ts#L1379-L1402)、[`web/src/api/enterprise.ts:1566-1582`](../../web/src/api/enterprise.ts#L1566-L1582)、[`web/src/hooks/useEnterpriseSession.ts:18-51`](../../web/src/hooks/useEnterpriseSession.ts#L18-L51) | 已有会话、CSRF、取消加载及刷新机制。[`web/src/lib/enterpriseRoles.ts:21-85`](../../web/src/lib/enterpriseRoles.ts#L21-L85) 有角色工具 | 各页面会话快照可能不同步。保留现有客户端，统一变更后的失效通知 |
| [`web/src/components/enterprise/ProvisioningPanel.tsx:55-88`](../../web/src/components/enterprise/ProvisioningPanel.tsx#L55-L88)、[`web/src/components/enterprise/AuditPanel.tsx:33`](../../web/src/components/enterprise/AuditPanel.tsx#L33)、[`web/src/components/enterprise/IdentitySettingsPanel.tsx:16-32`](../../web/src/components/enterprise/IdentitySettingsPanel.tsx#L16-L32) | 范围创建、团队审计、OIDC 映射编辑 | 可复用表单、审计筛选和映射预览。项目管理员不应直接复用实例用户全表 |

### 2.4 数据结构与约束

| 存储 | 实际用途与关键约束 |
|---|---|
| `platform_tenants`、`platform_projects`、`platform_workspaces` | 主键分别为团队、团队加项目、团队加项目加工作区。工作区记录 owner 和 visibility，默认 private。[`app/persistence/platform_db.py:65-93`](../../app/persistence/platform_db.py#L65-L93) |
| `platform_memberships` | 三层共用，主键为 `(subject, scope_key)`。同时存层级、三个 ID、单个 role 和 source。团队键形如 `t//`，项目键 `t/p/`，工作区键 `t/p/w`。有团队层级索引和来源索引。[`app/persistence/platform_db.py:95-109`](../../app/persistence/platform_db.py#L95-L109) |
| `platform_project_metadata` | 资料、状态、版本、摘要和 owner。产品模型只有描述、状态可编辑，未见项目可见性开关。[`app/persistence/asset_schema.py:16-22`](../../app/persistence/asset_schema.py#L16-L22)、[`app/design/models.py:150-190`](../../app/design/models.py#L150-L190) |
| `platform_identity_users`、`platform_oidc_identities`、`platform_instance_auth` | 通用记录键、查询键、JSON、校验摘要和更新时间。用户查询键唯一，区分本地用户和按 issuer、sub 匹配的外部身份。[`app/persistence/identity_schema.py:10-40`](../../app/persistence/identity_schema.py#L10-L40)、[`app/persistence/identity_directory.py:29-63`](../../app/persistence/identity_directory.py#L29-L63)、[`app/security/identity_service.py:354-372`](../../app/security/identity_service.py#L354-L372) |
| `platform_sessions`、`platform_auth_session_context` | 会话摘要、撤销和过期时间，另存认证来源、版本及限制上下文。工程角色按请求解析，未固化在会话中。[`app/persistence/platform_db.py:112-127`](../../app/persistence/platform_db.py#L112-L127)、[`app/security/identity_service.py:157-194`](../../app/security/identity_service.py#L157-L194) |
| `platform_service_tokens`、`platform_auth_token_context` | 哈希唯一，记录独立 scope、owner 快照、role、有效期、撤销时间。附加记录保存签发者、启停和最后使用信息。[`app/persistence/platform_db.py:142-160`](../../app/persistence/platform_db.py#L142-L160)、[`app/persistence/identity_store.py:423-498`](../../app/persistence/identity_store.py#L423-L498) |
| `platform_audit`、`platform_auth_events`、`platform_auth_execution_context` | 工程授权、身份事件和运行委托分开保存。[`app/persistence/platform_db.py:162-182`](../../app/persistence/platform_db.py#L162-L182)、[`app/persistence/identity_schema.py:10-22`](../../app/persistence/identity_schema.py#L10-L22) |
| 设计、运行与对象存储 | 版本、文件和运行使用 scope_key，部分幂等键还包括发起人。产物命名关联完整作用域。[`app/persistence/unified_schema.py:21-126`](../../app/persistence/unified_schema.py#L21-L126)、[`app/storage/scoped.py:56-83`](../../app/storage/scoped.py#L56-L83) |

基础成员表与空间表的建表定义没有提供完整的跨表外键和层级一致性约束。创建项目、工作区时已有上级存在性检查及锁，见 [`app/persistence/space_store.py:134-209`](../../app/persistence/space_store.py#L134-L209)。多态主体、历史记录和配置导入仍依赖应用校验，不能据表名或缺少单独的 project_members 表推断缺少项目授权。

## 3. 功能覆盖矩阵

“已实现”表示能在源码追踪到相关逻辑。“存在风险”表示有具体的边界缺口或需要优先验证的行为，不代表已观察到事故。

| 范围 | 能力 | 状态 | 判断依据 |
|---|---|---|---|
| 数据模型 | 一个现有 Workspace 包含多个 Project | 未实现 | 父子顺序相反，团队可包含多个项目 |
| 数据模型 | 同一工作区多个成员，同一用户进入多个工作区 | 已实现 | 复合成员键允许多主体、多范围 |
| 数据模型 | 用户对不同项目有不同权限 | 已实现 | 能按项目分别绑定，上级权限仍取最大值 |
| 数据模型 | 项目私有或仅显式成员访问 | 未实现 | 未发现能切断租户权限继承的项目策略 |
| 数据模型 | 工作区默认访问策略 | 部分实现 | 默认 private，可逐个切换 shared，未见可配置的团队或项目创建默认值 |
| 数据模型 | 授予、修改和撤销 | 已实现 | 统一成员 API 支持三级，单行来源互斥，完整性风险见下文 |
| 工作区 | 查看成员 | 已实现 | 只列精确范围的直接成员。继承访问者、独立 Token 不在此清单中 |
| 工作区 | 添加成员、设置角色 | 已实现 | 所有者可授 viewer 或 developer。私有状态下授予他人不会立即开放 |
| 工作区 | 移除成员、自助退出 | 存在风险 | 可删除直接授权，残留继承和所有者绑定丢失未妥善处理 |
| 工作区 | 管理可见性 | 已实现 | 仅所有者且具备动作所需角色，支持私有和共享 |
| 项目 | 查看授权成员 | 部分实现 | 存储层通用 list_members 能查，未见供项目使用的成员 GET 和有效权限视图 |
| 项目 | 添加授权成员 | 已实现 | 通用 POST 支持项目范围，前端依赖选中工作区 |
| 项目 | 移除授权成员 | 部分实现 | DELETE 可按项目删除，当前页面撤销固定在工作区 |
| 项目 | 修改权限 | 部分实现 | 可重提覆盖，缺行内编辑、并发保护和继承效果提示 |
| 项目 | 设置访问策略 | 未实现 | 项目资料的 active 等状态不承担此职责 |
| 用户 | 本地与 OIDC 用户、停用、会话撤销 | 已实现 | 实例管理有独立检查，非管理员缺安全的授权对象选择器 |
| 安全 | 服务端授权、对象级匹配 | 部分实现 | 核心资源已接入，目录、异步任务及特殊入口见第 4、5 节 |
| 安全 | 跨工作区隔离 | 存在风险 | 私有数据有保护，成员来源、服务主体和元数据视图仍需收口 |
| 安全 | 跨项目隔离 | 存在风险 | 常规查询有范围限制，租户继承不能逐项目关闭，旧历史首次归属需确认 |
| 安全 | Service Token 范围及生命周期 | 存在风险 | 独立范围和角色，停用并发、主体复用和委托一致性见第 5 节 |
| 安全 | 权限变更审计 | 部分实现 | 授权决定、部分变更有记录，缺统一的提交成功证据 |
| 运行环境 | 实际 IdP 映射、存量授权、反向代理和撤权时延 | 尚无法确认 | 本阶段未访问部署环境和数据库数据 |

## 4. API 与撤权路径核对

### 4.1 路由覆盖

[`app/api/v3`](../../app/api/v3) 中 37 个文件共 286 处装饰器声明，按方法和路径去重为 275 组。155 个 GET、100 个 POST、13 个 PUT、10 个 PATCH、8 个 DELETE。按处理函数显式依赖分类，120 处含 `require_csrf`，107 处含 `get_identity`，40 处通过其他自定义依赖，19 处没有这类声明。统计省略 `get_context`。路由数既非已部署端点数，也不能换算成鉴权通过率。

- 19 处中，7 处涉及健康、登录方式、登录、回调与恢复，1 处 HTTP CLI 桥独立验证 Runner 凭据，11 处是物理实现目录、环境和配置查询。见 [`app/api/v3/http_cli_runner.py:23-45`](../../app/api/v3/http_cli_runner.py#L23-L45)、[`app/api/v3/implementation.py:285-534`](../../app/api/v3/implementation.py#L285-L534)。登录及回调有各自的流程校验。
- 6 处 POST 以身份依赖进行预览、结构或流程校验、候选查询。另有 Debug 取消和回归结果采集经二级依赖校验 CSRF。预览需要的动作可能高于普通读取，见 [`app/api/v3/ide_previews.py:63-87`](../../app/api/v3/ide_previews.py#L63-L87)、[`app/api/v3/unified_debug.py:62-70`](../../app/api/v3/unified_debug.py#L62-L70)、[`app/api/v3/unified_regression.py:72-80`](../../app/api/v3/unified_regression.py#L72-L80)。建议测试只读 POST 无业务写入。
- 11 组设计和差异接口存在同路径不同契约。[`app/api/v3/ide_routing.py:22-62`](../../app/api/v3/ide_routing.py#L22-L62) 依据 Accept 分发，需同时验证旧版和 IDE 版。[`app/api/v3/app.py:418-432`](../../app/api/v3/app.py#L418-L432)、[`app/api/v3/app.py:643-684`](../../app/api/v3/app.py#L643-L684) 还根据账本、统一运行环境、身份及功能开关进行装配。

| 资源族 | 实际防线及代表位置 |
|---|---|
| 项目、工作区 | 创建项目需团队 tenant_admin，创建工作区需项目 developer，代建另查管理员。切换可见性要求 owner。[`app/api/v3/app.py:763-842`](../../app/api/v3/app.py#L763-L842) |
| 成员、服务凭据 | 成员 POST/DELETE 走 require_can_grant，工作区成员 GET 只要求 READ。令牌管理要求 CREATE_RUN 和 owner 或项目管理员两道检查。[`app/api/v3/app.py:846-985`](../../app/api/v3/app.py#L846-L985)、[`app/api/v3/app.py:1299-1307`](../../app/api/v3/app.py#L1299-L1307) |
| 设计、版本、画布 | 解析工作区再校验动作。不可变版本读取还核对设计与版本归属。[`app/api/v3/designs.py:427-485`](../../app/api/v3/designs.py#L427-L485)、[`app/api/v3/ide_designs.py:196-281`](../../app/api/v3/ide_designs.py#L196-L281)、[`app/design/asset_store.py:125-153`](../../app/design/asset_store.py#L125-L153)、[`app/design/asset_revision_service.py:196-207`](../../app/design/asset_revision_service.py#L196-L207)、[`app/api/v3/canvas.py:95-147`](../../app/api/v3/canvas.py#L95-L147) |
| 任务、工作流、仿真配置 | 工作区动作加对象范围查找。[`app/api/v3/verification_tasks.py:63-97`](../../app/api/v3/verification_tasks.py#L63-L97)、[`app/api/v3/ide_workflows.py:191-205`](../../app/api/v3/ide_workflows.py#L191-L205)、[`app/api/v3/ide_profiles.py:171-184`](../../app/api/v3/ide_profiles.py#L171-L184) |
| 运行、报告、证据、账本 | 读取执行与下载分别判断，运行按 scope 加 ID 解析。[`app/api/v3/unified_runs.py:196-205`](../../app/api/v3/unified_runs.py#L196-L205)、[`app/api/v3/unified_reports.py:104-121`](../../app/api/v3/unified_reports.py#L104-L121)、[`app/api/v3/remote_execution_ledger.py:166-172`](../../app/api/v3/remote_execution_ledger.py#L166-L172)、[`app/api/v3/app.py:1077-1137`](../../app/api/v3/app.py#L1077-L1137) |
| 物理设计 | ORFS 按请求范围查版本和运行，证据另外校验动作和范围。[`app/api/v3/implementation.py:581-671`](../../app/api/v3/implementation.py#L581-L671)、[`app/api/v3/implementation.py:728-748`](../../app/api/v3/implementation.py#L728-L748)、[`app/api/v3/physical_risk.py:29-72`](../../app/api/v3/physical_risk.py#L29-L72)、[`app/persistence/orfs_run_store.py:243-269`](../../app/persistence/orfs_run_store.py#L243-L269) |
| 注册表、EDA Provider | 注册表与协议按作用域查。IDE Provider 先检查工作区，再使用项目级存储。需明确同项目共享语义。[`app/api/v3/registry.py:88-122`](../../app/api/v3/registry.py#L88-L122)、[`app/api/v3/protocols.py:87-137`](../../app/api/v3/protocols.py#L87-L137)、[`app/api/v3/ide_providers.py:211-236`](../../app/api/v3/ide_providers.py#L211-L236) |
| 设置、模型 | 个人设置按租户内有绑定和主体处理，个人模型还要求正式用户会话。组织及实例设置分别检查相应权限。[`app/api/v3/settings.py:211-235`](../../app/api/v3/settings.py#L211-L235)、[`app/api/v3/model_connections.py:36-43`](../../app/api/v3/model_connections.py#L36-L43)、[`app/api/v3/oidc_admin.py:208-225`](../../app/api/v3/oidc_admin.py#L208-L225) |
| 旧版兼容 | v3 内的 `/v2` 兼容入口显式取工作区并校验，见 [`app/api/v3/compat_v2.py:93-188`](../../app/api/v3/compat_v2.py#L93-L188)。独立旧应用 [`app/api/app.py:213-223`](../../app/api/app.py#L213-L223)、[`app/api/v2/app.py:275-283`](../../app/api/v2/app.py#L275-L283) 使用独立的可选 Bearer 机制。是否另行发布或共享存储尚无法确认 |

### 4.2 权限变更后何时生效

| 路径 | 已有行为和限制 |
|---|---|
| 普通会话 | 下次走身份依赖时重读数据库。移除一条权限不注销会话，其他合法权限保留。用户停用或重设密码会影响企业会话版本。正在处理的请求没有统一的即时中断保证 |
| OIDC 组 | 正式登录回调刷新 `idp_group`，只保留本次命中项。外部组变化与下一次登录之间存在时间窗。[`app/api/v3/auth.py:97-122`](../../app/api/v3/auth.py#L97-L122)、[`app/persistence/space_store.py:259-309`](../../app/persistence/space_store.py#L259-L309) |
| 运行事件 SSE | 连接建立时检查，经循环约每 5 秒重取身份和授权，失败结束连接。该时间为检查间隔，非硬实时保证。[`app/api/v3/execution.py:81`](../../app/api/v3/execution.py#L81)、[`app/api/v3/execution.py:292-316`](../../app/api/v3/execution.py#L292-L316)、[`app/api/v3/execution.py:553-557`](../../app/api/v3/execution.py#L553-L557) |
| 服务凭据 | 每次认证检查哈希、过期、撤销和附加启停状态。角色来自凭据。删除同名 membership、停用签发人、注销签发人会话均不直接撤销该凭据。仍受当前私有可见性约束。[`app/persistence/identity_store.py:544-582`](../../app/persistence/identity_store.py#L544-L582)、[`app/persistence/identity_store.py:626-632`](../../app/persistence/identity_store.py#L626-L632) |
| 统一执行器与模型 | 提交时记录委托，统一 Worker 在准备前检查并传入复核回调，模型另复核账号或凭据。会话注销和长期执行委托失效语义需要区分。[`app/api/v3/unified_runs.py:399-417`](../../app/api/v3/unified_runs.py#L399-L417)、[`app/security/execution_authorization.py:16-52`](../../app/security/execution_authorization.py#L16-L52)、[`app/scheduling/unified_worker.py:146-162`](../../app/scheduling/unified_worker.py#L146-L162)、[`app/settings/model_execution.py:232-254`](../../app/settings/model_execution.py#L232-L254) |
| ORFS | 普通队列和常驻配对实验各有实现，复核力度与统一执行器不同。不能承诺撤权后所有排队或运行中的工具立即停止，见下节 |

## 5. 问题清单与证据

P0 为扩大委托范围前应解决的权限边界，P1 为交付可用的项目治理所需能力，P2 为规模化与体验完善。并发、历史数据和部署条件引起的现象均为静态风险推断。

### P0 · 权限边界

| 编号 | 发现与影响 | 证据与最小修正 |
|---|---|---|
| A1 | **工作区成员管理没有始终绑定到本次凭据范围。** 所有者字段允许 service 主体。成员专用判断接受 owner 或本人，缺角色时回退 developer，按主体字符串匹配，未强制浏览器用户或当前 Token 的精确范围。若相同服务名被多空间复用，不能以身份同名推导管理权 | [`app/api/v3/schemas.py:250-274`](../../app/api/v3/schemas.py#L250-L274)、[`app/security/authorization.py:466-500`](../../app/security/authorization.py#L466-L500)、[`app/api/v3/deps.py:223-232`](../../app/api/v3/deps.py#L223-L232)。治理动作优先限定获准的人类主体，保留受控开发模式，服务身份例外必须逐凭据、逐范围明示。先盘点历史 service owner，提供交接路径 |
| A2 | **成员角色上限和最后管理员保护不完整。** 团队级 project_admin 可匹配团队 MANAGE_MEMBERS。覆盖时只检查新角色，删除时才比较原角色，未始终保护高权限目标。当前实例最后一个本地管理员保护不适用于团队和项目。所有者也可能失去维持普通读写所需的直接绑定 | [`app/security/scope.py:61-65`](../../app/security/scope.py#L61-L65)、[`app/security/authorization.py:411-449`](../../app/security/authorization.py#L411-L449)、[`app/security/identity_service.py:293-297`](../../app/security/identity_service.py#L293-L297)。团队治理限定 tenant_admin，按目标层复核原角色、新角色和本人规则。事务内保护最后可管理主体和 owner 的必要绑定，保留明确的恢复流程 |
| A3 | **手工与 IdP 授权来源保护不对称。** 删除会拒绝 IdP 来源，但普通写入能把同键记录改为 manual。后续组同步优先保留 manual。OIDC 配置还能直接声明工作区绑定，未走工作区所有者的手工授予流程。多条组规则命中同一键时写入次序决定保留值 | [`app/api/v3/app.py:853-893`](../../app/api/v3/app.py#L853-L893)、[`app/persistence/space_store.py:225-305`](../../app/persistence/space_store.py#L225-L305)、[`app/security/oidc.py:474-503`](../../app/security/oidc.py#L474-L503)、[`app/security/oidc.py:538-548`](../../app/security/oidc.py#L538-L548)。普通编辑禁止覆盖 IdP 行。配置发布时校验实际目标和可委托范围，冲突显式拒绝或按已审定规则归并。工作区直接写权限应有 owner 认可的范围约束 |
| A4 | **服务凭据停用存在并发覆盖风险。** 认证读出整份凭据上下文，更新 last_used_at 后整份回写。管理员启停也修改同一文档。两处读取未取同一行锁。并发时旧值可能覆盖已停用状态。与主表永久撤销标志是两个不同问题 | [`app/persistence/identity_store.py:567-575`](../../app/persistence/identity_store.py#L567-L575)、[`app/api/v3/identity_admin.py:249-255`](../../app/api/v3/identity_admin.py#L249-L255)、[`app/persistence/identity_directory.py:29-60`](../../app/persistence/identity_directory.py#L29-L60)。两条写路径使用相同锁顺序和最新值，或拆分使用统计，保持摘要一致。并发集成测试要求停用提交后后续认证持续失败 |
| A5 | **令牌空间清单和实际访问范围不同源。** Token 仅构造一条冻结绑定，`_spaces` 却按主体读取其所有归属及数据库绑定。它也不会单靠 Token 生成工作区行。因此同名服务凭据的列表可能多出其他范围的元数据，或缺少实际可用范围。此处不能推断设计正文可跨域读取 | [`app/api/v3/app.py:1243-1273`](../../app/api/v3/app.py#L1243-L1273)、[`app/persistence/space_store.py:426-507`](../../app/persistence/space_store.py#L426-L507)、[`app/persistence/identity_store.py:576-582`](../../app/persistence/identity_store.py#L576-L582)。服务主体只投影本凭据覆盖且通过当前可见性校验的资源。人类会话与令牌均使用同一资源判断 |
| A6 | **后台撤权语义不一致。** 普通 ORFS 从入队到领取、执行未见与统一 Worker 等价的用户或 Token 复核。常驻配对试验只接受人类，轮询按 actor 重载绑定，未见同步检查企业账号启停。模型链会检查强制改密，统一 Worker 用户分支主要检查 enabled | [`app/tools/eda/orfs_manager.py:145-179`](../../app/tools/eda/orfs_manager.py#L145-L179)、[`app/tools/eda/orfs_manager.py:239-293`](../../app/tools/eda/orfs_manager.py#L239-L293)、[`app/api/v3/orfs_experiments.py:54-68`](../../app/api/v3/orfs_experiments.py#L54-L68)、[`app/api/v3/orfs_experiments.py:89-105`](../../app/api/v3/orfs_experiments.py#L89-L105)。复用执行委托校验，在排队转执行、重试及继续实验前复核凭据和实际动作。长任务定义安全停止点和失败归档，禁止将撤权记录为成功 |
| A7 | **成员写入、来源检查和审计不在同一事务。** 读取旧值、判断、写入各自独立。DELETE 在完成授权前已按成员存在性和来源分支，结果可能透露状态。授权同意先于写库，更新失败或并发覆盖时不能据此认定授权变更成功 | [`app/api/v3/app.py:846-894`](../../app/api/v3/app.py#L846-L894)、[`app/security/authorization.py:426-449`](../../app/security/authorization.py#L426-L449)、[`app/persistence/space_store.py:234-257`](../../app/persistence/space_store.py#L234-L257)、[`app/persistence/space_store.py:311-345`](../../app/persistence/space_store.py#L311-L345)。先判断是否可管理该范围，再锁定并校验目标、执行变更、同事务记录结果。拒绝事件单独保留，不写入密钥 |
| A8 | **首次映射未归属的历史数据需要额外信任依据。** 当前校验目标工作区管理权和旧产物清单，映射表防止重复归属。归档查询可接受特定无范围证据的旧行。此类存量是否存在尚无法确认 | [`app/api/v3/app.py:1011-1037`](../../app/api/v3/app.py#L1011-L1037)、[`app/persistence/legacy_store.py:64-116`](../../app/persistence/legacy_store.py#L64-L116)、[`app/persistence/run_store.py:462-478`](../../app/persistence/run_store.py#L462-L478)。保留有归属证据的只读历史，对无来源证明的首次归属要求受信迁移审批和源、目标双重核对，禁止由目标管理员单方认领 |

### P1 · 访问策略与可见性

| 编号 | 问题 | 建议和依据 |
|---|---|---|
| B1 | 缺项目成员列表及限制继承策略。移除项目授权后，团队权限或子工作区授权可能仍在 | 复用 [`app/persistence/space_store.py:338-360`](../../app/persistence/space_store.py#L338-L360) 的精确查询。分开展示直接、继承、仅工作区、服务凭据，变更前后显示剩余权限 |
| B2 | 项目清单来自 `/spaces`。团队成员可能有某项目的继承权限，但该项目无可见工作区也无直接项目行时不会列出。反过来，只有工作区绑定的人可能看到项目入口却无项目详情权限 | [`app/persistence/space_store.py:409-508`](../../app/persistence/space_store.py#L409-L508)、[`web/src/pages/ProjectsPage.tsx:64-88`](../../web/src/pages/ProjectsPage.tsx#L64-L88)。提供按权限过滤的项目目录，区分“进入工作区”和“查看项目详情” |
| B3 | 前端新建项目条件包含团队级 project_admin，服务端和创建面板要求 tenant_admin。令牌按钮仅凭项目管理员即可显示，但后端还要求该工作区 CREATE_RUN | [`web/src/pages/ProjectsPage.tsx:96-105`](../../web/src/pages/ProjectsPage.tsx#L96-L105)、[`web/src/components/enterprise/ProvisioningPanel.tsx:55-57`](../../web/src/components/enterprise/ProvisioningPanel.tsx#L55-L57)、[`web/src/components/enterprise/SpaceGovernance.tsx:80-98`](../../web/src/components/enterprise/SpaceGovernance.tsx#L80-L98)、[`app/api/v3/app.py:932-940`](../../app/api/v3/app.py#L932-L940)。由服务端返回操作能力，收紧界面条件 |
| B4 | 私有空间的既有绑定仍可能出现在 session.roles，包含范围和 owner。空间列表能隐藏它，授权器能拒绝正文。工作区成员 GET 仅需 READ，项目活动向项目读者返回活动主体、目标和 context，设计与空间总数按全项目统计 | [`app/api/v3/auth.py:143-152`](../../app/api/v3/auth.py#L143-L152)、[`app/api/v3/schemas.py:166-185`](../../app/api/v3/schemas.py#L166-L185)、[`app/api/v3/app.py:896-918`](../../app/api/v3/app.py#L896-L918)、[`app/design/asset_project.py:40-55`](../../app/design/asset_project.py#L40-L55)、[`app/design/asset_project.py:102-120`](../../app/design/asset_project.py#L102-L120)。先明确成员身份及统计的可见级别。普通读者使用最小字段，成员与安全活动要求管理权限，保留兼容投影迁移期 |
| B5 | 共享工作区或项目存在但无角色时通常为 403，不存在或不可见私有空间为 404。部分入口提前做存在性或 owner 判断，拒绝审计不完整 | [`app/security/authorization.py:299-346`](../../app/security/authorization.py#L299-L346)、[`app/security/authorization.py:385-389`](../../app/security/authorization.py#L385-L389)、[`app/api/v3/app.py:879-885`](../../app/api/v3/app.py#L879-L885)。对无可见权的主体统一不存在语义，对可见但操作不足返回 403，内部记录具体原因 |
| B6 | 环境目录能从数据库读取镜像引用、摘要、工具版本及能力，未见此路由要求认证。EDA Provider 列表由工作区入口读取项目配置。普通 ORFS 允许 project 范围，实验要求工作区。Job 取消允许工作区 owner 代操作，统一 Run 取消按发起人或管理员判断 | [`app/api/v3/implementation.py:387-489`](../../app/api/v3/implementation.py#L387-L489)、[`app/api/v3/ide_providers.py:211-222`](../../app/api/v3/ide_providers.py#L211-L222)、[`app/api/v3/implementation.py:538-548`](../../app/api/v3/implementation.py#L538-L548)、[`app/api/v3/execution.py:242-250`](../../app/api/v3/execution.py#L242-L250)、[`app/api/v3/execution.py:495-501`](../../app/api/v3/execution.py#L495-L501)、[`app/api/v3/unified_runs.py:426-446`](../../app/api/v3/unified_runs.py#L426-L446)。静态目录与实例配置分开。项目共享资源独立授权。新执行要求明确工作区，保留原范围历史读取。旧路径仍按 scope 查版本，未证实绕过 |
| B7 | 主体格式验证不等于用户存在。成员、owner、Token 主体校验强度不同。创建工作区与 owner developer 授予分两次写入，列表还会为 owner 合成 developer。异常中断可能显示能编辑但实际失败 | [`app/api/v3/schemas.py:250-274`](../../app/api/v3/schemas.py#L250-L274)、[`app/api/v3/schemas.py:293-315`](../../app/api/v3/schemas.py#L293-L315)、[`app/api/v3/schemas.py:346-372`](../../app/api/v3/schemas.py#L346-L372)、[`app/security/identity.py:62-75`](../../app/security/identity.py#L62-L75)、[`app/api/v3/app.py:809-818`](../../app/api/v3/app.py#L809-L818)、[`app/persistence/space_store.py:495-505`](../../app/persistence/space_store.py#L495-L505)。复用主体规范，校验有效账号，显式处理预授权，工作区与必要绑定原子创建 |
| B8 | 服务令牌的治理资格、有效期和范围分散。接口校验允许最长 365 天，v3 签发另限 90 天。配额按服务主体与团队计。私有空间中普通服务主体即使已签发也会被可见性挡住 | [`app/api/v3/app.py:922-961`](../../app/api/v3/app.py#L922-L961)、[`app/persistence/identity_store.py:437-495`](../../app/persistence/identity_store.py#L437-L495)、[`app/security/authorization.py:528-546`](../../app/security/authorization.py#L528-L546)。统一新签发规则，提前解释不可用原因。存储层也应验证新凭据为精确工作区，历史凭据先审阅。保持现有私有保护 |

### P2 · 可维护性

- 成员表主键以 subject 开头。范围成员查询按 scope_key 过滤并按 subject 排序，现有索引不专门覆盖此模式。先取得真实执行计划和基数，再决定是否加 `(scope_key, subject)`。
- [`app/api/v3/identity_admin.py:204-215`](../../app/api/v3/identity_admin.py#L204-L215) 先扫描有限的会话上下文再筛选用户。大实例上不能据此断定该用户没有其他会话。按用户查询和分页，区分无数据、已截断和查询失败。
- [`app/persistence/unified_backup.py:53-63`](../../app/persistence/unified_backup.py#L53-L63) 的执行备份清单不覆盖完整身份和权限数据。另行核查受控备份和恢复流程。不得将令牌明文或身份密钥加入工程导出包。

## 6. 推荐目标架构

### 6.1 三个范围共用一套授权逻辑

1. **团队空间管理**。由现有 tenant_admin 负责团队成员和跨项目授权。已有工作区 owner 仍只管本空间。希望某位 owner 管理项目 A、B 时，由上级管理员在 A、B 单独委托，C 不变。严禁把工作区 owner、项目资料 owner 或实例管理员批量转换为 tenant_admin。
2. **项目委托**。若允许受托人同时管理项目资料和注册表，直接使用项目级 project_admin。若只许管理成员，先由现有管理员代管。确需委托时在现有角色体系增加仅适用于项目的成员管理角色，并给成员动作单独的显式判定，不能简单塞入数值排序从而附带设计、运行或下载权。受托人默认只能管理 viewer、developer，不能管理管理员或自身权限。
3. **设计工作区**。保留 owner、private/shared 和精确 developer 写入规则。禁止因项目管理权自动开放私有 RTL。项目管理员可开放项目入口，工作区 owner 决定是否共享和授予写权限。创建时需要协作可显式选择共享，默认仍私有。
4. **服务端统一决策**。在 `AuthorizationService` 内抽出不写审计的可复用判定，接受主体、当前范围事实、访问策略、动作与可选目标，返回允许与否、直接角色、继承来源及原因。执行路径继续调用现有 `authorize` 及专用入口并记录审计。列表批量加载范围事实，复用相同规则，避免逐项写拒绝日志或逐个查询。前端能力只用于显示，服务端每次重新判断。
5. **两条独立治理链**。实例侧负责账号、身份源和凭据状态。工程侧负责资源授权。OIDC 组映射发布时进行目标范围和授权上限验证，登录时复核目标仍有效。默认禁止手工接管 IdP 来源。需要持续同步时另设重新认证或目录同步机制，并设定可验收的撤权时限。

### 6.2 建议的项目策略

下表为待实施契约。第一版只增加一个可选的项目策略，避免引入第二套 ACL。

| 判断项 | `inherit` 兼容模式 | `explicit` 限定成员模式 |
|---|---|---|
| 项目访问 | 维持现有最高覆盖角色 | 先要求精确项目绑定，普通团队角色不再抬高项目数据权限 |
| 私有工作区 | 仍按 owner 与应急读取规则 | 通过项目门槛后再看工作区规则。切换前必须处理只有子授权的 owner，避免锁死 |
| 共享工作区 | 维持上级可读、精确成员可写 | 项目门槛和工作区权限同时满足。建议项目 viewer 作为只读上限，精确 developer 不能越过该上限 |
| 只有子工作区授权的用户 | 保留原有共享空间访问 | 切换前列出影响。未获项目批准则暂停生效，保留记录以供核查。重新授权时明确是否恢复旧子授权 |
| 管理和应急 | 维持现有管理员职责，落实 P0 修正 | 团队管理员保留恢复及授权管理入口，不隐式授予工程数据读取。紧急只读权限单独批准、限定范围并审计 |
| 服务凭据 | 保留独立生命周期和原有工作区上限 | 要求逐凭据纳入项目允许清单或采用切换前暂停、经批准后重签。首版优先暂停并重签，旧 Token 不能自动重新取得权限 |

限定模式应在项目、子工作区、注册表、模型、Provider、报告、下载、通知、运行委托与空间发现使用同一判定。直接检查 `principal.has_role` 的旁路也需改用同一决策。保持 `role_in` 现有通用含义，策略在当前具体范围的决策中生效。切换前必须预览成员、所有者、凭据、继承权和队列影响。未解决的关键依赖阻止切换，禁止自动扩大授权。

### 6.3 前端交互

- **项目详情 → 成员与访问**。顶部固定当前团队和项目，显示访问策略。表格展示成员、直接角色、继承来源、有效操作、工作区范围、状态。提供“添加成员”“修改角色”“移除直接授权”。从项目页进入无需先建工作区。
- **工作区 → 共享与成员**。保留现有选择器。区分直接成员、可继承读取者、待共享后生效的成员和机器凭据。私有空间添加他人时明确提示当前不生效，切换共享前展示将新增的读取人群和下载权限。
- **授权对象选择**。只返回允许管理的范围内可授权对象的最小信息。非成员加入可沿用精确主体 ID，经服务端验证或由团队管理员邀请。普通项目管理员不能取得全实例目录。IdP 行标注来源并只读。
- **移除确认**。展示变更后的实际效果，例如“移除工作区编辑权后，仍可通过项目角色读取和下载”。单独列明未受影响的子授权、同名凭据和运行委托。不要把“删除此行”显示为“完全撤权”。提交后同步刷新会话、空间切换器、项目列表、成员表和当前路由。丧失访问时清除该范围的缓存并回到可访问的项目。
- **令牌**。工作区只显示脱敏记录，提供角色、签发者、状态、到期、最近使用和撤销。实例启停与永久撤销分别命名，沿用一次性密钥展示。

## 7. 改动范围与交付顺序

以下均为规划，尚未实施。

### 7.1 API 及数据

| 顺序 | 变更 | 最小契约 |
|---|---|---|
| P0 | 保留 `POST /api/v3/memberships` 与 `DELETE /api/v3/memberships` | 统一目标预校验、来源、授权上下限和事务。支持可选 If-Match 或期望角色防止陈旧提交，原有成功响应保持兼容。并发冲突返回 409 或 412 |
| P0 | 保留工作区创建、可见性、签发、撤销及实例启停路径 | 必要绑定同事务创建，凭据状态一致更新。旧接口继续接受既有合法请求，对新拒绝行为给出稳定错误码 |
| P1 | 新增 `GET /api/v3/projects/{tenant}/{project}/members` | 复用精确成员查询和现有角色枚举，分页。管理员可查看直接与继承来源，隐藏无权查看的私有空间。普通用户仅获取自己的权限 |
| P1 | 新增 `GET /api/v3/projects?tenant=…`，按需新增 `GET /api/v3/tenants/{tenant}/members` | 项目发现覆盖空项目。团队成员查询限定授权管理者，先支持精确 subject 和分页，不开放全实例检索 |
| P1 | 扩展 `/api/v3/auth/session`、`/api/v3/spaces` 与工作区成员响应 | 对可见资源增量返回可选 `capabilities`、`direct_role`、`inherited_role` 和来源。原字段保持兼容。对会泄露私有范围的旧投影先核查客户端、再脱敏 |
| P1 | 新增 `GET /api/v3/workspaces/{tenant}/{project}/{workspace}/service-tokens` | 仅可管该空间令牌者可查，分页，按完整范围过滤，不返回明文、密钥哈希或跨域元数据 |
| P1 后段 | 新增 `GET/PATCH /api/v3/projects/{tenant}/{project}/access-policy` | 受权管理员可预览影响。提交要求版本前提和审计。遵循现有 IDE 协商方式或显式注册普通 v3，不重复注册同一路径 |
| P2 | 有真实需求再扩角色和默认值 | 自定义操作限制、租户级创建默认值、批量授权与 IdP 持续同步单独评估 |

**数据库最小改动**

- 项目成员查看、授权、撤销、来源保护及工作区能力投影可先复用 `platform_memberships`，不新增平行成员表或角色表。优先用现有事务、条件写、范围锁、`platform_audit.context_json` 记录成功变更与来源。授权允许和写入成功分开标记，关联同一 request_id。
- 统一执行委托可复用 `platform_auth_execution_context` 的结构。ORFS 若共用此表，先验证记录键命名空间不会与统一 Run 冲突，使用带类型的稳定键，存主体类型、凭据 ID、精确范围、所需动作，不存 Cookie 和密钥。历史无委托任务保持只读或要求明确重新提交。
- 项目策略可增加一张小型 `platform_project_access_policy`，主键 `(tenant_id, project_id)`，外键指向项目，含 `mode`、`version`、`updated_by`、`updated_at`。缺行视作兼容模式，读取错误或未知模式应拒绝。避免改变现有项目资料 checksum。策略切换与旧凭据处置须原子生效，首版可复用永久撤销并在明确批准后重签，需单独确认影响。
- 暂不改变成员主键。如确需同一范围同时保留人工和 IdP 两份授权，再安排来源拆分迁移、确定性合并和精确撤销。现阶段先阻止隐式覆盖。

### 7.2 涉及的文件

| 优先级 | 预计修改位置 | 工作内容 |
|---|---|---|
| P0 后端 | [`app/security/authorization.py`](../../app/security/authorization.py)、[`app/api/v3/app.py`](../../app/api/v3/app.py)、[`app/api/v3/schemas.py`](../../app/api/v3/schemas.py)、[`app/persistence/space_store.py`](../../app/persistence/space_store.py)、[`app/persistence/identity_store.py`](../../app/persistence/identity_store.py) | 统一范围事实、主体与旧新角色判断，令牌投影和事务。成员变更编排放入小型服务，控制器只解析和调用 |
| P0 身份 | [`app/api/v3/identity_admin.py`](../../app/api/v3/identity_admin.py)、[`app/persistence/identity_directory.py`](../../app/persistence/identity_directory.py)、[`app/security/identity_config_service.py`](../../app/security/identity_config_service.py)、[`app/security/identity_service.py`](../../app/security/identity_service.py)、[`app/security/oidc.py`](../../app/security/oidc.py) | 复用带锁读取，约束 IdP 目标、来源及覆盖，明确实例与团队治理职责 |
| P0 执行 | [`app/security/execution_authorization.py`](../../app/security/execution_authorization.py)、[`app/api/v3/implementation.py`](../../app/api/v3/implementation.py)、[`app/api/v3/orfs_experiments.py`](../../app/api/v3/orfs_experiments.py)、[`app/tools/eda/orfs_manager.py`](../../app/tools/eda/orfs_manager.py)、[`app/persistence/legacy_store.py`](../../app/persistence/legacy_store.py) | 复用委托复核，通过回调传递执行资格，验证历史归属。避免在 API 或 LangGraph 节点加入 EDA 执行逻辑 |
| P1 后端 | [`app/api/v3/auth.py`](../../app/api/v3/auth.py)、[`app/api/v3/ide_projects.py`](../../app/api/v3/ide_projects.py)、[`app/api/v3/ide_providers.py`](../../app/api/v3/ide_providers.py)、[`app/api/v3/execution.py`](../../app/api/v3/execution.py)、[`app/design/asset_project.py`](../../app/design/asset_project.py)、[`app/persistence/platform_db.py`](../../app/persistence/platform_db.py) 及相应迁移定义 | 项目清单、权限投影、最小化元数据、策略与统一查询。核查 [`app/api/v3/unified_runs.py`](../../app/api/v3/unified_runs.py)、[`app/api/v3/compat_v2.py`](../../app/api/v3/compat_v2.py) 的取消和执行契约 |
| P1 前端 | [`web/src/pages/AccessPage.tsx`](../../web/src/pages/AccessPage.tsx)、[`web/src/pages/EnterprisePage.tsx`](../../web/src/pages/EnterprisePage.tsx)、[`web/src/components/enterprise/SpaceGovernance.tsx`](../../web/src/components/enterprise/SpaceGovernance.tsx)、[`web/src/pages/ProjectsPage.tsx`](../../web/src/pages/ProjectsPage.tsx)、[`web/src/pages/ProjectDetailPage.tsx`](../../web/src/pages/ProjectDetailPage.tsx) | 复用工作区和项目页面，抽出共享成员表及授予表单，保留范围上下文 |
| P1 前端 | [`web/src/api/enterprise.ts`](../../web/src/api/enterprise.ts)、[`web/src/api/identity.ts`](../../web/src/api/identity.ts)、[`web/src/hooks/useEnterpriseSession.ts`](../../web/src/hooks/useEnterpriseSession.ts)、[`web/src/lib/enterpriseRoles.ts`](../../web/src/lib/enterpriseRoles.ts)、[`web/src/components/WorkspaceSwitcher.tsx`](../../web/src/components/WorkspaceSwitcher.tsx)、[`web/src/pages/WorkspaceFlow.tsx`](../../web/src/pages/WorkspaceFlow.tsx) | 接入服务端能力与分页，统一刷新，兼容旧响应 |
| P2 | [`web/src/components/enterprise/IdentityUsersPanel.tsx`](../../web/src/components/enterprise/IdentityUsersPanel.tsx)、[`web/src/components/enterprise/IdentitySettingsPanel.tsx`](../../web/src/components/enterprise/IdentitySettingsPanel.tsx)、[`web/src/components/enterprise/AuditPanel.tsx`](../../web/src/components/enterprise/AuditPanel.tsx)、[`web/src/pages/AccessWorkbench.css`](../../web/src/pages/AccessWorkbench.css) | 分页、映射冲突提示、审计筛选和可访问性 |

## 8. 测试计划与验收

### 已有基线

本次仅阅读测试，未执行，不能据此宣称通过。

- [`tests/unit/test_workspace_action_gating.py:86-264`](../../tests/unit/test_workspace_action_gating.py#L86-L264) 覆盖动作分类、直接绑定、私有特批、工作区授权、自助退出和审计上下文。
- [`tests/integration/test_workspace_sharing_mysql.py:302-554`](../../tests/integration/test_workspace_sharing_mysql.py#L302-L554)、[`tests/integration/test_workspace_discovery_mysql.py:196-358`](../../tests/integration/test_workspace_discovery_mysql.py#L196-L358) 覆盖共享读写、拒绝提交、管理员边界与可见性变化。
- [`tests/integration/test_space_projection_consistency_mysql.py:121-270`](../../tests/integration/test_space_projection_consistency_mysql.py#L121-L270) 明确区分原始角色与可发现空间。若要收窄原始字段，需显式审查兼容约定，另加最小化投影断言。
- [`tests/unit/test_enterprise_identity.py:55-107`](../../tests/unit/test_enterprise_identity.py#L55-L107)、[`tests/unit/test_identity_admin_api.py:63-102`](../../tests/unit/test_identity_admin_api.py#L63-L102)、[`tests/integration/test_enterprise_identity_mysql.py:68-92`](../../tests/integration/test_enterprise_identity_mysql.py#L68-L92) 已覆盖实例管理员与工程权限分离、CSRF、恢复以及本地管理员并发保护。[`tests/integration/test_service_token_quota_mysql.py:50`](../../tests/integration/test_service_token_quota_mysql.py#L50) 可复用配额测试基础。
- [`web/src/components/enterprise/SpaceGovernance.test.tsx:128-220`](../../web/src/components/enterprise/SpaceGovernance.test.tsx#L128-L220)、[`web/src/pages/EnterprisePage.test.tsx`](../../web/src/pages/EnterprisePage.test.tsx)、[`web/src/hooks/useEnterpriseSessionIsolation.test.tsx`](../../web/src/hooks/useEnterpriseSessionIsolation.test.tsx) 可扩充角色与切换测试。

### 必补测试

使用隔离测试库与测试对象存储。准备两个团队，各含同名项目，项目内含同名的共享、私有工作区，受测主体包括 owner、仅有上级角色者、直接成员、无关用户、仅实例管理员、IdP 用户和两个同名不同范围的服务凭据。

| 优先级 | 建议新增测试文件或测试组 | 验收条件 |
|---|---|---|
| P0 | `test_membership_authority_matrix.py`、`test_membership_mutation_mysql.py` | 覆盖三级权限、本人降级、越级修改、最后管理员、owner 必要绑定、无效账号、IdP 来源冲突、两管理员并发、写入失败回滚。拒绝不产生授权和成功事件 |
| P0 | `test_token_scope_and_revocation_mysql.py` | 同名服务凭据互不列出、治理或操作另一范围。启停与使用时间并发更新后状态正确。永久撤销不能恢复，成员撤销不冒充凭据撤销 |
| P0 | `test_access_revocation_execution.py` | 同一 Cookie 复用、事件流、统一 Worker、ORFS 排队、试验轮询、模型和重试分开验证。账号停用、改密限制、手工降级、凭据失效时不得再启动未经授权的阶段 |
| P0 | `test_legacy_scope_ownership_mysql.py` | 已归属与未归属数据均有明确来源要求，错误映射不写库，不泄露报告或附件 |
| P1 | `test_project_access_policy_mysql.py`、`test_api_scope_matrix.py` | 两种策略下验证项目目录、直达、搜索、游标、版本、证据、导出、日志、物理产物和 Provider。跨团队、跨项目、兄弟空间均检查正文、数量、事件和副作用。覆盖不同 Accept 与 v3 兼容入口 |
| P1 | `ProjectMembers.test.tsx` 及既有页面测试 | 无工作区也能管理项目，修改只影响选中范围。显示直接与剩余权限，IdP 行不可手改，失权刷新退出，后端拒绝不显示成功 |
| P2 | 目录分页、备份恢复、IdP 多组与迁移回归 | 大量成员分页稳定，恢复后不会自动开放访问，历史凭据无明文，策略和范围索引可核对 |

## 9. 兼容性、上线与回退

| 对象 | 影响与保护 |
|---|---|
| 现有项目、工作区和历史证据 | 不改三段 ID、URL、scope_key、run_id、对象路径和历史 owner，项目资料不转为授权依据。新策略缺行沿用原继承。只为经批准项目切换 |
| 用户与 OIDC | 先只读盘点租户级 project_admin、只有子权限的成员、失配 owner、同键来源和无效主体。现有单行无法还原被覆盖的历史来源，须对照受信审计与映射，不猜测补权 |
| CLI 和服务令牌 | [`app/workflow/unified/cli.py:47-74`](../../app/workflow/unified/cli.py#L47-L74)、[`app/workflow/unified/cli.py:96-112`](../../app/workflow/unified/cli.py#L96-L112) 已显式带三段作用域与 Bearer。保留命令和 `CDA_SERVICE_TOKEN`。新策略、服务 owner 收紧、治理动作限制可能影响自动化，先出受影响清单并迁移。若撤销旧令牌，回退也不能自动复活 |
| API 与老前端 | 优先增量字段和新 GET，已有成员写接口继续使用。权限收紧可能出现新的拒绝，应记录响应契约和替代操作。新客户端遇到旧服务缺能力字段时保守显示，高风险按钮保持关闭。核对旧应用与 v3 反向代理的真实发布边界 |
| 已排队工作与审计 | 上线前识别无有效委托的旧任务，保留历史结果。暂停需要重新批准的后续步骤。授权变更失败、拒绝和提交成功分别可追溯 |
| 回退 | 先在隔离环境演练，再灰度开放成员视图和策略。已有 explicit 项目时不得直接回退到忽略策略的老服务。应保持限制，必要时冻结该项目访问，保留审计与策略数据，经单独审批才切回继承 |

**最小安全交付建议**　第一批只处理 P0 一致性，增加受权限保护的项目成员 GET 和项目详情“成员与访问”页签。继续使用现有 POST/DELETE、四个角色和工作区 owner，明确展示每次变更后的剩余访问。第二批在影响预览、回归和恢复流程完成后，为确实需要隔断继承的项目启用限定模式。只有确认现有组织层级无法表达项目分组或委托后，才扩展数据模型。
